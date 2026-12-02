"""Bounded method overlay for the source-owned active-system pipeline.

The original report remains authoritative for every unrelated method. New
source equations, fresh fixed-point integrity and selected reference rules
have separate proofs. An installed device, vendor match or caller flag is
never an approval of the complete building or unsupported combinations.
"""
from copy import deepcopy
import hashlib
import math
from pathlib import Path

from . import penb_verification_scope as closed
from . import penb_active_systems as designs
from . import penb_active_acceptance as binding
from . import penb_active_core_preservation as preservation
from . import penb_active_ahu_annual as ahu
from . import penb_chp_annual as chp
from . import penb_chp_national as national
from . import penb_active_chp_bridge as chp_bridge
from . import penb_steam_humidity as steam
from . import penb_active_composition as composition

METHOD = 'source-reviewed-bounded-active-systems-method-overlay-v1'
# Preserve the existing variant-review API by forwarding the original
# disclosure decision, never duplicating or relaxing its closed equations.
REFERENCE_FLOOR_MINIMUM_ID=closed.REFERENCE_FLOOR_MINIMUM_ID
REFERENCE_FLOOR_MINIMUM_SCOPE=closed.REFERENCE_FLOOR_MINIMUM_SCOPE
reference_floor_minimum_notice_is_disclosed=closed.reference_floor_minimum_notice_is_disclosed
PASS = 'verified_component_for_declared_scope'
ACCEPTED = {PASS, 'not_applicable'}
PINS = {
    'penb_active_ahu_annual.py': 'a722e26f9ee85737cf8bd65990f8a85fab9d76541af85e7e3770586a4a403921',
    'penb_active_ahu_models.py': 'd4c8f643b279456ae54ec491f6ae05d6bdf107297fffb37ad2cc8b70246b147a',
    'penb_humidity_path.py': 'cf6bf48caf5ebc6962c9d15fd25ecfaadf64ef16db6a9a633d1a8decf4af21b5',
    'penb_steam_humidity.py': 'ea924ad5c541a521a6f0ab6984821b0ec6d8d6490b8316cc799034f4c3766cf0',
    # Electrical bus extraction preserves the reviewed annual gross and NET ledgers.
    'penb_chp_annual.py': '72a000c4215a5c48f050500b3e24702c7116ae2c8fe4237045456b3b66a3deff',
    # Onsite solar heat stays in the service ledger, outside the fuel/import boundary.
    'penb_chp_national.py': '500ecac6f130ebf3b30bf5d38cb911f803d16073dbc8188835907066a132642d',
    'penb_active_chp_bridge.py': 'f30a4328760d201a2fea65ebf1c0de203f968a2d1d8af25f479ae23dcfe1e4ae',
}
EVIDENCE = [
    'ČSN EN16798-5-1:2020 selected53–70,80–84; source-owned attained thermal/water ports',
    'ČSN EN ISO52016-1:2019 6.5.14,Table20/B20; latent h_we2466000J/kg',
    '264/2020 effective222/2024 §2(h),§4(6),Annex1Table1; referenceHU.70,DHU.65,moisture.20',
    'ČSN EN15316-4-4:2018 selected repaired demand/test-point method; ISO52000-1:2018+Opr1:2023 9.6.6.2.3,11.6.3,AnnexE',
]


def _close(a,b,label):
    binding._close(a,b,label)


def _pins(names):
    bad=[]
    for name in names:
        observed=hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()
        if observed!=PINS[name]:bad.append('unreviewed_source_revision:'+name)
    return bad


def _row(ident,reason,*,accepted=False,applicability='present',scope='selected_active_method',evidence=None):
    return dict(id=ident,applicability=applicability,
        status='not_applicable' if applicability=='absent' else PASS if accepted else 'method_evidence_missing',
        scope=scope,reason=reason,evidence=evidence or EVIDENCE)


def _features(compiled,source_document):
    """Absence comes from source facts, never from zero predicted energy."""
    result=deepcopy(compiled.get('pipeline_input_features') or {})
    legacy=(compiled.get('input_review') or {}).get('features') or {}
    result.update({k:v for k,v in legacy.items() if type(v) is bool})
    if source_document is not None:
        from . import penb,penb_workflow
        # The normal source workflow owns accepted/conflicting input selection.
        current=penb_workflow.report(source_document).get('features',{})
        result.update({k:v for k,v in current.items() if type(v) is bool})
    return result


def _references(configuration,compiled):
    from .penb_assessment_calc import reference_plan
    from .penb_reference_calculation import build_references
    plan=reference_plan(compiled,configuration)
    return build_references(compiled,configuration,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts)


def _moisture_boundary_used(active,zone_id):
    """Installed humidity service, regardless of its annual predicted use.

    A dry H-only AHU still transports water, but its selected heating source
    method does not thereby claim the national humidity-service method.
    Conversely an installed humidifier remains used scope in a mild year.
    """
    for profile in active.ahu.values():
        from . import penb_detailed_ahu_models as detailed
        if detailed.selected(profile):
            if detailed.humidity_installed(profile,zone_id):return True
            continue
        for zone in profile.zones:
            if zone.zone_id!=zone_id:continue
            if (zone.humidifier is not None or zone.steam_generation is not None
                    or zone.cooling_coil is not None and any(x<100 for x in zone.maximum_zone_rh_percent)):
                return True
    return False


def _unattributed_direct_AHU_gain_ports(active):
    """Do not infer absence from an annual cancellation or zero net gain."""
    return [role+':'+z.zone_id for role,p in active.ahu.items() for z in p.zones
        if any(v!=0. for v in z.additional_room_convective_gain_w)]


