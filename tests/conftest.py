"""Fixtures: HSPF built by tools/build_hspf.sh, and RESPEC's standard test models from its source.

Tests that run HSPF need the build ($HSPFBMI_BUILD, default build/ in this checkout; `hspf-bmi build` writes the
same layout to its own folder): build/stock/hspf, the stepping build build/step/hspf, build/hspfmsg.wdm,
build/osvmap.json and the source with its tests in build/src. Without it they are skipped, or fail with
HSPFBMI_REQUIRE=1. None of it is in this repository.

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
# RESPEC's standard tests in the order they run: each reads what the ones before it wrote to the shared WDM file
SEQUENCE = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "15"]


def have_build() -> bool:
    return STOCK.is_file() and STEP.is_file() and (BUILD / "osvmap.json").is_file()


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


def with_entries(folder: Path, name: str, entries: str = BOUND10_ENTRIES) -> Path:
    """TEST10 with ``entries`` added to its EXT SOURCES block, as ``name``.UCI in folder (its output files named
    after it)."""
    text = (folder / "TEST10.UCI").read_text()
    text = text.replace("END EXT SOURCES", entries + "END EXT SOURCES", 1).replace("test10.", f"{name.lower()}.")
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
    HSPF. Keyed by test number, "04" to "15"."""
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
