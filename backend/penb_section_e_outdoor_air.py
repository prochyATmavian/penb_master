"""Annual contributions to sensible cooling for the Section E report.

The observations come from the actual thermal year. In each replay, remove
only a selected cold outdoor stream, keep the same control and other forcing,
and let all thermal states evolve again. Two removal orders share the joint
effect between intentional ventilation and infiltration. The same selected
boundary cuts are retained while removing internal and transmitted solar
gains. This is an explicit reporting convention over the thermal results.
"""

import hashlib
import math

from . import epb_building, penb_boundary_intervention, penb_passive_heat_recovery, penb_pressure_airflow, penb_signed_room_heat


METHOD = 'section-e-cooling-direct-outdoor-air-paired-removals-v1'
PASSIVE_METHOD = 'section-e-cooling-dry-ventilation-paired-removals-v2'
PRESSURE_METHOD = 'section-e-cooling-pressure-infiltration-heat-paired-removals-v1'
PATHS = ('ventilation', 'infiltration')
VARIANTS = {'without_ventilation': ('ventilation',), 'without_infiltration': ('infiltration',),
            'without_both': PATHS}
GAIN_VARIANTS = (('without_internal', True, False), ('without_solar', False, True), ('without_both', True, True))


class PassiveReplayOutsideDomain(ValueError):
    """The reporting variant would extrapolate the installed component."""


def _sha(physical):
    return hashlib.sha256(physical.model_dump_json().encode()).hexdigest()


def _cut_receipt(case, operands):
    return penb_boundary_intervention.validate(case,operands.get('exterior_conduction_cuts'),
        operands.get('exterior_bridge_cuts'),operands.get('buffer_connection_cuts'),
        operands.get('pressure_infiltration_heat_cuts'),operands.get('active_outdoor_air_heat_cuts'))[-1]


