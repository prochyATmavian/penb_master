"""Unit-owned generation, fan and protocol ports, never room device copies."""
import math
from collections import Counter
from copy import deepcopy
import numpy as np
from .penb_active_ahu_models import digest
from . import penb_ahu_temperature_control as temperature_control
from . import penb_steam_carrier as steam_carrier
from . import penb_steam_humidity as steam


def reference_shared_humidity_units(profile, zones, assignments):
    """Select the detailed reference with a common water header and active RH."""
    from .penb_fitout_shared_cooling import DIRECT_SHARED

    terminal_sources = {rule['cooling_source_id'] for uses in assignments.values()
        if (rule := uses.get('cooling', {})).get('network_boundary') == DIRECT_SHARED}
    selected = set()
    for device in profile.devices:
        ident = device.physical_device_id
        if ident not in terminal_sources or device.humidity_control == 'no_room_humidity_control':
            continue
        kinds={zones[t.served_thermal_zone_id]['residential']for t in device.network.terminals}
        if len(kinds)!=1 or zones[device.equipment_owner_room_id]['residential']not in kinds:
            raise ValueError(f'{ident}: rozdílné obytné/neobytné předpisy potřebují vlastní referenční větve a účetní vlastníky; použijte reference_stream_partitions.')
        if (device.reference_recovery_design is None or device.heat_recovery is None
                or device.source.heating_distribution_efficiency not in (.9, 1.)
                or device.source.cooling_distribution_efficiency not in (.85, 1.)):
            raise ValueError(f'{ident}: referenční registr vyžaduje vlastní hodinový návrh ZZT a referenční účinnosti rozvodů.')
        if device.humidifier is not None:
            generator = device.steam_generation
            if (generator is None or not isinstance(generator.performance, steam.ReferenceElectricSteam)
                    or not isinstance(generator.energy_method, steam.SourceDeclaredRatio)
                    or generator.energy_method.useful_output_definition != 'ISO52016-produced-steam-latent-effect'):
                raise ValueError(f'{ident}: tato referenční větev zvlhčování vyžaduje doloženou elektrickou páru s účinností 70 %.')
        selected.add(ident)
    return selected


def coil_energy_ports(active,result,physical,services,role,*,source_calculator=None,reference_humidity_units=()):
    from .penb_active_composition import _coil_cooling_source,coil_service_electricity,physical_sha
    source_calculator=source_calculator or _coil_cooling_source
    profile=active.ahu[role];ids=list(services['zones']);zeros=lambda:np.zeros((len(ids),8760))
    current_physical_sha=physical_sha(physical);current_services_sha=digest(services)
    ports=dict(heating_need=zeros(),humidity_heat_need=zeros(),cooling_electricity=zeros(),
        humidity_electricity=zeros(),ventilation_electricity=zeros(),source_records={},detailed_device_source_records={})
    for device in profile.devices:
        p=device.source;i=ids.index(device.equipment_owner_room_id);book=[]
        if isinstance(device.steam_generation,steam_carrier.Source):
            carrier=device.steam_generation.energy_carrier
            ports.setdefault('humidity_non_electric_carrier_inputs',{}).setdefault(carrier,zeros())
        for k,h in enumerate(result['detailed_device_records'][device.physical_device_id]):
            if (device.physical_device_id in reference_humidity_units
                    and h['actual_unit_supply_m3_h'] and h['actual_unit_extract_m3_h']):
                recovery = h.get('heat_recovery') or {}
                effectiveness = recovery.get('effective_moisture_efficiency45b')
                if effectiveness is None or not math.isclose(effectiveness, .20, rel_tol=0., abs_tol=1e-8):
                    raise ValueError(f'{device.physical_device_id}: referenční ZZT nepotvrdilo 20 % přenosu vlhkosti v hodině {k+1}.')
            ports['heating_need'][i,k]+=h['coil_useful_heat_by_service_kwh']['heating']/p.heating_distribution_efficiency
            ports['humidity_heat_need'][i,k]+=h['coil_useful_heat_by_service_kwh']['humidity']/p.heating_distribution_efficiency
            ports['humidity_electricity'][i,k]+=h['steam_electricity_kwh']+h['humidifier_pump_electricity_kwh']
            for carrier,value in h.get('steam_non_electric_carrier_inputs_kwh',{}).items():
                ports['humidity_non_electric_carrier_inputs'][carrier][i,k]+=value
            ports['ventilation_electricity'][i,k]+=h['auxiliary_ventilation_electricity_kwh']
            needs=h['coil_cooling_by_service_kwh'];total=math.fsum(needs.values());source_need=total/p.cooling_distribution_efficiency
            standalone_reference_humidity=(role!='actual'and p.cooling_method=='CZ-reference-constant-EER'
                and device.physical_device_id not in reference_humidity_units)
            electric,record=source_calculator(p,active=active,physical=physical,role=role,zid=device.physical_device_id,n=k,h=h,
                total=total,source_need=needs['cooling']/p.cooling_distribution_efficiency if standalone_reference_humidity else source_need,
                current_physical_sha=current_physical_sha,current_services_sha=current_services_sha)
            if standalone_reference_humidity:
                from .penb_fitout_humidity import EFFICIENCY
                humidity=needs['humidity']/p.cooling_distribution_efficiency/EFFICIENCY['dehumidification']
                electric+=humidity
                record.update(removed_heat_kwh=source_need,total_electricity_kwh=electric,
                    coil_service_electricity_kwh=dict(cooling=electric-humidity,humidity=humidity),
                    reference_dehumidification_efficiency=EFFICIENCY['dehumidification'])
            split = coil_service_electricity(record,electric,needs)
            ports['cooling_electricity'][i,k]+=split['cooling']
            ports['humidity_electricity'][i,k]+=split['humidity']
            record.update(physical_device_id=device.physical_device_id,energy_allocation_owner_room_id=device.equipment_owner_room_id,
                physical_source_count=record.get('source_count', 1),room_heat_or_duplicate_room_coil_inferred=False)
            book.append(record)
        ports['detailed_device_source_records'][device.physical_device_id]=book
    ports['source_records']=ports['detailed_device_source_records']
    return ports


