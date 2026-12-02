"""Independent, bounded bookkeeping proof for more than one thermal zone.

This observes the production transform and node mapper as systems under test.
It does not call penb_capacity.inventory/calculate as an oracle, run the annual
solver, choose Czech zoning, or approve C_R plus separately modelled mass
INSIDE a zone. An interzone construction is a zone boundary, not that mass.
The pre-existing single-zone receipt remains separate and unchanged.
"""
from copy import deepcopy
import hashlib
import inspect
import math

from . import epb_building, penb_zone_coupling
from . import penb_useful_area_binding as area_binding
from .penb_assessment_models import Assessment

VERSION = 'multizone-capacity-bookkeeping-1'
SCOPE = 'physical_once_and_per_zone_reference_area_without_effective_mass_overlap'

# Fixed after reviewing these exact operands, not refreshed on each invocation.
# The last pin is only the capacity assembly block, so unrelated system edits
# do not invalidate a proof about this block or silently become its approval.
REVIEWED_OPERANDS = {
    'node_mapper': 'eeaa4316d00bfc7bccbabc58b8eecfb6ff427a894ddecad7f735bc7ce5cc2d1b',
    'partition_transform': '2b00164737fbeec3a105e0eafb7d77763e664321e8982d78564c0247deae0632',
    'physical_capacity_assembly': '0e60a06b3d280e4911ed09c67b904b306401e5bd8fe190146b808399bba772b5',
}

METHOD_EVIDENCE = dict(
    node_distribution='ČSN EN ISO 52016-1:2019 §6.5.7.2, B.13–14; node order exterior/a to interior/b',
    internal='ČSN EN ISO 52016-1:2019 §6.5.11, Eq63, note2, printed p87; separately modelled internal construction and aggregate are alternatives for the same mass',
    uncoupled='ČSN EN ISO 52016-1:2019 §6.5.6.3.6–7, printed p79–80; adiabatic mid-plane, asymmetrical capacity retained at its physical face',
    reference='Vyhláška 264/2020 ve znění 222/2024, příloha1 tabulka1 C_R=165 kJ/(m²K), and inheritance under příloha1(2)',
    reference_source_url='https://www.e-sbirka.cz/sb/2020/264',
    boundary='ČSN EN ISO 52016-1:2019 §6.5.6.3.7, printed p80; an interzone partition is a boundary construction represented by its own-side adiabatic half, distinct from a two-faced element inside one zone.',
    inheritance='Under decree Annex1(2), physical boundary capacities retain their declared values unless an explicit reference operand replaces them; C_R is not a normalization of boundary mass.',
    unresolved='The reference aggregate plus a separately modelled construction INSIDE the same zone needs a supported decomposition; a physical interzone boundary alone is not evidence of aggregate overlap.',
    national_method_selection_accepted=False, full_czech_penb_validated=False)


def _digest(value):
    return area_binding.digest(value)


def dependency_observation():
    """Observe reviewed operands; a hash by itself is never a new review."""
    observed = {}
    try:
        observed['node_mapper'] = hashlib.sha256(inspect.getsource(epb_building._nodes).encode()).hexdigest()
        observed['partition_transform'] = hashlib.sha256(inspect.getsource(penb_zone_coupling.prepare).encode()).hexdigest()
        body = inspect.getsource(epb_building.calculate)
        start = body.index('    for p in [*case.partitions,*case.internal_masses]:')
        end = body.index('    operative=np.zeros((nz,count));')
        observed['physical_capacity_assembly'] = hashlib.sha256(body[start:end].encode()).hexdigest()
    except (OSError, TypeError, ValueError):
        pass
    return dict(reviewed=deepcopy(REVIEWED_OPERANDS), observed=observed,
        reviewed_operands_match=observed == REVIEWED_OPERANDS)


def _weights(kind, mass_class):
    """Independent scalar specification, including explicitly LEGACY M.

    D is trapezoidal control-volume storage on the five-node resistance grid;
    I/E place all storage at the actual internal/external face, IE divides it.
    M is a mathematical compatibility input, not an accepted B.13 class.
    """
    if kind == 'window':
        return [0., 0.]
    if mass_class == 'D':
        return [1/8, 1/4, 1/4, 1/4, 1/8]
    result = [0.] * 5
    if mass_class == 'I':
        result[-1] = 1.
    elif mass_class == 'E':
        result[0] = 1.
    elif mass_class == 'IE':
        result[0] = result[-1] = .5
    elif mass_class == 'M':
        result[2] = 1.
    else:
        raise ValueError('Unknown capacity distribution.')
    return result


