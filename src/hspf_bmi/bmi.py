"""HSPF as a BMI 2.0 model, in SI units: one unbroken HSPF run, paused at the end of each update.

HSPF runs as it always does, start to end, in one process (engine.py). The wrapper caps HSPF's inspan at the
update's length through HSPF's own external-coupling hooks, so HSPF stops at each window's end; there the wrapper
reads and writes HSPF's operation state (the OSV, the arrays HSPF itself keeps each operation's state in between
inspans) and lets HSPF go on. Nothing in HSPF is changed and nothing is restarted, so a run paused every day gives
HSPF's unbroken results (docs/feasibility.md says where HSPF's own output depends on its inspan layout).

The wrapper exposes the model as built. Its variables are the PERLND, IMPLND and RCHRES water states and fluxes the
UCI's operations already compute and the meteorological inputs they read, the reach inflows the UCI already reads
from a WDM file, and the reach outflow demands it already gives; it adds no operations, connections or time series,
and changes no tables.
"""

from __future__ import annotations

import calendar
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import tomllib
import warnings
import weakref
import zlib
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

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
TON_AC = 907.18474 / 4046.8564224  # kg m-2 per short ton per acre
KCAL = 4186.8  # J per kcal (International Table calorie, which HSPF's BTU print factors match)
MILE = 1609.344  # m
LANGLEY = 10.0 * KCAL  # J m-2: HSPF's own 10 kcal/m2 per langley (HRCHHTR.FOR, QSOLAR); by definition 41840 J m-2
RHO_C = 1000.0 * KCAL  # J per degC per m3 of water: HSPF's 1000 kcal per degC m3 (HRCHHTR.FOR, HTPRT)
UNDEF = -1.0e30  # HSPF's undefined value (an outflow temperature or concentration with no outflow)
F4_MAX = float(np.finfo(np.float32).max)  # the largest REAL HSPF can hold
STATE_FORMAT = "hspf-bmi state 1"  # save_state's folder (docs/state.md)
# what a state.json holds besides its format and the hspf-bmi version that wrote it
STATE_KEYS = ("hspf", "uci", "files", "time_step", "start", "pause", "time", "done", "words", "written", "pending",
              "inflows")


@dataclass(frozen=True)
class Spec:
    """One BMI variable: which OSV word, and how HSPF's value becomes SI."""

    name: str
    optype: str
    word: str  # the variable's name in HSPF's include file (tools/osvmap.py)
    kind: str  # its internal unit, for _factor and UNITS
    settable: bool = False
    layers: int = 1  # words summed (PERLND's canopy has five layers)
    section: str = ""  # the HSPF section the word belongs to (FLAGS); blank is the operation type's water section
    index: int = 0  # the element of an array word, from 0 (RCHRES SSED: sand 0, silt 1, clay 2, total 3)
    option: str = ""  # a flag within the section that must also be on (NUTRX's TAMFG, NO2FG and PO4FG)
    # for a meteorological input: which word holds it in an operation, from the operation's flags and pointers (a
    # function of get(name) -> that word's integer), or None where the operation doesn't read it. It replaces
    # section and option
    pick: Callable[[Callable[[str], int]], str | None] | None = None

    @property
    def flag_section(self) -> str:
        return self.section or WATER[self.optype]


# Section flags: a variable is NaN, and cannot be set, where its section is off in the ACTIVITY table (or its
# option flag is off)
WATER = {"PERLND": "PWATER", "IMPLND": "IWATER", "RCHRES": "HYDR"}
FLAGS = {"PWATER": "PWATFG", "PSTEMP": "PSTFG", "PWTGAS": "PWGFG", "SEDMNT": "SEDFG",
         "IWATER": "IWATFG", "IWTGAS": "IWGFG", "SOLIDS": "SLDFG",
         "HYDR": "HYDRFG", "HTRCH": "HTFG", "SEDTRN": "SEDFG", "OXRX": "OXFG", "NUTRX": "NUTFG"}

# The meteorological inputs each operation read over HSPF's last step, from the word HSPF keeps each in: the value
# it took from its time series that step, after the UCI's factor and HSPF's unit conversion. Each pick gives the word
# where the operation reads the input, from its flags and pointers, and None where it doesn't (NaN):
# - PERLND and IMPLND precipitation: SNOW reads PREC every interval; with SNOW off, PWATER or IWATER reads it where
#   snow is not considered (CSNOFG 0) and takes it as its moisture supply (HPERWAT.FOR: SUPY= PREC; IMPLND keeps
#   PREC itself, the word SNOW's is)
# - PETINP: read by PWATER and IWATER every interval
# - GATMP: read by ATEMP, which updates it once an hour (HRFG); AIRTMP: ATEMP's air temperature corrected for
#   elevation, or the input where ATEMP is off and a section reads one (AIRTFP > 0)
# - SNOW's dewpoint (DTMPG) where the energy balance reads it (SNOPFG 0) or the degree-day method is given one
#   (DTGFP > 0; else SNOW uses -999), and wind (WINMOV) and solar radiation (SOLRAD) where the energy balance runs
# - RCHRES precipitation, read by HYDR where it has a surface (AUX1FG) and by HTRCH, where the UCI gives a time
#   series (PRECFP > 0); potential evaporation, read by HYDR (POTEV(1)) where it has a surface; HTRCH's gage air
#   temperature, dewpoint, wind, solar radiation and cloud cover, read every interval, and its air temperature
#   corrected for elevation (AIRTMP)
# SNOW reads cloud cover only in its own routine, METEOR, and keeps none of it in the OSV: PERLND's and IMPLND's
# cloud cover is not exposed.


def _land_prec(water: str, without_snow: str) -> Callable:
    return lambda g: "PREC" if g("SNOWFG") > 0 else (without_snow if g(water) > 0 and g("CSNOFG") == 0 else None)


def _if(test: Callable, word: str) -> Callable:
    return lambda g: word if test(g) else None


def _land_mets(optype: str, obj: str, water: str, et_obj: str, without_snow: str) -> list[Spec]:
    snow_eb = lambda g: g("SNOWFG") > 0 and g("SNOPFG") == 0  # noqa: E731
    return [
        Spec(f"{obj}_water__precipitation_leq-volume_flux", optype, "PREC", "depth_rate",
             pick=_land_prec(water, without_snow)),
        Spec(f"{et_obj}__unadjusted_potential_evapotranspiration_volume_flux", optype, "PETINP", "depth_rate",
             pick=_if(lambda g: g(water) > 0, "PETINP")),
        Spec(f"{obj}_air~gage__temperature", optype, "GATMP", "air_temperature_f",
             pick=_if(lambda g: g("AIRTFG") > 0, "GATMP")),
        Spec(f"{obj}_air__temperature", optype, "AIRTMP", "air_temperature_f",
             pick=_if(lambda g: g("AIRTFG") > 0 or g("AIRTFP") > 0, "AIRTMP")),
        Spec(f"{obj}_air_water~vapor__dew_point_temperature", optype, "DTMPG", "air_temperature_f",
             pick=_if(lambda g: g("SNOWFG") > 0 and (g("SNOPFG") == 0 or g("DTGFP") > 0), "DTMPG")),
        Spec(f"{obj}_wind__speed", optype, "WINMOV", "mile_rate", pick=_if(snow_eb, "WINMOV")),
        Spec(f"{obj}_radiation~incoming~shortwave__energy_flux", optype, "SOLRAD", "radiation",
             pick=_if(snow_eb, "SOLRAD")),
    ]