def reporting_summary(profile,result):
    units=[]
    for d in profile.devices:
        records=result['detailed_device_records'][d.physical_device_id]
        quantities=['served_heating_kwh','served_cooling_kwh','steam_electricity_kwh','humidifier_pump_electricity_kwh',
            'supply_fan_electricity_kwh','extract_fan_electricity_kwh','total_fan_electricity_kwh','auxiliary_ventilation_electricity_kwh','actual_source_total_water_kg_h']
        units.append(dict(physical_device_id=d.physical_device_id,source_device_sha256=digest(d.model_dump(mode='json')),
            equipment_energy_owner_room_id=d.equipment_owner_room_id,source_basis=d.source_basis.model_dump(mode='json'),
            recipient_room_ids=sorted(d.room_ids()),actual_unit_count=1,
            annual={**{q:math.fsum(r[q]for r in records)for q in quantities},
                **{key:{use:math.fsum(r[key][use]for r in records)for use in uses}for key,uses in
                    [('coil_useful_heat_by_service_kwh',('heating','humidity')),('coil_cooling_by_service_kwh',('cooling','humidity'))]}},
            supply_fan_nominal_flow_m3_h=d.supply_fan.nominal_flow_m3_h,extract_fan_nominal_flow_m3_h=d.extract_fan.nominal_flow_m3_h,
            documentary_rating=d.documentary_rating.model_dump(mode='json')if d.documentary_rating else None,
            **(dict(operating_flow_control=dict(method=d.network.operating_flow_control.method,mode=d.network.operating_flow_control.mode,
                source_basis=d.network.operating_flow_control.source_basis.model_dump(mode='json'),
                nominal_supply_flow_m3_h=d.network.operating_flow_control.nominal_supply_flow_m3_h,
                nominal_extract_flow_m3_h=d.network.operating_flow_control.nominal_extract_flow_m3_h))if d.network.operating_flow_control is not None else {}),
            unconditioned_supply_leak_m3=math.fsum(r['air_distribution']['outside_supply_leak_m3_h']for r in records),
            unconditioned_extract_intake_m3=math.fsum(r['air_distribution']['outside_extract_intake_m3_h']for r in records),
            **(dict(outside_supply_bypass_m3=math.fsum(r['air_distribution'].get('outside_supply_bypass_m3_h',0.)for r in records),
                outside_extract_bypass_m3=math.fsum(r['air_distribution'].get('outside_extract_bypass_m3_h',0.)for r in records))if d.network.zero_request_supply_outdoor_bypass is not None or d.network.zero_request_extract_outdoor_bypass is not None else {}),
            fan_source_count=2,room_states_are_not_duplicated_units=True))
        if d.recirculation is not None:
            hours=[r['ducted_recirculation'] for r in records]
            units[-1]['ducted_recirculation']=dict(
                source_basis=d.recirculation.source_basis.model_dump(mode='json'),
                position=d.recirculation.position,
                extract_fan_heat_boundary=d.recirculation.extract_fan_heat_boundary,
                annual_outdoor_intake_m3=math.fsum(h['outdoor_intake_m3_h'] for h in hours),
                annual_return_m3=math.fsum(h['recirculated_m3_h'] for h in hours),
                annual_exhaust_m3=math.fsum(h['exhaust_m3_h'] for h in hours))
        if d.steam_generation is not None and d.steam_generation.room_loss is not None:
            source=d.steam_generation.room_loss
            hours=[r['steam_generator_room_loss']for r in records]
            units[-1]['steam_generator_room_loss']=dict(source=source.model_dump(mode='json'),
                recipient_thermal_zone_id=source.recipient_thermal_zone_id,
                annual_recipient_heat_kwh=math.fsum(h['recipient_convective_heat_w']/1000 for h in hours),
                generation_loss_kwh=math.fsum(h['documented_generation_sensible_loss_kwh']for h in hours),
                existing_auxiliary87_heat_kwh=math.fsum(h['existing_auxiliary87_sensible_heat_kwh']for h in hours),
                additional_purchased_energy_kwh=0.,source_carrier_and_room_gain_are_distinct_ports=True)
        if d.supply_temperature_control is not None:
            units[-1]['supply_temperature_control']=temperature_control.summary(d.supply_temperature_control,records)
        if d.supply_fan_position is not None:
            hours=[r['supply_fan_position']for r in records]
            units[-1]['supply_fan_position']=dict(source=d.supply_fan_position.model_dump(mode='json'),
                air_heat_fraction=d.supply_fan_air_heat_fraction,
                annual={key:math.fsum(h[key]for h in hours)for key in ('actual_same_fan_electricity_kwh','actual_same_fan_air_heat_kwh',
                    'upstream32_heat_kwh','downstream70_heat_kwh','additional_purchased_electricity_kwh')},
                maximum_heat_allocation_residual_kwh=max(abs(h['heat_allocation_residual_kwh'])for h in hours),
                one_physical_position_interpretation_review_required=True,
                same_fan72_already_in_ventilation_once=True,independent_normative_acceptance=False)
        if d.recovery_flow_correction is not None:
            owned_rca=d.recovery_flow_correction.recirculation is not None
            hours=[r['recovery_flow_correction']for r in records]
            units[-1]['recovery_flow_correction']=dict(source=d.recovery_flow_correction.model_dump(mode='json'),
                annual={
                    'supply_fan25_m3':math.fsum(h['flows']['supply_fan25_m3_h']for h in hours),
                    'extract_fan26_m3':math.fsum(h['flows']['extract_fan26_m3_h']for h in hours),
                    'HR_supply_standardized_surplus_m3':math.fsum(h['flows']['supply_HR_standardized_surplus_m3_h']for h in hours),
                    'HR_extract_standardized_surplus_m3':math.fsum(h['flows']['extract_HR_standardized_surplus_m3_h']for h in hours),
                    'standardized_internal_mixing_water_kg':math.fsum(h['standardized_internal_mixing_cut_water_kg_h']for h in hours),
                    'standardized_internal_mixing_sensible_kwh':math.fsum(h['standardized_internal_mixing_sensible_kwh']for h in hours),
                    'standardized_supply_outdoor_water_kg':math.fsum(h['standardized_supply_outdoor_cut_water_kg_h']for h in hours),
                    'standardized_supply_discharge_water_kg':math.fsum(h['standardized_supply_discharge_cut_water_kg_h']for h in hours)},
                normative_outdoor_factor38_range=[min(h['actual_normative_outdoor_factor38']for h in hours),max(h['actual_normative_outdoor_factor38']for h in hours)],
                same_fan72_already_in_ventilation_once=True,core77_not_replaced_by_apparent_mixing_heat=True,
                standardized_cut_is_not_extra_room_humidifier=True,whole_physical_internal_paths_claimed=False,
                independent_normative_acceptance=owned_rca)
            if owned_rca:
                units[-1]['recovery_flow_correction']['actual38_by_hour']=[h['actual_normative_outdoor_factor38']for h in hours]
                units[-1]['recovery_flow_correction']['intentional_recirculation35']=dict(
                    control=d.recovery_flow_correction.recirculation.control,
                    role=d.recovery_flow_correction.recirculation.role,
                    minimum_equation='35b'if d.recovery_flow_correction.recirculation.control=='FIX'else '35a',
                    branch_ports_verified_against_same_distribution=True,
                    zero_core_hours=sum(h['intentional_recirculation35']['zero_core_bypassed']for h in hours),
                    second_physical_return_network_added=False,
                    same_actual38_in_moisture77_79_and_downstream_treatment=True)
            core_hours=[r['heat_recovery']for r in records]
            core_factors=[h['minimum_outdoor_factor35_used_in41_43']for h in core_hours]
            units[-1]['recovery_flow_correction']['minimum35_core_corrections']=dict(
                factor_range=[min(core_factors),max(core_factors)],
                same_owned35_factor_in41_43_and_rotary_D8=all(h['same_owned35_factor_in_core41_43']for h in core_hours),
                not_implicitly_reset_to_one=True)
            if d.recovery_flow_correction.controlled_temperature_interpretation is not None:
                active=[h for h in hours if 'required34'in h]
                requests=[h['required34']['required_HR_supply_temperature_c']for h in active]
                raw=[h['actual39_request']['raw_core39_temperature_request_c']for h in active]
                units[-1]['recovery_flow_correction']['controlled34_36b']=dict(
                    requested_post36b_range_c=[min(requests),max(requests)]if requests else None,
                    actual_core39_request_range_c=[min(raw),max(raw)]if raw else None,
                    active_control_hours=len(active),maximum_actual_post36_residual_k=max((abs(h['actual_post36_temperature_residual_from_request_k'])for h in active),default=0.),
                    full_thermal_probe_is_not_second_energy_input=all(h['full_thermal_capability_probe_only_no_moisture_or_energy_port_used']for h in active),
                    actual_partials_and_core_request_chained_once=True,independent_normative_choice_accepted=owned_rca,
                    **(dict(request36b_and_attained38_are_distinct=True,
                        no_unmetered_heat_when_request_is_outside_attainable_range=True,
                        normative_method='printed34_35_36b_38_39_with_attainment_limits')if owned_rca else {}))
            if d.recovery_flow_correction.adiabatic50_interpretation is not None:
                active=[h for h in hours if 'formal_post50_limit_temperature_c'in h]
                units[-1]['recovery_flow_correction']['adiabatic50']=dict(active_cooling_hours=len(active),
                    unserved_free_cooling50_sensible_kwh=math.fsum(h['unserved_free_cooling50_sensible_kwh']for h in active),
                    actual51_52_preserved_not_replaced_by_ideal50=True,residual_is_request_to_real_downstream_coil_not_extra_free_cold=True,
                    independent_normative_choice_accepted=False)
        if d.extract_adiabatic_cooling is not None:
            spec=d.extract_adiabatic_cooling;hours=[r['heat_recovery']['extract_adiabatic_cooling']for r in records]
            units[-1]['extract_adiabatic_cooling']=dict(source=spec.model_dump(mode='json'),
                annual={key:math.fsum(h[key]for h in hours)for key in ('requested_evaporation_kg_h','actual_evaporated_water_kg_h',
                    'unmet_evaporation_kg_h','signed_extract_sensible_change_kwh','existing_auxiliary_allocation_kwh','additional_electricity_kwh')},
                active_evaporation_hours=sum(h['actual_evaporated_water_kg_h']>0 for h in hours),
                after_fan_51_interpretation_review_required=any(h['after_fan_51_interpretation_review_required']for h in hours),
                actual_water_to_same_extract_before_HR=True,auxiliary_already_in_same_unit87=True,
                same_fan_heat_once=True,independent_normative_acceptance=False)
        if d.cooling_coil is not None:
            from .penb_m5_coil_boundary import NOCTRL
            c=d.cooling_coil
            if c.m5_intermediate_boundary is not None or c.controller==NOCTRL:
                required=[r.get('cooling_request_details',{}).get('required_fluid_inlet61_c')for r in records]
                attained=[r.get('cooling_request_details',{}).get('actual_fluid_inlet_c')for r in records]
                required=[v for v in required if v is not None];attained=[v for v in attained if v is not None]
                units[-1]['cooling_control_boundary']=dict(source=c.model_dump(mode='json'),
                    external_temperature_control_is_not_inferred=c.controller==NOCTRL,
                    required_fluid61_range_c=[min(required),max(required)]if required else None,
                    attained_fluid_range_c=[min(attained),max(attained)]if attained else None,
                    positive_cooling_hours=sum(r['served_cooling_kwh']>0 for r in records),
                    intermediate_B8_approximation_hours=sum(r.get('m5_coil_intermediate_approximation_applied',False)for r in records),
                    final_SUP_physical_check_kept=True,
                    intermediate_exact_phase_claimed=c.m5_intermediate_boundary is None,
                    explicit_NOCTRL53a_M4_source_controller_selected=c.controller==NOCTRL,
                    whole_PENB_accepted=False)
        if isinstance(d.steam_generation,steam_carrier.Source):
            sg=d.steam_generation;receipts=[r.get('steam_generation_receipt')for r in records]
            units[-1]['steam_carrier_source']=dict(method=sg.method,source=sg.model_dump(mode='json'),
                annual={key:math.fsum(r[key]for r in receipts if r is not None)for key in
                    ('generated_water_kg','EN_vapour_energy82_kwh','carrier_input_kwh','raw_generator_input_on_declared_basis_kwh')},
                existing_generator_electric_auxiliaries_not_added_again=True,
                source_capacity_applied_before_actual_water_transport=True,
                input_not_sent_to_room_heating_generator_or_electric_PV_load=True)
        if d.external_casing_leakage is not None:
            spec=d.external_casing_leakage;cases=[r['air_distribution']['actual_unit_external_casing']for r in records]
            units[-1]['external_casing_leakage']=dict(method=spec.method,source_case_sha256=digest(spec.model_dump(mode='json')),
                source_basis=spec.source_basis.model_dump(mode='json'),supply_state_boundary=spec.supply_state_boundary,extract_state_boundary=spec.extract_state_boundary,
                annual_supply_casing_leak_m3=math.fsum(c['supply_casing_leak_reference_m3_h']for c in cases),
                annual_extract_casing_intake_m3=math.fsum(c['extract_casing_leak_reference_m3_h']for c in cases),
                paths=[dict(physical_path_id=p.physical_path_id,side=side,thermal_zone_id=p.thermal_zone_id,source_basis=p.source_basis.model_dump(mode='json'),
                    actual_annual_volume_m3=math.fsum(next(x['actual_reference_flow_m3_h']for x in c[side+'_paths']if x['physical_path_id']==p.physical_path_id)for c in cases))
                    for side,paths in [('supply',spec.supply_paths),('extract',spec.extract_paths)]for p in paths],
                transport_is_subset_of_unit_budget_not_second_room_gain_or_source_input=True)
        if d.ground_air_preheater is not None:
            source=d.ground_air_preheater;hours=[h['ground_air_preheater']for h in records]
            units[-1]['ground_air_preheater']=dict(method=source.method,source_case_sha256=digest(source.model_dump(mode='json')),
                source_basis=source.source_basis.model_dump(mode='json'),heat_transmittance_method=source.heat_transmittance_method,
                pressure_accounting_basis=source.pressure_accounting_basis.model_dump(mode='json'),
                annual={**{key:math.fsum(h[key]for h in hours)for key in ('signed_sensible_ground_heat_kwh','actual_condensate_drain_kg_h')},
                    'preheating_sensible_kwh':math.fsum(max(h['signed_sensible_ground_heat_kwh'],0.)for h in hours),
                    'precooling_sensible_kwh':math.fsum(max(-h['signed_sensible_ground_heat_kwh'],0.)for h in hours)},
                geometry={key:getattr(source,key)for key in ('pipe_inner_diameter_m','pipe_outer_diameter_m','pipe_length_m','identical_parallel_pipes','burial_depth_m')},
                transmittance_basis=source.transmittance_basis.model_dump(mode='json'),
                C5_dimensional_interpretation_review_required=any(h['pipe_C5_dimensional_interpretation_review_required']for h in hours),
                ground_heat_not_added_again_to_M2_or_M3=True,fan_pressure_already_owned_no_second_electricity=True)
            if 'prescribed_energy76'in hours[0]:
                gs=units[-1]['ground_air_preheater'];gh=[h['prescribed_energy76']for h in hours]
                gs['prescribed_energy76']=dict(annual_signed_prescribed_energy_kwh=math.fsum(h['signed_prescribed_energy_kwh']for h in gh),
                    same_actual38_and_ODApreh_state=True,C1_base_performance_not_silently_rescaled=True,
                    not_an_additional_generator_input=True)
        if d.heat_recovery is not None:
            from .penb_detailed_heat_recovery import normative_exhaust_boundary
            spec=d.heat_recovery;hours=[h['heat_recovery']for h in records]
            modular=normative_exhaust_boundary(spec)
            units[-1]['heat_recovery']=dict(method=spec.method,source_case_sha256=digest(spec.model_dump(mode='json')),
                source_basis=spec.source_basis.model_dump(mode='json'),product=spec.model_dump(mode='json'),
                annual={**{key:math.fsum(h[key]for h in hours)for key in ('signed_recovered_sensible_heat_kwh','signed_recovered_latent_heat_kwh','signed_recovered_total_heat77_kwh','extract_upstream_fan_air_heat_kwh')},
                    'recovered_heating_kwh':math.fsum(max(h['signed_recovered_total_heat77_kwh'],0.)for h in hours),
                    'recovered_cooling_kwh':math.fsum(max(-h['signed_recovered_total_heat77_kwh'],0.)for h in hours)},
                maximum_heat_exchange_residual_kwh=None if modular else max(abs(h['heat_exchange_residual_kwh'])for h in hours),
                controlled39_or_indirect48_interpretation_review_required=any(h['controlled39_or_indirect48_interpretation_review_required']for h in hours),
                recovered_heat_already_in_air_not_second_M2_or_M3=True,nominal_efficiency_is_not_seasonal_reference=True,
                extract_fan_heat_is_subset_of_same_fan_electricity=True)
            if modular:
                units[-1]['heat_recovery'].update(exterior_exhaust_physics_claimed=False,
                    exterior_boundary='Table4_prescribed_M5_ports_and_total_outgoing_water_no_attained_exterior_phase',
                    maximum_dry_reference_heat_exchange_residual_kwh=max(abs(h['dry_reference_heat_exchange_residual_kwh'])for h in hours),
                    exterior_diagnostic_names=sorted({name for h in hours for name in h['exterior_exhaust_diagnostics']}),
                    no_exterior_condensate_or_ice_state_inferred=True)
            if spec.extract_downstream_fan_air_heat_fraction is not None:
                hr=units[-1]['heat_recovery']
                hr['annual']['extract_downstream_fan_air_heat_kwh']=math.fsum(h['extract_downstream_fan_air_heat_kwh']for h in hours)
                hr.update(downstream_extract_fan_heat_not_recovered_into_supply=True,
                    downstream_extract_fan_is_same_existing_extract_fan=True,
                    maximum_downstream_extract_fan_sensible_balance_residual_kwh=None if modular else max(abs(h['downstream_extract_fan_sensible_balance_residual_kwh'])for h in hours))
                if modular:hr['maximum_dry_reference_downstream_extract_fan_sensible_balance_residual_kwh']=max(abs(h['dry_reference_downstream_extract_fan_sensible_balance_residual_kwh'])for h in hours)
            if spec.frost_protection.preheater is not None:
                hr=units[-1]['heat_recovery']
                hr['formal77_includes_frost_preheater_heat']=True
                hr['annual']['actual_free_extract_recovery_sensible_heat_kwh']=math.fsum(h['actual_free_extract_recovery_sensible_heat_kwh']for h in hours)
                hr['frost_preheater']=dict(source=spec.frost_protection.preheater.model_dump(mode='json'),
                    annual={key:math.fsum(h['frost_preheater'][key]for h in hours)for key in
                        ('requested_useful_heat_kwh','actual_useful_heat_kwh','electricity90_kwh','unmet_useful_heat_kwh')},
                    useful_heat_already_in_air_not_second_M2_or_M3=True,electricity_once_in_same_ventilation_auxiliary87=True,
                    actual_free_recovery_not_confused_with_formal77=True)
                preheaters=[h['frost_preheater']for h in hours]
                if 'literal90_outdoor_reference_kwh'in preheaters[0]:
                    hr['frost_preheater']['prescribed90']=dict(
                        annual_literal_outdoor_reference_kwh=math.fsum(h['literal90_outdoor_reference_kwh']for h in preheaters),
                        annual_actual_minus_literal_kwh=math.fsum(h['actual90_minus_literal_outdoor_reference_kwh']for h in preheaters),
                        actual_source_input_not_literal_diagnostic_counted_once=True)
                    if 'owned_ground_inlet_not_purchased_again'in preheaters[0]:
                        hr['frost_preheater']['prescribed90']['same_ground_inlet_not_purchased_again']=all(h['owned_ground_inlet_not_purchased_again']for h in preheaters)
            if hasattr(spec,'maximum_rotor_speed_rpm'):
                units[-1]['heat_recovery'].update(
                    defining_D1_speed_interpretation_review_required=any(h['defining_D1_speed_interpretation_review_required']for h in hours),
                    maximum_D1_solution_residual=max(abs(h['defining_D1_solution_residual'])for h in hours),
                    maximum_water_exchange_residual_kg_h=max(abs(h['water_exchange_residual_kg_h'])for h in hours),
                    maximum_total_enthalpy_exchange_residual_kwh=None if modular else max(abs(h['total_enthalpy_exchange_residual_kwh'])for h in hours))
                if spec.speed_solution is not None:
                    units[-1]['heat_recovery']['csn_511613_d1_d3_equivalence_verified'] = all(
                        h['csn_511613_d1_d3_equivalence_verified'] for h in hours)
                if modular:units[-1]['heat_recovery']['maximum_dry_reference_total_enthalpy_exchange_residual_kwh']=max(abs(h['dry_reference_total_enthalpy_exchange_residual_kwh'])for h in hours)
                units[-1]['heat_recovery']['annual'].update(rotor_auxiliary_electricity88a_kwh=math.fsum(h['rotor_auxiliary_electricity88a_kwh']for h in hours),
                    signed_recovered_water_kg=math.fsum(h['water_transfer_kg_h']for h in hours))
                if spec.frost_protection.preheater is not None:
                    controls=[h['rotary_indirect_preheat_control']for h in hours];requests=[h['rotary_indirect_preheat_request34']for h in hours]
                    active_requests=[v for v in requests if 'required34'in v]
                    units[-1]['heat_recovery']['rotary_indirect_preheat']=dict(boundary=spec.indirect_preheat_control_boundary,
                        request_boundary=spec.indirect_preheat_request_boundary,
                        branch_hours=dict(Counter(v['branch']for v in controls)),active34_hours=len(active_requests),
                        maximum_abs_requested_minus_attained_raw_core_k=max(abs(v.get('requested_minus_attained_core_temperature_k',0.))for v in controls),
                        literal_D2_ODApreh_and_actual_frost_state_separate=all(v.get('literal_D2_operand_not_silently_changed_to_frost_outlet',v['branch']=='off_no_two_sided_flow')for v in controls),
                        D5_saturation_uses_outdoor_temperature_as_printed=all(v['D5_saturation_uses_outdoor_temperature_as_printed']for v in controls),
                        same_actual47_and_no_second_90_purchase=all(v['same_actual47_in_speed_and_core']and v['pure_frost_context_not_second90_purchase']for v in controls),
                        no_invented_external_NOCTRL_target=all(not v['no_external_NOCTRL_temperature_request_invented']or not v['required34']['external_AHU_temperature_request_present']for v in active_requests),
                        full_capability_probe_not_second_water_or_energy=all(v['full_capability_probe_is_not_second_water_or_energy']for v in requests),
                        independent_normative_acceptance=False)
            if hasattr(spec,'specific_pump_energy'):
                units[-1]['heat_recovery']['annual'].update(pump_auxiliary_electricity88b_kwh=math.fsum(h['pump_auxiliary_electricity88b_kwh']for h in hours))
                units[-1]['heat_recovery'].update(specific_pump_energy_unit=spec.specific_pump_energy_unit,
                    signed_cooling_part_load88b_kept_literal=True)
                if spec.frost_protection.preheater is not None:
                    units[-1]['heat_recovery']['indirect_preheat_pump']=dict(boundary=spec.indirect_preheat_pump_boundary,
                        source_maximum_free_recovery_output_kw=spec.maximum_free_recovery_output_kw,
                        source_maximum_formal77_output_for88b_kw=spec.maximum_recovery_output_kw,
                        annual_actual_free_recovery_transfer_for_capacity_kwh=math.fsum(h['actual_free_recovery_transfer_for_capacity_kwh']for h in hours),
                        purchased_preheat_not_misclassified_as_free_recovery_capacity=all(h['purchased_preheat_not_misclassified_as_free_recovery_capacity']for h in hours),
                        formal77_including_preheat_used_for_literal88b=all(h['formal77_including_preheat_used_for_literal88b']for h in hours))
            if spec.method=='EN16798-5-1-source-owned-OTHER-recovery45b-v1':
                hr=units[-1]['heat_recovery'];factors=[h['manufacturer_moisture_factor45b']for h in hours if h['manufacturer_moisture_factor45b']is not None]
                hr['annual']['signed_recovered_water_kg']=math.fsum(h['water_transfer_kg_h']for h in hours)
                b7_default=spec.moisture_method is not None
                hr.update(manufacturer_moisture_function45b_source_owned=not b7_default,
                    minimum_actual_moisture_factor45b=min(factors)if factors else None,
                    maximum_actual_moisture_factor45b=max(factors)if factors else None,
                    maximum_total_M5_water_balance_residual_kg_h=max(abs(h['total_M5_water_balance_residual_kg_h'])for h in hours),
                    rotor_motor_or_pump_inferred=False)
                if b7_default:
                    hr['informative_B7_default_used']=all(h['informative_B7_default_used'] for h in hours)
                if spec.frost_control_boundary is not None:
                    requests=[h['OTHER_frost_request34'] for h in hours]
                    hr['OTHER_frost_control']=dict(boundary=spec.frost_control_boundary,
                        active_request_hours=sum('required34' in request for request in requests),
                        capability_probe_used_no_second_energy_or_water=all(
                            request['full_capability_probe_is_not_second_water_or_energy'] for request in requests),
                        attained_inlet_map_used=spec.frost_moisture_function is not None,
                        same_attained_inlet_and_original_44_water=all(
                            h.get('frost_map_uses_attained_inlet') is True and h.get('humidity44_uses_original_ODApreh') is True
                            for h in hours) if spec.frost_moisture_function is not None else None)
                if spec.controlled_moisture_function is not None:
                    paths=[h['actual_recovery_air_path_fraction']for h in hours]
                    hr.update(controlled_manufacturer45b_used=True,actual_recovery_air_path_fraction_range=[min(paths),max(paths)],
                        same_actual39_product_for_moisture45b=all(h['controlled_moisture_function45b_is_same_actual39_product']for h in hours),
                        proportional_thermal_to_moisture_bypass_inferred=any(h['proportional_thermal_to_moisture_bypass_inferred']for h in hours))
            if d.heat_recovery_fan_pressure_allocation is not None:
                units[-1]['heat_recovery']['fan_pressure_allocation89']=dict(source=d.heat_recovery_fan_pressure_allocation.model_dump(mode='json'),
                    annual_allocated_fan_electricity_kwh=math.fsum(h['fan_pressure_allocation89']['allocated_recovery_fan_electricity89_kwh']for h in hours),
                    annual_existing_fan_electricity_kwh=math.fsum(h['fan_pressure_allocation89']['existing_fan_electricity_kwh']for h in hours),
                    additional_purchased_electricity_kwh=0.,already_in_same_fan_book=True)
            if d.recovery_flow_correction is not None:
                hr=units[-1]['heat_recovery'];quantities=[h['prescribed_energy77']for h in hours]
                # Retain the original producer book used by the standardized
                # water cuts. Formal77 is an energy quantity on actual38,
                # not a replacement physical exhaust or a second room gain.
                hr['base_producer_annual']=deepcopy(hr['annual'])
                keys=('signed_recovered_sensible_heat_kwh','signed_recovered_latent_heat_kwh','signed_recovered_total_heat77_kwh','signed_recovered_water_kg')
                hr['annual'].update({key:math.fsum(h[key]for h in quantities)for key in keys})
                hr['annual'].update(recovered_heating_kwh=math.fsum(max(h['signed_recovered_total_heat77_kwh'],0.)for h in quantities),
                    recovered_cooling_kwh=math.fsum(max(-h['signed_recovered_total_heat77_kwh'],0.)for h in quantities))
                factors=[h['actual_outdoor_factor38']for h in quantities]
                hr['prescribed_energy77']=dict(actual38_range=[min(factors),max(factors)],
                    air_density_kg_m3=quantities[0]['air_density_kg_m3'],air_capacity_kwh_kgk=quantities[0]['air_capacity_kwh_kgk'],
                    annual={key:math.fsum(h[key]for h in quantities)for key in ('prescribed_recovery_air_volume_m3','volume_temperature_difference_m3_k','volume_humidity_difference_m3')},
                    same_actual38_and_raw_core_states=True,base_producer_book_retained=True,
                    not_extra_M2_or_M3_heat=True,not_a_microscopic_exhaust_water_claim=True)
                if d.recovery_flow_correction.recirculation is not None:
                    hr['prescribed_energy77']['actual38_sha256']=digest(factors)
                if spec.frost_protection.preheater is not None:
                    hr['annual']['actual_free_extract_recovery_sensible_heat_kwh']=math.fsum(q['actual_outdoor_factor38']*h['actual_free_extract_recovery_sensible_heat_kwh']for q,h in zip(quantities,hours))
                if hasattr(spec,'specific_pump_energy'):
                    hr['prescribed_energy77']['same_prescribed77_and_actual38_in_pump88b']=all(h['same_prescribed77_and_actual38_in_pump88b']for h in hours)
                owned_rca=d.recovery_flow_correction.recirculation is not None
                rc=units[-1]['recovery_flow_correction'];rc['prescribed_energy79']=dict(installed=owned_rca,
                    annual_signed_prescribed_energy_kwh=math.fsum(h['recovery_flow_correction']['prescribed_energy79']['signed_prescribed_energy_kwh']for h in records),
                    absent_RCA_not_inferred_from_leakage_coefficient=True,
                    same_actual38_in_recovery_and_return_energy=True)
                if owned_rca:
                    rc['prescribed_energy79'].update(air_density_kg_m3=quantities[0]['air_density_kg_m3'],
                        air_capacity_kwh_kgk=quantities[0]['air_capacity_kwh_kgk'],
                        volume_temperature_difference_m3_k=math.fsum(h['recovery_flow_correction']['prescribed_energy79']['volume_temperature_difference_m3_k']for h in records),
                        actual38_sha256=digest(factors))
        if d.fan_operating_control is not None:
            units[-1]['fan_product_operating_method']=dict(method=d.supply_fan.product_performance.method,
                control=d.fan_operating_control.model_dump(mode='json'),
                products={side:fan.product_performance.model_dump(mode='json')for side,fan in [('SUP',d.supply_fan),('ETA',d.extract_fan)]},
                electricity_already_in_unit_and_ventilation_book_once=True,actual_product_is_not_a_Czech_reference=True)
        if d.normative_generation_loss is not None:
            spec=d.normative_generation_loss;losses=[r['normative_generation_loss']for r in records]
            units[-1]['normative_generation_loss']=dict(method=spec.method,source_case_sha256=digest(spec.model_dump(mode='json')),
                source_basis=spec.source_basis.model_dump(mode='json'),location=spec.location,recipient_thermal_zone_id=spec.recipient_thermal_zone_id,
                M2_heat_allocation=spec.M2_heat_allocation,heat_allocation_basis=spec.heat_allocation_basis.model_dump(mode='json'),
                annual={key:math.fsum(r[key]for r in losses)for key in ['generation_loss_kwh','recoverable_M2_heat_kwh',
                    'supply_conduction_kwh','extract_conduction_kwh','supply_leakage_kwh','extract_leakage_kwh','M3_coil_heat_added_again_kwh']},
                actual_air_recipient_room_ids=sorted(d.air_room_ids()),heat_only_recipient_room_ids=sorted(spec.room_ids()-d.air_room_ids()),
                signed_heat_sent_once_to_M2_not_added_to_M3=True,whole_physical_building_water_closure_claimed=False)
    return dict(role=profile.role,source_profile_sha256=result['source_profile_sha256'],implementation_sha256=result['implementation_sha256'],
        devices=units,source_unit_count=len(units),room_state_count=len(profile.zones),
        **(dict(reference_virtual_stream_partitions=[p.model_dump(mode='json')for p in profile.reference_stream_partitions],
            unit_count_basis='virtual_reference_treatment_streams_not_actual_installed_unit_count')if profile.reference_stream_partitions else {}),
        passive_rooms_not_installed_AHUs=True,balanced_background_retained=True,
        water_maximum_global_residual_kg=result['moisture_network_audit']['maximum_global_balance_residual_kg'],
        full_normative_network_accepted=False,can_issue=False)


