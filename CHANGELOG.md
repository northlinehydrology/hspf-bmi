# Changelog

## Unreleased

- Reach inflows can be set. Each EXT SOURCES entry from a WDM file into a reach's `INFLOW IVOL` is a point of a new
  grid 3, `boundary_water__volume_flow_rate` (m3 s-1): NaN while the entry gives its dataset's values, and a value
  set holds from the next update until set again. The wrapper sets the entry's time series instruction (`A = 0`,
  `B` = the inflow), which HSPF reads again at every inspan, as its own special actions do. `boundaries()` lists each
  entry's reach and dataset.
- bmi-tester runs on TEST10 with two such entries, so it covers the inflow grid too.
- `initialize` refuses windows that end inside a day where any PERLND but the last to run uses HSPF's IHM
  lower-zone ET option (VLE 2 or 3), whose daily ratio HSPF keeps outside each PERLND's state.
- `initialize` gives an `HspfWarning` when the run's first WDM read starts before its dataset's data, from a
  dataset with a longer step than the run's: HSPF's WDM library places that read's values early, so a stepped run
  differs from the unbroken one. The check reads the dataset's label, not its values, and leaves HSPF's results
  alone.

- A reach's outflow, `channel_exit_water_x-section__volume_flow_rate`, is now HSPF's `ROVOL` over its last step, a
  mean like every other flux, so a reach's water balance closes. In 0.1.0 and 0.1.1 that name gave `RO`, the rate at
  the step's end, which is now `channel_exit_water_x-section__step-end_volume_flow_rate`.
- Tests, as in the other wrappers: water balances through the BMI (every PERLND, IMPLND and reach, each hourly step
  for four months of TEST10, worst residual 7e-8 of the terms), exact unit conversions, the version in every file
  that names it, and the examples.
- `examples/daily.py`: TEST10 a day at a time, with water put into a lower zone on one day.
- The three HSPF defects found in the feasibility work, as draft issues for RESPEC in `docs/`.
- Water quality variables, 74 of them, each checked against what HSPF printed for TEST07 or TEST10
  (`tests/test_quality.py`):
  - PERLND soil temperatures (PSTEMP) and outflow temperatures and dissolved oxygen and carbon dioxide (PWTGAS);
    IMPLND outflow temperature, dissolved oxygen and carbon dioxide (IWTGAS);
  - each reach's water temperature, stored heat, heat inflow, outflow and exchange, and heat balance components
    (HTRCH), in degC, J, W and W m-2;
  - PERLND detached sediment storage, detachment, washoff and scour (SEDMNT); IMPLND solids storage and washoff
    (SOLIDS); each reach's suspended sand, silt, clay and total, bed storage, bed depth, and inflow, outflow and
    deposition (SEDTRN), in kg m-2, kg m-3, kg and m;
  - each reach's dissolved oxygen and BOD and their inflow and outflow (OXRX), and its dissolved nitrate, ammonia,
    nitrite and orthophosphate and their inflow and outflow (NUTRX), in kg m-3 and kg s-1.
