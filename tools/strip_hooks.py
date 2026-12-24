"""Copy HSPF's batch driver routines (Hspsta.for) without HSPF_INI and EXT_UPDATE.

    python3 -I tools/strip_hooks.py <Hspsta.for> <out.for>

fortran/hspf_bmi_hooks.f90 supplies those two; every other routine in Hspsta.for is kept as RESPEC wrote it.
"""

import re
import sys


def strip(text: str) -> str:
    out, skip, removed = [], False, []
    for line in text.split("\n"):
        m = re.match(r"^      SUBROUTINE\s+(HSPF_INI|EXT_UPDATE)\b", line)
        if m:
            skip = True
            removed.append(m.group(1))
            continue
        if skip:
            if re.match(r"^      END\s*$", line):
                skip = False
            continue
        out.append(line)
    if sorted(removed) != ["EXT_UPDATE", "HSPF_INI"]:
        raise SystemExit(f"expected HSPF_INI and EXT_UPDATE once each, found {removed}")
    return "\n".join(out)


if __name__ == "__main__":
    src, dst = sys.argv[1:3]
    with open(src, errors="replace") as f:
        text = f.read()
    with open(dst, "w") as f:
        f.write(strip(text))
