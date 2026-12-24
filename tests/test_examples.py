"""The examples run."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import BUILD, STEP, need_build

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").glob("*.py"))


@pytest.mark.skipif(not EXAMPLES, reason="needs the source checkout's examples")
@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.name)
def test_example_runs(example):
    need_build()
    env = dict(os.environ, HSPFBMI_HSPF=str(STEP))
    p = subprocess.run([sys.executable, str(example)], env=env, capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-3000:]
    assert p.stdout.strip(), "the example printed nothing"
