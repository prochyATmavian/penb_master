"""EVP binding tests use genuine source_data file/page reconciliation, no solve."""
from copy import deepcopy
import hashlib
import json

import pytest

from backend import penb_reference_area_binding as binding
from backend import source_data, store
from backend.models import Document, Room
from backend.penb_document import DocumentData
from backend.penb_project_adapter import compile_project
from penb_examples import candidate


BASIS = dict(title='Explicit synthetic external-area source', edition='2026-10-26',
    sha256='b'*64, locator='Source drawing exterior dimensions and conditioned scope')
RAW = b'SYNTHETIC source: one conditioned outer energy-reference area is100m2; internal useful area80m2.\n'


@pytest.fixture(scope='module')
def original_case(tmp_path_factory):
    folder = tmp_path_factory.mktemp('EVP-binding')
    patch = pytest.MonkeyPatch(); patch.setattr(store, 'DATA', folder)
    doc = Document(id='external-area-source-fixture', name='SYNTHETIC sourced EVP',
        rooms=[Room(id='z', name='Conditioned room', height=2.7,
            polygon=[(0,0),(10,0),(10,8),(0,8)], floor_boundary='outdoors')])
    source = folder/'evidence'/doc.id/'plan'/'external-area.txt'
    source.parent.mkdir(parents=True); source.write_bytes(RAW)
    doc.evidence = [dict(id='plan', filename='external-area.txt', pages=1,
        kind='document', sha256=hashlib.sha256(RAW).hexdigest())]
    doc.penb = dict(inputs=[dict(key='reference_area', status='documented',
        value=dict(value_m2=100., method='Source outer dimensions; separate from useful area',
            calculation=dict(energy_reference_area_m2=100.)), basis='document',
        source_refs=[dict(asset_id='plan', page=1)],
        source_note='Explicit synthetic exterior-dimension source, not area inferred from a scan.',
        uncertainty='Synthetic source binding only, no real building claim.',
        next_action='Verify against the actual source and current compiler.', availability='available')])
    fact = dict(id='external-area', subject='One conditioned external envelope scope',
        property=binding.PROPERTY, status='documented', value=100., unit='m2',
        scope='whole_building', element_ids=[], targets=['/penb/inputs/0/value/value_m2'],
        disposition='use', source_refs=[dict(asset_id='plan', page=1,
            locator='Explicit external area100m2 in source, distinct from internal80m2', method='text')],
        note='Outer dimension convention explicitly stated; this is not useful internal area.')
    doc = source_data.record(doc, source_data.Record(revision=doc.revision,
        facts=[fact], pages=[dict(asset_id='plan', page=1, status='extracted', method='text',
            fact_ids=['external-area'], note='External-area value, scope and source convention checked.')]))
    cfg = candidate(doc); cfg.energy_reference_area_m2 = 100.
    cfg.document_data = DocumentData(source_basis=BASIS, municipality='SYNTHETIC',
        municipality_part='', street='', house_number='TEST', cadastral_territory='TEST',
        parcel_numbers=['TEST'], predominant_use='Residential', construction_period='Synthetic',
        building_heritage_protected=False, territory_heritage_protected=False,
        building_description='Synthetic one-zone source-bound area test fixture only.',
        external_conditioned_volume_m3=270., zone_reference_areas_m2={'z':100.},
        part_of_project_documentation=False)
    compiled = compile_project(doc, cfg)
    yield doc, cfg, compiled, source
    patch.undo()


@pytest.fixture
def case(original_case):
    original_case[3].write_bytes(RAW)
    return deepcopy(original_case)


def observe(case):
    return binding.observe(case[0], case[2], case[1])


def update_compile_identity(case):
    # The geometry is unchanged by source-metadata-only test variations.
    # This emulates the compiler recording its new typed source snapshot;
    # no client approval bool is an input to observe().
    case[2]['source_document_identity'] = binding.document_identity(case[0])


def test_distinct_EVP_and_Ause_bind_actual_registered_source(case):
    assessment = source_data.assess(case[0], include_inventory=True)
    fact = assessment['facts'][0]
    assert fact['transfer_status'] == 'documented_registered'
    row = observe(case)
    assert row['energy_reference_area_verified'], row
    assert row['model_compiler_binding_verified']
    assert row['energy_reference_area_source_verified']
    assert row['energy_reference_area_m2'] == 100.
    assert row['useful_internal_area_m2'] == 80.
    assert row['source_facts'][0]['original_transfer_status'] == 'documented_registered'
    assert row['source_facts'][0]['compiler_consumed_by_model'] is True
    assert row['source_facts'][0]['source_refs'][0]['sha256'] == hashlib.sha256(RAW).hexdigest()
    assert row['status'] == 'verified_component_for_declared_scope'
    assert not row['can_issue'] and not row['semantic_extraction_certified']
    assert not row['global_input_completeness_accepted']
    payload = dict(row); payload.pop('observation_sha256')
    assert binding.digest(payload) == row['observation_sha256']
    # The source registry is deliberately not promoted globally.
    assert source_data.assess(case[0])['facts'][0]['transfer_status'] == 'documented_registered'


def test_arbitrary_cached_approval_bool_does_not_create_a_source(case):
    case[0].source_data = None
    case[2]['energy_reference_area_verified'] = True
    case[2]['source_review_accepted'] = True
    update_compile_identity(case)
    row = observe(case)
    assert not row['energy_reference_area_verified']
    assert 'current_documented_external_EVP_fact_missing_or_unreviewed' in row['reasons']


