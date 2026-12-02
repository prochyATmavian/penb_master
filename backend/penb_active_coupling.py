"""Couple attained active supply/moisture and service heat to the native RC model."""
import math
import numpy as np
from . import epb_building,penb_internal_gains
from . import penb_active_composition as composition
from . import penb_pipeline_services

MAX_ITERATIONS=40
JOINT_EMISSION_ERROR = 'Hodinové sdílení EN 15316-2 s aktivní VZT vyžaduje zónový soupis, podporovaný suchý ohřev přívodu a jeden společný kotel s deklarovanou účinností.'


def _joint_heating_air_path(profile):
    from . import penb_active_ahu_annual, penb_detailed_ahu_models

    if isinstance(profile, penb_active_ahu_annual.AnnualAHU):
        if any(zone.cooling_coil is not None or zone.humidifier is not None
                or zone.moisture_recovery_efficiency != 0. for zone in profile.zones):
            return False
        if not profile.central_groups:
            return all(zone.heating_coil is not None for zone in profile.zones)
        if len(profile.central_groups) != 1:
            return False
        group, = profile.central_groups
        recirculation = group.recirculation
        return (len(group.room_ids) >= 2 and set(group.room_ids) == {zone.zone_id for zone in profile.zones}
            and recirculation is not None
            and recirculation.supply_temperature_control == 'controlled'
            and recirculation.heat_recovery_control == 'NO_CTRL'
            and recirculation.recovery_control_applicability == 'no_frost_no_ground_preheater_tight_balanced_product_domain'
            and any(zone.zone_id == group.equipment_owner_room_id and zone.heating_coil is not None
                    for zone in profile.zones))
    if not isinstance(profile, penb_detailed_ahu_models.AnnualDetailedAHU) or len(profile.devices) != 1:
        return False
    device, = profile.devices
    return (len({t.served_thermal_zone_id for t in device.network.terminals}) >= 2
        and device.heating_coil is not None and device.supply_target_temperature_c is not None
        and device.humidity_control == 'no_room_humidity_control'
        and (device.heat_recovery is None or device.has_recirculating_recovery())
        and all(item is None for item in (
            device.cooling_coil, device.humidifier, device.ground_air_preheater,
            device.casing_flow_source(), device.extract_adiabatic_cooling, device.network.operating_flow_control)))


def validate_emission_configuration(configuration, active):
    """Select only the actual shared-heating route with an invariant supply port."""
    from . import penb_fitout_heat_water, penb_fitout_humidity

    profile = active.ahu.get('actual')
    heating = configuration.heating
    equivalent_air=active.emission_air_boundary is not None
    if (configuration.heating_emissions_by_zone is None or (not equivalent_air and not _joint_heating_air_path(profile))
            or not {zone.zone_id for zone in profile.zones} <= configuration.zones.keys()
            or active.supply_ducts.get('actual') or active.chp
            or heating.kind != 'boiler' or heating.seasonal_gas_heating is not None
            or heating.fuel_energy_basis != 'net_calorific_value'
            or configuration.heating_supply is not None or configuration.shared_heating_dhw_supply is not None
            or configuration.heating_circuits or configuration.combined_stratified_store is not None
            or configuration.pv.thermal_preheater is not None or configuration.pv.immersion_kw
            or any(penb_fitout_heat_water.bind(configuration)) or penb_fitout_humidity.validate_configuration(configuration)
            or (not equivalent_air and any(any(zone.additional_room_convective_gain_w)
                or any(zone.minimum_zone_rh_percent) or min(zone.maximum_zone_rh_percent) != 100.
                for zone in profile.zones))):
        raise ValueError(JOINT_EMISSION_ERROR)
    if getattr(profile, 'central_groups', None):
        supplies = active.coil_supplies['actual']
        if len({s.heating_distribution_efficiency for s in supplies}) != 1:
            raise ValueError('Jeden recirkulační registr musí mít jednu účinnost teplovodního rozvodu od společného kotle.')


