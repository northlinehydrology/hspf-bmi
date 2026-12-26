"""Write time series into a WDM file for HSPF to read: ``hspf-bmi wdm`` and ``write_wdm``.

    hspf-bmi wdm forcing.csv model.wdm --dsn PREC=101 --dsn PETINP=102

HSPF reads its meteorological inputs from WDM files, a binary format USGS designed and RESPEC's library reads and
writes. This writes one with that same library: ``hspf-bmi build`` builds a small program, ``hspf-bmi-wdm``, from
RESPEC's WDM routines beside HSPF (fortran/hspf_bmi_wdm.f90). It makes each dataset as HSPF makes a missing output
dataset (HRINWDM.FOR) and writes its values with WDTPUT, so a dataset is one HSPF's own library wrote. No Windows
tools are needed.

A CSV gives the values: a first column of times, evenly spaced, then a column for each series. The times are the
ends of the intervals, as HSPF dates an interval (``1976-01-01 01:00`` is the first hour of 1976; ``24:00`` is
read as the next day's 00:00), or with ``times="start"`` their starts. The values go in as they are: in the units
the UCI's EXT SOURCES entry expects of the dataset (its ENGL or METR, its factor and its transformation), as WDM
holds them, single precision.
"""

from __future__ import annotations

import csv
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from .build import EXE, find_executable
from .engine import HspfError

TSFORMS = {"mean": 1, "total": 2, "instantaneous": 3, "minimum": 4, "maximum": 5}  # WDM's TSFORM


@dataclass
class Series:
    """One WDM dataset to write: its number, its values (one per interval), the start of the first interval, the
    interval in seconds (whole minutes, up to a day), its TSTYPE (up to 4 characters) and its TSFORM."""

    dsn: int
    values: np.ndarray
    start: datetime
    step: int
    tstype: str = ""
    tsform: int = 1


def tool(hspf: Path | None = None) -> tuple[Path, Path]:
    """The WDM writer and HSPF's message file, beside a build's stepping HSPF (``hspf``, else the one the wrapper
    would use)."""
    build = Path(hspf or find_executable()).resolve().parent.parent
    exe, msg = build / f"hspf-bmi-wdm{EXE}", build / "hspfmsg.wdm"
    if not exe.is_file():
        raise FileNotFoundError(f"no {exe}: an HSPF build made by an older hspf-bmi lacks it; run `hspf-bmi build`")
    if not msg.is_file():
        raise FileNotFoundError(f"no HSPF message file {msg}")
    return exe, msg


def _units(step: int) -> tuple[int, int]:
    """WDM's time units (TCODE: 2 minutes, 3 hours, 4 days) and step (TSSTEP) for an interval in seconds."""
    if step == 86400:
        return 4, 1
    if step <= 0 or step > 86400 or step % 60:
        raise ValueError(f"an interval of {step} s: give whole minutes, up to a day")
    if step % 3600 == 0:
        return 3, step // 3600
    return 2, step // 60


