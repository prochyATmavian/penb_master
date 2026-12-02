"""Hourly moisture need, achieved moisture state and AHU treatment interfaces.

Current sources reviewed 2026-10-28: CSN EN ISO 52016-1:2019 (508210),
6.5.14/Table20/B20, including Opr.1:2023 (516447); CSN EN 16798-5-1:2020
(511613), Table27 and equations65-66,80,82-84,92-93. Source records live in
artifacts/penb-remaining-methods-2026-10-28/humidity/ and its sibling
humidity-iso-primary-review.json. This is a component, not a building run.

The ISO need uses untreated outdoor mechanical air. Actual central supply
or local water production then enters a separate balance. EN16798 AHU
constants intentionally differ from ISO52016 constants. A cooling outlet
is an explicit upstream result: this module does not predict a coil or
equate its thermal exchange to compressor electricity.
"""
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_recirculation_water import ReturnStream
from .penb_m5_coil_boundary import Boundary as M5CoilBoundary,saturation as m5_saturation


ISO_SOURCE = 'CSN EN ISO52016-1:2019 (508210), 6.5.14, Table20, B20; Opr.1:2023 (516447)'
AHU_SOURCE = 'CSN EN16798-5-1:2020 (511613), Table27, 6.4.3.2.9.3, 6.4.3.3.5-7, 6.4.3.3.10.2'
ISO_EVAPORATION_J_KG = 2466000.
AHU_EVAPORATION_KWH_KG = .680
AHU_AIR_CAPACITY_KWH_KG_K = .000279
Ratio = Annotated[float, Field(ge=0, le=.5)]
Flow = Annotated[float, Field(ge=0, le=1e7)]
Temperature = Annotated[float, Field(ge=-80, le=80)]
Energy = Annotated[float, Field(ge=0, le=1e9)]


def _validated(value):
    # Existing Model permits assignment; public calculations recheck mutations.
    return type(value).model_validate_json(value.model_dump_json())


def _density(altitude_m, denominator):
    return 1.204 * (1 - .00651 * altitude_m / denominator) ** 4.255


def saturation_pressure_pa(temperature_c):
    """ISO52016 equation77, using actual hourly air temperature."""
    return 611.2 * math.exp(17.62 * temperature_c / (243.12 + temperature_c))


def humidity_ratio(temperature_c, relative_humidity_percent, pressure_pa):
    """ISO52016 equations75-77; no clipping of a physical boundary."""
    if not all(math.isfinite(v) for v in (temperature_c, relative_humidity_percent, pressure_pa)):
        raise ValueError('Psychrometric inputs must be finite.')
    if not -80 <= temperature_c <= 80 or not 0 <= relative_humidity_percent <= 100 or pressure_pa <= 0:
        raise ValueError('Invalid psychrometric boundary.')
    partial = saturation_pressure_pa(temperature_c) * relative_humidity_percent / 100
    if partial >= pressure_pa:
        raise ValueError('Water vapour partial pressure must be below atmospheric pressure.')
    return .622 * partial / (pressure_pa - partial)


class OutdoorAir(Model):
    temperature_c: Temperature
    relative_humidity_percent: float = Field(ge=0, le=100)
    # Selected ISO Table20 constant; hourly measured climate PP is not an override.
    atmospheric_pressure_pa: Literal[101325.] = 101325.
    source_basis: Basis


class AdjacentAir(Model):
    zone_id: str = Field(min_length=1, max_length=100)
    flow_m3_h: Flow
    previous_hour_humidity_ratio_kg_kg: Ratio
    source_basis: Basis


class MaterialAbsorption(Model):
    method: Literal['ISO52016-B20-default-zero', 'externally_calculated_material_exchange']
    # Positive adsorption and negative desorption; not an extra air capacity.
    water_kg_h: float = Field(ge=-1e6, le=1e6)
    source_basis: Basis | None = None

    @model_validator(mode='after')
    def source(self):
        if self.method == 'ISO52016-B20-default-zero' and self.water_kg_h != 0:
            raise ValueError('The B20 default material exchange is exactly zero.')
        if self.method == 'externally_calculated_material_exchange' and self.source_basis is None:
            raise ValueError('Material absorption/desorption requires its explicit method and source.')
        return self


