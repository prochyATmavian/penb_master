import copy
import json
import zipfile
import pytest
from fastapi.testclient import TestClient
from backend import document_building as d, building_completion as b, store, replay
from backend.models import Document
from backend.app import app
from backend.geometry import validate


def fixture():
    ref=dict(asset_id='plan',page=1,observation='Measured 10 m dimension on the original plan.',
             uncertainty='Trace error 0.05 m; height remains assumed.',basis='traced')
    sheet=dict(**ref,id='ground',image_size=[1000,1000],anchor=[[.1,.9],[.6,.9]],length_m=10,origin=[.1,.9])
    block=dict(id='ground',name='L-shaped ground floor',trace=dict(sheet_id='ground',points=[[.1,.9],[.6,.9],[.6,.7],[.3,.7],[.3,.4],[.1,.4]]),
               elevation=0,height=3,story=1,reference=ref,roof_kind='flat',roof_reference=ref,
               openings=[dict(id='w1',wall=0,offset=2,width=2,height=1,sill=1,reference=ref)])
    recipe=d.Recipe.model_validate(dict(address='Test street 1',state_date='2021',scope='L-shaped measured drawing, provisional heights and constructions.',
        sheets=[sheet],blocks=[block],warnings=['Unapproved geometry and unknown thermal parameters.']))
    return Document(id='drawing-test',name='Drawing',evidence=[dict(id='plan',kind='document',pages=2,sha256='abc',filename='plan.txt')]),recipe


def test_photo_frame_keeps_real_host_and_does_not_change_aperture_or_thermal_geometry():
    doc,r=fixture();baseline=d.build(d.save(doc,r));ref=r.blocks[0].reference
    r.visual_details=[d.VisualDetail(id='photo-frame',name='Photo traced frame · estimated depth',
        block_id='ground',host_opening_id='w1',center=(2,0,1.5),size=(.06,.04,1),color='#eeeeee',reference=ref)]
    out=d.build(d.save(doc,r));frame=next(p for p in out['parts'] if p['id']=='photo-frame')
    assert frame['details']['host_opening_id']=='w1' and frame['details']['visual_only']
    assert not frame['details']['energy_applied']
    assert {p['id']:p for p in baseline['parts']}=={p['id']:p for p in out['parts'] if p['id']!='photo-frame'}
    for bad in ('missing','ground-wall-0'):
        r.visual_details[0].host_opening_id=bad
        with pytest.raises(ValueError,match='skutečný otvor'):d.save(doc,r)
    r.visual_details[0].host_opening_id='w1';r.visual_details[0].kind='slab'
    with pytest.raises(ValueError,match='skutečný otvor'):d.save(doc,r)


def test_calibration_concavity_aperture_volume_and_readonly():
    doc,recipe=fixture();before=doc.model_dump();draft=d.save(doc,recipe);out=b.build(draft)
    assert doc.model_dump()==before
    assert out['footprint_area_m2']==pytest.approx(64)
    assert out['envelope_closure']['volume_m3']==pytest.approx(192)
    assert all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in out['parts'])
    wall=next(p for p in out['parts'] if p['id']=='ground-wall-0')
    assert wall['closure']['volume_m3']==pytest.approx((10*3-2)*.3)
    assert draft.rooms[0].polygon[3]==(4,4)
    assert not validate(draft)['valid'] and not out['energy_ready']


def test_source_thin_wc_panel_and_short_jamb_are_not_enlarged():
    doc,recipe=fixture();ref=recipe.blocks[0].reference
    # Calibration is 20 m per normalized unit. Both source dimensions are 30 mm.
    recipe.partitions=[d.Partition(id='short-panel',block_id='ground',
        trace=d.Trace(sheet_id='ground',points=[(.2,.8),(.2015,.8)]),reference=ref,thickness_m=.03)]
    out=d.build(d.save(doc,recipe));part=next(p for p in out['parts'] if p['id']=='short-panel')
    xs=[v[0] for v in part['vertices']];ys=[v[1] for v in part['vertices']]
    assert max(xs)-min(xs)==pytest.approx(.03)
    assert max(ys)-min(ys)==pytest.approx(.03)
    assert part['closure']['volume_m3']==pytest.approx(.03*.03*3)
    assert part['closure']['boundary_edges']==part['closure']['nonmanifold_edges']==0
    with pytest.raises(ValueError):
        d.Partition(id='below-supported-dimension',block_id='ground',
            trace=recipe.partitions[0].trace,reference=ref,thickness_m=.009)
    recipe.partitions[0].trace.points=[(.2,.8),(.2004,.8)]
    with pytest.raises(ValueError,match='10 mm'):
        d.save(doc,recipe)


