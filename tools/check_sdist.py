"""Check that a source distribution holds only files git tracks (and the PKG-INFO the build writes).

    python tools/check_sdist.py dist/hspf_bmi-0.5.0.tar.gz

Run in CI after HSPF is built, so a build folder is there to leak. The 0.1.0 sdist took in RESPEC's source from
build/src (49.5 MB): hatchling drops every .gitignore pattern when one matches the project's own path, and GitHub's
runners keep projects under a folder named work.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        raise SystemExit(__doc__)
    tracked = set(subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                                 check=True).stdout.splitlines())
    with tarfile.open(argv[0]) as tar:
        files = [m.name.split("/", 1)[1] for m in tar.getmembers() if m.isfile() and "/" in m.name]
    extra = sorted(f for f in files if f not in tracked and f != "PKG-INFO")
    if extra:
        print(f"{argv[0]} holds {len(extra)} files git doesn't track:", file=sys.stderr)
        for f in extra[:20]:
            print(f"  {f}", file=sys.stderr)
        return 1
    size = Path(argv[0]).stat().st_size
    print(f"{argv[0]}: {len(files)} files, all tracked, {size / 1e3:.0f} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