class ZoneHour(Model):
    zone_id: str = Field(min_length=1, max_length=100)
    hour: int = Field(ge=1, le=8760)
    interval_seconds: Literal[3600] = 3600
    source_basis: Basis
    air_volume_m3: float = Field(gt=0, le=1e7)
    site_altitude_m: float = Field(ge=-500, le=9000)
    air_temperature_c: Temperature
    previous_humidity_ratio_kg_kg: Ratio
    minimum_relative_humidity_percent: float = Field(ge=0, le=100)
    maximum_relative_humidity_percent: float = Field(ge=0, le=100)
    outdoor: OutdoorAir
    mechanical_flow_m3_h: Flow
    infiltration_and_other_outdoor_flow_m3_h: Flow
    adjacent_air: list[AdjacentAir] = Field(default_factory=list, max_length=100)
    internal_water_kg_h: float = Field(ge=0, le=1e6)
    material_absorption: MaterialAbsorption

    @model_validator(mode='after')
    def physical(self):
        if self.minimum_relative_humidity_percent > self.maximum_relative_humidity_percent:
            raise ValueError('Minimum humidity exceeds maximum humidity.')
        ids = [a.zone_id for a in self.adjacent_air]
        if self.zone_id in ids or len(set(ids)) != len(ids):
            raise ValueError('Adjacent zones must be distinct and different from the receiving zone.')
        return self


def zone_need(hour: ZoneHour):
    """ISO52016 equations71-79: untreated-air NEED, in one hourly interval."""
    h = _validated(hour)
    rho = _density(h.site_altitude_m, 288.)
    mass = rho * h.air_volume_m3
    xe = humidity_ratio(h.outdoor.temperature_c, h.outdoor.relative_humidity_percent,
                        h.outdoor.atmospheric_pressure_pa)
    xmin = humidity_ratio(h.air_temperature_c, h.minimum_relative_humidity_percent,
                          h.outdoor.atmospheric_pressure_pa)
    xmax = humidity_ratio(h.air_temperature_c, h.maximum_relative_humidity_percent,
                          h.outdoor.atmospheric_pressure_pa)
    outdoor_mass = rho * (h.mechanical_flow_m3_h + h.infiltration_and_other_outdoor_flow_m3_h)
    total_flow_mass = outdoor_mass + math.fsum(rho * a.flow_m3_h for a in h.adjacent_air)
    incoming_water = outdoor_mass * xe + math.fsum(
        rho * a.flow_m3_h * a.previous_hour_humidity_ratio_kg_kg for a in h.adjacent_air)
    rhs = mass * h.previous_humidity_ratio_kg_kg + incoming_water + h.internal_water_kg_h - h.material_absorption.water_kg_h
    if rhs < 0:
        raise ValueError('Prescribed material exchange would cause negative water content.')
    denominator = mass + total_flow_mass
    add = max(denominator * xmin - rhs, 0.)
    remove = max(rhs - denominator * xmax, 0.)
    mech_mass = rho * h.mechanical_flow_m3_h
    supply_min = xe + add / mech_mass if mech_mass else None
    supply_max = xe - remove / mech_mass if mech_mass else None
    return dict(zone_id=h.zone_id, hour=h.hour, interval_seconds=3600, source=ISO_SOURCE,
        density_kg_m3=rho, air_water_storage_coefficient_kg=mass,
        outdoor_humidity_ratio_kg_kg=xe, minimum_zone_humidity_ratio_kg_kg=xmin,
        maximum_zone_humidity_ratio_kg_kg=xmax, untreated_free_humidity_ratio_kg_kg=rhs / denominator,
        humidification_need_water_kg_h=add, dehumidification_need_water_kg_h=remove,
        humidification_need_latent_kwh=add * ISO_EVAPORATION_J_KG / 3.6e6,
        dehumidification_need_latent_kwh=remove * ISO_EVAPORATION_J_KG / 3.6e6,
        humidification_need_latent_w=add * ISO_EVAPORATION_J_KG / 3600,
        dehumidification_need_latent_w=remove * ISO_EVAPORATION_J_KG / 3600,
        required_mechanical_supply_minimum_x=supply_min, required_mechanical_supply_maximum_x=supply_max,
        mechanical_request_ratio_in_implementation_range=(supply_min is not None and 0 <= supply_min <= .5 and 0 <= supply_max <= .5),
        mechanical_request_achievability='not_assessed; supply temperature and attained system state required',
        need_boundary='untreated_outdoor_mechanical_air; adjacent_previous_hour',
        material_exchange_method=h.material_absorption.method)