def _operands(actual, services):
    physical = actual['physical_input']
    if not isinstance(physical, epb_building.Building):
        physical = epb_building.Building.model_validate(physical)
    cooled = [zone for zone in physical.zones if zone.cooling_capacity_w > 0]
    if not cooled or physical.directed_airflow is not None or any(zone.active_ahu_supply for zone in physical.zones):
        return None
    thermal = actual['thermal']
    if thermal['input_sha256'] != _sha(physical) or len(thermal['hourly']) != 8760:
        raise ValueError('Výkaz předchlazení vyžaduje shodné zadání a úplný hodinový výsledek.')

    removed = {}
    for zone in cooled:
        if any((zone.ventilation_heat_recovery,zone.reference_ventilation_recovery,
                zone.active_ground_airflow_seed)):
            return None
        service = services.get('zones', {}).get(zone.id, {})
        ventilation = service.get('outdoor_flow_m3_h')
        infiltration = service.get('infiltration_flow_m3_h')
        if not isinstance(ventilation, list) or len(ventilation) != 8760 or infiltration is None:
            return None
        if any(type(flow) not in (float, int) or not math.isfinite(flow) or flow < 0
               for flow in [infiltration, *ventilation]):
            raise ValueError(f'{zone.id}: výkaz předchlazení potřebuje konečné nezáporné průtoky.')
        passive = zone.passive_balanced_heat_recovery
        prescribed = zone.ventilation_supply_profile
        bound = passive or prescribed
        pressure = zone.pressure_infiltration
        if pressure is not None and (bound is not None or infiltration != 0.):
            return None
        pressure_solver = penb_pressure_airflow.solver(pressure.envelope) if pressure is not None else None
        pressure_heat = []
        same = lambda a,b: math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-9)
        source = 'direct_outdoor'
        if bound is not None:
            if (bound.role != 'actual' or not same(infiltration,bound.unrecovered_flow_m3_h)
                    or any(not same(a,b) for a,b in zip(ventilation,bound.eligible_flow_m3_h,strict=True))):
                return None
            ventilation = bound.eligible_flow_m3_h
            infiltration = bound.unrecovered_flow_m3_h
            source = 'predictive_passive' if passive else 'prescribed_passive'
        elif service.get('mechanical_ventilation') is True and (eta := service.get('heat_recovery_efficiency',0.)):
            if type(eta) not in (int,float) or not math.isfinite(eta) or not 0 <= eta <= 1:
                raise ValueError(f'{zone.id}: neplatný skalární parametr rekuperace.')
            # The standard project compiler embeds this factor in Hve,
            # while the service ledger carries the physical air volumes.
            ventilation = [flow*(1-eta) for flow in ventilation]
            source = 'scalar_recovery'
        if any(not same(hour.airflow_m3_h, ventilation[(index-744) % 8760]+infiltration)
               for index,hour in enumerate(zone.hours)):
            return None
        rows = {path: [] for path in PATHS}
        for i,(hour,flow,result) in enumerate(zip(zone.hours[744:],ventilation,thermal['hourly'],strict=True)):
            observation = result['zones'][zone.id]
            inside = observation['air_temperature_c']
            if not math.isfinite(inside):
                raise ValueError(f'{zone.id}: pro předchlazení chybí skutečná teplota vzduchu.')
            cold = hour.temperature_c < inside
            # Annex 4 selects cool outdoor hours. The mechanical stream
            # only counts where the air actually supplied also cools.
            if passive and flow:
                supply_c = observation.get('passive_supply_temperature_c')
                if supply_c is None or not math.isfinite(supply_c):
                    raise ValueError(f'{zone.id}: chybí skutečná hodinová teplota přívodu rekuperace.')
            elif prescribed:
                supply_c = prescribed.supply_temperature_c[i]
            else:
                supply_c = hour.temperature_c
            rows['ventilation'].append(flow if cold and supply_c < inside else 0.)
            rows['infiltration'].append(infiltration if cold else 0.)
            if pressure_solver is not None:
                hve = pressure_solver(penb_pressure_airflow.Hour(outdoor_c=hour.temperature_c,indoor_c=inside,
                    site_wind_m_s=hour.wind_speed_m_s*pressure.wind_speed_multiplier,
                    other_supply_reference_m3_h=0.,other_extract_reference_m3_h=0.))['infiltration_heat_transfer_w_k'] if cold else 0.
                pressure_heat.append(hve*(inside-hour.temperature_c) if cold else 0.)
        removed[zone.id] = dict(**rows, source=source, ventilation_m3_h=ventilation,
            infiltration_m3_h=infiltration,pressure_heat=pressure_heat)
    return physical, thermal, removed


def _project_passive(zone, source_zone, flows, paths):
    """Exact room-side H(T_out - T_air) + fan heat for a dry balanced unit."""
    bound = source_zone.passive_balanced_heat_recovery or source_zone.ventilation_supply_profile
    component = source_zone.passive_balanced_heat_recovery
    ventilation = [full-cut if 'ventilation' in paths else full
        for full,cut in zip(flows['ventilation_m3_h'],flows['ventilation'],strict=True)]
    infiltration = [flows['infiltration_m3_h']-(cut if 'infiltration' in paths else 0.)
        for cut in flows['infiltration']]
    if component is None:
        prescribed = zone['ventilation_supply_profile']
        total = [a+b for a,b in zip(ventilation,infiltration,strict=True)]
        supply = []
        for qv,qt,source_c,hour in zip(ventilation,total,bound.supply_temperature_c,source_zone.hours[744:],strict=True):
            outdoor = hour.temperature_c
            supply.append(outdoor+(qv/qt)*(source_c-outdoor) if qt else outdoor)
        prescribed.update(eligible_flow_m3_h=total,unrecovered_flow_m3_h=0.,supply_temperature_c=supply)
        check = None
    else:
        # The component law is affine in the current return temperature.
        # Keep its exact effective conductance and its separate fan input.
        eta = component.component.design_temperature_efficiency
        total = [qv*(1-eta)+qi for qv,qi in zip(ventilation,infiltration,strict=True)]
        fan = [penb_passive_heat_recovery.coefficients(source_zone,hour,i+744)[1] if qv else 0.
            for i,(qv,hour) in enumerate(zip(ventilation,source_zone.hours[744:],strict=True))]
        zone.pop('passive_balanced_heat_recovery')
        if any(fan):
            if source_zone.hours[:744] != source_zone.hours[-744:]:
                raise PassiveReplayOutsideDomain(
                    f'{source_zone.id}: přepočet tepla ventilátorů vyžaduje inicializaci ze stejných prosincových hodin.')
            flow_sha = penb_passive_heat_recovery.flow_signature(ventilation)
            recipe_sha = hashlib.sha256(f'section-e-passive-fan:{source_zone.id}:{flow_sha}'.encode()).hexdigest()
            penb_signed_room_heat.bind(zone,penb_signed_room_heat.Port(
                method='source-owned-signed-room-system-heat-v1',source_basis=component.component.source_basis,
                physical_recipient_zone_id=source_zone.id,role='actual',source_recipe_sha256=recipe_sha,
                source_result_sha256=penb_passive_heat_recovery.flow_signature(fan),
                calendar='hourly_nonleap_local_standard_time_no_DST',warmup='repeat_final_744_hours_of_same_year',
                convective_w=fan,radiant_w=[0.]*8760))
        check = (source_zone,ventilation)
    for i,hour in enumerate(zone['hours']):
        hour['airflow_m3_h'] = total[(i-744) % 8760]
    return check