def write_wdm(wdm: str | Path, series: list[Series], hspf: str | Path | None = None) -> None:
    """Write each series as a new dataset of WDM file ``wdm`` (made if it doesn't exist; a dataset number it already
    has is refused), through RESPEC's WDM library (``hspf-bmi-wdm``)."""
    exe, msg = tool(Path(hspf) if hspf else None)
    wdm = Path(wdm).resolve()
    seen = set()
    lines = [str(wdm), str(msg), str(len(series))]
    for s in series:
        if not 1 <= s.dsn <= 32000 or s.dsn in seen:
            raise ValueError(f"dataset number {s.dsn}: give each series its own number from 1 to 32000")
        seen.add(s.dsn)
        tcode, tsstep = _units(int(s.step))
        v = np.asarray(s.values, dtype=np.float64)
        if v.ndim != 1 or not len(v):
            raise ValueError(f"dataset {s.dsn}: give its values as one series")
        if not np.isfinite(v).all() or (np.abs(v) > np.finfo(np.float32).max).any():
            raise ValueError(f"dataset {s.dsn}: every value must be a number WDM's single precision can hold")
        if s.start.second or s.start.microsecond:
            raise ValueError(f"dataset {s.dsn}: its start must be a whole minute")
        if s.tsform not in TSFORMS.values():
            raise ValueError(f"dataset {s.dsn}: TSFORM {s.tsform} is not one of {sorted(TSFORMS.values())}")
        tstype = s.tstype.upper()[:4]
        if not tstype.isascii() or not tstype.isprintable():
            raise ValueError(f"dataset {s.dsn}: TSTYPE {s.tstype!r} must be plain characters")
        # HSPF's first year for a dataset it makes: the start of the decade (HRINWDM.FOR)
        d = s.start
        lines.append(f"{s.dsn} {tcode} {tsstep} {d.year - d.year % 10} {s.tsform} "
                     f"{d.year} {d.month} {d.day} {d.hour} {d.minute} {len(v)}")
        lines.append(tstype or " ")
        bits = v.astype(np.float32).view("<u4")
        lines += [" ".join(f"{b:08X}" for b in bits[i : i + 8]) for i in range(0, len(bits), 8)]
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp) / "job.txt"
        job.write_text("\n".join(lines) + "\n", newline="\n")  # no CRs for Fortran on Windows
        p = subprocess.run([str(exe), str(job)], capture_output=True, text=True)
    errors = [ln for ln in p.stdout.splitlines() if ln.startswith("@hspfbmi error")]
    if p.returncode != 0 or errors:
        raise HspfError(f"{exe.name} could not write {wdm.name}: " + ("; ".join(errors) or p.stdout + p.stderr)
                        + " (each error gives the step, the dataset number and the WDM library's return code; "
                        "dataset_exists: the file already has that dataset number)")


def _time(text: str) -> datetime:
    t = text.strip().replace("/", "-").replace("T", " ")
    if t.endswith(" 24:00") or t.endswith(" 24:00:00"):
        return datetime.fromisoformat(t.split(" ")[0]) + timedelta(days=1)
    return datetime.fromisoformat(t)


def read_csv(path: str | Path, times: str = "end") -> tuple[datetime, int, dict[str, np.ndarray]]:
    """A CSV's series: the start of its first interval, its interval in seconds, and each column's values by its
    header. ``times`` says whether the first column gives each interval's end (HSPF's way) or its start."""
    if times not in ("end", "start"):
        raise ValueError('times must be "end" or "start"')
    with open(path, newline="") as f:
        rows = [r for r in csv.reader(f) if r and any(c.strip() for c in r)]
    head, rows = [h.strip() for h in rows[0]], rows[1:]
    if len(rows) < 2:
        raise ValueError(f"{path}: needs at least two rows of values")
    when = [_time(r[0]) for r in rows]
    gaps = {(b - a).total_seconds() for a, b in zip(when, when[1:])}
    if len(gaps) != 1:
        raise ValueError(f"{path}: the times are not evenly spaced (steps of {sorted(gaps)} s)")
    step = int(gaps.pop())
    start = when[0] - timedelta(seconds=step) if times == "end" else when[0]
    cols = {}
    for j, name in enumerate(head[1:], start=1):
        try:
            cols[name] = np.array([float(r[j]) for r in rows])
        except (ValueError, IndexError) as e:
            raise ValueError(f"{path}: column {name} has a missing or unreadable value ({e})") from None
    return start, step, cols


def write_csv(path: str | Path, wdm: str | Path, dsns: dict[str, int], times: str = "end", tsform: int = 1,
              hspf: str | Path | None = None) -> None:
    """Write the CSV's columns named in ``dsns`` (column header -> dataset number) into WDM file ``wdm``, each with
    its header's first four characters as its TSTYPE."""
    start, step, cols = read_csv(path, times)
    missing = sorted(set(dsns) - set(cols))
    if missing:
        raise ValueError(f"{path} has no column {', '.join(missing)} (it has {', '.join(cols)})")
    write_wdm(wdm, [Series(dsn, cols[name], start, step, name, tsform) for name, dsn in dsns.items()], hspf)
