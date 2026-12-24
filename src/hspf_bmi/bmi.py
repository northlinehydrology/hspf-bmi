"""HSPF as a BMI 2.0 model, in SI units: one unbroken HSPF run, paused at the end of each update.

HSPF runs as it always does, start to end, in one process (engine.py). The wrapper caps HSPF's inspan at the
update's length through HSPF's own external-coupling hooks, so HSPF stops at each window's end; there the wrapper
reads and writes HSPF's operation state (the OSV, the arrays HSPF itself keeps each operation's state in between
inspans) and lets HSPF go on. Nothing in HSPF is changed and nothing is restarted, so a run paused every day gives
HSPF's unbroken results (docs/feasibility.md says where HSPF's own output depends on its inspan layout).

The wrapper exposes the model as built. Its variables are the PERLND, IMPLND and RCHRES water states and fluxes the
UCI's operations already compute, and the reach inflows the UCI already reads from a WDM file; it adds no operations,
connections or time series, and changes no tables.
"""

from __future__ import annotations

import os
import re
import shutil
import tomllib
import warnings
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from bmipy import Bmi

from .build import find_executable
from .engine import Engine, HspfError, Operation

MARKER = ".hspf-bmi"
# run folders of live HspfBmi instances in this process: a second instance on the same folder gets a sibling
# (run-2, run-3, ...) rather than deleting files the first one's HSPF has open
_IN_USE: set[Path] = set()
IN = 0.0254  # m per inch
FT = 0.3048
CFS = FT**3  # m3 per ft3


@dataclass(frozen=True)
class Spec:
    """One BMI variable: which OSV word, and how HSPF's value becomes SI."""

    name: str
    optype: str
    word: str  # the variable's name in HSPF's include file (tools/osvmap.py)
    kind: str  # states: "depth", "volume", "length"; fluxes: "depth_rate", "volume_rate", "flow"
    settable: bool = False
    layers: int = 1  # words summed (PERLND's canopy has five layers)


# Section flags: a variable is NaN, and cannot be set, where its section is off in the ACTIVITY table
FLAGS = {"PERLND": "PWATFG", "IMPLND": "IWATFG", "RCHRES": "HYDRFG"}

