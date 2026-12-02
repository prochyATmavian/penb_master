"""Bounded reference capacity evidence overlay; never a thermal operation.

All evidence below is authored paraphrase. No norm, workbook, pytest output or
artifact registry is read at runtime. Four distinct flags prevent an accepted
node mapping from silently certifying an unsourced real useful floor area.
"""
import hashlib
import inspect
from copy import deepcopy
from pathlib import Path

from . import penb_useful_area_binding as area_binding

VERSION = 'reference-internal-aggregate-acceptance-1'
SCOPE = 'eq63_CR165_inherited_outdoor_no_internal_mass'
METHOD_EVIDENCE = dict(
    reference_operand=dict(value_j_m2k=165000.,
        source='Vyhl.264/2020 Sb. ve znění222/2024, příloha1 tabulka1 C_R',
        url='https://e-sbirka.gov.cz/sb/2020/264?zalozka=text',
        paraphrase='The reference internal areal capacity is165kJ/(m²K); this row does not prescribe a universal exterior nodal mass class.'),
    aggregation=dict(source='ČSN EN ISO52016-1:2019, cat508210, §6.5.11 Eq63 andnote2, printedp87',
        url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210',
        paraphrase='The internal air/furniture state stores the specified areal value times useful internal floor area. Directly accessible internal mass can be included in that aggregate instead of being counted separately.'),
    inheritance=dict(source='Vyhl.264/2020 Sb., příloha1(2); ISO52016 §6.5.7.2/B.13–14',
        paraphrase='No effective-zone-capacity normalization of exterior physical capacities is made. This inherited branch preserves each supplied opaque capacity and its standard nodal distribution.'),
    review='Independent source, units and capacity assembly review. The selected ground branch needs its own component proof. Separate internal mass and capacity alternatives are outside this scope.',
    not_accepted='Universal Czech reference calculation, physical source accuracy, unsupported branches and legal issuance.')

# Full file hashes remain in the witness. Eligibility uses the narrower
# reviewed numerical operands plus separate scope and ground-method checks.
REVIEWED_OPERANDS = {
    'useful_area': '3038f71b6318e144aaf60439b7ce23b2b215cc1671a35872c13f44f0b0af9952',
    'room_polygon': 'e9197207d27a7ef54c8154233a3a10c795b9ac7bd40a8287909e3863cf97d8f1',
    'thermal_rooms': '8596c2b9a0b7af436ce830a9572bdfd25f112cc07ee3cab265d3489668e37f3b',
    'surface_network': 'e59adc96be8926a7fe5cc38dbf19c178c26fe5d926ffc54ecb83cfbf9e2a1bdf',
    'storage_time_discretization': 'cb9e13051be7a201d2bedb251ec22576a3536dce2d5feb2cb842813a6ec253ea',
    'capacity_inventory': '1c58700c66aa88a5ba2d06d2ae72a38d63dc0aeb5a3eec9edd8e2e1a6b281d1e',
}
RUNTIME_DEPENDENCIES = ('epb_building.py', 'penb_hourly.py', 'penb_capacity.py', 'geometry.py',
    'penb_project_adapter.py', 'penb_reference_calculation.py', 'penb_assessment_models.py',
    'models.py', 'source_data.py', 'penb_useful_area_binding.py', 'penb_capacity_acceptance.py',
    'penb_multizone_capacity_acceptance.py')


def _digest(value):
    return area_binding.digest(value)


def dependency_observation():
    folder = Path(__file__).resolve().parent
    values = {n: hashlib.sha256((folder/n).read_bytes()).hexdigest() for n in RUNTIME_DEPENDENCIES}
    from . import epb_building, geometry, penb_multizone_capacity_acceptance

    shared = penb_multizone_capacity_acceptance.dependency_observation()
    observed = {}
    try:
        body = inspect.getsource(epb_building.calculate)
        start = body.index('        for s in z.surfaces:')
        end = body.index('    for p in [*case.partitions,*case.internal_masses]:')
        memory = [line.strip() for line in body.splitlines() if line.strip().startswith(
            ('dt=capacity/', 'rhs_base=dt*', 'previous_state=old;'))]
        operands = dict(useful_area=inspect.getsource(geometry.area),
            room_polygon=inspect.getsource(geometry.room_polygon),
            thermal_rooms=inspect.getsource(geometry.thermal_rooms),
            surface_network=body[start:end], storage_time_discretization='\n'.join(memory))
        observed = {name:hashlib.sha256(value.encode()).hexdigest() for name,value in operands.items()}
        observed['capacity_inventory'] = values['penb_capacity.py']
    except (OSError, TypeError, ValueError):
        pass
    return dict(files=values, reviewed_operands=deepcopy(REVIEWED_OPERANDS), observed_operands=observed,
        shared_capacity_operands=shared,
        reviewed_core_match=observed == REVIEWED_OPERANDS and shared['reviewed_operands_match'],
        dependency_sha256=_digest(values))


