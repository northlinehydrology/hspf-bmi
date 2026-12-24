"""RESPEC's standard HSPF test models, each run stock and through the wrapper, every output file compared.

The models are RESPEC's own regression set (test/hspf/standard in its source): PERLND, IMPLND and RCHRES with snow,
water, sediment, heat, pesticides, nutrients and plankton, multiple canopy layers, special actions (with user-defined
quantities, conditions and water categories in TEST13), English and metric units, and 30-minute to daily steps. Each
is run four ways from the same starting files:

    native   stock HSPF, one unbroken run
    step0    the stepping build with no window: it must write what stock HSPF writes
    daily    HspfBmi, time_step 86400
    hourly   HspfBmi, time_step 3600

and every file the native run writes is compared with the same file from the other three (hspf_bmi.outputs):

    identical    byte for byte
    reordered    the same pages (.out, .eng, .met), warnings (.ech) or records (.hbn), byte for byte, in another order
    same series  WDM files: the same datasets, attributes and values. Stock HSPF itself writes a WDM file's bytes
                 differently on every run (it stamps each write with the time), so WDM bytes can't be compared.
    differs      anything else

EXPECTED lists, for each model and run, every file that is not identical. A file missing from it must be identical,
so the test fails on any change, better or worse. The differences listed come from HSPF itself, not the wrapper
(docs/feasibility.md, "What differs and why"):

- TEST05 and TEST11: the run's first WDM read starts before its dataset's data, from a dataset with a longer step
  than the run's, and HSPF's WDM library places that read's values early: unbroken, for GETWDM's first 500 values;
  stepped, for the first window (docs/upstream-issue-wtgtvl-first-read.md). HspfBmi warns for these two models and
  no other. LATE05 and LATE11, the same models started a day later, match.
- TEST07 and TEST08: which repeated warnings HSPF prints depends on the inspan; the results don't.
- TEST15 hourly: the IHM evapotranspiration option keeps a saved local outside HSPF's state, so windows shorter than
  a day would differ; HspfBmi refuses them for this model. Daily windows match.
- TEST12 daily and hourly: HSPF caps how many times it prints a warning per inspan, so test12.ech differs, and its
  test2.wdm differs by less than 1e-8 for the reason TEST16's does (next).
- TEST16's test16.wdm: the values HSPF computes are the same. WDM stores a value that is within the dataset's
  compression tolerance (1e-8) of the one before it in the same write as a repeat of that value, and HSPF writes once
  per inspan, so a write that starts between the two keeps the value as computed. That happens twice in TEST16's
  daily canopy evaporation; LATE16 has no such pair and matches.

LATE<nn> is TEST<nn> with START moved to 1976/01/02. WOUT10 is TEST10 writing four of its series to the WDM file
(tools/check_stepping.py), which no standard test with one ingroup does. TEST12 and TEST14 write HEC-DSS files and
run only in a build with HEC-DSS (HSPFBMI_DSS=1). A DSS file is compared by its series (conftest.dss_series), since
heclib stamps every write with the time. TEST14 has no ingroup (its MUTSIN is outside INGRP), so HspfBmi refuses it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest

from hspf_bmi import HspfBmi
from hspf_bmi.bmi import HspfWarning, read_uci
from hspf_bmi.outputs import compare_file

from conftest import DSS, STEP, dss_series, run_stock

START_LINE = "  START       1976              END    1976"
LATE_LINE = "  START       1976/01/02        END    1976/12/31"
WOUT10_TARGETS = """EXT TARGETS
<-Volume-> <-Grp> <-Member-><--Mult-->Tran <-Volume-> <Member> Tsys Tgap Amd ***
<Name>   #        <Name> # #<-factor->strg <Name>   # <Name> #  tem strg strg***
RCHRES   5 HYDR   RO                  AVER WDM    132 PREC     ENGL      REPL
PERLND   1 PWATER PERO                SUM  WDM    113 FLOW     ENGL AGGR REPL
IMPLND   1 IWATER SURO                SUM  WDM    119 FLOW     ENGL AGGR REPL
RCHRES   4 HYDR   VOL                 AVER WDM    136 FLOW     ENGL AGGR REPL
END EXT TARGETS
"""

MODELS = [f"{kind}{t}" for t in ("04", "05", "06", "07", "08", "09", "10", "11", "13", "15", "16")
          for kind in ("TEST", "LATE")]
MODELS.insert(MODELS.index("LATE10") + 1, "WOUT10")
NO_DSS = pytest.mark.skipif(not DSS, reason="TEST12 and TEST14 write HEC-DSS files: build with HSPFBMI_DSS=1")
MODELS[MODELS.index("TEST13"):MODELS.index("TEST13")] = [pytest.param(m, marks=NO_DSS)
                                                          for m in ("TEST12", "LATE12", "TEST14")]
RUNS = ["step0", "daily", "hourly"]
R, D, S = "reordered", "differs", "same series"


def _same(files: dict[str, str] | str) -> dict[str, dict[str, str] | str]:
    return {"daily": files, "hourly": files}


EXPECTED: dict[str, dict[str, dict[str, str] | str]] = {
    "TEST05": {"daily": {"test05.d62": D, "test05.out": D, "test05.p92": D},
               "hourly": {"test05.d62": D, "test05.out": R, "test05.p92": D}},
    "LATE05": _same({"test05.out": R}),
    "TEST06": {"hourly": "refused"},
    "LATE06": {"hourly": "refused"},
    "TEST07": _same({"test07.ech": D, "test07.out": R}),
    "LATE07": _same({"test07.ech": D, "test07.out": R}),
    "TEST08": _same({"test08.ech": D, "test08.out": R}),
    "LATE08": _same({"test08.ech": D, "test08.out": R}),
    "TEST09": _same({"test09.out": R}),
    "LATE09": _same({"test09.out": R}),
    "TEST10": _same({"test10.ech": R, "test10.out": R}),
    "LATE10": _same({"test10.ech": R, "test10.out": R}),
    "WOUT10": {"step0": {"test.wdm": S}, **_same({"test.wdm": S, "test10.ech": R, "test10.out": R})},
    "TEST11": {"daily": {"test11.d67": D, "test11.eng": D, "test11.met": D, "test11.p96": D},
               "hourly": {"test11.eng": D, "test11.met": D, "test11.p96": D}},
    "LATE11": _same({"test11.eng": R, "test11.met": R}),
    "TEST15": {"daily": {"test15.out": R, "test15p.hbn": R, "test15r.hbn": R}, "hourly": "refused: VLE"},
    "LATE15": {"daily": {"test15.out": R, "test15p.hbn": R, "test15r.hbn": R}, "hourly": "refused: VLE"},
    "TEST12": {"step0": {"test1.dss": S, "test2.wdm": S},
               **_same({"test1.dss": S, "test12.ech": D, "test12.out": R, "test2.wdm": D})},
    "LATE12": {"step0": {"test1.dss": S, "test2.wdm": S},
               **_same({"test1.dss": S, "test12.ech": D, "test12.out": R, "test2.wdm": D})},
    "TEST14": {"step0": {"test1.dss": S, "test2.dss": S}, **_same("no ingroup")},
    "TEST13": {"hourly": "refused"},
    "LATE13": {"hourly": "refused"},
    "TEST16": {"step0": {"test16.wdm": S, "test2.wdm": S},
               **_same({"test16.hbn": R, "test16.out": R, "test16.wdm": D, "test2.wdm": S})},
    "LATE16": {"step0": {"test16.wdm": S, "test2.wdm": S},
               **_same({"test16.hbn": R, "test16.out": R, "test16.wdm": S, "test2.wdm": S})},
}


def model_folder(standard_states, name: str, dest: Path) -> tuple[Path, str]:
    """A copy of the folder the model starts from, with its UCI; returns the folder and the UCI's name."""
    t = name[-2:]
    shutil.copytree(standard_states[t], dest)
    uci = dest / f"TEST{t}.UCI"
    if name.startswith("LATE"):
        text = uci.read_text()
        assert START_LINE in text
        (dest / f"{name}.UCI").write_text(text.replace(START_LINE, LATE_LINE))
    elif name == "WOUT10":
        text = uci.read_text()
        (dest / f"{name}.UCI").write_text(text.replace("END EXT SOURCES\n", "END EXT SOURCES\n\n" + WOUT10_TARGETS, 1))
    return dest, f"{name}.UCI" if not name.startswith("TEST") else uci.name


