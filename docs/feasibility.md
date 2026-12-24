# Feasibility: can HSPF be stepped and still give its unbroken run?

Short answer: yes. HSPF already has the hook a stepped run needs, and with it a run paused every day gives the
unbroken run's results, bit for bit, on RESPEC's standard test models. The exceptions come from HSPF itself: two
places where stock HSPF's results already depend on how it divides a run into inspans. Two rules keep a run clear of
both (below); the wrapper documents them but does not yet check them.

Checked Dec 24, 2026, on HSPF 12.5 built with gfortran on macOS 14 (Apple silicon). Reproduce with
`tools/build_hspf.sh` and `uv run python -I tools/check_stepping.py --late`.

## The source and the build

| | |
|---|---|
| Source | RESPEC's HSPF repository, github.com/respec/FORTRAN, tag `12.5.3.0` (commit `66b75fc79dde7f6125e36053d78f8d81bed353f4`, released Jul 22, 2026) |
| Download | `https://codeload.github.com/respec/FORTRAN/tar.gz/refs/tags/12.5.3.0` |
| SHA-256 | `6963b1004576b39859a3dfcaf803302fd023cced10b00b3e15732c13309931c0` |
| HSPF version | 12.5 (`versn.inc`: "Version 12.5 January 2019") |
| Compiler | GNU Fortran (Homebrew GCC 16.1.0) 16.1.0, `-O2 -fno-automatic -fallow-argument-mismatch -w` |
| Libraries | RESPEC's `lib3.0/SRC`: HSPF125, HSPNODSS (no HEC-DSS), WDM, ADWDM, UTIL, AIDE, each with its `exclude.lis` |
| Main program | `f90apps/Hspf12.5Intel/src/HSPFBAT.FOR` with `Hspsta.for`, as RESPEC's batch build |

RESPEC maintains HSPF for EPA; USGS's HSPF page carries only version 11 source. The repository has no license file:
HSPF is a U.S. government work in the public domain. No HSPF file is changed. Where lib3.0 has variants of a
system-dependent file, the build takes the gfortran and Unix ones (`WDOPGF95`, `USYSUX`), the no-screen routines
RESPEC's DLL builds use (`UTSCINDL`, `UTSCXXDL`), and `HBINUX`, which writes the `.hbn` layout HSPF writes on
Windows. One shim stands in for Intel's `CHANGEDIRQQ` (the batch program calls it; it is never needed here). One
library file, `HRUNTSPT.FOR`, compiles only under `-std=legacy`; the rest must not, because the main program's flags
set gfortran's runtime I/O behaviour and under `-std=legacy` an `A4` read into an INTEGER stops at a comma, which
breaks HSPF's DISPLY formats.

### The stock build against RESPEC's reference outputs

RESPEC's standard tests (`test/hspf/standard/Base`, with Windows reference outputs) run in sequence, sharing one WDM
file. TEST01-11, TEST14 and TEST15 run to completion. TEST12 and TEST14 need HEC-DSS, which this build leaves out
(TEST14 runs, but its output goes to DSS). TEST13 and TEST16 do not finish: HSPF loops in its special actions (`SPECL`
calling `SPACT`); a bounds-checked build shows no out-of-bounds access. That is an open item for the gfortran build,
unrelated to stepping.

Against the reference: TEST06's report is identical, and every `.ech` file but TEST07's, TEST08's and TEST10's is.
Elsewhere the numbers differ in the last digits, as a different compiler and math library would make them: the
DISPLY tables and most report values agree within one unit of the last printed digit, and PLTGEN files, which print
more digits, within a relative 1e-2. The largest differences are on values near zero (balance residuals of 1e-11,
nutrient storages of 1e-8) and one PLTGEN value in TEST10's reach 4 temperature and pH plot (-34.4 against -32.7).
TEST07's report has three extra lines: a defect in HSPF's printing (below), not a result.

## How a run can be stepped

HSPF runs each ingroup (an `INGRP` block of `OPN SEQUENCE`) in inspans: it reads the inputs for a span of time into
its INPAD, runs every operation over that span in turn, and moves on. Each operation's state lives between inspans in
HSPF's OSV arrays (`COMMON /COSVM/`), which the operation copies in at the start of its turn and back at the end. The
span is as wide as the INPAD allows; for a small model and one year, the whole run.

