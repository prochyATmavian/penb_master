"""Precooling variants for source-bound active ventilation."""

import math
from copy import deepcopy

from . import epb_building, penb_active_ahu_annual, penb_active_composition as composition, penb_boundary_intervention
from . import penb_active_systems, penb_active_variants
from .penb_active_ahu_models import background_airflow
from . import penb_detailed_ahu_models as detailed, penb_duct_native, penb_pressure_airflow


METHOD = 'section-e-cooling-active-all-outdoor-air-paired-removals-v1'
SENSIBLE_METHOD = 'section-e-cooling-active-outdoor-sensible-cuts-v1'
METHODS = (METHOD,SENSIBLE_METHOD)


def _coil_cooling(book):
    return {service: math.fsum(zone['annual']['coil_cooling_by_service_kwh'][service]
        for zone in book['zones'].values()) for service in ('cooling', 'humidity')}


def _selected_streams(physical, thermal, book, profile, services):
    if (book.get('source_profile_sha256') != penb_active_systems.digest(profile.model_dump(mode='json'))
            or profile.services_sha256 != penb_active_systems.digest(services)):
        raise ValueError('Výkaz předchlazení aktivní VZT vyžaduje původní jednotku a její provozní řady.')
    zones = {zone.id:zone for zone in physical.zones}
    selections = {}
    for item in profile.zones:
        zid = item.zone_id
        zone = zones[zid]
        port = zone.active_ahu_supply
        native = book['zones'][zid]
        hourly = native['hourly']
        volume = services['zones'][zid]
        if (port.source_profile_sha256 != book['source_profile_sha256']
                or port.upstream_result_sha256 != penb_active_ahu_annual.digest(native)
                or len(hourly) != 8760 or port.eligible_flow_m3_h != volume['mechanical_flow_m3_h']
                or port.eligible_flow_m3_h != volume['outdoor_flow_m3_h']
                or port.unrecovered_flow_m3_h != item.unrecovered_flow_m3_h):
            raise ValueError(f'{zid}: fyzický přívod neodpovídá použitému hodinovému výsledku aktivní VZT.')
        if zone.cooling_capacity_w == 0:
            continue
        vents, leaks = [], []
        for i,(hour,actual,air) in enumerate(zip(zone.hours[744:],thermal['hourly'],hourly,strict=True)):
            indoor = actual['zones'][zid]['air_temperature_c']
            supply = port.supply_temperature_c[i]
            if (air['hour_of_year'] != i+1 or air['month'] != hour.month or air['hour_ending'] != hour.hour_ending
                    or supply != air['supply_temperature_c'] or not math.isfinite(indoor)):
                raise ValueError(f'{zid}: chybí shodný hodinový stav přívodu pro předchlazení.')
            cold = hour.temperature_c < indoor
            untreated = (air['operation'] == 'active' and air['served_heating_kwh'] <= 1e-10
                and air['served_cooling_kwh'] <= 1e-10
                and math.isclose(air['before_coils_humidity_ratio_kg_kg'],air['supply_humidity_ratio_kg_kg'],
                    rel_tol=0.,abs_tol=1e-10)
                and math.isclose(air['before_coils_temperature_c']+item.supply_fan_temperature_rise_k[i],
                    supply,rel_tol=0.,abs_tol=1e-8))
            vents.append(bool(cold and untreated and supply < indoor and port.eligible_flow_m3_h[i] > 0.))
            leaks.append(bool(cold and port.unrecovered_flow_m3_h[i] > 0.))
        selections[zid] = {'ventilation':vents,'infiltration':leaks}
    return selections