@pytest.mark.parametrize('field', ['compiled', 'configuration', 'zone_assignment', 'metadata', 'calculation'])
def test_every_actual_EVP_operand_is_bound_separately(case, field):
    if field == 'compiled': case[2]['energy_reference_area_m2'] = 80.
    elif field == 'configuration': case[1].energy_reference_area_m2 = 80.
    elif field == 'zone_assignment': case[1].document_data.zone_reference_areas_m2['z'] = 80.
    elif field == 'metadata':
        case[0].penb['inputs'][0]['value']['value_m2'] = 80.
        update_compile_identity(case)
    else:
        case[0].penb['inputs'][0]['value']['calculation']['energy_reference_area_m2'] = 80.
        update_compile_identity(case)
    assert not observe(case)['energy_reference_area_verified']


@pytest.mark.parametrize('field,value', [('property','useful_internal_floor_area_m2'),
    ('unit','m'), ('scope','elements'), ('element_ids',['z']),
    ('targets',['/penb/inputs/0/value/calculation/energy_reference_area_m2']),
    ('status','estimated'), ('disposition','defer')])
def test_only_exact_external_area_semantics_and_pointer_are_consumed(case, field, value):
    case[0].source_data['facts'][0][field] = value
    update_compile_identity(case)
    assert not observe(case)['energy_reference_area_source_verified']


def test_same_EVP_but_different_document_revision_cannot_reuse_compilation(case):
    case[0].revision += 1
    row = observe(case)
    assert not row['compiler_source_document_identity_verified']
    assert not row['energy_reference_area_verified']


def test_same_Ause_changed_polygon_also_breaks_compiler_geometry_binding(case):
    case[0].rooms[0].polygon = [(x+1,y) for x,y in case[0].rooms[0].polygon]
    row = observe(case)
    assert not row['energy_reference_area_verified']
    assert 'compiler_source_document_identity_missing_or_mismatch' in row['binding_reasons']


@pytest.mark.parametrize('field,value', [('schema_valid',False), ('enclosure',{'closed':False}),
    ('space_map',{}), ('zone_quantities',[])])
def test_invalid_or_incomplete_geometry_cannot_certify_EVP(case, field, value):
    case[2]['geometry_audit'][field] = value
    assert not observe(case)['energy_reference_area_verified']


def test_unconditioned_zone_and_missing_document_data_fail_scope(case):
    case[2]['actual'].zones[0].unconditioned = True
    assert not observe(case)['energy_reference_area_verified']
    case[2]['actual'].zones[0].unconditioned = False
    case[1].document_data = None
    assert not observe(case)['energy_reference_area_verified']


def test_two_zones_outside_first_supported_scope(case):
    second = case[2]['actual'].zones[0].model_copy(update=dict(id='other'))
    case[2]['actual'].zones.append(second)
    assert not observe(case)['energy_reference_area_verified']


@pytest.mark.parametrize('status', ['derived','unknown','conflict'])
def test_unsourced_meta_status_is_not_silently_accepted(case, status):
    case[0].penb['inputs'][0]['status'] = status
    if status == 'unknown':case[0].penb['inputs'][0]['value'] = None
    update_compile_identity(case)
    assert not observe(case)['energy_reference_area_verified']


def test_missing_or_different_page_review_fails_even_with_matching_value(case):
    case[0].source_data['pages'] = []
    update_compile_identity(case)
    assert not observe(case)['energy_reference_area_verified']


def test_changed_registered_file_bytes_fail_fresh_authentication_but_not_historical_replay(case, monkeypatch):
    doc, cfg, compiled, source = case
    recorded = observe(case)
    source.write_bytes(b'CHANGED external area source after compilation.\n')
    assert not observe(case)['energy_reference_area_verified']
    def forbidden(*args, **kwargs):
        raise AssertionError('Historical replay must not reopen source files.')
    monkeypatch.setattr(source_data, 'inventory', forbidden)
    replay = binding.reproduce_recorded(recorded, doc, compiled, cfg)
    assert replay['no_new_source_authentication']
    assert not replay['source_files_reread']


def test_recorded_flag_tampering_even_with_rehashed_payload_is_rejected(case):
    row = observe(case)
    row['energy_reference_area_source_verified'] = False
    payload = dict(row); payload.pop('observation_sha256')
    row['observation_sha256'] = binding.digest(payload)
    with pytest.raises(ValueError, match='cannot be reproduced'):
        binding.reproduce_recorded(row, case[0], case[2], case[1])


def test_recorded_context_cannot_be_reused_for_other_area_configuration(case):
    row = observe(case)
    case[1].document_data.zone_reference_areas_m2['z'] = 110.
    with pytest.raises(ValueError, match='cannot be reproduced'):
        binding.reproduce_recorded(row, case[0], case[2], case[1])


def test_missing_typed_document_is_explicit_context_gap(case):
    row = binding.observe(None, case[2], case[1])
    assert row['status'] == 'input_context_missing'
    assert not row['energy_reference_area_verified']


def test_no_nested_calculation_is_required_when_direct_EVP_source_is_complete(case):
    del case[0].penb['inputs'][0]['value']['calculation']
    update_compile_identity(case)
    assert observe(case)['energy_reference_area_verified']


def test_normative_meta_record_still_needs_documented_external_area_fact(case):
    case[0].penb['inputs'][0]['status'] = 'normative'
    case[0].penb['inputs'][0]['basis'] = 'norm'
    update_compile_identity(case)
    assert observe(case)['energy_reference_area_verified']