def verify_emission_supply(pair, active, configuration, services, fresh_ahu):
    """Reproduce the attained supply on the adjusted setpoints before accepting it."""
    from . import penb_detailed_ahu_models

    if active.emission_air_boundary is not None:
        from . import penb_emission_air_boundary
        penb_emission_air_boundary.verify(active.emission_air_boundary,pair,fresh_ahu)
        return

    adjusted = epb_building.Building.model_validate(pair['physical_inputs']['adjusted'])
    adjusted_ahu = composition.predict_ahu(
        active, configuration, services, adjusted, pair['thermal_results']['adjusted'], 'actual')
    difference = composition.supply_difference(fresh_ahu, adjusted_ahu)
    profile = active.ahu['actual']
    # The EN 15316-2 temperature correction changes the rotor's speed and
    # passive moisture transfer. Only sensible ports enter this dry heating pair.
    passive_rotor = (isinstance(profile, penb_detailed_ahu_models.AnnualDetailedAHU)
        and len(profile.devices) == 1 and profile.devices[0].has_recirculating_rotor_speed_control()
        and not fresh_ahu.get('local_humidity_zone_ids') and not adjusted_ahu.get('local_humidity_zone_ids'))
    if (not fresh_ahu['all_requested_states_met'] or fresh_ahu['requirements']
            or not adjusted_ahu['all_requested_states_met'] or adjusted_ahu['requirements']
            or difference['temperature_k'] >= 1e-7 or difference['flow_m3_h'] >= 1e-9
            or difference['direct_gain_w'] >= 1e-6
            or (not passive_rotor and difference['humidity_kg_kg'] >= 1e-10)):
        raise ValueError('Společný výpočet sdílení a VZT vyžaduje pokrytý a shodný dosažený přívod při obou teplotních zadáních.')
    for zone in adjusted.zones:
        applied = zone.active_ahu_supply
        fresh = fresh_ahu['bound_supply_by_zone'].get(zone.id)
        replayed = adjusted_ahu['bound_supply_by_zone'].get(zone.id)
        if applied is not None and (applied.duct_pressure_airflow != fresh.duct_pressure_airflow
                or fresh.duct_pressure_airflow != replayed.duct_pressure_airflow):
            raise ValueError('Společný výpočet sdílení a VZT vyžaduje stejný tlakový recept přívodu a odvodu v obou tepelných průchodech.')


