import copy
import pytest
from fastapi.testclient import TestClient
from backend import document_building as drawing, thermal_zoning, physical_integrity as integrity, store
from backend.models import Document
from backend.geometry import validate
from backend import app as api
from test_document_building import fixture
from test_drawing_comparison import contact_fixture


def model():
    doc,r=fixture();draft=drawing.save(doc,r);draft.building=drawing.build(draft)
    return Document.model_validate(thermal_zoning.preview(draft,infer_doorways=False)['preview_document'])


def test_closed_prisms_and_closed_remaining_parts_cannot_mask_a_deleted_wall():
    doc=model();assert validate(doc)['valid']
    assert integrity.assess(doc)['passed']  # prime cache before an unchanged revision/hash label
    doc.building['parts']=[p for p in doc.building['parts'] if p['id']!='ground-wall-0']
    assert doc.building['envelope_closure']['boundary_edges']==0
    assert all(p['closure']['boundary_edges']==0 for p in doc.building['parts'])
    report=validate(doc)
    assert not report['valid'] and any(e['code']=='physical_wall_gap' for e in report['errors'])
    assert not report['physical_integrity']['passed']


def test_actual_missing_roof_and_partial_height_wall_are_blockers():
    doc=model();doc.building['parts']=[p for p in doc.building['parts'] if p['kind']!='roof']
    assert any(i['code']=='physical_roof_gap' for i in integrity.assess(doc)['issues'])
    doc=model();wall=next(p for p in doc.building['parts'] if p['id']=='ground-wall-1')
    for v in wall['vertices']:v[2]=min(v[2],1.)
    assert any(i['code']=='physical_wall_gap' for i in integrity.assess(doc)['issues'])
    doc=model()
    for roof in [p for p in doc.building['parts'] if p['kind']=='roof']:
        for v in roof['vertices']:v[2]+=.1
    assert any(i['code']=='physical_roof_gap' for i in integrity.assess(doc)['issues'])


def test_removed_floor_is_detected_independently_of_closed_cell_volume():
    doc=model();doc.building['parts']=[p for p in doc.building['parts'] if p['id']!='ground-floor']
    assert any(i['code']=='physical_floor_gap' for i in integrity.assess(doc)['issues'])


def test_lost_stair_and_invented_floor_in_air_volume_cannot_pass():
    from test_drawing_stairs import stair_fixture
    source,r=stair_fixture();doc=drawing.save(source,r);doc.building=drawing.build(doc)
    assert integrity.assess(doc)['passed']
    doc.building['parts']=[p for p in doc.building['parts'] if p['id']!='u-stair-flight-1']
    assert any(i['code']=='physical_element_missing' for i in integrity.assess(doc)['issues'])
    r.stairs=[];r.blocks[1].floor_present=False;doc=drawing.save(source,r);doc.building=drawing.build(doc)
    slab=copy.deepcopy(next(p for p in doc.building['parts'] if p['id']=='ground-floor'));slab['id']='unreported-floor'
    for v in slab['vertices']:v[2]+=3
    doc.building['parts'].append(slab)
    assert any(i['code']=='unexpected_air_floor' for i in integrity.assess(doc)['issues'])


def test_real_shared_wall_and_aperture_meshes_pass_without_claiming_source_completeness():
    doc=contact_fixture(True);result=integrity.gate(doc)
    assert result['physical']['passed']
    assert not result['can_claim_verified_reconstruction']
    assert not result['exact_source_match_automatically_verified']
    assert any(i['code']=='physical_wall_gap' for i in integrity.assess(contact_fixture(False))['issues'])


def test_rotated_source_geometry_and_explicitly_open_split_level_are_supported():
    source,r=fixture();r.sheets[0].rotation_deg=27
    doc=drawing.save(source,r);doc.building=drawing.build(doc)
    doc=Document.model_validate(thermal_zoning.preview(doc,infer_doorways=False)['preview_document'])
    assert integrity.assess(doc)['passed']
    from test_composite_zones import compound_fixture
    assert integrity.assess(compound_fixture())['passed']


def test_declaring_an_open_interface_cannot_hide_an_actual_solid_wall():
    doc=contact_fixture(True);r=drawing.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters'])
    r.open_interfaces=[drawing.OpenInterface(id='declared-open',block_ids=('ground','hall'),
        trace=drawing.Trace(sheet_id='ground',points=[(.6,.885),(.6,.515)]),elevation=0,height=3,reference=r.blocks[0].reference)]
    doc=drawing.save(doc,r);doc.building=drawing.build(doc)
    assert any(i['code']=='physical_open_interface_blocked' for i in integrity.assess(doc)['issues'])


def test_main_api_prevents_approval_and_calculation_before_a_job_is_created(tmp_path,monkeypatch):
    # Isolate the physical gate; the independent source-transfer gate is
    # exercised with real uploaded PDFs in test_source_data.py.
    monkeypatch.setattr(api.source_data,'require_ready',lambda doc:None)
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc=model()
    doc.building['parts']=[p for p in doc.building['parts'] if p['kind']!='roof']
    doc.plan_repair={'fixture':True};doc=store.save(doc);before=store.history(doc.id)
    monkeypatch.setattr(api.plan_repair,'current',lambda doc:True)
    monkeypatch.setattr(api.POOL,'submit',lambda *args,**kwargs:pytest.fail('Broken physical geometry launched a job'))
    monkeypatch.setattr(api.weather_selection,'resolve',lambda doc:pytest.fail('Geometry failure did not stop early'))
    with TestClient(api.app,base_url='http://127.0.0.1:8765') as client:
        prefix=f'/api/projects/{doc.id}'
        r=client.post(prefix+'/approve',json=dict(revision=doc.revision,accept_assumptions=True))
        assert r.status_code==422 and 'geometrické' in r.json()['detail']
        r=client.post(prefix+'/simulate-model-test',json=dict(revision=doc.revision,acknowledge_test_assumptions=True))
        assert r.status_code==422 and 'geometrickou' in r.json()['detail']
        r=client.get(prefix+'/building/quality-gate');assert r.status_code==200
        assert not r.json()['physical']['passed']
    assert store.history(doc.id)==before and store.get(doc.id).approved_revision is None
