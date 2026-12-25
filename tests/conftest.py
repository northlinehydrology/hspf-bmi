"""Fixtures: HSPF built by tools/build_hspf.sh, and RESPEC's standard test models from its source.

Tests that run HSPF need the build ($HSPFBMI_BUILD, default build/ in this checkout; `hspf-bmi build` writes the
same layout to its own folder): build/stock/hspf, the stepping build build/step/hspf, build/hspfmsg.wdm,
build/osvmap.json and the source with its tests in build/src. Without it they are skipped, or fail with
HSPFBMI_REQUIRE=1. None of it is in this repository. TEST12 and TEST14, which write HEC-DSS files, run only with a
build made with HSPFBMI_DSS=1 (build/dssdump marks it).

RESPEC's standard tests share one WDM file and each reads what earlier ones wrote, so each test starts from the
files the tests before it leave, run with stock HSPF: TEST10, the model most tests use, from TEST01-03's.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = Path(os.environ.get("HSPFBMI_BUILD", ROOT / "build"))
EXE = ".exe" if os.name == "nt" else ""
STOCK, STEP = BUILD / "stock" / f"hspf{EXE}", BUILD / "step" / f"hspf{EXE}"
REQUIRE = os.environ.get("HSPFBMI_REQUIRE") == "1"  # CI: fail, not skip, without the build
DSSDUMP = BUILD / f"dssdump{EXE}"  # only in a build with HEC-DSS (HSPFBMI_DSS=1)
DSS = DSSDUMP.is_file()
# RESPEC's standard tests in the order they run: each reads what the ones before it wrote to the shared WDM file.
# TEST12 and TEST14 write HEC-DSS files, so they run only in a build with HEC-DSS.
SEQUENCE = [t for t in ("01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16")
            if DSS or t not in ("12", "14")]


def have_build() -> bool:
    return STOCK.is_file() and STEP.is_file() and (BUILD / "osvmap.json").is_file()


def dss_series(dss: Path, uci: Path) -> str:
    """The time series a DSS file holds under every pathname the UCI's PATHNAMES block names, over the UCI's start
    year, as build/dssdump prints them. heclib stamps the time of every write into a DSS file, so two runs that write
    the same values give different bytes and the same series."""
    lines = [ln.rstrip() for ln in uci.read_text(errors="replace").splitlines()]
    block = lines[lines.index("PATHNAMES") + 1: lines.index("END PATHNAMES")]
    paths = [ln[ln.index("/"):].rstrip() for ln in block if "/" in ln and not ln.lstrip().startswith("<")]
    year = int(re.search(r"^\s*START\s+(\d{4})", "\n".join(lines), re.M)[1])
    days = 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365
    out = []
    for path in paths:
        m = re.fullmatch(r"(\d+)(MIN|HOUR|DAY)", path.split("/")[5])
        count = days * 1440 // (int(m[1]) * {"MIN": 1, "HOUR": 60, "DAY": 1440}[m[2]]) if m else days
        p = subprocess.run([str(DSSDUMP), dss.name, f"01JAN{year}", "2400", str(count), path], cwd=dss.parent,
                           text=True, capture_output=True, timeout=120)
        assert p.returncode == 0, p.stderr
        out.append(p.stdout)
    return "".join(out)


def need_build() -> None:
    if not have_build():
        msg = f"no HSPF build in {BUILD} (hspf-bmi build or tools/build_hspf.sh, and set HSPFBMI_BUILD)"
        if REQUIRE:
            pytest.fail(msg)
        pytest.skip(msg)


def base_inputs(dest: Path) -> Path:
    """RESPEC's standard test inputs, with HSPF's message file, copied to dest.

    The UCIs name their data files in lower case (test.wdm) and the files are in upper case (TEST.WDM): written on
    Windows, which ignores case. So the data files are copied under the UCIs' names, for filesystems that keep case.
    """
    base = next((BUILD / "src").glob("FORTRAN-*")) / "test" / "hspf" / "standard" / "Base"
    dest.mkdir(parents=True)
    for f in base.iterdir():
        if f.suffix.upper() == ".UCI":
            shutil.copy2(f, dest / f.name)
        elif f.suffix.upper() in (".WDM", ".DSS") or re.match(r"TEST\d\dDT\.", f.name, re.I):
            shutil.copy2(f, dest / f.name.lower())
    shutil.copy2(BUILD / "hspfmsg.wdm", dest / "hspfmsg.wdm")
    return dest


# TEST10 with two EXT SOURCES entries into reach inflows, each with a factor of 0, so that as built they add nothing:
# reach inflows HspfBmi can set. WDM 39 (hourly) into reach 1, which HSPF moves from its one read of the dataset, and
# WDM 140 (daily, divided over the hours) into reach 4, which HSPF reads on its own
BOUND10_ENTRIES = ("WDM     39 PREC     ENGLZERO       0.0SAME RCHRES   1     INFLOW IVOL\n"
                   "WDM    140 CLND     ENGL           0.0DIV  RCHRES   4     INFLOW IVOL\n")


def with_entries(folder: Path, name: str, entries: str = BOUND10_ENTRIES, base: str = "TEST10") -> Path:
    """``base`` (TEST10) with ``entries`` added to its EXT SOURCES block, as ``name``.UCI in folder (its output files
    named after it)."""
    text = (folder / f"{base}.UCI").read_text()
    text = text.replace("END EXT SOURCES", entries + "END EXT SOURCES", 1).replace(f"{base.lower()}.",
                                                                                   f"{name.lower()}.")
    (folder / f"{name}.UCI").write_text(text)
    return folder / f"{name}.UCI"


def with_demand(folder: Path, name: str, entries: str = "", action: str = "", files: str = "demand10",
               flags: dict[int, str] | None = None) -> Path:
    """TEST10 with a second exit on reach 5 whose demand is OUTDGT(2), as ``name``.UCI, its output files named
    ``files``: GEN-INFO gives reach 5 two exits, and HYDR-PARM1 gives reach 5 a row of its own with ODGTFG 2 for
    exit 2 (column 51), and ``flags``, by the column a flag ends in, as HSPF reads them: ODFVFG at 28 to 40, ODGTFG
    at 48 to 60, FUNCT at 66 to 78. ``entries`` go into EXT SOURCES and ``action`` into a SPEC-ACTIONS block."""
    lines = (folder / "TEST10.UCI").read_text().replace("test10.", f"{files}.").split("\n")
    gen = next(i for i, ln in enumerate(lines) if ln.startswith("    5     LOWER KITTLE CREEK"))
    assert lines[gen][34] == "1"  # NEXITS
    lines[gen] = lines[gen][:34] + "2" + lines[gen][35:]
    parm = next(i for i, ln in enumerate(lines) if ln.startswith("    2    5      1  1  1    4"))
    row = list(("    5     " + lines[parm][10:]).ljust(78))
    for col, flag in {51: "2", **(flags or {})}.items():
        row[col - 1] = flag
    lines[parm:parm + 1] = ["    2    4" + lines[parm][10:], "".join(row).rstrip()]
    text = "\n".join(lines)
    if entries:
        text = text.replace("END EXT SOURCES", entries + "END EXT SOURCES", 1)
    if action:
        text = text.replace("\nEND RUN", f"\nSPEC-ACTIONS\n{action}\nEND SPEC-ACTIONS\nEND RUN", 1)
    (folder / f"{name}.UCI").write_text(text)
    return folder / f"{name}.UCI"


def run_stock(folder: Path, uci: str) -> None:
    # HSPF's batch program reads the UCI file's name from standard input
    p = subprocess.run([str(STOCK)], cwd=folder, input=uci + "\n", text=True, capture_output=True, timeout=600)
    assert p.returncode == 0, f"stock HSPF failed on {uci}: {p.stdout[-2000:]}"


@pytest.fixture(scope="session")
def prepared(tmp_path_factory) -> Path:
    """RESPEC's standard test inputs after TEST01-03, with HSPF's message file: the folder TEST10 runs in."""
    need_build()
    d = base_inputs(tmp_path_factory.mktemp("standard") / "model")
    for t in ("01", "02", "03"):
        run_stock(d, f"TEST{t}.UCI")
    for f in d.glob("test0[123].ech"):
        f.unlink()
    return d


@pytest.fixture(scope="session")
def standard_states(tmp_path_factory) -> dict[str, Path]:
    """The folder each standard test starts from: RESPEC's inputs after every test before it, run with stock
    HSPF. Keyed by test number, "04" to "16"."""
    need_build()
    root = tmp_path_factory.mktemp("states")
    state = base_inputs(root / "state")
    states = {}
    for t in SEQUENCE:
        if t not in ("01", "02", "03"):
            states[t] = root / f"before{t}"
            shutil.copytree(state, states[t])
        run_stock(state, f"TEST{t}.UCI")
    return states


@pytest.fixture(scope="session")
def native10(prepared, tmp_path_factory) -> Path:
    """TEST10 run unbroken by stock HSPF, in a copy of the prepared folder."""
    d = tmp_path_factory.mktemp("native") / "model"
    shutil.copytree(prepared, d)
    run_stock(d, "TEST10.UCI")
    return d


@pytest.fixture
def config(prepared, tmp_path):
    """config(**settings) -> a configuration file for TEST10 in a fresh copy of the prepared folder."""

    def make(**settings) -> Path:
        model = tmp_path / "model"
        if not model.exists():
            shutil.copytree(prepared, model)
        lines = {"uci": (model / "TEST10.UCI").as_posix(), "run_dir": (tmp_path / "run").as_posix(),
                 "hspf": STEP.as_posix(), **settings}
        cfg = tmp_path / "hspf.toml"
        cfg.write_text("".join(f"{k} = {v!r}\n".replace("'", '"') for k, v in lines.items()))
        return cfg

    return make
