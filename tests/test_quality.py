"""Water quality values through the BMI against what HSPF printed for them.

TEST10 (one PERLND, one IMPLND and five RCHRES, with every RCHRES section on) is stepped hourly through HspfBmi,
every variable read at every pause, and compared with the report stock HSPF prints for the same run. HSPF prints
PERLND 1, IMPLND 1 and reach 5 every month and reaches 1 to 4 once, for the year.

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
from hspf_bmi.bmi import CFS, FLUXES, KCAL, RHO_C, SPECS, read_uci

from conftest import STEP

IN = 0.0254
NUM = re.compile(r"(?<![A-Za-z])[-+]?(?:\d+\.\d*|\.\d+)(?:E[-+]?\d+)?")
KINDS = {s.name: s.kind for s in SPECS}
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


def run_hourly(folder: Path, uci: str, run_dir: Path) -> Run:
    """The model through HspfBmi at its INDELT, every output read at every pause after the first."""
    step = read_uci(folder / uci)["indelt"][0] * 60
    cfg = folder.parent / f"{run_dir.name}.toml"
    cfg.write_text(f'uci = "{(folder / uci).as_posix()}"\nrun_dir = "{run_dir.as_posix()}"\n'
                   f'hspf = "{STEP.as_posix()}"\ntime_step = {step}\n')
    start = read_uci(folder / uci)["start"]
    m = HspfBmi()
    m.initialize(str(cfg))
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
    """The numbers HSPF printed on the first line that starts with a label."""
    for line in block.splitlines():
        if line.strip().startswith(label):
            return NUM.findall(line[line.index(label) + len(label) :])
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
    """A quality store set reaches HSPF's OSV bit for bit: a reach's water temperature (REAL), read back from HSPF
    before it goes on."""
    m = HspfBmi()
    m.initialize(str(config()))
    try:
        m.update_until(10 * 86400)
        for name, i in (("channel_water__temperature", 4),):
            var = m._vars[name]
            info = m._osv[var.spec.optype][var.spec.word]
            new = m.get_value(name, np.empty(var.value.size))
            new[i] += 1.37
            m.set_value(name, new)
            m._write()
            word = m._engine.get_word(*var.ops[i].address(info["word"] + var.spec.index))
            assert np.array([word], "<u4").view("<f4")[0] == np.float32(new[i] / var.factor[i]), name
    finally:
        m.finalize()
