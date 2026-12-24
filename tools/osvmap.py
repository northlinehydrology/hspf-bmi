"""Where each variable of an HSPF operation sits in its OSV, from HSPF's own include files.

    python3 -I tools/osvmap.py <lib3.0/SRC/HSPF125> <osvmap.json>

An operation's state (its OSV, operation status vector) is the COMMON /SCRTCH/ block its module works in; HSPF
moves the block in and out of memory as a run of 4-byte words (HIOOSV.FOR). Each section's include file
(CPLPW.INC for PERLND's PWATER, and so on) declares the block up to and including that section. This compiles a
small program that includes the file and prints each variable's word offset with LOC, so the offsets are the
compiler's own, and reads each variable's type from the file's declarations (implicit typing otherwise).
"""

import json
import pathlib
import re
import subprocess
import sys
import tempfile

# operation type -> include files read (each also carries the operation's general part)
INCLUDES = {
    "PERLND": ["CPLPW.INC"],
    "IMPLND": ["CILIW.INC"],
    "RCHRES": ["CRHHD.INC"],
}


def statements(text: str) -> list[str]:
    """Fixed-form statements with continuation lines joined, comments dropped."""
    out, cur = [], None
    for line in text.replace("\r", "").split("\n"):
        if not line.strip() or line[:1] in "Cc*!":
            continue
        if len(line) > 5 and line[5] not in " 0" and cur is not None:
            cur += line[6:72]
            continue
        if cur is not None:
            out.append(cur)
        cur = line[6:72]
    if cur is not None:
        out.append(cur)
    return out


def split_names(body: str) -> list[tuple[str, str]]:
    """'A,B(3,4),C' -> [('A',''), ('B','3,4'), ('C','')], splitting only at top-level commas."""
    names, depth, cur = [], 0, ""
    for ch in body + ",":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            cur = cur.strip()
            if cur:
                m = re.match(r"^(\w+)\s*(?:\((.*)\))?$", cur)
                names.append((m.group(1).upper(), m.group(2) or ""))
            cur = ""
        else:
            cur += ch
    return names


def parse(text: str):
    """COMMON /SCRTCH/ names in order, then the file's other declared names (its EQUIVALENCE aliases, such as
    PERO for PWCF1(5,1)), and every declared type."""
    common, types, params = [], {}, set()
    for s in statements(text):
        m = re.match(r"^\s*PARAMETER\s*\((.*)\)\s*$", s, re.I)
        if m:
            params |= {p.split("=")[0].strip().upper() for p in m.group(1).split(",")}
            continue
        m = re.match(r"^\s*COMMON\s*/\s*SCRTCH\s*/(.*)$", s, re.I)
        if m:
            common += [n for n, _ in split_names(m.group(1))]
            continue
        m = re.match(r"^\s*(INTEGER|REAL|DOUBLE\s+PRECISION|CHARACTER(?:\*\d+)?)\s+(.*)$", s, re.I)
        if m:
            t = re.sub(r"\s+", " ", m.group(1).upper())
            for n, _ in split_names(m.group(2)):
                types[n] = t
    aliases = [n for n in types if n not in common and n not in params]
    return common + aliases, types


def implicit(name: str) -> str:
    return "INTEGER" if name[0] in "IJKLMN" else "REAL"


def offsets(inc_dir: pathlib.Path, inc: str, names: list[str]) -> dict[str, tuple[int, int]]:
    src = ["      PROGRAM OSVMAP", f"      INCLUDE '{inc}'", "      INTEGER*8 B", f"      B = LOC({names[0]})"]
    for n in names:
        src.append(f"      WRITE(*,'(A,1X,I8,1X,I8)') '{n}', (LOC({n})-B)/4+1, SIZEOF({n})/4")
    src.append("      END")
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d, "osvmap.f")
        f.write_text("\n".join(src) + "\n")
        exe = pathlib.Path(d, "osvmap")
        subprocess.run(["gfortran", "-w", "-ffixed-line-length-none", "-fallow-argument-mismatch",
                        "-I", str(inc_dir), str(f), "-o", str(exe)], check=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
    res = {}
    for line in out.split("\n"):
        if line.strip():
            n, w, k = line.split()
            res[n] = (int(w), int(k))
    return res


def main() -> None:
    inc_dir, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    result = {}
    for optyp, files in INCLUDES.items():
        table = {}
        for inc in files:
            common, types = parse((inc_dir / inc).read_text(errors="replace"))
            for n, (w, k) in offsets(inc_dir, inc, common).items():
                table[n] = {"word": w, "words": k, "type": types.get(n, implicit(n)), "from": inc}
        result[optyp] = table
    dst.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