def run_step0(folder: Path, uci: str) -> None:
    """The stepping build with no window: HSPF's inspans as stock HSPF lays them out, and no pause."""
    env = dict(os.environ, HSPFBMI_WINDOW_MINUTES="0")
    p = subprocess.run([str(STEP), uci], cwd=folder, env=env, input="go\n" * 4, text=True, capture_output=True,
                       timeout=900)
    assert p.returncode == 0, p.stdout[-2000:]
    assert "@hspfbmi error" not in p.stdout, p.stdout[-2000:]


def run_bmi(folder: Path, uci: str, run_dir: Path, step: int) -> list[str]:
    """Run the model through HspfBmi in windows of `step` seconds; returns the HspfWarnings initialize gave."""
    cfg = folder.parent / f"{run_dir.name}.toml"
    cfg.write_text(f'uci = "{(folder / uci).as_posix()}"\nrun_dir = "{run_dir.as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = {step}\n')
    m = HspfBmi()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", HspfWarning)
        m.initialize(str(cfg))
    try:
        m.update_until(m.get_end_time())
    finally:
        m.finalize()
    return [str(w.message) for w in caught if issubclass(w.category, HspfWarning)]


@pytest.fixture(scope="module")
def native(standard_states, tmp_path_factory):
    """name -> (starting folder, UCI name, native run's folder, the files the native run wrote)."""
    cache = {}

    def get(name):
        if name not in cache:
            root = tmp_path_factory.mktemp(name.lower())
            start, uci = model_folder(standard_states, name, root / "start")
            out = root / "native"
            shutil.copytree(start, out)
            run_stock(out, uci)
            before = {p.name: p.read_bytes() for p in start.iterdir()}
            written = sorted(p.name for p in out.iterdir()
                             if p.name != "error.fil" and before.get(p.name) != p.read_bytes())
            assert written, f"stock HSPF wrote nothing for {name}"
            cache[name] = (start, uci, out, written)
        return cache[name]

    return get


