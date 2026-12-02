"""Gross analytical measurement planes must never enlarge physical walls."""
import pytest
from backend import document_building as db, thermal_zoning as tz, physical_integrity as pi
from backend.models import Document
from test_document_partition_spans import fixture


def model():
    doc, recipe=fixture(height_m=3.82)
    doc=db.save(doc,recipe);doc.building=db.build(doc)
    return doc


def frame():
    return dict(host=dict(clear_height_m=3.82,source_refs=[dict(asset_id='plan',page=1)],
        note='Source clear height with separate 0.18 m floor package; gross analytical boundary remains unapproved.'))


def test_explicit_clear_height_frame_keeps_all_physical_meshes_and_recipe():
    doc=model();before=doc.model_dump()
    out=tz.preview(doc,infer_doorways=False,document_storey_frames=frame())
    draft=Document.model_validate(out['preview_document'])
    assert len(draft.thermal_zones)==2
    assert all(z.height==4 for z in draft.thermal_zones)
    assert draft.building==doc.building
    assert draft.reconstruction==doc.reconstruction
    wall=next(p for p in draft.building['parts'] if p['id']=='wall')
    assert max(v[2] for v in wall['vertices'])==pytest.approx(10.82)
    assert 'NOT extended' in draft.zoning['boundary_convention_note']
    assert draft.zoning['parameters']['document_storey_frames']==frame()
    assert doc.model_dump()==before
    assert pi.assess(draft)['passed']


@pytest.mark.parametrize('tamper',['raised','short','wrong_source','missing_note'])
def test_frame_does_not_accept_an_arbitrary_partial_wall_or_missing_source(tamper):
    doc=model();f=frame()
    if tamper=='raised':
        doc.reconstruction['document_recipe']['parameters']['partitions'][0]['bottom_m']=.01
        doc.reconstruction['document_recipe']['parameters']['partitions'][0]['height_m']=3.81
    elif tamper=='short':f['host']['clear_height_m']=2
    elif tamper=='wrong_source':f['host']['source_refs'][0]['asset_id']='absent'
    else:f['host']['note']=''
    with pytest.raises(ValueError):tz.preview(doc,infer_doorways=False,document_storey_frames=f)


def test_full_height_source_wall_is_still_checked_after_analytical_aggregation():
    doc,recipe=fixture();doc=db.save(doc,recipe);doc.building=db.build(doc)
    assert pi.assess(doc)['passed']
    wall=next(p for p in doc.building['parts'] if p['id']=='wall')
    for v in wall['vertices']:v[0]+=.1
    assert any(i['code']=='physical_partition_span_conflict' for i in pi.assess(doc)['issues'])


def test_material_face_centres_join_a_real_T_junction_without_moving_source():
    doc,recipe=fixture(height_m=3.82)
    recipe.partitions.append(db.Partition(id='cross',block_id='host',thickness_m=.2,height_m=3.82,
        trace=db.Trace(sheet_id='plan',points=[(.5,.6),(.876,.6)]),reference=recipe.blocks[0].reference))
    doc=db.save(doc,recipe);doc.building=db.build(doc);before=doc.model_dump()
    p=tz.preview(doc,infer_doorways=False,document_storey_frames=frame())
    assert len(p['zones'])==3
    assert p['report']['floors'][0]['corrections']
    assert p['preview_document']['building']==doc.building
    assert doc.model_dump()==before


def test_material_junction_never_bridges_a_real_100mm_air_gap():
    from shapely.geometry import Polygon
    doc,recipe=fixture(height_m=3.82)
    # Rear facade starts at y5.70; source wall ends at5.60.
    recipe.partitions[0].trace.points[-1]=(.5,.34)
    doc=db.save(doc,recipe);r=doc.rooms[0];floor=Polygon(r.polygon,r.holes)
    items,_=tz.source_lines(doc,r,.75,frame())
    graph,_=tz.document_material_junctions(doc,r,items,floor)
    cells,_=tz.cells_from_lines(floor,graph,.8)
    assert len(cells)==1
