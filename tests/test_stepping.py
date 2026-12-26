"""The BMI's stepped run gives HSPF's unbroken run, on RESPEC's TEST10 (one PERLND, one IMPLND, five RCHRES; hourly
step; 1976).

Every file the unbroken stock run writes is compared with the stepped run's: the time series files byte for byte,
HSPF's printed reports and warnings page by page (HSPF prints a page as it finishes each inspan, so pages for
several operations can come out in another order). docs/feasibility.md has the same check over the other standard
tests, and why a few of them differ.
"""

from __future__ import annotations

import re
from datetime import datetime

import numpy as np
import pytest

from hspf_bmi import HspfBmi
from hspf_bmi.bmi import FLUXES, UNDEF, _word
from hspf_bmi.outputs import compare_file

SERIES = ("test10.d66", "test10.p94", "test10.p95")  # DISPLY and PLTGEN output: must be byte for byte


def written(prepared, native) -> list[str]:
    before = {p.name: p.read_bytes() for p in prepared.iterdir()}
    return sorted(p.name for p in native.iterdir()
                  if p.name != "error.fil" and before.get(p.name) != p.read_bytes())


def compare_run(prepared, native, run_dir) -> dict[str, str]:
    files = written(prepared, native)
    assert set(SERIES) <= set(files)
    return {f: compare_file(native / f, run_dir / f) for f in files}


def run_bmi(cfg, each_pause=None) -> HspfBmi:
    m = HspfBmi()
    m.initialize(str(cfg))
    try:
        while m.get_current_time() < m.get_end_time():
            if each_pause:
                each_pause(m)
            m.update()
    finally:
        m.finalize()
    return m


@pytest.mark.parametrize("step", [86400, 3600])
def test_stepped_run_matches_the_unbroken_run(prepared, native10, config, tmp_path, step):
    run_bmi(config(time_step=step))
    result = compare_run(prepared, native10, tmp_path / "run")
    for f in SERIES:
        assert result[f] == "identical", f
    assert set(result.values()) <= {"identical", "reordered"}, result


def test_setting_values_back_leaves_the_run_unchanged(prepared, native10, config, tmp_path):
    """Get every input and set it back at every pause: HSPF's state, and so its results, stay bit for bit."""

    def round_trip(m):
        for name in m.get_input_var_names():
            v = np.empty(m.get_grid_size(m.get_var_grid(name)))
            m.set_value(name, m.get_value(name, v))

    run_bmi(config(), round_trip)
    result = compare_run(prepared, native10, tmp_path / "run")
    assert set(result.values()) <= {"identical", "reordered"}, result


def test_a_set_value_reaches_hspf(config, tmp_path):
    """Doubling the lower zone's storage on day 100 is what HSPF computes from: the value is there after the
    set, the next day's lower zone is still far wetter than the unchanged run's, and the outlet reach's flow two
    months on is not the unchanged run's."""
    name, flow = "soil_layer~lower_water__depth", "channel_exit_water_x-section__volume_flow_rate"
    runs = {}
    for label, factor in (("base", 1.0), ("wet", 2.0)):
        m = HspfBmi()
        m.initialize(str(config(run_dir=(tmp_path / f"run-{label}").as_posix())))
        m.update_until(100 * 86400)
        lz = m.get_value(name, np.empty(1))
        m.set_value(name, lz * factor)
        assert m.get_value(name, np.empty(1))[0] == pytest.approx(lz[0] * factor)
        m.update()
        lz1 = m.get_value(name, np.empty(1))[0]
        m.update_until(160 * 86400)
        q = m.get_value(flow, np.empty(5))[-1]
        m.finalize()
        runs[label] = (lz1, q)
    assert runs["wet"][0] > runs["base"][0] * 1.5
    assert runs["wet"][1] != runs["base"][1]


def _printed_pwater(out_text: str) -> dict[int, dict[str, float]]:
    """PERLND 1's monthly PWATER states as HSPF printed them, month -> {name: inches}."""
    months = {}
    for page in re.split(r"\n(?=1\n)", out_text):
        head = re.search(r"PERVIOUS LAND SEGMENT NO\.\s+1\s.*REPORT FOR MONTH 1976/\s*(\d+)", page)
        if not head or "*** PWATER ***" not in page:
            continue
        lines = page[page.index("*** PWATER ***"):].splitlines()
        i = next(k for k, ln in enumerate(lines) if ln.strip().startswith("STATE VARIABLES"))
        names, values = lines[i].split()[2:], lines[i + 2].split()
        months[int(head[1])] = dict(zip(names, map(float, values)))
    return months


