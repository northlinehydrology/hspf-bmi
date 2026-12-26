"""Water quality values through the BMI against what HSPF printed for them.

TEST10 (one PERLND, one IMPLND and five RCHRES, with every RCHRES section on) and TEST07 (three PERLNDs with
sediment, which TEST10 leaves out) are stepped hourly through HspfBmi, every variable read at every pause, and
compared with the report stock HSPF prints for the same run. HSPF prints TEST10's PERLND 1, IMPLND 1 and reach 5
every month and its reaches 1 to 4 once, for the year, and TEST07's PERLNDs every month.

- A state is compared at the end of each month HSPF printed (and of the year).
- A flux, read at every pause and multiplied by the step, is summed over the month (or year) and compared with the
  total HSPF printed for it.
- Each value is turned back into the units HSPF printed it in, by HSPF's own print factors, and must match to within
  half a unit of its last printed digit. A month's total may also differ by the rounding of HSPF's single-precision
  sum (5e-5 of the value). HSPF prints -1.0E30 for an undefined value; the BMI's value is NaN there.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from hspf_bmi import HspfBmi
from hspf_bmi.bmi import CFS, FT, KCAL, RHO_C, TON_AC, read_uci

from conftest import STEP, run_stock

IN = 0.0254
NUM = re.compile(r"(?<![A-Za-z])[-+]?(?:\d+\.\d*|\.\d+)(?:E[-+]?\d+)?")
YEAR = 0  # the period of HSPF's annual report


@dataclass
class Run:
    """Every output at every pause of a run stepped at its INDELT: times[k] ends interval k."""

    times: list[datetime]
    series: dict[str, np.ndarray]  # name -> (pause, operation)
    step: float
    ids: dict[str, list[int]]  # name -> operation numbers

    def _period(self, period: int) -> np.ndarray:
        months = np.array([(t - timedelta(seconds=1)).month for t in self.times])
        return np.ones(len(self.times), bool) if period == YEAR else months == period

    def at_end(self, name: str, period: int, opno: int) -> float:
        """A value at the end of the month (or year)."""
        k = np.flatnonzero(self._period(period))[-1]
        return self.series[name][k, self.ids[name].index(opno)]

    def total(self, name: str, period: int, opno: int) -> float:
        """A flux summed over the month (or year): HSPF's total for it, in SI."""
        return self.total_of(self.series[name][:, self.ids[name].index(opno)], period)

    def total_of(self, rates: np.ndarray, period: int) -> float:
        return float(np.sum(rates[self._period(period)]) * self.step)

    def of(self, name: str, opno: int) -> np.ndarray:
        return self.series[name][:, self.ids[name].index(opno)]


def configure(folder: Path, uci: str, run_dir: Path, step: int) -> Path:
    cfg = folder.parent / f"{run_dir.name}.toml"
    cfg.write_text(f'uci = "{(folder / uci).as_posix()}"\nrun_dir = "{run_dir.as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = {step}\n')
    return cfg


def run_hourly(folder: Path, uci: str, run_dir: Path) -> Run:
    """The model through HspfBmi at its INDELT, every output read at every pause after the first."""
    step = read_uci(folder / uci)["indelt"][0] * 60
    start = read_uci(folder / uci)["start"]
    m = HspfBmi()
    m.initialize(str(configure(folder, uci, run_dir, step)))
    names = m.get_output_var_names()
    rows: dict[str, list[np.ndarray]] = {n: [] for n in names}
    times = []
    try:
        ids = {n: m.object_ids(m.get_var_grid(n)) for n in names}
        while m.get_current_time() < m.get_end_time():
            m.update()
            times.append(start + timedelta(seconds=m.get_current_time()))
            for n in names:
                rows[n].append(m.get_value(n, np.empty(len(ids[n]))))
    finally:
        m.finalize()
    return Run(times, {n: np.array(v) for n, v in rows.items()}, float(step), ids)


@pytest.fixture(scope="module")
def test10(prepared, native10, tmp_path_factory):
    """TEST10 stepped hourly through HspfBmi, and stock HSPF's report for it."""
    root = tmp_path_factory.mktemp("quality10")
    shutil.copytree(prepared, root / "model")
    run = run_hourly(root / "model", "TEST10.UCI", root / "run")
    return run, (native10 / "test10.out").read_text(errors="replace")


@pytest.fixture(scope="module")
def test07(standard_states, tmp_path_factory):
    """TEST07 stepped hourly through HspfBmi, and stock HSPF's report for it."""
    root = tmp_path_factory.mktemp("quality07")
    shutil.copytree(standard_states["07"], root / "model")
    shutil.copytree(standard_states["07"], root / "native")
    run_stock(root / "native", "TEST07.UCI")
    run = run_hourly(root / "model", "TEST07.UCI", root / "run")
    return run, (root / "native" / "test07.out").read_text(errors="replace")