_HTRCH = lambda g: g("HTFG") > 0  # noqa: E731
METS = [
    *_land_mets("PERLND", "land~pervious_surface", "PWATFG", "land~pervious_water", "SUPY"),
    *_land_mets("IMPLND", "land~impervious_surface", "IWATFG", "land~impervious_surface_water", "PREC"),
    Spec("channel_water_surface_water__precipitation_leq-volume_flux", "RCHRES", "PREC", "length_rate",
         pick=_if(lambda g: g("PRECFP") > 0 and ((g("HYDRFG") > 0 and g("AUX1FG") != 0) or g("HTFG") > 0), "PREC")),
    Spec("channel_water_surface_water__potential_evaporation_volume_flux", "RCHRES", "POTEV", "length_rate",
         pick=_if(lambda g: g("HYDRFG") > 0 and g("AUX1FG") != 0 and g("PEVFP") > 0, "POTEV")),
    Spec("channel_water_surface_air~gage__temperature", "RCHRES", "GATMP", "air_temperature",
         pick=_if(_HTRCH, "GATMP")),
    Spec("channel_water_surface_air__temperature", "RCHRES", "AIRTMP", "air_temperature", pick=_if(_HTRCH, "AIRTMP")),
    Spec("channel_water_surface_air_water~vapor__dew_point_temperature", "RCHRES", "DEWTMP", "air_temperature",
         pick=_if(_HTRCH, "DEWTMP")),
    Spec("channel_water_surface_wind__speed", "RCHRES", "WIND", "metre_rate", pick=_if(_HTRCH, "WIND")),
    Spec("channel_water_surface_radiation~incoming~shortwave__energy_flux", "RCHRES", "SOLRAD", "radiation",
         pick=_if(_HTRCH, "SOLRAD")),
    Spec("channel_water_surface_sky~cloud-covered__area_fraction", "RCHRES", "CLOUD", "tenths",
         pick=_if(_HTRCH, "CLOUD")),
]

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
    # PERLND, section PWATER: the flows between its stores, and TAET's parts
    Spec("soil_surface_water__infiltration_volume_flux", "PERLND", "INFIL", "depth_rate"),
    Spec("soil_layer~upper_water~incoming__volume_flux", "PERLND", "UZI", "depth_rate"),
    Spec("soil_interflow_water~incoming__volume_flux", "PERLND", "IFWI", "depth_rate"),
    Spec("soil_layer~upper_water__percolation_volume_flux", "PERLND", "PERC", "depth_rate"),
    Spec("soil_layer~lower_water~incoming__volume_flux", "PERLND", "LZI", "depth_rate"),
    Spec("groundwater_layer~active_water~incoming__volume_flux", "PERLND", "AGWI", "depth_rate"),
    Spec("land_vegetation_canopy_water__evaporation_volume_flux", "PERLND", "CEPE", "depth_rate", layers=5),
    Spec("land~pervious_surface_water__evaporation_volume_flux", "PERLND", "SURET", "depth_rate"),
    Spec("soil_layer~upper_water__evapotranspiration_volume_flux", "PERLND", "UZET", "depth_rate"),
    Spec("soil_layer~lower_water__evapotranspiration_volume_flux", "PERLND", "LZET", "depth_rate"),
    Spec("groundwater_layer~active_water__evapotranspiration_volume_flux", "PERLND", "AGWET", "depth_rate"),
    Spec("groundwater_layer~active_water~outgoing__evapotranspiration_volume_flux", "PERLND", "BASET",
         "depth_rate"),
    # PERLND, section PWATER: lateral inflows, from EXT SOURCES or from an upslope segment through a MASS-LINK
    Spec("land~pervious_surface_water~lateral~incoming__volume_flux", "PERLND", "SURLI", "depth_rate"),
    Spec("soil_layer~upper_water~lateral~incoming__volume_flux", "PERLND", "UZLI", "depth_rate"),
    Spec("soil_interflow_water~lateral~incoming__volume_flux", "PERLND", "IFWLI", "depth_rate"),
    Spec("soil_layer~lower_water~lateral~incoming__volume_flux", "PERLND", "LZLI", "depth_rate"),
    Spec("groundwater_layer~active_water~lateral~incoming__volume_flux", "PERLND", "AGWLI", "depth_rate"),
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
    # PERLND, section PSTEMP: soil temperatures
    Spec("soil_layer~surface__temperature", "PERLND", "SLTMP", "temperature", section="PSTEMP"),
    Spec("soil_layer~upper__temperature", "PERLND", "ULTMP", "temperature", section="PSTEMP"),
    Spec("soil_layer~lower__temperature", "PERLND", "LGTMP", "temperature", section="PSTEMP"),
    # PERLND, section PWTGAS: outflow temperatures
    Spec("land~pervious_surface_water~outgoing__temperature", "PERLND", "SOTMP", "temperature", section="PWTGAS"),
    Spec("soil_interflow_water~outgoing__temperature", "PERLND", "IOTMP", "temperature", section="PWTGAS"),
    Spec("groundwater_layer~active_water~outgoing__temperature", "PERLND", "AOTMP", "temperature",
         section="PWTGAS"),
    # IMPLND, section IWTGAS
    Spec("land~impervious_surface_water~outgoing__temperature", "IMPLND", "SOTMP", "temperature", section="IWTGAS"),
    # RCHRES, section HTRCH
    Spec("channel_water__temperature", "RCHRES", "TW", "temperature", True, section="HTRCH"),
    Spec("channel_water__thermal_energy", "RCHRES", "RHEAT", "heat", section="HTRCH"),
    Spec("channel_entrance_water_x-section_heat__energy_flow_rate", "RCHRES", "IHEAT", "heat_rate",
         section="HTRCH"),
    Spec("channel_exit_water_x-section_heat__energy_flow_rate", "RCHRES", "ROHEAT", "heat_rate", section="HTRCH"),
    Spec("channel_water_heat~net__energy_flow_rate", "RCHRES", "HTEXCH", "heat_rate", section="HTRCH"),
    Spec("channel_water_heat~net__energy_flux", "RCHRES", "QTOTAL", "energy_flux", section="HTRCH"),
    Spec("channel_water_surface_radiation~incoming~shortwave__absorbed_energy_flux", "RCHRES", "QSOLAR",
         "energy_flux", section="HTRCH"),
    Spec("channel_water_surface_radiation~net~longwave__energy_flux", "RCHRES", "QLONGW", "energy_flux",
         section="HTRCH"),
    Spec("channel_water_surface_heat~net~latent__energy_flux", "RCHRES", "QEVAP", "energy_flux", section="HTRCH"),
    Spec("channel_water_surface_heat~net~sensible__energy_flux", "RCHRES", "QCON", "energy_flux", section="HTRCH"),
    Spec("channel_water_surface_heat~precipitation__energy_flux", "RCHRES", "QPREC", "energy_flux",
         section="HTRCH"),
    Spec("channel_bottom_water_heat~net~conduction__energy_flux", "RCHRES", "QBED", "energy_flux",
         section="HTRCH"),
    # PERLND, section SEDMNT
    Spec("land~pervious_surface_sediment~detached__mass-per-area_density", "PERLND", "DETS", "areal_mass", True,
         section="SEDMNT"),
    Spec("land~pervious_surface_soil__detachment_mass_flux", "PERLND", "DET", "areal_mass_rate", section="SEDMNT"),
    Spec("land~pervious_surface_sediment~detached__washoff_mass_flux", "PERLND", "WSSD", "areal_mass_rate",
         section="SEDMNT"),
    Spec("land~pervious_soil~matrix__scour_mass_flux", "PERLND", "SCRSD", "areal_mass_rate", section="SEDMNT"),
    # SOSED (WSSD + SCRSD) is left out: HSPF's SEDMNT report overwrites it in the OSV with the printed total over the
    # print interval, in printed units (HPERSED.FOR, SDPRT: SOSED= PCFLX1(1)+ PCFLX1(2))
    # IMPLND, section SOLIDS
    Spec("land~impervious_surface_sediment__mass-per-area_density", "IMPLND", "SLDS", "areal_mass", True,
         section="SOLIDS"),
    Spec("land~impervious_sediment~outgoing__mass_flux", "IMPLND", "SOSLD", "areal_mass_rate", section="SOLIDS"),
    # RCHRES, section SEDTRN: sand, silt and clay are elements 0 to 2 of HSPF's arrays, their total 3
    *[Spec(f"channel_water_sediment~suspended{c}__mass_concentration", "RCHRES", "SSED", "concentration",
           section="SEDTRN", index=i) for i, c in enumerate(("_sand", "_silt", "_clay", ""))],
    *[Spec(f"channel_bottom_sediment{c}__mass", "RCHRES", "RSED", "mass", section="SEDTRN", index=3 + i)
      for i, c in enumerate(("_sand", "_silt", "_clay"))],
    Spec("channel_bottom_sediment__mass", "RCHRES", "TSED", "mass", section="SEDTRN", index=1),
    Spec("channel_bottom_sediment__thickness", "RCHRES", "BEDDEP", "length", section="SEDTRN"),
    *[Spec(f"channel_entrance_water_x-section_sediment~suspended{c}__mass_flow_rate", "RCHRES", "ISED",
           "mass_rate", section="SEDTRN", index=i) for i, c in enumerate(("_sand", "_silt", "_clay", ""))],
    *[Spec(f"channel_exit_water_x-section_sediment~suspended{c}__mass_flow_rate", "RCHRES", "ROSED", "mass_rate",
           section="SEDTRN", index=i) for i, c in enumerate(("_sand", "_silt", "_clay", ""))],
    *[Spec(f"channel_water_sediment~suspended{c}__bed_deposition_mass_flow_rate", "RCHRES", "DEPSCR", "mass_rate",
           section="SEDTRN", index=i) for i, c in enumerate(("_sand", "_silt", "_clay", ""))],
    # PERLND, section PWTGAS, and IMPLND, section IWTGAS: dissolved gases in outflows
    *[Spec(f"{flow}_{gas}__mass_concentration", "PERLND", f"{word}{w}", "concentration", section="PWTGAS")
      for flow, word in (("land~pervious_surface_water~outgoing", "SO"), ("soil_interflow_water~outgoing", "IO"),
                         ("groundwater_layer~active_water~outgoing", "AO"))
      for gas, w in (("oxygen~dissolved", "DOX"), ("carbon-dioxide-as-carbon", "CO2"))],
    *[Spec(f"land~impervious_surface_water~outgoing_{gas}__mass_concentration", "IMPLND", f"SO{w}", "concentration",
           section="IWTGAS") for gas, w in (("oxygen~dissolved", "DOX"), ("carbon-dioxide-as-carbon", "CO2"))],
    # RCHRES, section OXRX
    *[Spec(f"channel_water_{c}__mass_concentration", "RCHRES", w, "concentration", section="OXRX")
      for c, w in (("oxygen~dissolved", "DOX"), ("biochemical-oxygen-demand", "BOD"))],
    *[Spec(f"channel_{end}_water_x-section_{c}__mass_flow_rate", "RCHRES", f"{io}{w}", "mass_rate", section="OXRX")
      for end, io in (("entrance", "I"), ("exit", "RO"))
      for c, w in (("oxygen~dissolved", "DOX"), ("biochemical-oxygen-demand", "BOD"))],
    # RCHRES, section NUTRX, dissolved: ammonia, nitrite and phosphate only where TAMFG, NO2FG and PO4FG are on
    *[Spec(f"channel_water_{c}__mass_concentration", "RCHRES", w, "concentration", section="NUTRX", option=o)
      for c, w, o in (("nitrate-as-nitrogen", "NO3", ""), ("ammonia-as-nitrogen~total", "TAM", "TAMFG"),
                      ("ammonium-as-nitrogen", "NH4", "TAMFG"), ("ammonia-as-nitrogen~un-ionized", "NH3", "TAMFG"),
                      ("nitrite-as-nitrogen", "NO2", "NO2FG"), ("orthophosphate-as-phosphorus", "PO4", "PO4FG"))],
    *[Spec(f"channel_{end}_water_x-section_{c}__mass_flow_rate", "RCHRES", f"{io}{w}", "mass_rate", section="NUTRX",
           option=o)
      for end, io in (("entrance", "I"), ("exit", "RO"))
      for c, w, o in (("nitrate-as-nitrogen", "NO3", ""), ("ammonia-as-nitrogen~total", "TAM", "TAMFG"),
                      ("nitrite-as-nitrogen", "NO2", "NO2FG"), ("orthophosphate-as-phosphorus", "PO4", "PO4FG"))],
    *METS,
]
# A reach inflow the UCI reads from a WDM file (EXT SOURCES ... RCHRES n INFLOW IVOL, or EXTNL IVOL) can be set: HSPF
# builds one time series instruction for each such entry and applies its linear transform A*x + B to every value it
# reads; setting A to 0 and B to the inflow makes the entry give that inflow, whatever its dataset holds
BOUNDARY = Spec("boundary_water__volume_flow_rate", "RCHRES", "IVOL", "volume_rate", True)
# A reach's outflow demand can be set too, on a grid of its own: HYDR's OUTDGT(k), the time-varying component of the
# demand of the exit whose ODGTFG is k (find_demands), a rate. What the demand took, the water that left through that
# exit over HSPF's last step, is HYDR's OVOL; it can be less than the demand when the reach runs dry
DEMAND = Spec("channel_water__diversion_demand_volume_flow_rate", "RCHRES", "OUTDGT", "flow", True)
DIVERSION = Spec("channel_water__diversion_volume_flow_rate", "RCHRES", "OVOL", "volume_rate")
# A PERLND's lateral inflow the UCI reads from a WDM file (EXT SOURCES ... PERLND n EXTNL SURLI, UZLI, IFWLI, LZLI or
# AGWLI) can be set as a reach inflow is, on a grid of its own, one point per entry: HSPF reads it into the segment's
# store each interval, a depth (inches) over the interval
LATERAL = Spec("boundary_water__volume_flux", "PERLND", "SURLI", "depth_rate", True)
LATERALS = ("SURLI", "UZLI", "IFWLI", "LZLI", "AGWLI")
# words of a time series instruction (COMMON /SCRTCH/ in HSPF's ctsin.inc), 1-based
TS_NCOMPS, TS_VOLCOD, TS_FILE, TS_DELTAT, TS_LTRNFG, TS_INMODE, TS_A, TS_B = 2, 3, 4, 5, 16, 115, 135, 155
TS_INPDAT = 195
TS_SVOL, TS_SNUM, TS_SMEMN, TS_TVOL, TS_TNUM, TS_TGRPN, TS_TMEMN, TS_TMEMSB = 201, 203, 206, 211, 213, 214, 216, 218
UNITS = {"depth": "m", "depth_rate": "m s-1", "volume": "m3", "volume_rate": "m3 s-1", "length": "m",
         "flow": "m3 s-1", "temperature": "degC", "heat": "J", "heat_rate": "W", "energy_flux": "W m-2",
         "areal_mass": "kg m-2", "areal_mass_rate": "kg m-2 s-1", "concentration": "kg m-3", "mass": "kg",
         "mass_rate": "kg s-1", "length_rate": "m s-1", "air_temperature": "degC", "air_temperature_f": "degC",
         "mile_rate": "m s-1", "metre_rate": "m s-1", "radiation": "W m-2", "tenths": "1"}
