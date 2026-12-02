import copy,json
import pytest
from fastapi.testclient import TestClient
from backend import drawing_workspace as w,document_building as db,building_completion as bc,store
from backend.app import app
from test_document_building import fixture

def model():
    d,r=fixture();d=db.save(d,r);d.building=bc.build(d);return d
def edit(d,op,payload):
    s=w.state(d);return w.change(d,w.Change(revision=d.revision,workspace_sha256=s['workspace_sha256'],operation=op,payload=payload))
def add(d,**kwargs):
    payload=dict(id='W-M-test',kind='window',host_id='ground-wall-0',points=[[450,900],[510,900]]);payload.update(kwargs)
    return edit(d,'add_opening',payload)
def body(d,**kw):return w.OpeningRequest(revision=d.revision,workspace_sha256=w.state(d)['workspace_sha256'],feature_id='W-M-test',**kw)

def test_import_is_readonly_metric_and_has_evidence_for_every_segment():
    d=model();before=d.model_dump();s=w.state(d);assert before==d.model_dump() and not s['persisted']
    wall=next(f for f in s['workspace']['features'] if f['id']=='ground-wall-0')
    assert wall['segments'][0]['dimension']['value_m']==pytest.approx(10)
    assert wall['segments'][0]['dimension']['method']=='derived'
    assert all(seg['dimension']['method'] in w.METHODS for f in s['workspace']['features'] for seg in f['segments'])
    assert next(f for f in s['workspace']['features'] if f['id']=='w1')['height']['value_m']==1


def test_opening_import_uses_its_calibrated_source_page_and_projects_the_host():
    d,recipe=fixture()
    sheet=recipe.sheets[0].model_copy(update=dict(id='upper-plan',page=2,story=2,origin=(.2,.8)))
    recipe.sheets.append(sheet)
    recipe.blocks[0].openings[0].reference.page=2
    d=db.save(d,recipe);d.building=db.build(d)
    workspace=w.state(d)['workspace']
    features={f['id']:f for f in workspace['features']}
    opening=features['w1'];host=features[opening['host_id']]
    assert opening['view_id']==host['view_id']=='plan-p2-plan'
    assert host['native_part_ids']==['ground-wall-0']
    assert opening['points'][0]==pytest.approx([300.0,800.0])
    assert opening['points'][1]==pytest.approx([400.0,800.0])


def test_same_source_page_can_support_two_explicitly_distinct_floor_views():
    d,r=fixture();r.sheets[0].story=1
    sheet=r.sheets[0].model_copy(deep=True);sheet.id='inferred-upper';sheet.story=2;r.sheets.append(sheet)
    upper=r.blocks[0].model_copy(deep=True);upper.id='upper';upper.elevation=3;upper.story=2;upper.openings=[]
    upper.trace.sheet_id=sheet.id;upper.reference.basis='assumed';r.blocks.append(upper)
    d=db.save(d,r);d.building=bc.build(d);s=w.state(d)
    views=s['workspace']['views']
    assert len(views)==2 and len({v['id'] for v in views})==2
    assert {v['sheet_id'] for v in views}=={'ground','inferred-upper'}
    walls={f['id']:f for f in s['workspace']['features'] if f['kind']=='wall'}
    assert walls['ground-wall-0']['view_id']!=walls['upper-wall-0']['view_id']


def test_provenance_only_update_does_not_mark_an_unchanged_native_opening_pending():
    d=model();d=edit(d,'initialize',{});f=next(f for f in w.state(d)['workspace']['features'] if f['id']=='w1')
    f.pop('segments',None);f['height'].update(method='estimated',source_note='Same numeric height, honest working estimate.')
    d=edit(d,'upsert_feature',dict(feature=f));assert next(f for f in w.state(d)['workspace']['features'] if f['id']=='w1')['model_use']=='applied'