def coupled_systems(case,services,configuration,*,active_systems,is_reference=False,
        reference_purpose=None,progress=None,compiled=None,cooling=None,solar_context=None):
    role=reference_purpose if is_reference else 'actual'
    joint_emission = not is_reference and (configuration.heating_emissions_by_zone is not None
        or configuration.heating_emission is not None)
    if joint_emission:
        from . import penb_emission_network
        validate_emission_configuration(configuration, active_systems)
        if cooling is not None:
            raise ValueError(JOINT_EMISSION_ERROR)
        if solar_context is not None:
            from .penb_solar_service_handoff import require_emission
            require_emission(solar_context['system'],configuration,active_systems)
    source_compiled=compiled or dict(services=services)
    composition.validate_origin(active_systems,configuration,source_compiled,role,case)
    reference_solar_system = None
    if is_reference:
        from . import penb_solar_shared_reference
        reference_solar_system = penb_solar_shared_reference.selected(source_compiled)
    cooling_origin=None
    if cooling is not None:
        from . import penb_pipeline_technologies as tech
        if (cooling.role!=role or cooling.physical_input_sha256!=composition.physical_sha(case)
                or cooling.services_sha256!=tech.network.digest(services)):
            raise ValueError('The room cooling source does not belong to the original active-system case.')
        cooling_origin=dict(source_profile_sha256=tech.network.digest(cooling.model_dump(mode='json')),
            original_physical_input_sha256=composition.physical_sha(case),services_sha256=cooling.services_sha256)
    original=composition.normalize_active_base(case,active_systems,services,role)
    gains={z.id:np.zeros(8760) for z in original.zones}
    applied_ahu=None
    for iteration in range(MAX_ITERATIONS):
        if progress:progress(iteration)
        current=composition.physical_with_ports(original,applied_ahu,gains,configuration,solar_context=solar_context,role=role)
        emission_pair = penb_emission_network.calculate(current, configuration, fixed_active_supply=True) if joint_emission else None
        thermal=emission_pair['thermal_results']['original'] if joint_emission else epb_building.calculate(current,include_hourly=True)
        fresh_ahu=composition.predict_ahu(active_systems,configuration,services,current,thermal,role)
        current_cooling=cooling
        if cooling is not None:
            raw_cooling=cooling.model_dump(mode='json');raw_cooling['physical_input_sha256']=composition.physical_sha(current)
            current_cooling=tech.AnnualCooling.model_validate(raw_cooling)
        systems=penb_pipeline_services.calculate(thermal,services,configuration,case=current,cooling=current_cooling,
            reference=is_reference,reference_purpose=reference_purpose,active_systems=active_systems,ahu_result=fresh_ahu,solar_context=solar_context,
            reference_solar_system=reference_solar_system,heating_emission=emission_pair)
        if cooling_origin is not None:
            systems['selected_cooling_fixed_point_binding']=dict(cooling_origin,
                current_physical_input_sha256=current_cooling.physical_input_sha256,
                rebinding='Only server-derived active-supply/internal-gain physical input hash; declared source operands unchanged.')
        next_gains={z:np.asarray(systems['recoverable_zone_kwh'][z]) for z in gains}
        error=max(float(np.max(abs(next_gains[z]-gains[z]))) for z in gains)
        supply_error=composition.supply_difference(applied_ahu,fresh_ahu)
        closed=(error<1e-6 and supply_error['temperature_k']<1e-7 and supply_error['flow_m3_h']<1e-9
            and supply_error['direct_gain_w']<1e-6 and supply_error['humidity_kg_kg']<1e-10)
        if closed:
            if joint_emission:
                verify_emission_supply(emission_pair, active_systems, configuration, services, fresh_ahu)
            if fresh_ahu is not None and any(not row['matches_declared_heating_fraction']
                    for row in fresh_ahu.get('detailed_reference_recovery_audit',{}).values()):
                raise ValueError('Výsledný hodinový návrh podrobného referenčního ZZT nepotvrdil vlastní roční parametr vytápění.')
            mix={z.id:dict(method=penb_internal_gains.METHOD,
                recoverable_convective_fraction=.4 if any(h.internal_convective_fraction is not None for h in original.zones[i].hours) else z.internal_convective_fraction,
                explicit_base_mix=any(h.internal_convective_fraction is not None for h in original.zones[i].hours),
                annual_added_recoverable_heat_kwh=float(gains[z.id].sum()),
                annual_final_convective_heat_kwh=math.fsum(h.internal_gains_w*(z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction) for h in z.hours[744:])/1000,
                annual_final_radiant_heat_kwh=math.fsum(h.internal_gains_w*(1-(z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction)) for h in z.hours[744:])/1000,
                physical_hourly_input_contains_final_mixture=True,recoverable_heat_amount_and_iteration_unchanged=True,
                full_normative_validation=False) for i,z in enumerate(current.zones)}
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=mix,applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()},
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error,
                active_supply_iteration_difference=supply_error,applied_ahu_result=applied_ahu,
                current_ahu_result=fresh_ahu,active_normalized_base=original,
                active_origin_physical_input_sha256=composition.physical_sha(case),
                **(dict(heating_emission_pair=emission_pair,heating_emission_audit=systems['heating_emission_audit'])
                    if joint_emission else {}))
        gains=next_gains;applied_ahu=fresh_ahu
    raise ArithmeticError('Active supply, moisture and service-to-room heat did not reach their separate convergence limits.')