def _advanced_streams(physical, thermal, book, profile, services, cooled):
    source = penb_active_systems.digest(profile.model_dump(mode='json'))
    if book.get('source_profile_sha256') != source or profile.services_sha256 != penb_active_systems.digest(services):
        raise ValueError('Výkaz předchlazení vyžaduje původní jednotku VZT a její provozní řady.')
    is_detailed = detailed.selected(profile)
    if is_detailed:
        from .penb_detailed_ahu_annual import natural_flow
        room_sources = {item.zone_id:item for item in profile.zones}
    else:
        owners = {item.zone_id:item for item in profile.zones}
        groups = {zid:g for g in profile.central_groups or () for zid in g.room_ids}
    selected = {}
    for zone in physical.zones:
        zid = zone.id
        port = zone.active_ahu_supply
        if port is None and (not is_detailed or zid not in cooled):
            continue
        native = book['zones'][zid]
        if port is not None and (port.source_profile_sha256 != source
                or port.upstream_result_sha256 != penb_active_ahu_annual.digest(native)):
            raise ValueError(f'{zid}: fyzický přívod neodpovídá použitému hodinovému výsledku aktivní VZT.')
        if zid not in cooled:
            continue
        pressure = zone.pressure_infiltration
        solve = penb_pressure_airflow.solver(pressure.envelope) if pressure else None
        pressure_cache = {}
        vents,leaks = [],[]
        devices = port.device_supply if is_detailed and port else {}
        if devices is None:
            raise ValueError(f'{zid}: chybí oddělené teploty a průtoky jednotlivých jednotek.')
        unit_masks = {ident:[] for ident in devices}
        natural, natural_mask = [],[]
        service = services['zones'][zid]
        for i,(hour,actual,air) in enumerate(zip(zone.hours[744:],thermal['hourly'],native['hourly'],strict=True)):
            indoor = actual['zones'][zid]['air_temperature_c']
            supply = port.supply_temperature_c[i] if port else hour.temperature_c
            if (air['hour_of_year'] != i+1 or (air['month'],air['hour_ending']) != (hour.month,hour.hour_ending)
                    or supply != air['supply_temperature_c'] or not math.isfinite(indoor)):
                raise ValueError(f'{zid}: chybí shodný hodinový stav přívodu pro předchlazení.')
            cold = hour.temperature_c < indoor
            vent = cold and port is not None and port.eligible_flow_m3_h[i] > 0. and supply < indoor
            direct = natural_flow(room_sources[zid],service,i) if is_detailed else 0.
            background = (port.unrecovered_flow_m3_h[i] if port else
                background_airflow(zone,hour,i+744))
            if is_detailed:
                incoming = air['incoming_device_air_treatment']
                expected = {ident for ident,stream in devices.items() if stream.flow_m3_h[i]>0.}
                if set(incoming)!=expected or any(
                        (u['flow_m3_h'],u['numeric_supply_temperature_c'])
                        != (devices[ident].flow_m3_h[i],devices[ident].temperature_c[i])
                        for ident,u in incoming.items()):
                    raise ValueError(f'{zid}: hodinové přívody z jednotek neodpovídají přívodu zóny.')
                if not math.isclose(background,direct+service['infiltration_flow_m3_h'],rel_tol=1e-12,abs_tol=1e-9):
                    raise ValueError(f'{zid}: nezávislý venkovní průtok se neshoduje s doloženým větráním a infiltrací.')
                for ident,mask in unit_masks.items():
                    mask.append(cold and ident in incoming and _untreated_device(incoming[ident],indoor))
                natural.append(direct)
                natural_mask.append(cold and direct>0.)
                vent = natural_mask[-1] or any(mask[-1] for mask in unit_masks.values())
            elif vent:
                group = groups.get(zid)
                owner = owners[group.equipment_owner_room_id if group else zid]
                owner_air = book['zones'][owner.zone_id]['hourly'][i]
                vent = (air['operation'] == 'active' and _no_active_heat_or_cool(air)
                    and owner_air.get('central_frost',{}).get('actual_electricity90_kwh',0.) <= 1e-10
                    and math.isclose(air['before_coils_humidity_ratio_kg_kg'],air['supply_humidity_ratio_kg_kg'],
                        rel_tol=0.,abs_tol=1e-10)
                    and math.isclose(air['before_coils_temperature_c']+owner.supply_fan_temperature_rise_k[i],
                        air.get('AHU_outlet_before_distribution_c',supply),rel_tol=0.,abs_tol=1e-8))
            leak = cold and background-direct>1e-9
            if cold and solve is not None and not leak:
                duct = port.duct_pressure_airflow if port else None
                key = (hour.temperature_c,hour.wind_speed_m_s,indoor,
                    duct.actual_room_supply_reference_m3_h[i] if duct else 0.,
                    duct.actual_room_extract_reference_m3_h[i] if duct else 0.)
                if key not in pressure_cache:
                    pressure_cache[key] = penb_duct_native.solve_hour(zone,hour,i+744,indoor,solve)[
                        'infiltration_heat_transfer_w_k']>0.
                leak = pressure_cache[key]
            vents.append(vent)
            leaks.append(leak)
        selected[zid] = {'ventilation':vents,'infiltration':leaks}
        if is_detailed:
            selected[zid].update(device_ventilation=unit_masks,natural_ventilation=natural_mask,natural_flow_m3_h=natural)
    return selected


