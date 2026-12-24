"""Run HSPF's standard tests unbroken and stepped, and compare every file they write.

    uv run python -I tools/check_stepping.py [--build build] [--work work/check_stepping] [--tests 04 05 ...]
                                           [--windows 1440 60] [--late]

For each test this runs, from the same starting files:

    native    stock HSPF (build/stock/hspf), one unbroken run
    step0     the stepping build (build/step/hspf) with no window: must match native byte for byte
    stepN     the stepping build paused every N minutes, answering each pause with "go"

and compares each file the native run wrote with the same file from the other runs:

    identical   byte for byte
    reordered   the same pages (.out, .eng, .met), warnings (.ech) or records (.hbn), in another order
    same series a WDM file with the same datasets, attributes and values (WDM stamps each write with the time and
                lays out blocks in the order they are written, so its bytes differ from run to run)
    differs     anything else

The standard tests share their WDM file and each reads what earlier tests wrote, so the tests before each one are run
first with stock HSPF. TEST12 and TEST14 need HEC-DSS, which this build leaves out; TEST13 and TEST16 do not finish
with this build (an open item in docs/feasibility.md), so none of them is run by default.

With TEST10 it also runs WOUT10: TEST10 writing four of its series to the WDM file, which no standard test with an
ingroup does.

--late also runs each test with START moved from 1976/01/01 to 1976/01/02, so that every input dataset has a value at
the run's initial point (docs/feasibility.md explains why that matters).
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEQUENCE = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "15"]
DEFAULT_TESTS = ["04", "05", "06", "07", "08", "09", "10", "11", "15"]
START_LINE = "  START       1976              END    1976"
LATE_LINE = "  START       1976/01/02        END    1976/12/31"
TIMEOUT = 900
PAGE_FILES = (".out", ".ech", ".eng", ".met")  # HSPF's printed reports, a page at a time
# TEST10 writes nothing to its WDM file from the run itself, so WOUT10 adds output to four datasets TEST10 does not
# read (written earlier by TEST01 and TEST02): an hourly reach outflow and three daily totals HSPF aggregates
WOUT10_TARGETS = """EXT TARGETS
<-Volume-> <-Grp> <-Member-><--Mult-->Tran <-Volume-> <Member> Tsys Tgap Amd ***
<Name>   #        <Name> # #<-factor->strg <Name>   # <Name> #  tem strg strg***
RCHRES   5 HYDR   RO                  AVER WDM    132 PREC     ENGL      REPL
PERLND   1 PWATER PERO                SUM  WDM    113 FLOW     ENGL AGGR REPL
IMPLND   1 IWATER SURO                SUM  WDM    119 FLOW     ENGL AGGR REPL
RCHRES   4 HYDR   VOL                 AVER WDM    136 FLOW     ENGL AGGR REPL
END EXT TARGETS
"""


def page_blocks(path: Path, kind: str) -> collections.Counter:
    text = path.read_text(errors="replace").replace("\r", "")
    if kind == "ech":
        sep = r"\n(?= \*{20,}\n \*\s+\*\n \*  (?:ERROR|WARNING))"
    else:
        sep = r"\n(?=1\n)"  # a page starts with a form feed control "1" in column 1
    return collections.Counter(re.split(sep, text))


def hbn_records(path: Path) -> list[bytes]:
    """Records of an .hbn file as HBINUX writes it: a 0xFD byte, then for each record a 4-byte length field
    (length * 4 + 3, little-endian), the record, and a 1- to 3-byte back-pointer (PAKLEN)."""
    b = path.read_bytes()
    if b[:1] != b"\xfd":
        raise ValueError(f"{path} does not start with 0xFD")
    i, out = 1, []
    while i < len(b):
        n = int.from_bytes(b[i : i + 4], "little") >> 2
        out.append(b[i + 4 : i + 4 + n])
        back = (n + 4) * 4 + 1
        i += 4 + n + (3 if back >= 65536 else 2 if back >= 256 else 1)
    return out


def compare_file(a: Path, b: Path) -> str:
    if not b.exists():
        return "missing"
    if a.read_bytes() == b.read_bytes():
        return "identical"
    suffix = a.suffix.lower()
    if suffix in PAGE_FILES:
        kind = "ech" if suffix == ".ech" else "out"  # .ech: warning blocks; the others: pages
        if page_blocks(a, kind) == page_blocks(b, kind):
            return "reordered"
    elif suffix == ".hbn":
        if collections.Counter(hbn_records(a)) == collections.Counter(hbn_records(b)):
            return "reordered"
    elif suffix == ".wdm":
        if same_wdm_series(a, b):
            return "same series"
    return "differs"


def same_wdm_series(a: Path, b: Path) -> bool:
    """True if two WDM files hold the same datasets with the same attributes, dates and values. A WDM file's blocks
    are laid out in the order they are written, so a dataset written window by window takes a different layout
    from one written in one piece."""
    from wdmtoolbox import wdmtoolbox as w  # dev dependency

    da, db = w.listdsns(str(a)), w.listdsns(str(b))
    if list(da) != list(db) or any(str(da[k]) != str(db[k]) for k in da):
        return False
    for dsn in da:
        x, y = w.extract(f"{a},{dsn}"), w.extract(f"{b},{dsn}")
        if not (x.index.equals(y.index) and x.values.tobytes() == y.values.tobytes()):
            return False
    return True


def run_native(exe: Path, cwd: Path, uci: str) -> dict:
    # HSPF's batch program reads the UCI file name from standard input
    with open(cwd / "stdout.txt", "w") as out:
        p = subprocess.run([str(exe)], cwd=cwd, input=uci + "\n", text=True, stdout=out,
                           stderr=subprocess.STDOUT, timeout=TIMEOUT)
    return {"rc": p.returncode, "pauses": 0}


def run_stepped(exe: Path, cwd: Path, uci: str, window: int) -> dict:
    env = dict(os.environ, HSPFBMI_WINDOW_MINUTES=str(window))
    pauses, done, errors = 0, False, []
    with open(cwd / "stdout.txt", "w") as log:
        p = subprocess.Popen([str(exe), uci], cwd=cwd, env=env, text=True, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1)
        try:
            for line in p.stdout:
                log.write(line)
                if line.startswith("@hspfbmi pause"):
                    pauses += 1
                    p.stdin.write("go\n")
                    p.stdin.flush()
                elif line.startswith("@hspfbmi done"):
                    done = True
                    p.stdin.write("go\n")
                    p.stdin.flush()
                elif line.startswith("@hspfbmi error"):
                    errors.append(line.split(None, 2)[2].strip())
            p.wait(timeout=TIMEOUT)
        finally:
            if p.poll() is None:
                p.kill()  # this run's own process, by its PID
                p.wait()
    return {"rc": p.returncode, "pauses": pauses, "done": done, "errors": errors}


def prepare(base: Path, msg: Path, stock: Path, work: Path, tests: list[str]) -> dict[str, Path]:
    """Starting files for each test: Base's inputs after the tests before it have run."""
    state = work / "state"
    if state.exists():
        shutil.rmtree(state)
    state.mkdir(parents=True)
    for f in base.iterdir():
        if f.suffix.upper() in (".UCI", ".WDM", ".DSS") or re.match(r"TEST\d\dDT\.", f.name, re.I):
            shutil.copy2(f, state / f.name)
    shutil.copy2(msg, state / "hspfmsg.wdm")
    pre = {}
    last = max(SEQUENCE.index(t) for t in tests)
    for t in SEQUENCE[: last + 1]:
        if t in tests:
            pre[t] = work / f"pre{t}"
            if pre[t].exists():
                shutil.rmtree(pre[t])
            shutil.copytree(state, pre[t])
        r = run_native(stock, state, f"TEST{t}.UCI")
        if r["rc"] != 0:
            sys.exit(f"TEST{t} failed with stock HSPF while preparing (rc {r['rc']})")
    return pre


