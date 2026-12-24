# Standard names

hspf-bmi names its variables by the CSDMS Standard Names rules
([csdms.colorado.edu/wiki/CSDMS_Standard_Names](https://csdms.colorado.edu/wiki/CSDMS_Standard_Names)): an object
part, `__`, then a quantity part. Units are never in a name. The registry of names
([csdms/standard_names_registry](https://github.com/csdms/standard_names_registry)) was last changed on 2016-08-03,
so most names here are new: built by the rules, not on the registry. Three of the 28 are on it.

The table lists every name the wrapper can return. A model has a PERLND variable only if its ingroup has a PERLND
operation, and likewise for IMPLND and RCHRES; it has `boundary_water__volume_flow_rate` only if its UCI reads a
reach inflow from a WDM file (`docs/bmi.md`). A variable's value is NaN for an operation whose section (PWATER,
IWATER or HYDR) is off in its ACTIVITY table. Every input is also an output.

- **status:** `registry` if the name is in the registry's `names.txt` at commit `7f971e5`
  (`tests/data/csdms_names.txt`), else `new`.
- **closest registry name:** for a new name, the nearest registry name in meaning. It may differ in object, quantity
  or units (a registry `volume_flux` is a rate per area). Blank where nothing is close.
- **model variable:** the HSPF variable in the operation's OSV, by its name in HSPF's include files and its
  section. A flux is HSPF's total over its last time step before the pause, divided by that step. A reach's
  outflow rate at the end of that step, HSPF's `RO`, is the one rate that is not a mean; its name says `step-end`.
- **How names are formed** (shared with the other Northline wrappers' names, so one quantity has one name in each):
  which layer or zone is an adjective on the object (`soil_layer~upper`, `groundwater_layer~active`), and so is
  direction (`water~outgoing`). PERLND and IMPLND both have surface storage, runoff, moisture supply and potential
  ET, so those names carry `land~pervious` or `land~impervious`; the soil, groundwater and canopy names are PERLND's
  alone. The canopy is the registry's `land_vegetation_canopy`; a reach's inflow and outflow are the registry's
  `channel_entrance_water_x-section` and `channel_exit_water_x-section`.

`tests/test_standard_names.py` holds this table to the code: every name passes the CSN grammar, the table lists
exactly the names the wrapper can return with their units and direction, and each status matches the registry.

| BMI name | in/out | units | status | closest registry name | model variable | meaning |
|---|---|---|---|---|---|---|
| `land_vegetation_canopy_water__depth` | out | m | new | `land_vegetation_canopy_water__interception_capacity` | PERLND PWATER `CEPS`, its layers summed | interception storage |
| `land~pervious_surface_water__depth` | in, out | m | new | `land_surface_water__depth` | PERLND PWATER `SURS` | surface (overland flow) storage |
| `soil_layer~upper_water__depth` | in, out | m | new | `soil_water__volume_fraction` | PERLND PWATER `UZS` | upper zone storage |
| `soil_interflow_water__depth` | in, out | m | new | | PERLND PWATER `IFWS` | interflow storage |
| `soil_layer~lower_water__depth` | in, out | m | new | `soil_water__volume_fraction` | PERLND PWATER `LZS` | lower zone storage |
| `groundwater_layer~active_water__depth` | in, out | m | new | | PERLND PWATER `AGWS` | active groundwater storage |
| `land~pervious_surface_water__rain-and-snowmelt_volume_flux` | out | m s-1 | new | `atmosphere_water__precipitation_leq-volume_flux` | PERLND PWATER `SUPY` | moisture supply: rain, or rain and snowmelt where SNOW is on |
| `land~pervious_surface_water__runoff_volume_flux` | out | m s-1 | new | `land_surface_water__runoff_volume_flux` | PERLND PWATER `SURO` | surface outflow |
| `soil_interflow_water~outgoing__volume_flux` | out | m s-1 | new | | PERLND PWATER `IFWO` | interflow outflow |
| `groundwater_layer~active_water~outgoing__volume_flux` | out | m s-1 | new | `land_surface_water__baseflow_volume_flux` | PERLND PWATER `AGWO` | active groundwater outflow |
| `land~pervious_water~outgoing__volume_flux` | out | m s-1 | new | `land_surface_water__runoff_volume_flux` | PERLND PWATER `PERO` | total outflow to the stream (SURO + IFWO + AGWO) |
| `groundwater_layer~inactive_water~incoming__volume_flux` | out | m s-1 | new | `soil_water_sat-zone_top__recharge_volume_flux` | PERLND PWATER `IGWI` | inflow to inactive (deep) groundwater |
| `land~pervious_water__potential_evapotranspiration_volume_flux` | out | m s-1 | new | `land_surface_water__potential_evaporation_volume_flux` | PERLND PWATER `PET` | potential evapotranspiration |
| `land~pervious_water__evapotranspiration_volume_flux` | out | m s-1 | new | `land_surface_water__evaporation_volume_flux` | PERLND PWATER `TAET` | total actual evapotranspiration |
| `land~impervious_surface_retention_water__depth` | in, out | m | new | `land_surface_water__depth` | IMPLND IWATER `RETS` | retention storage |
| `land~impervious_surface_water__depth` | in, out | m | new | `land_surface_water__depth` | IMPLND IWATER `SURS` | surface (overland flow) storage |
| `land~impervious_surface_water__rain-and-snowmelt_volume_flux` | out | m s-1 | new | `atmosphere_water__precipitation_leq-volume_flux` | IMPLND IWATER `SUPY` | moisture supply: rain, or rain and snowmelt where SNOW is on |
| `land~impervious_surface_water__runoff_volume_flux` | out | m s-1 | new | `land_surface_water__runoff_volume_flux` | IMPLND IWATER `SURO` | surface outflow |
| `land~impervious_surface_water__potential_evapotranspiration_volume_flux` | out | m s-1 | new | `land_surface_water__potential_evaporation_volume_flux` | IMPLND IWATER `PET` | potential evapotranspiration |
| `land~impervious_surface_water__evaporation_volume_flux` | out | m s-1 | new | `land_surface_water__evaporation_volume_flux` | IMPLND IWATER `IMPEV` | evaporation from retention and surface storage |
| `channel_water__volume` | in, out | m3 | registry | | RCHRES HYDR `VOL` | volume of water in the reach |
| `channel_water__depth` | out | m | new | `channel_water_x-section__max_of_depth` | RCHRES HYDR `DEP` | depth of water, from the reach's FTABLE |
| `channel_exit_water_x-section__volume_flow_rate` | out | m3 s-1 | registry | | RCHRES HYDR `ROVOL` | total outflow, all exits |
| `channel_exit_water_x-section__step-end_volume_flow_rate` | out | m3 s-1 | new | `channel_exit_water_x-section__volume_flow_rate` | RCHRES HYDR `RO` | total outflow rate, all exits, at the end of the step |
| `channel_entrance_water_x-section__volume_flow_rate` | out | m3 s-1 | registry | | RCHRES HYDR `IVOL` | inflow |
| `boundary_water__volume_flow_rate` | in, out | m3 s-1 | new | `channel_entrance_water_x-section__volume_flow_rate` | not in the OSV: the `A` and `B` of the time series instruction for an EXT SOURCES entry from a WDM file into RCHRES INFLOW `IVOL` | the inflow an entry adds to its reach, constant over each following update; NaN while the entry gives its dataset's values |
| `channel_water__precipitation_volume_flow_rate` | out | m3 s-1 | new | | RCHRES HYDR `PRSUPY` | precipitation on the reach's surface |
| `channel_water__evaporation_volume_flow_rate` | out | m3 s-1 | new | | RCHRES HYDR `VOLEV` | evaporation from the reach's surface |
