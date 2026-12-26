# HEC-DSS

Short answer: HEC-DSS builds from RESPEC's own source with gfortran alone. The build links HSPF with RESPEC's DSS
layer and the HEC-DSS library RESPEC ships, and RESPEC's DSS tests (TEST12, TEST14) then run and match RESPEC's
outputs. Since 0.6.0 it is the default: the build tries it and, if the library doesn't compile or link with the
compiler at hand, builds without it and says so, and `BUILD.txt` records `hec-dss: no` with the reason. A model whose
FILES block names a DSS file is then refused at initialize, with the fix. `HSPFBMI_DSS=1` requires HEC-DSS (the build
fails without it) and `HSPFBMI_DSS=0` leaves it out.

Checked Dec 24, 2026, on HSPF 12.5 (RESPEC tag 12.5.3.0) built with gfortran 16.1 on macOS 14 (Apple silicon). CI
builds and tests it on Linux, macOS and Windows with gfortran 13.

## What HSPF calls

HSPF reaches DSS through one of two libraries in `lib3.0/SRC`:

- `HSPNODSS` (`HDSSX.FOR`), a build without HEC-DSS: stubs. `ZOPEN` returns status -999, so HSPF stops before running
  any UCI whose FILES block names a DSS file. TEST12 and TEST14 write empty echo files and nothing else.
- `HSPDSS`, RESPEC's DSS layer: `DSSDS` (`HRINDSS.FOR`) checks each DSS dataset at input time, `GETDSS` and `DSSGET`
  (`HRUNTSGD.FOR`) read a time series into the INPAD, `PUTDSS` and `DSSPUT` (`HRUNTSPD.FOR`) write one from it, and
  `HDSSUT.FOR` holds `CHKDSS`, `DSSCLO` and date conversions.

The HEC-DSS library routines they call:

| caller | routines |
|---|---|
| `HSPF125/HFILES.FOR` (opening the files) | `ZSET`, `ZOPEN`, `ATTACH`, `ATTEND` |
| `HSPF125/HRINGEN.FOR` (PATHNAMES block) | `ZCHKPN` |
| `HSPDSS` | `ZRRTS` (read), `ZSRTS` (write), `ZOFSET`, `ZUPATH`, `ZINQIR`, `ZGINTL`, `ZCLOSE`, and HEC's date routines `DATYMD`, `DATJUL`, `YMDDAT`, `JULDAT` |
| `HSPFBAT.FOR` (end of run) | `DSSCLO` (HSPDSS), which calls `ZCLOSE` |

`ATTACH` and `ATTEND` come from HEC's command-line file assignment, and HSPF calls them for every file, DSS or not.
HSPF keeps a 300-word file table per DSS file, for up to five (`CIFLTB.INC`: `IFLSIZ = 300`, `MAXDSS = 5`; the
FILES block's `DSS1` to `DSS5`).

The version is DSS 6. `lib3.0/SRC/hec` is HEC's DSS version 6 Fortran library ("DSS File Structure Level 6",
HEC 1988, in `ZOPEN.FOR`), and it writes files of version `6-GY`. RESPEC's test files `TEST1.DSS` and `TEST2.DSS`
are version `6-GY` too. RESPEC's own Windows solution (`f90apps/Hspf12.5Intel/Hspf12.5Intel.sln`) has `hec` and
`hspdss` projects, so RESPEC's HSPF 12.5 is built with DSS.

## Where the library's source is, and its license

- **RESPEC's copy**, `lib3.0/SRC/hec`: 321 Fortran files and 25 include files, in the tarball the build already
  downloads and checks by SHA-256. RESPEC's repository has no license file. The files name HEC (the Corps of
  Engineers' Hydrologic Engineering Center) as their author, so the library appears to be a U.S. government work,
  as HSPF is. That is an inference, not something HEC or RESPEC states.
- **HEC's current library**, github.com/HydrologicEngineeringCenter/hec-dss, under the MIT license. Its `main`
  branch is DSS 7 only. Its `master` branch is DSS 7 and DSS 6: a C library (`heclib_c`) with a Fortran layer
  (`heclib_f`) that keeps the old Fortran names (`zopen`, `zset`, `zrrts`, `zsrts`, `zclose`); its `zopen` opens a
  version 6 file through `zopen6Int`. There are no GitHub releases, only version tags (`7-IU-15`, `version-7.4`). Its
  makefile builds it with gcc, gfortran and zlib on Linux and macOS; on Windows it builds with Visual Studio 2022
  and Intel Fortran.

## Does it build with gfortran?

**RESPEC's copy: yes**, on this Mac, with no C compiler and no download beyond RESPEC's source. The library has
variants of its system-dependent files for several machines, marked by suffix. RESPEC's Intel project
(`lib3.0/IntelLibs/hec/hec.vfproj`) compiles the PC and Intel ones, which don't suit gfortran:

- `BKDATWPC` describes 2-byte machine words ("IBM-PC using MS Fortran", its comment says), and `GETHOLIN90` and
  `PUTHOLIN90`, paired with it, address the library's buffers as `INTEGER*2`. gfortran rejects those two (`IAND` on
  mixed integer kinds).