# and then, where the UCI has any, a grid of the reach inflows that can be set and one of the outflow demands
GRIDS = ["PERLND", "IMPLND", "RCHRES"]
# NaN at time 0, before HSPF has computed a step
# meteorological inputs: values HSPF read over its last step
INPUTS = {"length_rate", "air_temperature", "air_temperature_f", "mile_rate", "metre_rate", "radiation", "tenths"}
FLUXES = {"depth_rate", "volume_rate", "flow", "heat_rate", "energy_flux", "areal_mass_rate", "mass_rate", *INPUTS}
# Fluxes HSPF keeps as a total over its interval, which with fluxes = "update" are summed over the update's steps. A
# reach's step-end outflow rate (RO, "flow") is not a total, and the demands are values set. The meteorological
# inputs are summed too, so they are means over the update's steps
SUMMED = {"depth_rate", "volume_rate", "heat_rate", "energy_flux", "areal_mass_rate", "mass_rate", *INPUTS}
# what a flux is a mean over: HSPF's last step, or the whole update (configuration key fluxes)
FLUX_MODES = ("step", "update")
LAYERS = 5  # the most words a variable sums (PERLND's canopy layers)


def _factor(kind: str, uunits: int, delt_minutes: int) -> float:
    """SI per HSPF internal unit. HSPF converts a UCI's values to its internal units as it reads them: PERLND and
    IMPLND water is in inches in both unit systems (HPERWAT, HIMPWAT); RCHRES volumes are in ft3, depths in ft and
    flows in ft3/s when UUNITS is 1 (English), m3, m and m3/s when it is 2 (HRCHHYD). Fluxes in the OSV are totals
    over HSPF's last interval, so a rate divides by the interval.

    Temperatures are in degrees C in both unit systems: PSTEMP's soil temperatures and PWTGAS's and IWTGAS's outflow
    temperatures (HPERTMP.FOR "units are deg c", HPERGAS.FOR and HIMPGAS.FOR "deg. c"; each converts to deg F only
    to print, TFACTA 1.8, TFACTB 32), and HTRCH's water temperature TW (HRCHHTR.FOR, HTPRT: SFACTA, SFACTB). HTRCH
    keeps heat as temperature times volume, relative to 0 deg C: deg C ft3 (English) or deg C m3 (metric) for the
    reach's store RHEAT and its inflow, outflow and exchange (HRCHHTR.FOR "kcal.vol/l", HTEXCH = DELTTW*VOL), which
    HTPRT prints at 112.37 BTU per deg C ft3 or 1000 kcal per deg C m3; and kcal/m2 per interval for the heat
    balance components QTOTAL to QBED in both unit systems (HTPRT's XFACTA: 0.369 BTU/ft2 per kcal/m2, or 1). The
    wrapper turns kcal into J at 4186.8 J per kcal, the International Table calorie HSPF's BTU factors match, and
    deg C m3 into J at 1000 kcal per deg C m3.

    Land sediment is in short tons per acre in both unit systems: PERLND's detached storage DETS and its fluxes
    (HPERSED.FOR "units are tons/acre", printed at 1.0 tons/ac or 2.241 tonnes/ha) and IMPLND's solids SLDS and
    SOSLD (HIMPSLD.FOR, the same factors). RCHRES keeps concentrations in mg/l in both systems, and masses as
    concentration times volume, mg/l ft3 (English) or mg/l m3 (metric): SEDTRN's suspended and bed storage and its
    inflow, deposition and outflow (HRCHSED.FOR "(mg/l)*ft3 or (mg/l)*m3", printed at 3.121E-08 tons or 1.0E-06
    tonnes per unit), and its bed depth BEDDEP in ft or m. OXRX's dissolved oxygen and BOD are the same: mg/l, and
    inflow and outflow in mg/l times volume (HRCHOXR.FOR; printed at 6.2428E-05 lb or 1.0E-03 kg per unit, HRCH.FOR).
    Dissolved oxygen and carbon dioxide in land outflows are mg/l in both systems (HPERGAS.FOR, HIMPGAS.FOR).
    NUTRX's dissolved nutrients are as OXRX's (HRCHNUT.FOR, printed by the same factors).

    Meteorological inputs are in the internal units HSPF's time series tables give each member (PERLNDTS.SEQ,
    IMPLNDTS.SEQ, RCHRESTS.SEQ: for each internal unit system, the factor from English and from metric input).
    PERLND and IMPLND take precipitation and potential ET in inches per interval, air temperature and dewpoint in
    deg F, wind in miles per interval and solar radiation in langleys per interval, in both unit systems (a metric
    input converted at 0.0394 in per mm, 1.8 deg F per deg C plus 17.8 times 1.8, and 0.621 mi per km). RCHRES takes
    precipitation and potential evaporation in ft per interval (English) or m (metric), air temperature and
    dewpoint in deg C, wind in m per interval and solar radiation in langleys per interval in both, and cloud cover
    in tenths. A langley is turned into J m-2 at HSPF's own 10 kcal/m2 (HRCHHTR.FOR, QSOLAR), so that the reach's
    absorbed solar radiation stays 0.97 CFSAEX times its solar radiation."""
    english = uunits == 1
    per_s = 1.0 / (delt_minutes * 60.0)
    vol = CFS if english else 1.0
    return {
        "depth": IN,
        "depth_rate": IN * per_s,
        "length": FT if english else 1.0,
        "volume": vol,
        "volume_rate": vol * per_s,
        "flow": vol,
        "temperature": 1.0,
        "heat": RHO_C * vol,
        "heat_rate": RHO_C * vol * per_s,
        "energy_flux": KCAL * per_s,
        "areal_mass": TON_AC,
        "areal_mass_rate": TON_AC * per_s,
        "concentration": 1.0e-3,
        "mass": 1.0e-3 * vol,
        "mass_rate": 1.0e-3 * vol * per_s,
        "length_rate": (FT if english else 1.0) * per_s,
        "air_temperature": 1.0,
        "air_temperature_f": 1.0 / 1.8,
        "mile_rate": MILE * per_s,
        "metre_rate": per_s,
        "radiation": LANGLEY * per_s,
        "tenths": 0.1,
    }[kind]


def _offset(kind: str) -> float:
    """What _factor's product is shifted by: deg F to deg C."""
    return -32.0 / 1.8 if kind == "air_temperature_f" else 0.0


def _word(spec: Spec, info: dict) -> int:
    """The OSV word (1-based) of a variable: its name's word in HSPF's include file, plus its element of an array."""
    if spec.index >= info["words"] // (2 if info["type"] == "DOUBLE PRECISION" else 1):
        raise IndexError(f"{spec.word}({spec.index + 1}) is past the array's end")
    return info["word"] + spec.index * (2 if info["type"] == "DOUBLE PRECISION" else 1)


