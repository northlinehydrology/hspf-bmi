"""Writing a WDM file from a forcing (hspf_bmi.wdm, the build's hspf-bmi-wdm): HSPF reads what was written.

The round trip: hourly precipitation and potential ET for TEST10's year, from a CSV, are written into new datasets of
a copy of TEST10's WDM file; TEST10's PERLND reads them in place of its own (two EXT SOURCES entries changed). Run
through HspfBmi, the segment's precipitation and input potential ET at every hour are the CSV's values, to the bit
of WDM's single precision, in SI. The same file read by stock HSPF runs to its end.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from conftest import STEP, STOCK, run_stock
from hspf_bmi import HspfBmi
from hspf_bmi.build import main
from hspf_bmi.wdm import Series, read_csv, tool, write_csv, write_wdm

PREC = "land~pervious_surface_water__precipitation_leq-volume_flux"
PET = "land~pervious_water__unadjusted_potential_evapotranspiration_volume_flux"
HOURS = 8784  # 1976, a leap year


def forcing() -> tuple[np.ndarray, np.ndarray]:
    """An hour's rain in inches (most hours dry, some showers) and potential ET in inches, for each hour of 1976."""
    rng = np.random.default_rng(7)
    rain = np.where(rng.random(HOURS) < 0.08, np.round(rng.gamma(0.8, 0.06, HOURS), 3), 0.0)
    hour = np.arange(HOURS) % 24
    day = np.arange(HOURS) // 24
    pet = np.round(np.clip(np.sin((hour - 6) / 12 * np.pi), 0, None) * (0.004 + 0.012 * np.sin(day / 366 * np.pi)), 5)
    return rain, pet


def write_forcing_csv(path: Path, times: str = "end") -> None:
    rain, pet = forcing()
    start = datetime(1976, 1, 1)
    lines = ["time,PREC,PETINP"]
    for k in range(HOURS):
        t = start + timedelta(hours=k + (1 if times == "end" else 0))
        stamp = f"{t:%Y-%m-%d %H:%M}"
        if times == "end" and t.hour == 0:  # HSPF's way of writing midnight, as the day's end
            stamp = f"{t - timedelta(days=1):%Y-%m-%d} 24:00"
        lines.append(f"{stamp},{rain[k]:.3f},{pet[k]:.5f}")
    path.write_text("\n".join(lines) + "\n")


def reading(model: Path, uci: str, prec: int, pet: int) -> None:
    """TEST10 with its PERLND reading precipitation from dataset ``prec`` and potential ET from ``pet``, hourly."""
    text = (model / "TEST10.UCI").read_text()
    old_prec = "WDM     39 PREC     ENGLZERO          SAME PERLND   1     EXTNL  PREC"
    old_pet = "WDM     41 EVAP     ENGL        .7    DIV  PERLND   1     EXTNL  PETINP"
    assert old_prec in text and old_pet in text
    text = text.replace(old_prec, f"WDM  {prec:5d} PREC     ENGLZERO          SAME PERLND   1     EXTNL  PREC")
    text = text.replace(old_pet, f"WDM  {pet:5d} PETI     ENGL              SAME PERLND   1     EXTNL  PETINP")
    (model / uci).write_text(text.replace("test10", uci.split(".")[0].lower()))


@pytest.fixture
def model(prepared, tmp_path) -> Path:
    shutil.copytree(prepared, tmp_path / "model")
    return tmp_path / "model"


