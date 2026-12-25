"""Reach outflow demands, set through the BMI (docs/bmi.md, Reach outflow demands).

DEMAND10 is TEST10 with a second exit on reach 5 whose demand is the reach's OUTDGT(2): HYDR-PARM1 gives the exit
ODGTFG 2, and HYDR-INIT leaves OUTDGT(2) at 0, so as built nothing leaves through it. HSPF's own special actions can
set OUTDGT at a date. Stock HSPF running DEMAND10 with one that sets OUTDGT(2) to 20 ft3/s on 1976/06/01 is the
reference: HspfBmi setting the same demand at the pause before that date writes the same files. DEMAND10W takes
OUTDGT(2) from a WDM dataset through an EXT SOURCES entry with a factor of 0, so its demand is set through the entry's
time series instruction, as an inflow is, and gives the same run.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from conftest import BOUND10_ENTRIES, STEP, run_stock, with_demand, with_entries
from hspf_bmi import HspfBmi
from hspf_bmi.bmi import BOUNDARY, DEMAND, DIVERSION
from test_standard_models import R, S, compared

Q, TOOK = DEMAND.name, DIVERSION.name
FT3 = 0.3048**3  # m3 per ft3
DAY = 86400.0
JUNE_1 = 152 * DAY  # 1976/06/01 00:00, from START (1976 is a leap year)
OUTFLOW = "channel_exit_water_x-section__volume_flow_rate"
VOLUME = "channel_water__volume"
ENTRY = "WDM    140 CLND     ENGL           0.0SAME RCHRES   5     EXTNL  OUTDGT 2\n"
ACTION = "  RCHRES  5         1976/06/01         3  OUTDGT  2        1      20.0"


@pytest.fixture
def model(prepared, tmp_path) -> Path:
    folder = tmp_path / "model"
    shutil.copytree(prepared, folder)
    with_demand(folder, "DEMAND10")
    with_demand(folder, "DEMAND10W", entries=ENTRY)
    return folder


def start(model: Path, run_dir: Path, uci: str = "DEMAND10.UCI", step: float = 3600) -> HspfBmi:
    cfg = run_dir.with_name(run_dir.name + ".toml")
    cfg.write_text(f'uci = "{(model / uci).as_posix()}"\nrun_dir = "{run_dir.as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = {step}\n')
    m = HspfBmi()
    m.initialize(str(cfg))
    return m


def get(m: HspfBmi, name: str) -> np.ndarray:
    return m.get_value(name, np.empty(m.get_grid_size(m.get_var_grid(name))))


def reach5(m: HspfBmi, name: str) -> float:
    """``name``'s value for reach 5, on the RCHRES grid."""
    g = m.get_var_grid(name)
    x = m.get_grid_x(g, np.empty(m.get_grid_size(g)))
    return float(get(m, name)[list(x).index(5.0)])


def finish(m: HspfBmi) -> None:
    m.update_until(m.get_end_time())
    m.finalize()


def outputs(folder: Path) -> list[str]:
    """The files a DEMAND10 run writes: its own, named demand10, and the WDM file TEST10 writes to."""
    return sorted(p.name for p in folder.iterdir() if p.name.lower().startswith("demand10.")) + ["test.wdm"]


def test_demands_are_found(model, tmp_path):
    m = start(model, tmp_path / "osv")
    assert m.demands() == [{"reach": 5, "exit": 2, "outdgt": 2, "volume": None, "dataset": None, "member": None}]
    assert m.boundaries() == [] and BOUNDARY.name not in m.get_output_var_names()
    assert Q in m.get_input_var_names() and TOOK in m.get_output_var_names() and TOOK not in m.get_input_var_names()
    assert m.get_var_grid(Q) == m.get_var_grid(TOOK) == 3  # the first grid after RCHRES's: DEMAND10 has no inflows
    assert m.get_grid_size(3) == 1 and list(m.get_grid_x(3, np.empty(1))) == [5.0]
    assert m.get_var_units(Q) == m.get_var_units(TOOK) == "m3 s-1"
    assert np.isnan(get(m, Q)).all() and np.isnan(get(m, TOOK)).all()  # as built; no step computed yet
    m.update()
    assert get(m, TOOK)[0] == 0.0  # OUTDGT(2) is 0 as built
    m.finalize()
    w = start(model, tmp_path / "wdm", "DEMAND10W.UCI")
    assert w.demands() == [{"reach": 5, "exit": 2, "outdgt": 2, "volume": "WDM1", "dataset": 140, "member": "CLND"}]
    w.finalize()
    # with reach inflows too (BOUND10's): they keep grid 3, and the demands take grid 4
    with_demand(model, "BOTH10", entries=BOUND10_ENTRIES, files="both10")
    b = start(model, tmp_path / "both", "BOTH10.UCI")
    assert [x["reach"] for x in b.boundaries()] == [1, 4] and [x["reach"] for x in b.demands()] == [5]
    assert b.get_var_grid(BOUNDARY.name) == 3 and b.get_var_grid(Q) == b.get_var_grid(TOOK) == 4
    assert list(b.get_grid_x(4, np.empty(1))) == [5.0]
    b.update()
    assert get(b, TOOK)[0] == 0.0
    b.finalize()


