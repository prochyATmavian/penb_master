"""Bounded source/calendar/arithmetic review of selected ProjectLighting.

The supplied daylight factor is a declared optical boundary, not a generated
geometry result. This overlay does not turn a scalar DF into Annex F/ISO10916
geometry, authenticate client provenance strings, or certify a real building.
No artifact, test, vendor output or caller approval flag is read at runtime.
"""
from __future__ import annotations

import calendar
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import sys

from . import penb_climate, penb_declared_profiles

VERSION = 'project-lighting-declared-boundary-review-2'
SCOPE = 'MPO8760_A58_A59_FO_no_daylight_D0_no_standby'
SUPPLIED_FACTOR_SCOPE = 'MPO8760_A58_A59_FO_source_bound_hourly_FDS_FDC_no_standby'
# This is a server-owned source-review state, not an input approval flag.
# Only the named input-to-energy route is accepted; the external comprehensive
# daylight generator is not implemented, authenticated or approved by this flag.
SUPPLIED_FACTOR_PRIMARY_REVIEW = {
    'current_hourly_method_reviewed': True,
    'hourly_reference_control_choice_reviewed': True,
    'hourly_method_evidence': 'ČSNEN15193-1+A1:2021 cat513061, direct current full-text review2026-10-28: §6.2 available accurate hourly input, §6.4.3.5 Eq7/Eq10 and hourly time-step Note1, F.9; FDS at the artificial lighting control point and sourced FDC. Source-prepared inputs use the same accounting interface without certifying their external preparation method.',
    'hourly_method_review': 'artifacts/penb-systems-step3-2026-10-28/daylight/current-primary-reading.json',
    'hourly_method_review_sha256': 'b27b3ab583f36b0b36804fa56f74795e29c3b6a3d50cd36f34d24c0aa5329968',
    'reference_control_evidence': '264/2020 current2024-09-01 Annex1(2),Table1 fragment149994445: FD,R0.8/1 is explicitly monthly; hourlyFDC is inherited independently of prescribedFOC1/FC1.',
    'reference_control_review': 'artifacts/penb-systems-step3-2026-10-28/independent/hourly-reference-daylight-law-review.json',
    'reason': 'Selected current clauses permit accurate available hourly input and comprehensive external daylight supply at the artificial-light control point; the scoped importer faithfully applies sourced FDS/FDC inputs without claiming to implement, authenticate or certify their external preparation or daylight generator.',
}
PURPOSES = ('actual', 'classification', 'requirement')
METHOD_EVIDENCE = {
    'installed_power': {'source': 'ČSN73 0331-1:2020, cat511032, A.58/A.59, printed48',
        'url': 'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032',
        'paraphrase': 'Area and required illuminance multiply the declared areal-lux coefficient, light-source factor and0.8/MF maintenance correction. Usage is included once in the hourly required illuminance.'},
    'occupancy': {'source': 'ČSN73 0331-1:2020 A.48–A.59; EN15193-1+A1 AnnexC C.1/C.2',
        'paraphrase': 'The selected constant or source-profile absence and declared control factor determine the bounded piecewise occupancy multiplier; forced-one is an explicit alternate selection.'},
    'daylight_control': {'source': 'ČSN73 0331-1:2020 A.56 printed47',
        'paraphrase': 'FD=1−FDS×FDC; FDS is referred to EN15193 rather than defined by the hourly lux ratio here. The same source explicitly assigns FD1 to spaces without access to or use of daylight. Accepted input routes are declared D0 or the separately source-reviewed supplied hourly FDS/FDC method. Positive-D ideal-shortfall remains a conditional software boundary only.'},
    'declared_hourly_boundary': {'sources': [
        'Current Energie help839/877: explicit indoor illuminance versus required illuminance',
        'DEKSOFT current hourly lighting explanation, updated2026-05'],
        'url': 'https://deksoft.eu/technicke-forum/technicka-knihovna/story-212',
        'paraphrase': 'MPO outdoor illuminance and a declared daylight factor supply indoor illuminance for the selected hourly ideal-control calculation. The supplied optical boundary is conditional, not a new geometric daylight algorithm.'},
    'supplied_hourly_factors': {'sources': [
        'ČSN73 0331-1:2020 A.56: FD=1−FDS×FDC',
        '264/2020 amended222/2024 Annex1(2),Table1: explicit FD,R0.8/1 applies to monthly steps'],
        'paraphrase': 'The importer distinguishes a daylight-part FDS, a spatially uniform FDC and explicit daylight/night operating durations tD/tN within each hour. It evaluates tD*(1−FDS*FDC)+tN, with tD+tN<=1; the remaining time is OFF and is never treated as night. Separate actual and common-reference source series bind one uniform lighting-control zone and its artificial-light control point, working plane, assessed area, maintained illuminance, shading, climate/profile and canonical clock. The source may declare F9 radiosity/ray-tracing, ISO10916 or explicitly source-prepared hourly factors; the adapter does not generate geometry, authenticate physical accuracy or certify the external preparation method.'},
    'reference_parameters': {'source': 'Vyhl.264/2020 Sb. amended222/2024, Annex1 Table1 and Annex1(2)',
        'url': 'https://e-sbirka.gov.cz/sb/2020/264?zalozka=text',
        'paraphrase': 'Table1 prescribes0.032W/(m²lx), source factor1.7 residential or1.1 other, constant illuminance1 and occupancy control1. It prescribes no reference maintenance factor: Annex1(2) therefore inherits actualMF, including its0.8/MF correction. Neither actual areal-lux coefficient nor actual control factors replace the explicit reference values.'},
    'not_accepted': ['Generation of DF from geometry, detailed AnnexF/ISO10916 daylight/shading optics',
        'Authentication of the actual supplied DF, luminaire/product specifications or physical geometry',
        'Standby/emergency schedules, custom use profiles and legal issuance',
        'Universal validation of all Czech lighting methods or the complete PENB'],
}
# A reviewed core is fixed, never self-approved from its observed current hash.
REVIEWED_CORE_SHA256 = {
    # Independently accepted by root after source-peer and separate AST review:
    # artifacts/penb-independent-closures-2026-10-29/independent-lighting-core-review001.json.
    # Only the source-prepared provenance adapter changed; all eight frozen
    # legacy paths (70080h) are bitwise equal, and numeric AST is unchanged.
    'penb_lighting.py': 'ee7165cd4b9192e5968e7ac9b5f13a09c29675f02681b1a9327f1fdce5ab34bb',
    # Compared against the pinned archive: only ventilation helpers and
    # monthly aggregation were added. Hourly source readers are unchanged.
    'penb_profiles.py': '70645c2c6c14ca5b48e77907535e041c85f613ee833fd1bc8e89ee5017464177',
    'penb_climate.py': 'd98a959ab9cae59b6a99393b27f4b46ff7fdd70a115506e3b964fd4e33ace03b',
    'penb_internal_gains.py': '66fe94861b83e39df3daee8baed6b7976d3f0cb1cc53259f4f2fd9ec8327dd98',
}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
        ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _model_digest(model, reasons, label):
    try:
        return _digest(model.model_dump(mode='json'))
    except (ValueError, TypeError):
        reasons.append(label+':nonfinite_or_invalid_model')
        return None