def _variant(physical, removed, paths):
    raw = physical.model_dump(mode='json')
    checks = []
    pressure_cuts = {}
    for zone,source_zone in zip(raw['zones'],physical.zones,strict=True):
        if zone['id'] not in removed:
            continue
        flows = removed[zone['id']]
        if 'infiltration' in paths and any(flows['pressure_heat']):
            pressure_cuts[zone['id']] = [heat>0. for heat in flows['pressure_heat']]
        if not any(any(flows[path]) for path in paths):
            continue
        if flows['source'] in ('predictive_passive','prescribed_passive'):
            check = _project_passive(zone,source_zone,flows,paths)
            if check is not None:
                checks.append(check)
            continue
        for index, hour in enumerate(zone['hours']):
            subtract = math.fsum(flows[path][(index-744) % 8760] for path in paths)
            # Source reconciliation already bounds subtraction error. Clamp
            # at zero only to avoid a negative floating-point flow at equality.
            hour['airflow_m3_h'] = max(0., hour['airflow_m3_h']-subtract)
    cut_operands = dict(pressure_infiltration_heat_cuts=pressure_cuts) if pressure_cuts else {}
    return epb_building.Building.model_validate(raw),checks,cut_operands


def _replay(variant,checks,*,humidity_replay=None,**operands):
    try:
        calculate = humidity_replay or epb_building.calculate
        result = calculate(variant,include_hourly=bool(checks),**operands)
    except ValueError as error:
        # A zone with no airflow cut can still run the installed predictor.
        # A gain or envelope cut in this or another zone may move its return
        # air outside the admissible range. Propagate unrelated model errors.
        domain_error = 'Návratový vzduch je mimo doloženou oblast bez námrazy pasivního výměníku; teplota se nesmí oříznout.'
        if str(error) == domain_error:
            raise PassiveReplayOutsideDomain(str(error)) from error
        raise
    if humidity_replay is not None and 'humidity_counterfactual_witness' not in result:
        raise ValueError('Varianta chlazení nedoložila použitý přepočet úpravy vlhkosti.')
    for source,flow in checks:
        for i,(q,hour,row) in enumerate(zip(flow,source.hours[744:],result['hourly'],strict=True)):
            if q:
                try:
                    penb_passive_heat_recovery.step(source,hour,i+744,row['zones'][source.id]['air_temperature_c'])
                except ValueError as error:
                    raise PassiveReplayOutsideDomain(f'{source.id}: přepočet předchlazení překročil doložený rozsah pasivní VZT v hodině {i+1}.') from error
    return result


