# Changelog

## 0.6.0 (2026-12-26)

Upgrading: run `hspf-bmi build` again. The build format is now 5, so a build made by 0.5.0 or earlier is refused,
and the build now also makes the WDM writer and, where its library compiles, HEC-DSS.

New:

- Fluxes as means over the whole update: with `fluxes = "update"` in the configuration, every flux HSPF keeps as a
  total over its interval (water, heat, sediment and dissolved substances, and what a demand took) is its sum over the
  update's HSPF steps, added in float64 in step order after conversion to SI, divided by the number of steps, for any
  `time_step` that is a whole number of HSPF's. HSPF pauses at each of its steps, so it runs in the inspans of a run
  stepped every step. A reach's step-end outflow rate, temperatures and concentrations stay the values at the pause.
  The default, `fluxes = "step"`, is unchanged.
- The meteorological inputs each operation read over HSPF's last step are outputs (22, in SI): PERLND and IMPLND
  precipitation, input potential ET (`PETINP`), gage and corrected air temperature (`GATMP`, `AIRTMP`), dewpoint
  (`DTMPG`), wind (`WINMOV`) and solar radiation (`SOLRAD`); RCHRES precipitation, potential evaporation (`POTEV`),
  gage and corrected air temperature, dewpoint, wind, solar radiation and cloud cover. Each is the word the section
  that reads it keeps it in, after the UCI's factor and HSPF's own unit conversion (PERLND and IMPLND: inches, deg F,
  miles and langleys per interval in both unit systems; RCHRES: ft or m, deg C, m and langleys per interval, cloud
  cover in tenths); a langley is HSPF's 10 kcal/m2. With `fluxes = "update"` each is a mean over the update. NaN
  where the operation doesn't read the input. A build made by an earlier hspf-bmi (format 4) is refused: run
  `hspf-bmi build` again (its OSV map now holds ATEMP's and SNOW's words).
- Writing a WDM file from a forcing: `hspf-bmi wdm` (and `hspf_bmi.wdm`) writes a CSV's columns, or arrays, into
  new datasets of a WDM file with RESPEC's WDM library, through `hspf-bmi-wdm`, a program `hspf-bmi build` now
  builds. Values are stored as the single-precision numbers given, to the bit, from the start of the first interval
  (a CSV's times are interval ends unless `--times start`), at a step of whole minutes up to a day. Each dataset
  gets the attributes HSPF gives a dataset it makes (TCODE, TSSTEP, TGROUP years, TSBYR the decade's first year,
  TSFORM, TSTYPE and IDCONS).

Changed:

- HEC-DSS is in the default build. `hspf-bmi build` links RESPEC's HSPDSS library and the HEC-DSS library in its
  source unless that library doesn't compile or link with the compiler, when it builds with the stubs (HSPNODSS) and
  says so. `BUILD.txt` records which. On a build without HEC-DSS, a model whose FILES block names a DSS file is
  refused at initialize. `HSPFBMI_DSS=1` requires HEC-DSS, `HSPFBMI_DSS=0` leaves it out. Results of models without
  DSS files are unchanged, byte for byte.

## 0.5.0 (2026-12-25)

New:

- PERLND's water budget store by store. Twelve new outputs (m s-1, each a mean over HSPF's last step): infiltration
  (`INFIL`), the inflows to the upper zone, interflow storage, lower zone and active groundwater (`UZI`, `IFWI`,
  `LZI`, `AGWI`), percolation from the upper zone (`PERC`), and actual ET from each place it is taken (`CEPE`,
  `SURET`, `UZET`, `LZET`, `AGWET`, `BASET`), whose sum is `TAET`. HSPF's inflow to groundwater (GWI) is not in its
  state; it is `AGWI` plus `IGWI`, which DEEPFR splits. `docs/standard-names.md` lists the names: one
  (`soil_surface_water__infiltration_volume_flux`) is on the CSDMS registry.
- PERLND's lateral inflows are outputs: to surface storage, the upper zone, interflow storage, the lower zone and
  active groundwater (`SURLI`, `UZLI`, `IFWLI`, `LZLI`, `AGWLI`; `~lateral~incoming`, m s-1), from the UCI's EXT
  SOURCES or an upslope segment through a MASS-LINK, and zero where neither gives one. With them a segment's balance
  closes where a UCI routes water between segments, and each store's: `LZLI` joins percolation and infiltration
  before HSPF splits them between the lower zone and groundwater, so GWI is `PERC` + `INFIL` + `LZLI` less `LZI`.