def dependency_observation():
    folder = Path(__file__).resolve().parent
    from . import penb_lighting_core_preservation
    legacy=penb_lighting_core_preservation.review()
    values = {name: hashlib.sha256((folder/name).read_bytes()).hexdigest()
        for name in (*REVIEWED_CORE_SHA256, 'penb_project_adapter.py',
            'penb_reference_calculation.py', 'penb_lighting_acceptance.py','penb_lighting_core_preservation.py')}
    return {'files': values,
        'reviewed_core_match': all((legacy['matched'] if k=='penb_lighting.py'else values[k]==v) for k,v in REVIEWED_CORE_SHA256.items()),
        'legacy_additive_source_preservation':legacy,
        'dependency_sha256': _digest(values)}


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('finite_numeric_operand_required')
    return value


def _near(a, b):
    a, b = _number(a), _number(b)
    # Forward floating-point guard for fewer than64 scalar arithmetic steps.
    # This is neither a vendor tolerance nor a normative acceptance threshold.
    return abs(a-b) <= 64*sys.float_info.epsilon*max(1., abs(a), abs(b))


def _compare(values, expected, label, reasons):
    if not isinstance(values, list) or len(values) != len(expected):
        reasons.append(label+':complete_hourly_array_required')
        return None
    differences = []
    for i, (a, b) in enumerate(zip(values, expected)):
        try:
            if not _near(a, b):
                differences.append((i+1, abs(a-b)))
        except (TypeError, ValueError):
            reasons.append(label+':nonfinite_hour:'+str(i+1))
            return None
    if differences:
        reasons.append(label+':first_different_hour:'+str(differences[0][0]))
    return {'hours': len(values), 'maximum_absolute_difference': max((v for _, v in differences), default=0.),
        'first_different_hour': differences[0][0] if differences else None,
        'expected_series_sha256': _digest(expected), 'observed_series_sha256': _digest(values)}


