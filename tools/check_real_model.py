"""Run a published HSPF model stock and through HspfBmi, and compare every file the runs write.

    uv run python -I tools/check_real_model.py <model-folder> --uci USVS.uci [--uci LSVS.uci ...]
        [--runs native daily hourly reads step0] [--years N] [--work work/real/<folder name>] [--build build]
        [--reference output/SVWM.wdm]

The model folder holds the UCI files and every file they name, at the paths the UCIs give. It is never written to:
each run starts from a copy (a clone on macOS, which takes no space until a file changes). With more than one
--uci, the UCIs run in the order given, each reading what the ones before it wrote. The Salinas Valley model's two
halves write one WDM file this way (docs/real-models.md).

Runs:

    native   stock HSPF (build/stock/hspf), one unbroken run per UCI
    step0    the stepping build with no window: it must write what stock HSPF writes
    daily    HspfBmi with time_step 86400, no values read
    hourly   HspfBmi with time_step 3600, no values read
    reads    HspfBmi with time_step 86400, every output variable read at every pause

Every file the native run wrote (new, or changed from the model folder) is compared with the same file from each
other run by hspf_bmi.outputs.compare_file: identical, reordered, same series (WDM files) or differs. A WDM file
whose values differ by no more than WDM's own compression tolerance allows (2e-8, WDM_TOLR below), and whose datasets
end on other dates only by a block of missing values, is "within WDM tolerance". A printer file
under another suffix (HSPF writes reports to a unit missing from FILES as hspf90.dat) is compared page by page, as
.out files are. A WDM file that differs is compared dataset by dataset, with each dataset's largest difference and
its date.

--years N cuts each UCI's run to its first N years, by moving END's year to START's year plus N in the copies. That
is a change to the model, made for a shorter check. --reference compares the native run's WDM file with a WDM file
the model's authors published (a path in the model folder), dataset by dataset.

Writes <work>/summary.json with each run's times (initialize, the run, finalize), its pauses, the size of the OSV
dump each read copies (.hspf-bmi-osv.bin), and the comparisons. Each run's folder is removed once compared, unless
--keep.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from datetime import timedelta

from hspf_bmi import HspfBmi
from hspf_bmi.bmi import read_uci
from hspf_bmi.outputs import PAGE_FILES, compare_file, page_blocks

ROOT = Path(__file__).resolve().parents[1]
EXE = ".exe" if os.name == "nt" else ""
STEPS = {"daily": 86400, "hourly": 3600, "reads": 86400}
SKIP = {"stdout.txt", "error.fil"}
# WDM stores a run of values that each lie within TOLR of the run's first value as that one value (WDTMS1.FOR,
# WDTPUT's compression; TOLR is dataset attribute 36, 1e-8 when the dataset has none). A run starts again where a
# write starts, so the same values written in other pieces can be stored up to 2 * TOLR apart
WDM_TOLR = 1.0e-8


def clone(src: Path, dst: Path) -> None:
    """Copy a folder; on macOS as an APFS clone, so the model's large input files take no new space."""
    if sys.platform == "darwin":
        subprocess.run(["cp", "-cR", str(src), str(dst)], check=True)
    else:
        shutil.copytree(src, dst)


def cut_years(uci: Path, years: int) -> None:
    """Move END to `years` years after START, written as the day before at 24:00 when that falls at midnight. HSPF
    reads GLOBAL's dates in fixed columns (HRINGEN.FOR, GLOBLK, format (10X,I8,4(1X,I2),5X,I8,4(1X,I2))): END in
    columns 36-55."""
    start = read_uci(uci)["start"]
    try:
        end = start.replace(year=start.year + years)
    except ValueError:  # February 29
        end = start.replace(year=start.year + years, day=28)
    if end.hour == 0 and end.minute == 0:
        day = end - timedelta(days=1)
        text = f"{day.year:8d}/{day.month:02d}/{day.day:02d} 24:00"
    else:
        text = f"{end.year:8d}/{end.month:02d}/{end.day:02d} {end.hour:02d}:{end.minute:02d}"
    lines = uci.read_bytes().split(b"\n")
    for i, ln in enumerate(lines):
        if ln[2:7] == b"START" and b"***" not in ln:
            cr = b"\r" if ln.endswith(b"\r") else b""
            ln = ln.rstrip(b"\r").ljust(55)
            lines[i] = ln[:35] + text.encode() + ln[55:] + cr
            uci.write_bytes(b"\n".join(lines))
            return
    raise ValueError(f"no START line in {uci}")


