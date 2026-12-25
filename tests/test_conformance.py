"""CSDMS's bmi-tester, every stage, on BOTH10 (TEST10 with reach inflows and an outflow demand that can be set;
tools/bmi_conformance.py), as a subprocess: bmi-tester runs pytest itself."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from conftest import need_build

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "bmi_conformance.py"


def test_bmi_tester_passes():
    need_build()
    if not TOOL.exists():
        pytest.skip(f"no {TOOL} beside the tests")
    pytest.importorskip("bmi_tester")
    p = subprocess.run([sys.executable, str(TOOL)], cwd=ROOT, capture_output=True, text=True, timeout=900)
    assert p.returncode == 0, p.stdout[-4000:] + p.stderr[-2000:]
