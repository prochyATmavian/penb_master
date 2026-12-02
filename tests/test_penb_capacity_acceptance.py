"""Candidate tests: run only AFTER applying candidate + integration patches.

No annual solve or vendor oracle is needed. Real temporary registered bytes,
source_data.record, compiler operands and two reference purposes are used.
Synthetic source facts test binding; they do not certify a real building.
"""
from copy import deepcopy
import hashlib

import pytest

from backend import penb_capacity_acceptance as acceptance
from backend import penb_useful_area_binding as binding
from backend import penb_reference_calculation as refs
from backend import source_data, store, thermal_zoning
from backend.epb_building import Partition
from backend.models import Document, Room
from backend.penb_capacity import Capacity
from backend.penb_project_adapter import compile_project
from penb_examples import candidate


BASIS = dict(title='Synthetic explicit capacity fixture', edition='2026-10-26',
    sha256='a'*64, locator='Hand declared test operands; no vendor expectation')
FLAGS = ['standard_node_mapping_verified', 'reference_internal_aggregate_mapping_verified',
    'useful_internal_area_source_verified', 'reference_internal_aggregate_component_verified']


@pytest.fixture
def build(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)

    def make(*, thermal=False, holes=False, fields=('polygon', 'holes'), property_override=None):
        room = Room(id='z', name='Useful internal room', height=2.7,
            polygon=[(0, 0), (10, 0), (10, 6), (0, 6)],
            holes=[[(1, 1), (1, 2), (2, 2), (2, 1)]] if holes else [],
            floor_boundary='outdoors')
        doc = Document(id='capacity-binding-fixture', name='Synthetic useful area',
            rooms=[room])
        if thermal:
            # Generate derived zones through the real zoning machinery while
            # preserving its original source room and current source_signature.
            doc.reconstruction = dict(roomplan_report=dict(source_surfaces=[],
                interior_features=[], issues=[], scans=[]))
            doc = Document.model_validate(thermal_zoning.preview(doc,
                infer_doorways=False)['preview_document'])
            room = doc.thermal_zones[0]
            room.floor_boundary = 'outdoors'
        source_file = tmp_path/'evidence'/doc.id/'plan'/'useful.txt'
        source_file.parent.mkdir(parents=True, exist_ok=True)
        raw = b'SYNTHETIC: useful internal floor polygon in metres; all holes explicitly listed.\n'
        source_file.write_bytes(raw)
        doc.evidence = [dict(id='plan', filename='useful.txt', pages=1,
            kind='document', sha256=hashlib.sha256(raw).hexdigest())]
        container = 'thermal_zones' if thermal else 'rooms'
        values = room.model_dump(mode='json')
        facts = [dict(id='useful-'+field, subject='Useful internal room z',
            property=property_override or dict(polygon=binding.POLYGON_PROPERTY,
                holes=binding.HOLES_PROPERTY)[field], status='documented',
            value=values[field], unit='m', scope='elements', element_ids=[room.id],
            targets=[f'/{container}/0/{field}'], disposition='use',
            source_refs=[dict(asset_id='plan', page=1,
                locator='Synthetic explicit useful outline and holes, '+field, method='text')],
            note='Synthetic source binding fixture only; no real building interpretation.') for field in fields]
        doc = source_data.record(doc, source_data.Record(revision=doc.revision,
            facts=facts, pages=[dict(asset_id='plan', page=1, status='extracted',
                method='text', fact_ids=[f['id'] for f in facts],
                note='All synthetic useful outline coordinates and holes explicitly reviewed.')]))
        if thermal:
            assert thermal_zoning.current(doc)
        cfg = candidate(doc)
        cfg.energy_reference_area_m2 = 90.  # deliberately distinct from Ause
        compiled = compile_project(doc, cfg)
        reference = refs.build_references(compiled, cfg,
            requirement_regime='existing_or_changed')
        return doc, cfg, compiled, reference, source_file
    return make


def check(data, purpose='classification', *, document=True):
    doc, cfg, compiled, reference, _ = data
    return acceptance.evaluate(cfg, compiled, reference[purpose],
        source_document=doc if document else None)


@pytest.mark.parametrize('purpose', ['classification', 'requirement'])
def test_four_distinct_flags_can_be_true_for_fresh_bound_case_without_global_promotion(build, purpose):
    data = build()
    row = check(data, purpose)
    assert all(row[key] is True for key in FLAGS)
    assert row['status'] == 'verified_component_for_declared_scope'
    assert row['model_compiler_Ause_binding_verified']
    assert row['area_binding']['compiler_source_document_identity_verified']
    assert row['area_binding']['zones'][0]['ause_m2'] == 60.
    assert data[2]['energy_reference_area_m2'] == 90.
    reference_zone = data[3][purpose]['case'].zones[0]
    assert reference_zone.floor_area_m2 == 60.
    assert reference_zone.air_furniture_capacity_j_m2k*reference_zone.floor_area_m2 == 9_900_000.
    assert not row['reference_effective_capacity_verified']
    assert not row['full_czech_penb_validated'] and not row['can_issue']
    assert not row['physical_capacities_or_operator_modified']