def project_reporting(profile,ports,table,summaries,require):
    """Actual G inventory: one physical unit, source energy owner, real rooms.

    Consumes the already calculated service book; does not solve or approve a
    national method, infer nameplates from peaks, or copy units into rooms.
    """
    book=ports.get('active_AHU');sha=digest(profile.model_dump(mode='json'))
    if (not isinstance(book,dict)or book.get('system_id')!=profile.system_id or book.get('source_profile_sha256')!=sha
            or set(book.get('zones',{}))!={z.zone_id for z in profile.zones}):
        raise ValueError('Detailed G inventory needs its own complete current actual source book.')
    distribution=book.get('detailed_distribution')
    if (not isinstance(distribution,dict)or distribution.get('role')!='actual' or distribution.get('source_profile_sha256')!=sha
            or [(d.get('physical_device_id'),d.get('source_device_sha256'))for d in distribution.get('devices',[])]!=
            [(d.physical_device_id,digest(d.model_dump(mode='json')))for d in profile.devices]):
        raise ValueError('Detailed G inventory lost a physical unit, source device or actual/reference role.')
    for device,item in zip(profile.devices,distribution['devices']):
        rating=device.documentary_rating
        row=dict(system_id=profile.system_id,physical_device_id=device.physical_device_id,role='actual',kind='active_AHU',
            source_basis=device.source_basis.model_dump(mode='json'),generation_method=profile.method,source_profile_sha256=sha,
            source_book_sha256=book.get('source_book_sha256'),source_device_sha256=item['source_device_sha256'],
            nominal_flow_m3_h=rating.nominal_supply_flow_m3_h if rating else None,
            nominal_output_origin=rating.origin if rating else 'missing',
            nameplate_source_basis=rating.source_basis.model_dump(mode='json')if rating else None,
            nameplate_estimate_note=rating.estimate_note if rating else None,
            fan_electricity_owner='one_physical_device_supply_extract_budget_before_room_allocation',
            seasonal_recovery_efficiency=0.,recovery_method='source_documented_absent_no_invented_heat_recovery',
            recipient_room_ids=sorted(device.room_ids()),
            zones=[dict(zone_id=device.equipment_owner_room_id,role='energy_allocation_owner_not_duplicate_room_coil',
                annual=deepcopy(item['annual']),sensible_operating_effectiveness=0.,moisture_operating_effectiveness=0.,
                recovery_source_basis=device.unit_air_boundary_basis.model_dump(mode='json'))],
            energy_allocation_owner_room_id=device.equipment_owner_room_id,annual_physical_unit=deepcopy(item['annual']),
            actual_unit_count=1,supply_fan_nominal_flow_m3_h=item['supply_fan_nominal_flow_m3_h'],
            extract_fan_nominal_flow_m3_h=item['extract_fan_nominal_flow_m3_h'],
            outside_supply_leak_m3=item['unconditioned_supply_leak_m3'],outside_extract_intake_m3=item['unconditioned_extract_intake_m3'])
        for key in ('outside_supply_bypass_m3','outside_extract_bypass_m3'):
            if key in item:row[key]=item[key]
        if 'operating_flow_control'in item:row['operating_flow_control']=deepcopy(item['operating_flow_control'])
        if 'supply_temperature_control'in item:row['supply_temperature_control']=deepcopy(item['supply_temperature_control'])
        if 'steam_carrier_source'in item:row['steam_carrier_source']=deepcopy(item['steam_carrier_source'])
        if 'cooling_control_boundary'in item:row['cooling_control_boundary']=deepcopy(item['cooling_control_boundary'])
        if 'external_casing_leakage'in item:row['external_casing_leakage']=deepcopy(item['external_casing_leakage'])
        if 'normative_generation_loss'in item:row['normative_generation_loss']=deepcopy(item['normative_generation_loss'])
        if 'fan_product_operating_method'in item:row['fan_product_operating_method']=deepcopy(item['fan_product_operating_method'])
        if 'ground_air_preheater'in item:row['ground_air_preheater']=deepcopy(item['ground_air_preheater'])
        if 'heat_recovery'in item:
            row['heat_recovery']=deepcopy(item['heat_recovery'])
            if 'extract_adiabatic_cooling'in item:row['extract_adiabatic_cooling']=deepcopy(item['extract_adiabatic_cooling'])
            row.update(seasonal_recovery_efficiency=None,recovery_method=device.heat_recovery.method)
            row['zones'][0].update(sensible_operating_effectiveness=None,
                recovery_effectiveness_boundary='own_current_hourly_product_not_single_seasonal_scalar',
                nominal_component_temperature_effectiveness=device.heat_recovery.nominal_temperature_effectiveness,
                recovery_source_basis=device.heat_recovery.source_basis.model_dump(mode='json'))
            if hasattr(device.heat_recovery,'nominal_moisture_effectiveness'):
                row['zones'][0].update(moisture_operating_effectiveness=None,
                    nominal_component_moisture_effectiveness=device.heat_recovery.nominal_moisture_effectiveness)
        if 'supply_fan_position'in item:row['supply_fan_position']=deepcopy(item['supply_fan_position'])
        if 'recovery_flow_correction'in item:row['recovery_flow_correction']=deepcopy(item['recovery_flow_correction'])
        fields=[] if rating else ['nominal_flow_m3_h','nameplate_source_basis']
        for key,installed in [('nominal_heating_output_kw',device.heating_coil is not None),('nominal_cooling_output_kw',device.cooling_coil is not None),('nominal_humidifier_input_kw',device.humidifier is not None)]:
            row[key]=getattr(rating,key)if rating else None
            if key=='nominal_humidifier_input_kw'and isinstance(device.steam_generation,steam_carrier.Source):
                row[key]=device.steam_generation.maximum_generator_input_kw
                row['humidifier_generator_rating_source_basis']=device.steam_generation.rating_basis.model_dump(mode='json')
            if installed and row[key]is None:fields.append(key)
        require(row,'active_AHU.'+device.physical_device_id,fields);table['active_AHU'].append(row)
        dehumidification=device.cooling_coil is not None and device.humidity_control!='no_room_humidity_control'
        if device.humidifier is not None or dehumidification:
            humidity=dict(system_id=profile.system_id,physical_device_id=device.physical_device_id,role='actual',
                zone_id=device.equipment_owner_room_id,recipient_room_ids=sorted(device.air_room_ids()),humidification_installed=device.humidifier is not None,
                dehumidification_installed=dehumidification,humidifier=device.humidifier.model_dump(mode='json')if device.humidifier else None,
                steam_generation=device.steam_generation.model_dump(mode='json')if device.steam_generation else None,
                annual=deepcopy(item['annual']),generation_factor=None,generation_method='source_bound_physical_unit_humidity_ports',
                nominal_input_kw=row['nominal_humidifier_input_kw'],source_profile_sha256=sha)
            if 'steam_carrier_source'in row:humidity['steam_carrier_source']=deepcopy(row['steam_carrier_source'])
            require(humidity,'humidity.'+device.physical_device_id,['nominal_input_kw']if device.humidifier and humidity['nominal_input_kw']is None else [])
            table['humidity'].append(humidity)
    for vent in table.get('ventilation',[]):
        zid=vent.get('zone_id')
        if zid in {z.zone_id for z in profile.zones}:
            units=[d.physical_device_id for d in profile.devices if zid in d.air_room_ids()]
            vent.update(active_system_id=profile.system_id,physical_unit_ids=units,room_is_not_duplicate_AHU=True,
                heat_recovery_active_choice='source_bound_detailed_recovery'if any(d.heat_recovery is not None for d in profile.devices if d.physical_device_id in units)else 'source_documented_absent',
                declared_heat_recovery_efficiency=None if any(d.heat_recovery is not None for d in profile.devices if d.physical_device_id in units)else 0.,active_AHU_source_profile_sha256=sha)
    summaries['ventilation'].update(present=True,kind='active_AHU',generation_method=profile.method,active_system_id=profile.system_id,
        physical_unit_count=len(profile.devices),fan_energy_counted_once=True)
    for use in ('heating','cooling','humidity'):
        summaries[use]['active_AHU_useful_ports_by_zone']={zid:dict(
            coil_useful_heat_kwh=row['annual'].get('coil_useful_heat_by_service_kwh',{}).get(use,0.),
            coil_useful_cooling_kwh=row['annual'].get('coil_cooling_by_service_kwh',{}).get(use,0.),
            steam_electricity_kwh=row['annual'].get('steam_electricity_kwh',0.)if use=='humidity'else 0.,
            humidifier_pump_electricity_kwh=row['annual'].get('humidifier_pump_electricity_kwh',0.)if use=='humidity'else 0.)for zid,row in book['zones'].items()}
    if any(d.cooling_coil is not None for d in profile.devices):summaries['cooling'].update(present=True,active_AHU_cooling_installed=True)
    if table['humidity']:
        summaries['humidity'].update(present=True,kind='source_bound_active_humidity',generation_method='source_bound_physical_unit_humidity_ports')
        table['humidity_declared_method_available']=True