# ---- HSPF's printed report

def pages(out: str, operation: str, number: int) -> dict[int, str]:
    """An operation's report pages: month -> page, and YEAR -> its annual page."""
    found = {}
    for page in re.split(r"\n(?=1\n)", out):
        head = re.search(rf"(?m)^ {operation} NO\.\s+{number}\s.*REPORT FOR (?:MONTH 1976/\s*(\d+)|PRINTOUT YEAR)", page)
        if head:
            found[int(head[1]) if head[1] else YEAR] = page
    return found


def section(page: str, name: str) -> str:
    """One section of a report page, from its *** NAME *** heading to the next."""
    i = page.index(f"*** {name} ***")
    j = page.find(" *** ", i + 5)
    return page[i : j if j > 0 else None]


def printed(block: str, names: list[str]) -> dict[str, str]:
    """Values HSPF printed under a line naming them: the first line after it with at least as many numbers."""
    lines = block.splitlines()
    for k, line in enumerate(lines):
        if all(n in line.split() for n in names):
            for below in lines[k + 1 :]:
                nums = NUM.findall(below)
                if len(nums) >= len(names):
                    return dict(zip(names, nums))
    raise KeyError(f"no line naming {names}")


def row(block: str, label: str) -> list[str]:
    """The numbers HSPF printed on the first line that starts with a label and then a number."""
    for line in block.splitlines():
        rest = line.strip()[len(label) :].lstrip()
        if line.strip().startswith(label) and NUM.match(rest):
            return NUM.findall(rest)
    raise KeyError(f"no line starting {label!r}")


def matches(value: float, text: str, slack: float = 1e-6) -> bool:
    """A value, in HSPF's printed units, is what HSPF printed: within half a unit of the last printed digit (plus a
    relative slack), or NaN where HSPF printed its undefined value."""
    p = float(text)
    if p <= -1e29:
        return bool(np.isnan(value))
    mantissa, _, exp = text.upper().partition("E")
    decimals = len(mantissa.split(".")[1]) if "." in mantissa else 0
    unit = 10.0 ** ((int(exp) if exp else 0) - decimals)
    return abs(value - p) <= 0.5 * unit + slack * abs(p)


TOTAL = 5e-5  # slack for a month's total: HSPF sums each flux in single precision


def degf(celsius: float) -> float:
    return celsius * 1.8 + 32.0


# ---- temperature and heat

def test_temperatures_are_hspfs_own(test10):
    """Soil temperatures (PSTEMP), outflow temperatures (PWTGAS, IWTGAS) and each reach's water temperature
    (HTRCH) at each month's and the year's end are what HSPF printed, in deg F."""
    run, out = test10
    perlnd = {"SLTMP": "soil_layer~surface__temperature", "ULTMP": "soil_layer~upper__temperature",
              "LGTMP": "soil_layer~lower__temperature"}
    outflow = {"SOTMP": "land~pervious_surface_water~outgoing__temperature",
               "IOTMP": "soil_interflow_water~outgoing__temperature",
               "AOTMP": "groundwater_layer~active_water~outgoing__temperature"}
    checked = 0
    for period, page in pages(out, "PERVIOUS LAND SEGMENT", 1).items():
        got = printed(section(page, "PSTEMP"), ["AIRT", *perlnd])
        for word, name in perlnd.items():
            assert matches(degf(run.at_end(name, period, 1)), got[word]), (period, word)
        got = printed(section(page, "PWTGAS"), list(outflow))
        for word, name in outflow.items():
            assert matches(degf(run.at_end(name, period, 1)), got[word]), (period, word)
        checked += 1
    for period, page in pages(out, "IMPERVIOUS LAND SEGMENT", 1).items():
        got = printed(section(page, "IWTGAS"), ["SOTMP", "SODOX", "SOCO2"])
        value = run.at_end("land~impervious_surface_water~outgoing__temperature", period, 1)
        assert matches(degf(value), got["SOTMP"]), period
        checked += 1
    for reach in range(1, 6):
        for period, page in pages(out, "REACH/MIXED-RESERVOIR", reach).items():
            got = printed(section(page, "HTRCH"), ["AIRTMP", "DEWTMP", "TW"])
            assert matches(degf(run.at_end("channel_water__temperature", period, reach)), got["TW"]), (reach, period)
            checked += 1
    assert checked == 13 + 13 + 13 + 4


