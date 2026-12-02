import copy
import pytest
from shapely.geometry import Polygon
from backend import document_building as d, drawing_stairs, thermal_zoning
from backend.models import Document
from test_document_building import fixture


def stair_fixture():
    doc,r=fixture();r.sheets[0].story=1;r.blocks[0].story=1
    r.blocks[0].trace.points=[(.1,.9),(.6,.9),(.6,.5),(.1,.5)]
    sheet=r.sheets[0].model_copy(deep=True);sheet.id='upper-sheet';sheet.story=2;sheet.page=2;r.sheets.append(sheet)
    upper=r.blocks[0].model_copy(deep=True);upper.id='upper';upper.story=2;upper.elevation=3;upper.openings=[]
    upper.trace.sheet_id=sheet.id;upper.reference.page=2;r.blocks.append(upper)
    def trace(q):return dict(sheet_id='ground',points=[(.1+.05*x,.9-.05*y) for x,y in q])
    stair=dict(id='u-stair',name='Two flights from a reviewed plan',lower_block_id='ground',upper_block_id='upper',
        reference=r.blocks[0].reference.model_dump(),level_reference=upper.reference.model_dump(),
        dimension_note='XY from the reviewed plan; rise 3 m and ten risers per flight remain explicit estimates.',
        flights=[dict(trace=trace([(6,2),(2,2)]),width_m=1.2,risers=10,start_fraction=0,end_fraction=.5),
                 dict(trace=trace([(2,3.5),(6,3.5)]),width_m=1.2,risers=10,start_fraction=.5,end_fraction=1)],
        landings=[dict(trace=trace([(1,1.4),(2,1.4),(2,4.1),(1,4.1)]),fraction=.5)],
        upper_opening=dict(sheet_id='upper-sheet',points=trace([(1,1.4),(6,1.4),(6,4.1),(1,4.1)])['points']))
    r.stairs=[d.DrawingStair.model_validate(stair)]
    return doc,r


def test_source_bound_maintenance_head_does_not_invent_an_ordinary_stair():
    doc,r=stair_fixture();r.stairs=[]
    assert any(i['code']=='missing_stair' for i in drawing_stairs.audit(r)['issues'])
    from backend.scan_stairs import analyse
    ordinary=d.save(doc,r);ordinary.building=d.build(ordinary)
    assert analyse(ordinary)['missing_connections']==[dict(lower_story=1,upper_story=2,status='missing')]
    head=r.blocks[1];head.vertical_access='maintenance_only';head.access_reference=head.reference
    assert not any(i['code']=='missing_stair' for i in drawing_stairs.audit(r)['issues'])
    draft=d.save(doc,r);draft.building=d.build(draft)
    out=thermal_zoning.preview(draft,infer_doorways=False)['preview_document']
    assert out['building']['parts']==draft.building['parts']
    assert out['zoning']['vertical_circulation']['missing_connections']==[]
    assert out['zoning']['vertical_circulation']['maintenance_access'][0]['block_id']=='upper'
    public=analyse(Document.model_validate(out))
    assert not public['missing_connections']
    assert public['vertical_circulation']['maintenance_access'][0]['block_id']=='upper'
    assert not out['zoning']['vertical_circulation']['connections']
    head.access_reference=None
    with pytest.raises(ValueError,match='údržbový'):d.Block.model_validate(head.model_dump())


def test_raised_start_uses_local_landing_without_fabricating_a_lower_flight():
    doc,r=stair_fixture();s=r.stairs[0];s.lower_start_m=1.35
    for f in s.flights:f.risers=5
    out=d.build(d.save(doc,r));parts=[p for p in out['parts'] if p['kind']=='stair']
    assert len(parts)==3 and all(p['details']['lower_z']==pytest.approx(1.35) for p in parts)
    assert parts[0]['details']['riser_m']==pytest.approx(.165)
    assert min(v[2] for p in parts for v in p['vertices'])==pytest.approx(1.35-.16)
    s.lower_start_m=3
    with pytest.raises(ValueError,match='Nástup'):d.save(doc,r)