def check(name: str, uci: str, pre: Path, work: Path, stock: Path, step: Path, windows: list[int]) -> dict:
    variants = {"native": None, "step0": 0, **{f"step{w}": w for w in windows}}
    runs = {}
    for v, w in variants.items():
        d = work / name / v
        if d.exists():
            shutil.rmtree(d)
        shutil.copytree(pre, d)
        runs[v] = run_native(stock, d, uci) if w is None else run_stepped(step, d, uci, w)
    native = work / name / "native"
    inputs = {p.name: p.read_bytes() for p in pre.iterdir()}
    written = sorted(p.name for p in native.iterdir()
                     if p.name not in ("stdout.txt", "error.fil")
                     and inputs.get(p.name) != p.read_bytes())
    result = {"test": name, "files": written, "runs": {}}
    for v in variants:
        r = dict(runs[v])
        if v != "native":
            r["compare"] = {f: compare_file(native / f, work / name / v / f) for f in written}
            vals = set(r["compare"].values())
            if r["rc"] != 0 or r.get("errors"):
                r["verdict"] = "refused" if r.get("errors") else f"rc {r['rc']}"
            elif vals <= {"identical"}:
                r["verdict"] = "identical"
            elif vals <= {"identical", "reordered", "same series"}:
                r["verdict"] = " + ".join(sorted(vals - {"identical"}))
            else:
                r["verdict"] = "differs: " + " ".join(f for f, c in r["compare"].items() if c not in
                                                      ("identical", "reordered", "same series"))
        result["runs"][v] = r
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--build", type=Path, default=ROOT / "build")
    ap.add_argument("--work", type=Path, default=ROOT / "work" / "check_stepping")
    ap.add_argument("--tests", nargs="+", default=DEFAULT_TESTS)
    ap.add_argument("--windows", nargs="+", type=int, default=[1440, 60])
    ap.add_argument("--late", action="store_true")
    a = ap.parse_args()
    tests = [f"{int(t):02d}" for t in a.tests]
    for t in tests:
        if t not in SEQUENCE:
            sys.exit(f"TEST{t} is not one this check can run")
    build = a.build.resolve()
    src = next((build / "src").glob("FORTRAN-*"))
    base = src / "test" / "hspf" / "standard" / "Base"
    stock, step = build / "stock" / "hspf", build / "step" / "hspf"
    work = a.work.resolve()
    work.mkdir(parents=True, exist_ok=True)

    pre = prepare(base, build / "hspfmsg.wdm", stock, work, tests)
    results = []
    for t in tests:
        results.append(check(f"TEST{t}", f"TEST{t}.UCI", pre[t], work, stock, step, a.windows))
        if a.late:
            uci = (pre[t] / f"TEST{t}.UCI").read_text()
            if START_LINE not in uci:
                sys.exit(f"TEST{t}.UCI has no START line to move")
            (pre[t] / f"LATE{t}.UCI").write_text(uci.replace(START_LINE, LATE_LINE))
            results.append(check(f"LATE{t}", f"LATE{t}.UCI", pre[t], work, stock, step, a.windows))
        if t == "10":
            uci = (pre[t] / "TEST10.UCI").read_text()
            (pre[t] / "WOUT10.UCI").write_text(uci.replace("END EXT SOURCES\n", "END EXT SOURCES\n\n" +
                                                           WOUT10_TARGETS, 1))
            results.append(check("WOUT10", "WOUT10.UCI", pre[t], work, stock, step, a.windows))
        print(f"done {t}", file=sys.stderr)

    (work / "results.json").write_text(json.dumps(results, indent=1))
    cols = ["step0"] + [f"step{w}" for w in a.windows]
    print("| run | files compared | " + " | ".join(f"{c} (pauses)" for c in cols) + " |")
    print("|---|---|" + "---|" * len(cols))
    for r in results:
        cells = [f"{r['runs'][c]['verdict']} ({r['runs'][c]['pauses']})" for c in cols]
        print(f"| {r['test']} | {' '.join(r['files'])} | " + " | ".join(cells) + " |")
    print(f"\nruns and results.json in {work}")


if __name__ == "__main__":
    main()