def test_working_room_outline_preserves_holes_and_does_not_change_physical_parts(tmp_path):
    doc,recipe=fixture();before=d.build(d.save(doc,recipe))
    hole=d.Trace(sheet_id='ground',points=[(.15,.75),(.2,.75),(.2,.7),(.15,.7)])
    recipe.room_labels=[d.DrawingLabel(block_id='ground',sheet_id='ground',point=(.25,.85),
        name='Místnost · účel neověřen',outline=recipe.blocks[0].trace,holes=[hole],
        reference=recipe.blocks[0].reference.model_copy(update={'basis':'inferred'}))]
    out=d.build(d.save(doc,recipe));space=out['room_spaces'][0]
    assert out['parts']==before['parts']
    assert len(space['holes'])==1 and space['area_m2']==pytest.approx(63)
    assert space['reference']['basis']=='inferred' and not space['thermal_zone']
    import ifcopenshell
    import ifcopenshell.util.element
    draft=d.save(doc,recipe);draft.building=out;path=tmp_path/'spaces.ifc';b.write_ifc(draft,path)
    exported=ifcopenshell.open(str(path));spaces=exported.by_type('IfcSpace')
    assert len(spaces)==1 and spaces[0].Name==space['name']
    assert len(spaces[0].Representation.Representations[0].Items)==2
    props=ifcopenshell.util.element.get_psets(spaces[0])['Pset_RebuildSpatialDraft']
    assert props['ModelAreaM2']==pytest.approx(63) and not props['ThermalZone'] and not props['HeightVerified']
    recipe.room_labels[0].point=(.175,.725)
    with pytest.raises(ValueError,match='obrys místnosti'):d.save(doc,recipe)
    recipe.room_labels[0].point=(.25,.85);recipe.room_labels[0].reference=None
    with pytest.raises(ValueError,match='zdroj'):d.save(doc,recipe)


def test_circular_window_cuts_round_profile_and_preserves_real_area():
    doc,r=fixture();w=r.blocks[0].openings[0]
    w.width=w.height=.8;w.shape='circular'
    area=d.aperture_profile(w).area
    r.opening_inventory={w.id:area}
    out=d.build(d.save(doc,r))
    wall=next(p for p in out['parts'] if p['id']=='ground-wall-0')
    pane=next(p for p in out['parts'] if p['id']==w.id)
    assert wall['closure']['volume_m3']==pytest.approx((10*3-area)*.3)
    assert pane['closure']['volume_m3']==pytest.approx(area*.036)
    assert pane['details']['shape']=='circular'
    assert not pane['details']['analytical_shape_supported']
    assert area==pytest.approx(3.141592653589793*.4**2,rel=.001)
    assert wall['closure']['boundary_edges']==pane['closure']['boundary_edges']==0
    assert wall['closure']['nonmanifold_edges']==pane['closure']['nonmanifold_edges']==0
    # A bounding-box inventory must not silently certify the larger rectangular cut.
    r.opening_inventory={w.id:.8*.8}
    with pytest.raises(ValueError,match='Inventář otvorů'):d.save(doc,r)
    with pytest.raises(ValueError,match='stejný průměr'):
        d.Aperture(id='bad-circle',wall=0,offset=0,width=.8,height=1,sill=1,shape='circular',reference=w.reference)


def test_inside_display_leaf_stays_inside_wall_without_changing_cut_or_dimensions():
    doc,r=fixture();before=d.build(d.save(doc,r));w=r.blocks[0].openings[0];w.display_anchor='inside'
    out=d.build(d.save(doc,r));pane=next(p for p in out['parts'] if p['id']==w.id)
    assert min(v[1] for v in pane['vertices'])==pytest.approx(0)
    assert max(v[1] for v in pane['vertices'])==pytest.approx(.036)
    assert pane['details']['display_anchor']=='inside' and not pane['details']['display_depth_is_measured']
    assert next(p for p in before['parts'] if p['id']=='ground-wall-0')['vertices']==next(p for p in out['parts'] if p['id']=='ground-wall-0')['vertices']
    r.partitions=[d.Partition(id='thin-wc-host',block_id='ground',thickness_m=.03,trace=d.Trace(sheet_id='ground',points=[(.15,.8),(.2,.8)]),reference=w.reference,openings=[d.Aperture(id='thin-leaf',wall=0,offset=0,width=.8,height=2,sill=0,reference=w.reference,display_anchor='inside')])]
    thin=next(p for p in d.build(d.save(doc,r))['parts'] if p['id']=='thin-leaf')
    assert thin['details']['display_depth_m']==pytest.approx(.03)
    assert max(v[1] for v in thin['vertices'])-min(v[1] for v in thin['vertices'])==pytest.approx(.03)


