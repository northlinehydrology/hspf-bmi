# Published models through hspf-bmi

RESPEC's standard test models are small: at most 19 operations, over one year. This note runs two published
USGS HSPF models, stock and through `HspfBmi`, and compares every file they write. One is a large basin model (1,506
operations, 75 years hourly). The other was built with HSPF 12.5, the version hspf-bmi builds.

`tools/check_real_model.py` repeats the check from a model's folder (below). `tests/test_real_model.py` runs one
year of the Salinas Valley model when `HSPFBMI_SALINAS` names its folder, and skips otherwise. Neither model is in
this repository; each is downloaded from its USGS data release.

## The models

| | Salinas Valley Watershed Model | Cameron County, Texas: Ditch 1 |
|---|---|---|
| Release | Hevesi and others, 2025, [doi:10.5066/P9FJAWC4](https://doi.org/10.5066/P9FJAWC4) | Ockerman and Choi, 2026, [doi:10.5066/P1XDLQUJ](https://doi.org/10.5066/P1XDLQUJ) |
| Report | SIR 2025-5009, [doi:10.3133/sir20255009](https://doi.org/10.3133/sir20255009) | SIR 2025-5025, [doi:10.3133/sir20255025](https://doi.org/10.3133/sir20255025) |
| License | USGS work, public domain in the U.S.; the metadata lists no access or use constraints | USGS work, public domain in the U.S. |
| Built with | HSPF 12.4 (WinHspfLt) | HSPF 12.5 (BASINS 4.5) |
| UCI files | `USVS.uci` (upper valley), `LSVS.uci` (lower valley) | `Ditch1.uci`, the largest of nine |
| Operations | 387 PERLND, 36 IMPLND, 403 RCHRES (826); 303 PERLND, 69 IMPLND, 308 RCHRES (680) | 5 PERLND, 1 IMPLND, 62 RCHRES, 3 COPY (71) |
| Run | 1947-10-01 to 2022-09-30, hourly (`INDELT 01:00`), English units | 2022-01-01 01:00 to 2023-12-31 24:00, hourly |
| Inputs | Three hourly climate WDM files (383 MB): precipitation, PET and air temperature for each PERLND | `Brownsville_Input.wdm` (1 MB) |
| Outputs | `.hbn` (monthly, every variable), `.ech`, and daily flow and leakage for each reach in `SVWM.wdm` | `Ditch1_Output.wdm` (hourly flows, ET, groundwater), `Brown.ech`, reach reports in `hspf90.dat` |
| Download | `SVWM_Simulation_wy1948-2022.7z` (263 MB; 984 MB unpacked) | `model.zip` (40 MB) |

Both releases are on ScienceBase (items 6538101fd34ee4b6e05bba1e and 66a919b9d34e07a119db37f0).

**Salinas.** The archive holds the two UCIs, `input/` with the climate files, `output/` with the published run
(`SVWM.wdm`, `.hbn`, `.ech`) and Windows programs in `bin/`, which are not used here. The check runs from a folder
with `USVS.uci`, `LSVS.uci`, `input/*.wdm` and the published `output/SVWM.wdm` (494 MB). The output file must be
there: the UCIs write into its datasets with `REPL` and do not create them. `USVS.uci` runs first, then `LSVS.uci`,
and both write to `SVWM.wdm`, as the release's `SVWM.bat` runs them. The release notes that the model was run with
HSPF 12.4 and that later versions "may result in slightly different output".

**Cameron County.** Nine small urban drainage models of 2022-23. Some read others' output WDM files (`NMD` reads
`Town` and `LowerLaPalma`; `Port` reads `NMD` and `Southmost`). `Ditch1` reads only the shared input file and is the
largest, so it is the one run here, from a folder with `Ditch1.uci`, `Brownsville_Input.wdm` and the published
`Ditch1_Output.wdm`.

## What was found

### Stock HSPF failed on the Salinas model, from a link fault on macOS

Stock HSPF as hspf-bmi built it on macOS stopped at the Salinas model's first time step with `Cannot read from file
opened for WRITE` in `GETSEQ` (`HRUNTSGQ.FOR`), and an `.ech` error 232 at `COMMENCING EXECUTION`. One of the time
series instructions (number 523, PERLND 339's `PETINP` from WDM4) was all zeros when HSPF came to run it. The
instruction was written correctly and zeroed afterwards: in the primitive table dump (`OUTLEV` 6) it is intact. A
bounds-checked build (`-O0 -fcheck=bounds`) failed the same way and reported nothing.

The cause was the link. HSPF declares the COMMON block `/CRINTP/` at three lengths: 128,000 bytes in 35 files,
129,600 in two and 1,388,000 in six (the time series interpreter's `CRIN3.INC` and `CRIN4.INC` lay its tables over
the block). Fortran leaves a COMMON block's size to the linker. GNU ld, as on Linux and in MSYS2, takes the largest
declaration. Apple's newer linker (the default since Xcode 15; `ld -v` reports dyld-1022.1 on the Mac used here)
gave `/CRINTP/` 129,600 bytes, so the interpreter could write up to 1.26 MB past it, over whatever the linker placed
next: the special actions' tables, and in this program the start of `/CTSGPM/`, which holds the time series
instructions (instruction 523 sits 459 KB into it, within the overrun's reach). RESPEC's other test models ran;
TEST13 and TEST16 (special actions) looped; the Salinas model lost an instruction. Where the overrun lands depends
on the link, so a model could also run on with damaged data.

In this branch the build links with Apple's classic linker (`-Wl,-ld_classic`) where the linker takes it, and
`tools/check_commons.py` compares each COMMON block's room in the linked program with the largest declaration among
the objects linked into it, and fails the build if a block is short. With it, all of RESPEC's standard tests pass as
before, TEST13 and TEST16 finish, and both Salinas UCIs run. The branch `test13-test16-dss` fixes the same fault
another way, with a `BLOCK DATA` that defines `/CRINTP/` at its full size for every linker. That fix doesn't depend
on a linker Apple has deprecated and should replace the `-ld_classic` commit here; `tools/check_commons.py` still
guards against the next block left short. The same build on Linux (gfortran 12 and GNU ld 2.40, in a Debian 12
container) gives `/CRINTP/` its 1,388,000 bytes and runs TEST13 and TEST16 to the end. Windows was not tried; MSYS2's
linker is GNU ld.

### Results match stock HSPF

Each model was run stock, with the stepping build unpaused (`step0`), and through `HspfBmi` daily, hourly and daily
with every variable read at every pause (`reads`). Every file the stock run wrote was compared with the same file
from each other run:

| Model | Run | Pauses | `.hbn` | `.ech` | printer file | WDM file |
|---|---|---|---|---|---|---|
| Salinas, 75 years | daily | 27,394 + 27,394 | `USVS` identical; `LSVS` 2 of 663,680 records differ (below) | identical | none | within WDM tolerance (609 of 838) |
| Salinas, first year | step0 | 0 | identical | identical | none | same series |
| | daily, reads | 366 + 366 | identical | identical | none | within WDM tolerance (214 of 838 datasets) |
| | hourly | 8,784 + 8,784 | identical | identical | none | within WDM tolerance (228 of 838) |
| Ditch 1, 2 years | step0 | 0 | none | identical | identical | identical |
| | daily, reads | 730 | none | identical | reordered | within WDM tolerance (7 of 28) |
| | hourly | 17,519 | none | reordered | reordered | within WDM tolerance (15 of 28) |
| TEST13 | step0, daily | 0, 366 | none | identical | identical | none |
| TEST16 | step0 | 0 | identical | identical | identical | identical |
| | daily, hourly | 366, 8,784 | reordered | identical | reordered | within WDM tolerance |

The Salinas rows count the two UCIs' pauses, `USVS.uci` then `LSVS.uci`. The first-year runs cut END to
1948-09-30 in copies of the UCIs (`--years 1`). Reading every variable at every pause changes nothing: the `reads`
runs compare with stock HSPF exactly as the daily runs without reads do, dataset for dataset.

The HBN files carry every PERLND, IMPLND and RCHRES output of the Salinas model by month, so their match byte for byte
is the main result: stepping through the BMI leaves a 1,506-operation model's computation as stock HSPF does it. Over
the full 75 years two records in `LSVS.hbn` differ by one unit in the last place. Their cause lies outside `LSVS.uci`'s
own run (below). "Reordered" printer and warning files hold the same pages or warnings in another order, as in the
standard tests: HSPF prints each operation's pages as it finishes an inspan. Ditch 1's reach reports go to `hspf90.dat`,
the name HSPF gives a printer unit missing from FILES (`HFILES.FOR`); the RCHRES GEN-INFO table sends them to unit 90.

HSPF 12.4 wrote the published Salinas output on Windows. Stock HSPF built here comes close to it. In `SVWM.wdm`, 787 of
the 838 datasets differ. Each dataset's largest difference, as a share of that series' largest value, has a median of
4e-6, a 99th percentile of 4e-4 and a maximum of 2.7e-3 (the hourly flow of Pilitas Creek, reach 316: 3.5 ft3/s against
a peak near 1,300). The published runs took 713 s and 501 s for the two UCIs (the release's logs); here they take 234 s
and 169 s. Ditch 1's published `Ditch1_Output.wdm` differs from ours by at most 8e-5 of each series' largest value (27
of its 28 datasets differ in the last digits), as RESPEC's Windows reference outputs differ from this build for the
standard tests.

### WDM files: values differ within WDM's own tolerance

Every difference in a WDM file, in both models and at every window, is under 1e-8 (the largest seen is 9.99e-9).
The HBN and `.ech` files written beside them are identical, apart from the two records explained below. The cause is
WDM's compression, not the computation.

WDM stores a run of values that each lie within a tolerance of the run's first value as that one value (`WDTPUT`,
`WDTMS1.FOR`: `ABS(CURVAL-PREVAL).LE.TOLR`, where `TOLR` is the dataset's attribute 36, or 1e-8 when it has none). Stock
HSPF writes each dataset once per inspan and a stepped run once per window, so runs can begin in other places, and a
value can be stored as the first value of another run: up to 2e-8 away, and within 1e-8 in every case here. It shows
only where a series changes by less than 1e-8 from one step to the next, which in these models means values near zero.
In Ditch 1 these are the deep percolation series (`IGWI`), where stock HSPF stores 4.5e-9 in. for a stretch of hours and
the stepped run stores 0, and two COPY totals. Hourly windows add up to a dozen values in each of the runoff (`PERO`)
and evapotranspiration (`TAET`) series. The same happens in TEST16's WDM file.

Stock HSPF is no more exact. The value it stores already depends on where its own inspans fall, and the inspan's
width depends on the model's size. `tools/check_real_model.py` reports a WDM file whose values differ by no more
than 2e-8 as "within WDM tolerance". `hspf_bmi.outputs.compare_file`, which the standard tests use, still reports it
as "differs".

The tolerance can reach a later run when that run reads the file. `LSVS.uci` takes the upper valley's outflow, the
Salinas River near Bradley, from the hourly series `USVS.uci` writes (DSN 1768, reach 768, into reach 808 as `IVOL`).
Over the 75 years that series differs between the stock and the daily chain at one hour of 657,456: 2020-10-31 00:00,
4.599456e-5 against 4.599801e-5 ft3/s. In `LSVS.hbn` that moves two October 2020 monthly totals by one unit in the last
place: reach 808 and reach 266 below it, both `HYDR`. Stock HSPF run on the daily chain's file writes an `LSVS.hbn`
identical to the stepped run's, so the stepped `LSVS.uci` run itself matches stock HSPF exactly.

In the stock run's file four datasets (DSN 123, 489, 833 and 896) end at 2023-01-01 rather than at END, with 92
missing values after their last value. In the stepped run's file and the published one they end at END. Their values
through END agree within the tolerance. Which write leaves the missing values was not traced. The check compares the
dates both files hold and requires the rest to be missing.

### The wrapper refuses all nine Cameron County UCIs

All nine write GLOBAL's dates and the ingroup's step with spaces, where RESPEC's test models and the Salinas UCIs
use `/` and `:`:

```
  START       2022 01  1  1  0  END    2023 12 31 24  0
    INGRP              INDELT  1: 0
```

HSPF reads both in fixed columns, so it doesn't care what separates the fields: GLOBAL with `(10X,I8,4(1X,I2),5X,I8,
4(1X,I2))` (`HRINGEN.FOR`, `GLOBLK`) and the step with `(30X,I2,1X,I2)` (`HRINGEN.FOR`, `SEQBLK`). `read_uci`
(`src/hspf_bmi/bmi.py`) reads them with regular expressions that need `/` between the date's fields and two digits
after the colon. So `HspfBmi.initialize` stops with `ValueError: can't read the UCI date '2022 01  1  1  0'`, and
with the date fixed it would stop again with an `IndexError`, since no INDELT is found. A minimal reproduction:

```python
from pathlib import Path
from hspf_bmi.bmi import read_uci

uci = Path("min.uci")
uci.write_text("RUN\nGLOBAL\n  START       2022 01  1  1  0  END    2023 12 31 24  0\nEND GLOBAL\n"
               "OPN SEQUENCE\n    INGRP              INDELT  1: 0\n      PERLND     101\n    END INGRP\n"
               "END OPN SEQUENCE\nEND RUN\n")
read_uci(uci)  # ValueError: can't read the UCI date '2022 01  1  1  0'
```

The fix is to read both as HSPF does, in its columns, with HSPF's defaults for blank fields. It is left out of this
branch because `bmi.py` is being changed in the open pull requests, which all still have the same regular
expressions. The check here ran a copy of `Ditch1.uci` with the two lines rewritten in the usual form, a change to
the file's text only:

```
  START       2022/01/01 01:00  END    2023/12/31 24:00
    INGRP              INDELT 01:00
```

Stock HSPF writes the same results from the copy as from the original: `Ditch1_Output.wdm` has the same series and
`hspf90.dat` is identical. Only the `.ech`, which echoes the UCI's lines, differs.

### The wrapper's rules

Both Salinas UCIs and all nine Cameron County UCIs have one INGRP and no operation outside it, so none breaks the
rule the wrapper refuses, and no model needed its operations moved into one ingroup.

The Cameron County models start at 01:00, so daily windows run from 01:00 to 01:00 and are not aligned to midnight,
which `docs/feasibility.md` recommends. Here it does not matter: none of the models uses the IHM evapotranspiration
option (`VLE` is 1). The same copy started at 2022-01-01 00:00 gives the same comparison.

The Salinas climate datasets start at 1947-10-01 00:00, exactly at START. That does not bring in the first-read
shift of TEST05 and TEST11. As the corrected diagnosis in the `standards` branch's `docs/feasibility.md` explains, the
WDM library places a run's first read early only when the read starts before its data at a step longer than the
run's. The Salinas and Cameron County inputs are hourly, at the run's own step, and the stepped Salinas HBN files are
identical to the unbroken run's.

### Cost

Times are wall-clock seconds on an Apple M3 Max shared with other work (load average 16 to 25 on 14 cores while these
ran), so they are indicative. Initialization includes copying the model's folder (494 MB for Salinas) into the run
folder and HSPF's reading of the UCI.

| Model | Run | Pauses | Initialize | Run | Per pause |
|---|---|---|---|---|---|
| Salinas `USVS.uci`, 75 years | stock | | | 233.6 | |
| | daily | 27,394 | 11.6 | 1,627.1 | 59 ms |
| Salinas `LSVS.uci`, 75 years | stock | | | 169.5 | |
| | daily | 27,394 | 7.6 | 971.3 | 35 ms |
| Salinas `USVS.uci`, first year | stock | | | 14.5 | |
| | daily | 366 | 10.8 | 20.4 | 56 ms |
| | reads | 366 | 12.8 | 33.7 | 92 ms |
| | hourly | 8,784 | 9.9 | 296.9 | 34 ms |
| Salinas `LSVS.uci`, first year | stock | | | 10.1 | |
| | daily | 366 | 8.2 | 14.1 | 38 ms |
| | reads | 366 | 11.5 | 25.7 | 70 ms |
| | hourly | 8,784 | 9.2 | 228.0 | 26 ms |
| Ditch 1, 2 years | stock | | | 0.44 | |
| | daily | 730 | 0.19 | 1.96 | 2.7 ms |
| | reads | 730 | 0.19 | 5.51 | 7.5 ms |
| | hourly | 17,519 | 0.17 | 115.6 | 6.6 ms |

The cost of a pause is HSPF's own. Each window is an inspan, and for every inspan HSPF reads its external inputs
from the WDM files and writes its outputs: for `USVS.uci`, 2,473 EXT SOURCES entries on 1,164 datasets and 467 EXT
TARGETS. A stock run's inspans are as wide as its INPAD allows (317 hours for `USVS.uci`), so daily windows make 13
times as many and hourly windows 317 times as many. The stepping build answered by a minimal driver
(`tools/check_stepping.py`'s `run_stepped`) took 39 s for the first year of `USVS.uci` at daily windows, against 31 s
through `HspfBmi` and 16 s stock in the same session, so the wrapper adds nothing measurable to the run itself.

Reading values is what the wrapper adds. Each read has HSPF write every operation's whole OSV to
`.hspf-bmi-osv.bin` in the run folder, and the wrapper reads the file back:

| Model | OSV dump per read | Values asked for (26 variables) | Extra time per read |
|---|---|---|---|
| Salinas `USVS.uci` | 24,169,216 bytes | 8,052 | 36 ms |
| Salinas `LSVS.uci` | 18,598,880 bytes | 6,504 | 32 ms |
| Ditch 1 | 3,387,136 bytes | 448 | 4.9 ms |

The values asked for, as 8-byte floats, are 64 KB for `USVS.uci`: 0.27% of what each read copies. A 75-year daily
run of the Salinas model that read every variable at every pause would write and read back 1.17 TB
(27,394 pauses times 42.8 MB) and add about 31 minutes. Reading only the words asked for, as planned, removes nearly
all of it.

## Repeating the check

```bash
uv run python -I tools/check_real_model.py <folder> --uci USVS.uci --uci LSVS.uci \
    --runs native daily hourly reads --years 1 --reference output/SVWM.wdm
uv run python -I tools/check_real_model.py <folder> --uci Ditch1.uci --runs native step0 daily hourly reads
HSPFBMI_SALINAS=<folder> uv run pytest tests/test_real_model.py
```

Each run starts from a copy of the folder (a clone on macOS, which takes no space until a file changes), so the
folder is never written to. `--years N` moves END to START's year plus N in the copies, a change to the model made
for a shorter check. `--reference` compares the native run's WDM file with the published one. The tool writes
`work/real/<folder>/summary.json` with each run's times, pauses, OSV dump size and comparisons.

## Open items

- `read_uci` should read GLOBAL's dates and INDELT in HSPF's columns, so that UCIs like Cameron County's are taken
  as they are.
- `hspf_bmi.outputs.compare_file` could report a WDM file within WDM's compression tolerance as such. The standard
  tests' table would then need no entry for TEST16's WDM file if TEST13 and TEST16 join it.
- The other eight Cameron County models were not run. Two of them (`NMD` and `Port`) read other models' output
  files, so they would run as a chain, as the Salinas halves do.
- Hourly and `reads` runs of the whole Salinas record were not made: about 11 hours of hourly windows, and 1.17 TB of
  OSV dumps for the reads, on this machine. The first year stands in for both.