def _dry_heater_with_room_cooling(profile, physical):
    """Selected continuous, sensible-only active supply with separate room cooling."""
    if profile.method != ahu.METHOD or profile.central_groups or profile.moisture_network:
        return False
    if len(profile.zones) != 1 or len(physical.zones) != 1:
        return False
    z, = profile.zones
    room, = physical.zones
    return (z.zone_id == room.id and room.heating_capacity_w > 0 and room.cooling_capacity_w > 0
        and any(h.heating_enabled for h in room.hours) and any(h.cooling_enabled for h in room.hours)
        and z.flow_scope == 'single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split'
        and z.heating_coil is not None and z.cooling_coil is None and z.humidifier is None
        and z.steam_generation is None and z.moisture_recovery_efficiency == 0.
        and not any(z.minimum_zone_rh_percent) and all(rh == 100. for rh in z.maximum_zone_rh_percent)
        and not any(z.internal_water_kg_h) and not any(z.additional_room_convective_gain_w)
        and z.fan_heat_method == 'source_documented_zero_outside_air'
        and not any(z.supply_fan_temperature_rise_k) and room.pressure_infiltration is None
        and room.signed_room_system_heat is None and room.active_ground_airflow_seed is None)


def _verify_dry_heater(configuration, compiled, active, role, case):
    """Recompute the selected dry equations without the annual AHU producer."""
    from . import penb_reference_ventilation as reference
    from .penb_reference_ventilation_acceptance import _expected_fan
    from .penb_project_adapter import reference_service_flows

    z, = active.ahu[role].zones
    room, = case['physical_input'].zones
    supply, = active.coil_supplies[role]
    services = compiled['pipeline_active_original_services']
    service = (services if role == 'actual' else reference_service_flows(services))['zones'][z.zone_id]
    flows = service['mechanical_flow_m3_h']
    if min(flows) <= 0 or flows != service['outdoor_flow_m3_h']:
        raise ValueError('Dry register review requires continuous balanced outdoor flow.')
    if (supply.zone_id != room.id or supply.heating_source != 'building_heating_plant'
            or supply.cooling_method != 'absent_no_cooling_or_dehumidification'):
        raise ValueError('Dry register review requires a separate sourced heating port and no AHU cooling.')
    coil = z.heating_coil
    if role == 'actual':
        fans = [q * service['fan_count'] * service['fan_sfp_ws_m3'] / 3_600_000. for q in flows]
    else:
        facts = reference.zone_facts(configuration, purpose=role, zone_id=room.id)
        if (not facts or not facts.residential or facts.combined_hourly_air_treatment_basis is None
                or facts.combined_hourly_air_treatment_basis != z.reference_hourly_recovery_method_basis
                or z.reference_annual_heating_recovery_efficiency != 0. or z.sensible_recovery_efficiency != 0.
                or not all(f == 1. for f in z.recovery_operation_fraction)):
            raise ValueError('The dry residential reference needs its own hourly source and 0% recovery.')
        installed, = active.ahu['actual'].zones
        actual_coil = installed.heating_coil
        if (actual_coil is None or z.site_altitude_m != installed.site_altitude_m
                or z.supply_target_temperature_c != installed.supply_target_temperature_c
                or coil.maximum_fluid_inlet_c != actual_coil.maximum_fluid_inlet_c
                or coil.available_useful_capacity_kw != actual_coil.available_useful_capacity_kw
                or coil.temperature_efficiency != actual_coil.temperature_efficiency):
            raise ValueError('The dry reference must retain the non-prescribed controller and coil parameters.')
        fan = facts.fan_design
        if fan is None or fan.fan_count != service['fan_count'] or max(flows) > fan.nominal_flow_m3_h:
            raise ValueError('Missing or conflicting source-declared reference fan design.')
        actual_nameplate = active.ahu_nameplates.get('actual')
        if actual_nameplate is not None and fan.nominal_flow_m3_h != actual_nameplate.nominal_supply_flow_m3_h:
            raise ValueError('The reference nominal fan flow differs from the installed design.')
        fans = _expected_fan(flows, fan.nominal_flow_m3_h, fan.fan_count)
    rho = 1.204 * (1. - .00651 * z.site_altitude_m / 293.) ** 4.255
    hours = case['thermal']['hourly']
    rows = case['current_ahu_result']['zones'][room.id]['hourly']
    systems = case['systems']
    generator_heat = []
    for i, (hour, state, row, system, q, fan_energy) in enumerate(zip(
            room.hours[744:], hours, rows, systems['hourly'], flows, fans, strict=True)):
        room_air = state['zones'][room.id]['air_temperature_c']
        before = hour.temperature_c + z.sensible_recovery_efficiency * z.recovery_operation_fraction[i] * (
            room_air - hour.temperature_c)
        heat_capacity = rho * q * .000279
        target = z.supply_target_temperature_c[i]
        water_limited_rise = coil.temperature_efficiency * (coil.maximum_fluid_inlet_c[i] - before)
        rise = max(0., min(target - before, water_limited_rise, coil.available_useful_capacity_kw[i] / heat_capacity))
        useful = heat_capacity * rise
        aux = z.auxiliary_electricity_kwh[i] if z.auxiliary_accounting == 'additional_ventilation_electricity' else 0.
        for observed, expected, label in (
            (row['before_coils_temperature_c'], before, 'dry register inlet temperature'),
            (row['supply_temperature_c'], before + rise, 'dry register supply temperature'),
            (row['requested_heating_kwh'], heat_capacity * max(0., target - before), 'dry register requested heat'),
            (row['served_heating_kwh'], useful, 'dry register useful heat'),
            (row['coil_useful_heat_by_service_kwh']['heating'], useful, 'register heating service'),
            (row['coil_useful_heat_by_service_kwh']['humidity'], 0., 'register humidity service'),
            (row['coil_unallocated_reheat_kwh'], 0., 'register unallocated reheat'),
            (row['served_cooling_kwh'], 0., 'register cooling service'),
            (system['ventilation_kwh'], fan_energy + aux, 'register ventilation electricity'),
        ):
            _close(observed, expected, f'{role} hour {i+1} {label}')
        if role != 'actual':
            _close(system['cooling_kwh'], 0., f'{role} hour {i+1} residential delivered cooling')
        generator_heat.append(useful / supply.heating_distribution_efficiency)
    _close(systems['active_systems_source_ports']['heating_coil_generator_need_kwh'],
        math.fsum(generator_heat), f'{role} register generator-side useful heat')


