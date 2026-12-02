import copy,json,subprocess
import numpy as np
import pytest
from shapely.geometry import Polygon,box
from fastapi.testclient import TestClient
from backend.models import Document,Room,Opening
from backend import plan_repair,plan_stairs,roof_geometry,building_completion as building,store,energy
from backend.app import app,CompletionParameters
from backend.geometry import horizontal_faces,validate,convex_patches


def fixture():
    rooms=[Room(id=f'room-{i+1}',name=f'Floor {i}',polygon=[(0,0),(6,0),(6,10),(0,10)],elevation=i*3.2,height=2.7 if i==0 else 3,story=i,source_ids=['scan']) for i in range(2)]
    walls=[dict(room_id='room-1',kind='wall',source_identifier='lower-partition',vertices=[[3,0,0],[3,10,0],[3,10,2.7],[3,0,2.7]])]
    for x in [0,3,6]:
        walls.append(dict(room_id='room-2',kind='wall',source_identifier=f'top-{x}',vertices=[[x,y,z+3.2] for y,z in [(0,0),(10,0),(10,1.5),(7,3),(3,3),(0,1.5)]]))
    d=Document(id='plan-fixture',name='Reviewed plan',rooms=rooms,evidence=[dict(id='plan',kind='document',sha256='plan-hash',filename='plan.pdf'),dict(id='photo',kind='photo',sha256='photo-hash',filename='photo.jpg')],reconstruction=dict(roomplan_report=dict(source_surfaces=walls,interior_features=[],issues=[])))
    d=Document.model_validate(roof_geometry.proposal(d,'unverified')['preview_document'])
    d=building.bind_photos(d,[dict(asset_id='photo',part_ids=['roof'])])
    d=building.save_recipe(d,CompletionParameters(roof_scan_fit=True).model_dump(),[dict(part_id='roof',source_ids=['photo'],observation='Roof shape visible; slopes measured in scan.',uncertainty='Ridge extrapolated.')],'test')
    d.building=building.build(d)
    stairs=[[[.2,2+i*.25],[1.1,2+i*.25],[1.1,2+(i+1)*.25],[.2,2+(i+1)*.25]] for i in range(17)]
    p=dict(plan_source_id='plan',zoning=dict(infer_doorways=False,plan_source_id='plan',plan_labels=[dict(source_room_id=r.id,point=[x,1],name=f'{r.id} {x}') for r in rooms for x in [1,5]]),stairs=[dict(lower_room_id='room-1',upper_room_id='room-2',treads=stairs,source_id='plan',page=1)],clear_heights_m={'room-1':2.7},photo_openings=False,energy_contacts=True,attic_mode='unconditioned')
    return d,p


def repaired():
    d,p=fixture();return Document.model_validate(plan_repair.preview(d,p)['preview_document'])


def test_plan_repair_preserves_sources_and_connects_midplanes_with_air_volumes():
    d,p=fixture();before=d.model_dump();r=Document.model_validate(plan_repair.preview(d,p)['preview_document'])
    assert d.model_dump()==before and r.rooms==d.rooms and r.approved_revision is None
    assert len(r.thermal_zones)==5 and plan_repair.current(r) and validate(r)['valid'],validate(r)
    lower=[z for z in r.thermal_zones if z.source_room_id=='room-1']
    upper=[z for z in r.thermal_zones if z.source_room_id=='room-2' and z.id!='attic']
    assert {z.elevation+z.height for z in lower}=={z.elevation for z in upper}=={2.95}
    assert sum(z.volume_override_m3 for z in lower)==pytest.approx(60*2.7)
    assert sum(Polygon(z.polygon).area*z.height for z in lower)>60*2.7
    faces=horizontal_faces(r);by_id={f['id']:f for f in faces}
    assert any(f['construction']=='open-passage' for f in faces)
    assert any(f['construction']=='attic-ceiling' for f in faces)
    for f in faces:
        if f['adjacent']:
            other=by_id[f['adjacent']]
            assert other['adjacent']==f['id'] and set(map(tuple,other['vertices']))==set(map(tuple,f['vertices']))


