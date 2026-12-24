"""Saving a run's state and carrying on from it: save_state, load_state, get_state and set_state (docs/state.md).

The standard is exact. A run saved at a pause, loaded into a new HspfBmi and run to the end writes what the saved run
writes, byte for byte (WDM and DSS files by their series, since HSPF stamps their writes with the time), so it compares
with stock HSPF's unbroken run exactly as a stepped run does (tests/test_standard_models.py, EXPECTED). This holds on
every standard model, daily and hourly. On TEST10 with two reach inflows that can be set (BOUND10), the tests also
check what a restart has to carry: values set before the save, values set since the pause, saves at the run's start
and end, a save of a loaded run, a load into a run that has gone on, two scenarios from one warm-up, the values read
after a load, and the states refused.
"""

from __future__ import annotations

import gzip
import io
import json
import shutil
import tarfile
import warnings
from pathlib import Path

import numpy as np
import pytest

from conftest import STEP, with_entries
from hspf_bmi import HspfBmi, HspfError, HspfWarning
from test_standard_models import EXPECTED, MODELS, S, compared, native  # noqa: F401, F811 (native is a fixture)

DAY = 86400.0
LZ, INFLOW = "soil_layer~lower_water__depth", "boundary_water__volume_flow_rate"


def write_config(folder: Path, uci: str, run_dir: Path, step: float) -> str:
    cfg = run_dir.with_name(run_dir.name + ".toml")
    cfg.write_text(f'uci = "{(folder / uci).as_posix()}"\nrun_dir = "{run_dir.as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = {step}\n')
    return str(cfg)


def start(folder: Path, uci: str, run_dir: Path, step: float = DAY) -> HspfBmi:
    m = HspfBmi()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", HspfWarning)  # TEST05 and TEST11 (tests/test_standard_models.py)
        m.initialize(write_config(folder, uci, run_dir, step))
    return m


def values(m: HspfBmi) -> dict[str, np.ndarray]:
    return {n: m.get_value(n, np.empty(m.get_grid_size(m.get_var_grid(n)))) for n in m.get_output_var_names()}


def same_values(a: dict[str, np.ndarray], b: dict[str, np.ndarray]) -> bool:
    return a.keys() == b.keys() and all(np.array_equal(a[n], b[n], equal_nan=True) for n in a)


def run_files(folder: Path) -> list[str]:
    """The files HSPF wrote or may have written in a run folder: all but hspf-bmi's own and error.fil, which holds
    HSPF's CPU time."""
    return sorted(p.name for p in folder.iterdir()
                  if p.is_file() and not p.name.startswith((".hspf-bmi", "hspf-bmi")) and p.name != "error.fil")


def same_files(a: Path, b: Path, uci: Path) -> dict[str, str]:
    """compared() between two run folders, with WDM and DSS files that hold the same series left out."""
    files = run_files(a)
    assert files == run_files(b)
    return {f: c for f, c in compared(a, b, files, uci).items() if c != S}


# ---- RESPEC's standard models: a run loaded mid-year writes what the saved run writes

def _cases():
    for m in MODELS:
        name, marks = (m.values[0], m.marks) if hasattr(m, "values") else (m, ())
        for run in ("daily", "hourly"):
            if not isinstance(EXPECTED.get(name, {}).get(run, {}), str):  # not refused
                yield pytest.param(name, run, marks=marks, id=f"{name}-{run}")


@pytest.mark.parametrize("name, run", list(_cases()))
def test_a_loaded_standard_model_writes_what_the_saved_run_writes(native, tmp_path, name, run):
    """Saved at day 200 (day 200 and 13 hours, hourly), loaded into a new HspfBmi and run to the end: every file
    as the saved run writes it, and so as a stepped run compares with stock HSPF's (the saved run is one:
    tests/test_standard_models.py)."""
    begin, uci, out, written = native(name)
    step = DAY if run == "daily" else 3600.0
    at = 200 * DAY + (13 * 3600 if run == "hourly" else 0)
    saved = start(begin, uci, tmp_path / "saved", step)
    saved.update_until(at)
    saved.save_state(tmp_path / "state")
    at_save = values(saved)
    saved.update_until(saved.get_end_time())
    saved.finalize()

    loaded = start(begin, uci, tmp_path / "loaded", step)
    loaded.load_state(tmp_path / "state")
    assert loaded.get_current_time() == at
    assert same_values(values(loaded), at_save)
    loaded.update_until(loaded.get_end_time())
    loaded.finalize()

    assert same_files(tmp_path / "saved", tmp_path / "loaded", begin / uci) == {}
    assert compared(out, tmp_path / "loaded", written, begin / uci) == EXPECTED.get(name, {}).get(run, {})