- PERLND lateral inflows the UCI reads from a WDM file can be set, as reach inflows can: each EXT SOURCES entry into a
  segment's `EXTNL SURLI`, `UZLI`, `IFWLI`, `LZLI` or `AGWLI` is a point of a new grid after the demands' (or the
  inflows', or grid 3), and `boundary_water__volume_flux` (m s-1) is NaN while the entry gives its dataset and holds a
  value set from the next update until it is set again. The wrapper sets the entry's transform (A 0, B the depth
  over one HSPF step, inches). `laterals()` gives each one's segment, member and dataset. A saved state holds them
  under `laterals`; a 0.4.0 state has none and loads with each as the UCI gives it.

Fixed:

- Two EXT SOURCES entries from one WDM dataset into one input are refused when the first replaces the input and the
  second adds to it, as they already were when both add. HSPF keeps the names of only the last, so the entry found
  could be the other one; the check compared the instructions' access mode (`INMODE`), which differs when nothing
  else writes the input (a headwater reach's `IVOL`, or a PERLND's lateral inflow).

Tests and docs:

- `tests/test_balance.py`: over each hourly step of TEST10's January to April, active groundwater changes by `AGWI`
  less `AGWO`, `BASET` and `AGWET`, the lower zone by `LZI` less `LZET`, and the upper zone and interflow storage
  together by `UZI` and `IFWI` less `PERC`, `UZET` and `IFWO`, each within 1e-6 of its terms; `TAET` is its parts;
  `AGWI` plus `IGWI` is `PERC` plus `INFIL` less `LZI`. The upper zone and interflow close only as a pair: where
  interflow storage and its inflow come to under 2e-5 inches, HSPF's INTFLW empties them into the upper zone, and
  that move is none of its fluxes. The whole segment's balance and each store's also run on LATR10, TEST10 with a
  tenth of its rain added to PERLND 1 as each of its five lateral inflows through EXT SOURCES.
- `tests/test_laterals.py`: on LATR10, each lateral inflow set is what HSPF reads into its store, through hourly
  and daily windows; NaN gives the dataset back; negative, infinite and duplicated entries are refused; a saved run
  with a lateral inflow set loads and carries on as the saved one did.
- `docs/bmi.md` has a section on PERLND lateral inflows, and lists PERLND's irrigation and snowpack as not yet exposed.

## 0.4.0 (2026-12-25)

New:

- Reach outflow demands can be set. Each `OUTDGT(k)`, the time-varying component of the demand of the one exit whose
  `ODGTFG` is k, is a point of a new grid after the reach inflows' (grid 3 with no inflows that can be set, grid 4
  with them): `channel_water__diversion_demand_volume_flow_rate` (m3 s-1) is NaN while the UCI's demand holds, and a
  value set holds from the next update until it is set again. Where no time series gives it, the wrapper writes it
  into the reach's OSV, as HSPF's special actions do, and NaN writes back the value `HYDR-INIT` gave it; where an
  EXT SOURCES entry from a WDM file into `EXTNL OUTDGT k` gives it, through the entry's transform, as for an inflow.
  A new output on the same grid, `channel_water__diversion_volume_flow_rate`, is what each demand took (its exit's
  `OVOL` over HSPF's last step), less than the demand when the reach runs dry. `demands()` gives each one's reach,
  exit, k and WDM entry. Left as built: demands by category, an `OUTDGT(k)` several exits use, one `FUNCT` 4 makes a
  target volume, and one fed from anywhere but a single WDM entry. The reach inflows, grid 3 and `boundaries()` are
  as in 0.3.0.
- A saved state holds the demands under `demands`. A 0.3.0 state has none and loads with each demand as the UCI
  gives it; a state that holds another number of inflows or demands than the model has is refused.

Tests and docs:

- `tests/test_demands.py`: TEST10 with a second exit on reach 5. A demand set at the pause before 1976/06/01 writes
  the files stock HSPF writes with a special action setting it on that date; the OSV and WDM-entry ways give the same
  run; what a demand took, met and unmet; NaN; saving and loading; the demands left as built.
- bmi-tester runs on BOTH10, TEST10 with two reach inflows and that demand, so it covers the new output.
- `docs/bmi.md` has a section on reach outflow demands.

## 0.3.0 (2026-12-24)

Changes that need something of the user:

- Build HSPF again after upgrading (`hspf-bmi build`). The hooks have three new commands (`want`, `gather` and
  `replay`), and the build's format is now 4; `initialize` refuses an older build and says so.

New:

- A run's state can be saved and loaded: `save_state(path)`, `load_state(path)`, `get_state()` and `set_state(bytes)`,
  as in swatplus-bmi (not part of BMI 2.0). The state is the run that reached the pause: the model's files and the HSPF
  build by SHA-256, the time step, and each word the wrapper wrote into HSPF's memory, by pause. A load runs HSPF from
  START to the saved pause in the same windows and writes those words at their pauses. The new hook command `replay`
  does this without announcing the pauses on the way. The loaded run carries on exactly as the saved run would have:
  on every standard model, daily and hourly, a run loaded at day 200 writes the saved run's files byte for byte (WDM
  and DSS by series). A load takes HSPF's own run time to the saved pause. A state from another build, UCI, set of
  model files, time step or START is refused, and so are a `state.json` without one of its keys and bytes that are not
  `get_state`'s, each with a `ValueError` (docs/state.md). A state saved inside the model's folder is not one of the
  model's files.
