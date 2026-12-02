"""Annex E analytic allocation and physical whole-slab conservation."""
import copy,math
import pytest
from backend import penb_ground_allocation as g
from test_penb_ground import slab


def allocation(**changes):
    s=slab(perimeter_bridge_w_mk=0)
    raw=dict(method='ISO-13370:2017-slab-annex-E',source_basis=s.source_basis,slab=s,
        rooms={'edgeA':dict(area_m2=30,region='perimeter'),'edgeB':dict(area_m2=30,region='perimeter'),'centre':dict(area_m2=40,region='central')})
    return g.Allocation.model_validate({**raw,**changes})


def test_equations_E1_E4_and_external_periodic_flow_use_the_actual_whole_perimeter():
    c=allocation();r=g.calculate(c)
    df=.4+2*(.17+4+.04)
    fraction=60/(40*((60/40)+df)/(.5*(2*100/40)+df)+60)
    h=r['whole_slab']['steady_coefficient_w_k']
    assert r['perimeter_steady_fraction']==pytest.approx(fraction)
    assert sum(x['steady_coefficient_w_k'] for x in r['rooms'].values())==pytest.approx(h)
    assert r['rooms']['edgeA']['steady_coefficient_w_k']==pytest.approx(h*fraction/2)
    assert r['rooms']['centre']['steady_coefficient_w_k']==pytest.approx(h*(1-fraction))
    assert r['rooms']['edgeA']['u_ground_w_m2k']>r['rooms']['centre']['u_ground_w_m2k']
    for n,m in enumerate(r['whole_slab']['monthly']):
        assert sum(x['monthly'][n]['heat_flow_w'] for x in r['rooms'].values())==pytest.approx(m['heat_flow_w'])
        assert r['rooms']['centre']['monthly'][n]['external_periodic_flow_w']==0
        for zid,x in r['rooms'].items():
            assert x['characteristic_dimension_m']==5  # not 2*Aroom/room perimeter
            assert x['monthly'][n]['heat_flow_w']==pytest.approx((20-x['monthly'][n]['virtual_temperature_c'])*x['steady_coefficient_w_k'])
            assert x['virtual_layer_resistance_m2k_w']+.17+4+.25==pytest.approx(1/x['u_ground_w_m2k'])
    assert r['maximum_monthly_flow_balance_error_w']<1e-10
    assert not r['can_issue']


def test_subdividing_a_perimeter_room_never_changes_the_buildings_ground_loss():
    c=allocation();before=g.calculate(c)
    raw=c.model_dump();raw['rooms'].pop('edgeB');raw['rooms'].update(edgeB1=dict(area_m2=10,region='perimeter'),edgeB2=dict(area_m2=20,region='perimeter'))
    after=g.calculate(g.Allocation.model_validate(raw))
    assert before['whole_slab']==after['whole_slab']
    for n in range(12):
        assert after['rooms']['edgeB1']['monthly'][n]['heat_flow_w']+after['rooms']['edgeB2']['monthly'][n]['heat_flow_w']==pytest.approx(before['rooms']['edgeB']['monthly'][n]['heat_flow_w'])


def test_all_perimeter_rooms_reduce_to_the_single_whole_floor_without_an_area_singularity():
    c=allocation(rooms={'a':dict(area_m2=40,region='perimeter'),'b':dict(area_m2=60,region='perimeter')});r=g.calculate(c)
    assert r['central_rooms_area_m2']==0
    assert r['perimeter_steady_fraction']==1
    for zid,x in r['rooms'].items():
        assert x['u_ground_w_m2k']==pytest.approx(r['whole_slab']['u_ground_w_m2k'])
        assert [m['virtual_temperature_c'] for m in x['monthly']]==pytest.approx([m['virtual_temperature_c'] for m in r['whole_slab']['monthly']])


@pytest.mark.parametrize('change',[
    dict(rooms={'x':dict(area_m2=100,region='central')}),
    dict(rooms={'x':dict(area_m2=99,region='perimeter')}),
    dict(slab=slab(perimeter_bridge_w_mk=.05)),dict(slab=slab(internal_amplitude_k=1,perimeter_bridge_w_mk=0))])
def test_unknown_geometry_and_unreviewed_periodic_or_bridge_allocations_fail_instead_of_guessing(change):
    with pytest.raises(ValueError):allocation(**change)


def test_room_adapter_does_not_accept_an_unlisted_room():
    with pytest.raises(ValueError,match='Místnost není'):g.AllocatedSlab(method='ISO-13370:2017-slab-annex-E-room',assembly_id='slab',allocation=allocation(),zone_id='missing')


