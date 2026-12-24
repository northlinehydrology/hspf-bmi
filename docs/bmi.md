# The BMI

`HspfBmi` is HSPF 12.5 under BMI 2.0. HSPF runs once, start to end, in its own process; each update lets it run one
window and stops it at the window's end through HSPF's own external-coupling hooks (`docs/feasibility.md`).

## The wrapper exposes the model as built

hspf-bmi is a general wrapper. Coupled basin studies are one use of it; anyone driving HSPF from another program is
another. So it exposes what the UCI already has and builds nothing for a particular use:

- **Variables are the states and fluxes the UCI's PERLND, IMPLND and RCHRES operations already compute**: water,
  temperature and heat, sediment, dissolved oxygen, carbon dioxide and BOD, and dissolved nutrients
  (`docs/standard-names.md` lists them by section). Water stores, a reach's water temperature and land sediment
  storage can be set; fluxes are outputs.
- **It adds no operations, connections, time series or tables, and changes no parameters.** If a coupling needs
  something the UCI does not have (a reach inflow from another model, say), the user builds it into the UCI first.
- **What it changes** is where HSPF's inspans end, and, when a value is set, that one word of the operation's state.
  The user's folder is copied and never touched.
- **What it refuses** is a run that windows cannot pause together: more than one ingroup, operations listed outside
  an INGRP block (HSPF runs each in an ingroup of its own), or a time step that is not a whole number of the
  ingroup's step.
- **What it leaves to the user** are the two places HSPF's own results depend on its inspan layout
  (`docs/feasibility.md`): input datasets should have a value at the run's first point, and windows shorter than a
  day differ for the IHM evapotranspiration option. The wrapper does not check either yet.

## Configuration

```toml
uci = "model/TEST10.UCI"   # the UCI file, relative to this file; HSPF runs in a copy of its folder
run_dir = "runs/test10"     # the working copy; default runs/<uci name> beside this file
time_step = 86400           # seconds per update(): a whole number of the ingroup's INDELT (default one day)
hspf = "build/step/hspf"    # the stepping build; default $HSPFBMI_HSPF, else build/ in a checkout, else hspf-bmi build's
message_file = "build/hspfmsg.wdm"  # HSPF's message file; default beside the build
```

`initialize` copies the UCI's folder into `run_dir` and copies HSPF's message file in if the folder has none. A folder
hspf-bmi made before (it carries a `.hspf-bmi` marker) is emptied and used again; any other existing folder is
refused. If another live `HspfBmi` in the same process runs in that folder, the new one uses a sibling instead
(`test10-2`, `test10-3`, ...), so two instances never share files. The copy leaves out the run folder and any other
folder hspf-bmi made, so `run_dir` may sit inside the model's folder (the default does, when the configuration file
is beside the UCI). `initialize` then starts HSPF in the copy, which reads the UCI, opens its files and stops at the
run's start, before computing anything. The variables are then those of the ingroup's operations.

An instance dropped without `finalize` stops its HSPF when it is garbage-collected, without letting it finish, and
frees its folder.

## Time

Seconds since the UCI's START; the end is its END. `update()` runs one `time_step`; `update_until(t)` runs to a time
that is the end of an update (a whole number of time steps from the start, or the run's end, which may end a shorter
last window). Any other time is refused before anything runs, since a run can't go back. After the last window HSPF has
computed the whole run; `finalize` lets it close its files and exit. Calling `finalize` early also lets HSPF run to
its end, without pausing, so that its output files are complete.

## Values

- **Grids.** Grid 0 holds the ingroup's PERLND operations, grid 1 its IMPLND operations, grid 2 its RCHRES
  operations, each in the order HSPF runs them. They are `points` grids. HSPF's segments and reaches have no
  coordinates, so x is each one's operation number and y is 0. `object_ids(grid)` gives the operation numbers.
- **States** are the values at the pause. **Fluxes** are HSPF's totals over its last time step before the pause,
  divided by that step: a mean rate over the step, not over the update. One is not: a reach's outflow
  (`channel_exit_water_x-section__volume_flow_rate`) is HSPF's `RO`, the outflow rate at the end of its last step
  (`HRCHHYD.FOR`); the volume HSPF moved out over the step weights it with the rate at the step's start. At time 0,
  before HSPF has computed a step, every flux is NaN.
- **Units** are SI. HSPF keeps land water in inches in both unit systems, and RCHRES water in ft3, ft and ft3/s
  (English) or m3, m and m3/s (metric); the wrapper converts by each operation's UUNITS.
- **Temperature and heat.** Temperatures are in degC: HSPF keeps PSTEMP's soil temperatures, PWTGAS's and IWTGAS's
  outflow temperatures and HTRCH's water temperature in degrees C in both unit systems and converts to F only to
  print (`HPERTMP.FOR`, `HPERGAS.FOR`, `HIMPGAS.FOR`, `HRCHHTR.FOR`). HTRCH keeps heat as temperature times volume,
  relative to 0 degC (ft3 or m3 by UUNITS), and its heat balance components in kcal/m2 per interval; the wrapper
  gives heat in J at HSPF's own 1000 kcal per degC m3 of water and 4186.8 J per kcal (the International Table
  calorie, which HSPF's BTU print factors match). Heat flows are W and the components W m-2, positive into the water.
