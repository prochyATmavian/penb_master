import copy
import json
import subprocess
from pathlib import Path

import jsonschema
import pytest

from backend import ground, energy
from backend.models import demo_document


def sample():
    doc=demo_document('soil')
    model,weather=energy.epjson(doc)
    # A buried rectangular foundation, no duplicate or party-wall perimeter.
    for s in model['BuildingSurface:Detailed'].values():
        if s['surface_type']=='Wall' and s['outside_boundary_condition']=='Outdoors':
            s.update(outside_boundary_condition='Ground',sun_exposure='NoSun',wind_exposure='NoWind')
    return doc,model,weather


def profile_fixture(doc,model,weather):
    profile=dict(converged=True,input_model_sha256=ground.model_hash(model),floor_monthly_c=[16+i*.1 for i in range(12)],wall_monthly_c=[9+i*.5 for i in range(12)])
    doc.settings.ground_mode='seasonal-foundation'
    doc.ground_model=dict(method=ground.METHOD,soil=ground.soil(doc),weather={'sha256':ground.file_hash(weather['path'])},profiles={'baseline':profile})
    return doc


def test_exposed_perimeter_excludes_internal_and_party_walls():
    doc,model,_=sample()
    q=ground.foundation_geometry(model)
    assert q['floor_area_m2']==pytest.approx(70)
    assert q['exposed_perimeter_m']==pytest.approx(34)
    assert q['equivalent_burial_depth_m']==pytest.approx(2.7)
    for s in model['BuildingSurface:Detailed'].values():
        vv=ground.vertices(s)
        if s['surface_type']=='Wall' and all(abs(v[0])<1e-6 for v in vv):s['outside_boundary_condition']='Adiabatic'
    assert ground.foundation_geometry(model)['exposed_perimeter_m']==pytest.approx(27)


def test_auxiliary_material_keeps_total_r_and_heat_capacity_without_extra_insulation():
    doc,model,_=sample();variant=doc.variants[0]
    variant_model,_=energy.epjson(doc,variant)
    base=ground.equivalent_material(model,'wall',.3)
    insulated=ground.equivalent_material(variant_model,'wall',.3)
    assert insulated['resistance_m2k_w']-base['resistance_m2k_w']==pytest.approx(.16/.039)
    assert insulated['areal_heat_capacity_j_m2k']-base['areal_heat_capacity_j_m2k']==pytest.approx(.16*30*1400)
    text,materials=ground.make_input(doc,model,ground.foundation_geometry(model),[21]*12)
    w=materials['wall']
    assert w['thickness']/w['auxiliary_wall_conductivity']+ground.AUXILIARY_EXTERIOR_R==pytest.approx(base['resistance_m2k_w'])
    assert 'Insulation,0.001,TRUE;' in text


def test_seasonal_boundary_preserves_geometry_and_rejects_stale_inputs(tmp_path):
    doc,model,weather=sample();before=copy.deepcopy(model)
    profile_fixture(doc,model,weather);ground.apply_boundary(doc,model,weather)
    assert 'Site:GroundTemperature:BuildingSurface' not in model
    assert model['Zone']==before['Zone'] and model['Material']==before['Material']
    assert model['FenestrationSurface:Detailed']==before['FenestrationSurface:Detailed']
    for name,s in model['BuildingSurface:Detailed'].items():
        assert s['vertices']==before['BuildingSurface:Detailed'][name]['vertices']
        if before['BuildingSurface:Detailed'][name]['outside_boundary_condition']=='Ground':
            assert s['outside_boundary_condition']=='OtherSideCoefficients'
    schema=json.loads((energy.binary().parent/'Energy+.schema.epJSON').read_text())
    jsonschema.Draft7Validator(schema).validate(model)
    changed=copy.deepcopy(before);changed['Material']['wall']['conductivity']*=2
    with pytest.raises(ValueError,match='zastaralá'):ground.apply_boundary(doc,changed,weather)
    doc.settings.soil_conductivity=2
    with pytest.raises(ValueError,match='zastaralá'):ground.apply_boundary(doc,copy.deepcopy(before),weather)
    doc.settings.soil_conductivity=1.1
    path=tmp_path/'weather.epw';path.write_bytes(Path(weather['path']).read_bytes()+b'\n')
    with pytest.raises(ValueError,match='zastaralá'):ground.apply_boundary(doc,copy.deepcopy(before),{**weather,'path':str(path)})