def test_positive_holes_are_subtracted_and_their_exact_source_fact_is_required(build):
    data = build(holes=True)
    row = check(data)
    assert row['reference_internal_aggregate_component_verified']
    assert row['area_binding']['zones'][0]['ause_m2'] == 59.
    assert len(row['area_binding']['zones'][0]['source_facts']) == 2


def test_thermal_zone_pointer_is_used_instead_of_room_pointer(build):
    row = check(build(thermal=True))
    assert row['reference_internal_aggregate_component_verified']
    assert {f['pointer'] for f in row['area_binding']['zones'][0]['source_facts']} == {
        '/thermal_zones/0/polygon', '/thermal_zones/0/holes'}


def test_legacy_no_document_call_keeps_mapping_but_cannot_use_cached_source_booleans(build):
    data = build()
    data[2]['useful_internal_area_source_verified'] = True
    data[2]['reference_effective_capacity_verified'] = True
    row = check(data, document=False)
    assert row['standard_node_mapping_verified']
    assert row['reference_internal_aggregate_mapping_verified']
    assert not row['useful_internal_area_source_verified']
    assert not row['reference_internal_aggregate_component_verified']
    assert row['status'] == 'input_context_missing'
    from backend.penb_assessment_calc import verification_gaps
    gaps = verification_gaps(data[1], data[2], reference_capacity_acceptance={'classification': row})
    missing = next(g for g in gaps if g['id'] == 'reference_internal_aggregate_classification')
    assert missing['scope'] == 'building_input'
    assert missing['responsibility'] == 'source_geometry_binding'
    assert 'půdorys' in missing['proposed_resolution']


@pytest.mark.parametrize('kwargs', [dict(fields=('polygon',)),
    dict(property_override='energy_reference_area')])
def test_incomplete_holes_or_EVP_semantics_never_certify_useful_area(build, kwargs):
    row = check(build(**kwargs))
    assert row['reference_internal_aggregate_mapping_verified']
    assert not row['useful_internal_area_source_verified']
    assert not row['reference_internal_aggregate_component_verified']


def test_same_Ause_same_zone_but_different_polygon_document_cannot_bind_old_compiler(build):
    data = build()
    doc = data[0].model_copy(deep=True)
    doc.rooms[0].polygon = [(x+100, y+100) for x, y in doc.rooms[0].polygon]
    row = acceptance.evaluate(data[1], data[2], data[3]['classification'], source_document=doc)
    assert not row['model_compiler_Ause_binding_verified']
    assert not row['useful_internal_area_source_verified']
    assert not row['reference_internal_aggregate_component_verified']
    assert 'compiler_source_document_identity_missing_or_mismatch' in row['area_binding']['zones'][0]['reasons']


def test_new_revision_or_missing_compiler_identity_fails_source_binding(build):
    data = build()
    doc = data[0].model_copy(deep=True)
    doc.revision += 1
    assert not acceptance.evaluate(data[1], data[2], data[3]['classification'],
        source_document=doc)['useful_internal_area_source_verified']
    data[2].pop('source_document_identity')
    assert not check(data)['useful_internal_area_source_verified']


def test_same_area_drift_is_still_detected_after_recompile_if_source_fact_was_not_updated(build):
    data = build()
    doc = data[0].model_copy(deep=True)
    doc.rooms[0].polygon = [(x+1, y) for x, y in doc.rooms[0].polygon]
    # preflight already refuses the unapplied documented source; do not hide
    # that by recalculating a new area-only acceptance marker.
    with pytest.raises(ValueError, match='Přenos podkladů'):
        compile_project(doc, data[1])


def test_changed_source_bytes_fail_fresh_inventory_but_historical_replay_opens_no_file(build, monkeypatch):
    data = build()
    doc, cfg, compiled, reference, source_file = data
    before = check(data)
    source_file.write_bytes(b'CHANGED source after the recorded compile event.\n')
    fresh = binding.observe(doc, compiled)
    assert not fresh['useful_internal_area_source_verified']
    def forbidden(*args, **kwargs):
        raise AssertionError('Historical witness reproduction must not reopen arbitrary source files.')
    monkeypatch.setattr(source_data, 'inventory', forbidden)
    replay = acceptance.reproduce_recorded(before, cfg, compiled,
        reference['classification'], source_document=doc)
    assert replay['no_new_source_authentication']
    assert not replay['area_witness']['source_files_reread']
    assert not replay['external_certification']
    assert check(data) == before  # same compile event, not a new source read


