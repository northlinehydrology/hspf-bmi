"""Reach inflows the UCI reads from a WDM file, set through the BMI.

BOUND10 (tests/conftest.py) is TEST10 with two EXT SOURCES entries added into reach inflows, each with a factor of 0,
so as built they add nothing: WDM 39 (hourly) into reach 1, which HSPF moves from its one read of the dataset
(MOVROW), and WDM 140 (daily, divided over the hours) into reach 4, which HSPF reads on its own (GETWDM). It runs
hourly beside TEST10, so the difference between the two models' reach inflows (HSPF's IVOL, the inflow HYDR adds to
the reach) is what was set. BOUND10B has one entry into reach 5 whose factor cancels HSPF's unit conversion (1/43560,
ac-ft to ft3), so HSPF builds it with its transform off.
"""

from __future__ import annotations

import numpy as np
import pytest

from conftest import BOUND10_ENTRIES, with_entries
from hspf_bmi import HspfBmi
from hspf_bmi.bmi import BOUNDARY

# A = 43560 x 2.2957E-05 is within HSPF's 1E-5 of 1, so HSPF reads the dataset as it is (LTRNFG 0)
ENTRY5 = "WDM    140 CLND     ENGL    2.2957E-05DIV  RCHRES   5     INFLOW IVOL\n"
Q = BOUNDARY.name
IVOL = "channel_entrance_water_x-section__volume_flow_rate"


def start(config, tmp_path, name: str, entries: str, step: int = 3600) -> HspfBmi:
    """TEST10 with ``entries`` added to its EXT SOURCES, as ``name``.UCI, stepped hourly unless ``step`` says."""
    config()  # the model folder
    uci = with_entries(tmp_path / "model", name, entries)
    m = HspfBmi()
    m.initialize(str(config(uci=uci.as_posix(), time_step=step)))
    return m


def start_test10(config, step: int = 3600) -> HspfBmi:
    m = HspfBmi()
    m.initialize(str(config(time_step=step)))
    return m


def close(b: float, t: float, q: float) -> bool:
    """Whether reach inflows b and t differ by q: IVOL is single precision in HSPF, and so is the inflow it adds."""
    return abs((b - t) - q) <= 2**-22 * max(abs(b), q) + 2**-23 * q


@pytest.fixture
def pair(config, tmp_path):
    """BOUND10 and TEST10, each stepped hourly."""
    bound = start(config, tmp_path, "BOUND10", BOUND10_ENTRIES)
    test = start_test10(config)
    yield bound, test
    bound.finalize()
    test.finalize()


def values(m: HspfBmi, name: str) -> np.ndarray:
    return m.get_value(name, np.empty(m.get_grid_size(m.get_var_grid(name))))


def test_inflows_are_found(pair):
    bound, test = pair
    assert bound.boundaries() == [
        {"kind": "inflow", "reach": 1, "volume": "WDM1", "dataset": 39, "member": "PREC"},
        {"kind": "inflow", "reach": 4, "volume": "WDM1", "dataset": 140, "member": "CLND"}]
    grid = bound.get_var_grid(Q)
    assert grid == 3 and bound.object_ids(grid) == [1, 4] and bound.get_grid_size(grid) == 2
    assert Q in bound.get_input_var_names() and Q in bound.get_output_var_names()
    assert bound.get_var_units(Q) == "m3 s-1"
    assert np.isnan(values(bound, Q)).all()  # each entry gives its dataset's values
    assert Q not in test.get_output_var_names()  # TEST10 reads no reach inflow from a WDM file
    with pytest.raises(KeyError):
        test.get_grid_size(3)


def test_entries_left_alone_change_nothing(pair):
    bound, test = pair
    for _ in range(48):
        bound.update()
        test.update()
        for name in test.get_output_var_names():
            np.testing.assert_array_equal(values(bound, name), values(test, name), err_msg=name)


def test_inflow_set_is_what_hspf_adds_to_the_reach(pair):
    bound, test = pair
    reaches = test.object_ids(test.get_var_grid(IVOL))
    r1, r4 = reaches.index(1), reaches.index(4)
    upstream = [reaches.index(n) for n in (1, 2, 3)]  # of reach 4; reach 1 flows to 2 and 3, both to 4

    def step() -> np.ndarray:
        bound.update()
        test.update()
        return values(bound, IVOL), values(test, IVOL)

    for _ in range(24):
        step()
    bound.set_value(Q, np.array([np.nan, 0.75]))  # reach 4, from its own read of the daily dataset
    for _ in range(12):
        b, t = step()
        assert close(b[r4], t[r4], 0.75)
        np.testing.assert_array_equal(b[upstream], t[upstream])
    bound.set_value(Q, np.array([np.nan, np.nan]))  # the dataset back: nothing upstream of reach 4 has changed
    for _ in range(12):
        b, t = step()
        assert b[r4] == t[r4]
    bound.set_value(Q, np.array([2.5, np.nan]))  # reach 1, moved from the shared read of the hourly dataset
    np.testing.assert_array_equal(values(bound, Q), [2.5, np.nan])
    for _ in range(24):
        b, t = step()
        assert close(b[r1], t[r1], 2.5)