def test_outflow_temperatures_carry_hspfs_heat(test10):
    """HSPF's monthly heat in land outflows is each interval's outflow temperature times its outflow (HPERGAS.FOR,
    HIMPGAS.FOR: SOHT = SOTMP*SURO), printed in BTU/ac at 407960 per deg C in. Summed from the BMI's temperatures
    and flows, it is what HSPF printed: so each temperature is HSPF's at every interval with outflow, not only at
    month ends, when there is often none (an undefined temperature counts as 0 with no outflow)."""
    run, out = test10
    btu_ac = 407960.0 / IN  # BTU/ac per deg C m of outflow
    pairs = {"SOHT": ("land~pervious_surface_water~outgoing__temperature",
                      "land~pervious_surface_water__runoff_volume_flux"),
             "IOHT": ("soil_interflow_water~outgoing__temperature", "soil_interflow_water~outgoing__volume_flux"),
             "AOHT": ("groundwater_layer~active_water~outgoing__temperature",
                      "groundwater_layer~active_water~outgoing__volume_flux")}
    for period, page in pages(out, "PERVIOUS LAND SEGMENT", 1).items():
        got = printed(section(page, "PWTGAS"), [*pairs, "POHT"])
        for word, (temp, flow) in pairs.items():
            heat = np.nan_to_num(run.of(temp, 1) * run.of(flow, 1))
            assert matches(run.total_of(heat, period) * btu_ac, got[word], TOTAL), (period, word)
    for period, page in pages(out, "IMPERVIOUS LAND SEGMENT", 1).items():
        got = printed(section(page, "IWTGAS"), ["SOHT", "SODOXM", "SOCO2M"])
        heat = np.nan_to_num(run.of("land~impervious_surface_water~outgoing__temperature", 1)
                             * run.of("land~impervious_surface_water__runoff_volume_flux", 1))
        assert matches(run.total_of(heat, period) * btu_ac, got["SOHT"], TOTAL), period


def test_reach_heat_is_hspfs_own(test10):
    """Each reach's heat inflow, exchange and outflow over each month and the year are what HSPF printed in BTU
    (112.37 BTU per deg C ft3, HTPRT), its heat balance components what it printed in BTU/ft2 (0.369 per kcal/m2),
    and its stored heat is its temperature times its volume, as HSPF computes it (HRCHHTR.FOR: RHEAT= TW*VOL)."""
    run, out = test10
    btu = 112.37 / (RHO_C * CFS)  # BTU per J (TEST10 is in English units)
    btu_ft2 = 0.369 / KCAL  # BTU/ft2 per J/m2
    flows = {"IHEAT": "channel_entrance_water_x-section_heat__energy_flow_rate",
             "HTEXCH": "channel_water_heat~net__energy_flow_rate",
             "ROHEAT": "channel_exit_water_x-section_heat__energy_flow_rate"}
    parts = {"QTOTAL": "channel_water_heat~net__energy_flux",
             "QSOLAR": "channel_water_surface_radiation~incoming~shortwave__absorbed_energy_flux",
             "QLONGW": "channel_water_surface_radiation~net~longwave__energy_flux",
             "QEVAP": "channel_water_surface_heat~net~latent__energy_flux",
             "QCON": "channel_water_surface_heat~net~sensible__energy_flux",
             "QPREC": "channel_water_surface_heat~precipitation__energy_flux",
             "QBED": "channel_bottom_water_heat~net~conduction__energy_flux"}
    for reach in range(1, 6):
        for period, page in pages(out, "REACH/MIXED-RESERVOIR", reach).items():
            block = section(page, "HTRCH")
            got = printed(block, list(flows))
            for word, name in flows.items():
                assert matches(run.total(name, period, reach) * btu, got[word], TOTAL), (reach, period, word)
            got = printed(block, list(parts))
            for word, name in parts.items():
                assert matches(run.total(name, period, reach) * btu_ft2, got[word], TOTAL), (reach, period, word)
    tw, vol = run.of("channel_water__temperature", 5), run.of("channel_water__volume", 5)
    assert run.of("channel_water__thermal_energy", 5) == pytest.approx(tw * vol * RHO_C, rel=1e-6)


def test_a_set_water_temperature_reaches_hspf(config, tmp_path):
    """A reach's water temperature set 5 deg C warmer is what HSPF computes from: an hour on, the reach is still
    warmer than the unchanged run's and has carried more heat out."""
    t, heat_out = "channel_water__temperature", "channel_exit_water_x-section_heat__energy_flow_rate"
    runs = {}
    for label, add in (("base", 0.0), ("warm", 5.0)):
        m = HspfBmi()
        m.initialize(str(config(run_dir=(tmp_path / f"run-{label}").as_posix(), time_step=3600)))
        try:
            m.update_until(180 * 86400)
            tw = m.get_value(t, np.empty(5))
            tw[4] += add
            m.set_value(t, tw)
            assert m.get_value(t, np.empty(5))[4] == pytest.approx(tw[4])
            m.update()
            runs[label] = (m.get_value(t, np.empty(5))[4], m.get_value(heat_out, np.empty(5))[4])
        finally:
            m.finalize()
    assert runs["warm"][0] > runs["base"][0] + 1.0
    assert runs["warm"][1] > runs["base"][1]


