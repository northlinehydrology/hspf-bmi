"""tools/check_real_model.py's own logic: how it shortens a run and how it compares WDM series. Needs no HSPF build."""

from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

import numpy as np

from hspf_bmi.bmi import read_uci

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_real_model", ROOT / "tools" / "check_real_model.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def uci(tmp_path, start_line: str):
    path = tmp_path / "model.uci"
    path.write_bytes(("RUN\r\nGLOBAL\r\n  run information\r\n" + start_line + "\r\nEND GLOBAL\r\nOPN SEQUENCE\r\n"
                      "    INGRP              INDELT 01:00\r\n      PERLND     101\r\n    END INGRP\r\n"
                      "END OPN SEQUENCE\r\nEND RUN\r\n").encode())
    return path


def test_years_cut_the_run_to_that_many_years(tmp_path):
    # a water year (Salinas), a calendar year (a run to December 31 was cut a year late) and a start at 01:00
    # (Cameron County, written with spaces)
    for line, years, end in (
            ("  START       1947/10/01 00:00  END    2022/09/30 24:00", 1, datetime(1948, 10, 1)),
            ("  START       1976              END    1980", 1, datetime(1977, 1, 1)),
            ("  START       1976              END    1980", 2, datetime(1978, 1, 1)),
            ("  START       2022 01  1  1  0  END    2023 12 31 24  0", 1, datetime(2023, 1, 1, 1))):
        path = uci(tmp_path, line)
        check.cut_years(path, years)
        assert read_uci(path)["end"] == end
        raw = path.read_bytes()
        assert raw.count(b"\n") == raw.count(b"\r\n")  # the file's line ends kept


def test_a_value_missing_in_one_file_is_not_within_tolerance():
    dates = ["d1", "d2", "d3"]
    entry = check.values_diff(dates, np.array([1.0, 2.0, np.nan]), np.array([1.0, 2.0 + 5e-9, 3.0]))
    assert entry["one_missing"] == 1 and abs(entry["max_abs"] - 5e-9) < 1e-15
    out = {"only_a": [], "only_b": [], "differ": {7: entry}}
    assert not check.within_tolerance(out)
    entry = check.values_diff(dates, np.array([1.0, 2.0, np.nan]), np.array([1.0, 2.0 + 5e-9, np.nan]))
    assert entry["one_missing"] == 0
    assert check.within_tolerance({"only_a": [], "only_b": [], "differ": {7: entry}})