- Reads cost less. At `initialize` HSPF is given the OSV addresses the variables use (the new hook command `want`),
  and a read has it write only those words (`gather`), where each read wrote the whole OSV: 42 kB in place of 24 MB on
  the Salinas Valley model's upper half. Each variable is decoded only when it is asked for. TEST10 stepped hourly
  with a read at every pause took 1.6 s for its year, against 9.9 s.

Tests and docs:

- `tests/test_state.py`: every standard model saved at day 200 and loaded, daily and hourly; BOUND10 saved at the
  start, midway, at the last pause and at the end; a loaded run saved again, a load into a run that has gone on, two
  scenarios from one warm-up, a state saved in the model's folder, a held `get_value_ptr` array across a load, a load
  that fails in HSPF, and the states refused.
- The nightly runs the release's wheel check (`tools/check_wheel.py`) on Linux, macOS and Windows, as the publish
  workflow does. 0.2.0's first publish run failed there, on a test that loads a tool the check didn't copy.

## 0.2.0 (2026-12-24)

Changes that need something of the user:

- A reach's outflow, `channel_exit_water_x-section__volume_flow_rate`, is now HSPF's `ROVOL` over its last step, a
  mean like every other flux, so a reach's water balance closes. In 0.1.0 and 0.1.1 that name gave `RO`, the rate at
  the step's end, which is now `channel_exit_water_x-section__step-end_volume_flow_rate`.
- Build HSPF again after upgrading (`hspf-bmi build`). The build's `osvmap.json` now records the format it was made
  in, and `initialize` refuses a build made by an older hspf-bmi and says so, where 0.1.1's build failed with a bare
  `KeyError`.

New:

- Reach inflows can be set. Each EXT SOURCES entry from a WDM file into a reach's `INFLOW IVOL` (or `EXTNL IVOL`, the
  same input in HSPF's RCHRES `EXTNL` group, as TEST09 writes it) is a point of a new grid 3,
  `boundary_water__volume_flow_rate` (m3 s-1): NaN while the entry gives its dataset's values, and a value set holds
  from the next update until set again. The wrapper sets the entry's time series instruction (`A = 0`, `B` = the
  inflow), which HSPF reads again at every inspan, as its own special actions do. `boundaries()` lists each entry's
  reach and dataset. Two entries from one dataset into one reach are refused, since HSPF keeps the names of only the
  last and the one to set can't be told apart; an entry into a reach with HYDR off is not an inflow, since HSPF
  builds no instruction for it. Setting and reading inflows reads no state, so a loop that only sets inflows writes
  no state dumps.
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
- Optional HEC-DSS: `HSPFBMI_DSS=1 tools/build_hspf.sh` (or `hspf-bmi build`) links RESPEC's HSPDSS library and the
  HEC-DSS version 6 library in RESPEC's source, built with gfortran, and writes `dssdump`, which prints a DSS file's
  series. TEST12, TEST12 a day later and TEST14 then join the tests; TEST14's DSS series equal RESPEC's. CI runs
  each OS with and without it. Findings and the recommendation in docs/hecdss.md.