def test_quality_values_set_are_written_exactly(config):
    """A quality store set reaches HSPF's OSV bit for bit, in HSPF's own type (REAL): a reach's water temperature
    and an IMPLND's solids storage, read back from HSPF before it goes on."""
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        m.update_until(10 * 86400)
        for name, i in (("channel_water__temperature", 4),
                        ("land~impervious_surface_sediment__mass-per-area_density", 0)):
            var = m._vars[name]
            info = m._osv[var.spec.optype][var.spec.word]
            new = m.get_value(name, np.empty(var.value.size))
            new[i] = new[i] * 1.37 + 0.01
            m.set_value(name, new)
            m._write()
            word = m._engine.get_word(*var.ops[i].address(info["word"] + var.spec.index))
            assert np.array([word], "<u4").view("<f4")[0] == np.float32(new[i] / var.factor[i]), name
    finally:
        m.finalize()


# ---- sediment

def test_land_sediment_is_hspfs_own(test07, test10):
    """TEST07's three PERLNDs: detached sediment storage at each month's end and its detachment, washoff and scour
    over each month (SEDMNT), and TEST10's IMPLND: solids storage and washoff (SOLIDS), are what HSPF printed in
    tons/ac (HSPF's internal unit for both)."""
    run, out = test07
    fluxes = {"DET": "land~pervious_surface_soil__detachment_mass_flux",
              "WSSD": "land~pervious_surface_sediment~detached__washoff_mass_flux",
              "SCRSD": "land~pervious_soil~matrix__scour_mass_flux"}
    checked = 0
    for perlnd in (1, 2, 3):
        for period, page in pages(out, "PERVIOUS LAND SEGMENT", perlnd).items():
            block = section(page, "SEDMNT")
            got = printed(block, ["DETS", "COVER"])
            dets = run.at_end("land~pervious_surface_sediment~detached__mass-per-area_density", period, perlnd)
            assert matches(dets / TON_AC, got["DETS"]), (perlnd, period)
            got = printed(block, ["WSSD", "SCRSD", "SOSED", "DET", "NVSI"])
            for word, name in fluxes.items():
                assert matches(run.total(name, period, perlnd) / TON_AC, got[word], TOTAL), (perlnd, period, word)
            checked += 1
    assert checked == 3 * 13
    run, out = test10
    for period, page in pages(out, "IMPERVIOUS LAND SEGMENT", 1).items():
        block = section(page, "SOLIDS")
        slds = run.at_end("land~impervious_surface_sediment__mass-per-area_density", period, 1)
        assert matches(slds / TON_AC, printed(block, ["SLDS"])["SLDS"]), period
        sosld = run.total("land~impervious_sediment~outgoing__mass_flux", period, 1)
        assert matches(sosld / TON_AC, printed(block, ["SOSLD"])["SOSLD"], TOTAL), period


def test_reach_sediment_is_hspfs_own(test10):
    """Each reach's suspended sand, silt, clay and total at each month's and the year's end (mg/l), its bed storage
    (tons) and bed depth (ft), and its inflow, deposition and outflow over each month and the year (tons), are what
    HSPF printed (SEDTRN; masses printed at 3.121E-08 tons per mg/l ft3, HRCHSED.FOR, SEDPRT)."""
    run, out = test10
    tons = 3.121e-8 / (1.0e-3 * CFS)  # tons per kg, as HSPF prints them from mg/l ft3
    parts = ("_sand", "_silt", "_clay", "")
    fluxes = {"TOTAL INFLOWS": "channel_entrance_water_x-section_sediment~suspended{}__mass_flow_rate",
              "DEPOSITION/SCOUR": "channel_water_sediment~suspended{}__bed_deposition_mass_flow_rate",
              "TOTAL OUTFLOWS": "channel_exit_water_x-section_sediment~suspended{}__mass_flow_rate"}
    checked = 0
    for reach in range(1, 6):
        for period, page in pages(out, "REACH/MIXED-RESERVOIR", reach).items():
            block = section(page, "SEDTRN")
            conc, bed = row(block, "CONC. IN SUSPENSION (MG/L)"), row(block, "BED")
            for k, part in enumerate(parts):
                value = run.at_end(f"channel_water_sediment~suspended{part}__mass_concentration", period, reach)
                assert matches(value * 1.0e3, conc[k]), (reach, period, "conc", part)
                value = run.at_end(f"channel_bottom_sediment{part}__mass", period, reach)
                assert matches(value * tons, bed[k]), (reach, period, "bed", part)
            depth = run.at_end("channel_bottom_sediment__thickness", period, reach)
            assert matches(depth / FT, row(block, "BED DEPTH (FT)")[0]), (reach, period)
            for label, name in fluxes.items():
                got = row(block, label)
                for k, part in enumerate(parts):
                    value = run.total(name.format(part), period, reach)
                    assert matches(value * tons, got[k], TOTAL), (reach, period, label, part)
            checked += 1
    assert checked == 13 + 4


