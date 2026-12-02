"""Real source_data.record -> compiler -> selected zoning input criteria.

Synthetic, explicitly registered source bytes test the binding mechanism;
they do not authenticate the condition of a real building. No annual run,
commercial software, standard-node or closed thermal-kernel test is executed.
"""
from copy import deepcopy
import hashlib
import json

import pytest

from backend import penb_zone_delineation as zoning
from backend import penb, source_data, store, zone_editing
from backend.models import Document, Room
from backend.penb_project_adapter import compile_project
from penb_examples import candidate


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)

    def build(*, merged=False, stair=False, mutate=None, omit=(), evidence=True):
        rooms = [Room(id='r1', name='Synthetic room1', height=2.7,
                      polygon=[(0, 0), (5, 0), (5, 4), (0, 4)], floor_boundary='outdoors'),
                 Room(id='r2', name='Synthetic room2', height=2.7,
                      polygon=[(5, 0), (10, 0), (10, 4), (5, 4)], floor_boundary='outdoors')]
        doc = Document(id='zone-delineation-input', name='Synthetic rooms', rooms=rooms)
        if merged:
            from backend.thermal_zoning import source_signature
            doc.zoning = dict(source_signature=source_signature(doc))
            doc = zone_editing.compose(doc, rooms, [dict(id='merged', name='Synthetic homogeneous zone',
                member_ids=['r1', 'r2'], reason='Synthetic adjacent rooms with identical use and technical solution')])
        if stair:
            doc.building = dict(parts=[dict(id='stair1', kind='stair', room_ids=['r1'],
                vertices=[[1, 1, .1], [2, 1, .1], [2, 2, 2.5], [1, 2, 2.5]],
                faces=[[0, 1, 2], [0, 2, 3]])])
        cfg = candidate(doc)
        cfg.zone_coupling = 'uncoupled_iso52016'
        from backend.energy_surfaces import spatial_cells
        cells, owners = spatial_cells(doc)
        records = [zoning.RoomAssignment(room_id=r.id, zone_id=owners[r.id],
            profile_id=cfg.zones[owners[r.id]].profile_id,
            residential=cfg.zones[owners[r.id]].residential, conditioned=r.thermal_role == 'conditioned',
            technical_solution_id='gas-floor-natural-V1',
            services=zoning.service_snapshot(cfg.zones[owners[r.id]]),
            space_role='stairwell' if stair and r.id == 'r1' else 'ordinary').model_dump(mode='json') for r in cells]
        payload = dict(version=1, rooms=records,
            stair_inventory=dict(presence='modeled' if stair else 'none', stair_part_ids=['stair1'] if stair else []),
            stairs=[dict(stair_part_id='stair1', room_ids=['r1'], boundary='conditioned')] if stair else [])
        if mutate:
            mutate(doc, cfg, payload)
        assignments = [dict(zone_id=z.id, profile_id=cfg.zones[z.id].profile_id,
            residential=cfg.zones[z.id].residential, conditioned=z.thermal_role == 'conditioned')
            for z in doc.thermal_zones or doc.rooms]
        zone_input = penb.Input.model_validate(dict(key='zones', status='documented', basis='document',
            value=dict(assignments=assignments, delineation=payload),
            source_refs=[dict(asset_id='plan', page=1)],
            source_note='Synthetic explicit room, use, technical-system and staircase inventory.',
            uncertainty='Synthetic fixtures only; no real building claim.',
            next_action='Compare live source records with actual compiler operands.',
            availability='available'))
        path = tmp_path/'evidence'/doc.id/'plan'/'zones.txt'
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = ('SYNTHETIC building record; source data are explicit, including no omitted staircase.\n'
               + json.dumps(payload, ensure_ascii=False, sort_keys=True)).encode()
        path.write_bytes(raw)
        doc.evidence = [dict(id='plan', filename='zones.txt', kind='document', pages=1,
            sha256=hashlib.sha256(raw).hexdigest())]
        doc = penb.save_inputs(doc, penb.Configuration(revision=doc.revision,
            engine='custom', goal_enabled=True, inputs=[zone_input]))
        prefix = '/penb/inputs/0/value/delineation'
        required = [(f'room-{i}', prefix+f'/rooms/{i}', value, 'elements', [value['zone_id']])
                    for i, value in enumerate(payload['rooms'])]
        if 'stair_inventory' in payload:
            required.append(('inventory', prefix+'/stair_inventory', payload['stair_inventory'], 'whole_building', []))
        required += [(f'stair-{i}', prefix+f'/stairs/{i}', value, 'elements',
                      sorted({owners[r] for r in value['room_ids'] if r in owners}))
                     for i, value in enumerate(payload.get('stairs', []))]
        facts = [dict(id=ident, subject='Synthetic room/zone technical use and stairs',
            property=zoning.PROPERTY, status='documented', value=value, unit=zoning.UNIT,
            scope=scope, element_ids=ids, targets=[target], disposition='use',
            source_refs=[dict(asset_id='plan', page=1, locator='Synthetic explicit record '+ident, method='text')],
            note='Synthetic fixture record explicitly supplies current assignment and its factual technical data.')
            for ident, target, value, scope, ids in required if ident not in omit]
        if evidence and facts:
            doc = source_data.record(doc, source_data.Record(revision=doc.revision, facts=facts,
                pages=[dict(asset_id='plan', page=1, status='extracted', method='text',
                    fact_ids=[f['id'] for f in facts], note='All listed synthetic room and staircase records were reviewed explicitly.')]))
        elif not evidence:
            doc.evidence = []
        compiled = compile_project(doc, cfg)
        return doc, cfg, compiled, path
    return build