def test_edit_existing_piece_preserves_source_identity_and_circular_geometry():
    d,r=fixture();o=r.blocks[0].openings[0];o.id='circle-piece';o.source_opening_id='whole-circle';o.shape='circular';o.width=o.height=.8;o.display_anchor='inside'
    r.opening_inventory={'whole-circle':db.aperture_profile(o).area};d=db.save(d,r);d.building=bc.build(d);d=edit(d,'initialize',{})
    f=next(f for f in w.state(d)['workspace']['features'] if f['id']=='circle-piece');f.pop('segments',None)
    f['height'].update(value_m=1.,method='manual');f['points'][1][0]=f['points'][0][0]+50  # calibration20mm/unit ->1m
    d=edit(d,'upsert_feature',dict(feature=f));request=w.OpeningRequest(revision=d.revision,workspace_sha256=w.state(d)['workspace_sha256'],feature_id=f['id'])
    changed,_,_=w.opening_recipe(d,request);new=changed.blocks[0].openings[0]
    assert new.source_opening_id=='whole-circle' and new.shape=='circular' and new.display_anchor=='inside'
    assert changed.opening_inventory['whole-circle']==pytest.approx(db.aperture_profile(new).area)
    db.prepare(d,changed)


def test_estimated_upper_plan_aperture_keeps_actual_native_host_and_evidence():
    d,r=fixture();upper=r.sheets[0].model_copy(deep=True);upper.id='upper-plan';upper.page=2;r.sheets.append(upper)
    d=db.save(d,r);d.building=bc.build(d)
    view=dict(id='upper',asset_id='plan',page=2,name='Upper view of the same hall',kind='plan',state='existing',
        page_size=[1000,1000],image_extent=[1000,1000],crop=[0,0,1000,1000])
    e=dict(id='w1',kind='window',plan_view_id='upper',points=[[200,900],[300,900]],
        dimensions=dict(width_m=2,height_m=1,sill_m=1),status='estimated',estimated_dimensions=['width_m','height_m','sill_m'],
        explanation='Working vertical estimate; source XY retained.',height_review=dict(model_use='estimated_aperture',model_part_ids=['w1']))
    d.reconstruction['drawing_links']=dict(registry=dict(views=[view],elements=[e]))
    s=w.state(d);f=next(f for f in s['workspace']['features'] if f['id']=='w1')
    host=next(f0 for f0 in s['workspace']['features'] if f0['id']==f['host_id'])
    assert f['model_use']=='applied' and f['height']['method']==f['sill']['method']=='estimated'
    assert f['method']=='estimated'
    assert host['native_host_id']=='ground' and host['wall_index']==0 and host['view_id']=='upper'
    assert f['native_part_ids']==['w1'] and 'ODHAD' in f['name']

def test_manual_opening_persists_without_inventing_missing_height_and_guards_duplicates():
    d=model();before=copy.deepcopy(d.building);d=add(d)
    f=next(f for f in w.state(d)['workspace']['features'] if f['id']=='W-M-test')
    assert f['height']['value_m'] is None and f['sill']['value_m'] is None and d.building==before
    assert f['segments'][0]['dimension']['method']=='manual' and f['segments'][0]['dimension']['value_m']==pytest.approx(1.2)
    with pytest.raises(ValueError,match='výšku a parapet'):w.preview_opening(d,body(d))
    with pytest.raises(ValueError,match='překrývá'):add(d)
    with pytest.raises(ValueError,match='neleží'):edit(d,'add_opening',dict(kind='window',host_id='ground-wall-0',points=[[450,400],[510,400]]))
    with pytest.raises(ValueError,match='přepis se změnil'):w.change(d,w.Change(revision=d.revision,workspace_sha256='bad',operation='set_step',payload={'step':2}))