def _ahu_method(configuration,compiled,active,role,case,proof):
    reasons=_pins(['penb_active_ahu_annual.py','penb_active_ahu_models.py','penb_humidity_path.py','penb_steam_humidity.py'])
    if role in getattr(active,'supply_ducts',{}):reasons.append('post_AHU_distribution_requires_its_own_independent_normative_acceptance')
    profile=active.ahu[role]
    if profile.method!=ahu.METHOD:reasons.append('unsupported_annual_AHU_method')
    if not proof['verified']:reasons.extend(proof['reasons'])
    physical=case['physical_input']
    if (len(physical.zones)!=1 or physical.partition_coupling!='uncoupled_iso52016'
            or physical.partitions or physical.internal_masses or physical.air_links or physical.thermal_links
            or physical.external_unconditioned or physical.directed_airflow is not None):
        reasons.append('active_AHU_whole_method_requires_selected_single_zone_without_other_air_or_mass_network')
    if (proof['verified'] and _dry_heater_with_room_cooling(profile, physical)
            and all(reason.startswith('unreviewed_source_revision:') for reason in reasons)):
        try:
            _verify_dry_heater(configuration, compiled, active, role, case)
        except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as error:
            return [str(error)]
        # Direct source-equation/result proof covers this dry port only.
        return []
    if reasons:return reasons
    current=case['current_ahu_result'];services=compiled['pipeline_active_original_services']
    for z in profile.zones:
        if z.flow_scope!='single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split':
            reasons.append('unsupported_active_AHU_flow_topology')
        if z.steam_generation is not None:
            sg=z.steam_generation
            if sg.energy_method is None:reasons.append('steam_useful_input_boundary_missing')
            if role!='actual':
                if (not isinstance(sg.energy_method,steam.SourceDeclaredRatio)
                        or sg.energy_method.useful_output_definition!='ISO52016-produced-steam-latent-effect'
                        or not isinstance(sg.performance,steam.ReferenceElectricSteam)):
                    reasons.append('reference_steam_requires_ISO_generated_latent_useful_port_over_point70')
        if role=='actual':continue
        zone=next(p for p in physical.zones if p.id==z.zone_id)
        if zone.cooling_capacity_w>0 and any(h.cooling_enabled for h in zone.hours) or z.cooling_coil is not None:
            reasons.append('combined_reference_H_C_or_dehumidification_needs_its_own_current_method_choice')
        if z.humidifier is not None and z.steam_generation is None:
            reasons.append('reference_adiabatic_humidification_generation_boundary_not_selected_by_this_scope')
        eta=0. if services['zones'][z.zone_id]['residential'] else .30
        moisture_used=_moisture_boundary_used(active,z.zone_id)
        if z.reference_annual_heating_recovery_efficiency!=eta or z.sensible_recovery_efficiency!=eta:
            reasons.append('reference_H_recovery_coefficients_not_exact_0_30_current_air_scope')
        if moisture_used and (z.reference_annual_moisture_recovery_efficiency!=.20 or z.moisture_recovery_efficiency!=.20):
            reasons.append('reference_used_humidity_recovery_coefficients_not_exact_20')
        from . import penb_reference_ventilation
        if penb_reference_ventilation.fan_design_for(configuration,purpose=role,zone_id=z.zone_id) is None:
            reasons.append('reference_fan_source_nominal_design_missing')
        previous=current['zones'][z.zone_id]['post_warmup_humidity_ratio']
        density=1.204*(1-.00651*z.site_altitude_m/288.)**4.255
        for i,row in enumerate(current['zones'][z.zone_id]['hourly']):
            q=services['zones'][z.zone_id]['mechanical_flow_m3_h'][i]
            if q:
                if z.recovery_operation_fraction[i]!=1.:
                    reasons.append('reference_annual_H_coefficient_must_not_be_source_bypassed_in_used_hour');break
                outdoor=zone.hours[744+i].temperature_c
                air=case['thermal']['hourly'][i]['zones'][z.zone_id]['air_temperature_c']
                _close(row['before_coils_temperature_c'],outdoor+eta*(air-outdoor),'Reference current-air H coefficient')
                if moisture_used:
                    xe=row['actual_zone']['outdoor_humidity_ratio_kg_kg']
                    _close(row['before_coils_humidity_ratio_kg_kg'],xe+.20*(previous-xe),'Reference moisture coefficient')
                if z.steam_generation is not None and z.cooling_coil is None:
                    generated=density*q*max(row['supply_humidity_ratio_kg_kg']-row['before_coils_humidity_ratio_kg_kg'],0.)
                    _close(row['steam_electricity_kwh'],generated*2466000/3600000/.70,'Reference produced-steam useful/input ratio')
            previous=row['actual_zone']['actual_humidity_ratio_kg_kg']
    return sorted(set(reasons))


