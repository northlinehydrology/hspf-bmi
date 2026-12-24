"""Give every file an HSPF source includes a copy under the exact name it is included by.

    python3 -I tools/include_case.py <dir> [<dir> ...]

RESPEC's source was written on Windows, where file names ignore case: `INCLUDE 'crin2.inc'` finds CRIN2.INC. On a
filesystem that keeps case (Linux), gfortran looks for the exact name. This reads every INCLUDE line in the
directories' Fortran sources and include files and, for each name with no file of exactly that name in a directory
but one that differs only in case, copies the file to that name in the same directory. Where the filesystem ignores
case (macOS, Windows) the name already resolves and nothing is copied. Prints how many copies it made.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

INCLUDE = re.compile(r"^[^cC*!].*?\bINCLUDE\s+'([^']+)'", re.I)
SOURCES = {".for", ".f", ".inc", ".f90", ".h"}  # .h: the HEC-DSS library's include files


def included(dirs: list[Path]) -> set[str]:
    names = set()
    for d in dirs:
        for f in d.iterdir():
            if f.suffix.lower() in SOURCES:
                for line in f.read_text(errors="replace").splitlines():
                    m = INCLUDE.match(line)
                    if m:
                        names.add(m.group(1).strip())
    return names


def main(argv: list[str]) -> int:
    dirs = [Path(a) for a in argv]
    copies = 0
    for name in sorted(included(dirs)):
        for d in dirs:
            if (d / name).exists():  # exact, or a filesystem that ignores case
                continue
            match = [f for f in d.iterdir() if f.name.lower() == name.lower()]
            if match:
                shutil.copy2(match[0], d / name)
                copies += 1
    print(f"include_case: {copies} copies under the names the source includes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
