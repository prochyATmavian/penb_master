"""Independent observation of the ISO 52016 uncoupled solid-partition operator.

This receipt concerns the separation of existing thermal zones, not their
physical interpretation, a complete thermal solver, or issuance of a PENB.
It checks live typed inputs and the actual production transform. Saved approval
flags, vendor outputs and test/artifact files are never accepted as evidence.
"""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

from .epb_building import Building
from .penb_assessment_models import Assessment
from . import penb_zone_coupling

VERSION = 'iso52016-uncoupled-multizone-acceptance-1'
METHOD = 'uncoupled_iso52016'
SCOPE = 'independent_solid_partition_midplane_operator_2_to_20_zones'
MONTH_HOURS = (744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744)
PURPOSES = ('classification', 'requirement')

# Authored source paraphrases, not reproductions of the licensed document.
# The B.7 default alone does not establish a Czech national choice or the
# applicability of neglecting heat transfer for a particular actual building.
METHOD_EVIDENCE = dict(
    source_url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210',
    source='ČSN EN ISO 52016-1:2019, catalogue508210, with Opr.1:2023',
    locators=['§6.4.7 and B.7, printedpp65/154',
              '§6.5.6.3.6–7, printedp80', '§6.5.7.2 / B.13, printedpp81/156'],
    paraphrase='For the selected uncoupled calculation the adjacent-space transfer is neglected; a solid partition is represented by its own-side half with an adiabatic cut at its mid-plane. The two halves together retain one physical partition capacity.',
    iso_method_selection_verified=True,
    selection_review='Root primary viewer review2026-10-28: §6.4.7 permits selecting the uncoupled route; B.7 default is YES for uncoupled across applications, NO for coupled/both. The Czech foreword p3 adopts AnnexB defaults except differing Czech legal/ČSN choices.',
    source_review_locator='artifacts/penb-remaining-methods-2026-10-28/source-review.json, findings1–4; authored primary-viewer receipt, not read as runtime approval',
    selected_czech_default_route='Explicitly selected uncoupled route under the Czech foreword p3 and §6.4.7/B.7; any specifically established Czech legal/ČSN override has priority. This does not assert global absence of an override.',
    zoning_source_review_locator='artifacts/penb-systems-step4-2026-10-28/source-review/CSN730331-zoning-selected001.json; current catalogue511032 D.1/D.2/D.2.1 pp82–83: homogeneous usage and technical systems, current zone boundaries; no replacement solver selection stated in these selected clauses',
    national_selection='The default is adopted subject to current Czech legal/ČSN overrides; absence of a specific override is not inferred from vendor agreement.',
    national_method_selection_verified=False,
    applicability='Actual thermal-zone delineation and the choice to neglect interaction require a separate source-bound assessment.',
    annex_d='Neither the simultaneous research solver nor the previous-hour-surface subset is accepted by this receipt.')

