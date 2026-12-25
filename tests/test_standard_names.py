"""Every BMI variable's CSDMS Standard Name, held to docs/standard-names.md and the pinned registry.

The names a model has depend on its operations, so the names the wrapper can return are taken from its own table
(bmi.SPECS), which is where initialize takes them from. One test also initializes TEST10 and skips without the
build (conftest.py).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from conftest import with_entries
from hspf_bmi.bmi import BOUNDARY, DEMAND, DIVERSION, LATERAL, SPECS, UNITS, HspfBmi

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "standard-names.md"
REGISTRY = Path(__file__).resolve().parent / "data" / "csdms_names.txt"
# CSDMS Standard Names grammar (csdms/standard_names_registry README; standard_names package)
CSN = re.compile(r"^[a-z]([a-zA-Z0-9~-]|_(?!_))*(__)[a-z0-9]([a-z0-9~-]|_(?!_))*[a-z0-9]$")


def _wrapper_names() -> dict[str, tuple[str, str]]:
    """Every name the wrapper can return -> (in/out, units)."""
    return {s.name: ("in, out" if s.settable else "out", UNITS[s.kind])
            for s in [*SPECS, BOUNDARY, DEMAND, DIVERSION, LATERAL]}


def _registry() -> set[str]:
    lines = REGISTRY.read_text(encoding="utf-8").splitlines()
    return {ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")}


def _table() -> dict[str, dict[str, str]]:
    if not DOC.exists():
        pytest.skip(f"no {DOC} beside the tests (a wheel's check runs them outside the source tree)")
    rows: dict[str, dict[str, str]] = {}
    head = None
    for ln in DOC.read_text(encoding="utf-8").splitlines():
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if head is None:
            head = cells
            continue
        if set(cells[0]) <= {"-", ":"}:
            continue
        row = dict(zip(head, (c.strip("`") for c in cells)))
        assert row["BMI name"] not in rows, f"{row['BMI name']} is listed twice"
        rows[row["BMI name"]] = row
    return rows


def test_names_follow_the_grammar():
    bad = [n for n in _wrapper_names() if not CSN.match(n)]
    assert not bad, f"not CSDMS Standard Names by the grammar: {bad}"


def test_names_are_unique():
    assert len({s.name for s in SPECS}) == len(SPECS)


def test_registry_is_the_pinned_one():
    reg = _registry()
    assert len(reg) == 3066
    assert "atmosphere_water__precipitation_leq-volume_flux" in reg


def test_table_lists_exactly_the_wrapper_names():
    table, names = _table(), _wrapper_names()
    assert sorted(set(names) - set(table)) == [], "names the wrapper returns that the table lacks"
    assert sorted(set(table) - set(names)) == [], "names in the table the wrapper doesn't return"
    for name, (direction, units) in names.items():
        assert table[name]["in/out"] == direction, name
        assert table[name]["units"] == units, name


def test_status_matches_the_registry():
    reg = _registry()
    for name, row in _table().items():
        assert row["status"] == ("registry" if name in reg else "new"), name
        close = row["closest registry name"]
        if row["status"] == "registry":
            assert close == "", f"{name} is on the registry; it needs no closest name"
        elif close:
            assert close in reg, f"{name}: {close} isn't on the registry"


def test_a_model_returns_names_in_the_table(config, tmp_path):
    """BOUND10 (TEST10 with reach inflows that can be set), initialized: its inputs and outputs are in the table, with
    their units and direction."""
    config()
    m = HspfBmi()
    m.initialize(str(config(uci=with_entries(tmp_path / "model", "BOUND10").as_posix())))
    try:
        table, inputs = _table(), set(m.get_input_var_names())
        assert inputs <= set(m.get_output_var_names())
        assert len(m.get_output_var_names()) == len(SPECS) + 1  # all three operation types, and the inflows
        for name in m.get_output_var_names():
            assert table[name]["units"] == m.get_var_units(name), name
            assert table[name]["in/out"] == ("in, out" if name in inputs else "out"), name
    finally:
        m.finalize()
