"""One HSPF run, paused at each window: the stepping build of HSPF as a subprocess, driven over stdin and stdout.

The stepping build (tools/build_hspf.sh) is stock HSPF 12.5 with HSPF's own external-coupling hooks filled in
(fortran/hspf_bmi_hooks.f90). HSPF calls HSPF_INI once at the start of the ingroup and EXT_UPDATE at the start of
every inspan; with ``HSPFBMI_WINDOW_MINUTES`` set, HSPF_INI caps the inspan at that many minutes, and EXT_UPDATE
stops and answers commands on stdin until it reads ``go``. Between pauses HSPF runs as it always does.

HSPF keeps its state in COMMON blocks, so one process holds one HSPF run: each Engine is its own process.

Protocol (each reply is one line starting ``@hspfbmi``):

    HSPF says                                         the driver answers
    @hspfbmi ingroup DELT OPST OPND EXTWID            (nothing: HSPF goes on to the first pause)
    @hspfbmi pause YR MO DY HR MI FOPKEY LOPKEY       commands, then go
    @hspfbmi done  YR MO DY HR MI FOPKEY LOPKEY       commands, then go (HSPF closes its files and exits)

    ops               -> @hspfbmi op OMCODE OPTNO OSVKST OSVKND TSGKST TSGKND (one per operation), then @hspfbmi end
    getz REC OFF      -> @hspfbmi val XXXXXXXX (the 32-bit word, hex)
    setz REC OFF HEX  -> @hspfbmi ok
    dump PATH         -> @hspfbmi ok (every operation's OSV to PATH)
    want PATH         -> @hspfbmi ok (the OSV words gather writes: (REC, OFF) pairs of 32-bit integers in PATH)
    gather PATH       -> @hspfbmi ok (those words now, in that order, to PATH)
    tsi KEY           -> @hspfbmi val XXXXXXXX ... (time series instruction KEY's 220 words)
    tsetz KEY W HEX   -> @hspfbmi ok (word W of instruction KEY)
    wdmstart KEY      -> @hspfbmi val RETCOD Y M D H M S (WDATIM: the start of the data of the dataset instruction
                         KEY reads from a WDM file)
    replay N PATH     -> @hspfbmi ok (the next go runs on to pause N without announcing the pauses before it, writing
                         the words in PATH at the pauses they were written at; Engine.replay)
    any error         -> @hspfbmi error WHAT

Dates are HSPF's: hour 1-24 and minute 1-60, the end of the interval named (1976 12 31 24 60 is the end of 1976).
"""

from __future__ import annotations

import os
import subprocess
from array import array
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

OSV_RECORD = 500  # words in one OSV record (COMMON /COSVM/ OSVM(500, ...))
OMCODES = {1: "PERLND", 2: "IMPLND", 3: "RCHRES", 4: "COPY", 5: "PLTGEN", 6: "DISPLY", 7: "DURANL", 8: "GENER",
           9: "MUTSIN", 10: "BMPRAC", 11: "REPORT"}


class HspfError(RuntimeError):
    """HSPF stopped, refused a command or answered something the driver did not expect."""


def _i32(word: int) -> int:
    """A 32-bit word as a signed integer."""
    word &= 0xFFFFFFFF
    return word - (1 << 32) if word & 0x80000000 else word


def hspf_datetime(yr: int, mo: int, dy: int, hr: int, mi: int) -> datetime:
    """HSPF's date for the end of an interval as a datetime (hour 24 minute 60 is the next midnight)."""
    return datetime(yr, mo, dy) + timedelta(hours=hr - 1, minutes=mi)


@dataclass(frozen=True)
class Operation:
    omcode: int  # 1 PERLND, 2 IMPLND, 3 RCHRES, ...
    optno: int  # the operation's number in the UCI
    osvkst: int  # its first and last OSV record
    osvknd: int
    tsgkst: int = 0  # its first and last TSGET instruction (0: it reads no time series)
    tsgknd: int = 0

    @property
    def optype(self) -> str:
        return OMCODES.get(self.omcode, str(self.omcode))

    def address(self, word: int) -> tuple[int, int]:
        """OSV word (1-based, as tools/osvmap.py gives it) -> (record, offset) for getz and setz."""
        rec, off = divmod(word - 1, OSV_RECORD)
        if self.osvkst + rec > self.osvknd:
            raise IndexError(f"word {word} is past {self.optype} {self.optno}'s OSV")
        return self.osvkst + rec, off + 1


@dataclass(frozen=True)
class Pause:
    kind: str  # "pause" or "done"
    time: datetime  # the end of the last interval HSPF computed (the run's start at the first pause)