def test_a_set_sediment_store_reaches_hspf(standard_states, tmp_path):
    """TEST07: a PERLND's detached sediment storage set twice as large reaches HSPF's OSV bit for bit, and HSPF
    carries it on: an hour later the store is larger than the unchanged run's by what was added, less any extra
    washoff (HPERSED.FOR: DETS gains DET and loses WSSD). HSPF's own special actions change this store for tillage."""
    name, washoff = ("land~pervious_surface_sediment~detached__mass-per-area_density",
                     "land~pervious_surface_sediment~detached__washoff_mass_flux")
    shutil.copytree(standard_states["07"], tmp_path / "model")
    runs = {}
    for label, factor in (("base", 1.0), ("more", 2.0)):
        m = HspfBmi()
        m.initialize(str(configure(tmp_path / "model", "TEST07.UCI", tmp_path / f"run-{label}", 3600)))
        try:
            m.update_until(150 * 86400 + 12 * 3600)  # noon, so not the day's first interval (when ATACH runs)
            dets = m.get_value(name, np.empty(3))
            added = dets[0] * (factor - 1.0)
            dets[0] *= factor
            m.set_value(name, dets)
            m._write()
            var = m._vars[name]
            word = m._engine.get_word(*var.ops[0].address(m._osv["PERLND"]["DETS"]["word"]))
            assert np.array([word], "<u4").view("<f4")[0] == np.float32(dets[0] / var.factor[0])
            m.update()
            runs[label] = (added, m.get_value(name, np.empty(3))[0], m.get_value(washoff, np.empty(3))[0] * 3600)
        finally:
            m.finalize()
    added, more, washed = runs["more"][0], runs["more"][1] - runs["base"][1], runs["more"][2] - runs["base"][2]
    assert added > 0
    assert more == pytest.approx(added - washed, rel=1e-5)


# ---- dissolved oxygen, carbon dioxide and BOD

LB = 6.2428e-5 / (1.0e-3 * CFS)  # lb per kg, as HSPF prints reach masses from mg/l ft3 (HRCH.FOR)


def part(block: str, start: str, end: str | None = None) -> str:
    """The part of a report block from one heading to the next."""
    i = block.index(start)
    j = block.find(end, i) if end else -1
    return block[i : j if j > 0 else None]


def outflow(block: str) -> str:
    """The total outflow HSPF printed: on the OUTFLOW line, or under it where a reach has several exits."""
    lines = block.splitlines()
    k = next(k for k, line in enumerate(lines) if line.strip().startswith("OUTFLOW"))
    return next(NUM.findall(line)[0] for line in lines[k:] if NUM.findall(line))


def test_outflow_gases_are_hspfs_own(test10):
    """The dissolved oxygen and carbon dioxide in each PERLND and IMPLND outflow at each month's and the year's end
    (mg/l; carbon dioxide as mg of C/l) are what HSPF printed, and so is the mass each carries over the month: each
    interval's concentration times its outflow, printed in lb/ac at 0.2266 per mg/l in (HPERGAS.FOR, HIMPGAS.FOR)."""
    run, out = test10
    lb_ac = 1.0e3 / IN * 0.2266  # lb/ac per kg m-3 times m of outflow
    flows = {"SO": ("land~pervious_surface_water~outgoing", "land~pervious_surface_water__runoff_volume_flux"),
             "IO": ("soil_interflow_water~outgoing", "soil_interflow_water~outgoing__volume_flux"),
             "AO": ("groundwater_layer~active_water~outgoing", "groundwater_layer~active_water~outgoing__volume_flux")}
    gases = {"DOX": "oxygen~dissolved", "CO2": "carbon-dioxide-as-carbon"}
    checked = 0
    for period, page in pages(out, "PERVIOUS LAND SEGMENT", 1).items():
        block = section(page, "PWTGAS")
        state = printed(block, [f"{f}{g}" for f in flows for g in gases])
        mass = printed(block, [f"{f}{g}M" for f in flows for g in gases])
        for f, (obj, flow) in flows.items():
            for g, gas in gases.items():
                name = f"{obj}_{gas}__mass_concentration"
                assert matches(run.at_end(name, period, 1) * 1.0e3, state[f"{f}{g}"]), (period, f, g)
                carried = np.nan_to_num(run.of(name, 1) * run.of(flow, 1))
                assert matches(run.total_of(carried, period) * lb_ac, mass[f"{f}{g}M"], TOTAL), (period, f, g)
                checked += 1
    for period, page in pages(out, "IMPERVIOUS LAND SEGMENT", 1).items():
        block = section(page, "IWTGAS")
        state, mass = printed(block, ["SOTMP", "SODOX", "SOCO2"]), printed(block, ["SOHT", "SODOXM", "SOCO2M"])
        for g, gas in gases.items():
            name = f"land~impervious_surface_water~outgoing_{gas}__mass_concentration"
            assert matches(run.at_end(name, period, 1) * 1.0e3, state[f"SO{g}"]), (period, g)
            carried = np.nan_to_num(run.of(name, 1) * run.of("land~impervious_surface_water__runoff_volume_flux", 1))
            assert matches(run.total_of(carried, period) * lb_ac, mass[f"SO{g}M"], TOTAL), (period, g)
            checked += 1
    assert checked == 13 * 6 + 13 * 2


