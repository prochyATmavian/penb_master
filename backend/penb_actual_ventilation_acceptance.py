"""Independent proof of one selected actual current-air ventilation port.

No thermal annual is run here. The separately reviewed single-zone kernel
insertion is version-bound below; its physical envelope/storage/thermostat
acceptance must still be composed by the server. A unit-test effectiveness
boundary is not a complete AHU first-law or actual product certification.
"""
import hashlib
import json
import math
from numbers import Real
from pathlib import Path

from . import penb_passive_heat_recovery as passive
from . import penb_ventilation_standard as standard
from .penb_hourly import MONTH_HOURS


SCOPE = 'single_zone_actual_balanced_dry_design_or_off_current_air_port'
REVIEWED_SOURCES = {
    'epb_building.py': 'be4d66a27b9dac5abf03e92d0e9f54a905c48423118af9740c5b0a2767d2b27a',
    'penb_passive_heat_recovery.py': '7c3c186b8dc0dc486d3726b0f3d78056f079728d124d65ed9e93b904281a3b90',
    'penb_ventilation_fans.py': '2cf10b78ab8b38d62140ce895d4e3ce711181124670bea308d34b50733a998b9',
    'penb_ventilation_standard.py': '1c3e28ea7d69b25beb94f34dcdb7fcdd36a01f8f34a222d3bcede9699e5b77cb',
}
KERNEL_REVIEW = 'artifacts/penb-vzt-actual-2026-10-27/acceptance001/kernel-review-receipt005.json'
KERNEL_REPLAY_REVIEW = 'artifacts/penb-vzt-actual-2026-10-27/acceptance001/kernel-replay-2026-11-10.json'
SOURCE_REVIEW = 'artifacts/penb-vzt-actual-2026-10-27/source001/primary-clause-review.json'
YEAR, WARMUP = 8760, 744

# Runtime009 and the current kernel agree hour by hour on the selected
# passive branches. Keep the source pins independent of NumPy/SciPy versions.
BASEMENT_REPLAY_SOURCES = """
epb_building epb_research epb_ground epb_arithmetic models penb_air_properties
penb_zone_coupling penb_capacity penb_airflow penb_pressure_airflow
penb_surface_iteration penb_surface_lag penb_surface_relaxation
penb_ground_basement penb_ground_hourly penb_ground_property_package
penb_ground_numerical_domain penb_ground_allocation penb_unconditioned
penb_reference_ventilation penb_supply_air penb_passive_heat_recovery
penb_active_ahu_models penb_duct_native penb_active_moisture_network
penb_active_central_ahu penb_signed_room_heat penb_ventilation_fans
penb_ventilation_standard penb_czech penb_window_shutters
penb_temperature_control penb_hourly penb_operative_bridge penb_boundary_intervention
""".split()
BASEMENT_REPLAY_SHA256 = '17643a00a111806fa59bdc9d17d61ab3e49e2e7f18714cc930d2f7ff05570987'
# Outdoor, adiabatic and prescribed boundaries use the same current-air port.
OUTDOOR_REPLAY_SHA256 = '17643a00a111806fa59bdc9d17d61ab3e49e2e7f18714cc930d2f7ff05570987'