- A reach's water temperature and PERLND and IMPLND sediment storage can be set.
- HSPF's undefined value (-1.0E30) is read as NaN.
- A section is on when its flag is above 0: OXFG and NUTFG of 2 (HSPF's low-water option) gave NaN before.
- NaN set where a variable's section is off is accepted and writes nothing, so setting back what `get_value` gave
  works in every model.
- The build links `fortran/crintp.f`, which defines `COMMON /CRINTP/` at the largest of the three sizes RESPEC's
  include files give it. Apple's linker (Xcode 15 and later) sized the block from the low 16 bits of each size and
  gave it 129600 bytes of 1388000, so HSPF's time series interpreter wrote past its end, and TEST13 and TEST16
  looped at their first special action. Every other standard test writes the same files as before.
- TEST13 and TEST16, and the same started a day later, are in `tests/test_standard_models.py`: stock, unpaused,
  daily and hourly (TEST13 hourly refused: its INDELT is a day). TEST16's daily and hourly `test16.wdm` differ from
  the unbroken run's by less than 1e-8, from WDM's compression tolerance.
- Optional HEC-DSS: `HSPFBMI_DSS=1 tools/build_hspf.sh` (or `hspf-bmi build`) links RESPEC's HSPDSS library and the
  HEC-DSS version 6 library in RESPEC's source, built with gfortran, and writes `dssdump`, which prints a DSS file's
  series. TEST12, TEST12 a day later and TEST14 then join the tests; TEST14's DSS series equal RESPEC's. CI runs
  each OS with and without it. Findings and the recommendation in docs/hecdss.md.
- Two draft issues for RESPEC in `docs/`: `/CRINTP/`'s three sizes, and EVAPT zeroing only the first canopy
  layer's `CEPE` (found by reading).
- START, END and INDELT are read from the columns HSPF reads them from, with HSPF's defaults for blank fields, so
  any character may separate a date's fields. UCIs that write `2022 01  1  1  0` and `INDELT  1: 0`, as USGS's
  Cameron County models do, were refused. An END of 00:00 is the end of that day, as HSPF takes it; it was read as
  the day's start.

## 0.1.1 (2026-12-24)

- The source distribution holds only hspf-bmi's own files. 0.1.0's also held RESPEC's HSPF source (49.5 MB), from the
  release build's `build/` folder: hatchling drops every `.gitignore` pattern when one matches the project's own
  path, and an unanchored `work/` matched GitHub's runners. `.gitignore` and the sdist include list are anchored at
  the project root, and CI and the release check that the sdist holds only files git tracks
  (`tools/check_sdist.py`). The wheel and the code are unchanged.

## 0.1.0 (2026-12-24)

First release, for HSPF 12.5 (RESPEC tag 12.5.3.0).

- `HspfBmi`, HSPF as a BMI 2.0 model in Python: one unbroken HSPF run paused at the end of each update. Variables
  are the PERLND, IMPLND and RCHRES water states and fluxes in SI units; stores can be set. Fluxes are NaN at time 0;
  a reach's outflow is HSPF's rate at the end of its last step. A UCI with more than one ingroup or with operations
  outside an INGRP block, and a time step that is not a whole number of the ingroup's INDELT, are refused.
- Each instance runs in a copy of the model's folder of its own (a sibling when another live instance runs in the
  folder asked for), and an instance dropped without `finalize` stops its HSPF. HSPF's state is read only when a
  value is asked for, and `get_value_ptr` arrays are read-only.
- The stepping build: RESPEC's HSPF libraries, unchanged, linked with hspf-bmi's main program and its own versions
  of HSPF's coupling hooks `HSPF_INI` and `EXT_UPDATE` (`fortran/`), which pause HSPF at each window and answer
  commands over standard input and output. Without a window it writes what stock HSPF writes.
- Each pause reports the date the ingroup's first operation keeps, at that operation type's own word, which
  `tools/osvmap.py` finds for all eleven types from HSPF's include files.
- `hspf-bmi build` builds stock HSPF and the stepping build from the package's own copy of the build files
  (`HSPFBMI_HOME`); `tools/build_hspf.sh` does the same in a checkout. Runs on Linux, macOS and Windows bash.
- Tests: RESPEC's standard models (TEST04 to TEST11 and TEST15, the same started a day later, and TEST10 writing to
  its WDM file) stock and through HspfBmi at daily and hourly steps, every output file compared with stock HSPF's
  against a table of the differences HSPF's own inspan dependence causes; values against HSPF's printed reports
  (PERLND in English and metric units, RCHRES); set values reaching HSPF's state bit for bit; CSDMS's bmi-tester,
  every stage; every variable name against the pinned CSDMS Standard Names registry.
- Feasibility note (docs/feasibility.md): options for stepping HSPF, the check over the standard tests, and the two
  places HSPF's results already depend on its inspan layout.
- CI on Linux, macOS and Windows; a release workflow that checks the wheel alone on each and publishes to PyPI by
  trusted publishing (`tools/check_wheel.py`, `.github/workflows/publish.yml`).
