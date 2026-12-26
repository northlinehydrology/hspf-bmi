"""Fluxes as means over the whole update (fluxes = "update"), on RESPEC's TEST10 (hourly).

With fluxes = "update" HSPF pauses at each of its own steps and the wrapper adds up each flux over the update's
steps. Each update's mean is checked against an hourly run with fluxes = "step": it is the sum of that run's hourly
values over the update's steps, added in step order, divided by the number of steps, bit for bit. HSPF runs in the
same inspans as the hourly run, so it writes the same files, byte for byte.
"""

from __future__ import annotations

import shutil

import numpy as np
import pytest

from hspf_bmi import HspfBmi
from hspf_bmi.bmi import SUMMED

HOUR, DAY = 3600, 86400


def short10(model, name: str, end: str = "1976/01/20 24:00") -> str:
    """TEST10 run from 1976/01/01 to ``end``, as ``name``.UCI in the model's folder: GLOBAL's START and END in
    the columns HSPF reads them from (11-30 and 36-55)."""
    text = (model / "TEST10.UCI").read_text()
    old = next(ln for ln in text.split("\n") if ln.startswith("  START"))
    new = "  START   " + "    1976/01/01 00:00" + "  END" + f"    {end}"
    (model / f"{name}.UCI").write_text(text.replace(old, new, 1).replace("test10.", f"{name.lower()}."))
    return (model / f"{name}.UCI").as_posix()


def summed_names(m: HspfBmi) -> list[str]:
    """The fluxes summed over an update: units alone don't tell them, since a reach's step-end outflow rate is m3 s-1
    too."""
    return [n for n in m.get_output_var_names() if m._vars[n].spec.kind in SUMMED]


def values(m: HspfBmi, names: list[str]) -> dict[str, np.ndarray]:
    return {n: m.get_value(n, np.empty(m.get_grid_size(m.get_var_grid(n)))).copy() for n in names}


def hourly(cfg) -> tuple[list[float], list[dict[str, np.ndarray]]]:
    """An hourly run with fluxes = "step": the time and every summed flux and every other output at each pause."""
    m = HspfBmi()
    m.initialize(str(cfg))
    times, vals = [], []
    try:
        names = list(m.get_output_var_names())
        while m.get_current_time() < m.get_end_time():
            m.update()
            times.append(m.get_current_time())
            vals.append(values(m, names))
    finally:
        m.finalize()
    return times, vals


@pytest.fixture
def reference(config, tmp_path):
    config()
    uci = short10(tmp_path / "model", "SHORT10")
    return hourly(config(uci=uci, time_step=HOUR, run_dir=(tmp_path / "run-hourly").as_posix())), uci


@pytest.mark.parametrize("step", [HOUR, 7 * HOUR, DAY, 3 * DAY])
def test_update_means_are_the_sums_of_the_steps(config, tmp_path, reference, step):
    """Each update's mean of each summed flux is the hourly run's values over its steps, added in step order and
    divided by the number of steps, bit for bit; every other output is the hourly run's at the update's end. The run
    is 20 days (480 steps), so 7-hour and 3-day updates end with a shorter one."""
    (times, vals), uci = reference
    m = HspfBmi()
    m.initialize(str(config(uci=uci, time_step=step, fluxes="update", run_dir=(tmp_path / "run").as_posix())))
    try:
        names = summed_names(m)
        others = [n for n in m.get_output_var_names() if n not in set(names)]
        assert len(names) > 40
        for n in names:  # nothing computed yet
            assert np.isnan(values(m, [n])[n]).all(), n
        i, updates, short = 0, 0, False
        while m.get_current_time() < m.get_end_time():
            m.update()
            got = values(m, names + others)
            j = times.index(m.get_current_time())
            k = j + 1 - i
            short |= k < step // HOUR
            for n in names:
                total = np.zeros_like(got[n])
                for v in vals[i : j + 1]:
                    total += v[n]
                np.testing.assert_array_equal(got[n], total / k, err_msg=f"{n} at {m.get_current_time()}")
            for n in others:
                np.testing.assert_array_equal(got[n], vals[j][n], err_msg=f"{n} at {m.get_current_time()}")
            i, updates = j + 1, updates + 1
        assert i == len(times) == 480
        assert short == (step in (7 * HOUR, 3 * DAY))
    finally:
        m.finalize()