def _no_active_heat_or_cool(air):
    return air['served_heating_kwh'] <= 1e-10 and air['served_cooling_kwh'] <= 1e-10


def _untreated_device(air,indoor):
    return (air['numeric_supply_temperature_c'] < indoor and _no_active_heat_or_cool(air)
        and air['generated_humidifier_water_kg'] <= 1e-10
        and air['frost_preheater_kwh'] <= 1e-10)


def _sensible_cuts(selections, paths):
    cuts = {}
    for zid,row in selections.items():
        if 'infiltration' in paths and any(row['infiltration']):
            cuts.setdefault('infiltration',{})[zid] = row['infiltration']
        if 'ventilation' in paths and any(row['ventilation']):
            if 'device_ventilation' not in row:
                cuts.setdefault('ventilation',{})[zid] = row['ventilation']
            else:
                if units := {ident:mask for ident,mask in row['device_ventilation'].items() if any(mask)}:
                    cuts.setdefault('device_ventilation',{})[zid] = units
                if any(row['natural_ventilation']):
                    cuts.setdefault('natural_ventilation',{})[zid] = row['natural_ventilation']
        if any(row.get('natural_flow_m3_h',())):
            cuts.setdefault('natural_flow_m3_h',{})[zid] = row['natural_flow_m3_h']
    return dict(active_outdoor_air_heat_cuts=cuts)


def _sensible_variant(case,active,configuration,services,book,cuts):
    result = penb_active_variants.thermal_counterfactual(case,active,configuration,services,
        initial_ahu_result=book,reporting_thermal_cuts=cuts)
    witness = result['active_counterfactual_witness']
    penb_boundary_intervention.result_input(case,result,cuts)
    if (result['input_sha256'] != penb_boundary_intervention.input_identity(
            witness['final_input_sha256'],result.get('exterior_conduction_cut_sha256'))
            or witness['active_design_sha256'] != penb_active_systems.digest(active.model_dump(mode='json'))
            or witness['services_sha256'] != penb_active_systems.digest(services)):
        raise ValueError('Přepočet předchlazení musí zachovat zdrojovou soustavu a její provozní řady.')
    return result,_coil_cooling(witness['applied_ahu_result'])