def test_an_entry_into_extnl_ivol_is_an_inflow(config, tmp_path):
    """TEST09 writes its reach inflows as EXTNL IVOL. HSPF's RCHRES EXTNL group lists IVOL as well as INFLOW does
    (RCHRESTS.SEQ), and the instruction writes the same row, so an entry written either way can be set."""
    config()  # the model folder
    entry = "WDM     39 PREC     ENGLZERO       0.0SAME RCHRES   4     EXTNL  IVOL\n"
    models = []
    for name, entries in (("EXTNL09", entry), ("PLAIN09", "")):
        uci = with_entries(tmp_path / "model", name, entries, base="TEST09")
        m = HspfBmi()
        m.initialize(str(config(uci=uci.as_posix(), time_step=3600, run_dir=(tmp_path / name).as_posix())))
        models.append(m)
    ext, plain = models
    try:
        assert ext.boundaries() == [{"kind": "inflow", "reach": 4, "volume": "WDM1", "dataset": 39, "member": "PREC"}]
        r4 = plain.object_ids(plain.get_var_grid(IVOL)).index(4)
        ext.set_value(Q, np.array([0.5]))
        for _ in range(6):
            ext.update()
            plain.update()
            b, t = values(ext, IVOL)[r4], values(plain, IVOL)[r4]
            assert abs((b - t) - 0.5) <= 2**-22 * max(abs(b), 0.5) + 2**-23 * 0.5
    finally:
        ext.finalize()
        plain.finalize()


def test_no_inflow_into_a_reach_with_hydr_off(config, tmp_path):
    """TEST09 with reach 4's HYDR off, its volume and outflow taken from reach 3 for ADCALC (HRCHUT.FOR, ADCALC): with
    nothing in the reach reading IVOL, HSPF builds no instruction for an entry into it, so there is no inflow to set."""
    config()  # the model folder
    entry = "WDM     39 PREC     ENGLZERO       0.0SAME RCHRES   4     INFLOW IVOL\n"

    def hydr_off(text: str) -> str:
        shown = "HYDR   ROVOL          12.1      "  # reach 4's outflow in the display and plot: reach 3's instead
        reps = [("    1    4    1\n  END ACTIVITY", "    1    3    1\n    4         0    1\n  END ACTIVITY"),
                (f"RCHRES   4 {shown}DISPLY", f"RCHRES   3 {shown}DISPLY"),
                (f"RCHRES   4 {shown}PLTGEN", f"RCHRES   3 {shown}PLTGEN"),
                ("END NETWORK", "RCHRES   3 HYDR   VOL             1.       RCHRES   4     HYDR   VOL\n"
                                "RCHRES   3 HYDR   O      1        1.       RCHRES   4     HYDR   O      1\n"
                                "END NETWORK")]
        for a, b in reps:
            assert text.count(a) == 1, a
            text = text.replace(a, b)
        return text

    uci = with_entries(tmp_path / "model", "HOFF09", entry, base="TEST09")
    uci.write_text(hydr_off(uci.read_text()))
    m = HspfBmi()
    m.initialize(str(config(uci=uci.as_posix(), time_step=3600)))
    try:
        assert m.boundaries() == [] and Q not in m.get_input_var_names()
        m.update()
        vol = values(m, "channel_water__volume")
        reaches = m.object_ids(m.get_var_grid("channel_water__volume"))
        assert np.isnan(vol[reaches.index(4)]) and np.isfinite(vol[reaches.index(3)])  # reach 4's HYDR is off
    finally:
        m.finalize()


def test_an_inflow_holds_through_a_daily_window(config, tmp_path):
    """Stepped daily, the hourly TEST10 runs 24 intervals in each update, and the inflow set is added in each: the
    reach inflow in a window's last interval differs from TEST10's by the value set."""
    bound = start(config, tmp_path, "BOUND10", BOUND10_ENTRIES, step=86400)
    test = start_test10(config, step=86400)
    try:
        reaches = test.object_ids(test.get_var_grid(IVOL))
        r1, r4 = reaches.index(1), reaches.index(4)
        upstream = [reaches.index(n) for n in (1, 2, 3)]
        bound.set_value(Q, np.array([np.nan, 0.75]))  # reach 4 first: nothing upstream of it changes
        for _ in range(3):
            bound.update()
            test.update()
            b, t = values(bound, IVOL), values(test, IVOL)
            assert close(b[r4], t[r4], 0.75)
            np.testing.assert_array_equal(b[upstream], t[upstream])
        bound.set_value(Q, np.array([2.5, np.nan]))  # then reach 1, which has no reach upstream
        for _ in range(3):
            bound.update()
            test.update()
            assert close(values(bound, IVOL)[r1], values(test, IVOL)[r1], 2.5)
    finally:
        bound.finalize()
        test.finalize()


