"""Unit conversion: HSPF's internal units to SI, exactly, for every kind, English and metric, and any time step. The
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


TON = 907.18474  # kg per short ton, exactly
ACRE = 4046.8564224  # m2, exactly
KCAL = 4186.8  # J, the International Table calorie
BTU = 1055.05585262  # J, the International Table BTU
POUND = 0.45359237  # kg, exactly


@pytest.mark.parametrize("delt", [1, 15, 60, 1440])
def test_temperatures_land_sediment_heat_fluxes_and_concentrations_are_the_same_in_both_unit_systems(delt):
    """Degrees C, short tons per acre, kcal/m2 per interval and mg/l in both unit systems (HPERTMP, HPERSED, HIMPSLD,
    HTRCH's QTOTAL to QBED, RCHRES concentrations)."""
    for uunits in (1, 2):
        assert _factor("temperature", uunits, delt) == 1.0
        assert _factor("areal_mass", uunits, delt) == pytest.approx(TON / ACRE, rel=1e-15)
        assert _factor("areal_mass_rate", uunits, delt) == pytest.approx(TON / ACRE / (delt * 60), rel=1e-15)
        assert _factor("energy_flux", uunits, delt) == pytest.approx(KCAL / (delt * 60), rel=1e-15)
        assert _factor("concentration", uunits, delt) == 1.0e-3


@pytest.mark.parametrize("delt", [1, 60, 1440])
def test_reach_heat_and_mass_follow_uunits(delt):
    """Heat is degrees C times volume, and mass mg/l times volume: ft3 in English units, m3 in metric (HRCHHTR,
    HRCHSED, HRCHOXR, HRCHNUT). Water holds 1000 kcal per degree C per m3."""
    for uunits, vol in ((1, FOOT**3), (2, 1.0)):
        assert _factor("heat", uunits, delt) == pytest.approx(1000 * KCAL * vol, rel=1e-15)
        assert _factor("heat_rate", uunits, delt) == pytest.approx(1000 * KCAL * vol / (delt * 60), rel=1e-15)
        assert _factor("mass", uunits, delt) == pytest.approx(1.0e-3 * vol, rel=1e-15)
        assert _factor("mass_rate", uunits, delt) == pytest.approx(1.0e-3 * vol / (delt * 60), rel=1e-15)


def test_factors_agree_with_hspfs_own_print_factors():
    """HSPF prints its internal units with factors of its own, given to three to five figures in its source."""
    assert _factor("heat", 1, 60) / BTU == pytest.approx(112.37, rel=1e-4)  # BTU per deg C ft3 (HTPRT)
    assert _factor("heat", 2, 60) / KCAL == pytest.approx(1000.0, rel=1e-15)  # kcal per deg C m3 (HTPRT)
    assert _factor("energy_flux", 1, 1) * 60 / BTU * FOOT**2 == pytest.approx(0.369, rel=1e-3)  # BTU/ft2 per kcal/m2
    assert _factor("mass", 1, 60) / TON == pytest.approx(3.121e-8, rel=1e-3)  # tons per mg/l ft3 (HRCHSED)
    assert _factor("mass", 2, 60) / 1000 == pytest.approx(1.0e-6, rel=1e-12)  # tonnes per mg/l m3 (HRCHSED)
    assert _factor("mass", 1, 60) / POUND == pytest.approx(6.2428e-5, rel=1e-4)  # lb per mg/l ft3 (HRCH)
    assert _factor("mass", 2, 60) == pytest.approx(1.0e-3, rel=1e-15)  # kg per mg/l m3 (HRCH)
    assert _factor("areal_mass", 2, 60) * 10 == pytest.approx(2.241, rel=1e-3)  # tonnes/ha per ton/acre (HPERSED)


def test_every_kind_has_an_si_unit():
    assert UNITS == {"depth": "m", "depth_rate": "m s-1", "volume": "m3", "volume_rate": "m3 s-1", "length": "m",
                     "flow": "m3 s-1", "temperature": "degC", "heat": "J", "heat_rate": "W", "energy_flux": "W m-2",
                     "areal_mass": "kg m-2", "areal_mass_rate": "kg m-2 s-1", "concentration": "kg m-3",
                     "mass": "kg", "mass_rate": "kg s-1", "length_rate": "m s-1", "air_temperature": "degC",
                     "air_temperature_f": "degC", "mile_rate": "m s-1", "metre_rate": "m s-1",
                     "radiation": "W m-2", "tenths": "1"}
    for kind in UNITS:
        assert _factor(kind, 1, 60) > 0 and _factor(kind, 2, 60) > 0


MILE = 1609.344  # m, exactly (international mile)


@pytest.mark.parametrize("delt", [1, 15, 60, 1440])
def test_meteorological_inputs_follow_hspfs_time_series_tables(delt):
    """PERLND and IMPLND read precipitation and potential ET in inches, temperatures in deg F, wind in miles and
    solar radiation in langleys, per interval, in both unit systems; RCHRES reads precipitation and potential
    evaporation in ft (English) or m (metric), temperatures in deg C, wind in m and solar radiation in langleys per
    interval, and cloud cover in tenths (PERLNDTS.SEQ, IMPLNDTS.SEQ, RCHRESTS.SEQ)."""
    from hspf_bmi.bmi import _offset

    s, f, off = delt * 60, "air_temperature_f", _offset("air_temperature_f")
    for uunits in (1, 2):
        assert _factor("depth_rate", uunits, delt) == pytest.approx(INCH / s, rel=1e-15)
        assert _factor(f, uunits, delt) * 212 + off == pytest.approx(100)
        assert _factor(f, uunits, delt) * 32 + off == pytest.approx(0, abs=1e-12)
        assert _factor("air_temperature", uunits, delt) == 1.0 and _offset("air_temperature") == 0.0
        assert _factor("mile_rate", uunits, delt) == pytest.approx(MILE / s, rel=1e-15)
        assert _factor("metre_rate", uunits, delt) == pytest.approx(1 / s, rel=1e-15)
        assert _factor("radiation", uunits, delt) == pytest.approx(10 * KCAL / s, rel=1e-15)
        assert _factor("tenths", uunits, delt) == 0.1
    assert _factor("length_rate", 1, delt) == pytest.approx(FOOT / s, rel=1e-15)
    assert _factor("length_rate", 2, delt) == pytest.approx(1 / s, rel=1e-15)
    # a langley is 41840 J m-2 by definition; HSPF's 10 kcal/m2 is within 0.07% of it
    assert _factor("radiation", 1, 1) * 60 == pytest.approx(41840, rel=1e-3)
