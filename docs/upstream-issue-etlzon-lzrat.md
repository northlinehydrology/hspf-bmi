# Draft issue for RESPEC: ETLZON keeps LZRAT in a SAVE'd local, outside the OSV

Not filed. Found Dec 24, 2026 while building hspf-bmi, on HSPF 12.5 (github.com/respec/FORTRAN, tag 12.5.3.0).

## Summary

`lib3.0/SRC/HSPF125/HPERWAT.FOR`, `ETLZON`, `SAVE LZRAT` at about line 3188. `LZRAT` is computed at the first interval
of each day (`DAYFG = 1`) and used in the day's later intervals on the IHM path (`VLEFG` 2 or 3). Because it is a
SAVE'd local and not in the PERLND's OSV, its value carries from one PERLND to the next. In a single inspan each
PERLND runs the whole day in turn and sees its own value. With inspans shorter than a day (a large model, or an
external update width under a day), a later PERLND overwrites it before an earlier one's later intervals run.

## To reproduce

RESPEC's TEST15 (PERLND 2 has `VLE = 3`) run with hourly inspans, for example stepped hourly by hspf-bmi: PERLND 2's
lower-zone ET differs from the unbroken run's. Daily inspans give the unbroken run's results.

## Suggested fix

Keep `LZRAT` in the OSV, as `RLZRAT` is.