def heat_distribution_rows(design,ports):
    from .penb_detailed_ahu_models import AnnualDetailedAHU
    p=AnnualDetailedAHU.model_validate(design);book=ports['active_AHU'];summary=book.get('detailed_distribution');rows=[];totals=dict(heating=0.,humidity=0.)
    if (not isinstance(summary,dict)or summary.get('role')!='actual' or summary.get('source_profile_sha256')!=digest(design)
            or [(d.get('physical_device_id'),d.get('source_device_sha256'))for d in summary.get('devices',[])]!=
                [(d.physical_device_id,digest(d.model_dump(mode='json')))for d in p.devices]):
        raise ValueError('The M5 distribution rows require their own complete current physical-unit source summary.')
    for device,record in zip(p.devices,summary['devices']):
        eta=device.source.heating_distribution_efficiency
        useful=record['annual']['coil_useful_heat_by_service_kwh']
        if set(useful)!=set(totals):raise ValueError('The physical-unit heat ledger has different service purposes.')
        for use,q in useful.items():
            if type(q)not in (int,float)or not math.isfinite(q)or q<0:raise ValueError('Invalid physical-unit useful heat quantity.')
            totals[use]+=q/eta
            if q:rows.append(dict(system_id=p.system_id,physical_device_id=device.physical_device_id,
                zone_id=device.equipment_owner_room_id,service=use,useful_coil_heat_kwh=q,distribution_efficiency=eta,
                generator_heat_request_kwh=q/eta,distribution_basis=device.source.heating_distribution_basis.model_dump(mode='json'),
                room_emission_efficiency_applicable=False,air_distribution_loss_applied_again=False))
    for use,field in [('heating','heating_coil_generator_need_kwh'),('humidity','humidity_coil_generator_need_kwh')]:
        expected=ports[field]
        if type(expected)not in (int,float)or not math.isfinite(expected)or not math.isclose(totals[use],expected,rel_tol=1e-11,abs_tol=1e-7):
            raise ValueError('Physical-unit distribution rows differ from consumed generator heat ports.')
    return rows


