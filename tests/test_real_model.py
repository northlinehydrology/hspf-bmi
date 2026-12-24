"""The Salinas Valley Watershed Model (USGS, 826 and 680 operations), one year of it, stock and through HspfBmi daily.

Runs when HSPFBMI_SALINAS names a folder with the model as docs/real-models.md describes (USVS.uci, LSVS.uci,
input/*.wdm and the published output/SVWM.wdm); skips otherwise. The model is not in this repository. Takes about a
minute and a half.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import BUILD, ROOT, need_build

MODEL = os.environ.get("HSPFBMI_SALINAS")


@pytest.mark.skipif(not MODEL, reason="HSPFBMI_SALINAS does not name the Salinas Valley model's folder")
def test_salinas_one_year(tmp_path):
    need_build()
    work = tmp_path / "salinas"
    p = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "check_real_model.py"), MODEL, "--uci", "USVS.uci",
                        "--uci", "LSVS.uci", "--years", "1", "--runs", "native", "daily", "--build", str(BUILD),
                        "--work", str(work)], capture_output=True, text=True, timeout=1200)
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]
    s = json.loads((work / "summary.json").read_text())
    assert all(step["rc"] == 0 for run in s["runs"].values() for step in run["steps"])
    assert [step["pauses"] for step in s["runs"]["daily"]["steps"]] == [366, 366]
    assert s["runs"]["daily"]["compare"] == {
        "output/LSVS.ech": "identical", "output/LSVS.hbn": "identical", "output/USVS.ech": "identical",
        "output/USVS.hbn": "identical", "output/SVWM.wdm": "within WDM tolerance"}
