import pytest
from backend import document_building as db,thermal_zoning as tz,document_circulation as dc
from backend.models import Document
from test_drawing_stairs import stair_fixture

def model():
    doc,r=stair_fixture();draft=db.save(doc,r);draft.building=db.build(draft)
    return Document.model_validate(tz.preview(draft,infer_doorways=False)['preview_document'])

def request(doc):
    r=db.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters'])
    r.stairs[0].thermal_connection=db.StairThermalConnection(lower_cell_id='ground_zone-01',upper_cell_id='upper_zone-01',mixing_ach=.5,note='Explicit operational estimate, no measured stair airflow or source airflow calculation available.')
    # Unequal, directly entered landing levels must not be replaced by half rise.
    r.stairs[0].flights[0].end_fraction=.6;r.stairs[0].flights[1].start_fraction=.6;r.stairs[0].landings[0].fraction=.6
    return dc.Request(revision=doc.revision,recipe=r)

def test_actual_reciprocal_opening_area_closure_levels_and_no_input_mutation():
    doc=model();before=doc.model_dump();req=request(doc);p=dc.preview(doc,req)
    assert doc.model_dump()==before and p['geometry']['geometry_enclosure']['closed']
    c=p['report']['connections'][0]
    assert c['areas_m2']['floor']==pytest.approx(13.5) and c['areas_m2']['ceiling']==pytest.approx(13.5)
    assert c['reciprocal'] and c['correct_owners'] and c['mixing_basis']=='estimated'
    new=dc.apply(doc,dc.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    landing=next(x for x in new.building['parts'] if 'landing' in x['id'])
    assert max(v[2] for v in landing['vertices'])==pytest.approx(1.8)
    assert dc.audit(new)['ready_for_assumed_operational_model'] and new.approved_revision is None
    from backend.scan_stairs import analyse
    assert analyse(new)['vertical_circulation']['thermal_ready']
    assert new.evidence==doc.evidence

def test_flag_cannot_hide_wrong_cell_stale_revision_or_non_stair_change():
    doc=model();req=request(doc)
    bad=req.model_copy(deep=True);bad.recipe.stairs[0].thermal_connection.upper_cell_id='missing'
    with pytest.raises(ValueError,match='návaznost'):dc.preview(doc,bad)
    bad=req.model_copy(deep=True);bad.recipe.blocks[0].height=4
    with pytest.raises(ValueError,match='jiné části'):dc.preview(doc,bad)
    with pytest.raises(ValueError,match='Náhled'):dc.apply(doc,dc.Apply(**req.model_dump(),preview_sha256='wrong'))
    doc.zoning['vertical_circulation']['thermal_ready']=True
    assert dc.audit(doc)['issues']


def test_partial_repair_preserves_unresolved_connections_and_hash_guards_mode():
    doc=model();req=request(doc);req.allow_incomplete=True
    req.recipe.stairs[0].thermal_connection.upper_cell_id='missing'
    p=dc.preview(doc,req)
    assert p['report']['issues']
    new=dc.apply(doc,dc.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    assert dc.audit(new)['issues'] and new.approved_revision is None
    bad=req.model_copy(deep=True);bad.recipe.blocks[0].height=4
    with pytest.raises(ValueError,match='jiné části'):dc.preview(doc,bad)


def test_two_real_ports_between_same_zones_share_one_explicit_exchange(monkeypatch):
    from backend.energy import epjson
    from backend import source_data
    doc,r=stair_fixture();second=r.stairs[0].model_copy(deep=True);second.id='second-stair'
    for trace in [*(f.trace for f in second.flights),*(l.trace for l in second.landings),second.upper_opening]:
        trace.points=[(x,y-.175) for x,y in trace.points]
    r.stairs.append(second);draft=db.save(doc,r);draft.building=db.build(draft)
    doc=Document.model_validate(tz.preview(draft,infer_doorways=False)['preview_document'])
    req=dc.Request(revision=doc.revision,recipe=r)
    for s in req.recipe.stairs:
        s.thermal_connection=db.StairThermalConnection(lower_cell_id='ground_zone-01',upper_cell_id='upper_zone-01',mixing_ach=.5,
            note='Single common exchange assumption for both source-traced disjoint ports; not measured airflow.')
    with pytest.raises(ValueError,match='společně'):dc.preview(doc,req)
    for s in req.recipe.stairs:s.thermal_connection.exchange_group_id='common-pair'
    p=dc.preview(doc,req)
    assert len(p['report']['connections'])==2 and len(p['report']['exchange_groups'])==1
    group=p['report']['exchange_groups'][0]
    assert group['area_m2']==pytest.approx(27)
    assert group['areas_m2']==pytest.approx(dict(floor=27,ceiling=27))
    assert group['mixing_ach']==.5 and group['reciprocal']
    new=dc.apply(doc,dc.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    monkeypatch.setattr(source_data,'require_ready',lambda _:None)
    model,_=epjson(new,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    assert list(model['Construction:AirBoundary'])==['stair-air-common-pair']
    assert model['Construction:AirBoundary']['stair-air-common-pair']['simple_mixing_air_changes_per_hour']==.5
    req.recipe.stairs[1].thermal_connection.mixing_ach=.8
    with pytest.raises(ValueError,match='shodnou'):dc.preview(doc,req)

def test_cached_geometry_does_not_reuse_changed_stairs_or_mutable_results():
    from backend.energy_surfaces import compile_surfaces
    doc=model();q=request(doc);p=dc.preview(doc,q);new=dc.apply(doc,dc.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
    first=compile_surfaces(new);first['horizontal'].clear()
    assert compile_surfaces(new)['horizontal']
    changed=new.model_copy(deep=True);changed.reconstruction['document_recipe']['parameters']['stairs'][0]['thermal_connection']=None
    assert not any(f['construction'].startswith('stair-air-') for f in compile_surfaces(changed)['horizontal'])
    assert any(f['construction'].startswith('stair-air-') for f in compile_surfaces(new)['horizontal'])

def test_enclosure_uses_actual_export_precision_but_rejects_real_missing_faces():
    from backend.energy_surfaces import compile_surfaces,enclosure
    doc=model();compiled=compile_surfaces(doc)
    # Arithmetic roundoff at one original vertex is below the emitter's
    # micrometre serialization; it must not become a fake four-edge opening.
    compiled['horizontal'][0]['vertices'][0][0]+=1e-13
    assert enclosure(doc,compiled)['closed']
    compiled['horizontal'].pop(0)
    with pytest.raises(ValueError,match='Neuzavřená'):enclosure(doc,compiled)

def test_native_input_uses_reviewed_airflow_once_per_zone_pair_and_excludes_void_floor(monkeypatch):
    from backend.energy import epjson
    from backend import source_data
    doc=model();req=request(doc);p=dc.preview(doc,req);doc=dc.apply(doc,dc.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    # Source inventory is covered separately; this verifies the real emitter.
    monkeypatch.setattr(source_data,'require_ready',lambda d:None)
    p,_=epjson(doc,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    key='stair-air-u-stair'
    assert p['Construction:AirBoundary'][key]['simple_mixing_air_changes_per_hour']==.5
    assert len([s for s in p['BuildingSurface:Detailed'].values() if s['construction_name']==key])==2
    upper=next(x for x in p.mesh_repair['zone_quantities'] if x['zone_id']=='upper_zone-01')
    assert upper['net_floor_area_m2']==pytest.approx(80-13.5)

def test_offline_replay_compares_stair_coordinates_after_json_roundtrip(tmp_path,monkeypatch):
    import hashlib,json,subprocess,sys,zipfile
    from backend import store,replay
    raw=b'original two-storey drawing'
    doc,r=stair_fixture();doc.evidence[0]['sha256']=hashlib.sha256(raw).hexdigest()
    draft=db.save(doc,r);draft.building=db.build(draft)
    doc=Document.model_validate(tz.preview(draft,infer_doorways=False)['preview_document'])
    q=request(doc);p=dc.preview(doc,q);doc=dc.apply(doc,dc.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
    monkeypatch.setattr(store,'DATA',tmp_path/'data')
    source=store.DATA/'evidence'/doc.id/'plan'/'plan.txt'
    source.parent.mkdir(parents=True);source.write_bytes(raw)
    bundle=tmp_path/'replay.zip';manifest=replay.export_bundle(doc,bundle)
    extracted=tmp_path/'extracted'
    with zipfile.ZipFile(bundle) as z:z.extractall(extracted)
    # The actual hash-verified CLI must accept JSON arrays without dropping
    # the checked stair geometry, reciprocal faces, or construction report.
    result=subprocess.run([sys.executable,str(extracted/'scripts/replay_building.py'),'--bundle',str(extracted),'--output',str(tmp_path/'reproduced')],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    report=json.loads(result.stdout)
    assert report['geometry_matches'] and report['analytical_openings_match']
    assert report['geometry_sha256']==manifest['geometry_sha256']
    reproduced=json.loads((tmp_path/'reproduced'/'analytical-openings.json').read_text())
    connection=reproduced['document_stair_connections']['connections'][0]
    assert connection['reciprocal'] and connection['correct_owners']
    assert connection['areas_m2']['floor']==pytest.approx(13.5)


def test_reviewed_air_subset_preserves_closed_compartment_and_rejects_leaks():
    from backend.models import Room
    doc=model();req=request(doc)
    # Synthetic closed neighbour occupies one half of the original stair hole.
    from shapely.geometry import Polygon,box
    sheets={s.id:s for s in req.recipe.sheets}
    physical=Polygon(db.points(req.recipe.stairs[0].upper_opening,sheets));x0,y0,x1,y1=physical.bounds
    mid=(y0+y1)/2;closed=physical.intersection(box(x0,mid,x1,y1));air=physical.difference(closed)
    low=next(z for z in doc.thermal_zones if z.id=='ground_zone-01')
    remaining=Polygon(low.polygon).difference(closed)
    low.polygon=list(remaining.exterior.coords)[:-1];low.holes=[list(q.coords)[:-1] for q in remaining.interiors]
    doc.thermal_zones.append(Room(id='closed',name='Closed cupboard under stair',polygon=list(closed.exterior.coords)[:-1],height=low.height,elevation=low.elevation,source_room_id='ground',story=1))
    sh=sheets[req.recipe.stairs[0].upper_opening.sheet_id]
    import numpy as np
    # Affine inverse calibration; inputs remain actual drawing coordinates.
    origin=np.asarray(db.points(db.Trace(sheet_id=sh.id,points=[(0,0),(0,0)]),sheets)[0]);u=np.asarray(db.points(db.Trace(sheet_id=sh.id,points=[(1,0),(1,0)]),sheets)[0])-origin;v=np.asarray(db.points(db.Trace(sheet_id=sh.id,points=[(0,1),(0,1)]),sheets)[0])-origin
    trace=db.Trace(sheet_id=sh.id,points=[tuple(np.linalg.solve(np.column_stack([u,v]),np.asarray(q)-origin)) for q in list(air.exterior.coords)[:-1]])
    t=req.recipe.stairs[0].thermal_connection;t.air_opening=trace;t.air_reference=req.recipe.stairs[0].reference.model_copy(update={'basis':'inferred'});t.sealed_lower_cell_ids=['closed']
    doc.reconstruction['document_recipe']['parameters']=req.recipe.model_dump(mode='json')
    report=dc.interfaces(doc);assert not report['issues'],report['issues']
    c=report['connections'][0];assert c['area_m2']==pytest.approx(physical.area/2)
    assert c['sealed_projection_area_m2']==pytest.approx(physical.area/2) and c['sealed_lower_cell_ids']==['closed']
    # Multiple explicit pieces remain one zone-pair airflow, not duplicated ACH.
    t.air_opening=None;t.air_openings=[trace]
    doc.reconstruction['document_recipe']['parameters']=req.recipe.model_dump(mode='json')
    assert not dc.interfaces(doc)['issues']
    t.air_openings=[trace,trace];doc.reconstruction['document_recipe']['parameters']=req.recipe.model_dump(mode='json')
    assert dc.interfaces(doc)['issues']
    t.air_openings=[];t.air_opening=trace

    t.sealed_lower_cell_ids=[];doc.reconstruction['document_recipe']['parameters']=req.recipe.model_dump(mode='json');assert dc.interfaces(doc)['issues']
    t.sealed_lower_cell_ids=['closed'];t.air_opening=req.recipe.stairs[0].upper_opening;doc.reconstruction['document_recipe']['parameters']=req.recipe.model_dump(mode='json');assert dc.interfaces(doc)['issues']


def test_raised_entry_requires_explicit_gross_interface_and_preserves_local_start():
    doc=model();q=request(doc);s=q.recipe.stairs[0];s.lower_start_m=1.35
    for f in s.flights:f.risers=5
    with pytest.raises(ValueError,match='samostatný zdrojový průřez'):dc.preview(doc,q)
    s.thermal_connection.air_opening=s.upper_opening.model_copy(deep=True)
    s.thermal_connection.air_reference=s.reference.model_copy(update={'basis':'inferred'})
    p=dc.preview(doc,q)
    assert not p['report']['issues']
    new=dc.apply(doc,dc.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
    flight=next(p for p in new.building['parts'] if p['id'].endswith('flight-1'))
    assert flight['details']['lower_z']==pytest.approx(1.35)
    assert p['report']['connections'][0]['elevation_m']==3