@pytest.mark.parametrize('kind,sill',[('window',.8),('door',0)])
def test_complete_manual_opening_uses_existing_preview_apply_and_real_aperture(kind,sill):
    d=add(model(),kind=kind,height_m=1.2,sill_m=sill);before=d.model_dump();p=w.preview_opening(d,body(d));assert d.model_dump()==before
    assert p['changes'][0]['id']=='W-M-test'
    with pytest.raises(ValueError,match='Náhled'):w.apply_opening(d,body(d,preview_sha256='wrong'))
    out=w.apply_opening(d,body(d,preview_sha256=p['preview_sha256']))
    part=next(p for p in out.building['parts'] if p['id']=='W-M-test');z=[v[2] for v in part['vertices']]
    assert part['kind']==kind and min(z)==pytest.approx(sill) and max(z)==pytest.approx(sill+1.2)
    assert any(o.id=='W-M-test' for o in out.rooms[0].openings)
    assert all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in out.building['parts'])
    assert w.state(out)['current'] and out.approved_revision is None
    assert next(f for f in w.state(out)['workspace']['features'] if f['id']=='W-M-test')['model_use']=='applied'
    refreshed=edit(out,'initialize',{})
    f=next(f for f in w.state(refreshed)['workspace']['features'] if f['id']=='W-M-test')
    assert f['origin']=='manual' and f['model_use']=='applied' and f['height']['method']=='manual'

def test_explicit_dimension_conflict_is_visible_and_blocks_native_transfer():
    d=add(model(),height_m=1.2,sill_m=.8)
    d=edit(d,'set_dimension',dict(feature_id='W-M-test',edge_index=0,dimension=dict(value_m=2,method='explicit_dimension',source_note='Conflicting source annotation')))
    f=next(f for f in w.state(d)['workspace']['features'] if f['id']=='W-M-test')
    assert f['segments'][0]['conflict'] and f['segments'][0]['dimension']['value_m']==2
    with pytest.raises(ValueError,match='kóta odporuje'):w.preview_opening(d,body(d))


def test_manual_whole_opening_cannot_silently_use_a_partial_wall_base():
    d,r=fixture();b=r.blocks[0]
    p=db.Partition(id='partial',block_id=b.id,trace=db.Trace(sheet_id=b.trace.sheet_id,points=[[.2,.85],[.2,.6]]),reference=b.reference,bottom_m=.5,height_m=1)
    r.partitions.append(p)
    d=db.save(d,r);d.building=bc.build(d)
    wall=next(f for f in w.state(d)['workspace']['features'] if f['id']==p.id)
    a,b=wall['points'];pts=[[a[i]+(b[i]-a[i])*t for i in (0,1)] for t in (.2,.4)]
    d=add(d,host_id=p.id,points=pts,height_m=.4,sill_m=.1)
    with pytest.raises(ValueError,match='svislá část konstrukce'):w.preview_opening(d,body(d))

def test_links_require_real_wall_and_section_and_properties_survive_refresh():
    d=model();v=w.state(d)['workspace']['views'][0];v={**v,'id':'section','page':2,'kind':'section'}
    d=edit(d,'upsert_view',{'view':v});link=dict(id='L1',plan_wall_id='ground-wall-0',section_view_id='section',section_side='left',orientation='reversed',status='inferred',note='Explicit source marker, user review pending.')
    d=edit(d,'set_link',{'link':link});assert w.state(d)['workspace']['links'][0]['orientation']=='reversed'
    d=edit(d,'set_properties',dict(feature_id='ground-wall-0',properties=dict(material='Cihla',basis='manual',source_note='User entry; assembly not yet documented.')))
    before=copy.deepcopy(d.building);d=edit(d,'initialize',{})
    assert next(f for f in w.state(d)['workspace']['features'] if f['id']=='ground-wall-0')['properties']['material']=='Cihla'
    assert w.state(d)['workspace']['links'][0]['status']=='unresolved' and d.building==before