SPECS = [
    # PERLND, section PWATER
    Spec("land_vegetation_canopy_water__depth", "PERLND", "CEPS", "depth", layers=5),
    Spec("land~pervious_surface_water__depth", "PERLND", "SURS", "depth", True),
    Spec("soil_layer~upper_water__depth", "PERLND", "UZS", "depth", True),
    Spec("soil_interflow_water__depth", "PERLND", "IFWS", "depth", True),
    Spec("soil_layer~lower_water__depth", "PERLND", "LZS", "depth", True),
    Spec("groundwater_layer~active_water__depth", "PERLND", "AGWS", "depth", True),
    Spec("land~pervious_surface_water__rain-and-snowmelt_volume_flux", "PERLND", "SUPY", "depth_rate"),
    Spec("land~pervious_surface_water__runoff_volume_flux", "PERLND", "SURO", "depth_rate"),
    Spec("soil_interflow_water~outgoing__volume_flux", "PERLND", "IFWO", "depth_rate"),
    Spec("groundwater_layer~active_water~outgoing__volume_flux", "PERLND", "AGWO", "depth_rate"),
    Spec("land~pervious_water~outgoing__volume_flux", "PERLND", "PERO", "depth_rate"),
    Spec("groundwater_layer~inactive_water~incoming__volume_flux", "PERLND", "IGWI", "depth_rate"),
    Spec("land~pervious_water__potential_evapotranspiration_volume_flux", "PERLND", "PET", "depth_rate"),
    Spec("land~pervious_water__evapotranspiration_volume_flux", "PERLND", "TAET", "depth_rate"),
    # IMPLND, section IWATER
    Spec("land~impervious_surface_retention_water__depth", "IMPLND", "RETS", "depth", True),
    Spec("land~impervious_surface_water__depth", "IMPLND", "SURS", "depth", True),
    Spec("land~impervious_surface_water__rain-and-snowmelt_volume_flux", "IMPLND", "SUPY", "depth_rate"),
    Spec("land~impervious_surface_water__runoff_volume_flux", "IMPLND", "SURO", "depth_rate"),
    Spec("land~impervious_surface_water__potential_evapotranspiration_volume_flux", "IMPLND", "PET", "depth_rate"),
    Spec("land~impervious_surface_water__evaporation_volume_flux", "IMPLND", "IMPEV", "depth_rate"),
    # RCHRES, section HYDR
    Spec("channel_water__volume", "RCHRES", "VOL", "volume", True),
    Spec("channel_water__depth", "RCHRES", "DEP", "length"),
    Spec("channel_exit_water_x-section__volume_flow_rate", "RCHRES", "ROVOL", "volume_rate"),
    Spec("channel_exit_water_x-section__step-end_volume_flow_rate", "RCHRES", "RO", "flow"),
    Spec("channel_entrance_water_x-section__volume_flow_rate", "RCHRES", "IVOL", "volume_rate"),
    Spec("channel_water__precipitation_volume_flow_rate", "RCHRES", "PRSUPY", "volume_rate"),
    Spec("channel_water__evaporation_volume_flow_rate", "RCHRES", "VOLEV", "volume_rate"),
]
# A reach inflow the UCI reads from a WDM file (EXT SOURCES ... RCHRES n INFLOW IVOL) can be set: HSPF builds one time
# series instruction for each such entry and applies its linear transform A*x + B to every value it reads; setting
# A to 0 and B to the inflow makes the entry give that inflow, whatever its dataset holds
BOUNDARY = Spec("boundary_water__volume_flow_rate", "RCHRES", "IVOL", "volume_rate", True)
# words of a time series instruction (COMMON /SCRTCH/ in HSPF's ctsin.inc), 1-based
TS_VOLCOD, TS_FILE, TS_DELTAT, TS_LTRNFG, TS_A, TS_B = 3, 4, 5, 16, 135, 155
TS_INPDAT = 195
TS_SVOL, TS_SNUM, TS_SMEMN, TS_TVOL, TS_TNUM, TS_TGRPN, TS_TMEMN = 201, 203, 206, 211, 213, 214, 216
UNITS = {"depth": "m", "depth_rate": "m s-1", "volume": "m3", "volume_rate": "m3 s-1", "length": "m",
         "flow": "m3 s-1"}
GRIDS = ["PERLND", "IMPLND", "RCHRES"]  # and grid 3, the reach inflows that can be set, if the UCI has any
FLUXES = {"depth_rate", "volume_rate", "flow"}  # NaN at time 0, before HSPF has computed a step


def _factor(kind: str, uunits: int, delt_minutes: int) -> float:
    """SI per HSPF internal unit. HSPF converts a UCI's values to its internal units as it reads them: PERLND and
    IMPLND water is in inches in both unit systems (HPERWAT, HIMPWAT); RCHRES volumes are in ft3, depths in ft and
    flows in ft3/s when UUNITS is 1 (English), m3, m and m3/s when it is 2 (HRCHHYD). Fluxes in the OSV are totals
    over HSPF's last interval, so a rate divides by the interval."""
    english = uunits == 1
    per_s = 1.0 / (delt_minutes * 60.0)
    return {
        "depth": IN,
        "depth_rate": IN * per_s,
        "length": FT if english else 1.0,
        "volume": CFS if english else 1.0,
        "volume_rate": (CFS if english else 1.0) * per_s,
        "flow": CFS if english else 1.0,
    }[kind]


def _osvmap(hspf: Path) -> dict:
    import json

    path = hspf.parent.parent / "osvmap.json"
    if not path.exists():
        raise FileNotFoundError(f"no {path}: `hspf-bmi build` writes it beside the build")
    return json.loads(path.read_text())


# ---- the UCI: only what the wrapper must check; HSPF reads the file itself

def _uci_lines(path: Path) -> list[str]:
    return [ln.rstrip("\r\n") for ln in path.read_text(errors="replace").splitlines()]


def _block(lines: list[str], name: str) -> list[str]:
    """Lines inside a top-level UCI block (``NAME`` ... ``END NAME``), without comments (*** lines)."""
    out, inside = [], False
    for ln in lines:
        s = ln.strip()
        if not inside and s == name:
            inside = True
        elif inside and s.startswith("END " + name):
            return out
        elif inside and "***" not in ln:
            out.append(ln)
    raise ValueError(f"the UCI has no {name} block")