def _variant(physical, active, configuration, services, selections, paths, thermal_cuts=None):
    operations = deepcopy(services)
    profile = active.ahu['actual'].model_dump(mode='json')
    by_zone = {item['zone_id']:item for item in profile['zones']}
    raw = physical.model_dump(mode='json')
    for zone in raw['zones']:
        zid = zone['id']
        item = by_zone.get(zid)
        if item is None:
            continue
        service = operations['zones'][zid]
        ventilation = service['mechanical_flow_m3_h']
        infiltration = item['unrecovered_flow_m3_h']
        if zid in selections:
            if 'ventilation' in paths:
                mask = selections[zid]['ventilation']
                ventilation = [0. if cut else flow for flow,cut in zip(ventilation,mask,strict=True)]
                service['mechanical_flow_m3_h'] = service['outdoor_flow_m3_h'] = ventilation
                item['supply_fan_temperature_rise_k'] = [0. if cut else rise for rise,cut in
                    zip(item['supply_fan_temperature_rise_k'],mask,strict=True)]
            if 'infiltration' in paths:
                infiltration = [0. if cut else flow for flow,cut in
                    zip(infiltration,selections[zid]['infiltration'],strict=True)]
                item['unrecovered_flow_m3_h'] = infiltration
        zone['active_ahu_supply'] = None
        for n,hour in enumerate(zone['hours']):
            i = (n-744)%8760
            hour['airflow_m3_h'] = ventilation[i]+infiltration[i]
    case = epb_building.Building.model_validate(raw)
    profile['physical_input_sha256'] = composition.physical_sha(case)
    profile['services_sha256'] = penb_active_systems.digest(operations)
    bound_profile = penb_active_ahu_annual.AnnualAHU.model_validate(profile)
    design = active.model_copy(update={'ahu':{**active.ahu,'actual':bound_profile}})
    result = penb_active_variants.thermal_counterfactual(case,design,configuration,operations,
        reporting_thermal_cuts=thermal_cuts)
    witness = result['active_counterfactual_witness']
    cuts = thermal_cuts or {}
    *_,cut_sha = penb_boundary_intervention.validate(case,cuts.get('exterior_conduction_cuts'),
        cuts.get('exterior_bridge_cuts'),cuts.get('buffer_connection_cuts'))
    attained = penb_boundary_intervention.input_identity(witness['final_input_sha256'],cut_sha)
    if (attained != result['input_sha256'] or result.get('exterior_conduction_cut_sha256') != cut_sha
            or witness['active_design_sha256'] != penb_active_systems.digest(design.model_dump(mode='json'))
            or witness['services_sha256'] != profile['services_sha256']
            or witness['normalized_input_sha256'] != profile['physical_input_sha256']):
        raise ValueError('Přepočet aktivní VZT nepoužil vlastní doložené hodinové průtoky.')
    return result, _coil_cooling(witness['applied_ahu_result'])


def _scenario(variant, coil, actual_thermal):
    if (variant['engine'],variant['implementation_sha256'],variant['hours_calculated']) != (
            actual_thermal['engine'],actual_thermal['implementation_sha256'],8760):
        raise ValueError('Předchlazení aktivní VZT vyžaduje totožné jádro ročního výpočtu.')
    return dict(input_sha256=variant['input_sha256'],cooling_need_kwh=variant['annual_cooling_need_kwh'],
        separate_ahu_coil_cooling_kwh=coil)