# These bytes were independently inspected for the transform and short first-
# step matrix tests. Updating these pins requires that review to be repeated.
REVIEWED_CORE_SHA256 = {
    'epb_building.py': 'be4d66a27b9dac5abf03e92d0e9f54a905c48423118af9740c5b0a2767d2b27a',
    'penb_zone_coupling.py': 'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
    'penb_hourly.py': '6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961',
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def dependency_observation():
    folder = Path(__file__).resolve().parent
    files = {name: hashlib.sha256((folder/name).read_bytes()).hexdigest()
             for name in REVIEWED_CORE_SHA256}
    return dict(files=files, reviewed_core_match=files == REVIEWED_CORE_SHA256,
                dependency_sha256=digest(files))


def _need(condition, reasons, message):
    if not condition:
        reasons.append(message)


def clock_observation(case):
    """Check the actual 744+8760 clock, including in-process model mutations."""
    expected = [(m, n % 24 + 1) for n, m in enumerate(
        [12]*744 + [m for m, count in enumerate(MONTH_HOURS, 1) for _ in range(count)])]
    reasons, rows = [], []
    common = None
    for z in case.zones:
        clock = [(h.month, h.hour_ending) for h in z.hours]
        weather = [(h.month, h.hour_ending, h.temperature_c) for h in z.hours]
        valid = (z.warmup_hours == 744 and clock == expected)
        _need(valid, reasons, 'hour_clock_mismatch:' + z.id)
        if common is not None:
            _need(weather == common, reasons, 'zone_weather_clock_mismatch:' + z.id)
        else:
            common = weather
        rows.append(dict(zone_id=z.id, hours=len(clock), warmup_hours=z.warmup_hours,
            reported_hours=max(0, len(clock)-z.warmup_hours), ordered_clock_verified=valid,
            clock_sha256=digest(clock), weather_sha256=digest(weather)))
    return dict(hour_clock_verified=not reasons, zones=rows, reasons=reasons)


def _scope_reasons(case):
    reasons = []
    _need(2 <= len(case.zones) <= 20, reasons, 'two_to_twenty_zones_required')
    _need(case.partition_coupling == METHOD, reasons, 'unsupported_partition_coupling:' + case.partition_coupling)
    for field in ('air_links', 'thermal_links', 'external_unconditioned'):
        _need(not getattr(case, field), reasons, 'unsupported_' + field)
    _need(case.directed_airflow is None, reasons, 'unsupported_directed_airflow')
    ids = [z.id for z in case.zones]
    _need(len(ids) == len(set(ids)), reasons, 'duplicate_zone_identity')
    for z in case.zones:
        _need(not z.unconditioned and (z.heating_capacity_w > 0 or z.cooling_capacity_w > 0),
              reasons, 'conditioned_adjacent_zone_required:' + z.id)
    for p in case.partitions:
        _need(p.zone_a in ids and p.zone_b in ids and p.zone_a != p.zone_b,
              reasons, 'partition_zone_identity_mismatch:' + p.id)
        _need(p.kind == 'opaque', reasons, 'opaque_partition_required:' + p.id)
        _need(p.mass_class in ('I', 'E', 'IE', 'D'), reasons,
              'nonstandard_partition_mass_class:' + p.id)
    surfaces = [s.id for z in case.zones for s in z.surfaces]
    _need(len(surfaces) == len(set(surfaces)), reasons, 'duplicate_global_surface_identity')
    return reasons


def inspect_case(case, prepared_case=None):
    """Observe the production mid-plane transform against independent operands.

    An optional prepared case is an internal integration/test seam, not an
    approval input. It must equal the independently reconstructed transform.
    All non-transformed inputs are compared as well, including local services,
    gains, temperatures, hour arrays, source bases and pre-existing surfaces.
    """
    reasons = []
    if not isinstance(case, Building):
        return dict(method=VERSION, scope=SCOPE, uncoupled_operator_mapping_verified=False,
            hour_clock_verified=False, reasons=['typed_building_required'], can_issue=False)
    source_hash = digest(case.model_dump(mode='json'))
    reasons.extend(_scope_reasons(case))
    clock = clock_observation(case)
    reasons.extend(clock['reasons'])
    try:
        # Model assignment can be mutated in process; rerun the current typed
        # topology validation rather than trusting an earlier successful load.
        Building.model_validate_json(case.model_dump_json())
    except (ValueError, TypeError) as exc:
        reasons.append('current_typed_case_invalid:' + type(exc).__name__)
    if reasons:
        return dict(method=VERSION, scope=SCOPE, input_sha256=source_hash,
            uncoupled_operator_mapping_verified=False, hour_clock_verified=clock['hour_clock_verified'],
            clock=clock, cuts=[], reasons=list(dict.fromkeys(reasons)), can_issue=False)

    raw = case.model_dump(mode='json')
    expected = deepcopy(raw)
    zone_map = {z['id']: z for z in expected['zones']}
    cuts = []
    # Independent table: original node orientation is zone_a -> zone_b.
    shares = {'I': (0., 1.), 'E': (1., 0.), 'IE': (.5, .5), 'D': (.5, .5)}
    for p in raw['partitions']:
        for side, share in zip(('a', 'b'), shares[p['mass_class']]):
            zid = p['zone_' + side]
            ident = 'cut_' + hashlib.sha256((p['id']+'_'+side).encode()).hexdigest()[:24]
            _need(ident not in {s['id'] for z in expected['zones'] for s in z['surfaces']},
                  reasons, 'cut_identity_collision:' + p['id'] + ':' + side)
            half = dict(id=ident, kind='opaque', boundary='adiabatic', area_m2=p['area_m2'],
                resistance_m2k_w=p['resistance_m2k_w']/2,
                capacity_j_m2k=p['capacity_j_m2k']*share,
                mass_class='D' if p['mass_class']=='D' else 'I',
                hci_w_m2k=p['hci_'+side+'_w_m2k'], hri_w_m2k=p['hri_'+side+'_w_m2k'],
                hce_w_m2k=0., hre_w_m2k=0., solar_absorptance=0.,
                window_solar_transmittance=0., sky_view=0.,
                solar_plane=next(iter(zone_map[zid]['hours'][0]['irradiation_w_m2'])))
            # Typed defaults are part of the canonical comparison, not copied
            # from the observed production half that is being checked.
            from .epb_building import Surface
            zone_map[zid]['surfaces'].append(Surface.model_validate(half).model_dump(mode='json'))
            cuts.append(dict(partition_id=p['id'], side=side, zone_id=zid,
                surface_id=ident, area_m2=p['area_m2'], resistance_m2k_w=p['resistance_m2k_w']/2,
                capacity_share=share, mass_class=half['mass_class']))
    expected['partitions'] = []
    try:
        observed = prepared_case
        if observed is None:
            observed, _ = penb_zone_coupling.prepare(case)
        if not isinstance(observed, Building):
            reasons.append('typed_prepared_building_required')
        else:
            canonical = Building.model_validate(expected).model_dump(mode='json')
            actual = observed.model_dump(mode='json')
            _need(actual == canonical, reasons, 'production_midplane_transform_mismatch')
            _need(digest(case.model_dump(mode='json')) == source_hash, reasons, 'input_mutated_by_transform')
    except (ValueError, TypeError, KeyError) as exc:
        reasons.append('production_midplane_transform_failed:' + type(exc).__name__)
    # A separate independent scalar review owns the physical/node inventory.
    # Its result is reported without turning conservation into a national
    # method, zoning or reference-effective-capacity approval.
    from .penb_multizone_capacity_acceptance import inspect_case_capacity
    capacity = inspect_case_capacity(case, prepared_case=observed) if isinstance(observed, Building) else None
    return dict(method=VERSION, scope=SCOPE, input_sha256=source_hash,
        prepared_sha256=digest(observed.model_dump(mode='json')) if isinstance(observed, Building) else None,
        uncoupled_operator_mapping_verified=not reasons, hour_clock_verified=clock['hour_clock_verified'],
        physical_partition_bookkeeping_verified=bool(capacity and all(capacity.get(k) for k in (
            'physical_capacity_conserved', 'partition_capacity_mapping_verified',
            'nodal_capacity_mapping_verified', 'internal_mass_counted_once'))),
        capacity_observation=capacity,
        clock=clock, cuts=cuts, reasons=list(dict.fromkeys(reasons)), can_issue=False)


def _compiler_binding(configuration, compiled, case):
    reasons = []
    _need(isinstance(configuration, Assessment), reasons, 'typed_configuration_required')
    if not isinstance(configuration, Assessment):
        return reasons
    _need(compiled.get('configuration_sha256') == digest(configuration.model_dump(mode='json')),
          reasons, 'configuration_identity_mismatch')
    _need(configuration.zone_coupling == case.partition_coupling == METHOD,
          reasons, 'configuration_coupling_mismatch')
    _need(set(configuration.zones) == {z.id for z in case.zones}, reasons, 'configuration_zone_binding_mismatch')
    items = [*case.partitions, *case.internal_masses]
    bindings = compiled.get('partition_constructions', {})
    _need(set(bindings) == {p.id for p in items}, reasons, 'complete_partition_construction_binding_required')
    rows = [e for e in compiled.get('reference_elements', []) if e.get('boundary') == 'Internal']
    by_id = {e['id']: e for e in rows}
    _need(len(by_id) == len(rows) and set(by_id) == {p.id for p in items}, reasons,
          'complete_internal_reference_element_binding_required')
    for p in items:
        e = by_id.get(p.id, {})
        _need((e.get('zone_a'), e.get('zone_b'), e.get('area_m2')) ==
              (p.zone_a, p.zone_b, p.area_m2), reasons, 'partition_geometry_binding_mismatch:' + p.id)
        c = configuration.constructions.get(bindings.get(p.id))
        if c is None:
            reasons.append('partition_construction_missing:' + p.id)
            continue
        _need(c.capacity_j_m2k == p.capacity_j_m2k and c.mass_class == p.mass_class,
              reasons, 'partition_construction_capacity_binding_mismatch:' + p.id)
        _need(math.isclose(p.resistance_m2k_w, 1/c.u_w_m2k-2/7.63, abs_tol=1e-12, rel_tol=1e-12),
              reasons, 'partition_construction_resistance_binding_mismatch:' + p.id)
        _need(c.capacity_input is None or c.capacity_input.method != 'physical_layers_alternative',
              reasons, 'alternative_partition_capacity_input:' + p.id)
    return reasons


def reference_context_observation(actual, reference, *, purpose):
    """Check purpose and live input identity without accepting reference C_R."""
    reasons = []
    if not isinstance(reference, dict) or not isinstance(reference.get('case'), Building):
        return dict(purpose=purpose, reference_context_verified=False,
            reasons=['typed_reference_case_required'], can_issue=False)
    case = reference['case']
    _need(reference.get('purpose') == purpose and
          reference.get('audit', {}).get('parameters', {}).get('purpose') == purpose,
          reasons, 'reference_purpose_binding_mismatch')
    _need(reference.get('thermal_input_sha256') == digest(case.model_dump(mode='json')),
          reasons, 'reference_case_identity_mismatch')
    method = inspect_case(case)
    reasons.extend(method['reasons'])
    actual_zones = {z.id: z for z in actual.zones}
    reference_zones = {z.id: z for z in case.zones}
    _need(set(actual_zones) == set(reference_zones), reasons, 'reference_zone_identity_not_inherited')
    for ident in set(actual_zones) & set(reference_zones):
        a, r = actual_zones[ident], reference_zones[ident]
        _need(a.floor_area_m2 == r.floor_area_m2, reasons, 'reference_floor_area_not_inherited:' + ident)
        _need([(h.month, h.hour_ending, h.temperature_c) for h in a.hours] ==
              [(h.month, h.hour_ending, h.temperature_c) for h in r.hours], reasons,
              'reference_weather_clock_not_inherited:' + ident)
        aa, rr = {s.id: s for s in a.surfaces}, {s.id: s for s in r.surfaces}
        _need(set(aa) == set(rr) and all(
            (s.area_m2, s.boundary, s.kind) == (rr[i].area_m2, rr[i].boundary, rr[i].kind)
            for i, s in aa.items() if i in rr), reasons, 'reference_surface_topology_not_inherited:' + ident)
    ap, rp = {p.id: p for p in actual.partitions}, {p.id: p for p in case.partitions}
    _need(set(ap) == set(rp) and all(
        (p.zone_a, p.zone_b, p.area_m2, p.kind) ==
        (rp[i].zone_a, rp[i].zone_b, rp[i].area_m2, rp[i].kind)
        for i, p in ap.items() if i in rp), reasons, 'reference_partition_topology_not_inherited')
    return dict(purpose=purpose, reference_context_verified=not reasons,
        input_sha256=digest(case.model_dump(mode='json')), operator=method,
        capacity_convention_accepted=False, reasons=list(dict.fromkeys(reasons)), can_issue=False)


def evaluate(configuration, compiled, references=None, *, source_document=None):
    """Produce additive component evidence; never clear unrelated PENB gaps.

    ``references`` is the current build_references result with classification
    and requirement entries (the latter may explicitly be None). Reused actual
    or saved receipts cannot replace those live purpose-specific inputs.
    """
    case = compiled.get('actual')
    dependencies = dependency_observation()
    actual = inspect_case(case)
    reasons = list(actual['reasons'])
    binding = []
    if isinstance(case, Building):
        binding = _compiler_binding(configuration, compiled, case)
        reasons.extend(binding)
    _need(dependencies['reviewed_core_match'], reasons, 'reviewed_numerical_core_changed')
    ref_rows = {}
    reference_reasons = []
    if references is None:
        reference_reasons.append('current_reference_contexts_not_supplied')
    elif not isinstance(references, dict) or set(references) != set(PURPOSES):
        reference_reasons.append('classification_and_explicit_requirement_context_required')
    elif isinstance(case, Building):
        for purpose in PURPOSES:
            if purpose == 'requirement' and references[purpose] is None:
                ref_rows[purpose] = dict(purpose=purpose, applicable=False,
                    reference_context_verified=True, can_issue=False)
                continue
            row = reference_context_observation(case, references[purpose], purpose=purpose)
            ref_rows[purpose] = row
            reference_reasons.extend(purpose+':'+r for r in row['reasons'])
        if all(isinstance(references.get(p), dict) and
               isinstance(references[p].get('case'), Building) for p in PURPOSES):
            _need(references['classification'] is not references['requirement'] and
                  references['classification']['case'] is not references['requirement']['case'],
                  reference_reasons, 'reference_purposes_share_mutable_case')
    operator_verified = not reasons
    contexts_verified = not reference_reasons and len(ref_rows) == 2
    capacity_rows = {}
    if source_document is not None and isinstance(configuration, Assessment) and isinstance(case, Building):
        from .penb_multizone_capacity_acceptance import evaluate as capacity_evaluate
        for purpose in PURPOSES:
            ref = references.get(purpose) if isinstance(references, dict) else None
            if not isinstance(ref, dict) or not isinstance(ref.get('case'), Building):
                continue
            try:
                capacity_rows[purpose] = capacity_evaluate(configuration, compiled, ref,
                    source_document=source_document)
            except (ValueError, TypeError) as exc:
                capacity_rows[purpose] = dict(reference_internal_aggregate_component_verified=False,
                    reasons=['capacity_context_observation_failed:' + type(exc).__name__], can_issue=False)
    active_purposes = [p for p, r in ref_rows.items() if r.get('applicable', True)]
    capacity_verified = bool(active_purposes and contexts_verified and all(
        capacity_rows.get(p, {}).get('reference_internal_aggregate_component_verified')
        for p in active_purposes))
    return dict(method=VERSION, scope=SCOPE,
        status='verified_operator_for_declared_scope' if operator_verified and contexts_verified else 'method_or_context_missing',
        uncoupled_operator_mapping_verified=operator_verified,
        compiler_partition_binding_verified=not binding and isinstance(case, Building),
        hour_clock_verified=actual['hour_clock_verified'], reference_contexts_verified=contexts_verified,
        iso_method_selection_verified=METHOD_EVIDENCE['iso_method_selection_verified'],
        selected_czech_default_route_verified=bool(operator_verified and actual['hour_clock_verified']
            and isinstance(configuration, Assessment) and configuration.zone_coupling == METHOD),
        national_method_selection_verified=METHOD_EVIDENCE['national_method_selection_verified'],
        normative_zone_delineation_verified=False, full_thermal_solver_verified=False,
        reference_capacity_convention_verified=capacity_verified,
        reference_capacity_contexts=capacity_rows, annex_d_accepted=False,
        actual=actual, references=ref_rows, dependencies=dependencies,
        evidence=deepcopy(METHOD_EVIDENCE), reasons=list(dict.fromkeys(reasons)),
        reference_reasons=list(dict.fromkeys(reference_reasons)),
        configuration_sha256=digest(configuration.model_dump(mode='json')) if isinstance(configuration, Assessment) else None,
        input_sha256=actual.get('input_sha256'), full_czech_penb_validated=False, can_issue=False)