def _uci_date(text: str, end: bool) -> datetime:
    m = re.fullmatch(r"(\d{4})(?:/(\d{1,2})(?:/(\d{1,2})(?:\s+(\d{1,2})(?::(\d{1,2}))?)?)?)?", text.strip())
    if not m:
        raise ValueError(f"can't read the UCI date {text!r}")
    yr = int(m[1])
    if end:
        mo = int(m[2] or 12)
        last = (datetime(yr + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)).day
        dy = int(m[3] or last)
        hr, mi = int(m[4] or 24), int(m[5] or 0)
    else:
        mo, dy, hr, mi = int(m[2] or 1), int(m[3] or 1), int(m[4] or 0), int(m[5] or 0)
    return datetime(yr, mo, dy) + timedelta(hours=hr, minutes=mi)


def read_uci(path: Path) -> dict:
    """START, END and the ingroups of a UCI file."""
    lines = _uci_lines(path)
    glob = " ".join(_block(lines, "GLOBAL"))
    m = re.search(r"START\s+(.+?)\s+END\s+(\S+(?:\s+\d{1,2}:\d{2})?)", glob)
    if not m:
        raise ValueError(f"{path.name}: no START ... END line in GLOBAL")
    seq = _block(lines, "OPN SEQUENCE")
    ingrps = [ln for ln in seq if ln.split()[:1] == ["INGRP"]]
    indelt = [re.search(r"INDELT\s+(\d{1,2}):(\d{2})", ln) for ln in ingrps]
    # an operation listed outside INGRP ... END INGRP runs in an ingroup HSPF makes for it (HRINGEN)
    inside, outside = False, 0
    for ln in seq:
        w = ln.split()[:2]
        if w[:1] == ["INGRP"]:
            inside = True
        elif w == ["END", "INGRP"]:
            inside = False
        elif w and not inside and w[0] != "INDELT":
            outside += 1
    return {"start": _uci_date(m[1], False), "end": _uci_date(m[2], True), "ingroups": len(ingrps),
            "outside": outside, "indelt": [int(x[1]) * 60 + int(x[2]) for x in indelt if x]}


@dataclass(frozen=True)
class Boundary:
    """A reach inflow the UCI reads from a WDM file: one EXT SOURCES entry into ``RCHRES n INFLOW IVOL``, one point
    of the inflow grid."""

    reach: Operation
    key: int  # HSPF's time series instruction for the entry
    volume: str  # WDM1 to WDM4
    dataset: int
    member: str
    original: tuple[int, int, int]  # the instruction's LTRNFG, A and B words as HSPF built them


def _text(words: np.ndarray, first: int, n: int = 2) -> str:
    """Characters HSPF keeps in instruction words first, first + 1, ... (A4 and A2, as in UPDMFT)."""
    return words[first - 1 : first - 1 + n].astype("<i4").tobytes().decode("latin-1")[: 4 * n - 2].strip()


def find_boundaries(engine: Engine) -> list[Boundary]:
    """Every EXT SOURCES entry from a WDM file into a reach's INFLOW IVOL, in HSPF's order. HSPF's own special
    actions find an entry's instruction the same way (UPDMFT): by its source and target names."""
    found = []
    for index, op in enumerate(engine.operations, start=1):  # an instruction names its target by this index
        if op.optype != "RCHRES" or op.tsgkst <= 0:
            continue
        for key in range(op.tsgkst, op.tsgknd + 1):
            w = engine.instruction(key)
            volcod = int(w[TS_VOLCOD - 1])
            if (_text(w, TS_SVOL) in ("WDM1", "WDM2", "WDM3", "WDM4") and _text(w, TS_TVOL) == "RCHRES"
                    and int(w[TS_TNUM - 1]) == index and _text(w, TS_TGRPN) == "INFLOW"
                    and _text(w, TS_TMEMN) == "IVOL" and (volcod == 3 or volcod < 0)):
                found.append(Boundary(op, key, _text(w, TS_SVOL), int(w[TS_SNUM - 1]), _text(w, TS_SMEMN),
                                      (int(w[TS_LTRNFG - 1]), int(w[TS_A - 1]), int(w[TS_B - 1]))))
    return found