def calculate(actual, physical, services, configuration, active, *, include_envelope=False, reference_area=None):
    from . import penb_section_e_outdoor_air as report

    profile = active.ahu.get('actual')
    active_zones = {zone.id for zone in physical.zones if zone.active_ahu_supply is not None}
    cooled = {zone.id for zone in physical.zones if zone.cooling_capacity_w > 0}
    if not profile or not cooled or (not detailed.selected(profile) and cooled-active_zones):
        return None
    advanced = (detailed.selected(profile) or profile.central_groups or profile.moisture_network
            or active.supply_ducts.get('actual') or physical.directed_airflow is not None or physical.air_links
            or any(zone.pressure_infiltration or zone.active_ground_airflow_seed for zone in physical.zones)
            or any(item.flow_scope!='single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split' for item in profile.zones))
    method = SENSIBLE_METHOD if advanced else METHOD
    thermal = actual['thermal']
    if thermal['input_sha256'] != composition.physical_sha(physical) or len(thermal['hourly']) != 8760:
        raise ValueError('Předchlazení aktivní VZT vyžaduje totožné hodnocené zadání a celý hodinový výsledek.')
    book = actual['applied_ahu_result']
    selections = (_advanced_streams(physical,thermal,book,profile,services,cooled) if advanced
        else _selected_streams(physical,thermal,book,profile,services))
    def solve(case,paths,cuts=None):
        if advanced:
            operands = _sensible_cuts(selections,paths) if cuts is None else cuts
            return _sensible_variant(case,active,configuration,services,book,operands)
        return _variant(case,active,configuration,services,selections,paths,cuts)
    actual_coil = _coil_cooling(book)
    scenarios = {}
    cache = {}
    for name,paths in report.VARIANTS.items():
        effective = tuple(path for path in paths if any(any(row[path]) for row in selections.values()))
        if effective not in cache:
            try:
                variant,coil = solve(physical,effective) if effective else (
                    thermal,actual_coil)
            except penb_active_variants.CounterfactualConvergenceError:
                return dict(method=method,actual_input_sha256=thermal['input_sha256'],
                    counts_as_complete_cooling_balance=False,
                    air_unavailable_reason='Přepočet průtoků aktivní VZT nedosáhl ustáleného hodinového přívodu.')
            cache[effective] = _scenario(variant,coil,thermal)
        scenarios[name] = cache[effective]
    result = report._report(thermal,scenarios)
    result.update(method=method, supply_air_representations={zid:('active_sensible_outdoor' if advanced
        else 'active_all_outdoor') for zid in selections},
        actual_separate_ahu_coil_cooling_kwh=actual_coil, fresh_active_supply_in_each_variant=True,
        selected_hours={zid:{path:sum(row[path]) for path in report.PATHS} for zid,row in selections.items()})
    if advanced:
        result['active_air_cuts_keep_physical_flows'] = True
        result['active_air_outdoor_share'] = 'actual_terminal_temperature_times_fresh_volume'
    if detailed.selected(profile):
        result['detailed_ventilation_selected_hours'] = {zid:dict(
            natural=sum(row['natural_ventilation']),
            units={ident:sum(mask) for ident,mask in row['device_ventilation'].items()})
            for zid,row in selections.items()}
    if not include_envelope:
        return result
    without_precooling = scenarios['without_both']
    def replay_envelope(cuts):
        nonlocal without_precooling
        attained,coil = solve(physical,report.PATHS,cuts)
        without_precooling = _scenario(attained,coil,thermal)
        return attained
    try:
        cut_operands = report._add_envelope(result,physical,thermal,physical,without_precooling['cooling_need_kwh'],
            active_replay=replay_envelope,baseline_sha=without_precooling['input_sha256'],
            baseline_operands=_sensible_cuts(selections,report.PATHS) if advanced else None)
    except penb_active_variants.CounterfactualConvergenceError:
        result['envelope_unavailable_reason'] = 'Společný přepočet obálky a aktivní VZT nedosáhl ustáleného přívodu.'
        return result
    if 'envelope' in result:
        result['envelope_after_removing_outdoor_air'] = True
        result['envelope']['separate_ahu_coil_cooling_kwh'] = without_precooling['separate_ahu_coil_cooling_kwh']
    if reference_area is not None and 'envelope_unavailable_reason' not in result:
        physical_sha = composition.physical_sha(physical)
        by_input = {physical_sha:without_precooling}
        gain_scenarios = {'with_all_gains':without_precooling}
        for name,internal,solar in report.GAIN_VARIANTS:
            case = report._without_gains(physical,internal,solar)
            input_sha = composition.physical_sha(case)
            if input_sha not in by_input:
                try:
                    variant,coil = solve(case,report.PATHS,cut_operands)
                except penb_active_variants.CounterfactualConvergenceError:
                    result['gains_unavailable_reason'] = 'Přepočet tepelných zisků aktivní VZT nedosáhl ustáleného přívodu.'
                    return result
                by_input[input_sha] = _scenario(variant,coil,thermal)
            gain_scenarios[name] = by_input[input_sha]
        effects = result['effects_kwh']
        precooling = math.fsum((effects['ventilation'],effects['infiltration'],
            result.get('envelope',{}).get('effect_kwh',0.)))
        result['gains'] = report._gain_balance(gain_scenarios,thermal['annual_cooling_need_kwh'],precooling,reference_area)
    return result
