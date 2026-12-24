# Contributing

hspf-bmi is meant to be a standalone BMI for HSPF: any BMI framework or driver can use it. It is being written so
that an HSPF watershed model can be stepped day by day with the other models of a basin study, as
[Basin Ledger](https://github.com/northlinehydrology/basinledger) does. So the one promise it makes is: **stepped
through the wrapper, HSPF gives the same output as stock HSPF on the same machine.** The rules below follow from
that.

PERLND, IMPLND and RCHRES water, temperature, sediment, dissolved oxygen and nutrients are exposed now; the
constituents a UCI names (CONS, GQUAL, PQUAL, IQUAL) are next. Issues and discussion are welcome.

## Ways to contribute

- **Report a problem** with the build or the tests: your platform, compiler and version, what you ran and what
  happened.
- **Try your own HSPF model.** A UCI that HspfBmi refuses, or that gives different output stepped than unbroken, is
  worth an issue, with the UCI and its inputs if they can be shared.
- **Comment on the design.** Especially from people who run HSPF for TMDLs, permits or research: which variables a
  coupled run needs, and which HSPF options it has to support.

## Rules for changes

1. **HSPF's numbers, not ours.** The wrapper changes when HSPF stops, never how it computes. With no window set, the
   stepping build writes what stock HSPF writes, byte for byte.
2. **No change to HSPF's source.** HSPF comes from RESPEC at a pinned checksum. The stepping build fills in hooks
   HSPF already calls (`HSPF_INI`, `EXT_UPDATE`) and has its own main program; the library code is RESPEC's.
3. **The model as built.** The wrapper adds no operations, connections, time series or tables. A coupled study that
   needs them builds them into the UCI first.
4. **Values through HSPF's own state.** A value set from outside goes into the operation's OSV, where HSPF keeps it
   between inspans, and a test shows HSPF computes from it.
5. **HSPF's behaviour is written down.** Anything HSPF does that a coupling has to know about (units, clocks,
   inspans, options) goes in the docs with the source line it comes from.
6. **Plain writing.** Documentation and comments say what the code does and why, plainly.

## Running the checks

```bash
tools/build_hspf.sh
uv sync
uv run pytest
```

`tests/test_standard_models.py` runs RESPEC's standard models stock and through HspfBmi and compares every file;
its table of expected differences changes only with a reason written beside it. `uv run python -I
tools/check_stepping.py --late` runs the stepping build directly over the same models at any window and writes a
table of results.

CI runs the tests on Linux, macOS and Windows (`.github/workflows/test.yml`). A release is a tag `v*` with the
version in `pyproject.toml`, `src/hspf_bmi/__init__.py`, `CITATION.cff` and a `CHANGELOG.md` heading
(`.github/workflows/publish.yml`). Its wheel check, `uv run python tools/check_wheel.py`, runs each night too and
should pass locally before a tag: it runs the suite from a folder outside the checkout, so a test that reads a file
the check doesn't copy fails there and nowhere else.

## Conduct

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## License of contributions

Everything here is under the BSD 3-Clause license. By opening a pull request you agree to license your
contribution that way.
