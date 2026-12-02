import copy
import pytest
from backend import document_building as d, thermal_zoning, drawing_comparison as c
from backend.models import Document
from test_document_building import fixture


def contact_fixture(wall=False):
    doc,r=fixture();r.blocks[0].trace.points=[(.1,.9),(.6,.9),(.6,.5),(.1,.5)]
    other=r.blocks[0].model_copy(deep=True);other.id='hall';other.openings=[]
    other.trace.points=[(.6,.9),(.8,.9),(.8,.5),(.6,.5)];r.blocks.append(other)
    if wall:
        r.partitions=[d.Partition(id='contact-wall',block_id='ground',trace=d.Trace(sheet_id='ground',points=[(.6,.9),(.6,.5)]),
            thickness_m=.15,reference=r.blocks[0].reference,openings=[
                d.Aperture(id='internal-door',kind='door',wall=0,offset=1,width=1,height=2,sill=0,reference=r.blocks[0].reference),
                d.Aperture(id='internal-glass',kind='window',wall=0,offset=4,width=1,height=1,sill=1,reference=r.blocks[0].reference)])]
    draft=d.save(doc,r);draft.building=d.build(draft)
    return Document.model_validate(thermal_zoning.preview(draft,infer_doorways=False)['preview_document'])


def test_cell_boundary_is_not_a_wall_and_shared_door_has_two_cross_block_faces():
    before=contact_fixture();result=c.comparison(before,'ground')
    # 8 m contact, with real 0.30 m perimeter-wall returns at both ends.
    assert result['shared_contacts'][0]['uncovered_length_m']==pytest.approx(7.396)
    assert all(z['uncovered_length_m']>7.3 for z in result['zones'])
    after=contact_fixture(True);result=c.comparison(after,'ground')
    assert result['shared_contacts'][0]['uncovered_length_m']==0
    assert all(z['uncovered_length_m']==0 for z in result['zones'])
    assert not after.zoning['unresolved_openings']
    from backend.geometry import segments
    for id in ['internal-door','internal-glass']:
        rooms=[r for r in after.thermal_zones if any(o.id==id for o in r.openings)]
        # Store one physical aperture; energy geometry mirrors the second face.
        assert len(rooms)==1
        assignment=next(a for a in after.zoning['opening_assignments'] if a['source_opening_id']==id)
        assert len(assignment['adjacent_zone_ids'])==2
        assert all(next(o.width for o in r.openings if o.id==id)==pytest.approx(1) for r in rooms)
    assert len([o for f in segments(after) for o in f['openings'] if o.kind=='door'])==2
    assert len([o for f in segments(after) for o in f['openings'] if o.kind=='window'])==3  # two interior faces + w1


def test_overlay_uses_inverse_calibration_and_original_source_without_mutation():
    doc=contact_fixture(True);before=doc.model_dump();r=d.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);s=r.sheets[0]
    for angle in [0,38,-90]:
        s.rotation_deg=angle;trace=d.Trace(sheet_id=s.id,points=[(.1,.9),(.6,.5)])
        image=c.image_points(d.points(trace,{s.id:s}),s)
        for actual,expected in zip(image,[[100,900],[600,500]]):assert actual==pytest.approx(expected,abs=1e-4)
    drawing=c.svg(doc,'ground',b'original source bytes')
    assert 'data:image/jpeg;base64,' in drawing and 'contact-wall' in drawing
    assert doc.model_dump()==before
    with pytest.raises(ValueError,match='Neznámý'):c.comparison(doc,'invented-sheet')


def test_comparison_api_is_read_only_and_serves_original_image_overlay(tmp_path,monkeypatch):
    from backend import store
    from backend import app as api
    from fastapi.testclient import TestClient
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc=store.save(contact_fixture(True));before=store.history(doc.id)
    saved_before=store.get(doc.id).model_dump(mode='json')
    directory=tmp_path/'evidence'/doc.id/'plan';directory.mkdir(parents=True);(directory/'plan.txt').write_text('source')
    monkeypatch.setattr(api.evidence_tools,'preview',lambda path,page:b'original-image')
    with TestClient(api.app,base_url='http://127.0.0.1:8765') as client:
        base=f'/api/projects/{doc.id}/building/plan-comparison/ground'
        response=client.get(base);assert response.status_code==200
        assert response.json()['zones'][0]['uncovered_length_m']==0
        response=client.get(base+'/svg');assert response.status_code==200
        assert response.headers['content-type'].startswith('image/svg+xml')
        assert 'b3JpZ2luYWwtaW1hZ2U=' in response.text
    assert store.history(doc.id)==before and store.get(doc.id).model_dump(mode='json')==saved_before