def run_native(exe: Path, folder: Path, uci: str) -> dict:
    t0 = time.perf_counter()
    with open(folder / "stdout.txt", "a") as out:  # HSPF's batch program reads the UCI's name from stdin
        p = subprocess.run([str(exe)], cwd=folder, input=uci + "\n", text=True, stdout=out, stderr=subprocess.STDOUT)
    return {"uci": uci, "rc": p.returncode, "run_s": round(time.perf_counter() - t0, 2)}


def run_step0(exe: Path, folder: Path, uci: str) -> dict:
    t0 = time.perf_counter()
    env = dict(os.environ, HSPFBMI_WINDOW_MINUTES="0")
    with open(folder / "stdout.txt", "a") as out:
        p = subprocess.run([str(exe), uci], cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out,
                           stderr=subprocess.STDOUT)
    return {"uci": uci, "rc": p.returncode, "run_s": round(time.perf_counter() - t0, 2)}


def run_bmi(build: Path, model: Path, uci: str, run_dir: Path, step: int, reads: bool) -> dict:
    """One UCI through HspfBmi from the copy in `model`, in `run_dir`, to the run's end."""
    cfg = run_dir.with_name(run_dir.name + ".toml")
    cfg.write_text(f'uci = "{(model / uci).as_posix()}"\nrun_dir = "{run_dir.as_posix()}"\ntime_step = {step}\n'
                   f'hspf = "{(build / "step" / f"hspf{EXE}").as_posix()}"\n'
                   f'message_file = "{(build / "hspfmsg.wdm").as_posix()}"\n')
    m = HspfBmi()
    t0 = time.perf_counter()
    m.initialize(str(cfg))
    t1 = time.perf_counter()
    names = m.get_output_var_names()
    bufs = {n: np.empty(m.get_grid_size(m.get_var_grid(n))) for n in names}
    pauses, end = 0, m.get_end_time()
    while m.get_current_time() < end - 1e-6:
        m.update()
        pauses += 1
        if reads:
            for n in names:
                m.get_value(n, bufs[n])
    t2 = time.perf_counter()
    m.finalize()
    t3 = time.perf_counter()
    osv = run_dir / ".hspf-bmi-osv.bin"
    return {"uci": uci, "rc": 0, "initialize_s": round(t1 - t0, 2), "run_s": round(t2 - t1, 2),
            "finalize_s": round(t3 - t2, 2), "pauses": pauses, "variables": len(names),
            "values": int(sum(b.size for b in bufs.values())),
            "osv_dump_bytes": osv.stat().st_size if osv.exists() else None}


def written(model: Path, run: Path) -> list[str]:
    """Files under `run` that are new or changed from the model folder, as paths relative to it."""
    out = []
    for p in sorted(run.rglob("*")):
        rel = p.relative_to(run)
        if not p.is_file() or p.name in SKIP:
            continue
        orig = model / rel
        if not orig.exists() or orig.stat().st_size != p.stat().st_size or orig.read_bytes() != p.read_bytes():
            out.append(rel.as_posix())
    return out


def compare(a: Path, b: Path) -> str:
    """compare_file, and a printer file with another suffix (a report to a unit HSPF names itself, such as
    hspf90.dat) compared page by page as .out files are."""
    v = compare_file(a, b)
    if v == "differs" and a.suffix.lower() not in (".wdm", ".hbn", *PAGE_FILES):
        try:
            if page_blocks(a, "out") == page_blocks(b, "out"):
                return "reordered"
        except (OSError, UnicodeError):
            pass
    return v


def values_diff(dates, xv: np.ndarray, yv: np.ndarray) -> dict:
    """How two series of one dataset differ over the same dates: how many values one holds where the other has none,
    and the largest absolute and relative difference and its date."""
    entry = {"one_missing": int((np.isnan(xv) != np.isnan(yv)).sum())}
    d = np.abs(xv - yv)
    if len(d) == 0 or not np.isfinite(d).any():
        return entry
    i = int(np.nanargmax(d))
    scale = max(float(np.nanmax(np.abs(xv))), 1e-30)
    entry.update({"max_abs": float(d[i]), "max_rel_to_series_max": float(d[i] / scale), "at": str(dates[i]),
                  "values": len(xv), "n_differ": int((d > 0).sum())})
    return entry


def within_tolerance(out: dict) -> bool:
    """Every dataset in both files, and every value either holds in the other, within WDM's compression tolerance."""
    return bool(out["differ"]) and not out["only_a"] and not out["only_b"] and all(
        "max_abs" in d and d["max_abs"] <= 2 * WDM_TOLR and d.get("extra_missing", True) and not d["one_missing"]
        for d in out["differ"].values())


