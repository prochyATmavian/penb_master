import pytest
from fastapi.testclient import TestClient
from backend import document_openings as op,document_building as db,photo_evidence,thermal_zoning,zone_editing,store
from backend.models import Document
from backend.app import app
from test_roof_openings import model


def request(d):
    r=db.Recipe.model_validate(d.reconstruction['document_recipe']['parameters'])
    r.blocks[0].openings[0].width=1.5;r.blocks[0].openings[0].label='Correct sourced door/window label'
    return op.Request(revision=d.revision,recipe=r)


def test_preview_apply_preserves_topology_merges_metadata_and_source():
    d=model();ids=[r.id for r in d.thermal_zones]
    group=dict(id='joined',name='Common heating circuit',reason='Shared circuit, preserve actual original cell surfaces.',member_ids=ids)
    d=zone_editing.compose(d,d.thermal_zones,[group]);d.reconstruction['custom_history']=['previous actual operation']
    before=d.model_dump();req=request(d);p=op.preview(d,req)
    assert d.model_dump()==before and p['report']['geometry_enclosure']['closed']
    new=op.apply(d,op.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    assert new.zoning['merge_groups']==d.zoning['merge_groups']
    assert len(new.zoning['base_zones'])==2 and len(new.thermal_zones)==1
    assert new.reconstruction['custom_history']==['previous actual operation']
    assert new.evidence==d.evidence and new.approved_revision is None
    assert next(x for x in new.building['parts'] if x['id']=='w1')['name']=='Correct sourced door/window label'
    bad=req.model_copy(deep=True);bad.recipe.blocks[0].height=4
    with pytest.raises(ValueError,match='nesmí měnit'):op.preview(d,bad)
    bad=req.model_copy(deep=True);bad.revision+=1
    with pytest.raises(ValueError,match='revizí'):op.preview(d,bad)
    with pytest.raises(ValueError,match='změnil'):op.apply(d,op.Apply(**req.model_dump(),preview_sha256='wrong'))


def test_actual_api_schema_readonly_preview_and_guarded_save(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model());req=request(d)
    c=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}/building/opening-repair'
    a=c.get(url);assert a.status_code==200,a.text
    h=store.history(d.id);p=c.post(url+'/preview',json=req.model_dump());assert p.status_code==200,p.text
    assert store.history(d.id)==h
    body=dict(**req.model_dump(),preview_sha256=p.json()['preview_sha256'])
    a=c.post(url+'/apply',json=body);assert a.status_code==200,a.text
    assert store.get(d.id).revision==d.revision+1
    assert c.post(url+'/apply',json=body).status_code==409


def test_mark_on_real_photo_removes_exact_opening_and_preserves_source_inventory_history():
    d=model()
    recipe=db.Recipe.model_validate(d.reconstruction['document_recipe']['parameters'])
    recipe.opening_inventory={'w1':2}
    d=db.save(d,recipe);d.building=db.build(d)
    d=Document.model_validate(thermal_zoning.preview(d,infer_doorways=False)['preview_document'])
    d.evidence.append(dict(id='facade-photo',filename='facade.png',kind='photo',sha256='a'*64,actual_state_photo=True))
    mark=photo_evidence.Annotation(asset_id='facade-photo',part_id='w1',absent_in_reality=True,depicted_state='existing')
    d=photo_evidence.change(d,photo_evidence.Change(revision=d.revision,evidence_sha256=photo_evidence.signature(d),annotation=mark))
    bad_recipe=recipe.model_copy(deep=True);bad_recipe.blocks[0].openings=[];bad_recipe.opening_inventory={}
    with pytest.raises(ValueError,match='původní zdrojový inventář'):
        op.preview(d,op.Request(revision=d.revision,recipe=bad_recipe))
    request=op.Request(revision=d.revision,recipe=recipe,photo_absence_ids=[mark.id])
    preview=op.preview(d,request)
    assert [change['id'] for change in preview['changes']]==['w1']
    assert preview['changes'][0]['after'] is None
    assert preview['report']['geometry_enclosure']['closed']
    assert preview['photo_absences'][0]['previous_inventory_area_m2']==2
    assert preview['photo_absences'][0]['asset_id']=='facade-photo'
    proposed=d.model_copy(update={'source_data':{'model_context':{'state':'proposed'}}})
    with pytest.raises(ValueError,match='návrhového stavu'):
        op.preview(proposed,request)
    corrected=op.apply(d,op.Apply(**request.model_dump(),preview_sha256=preview['preview_sha256']))
    assert 'w1' not in {p['id'] for p in corrected.building['parts']}
    assert all(o.id!='w1' for z in corrected.thermal_zones for o in z.openings)
    assert corrected.evidence==d.evidence
    assert corrected.photo_evidence==d.photo_evidence
    assert photo_evidence.state(corrected)['annotations'][0]['resolved_by_repair']