def _report(thermal, scenarios):
    actual_need = thermal['annual_cooling_need_kwh']
    no_ventilation = scenarios['without_ventilation']['cooling_need_kwh']
    no_infiltration = scenarios['without_infiltration']['cooling_need_kwh']
    no_both = scenarios['without_both']['cooling_need_kwh']
    if any(not math.isfinite(need) or need < 0 for need in (actual_need, no_ventilation, no_infiltration, no_both)):
        raise ValueError('Výkaz předchlazení vyžaduje konečné nezáporné potřeby chlazení.')
    # Average the marginal effect in both possible orders. These terms are
    # reductions of sensible cooling, not the gross heat lost in cold hours.
    ventilation = math.fsum((no_ventilation-actual_need, no_both-no_infiltration))/2
    infiltration = math.fsum((no_infiltration-actual_need, no_both-no_ventilation))/2
    return dict(method=METHOD, actual_input_sha256=thermal['input_sha256'],
        actual_cooling_need_kwh=actual_need, scenarios=scenarios,
        effects_kwh=dict(ventilation=ventilation, infiltration=infiltration, combined=no_both-actual_need),
        counts_as_complete_cooling_balance=False)


def _without_gains(case, internal, solar):
    raw = case.model_dump(mode='json')
    for zone in raw['zones']:
        if internal:
            for hour in zone['hours']:
                hour['internal_gains_w'] = 0.
        if solar:
            for surface in zone['surfaces']:
                surface['window_solar_transmittance'] = 0.
    return epb_building.Building.model_validate(raw)


def _cooling_gains(case, thermal, without_precooling, precooling, reference_area, replay, cut_sha, *, baseline_sha=None):
    """Allocate the sensible cooling need using both orders of gain removal."""
    original_sha = penb_boundary_intervention.input_identity(_sha(case), cut_sha)
    from .penb_section_e_humidity import replay_input

    initial = dict(input_sha256=baseline_sha or original_sha,cooling_need_kwh=without_precooling)
    cache = {original_sha:initial}
    scenarios = {'with_all_gains':initial}
    for name, internal, solar in GAIN_VARIANTS:
        variant = _without_gains(case,internal,solar)
        input_sha = penb_boundary_intervention.input_identity(_sha(variant), cut_sha)
        if input_sha not in cache:
            result = replay(variant)
            expected = replay_input(result,_sha(variant),cut_sha)
            if (result['input_sha256'], result['implementation_sha256'], result['hours_calculated'],
                    result.get('exterior_conduction_cut_sha256')) != (expected, thermal['implementation_sha256'], 8760, cut_sha):
                raise ValueError('Výkaz chladicích zisků vyžaduje roční přepočty s totožným modelem a maskou předchlazení.')
            cache[input_sha] = dict(input_sha256=expected,cooling_need_kwh=result['annual_cooling_need_kwh'])
        scenarios[name] = cache[input_sha]
    return _gain_balance(scenarios,thermal['annual_cooling_need_kwh'],precooling,reference_area)


def _gain_balance(scenarios, need, precooling, reference_area):
    if any(not math.isfinite(row['cooling_need_kwh']) or row['cooling_need_kwh'] < 0 for row in scenarios.values()):
        raise ValueError('Výkaz chladicích zisků vyžaduje konečné nezáporné potřeby chlazení.')
    without_precooling = scenarios['with_all_gains']['cooling_need_kwh']
    no_internal = scenarios['without_internal']['cooling_need_kwh']
    no_solar = scenarios['without_solar']['cooling_need_kwh']
    other = scenarios['without_both']['cooling_need_kwh']
    gains = dict(internal=math.fsum((without_precooling-no_internal, no_solar-other))/2,
        transmitted_solar=math.fsum((without_precooling-no_solar, no_internal-other))/2, other=other)
    balance_error = math.fsum((*gains.values(), -precooling, -need))
    tolerance = max(1e-8,16*math.ulp(max(need,*(row['cooling_need_kwh'] for row in scenarios.values()))))
    if abs(balance_error) > tolerance:
        raise ArithmeticError('Neuzavřená roční bilance zisků a předchlazení.')
    return dict(method='section-e-cooling-gains-annual-two-removal-orders-v1', scenarios=scenarios,
        gains_kwh=gains, total_gains_kwh=math.fsum(gains.values()), precooling_kwh=precooling,
        actual_cooling_need_kwh=need, actual_cooling_need_kwh_m2=need/reference_area,
        energy_reference_area_m2=reference_area, signed_contributions_retained=True,
        balance_error_kwh=balance_error, accounting_tolerance_is_normative=False)