def _scope(case):
    reasons = []
    if len(case.zones) != 1:
        reasons.append('exactly_one_zone_required')
    for key in ['partitions', 'internal_masses', 'external_unconditioned', 'air_links', 'thermal_links']:
        if getattr(case, key):
            reasons.append('unsupported_' + key)
    if case.partition_coupling == 'annex_d_previous_surface':
        reasons.append('separate_surface_solver_outside_capacity_scope')
    if case.directed_airflow is not None:
        reasons.append('unsupported_directed_airflow')
    for z in case.zones:
        if z.unconditioned or not (z.heating_capacity_w > 0 or z.cooling_capacity_w > 0):
            reasons.append('conditioned_zone_required')
        if z.ground_source_packages is not None:
            reasons.append('ground_source_package_outside_reviewed_capacity_scope')
        if z.ground is not None:
            from . import penb_ground_acceptance
            if penb_ground_acceptance.case_observation(case)['status']!='verified_component_for_declared_scope':
                reasons.append('ground_capacity_interface_outside_reviewed_scope')
        elif not z.surfaces or any(s.boundary != 'outdoors' for s in z.surfaces):
            reasons.append('ordinary_outdoor_elements_required')
    return reasons


def evaluate(configuration, compiled, reference_result, *, source_document=None):
    """Read current server inputs, not previous flags or caller proof objects.

    The optional Document is supplied by the worker/preview/replay, never by an
    acceptance-override field. Legacy callers without it retain a model mapping
    observation but cannot claim source-bound useful area or final component.
    """
    from .epb_building import Building
    actual = compiled.get('actual')
    reference = reference_result.get('case') if isinstance(reference_result, dict) else None
    area = (area_binding.compiler_observation(source_document, compiled)
        if source_document is not None else area_binding.model_observation(compiled))
    dependencies = dependency_observation()
    standard_reasons = []
    reference_reasons = []
    if not isinstance(actual, Building) or not isinstance(reference, Building):
        standard_reasons.append('typed_actual_and_reference_cases_required')
    else:
        standard_reasons.extend(_scope(actual))
        reference_reasons.extend(_scope(reference))
        if set(configuration.zones) != {z.id for z in actual.zones}:
            standard_reasons.append('configuration_zone_binding_mismatch')
        surfaces = {s.id: s for z in actual.zones for s in z.surfaces}
        if not any(s.kind == 'opaque' for s in surfaces.values()):
            standard_reasons.append('opaque_element_required')
        entries = {e['id']: e for e in compiled.get('envelope', [])}
        if set(surfaces) != set(entries):
            standard_reasons.append('complete_surface_construction_binding_required')
        for ident, s in surfaces.items():
            if s.kind != 'opaque':
                continue
            e = entries.get(ident)
            construction = configuration.constructions.get(e['construction']) if e else None
            if construction is None:
                standard_reasons.append('construction_missing:' + ident)
                continue
            if (construction.capacity_input is not None and
                    construction.capacity_input.method == 'physical_layers_alternative'):
                standard_reasons.append('physical_layer_alternative:' + ident)
            if s.mass_class not in ['I', 'E', 'IE', 'D'] or getattr(s, 'nodal_conductance', None) is not None:
                standard_reasons.append('nonstandard_node_mapping:' + ident)
            if s.capacity_j_m2k != construction.capacity_j_m2k or s.mass_class != construction.mass_class:
                standard_reasons.append('actual_construction_binding_mismatch:' + ident)
        if configuration.reference_capacity_inputs:
            reference_reasons.append('explicit_reference_capacity_override_outside_this_scope')
        purpose = reference_result.get('purpose')
        if purpose not in ['classification', 'requirement'] or (
                reference_result.get('audit', {}).get('parameters', {}).get('purpose') != purpose):
            reference_reasons.append('reference_purpose_binding_mismatch')
        if reference_result.get('thermal_input_sha256') != _digest(reference.model_dump(mode='json')):
            reference_reasons.append('reference_case_identity_mismatch')
        if len(actual.zones) == len(reference.zones) == 1:
            a, r = actual.zones[0], reference.zones[0]
            if a.id != r.id or a.floor_area_m2 != r.floor_area_m2:
                reference_reasons.append('reference_zone_or_useful_area_not_inherited')
            if r.air_furniture_capacity_j_m2k != 165000.:
                reference_reasons.append('reference_internal_aggregate_not165000')
            aa = {s.id: s for s in a.surfaces}
            rr = {s.id: s for s in r.surfaces}
            if set(aa) != set(rr) or any(
                    any(getattr(s, k) != getattr(rr[ident], k) for k in
                        ['area_m2', 'capacity_j_m2k', 'mass_class', 'kind', 'boundary'])
                    for ident, s in aa.items() if ident in rr):
                reference_reasons.append('physical_envelope_capacity_not_inherited')
    if not dependencies['reviewed_core_match']:
        standard_reasons.append('reviewed_numerical_core_changed')
    standard = not standard_reasons
    mapping = bool(standard and not reference_reasons and area['model_compiler_binding_verified'])
    sourced = bool(area['useful_internal_area_source_verified'])
    component = mapping and sourced
    status = ('verified_component_for_declared_scope' if component else
        'method_evidence_missing' if standard_reasons or reference_reasons else 'input_context_missing')
    ground_selected=bool(isinstance(actual,Building) and any(z.ground_hourly_interface is not None for z in actual.zones))
    evidence=deepcopy(METHOD_EVIDENCE)
    if ground_selected:
        evidence['review']='Explicit physical ground alternative: construction capacities inherited separately from the single soil layer; ISO52016 Eq63 internal aggregate unchanged. Actual and each reference rebuild their own ground network.'
    result = dict(method=VERSION, scope='eq63_CR165_inherited_explicit_physical_ground_no_internal_mass' if ground_selected else SCOPE, status=status,
        standard_node_mapping_verified=standard,
        reference_internal_aggregate_mapping_verified=mapping,
        useful_internal_area_source_verified=sourced,
        reference_internal_aggregate_component_verified=component,
        model_compiler_Ause_binding_verified=area['model_compiler_binding_verified'],
        area_binding=area, standard_mapping_reasons=standard_reasons,
        reference_mapping_reasons=reference_reasons,
        dependency_observation=dependencies, method_evidence=evidence,
        actual_physical_input_sha256=_digest(actual.model_dump(mode='json')) if isinstance(actual, Building) else None,
        reference_physical_input_sha256=_digest(reference.model_dump(mode='json')) if isinstance(reference, Building) else None,
        reference_role=reference_result.get('purpose') if isinstance(reference_result, dict) else None,
        configuration_sha256=_digest(configuration.model_dump(mode='json')),
        physical_capacities_or_operator_modified=False,
        reference_effective_capacity_verified=False,
        full_czech_penb_validated=False, can_issue=False)
    result['accepted_scope_sha256'] = _digest(result)
    return result