def test_reach_oxygen_and_bod_are_hspfs_own(test10):
    """Each reach's dissolved oxygen and BOD at each month's and the year's end (mg/l), and their inflow and outflow
    over each month and the year (lb, at 6.2428E-05 lb per mg/l ft3), are what HSPF printed (OXRX)."""
    run, out = test10
    checked = 0
    for reach in range(1, 6):
        for period, page in pages(out, "REACH/MIXED-RESERVOIR", reach).items():
            block = section(page, "OXRX")
            for c, sub in (("oxygen~dissolved", part(block, "DISSOLVED OXYGEN", "BIOCHEMICAL OXYGEN DEMAND")),
                           ("biochemical-oxygen-demand", part(block, "BIOCHEMICAL OXYGEN DEMAND"))):
                value = run.at_end(f"channel_water_{c}__mass_concentration", period, reach)
                assert matches(value * 1.0e3, row(sub, "CONCENTRATION  (MG/L)")[0]), (reach, period, c)
                value = run.total(f"channel_entrance_water_x-section_{c}__mass_flow_rate", period, reach)
                assert matches(value * LB, row(sub, "INFLOW")[0], TOTAL), (reach, period, c)
                value = run.total(f"channel_exit_water_x-section_{c}__mass_flow_rate", period, reach)
                assert matches(value * LB, outflow(sub), TOTAL), (reach, period, c)
                checked += 1
    assert checked == 2 * (13 + 4)


def test_a_section_flag_of_2_is_on(prepared, tmp_path):
    """OXFG and NUTFG are 2 for HSPF's low-water option, and the section runs (HRCH.FOR tests OXFG .GT. 0): its
    variables have values, except where HSPF's own is undefined (reach 3 is empty after the first day)."""
    shutil.copytree(prepared, tmp_path / "model")
    uci = tmp_path / "model" / "TEST10.UCI"
    text = uci.read_text()
    old = "    1    5    1    1    1    1    1    1    1    1    1    1"
    assert text.count(old) == 1
    uci.write_text(text.replace(old, "    1    5    1    1    1    1    1    1    2    2    1    1"))
    m = HspfBmi()
    m.initialize(str(configure(tmp_path / "model", "TEST10.UCI", tmp_path / "run", 86400)))
    try:
        m.update()
        volume = m.get_value("channel_water__volume", np.empty(5))
        dox = m.get_value("channel_water_oxygen~dissolved__mass_concentration", np.empty(5))
        assert (np.isfinite(dox) == (volume > 0)).all() and (volume > 0).sum() == 4
    finally:
        m.finalize()


# ---- nutrients

def test_reach_nutrients_are_hspfs_own(test10):
    """Each reach's dissolved nitrate, total ammonia (and its ionized and un-ionized parts), nitrite and
    orthophosphate at each month's and the year's end (mg/l as N or P), and their inflow and outflow over each month
    and the year (lb, at 6.2428E-05 lb per mg/l ft3), are what HSPF printed (NUTRX)."""
    run, out = test10
    heads = ["TOTAL AMMONIA(TAM-N)", "NITRITE(NO2-N)", "NITRATE(NO3-N)", "ORTHO-PHOSPHATE(PO4-P)"]
    # substance: (its heading, concentration label, inflow label, outflow label or None for the OUTFLOW lines)
    labels = {"ammonia-as-nitrogen~total": (heads[0], "DISSOLVED CONCENTRATION  (MG/L)", "INFLOW OF DISSOLVED TAM",
                                            "TOTAL OUTFLOW OF DISSOLVED TAM"),
              "nitrite-as-nitrogen": (heads[1], "CONCENTRATION  (MG/L)", "INFLOW", None),
              "nitrate-as-nitrogen": (heads[2], "CONCENTRATION  (MG/L)", "INFLOW", None),
              "orthophosphate-as-phosphorus": (heads[3], "DISSOLVED CONCENTRATION  (MG/L)", "INFLOW OF DISSOLVED PO4",
                                               "TOTAL OUTFLOW OF DISSOLVED PO4")}
    checked = 0
    for reach in range(1, 6):
        for period, page in pages(out, "REACH/MIXED-RESERVOIR", reach).items():
            block = section(page, "NUTRX")
            for c, (head, conc, inflow, out_label) in labels.items():
                k = heads.index(head)
                sub = part(block, head, heads[k + 1] if k + 1 < len(heads) else None)
                got = row(sub, conc)
                value = run.at_end(f"channel_water_{c}__mass_concentration", period, reach)
                assert matches(value * 1.0e3, got[0]), (reach, period, c)
                if c == "ammonia-as-nitrogen~total":
                    for i, ion in ((1, "ammonium-as-nitrogen"), (2, "ammonia-as-nitrogen~un-ionized")):
                        value = run.at_end(f"channel_water_{ion}__mass_concentration", period, reach)
                        assert matches(value * 1.0e3, got[i]), (reach, period, ion)
                value = run.total(f"channel_entrance_water_x-section_{c}__mass_flow_rate", period, reach)
                assert matches(value * LB, row(sub, inflow)[0], TOTAL), (reach, period, c)
                value = run.total(f"channel_exit_water_x-section_{c}__mass_flow_rate", period, reach)
                assert matches(value * LB, row(sub, out_label)[0] if out_label else outflow(sub), TOTAL), (reach, c)
                checked += 1
    assert checked == 4 * (13 + 4)