def test_values_are_hspfs_own(native10, config):
    """PERLND 1's stores at each month's end, in inches, are what HSPF printed for that month (to its three
    decimals)."""
    printed = _printed_pwater((native10 / "test10.out").read_text(errors="replace"))
    assert len(printed) == 12
    names = {"CEPS": "land_vegetation_canopy_water__depth", "UZS": "soil_layer~upper_water__depth",
             "LZS": "soil_layer~lower_water__depth", "AGWS": "groundwater_layer~active_water__depth",
             "SURS": "land~pervious_surface_water__depth", "IFWS": "soil_interflow_water__depth"}
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        for month in range(1, 13):
            end = datetime(1976 + month // 12, month % 12 + 1, 1)
            m.update_until((end - datetime(1976, 1, 1)).total_seconds())
            for hspf_name, name in names.items():
                inches = m.get_value(name, np.empty(1))[0] / 0.0254
                assert inches == pytest.approx(printed[month][hspf_name], abs=0.0005 + 1e-9), (month, hspf_name)
    finally:
        m.finalize()


def _printed_reach(out_text: str, reach: int) -> dict[int, dict[str, float]]:
    """A reach's month-end HYDR states as HSPF printed them, month -> {VOL: ac-ft, DEP: ft, RO: ft3/s}."""
    months = {}
    for page in re.split(r"\n(?=1\n)", out_text):
        head = re.search(rf"REACH/MIXED-RESERVOIR NO\.\s+{reach}\s.*REPORT FOR MONTH 1976/\s*(\d+)", page)
        if not head or "*** HYDR ***" not in page:
            continue
        lines = page[page.index("*** HYDR ***"):].splitlines()
        i = next(k for k, ln in enumerate(lines) if ln.strip().startswith("STATE VARIABLES"))
        states = dict(zip(lines[i].split()[2:], map(float, lines[i + 2].split())))
        j = next(k for k, ln in enumerate(lines) if ln.split()[-1:] == ["OUTFLOW"] and k > i)
        out = dict(zip(lines[j].split(), map(float, lines[j + 2].split())))
        months[int(head[1])] = {"VOL": states["VOL"], "DEP": states["DEP"], "RO": out["OUTFLOW"]}
    return months


def test_reach_values_are_hspfs_own(native10, config):
    """Reach 5's volume, depth and outflow at each month's end, turned back into HSPF's English units, are what HSPF
    printed for that month (to its three significant figures)."""
    printed = _printed_reach((native10 / "test10.out").read_text(errors="replace"), 5)
    assert len(printed) == 12
    acft, ft, cfs = 43560 * 0.3048**3, 0.3048, 0.3048**3
    names = {"VOL": ("channel_water__volume", acft), "DEP": ("channel_water__depth", ft),
             "RO": ("channel_exit_water_x-section__step-end_volume_flow_rate", cfs)}
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        assert m.object_ids(2)[-1] == 5
        for month in range(1, 13):
            end = datetime(1976 + month // 12, month % 12 + 1, 1)
            m.update_until((end - datetime(1976, 1, 1)).total_seconds())
            for hspf_name, (name, unit) in names.items():
                value = m.get_value(name, np.empty(5))[-1] / unit
                assert value == pytest.approx(printed[month][hspf_name], rel=0.0051), (month, hspf_name)
    finally:
        m.finalize()


def test_fluxes_are_nan_before_the_first_step(config):
    """At time 0 HSPF has computed no step: fluxes are NaN, stores are HSPF's initial values."""
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        assert np.isnan(m.get_value("channel_exit_water_x-section__volume_flow_rate", np.empty(5))).all()
        assert np.isnan(m.get_value("land~pervious_surface_water__runoff_volume_flux", np.empty(1))).all()
        assert np.isfinite(m.get_value("channel_water__volume", np.empty(5))).all()
        assert np.isfinite(m.get_value("soil_layer~lower_water__depth", np.empty(1))).all()
        m.update()
        assert np.isfinite(m.get_value("channel_exit_water_x-section__volume_flow_rate", np.empty(5))).all()
    finally:
        m.finalize()


def test_update_until_refuses_a_time_inside_a_step_before_running(config):
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        with pytest.raises(ValueError, match="not at the end of an update"):
            m.update_until(1.5 * 86400)
        assert m.get_current_time() == 0.0
        m.update_until(2 * 86400)
        assert m.get_current_time() == 2 * 86400
    finally:
        m.finalize()


def test_value_pointers_are_read_only_and_current(config):
    """get_value_ptr gives the values at each pause; writing through it is refused (HSPF's state is in its own
    process), so a value can only be set with set_value."""
    name = "channel_water__volume"
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        ptr = m.get_value_ptr(name)
        with pytest.raises(ValueError):
            ptr[0] = 1.0
        for _ in range(3):
            m.update()
            assert np.array_equal(ptr, m.get_value(name, np.empty(5)))
    finally:
        m.finalize()


def test_every_value_is_its_osv_words(config):
    """Every variable is what its words in HSPF's OSV give, read one word at a time with getz, apart from the state
    dump the BMI decodes: a layered store's words summed, in SI by the variable's factor, and NaN where its section
    is off, where HSPF's value is undefined (-1.0E30) and for a flux before the first step. Checked bit for bit at
    every day's end of ten days stepped hourly, with the variables read in a new order at each check, since the BMI
    decodes each one only when it is asked for."""

    def from_words(m, var, i, at_start):
        if not var.active[i] or (at_start and var.spec.kind in FLUXES):
            return np.nan
        # a meteorological input's word is the one its operation reads it into
        info = m._osv[var.spec.optype][var.words[i] if var.spec.pick else var.spec.word]
        w, op = _word(var.spec, info), var.ops[i]
        if info["type"] == "DOUBLE PRECISION":
            x = np.array([m._engine.get_word(*op.address(w + k)) for k in range(2)], "<u4").view("<f8")
        else:
            x = np.array([m._engine.get_word(*op.address(w + k)) for k in range(var.spec.layers)], "<u4")
            x = x.view("<f4").astype(np.float64)
        return np.nan if (x <= UNDEF).any() else float(x.sum()) * var.factor[i] + var.offset

    m = HspfBmi()
    m.initialize(str(config(time_step=3600)))
    rng = np.random.default_rng(0)
    try:
        names = m.get_output_var_names()
        for hour in range(241):
            if hour % 24 == 0:
                for name in rng.permutation(names):
                    var = m._vars[name]
                    got = m.get_value(name, np.empty(var.value.size))
                    want = [from_words(m, var, i, hour == 0) for i in range(var.value.size)]
                    assert np.array_equal(got, want, equal_nan=True), (hour, name)
            m.update()
    finally:
        m.finalize()


def test_values_set_are_written_exactly(config):
    """A value set reaches HSPF's OSV bit for bit in HSPF's own type: a REAL store and RCHRES's DOUBLE PRECISION
    volume, read back from HSPF before it goes on."""
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        m.update_until(10 * 86400)
        for name, i in (("soil_layer~lower_water__depth", 0), ("channel_water__volume", 3)):
            var = m._vars[name]
            info = m._osv[var.spec.optype][var.spec.word]
            new = m.get_value(name, np.empty(var.value.size))
            new[i] *= 1.37
            m.set_value(name, new)
            m._write()
            op = var.ops[i]
            words = [m._engine.get_word(*op.address(info["word"] + k)) for k in range(2)]
            native = new[i] / var.factor[i]
            if info["type"] == "DOUBLE PRECISION":
                assert np.array(words, "<u4").view("<f8")[0] == native, name
            else:
                assert np.array(words[:1], "<u4").view("<f4")[0] == np.float32(native), name
    finally:
        m.finalize()


def test_writing_every_store_back_leaves_the_run_unchanged(prepared, native10, config, tmp_path):
    """At every pause, every settable store of every operation is read from HSPF and written back with setz, the
    write path a changed value takes (set_value skips a value that hasn't changed): HSPF's results stay as the
    unbroken run's."""

    def write_back(m):
        for name in m.get_input_var_names():
            var = m._vars[name]
            info = m._osv[var.spec.optype][var.spec.word]
            n = 2 if info["type"] == "DOUBLE PRECISION" else 1
            for op in var.ops:
                for k in range(n):
                    addr = op.address(info["word"] + k)
                    m._engine.set_word(*addr, m._engine.get_word(*addr))

    run_bmi(config(), write_back)
    result = compare_run(prepared, native10, tmp_path / "run")
    assert set(result.values()) <= {"identical", "reordered"}, result


def test_values_and_indices_hspf_cannot_take_are_refused(config):
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        lz = "soil_layer~lower_water__depth"  # a REAL in HSPF's OSV
        n = m.get_grid_size(m.get_var_grid(lz))
        before = m.get_value(lz, np.empty(n))
        for bad in (np.inf, -np.inf, 1e40):
            with pytest.raises(ValueError, match="finite"):
                m.set_value_at_indices(lz, [0], [bad])
        for inds in ([-1], [n], [0.0], [True]):
            with pytest.raises(IndexError, match=f"whole numbers from 0 to {n - 1}"):
                m.set_value_at_indices(lz, inds, [0.1])
        with pytest.raises(IndexError, match="more than once"):
            m.set_value_at_indices(lz, [0, 0], [0.1, 0.2])
        vol = "channel_water__volume"  # one value is not spread over TEST10's five reaches
        with pytest.raises(ValueError, match="5 indices and 1 values"):
            m.set_value(vol, np.array([1000.0]))
        np.testing.assert_array_equal(m.get_value(lz, np.empty(n)), before)  # nothing refused was kept
    finally:
        m.finalize()


def test_a_build_from_an_older_hspf_bmi_is_refused(config, tmp_path):
    # 0.1.x builds have no format in osvmap.json; their map lacks the water quality words
    import json
    import shutil

    from conftest import BUILD
    from hspf_bmi.engine import HspfError

    old = tmp_path / "old-build"
    (old / "step").mkdir(parents=True)
    (old / "step" / "hspf").write_bytes(b"")  # refused before it runs
    osv = json.loads((BUILD / "osvmap.json").read_text())
    del osv["format"]
    (old / "osvmap.json").write_text(json.dumps(osv))
    shutil.copy2(BUILD / "hspfmsg.wdm", old / "hspfmsg.wdm")
    m = HspfBmi()
    with pytest.raises(HspfError, match=r"older hspf-bmi \(format 1, not 5\): run `hspf-bmi build` again"):
        m.initialize(str(config(hspf=(old / "step" / "hspf").as_posix())))