def reproduce_recorded(recorded, configuration, compiled, reference_result, *, source_document):
    """Recheck mapping and the original compile witness, never reread files.

    Called only after the existing archive manifest/source/runtime guards.
    The result is historical reproduction, not new source authentication.
    """
    expected = dict(recorded)
    if expected.pop('accepted_scope_sha256', None) != _digest(expected):
        raise ValueError('Recorded reference capacity observation digest differs.')
    area_replay = area_binding.reproduce_recorded(recorded['area_binding'], source_document, compiled)
    # evaluate with no Document deliberately does not access source inventory.
    current = evaluate(configuration, compiled, reference_result)
    old_area = recorded['area_binding']
    for key in ['standard_node_mapping_verified', 'standard_mapping_reasons',
            'reference_mapping_reasons', 'dependency_observation', 'method_evidence',
            'actual_physical_input_sha256', 'reference_physical_input_sha256',
            'reference_role', 'configuration_sha256', 'method', 'scope']:
        if current[key] != recorded[key]:
            raise ValueError('Recorded capacity model context differs: ' + key)
    mapping = bool(current['standard_node_mapping_verified'] and
        not current['reference_mapping_reasons'] and old_area['model_compiler_binding_verified'])
    source = bool(old_area['useful_internal_area_source_verified'])
    if (recorded['reference_internal_aggregate_mapping_verified'] != mapping or
            recorded['useful_internal_area_source_verified'] != source or
            recorded['model_compiler_Ause_binding_verified'] != old_area['model_compiler_binding_verified'] or
            recorded['reference_internal_aggregate_component_verified'] != (mapping and source) or
            recorded['physical_capacities_or_operator_modified'] is not False or
            recorded['reference_effective_capacity_verified'] is not False or
            recorded['full_czech_penb_validated'] is not False or recorded['can_issue'] is not False):
        raise ValueError('Recorded capacity acceptance flags do not follow the recorded operands.')
    status = ('verified_component_for_declared_scope' if mapping and source else
        'method_evidence_missing' if current['standard_mapping_reasons'] or
        current['reference_mapping_reasons'] else 'input_context_missing')
    if recorded['status'] != status:
        raise ValueError('Recorded capacity status differs from its scope.')
    return dict(status='historical_capacity_component_witness_reproduced',
        accepted_scope_sha256=recorded['accepted_scope_sha256'], area_witness=area_replay,
        no_new_source_authentication=True, external_certification=False)