Three ways to stop and restart it were weighed:

- **(a) Restart from a rewritten UCI.** Write each window's end state into the next window's initial conditions and
  run HSPF again. Rejected: the UCI's fixed-width fields cannot carry a REAL*4 state exactly; much of an operation's
  state is not in the UCI's tables at all (snowpack sky clearness and dullness, the snow density and the PWATER
  flux accumulators, special-action state, saved locals); and each restart would hit HSPF's first-call input path
  (below) in every window.
- **(b) An in-process stepping API.** Call HSPF as a library and step it. HSPF keeps its whole state in COMMON blocks
  and fixed-size arrays, so one process holds one model, and there is no entry point to step. Building one would
  mean changing HSPF.
- **(c) HSPF's own external-coupling hooks.** Chosen. HSPF's main loop (`HOSUPER.FOR`) calls two subroutines the
  main program supplies: `HSPF_INI` once at the start of each ingroup, which can ask for external updates
  (`EXUPFG`) and cap the inspan's width (`EXTWID`), and `EXT_UPDATE` at the start of every inspan, before any
  operation copies its state in. They were added in 2002 for coupling HSPF to MODFLOW in the Integrated
  Hydrologic Model; HSPF's batch program supplies empty ones. hspf-bmi's stepping build supplies its own
  (`fortran/hspf_bmi_hooks.f90`): `HSPF_INI` caps the inspan at the window and `EXT_UPDATE` stops and answers
  commands on stdin (read or write any OSV word, list the operations, dump the OSV) until it is told to go on.
  The Python side (`engine.py`) runs this build as a subprocess, one per model.

With (c), HSPF still runs once from start to end. Stepping changes only where its inspans end. A stepping build
given no window is stock HSPF: on every test it writes the same files as the stock build, byte for byte
(apart from the write time a WDM file records).

## The check

`tools/check_stepping.py` runs each standard test that has an ingroup three ways from the same starting files: stock
HSPF unbroken, the stepping build paused every 1440 minutes, and paused every 60 minutes. It compares every file the
unbroken run writes. `identical` is byte for byte. `reordered` is the same pages, warning blocks or `.hbn`
records in another order: HSPF prints a report page when it finishes an inspan, so with more inspans the pages of
several operations interleave differently. `same series` is a WDM file with the same datasets, attributes and
values: WDM lays out blocks in the order they are written and stamps each write with the time, so no two runs'
WDM files are byte-identical. `LATEnn` is test nn with START moved from 1976/01/01 to 1976/01/02. `WOUT10` is TEST10
writing four of its series (hourly and aggregated daily) to the WDM file, since no standard test with an ingroup
writes one.

| run | files compared | no window | daily (pauses) | hourly (pauses) |
|---|---|---|---|---|
| TEST04 | hspf04.dat test04.d61 test04.ech | identical | identical (366) | identical (8784) |
| LATE04 | hspf04.dat test04.d61 test04.ech | identical | identical (365) | identical (8760) |
| TEST05 | test05.d62 test05.ech test05.out test05.p92 | identical | differs: test05.d62 test05.out test05.p92 (366) | differs: test05.d62 test05.p92 (8784) |
| LATE05 | test05.d62 test05.ech test05.out test05.p92 | identical | reordered (365) | reordered (8760) |
| TEST06 | test06.ech test06.out | identical | identical (366) | refused (0) |
| LATE06 | test06.ech test06.out | identical | identical (365) | refused (0) |
| TEST07 | test07.d63 test07.ech test07.out | identical | differs: test07.ech (366) | differs: test07.ech (8784) |
| LATE07 | test07.d63 test07.ech test07.out | identical | differs: test07.ech (365) | differs: test07.ech (8760) |
| TEST08 | test08.d64 test08.ech test08.out | identical | differs: test08.ech (366) | differs: test08.ech (8784) |
| LATE08 | test08.d64 test08.ech test08.out | identical | differs: test08.ech (365) | differs: test08.ech (8760) |
| TEST09 | test09.d65 test09.ech test09.out test09.p93 | identical | reordered (366) | reordered (8784) |
| LATE09 | test09.d65 test09.ech test09.out test09.p93 | identical | reordered (365) | reordered (8760) |
| TEST10 | test10.d66 test10.ech test10.out test10.p94 test10.p95 | identical | reordered (366) | reordered (8784) |
| LATE10 | test10.d66 test10.ech test10.out test10.p94 test10.p95 | identical | reordered (365) | reordered (8760) |
| WOUT10 | TEST.WDM test10.d66 test10.ech test10.out test10.p94 test10.p95 | same series | reordered + same series (366) | reordered + same series (8784) |
| TEST11 | test11.d67 test11.ech test11.eng test11.met test11.p96 | identical | differs: test11.d67 test11.eng test11.met test11.p96 (366) | differs: test11.eng test11.met test11.p96 (8784) |
| LATE11 | test11.d67 test11.ech test11.eng test11.met test11.p96 | identical | reordered (365) | reordered (8760) |
| TEST15 | test15.dis test15.ech test15.out test15.plt test15p.hbn test15r.hbn | identical | reordered (366) | differs: test15.dis test15.out test15.plt test15p.hbn test15r.hbn (8784) |
| LATE15 | test15.dis test15.ech test15.out test15.plt test15p.hbn test15r.hbn | identical | reordered (365) | differs: test15.dis test15.out test15.plt test15p.hbn test15r.hbn (8760) |

