"""CSDMS's BMI conformance tests (bmi-tester) on HspfBmi, run on RESPEC's standard test TEST10.

    uv run python tools/bmi_conformance.py

Runs every stage of bmi-tester (bootstrap, then 1 to 3: info, time, variables, values and grids), nothing left
out, from CSDMS's main branch at the commit pinned in pyproject.toml: the latest release, 0.5.10, predates BMI 2.0's
`points` grid type, which HspfBmi's grids are. The model is prepared as tests/conftest.py prepares it (TEST01-03 run
first with stock HSPF) in a new folder. Needs the build (tools/build_hspf.sh; $HSPFBMI_BUILD). BMI_CONFORMANCE_ARGS
adds arguments to pytest's.

bmi-tester checks each variable name against CSDMS Standard Names (standard_names 0.2.9). That check's regular
expression backtracks exponentially on a name it doesn't match, so it is swapped, for the run, for one that accepts
exactly the same names in linear time (`linear_standard_names`, as in the other Northline BMI wrappers).
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def linear_standard_names() -> None:
    """standard_names' name pattern, written so a name it doesn't match fails in linear time.

    standard_names 0.2.9 writes each half of `<object>__<quantity>` as `[a-z]+(?:[-~_]?[a-zA-Z0-9]+)*`: with the
    separator optional, a run of letters splits between the groups in exponentially many ways, all tried before a
    name fails. `[a-z][a-zA-Z0-9]*(?:[-~_][a-zA-Z0-9]+)*` is the same set of strings (a lowercase letter, then
    letters and digits, any separator followed by at least one of them) with one way to match each.
    """
    import standard_names.regex
    import standard_names.standardname

    part = r"[a-z][a-zA-Z0-9]*(?:[-~_][a-zA-Z0-9]+)*"
    pattern = re.compile(rf"^{part}__{part}$")
    standard_names.regex.STANDARD_NAME_REGEX = pattern
    standard_names.standardname.STANDARD_NAME_REGEX = pattern


def prepare(folder: Path) -> Path:
    """RESPEC's standard test inputs in folder after TEST01-03, as tests/conftest.py makes them."""
    sys.path.insert(0, str(ROOT / "tests"))
    import conftest

    if not conftest.have_build():
        raise SystemExit(f"no HSPF build in {conftest.BUILD} (tools/build_hspf.sh, or set HSPFBMI_BUILD)")
    base = next((conftest.BUILD / "src").glob("FORTRAN-*")) / "test" / "hspf" / "standard" / "Base"
    folder.mkdir(parents=True)
    for f in base.iterdir():
        if f.suffix.upper() in (".UCI", ".WDM", ".DSS") or re.match(r"TEST\d\dDT\.", f.name, re.I):
            shutil.copy2(f, folder / f.name)
    shutil.copy2(conftest.BUILD / "hspfmsg.wdm", folder / "hspfmsg.wdm")
    for t in ("01", "02", "03"):
        conftest.run_stock(folder, f"TEST{t}.UCI")
    return conftest.STEP


def main() -> int:
    from bmi_tester import __version__
    from bmi_tester.api import check_bmi

    linear_standard_names()
    args = ["-q", "-p", "no:cacheprovider", *os.environ.get("BMI_CONFORMANCE_ARGS", "").split()]
    with tempfile.TemporaryDirectory(prefix="hspf-bmi-conformance-", ignore_cleanup_errors=True) as tmp:
        step = prepare(Path(tmp) / "model")
        # bmi-tester copies the manifest (here the config alone) into a folder of its own, so every path is absolute;
        # each initialize makes the run folder afresh
        (Path(tmp) / "hspf.toml").write_text(
            f'uci = "{(Path(tmp) / "model" / "TEST10.UCI").as_posix()}"\n'
            f'run_dir = "{(Path(tmp) / "run").as_posix()}"\nhspf = "{step.as_posix()}"\n')
        print(f"bmi-tester {__version__}, every stage, TEST10", flush=True)
        prev = os.getcwd()
        os.chdir(tmp)
        try:
            return int(check_bmi("hspf_bmi:HspfBmi", input_file="hspf.toml", extra_args=args))
        finally:
            os.chdir(prev)


if __name__ == "__main__":
    sys.exit(main())
