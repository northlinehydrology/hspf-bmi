# Saving and loading a run's state

`save_state(path)` saves a run at a pause to a folder. `load_state(path)` carries on from it in another `HspfBmi`.
A warm-up can then be run once and every scenario started from where it ended. `get_state()` and `set_state(bytes)`
do the same with the folder as bytes. The calls are those of swatplus-bmi. They are not part of BMI 2.0; the names
follow the CSDMS proposal for `get_state` and `set_state` (bmi PR #112).

The standard is exact: a run saved at a pause, loaded and run to the end writes what the saved run writes, byte for
byte. This note gives the choice that meets it, what the tests show and what a restart costs.

## The choice: the state is the run that reached it

HSPF's state is not only the operations' state vectors (the OSV). It is also held in:

- other COMMON blocks: the time series instructions (`TSGPM`), the inspan's time series pad, special actions'
  tables, and the WDM library's record buffers, which hold records not yet written to the file;
- every local variable of every routine. HSPF is Fortran 77 written for compilers that keep locals between calls.
  The build compiles it with `-fno-automatic`: each local is static and keeps its value from one call to the next.
  `nm` lists the static locals in the build's objects: 5,563 in HSPF's library, 1,413 in WDM, 802 in ADWDM, 1,232 in
  AIDE and 350 in UTIL (9,360), and 2,130 more with HEC-DSS. Two are known to change results: `ETLZON`'s `LZRAT`
  (`docs/upstream-issue-etlzon-lzrat.md`) and `WTGTVL`'s `CURDAT` (`docs/upstream-issue-wtgtvl-first-read.md`);
- gfortran's runtime, which keeps each open file's position and buffer.

Three ways to save it were weighed.

**Start a new HSPF at the saved time and put the state back.** A new process would start with START moved to the
saved time and be given the saved OSV and the other COMMON blocks. A local can only be reached from inside its
routine. Carrying the static locals would mean changing RESPEC's source, and hspf-bmi leaves it unchanged.
swatplus-bmi moves the two SWAT+ locals that carry state into a module at build time. HSPF has thousands of locals,
and which of them carry state depends on the model. Left out, they make the restart inexact. This way was not built.

**Fork the paused process.** A copy of the process is exact and fast. But `fork` exists only on Linux and macOS, and
it gives no file to save or send. The two copies also share their open files' positions: each would have to reopen
HSPF's files in a folder of its own, as swatplus-bmi's `branch` does through SWAT+'s own list of open files. A fork
could later give a fast branch beside the state. It cannot be the state.

**Repeat the run (built).** HSPF is deterministic: the same program on the same files gives the same run, bit for
bit, apart from the times the WDM and HEC-DSS libraries stamp on their writes. During a run only one thing reaches
HSPF from outside: the words the wrapper writes into its memory at pauses (`setz` into an OSV, `tsetz` into a time
series instruction). The wrapper's reads (`getz`, `dump`, `gather`, `tsi`) only copy memory out. The one library
call it makes, WDATIM at the first pause, reads a dataset's label and leaves HSPF's results alone
(`tests/test_standard_models.py` runs TEST05 in one window, and `tests/test_stepping.py` reads and sets back every
input at every pause). So a run at a pause is fixed by the model's files, the HSPF build, the window (the time step)
and the words written at each pause. The engine records each word as it writes it. Loading starts HSPF from START
with the same windows, writes each word at the pause it was written at and lets nothing else in. HSPF computes the
same inspans from the same state. Every static local, buffer and open file comes out as it was in the saved run.
HSPF also writes its output files up to the pause again, the same as before. Nothing has to be copied back.

## What a state holds

A folder with two files:

- `state.json`: the format, the hspf-bmi version that wrote it, the SHA-256 of the HSPF program, the UCI's name,
  the SHA-256 of each file the run started from (the UCI's folder as `initialize` copied it, and HSPF's message
  file), the time step, START, the pause (its number from 0 and its time), how many words were written and the
  SHA-256 of `written.bin`. It also holds two sets of values: those set through the BMI since the pause and not yet
  given to HSPF, and the reach inflows and outflow demands still held (under `inflows` and `demands`). With them go
  the `fluxes` setting and, for `fluxes = "update"`, the number of HSPF steps in the last update (`steps`); a state
  saved before these existed is one with `fluxes = "step"`. A state
  hspf-bmi 0.3.0 saved has no `demands`, since that version found none: it loads with each demand as the UCI gives
  it.
- `written.bin`: each word written into HSPF's memory, in order, as five little-endian 32-bit integers: the pause it
  was written at, its kind (1 for an OSV word, 2 for a time series instruction's), the OSV record or instruction,
  the offset or word within it, and the word itself. That is 20 bytes per word.

`get_state()` returns the folder as a gzipped tar, as swatplus-bmi does.

## How a load runs

1. The state is checked against the model: its format, `written.bin` against its SHA-256, the HSPF program, the
   UCI's name, every file the run started from, the time step and START. A state that differs in any of these is
   refused before the run is touched. The error names the files that differ.
2. If this model's HSPF is still at its first pause with nothing written, it is used. Otherwise it is stopped and
   started again in a fresh copy of the model's folder, as `initialize` starts it.
3. The wrapper sends `replay N PATH`. HSPF reads the words from `PATH`, writes each at its pause and passes the
   pauses before pause `N` without announcing them. The repeat has no round trip per pause. HSPF announces pause `N`
   as usual, and the wrapper checks that it is the saved pause.
4. The values set since the saved pause and the inflows and demands held are put back for the next update.

With `fluxes = "update"`, step 3 runs on only to the pause where the last update started, and the wrapper then runs
that update's steps itself, reading each, so the means read after the load are the saved run's.

If HSPF fails while it repeats the run, the model is left finalized, with no HSPF running: the run it replaced is
gone by then. A `get_value_ptr` array held across a load shows the loaded run.

A loaded run can be saved again. Its record holds the words it repeated, then the words written after.

## What is exact

`tests/test_state.py`:

- Each standard model that runs through `HspfBmi` (23, and 2 more with HEC-DSS) is saved at day 200 (day 200 and
  13 hours, hourly), loaded into a new `HspfBmi` and run to the end. That is daily and hourly where the model's step
  allows: 40 runs, 44 with HEC-DSS. Every file is the saved run's, byte for byte. WDM and DSS files are compared by
  their series, since HSPF stamps every write to them with the time. The variables read after the load are the saved
  run's, bit for bit. Each loaded run therefore compares with stock HSPF's unbroken run exactly as the stepped run
  does (`tests/test_standard_models.py`, `EXPECTED`). It differs from stock HSPF only where any stepped run does,
  from HSPF's own dependence on its inspan layout (`docs/feasibility.md`).
- TEST10 with two reach inflows (BOUND10) has a lower zone set on day 100 and an inflow from day 120. It is saved at
  time 0, on day 150 with an inflow set since the pause, at the last pause and at the run's end. Each state, loaded,
  writes the saved run's files and reads its values.
- A loaded run saved again, a load into a run that has gone on with values set, two scenarios from one saved
  warm-up, and `get_state` with `set_state` (hourly): each writes what the same run unbroken writes.

On a real model, the Salinas Valley model's upper half (`USVS.uci`, 826 operations; `docs/real-models.md`) cut to
two years and stepped daily: the lower zone of every PERLND was set on day 100 (387 words) and the run saved on day
365. A second `HspfBmi` loaded it in 16.5 s and both ran to the end. Every file HSPF wrote was the saved run's, byte
for byte (`USVS.ech`, `USVS.hbn`), the output WDM file held the same series, and every variable read after the load
was the saved run's, bit for bit. This was run by hand before 0.3.0, not by the tests.

The record of words does not depend on the platform, and neither does the repeat. The tests pass on macOS (Apple
M-series, gfortran 16.1) and on Linux in a Debian 13 container (arm64, gfortran 14.2), each built with HEC-DSS. CI
runs them on Linux, macOS and Windows.

## What it costs

A save writes `state.json` and the words. It reads the model's files once per `HspfBmi` to hash them. A load costs
HSPF's own run time from START to the saved pause. When the run had gone on, it also costs a fresh start of HSPF: a
copy of the model's folder, and HSPF reading its UCI. The repeat takes about as long as stepping there did without
reads. The round trips it skips are a small part of a pause, and no other model runs beside it. It is not free as a
memory image would be: a scenario started late in a long run computes the run up to there again.

Measured on the Salinas Valley model's upper half (`USVS.uci`: 826 operations, hourly, 515 MB of WDM files;
`docs/real-models.md`), cut to 10 years and stepped daily with no values read. One run was saved at four pauses.
A second `HspfBmi` then loaded each state in turn. The first load used its HSPF at the first pause, and each later
load started HSPF again.

| Saved at | Stepping there | Save | Load |
|---|---|---|---|
| day 1 | 0.7 s | 0.24 s (hashing the model's files) | 0.7 s |
| day 365 | 17.1 s | 1 ms | 25.8 s |
| day 1,826 | 90.4 s | 1 ms | 95.6 s |
| day 3,287 | 163.0 s | 1 ms | 167.3 s |

`initialize` took 9.8 s and 9.2 s for the two instances. Starting HSPF again takes as long, and each later load is
that plus the repeat. With no values set the state is 1,056 bytes. The Mac (Apple M-series) was shared with
calibration runs at a load average near 10. HSPF ran about six times slower per year of the run than in
`docs/real-models.md`'s stock runs; the times beside each other are what compare. On TEST10 a load at day 150 takes
0.04 s.

Each word written adds 20 bytes to the state and to the engine's memory. Only changed values are written: a
coupling that sets 100 values each day for 10 years writes at most 365,000 words, 7.3 MB.

## What is refused

- A state from another HSPF build, another UCI, other model files, another time step or another START. Another build
  is any other program: a state saved on one platform does not load on another, and a rebuild whose program's bytes
  differ is refused too.
- A save or a load once any file in the model's folder has changed since `initialize`: the run could no longer be
  repeated from them. A file added to the folder counts. Basin Ledger keeps its configuration files outside the
  model's folder. Folders hspf-bmi made are not the model's files: a run folder, and a state saved inside the
  model's folder, which is not copied into run folders either.
- A save to a folder that exists, and a save or a load before `initialize` or after `finalize`.
- A state that holds another number of reach inflows, or of outflow demands, than the model has: one saved by a
  version of hspf-bmi that found other ones.
- A `written.bin` that is not the one saved with its `state.json`, a `state.json` without one of its keys, and bytes
  that are not `get_state`'s. `set_state` reads only the tar's `state/state.json` and `state/written.bin`, so
  nothing else in the bytes is written anywhere. Each is a `ValueError`, as every refused state is.

## Platforms

Nothing in a save or a load depends on the platform: the same subprocess and pipes, Python's own hashing and copying,
and a little-endian binary record. Every platform the build targets is little-endian. Windows does not delete a file
that is open, so a run folder can be emptied only once HSPF has exited. The wrapper waits for HSPF to exit before
starting it again. A state is tied to the program that wrote it. A state saved on Linux is refused on macOS or
Windows, and the reverse.
