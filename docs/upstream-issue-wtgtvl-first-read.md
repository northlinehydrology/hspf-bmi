# Draft issue for RESPEC: WTGTVL places a run's first read early when it starts before its data

Not filed. Found Dec 24, 2026 while building hspf-bmi, on HSPF 12.5 (github.com/respec/FORTRAN, tag 12.5.3.0).

## Summary

`lib3.0/SRC/WDM/WDTMS1.FOR`, `WTGTVL`. For a quick get (the dataset's step a whole multiple of the caller's), line
1222 sets the read's starting position within the dataset's first interval from `CURDAT`:

    CALL TIMDIF (CURDAT,GETDAT,GTTUN,GTTST,GETQK)
    GETQK= GETQK+ 1

`CURDAT` is set by `WTSKVL`. When the read starts in a group with no data, `WTSKVL` (through `WTSKVX`, line 848)
returns -10 without setting it, so line 1222 uses the value left by the previous call: a local that is static in
HSPF's builds, zero on a process's first call. From a zero date `GETQK` is about 3.5e7. Where the dataset's step is
longer than the caller's, the loop at lines 1405-1419 spreads each value over `ICNT = GETQRA` steps starting at
`I = GETQK`; with `GETQK > ICNT` it runs once, so the dataset's first value fills one step and every later value of
that read is placed `ICNT - 1` steps early. `WDTGET` returns 0. Later reads in the process carry a date from the
read before; in the cases below it happened to give the right position.

HSPF reads each input from one step before START, so a run whose START is the first value of the dataset its first
WDM read takes, at a longer step than the run's, gets that read early. `GETWDM` reads an inspan in calls of 500
values, so a run in one long inspan has the first 500 values early, and a run in shorter inspans only the first
inspan's: the results depend on the INPAD width.

## To reproduce

RESPEC's TEST05 or TEST11: 30-minute runs whose first WDM read is DSN 39, hourly precipitation starting at START.
Read DSN 39 with `WDTGET` from 1975/12/31 23:30 as the process's first call, then again: the first read is the
second read moved one value early (`GETQK` 34,642,464 on the first call, 1 on the second). In HSPF, TEST05 run in
one inspan and in daily inspans differs in its snow results after the first day. RESPEC's reference outputs
(test/hspf/standard/Base) follow the one-inspan run. The hourly test models that also read DSN 39 first (TEST04,
TEST07-10, TEST15) are not affected, since with equal steps nothing depends on `GETQK`. Started one day later, so
that the first read starts inside the data, TEST05 and TEST11 give the same results in any inspan.

## Question

Should line 1222 use the start of the dataset's first group with data, or skip the computation when `WTSKVL` returned
-10? The first group with data starts on a dataset interval, so `GETQK = 1` there would place every value on its own
time.
