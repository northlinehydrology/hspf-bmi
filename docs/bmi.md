# The BMI

`HspfBmi` is HSPF 12.5 under BMI 2.0. HSPF runs once, start to end, in its own process; each update lets it run one
window and stops it at the window's end through HSPF's own external-coupling hooks (`docs/feasibility.md`).

## The wrapper exposes the model as built

hspf-bmi is a general wrapper. Coupled basin studies are one use of it; anyone driving HSPF from another program is
another. So it exposes what the UCI already has and builds nothing for a particular use:

- **Variables are the states and fluxes the UCI's PERLND, IMPLND and RCHRES operations already compute**: water,
  temperature and heat, sediment, dissolved oxygen, carbon dioxide and BOD, and dissolved nutrients
  (`docs/standard-names.md` lists them by section), the reach inflows and PERLND lateral inflows the UCI already
  reads from a WDM file, and the reach outflow demands it already gives an exit. Water stores, a reach's water
  temperature, land sediment storage and those inflows and demands can be set; fluxes are outputs.
- **It adds no operations, connections, time series or tables, and changes no parameters.** If a coupling needs
  something the UCI does not have, the user builds it into the UCI first. For an inflow from another model, that is
  an EXT SOURCES entry into the reach's `INFLOW IVOL` from any WDM dataset that covers the run, with a factor of 0 so
  that as built it adds nothing ([Reach inflows](#reach-inflows)); for a withdrawal, an exit whose demand is
  `OUTDGT` at 0 ([Reach outflow demands](#reach-outflow-demands)).
- **What it changes** is where HSPF's inspans end and, when a value is set, that one word of the operation's state,
  or for an inflow or demand from a WDM file that entry's transform. The user's folder is copied and never touched.
- **What it refuses** is a run that windows cannot pause together: more than one ingroup, operations listed outside
  an INGRP block (HSPF runs each in an ingroup of its own), or a time step that is not a whole number of the
  ingroup's step. It also refuses windows that end inside a day where any PERLND but the last to run uses the IHM
  lower-zone ET option (PWAT-PARM1 VLE 2 or 3): HSPF keeps that option's daily ratio outside each PERLND's state, so
  a later PERLND's ratio would reach an earlier one (`docs/upstream-issue-etlzon-lzrat.md`). With `fluxes =
  "update"` HSPF's windows are its own steps, so on a model with a step shorter than a day that option is refused
  whatever the time step ([Fluxes over the update](#fluxes-over-the-update)).
- **What it warns about** is the other place HSPF's own results depend on its inspan layout
  (`docs/feasibility.md`): the run's first WDM read starting before its dataset's data, from a dataset with a longer
  step than the run's. HSPF's WDM library places that read's values early, for GETWDM's first 500 values unbroken
  and for the first window stepped (`docs/upstream-issue-wtgtvl-first-read.md`). `initialize` gives an
  `HspfWarning` naming the dataset. Starting the run a step later, or extending the dataset back a step, clears it.
  The check asks the WDM library where the dataset starts without reading its values, which would change what
  HSPF's own first read gets.

## Configuration

```toml
uci = "model/TEST10.UCI"   # the UCI file, relative to this file; HSPF runs in a copy of its folder
run_dir = "runs/test10"     # the working copy; default runs/<uci name> beside this file
time_step = 86400           # seconds per update(): a whole number of the ingroup's INDELT (default one day)
fluxes = "step"             # a flux is a mean over HSPF's last step ("step", the default) or the update ("update")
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
  divided by that step: a mean rate over the step, not over the update. With `fluxes = "update"` they are means
  over the whole update ([Fluxes over the update](#fluxes-over-the-update)). So a reach's outflow
  (`channel_exit_water_x-section__volume_flow_rate`) is HSPF's `ROVOL` over the step, and with the inflow,
  precipitation and evaporation it closes the reach's water balance. HSPF's outflow rate at the end of the step, `RO`
  (`HRCHHYD.FOR`), is `channel_exit_water_x-section__step-end_volume_flow_rate`. At time 0, before HSPF has computed
  a step, every flux is NaN.
- **Units** are SI. HSPF keeps land water in inches in both unit systems, and RCHRES water in ft3, ft and ft3/s
  (English) or m3, m and m3/s (metric); the wrapper converts by each operation's UUNITS.
- **Meteorological inputs** each operation read over the step (precipitation, potential ET, air temperature,
  dewpoint, wind, solar radiation and a reach's cloud cover) are outputs too
  ([Meteorological inputs](#meteorological-inputs)).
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
  others); outflow through each exit of a reach with several; PERLND's irrigation (IRRIG) and snowpack (SNOW); sediment-associated ammonium and phosphate, and
  atmospheric deposition of nutrients; and the PLANK, PHCARB, MSTLAY, PEST, NITR, PHOS and TRACER sections.

## Fluxes over the update

HSPF keeps each flux as a total over its last interval and overwrites it at the next, so a run paused once a day
holds only the day's last step. With `fluxes = "update"` the wrapper pauses HSPF at each of its own steps inside
each update, reads every flux there, and gives each one's mean over the update: the sum of its values over the
update's steps, divided by the number of steps. Multiplied by the update's length, that is the update's total. It
works with any `time_step` that is a whole number of HSPF's steps, and the run's last update may have fewer steps.
The values are added in float64, in step order, after the same conversion to SI that `get_value` makes, so each mean
is bit for bit the sum of the values a run stepped every HSPF step would read, divided by their number. States, a
reach's step-end outflow rate (`RO`), temperatures and concentrations are the values at the pause, as without it.

What it costs is HSPF's inspans: they are one HSPF step long, as in a run stepped every HSPF step, so HSPF writes
that run's files (the same values as a daily run, its report pages in that run's order; `docs/feasibility.md`), and
the IHM ET option is refused on a model whose step is shorter than a day. Each HSPF step's pause reads the fluxes'
words from HSPF (one `gather`), which a run with `fluxes = "step"` reads only when a value is asked for.

Why not HSPF's own totals: HSPF keeps flux totals over its printout periods (PERLND's `PERACC` adds each interval to
the day's total, the day's to the month's, the month's to the year's), but only for an operation with printout or
binary output in its PRINT-INFO or BINARY-INFO, only over the day, month and print year, and in single precision. It
resets each total at its period's last interval, after printing it and before the inspan ends, so a pause at
midnight finds the day's total already zero and the month's holding it rounded into the month so far; the last day of
a print year is in none of them. A pause can't recover an update's total from them. And HSPF keeps no value from
inside an inspan anywhere else the wrapper could read without adding time series to the UCI. So a mean over the
update needs a pause at each step. A model using the IHM option on a step shorter than a day can have neither: its
results need each PERLND's whole day in one inspan (`docs/upstream-issue-etlzon-lzrat.md`).

`tests/test_update_fluxes.py` checks each update's mean of every summed flux against an hourly run with `fluxes =
"step"`, bit for bit, at updates of one hour, 7 hours, one day and 3 days over 20 days of TEST10 (the 7-hour and
3-day runs end with a shorter update), that every other variable is the hourly run's at the update's end, that a
daily run with `fluxes = "update"` writes the hourly run's files byte for byte, and that a saved run loads with the
same means.

## Meteorological inputs

Each operation's meteorological inputs are outputs: the value it read from its time series over HSPF's last step,
after the UCI's factor (MFACT) and HSPF's conversion to its internal units, in SI, as a mean over the step. With
`fluxes = "update"` they are means over the update's steps, summed as the fluxes are. They are NaN at time 0 and
where the operation doesn't read the input.

| input | PERLND | IMPLND | RCHRES | SI |
|---|---|---|---|---|
| precipitation | SNOW `PREC`, or PWATER's where SNOW is off | SNOW or IWATER `PREC` | HYDR or HTRCH `PREC` | m s-1 |
| potential ET or evaporation | PWATER `PETINP` | IWATER `PETINP` | HYDR `POTEV` | m s-1 |
| air temperature at the gage | ATEMP `GATMP` | ATEMP `GATMP` | HTRCH `GATMP` | degC |
| air temperature used | `AIRTMP` | `AIRTMP` | HTRCH `AIRTMP` | degC |
| dewpoint | SNOW `DTMPG` | SNOW `DTMPG` | HTRCH `DEWTMP` | degC |
| wind | SNOW `WINMOV` | SNOW `WINMOV` | HTRCH `WIND` | m s-1 |
| solar radiation | SNOW `SOLRAD` | SNOW `SOLRAD` | HTRCH `SOLRAD` | W m-2 |
| cloud cover | | | HTRCH `CLOUD` | 1 |

- **Where each is read.** The wrapper reads each input from the word of the operation's state the section that uses
  it keeps it in, and only where that section reads it: precipitation from SNOW's `PREC`, or where SNOW is off and
  snow is not considered (CSNOFG 0) from PWATER's moisture supply, which is the precipitation it read (`HPERWAT.FOR`:
  `SUPY= PREC`); potential ET where PWATER or IWATER is on; the gage air temperature where ATEMP is on; the air
  temperature used where ATEMP corrects it for elevation or a section reads it as an input (AIRTFP > 0); dewpoint
  where SNOW's energy balance reads it or its degree-day method is given one (else SNOW uses -999); wind and solar
  radiation where SNOW's energy balance runs; a reach's precipitation where the UCI gives one and HYDR has a surface
  (AUX1FG) or HTRCH is on; its potential evaporation where HYDR has a surface; HTRCH's inputs where HTRCH is on.
- **Units.** HSPF's time series tables (`PERLNDTS.SEQ`, `IMPLNDTS.SEQ`, `RCHRESTS.SEQ`) give each input's internal
  unit and the factor from English and from metric input. PERLND and IMPLND read precipitation and potential ET in
  inches, temperatures in deg F, wind in miles and solar radiation in langleys, per interval, in both unit systems.
  RCHRES reads precipitation and potential evaporation in ft (English) or m (metric), temperatures in deg C, wind in
  m and solar radiation in langleys, per interval, and cloud cover in tenths. HSPF's factors are rounded (0.0833 ft
  per inch, 0.555 deg C per deg F, 1609 m per mile, 0.0394 in per mm), so one dataset read by a segment and a reach
  gives values that differ by up to 0.1%: each is what that operation used. A langley is 10 kcal/m2 here, as HSPF
  takes it (`HRCHHTR.FOR`), so a reach's absorbed solar radiation stays 0.97 CFSAEX times its solar radiation.
- **Once an hour.** ATEMP updates the gage air temperature, and the air temperature it corrects, at the first
  interval of each hour; on a step shorter than an hour the value holds through the hour, as HSPF uses it.
- **Not exposed.** PERLND's and IMPLND's cloud cover, which SNOW reads only inside its METEOR routine and keeps
  nowhere in its state; and the inputs of other sections (PSTEMP's and PWTGAS's air temperature is ATEMP's or the
  `AIRTMP` above).
- **Outputs only.** Setting a meteorological input would go through its EXT SOURCES entry's instruction, as a reach
  inflow is set: one point per entry, on a grid of its own for each input. That is left until a coupling needs it.
  A forcing can be written into the WDM file the UCI reads instead: `hspf-bmi wdm` writes a CSV's columns as new
  datasets with RESPEC's WDM library (README, "Writing a WDM file"), and these outputs show what HSPF read from them.

`tests/test_quality.py` checks them against HSPF: each reach's potential evaporation summed over each month and the
year is HYDR's printed POTEV, its air temperature and dewpoint at each month's end HTRCH's printed AIRTMP and
DEWTMP, and TEST07's gage and corrected air temperatures ATEMP's printed values; in TEST10, where a segment and three
reaches read the same datasets for precipitation, potential ET, wind, solar radiation, dewpoint and air temperature,
the values agree at every step to within HSPF's factors; HTRCH's absorbed solar radiation is 0.97 CFSAEX times the
solar radiation at every step; and TEST05 and TEST11 (the same model in English and metric units) read the same
values bit for bit.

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

## Reach inflows

Each EXT SOURCES entry from a WDM file (`WDM`, `WDM1` to `WDM4`) into a reach's `INFLOW IVOL` is an inflow that can be
set, `boundary_water__volume_flow_rate` (m3 s-1); so is an entry into its `EXTNL IVOL`, as TEST09 writes them, since
HSPF's RCHRES `EXTNL` group lists the same input. The inflows are grid 3, one point per entry in the order HSPF builds
them; a model whose UCI has none has neither the variable nor the grid. `object_ids(3)` gives each entry's reach (a
reach with two entries appears twice), and `boundaries()` gives each one's reach, WDM file, dataset and member. Two
entries from the same dataset into the same reach are refused at `initialize`: HSPF keeps the names of only the last
(`FINSTR` in `HRINTS.FOR`) and the others write the same row, so the entry to be set can't be told from them. That
holds whether the first entry replaces the target or adds to it (`INMODE`: the first entry into an input nothing else
writes replaces it, as for a headwater reach). An entry to be set needs a dataset of its own. An entry into a reach
whose HYDR section is off is not an inflow: nothing else in the reach reads `IVOL`, and HSPF builds no instruction
for it.

The value is NaN while an entry gives its dataset's values, as the UCI has it. A value set holds from the next update
until it is set again, the same in every HSPF step; NaN gives the dataset back. An inflow cannot be negative: HSPF
does not limit what an inflow takes out of a reach.

HSPF builds a time series instruction for each entry and applies its linear transform, `A * x + B`, to each value it
reads, where `A` is the entry's factor times HSPF's unit conversion. It copies each instruction from memory at every
inspan. At the pause before the next update, the wrapper sets that entry's `A` to 0 and `B` to the inflow in HSPF's
units for one step (ft3 for an English reach, m3 for a metric one), and switches the transform on (`LTRNFG`) where
HSPF had left it off; NaN puts back the words HSPF built. HSPF's own special actions change an input's factor during
a run the same way (`UPDMFT` in `Specact.FOR`). HSPF holds `B` in single precision, so the inflow HSPF adds is the
value set to about one part in ten million. `tests/test_inflows.py` checks that the reach inflow HSPF computes (its
`IVOL`, which HYDR adds to the reach) differs from TEST10's by exactly the value set, for an entry HSPF moves from its
one read of an hourly dataset, one it reads on its own from a daily dataset, and one it built with the transform off.

Left to the user:

- An entry HSPF reads on its own (its dataset's time step differs from the run's) skips the transform where its
  dataset has no value, so the dataset should cover the run.
- A special action in the UCI that changes the same entry's factor would overwrite the inflow set. The wrapper does
  not check for one.
- Entries from sequential or HEC-DSS files are not inflows the wrapper can set.

## Reach outflow demands

HSPF gives a reach up to five exits. Each exit's outflow demand is a function of the reach's volume, f(V), from a
column of its FTABLE (`ODFVFG`), a function of time, g(t) (`ODGTFG`), or both, combined as its `FUNCT` says: the
smaller (1), the larger (2) or the sum (3) (`DEMAND` in `HRCHHYD.FOR`). The g(t) of an exit whose `ODGTFG` is k is
the reach's `OUTDGT(k)`. HSPF takes it from a time series where the UCI gives one and otherwise keeps the value
`HYDR-INIT` gave it, in the reach's OSV. Each `OUTDGT(k)` an exit uses is a demand that can be set: a point of a grid
of its own, the one after the reach inflows' (grid 3 if the UCI has no inflows that can be set, grid 4 if it has),
by reach in the order HSPF runs them. `channel_water__diversion_demand_volume_flow_rate` is the flow the demand asks
for (m3 s-1), and `channel_water__diversion_volume_flow_rate` is what it took: the water that left through its exit
over HSPF's last step, divided by that step (`OVOL`). `demands()` gives each demand's reach, its exit and its k, and
for one from a WDM file that entry's file, dataset and member. While the reach can meet its demands, what a demand
took is the demand. When it can't, HSPF empties the reach and meets the exits' demands in order as far as its water
goes (`ROUTE`), and what a demand took is less. Both names are built from CSDMS process names on the reach's water
(`docs/standard-names.md`). They say diversion because the exit may lead out of the model or to another reach.

A demand is set in one of two ways:

- Where no time series gives `OUTDGT(k)`, the wrapper writes the demand into the reach's OSV at the pause before the
  next update, and HSPF keeps it until it is set again; NaN writes back the value `HYDR-INIT` gave it. HSPF's own
  special actions set `OUTDGT` the same way. For a withdrawal from another model, the UCI gives the exit an
  `ODGTFG` and leaves `OUTDGT(k)` at 0 in `HYDR-INIT`, so that as built nothing leaves through it.
- Where an EXT SOURCES entry from a WDM file into the reach's `EXTNL OUTDGT k` gives it, through that entry's time
  series instruction, as for an inflow: `A` is 0 and `B` the demand in HSPF's units (ft3/s for an English reach,
  m3/s for a metric one), and NaN puts back the words HSPF built.

The value is NaN while the UCI's demand holds. `tests/test_demands.py` checks that a demand set at the pause before
1976/06/01 writes the files stock HSPF writes with a special action that sets it on that date, that the two ways
give the same run, what a demand took when the reach can and can't meet it, and that a saved run carries its demand.
A demand cannot be negative.

Left as built, with no point on the demands' grid: demands by category (`NCATS` above 0), whose `OUTDGT` HSPF sums from
each category's; an `OUTDGT(k)` more than one exit uses, since each of them asks for all of it; one an exit combines
with f(V) by `FUNCT` 4, which makes it a target volume rather than a rate; and one whose time series comes from a
sequential or HEC-DSS file, from another operation, from more than one entry (HSPF adds them) or from one entry into
several of the `OUTDGT`.

Left to the user:

- The value set is g(t). Where the exit also has f(V), its demand is what `FUNCT` makes of the two.
- A special action in the UCI that changes `OUTDGT(k)`, or the entry's factor, would overwrite the demand set. The
  wrapper does not check for one.

## PERLND lateral inflows

Each EXT SOURCES entry from a WDM file into a pervious segment's `EXTNL SURLI`, `UZLI`, `IFWLI`, `LZLI` or `AGWLI` is a
lateral inflow that can be set, `boundary_water__volume_flux` (m s-1): water put into the segment's surface storage,
upper zone, interflow storage, lower zone or active groundwater from outside it. Its grid follows the demands' (or the
inflows', or grid 3), one point per entry by segment in HSPF's order and then in that order of members; `laterals()`
gives each one's segment, member, WDM file, dataset and source member. It is set as a reach inflow is (above): the
entry's `A` to 0 and `B` to the depth over one HSPF step, inches in both unit systems; NaN gives the dataset back; it
cannot be negative, since HSPF does not limit what a lateral inflow takes out of a store; two entries from one dataset
into one member are refused. What HSPF read is the output of the same member
(`groundwater_layer~active_water~lateral~incoming__volume_flux` and the others): the sum of every source into it,
so a value set gives its entry's part beside an upslope segment's water through a MASS-LINK. A lateral inflow only an
upslope segment gives has no entry and is not one the wrapper can set. `tests/test_laterals.py` checks, on TEST10 with
a tenth of its rain into each of PERLND 1's five, that each value set is what HSPF reads into its store, through an
hourly and a daily window, and through a save and a load. Left to the user, as for reach inflows: a dataset that
covers the run where HSPF reads it on its own, and special actions that change the entry's factor.

## Saving and loading

`save_state(path)` saves the run at a pause to a folder and returns its path. `load_state(path)` replaces the run of an
`HspfBmi` initialized from the same model with the saved one. The loaded run carries on exactly as the saved run would
have. With `fluxes = "update"`, a load repeats the last update's steps the way `update()` ran them, so the fluxes
read after it are the saved run's means; a state saved with one `fluxes` setting is refused by a model with the
other. `get_state()` and `set_state(bytes)` do the same with the folder as bytes. Values set since the pause and the
reach inflows, demands and lateral inflows held are saved with the run (a state hspf-bmi 0.4.0 saved holds no
lateral inflows, and loads with each as the UCI gives it). The state is the run that reached the pause: a load runs HSPF
from START to the saved pause again, in the same windows and with the same values set. That takes HSPF's own run time to
there. A state is refused for another HSPF build, UCI, set of model files, time step or START. A save or a load is
refused once a file in the model's folder has changed since `initialize`; a state saved inside that folder is not one of
its files, as a run folder is not. If HSPF fails while it repeats the run, the model is left finalized. `docs/state.md`
gives the choice, the tests and the costs.

## Cost of a pause

The wrapper reads HSPF's state only when a value is asked for: a run stepped with nothing read writes nothing at its
pauses (with `fluxes = "update"`, each of HSPF's steps reads the fluxes' words, above). At `initialize` it gives
HSPF the OSV address of every word its variables use (the hooks' `want` command). A read has HSPF write only those
words, through a file in the run folder (`gather`), and each variable is decoded from them when it is first asked
for at that pause. Setting and reading reach inflows and demands reads nothing from HSPF; what a demand took is read
like any other output.

TEST10 stepped hourly over its year (8,784 pauses) took 0.7 s with nothing read and 1.6 s with one variable read at
every pause. Reading the whole OSV at each pause, as 0.2.0 did, took 9.9 s. On the Salinas Valley model's upper half
(826 operations, `docs/real-models.md`) a read writes 42 kB in 0.3 ms; the whole OSV is 24 MB and took 24 ms. Both were
timed on an Apple M-series Mac shared with other runs.
