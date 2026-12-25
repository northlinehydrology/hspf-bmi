"""Water balances through the BMI: over each of HSPF's steps, every PERLND's, IMPLND's and reach's stores change by
what its fluxes say, read with an update as long as HSPF's step (TEST10, hourly)."""

from __future__ import annotations

import numpy as np

from hspf_bmi import HspfBmi

PERLND_STORES = ["land_vegetation_canopy_water__depth", "land~pervious_surface_water__depth",
                 "soil_layer~upper_water__depth", "soil_interflow_water__depth", "soil_layer~lower_water__depth",
                 "groundwater_layer~active_water__depth"]
PERLND_IN = ["land~pervious_surface_water__rain-and-snowmelt_volume_flux"]
PERLND_OUT = ["land~pervious_water~outgoing__volume_flux", "groundwater_layer~inactive_water~incoming__volume_flux",
              "land~pervious_water__evapotranspiration_volume_flux"]
IMPLND_STORES = ["land~impervious_surface_retention_water__depth", "land~impervious_surface_water__depth"]
IMPLND_IN = ["land~impervious_surface_water__rain-and-snowmelt_volume_flux"]
IMPLND_OUT = ["land~impervious_surface_water__runoff_volume_flux", "land~impervious_surface_water__evaporation_volume_flux"]
RCHRES_STORES = ["channel_water__volume"]
RCHRES_IN = ["channel_entrance_water_x-section__volume_flow_rate", "channel_water__precipitation_volume_flow_rate"]
RCHRES_OUT = ["channel_exit_water_x-section__volume_flow_rate", "channel_water__evaporation_volume_flow_rate"]
BALANCES = {"PERLND": (PERLND_STORES, PERLND_IN, PERLND_OUT), "IMPLND": (IMPLND_STORES, IMPLND_IN, IMPLND_OUT),
            "RCHRES": (RCHRES_STORES, RCHRES_IN, RCHRES_OUT)}
STEPS = 24 * 120  # hourly through January to April 1976: snow, rain and dry spells


def _get(m, name):
    return m.get_value(name, np.empty(m.get_grid_size(m.get_var_grid(name))))


def test_stores_change_by_their_fluxes(config):
    m = HspfBmi()
    m.initialize(str(config(time_step=3600)))
    try:
        dt = m.get_time_step()
        present = {k: v for k, v in BALANCES.items() if v[0][0] in m.get_output_var_names()}
        assert set(present) == {"PERLND", "IMPLND", "RCHRES"}
        before = {k: sum(_get(m, s) for s in v[0]) for k, v in present.items()}
        worst = {k: 0.0 for k in present}
        for _ in range(STEPS):
            m.update()
            for k, (stores, ins, outs) in present.items():
                after = sum(_get(m, s) for s in stores)
                flux = [_get(m, f) * dt for f in ins] + [-_get(m, f) * dt for f in outs]
                residual = after - before[k] - sum(flux)
                # single precision: HSPF keeps land stores and every flux as REAL
                scale = np.abs(after) + np.abs(before[k]) + sum(np.abs(f) for f in flux)
                worst[k] = max(worst[k], float(np.max(np.abs(residual) / np.maximum(scale, 1e-30))))
                before[k] = after
        assert all(w < 1e-6 for w in worst.values()), worst
    finally:
        m.finalize()


# each PWATER store and what HSPF says moved into and out of it (TEST10 has no lateral inflows or irrigation)
N = {"AGWS": "groundwater_layer~active_water__depth", "LZS": "soil_layer~lower_water__depth",
     "UZS": "soil_layer~upper_water__depth", "IFWS": "soil_interflow_water__depth",
     "AGWI": "groundwater_layer~active_water~incoming__volume_flux",
     "AGWO": "groundwater_layer~active_water~outgoing__volume_flux",
     "BASET": "groundwater_layer~active_water~outgoing__evapotranspiration_volume_flux",
     "AGWET": "groundwater_layer~active_water__evapotranspiration_volume_flux",
     "IGWI": "groundwater_layer~inactive_water~incoming__volume_flux",
     "LZI": "soil_layer~lower_water~incoming__volume_flux",
     "LZET": "soil_layer~lower_water__evapotranspiration_volume_flux",
     "UZI": "soil_layer~upper_water~incoming__volume_flux",
     "UZET": "soil_layer~upper_water__evapotranspiration_volume_flux",
     "PERC": "soil_layer~upper_water__percolation_volume_flux", "INFIL": "soil_surface_water__infiltration_volume_flux",
     "IFWI": "soil_interflow_water~incoming__volume_flux", "IFWO": "soil_interflow_water~outgoing__volume_flux",
     "CEPE": "land_vegetation_canopy_water__evaporation_volume_flux",
     "SURET": "land~pervious_surface_water__evaporation_volume_flux",
     "TAET": "land~pervious_water__evapotranspiration_volume_flux"}
# the upper zone and interflow storage close as a pair: where interflow storage and its inflow come to under 2e-5
# inches, HSPF's INTFLW empties them into the upper zone, and that move is not one of its fluxes
STORES = {"AGWS": (["AGWI"], ["AGWO", "BASET", "AGWET"]), "LZS": (["LZI"], ["LZET"]),
          "UZS+IFWS": (["UZI", "IFWI"], ["PERC", "UZET", "IFWO"])}


def test_each_pervious_store_changes_by_its_own_fluxes(config):
    m = HspfBmi()
    m.initialize(str(config(time_step=3600)))
    try:
        dt = m.get_time_step()
        def store(s):
            return sum(_get(m, N[k]) for k in s.split("+"))

        before = {s: store(s) for s in STORES}
        worst = {k: 0.0 for k in [*STORES, "TAET", "GWI"]}
        # the terms that move water on TEST10 in these months (its BASET and SURET are zero throughout)
        moved = {k: 0.0 for k in ("AGWI", "PERC", "LZET", "AGWET", "UZET", "CEPE", "INFIL", "IFWI", "LZI")}

        def share(residual, terms):
            scale = sum(np.abs(x) for x in terms)
            return float(np.max(np.abs(residual) / np.maximum(scale, 1e-30)))

        for _ in range(STEPS):
            m.update()
            v = {k: _get(m, n) * dt for k, n in N.items() if not k.endswith("S")}
            v.update({s: store(s) for s in STORES})
            for s, (ins, outs) in STORES.items():
                terms = [v[s], before[s], *(v[f] for f in ins + outs)]
                worst[s] = max(worst[s], share(v[s] - before[s] - sum(v[f] for f in ins) + sum(v[f] for f in outs),
                                               terms))
                before[s] = v[s]
            parts = [v[k] for k in ("CEPE", "SURET", "UZET", "LZET", "AGWET", "BASET")]
            worst["TAET"] = max(worst["TAET"], share(v["TAET"] - sum(parts), [v["TAET"], *parts]))
            gwi = v["PERC"] + v["INFIL"] - v["LZI"]   # HSPF's GWI, split by DEEPFR where it is above zero
            split = np.where(gwi > 0, v["AGWI"] + v["IGWI"] - gwi, v["AGWI"] + v["IGWI"])
            worst["GWI"] = max(worst["GWI"], share(split, [v["AGWI"], v["IGWI"], v["PERC"], v["INFIL"], v["LZI"]]))
            for k in moved:
                moved[k] += float(np.sum(v[k]))
        assert all(w < 1e-6 for w in worst.values()), worst
        assert all(x > 0 for x in moved.values()), {k: x for k, x in moved.items() if x <= 0}
    finally:
        m.finalize()