def check(data, **kwargs):
    doc, cfg, compiled, _ = data
    return zoning.evaluate(cfg, compiled, source_document=doc, **kwargs)


@pytest.mark.parametrize('merged', [False, True])
def test_source_registered_inputs_bind_current_compiler_and_homogeneous_rooms(make, merged):
    data = make(merged=merged)
    row = check(data)
    assert row['data_binding_verified'] and row['selected_zoning_criteria_verified']
    assert row['source_room_count'] == 2
    assert len(row['source_facts']) == 3
    assert row['requests'] == []
    assert not row['semantic_extraction_certified']
    assert not row['actual_physical_realization_verified']
    assert not row['all_iso52000_merging_verified'] and not row['can_issue']
    assert set(source_data.assess(data[0])['counts'])
    assert all(f['original_transfer_status'] == 'documented_registered' for f in row['source_facts'])
    assert data[0].penb['inputs'][0]['availability'] == 'available'
    assert data[0].penb['input_bindings']['zones'] == penb.binding(data[0], data[0].penb['inputs'][0])


def test_actual_stair_id_mesh_and_whole_inside_boundary_are_bound(make):
    row = check(make(stair=True))
    assert row['data_binding_verified'] and row['selected_zoning_criteria_verified']
    assert row['stairs'][0]['current_geometry_binding_verified']
    assert len(row['source_facts']) == 4


@pytest.mark.parametrize('field,value,reason', [
    ('residential', False, 'heterogeneous_residential_in_zone:merged'),
    ('profile_id', 'Ostat1', 'heterogeneous_profile_id_in_zone:merged'),
    ('technical_solution_id', 'radiators-other-control', 'heterogeneous_technical_solution_id_in_zone:merged')])
def test_mixed_residential_use_or_technical_solution_is_not_averaged(make, field, value, reason):
    def mutate(doc, cfg, payload):
        payload['rooms'][1][field] = value
    row = check(make(merged=True, mutate=mutate))
    assert not row['selected_zoning_criteria_verified']
    assert reason in row['criteria_reasons']
    assert all(r['category'] == 'building_input' for r in row['requests'])
    assert any('Rozdělte' in r['message'] for r in row['requests'])


@pytest.mark.parametrize('mode', ['duplicate', 'missing'])
def test_each_source_room_is_covered_exactly_once(make, mode):
    def mutate(doc, cfg, payload):
        if mode == 'duplicate':
            payload['rooms'].append(deepcopy(payload['rooms'][0]))
        else:
            payload['rooms'].pop()
    row = check(make(mutate=mutate))
    assert not row['selected_zoning_criteria_verified']
    assert not row['data_binding_verified']
    assert 'source_rooms_must_be_covered_exactly_once' in row['criteria_reasons']


