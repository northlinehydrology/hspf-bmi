# The BMI

`HspfBmi` is HSPF 12.5 under BMI 2.0. HSPF runs once, start to end, in its own process; each update lets it run one
window and stops it at the window's end through HSPF's own external-coupling hooks (`docs/feasibility.md`).

## The wrapper exposes the model as built

hspf-bmi is a general wrapper. Coupled basin studies are one use of it; anyone driving HSPF from another program is
another. So it exposes what the UCI already has and builds nothing for a particular use:

- **Variables are the water states and fluxes the UCI's PERLND, IMPLND and RCHRES operations already compute**
  (`docs/standard-names.md`), and the reach inflows the UCI already reads from a WDM file. Stores and those inflows
  can be set; fluxes are outputs.
- **It adds no operations, connections, time series or tables, and changes no parameters.** If a coupling needs
  something the UCI does not have, the user builds it into the UCI first. For an inflow from another model, that is
  an EXT SOURCES entry into the reach's `INFLOW IVOL` from any WDM dataset that covers the run, with a factor of 0 so
  that as built it adds nothing ([Reach inflows](#reach-inflows)).
- **What it changes** is where HSPF's inspans end and, when a value is set, that one word of the operation's state,
  or for an inflow that entry's transform. The user's folder is copied and never touched.
- **What it refuses** is a run that windows cannot pause together: more than one ingroup, operations listed outside
  an INGRP block (HSPF runs each in an ingroup of its own), or a time step that is not a whole number of the
  ingroup's step. It also refuses windows that end inside a day where any PERLND but the last to run uses the IHM
  lower-zone ET option (PWAT-PARM1 VLE 2 or 3): HSPF keeps that option's daily ratio outside each PERLND's state, so
  a later PERLND's ratio would reach an earlier one (`docs/upstream-issue-etlzon-lzrat.md`).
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
  divided by that step: a mean rate over the step, not over the update. So a reach's outflow
  (`channel_exit_water_x-section__volume_flow_rate`) is HSPF's `ROVOL` over the step, and with the inflow,
  precipitation and evaporation it closes the reach's water balance. HSPF's outflow rate at the end of the step, `RO`
  (`HRCHHYD.FOR`), is `channel_exit_water_x-section__step-end_volume_flow_rate`. At time 0, before HSPF has computed
  a step, every flux is NaN.
- **Units** are SI. HSPF keeps land water in inches in both unit systems, and RCHRES water in ft3, ft and ft3/s
  (English) or m3, m and m3/s (metric); the wrapper converts by each operation's UUNITS.
- **Sections that are off.** A variable is NaN for an operation whose section (PWATER, IWATER or HYDR) is off, and
  cannot be set there.

## Setting values

A set value is written into the operation's OSV when HSPF goes on, before any operation copies its state in. Only
values that changed since the pause are written, so setting back what `get_value` gave leaves HSPF's state bit for
bit as it was. A set writes that one value. Values HSPF derives from it keep the values they had at the pause until
HSPF next computes them: setting a reach's volume does not by itself change its depth, surface area or the outflow
HSPF starts the next step from.

`get_value_ptr` returns a read-only array the wrapper refreshes at each pause. HSPF's state lives in its own process,
so writing through a pointer could not reach it, and is refused; a value set with `set_value` since the pause shows in
`get_value`, not in that array.

## Reach inflows

Each EXT SOURCES entry from a WDM file (`WDM`, `WDM1` to `WDM4`) into a reach's `INFLOW IVOL` is an inflow that can be
set, `boundary_water__volume_flow_rate` (m3 s-1). The inflows are grid 3, one point per entry in the order HSPF
builds them; a model whose UCI has none has neither the variable nor the grid. `object_ids(3)` gives each entry's
reach (a reach with two entries appears twice), and `boundaries()` gives each one's reach, WDM file, dataset and
member.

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

## Cost of a pause

The wrapper reads HSPF's state only when a value is asked for: a run stepped with nothing read writes no state at its
pauses. A read copies every operation's whole state (its OSV) through a file in the run folder: TEST15 stepped hourly
with a read at every pause (8,784 of them) took about 5 s, run included, on an Apple M-series Mac. Reading every hour of a large model for decades moves a lot of data; reading
only selected words is a planned improvement.
