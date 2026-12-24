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