def _envelope(physical, thermal, baseline_case, baseline_need, baseline_checks, *, active_replay=None, baseline_sha=None,
              baseline_operands=None, humidity_replay=None):
    from .penb_section_e_humidity import replay_input
    cooled = [zone for zone in physical.zones if zone.cooling_capacity_w > 0]
    cooled_ids = {zone.id for zone in cooled}
    surfaces = tuple(surface.id for zone in cooled for surface in zone.surfaces if surface.boundary != 'adiabatic')
    buffer_links = [buffer for buffer in physical.external_unconditioned if cooled_ids & buffer.zone_conductance_w_k.keys()]
    exterior_links = [link for link in physical.operative_bridge_links or () if link.zone_b is None]
    if not (surfaces or any(zone.thermal_bridges_w_k for zone in cooled) or
            any(link.zone_a in cooled_ids for link in exterior_links) or buffer_links):
        return None
    if len({s.id for z in physical.zones for s in z.surfaces}) != sum(len(z.surfaces) for z in physical.zones):
        raise ValueError('Předchlazení obálkou vyžaduje jedinečné identifikátory ploch.')
    observed = epb_building.calculate(physical, include_hourly=True, boundary_conduction_surface_ids=surfaces,
        trace_boundary_temperatures=True)
    if (observed['input_sha256'], observed['implementation_sha256'], observed['annual_cooling_need_kwh']) != (
            thermal['input_sha256'], thermal['implementation_sha256'], thermal['annual_cooling_need_kwh']):
        raise ValueError('Odečet prostupu se liší od původního tepelného výpočtu.')
    if observed['hourly'] != thermal['hourly']:
        raise ValueError('Odečet prostupu vyžaduje nezměněný hodinový výsledek.')
    traces = observed.get('boundary_conduction_hourly_w', {})
    temperatures = observed.get('boundary_temperature_hourly_c', {})
    if any(not math.isfinite(value) for series in [*traces.values(), *temperatures.values()] for value in series):
        raise ValueError('Hodinový odečet prostupu vyžaduje konečné toky a teploty ploch.')
    cuts = {key: {} for key in ('surface', 'zone', 'operative')}
    outgoing_kwh = {key: [] for key in cuts}
    buffer_cuts = {}
    by_environment = {}
    hourly = observed['hourly']
    global_outdoor = [hour.temperature_c for hour in physical.zones[0].hours[744:]]
    for zone in cooled:
        air = [row['zones'][zone.id]['air_temperature_c'] for row in hourly]
        outdoor = [hour.temperature_c for hour in zone.hours[744:]]
        cold = [outside < inside for outside, inside in zip(outdoor, air, strict=True)]
        for surface in zone.surfaces:
            if surface.boundary in ('ground','prescribed'):
                fluxes = traces[surface.id]
                mask = [flux < -1e-7 and boundary < inside for flux,boundary,inside in
                    zip(fluxes,temperatures[surface.id],air,strict=True)]
                if any(mask):
                    cuts['surface'][surface.id] = mask
                    energy = math.fsum(-flux for flux,active in zip(fluxes,mask,strict=True) if active)/1000
                    outgoing_kwh['surface'].append(energy)
                    by_environment.setdefault(surface.boundary,[]).append(energy)
        for buffer in buffer_links:
            if zone.id not in buffer.zone_conductance_w_k:
                continue
            flows = [traces[surface.id] for surface in zone.surfaces if surface.buffer_id==buffer.id]
            junction = buffer.junction_conductance_w_k.get(zone.id,0.)
            ambient = [row['external_unconditioned'][buffer.id]['temperature_c'] for row in hourly]
            net_flux = [math.fsum([junction*(air[i]-ambient[i]), *(-flow[i] for flow in flows)]) for i in range(8760)]
            if any(not math.isfinite(value) for value in [*ambient,*net_flux]):
                raise ValueError('Odečet nevytápěného prostoru vyžaduje konečné toky a teploty.')
            mask = [flux>1e-7 and outside<inside for flux,outside,inside in zip(net_flux,ambient,air,strict=True)]
            if any(mask):
                buffer_cuts.setdefault(buffer.id,{})[zone.id] = mask
                by_environment.setdefault('external_unconditioned',[]).append(
                    math.fsum(flux for flux,active in zip(net_flux,mask,strict=True) if active)/1000)
        signed_corrections = {}
        paths = {('surface', surface.id): [-value if cold[i] and value < 0 else 0.
                 for i,value in enumerate(traces[surface.id])]
                 for surface in zone.surfaces if surface.boundary == 'outdoors'}
        if zone.thermal_bridges_w_k:
            paths['zone', zone.id] = [zone.thermal_bridges_w_k*(inside-outside) if cold[i] else 0.
                for i,(inside,outside) in enumerate(zip(air, outdoor, strict=True))]
            if zone.thermal_bridges_w_k < 0:
                signed_corrections['zone', zone.id] = cold
        for link in exterior_links:
            if link.zone_a == zone.id:
                link_cold = [outside < inside for outside,inside in zip(global_outdoor,air,strict=True)]
                signed = link.incremental_conductance_w_k < 0
                paths['operative', link.id] = [row['operative_bridge_w'][link.id]
                    if link_cold[i] and (signed or row['operative_bridge_w'][link.id] > 0)
                    else 0. for i,row in enumerate(hourly)]
                if signed:
                    signed_corrections['operative', link.id] = link_cold
        if not paths:
            continue
        if any(not math.isfinite(value) for vector in [air, *paths.values()] for value in vector):
            raise ValueError('Hodinový odečet prostupu vyžaduje konečný tok a teplotu zóny.')
        # Keep a signed correction with the same zone's selected outward
        # paths. Where their combined exchange is not outward, there is no cut.
        net_outward = [math.fsum(values) > 1e-7 for values in zip(*paths.values(), strict=True)]
        for (kind, identifier), fluxes in paths.items():
            selected = signed_corrections.get((kind,identifier))
            if selected is None:
                selected = [value != 0 for value in fluxes]
            mask = [active and chosen for active,chosen in zip(net_outward, selected, strict=True)]
            if any(mask):
                cuts[kind][identifier] = mask
                energy = math.fsum(value for value,active in zip(fluxes,mask,strict=True) if active)/1000
                outgoing_kwh[kind].append(energy)
                by_environment.setdefault('outdoors',[]).append(energy)

    bridge_cuts = {key: cuts[key] for key in ('zone', 'operative')}
    baseline_operands = baseline_operands or {}
    exterior_operands = dict(exterior_conduction_cuts=cuts['surface'], exterior_bridge_cuts=bridge_cuts,
        buffer_connection_cuts=buffer_cuts)
    exterior_receipt = _cut_receipt(baseline_case,exterior_operands)
    cut_operands = dict(baseline_operands,**exterior_operands)
    receipt = _cut_receipt(baseline_case,cut_operands)
    baseline_sha = baseline_sha or penb_boundary_intervention.input_identity(_sha(baseline_case),
        _cut_receipt(baseline_case,baseline_operands))
    changed = None
    changed_sha = baseline_sha
    if exterior_receipt:
        if active_replay is None:
            changed = _replay(baseline_case,baseline_checks,humidity_replay=humidity_replay,**cut_operands)
            changed_sha = replay_input(changed,_sha(baseline_case),receipt)
        else:
            changed = active_replay(cut_operands)
            applied_sha = changed['active_counterfactual_witness']['final_input_sha256']
            changed_sha = penb_boundary_intervention.input_identity(applied_sha,receipt)
    if changed is not None and (changed['input_sha256'], changed['implementation_sha256'],
            changed['hours_calculated'], changed.get('exterior_conduction_cut_sha256')) != (
                changed_sha, thermal['implementation_sha256'], 8760, receipt):
        raise ValueError('Přepočet předchlazení nepoužil zadané vypnutí prostupu.')
    changed_need = changed['annual_cooling_need_kwh'] if changed is not None else baseline_need
    if any(not math.isfinite(need) or need < 0 for need in (baseline_need, changed_need)):
        raise ValueError('Výkaz prostupu vyžaduje konečné nezáporné potřeby chlazení.')
    totals = {key:math.fsum(values) for key,values in outgoing_kwh.items()}
    environment_totals = {key:math.fsum(values) for key,values in by_environment.items()}
    if buffer_cuts:
        totals['external_unconditioned'] = environment_totals['external_unconditioned']
    report = dict(method='section-e-cooling-outward-envelope-conduction-removal-v3',
        actual_input_sha256=thermal['input_sha256'], comparison_input_sha256=baseline_sha,
        changed_input_sha256=changed_sha,
        cut_sha256=receipt, selected_hours_by_surface={key:sum(mask) for key,mask in cuts['surface'].items()},
        selected_hours_by_bridge={kind:{key:sum(mask) for key,mask in masks.items()} for kind,masks in bridge_cuts.items()},
        selected_hours_by_buffer={key:{zid:sum(mask) for zid,mask in masks.items()} for key,masks in buffer_cuts.items()},
        observed_outgoing_kwh=math.fsum(totals.values()), observed_outgoing_by_path_kwh=totals,
        observed_outgoing_by_environment_kwh=environment_totals,baseline_need_kwh=baseline_need,
        changed_need_kwh=changed_need, effect_kwh=changed_need-baseline_need)
    return report, cut_operands