def _chp_method(active,role,case,proof):
    reasons=_pins(['penb_chp_annual.py','penb_chp_national.py','penb_active_chp_bridge.py'])
    if not proof['verified']:reasons.extend(proof['reasons'])
    if role!='actual':reasons.append('no_Czech_reference_CHP_source_replacement_selected_by_this_overlay')
    profile=active.chp[role];system=case.get('systems',{})
    if profile.method!=chp.METHOD or profile.profile.fuel_code!='NG' or profile.fuel_carrier!='gas':
        reasons.append('only_source_reviewed_current_NG_CHP_source_selected_here')
    physical=system.get('CHP_annual_physical');policy=system.get('CHP_national_accounting')
    combined=system.get('CHP_PV_composition')
    if (not isinstance(physical,dict) or physical.get('method')!=chp.METHOD
            or not isinstance(policy,dict) or policy.get('method')!=national.METHOD
            or not isinstance(combined,dict) or combined.get('method')!=chp_bridge.METHOD):
        reasons.append('current_annual_CHP_physical_national_and_residual_source_books_required')
    elif physical['annual']['backup_heat_required_kwh']!=0.:
        reasons.append('nonzero_CHP_backup_needs_its_own_used_source_method_proof')
    return sorted(set(reasons))


def _chp_selected_statutory_rule(active,role,case,proof):
    """Review the declared on-site criterion and the separate Czech index.

    ISO52000 Eq4–7 consumes established allocation factors, not a universal
    national number. This selected criterion is independently derived from
    attained same-hour NET electric and useful heat outputs. Czech delivered
    service consumption is then weighted under §5(1), with own generated
    electricity considered under §5(2)(b)(1). It is not silently replaced by
    the physical meter-import book or a district-heat allocation convention.
    """
    from .penb_normative import CZ_NREN
    reasons=_chp_method(active,role,case,proof)
    result=dict(verified=False,reasons=reasons,criterion_is_not_a_Czech_default=True,
        mathematical_or_vendor_match_is_not_a_national_method_approval=True,
        same_hour_NET_energy_criterion_recomputed=False,
        statutory_delivered_to_primary_identity_recomputed=False,
        used_output_hours=0,unused_no_resource_hours=0,
        maximum_criterion_roundoff=0.,maximum_statutory_identity_roundoff_kwh=0.,
        source_locators=['ČSN EN ISO52000-1:2018+Opr1:2023 §9.6.6.2.3 Eq4–7, same heat/electricity criterion, NET product note1.',
            '264/2020 effective222/2024 §4(1),(2),(8),(9)(a); §5(1),(2)(b)(1),(4); Annex3.'],
        whole_PENB_accepted=False,can_issue=False)
    if reasons:return result
    policy=active.chp_national[role]
    if policy.allocation_criterion!='energy_output_proportional_for_lower_constant_thermal_and_electric_ratio_regime':
        reasons.append('unreviewed_on_site_CHP_allocation_criterion')
    if policy.national_delivered_rule!='gross_EPB_electric_service_plus_CHP_fuel_minus_excluded_production_resources':
        reasons.append('unreviewed_Czech_statutory_delivered_rule')
    if reasons:return result
    physical=case['systems']['CHP_annual_physical']
    account=case['systems']['CHP_national_accounting']
    s=physical['series'];a=account['series']
    electrical=physical['current_downstream_ports']['electrical_load_by_service']
    aw=policy.a_W if isinstance(policy.a_W,list) else [policy.a_W]*8760
    aq=policy.a_Q if isinstance(policy.a_Q,list) else [policy.a_Q]*8760
    gross=physical['electrical_output_boundary']=='gross_product_output_with_separate_auxiliary'
    if (gross and policy.generator_auxiliary_boundary!='gross_product_with_external_auxiliary_service_consumption'
            or not gross and policy.generator_auxiliary_boundary!='NET_production_internal_aux_already_counted_only_terminal_deficit_is_external'):
        reasons.append('declared_CHP_product_and_indexed_auxiliary_boundaries_differ')
    if policy.fuel_carrier!='gas' or CZ_NREN['gas']!=1. or CZ_NREN['electricity']!=2.1:
        reasons.append('unreviewed_current_Czech_factor_or_fuel_selection')
    if reasons:return result
    eps=64*math.ulp(1.)
    delivered=account['delivered_carrier_end_use_series_kwh']
    for i in range(8760):
        heat=s['useful_heat_output_kwh'][i];net=s['usable_NET_electricity_kwh'][i]
        fuel=s['fuel_input_lhv_kwh'][i];total=math.fsum([heat,net])
        if total:
            w=net/total;q=1.-w
            error=max(abs(aw[i]-w),abs(aq[i]-q))
            result['maximum_criterion_roundoff']=max(result['maximum_criterion_roundoff'],error)
            if error>eps:
                reasons.append('declared_CHP_fractions_do_not_match_current_same_hour_NET_output_energy_criterion');break
            result['used_output_hours']+=1
        elif fuel or s['external_generator_auxiliary_kwh'][i] or s['generator_auxiliary_grid_input_kwh'][i]:
            # E6/E7 source weights alone distribute heat purposes; they do
            # not establish an otherwise undefined heat/electric criterion.
            reasons.append('positive_zero_output_CHP_standby_needs_its_own_source_criterion_proof');break
        else:
            result['unused_no_resource_hours']+=1
        used=s['EPB_self_use_kwh'][i];outside=math.fsum([s['non_EPB_self_use_kwh'][i],s['physical_grid_export_kwh'][i]])
        excluded=fuel*aw[i]*outside/net if net else 0.
        _close(a['excluded_CHP_fuel_lhv_kwh'][i],excluded,'Current §4(9a) excluded production resources')
        retained=fuel-excluded
        _close(a['retained_CHP_fuel_lhv_kwh'][i],retained,'Current retained CHP fuel')
        indexed_aux=s['external_generator_auxiliary_kwh'][i] if gross else s['generator_auxiliary_grid_input_kwh'][i]
        aux_grid=s['generator_auxiliary_grid_input_kwh'][i]
        weighted=math.fsum(v[i]*CZ_NREN[k] for k,uses in delivered.items() for v in uses.values())
        # §5 own-generation benefit occurs once after the statutory gross
        # service index. GROSS source auxiliaries may consume that generation;
        # NET-included ones are not added and credited a second time.
        own_adjustment=(used+indexed_aux-aux_grid)*CZ_NREN['electricity']
        expected_A=weighted-own_adjustment
        observed=a['primary_step_A_kwh'][i]
        _close(observed,expected_A,'Statutory weighted delivered minus same-hour own-generated electricity')
        error=abs(observed-expected_A)
        result['maximum_statutory_identity_roundoff_kwh']=max(result['maximum_statutory_identity_roundoff_kwh'],error)
        # This is the optional additional grid-substitution step. The StepA
        # production resources have already been excluded and are not credited
        # a second time as a fresh optional benefit.
        export=s['physical_grid_export_kwh'][i]
        factor=account['source_resource_factors_step_A'][i]
        extra=(CZ_NREN['electricity']-(factor or 0.))*export if policy.export_benefit_selection=='claim_actual_grid_export_only' else 0.
        _close(a['nonrenewable_primary_kwh'][i],observed-extra,'Separate optional StepB grid substitution')
    result['verified']=not reasons
    result['same_hour_NET_energy_criterion_recomputed']=not reasons
    result['statutory_delivered_to_primary_identity_recomputed']=not reasons
    return result