def wdm_diff(a: Path, b: Path) -> dict:
    """Dataset by dataset, how two WDM files differ: datasets in one only, and for each dataset in both whose dates
    or values differ, how (values_diff)."""
    from wdmtoolbox import wdmtoolbox as w

    da, db = w.listdsns(str(a)), w.listdsns(str(b))
    out = {"only_a": sorted(set(da) - set(db)), "only_b": sorted(set(db) - set(da)), "datasets": len(da),
           "differ": {}}
    for dsn in sorted(set(da) & set(db)):
        x, y = w.extract(f"{a},{dsn}"), w.extract(f"{b},{dsn}")
        if x.index.equals(y.index) and x.values.tobytes() == y.values.tobytes():
            continue
        entry = {}
        if not x.index.equals(y.index):
            # compare the dates both hold; dates only one holds must be missing values (a WDM file can carry a
            # block of missing values past the last value written)
            entry["dates"] = [str(x.index[0]), str(x.index[-1]), len(x), str(y.index[0]), str(y.index[-1]), len(y)]
            both = x.index.intersection(y.index)
            extra = [x.drop(both), y.drop(both)]
            entry["extra_missing"] = all(bool(e.isna().all().all()) for e in extra)
            x, y = x.loc[both], y.loc[both]
        entry.update(values_diff(x.index, x.values[:, 0].astype(float), y.values[:, 0].astype(float)))
        out["differ"][dsn] = entry
    out["within_tolerance"] = within_tolerance(out)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("model", type=Path)
    ap.add_argument("--uci", action="append", required=True)
    ap.add_argument("--runs", nargs="+", default=["native", "daily"],
                    choices=["native", "step0", "daily", "hourly", "reads"])
    ap.add_argument("--years", type=int)
    ap.add_argument("--build", type=Path, default=ROOT / "build")
    ap.add_argument("--work", type=Path)
    ap.add_argument("--reference", help="a WDM file in the model folder to compare the native run's with")
    ap.add_argument("--keep", action="store_true", help="keep each run's folder")
    a = ap.parse_args(argv)
    model, build = a.model.resolve(), a.build.resolve()
    work = (a.work or ROOT / "work" / "real" / model.name).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    runs = ["native"] + [r for r in a.runs if r != "native"]

    # the model as run: a clone, with END moved for --years
    base = work / "model"
    clone(model, base)
    if a.years:
        for u in a.uci:
            cut_years(base / u, a.years)
    shutil.copy2(build / "hspfmsg.wdm", base / "hspfmsg.wdm")

    summary = {"model": str(model), "ucis": a.uci, "years": a.years, "build": str(build), "runs": {}}
    folders = {}
    for r in runs:
        print(f"{r} ...", flush=True)
        if r in ("native", "step0"):
            d = work / r
            clone(base, d)
            exe = build / ("stock" if r == "native" else "step") / f"hspf{EXE}"
            steps = [(run_native if r == "native" else run_step0)(exe, d, u) for u in a.uci]
        else:
            # each UCI runs in a folder HspfBmi copies from the one before: the first from the model, the next from
            # the first's run folder, so each reads what the one before wrote
            src, steps = base, []
            for k, u in enumerate(a.uci):
                d = work / f"{r}-{k + 1}"
                steps.append(run_bmi(build, src, u, d, STEPS[r], r == "reads"))
                if src != base:
                    shutil.rmtree(src)
                src = d
        folders[r] = d
        summary["runs"][r] = {"steps": steps}
        print(json.dumps(steps), flush=True)
        if any(s["rc"] != 0 for s in steps):
            print(f"{r}: HSPF failed; see {d}", file=sys.stderr)

    native = folders["native"]
    files = written(base, native)
    summary["files"] = files
    for r in runs[1:]:
        cmp = {f: compare(native / f, folders[r] / f) for f in files}
        summary["runs"][r]["compare"] = cmp
        diffs = {f: wdm_diff(native / f, folders[r] / f) for f, v in cmp.items()
                 if v == "differs" and f.lower().endswith(".wdm")}
        for f, d in diffs.items():
            if d["within_tolerance"]:
                cmp[f] = "within WDM tolerance"
        if diffs:
            summary["runs"][r]["wdm_differs"] = diffs
        print(r, json.dumps(cmp), flush=True)
    if a.reference:
        summary["reference"] = {f: wdm_diff(model / a.reference, native / f) for f in files if f == a.reference}

    (work / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    if not a.keep:
        for r, d in folders.items():
            shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(base, ignore_errors=True)
    print(f"wrote {work / 'summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