def test_rooflight_changes_are_in_actual_preview_diff():
    d=model();req=request(d);req.recipe.rooflights[0].rise_m=.6
    p=op.preview(d,req)
    change=next(c for c in p['changes'] if c['id']=='sky')
    assert change['before']['rise_m']==.4 and change['after']['rise_m']==.6
    assert p['report']['rooflights']['projected_area_m2']==pytest.approx(12)


def test_facade_azimuth_uses_registered_true_north_instead_of_default_settings():
    d=model();d.settings.north=0;d.site_context={'registration':{'north_deg':106.896}}
    # Fixture first CCW edge heads east: outward normal is south, then true-north rotation.
    a=op.audit(d);assert a['facade_openings'][0]['azimuth_deg']==pytest.approx(286.896)
    a=op.audit(d,north_deg=80);assert a['facade_openings'][0]['azimuth_deg']==pytest.approx(260)


def test_replay_includes_actual_analytical_openings_and_assignments():
    from backend.replay import verify_document_openings
    r=verify_document_openings(model())
    assert r['available'] and r['rooflight_count']==1 and r['rooflight_subsurfaces']==2
    assert r['enclosure']['closed'] and r['not_a_simulation']
    assert r['projected_rooflight_area_m2']==pytest.approx(12)


def test_partition_double_leaf_repair_preserves_cells_and_rejects_wall_changes():
    from backend.models import Document
    from backend import thermal_zoning as tz
    from backend.replay import verify_document_openings
    d=model();r=db.Recipe.model_validate(d.reconstruction['document_recipe']['parameters'])
    ref=r.partitions[0].reference
    r.partitions[0].openings=[db.Aperture(id='leaf-a',kind='door',wall=0,offset=2,width=1,height=2.1,reference=ref),
                             db.Aperture(id='leaf-b',kind='door',wall=0,offset=3,width=1,height=2.1,reference=ref)]
    d=db.save(d,r);d.building=db.build(d)
    d=Document.model_validate(tz.preview(d,infer_doorways=False)['preview_document'])
    before=d.model_dump();r.partitions[0].openings=[db.Aperture(id='double-door',kind='door',wall=0,offset=2,width=2,height=2.1,reference=ref)]
    req=op.Request(revision=d.revision,recipe=r);p=op.preview(d,req)
    assert d.model_dump()==before
    assert {c['id'] for c in p['changes']}=={'leaf-a','leaf-b','double-door'}
    added=next(c for c in p['changes'] if c['id']=='double-door')
    assert added['before'] is None and added['after']['host_kind']=='partition'
    assert added['after']['host_id']=='partition'
    new=op.apply(d,op.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    assert set(new.reconstruction['opening_repair_history'][-1]['changed_ids'])=={'leaf-a','leaf-b','double-door'}
    assert [z.id for z in new.thermal_zones]==[z.id for z in d.thermal_zones]
    assert [(z.polygon,z.height,z.elevation) for z in new.thermal_zones]==[(z.polygon,z.height,z.elevation) for z in d.thermal_zones]
    panes=[o for z in new.thermal_zones for o in z.openings if o.id=='double-door']
    assert len(panes)==1 and panes[0].width==2
    assert verify_document_openings(new)['apertures']['openings']>0
    bad=req.model_copy(deep=True);bad.recipe.partitions[0].thickness_m+=.1
    with pytest.raises(ValueError,match='nesmí měnit'):op.preview(d,bad)
    bad=req.model_copy(deep=True);bad.recipe.partitions[0].trace.points[0]=(.34,.9)
    with pytest.raises(ValueError,match='nesmí měnit'):op.preview(d,bad)
