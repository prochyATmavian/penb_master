import json,copy,hashlib
import pytest
from backend import building_fusion as f,document_building as drawing,scan_thermal,store,replay
from backend.models import Document
from test_scan_thermal import project


def fusion_project(tmp_path,monkeypatch):
    d,req,c=project(tmp_path,monkeypatch)
    ref=dict(asset_id='photo',page=1,observation='Synthetic measured 8 by 5 m exterior; deliberately taller than scan rooms.',uncertainty='Synthetic fixture only; visual appearance and thermal properties are assumptions.',basis='dimension')
    recipe=drawing.Recipe.model_validate(dict(address='Synthetic test street',state_date='2020',scope='Synthetic full shell around two registered interior scans.',sheets=[dict(**ref,id='plan',image_size=[1000,1000],anchor=[[.1,.9],[.9,.9]],length_m=8,origin=[.1,.9])],blocks=[dict(id='shell',name='Whole exterior',trace=dict(sheet_id='plan',points=[[.1,.9],[.9,.9],[.9,.4],[.1,.4]]),elevation=0,height=4,story=0,reference=ref,roof_kind='flat',roof_reference=ref,openings=[dict(id='photo-window',kind='window',wall=0,offset=1,width=1,height=1,sill=1,reference=ref)])],warnings=['Synthetic assumed wall assembly.']))
    d=drawing.save(d,recipe);d.building=drawing.build(d);d=store.save(d,expected=d.revision)
    req.revision=d.revision;d=Document.model_validate(scan_thermal.preview(d,req)['preview_document']);d=store.save(d,expected=d.revision)
    request=f.Request(revision=d.revision,envelope=dict(photo_reviews=[dict(asset_id='photo',observation='Synthetic inspected exterior appearance and full shell; not metric photo extraction.',uncertainty='Synthetic source only; no real facade completeness or material claim.')],note='Synthetic explicit projection from original interior scans to full exterior; dimensions unchanged.'))
    return d,request,c


def test_one_complete_shell_keeps_windows_zones_scans_and_diagnostic_interior(tmp_path,monkeypatch):
    d,req,c=fusion_project(tmp_path,monkeypatch);before=d.model_dump(mode='json');result=f.preview(d,req);draft=Document.model_validate(result['preview_document']);parts=draft.building['parts'];report=draft.zoning['envelope_fusion']
    assert d.model_dump(mode='json')==before
    assert draft.thermal_zones==d.thermal_zones and draft.rooms==d.rooms
    assert draft.model_dump(mode='json')['scan_assembly']==before['scan_assembly']
    assert len(report['assignments'])==3 and len([p for p in parts if p['kind']=='window'])==2
    assert all(p['details']['fusion_role']=='exterior' for p in parts if p['kind']=='facade')
    assert max(v[2] for p in parts if p['kind']=='facade' for v in p['vertices'])==4
    assert min(v[2] for p in parts if p['kind']=='roof' for v in p['vertices'])==4
    for o in draft.zoning['canonical_openings']:
        if o['kind']!='window':continue
        pane=next(p for p in parts if p['id'] in o['physical_part_ids'])
        assert pane['closure']['volume_m3']/.036==pytest.approx(o['width']*o['height'],abs=1e-5)
        assert any(p['id']==pane['details']['part_id'] for p in parts)
        assert pane['details']['canonical_opening_id']==o['id']
    assert 'photo-window' not in {p['id'] for p in parts}
    assert report['interior_view_parts'] and not report['thermal_ready']
    assert f.preview(d,req)['preview_sha256']==result['preview_sha256']


def test_fusion_api_guards_and_independent_source_replay(tmp_path,monkeypatch):
    d,req,c=fusion_project(tmp_path,monkeypatch);url=f'/api/projects/{d.id}/building-fusion'
    assert c.get(url+'/schema').status_code==200
    response=c.post(url+'/preview',json=req.model_dump(mode='json'));assert response.status_code==200,response.text
    result=response.json();assert store.get(d.id).revision==d.revision
    assert c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':'bad'}).status_code==422
    response=c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':result['preview_sha256']});assert response.status_code==200,response.text
    after=Document.model_validate(response.json());assert after.approved_revision is None
    assert replay.verify_thermal_zoning(after)['physical_geometry_matches']
    assert c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':result['preview_sha256']}).status_code==409
    overview=c.get(url);assert overview.status_code==200,overview.text
    assert overview.json()['current'] and overview.json()['exterior']['physical_envelope']