class ActualZoneHour(Model):
    boundary: ZoneHour
    treatment: Literal['unconditioned', 'central', 'local']
    actual_mechanical_supply_humidity_ratio_kg_kg: Ratio | None = None
    local_added_water_kg_h: float = Field(default=0, ge=0, le=1e6)
    local_removed_water_kg_h: float = Field(default=0, ge=0, le=1e6)
    actual_device_source: Basis | None = None
    actual_recirculated_return:ReturnStream | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def route(self):
        if self.actual_recirculated_return is not None:
            if self.treatment!='central' or self.actual_recirculated_return.physical_recipient_zone_id!=self.boundary.zone_id:
                raise ValueError('Recirkulovaná voda vyžaduje vlastní centrálně upravený přívod a skutečnou přijímající místnost.')
        if self.treatment == 'central':
            actual_flow=self.boundary.mechanical_flow_m3_h+(self.actual_recirculated_return.flow_m3_h if self.actual_recirculated_return is not None else 0.)
            if actual_flow <= 0 or self.actual_mechanical_supply_humidity_ratio_kg_kg is None:
                raise ValueError('Central treatment needs a mechanical flow and achieved supply moisture.')
        elif self.actual_mechanical_supply_humidity_ratio_kg_kg is not None:
            raise ValueError('Only central treatment accepts a treated mechanical supply.')
        if self.treatment != 'local' and (self.local_added_water_kg_h or self.local_removed_water_kg_h):
            raise ValueError('Local water production belongs to the local route.')
        if self.local_added_water_kg_h and self.local_removed_water_kg_h:
            raise ValueError('Simultaneous local humidification and dehumidification need a separate device model.')
        if self.treatment != 'unconditioned' and self.actual_device_source is None:
            raise ValueError('Achieved treatment requires its device result source.')
        return self


