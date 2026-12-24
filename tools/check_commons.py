"""Check that a linked HSPF gives every COMMON block the room its largest declaration needs (macOS).

    python3 -I tools/check_commons.py <program> <obj-dir>

HSPF declares some COMMON blocks at different lengths in different files: the run interpreter's /CRINTP/ is 128,000
bytes in 35 files, 129,600 in two and 1,388,000 in six (CRIN3.INC and CRIN4.INC add the time series interpreter's
tables). Fortran leaves the block's size to the linker, and GNU ld (Linux, Windows) takes the largest. Apple's newer
linker (the default since Xcode 15) does not: it gave /CRINTP/ 129,600 bytes, so the time series interpreter wrote up
to 1.26 MB past it, over the special actions' tables and HSPF's time series instructions. TEST13 and TEST16 looped,
and the Salinas Valley model stopped at its first time step (docs/real-models.md). Nothing reports this: a bounds
check can't see it. tools/build_hspf.sh runs this check on macOS after linking and fails the build if a block is short.

Reads symbols with `nm`: each object's common blocks and sizes (`nm -m`), and the program's symbols in address
order. An object counts if one of its functions is in the program. A block's room is the distance from its address
to the next symbol's.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def nm(*args: str) -> list[str]:
    return subprocess.run(["nm", *args], capture_output=True, text=True, check=True).stdout.splitlines()


def declared(objdir: Path, functions: set[str]) -> dict[str, tuple[int, str]]:
    """Each common block's largest size among the objects linked into the program, and that object."""
    out: dict[str, tuple[int, str]] = {}
    for obj in sorted(objdir.rglob("*.o")):
        lines = nm("-m", str(obj))
        if not any("(__TEXT,__text) external" in ln and ln.split()[-1] in functions for ln in lines):
            continue
        for ln in lines:
            if "(common)" in ln:
                size, name = int(ln.split()[0], 16), ln.split()[-1]
                if size > out.get(name, (0, ""))[0]:
                    out[name] = (size, obj.name)
    return out


def room(program: Path) -> tuple[dict[str, int], set[str]]:
    """Bytes from each data symbol to the next, and the program's functions."""
    rows, functions = [], set()
    for ln in nm("-n", str(program)):
        w = ln.split()
        if len(w) == 3:
            rows.append((int(w[0], 16), w[2]))
            if w[1] == "T":
                functions.add(w[2])
    return {name: rows[i + 1][0] - addr for i, (addr, name) in enumerate(rows[:-1])}, functions


def main(argv: list[str]) -> int:
    program, objdir = Path(argv[0]), Path(argv[1])
    sizes, functions = room(program)
    short = [(name, need, src, sizes[name]) for name, (need, src) in declared(objdir, functions).items()
             if name in sizes and sizes[name] < need]
    for name, need, src, got in short:
        print(f"{program}: COMMON {name.strip('_').upper()} has {got} bytes; {src} declares {need}", file=sys.stderr)
    return 1 if short else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
