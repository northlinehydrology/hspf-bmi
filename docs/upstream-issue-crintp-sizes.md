# Draft issue for RESPEC: COMMON /CRINTP/ is declared at three sizes

Not filed. Found Dec 24, 2026 while building hspf-bmi, on HSPF 12.5 (github.com/respec/FORTRAN, tag 12.5.3.0).

## Summary

The run interpreter's tables share `COMMON /CRINTP/`, which RESPEC's include files declare at three sizes:

- `CRIN1.INC` and `CRIN2.INC`: 128000 bytes;
- `CSPEC.INC`: 129600 bytes (`Specact.FOR`, `HIOSTA.FOR`);
- `CRIN3.INC` and `CRIN4.INC`: 1388000 bytes (`HRINSEQ`, `HRINTS`, `HRINTSS`, `HSPFEC`, `HTSINSI`, `HTSINSZ`).

Fortran 77 requires a named common block to have the same size in every program unit. Most linkers accept unequal
sizes and use the largest, so the Windows build and GNU ld on Linux work. Apple's linker since Xcode 15 compares the
sizes by their low 16 bits only, and of these three, 129600 has the largest low 16 bits. A macOS build of HSPF 12.5
with gfortran therefore gives `/CRINTP/` 129600 bytes. The time series linkage interpreter then writes past its end
into the special action tables (`/CSPUVR/`, `/CSPVQD/`) and `/CTSGPM/`. Other compilers and linkers may do other
things with the mismatch.

## To reproduce

Build HSPF 12.5 with gfortran on macOS 14 or later with Xcode 15's linker, and run RESPEC's TEST13 or TEST16. Each
loops without end at its first special action: `GTQUAN` (`Specact.FOR`, the loop near line 5617) reads a corrupted
pipe position and lag. The same build linked with `-Wl,-ld_classic`, or on Linux, runs both tests to the end.

## Suggested fix

Declare `/CRINTP/` at its full size in `CRIN1.INC`, `CRIN2.INC` and `CSPEC.INC`, as `CRIN3.INC` does, or define it
once in a BLOCK DATA. hspf-bmi works around it in its build with a BLOCK DATA that includes `CRIN3.INC`
(`fortran/crintp.f`), without changing RESPEC's files.
