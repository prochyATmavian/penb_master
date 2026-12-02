import copy,json
import pytest
from fastapi.testclient import TestClient
from backend import building_presets as p,store,drawing_workspace as w,penb_workflow
from backend.app import app
from backend.models import Document,Room


def reviewed(d):
 from backend import model_review as mr
 return mr.record(d,mr.Request(revision=d.revision,geometry_sha256=mr.signature(d),extraction_checked=True,model_checked=True,scope_note="Synthetic fixture reviewed for this isolated test."))


def model():
 r=Room(id='office',name='Kancelář',polygon=[(0,0),(10,0),(10,5),(0,5)])
 return reviewed(Document(id='preset-test',name='Test předvoleb',rooms=[r],thermal_zones=[r.model_copy(deep=True)]))

def choice(d,**kw):
 base=dict(category='usage',target_kind='zone',target_id='office',preset_id='mpo:Adm1',note='Kancelářský provoz podle zdrojového půdorysu.')
 base.update(kw);return p.Request(revision=d.revision,choices=[base])

def assign(d,**kw):
 body=choice(d,**kw);pr=p.preview(d,body)
 return p.apply(d,p.Apply(**body.model_dump(),preview_sha256=pr['preview_sha256']))


def test_catalogue_is_source_bound_and_readonly():
 c=p.catalogue();assert len([e for e in c['entries'] if e['id'].startswith('mpo:') and e['category']=='usage'])==46
 assert len([e for e in c['entries'] if e['id'].startswith('energie-')])==132
 assert all(e['sources'] for e in c['entries'] if e['kind']=='standard')
 before=p.catalogue()['sha256'];c['entries'][0]['values'].clear();assert p.catalogue()['sha256']==before


def test_guarded_roundtrip_and_stale_preview_preserve_geometry():
 d=model();before=d.model_dump();r=choice(d);pr=p.preview(d,r);assert d.model_dump()==before
 with pytest.raises(ValueError,match='Náhled'):p.apply(d,p.Apply(**r.model_dump(),preview_sha256='bad'))
 out=assign(d);assert out.rooms==d.rooms and out.settings==d.settings and out.approved_revision is None
 assert p.resolved(out)[0]['status']=='assigned'
 with pytest.raises(ValueError,match='replace'):assign(out)
 changed=out.model_copy(deep=True);changed.thermal_zones[0].polygon[1]=(11,0)
 assert p.resolved(changed)[0]['status']=='stale'
 fresh=d.model_copy(deep=True);fresh.thermal_zones[0].polygon[1]=(11,0)
 with pytest.raises(ValueError,match='Náhled'):p.apply(fresh,p.Apply(**r.model_dump(),preview_sha256=pr['preview_sha256']))


def test_same_api_functions_default_only_missing_source_values():
 d=assign(model());raw={};sources={};receipt=p.merge_calculation(d,raw,sources)
 assert raw['zones']['office']['profile_id']=='Adm1' and receipt['used'][0]['origin']['sources']
 raw={'zones':{'office':{'profile_id':'Adm2'}}};receipt=p.merge_calculation(d,raw,{})
 assert raw['zones']['office']['profile_id']=='Adm2' and receipt['issues']
 report=penb_workflow.report(d,include_question_lifecycle=False)
 assert report['calculation']['draft']['zones']['office']['profile_id']=='Adm1'
 assert not report['building_inputs']['complete'] and not report['calculation']['ready_for_working_preview']


def test_space_profile_never_becomes_thermal_zone_implicitly():
 d=model();d.thermal_zones=None;d=assign(d,target_kind='space')
 r=p.calculation_defaults(d);assert not r['values'] and r['pending']
 assert p.resolved(d)[0]['transfer']=='pending_zone_mapping'


def test_unknown_and_not_applicable_never_turn_into_zero():
 d=assign(model(),category='cooling',target_kind='project',target_id='preset-test',preset_id=None,not_applicable=True,note='Uživatel pro tuto část výslovně vyloučil chlazení.')
 raw={};p.merge_calculation(d,raw,{});assert 'cooling_eer' not in raw
 with pytest.raises(ValueError,match='povinné'):assign(model(),category='heating',target_kind='project',target_id='preset-test',preset_id='custom-template:heating')
 with pytest.raises(ValueError):choice(model(),overrides={'height_m':3},override_note='Neplatná změna rozměru.')
 with pytest.raises(ValueError):choice(model(),overrides={'profile_id':'invented'},override_note='Neplatný vlastní profil.')
 with pytest.raises(ValueError):choice(model(),overrides={'profile_id':'Adm2'})


def test_custom_override_retains_catalogue_snapshot_and_marks_provenance():
 d=assign(model(),overrides={'profile_id':'Adm2'},override_note='Výslovně opravené využití místnosti podle uživatele.')
 r=p.resolved(d)[0];assert r['preset']['values']['profile_id']=='Adm1' and r['values']['profile_id']=='Adm2'
 assert r['field_origins']['profile_id']['basis']=='manual_assumption'


