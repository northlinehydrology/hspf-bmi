"""Unit conversion: HSPF's internal units to SI, exactly, for English and metric RCHRES and any time step. The
printed-report tests (test_stepping.py, test_standard_models.py) check that HSPF's internal units are the ones
assumed here."""

from __future__ import annotations

import pytest

from hspf_bmi.bmi import SPECS, UNITS, _factor

INCH = 0.0254  # m, exactly (international inch)
FOOT = 0.3048  # m, exactly


@pytest.mark.parametrize("delt", [1, 15, 60, 1440])
def test_land_water_is_inches_in_both_unit_systems(delt):
    """PERLND and IMPLND keep water in inches whatever UUNITS says (HPERWAT, HIMPWAT)."""
    for uunits in (1, 2):
        assert _factor("depth", uunits, delt) == INCH
        assert _factor("depth_rate", uunits, delt) == pytest.approx(INCH / (delt * 60), rel=1e-15)


@pytest.mark.parametrize("delt", [1, 60, 1440])
def test_reach_water_follows_uunits(delt):
    """RCHRES keeps ft3, ft and ft3/s in English units (UUNITS 1) and m3, m and m3/s in metric (2) (HRCHHYD)."""
    assert _factor("volume", 1, delt) == pytest.approx(FOOT**3, rel=1e-15)
    assert _factor("length", 1, delt) == FOOT
    assert _factor("flow", 1, delt) == pytest.approx(FOOT**3, rel=1e-15)
    assert _factor("volume_rate", 1, delt) == pytest.approx(FOOT**3 / (delt * 60), rel=1e-15)
    for kind in ("volume", "length", "flow"):
        assert _factor(kind, 2, delt) == 1.0
    assert _factor("volume_rate", 2, delt) == pytest.approx(1 / (delt * 60), rel=1e-15)


def test_water_variables_have_si_units():
    si = {"depth": "m", "depth_rate": "m s-1", "volume": "m3", "volume_rate": "m3 s-1", "length": "m",
          "flow": "m3 s-1"}
    assert {k: UNITS[k] for k in si} == si
    assert {s.kind for s in SPECS} <= set(UNITS)