def _aggregate_gas_plant(configuration,compiled,active,role,case):
    """Reuse the existing source proof on the sum of actual generator ports.

    This algebraic source-demand view is never a replacement thermal solve.
    Only the boiler proof sees the equivalent room load; the actual native
    case, all AHU state/coil books and purpose ledgers remain unchanged.
    """
    from . import penb_systems,penb_shared_constant_gas_proof as gas
    evidence=configuration.shared_constant_gas_evidence
    reference=role!='actual';purpose=role if reference else None
    heating_only = not configuration.hot_water.enabled and configuration.shared_heating_dhw_supply is None
    if heating_only:
        if reference and purpose not in (configuration.reference_heating_evidence or {}):
            return False, 'The active register needs the reference pump operating mean, schedule and distribution boundary for this purpose.'
        if not reference and configuration.heating.seasonal_gas_heating is None:
            return False, 'The active register and room heating need a source-evidence route for the heating-only boiler and circulation pump.'
    elif evidence is None:
        return False,'The active coil heating source needs its own existing source-evidence route.'
    try:
        thermal=deepcopy(case['thermal']);services=compiled['pipeline_active_original_services']
        distribution=.9 if reference else configuration.heating.distribution_efficiency
        emission=.88 if reference else configuration.heating.emission_efficiency
        supplies={r.zone_id:r for r in active.coil_supplies[role]}
        for zid,row in case['current_ahu_result']['zones'].items():
            for i,h in enumerate(row['hourly']):
                if heating_only and h['coil_useful_heat_by_service_kwh']['humidity'] != 0.:
                    raise ValueError('The heating-only boiler review cannot take an allocated humidity service.')
                generator_port=math.fsum(h['coil_useful_heat_by_service_kwh'].values())/supplies[zid].heating_distribution_efficiency
                original=thermal['hourly'][i]['zones'][zid]['power_w']
                thermal['hourly'][i]['zones'][zid]['power_w']=max(original,0.)+generator_port*distribution*emission*1000
        if heating_only:
            from . import penb_seasonal_gas
            actual=case['systems']
            if reference:
                reviewed=penb_seasonal_gas.verify_reference(configuration,thermal,actual,purpose=purpose)
            else:
                capacity=configuration.heating.seasonal_gas_heating.boiler.nominal_output_kw
                peak=max(math.fsum(zone['power_w'] for zone in hour['zones'].values()) / (1000.*distribution*emission)
                    for hour in thermal['hourly'])
                if peak > capacity + 1e-8:
                    raise ValueError('The source-declared boiler output does not cover the combined hourly generator load.')
                reviewed=penb_seasonal_gas.verify_actual(configuration,thermal,actual)
            return reviewed['status']=='accepted_bounded_component', (
                'The heating-only boiler and pump are verified against the hourly room plus register generator demand.')
        expected=penb_systems.calculate(thermal,services,configuration,reference=reference,reference_purpose=purpose)
        reviewed=gas.verify(configuration,thermal,services,expected,evidence,purpose=purpose)
        actual=case['systems'];fuel=actual['carrier_end_uses_kwh'].get('gas',{})
        expected_fuel=expected['carrier_end_uses_kwh'].get('gas',{})
        _close(fuel.get('heating',0.)+fuel.get('humidity',0.),expected_fuel.get('heating',0.),'Sum of original room and AHU generator fuel')
        _close(fuel.get('dhw',0.),expected_fuel.get('dhw',0.),'Original DHW source fuel')
        return reviewed['status']==PASS,'Existing declared constant gas H/TV source is verified on the algebraic sum of independently reproduced room and AHU generator-side demands.'
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as error:
        return False,str(error)