def apply_test_assembly(doc):
    from test_penb_workflow import replace
    s=slab(area_m2=70,exposed_perimeter_m=34,floor_resistance_m2k_w=2-1/5.83-.04,
        interior_surface_resistance_m2k_w=1/5.83,perimeter_bridge_w_mk=0)
    s.source_basis.locator='SYNTHETIC 10x7m whole slab, one outer P34, rooms42/16/12; Rfloor fromU0.5 andRsi1/5.83, Rse0.04; soil and annual statistics synthetic'
    a=g.Allocation(method='ISO-13370:2017-slab-annex-E',source_basis=s.source_basis,slab=s,rooms={
        'living':g.Room(area_m2=42,region='perimeter'),'bedroom':g.Room(area_m2=16,region='perimeter'),'study':g.Room(area_m2=12,region='perimeter')})
    return replace(doc,'boundaries',lambda r:r['value']['calculation'].update(ground_slabs={},ground_assemblies={'whole':a.model_dump(mode='json')}))


def test_project_intake_assigns_one_physical_slab_to_all_three_rooms_and_recalculates_reference():
    from backend.models import demo_document
    from backend import penb_project_adapter as adapter,penb_workflow,penb_assessment_calc
    from test_penb_workflow import supplied
    doc=apply_test_assembly(supplied(demo_document('annex-E-three-rooms')))
    cfg=penb_workflow.configuration(doc)
    compiled=adapter.compile_project(doc,cfg)
    assert compiled['ground_model']['method']=='ISO-13370:2017-slab-annex-E'
    assert {z.id for z in compiled['actual'].zones}=={'living','bedroom','study'}
    ref,limits=penb_assessment_calc.reference(compiled,cfg)
    for z in compiled['actual'].zones:
        assert isinstance(z.ground,g.AllocatedSlab)
        assert z.ground.assembly_id=='whole'
        assert g.calculate_room(z.ground)['characteristic_dimension_m']==pytest.approx(140/34)
    actual_h=sum(g.calculate_room(z.ground)['steady_coefficient_w_k'] for z in compiled['actual'].zones)
    ref_h=sum(g.calculate_room(z.ground)['steady_coefficient_w_k'] for z in ref.zones)
    assert actual_h!=pytest.approx(ref_h)
    u=penb_assessment_calc.envelope_indicator(compiled,compiled['actual'])
    assert all(e['reduction_b']==1 for e in u['elements'] if e['boundary']=='Ground')


def test_project_rejects_wrong_room_area_classification_and_incomplete_shared_assembly():
    from backend.models import demo_document
    from backend import penb_project_adapter as adapter,penb_workflow
    from test_penb_workflow import supplied
    doc=apply_test_assembly(supplied(demo_document('annex-E-wrong')));cfg=penb_workflow.configuration(doc)
    bad=cfg.model_copy(deep=True);bad.ground_assemblies['whole'].rooms['study'].region='central'
    with pytest.raises(ValueError,match='vnějšími stěnami'):adapter.compile_project(doc,bad)
    bad=cfg.model_copy(deep=True);bad.ground_assemblies['whole'].rooms.pop('study')
    with pytest.raises(ValueError,match='Součet ploch|přesně pokrýt'):adapter.compile_project(doc,bad)


def test_api_exposes_allocation_separately_and_keeps_complete_validation_false():
    from fastapi.testclient import TestClient
    from backend.app import app
    client=TestClient(app,base_url='http://127.0.0.1')
    assert 'normative_ground_allocation' in client.get('/api/penb/schema').json()
    response=client.post('/api/penb/ground/slab-allocation',json=allocation().model_dump(mode='json'))
    assert response.status_code==200,response.text
    r=response.json();assert r['maximum_monthly_flow_balance_error_w']<1e-10
    assert not r['can_issue'] and not r['full_czech_penb_validated']


def test_coupled_replay_rejects_inconsistent_room_copies_of_the_same_physical_slab():
    from backend.models import demo_document
    from backend import penb_project_adapter as adapter,penb_workflow,epb_building
    from test_penb_workflow import supplied
    doc=apply_test_assembly(supplied(demo_document('annex-E-copy-conflict')))
    raw=adapter.compile_project(doc,penb_workflow.configuration(doc))['actual'].model_dump(mode='json')
    raw['zones'][1]['ground']['allocation']['slab']['external_mean_c']+=1
    with pytest.raises(ValueError,match='rozporné společné vlastnosti'):epb_building.Building.model_validate(raw)


def test_evidence_with_a_shared_slab_does_not_require_unused_legacy_soil_parameters():
    from backend.models import demo_document
    from backend import penb_workflow
    from test_penb_workflow import supplied,replace
    doc=apply_test_assembly(supplied(demo_document('annex-E-no-legacy-inputs')))
    def remove(row):
        for field in ['soil_conductivity_w_mk','soil_volumetric_capacity_j_m3k','ground_effective_depth_m']:
            row['value']['calculation'].pop(field,None)
    doc=replace(doc,'boundaries',remove)
    r=penb_workflow.report(doc)
    assert r['calculation']['ready_for_working_preview'],r['building_inputs']
