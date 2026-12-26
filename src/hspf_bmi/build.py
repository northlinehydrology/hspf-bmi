"""Build HSPF for hspf-bmi, and write WDM files for it: the ``hspf-bmi`` command.

    hspf-bmi build     # download RESPEC's HSPF 12.5 source, check it, build stock HSPF and the stepping build
    hspf-bmi where     # where the stepping build is
    hspf-bmi wdm forcing.csv model.wdm --dsn PREC=101 --dsn PETINP=102   # write a CSV's series into a WDM file

The build script, the hooks and the main program ship inside the package; the build goes to a folder of your own
(``HSPFBMI_HOME``, or by default ``~/Library/Application Support/hspf-bmi`` on macOS, ``%LOCALAPPDATA%\\hspf-bmi``
on Windows and ``~/.local/share/hspf-bmi`` elsewhere). Needs bash, curl, tar and gfortran; on Windows, an MSYS2 or
Git bash with gfortran on the PATH. The build reads and writes HEC-DSS files through the HEC-DSS library in RESPEC's
source, or without it if that library doesn't build with the compiler (``HSPFBMI_DSS=1`` requires it, ``0`` leaves
it out; docs/hecdss.md).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

TAG = "12.5.3.0"
EXE = ".exe" if sys.platform == "win32" else ""


def assets() -> Path:
    """The folder with tools/build_hspf.sh and fortran/: inside the installed package, or the repository root in a
    source checkout."""
    inside = Path(__file__).resolve().parent / "_assets"
    if (inside / "tools" / "build_hspf.sh").exists():
        return inside
    repo = Path(__file__).resolve().parents[2]
    if (repo / "tools" / "build_hspf.sh").exists():
        return repo
    raise FileNotFoundError("hspf-bmi's build files are missing from this installation")


def home() -> Path:
    """Where `hspf-bmi build` puts its build."""
    if os.environ.get("HSPFBMI_HOME"):
        return Path(os.environ["HSPFBMI_HOME"]).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "hspf-bmi"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "hspf-bmi"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "hspf-bmi"


def find_executable() -> Path:
    """The stepping build: $HSPFBMI_HSPF, else build/ in a source checkout, else `hspf-bmi build`'s."""
    if os.environ.get("HSPFBMI_HSPF"):
        return Path(os.environ["HSPFBMI_HSPF"]).expanduser()
    tried = []
    for b in (Path(__file__).resolve().parents[2] / "build", home()):
        exe = b / "step" / f"hspf{EXE}"
        if exe.is_file():
            return exe
        tried.append(str(exe))
    raise FileNotFoundError("no HSPF stepping build (looked for " + ", ".join(tried) + "): run `hspf-bmi build`, "
                            "or set hspf in the configuration or $HSPFBMI_HSPF")


def bash() -> str:
    """The bash to run the build script with: $HSPFBMI_BASH, or the first on PATH. On Windows, System32's (WSL's
    launcher) and the WindowsApps alias are passed over for MSYS2's or Git's."""
    if os.environ.get("HSPFBMI_BASH"):
        return os.environ["HSPFBMI_BASH"]
    if sys.platform != "win32":
        return shutil.which("bash") or "bash"
    root = os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))
    for d in os.environ.get("PATH", "").split(os.pathsep):
        exe = Path(d) / "bash.exe"
        where = os.path.normcase(str(exe))
        if not d or not exe.is_file() or where.startswith(root) or "windowsapps" in where:
            continue
        return str(exe)
    raise FileNotFoundError("bash not found (WSL's is passed over): run hspf-bmi build from an MSYS2 or Git bash, "
                            "or set HSPFBMI_BASH to its bash.exe")


def build() -> Path:
    """Build stock HSPF and the stepping build into home(); returns the stepping build."""
    for tool in ("curl", "tar", "gfortran"):
        if shutil.which(tool) is None:
            raise FileNotFoundError(f"{tool} not found: hspf-bmi build needs bash, curl, tar and gfortran")
    out = home()
    fwd = lambda p: Path(p).as_posix()  # noqa: E731  (bash takes D:/a/b on Windows, not D:\\a\\b)
    env = dict(os.environ, HSPFBMI_PYTHON=fwd(sys.executable))
    subprocess.run([bash(), fwd(assets() / "tools" / "build_hspf.sh"), fwd(out)], env=env, check=True)
    return out / "step" / f"hspf{EXE}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hspf-bmi", description="Build HSPF for hspf-bmi, and write WDM files for it.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help=f"download, check and build HSPF {TAG}: stock and the stepping build")
    sub.add_parser("where", help="print where the stepping build is")
    w = sub.add_parser("wdm", help="write a CSV's columns into a WDM file, each as a new dataset (hspf_bmi.wdm)")
    w.add_argument("csv", help="first column the times, evenly spaced; then a column for each series")
    w.add_argument("wdm", help="the WDM file (made if it doesn't exist)")
    w.add_argument("--dsn", action="append", required=True, metavar="COLUMN=NUMBER",
                   help="a column to write and its dataset number; repeat for each")
    w.add_argument("--times", choices=("end", "start"), default="end",
                   help="whether the times are the intervals' ends (HSPF's way, the default) or starts")
    w.add_argument("--tsform", choices=("mean", "total", "instantaneous", "minimum", "maximum"), default="mean",
                   help="the datasets' TSFORM (default mean, as HSPF gives the datasets it makes)")
    w.add_argument("--hspf", help="the stepping HSPF whose build has hspf-bmi-wdm (default: as the wrapper finds it)")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        print(f"HSPF stepping build: {build()}")
        return 0
    if a.cmd == "wdm":
        from .wdm import TSFORMS, write_csv

        try:
            dsns = {k: int(v) for k, v in (d.rsplit("=", 1) for d in a.dsn)}
        except ValueError:
            ap.error("--dsn takes COLUMN=NUMBER")
        write_csv(a.csv, a.wdm, dsns, a.times, TSFORMS[a.tsform], a.hspf)
        for name, dsn in dsns.items():
            print(f"{a.wdm}: dataset {dsn} from {name}")
        return 0
    try:
        print(find_executable())
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