def alternative_context(calculated,source_active_systems):
    """Ephemeral current-source anchor for the H gate, never a saved PASS.

    The published result gets its complete evidence workflow from the fresh
    pipeline preview. During computation/variant review the recorded source
    design is supplied directly by the current compiler, before rebinding.
    """
    if not calculated.get('chp_alternative_cases'):return None
    source=designs.ActiveSystems.model_validate(source_active_systems)
    return dict(calculated,evidence_workflow=dict(active_systems_intake=dict(
        active_systems_sha256=designs.digest(source.model_dump(mode='json')))))


def _alternative_method(configuration,active,context):
    from . import penb_chp_alternative as paired,penb_measures
    rows=configuration.alternative_assessments
    if (len(rows)!=4 or len({r.id for r in rows})!=4 or
            {r.system for r in rows}!={'renewables','cogeneration','district_heat','heat_pump'}):
        raise ValueError('The H comparison must retain all four distinct alternative families.')
    ids={r.id for r in rows}
    if set(active.alternative_chp)-ids:raise ValueError('An H proposal has no source assessment.')
    if context is None:raise ValueError('The proposed CHP H upgrade has no current post-steps-1–3 pair context.')
    reviews={}
    for item in rows:
        if item.id in active.alternative_chp:
            record=context.get('chp_alternative_cases',{}).get(item.id,{})
            source=record.get('review_context',{}).get('source_active_systems')
            if source is None or paired._active_operands(source)!=paired._active_operands(active):
                raise ValueError('The H pair does not retain the current sourced plant and candidate operands.')
            review=paired.review_from_result(context,configuration,item.id)
            if review.get('verified') is not True:
                raise ValueError('Fresh post-steps-1–3 CHP H comparison failed: '+'; '.join(review.get('reasons',[])))
            reviews[item.id]=review
        elif penb_measures.calculate(item)['status']!='technically_infeasible':
            raise ValueError('Another technically feasible H family needs its own accepted energy/economic method.')
    return reviews


