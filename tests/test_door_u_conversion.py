import copy,json
from pathlib import Path
import pytest
from backend import construction_inputs as ci,construction_check as cc,document_building as db,source_data as sd,store
from backend.models import Document
from test_document_building import fixture


def make(monkeypatch,u=6.5,method='energyplus-exterior-door-nominal'):
    d,r=fixture();r.blocks[0].openings[0].kind='door';r.blocks[0].openings[0].height=2;r.blocks[0].openings[0].sill=0
    d=db.save(d,r);d.building=db.build(d)
    monkeypatch.setattr(sd,'inventory',lambda d:[dict(asset_id='plan',page=1,sha256='abc',visual_required=True,read_error=None,filename='plan.txt')])
    c=dict(name='Opaque metal door',kind='door',u_w_m2k=u,u_conversion=method,source_refs=[dict(asset_id='plan',page=1,locator='Source whole-door U',method='visual')],note='Unchanged source U with explicit native operational reference. Source rating convention and capacity unknown.')
    q=ci.Request(revision=d.revision,types={'gate':c},assignments={'w1':dict(construction_id='gate',basis='inferred',note='The actual physical door in this synthetic plan.')})
    p=ci.preview(d,q);return ci.apply(d,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))


def test_explicit_reference_roundtrip_positive_opaque_massless_and_no_source_change(monkeypatch):
    d=make(monkeypatch);before=d.model_dump();r=ci.assess(d);cv=r['operational_conversions']['gate']
    assert not r['issues'];assert d.construction_inputs['types']['gate']['u_w_m2k']==6.5
    assert cv['layer_resistance_m2k']==pytest.approx(.004152653846153847)
    assert cv['roundtrip_reference_u_w_m2k']==6.5
    assert not cv['source_rating_convention_verified']
    group,m=ci.opaque_material(d.construction_inputs['types']['gate'],d.settings)
    assert group=='Material:NoMass' and m['thermal_resistance']>0
    consumed=ci.consumption(d)['openings'];model={k:{} for k in ['Material','Construction','WindowMaterial:SimpleGlazingSystem','BuildingSurface:Detailed']};model['FenestrationSurface:Detailed']={id:dict(surface_type='Door') for id in consumed}
    ci.apply_operational_model(d,model)
    assert model['Material:NoMass']['source-gate']==m
    assert all(o['surface_type']=='Door' and o['construction_name']=='source-gate' for o in model['FenestrationSurface:Detailed'].values())
    assert not model['WindowMaterial:SimpleGlazingSystem'] and d.model_dump()==before


def test_unknown_reference_never_auto_limits_or_uses_glazing(monkeypatch):
    d=make(monkeypatch,method='legacy-fixed-films');assert any(i['code']=='construction_operational_equivalent_unsupported' for i in ci.assess(d)['issues'])
    with pytest.raises(ValueError):ci.opaque_material(d.construction_inputs['types']['gate'],d.settings)
    d=make(monkeypatch,u=7);assert any(i['code']=='construction_operational_equivalent_unsupported' for i in ci.assess(d)['issues'])
    assert d.construction_inputs['types']['gate']['u_w_m2k']==7
    raw=copy.deepcopy(d.construction_inputs['types']['gate']);raw['kind']='wall'
    with pytest.raises(ValueError,match='pouze'):ci.Construction.model_validate(raw)


def test_source_mass_preserved_when_documented(monkeypatch):
    d=make(monkeypatch);c=d.construction_inputs['types']['gate'];c['layers']=[dict(name='Source steel',thickness_m=.001,lambda_w_mk=50,c_j_kgk=450,rho_kg_m3=7850,mu=None)]
    group,m=ci.opaque_material(c,d.settings)
    assert group=='Material' and m['density']*m['specific_heat']*m['thickness']==pytest.approx(3532.5)
    assert 1/(m['thickness']/m['conductivity']+.1197548+.0299387)==pytest.approx(6.5)


def test_native_component_check_and_finite_nominal_report(tmp_path,monkeypatch):
    from backend import energy
    if not energy.binary().is_file():pytest.skip('EnergyPlus not installed')
    d=make(monkeypatch);monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    # Only the isolated synthetic cell has no source files; live model gates stay in place.
    monkeypatch.setattr(sd,'inventory',lambda d:[])
    job=store.new_job(d.id,'construction-conversion-check',d.revision);cc.worker(job,d,'gate');saved=store.get_job(job['id'])
    assert saved['status']=='complete',saved.get('error')
    r=saved['result'];assert r['passed'] and not r['annual'] and not r['full_building_simulation']
    assert r['doors'][0]['native_u_with_film_w_m2k']==6.5
    assert r['doors'][0]['native_u_without_film_w_m2k']>200
    assert r['doors'][0]['surface_type']=='Door'
    emitted=json.loads((tmp_path/'construction-checks'/job['id']/'input.epJSON').read_text())
    assert all(p['surface_type']=='Door' for p in emitted['FenestrationSurface:Detailed'].values())


def test_interior_door_rejects_exterior_rating_reference(monkeypatch):
    from backend.models import Room
    d=make(monkeypatch);d.rooms.append(Room(id='next',name='Adjacent',polygon=[(0,-4),(10,-4),(10,0),(0,0)],height=3,story=1))
    d.construction_inputs['geometry_signature']=ci.geometry_signature(d)
    assert any(i['code']=='construction_door_reference_boundary' for i in ci.assess(d)['issues'])
    with pytest.raises(ValueError,match='vnější'):cc.targets(d,'gate')


def test_actual_api_has_revision_guarded_native_check(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import app
    import backend.app as api
    d=make(monkeypatch);monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(d)
    dispatched=[];monkeypatch.setattr(api.POOL,'submit',lambda *args:dispatched.append(args))
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}/construction-inputs'
    schema=client.get(url).json();assert schema['operational_u_conventions'][0]['id']==ci.DOOR_REFERENCE['id']
    assert 'u_conversion' in schema['request_schema']['$defs']['Construction']['properties']
    body=dict(revision=d.revision,construction_id='gate');r=client.post(url+'/check',json=body)
    assert r.status_code==200,r.text
    assert r.json()['kind']=='construction-conversion-check' and dispatched[0][2].revision==d.revision
    assert store.get(d.id).revision==d.revision
    body['revision']+=1;assert client.post(url+'/check',json=body).status_code==409