def test_attic_has_roof_insulation_but_no_ideal_loads_and_solver_origin_is_grounded():
    d=repaired();ep,_=energy.epjson(d,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    assert len(ep['Zone'])==5 and len(ep['ZoneHVAC:IdealLoadsAirSystem'])==4
    assert 'attic' not in ep['OtherEquipment'] and 'attic' not in ep['ZoneControl:Thermostat']
    attic=next(r for r in d.thermal_zones if r.id=='attic')
    assert ep['ZoneInfiltration:DesignFlowRate']['attic']['design_flow_rate']==pytest.approx(roof_geometry.volume(attic,d.thermal_roof)*.1/3600)
    assert ep['Construction']['attic-ceiling']['outside_layer']=='attic-ceiling'
    assert any(s['zone_name']=='attic' and s['surface_type']=='Roof' and s['construction_name']=='roof' for s in ep['BuildingSurface:Detailed'].values())
    audit=energy.geometry_audit(d,ep);assert audit['conditioned_zones']==4 and audit['unconditioned_zones']==1
    assert audit['horizontal_residual_m2']<.00001
    d.thermal_zones[0].name='changed';assert not plan_repair.current(d)
    d=repaired();d.reconstruction['completion_recipe']['parameters']['facade_boundaries']={'facade-left':'party'}
    assert not plan_repair.current(d)


def test_stairs_use_treads_plus_landing_and_are_watertight():
    d,p=fixture();v,f,details=plan_stairs.mesh(p['stairs'][0]['treads'],0,3.2)
    closure=building.closure(np.array(v),f)
    assert closure['boundary_edges']==closure['nonmanifold_edges']==0
    assert details['treads']==17 and details['steps']==18 and details['riser_m']==pytest.approx(3.2/18)
    assert max(q[2] for q in v)==pytest.approx(3.2*17/18)


def test_convex_compiler_preserves_coplanar_area_and_holes_without_needles():
    p=box(0,0,8,6).difference(box(2,1,4,4));cells=convex_patches(p)
    assert sum(c.area for c in cells)==pytest.approx(p.area)
    assert all(c.convex_hull.area-c.area<1e-8 and not c.interiors for c in cells)


def test_plan_api_revision_guard_and_technical_test_never_approves(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d,p=fixture();d=store.save(d)
    client=TestClient(app,base_url='http://127.0.0.1:8765');base=f'/api/projects/{d.id}'
    body=dict(revision=d.revision,parameters=p);before=store.get(d.id).model_dump()
    r=client.post(base+'/plan-repair/preview',json=body);assert r.status_code==200,r.text
    assert store.get(d.id).model_dump()==before
    r=client.post(base+'/plan-repair/apply',json=body);assert r.status_code==200,r.text
    saved=store.get(d.id);assert saved.approved_revision is None
    assert client.post(base+'/plan-repair/apply',json=body).status_code==409
    assert client.post(base+'/simulate-model-test',json=dict(revision=saved.revision,acknowledge_test_assumptions=False)).status_code==422
    assert client.post(base+'/simulate-model-test',json=dict(revision=saved.revision-1,acknowledge_test_assumptions=True)).status_code==409
    import importlib
    api=importlib.import_module('backend.app');submitted=[]
    monkeypatch.setattr(api.POOL,'submit',lambda *args:submitted.append(args))
    r=client.post(base+'/simulate-model-test',json=dict(revision=saved.revision,acknowledge_test_assumptions=True))
    assert r.status_code==200,r.text
    assert r.json()['test_mode'] and submitted and store.get(d.id).approved_revision is None


def test_native_energyplus_accepts_explicit_attic_and_air_stair_boundary(tmp_path):
    if not energy.binary().exists() or not energy.weather_catalog():pytest.skip('Native solver unavailable')
    d=repaired();ep,weather=energy.epjson(d)
    ep['RunPeriod']['annual'].update(begin_month=1,begin_day_of_month=15,end_month=1,end_day_of_month=15)
    path=tmp_path/'input.epJSON';path.write_text(json.dumps(ep))
    r=subprocess.run([str(energy.binary()),'-w',weather['path'],'-d',str(tmp_path),str(path)],capture_output=True,text=True,timeout=60)
    diagnostics=(tmp_path/'eplusout.err').read_text()
    assert r.returncode==0 and '** Severe **' not in diagnostics and '** Severe  **' not in diagnostics,diagnostics[-5000:]
    assert 'not fully enclosed' not in diagnostics
    assert 'Entered Volume' not in diagnostics and 'Entered Ceiling Height' not in diagnostics


@pytest.mark.parametrize('diagnostic,token',[
    ('   ** Severe  ** Invalid geometry','Severe'),
    ('   ** Warning ** CalculateZoneVolume: 1 zone is not fully enclosed.','not fully enclosed'),
])
def test_solver_exit_zero_with_invalid_geometry_is_a_failed_job(tmp_path,monkeypatch,diagnostic,token):
    if not energy.weather_catalog():pytest.skip('Weather unavailable')
    monkeypatch.setattr(store,'DATA',tmp_path);monkeypatch.setattr(energy,'DATA',tmp_path);store.init()
    fake=tmp_path/'solver';fake.touch();monkeypatch.setattr(energy,'binary',lambda:fake)
    monkeypatch.setattr(energy.subprocess,'check_output',lambda *a,**kw:'EnergyPlus 26.1.0')
    def run(args,directory,job=None,**kwargs):
        out=__import__('pathlib').Path(args[args.index('-d')+1])
        (out/'eplusout.err').write_text(diagnostic+'\nCompleted with exit code zero')
        (out/'eplusout.sql').touch()
        return dict(returncode=0,stdout='completed',supervision={})
    from backend import solver_runner
    monkeypatch.setattr(solver_runner,'run',run)
    d=repaired();job=store.new_job(d.id,'simulation',d.revision);energy.compare(job,d)
    assert job['status']=='failed' and token in job['error'] and not job.get('result')


def test_opaque_gpu_export_removes_transmittance_and_translates_all_geometry(monkeypatch):
    from backend import site_context
    d=repaired();d.site_context={'registration':{'north_deg':16,'vertical_offset_bpv_m':200}}
    d.settings.latitude=49;d.settings.longitude=16;d.settings.context_canopy_mode='opaque'
    monkeypatch.setattr(site_context,'scene_data',lambda _:dict(latitude=49,longitude=16))
    monkeypatch.setattr(site_context,'shading_fragment',lambda _:{'Shading:Building:Detailed':{'tree':dict(transmittance_schedule_name='leaf',number_of_vertices=3,vertices=[dict(vertex_x_coordinate=x,vertex_y_coordinate=y,vertex_z_coordinate=z) for x,y,z in [(20,20,0),(22,20,0),(21,22,4)]])}})
    ep,_=energy.epjson(d,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    assert ep['ShadowCalculation']['context']['shading_calculation_method']=='PixelCounting'
    assert ep['Shading:Building:Detailed']['tree']['transmittance_schedule_name']==''
    assert ep['Building']['building']['north_axis']==16