def report(configuration,compiled,system_cases=None,reference_capacity_acceptance=None,source_document=None,*,chp_alternative_context=None):
    features=_features(compiled,source_document)
    view=dict(compiled,input_review={**(compiled.get('input_review') or {}),'features':features})
    raw=compiled.get('pipeline_active_systems')
    if raw is None:
        from . import penb_legacy_scope_preservation
        from . import penb_sale_reference_scope
        return penb_sale_reference_scope.report_overlay(
            penb_legacy_scope_preservation.report(configuration,view,system_cases=system_cases,
                reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document),
            configuration,view,source_document=source_document)
    result=closed.report(configuration,view,system_cases=system_cases,
        reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document)
    if any(raw.get(k) for k in ('local_generation','cold_storage','local_generation_network')):
        from . import penb_local_cold_main
        return penb_local_cold_main.scope_overlay(result,configuration,compiled,
            system_cases,source_document=source_document)
    result=deepcopy(result);components={r['id']:r for r in result['components']};changed=set();reviews={};methods={}
    def put(row):
        components[row['id']]=row;changed.add(row['id'])
    try:
        active=designs.ActiveSystems.model_validate(raw)
        refs=_references(configuration,compiled)
        roles=['actual','classification']+(['requirement'] if refs.get('requirement') is not None else [])
        cases=system_cases or {};keys={'actual':'actual','classification':'reference','requirement':'reference_requirement'}
        for role in roles:
            row=cases.get(keys[role]);original=compiled['actual'] if role=='actual' else refs[role]['case']
            if role not in set(active.ahu)|set(active.chp):continue
            proof=(binding.evaluate(configuration,dict(compiled,actual=original),row or {},
                reference=role!='actual',purpose=role if role!='actual' else None))
            reviews[role]=proof
            for name,profiles,function in [('active_AHU',active.ahu,_ahu_method),('annual_CHP',active.chp,_chp_method)]:
                if role not in profiles:continue
                if not proof['verified']:reasons=proof['reasons']
                else:
                    reasons=(function(configuration,compiled,active,role,row,proof) if name=='active_AHU'
                        else function(active,role,row,proof))
                methods[(name,role)]=not reasons
                put(_row(name+'_'+role,'; '.join(reasons) if reasons else
                    'Current source equations, attained states, carrier/service ports and role-specific physical boundary are freshly verified in this selected scope.',
                    accepted=not reasons,scope='selected_single_zone_attained_AHU_ports' if name=='active_AHU' else 'NG_heat_led_CHP_physical_and_explicit_resource_account_algebra'))
                if name=='annual_CHP':
                    criterion=_chp_selected_statutory_rule(active,role,row,proof)
                    result.setdefault('CHP_selected_statutory_method_reviews',{})[role]=criterion
                    put(_row('CHP_Czech_allocation_choice_'+role,
                        'The source-declared same-hour NET-output energy criterion and statutory delivered→primary own-generation identity are independently reproduced; this is an explicit selected method, not a Czech default.'
                        if criterion['verified'] else '; '.join(criterion['reasons']),
                        accepted=criterion['verified'],scope='selected_on_site_NET_output_energy_criterion_and_Czech_service_index',
                        evidence=criterion['source_locators']))
        kernel=preservation.review()
        result['active_core_preservation']=kernel
        # Reuse the *original* passive proof for cases which do not use AHU.
        if 'actual' not in active.ahu and kernel['verified']:
            passive=preservation.passive_review(configuration,view,system_cases)
            result['actual_ventilation_acceptance']=passive
            if passive['status']==PASS:
                for ident in ('mechanical_ventilation','actual_ventilation_port','passive_balanced_heat_recovery'):
                    put(_row(ident,'Original source-bound passive equations and all current fan/room results remain verified under the explicitly preserved optional kernel.',accepted=True,scope=passive['scope']))
        for role in ('classification','requirement'):
            if refs.get(role) is None:continue
            capacity=preservation.capacity_review(configuration,view,refs[role],source_document=source_document)
            if capacity['status']==PASS:
                put(_row('reference_internal_aggregate_'+role,'Original source-area, node/CR165 mapping and inherited physical capacities are freshly verified; only the proven optional kernel extension changed.',accepted=True,scope=capacity['scope']))
            result.setdefault('reference_capacity_acceptance',{})[role]=capacity
        if 'actual' in active.chp and methods.get(('annual_CHP','actual')):
            put(_row('systems_actual_heating','The installed NG CHP physical source, single fuel resource, actual NET bus and current national accounts replace inherited fallback generation; no undeclared backup is used.',accepted=True,scope='annual_NG_CHP_no_unproved_backup'))
        if 'actual' in active.ahu:
            actual_ok=methods.get(('active_AHU','actual'),False)
            all_ref=all(methods.get(('active_AHU',r),False) for r in roles if r!='actual')
            for ident in ('mechanical_ventilation','actual_ventilation_port','supply_air'):
                put(_row(ident,'Source-bound active supply, separately unrecovered infiltration, fan ownership and current attained thermal/moisture ports are verified.' if actual_ok else 'Actual active AHU source method is not accepted.',accepted=actual_ok,scope='attained_active_supply_and_single_fan_ledger'))
            if set(active.ahu)==set(roles):
                put(_row('passive_balanced_heat_recovery','The old passive port is exactly replaced, not combined with the source-owned active AHU.',applicability='absent'))
            reference_humidity_used=any(_moisture_boundary_used(active,z.zone_id)
                for r in roles if r!='actual' and r in active.ahu for z in active.ahu[r].zones)
            dry_cooling_reference = all_ref and any(r in active.ahu and
                _dry_heater_with_room_cooling(active.ahu[r], cases[keys[r]]['physical_input'])
                for r in roles if r != 'actual')
            for ident in ('reference_ventilation','reference_ventilation_fans'):
                put(_row(ident,
                    ('Dry residential reference at 0% recovery with a heating register and separate room cooling is verified hour by hour.'
                     if dry_cooling_reference else
                     'Mechanical H-only current-air coefficient0/30%, used moisture.20 and independently sourced reference fan design are verified.' if reference_humidity_used else
                     'Mechanical H-only current-air coefficient0/30% and independently sourced reference fan design are verified; no humidity generation or reference method is claimed.')
                    if all_ref else 'The used active reference needs its separately supported H/C/humidity method; no actual profile or nominal product replaces it.',
                    accepted=all_ref,scope='dry_residential_HC_ventilation_and_fans' if dry_cooling_reference
                    else 'mechanical_H_only_reference_0_30_optional_used_moisture_20'))
            for role in roles:
                if role not in active.ahu:continue
                accepted,reason=(False,'The active source method has not passed.')
                if methods.get(('active_AHU',role)):
                    if role=='actual' and role in active.chp:accepted=methods.get(('annual_CHP',role),False);reason='Source-owned CHP supplies the independently verified current AHU/room generator ports.'
                    else:accepted,reason=_aggregate_gas_plant(configuration,compiled,active,role,cases[keys[role]])
                put(_row('systems_actual_heating' if role=='actual' else 'systems_reference_'+role+'_heating',reason,accepted=accepted,scope='existing_source_method_over_room_plus_AHU_generator_ports'))
            from . import penb_detailed_ahu_models as detailed
            installed=(detailed.humidity_installed(active.ahu['actual']) if detailed.selected(active.ahu['actual']) else
                any(z.humidifier is not None or z.cooling_coil is not None and any(v<100 for v in z.maximum_zone_rh_percent) for z in active.ahu['actual'].zones))
            if features.get('humidity') is False and installed:
                put(_row('humidity','The source declaration says humidity treatment is absent but an actual controlled humidifier/dehumidifier is installed.'))
            else:
                put(_row('humidity',
                    'No installed humidifier or controlled dehumidifier is selected; its generation and reference methods are not claimed.' if not installed else
                    'The installed humidity water/latent/useful/input and role-specific reference ports are separately verified.' if actual_ok and all_ref else
                    'The used actual or reference humidity method remains outside the selected source proof.',
                    accepted=installed and actual_ok and all_ref,applicability='present' if installed else 'absent',scope='central_electric_steam_or_selected_actual_wet_coil_separate_reference'))
        # The physical base is inherited; active RHS is independently bound.
        actual=compiled['actual'];physical_base=bool(len(actual.zones)==1 and not actual.partitions and not actual.internal_masses
            and not actual.air_links and not actual.thermal_links and actual.directed_airflow is None
            and not actual.external_unconditioned and all(z.pressure_infiltration is None for z in actual.zones)
            and (components['ground']['status']==PASS or all(s.boundary=='outdoors' for z in actual.zones for s in z.surfaces)))
        h_only=all(not z.cooling_capacity_w or not any(h.cooling_enabled for h in z.hours) for z in actual.zones)
        air_ok=(methods.get(('active_AHU','actual'),False) and all(methods.get(('active_AHU',r),False) for r in roles if r!='actual')
            if 'actual' in active.ahu else components.get('mechanical_ventilation',{}).get('status') in ACCEPTED)
        unallocated_direct_ports=_unattributed_direct_AHU_gain_ports(active)
        if unallocated_direct_ports:
            reason='The native AHU direct convective port is calculated, but sectionE source attribution/counterfactual does not separately remove and attribute that port: '+', '.join(unallocated_direct_ports)+'. The AHU component physics is not disabled; complete thermal/document closure is not claimed.'
            put(_row('thermal',reason,scope='active_AHU_direct_room_gain_source_attribution_not_closed'))
            put(_row('active_AHU_direct_room_gain_attribution',reason,scope='section_E_current_counterfactual_and_gain_source_ledger'))
        elif kernel['verified'] and physical_base and h_only and air_ok and all(r['verified'] for r in reviews.values()):
            put(_row('thermal','The unchanged selected one-zone physical envelope/storage kernel is composed with its separately verified source-owned H-only air port and fresh service/room fixed point; joint H/C and other networks remain excluded.',accepted=True,scope='preserved_single_zone_physical_base_plus_verified_H_only_air_source'))
        # Do not waive another used system or an unrelated envelope method.
        needed=['systems_actual_heating']+['systems_reference_'+r+'_heating' for r in roles if r!='actual']
        needed+=['mechanical_ventilation','humidity','cooling','lighting','pv','storage']
        needed += [name+'_'+role for name,role in methods]
        needed += ['CHP_Czech_allocation_choice_'+role for role in active.chp]
        pending=[i for i in needed if i not in components or components[i]['status'] not in ACCEPTED]
        put(_row('systems','All used source, air, humidity, lighting and local-electricity components have separate current proofs.' if not pending else 'Unaccepted used components: '+', '.join(sorted(set(pending))),accepted=not pending,scope='explicitly_verified_used_active_and_original_system_components'))
        if active.alternative_chp:
            try:
                alternatives=_alternative_method(configuration,active,chp_alternative_context)
                put(_row('alternatives','A separate source-bound CHP upgrade has been recalculated against the current post-steps-1–3 building; physical cash flows and national primary energy are separately checked, and the other three families retain their source-backed technical exclusions.',
                    accepted=True,scope='selected_post_steps_1_3_CHP_upgrade_physical_cashflow',
                    evidence=['CHP H fresh pair '+ident+': '+designs.digest(review['proof']) for ident,review in alternatives.items()]))
                result['chp_alternative_method_review']=alternatives
            except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as error:
                put(_row('alternatives',str(error),scope='selected_post_steps_1_3_CHP_upgrade_physical_cashflow'))
        result['active_systems_method_extension']=dict(method=METHOD,
            active_design_sha256=designs.digest(active.model_dump(mode='json')),
            fresh_bindings=reviews,updated_component_ids=sorted(changed),
            accepted_source_branches=[name+':'+role for (name,role),good in methods.items() if good],
            all_system_components_verified=not pending,
            active_AHU_humidity_service_in_scope=any(_moisture_boundary_used(active,z.zone_id)
                for p in active.ahu.values() for z in p.zones),
            unattributed_direct_AHU_room_gain_ports=unallocated_direct_ports,
            combined_H_C_reference_accepted=False,whole_PENB_accepted=False,can_issue=False)
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as error:
        put(_row('active_systems_source_context',str(error)))
        result['active_systems_method_extension']=dict(method=METHOD,updated_component_ids=sorted(changed),
            all_system_components_verified=False,reasons=[str(error)],whole_PENB_accepted=False,can_issue=False)
    result['components']=list(components.values())
    result['calculation_methods_accepted']=False
    result['can_issue']=False
    return result


