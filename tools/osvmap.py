"""Where each variable of an HSPF operation sits in its OSV, from HSPF's own include files.

    python3 -I tools/osvmap.py <lib3.0/SRC/HSPF125> <osvmap.json> [<dates.inc>]

An operation's state (its OSV, operation status vector) is the COMMON /SCRTCH/ block its module works in; HSPF
moves the block in and out of memory as a run of 4-byte words (HIOOSV.FOR). Each section's include file
(CPLPW.INC for PERLND's PWATER, and so on) declares the block up to and including that section. This compiles a
small program that includes the file and prints each variable's word offset with LOC, so the offsets are the
compiler's own, and reads each variable's type from the file's declarations (implicit typing otherwise).

It also finds, for each of HSPF's eleven operation types, the word where the operation keeps its date (YR, MON, DAY,
HR, MIN): "dates" in the JSON, and with a third argument a Fortran include file the stepping build's hooks read, so
a pause reports HSPF's own date whichever operation an ingroup starts with.
"""

import json
import pathlib
import re
import subprocess
import sys
import tempfile

# operation type -> include files read, one per section the wrapper reads (each also carries the operation's
# general part): PWATER, PSTEMP, PWTGAS, SEDMNT, ATEMP, SNOW; IWATER, IWTGAS, SOLIDS, ATEMP, SNOW; HYDR, HTRCH,
# SEDTRN, OXRX, NUTRX. ATEMP and SNOW keep the meteorological inputs they read (GATMP; PREC, DTMPG, WINMOV, SOLRAD)
INCLUDES = {
    "PERLND": ["CPLPW.INC", "CPLST.INC", "CPLPS.INC", "CPLSE.INC", "CPLAT.INC", "CPLSN.INC"],
    "IMPLND": ["CILIW.INC", "CILIG.INC", "CILSL.INC", "CILAT.INC", "CILSN.INC"],
    "RCHRES": ["CRHHD.INC", "CRHHT.INC", "CRHSE.INC", "CRHOX.INC", "CRHNU.INC"],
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

# operation type number (HOSUPER's dispatch order) -> name and an include file that declares its YR
DATES = {
    1: ("PERLND", "CPLPW.INC"), 2: ("IMPLND", "CILIW.INC"), 3: ("RCHRES", "CRHHD.INC"), 4: ("COPY", "CCOPY.INC"),
    5: ("PLTGEN", "CPLTG.INC"), 6: ("DISPLY", "CDISP.INC"), 7: ("DURANL", "CDURA.INC"), 8: ("GENER", "CGENE.INC"),
    9: ("MUTSIN", "CMUTS.INC"), 10: ("BMPRAC", "CBMPR.INC"), 11: ("REPORT", "CREPT.INC"),
}


def implicit(name: str) -> str:
    return "INTEGER" if name[0] in "IJKLMN" else "REAL"


def offsets(inc_dir: pathlib.Path, inc: str, names: list[str]) -> dict[str, tuple[int, int]]:
    src = ["      PROGRAM OSVMAP", f"      INCLUDE '{inc}'", "      INTEGER*8 HBMIB0", f"      HBMIB0 = LOC({names[0]})"]
    for n in names:
        src.append(f"      WRITE(*,'(A,1X,I8,1X,I8)') '{n}', (LOC({n})-HBMIB0)/4+1, SIZEOF({n})/4")
    src.append("      END")
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d, "osvmap.f")
        f.write_text("\n".join(src) + "\n")
        exe = pathlib.Path(d, "osvmap.exe" if sys.platform == "win32" else "osvmap")
        subprocess.run(["gfortran", "-w", "-ffixed-line-length-none", "-fallow-argument-mismatch",
                        "-I", str(inc_dir), str(f), "-o", str(exe)], check=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
    res = {}
    for line in out.split("\n"):
        if line.strip():
            n, w, k = line.split()
            res[n] = (int(w), int(k))
    return res


# The build's format, which HspfBmi checks (hspf_bmi.bmi.BUILD_FORMAT, the same number), so that a build made by an
# older hspf-bmi is made again rather than misread. Raise both when the hooks' commands or this map's contents change.
FORMAT = 5


def main() -> None:
    inc_dir, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    result = {"format": FORMAT}
    for optyp, files in INCLUDES.items():
        table = {}
        for inc in files:
            common, types = parse((inc_dir / inc).read_text(errors="replace"))
            for n, (w, k) in offsets(inc_dir, inc, common).items():
                entry = {"word": w, "words": k, "type": types.get(n, implicit(n)), "from": inc}
                if n not in table:
                    table[n] = entry
                elif n.startswith("DUM"):
                    continue  # HSPF's padding arrays (DUM1, DUMRCH, ...) differ from file to file
                elif {x: table[n][x] for x in ("word", "words", "type")} != {x: entry[x] for x in ("word", "words", "type")}:
                    # every file declares the same OSV, so a name sits at one place in all of them
                    raise SystemExit(f"{optyp} {n}: {table[n]['from']} and {inc} disagree: {table[n]} {entry}")
        result[optyp] = table
    dates = {}
    for num, (optyp, inc) in DATES.items():
        common, _ = parse((inc_dir / inc).read_text(errors="replace"))
        got = offsets(inc_dir, inc, [common[0], "YR", "MIN"])
        if got["MIN"][0] != got["YR"][0] + 4:
            raise SystemExit(f"{inc}: YR..MIN are not five consecutive words")
        dates[num] = got["YR"][0]
    result["dates"] = {str(n): {"operation": DATES[n][0], "word": w} for n, w in dates.items()}
    dst.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    if len(sys.argv) > 3:
        words = ", ".join(str(dates[n]) for n in sorted(dates))
        pathlib.Path(sys.argv[3]).write_text(
            "! OSV word of YR (then MON, DAY, HR, MIN) by operation type, PERLND (1) to REPORT (11); from tools/osvmap.py\n"
            f"integer, parameter :: date_word(11) = [{words}]\n")


if __name__ == "__main__":
    main()