def ihm_split_by_windows(engine: Engine, osv: dict, state: dict, step_s: float, start: datetime) -> list[int]:
    """PERLNDs whose IHM lower-zone ET (PWAT-PARM1 VLE 2 or 3) these windows would change: [] if none.

    ETLZON keeps the day's lower-zone ratio (LZRAT) in a saved local, outside the OSV; every PERLND sets it at its
    first interval of the day and those with VLE 2 or 3 use it in the day's later intervals. In an inspan that holds
    the whole day each PERLND runs the day in turn and sees its own; a window that ends inside a day lets a later
    PERLND's ratio through to an earlier one's later intervals (docs/upstream-issue-etlzon-lzrat.md). The last
    PERLND to run is never affected."""
    if step_s % 86400 == 0 and start.hour == 0 and start.minute == 0:
        return []  # every window ends at midnight
    words = osv["PERLND"]
    pwat, vle = words["PWATFG"]["word"], words["VLEFG"]["word"]
    perlnds = [op for op in engine.operations if op.optype == "PERLND" and state[op][pwat - 1] == 1]
    return [op.optno for op in perlnds[:-1] if state[op][vle - 1] >= 2]


class HspfWarning(UserWarning):
    """A run HSPF itself treats differently when it is stepped."""


def _when(d) -> datetime:
    y, mo, day, h, mi, s = (int(x) for x in d)
    return datetime(y, mo, day) + timedelta(hours=h, minutes=mi, seconds=s)


def first_wdm_read_misplaced(engine: Engine) -> tuple[str, int] | None:
    """The WDM file and dataset of the run's first WDM read, if HSPF's WDM library places that read's values early.

    HSPF reads each input from one step before START. When a read starts before its dataset's data and the dataset's
    step is longer than the run's, the WDM library's WTGTVL spreads the dataset's first value over the run's steps
    from a position it takes from a date it keeps between reads. The run's first read has no earlier read to keep it
    from, so the first value fills one step, not all of its own, and every later value of that read comes back early
    (docs/upstream-issue-wtgtvl-first-read.md). HSPF reads in calls of up to 500 values: unbroken, the first 500 are
    early; stepped, the first window's, so the two runs differ. The first read is the first instruction, in run
    order, that reads a WDM file; its dataset's start is asked of the WDM library at the first pause without reading
    any values (reading them would change what HSPF's own first read gets)."""
    for op in engine.operations:
        for key in range(op.tsgkst, op.tsgknd + 1) if op.tsgkst > 0 else ():
            w = engine.instruction(key)
            volcod = int(w[TS_VOLCOD - 1])
            if -4 <= volcod < 0:
                if int(w[TS_DELTAT - 1]) <= engine.delt:
                    return None
                ret, start = engine.wdm_start(key)
                if ret == 0 and _when(start) > _when(w[TS_INPDAT - 1:TS_INPDAT + 5]):
                    return f"WDM{-volcod}", int(w[TS_FILE - 1])
                return None
    return None


def _f4_bits(x: float) -> int:
    return int(np.array([x], "<f4").view("<i4")[0])


def _abandon(engine: Engine, run_dir: Path) -> None:
    """For an HspfBmi garbage-collected without finalize(): stop its HSPF and free its run folder."""
    engine.kill()
    _IN_USE.discard(run_dir)


@dataclass
class _Var:
    spec: Spec
    grid: int
    value: np.ndarray
    ops: list[Operation] = field(default_factory=list)
    factor: np.ndarray | None = None
    active: np.ndarray | None = None