def test_registered_wrong_owner_does_not_become_a_real_compiler_mapping(make):
    def mutate(doc, cfg, payload):
        payload['rooms'][0]['zone_id'] = 'r2'
    row = check(make(mutate=mutate))
    assert not row['data_binding_verified']
    assert 'room_zone_owner_mismatch:r1' in row['binding_reasons']


def test_matching_config_metadata_without_source_facts_is_a_building_input_request(make):
    row = check(make(evidence=False))
    assert not row['data_binding_verified']
    assert not row['selected_zoning_criteria_verified']
    assert len([r for r in row['requests'] if r['code'] == 'current_documented_zoning_fact_required']) == 3
    assert all(r['category'] == 'building_input' for r in row['requests'])


@pytest.mark.parametrize('missing', ['room-0', 'inventory'])
def test_partially_sourced_mapping_names_the_specific_missing_record(make, missing):
    row = check(make(omit=[missing]))
    assert not row['data_binding_verified']
    requests = [r for r in row['requests'] if r['code'] == 'current_documented_zoning_fact_required']
    assert len(requests) == 1
    assert requests[0]['target'].endswith('/rooms/0' if missing == 'room-0' else '/stair_inventory')


def test_changed_source_bytes_invalidate_the_fact_even_with_saved_acceptance_flags(make):
    data = make()
    doc, cfg, compiled, path = data
    compiled['selected_zoning_criteria_verified'] = True
    path.write_text('Changed source; previous page review no longer authenticates these bytes.')
    row = check(data)
    assert not row['data_binding_verified']
    assert any(r['code'] == 'current_documented_zoning_fact_required' for r in row['requests'])


def test_stale_current_document_or_configuration_is_rejected(make):
    doc, cfg, compiled, _ = make()
    doc.rooms[0].name = 'Changed after compilation'
    cfg.zones['r1'].mechanical_ventilation = True
    row = zoning.evaluate(cfg, compiled, source_document=doc)
    assert not row['data_binding_verified']
    assert 'compiler_source_document_identity_mismatch' in row['binding_reasons']
    assert 'compiler_configuration_identity_mismatch' in row['binding_reasons']
    assert 'room_services_configuration_mismatch:r1' in row['binding_reasons']


@pytest.mark.parametrize('mutation,reason', [
    ('geometry', 'current_compiler_geometry_identity_mismatch'),
    ('quantity', 'complete_unique_compiler_zone_quantities_required'),
    ('service', 'compiler_service_configuration_mismatch:r1'),
    ('zone', 'compiler_configuration_room_zone_identity_mismatch')])
def test_mutated_compiler_operands_are_checked_without_reusing_audit_booleans(make, mutation, reason):
    doc, cfg, compiled, _ = make()
    compiled['data_binding_verified'] = True
    if mutation == 'geometry':
        compiled['geometry_xml'] += ' '
    elif mutation == 'quantity':
        compiled['quantities'].append(deepcopy(compiled['quantities'][0]))
    elif mutation == 'service':
        compiled['services']['zones']['r1']['profile_id'] = 'wrong-profile'
    else:
        compiled['actual'].zones.pop()
    row = zoning.evaluate(cfg, compiled, source_document=doc)
    assert not row['data_binding_verified']
    assert reason in row['binding_reasons']


def test_factual_types_do_not_accept_approval_or_bool_coercion(make):
    def mutate(doc, cfg, payload):
        payload['rooms'][0]['residential'] = 'yes'
        payload['approved'] = True
    row = check(make(mutate=mutate))
    assert not row['data_binding_verified']
    assert any(r['code'] == 'zoning_payload_required' for r in row['requests'])


@pytest.mark.parametrize('mutation,reason', [
    ('inventory', 'complete_actual_stair_geometry_inventory_required'),
    ('bounds', 'actual_stair_mesh_outside_declared_whole_cells'),
    ('faces', 'actual_stair_mesh_required'),
    ('scope', 'whole_staircase_must_be_outside_conditioned_boundary'),
    ('cells', 'source_stairwell_cells_required')])
