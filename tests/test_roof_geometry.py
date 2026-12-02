import json,subprocess
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.models import Document,Room,Opening
from backend import roof_geometry as roof,thermal_zoning,store,energy,building_completion as b
from backend.app import app,CompletionParameters
from backend.geometry import validate,horizontal_faces,segments,room_volume
from backend.ifc import export_ifc


def fixture():
    room=Room(id='room-1',name='Attic floor',polygon=[(0,0),(6,0),(6,10),(0,10)],height=3,story=0,source_ids=['scan'])
    room.openings=[Opening(id='window',wall=0,offset=1,width=1,height=1.2,sill=.2)]
    surfaces=[]
    for x in [0,3,6]:
        surfaces.append(dict(room_id=room.id,kind='wall',source_identifier=f'wall-{x}',vertices=[[x,0,0],[x,10,0],[x,10,1.5],[x,7,3],[x,3,3],[x,0,1.5]]))
    d=Document(id='roof-test',name='Gable test',rooms=[room],reconstruction={'roomplan_report':dict(source_surfaces=surfaces,interior_features=[],issues=[])})
    return Document.model_validate(thermal_zoning.preview(d,infer_doorways=False)['preview_document'])


def draft(d=None,boundary='effective-roof'):
    return Document.model_validate(roof.proposal(d or fixture(),boundary)['preview_document'])


def test_scan_edges_fit_symmetric_gable_and_preserve_flat_ceiling():
    d=fixture();before=d.model_dump();p=roof.fit(d)
    assert d.model_dump()==before
    assert len(p['measured_edges'])==6 and p['pitch_deg']==pytest.approx(np.degrees(np.arctan(.5)))
    assert p['eave_z']==pytest.approx(1.5) and p['ridge_z']==pytest.approx(4) and p['ceiling_z']==3
    assert p['fit_rmse_m']<1e-10 and not p['conflicting_top_vertices']
    assert roof.height(p,[1,5],False)==pytest.approx(4)
    assert roof.height(p,[1,5])==3
    assert roof.height(p,[1,2])==pytest.approx(2.5)
    assert roof.height(p,[1,8])==pytest.approx(2.5)


def test_flat_or_one_sided_walls_do_not_fabricate_gable():
    d=fixture();d.reconstruction['roomplan_report']['source_surfaces']=[]
    with pytest.raises(ValueError,match='čtyři'):roof.fit(d)
    d=fixture()
    for s in d.reconstruction['roomplan_report']['source_surfaces']:s['vertices']=[[s['vertices'][0][0],y,z] for y,z in [(0,0),(5,0),(5,3),(3,3),(0,1.5)]]
    with pytest.raises(ValueError):roof.fit(d)


def test_variable_ceiling_volume_mesh_and_surfaces_are_closed_and_paired():
    d=draft();assert validate(d)['valid'],validate(d)
    assert sum(room_volume(d,r) for r in d.thermal_zones)==pytest.approx(153)
    for r in d.thermal_zones:
        v,f=roof.volume_mesh(r,d.thermal_roof);report=b.closure(v,f)
        assert report['boundary_edges']==report['nonmanifold_edges']==0
        assert report['volume_m3']==pytest.approx(room_volume(d,r))
    fs=segments(d);by_id={f['id']:f for f in fs}
    for f in fs:
        if f['adjacent']:
            assert set(map(tuple,roof.wall_vertices(d,f)))==set(map(tuple,roof.wall_vertices(d,by_id[f['adjacent']])))
    assert any(np.ptp(np.asarray(f['vertices'])[:,2])>.1 for f in horizontal_faces(d) if f['kind']=='Roof')


