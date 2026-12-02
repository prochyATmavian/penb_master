import json
import copy
import math
from pathlib import Path
import numpy as np
import pytest
from shapely.geometry import Polygon
from backend.geometry import import_roomplan,validate
from backend.models import Document,Room,Opening
from backend.scan_repair import preview


def source_with_internal_door():
    raw=json.loads((Path(__file__).parents[1]/'samples/demo-roomplan.json').read_text());raw['rooms']=raw['rooms'][:1]
    r=raw['rooms'][0];wall=copy.deepcopy(r['walls'][0]);wall['identifier']='internal-partition';wall['transform'][14]=-3.5
    r['walls'].append(wall)
    door=copy.deepcopy(r['windows'][0]);door['identifier']='internal-door';door['parentIdentifier']='internal-partition';door['dimensions']=[.9,2.,0.]
    door['transform']=wall['transform'][:];door['transform'][13]=1.;r['doors']=[door]
    return raw


def test_internal_aperture_is_parent_linked_not_projected_to_outer_floor_ring():
    raw=source_with_internal_door();original=copy.deepcopy(raw);rooms,report=import_roomplan(raw,with_report=True)
    assert len(report['interior_features'])==1 and not report['issues']
    feature=report['interior_features'][0]
    assert feature['source_identifier']=='internal-door' and feature['parent_identifier']=='internal-partition'
    assert feature['parent_plane_distance_m']<1e-8 and feature['distance_to_perimeter_m']>.25
    assert not any(o.kind=='door' for o in rooms[0].openings)
    assert raw==original and report['source_surfaces']


def test_detached_aperture_is_retained_and_blocks_approval_not_whole_import():
    raw=source_with_internal_door();raw['rooms'][0]['doors'][0].pop('parentIdentifier')
    rooms,report=import_roomplan(raw,with_report=True)
    assert not report['interior_features'] and report['issues'][0]['status']=='unresolved'
    doc=Document(id='detached',name='Detached',rooms=rooms,reconstruction={'roomplan_report':report})
    result=validate(doc)
    assert not result['valid'] and any('Nevyřešený prvek' in e['message'] for e in result['errors'])


def fixture():
    polygon=np.array([[0,0],[6,0],[6,3],[4,3],[4,7],[0,7]],float)
    theta=math.radians(7);r=np.array([[math.cos(theta),-math.sin(theta)],[math.sin(theta),math.cos(theta)]])
    rooms=[Room(id='fixed',name='Fixed',polygon=polygon.tolist(),story=0),
           Room(id='drift',name='Drift',polygon=(polygon@r.T+[.25,-.3]).tolist(),elevation=3.,story=1,openings=[Opening(id='w',wall=0,offset=1,width=1,height=1)])]
    source_surfaces=[dict(room_id='drift',kind='wall',vertices=[[1.,1.,3.],[2.,1.,3.],[2.,1.,5.],[1.,1.,5.]])]
    return Document(id='isolated',name='Registration',rooms=rooms,reconstruction={'roomplan_report':{'scans':[],'source_surfaces':source_surfaces,'interior_features':[],'issues':[]}})


def test_automatic_storey_registration_recovers_pose_and_preserves_geometry_and_sources():
    doc=fixture();original=doc.model_dump();r=preview(doc,'fixed',True)
    change=r['changes'][0]
    assert change['rotation_deg']==pytest.approx(-7,abs=.02)
    assert change['after']['rmse_m']<.001 and change['before']['rmse_m']>.1
    assert Polygon(r['preview_document']['rooms'][1]['polygon']).area==pytest.approx(Polygon(doc.rooms[1].polygon).area)
    moved=r['preview_document']['rooms'][1]
    assert moved['height']==doc.rooms[1].height and moved['elevation']==doc.rooms[1].elevation
    assert moved['openings']==[o.model_dump() for o in doc.rooms[1].openings]
    feature=r['preview_document']['reconstruction']['roomplan_report']['source_surfaces'][0]
    assert feature['vertices']==doc.reconstruction['roomplan_report']['source_surfaces'][0]['vertices']
    assert feature['working_vertices']!=feature['vertices'] and doc.model_dump()==original
    assert r['preview_document']['approved_revision'] is None


def test_automatic_registration_requires_declared_same_outline_and_rejects_large_shape_mismatch():
    doc=fixture()
    with pytest.raises(ValueError,match='potvrďte'):preview(doc,'fixed')
    doc.rooms[1].polygon=[(float(x*2),float(y*2)) for x,y in doc.rooms[1].polygon]
    with pytest.raises(ValueError,match='plochy'):preview(doc,'fixed',True)


def test_unmodelled_vertical_gaps_are_not_treated_as_ready_for_energyplus():
    doc=fixture();doc.rooms[1].polygon=doc.rooms[0].polygon[:]
    report=validate(doc)
    assert not report['valid'] and any('Svislá návaznost' in e['message'] for e in report['errors'])