def test_update_means_write_the_hourly_runs_files(config, tmp_path):
    """Stepped daily with fluxes = "update", HSPF runs in hourly inspans, as an hourly run does: every file it writes
    is the hourly run's, byte for byte."""
    runs = {}
    for label, settings in (("hourly", {"time_step": HOUR}), ("update", {"time_step": DAY, "fluxes": "update"})):
        run = tmp_path / f"run-{label}"
        m = HspfBmi()
        m.initialize(str(config(run_dir=run.as_posix(), **settings)))
        m.update_until(m.get_end_time())
        m.finalize()
        runs[label] = run
    # HSPF's files: not the wrapper's log and scratch files, nor error.fil, where HSPF writes its CPU time
    names = sorted(p.name for p in runs["hourly"].iterdir()
                   if p.is_file() and not p.name.startswith((".hspf-bmi", "hspf-bmi.log", "error.fil")))
    assert {"test10.out", "test10.d66", "test10.p94", "test10.p95", "test10.ech"} <= set(names)
    for name in names:
        assert (runs["update"] / name).read_bytes() == (runs["hourly"] / name).read_bytes(), name


def test_update_means_save_and_load(config, tmp_path):
    """A run with fluxes = "update" saved after its fourth day carries on, loaded, with the same means: at the load,
    and over the next three days, bit for bit."""
    cfg = config(time_step=DAY, fluxes="update")
    a = HspfBmi()
    a.initialize(str(cfg))
    names = list(a.get_output_var_names())
    try:
        a.update_until(4 * DAY)
        saved = values(a, names)
        state = a.save_state(tmp_path / "state")
        later = []
        for _ in range(3):
            a.update()
            later.append(values(a, names))
    finally:
        a.finalize()
    b = HspfBmi()
    b.initialize(str(config(time_step=DAY, fluxes="update", run_dir=(tmp_path / "run-b").as_posix())))
    try:
        b.load_state(state)
        assert b.get_current_time() == 4 * DAY
        for n, v in values(b, names).items():
            np.testing.assert_array_equal(v, saved[n], err_msg=n)
        for want in later:
            b.update()
            for n, v in values(b, names).items():
                np.testing.assert_array_equal(v, want[n], err_msg=n)
    finally:
        b.finalize()
    c = HspfBmi()
    c.initialize(str(config(time_step=DAY, run_dir=(tmp_path / "run-c").as_posix())))
    try:
        with pytest.raises(ValueError, match="fluxes"):
            c.load_state(state)
    finally:
        c.finalize()


def test_update_means_refuse_the_ihm_option_within_a_day(standard_states, tmp_path):
    """TEST15 (hourly) has a PERLND but the last with the IHM ET option (VLE 3). fluxes = "update" pauses HSPF at
    each hourly step, inside the day, so it is refused, as hourly windows are."""
    model = tmp_path / "model15"
    shutil.copytree(standard_states["15"], model)
    from conftest import STEP
    cfg = tmp_path / "hspf15.toml"
    cfg.write_text(f'uci = "{(model / "TEST15.UCI").as_posix()}"\nrun_dir = "{(tmp_path / "run").as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = 86400\nfluxes = "update"\n')
    with pytest.raises(ValueError, match="IHM"):
        HspfBmi().initialize(str(cfg))


def test_fluxes_setting_is_checked(config):
    with pytest.raises(ValueError, match="fluxes"):
        HspfBmi().initialize(str(config(fluxes="daily")))