def zone_actual(case: ActualZoneHour, *, residual_control=None):
    """ISO52016 equations80-84: achieved state, separate from ideal need."""
    c = _validated(case)
    if c.actual_recirculated_return is not None:
        from .penb_recirculation_water import calculate
        return calculate(c, residual_control=residual_control)
    h = c.boundary
    need = zone_need(h)
    rho, xe = need['density_kg_m3'], need['outdoor_humidity_ratio_kg_kg']
    mass = need['air_water_storage_coefficient_kg']
    supply_x = c.actual_mechanical_supply_humidity_ratio_kg_kg if c.treatment == 'central' else xe
    flow_mass = rho * (h.mechanical_flow_m3_h + h.infiltration_and_other_outdoor_flow_m3_h + math.fsum(a.flow_m3_h for a in h.adjacent_air))
    incoming = rho * h.mechanical_flow_m3_h * supply_x + rho * h.infiltration_and_other_outdoor_flow_m3_h * xe
    incoming += math.fsum(rho * a.flow_m3_h * a.previous_hour_humidity_ratio_kg_kg for a in h.adjacent_air)
    local = c.local_added_water_kg_h - c.local_removed_water_kg_h
    rhs = mass * h.previous_humidity_ratio_kg_kg + incoming + h.internal_water_kg_h - h.material_absorption.water_kg_h + local
    denominator = mass + flow_mass
    before = rhs / denominator
    local_water = residual_control.water(rhs,denominator,h.air_temperature_c,h.outdoor.atmospheric_pressure_pa) if residual_control else 0.
    if residual_control and c.treatment=='local':
        raise ValueError('Místní úprava může být buď samostatná, nebo zbytková po přívodu VZT.')
    local += local_water
    actual = (rhs + local_water) / denominator
    if actual < 0:
        raise ValueError('Actual extraction would cause negative zone moisture; no clipping is applied.')
    storage = mass * (actual - h.previous_humidity_ratio_kg_kg)
    net_air = incoming - flow_mass * actual
    residual = storage - net_air - h.internal_water_kg_h + h.material_absorption.water_kg_h - local
    central_water = rho * h.mechanical_flow_m3_h * (supply_x - xe)
    system_water = central_water + local
    partial = h.outdoor.atmospheric_pressure_pa * actual / (.622 + actual)
    rh = 100 * partial / saturation_pressure_pa(h.air_temperature_c)
    return dict(**need, treatment=c.treatment, actual_humidity_ratio_kg_kg=actual,
        actual_relative_humidity_percent=rh,
        actual_system_added_water_kg_h=max(system_water, 0.), actual_system_removed_water_kg_h=max(-system_water, 0.),
        actual_system_latent_effect_kwh=system_water * ISO_EVAPORATION_J_KG / 3.6e6,
        storage_change_water_kg=storage, net_airborne_water_kg=net_air, water_balance_residual_kg=residual,
        below_minimum=actual < need['minimum_zone_humidity_ratio_kg_kg'] - 1e-12,
        above_maximum=actual > need['maximum_zone_humidity_ratio_kg_kg'] + 1e-12,
        surface_condensation_method='not_calculated',
        unresolved_requirements=['zone_condensation_model'] if rh > 100 + 1e-9 else [],
        delivered_device_energy_kwh=None,
        device_energy_requirement='Use the AHU/component and generation carrier ledger; latent effect is not delivered energy.',
        **(dict(local_residual_humidity=residual_control.receipt(local_water,before,actual)) if residual_control else {}))


class AirState(Model):
    temperature_c: Temperature
    humidity_ratio_kg_kg: Ratio


class SteamHumidifier(Model):
    kind: Literal['steam']
    source_basis: Basis
    maximum_water_kg_h: float = Field(gt=0, le=1e6)
    energy_carrier: str = Field(min_length=1, max_length=100)


class AdiabaticHumidifier(Model):
    kind: Literal['adiabatic']
    source_basis: Basis
    maximum_water_kg_h: float = Field(gt=0, le=1e6)
    # Eq93 uses DESIGN water flow, distinct from available production capacity.
    design_water_kg_h: float = Field(gt=0, le=1e6)
    pump_control: Literal['NO_CTRL', 'ON_OFF', 'SPEED']
    design_airflow_m3_h: float = Field(gt=0, le=1e7)
    specific_pump_energy_wh_m3: float = Field(ge=0, le=100)


Humidifier = Annotated[SteamHumidifier | AdiabaticHumidifier, Field(discriminator='kind')]


class GeneratorEnergy(Model):
    """Externally calculated generation input; no assumed efficiency or COP."""
    service: Literal['cooling', 'heating']
    served_thermal_kwh: float = Field(ge=0, le=1e9)
    carrier: str = Field(min_length=1, max_length=100)
    delivered_kwh: float = Field(ge=0, le=1e9)
    source_basis: Basis


