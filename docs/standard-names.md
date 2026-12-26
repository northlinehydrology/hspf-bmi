# Standard names

hspf-bmi names its variables by the CSDMS Standard Names rules
([csdms.colorado.edu/wiki/CSDMS_Standard_Names](https://csdms.colorado.edu/wiki/CSDMS_Standard_Names)): an object
part, `__`, then a quantity part. Units are never in a name. The registry of names
([csdms/standard_names_registry](https://github.com/csdms/standard_names_registry)) was last changed on 2016-08-03,
so most names here are new: built by the rules, not on the registry. Nine of the 144 are on it.

The table lists every name the wrapper can return. A model has a PERLND variable only if its ingroup has a PERLND
operation, and likewise for IMPLND and RCHRES; it has `boundary_water__volume_flow_rate` only if its UCI reads a
reach inflow from a WDM file, and `channel_water__diversion_demand_volume_flow_rate` and
`channel_water__diversion_volume_flow_rate` only if it has a reach outflow demand that can be set, and
`boundary_water__volume_flux` only if it reads a PERLND lateral inflow from a WDM file (`docs/bmi.md`).
A variable's value is NaN for an operation whose section (the model
variable column names it) is off in its ACTIVITY table, and where HSPF's own value is undefined (`docs/bmi.md`).
Every input is also an output.

- **status:** `registry` if the name is in the registry's `names.txt` at commit `7f971e5`
  (`tests/data/csdms_names.txt`), else `new`.
- **closest registry name:** for a new name, the nearest registry name in meaning. It may differ in object, quantity
  or units (a registry `volume_flux` is a rate per area). Blank where nothing is close.
- **model variable:** the HSPF variable in the operation's OSV, by its name in HSPF's include files and its
  section. A flux is HSPF's total over its last time step before the pause, divided by that step, or with `fluxes =
  "update"` its total over the update's steps, divided by the update (`docs/bmi.md`). A reach's outflow rate at the
  end of that step, HSPF's `RO`, is the one rate that is not a mean; its name says `step-end`.
- **How names are formed** (shared with the other Northline wrappers' names, so one quantity has one name in each):
  which layer or zone is an adjective on the object (`soil_layer~upper`, `groundwater_layer~active`), and so is
  direction (`water~outgoing`). PERLND and IMPLND both have surface storage, runoff, moisture supply and potential
  ET, so those names carry `land~pervious` or `land~impervious`; the soil, groundwater and canopy names are PERLND's
  alone. The canopy is the registry's `land_vegetation_canopy`; a reach's inflow and outflow are the registry's
  `channel_entrance_water_x-section` and `channel_exit_water_x-section`.
- **The pervious land's water.** Each of PWATER's stores has its own inflow, outflows and evapotranspiration, so its
  balance can be read store by store: active groundwater changes by AGWI and AGWLI less AGWO, BASET and AGWET; the
  lower zone by LZI less LZET; the upper zone by UZI and UZLI less PERC and UZET; interflow storage by IFWI and IFWLI
  less IFWO. TAET is CEPE + SURET + UZET + LZET + AGWET + BASET. HSPF's inflow to groundwater (GWI) is not kept in
  its state; it is AGWI + IGWI, which is PERC + INFIL + LZLI less LZI. A lateral inflow (`~lateral~incoming`) is
  water a segment takes from outside it, from EXT SOURCES or an upslope segment; the store-to-store inflows
  (`~incoming`) are not. Irrigation adds to these where a UCI has it, and is not yet exposed (`docs/bmi.md`).
- **Reach outflow demands.** A demand and what it took are quantities of the reach's water named by process, as a
  reach's evaporation is (`channel_water__evaporation_volume_flow_rate`). `diversion` and `demand` are both on
  CSDMS's list of process names, and a process goes before the base quantity. The demand is `diversion_demand`,
  the diversion asked for; what left through the demand's exit is `diversion`. That exit may lead out of the model
  or to another reach, so the names say diversion, not withdrawal. A reach inflow keeps
  `boundary_water__volume_flow_rate`, the name hechms-bmi and hecras-bmi give a flow set at a boundary. A lateral
  inflow set into a pervious segment is a depth flux set at the segment's boundary, `boundary_water__volume_flux`.
- **Meteorological inputs.** An input is named for where the operation takes it: the segment's surface
  (`land~pervious_surface`, `land~impervious_surface`) or the reach's (`channel_water_surface`), as the registry
  writes `land_surface_air__temperature` and `sea_surface_water__precipitation_leq-volume_flux`. Precipitation is the
  registry's `precipitation_leq-volume_flux`. HSPF's input potential ET, before its section adjusts it, is
  `unadjusted_potential_evapotranspiration_volume_flux`, beside PET's own name. The air temperature at the gage is
  `air~gage`; the air temperature HSPF corrects from it for elevation, or reads where ATEMP is off, is plain `air`
  (the reach's, `channel_water_surface_air__temperature`, is on the registry). Wind movement over a step is a mean
  `wind__speed`, solar radiation `radiation~incoming~shortwave__energy_flux`, and a reach's cloud cover
  `sky~cloud-covered__area_fraction`, after the registry's `region_state_land~cloud-covered__area_fraction`.
- **Temperature and heat.** Temperatures are in degC, as in the other Northline wrappers. An outflow's temperature
  is its water's, with direction on the object (`soil_interflow_water~outgoing__temperature`). Heat carried by
  water through a reach's entrance or exit is an `energy_flow_rate` (W) of `heat` on that object, as the registry
  writes sediment carried through it (`channel_exit_water_x-section_sediment~suspended__mass_flow_rate`). HTRCH's
  heat balance components follow the registry's surface energy names: radiation as `radiation~incoming~shortwave`
  and `radiation~net~longwave`, other heat as `heat~net~latent`, `heat~net~sensible` or the process it comes from
  (`heat~precipitation`, `heat~net~conduction`), each an `energy_flux` (W m-2), positive into the water.
- **Sediment.** Land sediment storage is a `mass-per-area_density` (kg m-2) and its fluxes are `mass_flux`
  (kg m-2 s-1) named by process (`detachment`, `washoff`, `scour`), as the registry writes `precipitation_mass_flux`.
  A reach's suspended sediment follows the registry's `channel_water_sediment~suspended__mass_concentration` and
  `channel_exit_water_x-section_sediment~suspended__mass_flow_rate`; HSPF's sand, silt and clay are separate objects
  after it (`sediment~suspended_sand`), as in swatplus-bmi. Deposition is swatplus-bmi's
  `bed_deposition_mass_flow_rate`, negative for scour. Concentrations are kg m-3 and masses kg.
- **Dissolved substances.** Each substance is spelled out, with the basis it is measured as after `-as-`
  (`carbon-dioxide-as-carbon`, `nitrate-as-nitrogen`) and its kind after `~` (`oxygen~dissolved`), as in
  swatplus-bmi. A substance carried by an outflow is a part of that outflow's water
  (`soil_interflow_water~outgoing_oxygen~dissolved`). Concentrations are `mass_concentration` (kg m-3) and amounts
  carried through a reach's entrance or exit are `mass_flow_rate` (kg s-1). HSPF's total ammonia (TAM) is
  `ammonia-as-nitrogen~total`, its un-ionized part (NH3) `ammonia-as-nitrogen~un-ionized` and its ionized part (NH4)
  `ammonium-as-nitrogen`, the name swatplus-bmi uses for ammonium. HSPF's PO4 is dissolved orthophosphate,
  `orthophosphate-as-phosphorus`.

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
| `soil_surface_water__infiltration_volume_flux` | out | m s-1 | registry |  | PERLND PWATER `INFIL` | infiltration, which goes to the lower zone and groundwater |
| `soil_layer~upper_water~incoming__volume_flux` | out | m s-1 | new | `soil_water__infiltration_volume_flux` | PERLND PWATER `UZI` | inflow to the upper zone |
| `soil_interflow_water~incoming__volume_flux` | out | m s-1 | new |  | PERLND PWATER `IFWI` | inflow to interflow storage |
| `soil_layer~upper_water__percolation_volume_flux` | out | m s-1 | new | `soil_water_sat-zone_top__recharge_volume_flux` | PERLND PWATER `PERC` | percolation from the upper zone, which goes to the lower zone and groundwater |
| `soil_layer~lower_water~incoming__volume_flux` | out | m s-1 | new |  | PERLND PWATER `LZI` | inflow to the lower zone |
| `groundwater_layer~active_water~incoming__volume_flux` | out | m s-1 | new | `soil_water_sat-zone_top__recharge_volume_flux` | PERLND PWATER `AGWI` | inflow to active groundwater; with IGWI, HSPF's inflow to groundwater (GWI), split by DEEPFR |
| `land_vegetation_canopy_water__evaporation_volume_flux` | out | m s-1 | new | `land_vegetation_canopy_water__transpiration_volume_flux` | PERLND PWATER `CEPE` | evaporation from interception storage, its layers summed |
| `land~pervious_surface_water__evaporation_volume_flux` | out | m s-1 | new | `land_surface_water__evaporation_volume_flux` | PERLND PWATER `SURET` | evaporation from surface storage |
| `soil_layer~upper_water__evapotranspiration_volume_flux` | out | m s-1 | new |  | PERLND PWATER `UZET` | evapotranspiration from the upper zone |
| `soil_layer~lower_water__evapotranspiration_volume_flux` | out | m s-1 | new |  | PERLND PWATER `LZET` | evapotranspiration from the lower zone |
| `groundwater_layer~active_water__evapotranspiration_volume_flux` | out | m s-1 | new |  | PERLND PWATER `AGWET` | evapotranspiration from active groundwater storage |
| `groundwater_layer~active_water~outgoing__evapotranspiration_volume_flux` | out | m s-1 | new |  | PERLND PWATER `BASET` | evapotranspiration from active groundwater outflow (baseflow), taken before AGWO leaves |
| `land~pervious_surface_water~lateral~incoming__volume_flux` | out | m s-1 | new | | PERLND PWATER `SURLI` | lateral inflow to surface storage: from the UCI's EXT SOURCES or an upslope segment through a MASS-LINK; zero where neither gives it |
| `soil_layer~upper_water~lateral~incoming__volume_flux` | out | m s-1 | new | | PERLND PWATER `UZLI` | lateral inflow to the upper zone: from the UCI's EXT SOURCES or an upslope segment through a MASS-LINK; zero where neither gives it |
| `soil_interflow_water~lateral~incoming__volume_flux` | out | m s-1 | new | | PERLND PWATER `IFWLI` | lateral inflow to interflow storage: from the UCI's EXT SOURCES or an upslope segment through a MASS-LINK; zero where neither gives it |
| `soil_layer~lower_water~lateral~incoming__volume_flux` | out | m s-1 | new | | PERLND PWATER `LZLI` | lateral inflow to the lower zone (with percolation and infiltration, split between the lower zone and groundwater): from the UCI's EXT SOURCES or an upslope segment through a MASS-LINK; zero where neither gives it |
| `groundwater_layer~active_water~lateral~incoming__volume_flux` | out | m s-1 | new | | PERLND PWATER `AGWLI` | lateral inflow to active groundwater: from the UCI's EXT SOURCES or an upslope segment through a MASS-LINK; zero where neither gives it |
| `boundary_water__volume_flux` | in, out | m s-1 | new | | the time series instruction of an EXT SOURCES entry from a WDM file into PERLND EXTNL `SURLI`, `UZLI`, `IFWLI`, `LZLI` or `AGWLI` (its `A` and `B`) | a lateral inflow set into a pervious segment's store, one point per entry (`laterals()`), held over each following update; NaN while the entry gives its dataset |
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
| `boundary_water__volume_flow_rate` | in, out | m3 s-1 | new | `channel_entrance_water_x-section__volume_flow_rate` | not in the OSV: the `A` and `B` of the time series instruction for an EXT SOURCES entry from a WDM file into RCHRES INFLOW (or EXTNL) `IVOL` | the inflow an entry adds to its reach, constant over each following update; NaN while the entry gives its dataset's values |
| `channel_water__diversion_demand_volume_flow_rate` | in, out | m3 s-1 | new | `land_surface_water_sink__volume_flow_rate` | RCHRES HYDR `OUTDGT`, in the OSV, or the `A` and `B` of the time series instruction for an EXT SOURCES entry from a WDM file into RCHRES EXTNL `OUTDGT` | the flow a reach outflow demand asks for through its exit, constant over each following update; NaN while the UCI's value holds |
| `channel_water__diversion_volume_flow_rate` | out | m3 s-1 | new | `land_surface_water_sink__volume_flow_rate` | RCHRES HYDR `OVOL` of the demand's exit | the flow a reach outflow demand took, less than the demand when the reach runs dry |
| `channel_water__precipitation_volume_flow_rate` | out | m3 s-1 | new | | RCHRES HYDR `PRSUPY` | precipitation on the reach's surface |
| `channel_water__evaporation_volume_flow_rate` | out | m3 s-1 | new | | RCHRES HYDR `VOLEV` | evaporation from the reach's surface |
| `soil_layer~surface__temperature` | out | degC | new | `soil__temperature` | PERLND PSTEMP `SLTMP` | surface layer temperature |
| `soil_layer~upper__temperature` | out | degC | new | `soil__temperature` | PERLND PSTEMP `ULTMP` | upper layer temperature |
| `soil_layer~lower__temperature` | out | degC | new | `soil__temperature` | PERLND PSTEMP `LGTMP` | lower layer and groundwater temperature (HSPF keeps one for both) |
| `land~pervious_surface_water~outgoing__temperature` | out | degC | new | `channel_water__temperature` | PERLND PWTGAS `SOTMP` | surface outflow temperature; NaN when there is no surface outflow |
| `soil_interflow_water~outgoing__temperature` | out | degC | new | `channel_water__temperature` | PERLND PWTGAS `IOTMP` | interflow outflow temperature; NaN when there is no interflow outflow |
| `groundwater_layer~active_water~outgoing__temperature` | out | degC | new | `channel_water__temperature` | PERLND PWTGAS `AOTMP` | active groundwater outflow temperature; NaN when there is no groundwater outflow |
| `land~impervious_surface_water~outgoing__temperature` | out | degC | new | `channel_water__temperature` | IMPLND IWTGAS `SOTMP` | surface outflow temperature; NaN when there is no surface outflow |
| `channel_water__temperature` | in, out | degC | registry | | RCHRES HTRCH `TW` | water temperature |
| `channel_water__thermal_energy` | out | J | new | | RCHRES HTRCH `RHEAT` | heat stored in the reach's water, relative to 0 degC: TW times VOL |
| `channel_entrance_water_x-section_heat__energy_flow_rate` | out | W | new | | RCHRES HTRCH `IHEAT` | heat carried in by inflow |
| `channel_exit_water_x-section_heat__energy_flow_rate` | out | W | new | | RCHRES HTRCH `ROHEAT` | heat carried out by outflow, all exits |
| `channel_water_heat~net__energy_flow_rate` | out | W | new | | RCHRES HTRCH `HTEXCH` | net heat gained from the atmosphere and the bed |
| `channel_water_heat~net__energy_flux` | out | W m-2 | new | `land_surface_energy~net~total__energy_flux` | RCHRES HTRCH `QTOTAL` | net heat gained per unit surface area: the sum of the six components below |
| `channel_water_surface_radiation~incoming~shortwave__absorbed_energy_flux` | out | W m-2 | new | `land_surface_radiation~incoming~shortwave__absorbed_energy_flux` | RCHRES HTRCH `QSOLAR` | solar radiation absorbed |
| `channel_water_surface_radiation~net~longwave__energy_flux` | out | W m-2 | new | `land_surface_radiation~net~longwave__energy_flux` | RCHRES HTRCH `QLONGW` | net longwave radiation |
| `channel_water_surface_heat~net~latent__energy_flux` | out | W m-2 | new | `sea_surface_water_heat~net~latent__energy_flux` | RCHRES HTRCH `QEVAP` | heat of evaporation (negative: a loss) |
| `channel_water_surface_heat~net~sensible__energy_flux` | out | W m-2 | new | `sea_surface_water_heat~net~sensible__energy_flux` | RCHRES HTRCH `QCON` | conduction and convection with the air |
| `channel_water_surface_heat~precipitation__energy_flux` | out | W m-2 | new | | RCHRES HTRCH `QPREC` | heat brought by precipitation on the surface |
| `channel_bottom_water_heat~net~conduction__energy_flux` | out | W m-2 | new | `sea_bottom_water_heat~net__energy_flux` | RCHRES HTRCH `QBED` | conduction with the bed |
| `land~pervious_surface_sediment~detached__mass-per-area_density` | in, out | kg m-2 | new | `sea_bottom_sediment__mass-per-volume_density` | PERLND SEDMNT `DETS` | detached sediment storage |
| `land~pervious_surface_soil__detachment_mass_flux` | out | kg m-2 s-1 | new | | PERLND SEDMNT `DET` | sediment detached from the soil by rain |
| `land~pervious_surface_sediment~detached__washoff_mass_flux` | out | kg m-2 s-1 | new | | PERLND SEDMNT `WSSD` | washoff of detached sediment |
| `land~pervious_soil~matrix__scour_mass_flux` | out | kg m-2 s-1 | new | `glacier_top_ice_wind__scour_rate` | PERLND SEDMNT `SCRSD` | scour of the soil matrix |
| `land~impervious_surface_sediment__mass-per-area_density` | in, out | kg m-2 | new | | IMPLND SOLIDS `SLDS` | solids storage on the surface |
| `land~impervious_sediment~outgoing__mass_flux` | out | kg m-2 s-1 | new | | IMPLND SOLIDS `SOSLD` | washoff of solids |
| `channel_water_sediment~suspended_sand__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES SEDTRN `SSED(1)` | suspended sand |
| `channel_water_sediment~suspended_silt__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES SEDTRN `SSED(2)` | suspended silt |
| `channel_water_sediment~suspended_clay__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES SEDTRN `SSED(3)` | suspended clay |
| `channel_water_sediment~suspended__mass_concentration` | out | kg m-3 | registry | | RCHRES SEDTRN `SSED(4)` | suspended sediment, all three |
| `channel_bottom_sediment_sand__mass` | out | kg | new | `sea_bottom_sediment__mass-per-volume_density` | RCHRES SEDTRN `RSED(4)` | sand in the bed |
| `channel_bottom_sediment_silt__mass` | out | kg | new | `sea_bottom_sediment__mass-per-volume_density` | RCHRES SEDTRN `RSED(5)` | silt in the bed |
| `channel_bottom_sediment_clay__mass` | out | kg | new | `sea_bottom_sediment__mass-per-volume_density` | RCHRES SEDTRN `RSED(6)` | clay in the bed |
| `channel_bottom_sediment__mass` | out | kg | new | `sea_bottom_sediment__mass-per-volume_density` | RCHRES SEDTRN `TSED(2)` | sediment in the bed, all three |
| `channel_bottom_sediment__thickness` | out | m | registry | | RCHRES SEDTRN `BEDDEP` | bed depth |
| `channel_entrance_water_x-section_sediment~suspended_sand__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES SEDTRN `ISED(1)` | sand carried in |
| `channel_entrance_water_x-section_sediment~suspended_silt__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES SEDTRN `ISED(2)` | silt carried in |
| `channel_entrance_water_x-section_sediment~suspended_clay__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES SEDTRN `ISED(3)` | clay carried in |
| `channel_entrance_water_x-section_sediment~suspended__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES SEDTRN `ISED(4)` | sediment carried in, all three |
| `channel_exit_water_x-section_sediment~suspended_sand__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES SEDTRN `ROSED(1)` | sand carried out, all exits |
| `channel_exit_water_x-section_sediment~suspended_silt__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES SEDTRN `ROSED(2)` | silt carried out, all exits |
| `channel_exit_water_x-section_sediment~suspended_clay__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES SEDTRN `ROSED(3)` | clay carried out, all exits |
| `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | out | kg s-1 | registry | | RCHRES SEDTRN `ROSED(4)` | sediment carried out, all exits |
| `channel_water_sediment~suspended_sand__bed_deposition_mass_flow_rate` | out | kg s-1 | new | | RCHRES SEDTRN `DEPSCR(1)` | sand deposited on the bed (negative: scoured) |
| `channel_water_sediment~suspended_silt__bed_deposition_mass_flow_rate` | out | kg s-1 | new | | RCHRES SEDTRN `DEPSCR(2)` | silt deposited on the bed (negative: scoured) |
| `channel_water_sediment~suspended_clay__bed_deposition_mass_flow_rate` | out | kg s-1 | new | | RCHRES SEDTRN `DEPSCR(3)` | clay deposited on the bed (negative: scoured) |
| `channel_water_sediment~suspended__bed_deposition_mass_flow_rate` | out | kg s-1 | new | | RCHRES SEDTRN `DEPSCR(4)` | sediment deposited on the bed, all three (negative: scoured) |
| `land~pervious_surface_water~outgoing_oxygen~dissolved__mass_concentration` | out | kg m-3 | new | `channel_bottom_sediment_oxygen~dissolved__consumption_rate` | PERLND PWTGAS `SODOX` | dissolved oxygen in surface outflow; NaN when there is none |
| `land~pervious_surface_water~outgoing_carbon-dioxide-as-carbon__mass_concentration` | out | kg m-3 | new | `sea_water_carbon-dioxide__mass_concentration` | PERLND PWTGAS `SOCO2` | dissolved carbon dioxide, as carbon in surface outflow; NaN when there is none |
| `soil_interflow_water~outgoing_oxygen~dissolved__mass_concentration` | out | kg m-3 | new | `channel_bottom_sediment_oxygen~dissolved__consumption_rate` | PERLND PWTGAS `IODOX` | dissolved oxygen in interflow outflow; NaN when there is none |
| `soil_interflow_water~outgoing_carbon-dioxide-as-carbon__mass_concentration` | out | kg m-3 | new | `sea_water_carbon-dioxide__mass_concentration` | PERLND PWTGAS `IOCO2` | dissolved carbon dioxide, as carbon in interflow outflow; NaN when there is none |
| `groundwater_layer~active_water~outgoing_oxygen~dissolved__mass_concentration` | out | kg m-3 | new | `channel_bottom_sediment_oxygen~dissolved__consumption_rate` | PERLND PWTGAS `AODOX` | dissolved oxygen in active groundwater outflow; NaN when there is none |
| `groundwater_layer~active_water~outgoing_carbon-dioxide-as-carbon__mass_concentration` | out | kg m-3 | new | `sea_water_carbon-dioxide__mass_concentration` | PERLND PWTGAS `AOCO2` | dissolved carbon dioxide, as carbon in active groundwater outflow; NaN when there is none |
| `land~impervious_surface_water~outgoing_oxygen~dissolved__mass_concentration` | out | kg m-3 | new | `channel_bottom_sediment_oxygen~dissolved__consumption_rate` | IMPLND IWTGAS `SODOX` | dissolved oxygen in surface outflow; NaN when there is none |
| `land~impervious_surface_water~outgoing_carbon-dioxide-as-carbon__mass_concentration` | out | kg m-3 | new | `sea_water_carbon-dioxide__mass_concentration` | IMPLND IWTGAS `SOCO2` | dissolved carbon dioxide, as carbon in surface outflow; NaN when there is none |
| `channel_water_oxygen~dissolved__mass_concentration` | out | kg m-3 | new | `water~liquid_oxygen~dissolved~molecular__mole_concentration` | RCHRES OXRX `DOX` | dissolved oxygen |
| `channel_water_biochemical-oxygen-demand__mass_concentration` | out | kg m-3 | new | | RCHRES OXRX `BOD` | BOD |
| `channel_entrance_water_x-section_oxygen~dissolved__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES OXRX `IDOX` | dissolved oxygen carried in, and in precipitation on the surface when DOPFG is on |
| `channel_entrance_water_x-section_biochemical-oxygen-demand__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES OXRX `IBOD` | BOD carried in |
| `channel_exit_water_x-section_oxygen~dissolved__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES OXRX `RODOX` | dissolved oxygen carried out, all exits |
| `channel_exit_water_x-section_biochemical-oxygen-demand__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES OXRX `ROBOD` | BOD carried out, all exits |
| `channel_water_nitrate-as-nitrogen__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES NUTRX `NO3` | dissolved nitrate as N |
| `channel_water_ammonia-as-nitrogen~total__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES NUTRX `TAM` | dissolved total ammonia as N; NaN where TAMFG is off |
| `channel_water_ammonium-as-nitrogen__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES NUTRX `NH4` | dissolved ionized ammonia (ammonium) as N; NaN where TAMFG is off |
| `channel_water_ammonia-as-nitrogen~un-ionized__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES NUTRX `NH3` | dissolved un-ionized ammonia as N; NaN where TAMFG is off |
| `channel_water_nitrite-as-nitrogen__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES NUTRX `NO2` | dissolved nitrite as N; NaN where NO2FG is off |
| `channel_water_orthophosphate-as-phosphorus__mass_concentration` | out | kg m-3 | new | `channel_water_sediment~suspended__mass_concentration` | RCHRES NUTRX `PO4` | dissolved orthophosphate as P; NaN where PO4FG is off |
| `channel_entrance_water_x-section_nitrate-as-nitrogen__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `INO3` | dissolved nitrate as N carried in |
| `channel_entrance_water_x-section_ammonia-as-nitrogen~total__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `ITAM` | dissolved total ammonia as N carried in; NaN where TAMFG is off |
| `channel_entrance_water_x-section_nitrite-as-nitrogen__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `INO2` | dissolved nitrite as N carried in; NaN where NO2FG is off |
| `channel_entrance_water_x-section_orthophosphate-as-phosphorus__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `IPO4` | dissolved orthophosphate as P carried in; NaN where PO4FG is off |
| `channel_exit_water_x-section_nitrate-as-nitrogen__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `RONO3` | dissolved nitrate as N carried out, all exits |
| `channel_exit_water_x-section_ammonia-as-nitrogen~total__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `ROTAM` | dissolved total ammonia as N carried out, all exits; NaN where TAMFG is off |
| `channel_exit_water_x-section_nitrite-as-nitrogen__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `RONO2` | dissolved nitrite as N carried out, all exits; NaN where NO2FG is off |
| `channel_exit_water_x-section_orthophosphate-as-phosphorus__mass_flow_rate` | out | kg s-1 | new | `channel_exit_water_x-section_sediment~suspended__mass_flow_rate` | RCHRES NUTRX `ROPO4` | dissolved orthophosphate as P carried out, all exits; NaN where PO4FG is off |
| `land~pervious_surface_water__precipitation_leq-volume_flux` | out | m s-1 | new | `atmosphere_water__precipitation_leq-volume_flux` | PERLND SNOW `PREC`, or PWATER `SUPY` where SNOW is off | precipitation the segment read |
| `land~pervious_water__unadjusted_potential_evapotranspiration_volume_flux` | out | m s-1 | new | `land_surface_water__potential_evaporation_volume_flux` | PERLND PWATER `PETINP` | input potential evapotranspiration, before PWATER's adjustment (PET is PETINP times PETADJ) |
| `land~pervious_surface_air~gage__temperature` | out | degC | new | `land_surface_air__temperature` | PERLND ATEMP `GATMP` | air temperature at the gage (ATEMP updates it once an hour) |
| `land~pervious_surface_air__temperature` | out | degC | new | `land_surface_air__temperature` | PERLND ATEMP `AIRTMP`, or the input where ATEMP is off | air temperature the segment used: the gage's corrected for elevation, or as read |
| `land~pervious_surface_air_water~vapor__dew_point_temperature` | out | degC | new | `atmosphere_bottom_air_water~vapor__dew_point_temperature` | PERLND SNOW `DTMPG` | dewpoint, where SNOW reads one |
| `land~pervious_surface_wind__speed` | out | m s-1 | new | `land_surface_wind__reference_height_speed` | PERLND SNOW `WINMOV` | wind movement over the step as a mean speed (SNOW's energy balance) |
| `land~pervious_surface_radiation~incoming~shortwave__energy_flux` | out | W m-2 | new | `land_surface_radiation~incoming~shortwave__energy_flux` | PERLND SNOW `SOLRAD` | solar radiation (SNOW's energy balance) |
| `land~impervious_surface_water__precipitation_leq-volume_flux` | out | m s-1 | new | `atmosphere_water__precipitation_leq-volume_flux` | IMPLND SNOW or IWATER `PREC` | precipitation the segment read |
| `land~impervious_surface_water__unadjusted_potential_evapotranspiration_volume_flux` | out | m s-1 | new | `land_surface_water__potential_evaporation_volume_flux` | IMPLND IWATER `PETINP` | input potential evapotranspiration, before IWATER's adjustment |
| `land~impervious_surface_air~gage__temperature` | out | degC | new | `land_surface_air__temperature` | IMPLND ATEMP `GATMP` | air temperature at the gage (ATEMP updates it once an hour) |
| `land~impervious_surface_air__temperature` | out | degC | new | `land_surface_air__temperature` | IMPLND ATEMP `AIRTMP`, or the input where ATEMP is off | air temperature the segment used |
| `land~impervious_surface_air_water~vapor__dew_point_temperature` | out | degC | new | `atmosphere_bottom_air_water~vapor__dew_point_temperature` | IMPLND SNOW `DTMPG` | dewpoint, where SNOW reads one |
| `land~impervious_surface_wind__speed` | out | m s-1 | new | `land_surface_wind__reference_height_speed` | IMPLND SNOW `WINMOV` | wind movement over the step as a mean speed (SNOW's energy balance) |
| `land~impervious_surface_radiation~incoming~shortwave__energy_flux` | out | W m-2 | new | `land_surface_radiation~incoming~shortwave__energy_flux` | IMPLND SNOW `SOLRAD` | solar radiation (SNOW's energy balance) |
| `channel_water_surface_water__precipitation_leq-volume_flux` | out | m s-1 | new | `sea_surface_water__precipitation_leq-volume_flux` | RCHRES HYDR or HTRCH `PREC` | precipitation on the reach's surface, as a depth |
| `channel_water_surface_water__potential_evaporation_volume_flux` | out | m s-1 | new | `land_surface_water__potential_evaporation_volume_flux` | RCHRES HYDR `POTEV` | potential evaporation from the reach's surface |
| `channel_water_surface_air~gage__temperature` | out | degC | new | `channel_water_surface_air__temperature` | RCHRES HTRCH `GATMP` | air temperature at the gage |
| `channel_water_surface_air__temperature` | out | degC | registry |  | RCHRES HTRCH `AIRTMP` | air temperature over the reach: the gage's corrected for elevation |
| `channel_water_surface_air_water~vapor__dew_point_temperature` | out | degC | new | `atmosphere_bottom_air_water~vapor__dew_point_temperature` | RCHRES HTRCH `DEWTMP` | dewpoint |
| `channel_water_surface_wind__speed` | out | m s-1 | new | `land_surface_wind__reference_height_speed` | RCHRES HTRCH `WIND` | wind movement over the step as a mean speed |
| `channel_water_surface_radiation~incoming~shortwave__energy_flux` | out | W m-2 | new | `land_surface_radiation~incoming~shortwave__energy_flux` | RCHRES HTRCH `SOLRAD` | solar radiation |
| `channel_water_surface_sky~cloud-covered__area_fraction` | out | 1 | new | `region_state_land~cloud-covered__area_fraction` | RCHRES HTRCH `CLOUD` | cloud cover |