def test_source_witness_is_generated_only_by_compile_and_missing_witness_is_not_recreated(build, monkeypatch):
    data = build()
    data[2].pop('useful_internal_area_binding')
    monkeypatch.setattr(source_data, 'inventory', lambda *_: pytest.fail('No implicit new source read'))
    row = check(data)
    assert row['reference_internal_aggregate_mapping_verified']
    assert not row['reference_internal_aggregate_component_verified']


def test_model_area_inconsistency_cannot_be_overridden_by_verified_flags(build):
    data = build()
    data[2]['quantities'][0]['area_m2'] += 1
    data[2]['useful_internal_area_source_verified'] = True
    row = check(data)
    assert not row['reference_internal_aggregate_mapping_verified']
    assert not row['reference_internal_aggregate_component_verified']


@pytest.mark.parametrize('change', ['air_capacity', 'force_I', 'reference_digest'])
def test_reference_capacity_must_be_exactly_CR165_and_physical_envelope_inherited(build, change):
    data = build()
    row = data[3]['classification']
    if change == 'air_capacity':
        row['case'].zones[0].air_furniture_capacity_j_m2k = 10000.
    elif change == 'force_I':
        next(s for s in row['case'].zones[0].surfaces if s.kind == 'opaque').mass_class = 'I'
    if change != 'reference_digest':
        row['thermal_input_sha256'] = binding.digest(row['case'].model_dump(mode='json'))
    else:
        row['thermal_input_sha256'] = 'f'*64
    result = check(data)
    assert not result['reference_internal_aggregate_mapping_verified']
    assert not result['reference_internal_aggregate_component_verified']


def test_explicit_reference_override_is_a_separate_method_even_if_value_equals_actual(build):
    data = build()
    data[1].reference_capacity_inputs = {'wall': Capacity(method='iso52016_b14',
        mass_class='D', capacity_class='medium', source_basis=BASIS)}
    row = check(data)
    assert 'explicit_reference_capacity_override_outside_this_scope' in row['reference_mapping_reasons']
    assert not row['reference_internal_aggregate_component_verified']


def test_physical_layer_alternative_is_not_silently_promoted_as_standard_mapping(build):
    data = build()
    cap = Capacity(method='physical_layers_alternative', mass_class='D', source_basis=BASIS,
        layers=[dict(id='L', thickness_m=.1, density_kg_m3=1000., specific_heat_j_kgk=1800., basis=BASIS)])
    data[1].constructions['wall'] = data[1].constructions['wall'].model_copy(update={'capacity_input':cap})
    row = check(data)
    assert any(r.startswith('physical_layer_alternative:') for r in row['standard_mapping_reasons'])
    assert not row['standard_node_mapping_verified']


@pytest.mark.parametrize('feature', ['ground', 'internal_mass', 'two_zones'])
def test_unsupported_geometry_never_inherits_bounded_component(build, feature):
    data = build()
    actual = data[2]['actual']
    if feature == 'ground':
        actual.zones[0].surfaces[0].boundary = 'ground'
    elif feature == 'internal_mass':
        actual.internal_masses = [Partition(id='m', zone_a='z', zone_b='z',
            area_m2=10, resistance_m2k_w=1, capacity_j_m2k=100000, mass_class='D',
            hci_a_w_m2k=2.5, hri_a_w_m2k=5.13, hci_b_w_m2k=2.5, hri_b_w_m2k=5.13,
            source_basis=BASIS)]
    else:
        second = actual.zones[0].model_copy(deep=True)
        second.id = 'another'
        actual.zones.append(second)
    row = check(data)
    assert not row['reference_internal_aggregate_component_verified']
    assert row['standard_mapping_reasons']


def test_changed_review_pinned_core_cannot_self_approve(build, monkeypatch):
    data = build()
    observed = acceptance.dependency_observation()
    observed['reviewed_core_match'] = False
    monkeypatch.setattr(acceptance, 'dependency_observation', lambda: observed)
    row = check(data)
    assert 'reviewed_numerical_core_changed' in row['standard_mapping_reasons']
    assert not row['standard_node_mapping_verified']
    assert not row['reference_internal_aggregate_component_verified']


