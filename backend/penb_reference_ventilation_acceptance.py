"""Recompute mechanical reference ventilation and its fan electricity.

The legal H coefficient is a current-hour conductance convention. It is
neither nominal product effectiveness nor an installed reference AHU. The
fan denominator is separately sourced nameplate flow, never a schedule peak.
This module performs no annual thermal calculation and accepts no prior PASS.
Actual AHU performance, other reference methods and whole PENB acceptance
remain the responsibility of their separate, source-bound reviews.
"""
import hashlib
import json
import math
from numbers import Real

from . import penb_reference_ventilation as reference_ventilation
from .penb_hourly import MONTH_HOURS


METHOD = reference_ventilation.CURRENT_METHOD
SCOPE = 'mechanical_only_annual_H_current_reference_operator_and_source_declared_fan_design'
RESIDENTIAL_HC_SCOPE = 'single_residential_zone_hourly_HC_direct_outdoor_reference_and_source_declared_fans'
ROLE_FOR_PURPOSE = {'classification': 'reference', 'requirement': 'reference_requirement'}
FAN_LAW_LOCATOR = '264/2020, Annex1 Table1 and paragraphs8/9 equations9/10;1500Ws/m3 for ONE fan'


class _Rejected(ValueError):
    def __init__(self, code, detail, *, method=False):
        super().__init__(detail)
        self.code, self.detail, self.method = code, detail, method


def _require(condition, code, detail, *, method=False):
    if not condition:
        raise _Rejected(code, detail, method=method)