def _canonical_clock(profile, weather):
    expected = [(m, d, h) for m in range(1, 13)
        for d in range(1, calendar.monthrange(2001, m)[1]+1) for h in range(1, 25)]
    if len(weather) != 8760 or len(profile['hours']) != 8760:
        raise ValueError('complete8760_common_clock_required')
    if [(w['month'], w['day'], w['hour_end']) for w in weather] != expected:
        raise ValueError('climate_clock_not_canonical8760')
    if [(h['month'], h['day'], h['hour_ending']) for h in profile['hours']] != expected:
        raise ValueError('profile_clock_not_canonical8760')
    return _digest(expected)


def _independent_hourly(spec, profile, weather, area, *, residential, reference):
    """Independent scalar A58/A59/FO arithmetic, not a production replay call."""
    p = spec.parameters
    power_coefficient = .032 if reference else p.specific_power_w_m2_lx
    source_factor = (1.7 if residential else 1.1) if reference else p.light_source_factor
    maintenance = p.maintenance_factor
    fc = 1. if reference else p.constant_illuminance_factor
    control = 1. if reference else p.occupancy_control_factor
    design = profile['design_occupancy_m2_unit']
    if spec.absence_method == 'profile_occupancy' and (type(design) not in (int, float) or design <= 0):
        raise ValueError('positive_design_occupancy_required')
    output = []; factors = []; indoor = []
    for n, (hour, boundary) in enumerate(zip(profile['hours'], weather)):
        required = (hour['illuminance_lx'] or 0)*(hour['lighting_usage'] or 0)
        density = hour['occupancy_m2_person']
        absence = (spec.constant_absence_factor if spec.absence_method == 'constant'
            else max(0., min(1., 1-design/density)) if density and density > 0 else 1.)
        if p.occupancy_dependency == 'forced_one':
            fo = 1.
        elif absence < .2:
            fo = 1-(1-control)*absence/.2
        elif absence < .9:
            fo = control+.2-absence
        else:
            fo = (7-10*control)*(absence-1)
        if p.daylight_method == 'declared_factors':
            factor_source=spec.reference_daylight_factors if reference else spec.daylight_factors
            supplied=factor_source.hours[n]
            if (supplied.month,supplied.day,supplied.hour_ending)!=(boundary['month'],boundary['day'],boundary['hour_end']):
                raise ValueError('supplied_daylight_clock_mismatch')
            if not _near(supplied.required_illuminance_lx,required):
                raise ValueError('supplied_daylight_required_illuminance_mismatch')
            if boundary['illuminance_lx']<=0 and (supplied.daylight_time_fraction or supplied.daylight_supply_factor):
                raise ValueError('supplied_daylight_in_climate_night_hour')
            # Independently expand FD = 1 - FDS*FDC and day/night mixing.
            # FDS is not the legacy field named daylight_dependency_factor.
            if supplied.daylight_time_fraction+supplied.night_time_fraction>1:
                raise ValueError('supplied_daylight_operating_duration_exceeds_hour')
            fd = (supplied.daylight_time_fraction
                -supplied.daylight_time_fraction*supplied.daylight_supply_factor*supplied.daylight_control_factor
                +supplied.night_time_fraction)
            daylight = [supplied.daylight_supply_factor,supplied.daylight_control_factor,supplied.daylight_time_fraction,supplied.night_time_fraction]
        else:
            shade = spec.shading_multiplier[n] if isinstance(spec.shading_multiplier, list) else spec.shading_multiplier
            daylight = boundary['illuminance_lx']*spec.unshaded_daylight_factor_percent/100*shade
            fd = max(0., 1-daylight/required) if required else 0.
        power = area*power_coefficient*required*source_factor*(.8/maintenance)
        energy = power*fc*fo*fd/1000  # one-hour Wh -> kWh, never another dt
        for value in (required, absence, fo, fd, energy,*(daylight if isinstance(daylight,list) else [daylight])):
            if _number(value) < 0:
                raise ValueError('negative_lighting_operand')
        output.append(energy); factors.append([fo, fd]); indoor.append(daylight)
    return output, factors, indoor