def test_output_mutation_cannot_modify_document_compiler_witness_or_method_evidence(build):
    data = build()
    before = [binding.digest(data[0].model_dump(mode='json')),
        binding.digest(data[1].model_dump(mode='json')),
        binding.digest(data[2]['actual'].model_dump(mode='json')),
        binding.digest(data[2]['useful_internal_area_binding']),
        binding.digest(data[3]['classification']['case'].model_dump(mode='json'))]
    row = check(data)
    row['method_evidence']['reference_operand']['value_j_m2k'] = 1
    row['area_binding']['source_witness']['facts'][0]['value'] = []
    after = [binding.digest(data[0].model_dump(mode='json')),
        binding.digest(data[1].model_dump(mode='json')),
        binding.digest(data[2]['actual'].model_dump(mode='json')),
        binding.digest(data[2]['useful_internal_area_binding']),
        binding.digest(data[3]['classification']['case'].model_dump(mode='json'))]
    assert before == after
    assert acceptance.METHOD_EVIDENCE['reference_operand']['value_j_m2k'] == 165000.


def test_replay_rejects_promoted_flags_even_when_observation_digest_is_recomputed(build):
    data = build(fields=('polygon',))
    row = check(data)
    assert not row['reference_internal_aggregate_component_verified']
    row['reference_internal_aggregate_component_verified'] = True
    row['useful_internal_area_source_verified'] = True
    row['accepted_scope_sha256'] = binding.digest({k:v for k,v in row.items() if k!='accepted_scope_sha256'})
    with pytest.raises(ValueError, match='flags'):
        acceptance.reproduce_recorded(row, data[1], data[2],
            data[3]['classification'], source_document=data[0])


def test_replay_rejects_changed_source_document_and_config_without_source_reads(build, monkeypatch):
    data = build()
    row = check(data)
    monkeypatch.setattr(source_data, 'inventory', lambda *_: pytest.fail('Replay source read'))
    doc = data[0].model_copy(deep=True)
    doc.revision += 1
    with pytest.raises(ValueError, match='source document'):
        acceptance.reproduce_recorded(row, data[1], data[2],
            data[3]['classification'], source_document=doc)
    cfg = data[1].model_copy(deep=True)
    cfg.energy_reference_area_m2 += 1
    with pytest.raises(ValueError, match='configuration_sha256'):
        acceptance.reproduce_recorded(row, cfg, data[2],
            data[3]['classification'], source_document=data[0])


def test_reference_capacity_produces_independent_hourly_air_recurrence(build):
    from backend import epb_building
    from test_epb_building import analytic_case

    _, _, _, references, _ = build()
    ref = references['classification']['case'].zones[0]
    raw = analytic_case().model_dump(mode='json')
    raw['zones'] = raw['zones'][:1]
    raw['partitions'] = []
    zone = raw['zones'][0]
    zone.update(floor_area_m2=ref.floor_area_m2,
        air_furniture_capacity_j_m2k=ref.air_furniture_capacity_j_m2k,
        surfaces=[dict(id='window', kind='window', boundary='outdoors', area_m2=10.,
            resistance_m2k_w=2., capacity_j_m2k=0., mass_class='D',
            solar_absorptance=0., window_solar_transmittance=0., solar_plane='dummy',
            hci_w_m2k=2.5, hri_w_m2k=5.13, hce_w_m2k=4., hre_w_m2k=1., sky_view=0.)])
    for index, hour in enumerate(zone['hours']):
        hour.update(temperature_c=10. if index % 2 else 15.,
            heating_setpoint_c=5., cooling_setpoint_c=35.)
    result = epb_building.calculate(epb_building.Building.model_validate(raw),include_hourly=True)
    # Single massless surface: long-wave exchange with itself cancels.
    conductance = 10. + 10. / (1/2.5 + 2. + 1/5.)
    capacity_wh_k = 60. * 165000. / 3600.
    temperature = 20.
    expected = []
    for index, hour in enumerate(zone['hours']):
        temperature = (capacity_wh_k*temperature + conductance*hour['temperature_c']) / (
            capacity_wh_k + conductance)
        if index >= 744:
            expected.append(temperature)
    assert [row['zones']['Z1']['air_temperature_c'] for row in result['hourly']] == pytest.approx(expected,abs=1e-9)
    assert result['annual_heating_need_kwh'] == result['annual_cooling_need_kwh'] == 0.


def test_operand_pin_detects_a_replacement_without_rewriting_provenance(monkeypatch):
    from backend import geometry

    original = geometry.area

    def replacement(room):
        return original(room)

    assert acceptance.dependency_observation()['reviewed_core_match']
    monkeypatch.setattr(geometry,'area',replacement)
    observed = acceptance.dependency_observation()
    assert observed['observed_operands']['useful_area'] != observed['reviewed_operands']['useful_area']
    assert not observed['reviewed_core_match']