def test_a_demand_set_writes_what_hspfs_special_action_writes(model, tmp_path):
    """OUTDGT(2) set to 20 ft3/s at the pause before 1976/06/01, against stock HSPF taking the same demand from a
    special action on that date: every file the same, the printout page by page (TEST10's own stepped run reorders
    its pages, tests/test_standard_models.py)."""
    native = tmp_path / "native"
    shutil.copytree(model, native)
    with_demand(native, "DEMAND10S", action=ACTION)
    run_stock(native, "DEMAND10S.UCI")
    plain = tmp_path / "plain"
    shutil.copytree(model, plain)
    run_stock(plain, "DEMAND10.UCI")
    files = [f for f in outputs(native) if not f.endswith(".ech")]  # the echo prints the special action
    assert compared(native, plain, files, native / "DEMAND10S.UCI")  # the special action changes the run

    m = start(model, tmp_path / "bmi")
    m.update_until(JUNE_1)
    m.set_value(Q, np.array([20 * FT3]))
    finish(m)
    assert compared(native, tmp_path / "bmi", files, native / "DEMAND10S.UCI") == {"demand10.out": R, "test.wdm": S}


def test_a_demand_through_its_entry_gives_the_same_run(model, tmp_path):
    """The same demand set through DEMAND10W's EXT SOURCES entry, whose dataset is read and multiplied by 0 as built:
    the run is DEMAND10's with the demand set in the reach's state, file for file."""
    for run, uci in (("osv", "DEMAND10.UCI"), ("wdm", "DEMAND10W.UCI")):
        m = start(model, tmp_path / run, uci)
        m.update_until(JUNE_1)
        m.set_value(Q, np.array([20 * FT3]))
        m.update_until(200 * DAY)
        m.set_value(Q, np.array([np.nan]))  # as built: 0, from HYDR-INIT or the entry's factor
        finish(m)
    files = [f for f in outputs(tmp_path / "osv") if not f.endswith(".ech")]  # the echo prints the entry
    assert compared(tmp_path / "osv", tmp_path / "wdm", files, model / "DEMAND10.UCI") == {"test.wdm": S}


def test_what_a_demand_took(model, tmp_path):
    """What a demand took is the water that left through its exit over the last step: the demand itself while the
    reach can meet it, less when it can't. HSPF then empties the reach and meets the exits' demands in order as far as
    its water goes (ROUTE, HRCHHYD.FOR)."""
    m = start(model, tmp_path / "bmi")
    m.update_until(JUNE_1)
    m.set_value(Q, np.array([0.1 * FT3]))
    took = []
    for _ in range(48):
        m.update()
        took.append(get(m, TOOK)[0])
        assert took[-1] <= reach5(m, OUTFLOW) * (1 + 1e-6)  # part of the reach's outflow
    # HSPF weights a step's outflow between its start and its end (KS), so the demand is met from the second step
    assert np.allclose(took[2:], 0.1 * FT3, rtol=1e-6)
    m.set_value(Q, np.array([1e5 * FT3]))  # far more than the reach holds
    for _ in range(3):
        m.update()
    assert reach5(m, VOLUME) == 0.0
    assert 0 < get(m, TOOK)[0] < 1e5 * FT3
    assert get(m, TOOK)[0] <= reach5(m, OUTFLOW) * (1 + 1e-6)
    m.finalize()