def _expected_cut(partition, side):
    """Reduce physical faces at a mid-plane, independently of prepare()."""
    cls = partition.mass_class
    if cls == 'D':
        share, mapped = .5, 'D'
    elif cls == 'M':
        share, mapped = .5, 'E'  # centred storage at each adiabatic cut face
    elif cls == 'IE':
        share, mapped = .5, 'I'
    else:
        # A zone's local half is oriented cut -> room; I is its room face.
        share = float((cls == 'E' and side == 'a') or (cls == 'I' and side == 'b'))
        mapped = 'I'
    return dict(id='cut_' + hashlib.sha256((partition.id+'_'+side).encode()).hexdigest()[:24],
        zone_id=getattr(partition, 'zone_'+side), kind=partition.kind,
        boundary='adiabatic', area_m2=partition.area_m2,
        resistance_m2k_w=partition.resistance_m2k_w/2,
        capacity_j_m2k=partition.capacity_j_m2k*share, mass_class=mapped,
        hci_w_m2k=getattr(partition, 'hci_'+side+'_w_m2k'),
        hri_w_m2k=getattr(partition, 'hri_'+side+'_w_m2k'),
        hce_w_m2k=0., hre_w_m2k=0., solar_absorptance=0.,
        window_solar_transmittance=0., sky_view=0.)


def _elements(case):
    result = [('surface:'+z.id+':'+s.id, s) for z in case.zones for s in z.surfaces]
    result += [('partition:'+p.id, p) for p in case.partitions]
    result += [('internal_mass:'+p.id, p) for p in case.internal_masses]
    return result


def _close(a, b):
    return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-8)


def _snapshot(case):
    """Observe production _nodes as DUT; the expected diagonal is independent."""
    rows, problems = [], []
    for key, element in _elements(case):
        expected = [element.area_m2*element.capacity_j_m2k*w
            for w in _weights(element.kind, element.mass_class)]
        observed = [float(v)*element.area_m2 for v in epb_building._nodes(element)[0]]
        match = len(expected) == len(observed) and all(_close(a, b) for a, b in zip(expected, observed))
        if not match:
            problems.append('nodal_capacity_mismatch:'+key)
        rows.append(dict(element=key, area_m2=element.area_m2,
            capacity_j_m2k=element.capacity_j_m2k, mass_class=element.mass_class,
            expected_nodal_j_k=expected, observed_nodal_j_k=observed, mapping_verified=match,
            physical_capacity_j_k=element.area_m2*element.capacity_j_m2k,
            solver_face_count=2 if not key.startswith('surface:') else 1,
            solver_element_count=1))
    air = [dict(zone_id=z.id, useful_area_m2=z.floor_area_m2,
        areal_capacity_j_m2k=z.air_furniture_capacity_j_m2k,
        capacity_j_k=z.floor_area_m2*z.air_furniture_capacity_j_m2k) for z in case.zones]
    return dict(elements=rows, air_furniture=air,
        construction_capacity_j_k=math.fsum(r['physical_capacity_j_k'] for r in rows),
        expected_total_j_k=math.fsum([r['capacity_j_k'] for r in air]+
            [math.fsum(r['expected_nodal_j_k']) for r in rows]),
        observed_total_j_k=math.fsum([r['capacity_j_k'] for r in air]+
            [math.fsum(r['observed_nodal_j_k']) for r in rows])), problems