# ---- BOUND10: what a restart carries

@pytest.fixture
def bound10(prepared, tmp_path) -> Path:
    """A copy of the folder TEST10 runs in, with BOUND10.UCI: TEST10 with two reach inflows that can be set."""
    model = tmp_path / "model"
    shutil.copytree(prepared, model)
    with_entries(model, "BOUND10")
    return model


def bound(model: Path, run_dir: Path, step: float = DAY, uci: str = "BOUND10.UCI") -> HspfBmi:
    return start(model, uci, run_dir, step)


def warm_up(m: HspfBmi, until: float = 150 * DAY) -> None:
    """Values set on the way: the lower zone doubled on day 100, an inflow into reach 1 from day 120."""
    m.update_until(min(100 * DAY, until))
    if until > 100 * DAY:
        m.set_value(LZ, m.get_value(LZ, np.empty(1)) * 2)
        m.update_until(min(120 * DAY, until))
    if until > 120 * DAY:
        m.set_value(INFLOW, np.array([0.5, np.nan]))
        m.update_until(until)


def finish(m: HspfBmi) -> None:
    m.update_until(m.get_end_time())
    m.finalize()


def test_saves_at_the_start_midway_at_the_last_pause_and_at_the_end(bound10, tmp_path):
    """One run saved at time 0, day 150 (with an inflow set since the pause), day 365 (the last pause) and the end
    (366 days, after HSPF's last inspan). Each state, loaded and run on with the values the saved run set after it,
    writes what the saved run wrote, and reads the values the saved run read at its pause."""

    def run_on(m, save=None):
        """The saved run from wherever m is: values set on days 100, 120 and 150, the last after the pause."""
        if m.get_current_time() < 150 * DAY:
            warm_up(m)
            m.set_value(INFLOW, np.array([0.25, 1.0]))  # set since the pause: applies from the next update
        if save:
            save("150")
        m.update_until(max(365 * DAY, m.get_current_time()))
        if save:
            save("365")
        m.update_until(m.get_end_time())
        if save:
            save("end")
        m.finalize()

    a = bound(bound10, tmp_path / "a")
    saved = {}

    def save(label):
        a.save_state(tmp_path / f"state-{label}")
        saved[label] = (a.get_current_time(), values(a))

    save("start")
    run_on(a, save)

    for label, (time, read) in saved.items():
        b = bound(bound10, tmp_path / f"b-{label}")
        held = b.get_value_ptr(LZ)
        b.load_state(tmp_path / f"state-{label}")
        assert b.get_current_time() == time
        assert same_values(values(b), read), label
        assert np.array_equal(held, b.get_value(LZ, np.empty(1)))
        run_on(b)
        assert same_files(tmp_path / "a", tmp_path / f"b-{label}", bound10 / "BOUND10.UCI") == {}, label


def test_a_loaded_run_saved_again(bound10, tmp_path):
    """A run loaded from day 150, given a value on day 200 and saved on day 250: that state, loaded, writes what
    the loaded run wrote, and what the same run unbroken writes."""

    def scenario(m):
        m.update_until(200 * DAY)
        m.set_value(LZ, m.get_value(LZ, np.empty(1)) * 0.5)
        m.update_until(250 * DAY)

    a = bound(bound10, tmp_path / "a")
    warm_up(a)
    a.save_state(tmp_path / "state-150")
    a.finalize()
    b = bound(bound10, tmp_path / "b")
    b.load_state(tmp_path / "state-150")
    scenario(b)
    b.save_state(tmp_path / "state-250")
    finish(b)
    c = bound(bound10, tmp_path / "c")
    c.load_state(tmp_path / "state-250")
    finish(c)
    unbroken = bound(bound10, tmp_path / "unbroken")
    warm_up(unbroken)
    scenario(unbroken)
    finish(unbroken)
    uci = bound10 / "BOUND10.UCI"
    assert same_files(tmp_path / "b", tmp_path / "c", uci) == {}
    assert same_files(tmp_path / "unbroken", tmp_path / "c", uci) == {}


def test_a_load_into_a_run_that_has_gone_on(bound10, tmp_path):
    """load_state replaces a run that has gone on, values set and all: HSPF starts again in a fresh copy of the
    model's folder, and the run writes what the saved run wrote."""
    a = bound(bound10, tmp_path / "a")
    warm_up(a)
    a.save_state(tmp_path / "state")
    finish(a)
    b = bound(bound10, tmp_path / "b")
    b.update_until(50 * DAY)
    b.set_value(INFLOW, np.array([3.0, 3.0]))
    b.update_until(60 * DAY)
    b.set_value(LZ, np.array([0.0]))
    held = b.get_value_ptr(LZ)
    b.load_state(tmp_path / "state")
    assert b.get_current_time() == 150 * DAY
    assert np.array_equal(held, b.get_value(LZ, np.empty(1)))  # a get_value_ptr array shows the loaded run
    finish(b)
    assert same_files(tmp_path / "a", tmp_path / "b", bound10 / "BOUND10.UCI") == {}


