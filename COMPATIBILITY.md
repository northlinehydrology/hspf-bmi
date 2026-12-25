# HSPF versions

hspf-bmi steps HSPF through the external-coupling hooks HSPF already calls (`HSPF_INI` and `EXT_UPDATE` in
`HOSUPER.FOR`) and reads and writes each operation's state at word offsets taken from HSPF's include files, so it
depends on where that version keeps its state and when it calls the hooks. A version is supported only when its
source has been read for that and the tests pass on it. The build script pins RESPEC's source by checksum.

| HSPF | Source | Status | Tested on |
|---|---|---|---|
| 12.5 | RESPEC `respec/FORTRAN`, tag 12.5.3.0 (commit 66b75fc) | `HspfBmi`: PERLND, IMPLND and RCHRES water, temperature and heat, sediment, dissolved oxygen, BOD and nutrients; reach inflows and outflow demands; saving and loading a run's state | macOS 14 arm64, gfortran 16.1: RESPEC's standard tests TEST01 to TEST11, TEST13, TEST15 and TEST16 run, and with HEC-DSS also TEST12 and TEST14; against RESPEC's Windows reference outputs, the echo files identical except TEST07, TEST08, TEST10, TEST12 and TEST13, DISPLY tables within the last printed digit (docs/feasibility.md, docs/hecdss.md). `tests/test_standard_models.py`: 23 models (26 with HEC-DSS) stock, with no pauses and through HspfBmi daily and hourly, every file as the table in that file says. Real models: USGS's Salinas Valley model and Cameron County's (docs/real-models.md). CI: Ubuntu, macOS 15 and Windows, gfortran 13, with and without HEC-DSS |
| 12.4 and earlier, HSPF 11 | | Not supported: not read | — |

## Policy

- A new HSPF release is added when its hooks, OSV layout and include files have been read against the wrapper, the
  build works and the standard tests pass on all three platforms. Then the pinned checksum moves.
- RESPEC's reference outputs come from its own Windows build. Ours differ from them in the last printed digits on
  some values because of the compiler and maths library, not the code. The wrapper is held to our own stock build:
  byte for byte, page by page where HSPF prints the same pages in another order, and WDM files by series.
- HEC-DSS is optional (`HSPFBMI_DSS=1`, docs/hecdss.md): it builds the HEC-DSS version 6 library in RESPEC's
  source with gfortran. The default build links `HSPNODSS`, so models that read or write DSS (TEST12, TEST14) stop
  at opening their files.
- RESPEC's include files declare `COMMON /CRINTP/` at three sizes. The build links a definition of it at the largest
  (`fortran/crintp.f`), since Apple's linker otherwise gives it a smaller one and TEST13 and TEST16 never finish
  (docs/feasibility.md).

## Platforms

HSPF is Fortran 77 and builds with gfortran on Linux, macOS (Apple silicon and Intel) and Windows (MSYS2 or Git
bash). The build chooses RESPEC's gfortran and Unix variant of each system-dependent file, in HSPF and in the HEC-DSS
library, and links normally.