- `initialize` refuses windows that end inside a day where any PERLND but the last to run uses HSPF's IHM
  lower-zone ET option (VLE 2 or 3), whose daily ratio HSPF keeps outside each PERLND's state.
- `initialize` gives an `HspfWarning` when the run's first WDM read starts before its dataset's data, from a
  dataset with a longer step than the run's: HSPF's WDM library places that read's values early, so a stepped run
  differs from the unbroken one. The check reads the dataset's label, not its values, and leaves HSPF's results
  alone.
- Published models: `tools/check_real_model.py` runs a model stock, with no pauses and through HspfBmi daily and
  hourly, and compares every file it writes. USGS's Salinas Valley model (1,506 operations, 75 years hourly) and the
  largest of its Cameron County, Texas models run through it (docs/real-models.md). `tests/test_real_model.py` runs
  the Salinas model's first year when `HSPFBMI_SALINAS` names its folder.
- `examples/daily.py`: TEST10 a day at a time, with water put into a lower zone on one day.
- A nightly CI run: the tests on the locked dependencies and on the newest release of each, on Python 3.11 and 3.14,
  and the Salinas model's first year from USGS's data release. Its badge is in the README.

Fixes:

- The build links `fortran/crintp.f`, which defines `COMMON /CRINTP/` at the largest of the three sizes RESPEC's
  include files give it. Apple's linker (Xcode 15 and later) sized the block from the low 16 bits of each size and
  gave it 129600 bytes of 1388000, so HSPF's time series interpreter wrote past its end, and TEST13 and TEST16
  looped at their first special action. Every other standard test writes the same files as before. On macOS the
  build fails if the linker leaves any COMMON block short (`tools/check_commons.py`).
- START, END and INDELT are read from the columns HSPF reads them from, with HSPF's defaults for blank fields, so
  any character may separate a date's fields. UCIs that write `2022 01  1  1  0` and `INDELT  1: 0`, as USGS's
  Cameron County models do, were refused. An END of 00:00 is the end of that day, as HSPF takes it; it was read as
  the day's start. The dates are GLOBAL's second line, as HSPF takes them, whatever the first says, and a date that
  can't be read is a `ValueError`.
- `set_value` refuses what HSPF can't take: unequal numbers of indices and values, indices out of range or given
  twice, infinities, and values past HSPF's single precision in its own units. An infinite inflow, or one past
  single precision, emptied every reach below it without an error.
- `initialize` stops its HSPF when it raises after starting it, as at an `HspfWarning` made an error; the HSPF was
  left running.
- HSPF's undefined value (-1.0E30) is read as NaN.
- A section is on when its flag is above 0: OXFG and NUTFG of 2 (HSPF's low-water option) gave NaN before.
- NaN set where a variable's section is off is accepted and writes nothing, so setting back what `get_value` gave
  works in every model.

Tests and docs:

- Tests, as in the other wrappers: water balances through the BMI (every PERLND, IMPLND and reach, each hourly step
  for four months of TEST10, worst residual 7e-8 of the terms), exact unit conversions for every kind in both unit
  systems, checked against HSPF's own print factors, the version in every file that names it, and the examples.
- TEST13 and TEST16, and the same started a day later, are in `tests/test_standard_models.py`: stock, unpaused,
  daily and hourly (TEST13 hourly refused: its INDELT is a day). TEST16's daily and hourly `test16.wdm` differ from
  the unbroken run's by less than 1e-8, from WDM's compression tolerance.
- bmi-tester runs on TEST10 with two inflow entries, so it covers the inflow grid too.
- Five HSPF defects as draft issues for RESPEC in `docs/`: `/CRINTP/`'s three sizes, ETLZON's daily ratio kept
  outside the OSV, WTGTVL's first read placed early, HPERPES testing `PEADFG(J)` with `J` unset, and EVAPT zeroing
  only the first canopy layer's `CEPE` (the last two found by reading).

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