def test_a_nutrient_whose_flag_is_off_is_nan(prepared, tmp_path):
    """Nitrite is NaN in reaches 4 and 5 when NO2FG is off there, while nitrate, ammonia and orthophosphate, whose
    flags are on, have values. (HSPF refuses PO4FG off with PLANK on, as TEST10 has it: HRCHPLK.FOR.)"""
    shutil.copytree(prepared, tmp_path / "model")
    uci = tmp_path / "model" / "TEST10.UCI"
    text = uci.read_text()
    old = "    1    5    1    1    1    1    1    0    0\n"
    assert text.count(old) == 1
    uci.write_text(text.replace(old, "    1    3    1    1    1    1    1    0    0\n"
                                     "    4    5    1    0    1    1    1    0    0\n"))
    m = HspfBmi()
    m.initialize(str(configure(tmp_path / "model", "TEST10.UCI", tmp_path / "run", 86400)))
    try:
        m.update()
        value = {c: m.get_value(f"channel_water_{c}__mass_concentration", np.empty(5))
                 for c in ("nitrate-as-nitrogen", "ammonia-as-nitrogen~total", "nitrite-as-nitrogen",
                           "orthophosphate-as-phosphorus")}
        empty = np.array([False, False, True, False, False])  # reach 3 is empty after the first day
        for c in ("nitrate-as-nitrogen", "ammonia-as-nitrogen~total", "orthophosphate-as-phosphorus"):
            assert (np.isnan(value[c]) == empty).all(), c
        assert (np.isnan(value["nitrite-as-nitrogen"]) == (empty | [False, False, False, True, True])).all()
    finally:
        m.finalize()


# ---- meteorological inputs

def test_meteorological_inputs_are_hspfs_own(test10, test07):
    """Each reach's potential evaporation, summed over each month and the year, is the POTEV HSPF printed in HYDR's
    report, in inches; each reach's air temperature and dewpoint at each month's end are HTRCH's AIRTMP and DEWTMP,
    and each TEST07 segment's gage and corrected air temperatures ATEMP's GAGE and SEGMENT, in deg F. (SNOW's
    printed PRECIP counts only intervals with a pack or snowfall, so the precipitation each segment read is checked
    against the reaches reading the same dataset, below.)"""
    checked = 0
    run, out = test07
    for n in (1, 2, 3):
        for period, page in pages(out, "PERVIOUS LAND SEGMENT", n).items():
            gage, segment = NUM.findall(section(page, "ATEMP").split("SEGMENT", 1)[1])[:2]
            assert matches(degf(run.at_end("land~pervious_surface_air~gage__temperature", period, n)), gage)
            assert matches(degf(run.at_end("land~pervious_surface_air__temperature", period, n)), segment)
            checked += 1
    run, out = test10
    for reach in range(1, 6):
        for period, page in pages(out, "REACH/MIXED-RESERVOIR", reach).items():
            got = printed(section(page, "HYDR"), ["POTEV"])
            total = run.total("channel_water_surface_water__potential_evaporation_volume_flux", period, reach) / IN
            assert matches(total, got["POTEV"], TOTAL), (reach, period)
            got = printed(section(page, "HTRCH"), ["AIRTMP", "DEWTMP", "TW"])
            for word, name in (("AIRTMP", "channel_water_surface_air__temperature"),
                               ("DEWTMP", "channel_water_surface_air_water~vapor__dew_point_temperature")):
                assert matches(degf(run.at_end(name, period, reach)), got[word]), (reach, period, word)
            checked += 1
    assert checked == 3 * 13 + 13 + 4