The test models cover PERLND (with SNOW, PWATER, sediment, quality, pesticides and nutrients), IMPLND, RCHRES (HYDR
and the water quality sections), COPY, GENER, MUTSIN, PLTGEN, DISPLY, special actions (TEST07, TEST08), English and
metric units (TEST11), 30-minute and daily steps, and the IHM evapotranspiration option (TEST15).

Each difference has one of three causes:

**1. The run's first WDM read starts before its data (TEST05, TEST11).** HSPF reads each input from one step before
START. TEST05 and TEST11 are 30-minute runs whose first WDM read is DSN 39, hourly precipitation that starts at START.
For a read that starts in a WDM group with no data and takes a dataset with a longer step than the caller's, the WDM
library's `WTGTVL` (`WDTMS1.FOR`, about line 1222) takes where the first value starts from a date it keeps from its
previous call. The run's first read has none (zero, since HSPF's locals are static), so the first hourly value fills
one 30-minute step instead of two and every later value of that read comes one step early. `GETWDM` reads an inspan
in calls of 500 values: unbroken, the first 500 values are early (to Jan 11); stepped daily, only the first day's.
Later reads are placed right. The models that read DSN 39 first at its own hourly step (TEST04, TEST07-10, TEST15)
are not affected. Moved one day later (LATE05, LATE11), so that the first read starts inside the data, both match
exactly, daily and hourly. This is stock HSPF's behaviour, not stepping's: RESPEC's reference outputs follow the
unbroken run, and a stock run with a smaller INPAD gets the same results as the stepped one. An earlier version of
this note put the cause in `GETWDM`'s fallback for a failed first read; a trace shows that `WDTGET` returns 0 there
and the fallback never runs.