def test_two_scenarios_from_one_warm_up(bound10, tmp_path):
    """Basin Ledger's use: one warm-up saved, and each scenario started from it writes what the same scenario run
    unbroken from the start writes."""

    def inflow(m):
        m.set_value(INFLOW, np.array([np.nan, 2.0]))

    def drier(m):
        m.update_until(200 * DAY)
        m.set_value(LZ, m.get_value(LZ, np.empty(1)) * 0.5)

    warm = bound(bound10, tmp_path / "warm")
    warm_up(warm)
    warm.save_state(tmp_path / "warm-up")
    warm.finalize()
    uci = bound10 / "BOUND10.UCI"
    for name, scenario in (("inflow", inflow), ("drier", drier)):
        restarted = bound(bound10, tmp_path / f"{name}-restarted")
        restarted.load_state(tmp_path / "warm-up")
        scenario(restarted)
        finish(restarted)
        unbroken = bound(bound10, tmp_path / f"{name}-unbroken")
        warm_up(unbroken)
        scenario(unbroken)
        finish(unbroken)
        assert same_files(tmp_path / f"{name}-unbroken", tmp_path / f"{name}-restarted", uci) == {}, name
    files = run_files(tmp_path / "warm")
    assert compared(tmp_path / "inflow-unbroken", tmp_path / "drier-unbroken", files, uci)  # the scenarios differ


def test_get_state_and_set_state(bound10, tmp_path):
    """get_state's bytes, set into a new HspfBmi with set_state, carry on as the run they came from; the run they
    came from carries on unchanged."""
    a = bound(bound10, tmp_path / "a", step=3600.0)
    warm_up(a, 130 * DAY + 5 * 3600)
    state = a.get_state()
    assert isinstance(state, bytes) and len(state) < 100_000
    read = values(a)
    finish(a)
    b = bound(bound10, tmp_path / "b", step=3600.0)
    b.set_state(state)
    assert b.get_current_time() == 130 * DAY + 5 * 3600
    assert same_values(values(b), read)
    finish(b)
    c = bound(bound10, tmp_path / "c", step=3600.0)
    warm_up(c, 130 * DAY + 5 * 3600)
    finish(c)
    uci = bound10 / "BOUND10.UCI"
    assert same_files(tmp_path / "c", tmp_path / "a", uci) == {}
    assert same_files(tmp_path / "a", tmp_path / "b", uci) == {}


# ---- states refused

@pytest.fixture
def saved(bound10, tmp_path) -> Path:
    """BOUND10's state at day 150, after the warm-up."""
    a = bound(bound10, tmp_path / "a")
    warm_up(a)
    path = a.save_state(tmp_path / "state")
    a.finalize()
    return path


def edited(state: Path, dest: Path, **changes) -> Path:
    shutil.copytree(state, dest)
    s = json.loads((dest / "state.json").read_text())
    s.update(changes)
    (dest / "state.json").write_text(json.dumps(s))
    return dest