def test_inputs_from_one_dataset_agree(test10):
    """TEST10's PERLND 1 and reaches 1 to 3 read the same datasets for precipitation (39), potential evaporation
    (41, times 0.7), wind (42), solar radiation (46), dewpoint (126) and air temperature (123, PERLND's AIRTMP and the
    reaches' GATMP); IMPLND 1 reads 41, 42 and 46 too. HSPF converts each to each operation's internal units by its
    own tables, so the SI values agree at every step of the year to within those tables' rounding: 0.0833 ft per
    inch (4e-4), 1609 m per mile (2e-4) and 0.555 deg C per deg F (1e-3 of the difference from 32 F)."""
    run, _ = test10
    land, imp = "land~pervious_surface", "land~impervious_surface"
    # ATEMP is off in TEST10's segments, so they read no gage temperature
    assert np.isnan(run.of(f"{land}_air~gage__temperature", 1)).all()
    pairs = [
        (f"{land}_water__precipitation_leq-volume_flux", "channel_water_surface_water__precipitation_leq-volume_flux",
         4.1e-4, 0.0),
        ("land~pervious_water__unadjusted_potential_evapotranspiration_volume_flux",
         "channel_water_surface_water__potential_evaporation_volume_flux", 4.1e-4, 0.0),
        (f"{land}_wind__speed", "channel_water_surface_wind__speed", 2.2e-4, 0.0),
        (f"{land}_radiation~incoming~shortwave__energy_flux",
         "channel_water_surface_radiation~incoming~shortwave__energy_flux", 1e-12, 0.0),
        (f"{land}_air_water~vapor__dew_point_temperature",
         "channel_water_surface_air_water~vapor__dew_point_temperature", 0.0, 1.1e-3),
        (f"{land}_air__temperature", "channel_water_surface_air~gage__temperature", 0.0, 1.1e-3),
    ]
    for a, b, rel, per_degree in pairs:
        x = run.of(a, 1)
        assert np.isfinite(x).all() and (x != 0).sum() > 100, a
        for reach in (1, 2, 3):
            y = run.of(b, reach)
            # a temperature differs by HSPF's 0.555 against 1/1.8, times its distance from 0 deg C
            assert (np.abs(x - y) <= (rel + per_degree) * np.abs(x) + 1e-2 * per_degree + 1e-15).all(), (a, reach)
    for a, b in (("land~pervious_water__unadjusted_potential_evapotranspiration_volume_flux",
                  f"{imp}_water__unadjusted_potential_evapotranspiration_volume_flux"),
                 (f"{land}_wind__speed", f"{imp}_wind__speed"),
                 (f"{land}_radiation~incoming~shortwave__energy_flux",
                  f"{imp}_radiation~incoming~shortwave__energy_flux")):
        assert np.array_equal(run.of(a, 1), run.of(b, 1)), a


def test_reach_solar_radiation_is_what_htrch_absorbs(test10):
    """HTRCH absorbs 0.97 CFSAEX of the solar radiation it reads (HRCHHTR.FOR: QSOLAR= 0.97*CFSAEX*SOLRAD*10.0,
    kcal/m2 from langleys); TEST10's reaches have CFSAEX 0.95 and no shading. So at every step at which HTRCH
    exchanges heat with the air (it skips a reach too shallow, leaving its components 0), the absorbed radiation is
    that share of the reach's solar radiation."""
    run, _ = test10
    for reach in range(1, 6):
        solrad = run.of("channel_water_surface_radiation~incoming~shortwave__energy_flux", reach)
        qsolar = run.of("channel_water_surface_radiation~incoming~shortwave__absorbed_energy_flux", reach)
        on = qsolar != 0
        assert on.sum() > 300 and (solrad >= 0).all()
        assert qsolar[on] == pytest.approx(0.97 * 0.95 * solrad[on], rel=1e-6)


@pytest.mark.filterwarnings("ignore::hspf_bmi.bmi.HspfWarning")  # TEST05's and TEST11's first WDM read
def test_meteorological_inputs_are_the_same_in_both_unit_systems(standard_states, tmp_path):
    """TEST11 is TEST05 with its PERLNDs in metric units (GEN-INFO), reading the same English datasets. HSPF keeps
    PERLND's inputs in inches, deg F, miles and langleys in both systems, so every input is the same in both runs,
    day by day for the year, bit for bit."""
    got = {}
    for t in ("05", "11"):
        shutil.copytree(standard_states[t], tmp_path / t)
        m = HspfBmi()
        m.initialize(str(configure(tmp_path / t, f"TEST{t}.UCI", tmp_path / f"run{t}", 86400)))
        try:
            names = [n for n in m.get_output_var_names() if m._vars[n].spec.pick and m.get_var_grid(n) == 0]
            rows = []
            while m.get_current_time() < m.get_end_time():
                m.update()
                rows.append(np.concatenate([m.get_value(n, np.empty(3)) for n in names]))
            got[t] = (names, np.array(rows))
        finally:
            m.finalize()
    assert got["05"][0] == got["11"][0] and len(got["05"][0]) == 7
    assert np.isfinite(got["05"][1]).sum() > 1000
    assert np.array_equal(got["05"][1], got["11"][1], equal_nan=True)
