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
                               "outside": 0, "indelt": [60], "dss": []}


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


def test_the_dates_are_globals_second_line(tmp_path):
    """GLOBLK takes GLOBAL's first line as the run's information and the next as its dates, whatever either says;
    blank and comment lines don't count (GETUCI)."""
    path = tmp_path / "model.uci"
    path.write_text("RUN\nGLOBAL\n\n  START OF A CALIBRATION RUN\n*** the dates\n  START       1990/10/01        END    "
                    "1991/09/30\nEND GLOBAL\nOPN SEQUENCE\n    INGRP              INDELT 01:00\n      PERLND     101\n"
                    "    END INGRP\nEND OPN SEQUENCE\nEND RUN\n")
    info = read_uci(path)
    assert (info["start"], info["end"]) == (datetime(1990, 10, 1), datetime(1991, 10, 1))
    path.write_text("RUN\nGLOBAL\n  only the run information\nEND GLOBAL\nEND RUN\n")
    with pytest.raises(ValueError, match="no line for START and END"):
        read_uci(path)


def test_every_unreadable_date_is_a_value_error(tmp_path):
    with pytest.raises(ValueError, match="END has no year"):  # a START line with no END
        read_uci(uci(tmp_path, "  START       1976/01/01"))
    with pytest.raises(ValueError, match="not a date"):  # past what a datetime holds
        read_uci(uci(tmp_path, "  START       1976              END    9999/12"))
    with pytest.raises(ValueError, match="END 1976/13/0 24:00 is not a date"):
        read_uci(uci(tmp_path, "  START       1976              END    1976/13"))


DATES = "  START       1976/01/01 00:00  END    1976/12/31 24:00"
FILES = ("FILES\n<FILE>  <UN#>***<----FILE NAME------->\nWDM        21   test.wdm\nDSS1       31   test1.dss\n"
         "MESSU      23   test12.ech\nEND FILES\n")


def test_the_hec_dss_files_a_uci_names(tmp_path):
    path = uci(tmp_path, DATES)
    assert read_uci(path)["dss"] == []
    path.write_text(path.read_text().replace("RUN\n", "RUN\n" + FILES, 1))
    assert read_uci(path)["dss"] == ["test1.dss"]


def _build(tmp_path, dss: str | None):
    """A stand-in build folder: step/hspf and, unless dss is None, a BUILD.txt with its hec-dss line."""
    b = tmp_path / "build"
    (b / "step").mkdir(parents=True)
    (b / "step" / "hspf").write_text("")
    if dss is not None:
        (b / "BUILD.txt").write_text(f"compiler: x\nhec-dss: {dss}\nplatform: y\n")
    return b / "step" / "hspf"


@pytest.mark.parametrize("line, has", [("yes (HSPDSS and lib3.0/SRC/hec)", True), ("no (HSPNODSS)", False),
                                       ("no (HSPNODSS) (its library didn't compile)", False), (None, None)])
def test_a_build_says_whether_it_has_hec_dss(tmp_path, line, has):
    from hspf_bmi.bmi import build_has_dss
    assert build_has_dss(_build(tmp_path, line)) is has


def test_a_dss_model_is_refused_on_a_build_without_hec_dss(tmp_path):
    from hspf_bmi import HspfBmi
    from hspf_bmi.engine import HspfError
    path = uci(tmp_path, DATES)
    path.write_text(path.read_text().replace("RUN\n", "RUN\n" + FILES, 1))
    hspf = _build(tmp_path, "no (HSPNODSS)")
    cfg = tmp_path / "hspf.toml"
    cfg.write_text(f'uci = "{path.as_posix()}"\nhspf = "{hspf.as_posix()}"\n')
    with pytest.raises(HspfError, match=r"names HEC-DSS files \(test1.dss\).*no HEC-DSS.*HSPFBMI_DSS=1"):
        HspfBmi().initialize(str(cfg))