def test_material_and_properties_reach_ifc_without_becoming_energy_inputs(tmp_path):
    d=edit(model(),'set_properties',dict(feature_id='ground-wall-0',properties=dict(material='Cihla',basis='manual',u_w_m2k=.6,fire_rating='REI 60',source_note='Entered by user, no document claim.')))
    before=copy.deepcopy(d.building);path=tmp_path/'building.ifc';bc.write_ifc(d,path)
    import ifcopenshell,ifcopenshell.util.element
    f=ifcopenshell.open(str(path));assert 'Cihla' in [m.Name for m in f.by_type('IfcMaterial')]
    sets=[ifcopenshell.util.element.get_psets(e).get('Pset_RebuildElementProperties') for e in f.by_type('IfcWall')]
    p=next(p for p in sets if p and p.get('Material')=='Cihla')
    assert p['DeclaredU']==.6 and p['ThermalInputApplied'] is False
    assert d.construction_inputs is None and d.building==before

def test_properties_without_material_and_manual_dimensions_survive_refresh():
    d=edit(model(),'set_properties',dict(feature_id='w1',properties=dict(fire_rating='EI 30',basis='manual')))
    assert w.property_for_part(d,'w1')['fire_rating']=='EI 30'
    d=edit(d,'set_geometry',dict(feature_id='w1',height=dict(value_m=1.4,method='manual',source_note='User correction.')))
    d=edit(d,'initialize',{})
    f=next(f for f in w.state(d)['workspace']['features'] if f['id']=='w1')
    assert f['height']['value_m']==1.4 and f['height']['method']=='manual'

def test_changed_2d_height_is_pending_until_native_apply():
    d=model();before=copy.deepcopy(d.building)
    d=edit(d,'set_geometry',dict(feature_id='w1',height=dict(value_m=1.4,method='manual',source_note='Pending correction.')))
    assert d.building==before and next(f for f in w.state(d)['workspace']['features'] if f['id']=='w1')['model_use']=='pending'
    with pytest.raises(ValueError,match='neexistuje'):edit(d,'set_properties',dict(feature_id='missing',properties={}))

def test_existing_inventory_can_follow_measured_resize_but_cannot_be_dropped():
    from backend import document_openings as o
    d=model();r=db.Recipe.model_validate(d.reconstruction['document_recipe']['parameters'])
    r.opening_inventory={'w1':2};d=db.save(d,r);d.building=bc.build(d)
    d=edit(d,'set_geometry',dict(feature_id='w1',height=dict(value_m=1.4,method='explicit_dimension',source_note='Test dimension.'),sill=dict(value_m=.8,method='explicit_dimension',source_note='Test dimension.')))
    request=w.OpeningRequest(revision=d.revision,workspace_sha256=w.state(d)['workspace_sha256'],feature_id='w1')
    candidate,_,_=w.opening_recipe(d,request)
    assert candidate.opening_inventory['w1']==pytest.approx(2.8)
    preview=w.preview_opening(d,request);out=w.apply_opening(d,request.model_copy(update={'preview_sha256':preview['preview_sha256']}))
    assert next(p for p in out.building['parts'] if p['id']=='w1')['closure']['boundary_edges']==0
    candidate.opening_inventory={}
    with pytest.raises(ValueError,match='inventář'):o.preview(d,o.Request(revision=d.revision,recipe=candidate))

def test_api_revision_history_and_saved_manual_data_are_preserved(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model())
    c=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}/drawing-workspace';s=c.get(url).json()
    request=dict(revision=d.revision,workspace_sha256=s['workspace_sha256'],operation='add_opening',payload=dict(id='W-M-test',kind='window',host_id='ground-wall-0',points=[[450,900],[510,900]]))
    r=c.post(url,json=request);assert r.status_code==200,r.text
    assert c.post(url,json=request).status_code==409
    d=store.get(d.id);assert w.state(d)['persisted']
    changed=d.model_copy(deep=True);changed.reconstruction['drawing_workspace']['events'][0]['operation']='tampered'
    with pytest.raises(ValueError,match='Historii'):store.save(changed,expected=d.revision)
    oldclient=d.model_copy(deep=True);oldclient.reconstruction={};saved=store.save(oldclient,expected=d.revision)
    assert saved.reconstruction['drawing_workspace']['features'] and not w.state(saved)['current']