def test_occupied_sloping_roof_has_measured_thickness_and_thin_gable_ends():
    doc,r=fixture();block=r.blocks[0]
    block.roof_kind='gable';block.roof_rise_m=.15;block.roof_thickness_m=.25;block.roof_attic_present=False
    out=d.build(d.save(doc,r));roofs=[p for p in out['parts'] if p['kind']=='roof']
    assert max(v[2] for p in roofs for v in p['vertices'])==pytest.approx(3.4)
    assert min(v[2] for p in roofs for v in p['vertices'])==pytest.approx(3.0)
    assert not any('-attic-' in p['id'] for p in out['parts'])
    ends=[p for p in out['parts'] if '-gable-end-' in p['id']]
    assert ends and all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in ends)


def test_gable_aperture_cuts_both_wall_meshes_without_an_invented_thermal_opening():
    import numpy as np
    from backend.physical_integrity import assess,projected_union
    doc,recipe=fixture();block=recipe.blocks[0]
    block.trace.points=[(.1,.9),(.6,.9),(.6,.4),(.1,.4)]
    block.roof_kind='gable';block.roof_rise_m=3;block.roof_attic_present=False;block.ridge_axis='x'
    opening=d.Aperture(id='gable-window',kind='window',wall=3,offset=4.5,width=1,height=2,sill=2.5,reference=block.reference)
    block.openings.append(opening)
    draft=d.save(doc,recipe);draft.building=d.build(draft)
    parts={p['id']:p for p in draft.building['parts']}
    pane=parts['gable-window']
    assert pane['details']['requires_thermal_zone'] and not pane['details']['energy_applied']
    assert max(v[2] for v in pane['vertices'])==pytest.approx(4.5)
    assert [o.id for o in draft.rooms[0].openings]==['w1']
    for name,expected in [('ground-wall-3',29.5),('ground-gable-end-3',13.5)]:
        part=parts[name];vertices=np.asarray(part['vertices'])
        assert projected_union(vertices[np.asarray(part['faces'])][:,:,[1,2]]).area==pytest.approx(expected)
    assert assess(draft)['passed']
    opening.offset=.1
    with pytest.raises(ValueError,match='šikmou hranu štítu'):
        d.save(doc,recipe)


def test_measured_corridor_closure_does_not_invent_opaque_lintel():
    doc,r=fixture();ref=r.blocks[0].reference
    r.partitions=[d.Partition(id='door-host',block_id='ground',material_present=False,
        trace=d.Trace(sheet_id='ground',points=[(.15,.8),(.2,.8)]),reference=ref,
        openings=[d.Aperture(id='closure',kind='door',wall=0,offset=0,width=1,height=2.2,sill=0,reference=ref)])]
    draft=d.save(doc,r);out=d.build(draft);draft.building=out
    part=next(p for p in out['parts'] if p['id']=='closure')
    assert not any(p['id']=='door-host' for p in out['parts'])
    assert max(v[2] for v in part['vertices'])-min(v[2] for v in part['vertices'])==pytest.approx(2.2)
    from backend.thermal_zoning import source_lines
    from backend.physical_integrity import assess
    from backend.drawing_comparison import wall_footprints
    from shapely.geometry import Polygon
    assert source_lines(draft,draft.rooms[0],.5)[0]==[]
    sheets,polys=d.prepare(draft,r)
    assert wall_footprints(r,polys,2.8).intersection(Polygon([(1,1),(2,1),(2,3),(1,3)])).area==0
    assert not any(i.get('element_id')=='door-host' for i in assess(draft)['issues'])
    # A genuine opaque partition still retains its lintel with the same door.
    r.partitions[0].material_present=True
    opaque=next(p for p in d.build(d.save(doc,r))['parts'] if p['id']=='door-host')
    assert opaque['closure']['volume_m3']==pytest.approx((3-2.2)*.15)