class HspfBmi(Bmi):
    """HSPF 12.5 under BMI 2.0.

    Time is seconds since the UCI's START. Each ``update()`` lets HSPF run ``time_step`` seconds (HSPF's inspan is
    capped there) and stops it at the window's end. Grid 0 is the ingroup's PERLND segments, grid 1 its IMPLND
    segments, grid 2 its RCHRES reaches, each in the order HSPF runs them; ``object_ids(grid)`` gives their numbers.
    Grid 3, if the UCI has any, is the reach inflows it reads from a WDM file, one point per EXT SOURCES entry
    (``object_ids`` gives each one's reach, ``boundaries()`` its dataset): ``boundary_water__volume_flow_rate`` is
    NaN while an entry gives its dataset's values, and a value set holds from the next update until set again (NaN
    gives the dataset back).
    States are values at the pause; fluxes are means over HSPF's last time step before it (a reach's outflow rate at
    that step's end, HSPF's RO, has a name of its own). Fluxes are NaN at time 0. HSPF's internal units become SI (RCHRES by its
    UUNITS).
    """

    def __init__(self):
        self._engine: Engine | None = None
        self._vars: dict[str, _Var] = {}
        self._grids: list[list[Operation]] = []
        self._pending: dict[str, np.ndarray] = {}
        self._boundaries: list[Boundary] = []
        self._stale, self._eager = False, False

    # ---- setup

    def initialize(self, config_file: str | None = None) -> None:
        if config_file is None:
            raise ValueError("HspfBmi needs a configuration file (docs/bmi.md)")
        cfg_path = Path(config_file).resolve()
        cfg = tomllib.loads(cfg_path.read_text())
        here = cfg_path.parent
        uci = (here / cfg["uci"]).resolve()
        if not uci.is_file():
            raise FileNotFoundError(uci)
        hspf = (here / (cfg.get("hspf") or find_executable())).resolve()
        if not hspf.is_file():
            raise FileNotFoundError(f"no HSPF stepping build at {hspf} (`hspf-bmi build`; or set hspf or "
                                    "$HSPFBMI_HSPF)")
        msg = (here / cfg.get("message_file", hspf.parent.parent / "hspfmsg.wdm")).resolve()
        self._step = float(cfg.get("time_step", 86400))

        info = read_uci(uci)
        if info["outside"]:
            raise ValueError(f"{uci.name} lists operations outside INGRP ... END INGRP; HSPF runs each in an ingroup "
                             "of its own, so they cannot be paused together. Put the operations in one INGRP block")
        if info["ingroups"] != 1:
            raise ValueError(f"{uci.name} has {info['ingroups']} ingroups; hspf-bmi runs a UCI with exactly one "
                             "(HSPF runs ingroups one after another over the whole run, so they cannot be paused "
                             "together)")
        indelt = info["indelt"][0]
        if self._step <= 0 or (self._step / 60) % indelt:
            raise ValueError(f"time_step {self._step:g} s is not a whole number of the ingroup's INDELT "
                             f"({indelt} min)")
        self._start, self._end = info["start"], info["end"]

        run_dir = self._make_run_dir((here / cfg.get("run_dir", f"runs/{uci.stem.lower()}")).resolve(), uci.parent)
        if not (run_dir / "hspfmsg.wdm").exists():
            shutil.copy2(msg, run_dir / "hspfmsg.wdm")
        self._run_dir = run_dir

        self._osv = _osvmap(hspf)
        engine = Engine(hspf, run_dir, uci.name, int(self._step // 60))
        try:
            if engine.delt != indelt:
                raise HspfError(f"HSPF reports a {engine.delt}-minute step; the UCI says {indelt}")
            if engine.pause.time != self._start:
                raise HspfError(f"HSPF's first pause is at {engine.pause.time}, not START {self._start}")
            split = ihm_split_by_windows(engine, self._osv, engine.dump(), self._step, self._start)
            if split:
                raise ValueError(f"PERLND {', '.join(map(str, split))} use HSPF's IHM lower-zone ET (VLE 2 or 3), "
                                 "whose daily ratio HSPF keeps outside each segment's state: windows that end inside "
                                 "a day would let another PERLND's ratio reach them "
                                 "(docs/upstream-issue-etlzon-lzrat.md). Use a time_step of whole days, with START "
                                 "at midnight")
            first = first_wdm_read_misplaced(engine)
        except BaseException:
            engine.kill()
            raise
        if first:
            warnings.warn(f"{uci.name}: the run's first WDM read, {first[0]} dataset {first[1]}, starts before the "
                          "dataset's data and has a longer step than the run's. HSPF's WDM library places that "
                          "read's values early (docs/upstream-issue-wtgtvl-first-read.md): unbroken, its first 500; "
                          "stepped, the first window's, so this run differs from HSPF's unbroken run. Start the run "
                          "a step later, or extend the dataset back a step", HspfWarning, stacklevel=2)
        self._engine = engine
        _IN_USE.add(run_dir)
        # an instance dropped without finalize() stops its HSPF and frees its folder
        self._closer = weakref.finalize(self, _abandon, engine, run_dir)
        self._define()
        self._stale, self._eager = True, False

    @staticmethod
    def _make_run_dir(run_dir: Path, model: Path) -> Path:
        """A fresh copy of the model's folder for HSPF to run in. A folder hspf-bmi made before is emptied and used
        again unless a live instance in this process runs there, when a sibling (run-2, run-3, ...) is used instead;
        any other existing folder is refused. The copy leaves out the run folder itself and any other folder
        hspf-bmi made, so a run folder inside the model's folder is not copied into itself."""
        base, n = run_dir, 1
        while run_dir in _IN_USE:
            n += 1
            run_dir = base.with_name(f"{base.name}-{n}")
        if run_dir.exists():
            if not (run_dir / MARKER).exists():
                raise FileExistsError(f"{run_dir} exists and hspf-bmi did not make it")
            for p in run_dir.iterdir():  # the marker goes last, so a failure leaves the folder still marked
                if p.name != MARKER:
                    shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
        else:
            run_dir.mkdir(parents=True)
        (run_dir / MARKER).write_text(f"copied from {model}\n")

        def leave_out(folder: str, names: list[str]) -> list[str]:
            return [n for n in names if (Path(folder) / n).resolve() == run_dir or (Path(folder) / n / MARKER).exists()]

        shutil.copytree(model, run_dir, ignore=leave_out, dirs_exist_ok=True)
        return run_dir

    def _define(self) -> None:
        ops = self._engine.operations
        self._grids = [[op for op in ops if op.optype == t] for t in GRIDS]
        state = self._engine.dump()
        for spec in SPECS:
            g = GRIDS.index(spec.optype)
            members = self._grids[g]
            if not members:
                continue
            words = self._osv[spec.optype]
            uu = words["UUNITS"]["word"]
            flag = words[FLAGS[spec.optype]]["word"]
            factor = np.array([_factor(spec.kind, int(state[op][uu - 1]), self._engine.delt) for op in members])
            active = np.array([state[op][flag - 1] == 1 for op in members])
            self._vars[spec.name] = _Var(spec, g, np.full(len(members), np.nan), members, factor, active)
        self._boundaries = find_boundaries(self._engine)
        if self._boundaries:
            reaches = [b.reach for b in self._boundaries]
            uu = self._osv["RCHRES"]["UUNITS"]["word"]
            factor = np.array([_factor("volume_rate", int(state[op][uu - 1]), self._engine.delt) for op in reaches])
            self._grids.append(reaches)
            self._vars[BOUNDARY.name] = _Var(BOUNDARY, len(self._grids) - 1, np.full(len(reaches), np.nan), reaches,
                                             factor, np.ones(len(reaches), bool))

    def boundaries(self) -> list[dict]:
        """The reach inflows that can be set (grid 3), in the order of their values: each one's reach and the WDM
        dataset its EXT SOURCES entry reads."""
        return [{"reach": b.reach.optno, "volume": b.volume, "dataset": b.dataset, "member": b.member}
                for b in self._boundaries]

    def _fresh(self) -> None:
        """Read HSPF's state if it has run since the last read. Reading is put off until a value is asked for, so
        a run nobody reads between pauses writes no state dumps."""
        if self._stale:
            self._read()
            self._stale = False

    def _read(self) -> None:
        """Every variable's value from HSPF's OSV at this pause. Fluxes are NaN at time 0, before HSPF has computed
        a step."""
        state = self._engine.dump()
        at_start = self._engine.pause.time == self._start
        for var in self._vars.values():
            if var.spec is BOUNDARY:  # set by the caller; not in the OSV
                continue
            info = self._osv[var.spec.optype][var.spec.word]
            w = info["word"] - 1
            for i, op in enumerate(var.ops):
                words = state[op]
                if not var.active[i] or (at_start and var.spec.kind in FLUXES):
                    var.value[i] = np.nan
                elif info["type"] == "DOUBLE PRECISION":
                    var.value[i] = words[w : w + 2].view("<f8")[0] * var.factor[i]
                else:
                    raw = words[w : w + var.spec.layers].view("<f4").astype(np.float64)
                    var.value[i] = raw.sum() * var.factor[i]

    def _write(self) -> None:
        """Set values into HSPF's OSV before it goes on. Only values that changed since the pause are written, so
        setting a value back to what get_value gave leaves HSPF's state bit for bit as it was."""
        if self._pending:
            self._fresh()
        for name, new in self._pending.items():
            var = self._vars[name]
            if var.spec is BOUNDARY:
                self._write_boundaries(var, new)
                continue
            info = self._osv[var.spec.optype][var.spec.word]
            for i, op in enumerate(var.ops):
                if not np.isfinite(new[i]) or new[i] == var.value[i]:
                    continue
                native = new[i] / var.factor[i]
                if info["type"] == "DOUBLE PRECISION":
                    lo, hi = np.array([native], "<f8").view("<i4")
                    words = [(info["word"], int(lo)), (info["word"] + 1, int(hi))]
                else:
                    words = [(info["word"], int(np.array([native], "<f4").view("<i4")[0]))]
                for word, bits in words:
                    self._engine.set_word(*op.address(word), bits)
        self._pending.clear()

    def _write_boundaries(self, var: _Var, new: np.ndarray) -> None:
        """Set reach inflows into their time series instructions, which HSPF reads again at the next inspan: A = 0
        and B = the inflow in HSPF's units per interval, with the transform switched on (LTRNFG), or the words HSPF
        built, for NaN."""
        for i, b in enumerate(self._boundaries):
            old, v = var.value[i], new[i]
            if old == v or (np.isnan(old) and np.isnan(v)):
                continue
            words = b.original if np.isnan(v) else (1, _f4_bits(0.0), _f4_bits(v / var.factor[i]))
            for word, bits in zip((TS_LTRNFG, TS_A, TS_B), words):
                self._engine.set_instruction_word(b.key, word, bits)
            var.value[i] = v

    # ---- running

    def update(self) -> None:
        self._check_open()
        if self._engine.done:
            raise RuntimeError("the run is at its end")
        self._write()
        self._engine.go()
        self._stale = True
        if self._eager:  # someone holds a get_value_ptr array: keep it current
            self._fresh()

    def update_until(self, time: float) -> None:
        self._check_open()
        if time < self.get_current_time() - 1e-6 or time > self.get_end_time() + 1e-6:
            raise ValueError(f"time {time} is outside [{self.get_current_time()}, {self.get_end_time()}]")
        # updates end at whole time steps from the start, and at the run's end; checked before running, since a
        # run can't go back
        if abs(time - self.get_end_time()) > 1e-6 and abs(time / self._step - round(time / self._step)) > 1e-9:
            raise ValueError(f"time {time} is not at the end of an update (time_step {self._step:g} s)")
        while self.get_current_time() < time - 1e-6:
            self.update()

    def finalize(self) -> None:
        if self._engine is not None:
            self._write()
            self._closer.detach()
            code = self._engine.close()
            self._engine = None
            _IN_USE.discard(self._run_dir)
            if code != 0:
                raise HspfError(f"HSPF exited with code {code}; see {self._run_dir / 'hspf-bmi.log'}")

    def _check_open(self) -> None:
        if self._engine is None:
            raise RuntimeError("the model is not initialized, or has been finalized")

    # ---- time

    def get_start_time(self) -> float:
        return 0.0

    def get_end_time(self) -> float:
        return (self._end - self._start).total_seconds()

    def get_current_time(self) -> float:
        self._check_open()
        return (self._engine.pause.time - self._start).total_seconds()

    def get_time_step(self) -> float:
        return self._step

    def get_time_units(self) -> str:
        return "s"

    # ---- variables

    def get_component_name(self) -> str:
        return "HSPF"

    def get_input_var_names(self) -> tuple[str, ...]:
        return tuple(n for n, v in self._vars.items() if v.spec.settable)

    def get_output_var_names(self) -> tuple[str, ...]:
        return tuple(self._vars)

    def get_input_item_count(self) -> int:
        return len(self.get_input_var_names())

    def get_output_item_count(self) -> int:
        return len(self._vars)

    def _var(self, name: str) -> _Var:
        try:
            return self._vars[name]
        except KeyError:
            raise KeyError(f"no variable {name!r}") from None

    def get_var_grid(self, name: str) -> int:
        return self._var(name).grid

    def get_var_units(self, name: str) -> str:
        return UNITS[self._var(name).spec.kind]

    def get_var_type(self, name: str) -> str:
        return str(self._var(name).value.dtype)

    def get_var_itemsize(self, name: str) -> int:
        return self._var(name).value.itemsize

    def get_var_nbytes(self, name: str) -> int:
        return self._var(name).value.nbytes

    def get_var_location(self, name: str) -> str:
        self._var(name)
        return "node"

    def object_ids(self, grid: int) -> list[int]:
        """The operation numbers on a grid, in the order of its values."""
        return [op.optno for op in self._grid(grid)]

    def get_value(self, name: str, dest: np.ndarray) -> np.ndarray:
        dest[:] = self._current(name)
        return dest

    def _current(self, name: str) -> np.ndarray:
        var = self._var(name)
        self._fresh()
        return self._pending.get(name, var.value)

    def get_value_ptr(self, name: str) -> np.ndarray:
        """A read-only array that holds the variable's values at each pause. HSPF's state lives in its own process,
        so writing through a pointer could not reach it: set values with set_value."""
        var = self._var(name)
        self._eager = True
        self._fresh()
        view = var.value.view()
        view.flags.writeable = False
        return view

    def get_value_at_indices(self, name: str, dest: np.ndarray, inds: np.ndarray) -> np.ndarray:
        dest[:] = self._current(name)[np.asarray(inds, dtype=int)]
        return dest

    def set_value(self, name: str, src: np.ndarray) -> None:
        self.set_value_at_indices(name, np.arange(self._var(name).value.size), src)

    def set_value_at_indices(self, name: str, inds: np.ndarray, src: np.ndarray) -> None:
        var = self._var(name)
        if not var.spec.settable:
            raise ValueError(f"{name} is an output only")
        inds = np.asarray(inds, dtype=int)
        src = np.broadcast_to(np.asarray(src, dtype=float), inds.shape)
        if var.spec is BOUNDARY and np.any(src < 0):
            raise ValueError(f"{name} cannot be negative: HSPF does not limit what an inflow takes out of a reach")
        off = [var.ops[i].optno for i, a in zip(inds, var.active[inds]) if not a]
        if off:
            raise ValueError(f"{name}: its section is off for {var.spec.optype} {off}")
        self._fresh()
        new = self._pending.get(name, var.value).copy()
        new[inds] = src
        self._pending[name] = new

    # ---- grids: HSPF's segments and reaches have no coordinates; x is each one's operation number, y is 0

    def _grid(self, grid: int) -> list[Operation]:
        if not 0 <= grid < len(self._grids):
            raise KeyError(f"no grid {grid}")
        return self._grids[grid]

    def get_grid_type(self, grid: int) -> str:
        self._grid(grid)
        return "points"

    def get_grid_rank(self, grid: int) -> int:
        self._grid(grid)
        return 1

    def get_grid_size(self, grid: int) -> int:
        return len(self._grid(grid))

    def get_grid_node_count(self, grid: int) -> int:
        return self.get_grid_size(grid)

    def get_grid_x(self, grid: int, x: np.ndarray) -> np.ndarray:
        x[:] = self.object_ids(grid)
        return x

    def get_grid_y(self, grid: int, y: np.ndarray) -> np.ndarray:
        y[:] = 0.0
        return y

    def get_grid_z(self, grid: int, z: np.ndarray) -> np.ndarray:
        z[:] = 0.0
        return z

    def get_grid_shape(self, grid: int, shape: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no shape")

    def get_grid_spacing(self, grid: int, spacing: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no spacing")

    def get_grid_origin(self, grid: int, origin: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no origin")

    def get_grid_edge_count(self, grid: int) -> int:
        raise NotImplementedError("points grids have no edges")

    def get_grid_face_count(self, grid: int) -> int:
        raise NotImplementedError("points grids have no faces")

    def get_grid_edge_nodes(self, grid: int, edge_nodes: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no edges")

    def get_grid_face_edges(self, grid: int, face_edges: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no faces")

    def get_grid_face_nodes(self, grid: int, face_nodes: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no faces")

    def get_grid_nodes_per_face(self, grid: int, nodes_per_face: np.ndarray) -> np.ndarray:
        raise NotImplementedError("points grids have no faces")