def test_nan_gives_the_demand_back(model, tmp_path):
    for uci in ("DEMAND10.UCI", "DEMAND10W.UCI"):
        m = start(model, tmp_path / uci.split(".")[0], uci)
        m.update_until(JUNE_1)
        m.set_value(Q, np.array([0.1 * FT3]))
        m.update_until(JUNE_1 + DAY)
        m.set_value(Q, np.array([np.nan]))
        m.update_until(JUNE_1 + 2 * DAY)
        assert np.isnan(get(m, Q)[0]) and get(m, TOOK)[0] == 0.0
        m.finalize()


def test_a_negative_demand_is_refused(model, tmp_path):
    m = start(model, tmp_path / "bmi")
    with pytest.raises(ValueError, match="cannot be negative"):
        m.set_value(Q, np.array([-1.0]))
    m.finalize()


@pytest.mark.parametrize("uci", ["DEMAND10.UCI", "DEMAND10W.UCI"])
def test_a_saved_run_with_a_demand_loads(model, tmp_path, uci):
    """Saved a day after a demand is set, in the reach's state or through its entry, and loaded: the demand is held,
    and the run carries on as the saved one did. A state that holds another number of demands is refused."""
    a = start(model, tmp_path / "a", uci)
    a.update_until(JUNE_1)
    a.set_value(Q, np.array([0.1 * FT3]))
    a.update_until(JUNE_1 + DAY)
    a.save_state(tmp_path / "state")
    finish(a)
    b = start(model, tmp_path / "b", uci)
    b.load_state(tmp_path / "state")
    assert get(b, Q)[0] == 0.1 * FT3
    finish(b)
    assert compared(tmp_path / "a", tmp_path / "b", outputs(tmp_path / "a"), model / uci) == {"test.wdm": S}
    saved = tmp_path / "state" / "state.json"
    saved.write_text(saved.read_text().replace('"demands": [', '"demands": [], "was": ['))
    c = start(model, tmp_path / "c", uci)
    with pytest.raises(ValueError, match="holds 0 reach outflow demands that can be set, and this model has 1"):
        c.load_state(tmp_path / "state")
    c.finalize()


def test_a_state_saved_by_030_loads(model, tmp_path):
    """hspf-bmi 0.3.0 found no demands, so a state it saved has none: it loads, with each demand as the UCI gives
    it, and the run carries on as the saved one did."""
    a = start(model, tmp_path / "a")
    a.update_until(JUNE_1)
    a.save_state(tmp_path / "state")
    finish(a)
    saved = tmp_path / "state" / "state.json"
    state = json.loads(saved.read_text())
    del state["demands"]
    saved.write_text(json.dumps(state, indent=1) + "\n")
    b = start(model, tmp_path / "b")
    b.load_state(tmp_path / "state")
    assert np.isnan(get(b, Q)).all()
    finish(b)
    assert compared(tmp_path / "a", tmp_path / "b", outputs(tmp_path / "a"), model / "DEMAND10.UCI") == {"test.wdm": S}


def test_demands_left_as_built(model, tmp_path):
    """Demands the wrapper leaves as built: OUTDGT(2) fed by two entries, which HSPF adds; OUTDGT(2) as the demand of
    both exits, each of which asks for all of it; and OUTDGT(2) combined with exit 2's volume demand by FUNCT 4, which
    makes it a target volume rather than a rate. Nor is an exit with no time-varying demand (ODGTFG 0), as TEST10's,
    a demand. FUNCT 3, the sum of the two, leaves OUTDGT(2) a rate, and a demand."""
    with_entries(model, "TWO10", ENTRY + ENTRY.replace(" 140 CLND", "  39 PREC"), base="DEMAND10")
    with_demand(model, "SHARED10", flags={48: "2"})
    with_demand(model, "TARGET10", flags={31: "4", 69: "4"})
    with_demand(model, "SUM10", flags={31: "4", 69: "3"})
    for uci in ("TWO10", "SHARED10", "TARGET10", "SUM10"):
        m = start(model, tmp_path / uci, f"{uci}.UCI")
        if uci == "SUM10":
            assert [b["outdgt"] for b in m.demands()] == [2]
        else:
            assert m.demands() == [] and Q not in m.get_output_var_names(), uci
            assert TOOK not in m.get_output_var_names(), uci
        m.finalize()
    t = start(model, tmp_path / "test10", "TEST10.UCI")
    assert TOOK not in t.get_output_var_names()
    t.finalize()
