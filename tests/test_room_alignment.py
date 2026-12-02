"""Registration must correct pose without hiding wall thickness or scan distortion."""
import math
import numpy as np
import pytest
from shapely.geometry import Polygon
from backend.models import demo_document
from backend.room_alignment import preview,diagnose


def test_rigid_fit_recovers_pose_preserves_shapes_openings_and_original():
    doc=demo_document('registration');original=doc.model_dump()
    a=np.array([[0,0,0],[4,0,0],[0,5,2]],float);theta=.3
    rot=np.array([[math.cos(theta),-math.sin(theta)],[math.sin(theta),math.cos(theta)]])
    b=np.column_stack([a[:,:2]@rot.T+[3,4],a[:,2]])
    moving=[r.id for r in doc.rooms[:2]];reference=[doc.rooms[2].id]
    r=preview(doc,moving,reference,a,b)
    assert r['fit']['scale']==1 and r['fit']['rmse_m']<1e-12
    assert r['fit']['rotation_deg']==pytest.approx(math.degrees(theta))
    assert doc.model_dump()==original
    for old,new in zip(doc.rooms,r['preview_document']['rooms']):
        assert new['height']==old.height and new['elevation']==old.elevation
        assert new['openings']==[o.model_dump() for o in old.openings]
        assert Polygon(new['polygon']).area==pytest.approx(Polygon(old.polygon).area)
        if old.id in moving:assert np.allclose(new['polygon'],np.asarray(old.polygon)@rot.T+[3,4])
        else:assert new==old.model_dump()
    assert r['preview_document']['approved_revision'] is None
    assert len(r['preview_document']['reconstruction']['room_alignment_history'])==1


def test_vertical_shift_requires_explicit_request_and_does_not_change_height():
    doc=demo_document('vertical');moving=[doc.rooms[0].id];ref=[doc.rooms[1].id]
    a=[[0,0,0],[4,0,0],[0,3,2]];b=[[0,0,1],[4,0,1],[0,3,3]]
    with pytest.raises(ValueError,match='RMSE'):preview(doc,moving,ref,a,b)
    r=preview(doc,moving,ref,a,b,allow_vertical_shift=True)
    assert r['preview_document']['rooms'][0]['elevation']==doc.rooms[0].elevation+1
    assert r['preview_document']['rooms'][0]['height']==doc.rooms[0].height
    assert r['preview_document']['rooms'][1]==doc.rooms[1].model_dump()


def test_reject_scaling_bad_correspondences_and_duplicate_control_points():
    doc=demo_document('reject');ids=([doc.rooms[0].id],[doc.rooms[1].id])
    a=np.array([[0,0,0],[4,0,0],[0,3,0]],float)
    with pytest.raises(ValueError,match='RMSE'):preview(doc,*ids,a,a*1.2)
    b=a.copy();b[2]=[2,1,0]
    with pytest.raises(ValueError,match='RMSE'):preview(doc,*ids,a,b)
    with pytest.raises(ValueError,match='rozestup'):preview(doc,*ids,[[0,0,0],[0,0,1]],[[0,0,0],[0,0,1]])
    with pytest.raises(ValueError,match='oddělené'):preview(doc,ids[0],ids[0],a,a)
    with pytest.raises(ValueError,match='existující'):preview(doc,['missing'],ids[1],a,a)


def test_gap_diagnostics_preserve_real_partition_thickness_and_exclude_other_story():
    doc=demo_document('gap');doc.rooms=doc.rooms[:2]
    a,b=doc.rooms;a.polygon=[(0.,0.),(4.,0.),(4.,3.),(0.,3.)];b.polygon=[(4.2,0.),(8.2,0.),(8.2,3.),(4.2,3.)]
    a.story=0;b.story=0;a.openings=[];b.openings=[]
    original=doc.model_dump();r=diagnose(doc)
    assert len(r['gaps'])==1 and r['gaps'][0]['gap_m']==pytest.approx(.2)
    assert r['gaps'][0]['automatic_fix'] is False and doc.model_dump()==original
    b.story=1;b.elevation=3
    assert not diagnose(doc)['gaps']
