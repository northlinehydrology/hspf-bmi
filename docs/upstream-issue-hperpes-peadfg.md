# Draft issue for RESPEC: HPERPES tests PEADFG(J) with J unset

Not filed. Found Dec 24, 2026 while building hspf-bmi, on HSPF 12.5 (github.com/respec/FORTRAN, tag 12.5.3.0).

## Summary

`lib3.0/SRC/HSPF125/HPERPES.FOR`, about line 1225:

    IF ( (PEADFG(J) .NE. 0) .OR. (PEADFG(J+1) .NE. 0) ) THEN

The line before sets `N= 6*(L-1)+ 2*(I-1)+ 1`, the index into `PEADFG`. `J` is not set in this loop, so `N` appears to
be meant. Whether the pesticide report prints its atmospheric deposition header then depends on what the compiler
leaves in `J`.

## To reproduce

RESPEC's TEST07 built with gfortran prints three report lines that RESPEC's Windows reference output does not.

## Suggested fix

`PEADFG(N)` and `PEADFG(N+1)`.
