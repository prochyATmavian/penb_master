"""Independent scalar/diagonal and mutation proofs; no annual/vendor solve."""
from copy import deepcopy
import hashlib

import numpy as np
import pytest

from backend import epb_building as building
from backend import penb_multizone_capacity_acceptance as acceptance
from backend import penb_reference_calculation as references
from backend import penb_useful_area_binding as area_binding
from backend import penb_zone_coupling as coupling
from backend import source_data, store
from backend.models import Document, Room
from backend.penb_capacity import Capacity
from backend.penb_project_adapter import compile_project
from penb_examples import candidate
from test_epb_building import analytic_case, BASIS


def add_internal_mass(case):
    raw = case.model_dump(mode='json')
    mass = deepcopy(raw['partitions'][0])
    mass.update(id='one-two-faced-internal-wall',zone_a='Z1',zone_b='Z1',
        area_m2=4.,capacity_j_m2k=200000.,mass_class='IE')
    raw['internal_masses'] = [mass]
    return building.Building.model_validate(raw)


@pytest.mark.parametrize('mode',['simultaneous_research','annex_d_iterated','uncoupled_iso52016'])
@pytest.mark.parametrize('cls,full,halves',[
    ('I',[0,0,0,0,1200000],[[0,0,0,0,0],[0,0,0,0,1200000]]),
    ('E',[1200000,0,0,0,0],[[0,0,0,0,1200000],[0,0,0,0,0]]),
    ('IE',[600000,0,0,0,600000],[[0,0,0,0,600000],[0,0,0,0,600000]]),
    ('D',[150000,300000,300000,300000,150000],[[75000,150000,150000,150000,75000]]*2),
    ('M',[0,0,1200000,0,0],[[600000,0,0,0,0],[600000,0,0,0,0]])])
def test_independent_physical_diagonals_and_one_copy_per_wall(mode,cls,full,halves):
    case = analytic_case(wall_capacity=120000.)
    case.partition_coupling = mode
    case.partitions[0].mass_class = cls
    case = add_internal_mass(case)
    prepared, _ = coupling.prepare(case)
    result = acceptance.inspect_case_capacity(case,prepared)
    assert result['physical_capacity_conserved']
    assert result['partition_capacity_mapping_verified']
    assert result['internal_mass_counted_once']
    assert result['nodal_capacity_mapping_verified']
    # 2*20*10k air/furniture + 10*120k wall + 4*200k internal wall.
    assert result['source_physical_capacity_j_k'] == 2400000.
    assert result['prepared_physical_capacity_j_k'] == 2400000.
    wall = next(r for r in result['source']['elements'] if r['element']=='partition:wall')
    assert wall['observed_nodal_j_k'] == full
    assert wall['solver_element_count']==1 and wall['solver_face_count']==2
    mass = next(r for r in result['prepared']['elements'] if r['element'].startswith('internal_mass:'))
    assert mass['observed_nodal_j_k'] == [400000,0,0,0,400000]
    assert mass['solver_element_count']==1 and mass['solver_face_count']==2
    if mode == 'uncoupled_iso52016':
        observed=[r['observed_nodal_j_k'] for r in result['prepared']['elements'] if r['element'].startswith('surface:')]
        assert observed == halves
    # A legacy input is mathematically conserved without calling it B.13.
    assert result['standard_class_scope'] == (cls != 'M')
    assert result['can_issue'] is False
    assert result['physical_bookkeeping_is_effective_capacity_validation'] is False


def test_nonuniform_temperature_storage_exposes_wrong_node_even_if_total_is_equal():
    case=analytic_case(wall_capacity=120000)
    case.partitions[0].mass_class='IE'
    result=acceptance.inspect_case_capacity(case)
    observed=next(r['observed_nodal_j_k'] for r in result['prepared']['elements'] if r['element']=='partition:wall')
    # An imposed spatially nonuniform one-step temperature increment.
    # Endpoint storage = .5*1.2MJ*2K+.5*1.2MJ*6K = 4.8MJ.
    delta=np.array([2.,100.,50.,70.,6.])
    assert np.diag(observed).dot(delta).sum()==4800000.
    assert sum(observed)==1200000.  # total-only tests would miss a wrong node


def test_massless_two_node_door_has_two_faces_and_no_storage():
    case=analytic_case(wall_capacity=0)
    case.partitions[0].kind='window'
    case.partition_coupling='uncoupled_iso52016'
    result=acceptance.inspect_case_capacity(case)
    assert result['physical_capacity_conserved']
    assert all(r['observed_nodal_j_k']==[0.,0.] for r in result['prepared']['elements'])
    assert result['source_physical_capacity_j_k']==400000.