def formal_fan_rows(systems):
    """Two sourced fan rows per real unit, not a fictitious balanced SFP.

    The Annex4 presentation's row label is a physical fan identifier here;
    actual thermal ownership and recipients are explicit separate operands.
    """
    from .penb_detailed_ahu_models import AnnualDetailedAHU
    from .penb_ventilation_fans import per_fan_power_w
    raw=systems['active_systems_design'];design=raw['ahu']['actual'];p=AnnualDetailedAHU.model_validate(design)
    ports=systems['active_systems_source_ports'];book=ports['active_AHU'];summary=book.get('detailed_distribution');rows=[]
    if (ports.get('role')!='actual' or ports.get('design_sha256')!=digest(raw) or not isinstance(summary,dict)
            or book.get('source_profile_sha256')!=digest(design)or summary.get('role')!='actual' or summary.get('source_profile_sha256')!=digest(design)
            or [(d.get('physical_device_id'),d.get('source_device_sha256'))for d in summary.get('devices',[])]!=
                [(d.physical_device_id,digest(d.model_dump(mode='json')))for d in p.devices]):
        raise ValueError('Formal fan rows require the complete consumed actual physical-unit inventory.')
    total=0.
    for device,record in zip(p.devices,summary['devices']):
        for side,product,flows,field in [('SUP',device.supply_fan,device.network.actual_supply_duct_inlet_m3_h,'supply_fan_electricity_kwh'),
                ('ETA',device.extract_fan,device.network.actual_extract_duct_outlet_m3_h,'extract_fan_electricity_kwh')]:
            if device.casing_flow_source() is not None:
                from .penb_ahu_envelope_leakage import at
                factors=(device.casing_flow_source().supply_casing_correction if side=='SUP'else device.casing_flow_source().extract_casing_correction)
                flows=[q*at(factors,k)for k,q in enumerate(flows)]
            if (side=='SUP'and device.recirculation is not None
                    and device.recirculation.upstream_supply_fan_flow is not None):
                flows=[q-ret for q,ret in zip(flows,device.recirculation.return_reference_flow_m3_h,strict=True)]
            annual=record['annual'][field]
            if device.fan_operating_control is None:
                expected=math.fsum(per_fan_power_w(q,product.nominal_flow_m3_h,product.per_fan_specific_power_ws_m3)/1000 for q in flows)
            else:
                from . import penb_ahu_fan_products as fan_products
                c=device.fan_operating_control
                expected=math.fsum(fan_products.hour(product.product_performance,c,actual_unit_flow_m3_h=q,
                    maximum_terminal_part_load=(fan_products.maximum_terminal_part_load(device.network,k,c.terminal_design_maximum_supply_by_ventilation_zone_m3_h)
                        if c.fan_control=='MIN_PRES'else None))['electricity_kwh']for k,q in enumerate(flows))
            if type(annual)not in (int,float)or not math.isfinite(annual)or not math.isclose(annual,expected,rel_tol=1e-11,abs_tol=1e-8):
                raise ValueError('Formal actual fan energy differs from its consumed own operating flow/product.')
            control=device.network.operating_flow_control
            hours=(math.fsum(control.operation_fraction[k]for k,q in enumerate(flows)if q>0)
                if control is not None and control.mode!='NO_CTRL'else sum(q>0 for q in flows))
            volume=math.fsum(flows);total+=annual
            rows.append(dict(zone_id=device.physical_device_id+':'+side,reporting_row_kind='physical_fan_not_thermal_zone',
                physical_device_id=device.physical_device_id,thermal_zone_owner_id=device.equipment_owner_room_id,served_room_ids=sorted(device.air_room_ids()),
                nominal_flow_m3_h=product.nominal_flow_m3_h,operating_mean_flow_m3_h=volume/hours if hours else 0.,runtime_percent=hours/8760*100,
                annual_mwh=annual/1000,seasonal_recovery_efficiency=None if device.heat_recovery is not None else 0.,
                recovery_basis=('Doložená fyzická jednotka s vlastním hodinovým ZZT v samostatném G; samostatný skutečný ventilátor 'if device.heat_recovery is not None else 'Doložená fyzická jednotka bez ZZT; samostatný skutečný ventilátor ')+side+
                    ('; vlastní výrobkové funkce72–75, uvedené SFP je skutečná roční elektřina dělená objemem, nikoli jmenovité SFP výrobku.'if device.fan_operating_control is not None else ''),
                system_sfp_ws_m3=(product.per_fan_specific_power_ws_m3 if device.fan_operating_control is None else annual*3.6e6/volume if volume else 0.),
                **(dict(sfp_basis='actual_annual_electricity_over_actual_volume_not_product_nominal_SFP',fan_product_method=product.product_performance.method,
                    actual_product_source_basis=product.product_performance.source_basis.model_dump(mode='json'),
                    product_fan_control=device.fan_operating_control.fan_control,product_system_type=device.fan_operating_control.system_type)if device.fan_operating_control is not None else {}),
                fan_count=1,control_factor=1.,
                source_basis=product.product_basis.model_dump(mode='json'),source_profile_sha256=digest(design),
                operating_time_basis='source_operation_fraction_with_actual_positive_flow'if control is not None else 'positive_hourly_source_flow_no_subhourly_schedule_supplied',
                source_control_mode=control.mode if control is not None else 'source_supplied_actual_series',
                auxiliary_electricity_excluded=True,unbalanced_flows_not_replaced_by_average=True))
    # Additional source-owned auxiliaries have a separate budget; they must
    # not silently become per-fan electricity or a changed product SFP.
    auxiliary=ports['additional_ventilation_electricity_kwh']
    if not math.isclose(total+auxiliary,systems['end_uses']['ventilation'],rel_tol=1e-11,abs_tol=1e-7):
        raise ValueError('Formal fan plus separate auxiliary budget differs from consumed ventilation service energy.')
    return rows
