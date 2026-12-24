# hspf-bmi

A Basic Model Interface ([BMI 2.0](https://bmi.readthedocs.io), CSDMS) for HSPF, the Hydrological Simulation
Program - FORTRAN. HSPF runs once, start to end, as it always does; the wrapper pauses it at the end of each window (a
day, for a coupled basin model) through HSPF's own external-coupling hooks, so a driver can read and set its water
states between windows and run it beside other models.

**Status:** 0.1.0.dev0, pre-alpha, not yet released. Tested with HSPF 12.5 built by gfortran on macOS 14 (Apple
silicon).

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

## Why

HSPF is the watershed model EPA and USGS built for continuous simulation of runoff and water quality: pervious and
impervious land segments, snow, soil and groundwater stores, reaches and reservoirs routed through FTABLEs, and their
sediment, heat and chemistry. Many basin studies, TMDLs and regional models (the Chesapeake Bay Program's Phase 5
watershed model among them) are HSPF models. A coupled basin model needs HSPF to stop each day, hand over its stores and flows, and take
changes before going on. HSPF has no library to step. It does have hooks, added in 2002 for coupling HSPF to MODFLOW
in the Integrated Hydrologic Model, that let a main program stop it at the start of every inspan. This wrapper fills
those hooks in and builds nothing else into HSPF.

## What the tests found

A run paused every day gives HSPF's unbroken run (`docs/feasibility.md`, `tools/check_stepping.py`). On RESPEC's
standard test models, paused daily, the time series files are byte-identical to stock HSPF's unbroken run and the
reports hold the same pages, in another order where several operations print in one inspan. That covers PERLND,
IMPLND and RCHRES with snow, water, sediment, heat and chemistry, special actions, English and metric units, and
30-minute to daily steps. The exceptions are HSPF's own: its results already depend on its inspan layout in two
places, both described in the note, and the wrapper's rules keep a run clear of them:

- an input dataset with no value at the run's first point is shifted one interval in HSPF's first inspan only, so
  datasets should start before the run does;
- the IHM evapotranspiration option keeps a saved local outside HSPF's state, so windows shorter than a day differ
  for it. Daily windows, the default, do not.

Through the BMI (`tests/test_stepping.py`): TEST10 stepped daily and hourly matches stock HSPF's unbroken run; getting
and setting back every input at every pause leaves it bit for bit unchanged; PERLND stores read through the BMI
equal what HSPF printed for them. CSDMS's bmi-tester passes every stage (`tools/bmi_conformance.py`).

## The BMI

The wrapper exposes the model as built (`docs/bmi.md`). It adds no operations, connections or time series and
changes no tables.

- **Variables** are the water states and fluxes of the ingroup's operations, in SI: PERLND stores (canopy, surface,
  upper zone, interflow, lower zone, active groundwater) and fluxes (moisture supply, surface runoff, interflow,
  groundwater outflow, total outflow, deep percolation, potential and actual ET); IMPLND stores and fluxes; RCHRES
  volume, depth, outflow, inflow, precipitation and evaporation. Stores can be set; fluxes are outputs.
- **Grids:** one per operation type, each operation a point, in the order HSPF runs them.
- **Names** follow CSDMS Standard Names; `docs/standard-names.md` lists every variable with the HSPF variable it
  comes from.
- **Refused:** a UCI with more than one ingroup, and a time step that is not a whole number of the ingroup's step.

## How it works

1. **The stepping build.** `tools/build_hspf.sh` downloads RESPEC's HSPF source (tag 12.5.3.0, checked by SHA-256)
   and compiles it with gfortran twice: stock HSPF, and the same libraries with hspf-bmi's own main program and
   hooks (`fortran/`). `HSPF_INI` caps each inspan at the window; `EXT_UPDATE`, which HSPF calls at the start of
   every inspan, stops and answers commands on stdin until told to go on.
2. **One process per model.** HSPF keeps its state in COMMON blocks, so each `HspfBmi` runs its own HSPF as a
   subprocess (`engine.py`). At each pause the wrapper reads every operation's state (HSPF's OSV) and writes any
   value set through the BMI, at word offsets taken from HSPF's include files (`tools/osvmap.py`).
3. **HSPF's files are its own.** HSPF reads the UCI and its WDM files and writes its reports, plots and WDM output
   as it always does, in a copy of the UCI's folder.

## Install and build

```bash
uv sync
```

```bash
tools/build_hspf.sh
```

The build needs gfortran (GCC 16 was used), curl, tar and python3, and writes `build/` (not in the repository):
`build/stock/hspf`, `build/step/hspf`, HSPF's message file and the OSV map. HEC-DSS is not built.

## Tests

```bash
uv run pytest
```

The tests run RESPEC's standard test models from the downloaded source, and skip without the build
(`HSPFBMI_BUILD` points elsewhere). `uv run python -I tools/check_stepping.py --late` runs the full stepping check
over the standard tests.

## License

BSD 3-Clause (LICENSE). HSPF is public-domain software developed for the U.S. EPA and USGS and maintained by
RESPEC; it is not part of this repository, which downloads RESPEC's source to build it. hspf-bmi is not affiliated
with or endorsed by EPA, USGS or RESPEC.