def tarred(files: dict[str, bytes]) -> bytes:
    """A gzipped tar holding these files, by their names."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_states_refused(bound10, saved, tmp_path):
    """A state is loaded only into a run of the same model files, time step and HSPF build, from an intact
    folder or get_state's bytes; a refused state leaves the run as it was."""
    b = bound(bound10, tmp_path / "b")
    b.update_until(10 * DAY)
    with pytest.raises(ValueError, match="another HSPF build"):
        b.load_state(edited(saved, tmp_path / "build", hspf="0" * 64))
    with pytest.raises(ValueError, match="written.bin is not the one saved"):
        b.load_state(edited(saved, tmp_path / "words", words=1))
    with pytest.raises(ValueError, match="not an hspf-bmi state"):
        b.load_state(edited(saved, tmp_path / "format", format="something else"))
    with pytest.raises(ValueError, match="not an hspf-bmi state"):
        b.load_state(tmp_path)
    keys = edited(saved, tmp_path / "keys")
    s = json.loads((keys / "state.json").read_text())
    del s["pause"]
    (keys / "state.json").write_text(json.dumps(s))
    with pytest.raises(ValueError, match="not an hspf-bmi state: state.json has no pause"):
        b.load_state(keys)
    for junk in (b"not a state", gzip.compress(b"not a tar"), tarred({"state/state.json": b"{}"}),
                 tarred({"state/state.json": (saved / "state.json").read_bytes(), "../written.bin": b""})):
        with pytest.raises(ValueError, match="not an hspf-bmi state"):
            b.set_state(junk)
    assert b.get_current_time() == 10 * DAY
    b.update()  # the run goes on
    b.finalize()

    test10 = bound(bound10, tmp_path / "test10", uci="TEST10.UCI")
    with pytest.raises(ValueError, match="a state of BOUND10.UCI, not TEST10.UCI"):
        test10.load_state(saved)
    test10.finalize()
    hourly = bound(bound10, tmp_path / "hourly", step=3600.0)
    with pytest.raises(ValueError, match="time_step of 86400 s, not 3600 s"):
        hourly.load_state(saved)
    hourly.finalize()

    # the same UCI's name in another folder, with one table changed
    other = tmp_path / "other"
    shutil.copytree(bound10, other)
    text = (other / "BOUND10.UCI").read_text()
    (other / "BOUND10.UCI").write_text(text.replace("END EXT SOURCES", "END EXT SOURCES\n***", 1))
    c = bound(other, tmp_path / "c")
    with pytest.raises(ValueError, match="other model files: BOUND10.UCI differ"):
        c.load_state(saved)
    c.finalize()


def test_saves_refused(bound10, saved, tmp_path):
    """No save over an existing folder, none once the model's files have changed since initialize (the run could
    not be repeated from them), and nothing after finalize."""
    b = bound(bound10, tmp_path / "b")
    with pytest.raises(FileExistsError):
        b.save_state(saved)
    (bound10 / "notes.txt").write_text("added after initialize\n")
    with pytest.raises(ValueError, match=r"changed since initialize \(notes.txt\)"):
        b.save_state(tmp_path / "state-b")
    with pytest.raises(ValueError, match="changed since initialize"):
        b.load_state(saved)
    b.finalize()
    with pytest.raises(RuntimeError, match="not initialized"):
        b.save_state(tmp_path / "state-c")
    with pytest.raises(RuntimeError, match="not initialized"):
        b.load_state(saved)


def test_a_state_saved_in_the_models_folder(bound10, tmp_path):
    """A state saved inside the model's folder is not one of the model's files, as a run folder is not: the run can
    be saved again, a run started after can load it, and its run folder holds no copy of it."""
    a = bound(bound10, tmp_path / "a")
    warm_up(a)
    a.save_state(bound10 / "states" / "day-150")
    a.update_until(200 * DAY)
    a.save_state(bound10 / "states" / "day-200")
    finish(a)
    b = bound(bound10, tmp_path / "b")
    assert not (tmp_path / "b" / "states" / "day-150").exists()
    b.load_state(bound10 / "states" / "day-150")
    assert b.get_current_time() == 150 * DAY
    finish(b)
    assert same_files(tmp_path / "a", tmp_path / "b", bound10 / "BOUND10.UCI") == {}


def test_a_load_that_fails_in_hspf_leaves_the_model_finalized(bound10, saved, tmp_path, monkeypatch):
    """A state checked and found good can still fail while HSPF repeats it (HSPF stopping, say). The run it replaced
    is gone by then, so the model is left finalized, with no HSPF running and its run folder free."""
    from hspf_bmi import bmi
    from hspf_bmi.engine import Engine

    b = bound(bound10, tmp_path / "b")
    b.update_until(10 * DAY)

    def fails(self, written, to):
        raise HspfError("HSPF stopped")

    monkeypatch.setattr(Engine, "replay", fails)
    with pytest.raises(HspfError, match="HSPF stopped"):
        b.load_state(saved)
    with pytest.raises(RuntimeError, match="not initialized"):
        b.update()
    assert b._run_dir not in bmi._IN_USE
    b.finalize()  # finalize after that is harmless


def test_hspf_checks_a_replay(bound10, tmp_path):
    """HSPF refuses a replay with a word outside its memory, and the run stays where it was."""
    m = bound(bound10, tmp_path / "m")
    with pytest.raises(HspfError, match="bad_replay"):
        m._engine.replay(np.array([[0, 1, 0, 1, 0]]), 5)
    with pytest.raises(HspfError, match="bad_replay"):
        m._engine.replay(np.array([[1, 3, 1, 1, 0]]), 5)
    assert m.get_current_time() == 0
    assert not (m._engine.run_dir / ".hspf-bmi-replay.bin").exists()
    m.update()
    m.finalize()