# The format tools/osvmap.py writes into a build's osvmap.json (its FORMAT, the same number). Builds made by hspf-bmi
# 0.1.x carry none: their map lacks the water quality words and their hooks the inflows' instruction keys. Format 2
# (0.2.0) lacks the hooks' want and gather commands, format 3 their replay command, and format 4 the map's ATEMP
# and SNOW words (the meteorological inputs those sections keep).
BUILD_FORMAT = 5


def build_has_dss(hspf: Path) -> bool | None:
    """Whether the build of ``hspf`` reads and writes HEC-DSS files, from its BUILD.txt (``hec-dss: yes`` or
    ``no``); None for a build without one (not made by `hspf-bmi build`)."""
    path = hspf.parent.parent / "BUILD.txt"
    if not path.is_file():
        return None
    for ln in path.read_text(errors="replace").splitlines():
        if ln.startswith("hec-dss:"):
            return ln.split(":", 1)[1].split()[:1] == ["yes"]
    return False   # a build older than the HEC-DSS option: no such line, and no HEC-DSS


def _osvmap(hspf: Path) -> dict:
    import json

    path = hspf.parent.parent / "osvmap.json"
    if not path.exists():
        raise FileNotFoundError(f"no {path}: `hspf-bmi build` writes it beside the build")
    osv = json.loads(path.read_text())
    if osv.get("format") != BUILD_FORMAT:
        raise HspfError(f"the HSPF build at {path.parent} was made by an older hspf-bmi (format "
                        f"{osv.get('format', 1)}, not {BUILD_FORMAT}): run `hspf-bmi build` again")
    return osv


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


# HSPF reads GLOBAL's START line and an INGRP line's INDELT in fixed columns (first and last, from 1), so any
# character may separate the fields: GLOBLK with FORMAT (10X,I8,4(1X,I2),5X,I8,4(1X,I2)) for the start's and the end's
# year, month, day, hour and minute, and SEQBLK with FORMAT (30X,I2,1X,I2) for INDELT's hours and minutes (HRINGEN.FOR)
START_COLUMNS = ((11, 18), (20, 21), (23, 24), (26, 27), (29, 30))
END_COLUMNS = ((36, 43), (45, 46), (48, 49), (51, 52), (54, 55))
INDELT_COLUMNS = ((31, 32), (34, 35))


def _columns(line: str, columns: tuple[tuple[int, int], ...], what: str) -> list[int]:
    """The integers in fixed columns of a UCI line, read as Fortran's I edit reads them: blanks are ignored, so a
    blank field is 0."""
    out = []
    for first, last in columns:
        text = line[first - 1 : last].replace(" ", "")
        if not re.fullmatch(r"\d*", text):
            raise ValueError(f"can't read {what} from columns {first}-{last} of {line.rstrip()!r}")
        out.append(int(text or 0))
    return out


def _uci_date(fields: list[int], end: bool) -> datetime:
    """START or END from its year, month, day, hour and minute, with the defaults HSPF gives fields left blank
    (HDATUT.FOR): STDATE takes month and day 0 as 1; ENDATE takes month 0 as 12, day 0 as the month's last and 00:00
    as 24:00, the end of the day."""
    yr, mo, dy, hr, mi = fields
    which = "END" if end else "START"
    if not yr:
        raise ValueError(f"the UCI's {which} has no year (GLOBAL's second line, columns {36 if end else 11}-"
                         f"{43 if end else 18})")
    if end:
        mo = mo or 12
        if hr == 0 and mi == 0:
            hr = 24
    else:
        mo, dy = mo or 1, dy or 1
    if not (0 <= hr <= (24 if end else 23) and 0 <= mi <= 59 and (hr < 24 or mi == 0)):
        raise ValueError(f"can't read the UCI's {which} time {hr:02d}:{mi:02d}")
    try:
        if end and not dy and 1 <= mo <= 12:
            dy = calendar.monthrange(yr, mo)[1]
        return datetime(yr, mo, dy) + timedelta(hours=hr, minutes=mi)
    except (ValueError, OverflowError):
        raise ValueError(f"the UCI's {which} {yr}/{mo}/{dy} {hr:02d}:{mi:02d} is not a date") from None


def read_uci(path: Path) -> dict:
    """START, END and the ingroups of a UCI file, and the HEC-DSS files its FILES block names."""
    lines = _uci_lines(path)
    # GLOBLK takes GLOBAL's first line as the run's information and the next as its dates, whatever they say;
    # HSPF's UCI reader skips blank and comment lines (GETUCI)
    glob = [ln for ln in _block(lines, "GLOBAL") if ln.strip()]
    if len(glob) < 2:
        raise ValueError(f"{path.name}: GLOBAL has no line for START and END after the run's information")
    line = glob[1]
    start = _uci_date(_columns(line, START_COLUMNS, "START"), False)
    end = _uci_date(_columns(line, END_COLUMNS, "END"), True)
    seq = _block(lines, "OPN SEQUENCE")
    ingrps = [ln for ln in seq if ln.split()[:1] == ["INGRP"]]
    indelt = [h * 60 + m for h, m in (_columns(ln, INDELT_COLUMNS, "INDELT") for ln in ingrps)]
    if 0 in indelt:
        raise ValueError(f"{path.name}: an INGRP line has no INDELT in columns 31-35")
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
    try:
        files = _block(lines, "FILES")
    except ValueError:
        files = []
    # a FILES line's type is its first word: DSS1, DSS2 ... for a HEC-DSS file (HSPF's FILOPN)
    dss = [ln.split()[-1] for ln in files if ln[:6].strip().upper().startswith("DSS") and len(ln.split()) >= 3]
    return {"start": start, "end": end, "ingroups": len(ingrps), "outside": outside, "indelt": indelt,
            "dss": dss}


@dataclass(frozen=True)
class Boundary:
    """A reach inflow, outflow demand or PERLND lateral inflow that can be set. An inflow: an EXT SOURCES entry from a
    WDM file into ``RCHRES n INFLOW IVOL`` (or EXTNL IVOL). A demand: a reach's OUTDGT(k), set through an EXT SOURCES
    entry from a WDM file into ``RCHRES n EXTNL OUTDGT k`` or, where no time series gives it, in the reach's OSV. A
    lateral inflow: an EXT SOURCES entry from a WDM file into ``PERLND n EXTNL SURLI`` (or UZLI, IFWLI, LZLI, AGWLI)."""

    reach: Operation  # the reach, or a lateral inflow's PERLND segment
    key: int  # HSPF's time series instruction for the entry; 0 for a demand HSPF keeps in the OSV
    volume: str  # WDM1 to WDM4; blank for a demand HSPF keeps in the OSV
    dataset: int
    member: str
    original: tuple[int, ...]  # the instruction's LTRNFG, A and B words as HSPF built them, or OUTDGT(k) as HYDR-INIT
    outdgt: int = 0  # a demand's k
    exit: int = 0  # the exit whose demand it is (ODGTFG = k)
    word: int = 0  # a demand HSPF keeps in the OSV: OUTDGT(k)'s position in a dump (Engine.dump_flat)
    into: str = ""  # a lateral inflow's member: SURLI, UZLI, IFWLI, LZLI or AGWLI


def _text(words: np.ndarray, first: int, n: int = 2) -> str:
    """Characters HSPF keeps in instruction words first, first + 1, ... (A4 and A2, as in UPDMFT)."""
    return words[first - 1 : first - 1 + n].astype("<i4").tobytes().decode("latin-1")[: 4 * n - 2].strip()


def _wdm_entries(engine: Engine, op: Operation, index: int, groups: tuple[str, ...], member: str, sub: int = 0,
                 what: str = "", tvol: str = "RCHRES") -> list[tuple[int, np.ndarray]]:
    """The time series instructions, as (key, words), of the EXT SOURCES entries from a WDM file into operation
    ``op``'s ``member`` (in one of ``groups``; with subscript ``sub`` and one component, if given), in HSPF's order.
    HSPF's own special actions find an entry's instruction the same way (UPDMFT): by its source and target names.
    ``index`` is the operation's place in the run, by which an instruction names its target; ``tvol`` its type."""
    if op.tsgkst <= 0:
        return []
    unnamed, mine = [], []  # instructions HSPF left without names; this reach's entries
    for key in range(op.tsgkst, op.tsgknd + 1):
        w = engine.instruction(key)
        volcod = int(w[TS_VOLCOD - 1])
        if not _text(w, TS_SVOL):
            unnamed.append(w)
        elif (_text(w, TS_SVOL) in ("WDM1", "WDM2", "WDM3", "WDM4") and _text(w, TS_TVOL) == tvol
                and int(w[TS_TNUM - 1]) == index and _text(w, TS_TGRPN) in groups and _text(w, TS_TMEMN) == member
                and (volcod == 3 or volcod < 0)
                and (not sub or (int(w[TS_TMEMSB - 1]) == sub and int(w[TS_NCOMPS - 1]) == 1))):
            mine.append((key, w))
    # HSPF keeps the names of only the last of several entries from one dataset into one target (HRINTS.FOR,
    # FINSTR). The others are the same instruction up to their factor (LTRNFG, A and B) and write the same row, so
    # the entry to be set can't be told from them. The first entry into a target nothing else has written replaces
    # it and the rest add to it (INMODE), so that word may differ too: a PERLND's lateral inflow, which no other
    # source feeds, has a first entry that replaces
    same = np.ones(TS_A - 1, bool)
    same[[TS_LTRNFG - 1, TS_INMODE - 1]] = False
    for _, w in mine:
        if any((u[: TS_A - 1] == w[: TS_A - 1])[same].all() for u in unnamed):
            raise ValueError(f"{tvol} {op.optno} reads {_text(w, TS_SVOL)} dataset {int(w[TS_SNUM - 1])} into "
                             f"{what or member} in more than one EXT SOURCES entry. HSPF keeps the names of only the "
                             "last, so the entry to be set can't be told from the others: give it a dataset of its own")
    return mine