def test_exterior_route_reaches_roof_terrace_and_cuts_roof_without_cutting_ground_floor():
    doc,r=stair_fixture();r.blocks=r.blocks[:1];r.blocks[0].openings=[]
    def trace(ps):return d.Trace(sheet_id='ground',points=[(.1+.05*x,.9-.05*y) for x,y in ps])
    s=r.stairs[0];s.external=True;s.destination='roof';s.upper_block_id='ground'
    s.flights[0].trace=trace([(12,-1),(9,-1)])
    s.flights[1].trace=trace([(9,-1),(9,1)])
    for f in s.flights:f.width_m=.8
    s.landings=[]
    s.upper_opening=trace([(8.6,-1.4),(12,-1.4),(12,-.6),(9.4,-.6),(9.4,1),(8.6,1)])
    draft=d.save(doc,r);draft.building=d.build(draft)
    link=draft.building['level_connections'][0]
    assert link['external'] and link['upper_z']==pytest.approx(3.15)
    floor=next(p for p in draft.building['parts'] if p['id']=='ground-floor')
    assert floor['details']['stair_opening_area_m2']==0
    roof=next(p for p in draft.building['parts'] if p['id']=='ground-roof')
    assert roof['closure']['volume_m3']==pytest.approx((80-.8)*.15)
    from backend.physical_integrity import assess
    physical=assess(draft)
    assert physical['floor_checks'][0]['required_area_m2']==80
    check=next(x for x in physical['roof_checks'] if x['block_id']=='ground')
    assert check['external_stair_cut_area_m2']==pytest.approx(.8)
    assert check['uncovered_area_m2']==0
    s.flights[1].trace=trace([(9,-1),(11,1)])
    s.upper_opening=trace([(8,-2),(13,-2),(13,2),(8,2)])
    with pytest.raises(ValueError,match='nedosahuje'):d.save(doc,r)


def test_source_start_platform_is_modelled_at_the_raised_landing_level():
    doc,r=stair_fixture();s=r.stairs[0];s.lower_start_m=1.35
    for f in s.flights:f.risers=5
    start=d.DrawingLanding(trace=d.Trace(sheet_id='ground',points=[(.4,.83),(.45,.83),(.45,.77),(.4,.77)]),fraction=0)
    s.landings.append(start);out=d.build(d.save(doc,r));p=next(p for p in out['parts'] if p['id']=='u-stair-landing-2')
    assert max(v[2] for v in p['vertices'])==pytest.approx(1.35)
    assert p['kind']=='stair' and p['closure']['boundary_edges']==0


def test_two_flights_landing_real_slab_cut_and_display_remain_unapproved():
    doc,r=stair_fixture();before=doc.model_dump();draft=d.save(doc,r);draft.building=d.build(draft)
    stairs=[p for p in draft.building['parts'] if p['kind']=='stair']
    assert len(stairs)==3 and all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in stairs)
    floor=next(p for p in draft.building['parts'] if p['id']=='upper-floor')
    assert floor['details']['stair_opening_area_m2']==pytest.approx(13.5)
    assert draft.building['level_connections'][0]['upper_z']==3
    z=thermal_zoning.preview(draft,infer_doorways=False)
    assert z['report']['display_floor_regions']['upper_zone-01'][0]['holes']
    assert any('proudění' in e['message'] for e in z['validation']['errors'])
    assert doc.model_dump()==before and draft.approved_revision is None


def test_stair_flight_gap_and_missing_source_cannot_be_hidden():
    doc,r=stair_fixture()
    for bad in ['flight','source','hole']:
        q=r.model_copy(deep=True)
        if bad=='flight':q.stairs[0].flights[1].start_fraction=.6
        if bad=='source':q.stairs[0].level_reference.asset_id='missing'
        if bad=='hole':q.stairs[0].upper_opening.points=[(.11,.89),(.12,.89),(.12,.88),(.11,.88)]
        with pytest.raises(ValueError):d.save(doc,q)


def test_wrong_floor_sheet_and_traced_page_references_are_rejected():
    doc,r=stair_fixture()
    q=r.model_copy(deep=True);q.blocks[1].trace.sheet_id='ground'
    with pytest.raises(ValueError,match='jiného podlaží'):d.save(doc,q)
    q=r.model_copy(deep=True);q.blocks[0].reference.page=2
    with pytest.raises(ValueError,match='reference'):d.save(doc,q)