def test_changed_shared_type_requires_reassignment_and_recommendation_cannot_invent_boiler():
 d=model();e=p.Entry(id='user:test',category='heating',label='Vlastní zdroj',values={'performance':.87})
 d=p.save_type(d,p.TypeRequest(revision=d.revision,entry=e));d=assign(d,category='heating',target_kind='project',target_id=d.id,preset_id=e.id)
 e.values['performance']=.91;d=p.save_type(d,p.TypeRequest(revision=d.revision,entry=e));assert p.resolved(d)[0]['status']=='stale'
 source=next(e for e in p.catalogue()['entries'] if e['category']=='heating' and e['kind']=='standard')
 d=assign(model(),category='heating',target_kind='project',target_id='preset-test',preset_id=source['id'])
 raw={};r=p.merge_calculation(d,raw,{});assert 'performance' not in raw.get('heating',{}) and r['pending']
 raw={'heating':{'kind':'boiler'}};p.merge_calculation(d,raw,{});assert raw['heating']['performance']==source['values']['performance']


def test_element_material_used_by_same_overlay_and_ifc_reader_without_mesh_change(tmp_path):
 from test_drawing_workspace import model as drawing_model
 d=reviewed(drawing_model());part=next(x for x in d.building['parts'] if x['kind']=='window');before=copy.deepcopy(d.building)
 d=assign(d,category='openings',target_kind='element',target_id=part['id'],preset_id='custom-template:openings',overrides={'material':'Dřevěné okno','u_w_m2k':1.4},override_note='Označený pracovní předpoklad bez výrobkového listu.')
 props=w.property_for_part(d,part['id']);assert props['material']=='Dřevěné okno' and props['basis']=='estimated' and props['thermal_input_applied'] is False
 feature=next(f for f in w.state(d)['workspace']['features'] if part['id'] in f['native_part_ids'])
 assert feature['properties']['material']=='Dřevěné okno' and d.building==before
 from backend.material_audit import assess
 row=next(r for r in assess(d)['parts'] if r['part_id']==part['id'])
 assert row['material']=='Dřevěné okno' and row['status']=='estimated'
 from backend import building_completion
 import ifcopenshell
 destination=tmp_path/'presets.ifc';building_completion.write_ifc(d,destination)
 exported=ifcopenshell.open(str(destination))
 assert 'Dřevěné okno' in [m.Name for m in exported.by_type('IfcMaterial')]
 assert d.building==before


def test_http_and_old_client_save_preserve_bindings_and_revision(tmp_path,monkeypatch):
 monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model());client=TestClient(app,base_url="http://127.0.0.1:8765")
 url='/api/projects/'+d.id+'/building-presets';r=choice(d).model_dump();pr=client.post(url+'/preview',json=r);assert pr.status_code==200
 res=client.post(url+'/apply',json={**r,'preview_sha256':pr.json()['preview_sha256']});assert res.status_code==200
 saved=store.get(d.id);assert saved.revision==d.revision+1
 assert client.post(url+'/apply',json={**r,'preview_sha256':pr.json()['preview_sha256']}).status_code==409
 saved.building_presets=None;store.save(saved,expected=saved.revision)
 assert store.get(d.id).building_presets['assignments']


def test_total_unit_sfp_is_not_multiplied_by_number_of_fans_twice():
 d=model();preset=next(e for e in p.catalogue()['entries'] if e['category']=='ventilation' and e['kind']=='standard')
 total=preset['values']['unit_sfp_ws_m3']
 d=assign(d,category='ventilation',preset_id=preset['id'])
 raw={'zones':{'office':{'mechanical_ventilation':True,'fan_count':2}}};r=p.merge_calculation(d,raw,{})
 assert 'fan_sfp_ws_m3' not in raw['zones']['office'] and r['pending']
 d=assign(d,category='ventilation',preset_id=preset['id'],replace=True,overrides={'sfp_flow_basis':'balanced_common_flow'},override_note='Doložené rovnotlaké větrání se shodným přívodem a odvodem.')
 raw={'zones':{'office':{'mechanical_ventilation':True,'fan_count':2}}};r=p.merge_calculation(d,raw,{})
 assert raw['zones']['office']['fan_sfp_ws_m3']==total/2
 assert any(i.get('conversion',{}).get('fan_count')==2 for i in r['used'])

def test_occupancy_uses_area_without_holes_and_preserves_standard_units():
 d=model();d.thermal_zones[0].holes=[[(1,1),(3,1),(3,3),(1,3)]]
 r=p.resolved(assign(d))[0]['occupancy']
 assert r['net_area_m2']==46 and r['design_people']==pytest.approx(46/17)