- `ZFNAMEPC` upper-cases each file name and adds `.DSS` to a name without an extension. On a filesystem that keeps
  case, that is another file than the one the UCI names.
- `ATTCRKIN90` reads file assignments from the program's first command-line argument (`GETARG`), and `ATTCRKPC`
  from Lahey's `GETCL`.

The build takes the Unix variant (`..DG.FOR`) of each instead: 4-byte words (gfortran's default integer), `/` in
paths, names kept as given. The
Unix `ATTCRK` reads no command line, so `ATTACH` gives each file the name in the UCI's FILES block, as the stub does,
and the stepping build's argument (the UCI's name) is not read as a file assignment. Beyond that:

- Four files gfortran rejects are left out: `CHRIO1DG`, `PUFBFW`, `SUBDAT` and `ZFVER_DG`. Nothing in HSPF or the
  library calls them.
- `WHEN.FOR` and `NAMLST.FOR` are compiled with `-std=f95`. They call the library's `CTIME`, and under gfortran's
  default standard the call goes to gfortran's own `CTIME` (a GNU extension) instead.
- The library stamps each write with Lahey's `TIME` and `DATE`. `fortran/lahey_time.f90` gives the same strings
  from `DATE_AND_TIME`.
- The DOS interrupt routines (`OPENF`, `READF`, `WRITF`, `SEEKF`, `CREAF`, `CLOSF`, through Lahey's `INTRUP`)
  compile but are never linked: this `ZOPEN` opens DSS files with Fortran direct-access I/O.

Linux and Windows build the same files. `tools/include_case.py` now also reads `.h` files, for the library's include
names on a filesystem that keeps case.

**HEC's current library: not built here.** Besides a C compiler and zlib, it needs a larger file table than HSPF
keeps. HEC's own Fortran tests declare `integer(8) ifltab(600)` (4800 bytes) and its C code treats the table as
64-bit words, while HSPF passes 300 4-byte words (1200 bytes). Linking HSPF 12.5 against it would mean raising
`IFLSIZ` in `CIFLTB.INC`, a change to RESPEC's source.

## What linking takes

With HEC-DSS both programs link `HSPF125 HSPDSS WDM ADWDM UTIL AIDE hec` (in place of `HSPNODSS`) and the
two Lahey routines. The build also writes `<build>/dssdump`, which prints a DSS file's time series through the same
library (`fortran/dssdump.f90`); the tests compare DSS files with it, because the library stamps every write with
the time. One routine name is in both HSPF's libraries and the DSS library: `ZDELET`, AIDE's file delete and HEC's
record delete. Only HEC's `ZRENAM` calls it, and HSPF never calls `ZRENAM`, so neither is linked.

## Results

The DSS build runs all sixteen of RESPEC's standard tests in sequence. Every output of the other fourteen is
byte-identical to those of the build without HEC-DSS, and WDM files hold the same series, apart from the nine TEST12
adds to `test2.wdm`.

- **TEST14** (MUTSIN copying sequential data into two DSS files): the echo file is identical to RESPEC's, and the
  ten series it writes are identical, value for value, to those in RESPEC's DSS files, also when it writes into
  new, empty DSS files.
- **TEST12** (PERLND, IMPLND and RCHRES with heat and nutrients, nine daily series to DSS): the series match RESPEC's
  to a relative 7e-6 (plant nitrogen), 6e-5 (nitrogen outflow), 4e-7 (water temperature) and 5e-4 (bed heat flux),
  with the atmospheric deposition input identical; heat exchange differs by up to 1.4e-3 near zero. Its report
  values differ from RESPEC's by a median relative 1e-4 (among values of 1 or more, 16.9 against 17.0 at most), and
  its PLTGEN values by up to a relative 1.5e-3. RESPEC's TEST12 and TEST10 echo files predate the PLANK table's
  `PHFXFG`, `PHMXFX` and `PHFXAD` fields, so those lines differ in both.

Through the stepping build (`tests/test_standard_models.py`, the DSS build): TEST12 and LATE12 write the same DSS
series unpaused, daily and hourly. Their reports come out as the same pages in another order. Their echo files
differ in which capped warnings print, as TEST07's and TEST08's do. `test2.wdm` differs by less than 1e-8: WDM's
compression tolerance, as in TEST16 (docs/feasibility.md). TEST14 runs unpaused; `HspfBmi` refuses it because its
MUTSIN is outside an INGRP block.

## Recommendation

Build DSS from RESPEC's copy of the library. It needs nothing beyond gfortran and RESPEC's checked source, changes
no RESPEC file, and gives RESPEC's own DSS results. Done: optional from Dec 24, 2026 and, after CI passed it on all
three operating systems, the default in 0.6.0, so models that read DSS run and the build differs from RESPEC's
Windows build in one less way. A compiler the old library won't build with falls back to the stubs, so a model
without DSS never waits on it. HEC's current library is the
better long-term DSS code (maintained, MIT, DSS 7). HSPF 12.5 can't use it without a change to RESPEC's file table,
so that is a question for RESPEC.
