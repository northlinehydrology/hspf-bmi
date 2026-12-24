"""Compare the files two HSPF runs wrote, allowing for what HSPF's inspan layout changes and nothing else.

HSPF prints its reports a page at a time as it finishes each inspan, writes .ech warnings in the order it meets
them, writes .hbn records operation by operation within each inspan, and lays out a WDM file's blocks in the order
they are written (stamping each write with the time). So the same results, computed in other inspans, can come out
in another order. These functions say whether two files hold the same content:

    identical    byte for byte
    reordered    the same pages (.out, .eng, .met), warning blocks (.ech) or records (.hbn), in another order
    same series  WDM files with the same datasets, attributes and values
    differs      anything else
"""

from __future__ import annotations

import collections
import re
from pathlib import Path

PAGE_FILES = (".out", ".ech", ".eng", ".met")


def page_blocks(path: Path, kind: str) -> collections.Counter:
    text = path.read_text(errors="replace").replace("\r", "")
    if kind == "ech":
        sep = r"\n(?= \*{20,}\n \*\s+\*\n \*  (?:ERROR|WARNING))"
    else:
        sep = r"\n(?=1\n)"  # a page starts with a form feed control "1" in column 1
    return collections.Counter(re.split(sep, text))


def hbn_records(path: Path) -> list[bytes]:
    """Records of an .hbn file as HBINUX writes it: a 0xFD byte, then for each record a 4-byte length field
    (length * 4 + 3, little-endian), the record, and a 1- to 3-byte back-pointer (PAKLEN)."""
    b = path.read_bytes()
    if b[:1] != b"\xfd":
        raise ValueError(f"{path} does not start with 0xFD")
    i, out = 1, []
    while i < len(b):
        n = int.from_bytes(b[i : i + 4], "little") >> 2
        out.append(b[i + 4 : i + 4 + n])
        back = (n + 4) * 4 + 1
        i += 4 + n + (3 if back >= 65536 else 2 if back >= 256 else 1)
    return out


def compare_file(a: Path, b: Path) -> str:
    if not b.exists():
        return "missing"
    if a.read_bytes() == b.read_bytes():
        return "identical"
    suffix = a.suffix.lower()
    if suffix in PAGE_FILES:
        kind = "ech" if suffix == ".ech" else "out"  # .ech: warning blocks; the others: pages
        if page_blocks(a, kind) == page_blocks(b, kind):
            return "reordered"
    elif suffix == ".hbn":
        if collections.Counter(hbn_records(a)) == collections.Counter(hbn_records(b)):
            return "reordered"
    elif suffix == ".wdm":
        if same_wdm_series(a, b):
            return "same series"
    return "differs"


def same_wdm_series(a: Path, b: Path) -> bool:
    """True if two WDM files hold the same datasets with the same attributes, dates and values. A WDM file's blocks
    are laid out in the order they are written, so a dataset written window by window takes a different layout
    from one written in one piece."""
    from wdmtoolbox import wdmtoolbox as w  # the "wdm" extra

    da, db = w.listdsns(str(a)), w.listdsns(str(b))
    if list(da) != list(db) or any(str(da[k]) != str(db[k]) for k in da):
        return False
    for dsn in da:
        x, y = w.extract(f"{a},{dsn}"), w.extract(f"{b},{dsn}")
        if not (x.index.equals(y.index) and x.values.tobytes() == y.values.tobytes()):
            return False
    return True