def test_frame_envelope_is_not_an_aperture_or_thermal_door():
    from backend.thermal_zoning import interior_doors
    doc,r=fixture();ref=r.blocks[0].reference
    r.partitions=[d.Partition(id='frame-host',block_id='ground',material_present=False,
        trace=d.Trace(sheet_id='ground',points=[(.15,.8),(.2,.8)]),reference=ref,
        openings=[d.Aperture(id='frame',kind='door',representation='frame_envelope',wall=0,offset=0,
                            width=1,height=2.25,sill=0,reference=ref)])]
    draft=d.save(doc,r);out=d.build(draft)
    frame=next(p for p in out['parts'] if p['id']=='frame')
    assert frame['kind']=='frame' and frame['details']['representation']=='frame_envelope'
    assert not frame['details']['display_depth_is_measured']
    assert not any(a['id']=='frame' for a in out['apertures'])
    assert not interior_doors(draft,draft.rooms[0])
    r.partitions[0].material_present=True
    with pytest.raises(ValueError,match='Obálka rámu'):d.save(doc,r)


def test_source_floor_thickness_changes_only_slab_extent():
    doc,r=fixture();r.blocks[0].floor_thickness_m=.3
    out=d.build(d.save(doc,r));slab=next(p for p in out['parts'] if p['id']=='ground-floor')
    assert min(v[2] for v in slab['vertices'])==pytest.approx(-.3)
    assert max(v[2] for v in slab['vertices'])==0
    assert slab['closure']['volume_m3']==pytest.approx(64*.3)


def test_rejects_missing_source_page_bad_opening_and_overlapping_masses():
    doc,r=fixture()
    for change in ['source','page','opening','overlap']:
        bad=r.model_copy(deep=True)
        if change=='source':bad.blocks[0].reference.asset_id='missing'
        if change=='page':bad.blocks[0].reference.page=3
        if change=='opening':bad.blocks[0].openings[0].width=20
        if change=='overlap':
            second=bad.blocks[0].model_copy(deep=True);second.id='other';second.openings=[];bad.blocks.append(second)
        with pytest.raises(ValueError):d.save(doc,bad)


def test_stacked_different_outline_no_false_roof_and_source_freshness():
    doc,r=fixture();upper=r.blocks[0].model_copy(deep=True)
    upper.id='upper';upper.name='Upper';upper.elevation=3;upper.openings=[]
    upper.trace.points=[(.1,.9),(.3,.9),(.3,.4),(.1,.4)];r.blocks.append(upper)
    draft=d.save(doc,r);draft.building=b.build(draft)
    assert b.status(draft)['building_current']
    roof=next(p for p in draft.building['parts'] if p['id']=='ground-roof')
    assert roof['closure']['volume_m3']==pytest.approx(24*.15)
    draft.evidence[0]['sha256']='changed'
    assert not b.status(draft)['recipe_current']
    with pytest.raises(ValueError,match='zastaralý'):b.build(draft)


def test_missing_annex_roof_is_detected_without_capping_upper_air_volume():
    from backend.drawing_stairs import audit
    doc,r=fixture();upper=r.blocks[0].model_copy(deep=True)
    upper.id='upper';upper.story=2;upper.elevation=3;upper.openings=[];upper.floor_present=False
    upper.trace.points=[(.1,.9),(.3,.9),(.3,.4),(.1,.4)];r.blocks.append(upper)
    r.blocks[0].roof_kind='none'
    result=audit(r)
    gap=next(i for i in result['issues'] if i['code']=='uncovered_block_top')
    assert gap['block_id']=='ground' and gap['area_m2']==pytest.approx(24)
    assert result['uncovered_top_area_m2']==pytest.approx(24)
    r.blocks[0].roof_kind='flat'
    assert audit(r)['uncovered_top_area_m2']==0
    out=b.build(d.save(doc,r))
    roof=next(p for p in out['parts'] if p['id']=='ground-roof')
    assert roof['closure']['volume_m3']==pytest.approx(24*.15)
    assert not any(p['id']=='upper-floor' for p in out['parts'])
    # A fully covered lower block can legitimately omit its own roof.
    r.blocks[0].roof_kind='none';r.blocks[1].trace=r.blocks[0].trace.model_copy(deep=True)
    assert audit(r)['uncovered_top_area_m2']==0