@pytest.mark.parametrize('mutation',['same_total_wrong_sides','wrong_class','duplicate_internal_mass','retain_full_wall','changed_zone_storage','extra_ghost_surface'])
def test_mutated_transform_fails_even_with_unchanged_total_or_cached_flags(mutation):
    case=add_internal_mass(analytic_case(wall_capacity=120000))
    case.partition_coupling='uncoupled_iso52016'
    prepared,_=coupling.prepare(case)
    if mutation=='same_total_wrong_sides':
        prepared.zones[0].surfaces[0].capacity_j_m2k=30000
        prepared.zones[1].surfaces[0].capacity_j_m2k=90000
    elif mutation=='wrong_class':
        prepared.zones[0].surfaces[0].mass_class='IE'
    elif mutation=='duplicate_internal_mass':
        ghost=prepared.internal_masses[0].model_copy(deep=True)
        ghost.id='duplicate-physical-wall'
        prepared.internal_masses.append(ghost)
    elif mutation=='retain_full_wall':
        prepared.partitions=deepcopy(case.partitions)
    elif mutation=='changed_zone_storage':
        prepared.zones[0].air_furniture_capacity_j_m2k=10001
    else:
        ghost=prepared.zones[0].surfaces[0].model_copy(deep=True)
        ghost.id='ghost'
        ghost.capacity_j_m2k=0
        prepared.zones[0].surfaces.append(ghost)
    row=acceptance.inspect_case_capacity(case,prepared)
    assert not row['physical_capacity_conserved']
    assert not row['partition_capacity_mapping_verified']
    assert row['reasons']


def test_mutated_production_node_mapper_preserving_total_is_rejected(monkeypatch):
    case=analytic_case(wall_capacity=120000)
    case.partitions[0].mass_class='I'
    original=building._nodes
    def bad_nodes(surface):
        capacity,conductance=original(surface)
        return capacity[::-1],conductance
    monkeypatch.setattr(building,'_nodes',bad_nodes)
    row=acceptance.inspect_case_capacity(case)
    assert row['source_physical_capacity_j_k']==row['prepared_physical_capacity_j_k']
    assert not row['physical_capacity_conserved']
    assert not row['nodal_capacity_mapping_verified']
    assert 'reviewed_capacity_operands_changed' in row['reasons']
    assert 'nodal_capacity_mismatch:partition:wall' in row['reasons']


def test_source_model_mutation_is_revalidated_and_dictionary_is_not_typed_proof():
    case=analytic_case(wall_capacity=120000)
    raw=case.model_dump(mode='json')
    assert acceptance.inspect_case_capacity(raw)['reasons']==['typed_building_required']
    case.internal_masses=[case.partitions[0].model_copy(deep=True)]
    assert acceptance.inspect_case_capacity(case)['reasons']==['typed_building_revalidation_failed']