def test_raster_source_keeps_real_aspect_and_pixel_coordinates(tmp_path,monkeypatch):
    from PIL import Image
    monkeypatch.setattr(store,'DATA',tmp_path)
    d=model();d.evidence[0]['filename']='plan.png';d.evidence[0]['pages']=1
    path=tmp_path/'evidence'/d.id/'plan'/'plan.png';path.parent.mkdir(parents=True)
    Image.new('RGB',(1200,800),'white').save(path)
    v=w.pdf_view(d,'plan',1,'plan')
    assert v.page_size==(1200,800) and v.crop==(0,0,1200,800) and v.m_per_unit is None
    with pytest.raises(ValueError,match='od jedné'):w.DocumentRole(asset_id='plan',purpose='assemblies',pages=[0])


def test_exact_section_wall_highlight_survives_roundtrip_without_geometry_change():
    d=model();d.evidence[0]['sha256']='a'*64;d=edit(d,'initialize',{});ws=w.Workspace.model_validate(d.reconstruction['drawing_workspace']);plan=ws.views[0]
    section=plan.model_copy(update=dict(id='section-wall',kind='section',name='Synthetic section wall'))
    d=edit(d,'upsert_view',dict(view=section.model_dump(mode='json')))
    before=copy.deepcopy(d.building);sha=ws.source_hashes[plan.asset_id]
    link=dict(id='region-link',plan_wall_id='ground-wall-0',section_view_id='section-wall',section_side='cut',status='inferred',note='Synthetic cut wall region, never a human confirmation.',section_highlight=dict(plan_wall_id='ground-wall-0',section_view_id='section-wall',shapes=[dict(points=[[100,100],[110,100],[110,200],[100,200]],closed=True)],source_path_ids=[1,2],source_sha256=sha,basis='source_geometry',note='Synthetic exact source polygon for contract testing.'))
    changed=edit(d,'set_link',dict(link=link));out=w.state(changed)
    assert changed.building==before and changed.rooms==d.rooms
    assert out['workspace']['links'][0]['section_highlight']['shapes'][0]['points']==[[100.,100.],[110.,100.],[110.,200.],[100.,200.]]
    assert out['workspace']['links'][0]['status']=='inferred'
    for field,value in [('plan_wall_id','other-wall'),('section_view_id','other-section'),('source_sha256','0'*64),('shapes',[dict(points=[[100,100],[110,100],[100,2000]],closed=True)])]:
        invalid=copy.deepcopy(link);invalid['section_highlight'][field]=value
        with pytest.raises(ValueError):edit(d,'set_link',dict(link=invalid))
    with pytest.raises(ValueError):w.SectionShape(points=[(0,0),(0,1)],closed=True)
    with pytest.raises(ValueError):w.SectionShape(points=[(0,0),(1,1),(0,1),(1,0)],closed=True)


def test_perimeter_display_removes_shared_internal_edges_and_does_not_invent_open_loops():
    ws=w.Workspace(geometry_sha256='test',source_hashes={},views=[w.View(id='p',asset_id='source',page=1,name='Synthetic plan',kind='plan',page_size=(100,100),image_extent=(100,100),crop=(0,0,100,100))])
    for host,pts in [('a',[(10,10),(40,10),(40,40),(10,40)]),('b',[(40,10),(70,10),(70,40),(40,40)])]:
        for i,a in enumerate(pts):ws.features.append(w.Feature(id=host+str(i),name='Synthetic wall',view_id='p',kind='wall',points=[a,pts[(i+1)%4]],native_host_kind='block',native_host_id=host,wall_index=i))
    before=ws.model_dump();out=w.plan_perimeters(ws)['p'];ids={i['feature_id'] for i in out}
    assert ids=={'a0','a2','a3','b0','b1','b2'} and ws.model_dump()==before
    incomplete=ws.model_copy(deep=True);incomplete.features=[f for f in incomplete.features if f.id in ('a0','a1','a3')]
    assert w.plan_perimeters(incomplete)['p']==[]
