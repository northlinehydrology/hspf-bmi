# Draft issue for RESPEC: GETWDM shifts an input series one interval late, for the first inspan only, when its first point is missing

Not filed. Found Dec 24, 2026 while building hspf-bmi, on HSPF 12.5 (github.com/respec/FORTRAN, tag 12.5.3.0).

## Summary

`lib3.0/SRC/HSPF125/HRUNTSGW.FOR`, `GETWDM`, about lines 99-151. On the run's first read (`FSTCAL = 1`, first
dataset `I = 1`), if `WDTGET` returns an error because the dataset has no value at the INPAD's start time, `GETWDM`
reads from the next interval and places `TBUFF(J-1)` at position `J`. For a mean series the first value becomes
undefined (-1.0E30), and the inspan's values are one interval late. Later inspans read normally, so the shift lasts
only for the first inspan.

A run's results therefore depend on its INPAD width. A run in one inspan is shifted for its whole length; a run in
several inspans is shifted only in the first, with one value used twice at the boundary.

## To reproduce

RESPEC's TEST05 and TEST11, whose snow inputs start exactly at START. Run each with the default INPAD, then with a
smaller one (or stepped by hspf-bmi daily): the snow results differ in the first inspan. Started one day later
(hspf-bmi's LATE05 and LATE11 test models), so each dataset has a value at START, every run gives the same results.

## Question

Is the shift intended? A fix would leave the first value undefined (or use the dataset's first value) and keep later
values on their own times.