**2. A saved local in the IHM evapotranspiration option (TEST15 hourly).** `ETLZON` (`HPERWAT.FOR`, about line
3188) keeps `LZRAT` with `SAVE`, outside the OSV. It sets it at the first interval of each day and, when `VLE` is 2
or 3 (THJ's 2002 IHM option), uses it in later intervals. In one inspan each PERLND runs the whole day in turn, so
each uses its own value. With inspans shorter than a day, the next PERLND overwrites it before the first one's later
intervals: the first OSV difference is on Jan 4 in PERLND 2's PWATER flux accumulators. Daily windows aligned to
midnight are unaffected (TEST15 daily: reordered only).

**3. Print-only differences (TEST07, TEST08).** Their reports, DISPLY files and series match. Their `.ech` files
differ in which repeated warnings print, since HSPF caps how many times it prints each warning and counts per
inspan, and in the order of the special-action log.

Not a cause of any difference, but found on the way: `HPERPES.FOR` (about line 1225) tests `PEADFG(J)` with `J`
unset where it means `N`, so whether a pesticide report prints its atmospheric deposition header depends on what the
compiler leaves in `J`. That is TEST07's three extra report lines against the Windows reference.

## The wrapper's rules

From the above, a run is held to these rules. `HspfBmi` refuses a run that breaks the first two; the last three are
the user's to follow, and the wrapper does not check them yet:

- **One ingroup.** HSPF runs ingroups one after another, each over the whole run, so a UCI with several cannot be
  paused at one time. Refused at `initialize`, as is an operation listed outside INGRP, which HSPF runs in an
  ingroup of its own (`HRINGEN.FOR`).
- **A time step that is a whole number of the ingroup's INDELT.** Refused otherwise; HSPF stops with
  `window_not_multiple_of_delt` if asked anyway (TEST06's daily step refuses hourly windows).
- **Daily windows, aligned to midnight, are the recommended setting** (the default `time_step` is 86400 s). They
  keep clear of the IHM saved local, and HSPF's daily computations (evapotranspiration, snow) start at midnight.
- **The run's first WDM read should start inside its dataset's data.** Where that dataset starts exactly at START and
  has a longer step than the run's, HSPF's WDM library places the read's values early, for a different length in a
  stepped run than in the unbroken one. Start the run one step later or extend the dataset back one step.
- **One process per model.** HSPF's COMMON blocks hold one model per process; each `HspfBmi` runs its own HSPF.

## Through the BMI

`tests/test_stepping.py` runs TEST10 through `HspfBmi` and compares it with stock HSPF's unbroken run: paused daily
and hourly, the PLTGEN and DISPLY files are byte-identical and the report and warnings are the same pages. Getting
every input and setting it back at every pause leaves the run bit for bit as it was (the wrapper writes only values
that changed). PERLND 1's stores at each month's end, read through the BMI in SI units and turned back into inches,
equal what HSPF printed for that month. A daily run of TEST10 (366 pauses) takes under a second.

`tests/test_standard_models.py` repeats the check above through `HspfBmi` rather than the bare stepping build: all 19
models (TEST04 to TEST11 and TEST15, their LATE versions, WOUT10), stock, with no pauses, and through `HspfBmi` daily
and hourly. Every file comes out as the table above says, and the test's own table holds it there. Running it found
one wrapper fault, now fixed: the hooks read each pause's date at the word PERLND, IMPLND and RCHRES keep it, from the
ingroup's first operation, and TEST04 (DISPLYs only) and TEST06 (MUTSIN and DURANL) start with utility operations,
which keep their date elsewhere. `tools/osvmap.py` now finds the date word for all eleven operation types from
HSPF's include files (PERLND 84, IMPLND 84, RCHRES 83, COPY 18, PLTGEN 1053, DISPLY 2455, DURANL 89, GENER 17, MUTSIN
44, BMPRAC 70, REPORT 963), and the hooks read it from there.

## Open items

- TEST13 and TEST16 loop in HSPF's special actions in this gfortran build, stock or stepping. Not yet diagnosed.
- HEC-DSS is not built (TEST12, TEST14). DSS input and output would need RESPEC's DSS library or HEC's.
- The two user rules are not checked. `initialize` could warn when the run's first WDM read starts before its
  dataset's data (the dataset's label gives its start) and refuse windows shorter than a day when a PERLND uses the
  IHM evapotranspiration option.
- Windows wider than HSPF's inspan. When the window is wider than the INPAD's width, HSPF splits each window into
  inspans another way (`HOSUPER.FOR`, about lines 141-247), and the second piece keeps a count that marks it as the
  run's first call (`FSTCAL`), which DURANL, ACIDPH, PUTTSS and PUTWDM read. TEST10 and WOUT10 at a 300-day window
  match the unbroken run, so no harm is shown, but no model that reads `FSTCAL` has been stepped that way. Daily
  windows are far narrower than any inspan.
- Each read copies every operation's whole OSV through a file. Fine for daily reads of the standard models; reading
  only the words the variables need would cut it for large models read often.
- The upstream findings above are written up as draft issues for RESPEC, not filed:
  [WTGTVL placing a run's first read early](upstream-issue-wtgtvl-first-read.md),
  [the `SAVE LZRAT` local](upstream-issue-etlzon-lzrat.md) and [the `PEADFG(J)` index](upstream-issue-hperpes-peadfg.md).
- `hspfbintoolbox` could not read either this build's or RESPEC's reference `.hbn` files, so `.hbn` files are
  compared record by record by `hspf_bmi.outputs`.