- **Sediment.** HSPF keeps land sediment in short tons per acre in both unit systems (`HPERSED.FOR`,
  `HIMPSLD.FOR`), and a reach's sediment as concentration in mg/l and mass as mg/l times its volume (`HRCHSED.FOR`);
  the wrapper gives kg m-2, kg m-3 and kg. PERLND's total sediment outflow (SOSED) is left out: HSPF's SEDMNT report
  writes its printed total over the print interval, in printed units, into the OSV word the interval value is kept in
  (`HPERSED.FOR`, SDPRT), so the word read at a pause after a report is not the interval's value. Its washoff and
  scour, which add up to it, are both variables.
- **Dissolved substances.** HSPF keeps concentrations in mg/l in both unit systems: dissolved oxygen and carbon
  dioxide (as carbon) in land outflows (`HPERGAS.FOR`, `HIMPGAS.FOR`), a reach's dissolved oxygen and BOD
  (`HRCHOXR.FOR`) and its dissolved nitrate, ammonia and nitrite as N and orthophosphate as P (`HRCHNUT.FOR`). A reach's inflows and outflows of them are mg/l times its volume over the interval, printed at
  6.2428E-05 lb or 1.0E-03 kg per unit (`HRCH.FOR`). The wrapper gives kg m-3 and kg s-1.
- **Sections that are off.** A variable is NaN for an operation whose section is off in its ACTIVITY table (the
  model variable column of `docs/standard-names.md` names the section; NUTRX's ammonia, nitrite and phosphate also
  need TAMFG, NO2FG or PO4FG on), and cannot be set there: a finite value set there is refused, and NaN, the value
  read there, is accepted and writes nothing.
- **Undefined values.** HSPF gives its undefined value, -1.0E30, to a land outflow's temperature or concentration
  over an interval with no outflow (`HPERGAS.FOR`, `HIMPGAS.FOR`) and to a reach's concentrations when it goes dry
  (`HRCHUT.FOR`, ADVECT); the wrapper gives NaN.
- **Checked in English units only.** `tests/test_quality.py` checks every temperature, heat, sediment and dissolved
  substance variable against what HSPF printed for TEST07 and TEST10, which are in English units. No standard model
  runs these sections in metric units, so their metric factors, which are HSPF's own print factors, are not checked
  against a printout.

### Not yet exposed

- **Constituents the UCI names.** RCHRES CONS and GQUAL, PERLND PQUAL and IMPLND IQUAL carry up to 10, 7, 10 and 10
  constituents each, which the UCI names (CONID, GQID, QUALID) and gives units by name only (CONCID, QTYID, with a
  factor CONV). A clean representation needs two things the wrapper does not yet have. Names: a variable for each
  constituent name, built from that name (`channel_water_<name>__mass_concentration`), and NaN in an operation that
  does not carry it; since one operation may hold a name in its third slot and another in its first, the variable
  needs a word for each operation, not one for all. Units: HSPF never converts these, and the strings are free text
  (lb, kg, "#" for bacteria counts), so SI values need a map from each constituent to its unit in the configuration
  file, or the wrapper gives the UCI's own units and says so. Until that is settled they are left out.
- **Others.** PERLND's total sediment outflow (SOSED, above); storages HSPF keeps as concentration times volume
  (a reach's suspended sediment, dissolved oxygen, BOD and nutrients by mass), which are a variable times the reach's
  volume; the process terms of each balance (reaeration, decay, benthal flux, nitrification, volatilization and
  others); outflow through each exit of a reach with several; sediment-associated ammonium and phosphate, and
  atmospheric deposition of nutrients; and the PLANK, PHCARB, MSTLAY, PEST, NITR, PHOS and TRACER sections.

## Setting values

A set value is written into the operation's OSV when HSPF goes on, before any operation copies its state in. Only
values that changed since the pause are written, so setting back what `get_value` gave leaves HSPF's state bit for
bit as it was. A set writes that one value. Values HSPF derives from it keep the values they had at the pause until
HSPF next computes them: setting a reach's volume does not by itself change its depth, surface area or the outflow
HSPF starts the next step from, and setting its water temperature does not change its stored heat (RHEAT, which HSPF
recomputes as TW times VOL at the end of each step).

`get_value_ptr` returns a read-only array the wrapper refreshes at each pause. HSPF's state lives in its own process,
so writing through a pointer could not reach it, and is refused; a value set with `set_value` since the pause shows in
`get_value`, not in that array.

## Cost of a pause

The wrapper reads HSPF's state only when a value is asked for: a run stepped with nothing read writes no state at its
pauses. A read copies every operation's whole state (its OSV) through a file in the run folder: TEST15 stepped hourly
with a read at every pause (8,784 of them) took about 5 s, run included, on an Apple M-series Mac. Reading every hour of a large model for decades moves a lot of data; reading
only selected words is a planned improvement.