def gaps(configuration,compiled,system_cases=None,reference_capacity_acceptance=None,source_document=None,*,chp_alternative_context=None):
    if compiled.get('pipeline_active_systems') is None:
        from . import penb_legacy_scope_preservation
        from . import penb_sale_reference_scope
        return penb_sale_reference_scope.gaps_overlay(
            penb_legacy_scope_preservation.gaps(configuration,compiled,system_cases=system_cases,
                reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document),
            configuration,compiled,source_document=source_document)
    from .penb_assessment_calc import verification_gaps
    old=verification_gaps(configuration,compiled,system_cases=system_cases,
        reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document)
    reviewed=report(configuration,compiled,system_cases=system_cases,
        reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document,
        **(dict(chp_alternative_context=chp_alternative_context) if chp_alternative_context is not None else {}))
    extension=reviewed.get('active_systems_method_extension')
    if extension is None:return old
    components={r['id']:r for r in reviewed['components']};changed=set(extension['updated_component_ids'])
    result=[]
    for row in old:
        ident=row['id']
        if ident in changed and components[ident]['status'] in ACCEPTED:continue
        result.append({**row,'reason':components[ident]['reason']} if ident in changed else row)
    existing={r['id'] for r in result}
    for ident in sorted(changed):
        item=components[ident]
        if item['status'] not in ACCEPTED and ident not in existing:
            result.append(dict(id=ident,status='unverified',scope='engine',reason=item['reason']))
    return result