def _raw(value):
    return value.model_dump(mode='json') if hasattr(value, 'model_dump') else value


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _flow_sha(values):
    # Same public, unrounded serialization as the production fan audit.
    return hashlib.sha256(json.dumps([float(v) for v in values],
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _close(actual, expected):
    # Algebraic float roundoff only, not a normative/vendor annual tolerance.
    return _finite(actual) and math.isclose(actual, expected, rel_tol=2e-12, abs_tol=1e-9)


def _series(value, *, name, length=8760):
    _require(isinstance(value, (list, tuple)) and len(value) == length,
        'invalid_hourly_series', f'{name}: expected exactly{length} hours.')
    _require(all(_finite(v) and v >= 0 for v in value),
        'invalid_hourly_series', f'{name}: values must be finite nonnegative numbers, not booleans.')
    return [float(v) for v in value]


def _building(value):
    from .epb_building import Building
    # Revalidation catches direct in-process mutations, not only JSON intake.
    # JSON-mode serialization itself converts a directly mutated int field
    # True to1. Inspect python-mode data before either serializer/coercion.
    raw = value.model_dump(mode='python') if hasattr(value, 'model_dump') else value
    _require(isinstance(raw, dict) and isinstance(raw.get('zones'), list),
        'physical_clock', 'A physical building with explicit zone/hour input is required.')
    for zone in raw['zones']:
        _require(isinstance(zone, dict) and type(zone.get('warmup_hours')) is int and
            zone['warmup_hours'] == 744 and isinstance(zone.get('hours'), list),
            'physical_clock', 'The raw physical zone must declare integer744 warmup hours.')
        for n, hour in enumerate(zone['hours'], 1):
            # Pydantic int coercion would otherwise erase True->1 or1.0->1
            # before the later sequence check could detect a malformed clock.
            _require(isinstance(hour, dict) and type(hour.get('month')) is int and
                type(hour.get('hour_ending')) is int, 'physical_clock',
                f'{zone.get("id", "?")}: raw month/hour clock must be strict integers at physical row{n}.')
    return Building.model_validate(raw)


def _clock(zone):
    months = [12] * 744 + [m for m, length in enumerate(MONTH_HOURS, 1) for _ in range(length)]
    _require(zone.warmup_hours == 744 and len(zone.hours) == 9504,
        'physical_clock', f'{zone.id}: expected744 warmup plus8760 reporting hours.')
    for n, (hour, month) in enumerate(zip(zone.hours, months)):
        _require(type(hour.month) is int and type(hour.hour_ending) is int and
            hour.month == month and hour.hour_ending == n % 24 + 1,
            'physical_clock', f'{zone.id}: broken nonleap hour clock at physical row{n+1}.')


def _operator_subset(case):
    """Bind the actual operator, allowing documented coupled-gain iteration.

    Envelope and generator methods have independent proofs. Internal gains
    and their convective mixture may legitimately change during coupling;
    these are not ventilation operands and are intentionally excluded here.
    """
    fields = ('id', 'warmup_hours', 'air_capacity_wh_m3k', 'heating_capacity_w',
        'cooling_capacity_w', 'heating_convective_fraction', 'cooling_convective_fraction',
        'pressure_infiltration', 'ventilation_heat_recovery', 'reference_ventilation_recovery',
        'ventilation_supply_profile', 'passive_balanced_heat_recovery')
    hour_fields = ('month', 'hour_ending', 'temperature_c', 'irradiation_w_m2',
        'wind_speed_m_s', 'heating_setpoint_c', 'cooling_setpoint_c',
        'heating_enabled', 'cooling_enabled', 'airflow_m3_h',
        'mechanical_airflow_m3_h', 'reference_ventilation_airflow_m3_h')
    return dict(directed_airflow=_raw(case.directed_airflow),
        air_links=[_raw(row) for row in case.air_links],
        zones={zone.id: {**{key: _raw(getattr(zone, key)) for key in fields},
            'hours': [{key: _raw(getattr(hour, key)) for key in hour_fields}
                for hour in zone.hours]} for zone in case.zones})


def _expected_fan(flow, nominal, count):
    """Independent law equation; never calls the production SFP helper."""
    hourly = []
    for q in flow:
        ratio = q / nominal
        fraction = min(1., max(0., 1.0547 - 2.5576 * ratio +
            3.6314 * ratio * ratio - 1.1285 * ratio ** 3))
        hourly.append(1500. * fraction * q / 3600. * count / 1000.)
    return hourly


def _result_binding(row, expected, role, *, direct_outdoor=False):
    _require(isinstance(row, dict), 'missing_result_role', f'{role}: missing result case.')
    physical = _building(row.get('physical_input'))
    if direct_outdoor:
        zone, = physical.zones
        _require(zone.active_ahu_supply is None and zone.active_ground_airflow_seed is None,
            'reference_cooling_outside_scope', f'{role}: the evaluated physical case has an active supply operator.', method=True)
    selected = _operator_subset(physical)
    digest = _sha(selected)
    _require(digest == _sha(_operator_subset(expected)), 'stale_physical_operator',
        f'{role}: result physical clock/climate/ventilation operator differs from the freshly constructed case.')
    thermal = row.get('thermal')
    _require(isinstance(thermal, dict), 'missing_thermal_binding', f'{role}: thermal input identity is missing.')
    actual_hash = hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
    _require(thermal.get('input_sha256') == actual_hash, 'stale_thermal_identity',
        f'{role}: thermal.input_sha256 does not bind the supplied physical_input.')
    _require(type(thermal.get('warmup_hours')) is int and thermal['warmup_hours'] == 744 and
        type(thermal.get('hours_calculated')) is int and thermal['hours_calculated'] == 8760,
        'result_clock', f'{role}: missing744/8760 thermal clock identity.')
    hourly = thermal.get('hourly')
    _require(isinstance(hourly, list) and len(hourly) == 8760,
        'result_clock', f'{role}: expected8760 thermal result hours.')
    ids = {z.id for z in physical.zones}
    for n, hour in enumerate(hourly, 1):
        # The thermal engine exports ordered zone rows, not an hour_of_year
        # column. Their clock is the input hash+9504/744/8760 contract above;
        # the system ledger below has its own explicit hour_of_year column.
        _require(isinstance(hour, dict) and isinstance(hour.get('zones'), dict) and
            set(hour['zones']) == ids and all(isinstance(v, dict) and
                _finite(v.get('power_w')) for v in hour['zones'].values()),
            'result_clock', f'{role}: invalid ordered thermal result hour{n}.')
    return digest


def _check_fan_results(row, expected, facts, flow, purpose, zone_observations):
    role = ROLE_FOR_PURPOSE[purpose]
    systems = row.get('systems')
    _require(isinstance(systems, dict), 'missing_fan_result', f'{role}: systems ledger is missing.')
    audits = systems.get('reference_ventilation_fan_audit')
    _require(isinstance(audits, dict) and set(audits) == set(facts),
        'missing_fan_result_audit', f'{role}: fan audit must cover precisely all current zones.')
    total = [0.] * 8760
    for zid, fact in facts.items():
        fan = fact.fan_design
        wanted = expected[zid]
        audit = audits[zid]
        _require(isinstance(audit, dict), 'missing_fan_result_audit', f'{role}/{zid}: invalid fan audit.')
        identity = dict(purpose=purpose, normalization_basis='source_declared_nominal_flow',
            nominal_flow_m3_h=fan.nominal_flow_m3_h, fan_count=fan.fan_count,
            source_basis=fan.source_basis.model_dump(mode='json'),
            flow_sha256=_flow_sha(flow[zid]), physical_hourly_flow_changed=False)
        for key, value in identity.items():
            _require(audit.get(key) == value and (not isinstance(value, bool) or type(audit.get(key)) is bool),
                'fan_result_source_identity', f'{role}/{zid}: {key} does not match current sourced fan operands.')
        _require(type(audit.get('fan_count')) is int,
            'fan_result_source_identity', f'{role}/{zid}: fan count must be an integer, not a boolean.')
        peak = max(flow[zid])
        ratio = peak / fan.nominal_flow_m3_h
        fraction = min(1., max(0., 1.0547 - 2.5576*ratio + 3.6314*ratio**2 - 1.1285*ratio**3))
        _require(_close(audit.get('profile_peak_flow_m3_h'), peak) and
            _close(audit.get('peak_flow_ratio'), ratio) and
            (audit.get('peak_effective_sfp_ws_m3') is None if peak == 0 else
                _close(audit.get('peak_effective_sfp_ws_m3'), 1500.*fraction)),
            'fan_result_domain_audit', f'{role}/{zid}: peak flow/SFP/count domain audit is inconsistent.')
        _require(_close(audit.get('annual_electricity_kwh'), math.fsum(wanted)),
            'fan_result_energy', f'{role}/{zid}: annual fan electricity disagrees with the independently evaluated law equation.')
        zone_observations[zid]['fan_result_checked'] = True
        total = [a+b for a, b in zip(total, wanted)]
    hourly = systems.get('hourly')
    _require(isinstance(hourly, list) and len(hourly) == 8760,
        'missing_fan_hourly_ledger', f'{role}: expected8760 system ledger hours.')
    for n, (row_hour, wanted) in enumerate(zip(hourly, total), 1):
        _require(isinstance(row_hour, dict) and type(row_hour.get('hour_of_year')) is int and
            row_hour['hour_of_year'] == n and _close(row_hour.get('ventilation_kwh'), wanted),
            'fan_result_hourly_energy', f'{role}: ventilation electricity or clock differs in hour{n}.')
    annual = math.fsum(total)
    _require(_close(systems.get('end_uses', {}).get('ventilation'), annual),
        'fan_result_end_use', f'{role}: ventilation end-use ledger does not close.')
    carriers = systems.get('carrier_end_uses_kwh', {})
    _require(isinstance(carriers, dict) and
        _close(carriers.get('electricity', {}).get('ventilation'), annual),
        'fan_result_carrier', f'{role}: reference fan energy is not solely grid electricity.')
    _require(all(isinstance(uses, dict) and _close(uses.get('ventilation', 0.), 0.)
        for carrier, uses in carriers.items() if carrier != 'electricity'),
        'fan_result_carrier', f'{role}: another carrier contributes to reference fan energy.')
    return annual


def _check_residential_cooling_reference(row, zone, role):
    """Separate sensible ventilation from the legal zero delivered cooling."""
    thermal = row['thermal']
    monthly = [[] for _ in MONTH_HOURS]
    cooling_ventilation = []
    for n, (hour, result, systems) in enumerate(zip(zone.hours[744:], thermal['hourly'],
            row['systems']['hourly'], strict=True), 1):
        state = result['zones'][zone.id]
        indoor = state.get('air_temperature_c')
        _require(_finite(indoor) and _close(systems.get('cooling_kwh'), 0.),
            'residential_cooling_hourly_boundary', f'{role}: invalid air temperature or nonzero delivered cooling in hour{n}.', method=True)
        energy = hour.airflow_m3_h * zone.air_capacity_wh_m3k * (hour.temperature_c - indoor) / 1000.
        monthly[hour.month - 1].append(energy)
        if state['power_w'] < -1e-6:
            _require(hour.cooling_enabled, 'residential_cooling_hourly_operation',
                f'{role}: sensible cooling load outside the active schedule in hour{n}.', method=True)
            cooling_ventilation.append(energy)
    published = thermal.get('boundary_flow_audit', {}).get('monthly')
    _require(isinstance(published, list) and len(published) == 12,
        'residential_cooling_monthly_ventilation', f'{role}: missing monthly ventilation heat audit.')
    for month, (values, audit) in enumerate(zip(monthly, published, strict=True), 1):
        value = audit.get('ventilation_net_kwh')
        _require(audit.get('month') == month and isinstance(value, Real) and type(value) is not bool and
            _close(float(value), math.fsum(values)), 'residential_cooling_monthly_ventilation',
            f'{role}: direct outdoor ventilation heat differs in month{month}.', method=True)
    return dict(physical_cooling_hours=len(cooling_ventilation),
        ventilation_net_during_cooling_kwh=math.fsum(cooling_ventilation),
        ventilation_net_annual_kwh=math.fsum(math.fsum(values) for values in monthly),
        delivered_cooling_kwh=0., hours_checked=8760)


def evaluate(configuration, compiled, references, system_cases=None):
    """Verify current source facts/operators and, when supplied, fresh ledgers.

    ``references`` must be freshly built for this configuration by the server.
    No annual result, cached acceptance flag or reporting-only equipment field
    supplies a missing design operand. A successful input-only proof explicitly
    remains a different phase from a supplied-results proof.
    """
    result = dict(method=METHOD, scope=SCOPE, status='input_context_missing',
        phase='results' if system_cases is not None else 'inputs_and_operator_only',
        reference_operator_verified=False, reference_fans_verified=False,
        fan_results_checked=False, reasons=[], observations_by_role={},
        accepted_scope_sha256=None, current_H_coefficient_is_nominal_efficiency=False,
        actual_product_verification=False, whole_reference_accepted=False, can_issue=False,
        algebraic_roundoff_only=dict(relative=2e-12, absolute=1e-9,
            is_normative_or_vendor_acceptance_tolerance=False),
        source_locators=dict(operator=reference_ventilation.LAW_LOCATOR,
            iso=reference_ventilation.ISO_LOCATOR, fans=FAN_LAW_LOCATOR))
    try:
        from .penb_assessment_calc import reference_plan
        from .penb_air_properties import calculate as air_properties
        actual = _building(compiled['actual'])
        convention = configuration.reference_ventilation_convention
        _require(convention is not None and convention.method == METHOD,
            'current_method_not_selected', 'The source-bound current annual-H coefficient method is not selected.', method=True)
        reference_ventilation.validate_configuration(configuration)
        _require(not configuration.reference_ventilation_supply_profiles and
            not configuration.reference_passive_balanced_heat_recovery,
            'reference_operator_override', 'Prescribed supply or physical passive reference overrides require their own proof.', method=True)
        _require(configuration.directed_airflow is None and actual.directed_airflow is None,
            'directed_airflow_outside_scope', 'Directed outdoor/transfer airflow requires a separate combined proof.', method=True)
        zone_ids = {z.id for z in actual.zones}
        services = compiled['services']['zones']
        _require(zone_ids == set(configuration.zones) == set(services),
            'zone_context', 'Configuration, physical zones and current compiled services must have identical zone IDs.')
        plan = reference_plan(compiled, configuration)
        _require(type(plan.get('requirement_applicable')) is bool,
            'reference_purpose_context', 'The server legal-route plan has no explicit requirement applicability.')
        purposes = ['classification'] + (['requirement'] if plan['requirement_applicable'] else [])
        result['required_purposes'] = purposes
        result['unused_requirement_reference_required'] = False
        _require(isinstance(references, dict) and all(references.get(p) is not None for p in purposes),
            'missing_reference_purpose', 'Every used legal reference purpose must have a freshly constructed physical input.')
        actual_zones = {z.id: z for z in actual.zones}
        expected_c = air_properties(configuration.air_properties)['air_capacity_wh_m3k']
        flows, outdoors, infiltrations = {}, {}, {}
        residential_cooling = False
        for zid, zone in actual_zones.items():
            use, service = configuration.zones[zid], services[zid]
            _require(type(use.mechanical_ventilation) is bool and use.mechanical_ventilation and
                type(service.get('mechanical_ventilation')) is bool and service['mechanical_ventilation'],
                'natural_ventilation_outside_scope', f'{zid}: this proof requires an actual mechanical installation in every zone.', method=True)
            _require(type(use.residential) is bool and type(service.get('residential')) is bool and
                use.residential == service['residential'], 'zone_typology_context', f'{zid}: current use/compiled residential typology does not match.')
            if use.cooling_enabled or zone.cooling_capacity_w or any(h.cooling_enabled for h in zone.hours):
                _require(use.residential and use.cooling_enabled and zone.cooling_capacity_w > 0 and
                    any(h.cooling_enabled for h in zone.hours) and len(zone_ids) == 1 and
                    not any((actual.air_links, zone.active_ahu_supply, zone.active_ground_airflow_seed)),
                    'cooling_outside_scope', f'{zid}: cooling needs a single residential mechanical zone with matching enabled operation and no active supply operator.', method=True)
                residential_cooling = True
                result['scope'] = RESIDENTIAL_HC_SCOPE
            _require(use.heating_enabled and zone.heating_capacity_w > 0,
                'unheated_zone_outside_scope', f'{zid}: this declared scope requires a heated mechanical zone.', method=True)
            _require(use.pressure_infiltration is None and zone.pressure_infiltration is None,
                'pressure_airflow_outside_scope', f'{zid}: a pressure-driven airflow model requires separate combined evidence.', method=True)
            _require(zone.air_capacity_wh_m3k == expected_c,
                'actual_air_property_context', f'{zid}: actual thermal air coefficient differs from the selected ISO air-property input.')
            _clock(zone)
            flows[zid] = _series(service.get('mechanical_flow_m3_h'), name=f'{zid}/mechanical flow')
            outdoors[zid] = _series(service.get('outdoor_flow_m3_h'), name=f'{zid}/outdoor flow')
            infiltration = service.get('infiltration_flow_m3_h')
            _require(_finite(infiltration) and infiltration >= 0,
                'infiltration_context', f'{zid}: missing finite unrecovered infiltration flow.')
            infiltrations[zid] = float(infiltration)
            _require(flows[zid] == outdoors[zid], 'mechanical_service_flow_context',
                f'{zid}: this bounded installation requires the documented fan stream to equal the outdoor ventilation stream.')
            _require(type(service.get('fan_count')) is int and type(use.fan_count) is int and
                service['fan_count'] == use.fan_count,
                'fan_count_context', f'{zid}: current physical service and configured fan counts differ.')
        reference_cases, fan_expected, all_facts, physical_fan_designs = {}, {}, {}, {}
        document = getattr(configuration, 'document_data', None)
        reporting = getattr(document, 'equipment_metadata', None) if document is not None else None
        reporting_fans = getattr(reporting, 'ventilation', {}) if reporting is not None else {}
        for purpose in purposes:
            _require(purpose in convention.references and set(convention.references[purpose]) == zone_ids,
                'missing_purpose_facts', f'{purpose}: source facts must exactly cover all current zones.')
            row = references[purpose]
            if isinstance(row, dict):
                _require(row.get('purpose') == purpose, 'reference_purpose_identity',
                    f'{purpose}: constructed reference is labelled with a different purpose.')
                row = row.get('case')
            case = _building(row)
            _require(case.directed_airflow is None, 'reference_directed_airflow',
                f'{purpose}: directed airflow is outside the current-H proof.', method=True)
            zones = {z.id: z for z in case.zones}
            _require(set(zones) == zone_ids, 'reference_zone_context', f'{purpose}: reference zone IDs differ from current actual input.')
            role = ROLE_FOR_PURPOSE[purpose]
            observed = result['observations_by_role'][role] = dict(purpose=purpose, zones={})
            facts = {zid: reference_ventilation.ReferenceVentilationZoneFacts.model_validate(
                _raw(value)) for zid, value in convention.references[purpose].items()}
            fan_expected[purpose] = {}
            for zid, zone in zones.items():
                fact = facts[zid]
                _require(fact.purpose == purpose and fact.zone_id == zid and fact.residential == configuration.zones[zid].residential,
                    'source_fact_identity', f'{purpose}/{zid}: source purpose, zone or residential character does not match.')
                _require(fact.fan_design is not None, 'missing_nominal_fan_source',
                    f'{purpose}/{zid}: provide source-declared nominal flow, fan count and their source basis; profile peak/report G are not substitutes.')
                fan = fact.fan_design
                _require(fan.fan_count == services[zid]['fan_count'], 'nominal_fan_count_context',
                    f'{purpose}/{zid}: fan design count differs from the physical service.')
                physical_design = (fan.nominal_flow_m3_h, fan.fan_count)
                _require(zid not in physical_fan_designs or physical_fan_designs[zid] == physical_design,
                    'cross_purpose_physical_fan_conflict',
                    f'{purpose}/{zid}: both reference purposes inherit the same physical fan nominal flow/count; the supplied source facts disagree.')
                physical_fan_designs[zid] = physical_design
                reporting_fan = reporting_fans.get(zid)
                if reporting_fan is not None:
                    from .penb_equipment_metadata import VentilationMetadata
                    reporting_fan = VentilationMetadata.model_validate(_raw(reporting_fan))
                    _require(reporting_fan.nominal_flow_m3_h == fan.nominal_flow_m3_h,
                        'report_G_nominal_fan_conflict',
                        f'{purpose}/{zid}: protocol G documentary nominal flow contradicts the explicit reference fan source; neither source may silently override the other.')
                _require(max(flows[zid]) <= fan.nominal_flow_m3_h,
                    'flow_exceeds_nominal_fan', f'{purpose}/{zid}: hourly fan flow exceeds the sourced nominal flow; it must not be clipped.')
                wanted_rule = reference_ventilation.current_heating_rule(fact)
                _require(_raw(zone.reference_ventilation_recovery) == wanted_rule.model_dump(mode='json'),
                    'reference_operator_source_identity', f'{purpose}/{zid}: source/current-H operator is not the freshly derived purpose-specific rule.')
                _require(zone.ventilation_heat_recovery is None and zone.ventilation_supply_profile is None and
                    zone.passive_balanced_heat_recovery is None and zone.pressure_infiltration is None,
                    'reference_operator_double_count', f'{purpose}/{zid}: another recovery/supply/pressure operator is installed.', method=True)
                if residential_cooling:
                    _require(fact.residential and wanted_rule.sensible_efficiency == 0. and
                        zone.active_ahu_supply is None and zone.active_ground_airflow_seed is None and not case.air_links,
                        'reference_cooling_outside_scope',
                        f'{purpose}/{zid}: cooled residential reference requires direct outdoor air without heat recovery or an active supply operator.', method=True)
                else:
                    _require(zone.cooling_capacity_w == 0 and not any(h.cooling_enabled for h in zone.hours),
                        'reference_cooling_outside_scope', f'{purpose}/{zid}: reference has active cooling.', method=True)
                _require(zone.air_capacity_wh_m3k == actual_zones[zid].air_capacity_wh_m3k,
                    'reference_air_property_context', f'{purpose}/{zid}: reference changed the actual ISO air coefficient.')
                _clock(zone)
                eta = 0. if fact.residential else .3
                probe_min = min(h.temperature_c for h in zone.hours)
                probe_max = max(h.temperature_c for h in zone.hours)
                max_operator_error = 0.
                for n, hour in enumerate(zone.hours):
                    i = (n-744) % 8760
                    actual_hour = actual_zones[zid].hours[n]
                    if residential_cooling:
                        _require(hour.cooling_enabled == actual_hour.cooling_enabled,
                            'reference_cooling_schedule', f'{purpose}/{zid}: cooling availability differs in physical hour{n+1}.', method=True)
                    _require(hour.temperature_c == actual_hour.temperature_c and hour.wind_speed_m_s == actual_hour.wind_speed_m_s,
                        'reference_climate_context', f'{purpose}/{zid}: outdoor climate differs at physical hour{n+1}.')
                    _require(_close(hour.airflow_m3_h, outdoors[zid][i]+infiltrations[zid]) and
                        hour.reference_ventilation_airflow_m3_h == outdoors[zid][i] and
                        hour.mechanical_airflow_m3_h == 0., 'reference_physical_flow_context',
                        f'{purpose}/{zid}: changed physical stream, recovered infiltration, or doubled mechanical flow at physical hour{n+1}.')
                    expected_reduction = eta * outdoors[zid][i] * zone.air_capacity_wh_m3k
                    for probe in (probe_min, probe_max):
                        reduction, source = reference_ventilation.adjustment(zone, hour, probe)
                        _require(_close(reduction, expected_reduction) and source == 0.,
                            'current_reference_operator_equation', f'{purpose}/{zid}: current-H conductance/source equation differs at physical hour{n+1}.', method=True)
                        max_operator_error = max(max_operator_error, abs(reduction-expected_reduction))
                expected = fan_expected[purpose][zid] = _expected_fan(flows[zid], fan.nominal_flow_m3_h, fan.fan_count)
                observed['zones'][zid] = dict(residential=fact.residential,
                    current_H_efficiency=eta, current_H_coefficient=1.-eta,
                    coefficient_contract_sha256=wanted_rule.source_basis.sha256,
                    current_H_coefficient_is_nominal_efficiency=False,
                    eligible_flow_sha256=_flow_sha(outdoors[zid]), fan_flow_sha256=_flow_sha(flows[zid]),
                    infiltration_flow_m3_h=infiltrations[zid], physical_hours_checked=9504,
                    probe_previous_air_c=[probe_min, probe_max], maximum_operator_roundoff_w_k=max_operator_error,
                    physical_airflow_changed=False, infiltration_recovered=False,
                    previous_air_or_heating_power_gate_used=False,
                    nominal_flow_m3_h=fan.nominal_flow_m3_h, profile_peak_flow_m3_h=max(flows[zid]),
                    fan_count=fan.fan_count, fan_source_basis=fan.source_basis.model_dump(mode='json'),
                    protocol_G_nominal_flow_m3_h=reporting_fan.nominal_flow_m3_h if reporting_fan is not None else None,
                    protocol_G_used_as_calculation_operand=False,
                    actual_product_verification=False,
                    independent_expected_annual_fan_electricity_kwh=math.fsum(expected), fan_result_checked=False)
            reference_cases[purpose], all_facts[purpose] = case, facts
            observed['fresh_operator_sha256'] = _sha(_operator_subset(case))
        result['reference_operator_verified'] = result['reference_fans_verified'] = True
        if system_cases is not None:
            _require(isinstance(system_cases, dict), 'missing_result_roles', 'Expected actual/reference result roles, not an acceptance receipt.')
            actual_digest = _result_binding(system_cases.get('actual'), actual, 'actual')
            result['observations_by_role']['actual'] = dict(physical_operator_sha256=actual_digest,
                actual_AHU_method_accepted_by_this_review=False)
            for purpose in purposes:
                role = ROLE_FOR_PURPOSE[purpose]
                row = system_cases.get(role)
                digest = _result_binding(row, reference_cases[purpose], role, direct_outdoor=residential_cooling)
                annual = _check_fan_results(row, fan_expected[purpose], all_facts[purpose],
                    flows, purpose, result['observations_by_role'][role]['zones'])
                result['observations_by_role'][role].update(result_operator_sha256=digest,
                    independently_checked_fan_electricity_kwh=annual)
                if residential_cooling:
                    zone, = reference_cases[purpose].zones
                    result['observations_by_role'][role]['residential_cooling'] = (
                        _check_residential_cooling_reference(row, zone, role))
            result['fan_results_checked'] = True
        scope = dict(method=METHOD, configuration_sha256=_sha(configuration.model_dump(mode='json')),
            required_purposes=purposes, actual_operator_sha256=_sha(_operator_subset(actual)),
            observations=result['observations_by_role'], phase=result['phase'],
            independent_fan_law=FAN_LAW_LOCATOR, source_operator=reference_ventilation.LAW_LOCATOR)
        if residential_cooling:
            scope['residential_cooling'] = RESIDENTIAL_HC_SCOPE
        result['accepted_scope_sha256'] = _sha(scope)
        result['status'] = 'verified_component_for_declared_scope'
        result['limitations'] = ['This is a selected mechanical annual-H reference component, not an actual M5-6 or whole reference/PENB acceptance.',
            'Natural ventilation, annual cooling, directed/pressure airflow and reference supply/passive overrides remain outside this proof.',
            'No supplied results means input/operator verification only; it does not validate a computed result.']
        if residential_cooling:
            result['limitations'][1] = ('Cooling coverage is limited to direct outdoor air at 0% recovery, '
                'in a single residential reference zone with zero delivered cooling under Annex 1 Table 1.')
    except _Rejected as exc:
        result['status'] = 'method_evidence_missing' if exc.method else 'input_context_missing'
        result['reasons'].append(dict(code=exc.code, detail=exc.detail))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        result['status'] = 'input_context_missing'
        result['reasons'].append(dict(code='invalid_or_missing_typed_context', detail=f'{type(exc).__name__}: {str(exc)[:600]}'))
    return result