def inspect_case_capacity(case, prepared_case=None):
    """Prove physical capacity transfer for the typed case and exact transform.

    Optional prepared_case is the real caller's transformed Building, NOT an
    approval input. If omitted the production transform is invoked as DUT.
    All saved audit/approval flags are ignored. Ground and D.2 algorithm-state
    copies have their own existing proofs and are outside this component.
    """
    dependencies = dependency_observation()
    reasons = []
    if not isinstance(case, epb_building.Building) or (
            prepared_case is not None and not isinstance(prepared_case, epb_building.Building)):
        reasons.append('typed_building_required')
    if not reasons:
        try:
            # Assignment validation is not enabled on the shared models.
            case = epb_building.Building.model_validate(case.model_dump(mode='json'))
            if prepared_case is not None:
                prepared_case = epb_building.Building.model_validate(prepared_case.model_dump(mode='json'))
        except (ValueError, TypeError):
            reasons.append('typed_building_revalidation_failed')
    if not reasons:
        if any(z.ground is not None or any(s.boundary == 'ground' for s in z.surfaces) for z in case.zones):
            reasons.append('ground_capacity_has_separate_acceptance')
        if case.partition_coupling not in ('uncoupled_iso52016', 'simultaneous_research', 'annex_d_iterated'):
            reasons.append('algorithm_state_capacity_outside_physical_once_scope')
        ids = [s.id for z in case.zones for s in z.surfaces] + [p.id for p in case.partitions+case.internal_masses]
        if len(ids) != len(set(ids)):
            reasons.append('physical_element_identity_duplicated')
    if reasons:
        return dict(method=VERSION, scope=SCOPE, physical_capacity_conserved=False,
            partition_capacity_mapping_verified=False, nodal_capacity_mapping_verified=False,
            internal_mass_counted_once=False, standard_class_scope=False,
            reasons=reasons, dependencies=dependencies, can_issue=False)
    try:
        if prepared_case is None:
            prepared_case, _ = penb_zone_coupling.prepare(case)
    except (ValueError, TypeError):
        return dict(method=VERSION, scope=SCOPE, physical_capacity_conserved=False,
            partition_capacity_mapping_verified=False, nodal_capacity_mapping_verified=False,
            internal_mass_counted_once=False, standard_class_scope=False,
            reasons=['partition_transform_rejected'], dependencies=dependencies, can_issue=False)
    if not dependencies['reviewed_operands_match']:
        reasons.append('reviewed_capacity_operands_changed')
    source, source_problems = _snapshot(case)
    prepared, prepared_problems = _snapshot(prepared_case)
    reasons += source_problems + prepared_problems
    source_zones, zones = {z.id:z for z in case.zones}, {z.id:z for z in prepared_case.zones}
    partition_reasons = []
    if set(source_zones) != set(zones):
        partition_reasons.append('prepared_zone_identity_mismatch')
    for zid in set(source_zones) & set(zones):
        a, b = source_zones[zid], zones[zid]
        if (a.floor_area_m2, a.air_furniture_capacity_j_m2k) != (b.floor_area_m2, b.air_furniture_capacity_j_m2k):
            partition_reasons.append('prepared_air_storage_changed:'+zid)
    if prepared_case.partition_coupling != case.partition_coupling:
        partition_reasons.append('prepared_coupling_method_changed')
    original_surface_map = {(z.id,s.id):s for z in case.zones for s in z.surfaces}
    prepared_surface_map = {(z.id,s.id):s for z in prepared_case.zones for s in z.surfaces}
    expected_keys = set(original_surface_map)
    for key, surface in original_surface_map.items():
        observed = prepared_surface_map.get(key)
        if observed is None or surface.model_dump(mode='json') != observed.model_dump(mode='json'):
            partition_reasons.append('original_surface_changed:'+':'.join(key))
    cut_rows = []
    if case.partition_coupling == 'uncoupled_iso52016':
        if prepared_case.partitions:
            partition_reasons.append('shared_partition_retained_alongside_cuts')
        for p in case.partitions:
            halves = []
            for side in ('a','b'):
                expected = _expected_cut(p, side)
                key = expected['zone_id'], expected['id']
                expected_keys.add(key)
                observed = prepared_surface_map.get(key)
                valid = observed is not None and all(getattr(observed, k) == v
                    for k,v in expected.items() if k != 'zone_id')
                if not valid:
                    partition_reasons.append('partition_half_mapping_mismatch:'+p.id+':'+side)
                halves.append(dict(**expected, mapping_verified=valid))
            cut_rows.append(dict(partition_id=p.id, physical_capacity_j_k=p.area_m2*p.capacity_j_m2k,
                halves=halves))
    elif [p.model_dump(mode='json') for p in case.partitions] != [p.model_dump(mode='json') for p in prepared_case.partitions]:
        partition_reasons.append('shared_physical_partitions_changed')
    if set(prepared_surface_map) != expected_keys:
        partition_reasons.append('prepared_surface_identity_set_mismatch')
    internal_once = ([p.model_dump(mode='json') for p in case.internal_masses] ==
        [p.model_dump(mode='json') for p in prepared_case.internal_masses])
    if not internal_once:
        partition_reasons.append('separate_internal_mass_changed_or_duplicated')
    reasons += partition_reasons
    nodal = not source_problems and not prepared_problems
    conserved = not partition_reasons and nodal and _close(source['expected_total_j_k'], prepared['observed_total_j_k'])
    if not _close(source['expected_total_j_k'], prepared['observed_total_j_k']):
        reasons.append('physical_storage_total_mismatch')
    legacy = [key for key,e in _elements(case) if e.kind == 'opaque' and e.mass_class == 'M']
    return dict(method=VERSION, scope=SCOPE,
        source_physical_input_sha256=_digest(case.model_dump(mode='json')),
        prepared_physical_input_sha256=_digest(prepared_case.model_dump(mode='json')),
        physical_capacity_conserved=conserved and dependencies['reviewed_operands_match'],
        partition_capacity_mapping_verified=not partition_reasons and dependencies['reviewed_operands_match'],
        nodal_capacity_mapping_verified=nodal and dependencies['reviewed_operands_match'],
        internal_mass_counted_once=internal_once and not partition_reasons,
        standard_class_scope=not legacy, legacy_midpoint_class_elements=legacy,
        source_physical_capacity_j_k=source['expected_total_j_k'],
        prepared_physical_capacity_j_k=prepared['observed_total_j_k'],
        source=source, prepared=prepared, partition_cuts=cut_rows,
        dependencies=dependencies, reasons=reasons,
        physical_bookkeeping_is_effective_capacity_validation=False,
        national_method_selection_accepted=False, can_issue=False)