@pytest.mark.parametrize('angle_deg',[0,17,90])
def test_shared_roof_wall_has_identical_cut_points_and_opposite_normals(angle_deg):
    d=draft();face=next(f for f in segments(d) if f['adjacent'])
    angle=np.radians(angle_deg);rotation=np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
    d.thermal_roof['axis']=(rotation@np.array(d.thermal_roof['axis'])).tolist()
    face=dict(face,a=(rotation@face['a']).tolist(),b=(rotation@face['b']).tolist())
    peer=dict(face,a=face['b'],b=face['a'])
    a=np.asarray(roof.wall_vertices(d,face));b=np.asarray(roof.wall_vertices(d,peer))
    assert set(map(tuple,a))==set(map(tuple,b))
    normal_a=np.cross(a,np.roll(a,-1,axis=0)).sum(axis=0)/2
    normal_b=np.cross(b,np.roll(b,-1,axis=0)).sum(axis=0)/2
    assert np.linalg.norm(normal_a)>0
    assert normal_a==pytest.approx(-normal_b,abs=1e-12)


def test_attic_boundary_and_stale_scan_are_explicit_validation_errors():
    d=draft(boundary='unverified');assert any('půdy' in e['message'] for e in validate(d)['errors'])
    d=draft();d.rooms[0].height+=.1;assert not roof.current(d)
    assert any('Střešní profil' in e['message'] for e in validate(d)['errors'])


def test_window_above_sloping_ceiling_is_rejected():
    d=draft();d.thermal_zones[0].openings[0].height=2
    assert any('šikmý strop' in e['message'] for e in validate(d)['errors'])


def test_api_roof_preview_is_read_only_and_apply_preserves_scan(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(fixture());before=store.get(d.id).model_dump()
    with TestClient(app,base_url='http://127.0.0.1:8765') as c:
        base=f'/api/projects/{d.id}/thermal-roof';body=dict(revision=d.revision,attic_boundary='effective-roof')
        assert c.post(base+'/preview',json=body).status_code==200
        assert store.get(d.id).model_dump()==before
        r=c.post(base+'/apply',json=body);assert r.status_code==200,r.text
        saved=store.get(d.id);assert saved.rooms==d.rooms and saved.thermal_zones==d.thermal_zones and saved.approved_revision is None
        assert c.post(base+'/apply',json=body).status_code==409


def test_building_uses_same_symmetric_scan_profile_and_ifc_has_sloped_spaces(tmp_path):
    import ifcopenshell,ifcopenshell.validate
    d=fixture();d.evidence=[dict(id='photo',kind='photo',filename='test.jpg',sha256='abc')]
    d=b.bind_photos(d,[dict(asset_id='photo',part_ids=['roof'])]);d=b.save_recipe(d,CompletionParameters(roof_scan_fit=True).model_dump(),[dict(part_id='roof',source_ids=['photo'],observation='Gable shape confirmed; metric slope fitted from scan.',uncertainty='Ridge extrapolated from measured slopes.')],'test')
    d=draft(d);parts=[p for p in d.building['parts'] if p['kind']=='roof']
    assert len(parts)==2 and all(p['details']['pitches_deg']==[d.thermal_roof['pitch_deg']]*2 for p in parts)
    assert d.building['envelope_closure']['boundary_edges']==0
    path=tmp_path/'gable.ifc';export_ifc(d,path);f=ifcopenshell.open(path)
    assert len(f.by_type('IfcSpace'))==2
    logger=ifcopenshell.validate.json_logger();ifcopenshell.validate.validate(f,logger);assert not logger.statements


def test_energyplus_accepts_slopes_flat_cap_shared_gable_wall_and_exact_volume(tmp_path):
    if not energy.binary().exists():pytest.skip('EnergyPlus not installed')
    d=draft()
    try:ep,weather=energy.epjson(d)
    except ValueError as e:pytest.skip(str(e))
    assert sum(v['volume'] for v in ep['Zone'].values())==pytest.approx(153)
    ep['RunPeriod']['annual'].update(begin_month=10,begin_day_of_month=15,end_month=10,end_day_of_month=15)
    p=tmp_path/'input.epJSON';p.write_text(json.dumps(ep));r=subprocess.run([str(energy.binary()),'-w',weather['path'],'-d',str(tmp_path),str(p)],capture_output=True,text=True,timeout=60)
    assert r.returncode==0,(tmp_path/'eplusout.err').read_text()[-5000:]