def test_native_zero_exit_severe_and_nonconverged_profiles_are_rejected(tmp_path):
    (tmp_path/'eplusout.err').write_text('** Severe ** Invalid REXT\n')
    with pytest.raises(ValueError,match='konvergence'):ground.read_profile(tmp_path,'3-D Solution Has Converged')
    (tmp_path/'eplusout.err').write_text('Completed Successfully')
    with pytest.raises(ValueError,match='konvergence'):ground.read_profile(tmp_path,'3-D Solution Has Not Converged')
    rows=['Month,ZoneTemp,Wall,WallIn,Floor,FloorIn,Upper,UpperIn,Lower,LowerIn,FloorQ,WallQ,UpperQ,LowerQ']
    rows += [f'{m},21,10,20,16,20,9,20,11,20,4,20,22,18' for m in range(1,13)]
    (tmp_path/'MonthlyResults.csv').write_text('\n'.join(rows))
    profile=ground.read_profile(tmp_path,'Year: 5\n3-D Solution Has Converged')
    # The interface inside the auxiliary minimum layer must not be mistaken
    # for the outside of the full construction.
    assert profile['wall_monthly_c']==pytest.approx([9.98]*12)
    assert profile['floor_monthly_c']==[16]*12
    assert profile['iterations']==5


def test_native_energyplus_accepts_seasonal_face_boundary_without_ground_warning(tmp_path):
    if not energy.binary().exists():pytest.skip('native E+ unavailable')
    doc,model,weather=sample()
    # Buried walls with windows are not appropriate; this fixture tests only
    # the floor boundary, while the other walls retain their outdoor exposure.
    for s in model['BuildingSurface:Detailed'].values():
        if s['surface_type']=='Wall' and s['outside_boundary_condition']=='Ground':s.update(outside_boundary_condition='Outdoors',sun_exposure='SunExposed',wind_exposure='WindExposed')
    profile_fixture(doc,model,weather);ground.apply_boundary(doc,model,weather)
    model['RunPeriod']['annual'].update(end_month=1,end_day_of_month=2)
    path=tmp_path/'input.epJSON';path.write_text(json.dumps(model))
    subprocess.run([str(energy.binary()),'-w',weather['path'],'-d',str(tmp_path),str(path)],check=True,capture_output=True,timeout=45)
    diagnostic=(tmp_path/'eplusout.err').read_text()
    assert '** Severe' not in diagnostic and 'Site:GroundTemperature:BuildingSurface' not in diagnostic


def test_preparation_rejects_changed_reference_without_saving_project(tmp_path,monkeypatch):
    from backend import store
    doc,model,weather=sample()
    # Use the actual exporter model for signature comparison, changed on disk.
    model,_=energy.epjson(doc);model['Material']['wall']['conductivity']*=2
    monkeypatch.setattr(store,'DATA',tmp_path)
    saved=[]
    monkeypatch.setattr(store,'put_job',lambda j:None)
    monkeypatch.setattr(store,'save',lambda *a,**kw:saved.append(a))
    monkeypatch.setattr(store,'get_job',lambda j:dict(id='ref',project_id=doc.id,status='complete',kind='simulation',revision=1))
    ref=tmp_path/'runs/ref';(ref/'baseline').mkdir(parents=True)
    (ref/'weather.epw').write_bytes(Path(weather['path']).read_bytes())
    (ref/'baseline/input.epJSON').write_text(json.dumps(model))
    job=dict(id='prep',status='queued')
    ground.prepare(job,doc,'ref')
    assert job['status']=='failed' and 'jinou geometrii, materiály nebo provoz' in job['error']
    assert not saved and doc.settings.ground_mode=='constant' and doc.ground_model is None


def test_prepare_api_is_revision_guarded_and_never_approves(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend import store,app as appmod
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=store.save(demo_document('ground-api'))
    calls=[]
    monkeypatch.setattr(appmod.POOL,'submit',lambda *args:calls.append(args))
    client=TestClient(appmod.app,base_url='http://127.0.0.1:8765')
    url=f'/api/projects/{doc.id}/ground-model/prepare'
    assert client.post(url,json={'revision':doc.revision+1}).status_code==409
    assert not store.jobs(doc.id) and not calls
    r=client.post(url,json={'revision':doc.revision});assert r.status_code==200,r.text
    assert r.json()['kind']=='ground-model' and len(calls)==1
    assert store.get(doc.id).approved_revision is None and store.get(doc.id).revision==doc.revision
    assert client.post(url,json={'revision':doc.revision}).status_code==422


def test_ground_reference_accepts_only_original_full_annual_check_for_baseline():
    from copy import deepcopy
    good=dict(id='run',project_id='house',status='complete',kind='energy-export-check',result=dict(annual_result=True,scope='full',severe_errors=0,shading_diagnostics=dict(thermal_receivers_valid=True,receiver_ids_verified=True)))
    folder,single=ground.reference_root(good,'house',True);assert single and folder.name=='run'
    with pytest.raises(ValueError):ground.reference_root(good,'house',False)
    for key,value in [('annual_result',False),('scope','geometry'),('severe_errors',1),('reused_source_job','other')]:
        bad=deepcopy(good);bad['result'][key]=value
        with pytest.raises(ValueError):ground.reference_root(bad,'house',True)
    with pytest.raises(ValueError):ground.reference_root(good,'foreign',True)