def test_api_revision_preview_ifc_and_offline_replay(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc,r=fixture()
    source=tmp_path/'evidence'/doc.id/'plan';source.mkdir(parents=True);(source/'plan.txt').write_text('plan')
    import hashlib
    doc.evidence[0]['sha256']=hashlib.sha256(b'plan').hexdigest();doc=store.save(doc)
    with TestClient(app,base_url='http://127.0.0.1:8765') as c:
        base=f'/api/projects/{doc.id}/building/document-recipe'
        body=dict(revision=doc.revision,recipe=r.model_dump());history=store.history(doc.id)
        result=c.post(base+'/preview',json=body);assert result.status_code==200,result.text
        assert store.history(doc.id)==history
        result=c.post(base+'/apply',json=body);assert result.status_code==200,result.text
        saved=store.get(doc.id);assert saved.approved_revision is None
        assert c.post(base+'/apply',json=body).status_code==409
        assert c.get(f'/api/projects/{doc.id}/building/ifc').status_code==200
        bundle=tmp_path/'replay.zip';manifest=replay.export_bundle(saved,bundle)
        assert 'backend/document_building.py' in manifest['files']
        assert replay.shape_signature(b.build(saved))==manifest['geometry_sha256']
        assert not manifest['raw_pipeline']['available']


def test_photographic_detail_is_reproducible_closed_and_has_no_thermal_effect():
    doc,r=fixture();before=d.save(doc,r);base=d.build(before)
    photo=d.Reference(asset_id='photo',page=1,observation='Visible pale facade, white gate and projecting balcony.',
                      uncertainty='Photographic proportions; depth is a disclosed estimate.',basis='inferred')
    doc.evidence.append(dict(id='photo',kind='photo',pages=1,sha256='photo-hash',filename='front.jpg'))
    r.blocks[0].color='#c9ded3';r.blocks[0].color_reference=photo
    r.blocks[0].roof_color='#a56d50';r.blocks[0].roof_color_reference=photo
    r.blocks[0].openings[0].color='#e8e9e4'
    r.visual_details=[d.VisualDetail(id='balcony',name='Balcony slab approximation',block_id='ground',kind='slab',
        center=(2,-.5,2),size=(3,1,.15),rotation_deg=(0,0,30),color='#c9ded3',reference=photo)]
    draft=d.save(doc,r);out=d.build(draft)
    assert draft.rooms==before.rooms
    assert out['envelope_closure']==base['envelope_closure']
    assert out['footprint_area_m2']==base['footprint_area_m2']
    detail=next(p for p in out['parts'] if p['id']=='balcony')
    assert detail['closure']['volume_m3']==pytest.approx(3*1*.15)
    assert detail['closure']['boundary_edges']==detail['closure']['nonmanifold_edges']==0
    assert detail['details']['energy_applied'] is False and detail['details']['visual_only']
    assert detail['source_ids']==['photo']
    assert next(p for p in out['parts'] if p['id']=='ground-roof')['color']=='#a56d50'
    facade=next(p for p in out['parts'] if p['id']=='ground-wall-0')
    assert facade['color']=='#c9ded3' and 'photo' in facade['source_ids']
    assert next(p for p in out['parts'] if p['id']=='w1')['color']=='#e8e9e4'
    assert replay.shape_signature(d.build(Document.model_validate_json(draft.model_dump_json())))==replay.shape_signature(out)
    bad=r.model_copy(deep=True);bad.visual_details[0].reference.asset_id='missing'
    with pytest.raises(ValueError,match='Zdroj'):d.save(doc,bad)


def test_recipe_rebuild_retains_immutable_diagnostics_without_refreshing_source_review():
    from test_drawing_stairs import stair_fixture
    doc,recipe=stair_fixture()
    doc.reconstruction={'diagnostic_audit':{'snapshot_id':'original','geometry_sha256':'old','issues':[{'id':'one'}],'reviews':[]},
        'drawing_workspace':{'geometry_signature':'old','note':'retained source tracing'}}
    before=doc.model_dump()
    rebuilt=d.save(doc,recipe)
    assert rebuilt.reconstruction['diagnostic_audit']==doc.reconstruction['diagnostic_audit']
    assert rebuilt.reconstruction['drawing_workspace']['geometry_signature']=='old'
    assert doc.model_dump()==before and rebuilt.approved_revision is None