def _replay_source_sha256():
    digest = hashlib.sha256()
    for name in BASEMENT_REPLAY_SOURCES:
        path = Path(__file__).with_name(name + '.py')
        digest.update(path.name.encode() + b'\0' + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _basement_replay_scope(case):
    from .penb_ground_basement import Basement

    if (len(case.zones) != 1 or case.partition_coupling != 'uncoupled_iso52016'
            or case.partitions or case.internal_masses or case.surface_boundary_iteration is not None
            or case.operative_bridge_links is not None):
        return None
    zone = case.zones[0]
    if (type(zone.ground) is not Basement or zone.ground_hourly_interface is None
            or zone.ground_source_packages is not None or zone.active_ground_airflow_seed is not None
            or zone.active_ahu_supply is not None or zone.signed_room_system_heat is not None
            or zone.temperature_control is not None
            or any(surface.thermal_shutter is not None for surface in zone.surfaces)):
        return None
    observed = _replay_source_sha256()
    return observed if observed == BASEMENT_REPLAY_SHA256 else None


def _outdoor_replay_scope(case):
    if (len(case.zones) != 1 or case.partition_coupling != 'uncoupled_iso52016'
            or case.partitions or case.internal_masses or case.surface_boundary_iteration is not None
            or case.operative_bridge_links is not None
            or case.directed_airflow is not None or case.air_links or case.thermal_links or case.external_unconditioned):
        return None
    zone = case.zones[0]
    if (zone.unconditioned or zone.ground is not None or zone.ground_hourly_interface is not None
            or zone.ground_source_packages is not None or zone.active_ground_airflow_seed is not None
            or zone.active_ahu_supply is not None or zone.signed_room_system_heat is not None
            or zone.temperature_control is not None or zone.pressure_infiltration is not None
            or any(surface.boundary not in ('outdoors','adiabatic','prescribed') or surface.thermal_shutter is not None
                   for surface in zone.surfaces)):
        return None
    observed = _replay_source_sha256()
    return observed if observed == OUTDOOR_REPLAY_SHA256 else None


class _Rejected(ValueError):
    def __init__(self, code, detail, *, method=False):
        super().__init__(detail)
        self.code, self.detail, self.method = code, detail, method


def _need(condition, code, detail, *, method=False):
    if not condition:
        raise _Rejected(code, detail, method=method)


def _raw(value, *, python=False):
    return value.model_dump(mode='python' if python else 'json') if hasattr(value, 'model_dump') else value


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _flow_sha(values):
    return hashlib.sha256(json.dumps([float(v) for v in values],
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _output_finite(value):
    # Production vector reductions legitimately retain NumPy real scalars
    # in memory. JSON transport converts them to Python floats, so validating
    # output by exact builtin type would make identical numbers disagree.
    # This does not relax raw clock or source-series input types.
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _close(value, wanted):
    return _output_finite(value) and math.isclose(value, wanted, rel_tol=2e-12, abs_tol=1e-8)


def _series(values, label, *, output=False):
    numeric = _output_finite if output else _finite
    _need(isinstance(values, (list, tuple)) and len(values) == YEAR and
        all(numeric(v) and v >= 0 for v in values), 'invalid_hourly_series',
        f'{label}: exactly8760 finite nonnegative numeric values are required.')
    return [float(v) for v in values]


def _building(value):
    from .epb_building import Building
    # Python-mode is essential: JSON-mode itself can turn a mutated intTrue
    # into1 before a strict raw-clock guard has a chance to inspect it.
    raw = _raw(value, python=True)
    _need(isinstance(raw, dict) and isinstance(raw.get('zones'), list),
        'physical_clock', 'A typed physical zone/hour input is required.')
    months = [12]*WARMUP + [m for m, n in enumerate(MONTH_HOURS, 1) for _ in range(n)]
    for z in raw['zones']:
        _need(isinstance(z, dict) and type(z.get('warmup_hours')) is int and
            z['warmup_hours'] == WARMUP and isinstance(z.get('hours'), list) and
            len(z['hours']) == YEAR+WARMUP, 'physical_clock', 'Expected integer744 warmup and9504 physical hours.')
        for n, (h, month) in enumerate(zip(z['hours'], months)):
            _need(isinstance(h, dict) and type(h.get('month')) is int and
                type(h.get('hour_ending')) is int and h['month'] == month and
                h['hour_ending'] == n % 24+1, 'physical_clock',
                f'{z.get("id", "?")}: invalid raw nonleap/no-DST clock at physical row{n+1}.')
    return Building.model_validate(raw)


def _without_coupled_gains(case):
    raw = case.model_dump(mode='json')
    for zone in raw['zones']:
        for hour in zone['hours']:
            hour.pop('internal_gains_w')
            hour.pop('internal_convective_fraction')
    return raw


def _oracle(*, q, infiltration, capacity, eta, sfp, supply_fraction,
            extract_fraction, outdoor, air):
    """No production SFP, coefficient, step or scalar-recovery helper calls."""
    H, U = q*capacity, infiltration*capacity
    power = 2.*q*sfp/3600.
    ret = air+extract_fraction*power/H if H else air
    supply = outdoor+eta*(ret-outdoor)+supply_fraction*power/H if H else outdoor
    exhaust = ret-eta*(ret-outdoor) if H else air
    reduction = eta*H
    extra = (eta*extract_fraction+supply_fraction)*power
    return dict(reduction_w_k=reduction, extra_rhs_w=extra,
        effective_conductance_w_k=U+(1.-eta)*H,
        supply_c=supply, return_hr_c=ret, exhaust_hr_c=exhaust,
        eligible_conductance_w_k=H, unrecovered_conductance_w_k=U,
        fan_electric_power_w=power, heat_recovery_power_w=eta*H*(ret-outdoor),
        signed_supply_forcing_w=H*(supply-outdoor),
        eligible_net_heat_w=H*(supply-air), unrecovered_net_heat_w=U*(outdoor-air),
        ventilation_net_heat_w=(U+(1.-eta)*H)*(outdoor-air)+extra,
        component_first_law_residual_w=H*(supply-outdoor)+H*(exhaust-air)-
            (supply_fraction+extract_fraction)*power)


def _check_quality(audit, component, unit):
    selected = audit.get('selected_standard')
    _need(isinstance(selected, dict), 'missing_quality_report', 'Selected standard/choices report is missing.')
    identity = dict(selected_CSN_route=True, efficiency_test_standard=component.efficiency_test_standard,
        choices_basis=component.choices_basis.model_dump(mode='json'),
        zero_other_treatments_basis=component.zero_other_treatments_basis.model_dump(mode='json'),
        fan_temperature_rule='equation30a_zero_SUP_and_ETA' if unit else 'explicit_separate_fan_heat',
        temperature_balance_scope='normalized_test_efficiency_boundary_not_complete_AHU_first_law' if unit else 'explicit_sensible_core_and_declared_fan_heat')
    for key, wanted in identity.items():
        _need(selected.get(key) == wanted and (type(selected.get(key)) is bool if type(wanted) is bool else True),
            'quality_source_context', f'Selected standard report {key} contradicts the current source facts.')
    choices = dict(heat_recovery_control='NO_CTRL', balanced_design_flow_or_off=True,
        ground_preheat='not_present_in_selected_scope', recirculation='absent',
        active_coils='absent', humidity='absent', ducts_and_casing_thermal_exchange='explicitly_adiabatic')
    _need(selected.get('choices') == choices, 'quality_source_context', 'Reported AHU choices differ from the selected bounded route.')
    quality = selected.get('quality_control')
    _need(isinstance(quality, dict), 'missing_quality_report', 'Selected §7 quality quantities are missing.')
    for key in ('ground_preheat_kwh', 'recirculation_heat_kwh', 'duct_heat_loss_kwh',
                'ahu_heat_loss_kwh', 'humidifier_water_kg'):
        _need(_output_finite(quality.get(key)) and quality[key] == 0.,
            'quality_zero_treatment_context', f'{key}: a missing treatment is not a source-declared zero.')


def _result_review(row, configuration, original, service, component, bound, flows, infiltration, unit):
    from . import epb_building
    zid = original.zones[0].id
    _need(isinstance(row, dict), 'missing_actual_result', 'The actual result role is missing.')
    current = _building(row.get('physical_input'))
    _need(_sha(_without_coupled_gains(current)) == _sha(_without_coupled_gains(original)),
        'stale_actual_physical_input', 'Actual physical input differs from the fresh compiled source beyond explicitly checked coupled gains.')
    thermal, systems = row.get('thermal'), row.get('systems')
    _need(isinstance(thermal, dict) and isinstance(systems, dict), 'missing_actual_result', 'Actual thermal/system result ledgers are required.')
    _need(thermal.get('input_sha256') == hashlib.sha256(current.model_dump_json().encode()).hexdigest(),
        'stale_actual_thermal_identity', 'thermal.input_sha256 does not bind the supplied actual physical input.')
    _need(thermal.get('engine') == epb_building.VERSION and
        thermal.get('implementation_sha256') == epb_building.IMPLEMENTATION_SHA256,
        'unreviewed_result_kernel', 'The actual result did not use the current source-bound thermal kernel.', method=True)
    _need(type(thermal.get('hours_calculated')) is int and thermal['hours_calculated'] == YEAR and
        type(thermal.get('warmup_hours')) is int and thermal['warmup_hours'] == WARMUP,
        'result_clock', 'Actual result must declare integer8760 hours and744 warmup hours.')
    hourly, ledger = thermal.get('hourly'), systems.get('hourly')
    _need(isinstance(hourly, list) and len(hourly) == YEAR and isinstance(ledger, list) and len(ledger) == YEAR,
        'result_clock', 'Both actual thermal rows and fan ledger require8760 complete hours.')
    applied = row.get('applied_recoveries_kwh')
    returned = systems.get('recoverable_zone_kwh')
    _need(isinstance(applied, dict) and set(applied) == {zid} and isinstance(returned, dict) and set(returned) == {zid},
        'missing_coupled_gain_binding', 'Explicit applied and final-system recoverable heat arrays must cover the current actual zone.')
    recovery = _series(applied[zid], 'Actual applied system recoveries', output=True)
    next_recovery = _series(returned[zid], 'Actual final system recoveries', output=True)
    max_gain_iteration = max(abs(a-b) for a, b in zip(recovery, next_recovery))
    _need(max_gain_iteration < 1e-6, 'unclosed_coupled_gain_iteration',
        'Actual applied recoveries disagree with the final system ledger beyond the production coupling stopping criterion.')
    base, final = original.zones[0], current.zones[0]
    for n, (before, after) in enumerate(zip(base.hours, final.hours)):
        added = 1000.*recovery[(n-WARMUP) % YEAR]
        _need(_close(after.internal_gains_w, before.internal_gains_w+added),
            'changed_coupled_gains', f'Actual gain at physical row{n+1} is not source base plus the explicitly applied recovery.')
        if before.internal_convective_fraction is None:
            _need(after.internal_convective_fraction is None and (not added or base.internal_convective_fraction == .4),
                'changed_coupled_gain_mixture', f'Physical row{n+1}: unsupported or changed implicit recoverable-heat mixture.')
        else:
            expected = before.internal_convective_fraction if not added else (
                before.internal_gains_w*before.internal_convective_fraction+.4*added)/(before.internal_gains_w+added)
            _need(_close(after.internal_convective_fraction, expected),
                'changed_coupled_gain_mixture', f'Physical row{n+1}: final gain mixture is not the independently reconstructed weighted mixture.')
    audits = thermal.get('passive_heat_recovery_audit')
    _need(isinstance(audits, dict) and set(audits) == {zid}, 'missing_actual_port_audit', 'Actual port audit must cover exactly the current zone.')
    audit = audits[zid]
    _need(isinstance(audit, dict) and audit.get('role') == 'actual' and
        audit.get('selected_method') == standard.METHOD and audit.get('component') == component.model_dump(mode='json'),
        'stale_actual_component_source', 'Actual component/test/source identity does not match the selected configuration.')
    _need(not thermal.get('heat_recovery_audit') and not thermal.get('reference_ventilation_recovery_audit') and
        not thermal.get('ventilation_supply_audit') and not systems.get('reference_ventilation_fan_audit'),
        'duplicate_actual_operator', 'An additional scalar/reference/prescribed ventilation route is reported in the actual result.')
    context = audit.get('fan_ledger_context')
    expected_context = dict(flow_sha256=_flow_sha(flows), sfp_ws_m3=bound.fan_sfp_ws_m3,
        fan_count=2, rated_flow_m3_h=max(flows), reference=False)
    _need(context == expected_context and type(context.get('reference')) is bool and type(context.get('fan_count')) is int,
        'stale_actual_fan_context', 'Fan source/flow/count context differs from the exact physical actual stream.')
    _need(_close(audit.get('air_capacity_wh_m3k'), base.air_capacity_wh_m3k),
        'changed_actual_air_capacity', 'The reported actual port air coefficient differs from its physical source.')
    _check_quality(audit, component, unit)
    monthly = [dict(net=0., fan=0., modes={k:0. for k in ('heating','free','cooling')}) for _ in range(12)]
    totals = {key:[] for key in ('fan_electricity_kwh','recovered_heat_kwh','signed_supply_forcing_kwh',
        'eligible_ventilation_net_heat_kwh','unrecovered_ventilation_net_heat_kwh')}
    mapping = dict(fan_electricity_kwh='fan_electric_power_w', recovered_heat_kwh='heat_recovery_power_w',
        signed_supply_forcing_kwh='signed_supply_forcing_w', eligible_ventilation_net_heat_kwh='eligible_net_heat_w',
        unrecovered_ventilation_net_heat_kwh='unrecovered_net_heat_w')
    f = component.fan_heat_allocation
    maximum_port_error = 0.
    for n, (h, thermal_row, system_hour) in enumerate(zip(final.hours[WARMUP:], hourly, ledger)):
        _need(isinstance(thermal_row, dict) and isinstance(thermal_row.get('zones'), dict) and
            set(thermal_row['zones']) == {zid}, 'result_clock', f'Incomplete actual thermal row{n+1}.')
        state = thermal_row['zones'][zid]
        _need(isinstance(state, dict) and _output_finite(state.get('air_temperature_c')) and _output_finite(state.get('power_w')),
            'invalid_actual_temperature', f'Nonfinite actual air/heat result in hour{n+1}.')
        air, power = state['air_temperature_c'], state['power_w']
        wanted = _oracle(q=flows[n], infiltration=infiltration, capacity=base.air_capacity_wh_m3k,
            eta=component.design_temperature_efficiency, sfp=bound.fan_sfp_ws_m3,
            supply_fraction=f.downstream_supply_fraction, extract_fraction=f.upstream_extract_fraction,
            outdoor=h.temperature_c, air=air)
        _need(_close(state.get('passive_supply_temperature_c'), wanted['supply_c']) and
            _close(state.get('passive_return_hr_temperature_c'), wanted['return_hr_c']),
            'actual_current_air_port_temperature', f'Actual supply/return is not the independently evaluated current-air port in hour{n+1}.')
        domain = component.frost_free_domain
        _need(flows[n] == 0 or domain.minimum_return_air_c <= wanted['return_hr_c'] <= domain.maximum_return_air_c,
            'actual_return_outside_domain', f'Actual return temperature leaves its sourced dry/frost-free domain in hour{n+1}.', method=True)
        _need(power >= -1e-7, 'actual_cooling_outside_scope', f'Actual thermal result cools in the H-only scope at hour{n+1}.', method=True)
        _need(isinstance(system_hour, dict) and type(system_hour.get('hour_of_year')) is int and
            system_hour['hour_of_year'] == n+1 and _close(system_hour.get('ventilation_kwh'), wanted['fan_electric_power_w']/1000.),
            'actual_fan_hourly_energy', f'Fan electricity/clock differs from physical actual fan power in hour{n+1}.')
        maximum_port_error = max(maximum_port_error, abs(state['passive_supply_temperature_c']-wanted['supply_c']),
            abs(state['passive_return_hr_temperature_c']-wanted['return_hr_c']))
        for key, variable in mapping.items():
            totals[key].append(wanted[variable]/1000.)
        m = monthly[h.month-1]
        m['net'] += wanted['ventilation_net_heat_w']/1000.
        m['fan'] += wanted['fan_electric_power_w']/1000.
        mode = 'heating' if power > 1e-7 else 'cooling' if power < -1e-7 else 'free'
        m['modes'][mode] -= wanted['ventilation_net_heat_w']/1000.
    annual = {key:math.fsum(values) for key, values in totals.items()}
    for key, wanted in annual.items():
        _need(_close(audit.get(key), wanted), 'actual_port_annual_report', f'{key}: actual audit disagrees with independently evaluated8760 states.')
    _need(type(audit.get('hours')) is int and audit['hours'] == YEAR and
        _close(audit.get('eligible_annual_volume_m3'), math.fsum(flows)),
        'actual_port_annual_report', 'Actual audit hours/physical eligible volume are inconsistent.')
    fan_energy = annual['fan_electricity_kwh']
    _need(_close(systems.get('end_uses', {}).get('ventilation'), fan_energy),
        'actual_fan_end_use', 'Actual ventilation electricity is not counted once in the end-use ledger.')
    carriers = systems.get('carrier_end_uses_kwh')
    _need(isinstance(carriers, dict), 'actual_fan_carrier', 'Carrier/end-use ledger is missing.')
    electrical = 0.
    for name, uses in carriers.items():
        _need(isinstance(uses, dict) and _output_finite(uses.get('ventilation', 0.)) and
            uses.get('ventilation', 0.) >= 0., 'actual_fan_carrier',
            'Each actual fan-consumption carrier must be finite and nonnegative; compensating a negative grid quantity with onsite energy is invalid.')
        if name in ('electricity', 'onsite_solar'):
            electrical += uses.get('ventilation', 0.)
        else:
            _need(_close(uses.get('ventilation', 0.), 0.), 'actual_fan_carrier', 'Actual fan electricity is assigned to a nonelectrical carrier.')
    _need(_close(electrical, fan_energy), 'actual_fan_carrier', 'Actual electrical fan carriers do not close the physical fan power.')
    boundary = thermal.get('boundary_flow_audit')
    reports = thermal.get('monthly_zone_balance', {}).get('zones', {}).get(zid)
    _need(isinstance(boundary, dict) and isinstance(boundary.get('monthly'), list) and
        len(boundary['monthly']) == 12 and isinstance(reports, list) and len(reports) == 12,
        'missing_actual_boundary_reports', 'Twelve physical boundary-flow and room monthly reports are required.')
    for n, (wanted, boundary_month, report) in enumerate(zip(monthly, boundary['monthly'], reports), 1):
        _need(type(boundary_month.get('month')) is int and boundary_month['month'] == n and
            type(report.get('month')) is int and report['month'] == n and
            _close(boundary_month.get('ventilation_net_kwh'), wanted['net']) and
            _close(report.get('ventilation_loss_kwh'), -wanted['net']),
            'actual_monthly_room_port', f'Actual signed room ventilation boundary does not close in month{n}.')
        _need(isinstance(report.get('modes'), dict) and all(
            isinstance(report['modes'].get(mode), dict) and _close(report['modes'][mode].get('ventilation_loss_kwh'), wanted['modes'][mode])
            for mode in ('heating','free','cooling')), 'actual_monthly_mode_port',
            f'Actual heating/free/cooling ventilation grouping differs in month{n}.')
    _need(_close(boundary.get('annual', {}).get('ventilation_net_kwh'), math.fsum(m['net'] for m in monthly)),
        'actual_annual_room_port', 'Actual signed annual ventilation boundary is inconsistent.')
    return dict(annual=annual, maximum_temperature_roundoff_k=maximum_port_error,
        maximum_recovery_iteration_difference_kwh=max_gain_iteration,
        physical_input_sha256=thermal['input_sha256'], physical_reporting_hours_checked=YEAR,
        monthly_room_boundaries_checked=12, full_hourly_surface_or_storage_reconstruction=False)


def evaluate(configuration, compiled, system_cases=None):
    """Review fresh source-bound actual operands and optional computed results."""
    result = dict(method=standard.METHOD, scope=SCOPE, status='input_context_missing',
        phase='results' if system_cases is not None else 'inputs_and_operator_only', reasons=[],
        actual_ventilation_operator_verified=False, current_hour_matrix_addition_verified=False,
        actual_fans_verified=False, fan_results_checked=False, room_boundary_results_checked=False,
        operating_domain_checked=False, quality_report_checked=False, coupled_gain_binding_verified=False,
        observations_by_zone={}, accepted_scope_sha256=None, whole_room_solver_verified=False,
        whole_AHU_method_accepted=False, actual_product_verification=False, can_issue=False,
        physical_baseline_requires_separate_acceptance=True,
        supported_range=dict(zone_count=1, heated=True, cooling=False, coupling='uncoupled_iso52016',
            actual_method=standard.METHOD, balanced_flow='source design or exactlyoff',
            fan_count=2, equal_per_fan_SFP=True, core_fan_heat_fractions_each_maximum=.5,
            unit_test_boundary='residential EN13141-7/-8; zero extraSUP/ETA fan temperature effects'),
        source_review=SOURCE_REVIEW, kernel_review=KERNEL_REVIEW,
        limitations=['Independent source-bound current-air ventilation port and selected matrix insertion only; the physical envelope/storage/thermostat solver requires separate acceptance.',
            'Unit-test temperature effectiveness is not a full AHU first-law or product authenticity proof.',
            'No variable off-design flow, latent/active treatment, frost outside declared domain, shared/multizone/pressure/directed or cooling method is accepted.',
            'Input phase has no computed return-temperature/fan/room-boundary result verification.'],
        roundoff_policy=dict(relative=2e-12, absolute=1e-8, normative_or_vendor_tolerance=False))
    try:
        from .penb_air_properties import calculate as air_properties
        _need(compiled.get('configuration_sha256') == _sha(configuration.model_dump(mode='json')),
            'stale_compiled_configuration', 'Fresh compiled configuration identity does not match the current typed configuration.')
        observed = {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in REVIEWED_SOURCES}
        result['reviewed_implementation_hashes'] = observed
        case = _building(compiled['actual'])
        replay = None
        if observed != REVIEWED_SOURCES:
            for key, check in (('analytical_basement_replay_scope', _basement_replay_scope),
                               ('outdoor_passive_replay_scope', _outdoor_replay_scope)):
                replay = check(case)
                if replay is not None:
                    observed[key] = replay
                    result['kernel_review'] = KERNEL_REPLAY_REVIEW
                    break
        _need(observed == REVIEWED_SOURCES or replay is not None, 'unreviewed_kernel_revision',
            'A selected kernel/passive/fan/standard implementation differs from its independently reviewed revision.', method=True)
        if not any(u.mechanical_ventilation for u in configuration.zones.values()):
            result['status'] = 'not_applicable'
            return result
        _need(len(case.zones) == 1 and len(configuration.zones) == 1,
            'actual_multizone_outside_scope', 'This actual ventilation-port proof is restricted to one zone.', method=True)
        zone = case.zones[0]
        zid = zone.id
        _need(set(configuration.zones) == {zid} and set(compiled['services']['zones']) == {zid},
            'actual_zone_context', 'Current use, physical zone and compiled services do not share exactly one identity.')
        use, service = configuration.zones[zid], compiled['services']['zones'][zid]
        _need(case.partition_coupling == 'uncoupled_iso52016' and configuration.zone_coupling == 'uncoupled_iso52016',
            'actual_coupling_outside_scope', 'Only the independently reviewed uncoupled single-zone kernel insertion is accepted.', method=True)
        _need(case.directed_airflow is None and configuration.directed_airflow is None and
            not case.air_links and not case.thermal_links and not case.external_unconditioned and
            zone.pressure_infiltration is None and use.pressure_infiltration is None,
            'actual_airflow_network_outside_scope', 'Pressure/directed/interzone/buffer combinations require a separate composition proof.', method=True)
        _need(type(use.mechanical_ventilation) is bool and use.mechanical_ventilation and
            type(service.get('mechanical_ventilation')) is bool and service['mechanical_ventilation'] and
            use.heating_enabled and zone.heating_capacity_w > 0,
            'actual_mechanical_context', 'The sourced actual system must mechanically ventilate a heated zone.')
        _need(not use.cooling_enabled and zone.cooling_capacity_w == 0 and not any(h.cooling_enabled for h in zone.hours),
            'actual_cooling_outside_scope', 'The selected actual composition is annual heating-only.', method=True)
        _need(use.passive_balanced_heat_recovery is not None and zone.passive_balanced_heat_recovery is not None,
            'missing_actual_native_component', 'Provide an explicit native actual design/test/fan-heat boundary; mechanical/scalar flags are not a substitute.')
        component = passive.PassiveBalancedHeatRecovery.model_validate(_raw(use.passive_balanced_heat_recovery, python=True))
        bound = passive.BoundPassiveBalancedHeatRecovery.model_validate(_raw(zone.passive_balanced_heat_recovery, python=True))
        _need(component.method == standard.METHOD and component.efficiency_test_standard in ('EN308_core','EN13141-7_unit','EN13141-8_unit'),
            'actual_test_boundary_outside_scope', 'Only the selected source-bound core or residential unit test boundary is accepted.', method=True)
        unit = component.efficiency_test_standard in ('EN13141-7_unit','EN13141-8_unit')
        _need(type(service.get('residential')) is bool and type(use.residential) is bool and
            service['residential'] == use.residential, 'actual_typology_context', 'Current physical use and compiled typology disagree.')
        _need(not unit or use.residential, 'unit_test_residential_context', 'EN13141 unit boundary in this reviewed scope requires residential use.', method=True)
        f = component.fan_heat_allocation
        _need(unit or f.downstream_supply_fraction <= .5 and f.upstream_extract_fraction <= .5,
            'actual_fan_heat_topology', 'Each equal-power fan owns at most half of the total two-fan input; source fractions cannot assign more.', method=True)
        _need(component.choices_basis is not None and component.zero_other_treatments_basis is not None,
            'missing_actual_choice_source', 'Actual test/operating choices and unused treatments need their own source basis.')
        _need(bound.role == 'actual' and bound.zone_id == zid and bound.component == component and
            bound.annual_heating_recovery_efficiency is None and bound.reference_parameter_basis is None and
            bound.component_to_annual_parameter_basis is None,
            'actual_component_source_context', 'Bound actual component is stale or inherits a reference parameter.')
        _need(use.heat_recovery_efficiency == 0 and zone.ventilation_heat_recovery is None and
            zone.reference_ventilation_recovery is None and zone.ventilation_supply_profile is None and
            use.ventilation_supply_profile is None and
            not any(h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h for h in zone.hours),
            'duplicate_actual_operator', 'Scalar/prescribed/reference/legacy mechanical recovery would duplicate the actual current-air port.')
        _need(type(use.fan_count) is int and type(service.get('fan_count')) is int and
            use.fan_count == service['fan_count'] == bound.fan_count == 2 and
            use.fan_sfp_ws_m3 == service.get('fan_sfp_ws_m3') == bound.fan_sfp_ws_m3,
            'actual_fan_source_context', 'Exactly two equal source-declared per-fan SFP operands must match the actual service ledger.')
        flows = _series(service.get('mechanical_flow_m3_h'), 'Actual mechanical flow')
        outdoor = _series(service.get('outdoor_flow_m3_h'), 'Actual outdoor ventilation flow')
        infiltration = service.get('infiltration_flow_m3_h')
        _need(flows == outdoor == list(bound.eligible_flow_m3_h) and
            _finite(infiltration) and infiltration >= 0 and infiltration == bound.unrecovered_flow_m3_h,
            'actual_physical_flow_context', 'Actual fan/eligible/outdoor/infiltration streams do not match the bound physical source.')
        _need(zone.air_capacity_wh_m3k == air_properties(configuration.air_properties)['air_capacity_wh_m3k'],
            'actual_air_property_context', 'Current actual port C differs from the selected ISO physical air-property input.')
        _need(bound.calendar == 'hourly_nonleap_2001_no_DST' and bound.warmup == 'repeat_final_744_hours' and
            bound.fan_rated_flow_m3_h == max(flows), 'actual_flow_clock_context', 'Actual flow/clock binding is stale.')
        climate = [[h.month, h.hour_ending, float(h.temperature_c)] for h in zone.hours[WARMUP:]]
        climate_sha = hashlib.sha256(json.dumps(climate, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        _need(bound.climate_sha256 == climate_sha, 'actual_climate_source_context', 'Actual component climate hash differs from the current physical calendar/temperature input.')
        domain = component.frost_free_domain
        maximum_error = 0.
        for n, h in enumerate(zone.hours):
            i = (n-WARMUP) % YEAR
            source_hour = zone.hours[WARMUP+i]
            q = flows[i]
            _need(q == 0 or q == component.design_flow_m3_h,
                'actual_off_design_flow', f'Physical row{n+1}: only exact design flow oroff is covered.', method=True)
            _need(_close(h.airflow_m3_h, q+infiltration) and
                (h.month,h.hour_ending,h.temperature_c) == (source_hour.month,source_hour.hour_ending,source_hour.temperature_c),
                'actual_physical_flow_context', f'Physical row{n+1}: changed physical flow or nonrepeated warmup climate.')
            _need(q == 0 or domain.minimum_outdoor_c <= h.temperature_c <= domain.maximum_outdoor_c,
                'actual_outdoor_outside_domain', f'Physical row{n+1}: outdoor temperature is outside the sourced dry/frost-free domain.', method=True)
            H, P = q*zone.air_capacity_wh_m3k, 2.*q*bound.fan_sfp_ws_m3/3600.
            offset = f.upstream_extract_fraction*P/H if H else 0.
            probes = [domain.minimum_return_air_c-offset, domain.maximum_return_air_c-offset]
            for air in probes:
                wanted = _oracle(q=q, infiltration=infiltration, capacity=zone.air_capacity_wh_m3k,
                    eta=component.design_temperature_efficiency, sfp=bound.fan_sfp_ws_m3,
                    supply_fraction=f.downstream_supply_fraction, extract_fraction=f.upstream_extract_fraction,
                    outdoor=h.temperature_c, air=air)
                reduction, extra = passive.coefficients(zone,h,n)
                _need(_close(reduction, wanted['reduction_w_k']) and _close(extra, wanted['extra_rhs_w']),
                    'actual_affine_operator_equation', f'Physical row{n+1}: current-air diagonal/RHS differs from the independent port equation.', method=True)
                calculated = passive.step(zone,h,n,air)
                for key in ('supply_c','return_hr_c','exhaust_hr_c','fan_electric_power_w','heat_recovery_power_w',
                    'signed_supply_forcing_w','eligible_net_heat_w','unrecovered_net_heat_w','component_first_law_residual_w'):
                    _need(_close(calculated.get(key), wanted[key]), 'actual_port_equation',
                        f'Physical row{n+1}: {key} differs from the independent current-air equation.', method=True)
                    maximum_error = max(maximum_error, abs(calculated[key]-wanted[key]))
                _need(_close(wanted['eligible_net_heat_w']+wanted['unrecovered_net_heat_w'], wanted['ventilation_net_heat_w']),
                    'actual_room_port_identity', 'Independent stream and matrix forms do not close.', method=True)
        observed_zone = dict(component_sha256=_sha(component.model_dump(mode='json')),
            climate_sha256=climate_sha, flow_sha256=_flow_sha(flows),
            design_flow_m3_h=component.design_flow_m3_h, effective_design_efficiency=component.design_temperature_efficiency,
            test_standard=component.efficiency_test_standard, fan_count=2, per_fan_sfp_ws_m3=bound.fan_sfp_ws_m3,
            air_capacity_wh_m3k=zone.air_capacity_wh_m3k, infiltration_flow_m3_h=infiltration,
            physical_operator_hours_checked=YEAR+WARMUP, independent_probe_count=2,
            maximum_operator_roundoff=maximum_error, actual_product_verification=False,
            unit_test_normalized_temperature_boundary=unit, nominal_reference_eta_used=False)
        result['observations_by_zone'][zid] = observed_zone
        result.update(actual_ventilation_operator_verified=True,
            current_hour_matrix_addition_verified=True, actual_fans_verified=True)
        if system_cases is not None:
            _need(isinstance(system_cases, dict), 'missing_actual_result', 'Actual result roles are missing.')
            observed_zone['results'] = _result_review(system_cases.get('actual'), configuration,
                case, service, component, bound, flows, infiltration, unit)
            result.update(fan_results_checked=True, room_boundary_results_checked=True,
                operating_domain_checked=True, quality_report_checked=True, coupled_gain_binding_verified=True)
        result['accepted_scope_sha256'] = _sha(dict(method=standard.METHOD, scope=SCOPE,
            configuration_sha256=compiled['configuration_sha256'],
            actual_physical_sha256=_sha(case.model_dump(mode='json')), implementation=observed,
            phase=result['phase'], observations=result['observations_by_zone']))
        result['status'] = 'verified_component_for_declared_scope'
    except _Rejected as exc:
        result['status'] = 'method_evidence_missing' if exc.method else 'input_context_missing'
        result['reasons'].append(dict(code=exc.code,detail=exc.detail))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError) as exc:
        result['status'] = 'input_context_missing'
        result['reasons'].append(dict(code='invalid_or_missing_typed_context', detail=f'{type(exc).__name__}: {str(exc)[:600]}'))
    return result
