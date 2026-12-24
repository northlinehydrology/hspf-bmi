"""Where HSPF runs: a fresh copy of the model's folder per instance, never the user's folder, never a folder another
live instance runs in, and nothing left running when an instance is dropped."""

from __future__ import annotations

import gc
import shutil

import numpy as np
import pytest

from hspf_bmi import HspfBmi

from conftest import STEP


def _config_beside_the_uci(prepared, tmp_path):
    """A configuration file in the model's own folder with no run_dir, so runs go to model/runs/test10."""
    model = tmp_path / "model"
    shutil.copytree(prepared, model)
    cfg = model / "hspf.toml"
    cfg.write_text(f'uci = "TEST10.UCI"\nhspf = "{STEP.as_posix()}"\n')
    return model, cfg


def test_a_run_folder_inside_the_model_folder_is_not_copied_into_itself(prepared, tmp_path):
    model, cfg = _config_beside_the_uci(prepared, tmp_path)
    for _ in range(2):
        m = HspfBmi()
        m.initialize(str(cfg))
        m.update()
        m.finalize()
    run = model / "runs" / "test10"
    assert (run / "TEST10.UCI").exists()
    assert not (run / "runs" / "test10").exists()


def test_two_live_instances_get_folders_of_their_own(prepared, tmp_path):
    model, cfg = _config_beside_the_uci(prepared, tmp_path)
    a, b = HspfBmi(), HspfBmi()
    a.initialize(str(cfg))
    b.initialize(str(cfg))
    try:
        assert a._run_dir != b._run_dir
        assert b._run_dir.name == "test10-2"
        a.update()
        b.update()
        name = "channel_water__volume"
        assert np.array_equal(a.get_value(name, np.empty(5)), b.get_value(name, np.empty(5)))
    finally:
        a.finalize()
        b.finalize()
    c = HspfBmi()  # the first folder is free again
    c.initialize(str(cfg))
    assert c._run_dir == a._run_dir
    c.finalize()


def test_a_dropped_instance_stops_its_hspf_and_frees_its_folder(prepared, tmp_path):
    model, cfg = _config_beside_the_uci(prepared, tmp_path)
    m = HspfBmi()
    m.initialize(str(cfg))
    proc, folder = m._engine._proc, m._run_dir
    del m
    gc.collect()
    assert proc.poll() is not None
    again = HspfBmi()
    again.initialize(str(cfg))
    assert again._run_dir == folder
    again.finalize()


def test_a_folder_hspf_bmi_did_not_make_is_refused(prepared, tmp_path):
    model, cfg = _config_beside_the_uci(prepared, tmp_path)
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "keep.txt").write_text("not hspf-bmi's")
    cfg.write_text(cfg.read_text() + f'run_dir = "{theirs.as_posix()}"\n')
    with pytest.raises(FileExistsError):
        HspfBmi().initialize(str(cfg))
    assert (theirs / "keep.txt").read_text() == "not hspf-bmi's"


def test_operations_outside_an_ingroup_are_refused(prepared, tmp_path):
    """HSPF runs an operation listed outside INGRP in an ingroup of its own (TEST01 does)."""
    model, cfg = _config_beside_the_uci(prepared, tmp_path)
    cfg.write_text(cfg.read_text().replace("TEST10.UCI", "TEST01.UCI"))
    with pytest.raises(ValueError, match="outside INGRP"):
        HspfBmi().initialize(str(cfg))
