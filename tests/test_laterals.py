"""PERLND lateral inflows that can be set: an EXT SOURCES entry from a WDM file into a pervious segment's EXTNL SURLI,
UZLI, IFWLI, LZLI or AGWLI, set through its time series instruction as a reach inflow is (test_inflows.py).

LATR10 is TEST10 with a tenth of its hourly rain (WDM dataset 39) added to PERLND 1 as each of its five lateral
inflows; RESPEC's standard tests have none."""

from __future__ import annotations

import json

import numpy as np
import pytest

from conftest import with_entries
from hspf_bmi import HspfBmi
from hspf_bmi.bmi import LATERAL, LATERALS

Q = LATERAL.name
TEMPLATE = "WDM     39 PREC     ENGL           0.1SAME PERLND   1     EXTNL  {:<6}\n"
LATR10 = "".join(TEMPLATE.format(m) for m in LATERALS)
READ = {"SURLI": "land~pervious_surface_water~lateral~incoming__volume_flux",
        "UZLI": "soil_layer~upper_water~lateral~incoming__volume_flux",
        "IFWLI": "soil_interflow_water~lateral~incoming__volume_flux",
        "LZLI": "soil_layer~lower_water~lateral~incoming__volume_flux",
        "AGWLI": "groundwater_layer~active_water~lateral~incoming__volume_flux"}
AGWS = "groundwater_layer~active_water__depth"
INCH_PER_HOUR = 0.0254 / 3600  # m s-1


def start(config, tmp_path, name: str = "LATR10", entries: str = LATR10, step: int = 3600) -> HspfBmi:
    config()  # the model folder
    uci = with_entries(tmp_path / "model", name, entries)
    m = HspfBmi()
    m.initialize(str(config(uci=uci.as_posix(), time_step=step)))
    return m


def get(m: HspfBmi, name: str) -> np.ndarray:
    return m.get_value(name, np.empty(m.get_grid_size(m.get_var_grid(name))))


def lateral(m: HspfBmi) -> dict[str, float]:
    """PERLND 1's five lateral inflows as HSPF read them over its last step, m s-1."""
    return {k: float(get(m, n)[0]) for k, n in READ.items()}


def f4_close(a: float, b: float) -> bool:
    """HSPF holds a lateral inflow as a REAL in inches per interval."""
    return abs(a - b) <= 2**-22 * max(abs(a), abs(b))


@pytest.fixture
def latr(config, tmp_path):
    m = start(config, tmp_path)
    yield m
    m.finalize()


def test_laterals_are_found(latr, config):
    assert latr.laterals() == [{"perlnd": 1, "into": m, "volume": "WDM1", "dataset": 39, "member": "PREC"}
                               for m in LATERALS]
    grid = latr.get_var_grid(Q)
    assert grid == 3 and latr.object_ids(grid) == [1] * 5 and latr.get_grid_size(grid) == 5
    assert Q in latr.get_input_var_names() and Q in latr.get_output_var_names()
    assert latr.get_var_units(Q) == "m s-1"
    assert np.isnan(get(latr, Q)).all()  # each entry gives its dataset's values
    test = HspfBmi()
    test.initialize(str(config(time_step=3600)))
    try:
        assert Q not in test.get_output_var_names()  # TEST10 reads no lateral inflow
    finally:
        test.finalize()


def test_a_lateral_set_is_what_hspf_reads_into_its_store(latr):
    for _ in range(24 * 40):  # into February, past rain
        latr.update()
    rain = lateral(latr)
    assert len(set(rain.values())) == 1  # each a tenth of the same rain
    v = 0.02 * INCH_PER_HOUR
    latr.set_value(Q, np.array([np.nan, np.nan, np.nan, np.nan, v]))  # AGWLI
    np.testing.assert_array_equal(get(latr, Q), [np.nan] * 4 + [v])
    for _ in range(48):
        before = get(latr, AGWS)[0]
        latr.update()
        now = lateral(latr)
        assert f4_close(now["AGWLI"], v)
        assert now["SURLI"] == now["UZLI"] == now["IFWLI"] == now["LZLI"]  # still the rain's tenth
        assert get(latr, AGWS)[0] != before or v == 0
    latr.set_value(Q, np.full(5, np.nan))  # the dataset back
    for _ in range(24):
        latr.update()
        assert len(set(lateral(latr).values())) == 1