def evaluate(configuration, compiled, reference_result, *, source_document=None,
        prepared_actual=None, prepared_reference=None):
    """Observe source-bound PER-ZONE reference C_R and unchanged physical mass.

    Actual operands are compiled['actual']:Building; reference operands are
    reference_result['case']:Building with purpose and thermal_input_sha256.
    A real compiler useful-area witness is required for source acceptance.
    Construction ownership comes from envelope / partition_constructions.
    No cached capacity acceptance or reference audit flag is accepted.
    """
    actual = compiled.get('actual')
    reference = reference_result.get('case')
    if not isinstance(configuration, Assessment) or not isinstance(actual, epb_building.Building) or not isinstance(reference, epb_building.Building):
        raise ValueError('Typed Assessment, compiled actual Building and reference Building are required.')
    # A typed object may still have been changed through unvalidated assignment.
    # Revalidation rejects contradictory B.14/layer declarations; it does not
    # repair the caller's inputs or treat an old capacity flag as evidence.
    Assessment.model_validate(configuration.model_dump(mode='json'))
    actual_proof = inspect_case_capacity(actual, prepared_actual)
    reference_proof = inspect_case_capacity(reference, prepared_reference)
    area = (area_binding.compiler_observation(source_document, compiled) if source_document is not None
        else area_binding.model_observation(compiled))
    reasons, per_zone, inheritance_reasons = [], [], []
    az, rz = {z.id:z for z in actual.zones}, {z.id:z for z in reference.zones}
    if len(az) < 2 or set(az) != set(rz) or set(az) != set(configuration.zones):
        reasons.append('multizone_actual_reference_configuration_identity_mismatch')
    if actual.partition_coupling != configuration.zone_coupling or reference.partition_coupling != actual.partition_coupling:
        reasons.append('actual_reference_configuration_coupling_mismatch')
    purpose = reference_result.get('purpose')
    if purpose not in ('classification','requirement') or (reference_result.get('audit') or {}).get('parameters',{}).get('purpose') != purpose:
        reasons.append('reference_purpose_mismatch')
    if reference_result.get('thermal_input_sha256') != _digest(reference.model_dump(mode='json')):
        reasons.append('reference_physical_input_digest_mismatch')
    if configuration.reference_capacity_inputs:
        reasons.append('explicit_reference_capacity_alternative_outside_scope')
    env = {e['id']:e.get('construction') for e in compiled.get('envelope',[])}
    ownership = compiled.get('partition_constructions') or {}
    for key,e in _elements(actual):
        mat = env.get(e.id) if key.startswith('surface:') else ownership.get(e.id)
        construction = configuration.constructions.get(mat)
        if construction is None:
            inheritance_reasons.append('actual_construction_ownership_missing:'+key)
            continue
        if e.kind == 'opaque' and (e.capacity_j_m2k != construction.capacity_j_m2k or e.mass_class != construction.mass_class):
            inheritance_reasons.append('actual_capacity_configuration_mismatch:'+key)
        if e.kind == 'opaque' and construction.capacity_input is not None and construction.capacity_input.method == 'physical_layers_alternative':
            inheritance_reasons.append('physical_layer_alternative_outside_standard_class_scope:'+key)
    amap, rmap = dict(_elements(actual)), dict(_elements(reference))
    if set(amap) != set(rmap):
        inheritance_reasons.append('actual_reference_physical_element_identity_mismatch')
    for key in set(amap)&set(rmap):
        a,b = amap[key],rmap[key]
        fields = ['kind','area_m2','capacity_j_m2k','mass_class']
        fields += ['zone_a','zone_b'] if not key.startswith('surface:') else ['boundary']
        if any(getattr(a,k) != getattr(b,k) for k in fields):
            inheritance_reasons.append('reference_physical_capacity_changed:'+key)
    for zid in sorted(set(az)&set(rz)):
        a,b = az[zid],rz[zid]
        conditioned = not a.unconditioned and (a.heating_capacity_w>0 or a.cooling_capacity_w>0)
        valid = (conditioned and not b.unconditioned and
            (b.heating_capacity_w>0 or b.cooling_capacity_w>0) and
            a.floor_area_m2 == b.floor_area_m2 and b.air_furniture_capacity_j_m2k == 165000.)
        if not valid:
            reasons.append('reference_zone_CR165_useful_area_mismatch:'+zid)
        per_zone.append(dict(zone_id=zid, actual_useful_area_m2=a.floor_area_m2,
            reference_useful_area_m2=b.floor_area_m2,
            reference_areal_capacity_j_m2k=b.air_furniture_capacity_j_m2k,
            reference_internal_capacity_j_k=b.floor_area_m2*b.air_furniture_capacity_j_m2k,
            expected_reference_internal_capacity_j_k=165000.*a.floor_area_m2,
            arithmetic_mapping_verified=valid))
    if not area.get('model_compiler_binding_verified'):
        reasons.append('model_compiler_useful_area_binding_missing')
    inside = [p.id for p in reference.internal_masses if p.area_m2*p.capacity_j_m2k>0]
    between = [p.id for p in reference.partitions if p.area_m2*p.capacity_j_m2k>0]
    effective_reasons = ['reference_internal_mass_inside_zone_decomposition_required:'+key for key in inside]
    if reference.internal_masses:
        effective_reasons.append('reference_internal_mass_aggregate_alternative_not_decomposed')
    physical = (actual_proof['physical_capacity_conserved'] and reference_proof['physical_capacity_conserved']
        and actual_proof['standard_class_scope'] and reference_proof['standard_class_scope'] and not inheritance_reasons)
    mapping = physical and not reasons
    sourced = bool(area.get('useful_internal_area_source_verified'))
    component = mapping and sourced and not effective_reasons
    result = dict(method=VERSION, scope=SCOPE, purpose=purpose,
        configuration_sha256=_digest(configuration.model_dump(mode='json')),
        actual_physical_input_sha256=_digest(actual.model_dump(mode='json')),
        reference_physical_input_sha256=_digest(reference.model_dump(mode='json')),
        actual=actual_proof, reference=reference_proof, area_binding=deepcopy(area),
        physical_capacity_inheritance_verified=physical,
        reference_zone_areal_capacity_mapping_verified=mapping,
        useful_internal_area_source_verified=sourced,
        reference_internal_aggregate_component_verified=component,
        per_zone=per_zone, reasons=reasons, inheritance_reasons=inheritance_reasons,
        effective_mass_overlap_reasons=effective_reasons,
        separate_effective_mass_context=dict(
            inside_zone_internal_mass_ids=inside, between_zone_partition_ids=between,
            inside_zone_alternative='Eq63 note2 permits an aggregate instead of separately modelling the same directly accessible mass.',
            between_zone_convention='An interzone partition is a zone boundary under6.5.6.3.7, not an inside-zone element under6.5.11 note2; its physical capacity is inherited without scaling and counted once.',
            interzone_boundary_alone_is_aggregate_overlap=False,
            physical_storage_inheritance_verified=physical,
            reference_aggregate_with_present_inside_zone_mass_accepted=False),
        method_evidence=deepcopy(METHOD_EVIDENCE),
        status='verified_component_for_declared_scope' if component else 'method_evidence_missing' if effective_reasons or inheritance_reasons else 'input_context_missing',
        full_czech_penb_validated=False, reference_effective_capacity_verified=False,
        national_method_selection_accepted=False, can_issue=False)
    result['observation_sha256'] = _digest(result)
    return result
