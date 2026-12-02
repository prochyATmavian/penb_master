"""Fresh, source-owned binding of active AHU/CHP composition to the RC case.

This is an integrity and fixed-point check, not acceptance of a national
reference method, an arbitrary product or the whole PENB.  No cached PASS or
client-selected result hash can replace the current source calculation.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
import math
from numbers import Real
import sys

from . import epb_building
from . import penb_active_ahu_annual as ahu
from . import penb_active_ahu_models as supply
from . import penb_active_composition as composition
from . import penb_active_systems as designs


METHOD = 'fresh-source-owned-active-supply-and-service-binding-v1'
YEAR, WARMUP = 8760, 744
LIMITS = dict(temperature_k=1e-7, flow_m3_h=1e-9,
              direct_gain_w=1e-6, humidity_kg_kg=1e-10)
COOLING_REBINDING = ('Only server-derived active-supply/internal-gain physical '
                    'input hash; declared source operands unchanged.')


def digest(value):
    return designs.digest(composition.plain(value))


def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(float(value)):
        raise ValueError(label + ' must be a current finite number, not a flag or text.')
    return float(value)


def _series(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != YEAR:
        raise ValueError(label + ' needs exactly8760 ordered source values.')
    return [_number(v, label) for v in value]


def _close(a, b, label):
    a, b = _number(a, label), _number(b, label)
    if abs(a-b) > 32*YEAR*sys.float_info.epsilon*max(1., abs(a), abs(b)):
        raise ValueError(label + ' differs from its current native hourly operands.')


def _services_without_reporting(value):
    """Only these existing, non-executable attribution labels may be added."""
    if not isinstance(value, dict) or not isinstance(value.get('zones'), dict):
        raise ValueError('The original active-system services are missing.')
    result = deepcopy(value)
    for zone in result['zones'].values():
        if not isinstance(zone, dict):
            raise ValueError('Each service zone must retain its original operands.')
        zone.pop('hourly_gain_sources_w', None)
        zone.pop('gain_sources_stage', None)
    return result


def _native(physical, thermal):
    if not isinstance(thermal, dict):
        raise ValueError('The current complete native thermal result is missing.')
    expected_engine,expected_sha=epb_building.result_implementation(physical)
    if (thermal.get('input_sha256') != composition.physical_sha(physical)
            or thermal.get('engine') != expected_engine
            or thermal.get('implementation_sha256') != expected_sha):
        raise ValueError('The native thermal input/engine revision does not match the final active case.')
    if (type(thermal.get('hours_calculated')) is not int
            or thermal['hours_calculated'] != YEAR
            or type(thermal.get('warmup_hours')) is not int
            or thermal['warmup_hours'] != WARMUP):
        raise ValueError('Active composition requires8760 native output hours and744 initialization hours.')
    rows = thermal.get('hourly')
    if not isinstance(rows, list) or len(rows) != YEAR:
        raise ValueError('All current native hourly zone results are required.')
    ids = {z.id for z in physical.zones}
    totals = {z: dict(heating=[], cooling=[]) for z in ids}
    for zone in physical.zones:
        if len(zone.hours) != YEAR+WARMUP or zone.warmup_hours != WARMUP:
            raise ValueError('The final physical case must retain9504 native input hours.')
        annual = zone.hours[WARMUP:]
        for i, hour in enumerate(annual):
            date = datetime(2001, 1, 1) + timedelta(hours=i)
            if (hour.month, hour.hour_ending) != (date.month, date.hour+1):
                raise ValueError('The final active case changed its ordered standard-year clock.')
        if any(a.model_dump(mode='json') != b.model_dump(mode='json')
               for a, b in zip(zone.hours[:WARMUP], annual[-WARMUP:])):
            raise ValueError('Active initialization must repeat this same year final744 source hours.')
    for row in rows:
        if not isinstance(row, dict) or set(row.get('zones', {})) != ids:
            raise ValueError('Native output has lost or replaced a current thermal zone.')
        for zid in ids:
            z = row['zones'][zid]
            power = _number(z.get('power_w'), 'Native zone power')
            _number(z.get('air_temperature_c'), 'Native zone air temperature')
            totals[zid]['heating'].append(max(power, 0.)/1000)
            totals[zid]['cooling'].append(max(-power, 0.)/1000)
    reported = thermal.get('zones')
    if (not isinstance(reported, list) or len(reported) != len(ids)
            or {r.get('id') for r in reported if isinstance(r, dict)} != ids):
        raise ValueError('Native annual zone inventory is incomplete.')
    for r in reported:
        for use in ('heating', 'cooling'):
            _close(r.get('annual_'+use+'_need_kwh'), math.fsum(totals[r['id']][use]),
                   'Annual native '+use+' need/'+r['id'])
    for use in ('heating', 'cooling'):
        _close(thermal.get('annual_'+use+'_need_kwh'),
               math.fsum(math.fsum(v[use]) for v in totals.values()),
               'Whole native '+use+' need')


def _cooling(compiled, base, physical, services, role):
    """Rebind only the known original source, never a result-provided profile."""
    from . import penb_pipeline_technologies as technology
    profiles = compiled.get('pipeline_cooling_profiles', {})
    if not isinstance(profiles, dict):
        raise ValueError('The original cooling source inventory is malformed.')
    if role not in profiles:
        return None, None
    profile = technology.AnnualCooling.model_validate(profiles[role])
    source_sha = composition.physical_sha(base)
    if (profile.role != role or profile.physical_input_sha256 != source_sha
            or profile.services_sha256 != digest(services)):
        raise ValueError('The cooling source does not belong to the original active case and services.')
    original_services = compiled.get('pipeline_cooling_original_services')
    if original_services is not None and digest(original_services) != digest(services):
        raise ValueError('The original cooling and active-system service boundaries differ.')
    if len(profile.rooms) != 1 or profile.AHU_result_sha256:
        raise ValueError('The selected room source cannot duplicate an AHU exchange or silently allocate multiple rooms.')
    raw = profile.model_dump(mode='json')
    raw['physical_input_sha256'] = composition.physical_sha(physical)
    current = technology.AnnualCooling.model_validate(raw)
    receipt = dict(source_profile_sha256=digest(profile.model_dump(mode='json')),
                   original_physical_input_sha256=source_sha,
                   services_sha256=profile.services_sha256,
                   current_physical_input_sha256=current.physical_input_sha256,
                   rebinding=COOLING_REBINDING)
    return current, receipt


def _applied_supply(active, role, applied, fresh):
    """Check the applied physical T/x port and its retained source identity.

    Unused energy fields from the previous iterate are not re-solved here.
    All final energy values are independently recomputed in the current book.
    """
    if role not in active.ahu:
        if applied is not None or fresh is not None:
            raise ValueError('An absent AHU cannot acquire a result-supplied active supply.')
        return
    if not isinstance(applied, dict) or not isinstance(fresh, dict):
        raise ValueError('Both the actually applied and current freshly predicted AHU books are required.')
    for key in ('method', 'implementation_sha256', 'role', 'system_id', 'services_sha256',
                'period_id', 'source_profile_sha256', 'calendar', 'hours', 'warmup_hours'):
        if applied.get(key) != fresh.get(key):
            raise ValueError('The applied AHU changed its source/role identity: '+key)
    from . import penb_detailed_ahu_models as detailed
    profile=active.ahu[role]
    wanted = {z.zone_id for z in profile.zones}
    port_ids=detailed.port_room_ids(profile) if detailed.selected(profile) else wanted
    if (set(applied.get('bound_supply_by_zone', {})) != port_ids
            or set(applied.get('zones', {})) != wanted):
        raise ValueError('The applied AHU lost or inserted a served zone.')
    for zid in port_ids:
        raw = applied['bound_supply_by_zone'][zid]
        p = supply.BoundActiveSupply.model_validate(composition.plain(raw))
        f = supply.BoundActiveSupply.model_validate(composition.plain(fresh['bound_supply_by_zone'][zid]))
        if p.upstream_result_sha256 != digest(applied['zones'][zid]):
            raise ValueError('The applied supply and retained AHU zone book have different digests.')
        a, b = p.model_dump(mode='json'), f.model_dump(mode='json')
        for key in ('supply_temperature_c', 'upstream_result_sha256'):
            a.pop(key); b.pop(key)
        # Individual attained temperatures are the same iterated physical
        # ports as the mixed supply temperature above. Their device IDs and
        # flows remain exact source operands; supply_difference below checks
        # every individual temperature against the unchanged numeric limit.
        for value in (a,b):
            for device in (value.get('device_supply')or {}).values():
                device.pop('temperature_c')
        derived_heat=detailed.selected(profile)and any(zid in d.normative_generation_loss.room_ids()for d in profile.devices if d.normative_generation_loss is not None)
        if derived_heat:
            a.pop('additional_room_convective_gain_w');b.pop('additional_room_convective_gain_w')
            for value in (a,b):value['convective_heat_feedback'].pop('reference_room_temperature_c')
        rca=next((g for g in active.ahu[role].central_groups or []if g.recirculation is not None and zid in g.room_ids),None)
        if rca is not None:
            if p.recirculated_flow_m3_h is None or p.recirculation_device_id!=rca.physical_device_id:
                raise ValueError('Applied recirculation lost its physical source device and flow inventory.')
            for i,total in enumerate(rca.recirculation.actual_supply_flow_by_zone[zid]):
                if not math.isclose(p.eligible_flow_m3_h[i]+p.recirculated_flow_m3_h[i],total,rel_tol=1e-12,abs_tol=1e-12):
                    raise ValueError('Applied recirculation changed the prescribed total source flow.')
            for key in ('eligible_flow_m3_h','recirculated_flow_m3_h'):
                a.pop(key);b.pop(key)
        if a != b:
            raise ValueError('The applied AHU changed a source-owned non-iterated supply operand.')
        hours = applied['zones'][zid].get('hourly')
        if not isinstance(hours, list) or len(hours) != YEAR:
            raise ValueError('The applied AHU needs its full ordered8760 supply record.')
        for i, h in enumerate(hours):
            if not isinstance(h, dict) or type(h.get('hour_of_year')) is not int or h['hour_of_year'] != i+1:
                raise ValueError('The applied AHU source clock changed.')
            if _number(h.get('supply_temperature_c'), 'Applied supply temperature') != p.supply_temperature_c[i]:
                raise ValueError('Applied AHU rows and the actual native supply temperatures differ.')
            if rca is not None and (h.get('actual_fresh_flow_m3_h')!=p.eligible_flow_m3_h[i] or h.get('actual_recirculated_flow_m3_h')!=p.recirculated_flow_m3_h[i]):
                raise ValueError('Applied fresh/return flows differ from their own source-hour rows.')
            if detailed.selected(profile):
                if (p.duct_pressure_airflow is None
                        or h.get('actual_total_supply_flow_m3_h',h.get('actual_fresh_flow_m3_h'))!=p.eligible_flow_m3_h[i]
                        or h.get('actual_extract_flow_m3_h')!=p.duct_pressure_airflow.actual_room_extract_reference_m3_h[i]):
                    raise ValueError('Applied detailed source supply/extract flows differ from their own native ports.')
                if any(d.recirculation is not None for d in profile.devices) and not math.isclose(
                        _number(h.get('actual_fresh_flow_m3_h'),'Applied outdoor flow')
                        +_number(h.get('actual_recirculated_flow_m3_h'),'Applied return flow'),
                        p.eligible_flow_m3_h[i],rel_tol=1e-12,abs_tol=1e-9):
                    raise ValueError('Applied detailed recirculation did not close the native total supply flow.')
            if derived_heat:
                if (_number(h.get('additional_room_convective_gain_w'),'Applied derived unit heat')!=p.additional_room_convective_gain_w[i]
                        or h.get('unit_generation_feedback_coefficient_w_k')!=p.convective_heat_feedback.coefficient_w_k[i]
                        or h.get('unit_generation_reference_room_temperature_c')!=p.convective_heat_feedback.reference_room_temperature_c[i]):
                    raise ValueError('Applied normative unit heat differs from its own hourly M2 port.')
            x = _number(h.get('supply_humidity_ratio_kg_kg'), 'Applied supply water content')
            if not 0 <= x <= .5:
                raise ValueError('Applied supply water content is outside the selected physical boundary.')


def _reference_review(active, services, role, fresh):
    """Observe operands; a documented scalar alone is not method acceptance."""
    if role == 'actual' or role not in active.ahu:
        return dict(applicable=False, method_accepted=False, reasons=[])
    from . import penb_detailed_ahu_models as detailed
    if detailed.selected(active.ahu[role]):
        return dict(applicable=True,method_accepted=False,source_method=detailed.METHOD,
            physical_device_ids=[d.physical_device_id for d in active.ahu[role].devices],
            reasons=['The independently supplied detailed reference units require their own current Czech recovery, fan and generation method acceptance; source integrity alone does not establish that convention.'])
    rows = []
    for z in active.ahu[role].zones:
        expected = 0. if services['zones'][z.zone_id]['residential'] else .30
        rows.append(dict(zone_id=z.zone_id,
            annual_heating_recovery_parameter=z.reference_annual_heating_recovery_efficiency,
            expected_annual_heating_recovery_parameter=expected,
            annual_moisture_recovery_parameter=z.reference_annual_moisture_recovery_efficiency,
            nominal_hourly_temperature_effectiveness=z.sensible_recovery_efficiency,
            nominal_hourly_moisture_effectiveness=z.moisture_recovery_efficiency,
            hourly_method_basis=z.reference_hourly_recovery_method_basis.model_dump(mode='json'),
            generation_parameters=dict(humidification=.70, dehumidification=.65),
            all_requested_states_met=fresh['all_requested_states_met']))
    return dict(applicable=True, method_accepted=False, zones=rows, reasons=[
        'Reference .30/.20 recovery and .70/.65 generation parameters require their independently source-reviewed hourly H/C/humidity application; this fixed-point integrity check does not approve that method.'
    ])


def evaluate(configuration, compiled, case, *, reference=False, purpose=None):
    """Reproduce supply/gain transformation and the *whole* current source book.

    Reference callers pass their independently built original role case as
    ``compiled.actual``.  Report-only gain attribution is not executable data.
    No thermal PDE is run here; native solver validity remains a separate gate.
    """
    result = dict(method=METHOD, verified=False, identity=False,
        source_book_recomputed=False, unchanged_non_gain_operands_verified=False,
        scope='source_owned_active_supply_plus_exact_service_room_gain_transformation',
        source_methods_accepted=False, whole_PENB_accepted=False, can_issue=False, reasons=[])
    try:
        if type(reference) is not bool or (reference and purpose not in ('classification', 'requirement')) or (not reference and purpose is not None):
            raise ValueError('The active reference role must come from the exact server calculation context.')
        role = purpose if reference else 'actual'
        if not isinstance(compiled, dict) or not isinstance(case, dict):
            raise ValueError('The original compilation and current case must be mappings.')
        active = designs.ActiveSystems.model_validate(compiled.get('pipeline_active_systems'))
        if role not in set(active.ahu) | set(active.chp):
            raise ValueError('No original active design belongs to this calculation role.')
        base, physical = compiled.get('actual'), case.get('physical_input')
        if not isinstance(base, epb_building.Building) or not isinstance(physical, epb_building.Building):
            raise ValueError('Original and final typed native Building inputs are required.')
        base = epb_building.Building.model_validate(base.model_dump(mode='python'))
        physical = epb_building.Building.model_validate(physical.model_dump(mode='python'))
        if digest(configuration.model_dump(mode='json')) != compiled.get('configuration_sha256'):
            raise ValueError('The active source composition changed the compiled configuration.')
        services = compiled.get('pipeline_active_original_services')
        if not isinstance(services, dict):
            raise ValueError('The immutable original pre-attribution active services are missing.')
        if digest(_services_without_reporting(compiled.get('services'))) != digest(_services_without_reporting(services)):
            raise ValueError('Executable service operands changed after active compilation.')
        if 'services' in case and digest(_services_without_reporting(case['services'])) != digest(_services_without_reporting(services)):
            raise ValueError('The result replaced the immutable active service boundary.')
        composition.validate_origin(active, configuration, dict(compiled, services=services), role, base)
        origin_sha = composition.physical_sha(base)
        if case.get('active_origin_physical_input_sha256') != origin_sha:
            raise ValueError('The active case lost its exact original compiled physical input identity.')
        _native(physical, case.get('thermal'))
        normalized = composition.normalize_active_base(base, active, services, role)
        recorded_normalized = case.get('active_normalized_base')
        if (not isinstance(recorded_normalized, epb_building.Building)
                or recorded_normalized.model_dump(mode='json') != normalized.model_dump(mode='json')):
            raise ValueError('The active normalized base was not reproduced from original source operands.')
        ids = {z.id for z in base.zones}
        applied = case.get('applied_recoveries_kwh')
        if not isinstance(applied, dict) or set(applied) != ids:
            raise ValueError('The applied source heat must cover every original zone exactly once.')
        applied = {z: _series(v, 'Applied room heat/'+z) for z, v in applied.items()}
        solar_context = None
        if role == 'actual' and (solar := compiled.get('pipeline_solar_thermal')) is not None:
            from . import penb_solar_thermal_main
            solar_context = penb_solar_thermal_main.context(configuration, solar)
        expected = composition.physical_with_ports(normalized, case.get('applied_ahu_result'), applied, configuration,
                                                   solar_context=solar_context,role=role)
        if expected.model_dump(mode='json') != physical.model_dump(mode='json'):
            raise ValueError('The final physical case changed geometry/flow/source or another operand outside its exact allowed active-supply/gain transformation.')
        fresh_ahu = composition.predict_ahu(active, configuration, services, physical, case['thermal'], role)
        if digest(case.get('current_ahu_result')) != digest(fresh_ahu):
            raise ValueError('The retained current AHU book differs from a fresh final-temperature prediction.')
        if fresh_ahu is not None and any(not row['matches_declared_heating_fraction']
                for row in fresh_ahu.get('detailed_reference_recovery_audit',{}).values()):
            raise ValueError('Hodinový návrh podrobného referenčního ZZT nepotvrdil vlastní roční parametr vytápění.')
        if fresh_ahu is not None and (fresh_ahu['requirements'] or not fresh_ahu['all_requested_states_met']
                or fresh_ahu.get('thermal_and_carrier_ports_complete') is not True):
            raise ValueError('The actual attained AHU states leave an explicit capacity/moisture requirement.')
        _applied_supply(active, role, case.get('applied_ahu_result'), fresh_ahu)
        cooling, cooling_receipt = _cooling(compiled, base, physical, services, role)
        from . import penb_pipeline_services, penb_solar_shared_reference
        reference_solar_system = penb_solar_shared_reference.selected(compiled) if reference else None
        emission_pair = case.get('heating_emission_pair') if not reference else None
        if emission_pair is not None:
            from .penb_active_coupling import verify_emission_supply
            verify_emission_supply(emission_pair, active, configuration, services, fresh_ahu)
        fresh = penb_pipeline_services.calculate(case['thermal'], services, configuration,
            case=physical, cooling=cooling, reference=reference, reference_purpose=purpose,
            active_systems=active, ahu_result=fresh_ahu, solar_context=solar_context,
            reference_solar_system=reference_solar_system, heating_emission=emission_pair)
        if cooling_receipt is not None:
            fresh['selected_cooling_fixed_point_binding'] = cooling_receipt
        if not isinstance(case.get('systems'), dict) or digest(fresh) != digest(case['systems']):
            raise ValueError('The full supplied service/carrier/source book differs from a fresh current composition.')
        heat = fresh.get('recoverable_zone_kwh')
        if not isinstance(heat, dict) or set(heat) != ids:
            raise ValueError('The current source heat inventory changed.')
        maximum = max(max(abs(a-b) for a, b in zip(_series(heat[z], 'Fresh room heat/'+z), applied[z])) for z in ids)
        if maximum >= 1e-6:
            raise ValueError('The applied room heat does not converge with the current source calculation.')
        reported = _number(case.get('maximum_recoverable_iteration_difference_kwh'), 'Reported source heat convergence')
        if not 0 <= reported < 1e-6 or abs(reported-maximum) > 1e-12:
            raise ValueError('The reported source heat convergence does not reproduce current source rows.')
        difference = composition.supply_difference(case.get('applied_ahu_result'), fresh_ahu)
        reported_supply = case.get('active_supply_iteration_difference')
        if not isinstance(reported_supply, dict) or set(reported_supply) != set(LIMITS):
            raise ValueError('The exact current supply/moisture convergence record is missing.')
        for name, limit in LIMITS.items():
            value = _number(difference[name], 'Current supply convergence/'+name)
            reported_value = _number(reported_supply[name], 'Reported supply convergence/'+name)
            if not 0 <= value < limit or abs(value-reported_value) > min(1e-12, limit/100):
                raise ValueError('The reported active supply/moisture convergence is not reproduced: '+name)
        iterations = case.get('recoverable_loss_iterations')
        if type(iterations) is not int or not 1 <= iterations <= 40:
            raise ValueError('The active supply/source iteration count must be within1–40.')
        result.update(verified=True,
            identity=base.model_dump(mode='json') == physical.model_dump(mode='json'),
            source_book_recomputed=True, unchanged_non_gain_operands_verified=True,
            role=role, base_input_sha256=digest(base.model_dump(mode='json')),
            final_input_sha256=digest(physical.model_dump(mode='json')),
            native_input_sha256=composition.physical_sha(physical),
            source_design_sha256=digest(active.model_dump(mode='json')),
            original_services_sha256=digest(services), source_book_sha256=digest(fresh),
            applied_recoveries_sha256=digest(applied),
            maximum_fixed_point_difference_kwh=maximum,
            active_supply_iteration_difference=difference, iterations=iterations,
            annual_applied_heat_kwh={z: math.fsum(v) for z, v in applied.items()},
            current_AHU_freshly_predicted=fresh_ahu is not None,
            current_attained_AHU_states_met=fresh_ahu['all_requested_states_met'] if fresh_ahu is not None else None,
            current_AHU_thermal_and_carrier_ports_complete=fresh_ahu['thermal_and_carrier_ports_complete'] if fresh_ahu is not None else None,
            historical_applied_AHU_energy_rows_recomputed=False,
            original_compiler_operands_reconstructed=True,
            reference_method_review=_reference_review(active, services, role, fresh_ahu))
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as error:
        result['reasons'].append(str(error))
    return result