def test_unread_or_wrong_source_and_invented_opening_roles_are_rejected(tmp_path,monkeypatch):
    d,req,c=fusion_project(tmp_path,monkeypatch)
    bad=req.model_copy(deep=True);bad.envelope.photo_reviews[0].asset_id='a'
    with pytest.raises(ValueError,match='Fotografické posouzení'):f.preview(d,bad)
    bad=req.model_copy(deep=True);bad.envelope.internal_opening_ids=['invented']
    with pytest.raises(ValueError,match='Neznámé ID'):f.preview(d,bad)
    bad=req.model_copy(deep=True);bad.envelope.glazed_door_ids=[next(o['id'] for o in d.zoning['canonical_openings'] if o['kind']=='window')]
    with pytest.raises(ValueError,match='skutečné dveře'):f.preview(d,bad)


def test_curved_visual_balcony_keeps_source_dimensions_and_excludes_thermal_parts(tmp_path,monkeypatch):
    import math
    d,req,c=fusion_project(tmp_path,monkeypatch)
    recipe=drawing.Recipe.model_validate(d.reconstruction['document_recipe']['parameters'])
    ref=recipe.blocks[0].reference.model_dump(mode='json')
    def detail(id,kind,center,size):return drawing.VisualDetail(id=id,name=id,block_id='shell',kind=kind,center=center,size=size,color='#48685b',reference=ref)
    details=[detail('curved-slab','slab',[-.5,2,3],[1,3,.16]),detail('curved-rail','frame',[-.98,2,4.1],[.05,2.8,.05]),detail('return-a','frame',[-.5,.6,4.1],[.9,.05,.05]),detail('return-b','frame',[-.5,3.4,4.1],[.9,.05,.05])]
    details += [detail('post-'+str(i),'frame',[-.98,.6+i*2.8/3,3.55],[.035,.035,1.1]) for i in range(4)]
    recipe.visual_details=details
    source=drawing.build(drawing.save(d,recipe));parts={p['id']:p for p in source['parts']};before=copy.deepcopy(parts)
    config=req.envelope.model_copy(deep=True);config.retain_detail_ids=[p.id for p in details]
    repair=dict(slab_id='curved-slab',handrail_id='curved-rail',post_ids=['post-'+str(i) for i in range(4)],side_rail_ids=['return-a','return-b'],photo_asset_id='photo',shape_note='Synthetic inspected rounded balcony, replacing the original rectangular approximation.',uncertainty='Keep source dimensions as estimates; ellipse and bar count are not independently measured.')
    config.curved_balconies=[f.CurvedBalcony(**repair)]
    fixed,omitted,audit=f.curved_details(recipe,parts,config)
    assert parts==before and omitted=={'return-a','return-b'}
    assert audit[0]['width_m']==3 and audit[0]['depth_m']==1 and not audit[0]['metric_dimensions_changed']
    assert fixed['curved-slab']['closure']['volume_m3']==pytest.approx(math.pi*1.5*1/2*.16,rel=.002)
    assert all(p['closure']['boundary_edges']==0 and p['closure']['nonmanifold_edges']==0 for p in fixed.values())
    assert max(v[2] for v in fixed['curved-slab']['vertices'])==pytest.approx(3.08)
    assert len({round(fixed['post-'+str(i)]['vertices'][0][0],3) for i in range(4)})>1
    bad=copy.deepcopy(parts);bad['curved-slab']['details']['visual_only']=False
    with pytest.raises(ValueError,match='tepelnou'):f.curved_details(recipe,bad,config)
    config.curved_balconies[0].photo_asset_id='unknown'
    with pytest.raises(ValueError,match='prohlédnutou'):f.curved_details(recipe,parts,config)