class Engine:
    """HSPF's stepping build running one UCI file in ``run_dir``, paused every ``window_minutes``."""

    def __init__(self, exe: str | Path, run_dir: str | Path, uci: str, window_minutes: int):
        self.run_dir = Path(run_dir)
        self.log_path = self.run_dir / "hspf-bmi.log"
        self._log = open(self.log_path, "w")
        env = dict(os.environ, HSPFBMI_WINDOW_MINUTES=str(int(window_minutes)))
        self._proc = subprocess.Popen([str(exe), uci], cwd=self.run_dir, env=env, text=True, bufsize=1,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.delt: int | None = None  # the ingroup's time step, minutes
        self.pause: Pause | None = None
        self.pauses = 0  # pauses since the first, which is 0
        self.returncode: int | None = None
        # every word written into HSPF's memory, as (pause, kind, a, b, word): kind 1 for setz (record a, offset b),
        # 2 for tsetz (instruction a, word b). Reads change nothing in HSPF, so with these the run can be repeated
        self._written = array("i")
        try:
            first = self._read("ingroup", "pause", "done")
            if first[0] == "ingroup":
                self.delt = int(first[1])
                first = self._read("pause", "done")
            self.pause = self._pause(first)
            self.operations = self._ops()
            self._layout()
        except BaseException:
            self.kill()  # no paused HSPF left behind without a handle
            raise

    # ---- lines from HSPF

    def _line(self) -> str | None:
        line = self._proc.stdout.readline()
        if not line:
            return None
        self._log.write(line)
        return line.rstrip("\n")

    def _read(self, *kinds: str) -> list[str]:
        """The next protocol line, as words after "@hspfbmi"; HSPF's other output goes to the log."""
        while True:
            line = self._line()
            if line is None:
                self._exited()
                raise HspfError(f"HSPF exited (code {self.returncode}) waiting for {'/'.join(kinds)}; "
                                f"see {self.log_path} and the run's .ech file")
            if not line.startswith("@hspfbmi "):
                continue
            words = line.split()[1:]
            if words[0] == "error":
                raise HspfError("HSPF: " + " ".join(words[1:]))
            if words[0] in kinds:
                return words
            raise HspfError(f"expected {'/'.join(kinds)} from HSPF, got: {line}")

    def _send(self, text: str) -> None:
        if self._proc.poll() is not None:
            self._exited()
            raise HspfError(f"HSPF has exited (code {self.returncode})")
        self._proc.stdin.write(text + "\n")
        self._proc.stdin.flush()

    def _exited(self) -> None:
        self.returncode = self._proc.wait()
        self._log.flush()

    @staticmethod
    def _pause(words: list[str]) -> Pause:
        yr, mo, dy, hr, mi = (int(w) for w in words[1:6])
        if yr < 0:
            raise HspfError(f"HSPF paused with no date (operation type unknown to this build): {words}")
        return Pause(words[0], hspf_datetime(yr, mo, dy, hr, mi))

    def _ops(self) -> list[Operation]:
        self._send("ops")
        ops = []
        while True:
            w = self._read("op", "end")
            if w[0] == "end":
                return ops
            ops.append(Operation(*(int(x) for x in w[1:7])))

    def _layout(self) -> None:
        """Where each operation's OSV starts in a dump (dump_flat), and the header the dump writes before it."""
        self.starts, heads, i = {}, [], 0
        for op in self.operations:
            heads.append((i, (op.omcode, op.optno, op.osvkst, op.osvknd)))
            self.starts[op] = i + 4
            i += 4 + OSV_RECORD * (op.osvknd - op.osvkst + 1)
        self._dump_words = i
        self._first = np.array(list(self.starts.values()), dtype=np.intp)
        self._first_rec = np.array([op.osvkst for op in self.starts], dtype=np.intp)
        self._wanted = 0
        self._head_at = np.array([h + k for h, _ in heads for k in range(4)], dtype=np.intp)
        self._head_is = np.array([w for _, head in heads for w in head], dtype="<i4")

    # ---- commands at a pause

    @property
    def done(self) -> bool:
        return self.pause is not None and self.pause.kind == "done"

    def go(self) -> Pause:
        """Let HSPF run to its next pause (or to "done", after its last inspan)."""
        if self.done:
            raise HspfError("the run is at its end")
        self._send("go")
        self.pause = self._pause(self._read("pause", "done"))
        self.pauses += 1
        return self.pause

    def get_word(self, rec: int, off: int) -> int:
        self._send(f"getz {rec} {off}")
        return int(self._read("val")[1], 16)

    def set_word(self, rec: int, off: int, word: int) -> None:
        self._send(f"setz {rec} {off} {word & 0xFFFFFFFF:08X}")
        self._read("ok")
        self._written.extend((self.pauses, 1, rec, off, _i32(word)))

    def instruction(self, key: int) -> np.ndarray:
        """Time series instruction ``key`` as HSPF holds it now (TSGPM(:, key)): 220 32-bit words, laid out as
        COMMON /SCRTCH/ in HSPF's ctsin.inc (index = word - 1)."""
        self._send(f"tsi {key}")
        words = self._read("val")[1:]
        if len(words) != 220:
            raise HspfError(f"instruction {key}: {len(words)} words, not 220")
        return np.array([int(w, 16) for w in words], dtype=np.uint32).view("<i4")

    def set_instruction_word(self, key: int, word: int, bits: int) -> None:
        self._send(f"tsetz {key} {word} {bits & 0xFFFFFFFF:08X}")
        self._read("ok")
        self._written.extend((self.pauses, 2, key, word, _i32(bits)))

    def written(self) -> np.ndarray:
        """Every word written into HSPF's memory so far, in order: an (n, 5) array of (pause, kind, a, b, word), kind
        1 for an OSV word (record a, offset b) and 2 for a time series instruction's (instruction a, word b)."""
        return np.frombuffer(self._written, dtype=np.intc).astype("<i4").reshape(-1, 5)

    def replay(self, written: np.ndarray, to: int) -> Pause:
        """Run on to pause ``to``, writing each word in ``written`` (as written() gives it) at the pause it was
        written at, with no pause announced before ``to``. From the run's first pause, with the window the words were
        written with, this repeats that run: HSPF computes the same inspans from the same state, and nothing else
        reaches it."""
        written = np.asarray(written, dtype="<i4").reshape(-1, 5)
        if to < self.pauses or (written.size and (written[0, 0] < self.pauses or written[-1, 0] > to)):
            raise HspfError(f"can't replay to pause {to} from pause {self.pauses}")
        path = self.run_dir / ".hspf-bmi-replay.bin"
        written.tofile(path)
        try:
            self._send(f"replay {to} {path}")
            self._read("ok")
        finally:
            path.unlink(missing_ok=True)
        self._written.frombytes(written.astype(np.intc).tobytes())
        if to > self.pauses:
            self._send("go")
            self.pause = self._pause(self._read("pause", "done"))
            self.pauses = to
        return self.pause

    def wdm_start(self, key: int) -> tuple[int, tuple[int, ...]]:
        """For a time series instruction that reads a WDM file: the WDM library's return code (0: found) and the
        start of its dataset's data, as year, month, day, hour, minute, second (hour 24 for the end of a day). It
        reads the dataset's label, not its values, so HSPF's own reads are unchanged."""
        self._send(f"wdmstart {key}")
        w = self._read("val")
        return int(w[1]), tuple(int(x) for x in w[2:8])

    def dump_flat(self) -> np.ndarray:
        """Every operation's OSV now, as one array of 32-bit words: operation ``op``'s OSV word w (1-based) is at
        ``starts[op] + w - 1``."""
        path = self.run_dir / ".hspf-bmi-osv.bin"
        self._send(f"dump {path}")
        self._read("ok")
        raw = np.fromfile(path, dtype="<i4")
        if raw.size != self._dump_words or not np.array_equal(raw[self._head_at], self._head_is):
            raise HspfError(f"OSV dump out of step: {raw.size} words, {self._dump_words} expected")
        return raw

    def addresses(self, flat: np.ndarray) -> np.ndarray:
        """(record, offset) for getz, setz and want, for each position in a dump (dump_flat), as an (n, 2) array."""
        flat = np.asarray(flat, dtype=np.intp)
        k = np.searchsorted(self._first, flat, side="right") - 1
        w = flat - self._first[k]  # the word in its operation's OSV, from 0
        return np.stack([self._first_rec[k] + w // OSV_RECORD, w % OSV_RECORD + 1], axis=1)

    def want(self, flat: np.ndarray) -> None:
        """Name the words gather() gives: positions in a dump (dump_flat)."""
        path = self.run_dir / ".hspf-bmi-want.bin"
        self.addresses(flat).astype("<i4").tofile(path)
        self._send(f"want {path}")
        self._read("ok")
        self._wanted = len(flat)

    def gather(self) -> np.ndarray:
        """The words want() named, now, in its order, as 32-bit words: a dump of only what is read."""
        path = self.run_dir / ".hspf-bmi-gather.bin"
        self._send(f"gather {path}")
        self._read("ok")
        raw = np.fromfile(path, dtype="<i4")
        if raw.size != self._wanted:
            raise HspfError(f"gather gave {raw.size} words, {self._wanted} expected")
        return raw

    def dump(self) -> dict[Operation, np.ndarray]:
        """Every operation's OSV now, as 32-bit words (index = OSV word - 1)."""
        raw = self.dump_flat()
        return {op: raw[i : i + OSV_RECORD * (op.osvknd - op.osvkst + 1)].copy() for op, i in self.starts.items()}

    def kill(self) -> None:
        """Stop HSPF at once, without letting it finish its run (for a run that is being abandoned)."""
        if self._proc.poll() is None:
            self._proc.kill()  # this run's own process, by its PID
        self._proc.wait()
        for f in (self._proc.stdin, self._proc.stdout):
            try:
                f.close()
            except OSError:
                pass
        self.returncode = self._proc.returncode
        self._log.close()

    def close(self, timeout: float | None = None) -> int:
        """Let HSPF run to its end and exit (closing stdin answers every later pause with "go"), so it finishes
        writing its output files. Returns HSPF's exit code."""
        if self._proc.poll() is None:
            try:
                self._proc.stdin.close()
            except OSError:
                pass
            for _ in iter(self._line, None):
                pass
            try:
                self._proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self._proc.kill()  # this run's own process, by its PID
                self._proc.wait()
        self._exited()
        self._log.close()
        return self.returncode