class AirTreatmentHour(Model):
    zone_id: str = Field(min_length=1, max_length=100)
    hour: int = Field(ge=1, le=8760)
    interval_seconds: Literal[3600] = 3600
    source_basis: Basis
    flow_scope: Literal['single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',
        'central_shared_all_outdoor_balanced_no_duct_leakage_or_exchange','central_shared_balanced_post_recovery_recirculation_tight_ducts',
        'central_unit_source_before_distribution']
    site_altitude_m: float = Field(ge=-500, le=9000)
    airflow_m3_h: float = Field(gt=0, le=1e7)
    before_cooling: AirState
    # Actual attained boundary from the upstream coil/M4-1, not its ideal target.
    cooling_outlet: AirState | None = None
    cooling_outlet_source: Basis | None = None
    m5_intermediate_boundary: M5CoilBoundary | None = Field(default=None,exclude_if=lambda v:v is None)
    minimum_supply_humidity_ratio_kg_kg: Ratio
    humidifier: Humidifier | None = None
    heater_target_temperature_c: Temperature
    actual_heater_thermal_kwh: float = Field(ge=0, le=1e9)
    heater_result_source: Basis
    supply_fan_temperature_rise_k: float = Field(ge=0, le=30)
    fan_heat_result_source: Basis
    fan_heat_boundary: Literal['downstream_of_heater_not_in_upstream_states']
    fan_energy_accounting: Literal['separate_existing_ventilation_ledger']
    generator_energy: list[GeneratorEnergy] = Field(default_factory=list, max_length=2)

    @model_validator(mode='after')
    def sources(self):
        if self.m5_intermediate_boundary is not None and ((self.cooling_outlet is None
                and self.m5_intermediate_boundary.scope!='ordered_cooling_heating_humidification_no_exact_intermediate_phase_claim')
                or (self.humidifier is not None and self.m5_intermediate_boundary.scope!='ordered_cooling_heating_humidification_no_exact_intermediate_phase_claim')
                or self.flow_scope!='central_unit_source_before_distribution'):
            raise ValueError('Vybraná mezivrstva B8 patří zdrojové centrální jednotce s chladičem bez dalšího zvlhčovače; nepřenáší se do jiných mezí.')
        if (self.cooling_outlet is None) != (self.cooling_outlet_source is None):
            raise ValueError('A cooling outlet and its upstream result source must be provided together.')
        if len({e.service for e in self.generator_energy}) != len(self.generator_energy):
            raise ValueError('Each generation service can be included only once.')
        return self


class InactiveAirTreatmentHour(Model):
    """Explicit off boundary; standby energy is an upstream result, not zero by assumption."""
    zone_id: str = Field(min_length=1, max_length=100)
    hour: int = Field(ge=1, le=8760)
    interval_seconds: Literal[3600] = 3600
    source_basis: Basis
    flow_scope: Literal['single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',
        'central_shared_all_outdoor_balanced_no_duct_leakage_or_exchange','central_shared_balanced_post_recovery_recirculation_tight_ducts']
    site_altitude_m: float = Field(ge=-500, le=9000)
    airflow_m3_h: Literal[0.] = 0.
    standby_method: Literal['externally_calculated_standby']
    standby_delivered_energy_by_carrier_kwh: dict[str, Energy]