def _case_transfer(zone, weather, gains, light_heat, lighting_fraction, reasons, label):
    """Check all744 initialized prefix hours and8760 reporting hours."""
    expected_weather = weather[-744:]+weather
    if len(zone.hours) != 9504:
        reasons.append(label+':9504_thermal_hours_required')
        return
    for n, (hour, climate) in enumerate(zip(zone.hours, expected_weather)):
        if (hour.month, hour.hour_ending) != (climate['month'], climate['hour_end']):
            reasons.append(label+':clock_mismatch_at:'+str(n+1))
            break
        if not _near(hour.temperature_c, climate['temperature_c']):
            reasons.append(label+':climate_mismatch_at:'+str(n+1))
            break
    _compare([h.internal_gains_w for h in zone.hours], gains[-744:]+gains,
        label+':internal_heat_transfer', reasons)
    fractions = [(.4*(total-light)+lighting_fraction*light)/total if total else
        (.4 if lighting_fraction == .4 else 0.) for total, light in zip(gains, light_heat)]
    _compare([zone.internal_convective_fraction if h.internal_convective_fraction is None
        else h.internal_convective_fraction for h in zone.hours], fractions[-744:]+fractions,
        label+':internal_convection_transfer', reasons)


def evaluate(configuration, compiled, reference_results):
    """Recompute the selected scoped component from typed current server inputs.

    Acceptance covers arithmetic and faithful transfer of a supplied ideal
    optical boundary. It deliberately does not authenticate that boundary or
    generate its DF. Missing/wrong reference purpose or source fails closed.
    """
    from .epb_building import Building
    dependencies = dependency_observation()
    reasons = []; zones = []
    if not dependencies['reviewed_core_match']:
        reasons.append('reviewed_lighting_core_changed')
    actual = compiled.get('actual')
    if not isinstance(actual, Building):
        reasons.append('typed_actual_case_required')
        actual_zones = {}
    else:
        actual_zones = {z.id: z for z in actual.zones}
    if set(configuration.zones) != set(actual_zones):
        reasons.append('configuration_zone_binding_mismatch')
    services = compiled.get('services', {}).get('zones', {})
    if set(services) != set(actual_zones):
        reasons.append('complete_service_zone_binding_required')
    refs = reference_results if isinstance(reference_results, dict) else {}
    from .penb_requirements import reference_contract
    purposes = ('classification', 'requirement')
    route_context_missing = False
    try:
        if configuration.requirement_route is None:
            raise ValueError('typed_requirement_route_missing')
        plan = reference_contract(configuration.requirement_route,
            requested_regime=configuration.requirement_reference_regime)
        if not plan['requirement_applicable']:
            purposes = ('classification',)
    except (ValueError, TypeError):
        route_context_missing = True
        reasons.append('typed_current_requirement_route_required')
    if set(refs) != set(purposes):
        reasons.append('applicable_separate_reference_purposes_required')
    valid_refs = {}
    for purpose in purposes:
        row = refs.get(purpose)
        if not isinstance(row, dict) or not isinstance(row.get('case'), Building):
            reasons.append(purpose+':typed_reference_case_required'); continue
        case = row['case']
        if row.get('purpose') != purpose or row.get('audit', {}).get('parameters', {}).get('purpose') != purpose:
            reasons.append(purpose+':reference_purpose_binding_mismatch')
        if row.get('thermal_input_sha256') != _model_digest(case, reasons, purpose):
            reasons.append(purpose+':reference_case_hash_mismatch')
        if {z.id for z in case.zones} != set(actual_zones):
            reasons.append(purpose+':reference_zone_binding_mismatch')
        valid_refs[purpose] = {z.id: z for z in case.zones}
    weather = penb_climate.hourly()  # its own pinned file hash and full clock checks
    climate_hash = compiled.get('solar', {}).get('climate_sha256')
    # Both supported solar adapters carry the exact MPO dataset identity.
    if climate_hash != penb_climate.EXPECTED_SHA256:
        reasons.append('compiler_climate_source_binding_mismatch')
    for zid, use in configuration.zones.items():
        zr = []; record = {'zone_id': zid, 'reasons': zr}
        zones.append(record)
        if use.lighting_hourly is None:
            zr.append('selected_ProjectLighting_required'); continue
        if zid not in actual_zones or zid not in services:
            zr.append('zone_or_service_missing'); continue
        service = services[zid]; zone = actual_zones[zid]
        profile_source=service.get('source') or {}
        if use.declared_profile is not None and not penb_declared_profiles.verified_individual_use(use,profile_source):
            zr.append('custom_profile_normative_use_outside_reviewed_scope'); continue
        spec = use.lighting_hourly
        if (spec.parameters.controls_standby_power_w or spec.parameters.emergency_charging_power_w):
            zr.append('selected_method_or_nonzero_standby_outside_scope'); continue
        # Validated models are required even when a consumer used model_copy.
        try:
            from .penb_lighting import ProjectLighting
            spec = ProjectLighting.model_validate(spec.model_dump(mode='json'))
            profile = penb_declared_profiles.resolve(use)
            record['clock_sha256'] = _canonical_clock(profile, weather)
            source = profile['source']
            profile_sha = source.get('profile_sha256',source.get('payload_sha256'))
            calendar_sha = source.get('calendar_sha256',record['clock_sha256'])
            for supplied in (v for v in (spec.daylight_factors,spec.reference_daylight_factors) if v is not None):
                if supplied.source_zone_id!=zid:
                    raise ValueError('supplied_daylight_source_zone_mismatch')
                if supplied.climate_sha256!=penb_climate.EXPECTED_SHA256:
                    raise ValueError('supplied_daylight_source_climate_mismatch')
                if supplied.profile_sha256!=profile_sha or supplied.calendar_sha256!=calendar_sha:
                    raise ValueError('supplied_daylight_profile_calendar_source_mismatch')
                if not _near(supplied.evaluated_area_m2,actual_zones[zid].floor_area_m2):
                    raise ValueError('supplied_daylight_evaluated_area_mismatch')
        except (ValueError, KeyError, TypeError) as error:
            zr.append('source_or_typed_boundary_invalid:'+str(error)); continue
        if not penb_declared_profiles.source_matches(use,profile_source,source) or service.get('profile_id') != use.profile_id:
            zr.append('profile_calendar_source_binding_mismatch')
        try:
            if (service.get('residential') != use.residential or
                    not _near(service.get('area_m2'), zone.floor_area_m2)):
                zr.append('service_physical_input_binding_mismatch')
            use_reference_lighting=use.reference_lighting_source() is not None
            selected_daylight=spec.reference_daylight_factors if use_reference_lighting else spec.daylight_factors
            actual_light, actual_factors, indoor = _independent_hourly(spec, profile, weather,
                zone.floor_area_m2, residential=use.residential, reference=use_reference_lighting)
            ref_light, ref_factors, _ = _independent_hourly(spec, profile, weather,
                zone.floor_area_m2, residential=use.residential, reference=True)
            record['actual_comparison'] = _compare(service.get('lighting_kwh'), actual_light, 'actual:lighting_kwh', zr)
            record['reference_comparison'] = _compare(service.get('reference_lighting_kwh'), ref_light, 'reference:lighting_kwh', zr)
            units = _number(service['design_units'])
            if use.design_units is not None and not _near(units, use.design_units):
                zr.append('design_units_configuration_binding_mismatch')
            design = profile['design_occupancy_m2_unit']
            scale = units/(zone.floor_area_m2/design) if isinstance(design, (int, float)) and design > 0 else 1.
            people = [zone.floor_area_m2*(h['people_sensible_w_m2'] or 0)*scale for h in profile['hours']]
            equipment = [zone.floor_area_m2*(h['equipment_w_m2'] or 0) for h in profile['hours']]
            actual_heat_fraction=.8 if use_reference_lighting else use.lighting_heat_fraction
            reference_fraction=.4 if use.reference_lighting_convective_fraction is None else use.reference_lighting_convective_fraction
            actual_fraction=reference_fraction if use_reference_lighting else use.lighting_convective_fraction
            actual_heat = [value*1000*actual_heat_fraction for value in actual_light]
            ref_heat = [value*1000*.8 for value in ref_light]
            base = [p+e+l for p, e, l in zip(people, equipment, actual_heat)]
            _compare(service.get('base_internal_gains_w'), base, 'base_internal_gains_w', zr)
            sources = service.get('hourly_gain_sources_w', {})
            for key, expected in [('people', people), ('equipment', equipment), ('lighting', actual_heat)]:
                _compare(sources.get(key), expected, 'hourly_gain_sources_w:'+key, zr)
            _case_transfer(zone, weather, base, actual_heat,
                actual_fraction, zr, 'actual')
            ref_gains = [p+e+l for p, e, l in zip(people, equipment, ref_heat)]
            for purpose, by_zone in valid_refs.items():
                ref_zone = by_zone.get(zid)
                if ref_zone is None:
                    zr.append(purpose+':zone_missing'); continue
                if not _near(ref_zone.floor_area_m2, zone.floor_area_m2):
                    zr.append(purpose+':useful_area_not_inherited')
                _case_transfer(ref_zone, weather, ref_gains, ref_heat,
                    reference_fraction, zr, purpose)
            record.update(actual_kwh=math.fsum(actual_light), reference_kwh=math.fsum(ref_light),
                actual_monthly_kwh=[math.fsum(v for v, w in zip(actual_light, weather) if w['month'] == m) for m in range(1, 13)],
                reference_monthly_kwh=[math.fsum(v for v, w in zip(ref_light, weather) if w['month'] == m) for m in range(1, 13)],
                declared_boundary=spec.daylight_basis.model_dump(mode='json'),
                declared_parameter_basis=spec.parameters.source_basis.model_dump(mode='json'),
                configured_lighting_sha256=_digest(spec.model_dump(mode='json')),
                canonical_profile_source=profile['source'], indoor_daylight_lx_sha256=_digest(indoor),
                actual_FO_FD_sha256=_digest(actual_factors), reference_FO_FD_sha256=_digest(ref_factors),
                daylight_factor_percent=spec.unshaded_daylight_factor_percent,
                supplied_hourly_daylight_factors=selected_daylight is not None,
                supplied_daylight_source=(selected_daylight.model_dump(mode='json',exclude={'hours'}) if selected_daylight is not None else None),
                reference_supplied_daylight_source=(spec.reference_daylight_factors.model_dump(mode='json',exclude={'hours'}) if spec.reference_daylight_factors is not None else None),
                geometry_generated_daylight_factor=False, actual_heat_fraction=actual_heat_fraction,
                reference_heat_fraction=.8)
            if use_reference_lighting:
                record.update(use.reference_lighting_audit())
        except (ValueError, TypeError, KeyError, ZeroDivisionError) as error:
            zr.append('invalid_or_missing_hourly_operand:'+str(error))
    configuration_sha = _model_digest(configuration, reasons, 'configuration')
    actual_sha = _model_digest(actual, reasons, 'actual') if isinstance(actual, Building) else None
    complete = bool(zones) and not reasons and all(not row['reasons'] for row in zones)
    normative_reasons = ['positive_daylight_factor_requires_primary_hourly_FDS_method:' + zid
        for zid, use in configuration.zones.items() if use.lighting_hourly is not None
        and use.lighting_hourly.parameters.daylight_method=='explicit_indoor_lux_shortfall'
        and use.lighting_hourly.unshaded_daylight_factor_percent != 0]
    supplied_zones=[zid for zid,use in configuration.zones.items() if use.lighting_hourly is not None
        and use.lighting_hourly.reference_daylight_factors is not None]
    source_review_complete=all(SUPPLIED_FACTOR_PRIMARY_REVIEW.get(k) is True for k in
        ('current_hourly_method_reviewed','hourly_reference_control_choice_reviewed'))
    if supplied_zones and not source_review_complete:
        normative_reasons += ['supplied_hourly_FDS_FDC_primary_method_review_pending:'+zid for zid in supplied_zones]
    normative_component = complete and not normative_reasons
    result = dict(method=VERSION, scope=SUPPLIED_FACTOR_SCOPE if supplied_zones else SCOPE,
        status='verified_component_for_declared_scope' if normative_component else
            'input_context_missing' if route_context_missing else 'method_evidence_missing',
        selected_lighting_component_verified=normative_component,
        normative_no_daylight_component_verified=normative_component and not supplied_zones,
        supplied_hourly_daylight_accounting_verified=complete and bool(supplied_zones),
        supplied_daylight_primary_source_review=deepcopy(SUPPLIED_FACTOR_PRIMARY_REVIEW) if supplied_zones else None,
        conditional_boundary_arithmetic_verified=complete,
        installed_power_and_occupancy_arithmetic_verified=complete,
        declared_ideal_daylight_boundary_transferred=complete and not supplied_zones,
        actual_and_both_reference_gain_transfer_verified=complete and len(purposes) == 2,
        actual_and_applicable_reference_gain_transfer_verified=complete,
        required_reference_purposes=list(purposes),
        complete_common8760_calendar_verified=complete,
        generated_daylight_geometry_verified=False,
        actual_optical_boundary_physical_accuracy_verified=False,
        complete_AnnexF_ISO10916_daylight_method_verified=False,
        declared_hourly_boundary_is_conditional=not normative_component,
        reasons=reasons, normative_reasons=normative_reasons, zones=zones, dependency_observation=dependencies,
        method_evidence=deepcopy(METHOD_EVIDENCE),
        arithmetic_guard='64*machine_epsilon*max(1,|a|,|b|) per independent scalar equation; not a normative/vendor tolerance',
        configuration_sha256=configuration_sha,
        actual_physical_input_sha256=actual_sha,
        reference_physical_inputs_sha256={key: row.get('thermal_input_sha256') for key, row in refs.items() if isinstance(row, dict)},
        full_czech_penb_validated=False, can_issue=False)
    result['accepted_scope_sha256'] = _digest(result)
    return result
