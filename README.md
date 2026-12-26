# hspf-bmi

[![test](https://github.com/northlinehydrology/hspf-bmi/actions/workflows/test.yml/badge.svg)](https://github.com/northlinehydrology/hspf-bmi/actions/workflows/test.yml)
[![nightly](https://github.com/northlinehydrology/hspf-bmi/actions/workflows/nightly.yml/badge.svg)](https://github.com/northlinehydrology/hspf-bmi/actions/workflows/nightly.yml)
[![PyPI](https://img.shields.io/pypi/v/hspf-bmi)](https://pypi.org/project/hspf-bmi/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25604520.svg)](https://doi.org/10.5281/zenodo.25604520)

A Basic Model Interface ([BMI 2.0](https://bmi.readthedocs.io), CSDMS) for HSPF, the Hydrological Simulation
Program - FORTRAN. HSPF runs once, start to end, as it always does; the wrapper pauses it at the end of each window (a
day, for a coupled basin model) through HSPF's own external-coupling hooks, so a driver can read and set its water
states between windows and run it beside other models. Output stepped through the wrapper is stock HSPF's.

**hspf-bmi is not affiliated with or endorsed by the U.S. Environmental Protection Agency, the U.S. Geological
Survey or RESPEC.** It is named for HSPF so that people looking for that model can find it.

**Status:** 0.6.0, released 2026-12-26 ([PyPI](https://pypi.org/project/hspf-bmi/),
[Zenodo](https://doi.org/10.5281/zenodo.25604520)), alpha: the interface may still change. It works with HSPF 12.5
(RESPEC's tag 12.5.3.0), built by gfortran on Linux, macOS and Windows ([COMPATIBILITY.md](COMPATIBILITY.md)). What
it has:

- `HspfBmi`, a BMI 2.0 model in Python with seconds as its time unit (below, and [docs/bmi.md](docs/bmi.md));
- the stepping build it runs on: RESPEC's HSPF libraries, unchanged, with hspf-bmi's main program and its versions
  of HSPF's coupling hooks (`fortran/`);
- `hspf-bmi build`, which downloads RESPEC's source, checks it and builds stock HSPF and the stepping build
  (`tools/build_hspf.sh` in a source checkout);
- tests that run RESPEC's standard models stock and through the wrapper and compare every file they write, and CI
  that runs them on Linux, macOS and Windows. Each night CI runs them again, on the locked dependencies and on the
  newest release of each, runs the first year of USGS's Salinas Valley model from its data release, and runs the
  release's own check on a wheel of the commit.

## Why

HSPF is the watershed model EPA and USGS built for continuous simulation of runoff and water quality: pervious and
impervious land segments, snow, soil and groundwater stores, reaches and reservoirs routed through FTABLEs, and their
sediment, heat and chemistry. Many basin studies, TMDLs and regional models (the Chesapeake Bay Program's Phase 5
watershed model among them) are HSPF models.

A coupled basin model needs HSPF to stop each day, hand over its stores and flows, and take changes before going on:
a groundwater model's exchange with the land, a water user's withdrawal from a reach, a power plant's heat. HSPF has
no library to step. It does have hooks, added in 2002 for coupling HSPF to MODFLOW in the Integrated Hydrologic
Model, that let a main program stop it at the start of every inspan. This wrapper fills those hooks in and builds
nothing else into HSPF. BMI is the interface coupling frameworks (CSDMS tools, NOAA's NextGen, eWaterCycle) expect,
and a driver such as [Basin Ledger](https://github.com/northlinehydrology/basinledger) steps BMI models together.

## How it works

1. **The stepping build.** `hspf-bmi build` downloads RESPEC's HSPF source (tag 12.5.3.0, checked by SHA-256) and
   compiles it with gfortran twice: stock HSPF, and the same libraries with hspf-bmi's own main program and hooks.
   `HSPF_INI` caps each inspan at the window; `EXT_UPDATE`, which HSPF calls at the start of every inspan, stops and
   answers commands on standard input until told to go on.
2. **One process per model.** HSPF keeps its state in COMMON blocks, so each `HspfBmi` runs its own HSPF as a
   subprocess. At each pause the wrapper reads every operation's state (HSPF's OSV) and writes any value set through
   the BMI, at word offsets taken from HSPF's include files by the compiler itself (`tools/osvmap.py`).
3. **HSPF's files are its own.** HSPF reads the UCI and its WDM files and writes its reports, plots and WDM output
   as it always does, in a copy of the UCI's folder.

## Use from Python

```bash
pip install hspf-bmi    # or: uv add hspf-bmi
hspf-bmi build          # downloads RESPEC's source, checks it and builds HSPF (needs bash, curl, tar, gfortran)
```

From a checkout: `uv sync`, then `uv run hspf-bmi build`.

```python
import numpy as np
from hspf_bmi import HspfBmi

m = HspfBmi()
m.initialize("test10.toml")        # the UCI, a daily time step (docs/bmi.md)
reaches = m.object_ids(2)          # RCHRES numbers: [1, 2, 3, 4, 5]
m.update()                         # one day of HSPF
q = m.get_value_ptr("channel_exit_water_x-section__volume_flow_rate")   # m3 s-1, per reach
lzs = m.get_value("soil_layer~lower_water__depth", np.empty(1))         # m, per PERLND
m.set_value("soil_layer~lower_water__depth", lzs + 0.01)                # HSPF goes on from the new store
m.update_until(m.get_end_time())
m.finalize()                       # HSPF closes its files and exits
```

```toml
# test10.toml
uci = "model/TEST10.UCI"
time_step = 86400
```

The wrapper exposes the model as built: it adds no operations, connections or time series and changes no tables.

- **Variables** are the states and fluxes of the ingroup's operations, in SI. Water: PERLND stores (canopy, surface,
  upper zone, interflow, lower zone, active groundwater) and fluxes (moisture supply, surface runoff, interflow,
  groundwater outflow, total outflow, deep percolation, potential and actual ET, the flows between the stores and
  actual ET from each, and lateral inflows); IMPLND stores and fluxes; RCHRES
  volume, depth, outflow, inflow, precipitation and evaporation. Water quality: soil and outflow temperatures
  (PSTEMP, PWTGAS, IWTGAS) and a reach's water temperature and heat balance (HTRCH); land sediment (SEDMNT, SOLIDS)
  and a reach's sand, silt and clay (SEDTRN); dissolved oxygen and carbon dioxide in land outflows, and a reach's
  dissolved oxygen, BOD (OXRX) and dissolved nutrients (NUTRX). Water stores (all but the canopy), a reach's water
  temperature and land sediment storage can be set; fluxes are outputs, each a mean over HSPF's last time step (a
  reach's outflow rate at the step's end has a name of its own).
- **Meteorological inputs:** each operation's precipitation, potential ET or evaporation, air temperature (at the
  gage and as used), dewpoint, wind, solar radiation and a reach's cloud cover, as HSPF read them over its last step
  (or with `fluxes = "update"`, as means over the update), in SI. NaN where the operation doesn't read one
  ([docs/bmi.md](docs/bmi.md#meteorological-inputs)).
- **Fluxes over the update:** with `fluxes = "update"` in the configuration, each flux is a mean over the whole
  update, for any time step that is a whole number of HSPF's: HSPF pauses at each of its own steps and the wrapper
  adds the step's fluxes up, so a model stepped daily gives each day's mean outflow, ET and the rest. HSPF then runs in
  inspans of one step, as stepped every step, and writes that run's files
  ([docs/bmi.md](docs/bmi.md#fluxes-over-the-update)).
- **Reach inflows** the UCI reads from a WDM file (EXT SOURCES into a reach's `INFLOW IVOL`, or `EXTNL IVOL`) can be
  set, so another model can put water into a reach: an entry with a factor of 0 adds nothing as built, and gives the
  inflow set from the next update on ([docs/bmi.md](docs/bmi.md#reach-inflows)).
- **Reach outflow demands** can be set, so another model can take water out of a reach: an exit whose time-varying
  demand is HSPF's `OUTDGT`, at 0 as built, gives the demand set from the next update on
  (`channel_water__diversion_demand_volume_flow_rate`). What it took is `channel_water__diversion_volume_flow_rate`,
  less than the demand when the reach runs dry ([docs/bmi.md](docs/bmi.md#reach-outflow-demands)).
- **PERLND lateral inflows** the UCI reads from a WDM file (EXT SOURCES into a segment's `EXTNL SURLI`, `UZLI`,
  `IFWLI`, `LZLI` or `AGWLI`) can be set the same way, so another model can put water into a pervious segment's
  stores, its groundwater among them (`boundary_water__volume_flux`;
  [docs/bmi.md](docs/bmi.md#perlnd-lateral-inflows)).
- **Grids:** one per operation type (0 PERLND, 1 IMPLND, 2 RCHRES), each operation a point, in the order HSPF runs
  them, then a grid each for the reach inflows, the outflow demands and the lateral inflows that can be set, when
  the UCI has any.
- **Names** follow CSDMS Standard Names; [docs/standard-names.md](docs/standard-names.md) lists every variable with
  the HSPF variable it comes from.
- **Refused:** a UCI with more than one ingroup or with operations outside an INGRP block, a time step that is not a
  whole number of the ingroup's step, windows that end inside a day where a PERLND but the last uses HSPF's IHM ET
  option (below; with `fluxes = "update"`, any step shorter than a day), two EXT SOURCES entries from one WDM dataset into one reach's inflow, and a build made by an older
  hspf-bmi.
- **Saving and loading:** `save_state(path)` saves the run at a pause. `load_state(path)` carries on from it in
  another `HspfBmi` (`get_state()` and `set_state(bytes)` do the same as bytes). A warm-up can be run once and each
  scenario started from it. The loaded run writes what the saved run would have, byte for byte. A load runs HSPF
  again from START to the saved pause and takes HSPF's own run time to there ([docs/state.md](docs/state.md)).

[examples/daily.py](examples/daily.py) steps RESPEC's TEST10 a day at a time and puts water into a lower zone on one
day.

## What the tests found

A run paused every day gives HSPF's unbroken run ([docs/feasibility.md](docs/feasibility.md)).
`tests/test_standard_models.py` runs RESPEC's own regression models (TEST04 to TEST11, TEST13, TEST15 and TEST16,
each also started a day later, and TEST10 writing to its WDM file: 23 models; with HEC-DSS, also TEST12, TEST12 a day
later and TEST14) four ways: stock HSPF, the stepping build with no pauses, and HspfBmi at daily and hourly steps.
Every file stock HSPF writes is compared:

- time series files (DISPLY tables, PLTGEN plots) byte for byte;
- printed reports and warnings page by page, and HBN binary output record by record, each byte for byte: HSPF writes
  them as it finishes each inspan, so pages and records for several operations can come out in another order;
- WDM and DSS files by series, since stock HSPF stamps their bytes with the time on every run.

The models cover PERLND, IMPLND and RCHRES with snow, water, sediment, heat, pesticides, nutrients and plankton,
utility operations, special actions, English and metric units, and 30-minute to daily steps. With no pauses, the
stepping build writes what stock HSPF writes. Daily, every model matches except where HSPF's own results already
depend on its inspan layout, in two places the note describes. `initialize` checks for both:

- where the run's first WDM read starts before its dataset's data, at a longer step than the run's, HSPF's WDM
  library places that read's values early, for longer in an unbroken run than in a stepped one. `initialize` warns
  (`HspfWarning`); starting the run a step later clears it (TEST05 and TEST11 warn and differ; started a day later,
  they match);
- the IHM evapotranspiration option keeps a saved local outside HSPF's state, so windows that end inside a day
  would carry one PERLND's ratio to another. `initialize` refuses them where a PERLND but the last uses the option
  (TEST15 hourly). Daily windows, the default, are unaffected.

WDM files can also differ in storage alone: WDM stores a value within 1e-8 of the one before it in the same write as
a repeat, and a stepped run writes in shorter pieces, so it keeps a few such values as computed (TEST16, TEST12).

TEST07 and TEST08 print a different set of repeated warnings when stepped; their results match. The test's table
lists every file allowed to differ, so any other change fails it.

Two published USGS models were run the same way with `tools/check_real_model.py`
([docs/real-models.md](docs/real-models.md)). The Salinas Valley Watershed Model has 1,506 operations in two UCIs and
runs 75 years at an hourly step: it was stepped daily over all 75 years and hourly over the first. The largest of the
Cameron County, Texas models (71 operations, built with HSPF 12.5) was stepped daily and hourly over its two years.
Each UCI writes the HBN records and warnings stock HSPF writes from the same inputs, byte for byte. WDM values differ
only within WDM's own compression tolerance (1e-8). The lower valley reads the upper valley's outflow from the WDM
file: over the 75 years, one hourly value moved by the tolerance changes two of its monthly totals by one bit. The
Cameron County UCI runs as published.

Through the BMI (`tests/test_stepping.py`, `tests/test_balance.py`, `tests/test_units.py`, `tests/test_inflows.py`,
`tests/test_demands.py`, `tests/test_run_folders.py`, `tests/test_state.py`):

- values read through the BMI equal what HSPF printed for them: PERLND stores in English (TEST10) and metric (LATE11)
  units, and a reach's volume, depth and outflow (TEST10);
- over each hourly step for four months of TEST10, every PERLND's, IMPLND's and reach's stores change by what its
  fluxes say, to single precision;
- HSPF's internal units convert to SI exactly, for every kind in both unit systems, and agree with HSPF's own print
  factors;
- a reach inflow set through the BMI is what HSPF adds to the reach, to single precision, whichever way HSPF reads the
  entry's dataset and through daily windows as well as hourly; NaN gives the dataset back, and entries left alone change
  nothing, bit for bit;
- a reach outflow demand set through the BMI writes the files stock HSPF writes when its own special action sets the
  same demand on the same date (TEST10 with a second exit on reach 5), whether the wrapper writes it into the reach's
  state or into an entry's transform; what it took is the demand while the reach can meet it, and less once the
  reach runs dry;
- every water quality variable equals what HSPF printed for it (`tests/test_quality.py`, TEST07 and TEST10 stepped
  hourly): states at each month's and the year's end, and fluxes summed over each month and the year, to half a unit
  of the last printed digit;
- a value set reaches HSPF's state bit for bit in HSPF's own type (REAL, and RCHRES's DOUBLE PRECISION volume), and
  HSPF computes from it;
- writing every store back at every pause leaves TEST10's results unchanged, and the same test fails when one store
  is written one bit off;
- fluxes are NaN before the first step, `update_until` refuses a time inside a step before running, and
  `get_value_ptr` arrays are read-only and current;
- each instance runs in a copy of its own, a run folder inside the model's folder is never copied into itself, and
  an instance dropped without `finalize` stops its HSPF;
- with `fluxes = "update"`, each update's mean of every flux is the sum of an hourly run's values over its steps,
  divided by their number, bit for bit, at updates of 1, 7, 24 and 72 hours, and a daily run writes the hourly run's
  files byte for byte (`tests/test_update_fluxes.py`);
- a run saved at a pause, loaded into a new instance and run to the end writes the saved run's files byte for byte
  (WDM and DSS files by series) and reads its values bit for bit: every standard model daily and hourly, saves at
  the run's start and end, values set before the save, and scenarios started from one saved warm-up.

CSDMS's bmi-tester passes every stage on TEST10 with two reach inflows and an outflow demand
(`tools/bmi_conformance.py`), and every variable name is checked against the pinned CSDMS Standard Names registry
(`tests/test_standard_names.py`).

## Writing a WDM file

HSPF reads its meteorological inputs from WDM files. `hspf-bmi wdm` writes a CSV's columns into one, each as a new
dataset, with RESPEC's own WDM library, the one HSPF reads with. The build includes a small program on that library,
`hspf-bmi-wdm`, so no Windows tools are needed:

```bash
hspf-bmi wdm forcing.csv model.wdm --dsn PREC=101 --dsn PETINP=102
```

The CSV's first column holds the times, evenly spaced, from a minute to a day apart. They are the ends of the
intervals, as HSPF dates them (`1976-01-01 01:00` is 1976's first hour, and `24:00` is read as the next day's 00:00),
or their starts with `--times start`. The values go in as given, in single precision. They must be in the units the
UCI's EXT SOURCES entry expects (its ENGL or METR, factor and transformation). Each dataset is made the way HSPF makes
a missing output dataset (`HRINWDM.FOR`), with the column's first four characters as its TSTYPE; a dataset number
the file already has is refused. From Python, `hspf_bmi.wdm.write_csv` does the same, and `write_wdm` writes arrays.
`tests/test_wdm.py` writes an hourly year of precipitation and potential ET, points TEST10's segment at them, and
checks through the wrapper's meteorological inputs that HSPF read every hour's value to the bit.

## Build HSPF

```bash
tools/build_hspf.sh      # or, from an installed package: hspf-bmi build
```

The build needs bash, curl, tar, Python 3 and gfortran (GCC 13 in CI, 16 on macOS) and writes `build/` (not in the
repository; `hspf-bmi build` writes the same to `HSPFBMI_HOME` or the platform's data folder): `stock/hspf`,
`step/hspf`, the WDM writer `hspf-bmi-wdm`, HSPF's message file, the OSV map and RESPEC's source with its test
models. On Windows it runs in an MSYS2
or Git bash with gfortran on the PATH. Both programs read and write HEC-DSS files through the HEC-DSS library in
RESPEC's source ([docs/hecdss.md](docs/hecdss.md)). If that library doesn't compile or link with your gfortran, the
build says so and carries on without it, and a model that names a DSS file is refused at initialize;
`HSPFBMI_DSS=1` makes HEC-DSS required (the build fails instead) and `HSPFBMI_DSS=0` leaves it out. `BUILD.txt`
records which. On macOS the
build fails if the linker leaves any of HSPF's COMMON blocks short (`tools/check_commons.py`, docs/real-models.md).

## Tests

```bash
uv run pytest
```

The tests run RESPEC's standard test models from the downloaded source and skip without the build (`HSPFBMI_BUILD`
points to another one; `HSPFBMI_REQUIRE=1` makes them fail instead). The whole suite takes about six minutes on an Apple
M-series Mac; the longest part is `tests/test_state.py`, which saves and loads every standard model daily and hourly.
`uv run python -I tools/check_stepping.py --late` runs the stepping build directly over the same models at any window
and writes a table of results. `tests/test_real_model.py` runs the first year of the Salinas Valley model, stock and
stepped daily, when `HSPFBMI_SALINAS` names a folder holding it ([docs/real-models.md](docs/real-models.md)); it takes
about a minute and a half. `tests/test_rules.py` checks the IHM window rule and the first-read check on stand-ins for
HSPF, and `tests/test_check_real_model.py` the comparison tool's own logic; neither needs the build.

## Prior work

CSDMS lists HSPF as not BMI compliant, and we know of no other interface that steps Fortran HSPF from outside.
[HSP2](https://github.com/respec/HSPsquared) is RESPEC's Python reimplementation of HSPF for EPA.
[PyHSPF](https://github.com/djlampert/PyHSPF) builds HSPF models and runs HSPF from Python.
[wdmtoolbox](https://github.com/timcera/wdmtoolbox) and [hspfbintoolbox](https://github.com/timcera/hspfbintoolbox)
read HSPF's WDM files and binary output; hspf-bmi's tests use wdmtoolbox to compare WDM files by series.

Thanks to RESPEC for maintaining HSPF and publishing its source and standard tests, and to the EPA and USGS
developers behind it, including the coupling hooks this wrapper fills in.

## AI use

hspf-bmi is designed and directed by Andrew Sommerlot and built with an AI coding assistant (Claude, by Anthropic),
which wrote most of the code, tests and documentation under his direction and review.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Supported HSPF versions and how
a new one is added are in [COMPATIBILITY.md](COMPATIBILITY.md).

## Citing, license

BSD 3-Clause (see LICENSE), copyright Andrew Sommerlot. HSPF is public-domain software developed for the U.S. EPA
and USGS and maintained by RESPEC; it is not included here, and the build script downloads RESPEC's source.
Citation details are in [CITATION.cff](CITATION.cff). Each release is archived on Zenodo; the DOI
[10.5281/zenodo.25604520](https://doi.org/10.5281/zenodo.25604520) cites all versions.