def test_every_member_can_be_set(latr):
    values = np.array([0.01, 0.02, 0.03, 0.04, 0.05]) * INCH_PER_HOUR
    latr.set_value(Q, values)
    for _ in range(6):
        latr.update()
        now = lateral(latr)
        assert all(f4_close(now[m], x) for m, x in zip(LATERALS, values)), now


def test_a_lateral_holds_through_a_daily_window(config, tmp_path):
    m = start(config, tmp_path, step=86400)
    try:
        v = 0.03 * INCH_PER_HOUR
        m.set_value(Q, np.array([v, np.nan, np.nan, np.nan, np.nan]))
        for _ in range(3):
            m.update()
            assert f4_close(lateral(m)["SURLI"], v)  # HSPF's last hourly step in the day read it
    finally:
        m.finalize()


def test_laterals_hspf_cannot_take_are_refused(latr):
    with pytest.raises(ValueError, match="negative"):
        latr.set_value(Q, np.array([-1e-8, 0, 0, 0, 0]))
    for bad in (np.inf, 1e40):
        with pytest.raises(ValueError, match="finite"):
            latr.set_value(Q, np.array([bad, 0, 0, 0, 0]))
    latr.update()
    assert np.isnan(get(latr, Q)).all()  # nothing refused was kept


def test_two_entries_from_one_dataset_into_one_member_are_refused(config, tmp_path):
    # HSPF keeps the names of only the last such entry, so the entry to be set can't be told from the other
    real, zero = TEMPLATE.format("AGWLI"), TEMPLATE.format("AGWLI").replace("    0.1SAME", "    0.0SAME")
    for name, entries in (("ZEROLAST", real + zero), ("ZEROFIRST", zero + real)):
        with pytest.raises(ValueError, match="PERLND 1 reads WDM1 dataset 39 into EXTNL AGWLI in more than one"):
            start(config, tmp_path, name, entries)


def test_a_saved_run_with_a_lateral_loads(config, tmp_path):
    """Saved after a lateral inflow is set and loaded: the value is held and the run carries on as the saved one
    did. A state that holds another number of lateral inflows is refused, and one hspf-bmi 0.4.0 saved, which has
    none, loads with each as the UCI gives it."""
    v = np.array([np.nan, np.nan, 0.02, np.nan, np.nan]) * INCH_PER_HOUR
    a = start(config, tmp_path)
    for _ in range(24 * 40):
        a.update()
    a.set_value(Q, v)
    for _ in range(24):
        a.update()
    a.save_state(tmp_path / "state")
    names = [n for n in a.get_output_var_names() if a.get_var_grid(n) == 0]
    after = []
    for _ in range(24):
        a.update()
        after.append({n: get(a, n) for n in names})
    a.finalize()
    b = start(config, tmp_path)
    try:
        b.load_state(tmp_path / "state")
        np.testing.assert_array_equal(get(b, Q), v)
        for row in after:
            b.update()
            for n in names:
                np.testing.assert_array_equal(get(b, n), row[n], err_msg=n)
    finally:
        b.finalize()
    saved = tmp_path / "state" / "state.json"
    state = json.loads(saved.read_text())
    state["laterals"] = state["laterals"][:2]
    saved.write_text(json.dumps(state, indent=1) + "\n")
    c = start(config, tmp_path)
    try:
        with pytest.raises(ValueError, match="holds 2 lateral inflows that can be set, and this model has 5"):
            c.load_state(tmp_path / "state")
    finally:
        c.finalize()
    del state["laterals"]
    saved.write_text(json.dumps(state, indent=1) + "\n")
    d = start(config, tmp_path)
    try:
        d.load_state(tmp_path / "state")
        assert np.isnan(get(d, Q)).all()
    finally:
        d.finalize()
