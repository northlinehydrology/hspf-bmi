"""Two rules initialize applies to a run before it is stepped, checked on stand-ins for HSPF: which PERLNDs on the IHM
lower-zone ET option make windows that end inside a day refuse, and when HSPF's WDM library places the run's first
WDM read early. Needs no HSPF build; tests/test_standard_models.py checks both on TEST05, TEST11 and TEST15."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import numpy as np

from hspf_bmi.bmi import TS_DELTAT, TS_FILE, TS_INPDAT, TS_VOLCOD, first_wdm_read_misplaced, ihm_split_by_windows
from hspf_bmi.engine import Operation

OSV = {"PERLND": {"PWATFG": {"word": 1}, "VLEFG": {"word": 2}}}  # where the two flags are, in these stand-ins


def perlnds(*flags):
    """An engine whose operations are PERLNDs with (PWATFG, VLEFG) as given, in run order, then an IMPLND; and their
    state."""
    ops = [Operation(1, n + 1, n + 1, n + 1) for n in range(len(flags))]
    engine = SimpleNamespace(operations=ops + [Operation(2, 1, 99, 99)])
    return engine, {op: np.array(f) for op, f in zip(ops, flags)}


def test_ihm_windows_that_end_at_midnight_are_never_refused():
    engine, state = perlnds((1, 2), (1, 3), (1, 1))
    for days in (1, 2, 7):
        assert ihm_split_by_windows(engine, OSV, state, days * 86400, datetime(1976, 1, 1)) == []


def test_ihm_windows_that_end_inside_a_day_refuse_every_perlnd_on_the_option_but_the_last():
    # PERLND 3 has no PWATER; PERLND 5, the last PERLND with PWATER to run, sees its own day's ratio
    engine, state = perlnds((1, 2), (1, 1), (0, 3), (1, 3), (1, 2))
    for step, start in ((3600, datetime(1976, 1, 1)), (86400, datetime(2022, 1, 1, 1)),  # daily from 01:00
                        (2 * 86400, datetime(1976, 1, 1, 0, 30)), (1.5 * 86400, datetime(1976, 1, 1))):
        assert ihm_split_by_windows(engine, OSV, state, step, start) == [1, 4]
    engine, state = perlnds((1, 1), (1, 2))  # only the last one on the option
    assert ihm_split_by_windows(engine, OSV, state, 3600, datetime(1976, 1, 1)) == []


class Engine:
    """An hourly run whose operations read the instructions given, and a WDM library that gives ``found`` for the
    start of any dataset's data."""

    def __init__(self, instructions, found=(0, (1976, 1, 1, 0, 0, 0)), delt=60):
        self.delt = delt
        self.operations = [Operation(1, 1, 1, 1), Operation(3, 1, 2, 2, 1, len(instructions))]  # the first reads none
        self.found, self.asked = found, []
        self._instructions = instructions

    def instruction(self, key):
        return self._instructions[key - 1]

    def wdm_start(self, key):
        self.asked.append(key)
        return self.found


def instruction(volcod, deltat=60, dataset=39, inpdat=(1975, 12, 31, 23, 0, 0)):
    """A time series instruction reading from volume code ``volcod`` (-1 to -4: WDM1 to WDM4; 3: HSPF's own memory)
    at a step of ``deltat`` minutes, from ``inpdat`` (one step before START)."""
    w = np.zeros(220, np.int32)
    w[TS_VOLCOD - 1], w[TS_DELTAT - 1], w[TS_FILE - 1] = volcod, deltat, dataset
    w[TS_INPDAT - 1:TS_INPDAT + 5] = inpdat
    return w


def test_a_first_wdm_read_at_the_runs_step_or_shorter_is_not_asked_about():
    # only the run's first WDM read counts, and the WDM library spreads values over the run's steps only when the
    # dataset's step is longer than the run's
    for first in (60, 15):
        engine = Engine([instruction(3), instruction(-1, deltat=first), instruction(-2, deltat=1440, dataset=140)])
        assert first_wdm_read_misplaced(engine) is None and engine.asked == []


def test_a_first_wdm_read_that_starts_before_its_daily_data_is_placed_early():
    engine = Engine([instruction(3), instruction(-2, deltat=1440, dataset=140), instruction(-1, deltat=1440)])
    assert first_wdm_read_misplaced(engine) == ("WDM2", 140) and engine.asked == [2]


def test_a_first_wdm_read_within_its_data_or_not_found_is_left_alone():
    reads = [instruction(-1, deltat=1440)]
    assert first_wdm_read_misplaced(Engine(reads, found=(0, (1975, 12, 31, 0, 0, 0)))) is None  # data from before
    assert first_wdm_read_misplaced(Engine(reads, found=(0, (1975, 12, 31, 23, 0, 0)))) is None  # from the read
    assert first_wdm_read_misplaced(Engine(reads, found=(-81, (0, 0, 0, 0, 0, 0)))) is None  # the library can't say
    assert first_wdm_read_misplaced(Engine([instruction(3)])) is None  # no WDM read at all
