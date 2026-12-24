# Changelog

## Unreleased

First version, for HSPF 12.5 (RESPEC tag 12.5.3.0).

- `HspfBmi`, HSPF as a BMI 2.0 model in Python: one unbroken HSPF run paused at the end of each update. Variables
  are the PERLND, IMPLND and RCHRES water states and fluxes in SI units; stores can be set. A UCI with more than one
  ingroup, and a time step that is not a whole number of the ingroup's INDELT, are refused.
- The stepping build: RESPEC's HSPF libraries, unchanged, linked with hspf-bmi's main program and its own versions
  of HSPF's coupling hooks `HSPF_INI` and `EXT_UPDATE` (`fortran/`), which pause HSPF at each window and answer
  commands over standard input and output. Without a window it writes what stock HSPF writes.
- Each pause reports the date the ingroup's first operation keeps, at that operation type's own word, which
  `tools/osvmap.py` finds for all eleven types from HSPF's include files.
- `hspf-bmi build` builds stock HSPF and the stepping build from the package's own copy of the build files
  (`HSPFBMI_HOME`); `tools/build_hspf.sh` does the same in a checkout. Runs on Linux, macOS and Windows bash.
- Tests: RESPEC's standard models (TEST04 to TEST11 and TEST15, the same started a day later, and TEST10 writing to
  its WDM file) stock and through HspfBmi at daily and hourly steps, every output file compared with stock HSPF's
  against a table of the differences HSPF's own inspan dependence causes; TEST10 values against HSPF's printout; a
  set value reaching HSPF; CSDMS's bmi-tester, every stage.
- Feasibility note (docs/feasibility.md): options for stepping HSPF, the check over the standard tests, and the two
  places HSPF's results already depend on its inspan layout.
- CI on Linux, macOS and Windows; a release workflow that checks the wheel alone on each and publishes to PyPI by
  trusted publishing (`tools/check_wheel.py`, `.github/workflows/publish.yml`).
