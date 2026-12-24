"""Build the wheel and check it the way a user gets it: installed with nothing else into a new environment, away
from the source checkout, HSPF built by the installed package's own `hspf-bmi build`, and the whole test suite run
against that.

    uv run python tools/check_wheel.py [--out dist]
    uv run python tools/check_wheel.py --wheel dist/hspf_bmi-0.1.0-py3-none-any.whl

With --wheel it checks that wheel (the release's own, in the publish workflow) instead of building one.

The tests (with tools/bmi_conformance.py and tools/check_real_model.py, which they run, and docs/standard-names.md,
which they check) are copied to a folder outside the checkout and run there with the new environment's Python, so
`import hspf_bmi` can only find the installed wheel. The build `hspf-bmi build` makes holds everything the tests read
(stock HSPF, the stepping build, the message file, the OSV map and RESPEC's source with its test models), so the tests
run on it alone. Prints the wheel's path.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def bmi_tester_requirement() -> str:
    """bmi-tester at the commit pyproject.toml pins, as a pip requirement."""
    src = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"]["sources"]["bmi-tester"]
    return f"bmi-tester[units] @ git+{src['git']}@{src['rev']}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--wheel", type=Path, help="check this wheel rather than building one")
    a = ap.parse_args(argv)
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv not found")

    if a.wheel:
        wheel = a.wheel.resolve()
        if not wheel.is_file():
            raise SystemExit(f"no wheel at {wheel}")
    else:
        a.out.mkdir(parents=True, exist_ok=True)
        before = set(a.out.glob("*.whl"))
        subprocess.run([uv, "build", "--wheel", "-o", str(a.out), str(ROOT)], check=True)
        wheel, = set(a.out.glob("*.whl")) - before
        print(f"built {wheel.name}")

    with tempfile.TemporaryDirectory(prefix="hspf-bmi-wheel-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        venv = tmp / "venv"
        subprocess.run([uv, "venv", "-q", "--python", f"{sys.version_info.major}.{sys.version_info.minor}", str(venv)],
                       check=True)
        bindir = venv / ("Scripts" if sys.platform == "win32" else "bin")
        py = bindir / ("python.exe" if sys.platform == "win32" else "python")
        subprocess.run([uv, "pip", "install", "-q", "--python", str(py), f"{wheel}[wdm]", "pytest",
                        bmi_tester_requirement()], check=True)

        home = tmp / "home"
        env = dict(os.environ, HSPFBMI_HOME=str(home), HSPFBMI_BUILD=str(home), HSPFBMI_REQUIRE="1")
        env.pop("HSPFBMI_HSPF", None)
        cli = bindir / ("hspf-bmi.exe" if sys.platform == "win32" else "hspf-bmi")
        subprocess.run([str(cli), "build"], cwd=tmp, env=env, check=True)
        exe = subprocess.run([str(cli), "where"], cwd=tmp, env=env, capture_output=True, text=True,
                             check=True).stdout.strip()
        if not Path(exe).is_relative_to(home):
            print(f"the tests would use {exe}, not the installed package's build", file=sys.stderr)
            return 1

        shutil.copytree(ROOT / "tests", tmp / "tests", ignore=shutil.ignore_patterns("__pycache__"))
        (tmp / "tools").mkdir()
        for tool in ("bmi_conformance.py", "check_real_model.py"):
            shutil.copy2(ROOT / "tools" / tool, tmp / "tools" / tool)
        (tmp / "docs").mkdir()
        shutil.copy2(ROOT / "docs" / "standard-names.md", tmp / "docs" / "standard-names.md")
        r = subprocess.run([str(py), "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tmp, env=env)
        if r.returncode:
            return r.returncode
        where = subprocess.run([str(py), "-c", "import hspf_bmi; print(hspf_bmi.__file__)"],
                               cwd=tmp, capture_output=True, text=True, check=True).stdout.strip()
        if str(ROOT) in where:
            print(f"the tests imported the checkout, not the wheel: {where}", file=sys.stderr)
            return 1
        print(f"the tests ran on the installed wheel ({where}) with HSPF built by it ({exe})")
    print(wheel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