def air_treatment(case: AirTreatmentHour | InactiveAirTreatmentHour):
    """Attained cooling boundary, Eq65-66 humidification, Eq82-84/92-93 ledgers.

    Hourly only: no generalization of printed Eq69 beyond its hourly use.
    Equipment capacity is an applicability check, never an invented clamp.
    """
    c = _validated(case)
    if isinstance(c, InactiveAirTreatmentHour):
        return dict(zone_id=c.zone_id, hour=c.hour, interval_seconds=3600, source=AHU_SOURCE,
            operation='inactive_external_standby_boundary', humidification_water_kg=0.,
            final_supply_temperature_c=None, final_supply_humidity_ratio_kg_kg=None,
            ahu_total_delivered_energy_by_carrier_kwh=dict(c.standby_delivered_energy_by_carrier_kwh),
            unresolved_requirements=['PENB_end_use_allocation_of_external_standby_energy'] if any(c.standby_delivered_energy_by_carrier_kwh.values()) else [],
            standby_method=c.standby_method, supply_condition='no_airflow_no_supply_state')
    rho = _density(c.site_altitude_m, 293.)
    dry_mass = rho * c.airflow_m3_h
    cooled = c.cooling_outlet or c.before_cooling
    for index,state in enumerate((c.before_cooling, cooled)):
        approximate=(c.m5_intermediate_boundary is not None and (index==1 or c.cooling_outlet is None
            and c.m5_intermediate_boundary.scope=='ordered_cooling_heating_humidification_no_exact_intermediate_phase_claim'))
        limit=(m5_saturation(c.m5_intermediate_boundary,state.temperature_c)if approximate else humidity_ratio(state.temperature_c,100.,101325.))
        if state.humidity_ratio_kg_kg > limit + 1e-12:
            raise ValueError('Supersaturated AHU boundary requires a phase/condensation model.')
    sensible_cooling = dry_mass * AHU_AIR_CAPACITY_KWH_KG_K * (c.before_cooling.temperature_c - cooled.temperature_c)
    latent_cooling = dry_mass * AHU_EVAPORATION_KWH_KG * (c.before_cooling.humidity_ratio_kg_kg - cooled.humidity_ratio_kg_kg)
    if sensible_cooling < -1e-12 or latent_cooling < -1e-12:
        raise ValueError('Supported cooling boundary must not heat or humidify the air.')
    water = dry_mass * max(c.minimum_supply_humidity_ratio_kg_kg - cooled.humidity_ratio_kg_kg, 0.) if c.humidifier else 0.
    dx = water / dry_mass
    if c.humidifier and water > c.humidifier.maximum_water_kg_h + 1e-12:
        raise ValueError('Eq65 target exceeds documented humidifier capacity; provide an attained upstream device result.')
    latent_added = water * AHU_EVAPORATION_KWH_KG
    delta_t = latent_added / (dry_mass * AHU_AIR_CAPACITY_KWH_KG_K) if isinstance(c.humidifier, AdiabaticHumidifier) else 0.
    after_humidity_t = cooled.temperature_c - delta_t
    if not -80 <= after_humidity_t <= 80 or cooled.humidity_ratio_kg_kg + dx > (m5_saturation(c.m5_intermediate_boundary,after_humidity_t)if c.m5_intermediate_boundary is not None else humidity_ratio(after_humidity_t,100.,101325.)) + 1e-12:
        raise ValueError('Humidifier target cannot be an attained vapour-only supply without a phase/condensation model.')
    required_heat = dry_mass * AHU_AIR_CAPACITY_KWH_KG_K * (c.heater_target_temperature_c + delta_t - cooled.temperature_c)
    if required_heat < -1e-12:
        raise ValueError('The supported reheat stage requires a target at or above the post-humidifier temperature.')
    pump = 0.
    steam_energy = 0.
    carriers = {}
    if isinstance(c.humidifier, SteamHumidifier):
        steam_energy = latent_added
        carriers[c.humidifier.energy_carrier] = steam_energy
    elif isinstance(c.humidifier, AdiabaticHumidifier):
        ratio = water / c.humidifier.design_water_kg_h
        if ratio > 1 + 1e-12:
            raise ValueError('Humidifier pump operation exceeds its design flow; no curve extrapolation is implemented.')
        part_load = 1. if c.humidifier.pump_control == 'NO_CTRL' else ratio ** (2.5 if c.humidifier.pump_control == 'SPEED' else 1.)
        pump = c.humidifier.design_airflow_m3_h * c.humidifier.specific_pump_energy_wh_m3 * part_load / 1000
        carriers['electricity'] = pump
    cooling_total = sensible_cooling + latent_cooling
    thermal = dict(cooling=cooling_total, heating=c.actual_heater_thermal_kwh)
    for e in c.generator_energy:
        if not math.isclose(e.served_thermal_kwh, thermal[e.service], rel_tol=1e-10, abs_tol=1e-10):
            raise ValueError('Generation result does not serve this exact AHU thermal exchange.')
        carriers[e.carrier] = carriers.get(e.carrier, 0.) + e.delivered_kwh
    supplied_services = {e.service for e in c.generator_energy}
    unresolved = [s + '_generation_carrier_energy' for s, q in thermal.items() if q > 1e-12 and s not in supplied_services]
    if cooling_total > 1e-12:
        unresolved.append('cooling_vs_dehumidification_purpose_allocation_Eq81')
    if any(q > 1e-12 for q in (*thermal.values(), steam_energy, pump)):
        unresolved.append('PENB_end_use_allocation_of_AHU_thermal_and_carrier_totals')
    final_t = after_humidity_t + c.actual_heater_thermal_kwh / (dry_mass * AHU_AIR_CAPACITY_KWH_KG_K) + c.supply_fan_temperature_rise_k
    if not -80 <= final_t <= 80:
        raise ValueError('Actual heater/fan result exceeds the supported temperature range.')
    if c.m5_intermediate_boundary is not None and cooled.humidity_ratio_kg_kg+dx>humidity_ratio(final_t,100.,101325.)+1e-12:
        raise ValueError('Skutečný konečný přívod je přesycený; normová mezivrstva B8 není náhradou jeho fázového řešení.')
    result=dict(zone_id=c.zone_id, hour=c.hour, interval_seconds=3600, source=AHU_SOURCE,
        constants=dict(density_kg_m3=rho, altitude_denominator_k=293., air_capacity_kwh_kg_k=AHU_AIR_CAPACITY_KWH_KG_K,
                       evaporation_kwh_kg=AHU_EVAPORATION_KWH_KG),
        cooling_sensible_exchange_kwh=sensible_cooling, cooling_latent_exchange_kwh=latent_cooling,
        cooling_total_exchange_kwh=cooling_total, humidification_water_kg=water,
        humidification_latent_added_kwh=latent_added, humidification_sensible_effect_kwh=-latent_added if delta_t else 0.,
        steam_delivered_energy_kwh=steam_energy, humidifier_auxiliary_electricity_kwh=pump,
        humidifier_temperature_drop_k=delta_t, after_humidifier_temperature_c=after_humidity_t,
        required_reheat_thermal_kwh=max(required_heat, 0.), actual_reheat_thermal_kwh=c.actual_heater_thermal_kwh,
        final_supply_temperature_c=final_t,
        final_supply_humidity_ratio_kg_kg=cooled.humidity_ratio_kg_kg + dx,
        ahu_total_delivered_energy_by_carrier_kwh=carriers, unresolved_requirements=unresolved,
        end_use_allocation='not_calculated; do not post AHU carrier totals as humidity consumption',
        fan_energy_accounting=c.fan_energy_accounting,
        fan_heat_boundary=c.fan_heat_boundary,
        condensation_boundary='vapour_only_no_supersaturated_supply',
        cooling_outlet_method='externally_attained_boundary' if c.cooling_outlet else 'bypassed',
        unimplemented_upstream_methods=['cooling-coil attained state prediction and product/national A8/B8 choices',
                                       'heat/cold generation performance when no source-bound result is supplied'])
    if c.m5_intermediate_boundary is not None:
        result.update(m5_intermediate_boundary=c.m5_intermediate_boundary.model_dump(mode='json'),
            intermediate_exact_phase_claimed=False,final_SUP_existing_physical_saturation_checked=True,
            condensation_boundary='M5_B8_intermediate_approximation_no_exact_phase_claim_final_SUP_physical_checked')
    return result