def test_stair_claims_need_actual_inventory_geometry_and_whole_boundary(make, mutation, reason):
    def mutate(doc, cfg, payload):
        if mutation == 'inventory':
            payload['stair_inventory'] = dict(presence='none', stair_part_ids=[])
            payload['stairs'] = []
            payload['rooms'][0]['space_role'] = 'ordinary'
        elif mutation == 'bounds':
            doc.building['parts'][0]['vertices'][0][0] = -1
        elif mutation == 'faces':
            doc.building['parts'][0]['faces'] = [[0, 1, 99]]
        elif mutation == 'scope':
            payload['stairs'][0]['boundary'] = 'unconditioned'
        else:
            payload['rooms'][0]['space_role'] = 'ordinary'
    row = check(make(stair=True, mutate=mutate))
    assert not row['selected_zoning_criteria_verified']
    assert any(reason in value for value in row['criteria_reasons'])


def test_missing_stair_inventory_is_requested_without_name_inference(make):
    def mutate(doc, cfg, payload):
        doc.rooms[0].name = 'Schodiště podle názvu není důkaz'
        payload.pop('stair_inventory')
    row = check(make(mutate=mutate))
    assert not row['selected_zoning_criteria_verified']
    assert any(r['code'] == 'zoning_payload_required' for r in row['requests'])


def test_conservative_stair_volume_does_not_ignore_vertical_gaps():
    lower = Room(id='lo', name='Lower stairwell', polygon=[(0, 0), (3, 0), (3, 3), (0, 3)], height=2)
    upper = lower.model_copy(update=dict(id='hi', elevation=3))
    doc = Document(id='gap', name='Explicit staircase gap', rooms=[lower, upper])
    vertices = [[1, 1, .1], [2, 1, .1], [2, 2, 4.9], [1, 2, 4.9]]
    assert not zoning._stair_prism_contained(doc, vertices, [lower, upper])
    upper.elevation = 2
    vertices[-1][2] = vertices[-2][2] = 3.9
    assert zoning._stair_prism_contained(doc, vertices, [lower, upper])


def test_conservative_stair_volume_uses_only_applicable_existing_roof_geometry():
    r = Room(id='roof-room', name='Roof stairwell', polygon=[(0, 0), (4, 0), (4, 3), (0, 3)], height=3)
    profile = dict(source_room_id='roof-room', axis=[1, 0], center=2,
                   ridge_z=3, slope=.2, ceiling_z=3)
    doc = Document(id='roof', name='Source-bound roof extent', rooms=[r], thermal_roof=profile)
    vertices = [[1, 1, .1], [2, 1, .1], [2, 2, 2.5], [1, 2, 2.5]]
    assert zoning._stair_prism_contained(doc, vertices, [r])
    vertices[-1][2] = vertices[-2][2] = 2.9
    assert not zoning._stair_prism_contained(doc, vertices, [r])
    doc.thermal_roof['source_room_id'] = 'different-floor'
    assert zoning._stair_prism_contained(doc, vertices, [r])


def test_selected_czech_default_route_is_a_scoped_input_bound_choice(make):
    from backend import penb_multizone_reporting

    doc, cfg, compiled, _ = make()
    row = penb_multizone_reporting.observe(cfg, compiled, source_document=doc)
    assert row['selected_czech_default_route_verified']
    assert not row['national_method_selection_verified']
    assert not row['normative_zone_delineation_verified']
    cfg.zone_coupling = 'simultaneous_research'
    assert not penb_multizone_reporting.observe(cfg, compiled, source_document=doc)['selected_czech_default_route_verified']


def test_contract_names_real_metadata_targets_and_no_approval_switch():
    row = zoning.contract()
    assert row['input_key'] == 'zones'
    assert row['facts']['property'] == 'penb.zone_delineation'
    assert not row['public_approval_override']
    assert not row['annual_solve']
    assert 'technical_solution_id' in row['schema']['$defs']['RoomAssignment']['properties']
