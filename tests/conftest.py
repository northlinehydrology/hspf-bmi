"""Fixtures: HSPF built by tools/build_hspf.sh, and RESPEC's standard test models from its source.

Tests that run HSPF need the build ($HSPFBMI_BUILD, default build/ in this checkout): build/stock/hspf, the stepping
build build/step/hspf, build/hspfmsg.wdm, build/osvmap.json and the source with its tests in build/src. Without it
they are skipped. None of it is in this repository.

RESPEC's standard tests share one WDM file and each reads what earlier ones wrote, so TEST10, the model these tests
use, starts from the files TEST01, TEST02 and TEST03 leave, run with stock HSPF.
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
STOCK, STEP = BUILD / "stock" / "hspf", BUILD / "step" / "hspf"


def have_build() -> bool:
    return STOCK.is_file() and STEP.is_file() and (BUILD / "osvmap.json").is_file()


def run_stock(folder: Path, uci: str) -> None:
    # HSPF's batch program reads the UCI file's name from standard input
    p = subprocess.run([str(STOCK)], cwd=folder, input=uci + "\n", text=True, capture_output=True, timeout=600)
    assert p.returncode == 0, f"stock HSPF failed on {uci}: {p.stdout[-2000:]}"


@pytest.fixture(scope="session")
def prepared(tmp_path_factory) -> Path:
    """RESPEC's standard test inputs after TEST01-03, with HSPF's message file: the folder TEST10 runs in."""
    if not have_build():
        pytest.skip(f"no HSPF build in {BUILD} (tools/build_hspf.sh, or set HSPFBMI_BUILD)")
    base = next((BUILD / "src").glob("FORTRAN-*")) / "test" / "hspf" / "standard" / "Base"
    d = tmp_path_factory.mktemp("standard") / "model"
    d.mkdir()
    for f in base.iterdir():
        if f.suffix.upper() in (".UCI", ".WDM", ".DSS") or re.match(r"TEST\d\dDT\.", f.name, re.I):
            shutil.copy2(f, d / f.name)
    shutil.copy2(BUILD / "hspfmsg.wdm", d / "hspfmsg.wdm")
    for t in ("01", "02", "03"):
        run_stock(d, f"TEST{t}.UCI")
    for f in d.glob("test0[123].ech"):
        f.unlink()
    return d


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
