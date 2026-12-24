"""The UCI as the wrapper reads it: START, END and each ingroup's INDELT, in the columns HSPF reads them from, with
HSPF's defaults for fields left blank. Needs no HSPF build."""

from __future__ import annotations

from datetime import datetime

import pytest

from hspf_bmi.bmi import read_uci


def uci(tmp_path, start_line: str, ingrp_line: str = "    INGRP              INDELT 01:00"):
    path = tmp_path / "model.uci"
    path.write_text("RUN\nGLOBAL\n  run information\n" + start_line + "\nEND GLOBAL\n"
                    "OPN SEQUENCE\n" + ingrp_line + "\n      PERLND     101\n    END INGRP\nEND OPN SEQUENCE\nEND RUN\n")
    return path


def test_fields_are_read_by_column_whatever_separates_them(tmp_path):
    """HSPF reads the dates with FORMAT (10X,I8,4(1X,I2),5X,I8,4(1X,I2)) and INDELT with (30X,I2,1X,I2), so the usual
    form and the one USGS's Cameron County models use (doi:10.5066/P1XDLQUJ) are the same run."""
    usual = read_uci(uci(tmp_path, "  START       2022/01/01 01:00  END    2023/12/31 24:00"))
    spaced = read_uci(uci(tmp_path, "  START       2022 01  1  1  0  END    2023 12 31 24  0",
                          "    INGRP              INDELT  1: 0"))
    assert usual == spaced == {"start": datetime(2022, 1, 1, 1), "end": datetime(2024, 1, 1), "ingroups": 1,
                               "outside": 0, "indelt": [60]}


def test_blank_fields_take_hspfs_defaults(tmp_path):
    """STDATE takes a blank month and day as 1; ENDATE takes a blank month as 12, a blank day as the month's last,
    and 00:00 as 24:00, the end of the day (HDATUT.FOR)."""
    assert read_uci(uci(tmp_path, "  START       1976              END    1976"))["start"] == datetime(1976, 1, 1)
    assert read_uci(uci(tmp_path, "  START       1976              END    1976"))["end"] == datetime(1977, 1, 1)
    assert read_uci(uci(tmp_path, "  START       1976              END    1976/02"))["end"] == datetime(1976, 3, 1)
    assert read_uci(uci(tmp_path, "  START       1976              END    1976/06/30 00:00"))["end"] == \
        datetime(1976, 7, 1)
    assert read_uci(uci(tmp_path, "  START       1976/03/05 06:30  END    1976/06/30 12:15"))["end"] == \
        datetime(1976, 6, 30, 12, 15)


def test_a_line_hspf_cannot_read_is_refused(tmp_path):
    """Any character may separate the fields (1976-01-01 reads as 1976/01/01), but a field must hold a number."""
    assert read_uci(uci(tmp_path, "  START       1976-01-01        END    1976"))["start"] == datetime(1976, 1, 1)
    with pytest.raises(ValueError, match="INDELT"):
        read_uci(uci(tmp_path, "  START       1976              END    1976", "    INGRP"))
    with pytest.raises(ValueError, match="START"):
        read_uci(uci(tmp_path, "  START       Jan 1976          END    1976"))
    with pytest.raises(ValueError, match="not a date"):
        read_uci(uci(tmp_path, "  START       1976/02/30        END    1976"))