def test_audit_flags_missing_source_reviews_entrances_and_stairs():
    doc,r=stair_fixture();r.stairs=[]
    result=drawing_stairs.audit(r)
    assert {'floor_not_reviewed','missing_stair','missing_entrance'}<={i['code'] for i in result['issues']}
    assert not result['complete']


def test_air_volume_without_a_floor_does_not_render_a_false_slab():
    doc,r=stair_fixture();r.stairs=[];r.blocks[1].floor_present=False
    draft=d.save(doc,r);draft.building=d.build(draft)
    assert not any(p['id']=='upper-floor' for p in draft.building['parts'])
    z=thermal_zoning.preview(draft,infer_doorways=False)
    assert z['report']['display_floor_regions']['upper_zone-01']==[]


def test_ifc_has_two_flights_and_a_semantic_landing(tmp_path):
    import ifcopenshell
    from backend.building_completion import write_ifc
    doc,r=stair_fixture();draft=d.save(doc,r);draft.building=d.build(draft)
    path=tmp_path/'stairs.ifc';write_ifc(draft,path);model=ifcopenshell.open(str(path))
    assert len(model.by_type('IfcStairFlight'))==2
    assert all(p.NumberOfRisers==10 for p in model.by_type('IfcStairFlight'))
    assert len([p for p in model.by_type('IfcSlab') if p.PredefinedType=='LANDING'])==1


def test_only_explicit_open_air_volume_can_merge_across_floors():
    from backend import zone_editing
    from backend.geometry import area,room_volume
    doc,r=stair_fixture();r.stairs=[];r.blocks[1].floor_present=False
    draft=d.save(doc,r);draft.building=d.build(draft)
    zoned=type(doc).model_validate(thermal_zoning.preview(draft,infer_doorways=False)['preview_document'])
    ids=[x.id for x in zoned.thermal_zones]
    merged=zone_editing.merge(zoned,ids,'Open hall','Documented upper air volume has no intervening slab.',True)
    assert len(merged.thermal_zones)==1
    assert area(merged.thermal_zones[0])==pytest.approx(80)
    assert room_volume(merged,merged.thermal_zones[0])==pytest.approx(480)
    bad=zoned.model_copy(deep=True);bad.reconstruction['document_recipe']['parameters']['blocks'][1]['floor_present']=True
    with pytest.raises(ValueError):zone_editing.compose(bad,bad.thermal_zones,merged.zoning['merge_groups'])


def test_stacked_composite_keeps_openings_that_cannot_be_flattened():
    from backend import zone_editing
    doc,r=stair_fixture();r.stairs=[];r.blocks[1].floor_present=False
    r.blocks[1].trace.points=[(.095,.905),(.25,.905),(.25,.5),(.095,.5)]
    draft=d.save(doc,r);draft.building=d.build(draft)
    zoned=type(doc).model_validate(thermal_zoning.preview(draft,infer_doorways=False)['preview_document'])
    before=[x.model_dump(mode='json') for x in zoned.thermal_zones]
    merged=zone_editing.merge(zoned,[x.id for x in zoned.thermal_zones],'Open hall','Upper air volume without a slab, original openings retained.',True)
    assert merged.zoning['base_zones']==before
    recorded=merged.zoning['composite_zones'][0]['source_openings']
    assert any(x['opening']['id']=='w1' for x in recorded)
    assert not any(x['id']=='w1' for x in merged.zoning['removed_internal_openings'])


def test_source_aperture_area_must_survive_a_floor_split():
    doc,r=stair_fixture();r.stairs=[]
    low=r.blocks[0].openings[0];low.source_opening_id='original';low.height=.5;low.sill=2.5
    high=low.model_copy(deep=True);high.id='upper-pane';high.height=.5;high.sill=0;r.blocks[1].openings=[high]
    r.opening_inventory={'original':2.0}
    draft=d.save(doc,r);draft.building=d.build(draft)
    assert {p['source_opening_id'] for p in draft.building['apertures']}=={'original'}
    r.blocks[1].openings=[]
    with pytest.raises(ValueError,match='Inventář'):d.save(doc,r)