def _add_envelope(report, physical, thermal, baseline_case, baseline_need, baseline_checks=(), **coupled):
    from .penb_section_e_humidity import ReplayUnavailable
    try:
        envelope = _envelope(physical, thermal, baseline_case, baseline_need, baseline_checks,**coupled)
    except (penb_boundary_intervention.NonPassiveIntervention,PassiveReplayOutsideDomain,ReplayUnavailable) as error:
        report['envelope_unavailable_reason'] = str(error)
    else:
        if envelope is not None:
            report['envelope'], cut_operands = envelope
            return cut_operands
    return coupled.get('baseline_operands') or {}


def calculate(actual, services, *, include_envelope=False, cooling_reference_area_m2=None, active_source=None,
              humidity_replay=None):
    from .penb_section_e_humidity import ReplayUnavailable,replay_input
    if cooling_reference_area_m2 is not None and (not include_envelope
            or type(cooling_reference_area_m2) not in (int,float) or not math.isfinite(cooling_reference_area_m2)
            or cooling_reference_area_m2 <= 0):
        raise ValueError('Výkaz zisků vyžaduje přepočet obálkou a kladnou energeticky vztažnou plochu.')
    operands = _operands(actual, services)
    if operands is None:
        if not include_envelope and active_source is None:
            return None
        physical = actual['physical_input']
        if not isinstance(physical, epb_building.Building):
            physical = epb_building.Building.model_validate(physical)
        thermal = actual['thermal']
        active_report = None
        if active_source is not None:
            from . import penb_section_e_active_air
            configuration, active = active_source
            active_report = penb_section_e_active_air.calculate(actual,physical,services,configuration,active,
                include_envelope=include_envelope,reference_area=cooling_reference_area_m2)
        if active_report is not None:
            return active_report
        report = dict(
            actual_input_sha256=thermal['input_sha256'], counts_as_complete_cooling_balance=False)
        if include_envelope:
            _add_envelope(report,physical,thermal,physical,thermal['annual_cooling_need_kwh'],humidity_replay=humidity_replay)
            if 'envelope' in report and any(zone.active_ahu_supply for zone in physical.zones):
                report['envelope_active_supply_held_at_actual'] = True
        return report if 'envelope' in report or 'envelope_unavailable_reason' in report else None
    physical, thermal, removed = operands
    scenarios = {}
    by_input = {thermal['input_sha256']: thermal}
    for name, paths in VARIANTS.items():
        try:
            variant, checks, cut_operands = _variant(physical, removed, paths)
            cut_sha = _cut_receipt(variant,cut_operands)
            input_sha = penb_boundary_intervention.input_identity(_sha(variant),cut_sha)
            if input_sha not in by_input:
                by_input[input_sha] = _replay(variant,checks,humidity_replay=humidity_replay,**cut_operands)
        except (PassiveReplayOutsideDomain,ReplayUnavailable) as error:
            return dict(actual_input_sha256=thermal['input_sha256'],air_unavailable_reason=str(error),
                counts_as_complete_cooling_balance=False)
        if name == 'without_both':
            envelope_baseline = variant
            envelope_checks = checks
            baseline_operands = cut_operands
        result = by_input[input_sha]
        expected = replay_input(result,_sha(variant),cut_sha)
        if (result['input_sha256'], result['engine'], result['implementation_sha256'], result['hours_calculated'],
                result.get('exterior_conduction_cut_sha256')) != (
                expected, thermal['engine'], thermal['implementation_sha256'], 8760,cut_sha):
            raise ValueError('Předchlazení vyžaduje roční výsledky z téhož tepelného modelu.')
        scenarios[name] = dict(input_sha256=expected, cooling_need_kwh=result['annual_cooling_need_kwh'])
        if cut_sha is not None:
            scenarios[name]['pressure_infiltration_heat_cuts_sha256'] = cut_sha
            scenarios[name]['pressure_thermal_intervention'] = result['pressure_airflow_audit']['thermal_intervention']
    report = _report(thermal, scenarios)
    if humidity_replay is not None:
        report['humidity_replay_bound'] = True
    if any(row['source'] != 'direct_outdoor' for row in removed.values()):
        report['method'] = PASSIVE_METHOD
        report['supply_air_representations'] = {zid:row['source'] for zid,row in removed.items()}
    if pressure_rows := {zid:dict(selected_hours=sum(heat>0. for heat in row['pressure_heat']),
            observed_outgoing_kwh=math.fsum(row['pressure_heat'])/1000)
            for zid,row in removed.items() if row['pressure_heat']}:
        report['method'] = PRESSURE_METHOD
        report['pressure_infiltration'] = pressure_rows
    if include_envelope:
        without_precooling = scenarios['without_both']['cooling_need_kwh']
        baseline_sha = scenarios['without_both']['input_sha256']
        cut_operands = _add_envelope(report,physical,thermal,envelope_baseline,without_precooling,envelope_checks,
            baseline_operands=baseline_operands,baseline_sha=baseline_sha,humidity_replay=humidity_replay)
        envelope_sha = _cut_receipt(envelope_baseline,cut_operands)
        envelope_effect = 0.
        if 'envelope' in report:
            report['envelope_after_removing_outdoor_air'] = True
            without_precooling = report['envelope']['changed_need_kwh']
            baseline_sha = report['envelope']['changed_input_sha256']
            envelope_sha = report['envelope']['cut_sha256']
            envelope_effect = report['envelope']['effect_kwh']
        if cooling_reference_area_m2 is not None and 'envelope_unavailable_reason' not in report and not any(
                zone.active_ahu_supply is not None for zone in physical.zones):
            precooling = math.fsum((report['effects_kwh']['ventilation'], report['effects_kwh']['infiltration'], envelope_effect))
            try:
                report['gains'] = _cooling_gains(envelope_baseline, thermal, without_precooling, precooling,
                    cooling_reference_area_m2,
                    lambda variant: _replay(variant,envelope_checks,humidity_replay=humidity_replay,**cut_operands),
                    envelope_sha,baseline_sha=baseline_sha)
            except (PassiveReplayOutsideDomain,ReplayUnavailable) as error:
                report['gains_unavailable_reason'] = str(error)
    return report