def test_hspf_reads_what_was_written(model, tmp_path):
    """Every hour's precipitation and input potential ET the segment read are the CSV's values, to the bit of WDM's
    single precision (the wrapper's SI value is HSPF's REAL times its factor); a day's mean with fluxes = "update"
    is the day's sum; and stock HSPF runs the same UCI to its end."""
    csv = tmp_path / "forcing.csv"
    write_forcing_csv(csv)
    write_csv(csv, model / "test.wdm", {"PREC": 901, "PETINP": 902}, hspf=STEP)
    reading(model, "WDM10.UCI", 901, 902)
    rain, pet = forcing()
    m = HspfBmi()
    cfg = tmp_path / "wdm10.toml"
    cfg.write_text(f'uci = "{(model / "WDM10.UCI").as_posix()}"\nrun_dir = "{(tmp_path / "run").as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = 3600\n')
    m.initialize(str(cfg))
    try:
        fp, fe = m._vars[PREC].factor[0], m._vars[PET].factor[0]
        k = 0
        while m.get_current_time() < m.get_end_time():
            m.update()
            assert m.get_value(PREC, np.empty(1))[0] == float(np.float32(rain[k])) * fp, k
            assert m.get_value(PET, np.empty(1))[0] == float(np.float32(pet[k])) * fe, k
            k += 1
        assert k == HOURS and (rain > 0).sum() > 500
    finally:
        m.finalize()

    cfg.write_text(f'uci = "{(model / "WDM10.UCI").as_posix()}"\nrun_dir = "{(tmp_path / "daily").as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = 86400\nfluxes = "update"\n')
    m = HspfBmi()
    m.initialize(str(cfg))
    try:
        for day in range(HOURS // 24):
            m.update()
            inches = m.get_value(PREC, np.empty(1))[0] * 86400 / 0.0254
            assert inches == pytest.approx(rain[24 * day : 24 * day + 24].sum(), rel=1e-6, abs=1e-9), day
    finally:
        m.finalize()
    run_stock(model, "WDM10.UCI")


def test_a_new_file_and_interval_starts(model, tmp_path):
    """A CSV dated by interval starts gives the same file contents as one dated by ends, and a WDM file that doesn't
    exist is made: TEST10 reads it as a second WDM file (WDM2)."""
    for times in ("end", "start"):
        write_forcing_csv(tmp_path / f"{times}.csv", times)
        start, step, cols = read_csv(tmp_path / f"{times}.csv", times)
        assert (start, step) == (datetime(1976, 1, 1), 3600)
        assert np.array_equal(cols["PREC"], forcing()[0])
    new = model / "forcing.wdm"
    write_csv(tmp_path / "start.csv", new, {"PREC": 11, "PETINP": 12}, times="start", hspf=STEP)
    assert new.stat().st_size > 0
    # a second WDM file (HSPF's WDM is WDM1)
    text = (model / "TEST10.UCI").read_text().replace("WDM        21   test.wdm",
                                                      "WDM        21   test.wdm\nWDM2       23   forcing.wdm")
    (model / "TEST10.UCI").write_text(text)
    reading(model, "NEW10.UCI", 11, 12)
    text = (model / "NEW10.UCI").read_text()
    (model / "NEW10.UCI").write_text(text.replace("WDM     11 PREC", "WDM2    11 PREC")
                                     .replace("WDM     12 PETI", "WDM2    12 PETI"))
    m = HspfBmi()
    cfg = tmp_path / "new10.toml"
    cfg.write_text(f'uci = "{(model / "NEW10.UCI").as_posix()}"\nrun_dir = "{(tmp_path / "run").as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = 3600\n')
    m.initialize(str(cfg))
    try:
        rain = forcing()[0]
        for k in range(48):
            m.update()
            assert m.get_value(PREC, np.empty(1))[0] == float(np.float32(rain[k])) * m._vars[PREC].factor[0]
    finally:
        m.finalize()


def test_what_the_writer_refuses(model, tmp_path):
    wdm = model / "test.wdm"
    one = lambda dsn, **kw: Series(dsn, kw.pop("values", np.ones(24)), kw.pop("start", datetime(1976, 1, 1)),  # noqa
                                   kw.pop("step", 3600), "PREC", **kw)
    with pytest.raises(Exception, match="dataset_exists"):
        write_wdm(wdm, [one(39)], hspf=STEP)  # TEST10's own precipitation
    with pytest.raises(ValueError, match="whole minutes"):
        write_wdm(wdm, [one(903, step=90)], hspf=STEP)
    with pytest.raises(ValueError, match="single precision"):
        write_wdm(wdm, [one(903, values=np.array([1.0, np.nan]))], hspf=STEP)
    with pytest.raises(ValueError, match="its own number"):
        write_wdm(wdm, [one(903), one(903)], hspf=STEP)
    bad = tmp_path / "gap.csv"
    bad.write_text("time,PREC\n1976-01-01 01:00,0\n1976-01-01 02:00,0\n1976-01-01 04:00,0\n")
    with pytest.raises(ValueError, match="evenly spaced"):
        write_csv(bad, wdm, {"PREC": 903}, hspf=STEP)
    good = tmp_path / "good.csv"
    good.write_text("time,PREC\n1976-01-01 01:00,0\n1976-01-01 02:00,0\n")
    with pytest.raises(ValueError, match="no column RAIN"):
        write_csv(good, wdm, {"RAIN": 903}, hspf=STEP)


def test_the_command(model, tmp_path, capsys):
    csv = tmp_path / "forcing.csv"
    write_forcing_csv(csv)
    assert main(["wdm", str(csv), str(model / "test.wdm"), "--dsn", "PREC=905", "--hspf", str(STEP)]) == 0
    assert "905" in capsys.readouterr().out
    assert tool(STEP)[0].is_file() and STOCK.is_file()