def _from_entry(op: Operation, key: int, w: np.ndarray, **demand) -> Boundary:
    return Boundary(op, key, _text(w, TS_SVOL), int(w[TS_SNUM - 1]), _text(w, TS_SMEMN),
                    (int(w[TS_LTRNFG - 1]), int(w[TS_A - 1]), int(w[TS_B - 1])), **demand)


def find_boundaries(engine: Engine) -> list[Boundary]:
    """Every EXT SOURCES entry from a WDM file into a reach's INFLOW IVOL, in HSPF's order. HSPF's RCHRES EXTNL group
    lists IVOL too, the same input (RCHRESTS.SEQ; the instruction writes the same row), so an entry into EXTNL IVOL is
    one as well."""
    found = []
    for index, op in enumerate(engine.operations, start=1):
        if op.optype == "RCHRES":
            found += [_from_entry(op, key, w)
                      for key, w in _wdm_entries(engine, op, index, ("INFLOW", "EXTNL"), "IVOL", what="INFLOW IVOL")]
    return found


def find_laterals(engine: Engine) -> list[Boundary]:
    """Every EXT SOURCES entry from a WDM file into a PERLND segment's lateral inflow (EXTNL SURLI, UZLI, IFWLI, LZLI
    or AGWLI), by segment in HSPF's order, then by member in that order. HSPF adds what every entry into a member
    gives, so an entry set gives its value beside the others (an upslope segment's water through a MASS-LINK, say),
    as a reach inflow does. A lateral inflow only an upslope segment gives is left as built: it has no entry to set."""
    found = []
    for index, op in enumerate(engine.operations, start=1):
        if op.optype == "PERLND":
            for m in LATERALS:
                found += [replace(_from_entry(op, key, w), into=m)
                          for key, w in _wdm_entries(engine, op, index, ("EXTNL",), m, what=f"EXTNL {m}",
                                                     tvol="PERLND")]
    return found


def find_demands(engine: Engine, osv: dict, state: dict) -> list[Boundary]:
    """Every reach outflow demand that can be set, by reach in HSPF's order: HYDR's OUTDGT(k), the time-varying
    component of the demand of the exit whose ODGTFG is k (HRCHHYD.FOR). At each interval HSPF takes OUTDGT(k) from
    its time series where the UCI gives one (ODGTFP(k) > 0) and otherwise keeps the value HYDR-INIT gave it, in the
    reach's OSV. A demand is set through the instruction of an EXT SOURCES entry from a WDM file into the reach's
    EXTNL OUTDGT k, as an inflow is, or in the OSV where no time series gives it. Left as built: demands by category
    (NCATS > 0), whose OUTDGT HSPF sums from each category's; an OUTDGT(k) that several exits use, each of which asks
    for all of it; one that is a target volume rather than a rate (its exit combines it with a volume demand by FUNCT
    4); and one whose time series comes from elsewhere (a sequential or HEC-DSS file, another operation, more than one
    entry, or one entry into several of the OUTDGT)."""
    w = {n: osv["RCHRES"][n]["word"] - 1
         for n in ("HYDRFG", "NCATS", "NEXITS", "ODFVFG", "ODGTFG", "ODGTFP", "OUTDGT", "FUNCT")}
    found = []
    for index, op in enumerate(engine.operations, start=1):
        if op.optype != "RCHRES":
            continue
        s = state[op]
        if s[w["HYDRFG"]] <= 0 or s[w["NCATS"]] > 0:
            continue
        flags = [abs(int(s[w["ODGTFG"] + i])) for i in range(int(s[w["NEXITS"]]))]
        for k in sorted({f for f in flags if f > 0}):
            exits = [i for i, f in enumerate(flags) if f == k]
            ix = exits[0]
            if len(exits) > 1 or (s[w["ODFVFG"] + ix] != 0 and s[w["FUNCT"] + ix] == 4):
                continue
            demand = {"outdgt": k, "exit": ix + 1}
            if s[w["ODGTFP"] + k - 1] <= 0:  # no time series gives it: HSPF keeps OUTDGT(k) in the OSV
                found.append(Boundary(op, 0, "", 0, "", (int(s[w["OUTDGT"] + k - 1]),), **demand,
                                      word=engine.starts[op] + w["OUTDGT"] + k - 1))
            elif _sources(engine, op, index, "OUTDGT", k) == 1:  # one source, which HSPF does not add to another's
                found += [_from_entry(op, key, e, **demand) for key, e in
                          _wdm_entries(engine, op, index, ("EXTNL",), "OUTDGT", k, f"EXTNL OUTDGT {k}")]
    return found


def _sources(engine: Engine, op: Operation, index: int, member: str, sub: int) -> int:
    """How many named time series instructions write reach ``op``'s ``member`` ``sub``, from any source."""
    n = 0
    for key in range(op.tsgkst, op.tsgknd + 1) if op.tsgkst > 0 else ():
        w = engine.instruction(key)
        first, comps = int(w[TS_TMEMSB - 1]), max(int(w[TS_NCOMPS - 1]), 1)
        n += (_text(w, TS_SVOL) != "" and _text(w, TS_TVOL) == "RCHRES" and int(w[TS_TNUM - 1]) == index
              and _text(w, TS_TMEMN) == member and first <= sub < first + comps)
    return n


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


def _made_by_hspf_bmi(folder: Path) -> bool:
    """A run folder (it holds the marker) or a state save_state wrote (state.json and written.bin)."""
    return (folder / MARKER).exists() or ((folder / "state.json").is_file() and (folder / "written.bin").is_file())


def _model_files(model: Path, run_dir: Path, msg: Path) -> dict[str, Path]:
    """The files initialize copies into the run folder, by their path there: the model's folder without the run
    folder or any other folder hspf-bmi made, run folder or saved state (as _make_run_dir copies it), and HSPF's
    message file if the folder has none."""
    files = {}
    for folder, dirs, names in os.walk(model, followlinks=True):
        here = Path(folder)
        dirs[:] = sorted(d for d in dirs if (here / d).resolve() != run_dir and not _made_by_hspf_bmi(here / d))
        for name in sorted(names):
            files[(here / name).relative_to(model).as_posix()] = here / name
    if not (model / "hspfmsg.wdm").exists():
        files["hspfmsg.wdm"] = msg
    return files


def _stats(files: dict[str, Path]) -> dict[str, tuple[int, int]]:
    return {name: (p.stat().st_size, p.stat().st_mtime_ns) for name, p in files.items()}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _hex(values: np.ndarray) -> list[str]:
    """Floats as hexadecimal text, which reads back to the same bits (NaN as nan)."""
    return [float(x).hex() for x in values]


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
    idx: np.ndarray | None = None  # each operation's words in what Engine.gather gives, one row per operation
    double: bool = False  # the words are a DOUBLE PRECISION value, low word first
    offset: float = 0.0  # added after the factor (_offset)
    words: list[str | None] = field(default_factory=list)  # a meteorological input's word in each operation (pick)