def test_values_set_before_finalize_hold_to_the_end(config, tmp_path):
    """finalize writes what was set since the last update and lets HSPF run to its end: an inflow set just before
    finalize, with no update after it, changes what HSPF prints for the year."""
    printed = []
    for v in (np.nan, 0.75):
        m = start(config, tmp_path, "BOUND10", BOUND10_ENTRIES)
        m.update()
        m.set_value(Q, np.array([np.nan, v]))
        m.finalize()
        printed.append((m._run_dir / "bound10.out").read_text())
        with pytest.raises(RuntimeError, match="finalized"):
            m.update()
    assert printed[0] != printed[1]


def test_negative_inflow_is_refused(pair):
    bound, _ = pair
    with pytest.raises(ValueError, match="negative"):
        bound.set_value(Q, np.array([-1.0, 0.0]))
    bound.set_value(Q, np.array([0.0, np.nan]))
    bound.update()
    np.testing.assert_array_equal(values(bound, Q), [0.0, np.nan])


def test_two_entries_from_one_dataset_into_one_reach_are_refused(config, tmp_path):
    # HSPF keeps the names of only the last such entry, and the others write the same row: with a zero-factor entry
    # first, the one found would be the real inflow, and setting it would replace it
    real = "WDM     39 PREC     ENGLZERO     500.0SAME RCHRES   1     INFLOW IVOL\n"
    zero = "WDM     39 PREC     ENGLZERO       0.0SAME RCHRES   1     INFLOW IVOL\n"
    for name, entries in (("ZEROLAST", real + zero), ("ZEROFIRST", zero + real)):
        with pytest.raises(ValueError, match="RCHRES 1 reads WDM1 dataset 39 into INFLOW IVOL in more than one"):
            start(config, tmp_path, name, entries)


def test_setting_inflows_reads_no_state(pair, monkeypatch):
    # an inflow set and read back needs nothing from HSPF's state, so a loop that only sets inflows writes no dumps
    bound, _ = pair
    dumps = []
    for read in ("dump", "dump_flat", "gather"):  # every way the wrapper reads HSPF's state
        real = getattr(bound._engine, read)
        monkeypatch.setattr(bound._engine, read, lambda real=real: dumps.append(1) or real())
    for v in (0.5, 0.25, np.nan):
        bound.set_value(Q, np.array([v, 0.0]))
        bound.update()
        values(bound, Q)
    assert dumps == []
    values(bound, IVOL)
    assert len(dumps) == 1  # a variable from the OSV is read, once


def test_inflows_hspf_cannot_hold_are_refused(pair):
    # an infinite inflow, or one past HSPF's REAL range per interval, empties every reach below it without an error
    bound, _ = pair
    for bad in ([np.inf, np.nan], [1e40, np.nan]):
        with pytest.raises(ValueError, match="finite"):
            bound.set_value(Q, np.array(bad))
    with pytest.raises(ValueError, match="2 indices and 1 values"):  # one value is not spread over both
        bound.set_value(Q, np.array([0.5]))
    for inds in ([-1], [2], [0.9]):
        with pytest.raises(IndexError, match="whole numbers from 0 to 1"):
            bound.set_value_at_indices(Q, inds, [0.5])
    with pytest.raises(IndexError, match="more than once"):
        bound.set_value_at_indices(Q, [1, 1], [0.5, 0.6])
    bound.update()
    np.testing.assert_array_equal(values(bound, Q), [np.nan, np.nan])  # nothing refused was kept


def test_entry_without_a_transform(config, tmp_path):
    # the wrapper switches HSPF's transform on to set the inflow, and back off for NaN
    bound = start(config, tmp_path, "BOUND10B", ENTRY5)
    alone = start(config, tmp_path, "BOUND10B", ENTRY5)
    test = start_test10(config)
    r5 = test.object_ids(test.get_var_grid(IVOL)).index(5)
    try:
        for _ in range(24):
            for m in (bound, alone, test):
                m.update()
        bound.set_value(Q, np.array([0.4]))
        for _ in range(12):
            for m in (bound, alone, test):
                m.update()
            b, t = values(bound, IVOL)[r5], values(test, IVOL)[r5]
            assert abs((b - t) - 0.4) <= 2**-22 * max(abs(b), 0.4) + 2**-23 * 0.4  # the set inflow, not the dataset
        bound.set_value(Q, np.array([np.nan]))
        for _ in range(12):
            for m in (bound, alone, test):
                m.update()
            assert values(bound, IVOL)[r5] == values(alone, IVOL)[r5]  # the dataset's values again
    finally:
        for m in (bound, alone, test):
            m.finalize()
