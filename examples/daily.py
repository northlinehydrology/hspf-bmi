"""RESPEC's TEST10 a day at a time, with water put into one segment's lower zone on one day.

    uv run python examples/daily.py

HSPF comes from `hspf-bmi build` (or tools/build_hspf.sh in a checkout); `hspf-bmi where` says which build is used.
TEST10 reads what RESPEC's TEST01 to TEST03 write to their shared WDM file, so the example first runs those with stock
HSPF in a scratch folder. HspfBmi then steps TEST10 one day at a time. On day 60 it adds 10 mm to PERLND 1's lower
zone, as a groundwater model might hand water back. Each line shows that store, reach 5's volume and its outflow at
the day's end, and the outflow over HSPF's last hourly step.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from hspf_bmi import HspfBmi
from hspf_bmi.build import find_executable

LZS = "soil_layer~lower_water__depth"
VOL = "channel_water__volume"
Q_END = "channel_exit_water_x-section__step-end_volume_flow_rate"
Q_MEAN = "channel_exit_water_x-section__volume_flow_rate"

step = find_executable()
build = step.parent.parent
stock = build / "stock" / step.name
base = next((build / "src").glob("FORTRAN-*")) / "test" / "hspf" / "standard" / "Base"

with tempfile.TemporaryDirectory(prefix="hspf-bmi-example-") as tmp:
    model = Path(tmp) / "model"
    model.mkdir()
    for f in base.iterdir():  # the UCIs open their data files by lower-case names
        if f.suffix.upper() == ".UCI":
            shutil.copy2(f, model / f.name)
        elif f.suffix.upper() == ".WDM" or re.match(r"TEST\d\dDT\.", f.name, re.I):
            shutil.copy2(f, model / f.name.lower())
    shutil.copy2(build / "hspfmsg.wdm", model / "hspfmsg.wdm")
    for n in ("01", "02", "03"):  # stock HSPF's batch program reads the UCI's name from standard input
        subprocess.run([str(stock)], cwd=model, input=f"TEST{n}.UCI\n", text=True, check=True, capture_output=True)

    cfg = Path(tmp) / "test10.toml"
    cfg.write_text(f'uci = "{(model / "TEST10.UCI").as_posix()}"\nrun_dir = "{(Path(tmp) / "run").as_posix()}"\n'
                   f'hspf = "{step.as_posix()}"\ntime_step = 86400\n')
    m = HspfBmi()
    m.initialize(str(cfg))
    reach5 = m.object_ids(m.get_var_grid(VOL)).index(5)
    print(f"{'day':>4} {'PERLND 1 lower zone (mm)':>25} {'reach 5 volume (m3)':>20} {'outflow at end (m3/s)':>22} "
          f"{'last hour (m3/s)':>17}")
    day = 0
    while m.get_current_time() < m.get_end_time():
        day += 1
        if day == 60:
            lzs = m.get_value(LZS, np.empty(1))
            m.set_value(LZS, lzs + 0.010)
        m.update()
        if day % 30 == 0 or 58 <= day <= 62:
            print(f"{day:>4} {m.get_value(LZS, np.empty(1))[0] * 1000:>25.2f} {m.get_value_ptr(VOL)[reach5]:>20,.0f} "
                  f"{m.get_value_ptr(Q_END)[reach5]:>22.4f} {m.get_value_ptr(Q_MEAN)[reach5]:>17.4f}")
    m.finalize()