class HspfBmi(Bmi):
    """HSPF 12.5 under BMI 2.0.

    Time is seconds since the UCI's START. Each ``update()`` lets HSPF run ``time_step`` seconds (HSPF's inspan is
    capped there) and stops it at the window's end. Grid 0 is the ingroup's PERLND segments, grid 1 its IMPLND
    segments, grid 2 its RCHRES reaches, each in the order HSPF runs them; ``object_ids(grid)`` gives their numbers.
    Grid 3, if the UCI has any, is the reach inflows it reads from a WDM file, one point per EXT SOURCES entry
    (``object_ids`` gives each one's reach, ``boundaries()`` its dataset): ``boundary_water__volume_flow_rate`` is
    NaN while an entry gives its dataset's values, and a value set holds from the next update until set again (NaN
    gives the dataset back). The next grid, if the UCI has any, is the reach outflow demands that can be set, one
    point per demand (``demands()``): ``channel_water__diversion_demand_volume_flow_rate`` is set the same way, and
    ``channel_water__diversion_volume_flow_rate`` is what each took. The next, if the UCI has any, is the PERLND
    lateral inflows it reads from a WDM file, one point per EXT SOURCES entry (``laterals()``):
    ``boundary_water__volume_flux`` is set the same way.
    States are values at the pause; fluxes are means over HSPF's last time step before it (a reach's outflow rate at
    that step's end, HSPF's RO, has a name of its own), or with ``fluxes = "update"`` in the configuration, means
    over the whole update: HSPF then pauses at each of its own steps and the wrapper sums each flux over the update's
    steps. Fluxes are NaN at time 0. HSPF's internal units become SI (RCHRES by its UUNITS). The meteorological inputs
    each operation read over the step (precipitation, potential ET, air temperature, dewpoint, wind, solar radiation,
    a reach's cloud cover) are outputs, averaged as fluxes are and NaN where the operation doesn't read them.
    """

    def __init__(self):
        self._engine: Engine | None = None
        self._vars: dict[str, _Var] = {}
        self._grids: list[list[Operation]] = []
        self._pending: dict[str, np.ndarray] = {}
        self._points: dict[str, list[Boundary]] = {}  # the inflows and demands that can be set, by variable
        self._stale = False
        self._raw: np.ndarray | None = None  # the OSV words the variables read, at this pause (Engine.gather)
        self._at_start = False
        self._decoded: set[str] = set()  # variables decoded from _raw
        self._held: set[str] = set()  # variables someone holds a get_value_ptr array of
        self._sums: np.ndarray | None = None  # fluxes = "update": each summed flux's mean over the last update
        self._sum_steps = 0  # and how many HSPF steps that update had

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
        self._fluxes = cfg.get("fluxes", "step")
        if self._fluxes not in FLUX_MODES:
            raise ValueError(f"fluxes = {self._fluxes!r}: give \"step\" (a flux is a mean over HSPF's last step) or "
                             "\"update\" (a mean over the whole update)")

        info = read_uci(uci)
        if info["outside"]:
            raise ValueError(f"{uci.name} lists operations outside INGRP ... END INGRP; HSPF runs each in an ingroup "
                             "of its own, so they cannot be paused together. Put the operations in one INGRP block")
        if info["ingroups"] != 1:
            raise ValueError(f"{uci.name} has {info['ingroups']} ingroups; hspf-bmi runs a UCI with exactly one "
                             "(HSPF runs ingroups one after another over the whole run, so they cannot be paused "
                             "together)")
        if info["dss"] and build_has_dss(hspf) is False:
            raise HspfError(f"{uci.name} names HEC-DSS files ({', '.join(info['dss'])}), and the HSPF build at "
                            f"{hspf.parent.parent} has no HEC-DSS (its BUILD.txt says why): `HSPFBMI_DSS=1 hspf-bmi build` "
                            "builds it, or stops with the compiler's error (docs/hecdss.md)")
        indelt = info["indelt"][0]
        if self._step <= 0 or (self._step / 60) % indelt:
            raise ValueError(f"time_step {self._step:g} s is not a whole number of the ingroup's INDELT "
                             f"({indelt} min)")
        self._start, self._end, self._indelt = info["start"], info["end"], indelt
        # HSPF's window: the update, or with fluxes = "update" each of HSPF's own steps, so that each step's fluxes
        # can be read and summed over the update
        self._window = indelt if self._fluxes == "update" else int(self._step // 60)
        self._uci, self._hspf, self._msg = uci, hspf, msg
        self._run_dir_asked = (here / cfg.get("run_dir", f"runs/{uci.stem.lower()}")).resolve()
        # the files the run starts from, by size and time, before HSPF runs: save_state and load_state check them
        self._files = _stats(_model_files(uci.parent, self._run_dir_asked, msg))
        self._digest: dict[str, str] | None = None
        self._build: str | None = None  # the HSPF program's SHA-256

        self._osv = _osvmap(hspf)
        engine, first = self._launch()
        self._engine = engine
        try:
            if first:
                warnings.warn(f"{uci.name}: the run's first WDM read, {first[0]} dataset {first[1]}, starts before "
                              "the dataset's data and has a longer step than the run's. HSPF's WDM library places "
                              "that read's values early (docs/upstream-issue-wtgtvl-first-read.md): unbroken, its "
                              "first 500; stepped, the first window's, so this run differs from HSPF's unbroken run. "
                              "Start the run a step later, or extend the dataset back a step", HspfWarning,
                              stacklevel=2)
            self._define()
        except BaseException:  # a warning made an error, or a build that doesn't fit: leave nothing running
            self._closer()
            self._engine = None
            raise
        self._stale, self._held = True, set()

    def _launch(self) -> tuple[Engine, tuple[str, int] | None]:
        """HSPF started in a fresh copy of the model's folder and checked at the run's start, before it computes
        anything (initialize, and load_state for a run that has gone on). Returns the engine and the WDM read
        first_wdm_read_misplaced finds, if any."""
        run_dir = self._make_run_dir(self._run_dir_asked, self._uci.parent)
        if not (run_dir / "hspfmsg.wdm").exists():
            shutil.copy2(self._msg, run_dir / "hspfmsg.wdm")
        self._run_dir = run_dir
        engine = Engine(self._hspf, run_dir, self._uci.name, self._window)
        try:
            if engine.delt != self._indelt:
                raise HspfError(f"HSPF reports a {engine.delt}-minute step; the UCI says {self._indelt}")
            if engine.pause.time != self._start:
                raise HspfError(f"HSPF's first pause is at {engine.pause.time}, not START {self._start}")
            split = ihm_split_by_windows(engine, self._osv, engine.dump(), self._window * 60.0, self._start)
            if split:
                how = ("fluxes = \"update\" pauses HSPF at each of its steps, which end inside a day; use fluxes = "
                       "\"step\" with a time_step of whole days, with START at midnight"
                       if self._fluxes == "update" else
                       "Use a time_step of whole days, with START at midnight")
                raise ValueError(f"PERLND {', '.join(map(str, split))} use HSPF's IHM lower-zone ET (VLE 2 or 3), "
                                 "whose daily ratio HSPF keeps outside each segment's state: windows that end inside "
                                 "a day would let another PERLND's ratio reach them "
                                 f"(docs/upstream-issue-etlzon-lzrat.md). {how}")
            first = first_wdm_read_misplaced(engine)
        except BaseException:
            engine.kill()
            raise
        _IN_USE.add(run_dir)
        # an instance dropped without finalize() stops its HSPF and frees its folder
        self._closer = weakref.finalize(self, _abandon, engine, run_dir)
        return engine, first

    def _stop(self) -> None:
        """Stop HSPF where it is, without letting it finish its run, and free its folder."""
        self._closer.detach()
        self._engine.kill()
        self._engine = None
        _IN_USE.discard(self._run_dir)

    @staticmethod
    def _make_run_dir(run_dir: Path, model: Path) -> Path:
        """A fresh copy of the model's folder for HSPF to run in. A folder hspf-bmi made before is emptied and used
        again unless a live instance in this process runs there, when a sibling (run-2, run-3, ...) is used instead;
        any other existing folder is refused. The copy leaves out the run folder itself and any other folder
        hspf-bmi made, run folder or saved state, so a run folder inside the model's folder is not copied into itself
        and a state saved there is not copied with the model."""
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
            return [n for n in names if (Path(folder) / n).resolve() == run_dir or _made_by_hspf_bmi(Path(folder) / n)]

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
            factor = np.array([_factor(spec.kind, int(state[op][uu - 1]), self._engine.delt) for op in members])
            if spec.pick is not None:
                self._vars[spec.name] = self._input_var(spec, g, members, factor, state)
                continue
            flags = [words[FLAGS[spec.flag_section]]["word"]] + ([words[spec.option]["word"]] if spec.option else [])
            # a section is on when its flag is above 0, as HSPF tests OXFG and NUTFG, which are 2 for their low-water
            # option (HRCH.FOR, HRCHOXR.FOR); an option flag sits inside its section's part of the OSV, so it is read
            # only if the section is on
            active = np.array([all(f <= len(state[op]) and state[op][f - 1] > 0 for f in flags) for op in members])
            info = words[spec.word]
            double = info["type"] == "DOUBLE PRECISION"
            w, k = _word(spec, info) - 1, 2 if double else spec.layers
            if any(a and w + k > len(state[op]) for op, a in zip(members, active)):
                raise HspfError(f"{spec.name}: {spec.word} is past the OSV of an operation whose section is on")
            starts = self._engine.starts
            idx = np.array([[starts[op] + w + j if a else 0 for j in range(k)] for op, a in zip(members, active)],
                           dtype=np.intp)
            self._vars[spec.name] = _Var(spec, g, np.full(len(members), np.nan), members, factor, active, idx, double)
        # an inflow is HSPF's volume per interval (BOUNDARY's kind); a demand, OUTDGT, is a rate, ft3/s or m3/s; a
        # lateral inflow is a depth per interval, inches in both unit systems
        self._points = {}
        for spec, points in ((BOUNDARY, find_boundaries(self._engine)),
                             (DEMAND, find_demands(self._engine, self._osv, state)),
                             (LATERAL, find_laterals(self._engine))):
            if not points:
                continue
            uu = self._osv[spec.optype]["UUNITS"]["word"]
            reaches = [b.reach for b in points]
            self._grids.append(reaches)
            g, n = len(self._grids) - 1, len(reaches)
            factor = np.array([_factor(spec.kind, int(state[r][uu - 1]), self._engine.delt) for r in reaches])
            self._vars[spec.name] = _Var(spec, g, np.full(n, np.nan), reaches, factor, np.ones(n, bool))
            self._points[spec.name] = points
            if spec is DEMAND:  # what each demand took: its exit's OVOL
                ovol, starts = self._osv["RCHRES"]["OVOL"]["word"] - 1, self._engine.starts
                idx = np.array([[starts[b.reach] + ovol + b.exit - 1] for b in points], dtype=np.intp)
                factor = np.array([_factor(DIVERSION.kind, int(state[r][uu - 1]), self._engine.delt)
                                   for r in reaches])
                self._vars[DIVERSION.name] = _Var(DIVERSION, g, np.full(n, np.nan), reaches, factor,
                                                  np.ones(n, bool), idx)
        # HSPF gives only the words the variables read, each once, rather than its whole OSV: for a large model the
        # OSV is tens of MB and the variables' words tens of kB. Each variable's rows then index those words; a row
        # whose section is off points at the first word, and reads NaN
        read = [v for v in self._vars.values() if v.idx is not None]
        flat = np.unique(np.concatenate([v.idx[v.active].ravel() for v in read] + [np.array([next(iter(
            self._engine.starts.values()))], dtype=np.intp)]))
        self._engine.want(flat)
        self._flat = flat
        for v in read:
            v.idx = np.where(v.active[:, None], np.searchsorted(flat, v.idx), 0)
        # fluxes = "update": every summed flux's words in one array, a row per operation padded to LAYERS words, so
        # one step's values come from one gather in a few array operations; each variable is a slice of the rows
        self._summed: dict[str, slice] = {}
        rows, mask, factor, offset, n = [], [], [], [], 0
        for v in read:
            if v.spec.kind in SUMMED:
                k = v.idx.shape[1]
                rows.append(np.pad(v.idx, ((0, 0), (0, LAYERS - k))))
                mask.append(np.pad(np.repeat(v.active[:, None], k, axis=1), ((0, 0), (0, LAYERS - k))))
                factor.append(v.factor)
                offset.append(np.full(len(v.ops), v.offset))
                self._summed[v.spec.name] = slice(n, n + len(v.ops))
                n += len(v.ops)
        self._sum_idx = np.concatenate(rows) if rows else np.zeros((0, LAYERS), np.intp)
        self._sum_mask = np.concatenate(mask) if mask else np.zeros((0, LAYERS), bool)
        self._sum_factor = np.concatenate(factor) if factor else np.zeros(0)
        self._sum_offset = np.concatenate(offset) if offset else np.zeros(0)

    def _input_var(self, spec: Spec, g: int, members: list[Operation], factor: np.ndarray, state: dict) -> _Var:
        """A meteorological input: its word in each operation, from the operation's flags and pointers (spec.pick),
        inactive where the operation doesn't read it. A flag or pointer past an operation's OSV is 0 (a section
        that is off can leave its part out)."""
        words, starts = self._osv[spec.optype], self._engine.starts

        def getter(op):
            return lambda n: int(state[op][words[n]["word"] - 1]) if words[n]["word"] <= len(state[op]) else 0

        chosen = [spec.pick(getter(op)) for op in members]
        if any(w is not None and words[w]["word"] > len(state[op]) for op, w in zip(members, chosen)):
            raise HspfError(f"{spec.name}: its word is past the OSV of an operation that reads it")
        idx = np.array([[starts[op] + words[w]["word"] - 1 if w else 0] for op, w in zip(members, chosen)],
                       dtype=np.intp)
        active = np.array([w is not None for w in chosen])
        return _Var(spec, g, np.full(len(members), np.nan), members, factor, active, idx, offset=_offset(spec.kind),
                    words=chosen)

    def boundaries(self) -> list[dict]:
        """The reach inflows that can be set (grid 3), in the order of their values: each one's reach and the WDM
        dataset its EXT SOURCES entry reads."""
        return [{"reach": b.reach.optno, "volume": b.volume, "dataset": b.dataset, "member": b.member}
                for b in self._points.get(BOUNDARY.name, [])]

    def demands(self) -> list[dict]:
        """The reach outflow demands that can be set (the grid of ``channel_water__diversion_demand_volume_flow_rate``),
        in the order of their values: each one's reach, the exit whose demand it is, its OUTDGT subscript, and the
        WDM dataset its EXT SOURCES entry reads (None where HSPF keeps the demand in the reach's state)."""
        return [{"reach": b.reach.optno, "exit": b.exit, "outdgt": b.outdgt, "volume": b.volume or None,
                 "dataset": b.dataset or None, "member": b.member or None} for b in self._points.get(DEMAND.name, [])]

    def laterals(self) -> list[dict]:
        """The PERLND lateral inflows that can be set (the grid of ``boundary_water__volume_flux``), in the order of
        their values: each one's segment, the member it gives (SURLI, UZLI, IFWLI, LZLI or AGWLI) and the WDM dataset
        its EXT SOURCES entry reads."""
        return [{"perlnd": b.reach.optno, "into": b.into, "volume": b.volume, "dataset": b.dataset,
                 "member": b.member} for b in self._points.get(LATERAL.name, [])]

    def _fresh(self) -> None:
        """Dump HSPF's state if it has run since the last dump. Dumping is put off until a value is asked for, so a
        run nobody reads between pauses writes no state dumps; each variable is decoded only when it is asked for."""
        if self._stale:
            self._raw = self._engine.gather()
            self._at_start = self._engine.pause.time == self._start
            self._decoded.clear()
            self._stale = False

    def _value(self, var: _Var) -> np.ndarray:
        """A variable's values at this pause, as HSPF has them (values set since are in _pending)."""
        if var.spec.name in self._points:  # set by the caller; nothing is dumped
            return var.value
        self._fresh()
        if var.spec.name not in self._decoded:
            self._decode(var)
            self._decoded.add(var.spec.name)
        return var.value

    def _decode(self, var: _Var) -> None:
        """A variable's values from the dump, in SI, into var.value in place (get_value_ptr's arrays are views of
        it). A layered store's words are summed. NaN where its section is off; for HSPF's undefined value, -1.0E30,
        which it gives an outflow temperature or concentration over an interval with no outflow (HPERGAS.FOR,
        HIMPGAS.FOR); and for a flux at time 0, before HSPF has computed a step."""
        if self._at_start and var.spec.kind in FLUXES:
            var.value[:] = np.nan
            return
        if self._fluxes == "update" and var.spec.name in self._summed:
            var.value[:] = self._sums[self._summed[var.spec.name]]
            var.value[~var.active] = np.nan
            return
        words = self._raw[var.idx]
        if var.double:
            native = words.view("<f8")[:, 0]
            undef = native <= UNDEF
        else:
            f = words.view("<f4").astype(np.float64)
            undef = (f <= UNDEF).any(axis=1)
            native = f.sum(axis=1)
        var.value[:] = native * var.factor + var.offset
        var.value[undef | ~var.active] = np.nan

    def _write(self) -> None:
        """Set values into HSPF's OSV before it goes on. Only values that changed since the pause are written, so
        setting a value back to what get_value gave leaves HSPF's state bit for bit as it was."""
        for name, new in self._pending.items():
            var = self._vars[name]
            if name in self._points:
                self._write_boundaries(var, new, self._points[name])
                continue
            info = self._osv[var.spec.optype][var.spec.word]
            old = self._value(var)
            for i, op in enumerate(var.ops):
                if not np.isfinite(new[i]) or new[i] == old[i]:
                    continue
                native = new[i] / var.factor[i]
                w = _word(var.spec, info)
                if info["type"] == "DOUBLE PRECISION":
                    lo, hi = np.array([native], "<f8").view("<i4")
                    words = [(w, int(lo)), (w + 1, int(hi))]
                else:
                    words = [(w, int(np.array([native], "<f4").view("<i4")[0]))]
                for word, bits in words:
                    self._engine.set_word(*op.address(word), bits)
        self._pending.clear()

    def _write_boundaries(self, var: _Var, new: np.ndarray, points: list[Boundary]) -> None:
        """Set reach inflows, demands and lateral inflows. Through a time series instruction, which HSPF reads again
        at the next inspan: A = 0 and B = the value in HSPF's units (an inflow's volume per interval, a demand's rate,
        a lateral inflow's depth per interval), with the transform switched on (LTRNFG), or the words HSPF built, for
        NaN. A demand HSPF keeps in the reach's state:
        OUTDGT(k), or the value HYDR-INIT gave it, for NaN."""
        for i, b in enumerate(points):
            old, v = var.value[i], new[i]
            if old == v or (np.isnan(old) and np.isnan(v)):
                continue
            if b.key:
                words = b.original if np.isnan(v) else (1, _f4_bits(0.0), _f4_bits(v / var.factor[i]))
                for word, bits in zip((TS_LTRNFG, TS_A, TS_B), words):
                    self._engine.set_instruction_word(b.key, word, bits)
            else:
                rec, off = self._engine.addresses(np.array([b.word]))[0]
                self._engine.set_word(int(rec), int(off), b.original[0] if np.isnan(v) else _f4_bits(v / var.factor[i]))
            var.value[i] = v

    # ---- running

    def update(self) -> None:
        self._check_open()
        if self._engine.done:
            raise RuntimeError("the run is at its end")
        self._write()
        if self._fluxes == "update":
            self._run_summed(round(self._step / (60 * self._indelt)))
        else:
            self._engine.go()
            self._stale = True
        for name in self._held:  # someone holds a get_value_ptr array: keep it current
            self._value(self._vars[name])

    def _run_summed(self, steps: int) -> None:
        """fluxes = "update": run up to ``steps`` of HSPF's steps (fewer where the run ends first), pausing at each,
        and keep each summed flux's mean over them. At each pause the flux words are read (one gather) and turned
        into SI as get_value turns them (_decode), and added up in float64 in step order, so the mean is the sum of
        the values a run stepped every HSPF step would read, divided by the number of steps. The last gather is
        this pause's, which every other variable is read from."""
        total = np.zeros(len(self._sum_factor))
        undef = np.zeros(len(self._sum_factor), bool)
        k = 0
        while k < steps and not self._engine.done:
            self._engine.go()
            k += 1
            self._raw = self._engine.gather()
            f = self._raw[self._sum_idx].view("<f4").astype(np.float64)
            f[~self._sum_mask] = 0.0
            undef |= (f <= UNDEF).any(axis=1)
            total += f.sum(axis=1) * self._sum_factor + self._sum_offset
        total[undef] = np.nan
        self._sums, self._sum_steps = total / k, k
        self._at_start = False
        self._decoded.clear()
        self._stale = False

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

    # ---- state: not part of BMI 2.0; the names follow the CSDMS proposal for get_state/set_state (bmi PR #112)

    def save_state(self, path: str | os.PathLike) -> Path:
        """Save the run's state at this pause to the folder ``path``; ``load_state`` carries on from it.

        HSPF keeps its state in COMMON blocks and in the local variables of its routines, which keep their values
        between calls, so the state is saved as the run that reached it: the words written into HSPF's memory at
        each pause, by pause. With the same model files, time step and HSPF build they repeat the run exactly
        (docs/state.md). The folder holds ``state.json`` (the model's files and the build by SHA-256, the time step,
        the pause, and values set since the pause) and ``written.bin`` (the words). The run saved carries on
        unchanged. Works on every platform.
        """
        from . import __version__

        self._check_open()
        out = Path(path).resolve()
        if out.exists():
            raise FileExistsError(f"{out} already exists")
        written = self._engine.written()
        state = {
            "format": STATE_FORMAT,
            "hspf_bmi": __version__,
            "hspf": self._build_digest(),
            "uci": self._uci.name,
            "files": self._model_digest(),
            "time_step": self._step,
            "start": self._start.isoformat(),
            "pause": self._engine.pauses,
            "time": self.get_current_time(),
            "done": self._engine.done,
            "words": len(written),
            "written": hashlib.sha256(written.tobytes()).hexdigest(),
            "pending": {name: _hex(v) for name, v in self._pending.items()},
            "inflows": _hex(self._vars[BOUNDARY.name].value) if BOUNDARY.name in self._vars else [],
            "demands": _hex(self._vars[DEMAND.name].value) if DEMAND.name in self._vars else [],
            "laterals": _hex(self._vars[LATERAL.name].value) if LATERAL.name in self._vars else [],
            "fluxes": self._fluxes,
            "steps": self._sum_steps if self._fluxes == "update" else 0,
        }
        out.mkdir(parents=True)
        written.tofile(out / "written.bin")
        (out / "state.json").write_text(json.dumps(state, indent=1) + "\n")
        return out

    def load_state(self, path: str | os.PathLike) -> None:
        """Replace this model's run with the state saved in the folder ``path`` (save_state).

        The model must be initialized from the same files (the UCI's folder, and HSPF's message file), with the same
        time step and HSPF build, as the run that was saved; any other state is refused before the run is touched.
        HSPF then runs from START to the saved pause in the same windows, with the saved words written at the pauses
        they were written at and no other pause, so it writes its files up to there as the saved run did and carries
        on exactly as the saved run would have. That takes HSPF's own run time from START to the saved pause
        (docs/state.md). If HSPF fails while it repeats the run, the model is left finalized: the run it replaced is
        gone by then.
        """
        self._check_open()
        src = Path(path).resolve()
        state, written = self._read_state(src)
        engine = self._engine
        if engine.pauses or len(engine.written()):  # this run has gone on: start it again
            ops = engine.operations
            self._stop()
            engine, _ = self._launch()
            self._engine = engine
            try:
                if engine.operations != ops:
                    raise HspfError("HSPF started again with other operations")
                engine.want(self._flat)
            except BaseException:
                self._stop()
                raise
        try:
            # fluxes = "update": the last update's means are sums over its steps, so its steps are run again with
            # each one read, as update() ran them
            steps = state["steps"] if self._fluxes == "update" else 0
            engine.replay(written, state["pause"] - steps)
            self._stale = True
            if steps:
                self._run_summed(steps)
            if self.get_current_time() != state["time"] or engine.done != state["done"]:
                raise HspfError(f"the replayed run paused at {self.get_current_time():g} s, not at the saved "
                                f"{state['time']:g} s")
        except BaseException:
            self._stop()
            raise
        self._pending = {name: np.array([float.fromhex(x) for x in v]) for name, v in state["pending"].items()}
        for spec, key in ((BOUNDARY, "inflows"), (DEMAND, "demands"), (LATERAL, "laterals")):
            if spec.name in self._vars:
                self._vars[spec.name].value[:] = [float.fromhex(x) for x in state[key]]
        for name in self._held:  # someone holds a get_value_ptr array: keep it current
            self._value(self._vars[name])

    def _read_state(self, src: Path) -> tuple[dict, np.ndarray]:
        """A saved state, checked against this model: refused unless it was saved from the same files, time step
        and HSPF build."""
        try:
            state = json.loads((src / "state.json").read_text())
            if not isinstance(state, dict) or state.get("format") != STATE_FORMAT:
                raise ValueError(f"no {STATE_FORMAT!r}")
            missing = [k for k in STATE_KEYS if k not in state]
            if missing:
                raise ValueError(f"state.json has no {', '.join(missing)}")
            written = np.fromfile(src / "written.bin", dtype="<i4")
        except (OSError, ValueError) as e:
            raise ValueError(f"{src} is not an hspf-bmi state: {e}") from None
        if written.size != 5 * state["words"] or hashlib.sha256(written.tobytes()).hexdigest() != state["written"]:
            raise ValueError(f"{src}: written.bin is not the one saved with its state.json")
        if state["hspf"] != self._build_digest():
            raise ValueError(f"{src} was saved by another HSPF build (SHA-256 {state['hspf'][:12]}..., this one "
                             f"{self._build_digest()[:12]}...): a run is repeated exactly only by the same program")
        if state["uci"] != self._uci.name:
            raise ValueError(f"{src} is a state of {state['uci']}, not {self._uci.name}")
        files = self._model_digest()
        if state["files"] != files:
            differ = sorted(n for n in set(files) | set(state["files"]) if files.get(n) != state["files"].get(n))
            raise ValueError(f"{src} was saved from other model files: {', '.join(differ[:6])}"
                             f"{' ...' if len(differ) > 6 else ''} differ from this model's")
        if state["time_step"] != self._step:
            raise ValueError(f"{src} was saved with a time_step of {state['time_step']:g} s, not "
                             f"{self._step:g} s: HSPF's windows must be the same to repeat its run")
        if datetime.fromisoformat(state["start"]) != self._start:
            raise ValueError(f"{src} starts at {state['start']}, not {self._start.isoformat()}")
        # hspf-bmi 0.5.0 and before had no fluxes setting: a state they saved is one with fluxes = "step"
        state.setdefault("fluxes", "step")
        state.setdefault("steps", 0)
        if state["fluxes"] != self._fluxes:
            raise ValueError(f"{src} was saved with fluxes = {state['fluxes']!r}, not {self._fluxes!r}: HSPF's "
                             "windows must be the same to repeat its run")
        # hspf-bmi 0.3.0 found no demands and saved none: a state it saved holds each as the UCI gives it
        n = {spec.name: len(self._points.get(spec.name, [])) for spec in (BOUNDARY, DEMAND, LATERAL)}
        state.setdefault("demands", _hex(np.full(n[DEMAND.name], np.nan)))
        # and hspf-bmi 0.4.0 none of the lateral inflows: each as the UCI gives it
        state.setdefault("laterals", _hex(np.full(n[LATERAL.name], np.nan)))
        for spec, key, what in ((BOUNDARY, "inflows", "reach inflows"), (DEMAND, "demands", "reach outflow demands"),
                                (LATERAL, "laterals", "lateral inflows")):
            if len(state[key]) != n[spec.name]:
                raise ValueError(f"{src} holds {len(state[key])} {what} that can be set, and this model has "
                                 f"{n[spec.name]}: it was saved by hspf-bmi {state.get('hspf_bmi')}, which found "
                                 "other ones")
        return state, written.reshape(-1, 5)

    def get_state(self) -> bytes:
        """The model's whole state as bytes (a gzipped tar of a save_state folder)."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = self.save_state(Path(tmp) / "state")
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                tar.add(folder, arcname="state")
            return buf.getvalue()

    def set_state(self, state: bytes) -> None:
        """Replace this model's run with a state from get_state (as load_state). Only the tar's two files are read,
        each into a folder of its own making, so nothing else in it is written anywhere."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "state"
            folder.mkdir()
            try:
                with tarfile.open(fileobj=io.BytesIO(state), mode="r:gz") as tar:
                    for name in ("state.json", "written.bin"):
                        f = tar.extractfile(f"state/{name}")
                        if f is None:
                            raise KeyError(f"state/{name} is not a file")
                        (folder / name).write_bytes(f.read())
            except (tarfile.TarError, KeyError, OSError, EOFError, zlib.error) as e:
                raise ValueError(f"the bytes are not an hspf-bmi state (get_state): {e}") from None
            self.load_state(folder)

    def _build_digest(self) -> str:
        if self._build is None:
            self._build = _sha256(self._hspf)
        return self._build

    def _model_digest(self) -> dict[str, str]:
        """SHA-256 of each file the run started from, by its path in the run folder. Refused if any has changed
        since initialize, when HSPF copied them: the run could not be repeated from them."""
        files = _model_files(self._uci.parent, self._run_dir_asked, self._msg)
        now = _stats(files)
        if now != self._files:
            changed = sorted(n for n in set(now) | set(self._files) if now.get(n) != self._files.get(n))
            raise ValueError(f"the model's files have changed since initialize ({', '.join(changed[:6])}"
                             f"{' ...' if len(changed) > 6 else ''}): its run can't be saved or loaded")
        if self._digest is None:
            self._digest = {name: _sha256(p) for name, p in files.items()}
        return self._digest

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
        return self._pending.get(name, self._value(var))

    def get_value_ptr(self, name: str) -> np.ndarray:
        """A read-only array that holds the variable's values at each pause. HSPF's state lives in its own process,
        so writing through a pointer could not reach it: set values with set_value."""
        var = self._var(name)
        self._held.add(name)
        view = self._value(var).view()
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
        inds, src = np.asarray(inds).ravel(), np.asarray(src, dtype=float).ravel()
        if len(inds) != len(src):
            raise ValueError(f"{name}: {len(inds)} indices and {len(src)} values")
        n = var.value.size
        if len(inds) and (not np.issubdtype(inds.dtype, np.integer) or inds.min() < 0 or inds.max() >= n):
            raise IndexError(f"{name}: indices must be whole numbers from 0 to {n - 1}")
        if len(np.unique(inds)) != len(inds):
            raise IndexError(f"{name}: an index is given more than once")
        # NaN has a meaning (below); an infinity, or a value HSPF's REAL can't hold in HSPF's own units, has none
        real = var.spec.name in self._points or self._osv[var.spec.optype][var.spec.word]["type"] != "DOUBLE PRECISION"
        given = ~np.isnan(src)
        native = np.abs(src[given] / var.factor[inds][given])
        if np.isinf(src).any() or (real and np.any(native > F4_MAX)):
            raise ValueError(f"{name}: values must be finite, and within HSPF's single precision in its own units")
        if var.spec is BOUNDARY and np.any(src < 0):
            raise ValueError(f"{name} cannot be negative: HSPF does not limit what an inflow takes out of a reach")
        if var.spec is DEMAND and np.any(src < 0):
            raise ValueError(f"{name} cannot be negative: a demand takes water out of its reach")
        if var.spec is LATERAL and np.any(src < 0):
            raise ValueError(f"{name} cannot be negative: HSPF does not limit what a lateral inflow takes out of a "
                             "store")
        # NaN, the value read there, is accepted where the section is off, and writes nothing
        off = [var.ops[i].optno for i, a, v in zip(inds, var.active[inds], src) if not a and not np.isnan(v)]
        if off:
            raise ValueError(f"{name}: its section is off for {var.spec.optype} {off}")
        new = self._pending.get(name, self._value(var)).copy()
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