@pytest.mark.parametrize("run", RUNS)
@pytest.mark.parametrize("name", MODELS)
def test_standard_model(native, tmp_path, name, run):
    start, uci, out, written = native(name)
    expected = EXPECTED.get(name, {}).get(run, {})
    folder = tmp_path / "run"
    if run == "step0":
        shutil.copytree(start, folder)
        run_step0(folder, uci)
    elif isinstance(expected, str) and expected.startswith("refused"):
        why = expected.partition(": ")[2] or "INDELT"
        if why == "INDELT":  # a time step shorter than the ingroup's INDELT can't be stepped
            assert read_uci(start / uci)["indelt"][0] * 60 > 3600
        with pytest.raises(ValueError, match=why):
            run_bmi(start, uci, folder, 3600)
        return
    elif expected == "no ingroup":
        with pytest.raises(ValueError, match="outside INGRP"):
            run_bmi(start, uci, folder, 86400 if run == "daily" else 3600)
        return
    else:
        warned = run_bmi(start, uci, folder, 86400 if run == "daily" else 3600)
        if name in ("TEST05", "TEST11"):
            assert len(warned) == 1 and "first WDM read, WDM1 dataset 39" in warned[0]
        else:
            assert warned == []
    assert compared(out, folder, written, start / uci) == expected


def compared(out: Path, folder: Path, written: list[str], uci: Path) -> dict[str, str]:
    """Each file in `written` that is not the same in `folder` as in `out`, and how it compares. A DSS file is
    compared by its series, and a WDM or DSS file whose bytes match is "same series": its bytes match only when both
    runs stamp it at the same time."""
    result = {f: compare_file(out / f, folder / f) for f in written}
    for f in written:
        if f.lower().endswith(".dss") and result[f] == "differs":
            result[f] = S if dss_series(out / f, uci) == dss_series(folder / f, uci) else "differs"
    result = {f: S if c == "identical" and f.lower().endswith((".wdm", ".dss")) else c for f, c in result.items()}
    return {f: c for f, c in result.items() if c != "identical"}


def test_ihm_on_the_last_perlnd_alone_steps_hourly(standard_states, tmp_path):
    """TEST15 with VLE 1 for PERLND 2 and 5, so PERLND 6, the last PERLND to run, is the only one on the IHM
    lower-zone ET option: its daily ratio is the last one set, so hourly windows are not refused, and they give stock
    HSPF's results."""
    start, uci = model_folder(standard_states, "TEST15", tmp_path / "start")
    lines = (start / uci).read_text().splitlines(keepends=True)
    head = next(i for i, ln in enumerate(lines) if ln.strip() == "PWAT-PARM1")
    for i in range(head, head + 10):
        if lines[i][:5].strip() in ("2", "5"):
            assert lines[i][50:55].strip() in ("2", "3")  # VLE's column
            lines[i] = lines[i][:50] + "    1" + lines[i][55:]
    (start / uci).write_text("".join(lines))
    out = tmp_path / "native"
    shutil.copytree(start, out)
    run_stock(out, uci)
    before = {p.name: p.read_bytes() for p in start.iterdir()}
    written = [p.name for p in out.iterdir() if p.name != "error.fil" and before.get(p.name) != p.read_bytes()]
    run_bmi(start, uci, tmp_path / "run", 3600)
    result = {f: compare_file(out / f, tmp_path / "run" / f) for f in written}
    assert "test15.out" in result
    assert {f: c for f, c in result.items() if c not in ("identical", R)} == {}