@pytest.fixture
def compiled_two_zones(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    def make(*,document_fields=('polygon','holes'),physical_mass=True,internal_mass=False):
        rooms=[Room(id='a',name='Room A',height=2.7,floor_boundary='outdoors',
            polygon=[(0,0),(4,0),(4,3),(0,3)]),
            Room(id='b',name='Room B',height=2.7,floor_boundary='outdoors',
            polygon=[(4,0),(10,0),(10,3),(4,3)])]
        doc=Document(id='multizone-capacity-fixture',name='Synthetic two-zone useful area',rooms=rooms)
        if internal_mass:
            doc.zoning=dict(internal_mass=[dict(zone_id='a',area_one_side_m2=5.)])
        path=tmp_path/'evidence'/doc.id/'plan'/'useful.txt'
        path.parent.mkdir(parents=True,exist_ok=True)
        raw=b'SYNTHETIC useful internal room outlines and empty hole lists, in metres.\n'
        path.write_bytes(raw)
        doc.evidence=[dict(id='plan',filename='useful.txt',kind='document',pages=1,
            sha256=hashlib.sha256(raw).hexdigest())]
        facts=[]
        for i,room in enumerate(rooms):
            values=room.model_dump(mode='json')
            for field in document_fields:
                facts.append(dict(id=room.id+'-'+field,subject='Synthetic useful room '+room.id,
                    property={'polygon':area_binding.POLYGON_PROPERTY,'holes':area_binding.HOLES_PROPERTY}[field],
                    status='documented',value=values[field],unit='m',scope='elements',element_ids=[room.id],
                    note='Synthetic source binding test only; no real building interpretation.',
                    targets=[f'/rooms/{i}/{field}'],disposition='use',source_refs=[dict(asset_id='plan',page=1,
                        locator='Synthetic explicitly reviewed internal geometry '+room.id+' '+field,method='text')]))
        doc=source_data.record(doc,source_data.Record(revision=doc.revision,facts=facts,
            pages=[dict(asset_id='plan',page=1,status='extracted',method='text',fact_ids=[f['id'] for f in facts],
                note='Synthetic binding test; no interpretation of a real building.')]))
        cfg=candidate(doc)
        cfg.zone_coupling='uncoupled_iso52016'
        cfg.energy_reference_area_m2=100.  # does not replace useful 12+18 m²
        if not physical_mass:
            cfg.constructions['internal'].capacity_j_m2k=0.
        compiled=compile_project(doc,cfg)
        refs=references.build_references(compiled,cfg,requirement_regime='existing_or_changed')
        return doc,cfg,compiled,refs
    return make


@pytest.mark.parametrize('purpose',['classification','requirement'])
def test_each_reference_zone_uses_own_sourced_useful_area_not_evp(compiled_two_zones,purpose):
    doc,cfg,compiled,refs=compiled_two_zones(physical_mass=False)
    result=acceptance.evaluate(cfg,compiled,refs[purpose],source_document=doc)
    assert result['reference_zone_areal_capacity_mapping_verified']
    assert result['useful_internal_area_source_verified']
    assert result['reference_internal_aggregate_component_verified']
    assert [(z['zone_id'],z['expected_reference_internal_capacity_j_k']) for z in result['per_zone']]==[
        ('a',1980000.),('b',2970000.)]
    assert sum(z['reference_internal_capacity_j_k'] for z in result['per_zone'])==4950000.
    assert not result['full_czech_penb_validated'] and not result['reference_effective_capacity_verified']
    assert not result['can_issue']


def test_physical_interzone_boundary_does_not_become_inside_zone_mass(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones()
    result=acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
    assert result['actual']['physical_capacity_conserved']
    assert result['physical_capacity_inheritance_verified']
    assert result['reference_zone_areal_capacity_mapping_verified']
    assert result['useful_internal_area_source_verified']
    assert result['reference_internal_aggregate_component_verified']
    assert result['effective_mass_overlap_reasons']==[]
    assert result['status']=='verified_component_for_declared_scope'
    assert result['separate_effective_mass_context']['inside_zone_internal_mass_ids']==[]
    assert result['separate_effective_mass_context']['between_zone_partition_ids']
    assert not result['separate_effective_mass_context']['interzone_boundary_alone_is_aggregate_overlap']


def test_metamorphic_zero_to_nonzero_interzone_capacity_preserves_CR165_and_inheritance(compiled_two_zones):
    rows=[]
    for physical_mass in (False,True):
        doc,cfg,compiled,refs=compiled_two_zones(physical_mass=physical_mass)
        row=acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
        assert row['reference_internal_aggregate_component_verified']
        assert row['physical_capacity_inheritance_verified']
        assert row['actual']['physical_capacity_conserved']
        assert row['reference']['physical_capacity_conserved']
        assert row['effective_mass_overlap_reasons']==[]
        assert compiled['actual'].internal_masses==[]
        rows.append(row)
    # 12m² and18m² keep their independently bound legal aggregate. Adding
    # capacity to their physical boundary does not add an intrazonal element.
    assert [r['per_zone'] for r in rows]==[rows[0]['per_zone']]*2
    assert sum(z['reference_internal_capacity_j_k'] for z in rows[1]['per_zone'])==4950000.
    before=rows[0]['reference']['prepared_physical_capacity_j_k']
    after=rows[1]['reference']['prepared_physical_capacity_j_k']
    assert after-before==pytest.approx(3*2.7*100000,abs=1e-8)
    halves=rows[1]['reference']['partition_cuts'][0]['halves']
    assert [h['area_m2']*h['capacity_j_m2k'] for h in halves]==pytest.approx([405000,405000],abs=1e-8)


def test_internal_mass_inside_one_zone_is_distinct_from_shared_partition(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones(internal_mass=True)
    result=acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
    assert result['actual']['physical_capacity_conserved']
    assert result['actual']['internal_mass_counted_once']
    context=result['separate_effective_mass_context']
    assert context['inside_zone_internal_mass_ids']==['mass_0']
    assert context['between_zone_partition_ids']
    assert not context['reference_aggregate_with_present_inside_zone_mass_accepted']
    # Existing reference builder correctly preserves actual air/furniture while
    # decomposition is missing; this proof must not relabel10k as165k.
    zone=next(r for r in result['per_zone'] if r['zone_id']=='a')
    assert zone['reference_areal_capacity_j_m2k']==10000.
    assert not zone['arithmetic_mapping_verified']
    assert not result['reference_internal_aggregate_component_verified']
    assert 'reference_internal_mass_inside_zone_decomposition_required:mass_0' in result['effective_mass_overlap_reasons']
    assert not any('interzone_partition' in reason for reason in result['effective_mass_overlap_reasons'])


def test_cached_flags_cannot_replace_source_geometry_or_reference_hash(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones(document_fields=('polygon',),physical_mass=False)
    compiled['reference_capacity_acceptance']={'verified':True,'useful_internal_area_source_verified':True}
    result=acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
    assert result['reference_zone_areal_capacity_mapping_verified']
    assert not result['useful_internal_area_source_verified']
    assert not result['reference_internal_aggregate_component_verified']
    refs['classification']['thermal_input_sha256']='a'*64
    result=acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
    assert not result['reference_zone_areal_capacity_mapping_verified']
    assert 'reference_physical_input_digest_mismatch' in result['reasons']


@pytest.mark.parametrize('mutation',['use_evp','swap_zone_area','lower_CR','scale_exterior_capacity','wrong_mass_class','purpose','configuration_capacity','coupling'])
def test_reference_mutations_fail_without_accepting_aggregate_flags(compiled_two_zones,mutation):
    doc,cfg,compiled,refs=compiled_two_zones(physical_mass=False)
    ref=refs['classification']
    z=ref['case'].zones[0]
    if mutation=='use_evp':z.floor_area_m2=100.
    elif mutation=='swap_zone_area':z.floor_area_m2=18.
    elif mutation=='lower_CR':z.air_furniture_capacity_j_m2k=10000.
    elif mutation=='scale_exterior_capacity':z.surfaces[0].capacity_j_m2k=165000.
    elif mutation=='wrong_mass_class':z.surfaces[0].mass_class='I'
    elif mutation=='purpose':ref['purpose']='requirement'
    elif mutation=='configuration_capacity':cfg.constructions['wall'].capacity_j_m2k+=1
    else:ref['case'].partition_coupling='simultaneous_research'
    ref['thermal_input_sha256']=area_binding.digest(ref['case'].model_dump(mode='json'))
    ref['reference_internal_aggregate_component_verified']=True
    result=acceptance.evaluate(cfg,compiled,ref,source_document=doc)
    assert not result['reference_internal_aggregate_component_verified']
    assert not result['reference_zone_areal_capacity_mapping_verified']


def test_output_mutation_does_not_mutate_inputs_or_evidence(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones(physical_mass=False)
    before=[area_binding.digest(value) for value in [doc.model_dump(mode='json'),cfg.model_dump(mode='json'),
        compiled['actual'].model_dump(mode='json'),refs['classification']['case'].model_dump(mode='json'),
        compiled['useful_internal_area_binding']]]
    result=acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
    result['area_binding']['source_witness']['facts'][0]['value']=[]
    result['method_evidence']['national_method_selection_accepted']=True
    after=[area_binding.digest(value) for value in [doc.model_dump(mode='json'),cfg.model_dump(mode='json'),
        compiled['actual'].model_dump(mode='json'),refs['classification']['case'].model_dump(mode='json'),
        compiled['useful_internal_area_binding']]]
    assert before==after
    assert not acceptance.METHOD_EVIDENCE['national_method_selection_accepted']


def test_legacy_midpoint_and_physical_layer_alternative_cannot_claim_standard_reference_scope(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones(physical_mass=False)
    cfg.constructions['wall'].capacity_input=Capacity(method='physical_layers_alternative',mass_class='D',source_basis=BASIS,
        layers=[dict(id='L',thickness_m=.1,density_kg_m3=1000,specific_heat_j_kgk=1800,basis=BASIS)])
    result=acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
    assert not result['reference_internal_aggregate_component_verified']
    assert any(r.startswith('physical_layer_alternative_outside_standard_class_scope:') for r in result['inheritance_reasons'])


def test_new_proof_does_not_call_legacy_inventory_as_its_oracle(monkeypatch):
    from backend import penb_capacity
    monkeypatch.setattr(penb_capacity,'inventory',lambda *_:pytest.fail('Production inventory is not an independent oracle.'))
    monkeypatch.setattr(penb_capacity,'calculate',lambda *_:pytest.fail('Production capacity calculation is not an independent oracle.'))
    assert acceptance.inspect_case_capacity(analytic_case(wall_capacity=123456))['physical_capacity_conserved']


def test_revalidation_rejects_mutated_typed_B14_declaration(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones(physical_mass=False)
    cfg.constructions['wall'].capacity_input=Capacity(method='iso52016_b14',mass_class='D',
        capacity_class='very_light',source_basis=BASIS)
    # The already compiled180kJ/(m²K) cannot be relabelled as B.14 50k.
    with pytest.raises(ValueError,match='odporuje'):
        acceptance.evaluate(cfg,compiled,refs['classification'],source_document=doc)
