# Draft issue for RESPEC: EVAPT zeroes only the first canopy layer's CEPE

Not filed. Found Dec 24, 2026 by reading the source while building hspf-bmi, on HSPF 12.5 (github.com/respec/FORTRAN,
tag 12.5.3.0).

## Summary

`lib3.0/SRC/HSPF125/HPERWAT.FOR`. `EVAPT` declares `CEPE` and `CEPS` as scalars. Its caller passes the five-element
canopy arrays, and `EVICEP`, which `EVAPT` calls, declares them `CEPE(5)` and `CEPS(5)`. When the baseflow ET uses
all of PET (about line 3497) or PET is not above zero (about line 3504), `CEPE= 0.0` sets only `CEPE(1)`. With
`NCANPY` above 1, `CEPE(2)` to `CEPE(NCANPY)` then keep the previous interval's evaporation while the canopy storage
they came from is unchanged.

`EVAPHW` declares `CEPE(5)` and `CEPS(5)`, so its `CEPE= 0.0` (about lines 1926 and 1934) zeroes every layer.

## To reproduce

Not seen in RESPEC's standard tests: a print in a scratch build found no stale value in TEST16, the one test with
three canopy layers. A PERLND with more than one canopy layer, no high water table option, and an interval with
canopy evaporation followed by one where PET is zero or used by baseflow ET would show it.

## Suggested fix

Declare `CEPE(5)` and `CEPS(5)` in `EVAPT`, as `EVAPHW` does.