def test_one_window_writes_what_stock_hspf_writes(standard_states, tmp_path):
    """TEST05 through HspfBmi in one window as long as the run: what initialize asks HSPF at the first pause leaves
    HSPF's results alone, so every file matches stock HSPF's unbroken run byte for byte. TEST05 is the model to try:
    its first WDM read starts before its dataset's data, which HSPF's WDM library reads differently once anything has
    read the file before it (docs/upstream-issue-wtgtvl-first-read.md)."""
    start, uci = model_folder(standard_states, "TEST05", tmp_path / "start")
    out = tmp_path / "native"
    shutil.copytree(start, out)
    run_stock(out, uci)
    before = {p.name: p.read_bytes() for p in start.iterdir()}
    written = [p.name for p in out.iterdir() if p.name != "error.fil" and before.get(p.name) != p.read_bytes()]
    run_bmi(start, uci, tmp_path / "run", 366 * 86400)
    assert {f: compare_file(out / f, tmp_path / "run" / f) for f in written} == {f: "identical" for f in written}


def test_metric_values_are_hspfs_own(native, tmp_path):
    """LATE11 (metric, 30-minute step): PERLND 1's stores at each month's end through HspfBmi, in mm, are what HSPF
    printed in its metric report for that month (to its three decimals). HSPF keeps PERLND water in inches in both
    unit systems; the wrapper's SI values come back to HSPF's printed millimetres."""
    import re
    from datetime import datetime

    import numpy as np

    start, uci, out, _ = native("LATE11")
    printed = {}
    for page in re.split(r"\n(?=1\n)", (out / "test11.met").read_text(errors="replace")):
        head = re.search(r"PERVIOUS LAND SEGMENT NO\.\s+1\s.*REPORT FOR MONTH 1976/\s*(\d+)", page)
        if not head or "*** PWATER ***" not in page:
            continue
        lines = page[page.index("*** PWATER ***"):].splitlines()
        i = next(k for k, ln in enumerate(lines) if ln.strip().startswith("STATE VARIABLES"))
        printed[int(head[1])] = dict(zip(lines[i].split()[2:], map(float, lines[i + 2].split())))
    assert len(printed) == 12
    names = {"CEPS": "land_vegetation_canopy_water__depth", "UZS": "soil_layer~upper_water__depth",
             "LZS": "soil_layer~lower_water__depth", "AGWS": "groundwater_layer~active_water__depth",
             "SURS": "land~pervious_surface_water__depth", "IFWS": "soil_interflow_water__depth"}
    folder = tmp_path / "model"
    shutil.copytree(start, folder)
    cfg = tmp_path / "late11.toml"
    cfg.write_text(f'uci = "{(folder / uci).as_posix()}"\nrun_dir = "{(tmp_path / "run").as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\n')
    m = HspfBmi()
    m.initialize(str(cfg))
    try:
        t0 = datetime(1976, 1, 2)
        for month in range(1, 13):
            end = datetime(1976 + month // 12, month % 12 + 1, 1)
            m.update_until((end - t0).total_seconds())
            for hspf_name, name in names.items():
                mm = m.get_value(name, np.empty(3))[0] * 1000
                assert mm == pytest.approx(printed[month][hspf_name], abs=0.0005 + 1e-9), (month, hspf_name)
    finally:
        m.finalize()


def test_initialize_that_raises_leaves_no_hspf_running(standard_states, tmp_path, monkeypatch):
    """TEST05's first-read warning made an error: initialize raises, its HSPF has exited and its run folder is free."""
    import hspf_bmi.bmi as bmi

    started = []

    class Recorded(bmi.Engine):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            started.append(self)

    monkeypatch.setattr(bmi, "Engine", Recorded)
    folder = tmp_path / "model"
    shutil.copytree(standard_states["05"], folder)
    cfg = tmp_path / "test05.toml"
    cfg.write_text(f'uci = "{(folder / "TEST05.UCI").as_posix()}"\nrun_dir = "{(tmp_path / "run").as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\n')
    m = HspfBmi()
    with warnings.catch_warnings():
        warnings.simplefilter("error", HspfWarning)
        with pytest.raises(HspfWarning):
            m.initialize(str(cfg))
    assert len(started) == 1 and started[0]._proc.poll() is not None
    again = HspfBmi()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", HspfWarning)
        again.initialize(str(cfg))
    try:
        assert not (tmp_path / "run-2").exists()  # the folder was freed, so it is used again
    finally:
        again.finalize()