def bind_central_supply(hour: ZoneHour, treatment: AirTreatmentHour | InactiveAirTreatmentHour):
    """Explicit adapter for future main-path wiring; no annual or thermal run."""
    h, t = _validated(hour), _validated(treatment)
    if (h.zone_id, h.hour) != (t.zone_id, t.hour):
        raise ValueError('AHU result belongs to another zone or hour.')
    if not math.isclose(h.mechanical_flow_m3_h, t.airflow_m3_h, rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError('AHU supply airflow differs from the zone mechanical airflow.')
    if h.site_altitude_m != t.site_altitude_m:
        raise ValueError('AHU and zone must share the documented site altitude.')
    result = air_treatment(t)
    actual = (ActualZoneHour(boundary=h, treatment='unconditioned') if isinstance(t, InactiveAirTreatmentHour)
        else ActualZoneHour(boundary=h, treatment='central',
            actual_mechanical_supply_humidity_ratio_kg_kg=result['final_supply_humidity_ratio_kg_kg'],
            actual_device_source=t.source_basis))
    return dict(air_treatment=result, zone=zone_actual(actual), thermal_temperature_binding='explicit next thermal iteration required',
        flow_binding='same prescribed volumetric flow; each standard retains its own density; no cross-method dry-mass identity is asserted')
