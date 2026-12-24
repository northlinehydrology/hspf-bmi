"""The version is the same everywhere it is written, and the README and changelog say it."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import hspf_bmi

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "pyproject.toml").exists(), reason="needs the source checkout")


def test_versions_agree():
    v = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    assert hspf_bmi.__version__ == v
    cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert re.search(rf"^version: {re.escape(v)}$", cff, re.M), "CITATION.cff's version"
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## {re.escape(v)} ", changelog, re.M), "a CHANGELOG section for this version"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.search(rf"\*\*Status:\*\* {re.escape(v)}\b", readme), "the README's status line names this version"


def test_build_format_agrees():
    # the build writes tools/osvmap.py's FORMAT into osvmap.json; HspfBmi refuses a build without the same number
    from hspf_bmi.bmi import BUILD_FORMAT

    m = re.search(r"^FORMAT = (\d+)$", (ROOT / "tools" / "osvmap.py").read_text(), re.M)
    assert m and int(m.group(1)) == BUILD_FORMAT
