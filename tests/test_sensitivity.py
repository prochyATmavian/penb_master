import copy,csv,json
from pathlib import Path
import pytest
from backend import energy,ground,sensitivity as s,store
from backend.models import demo_document


def sample():
    doc=demo_document('sensitivity-test');doc.settings.roof_insulation_mm=200
    doc.rooms[0].name='Garáž'
    model,weather=energy.epjson(doc)
    return doc,model,weather


def test_parameter_ranges_and_unavailable_are_not_mandatory_documents():
    doc,_,_=sample();before=doc.model_dump_json()
    draft=s.configure(doc,[dict(key='floor_u',low=.2,high=1.2,availability='unavailable',note='Uživatel: doklad nemám a nezjistím.')])
    p=next(x for x in s.configuration(draft) if x['key']=='floor_u')
    assert p['availability']=='unavailable' and 'nemám' in p['note']
    assert len(s.configuration(draft))==11 and doc.model_dump_json()==before
    for bad in [dict(key='wall_u',low=2,high=1),dict(key='garage_heating',low=.5,high=1),dict(key='floor_u',low=float('nan'),high=1.2)]:
        with pytest.raises(ValueError):s.Parameter.model_validate(bad)
    with pytest.raises(ValueError):s.configure(doc,[dict(key='setpoint',low=13,high=14)])


def test_oat_changes_keep_geometry_thermal_interfaces_and_variant_insulation():
    doc,model,_=sample();variant,_=energy.epjson(doc,doc.variants[0]);before=copy.deepcopy(variant)
    changed=s.patch(variant,doc,dict(wall_u=.4,roof_insulation_mm=250,air_changes=1.,setpoint=23.,gains_w_m2=6.))
    for group in ['BuildingSurface:Detailed','FenestrationSurface:Detailed','Zone']:
        assert changed[group]==before[group]
    assert changed['Construction']==before['Construction']
    assert changed['Material']['wall']['thickness']/changed['Material']['wall']['conductivity']+.17==pytest.approx(1/.4)
    assert changed['Material']['roof_existing_insulation']['thickness']==.25
    assert changed['Schedule:Constant']['heating']['hourly_value']==23
    assert variant==before


def test_ground_offset_and_garage_switch_do_not_change_nominal_house():
    doc,model,_=sample();base=copy.deepcopy(model)
    changed=s.patch(model,doc,{'garage_heating':0,'ground_offset_c':2})
    garages=s.garage_ids(doc);assert garages
    for name,system in changed['ZoneHVAC:IdealLoadsAirSystem'].items():
        if name in garages:assert system['heating_limit']=='LimitCapacity' and system['maximum_sensible_heating_capacity']==0
        else:assert system==base['ZoneHVAC:IdealLoadsAirSystem'][name]
    for name,profile in changed['Site:GroundTemperature:BuildingSurface'].items():
        assert all(profile[k]==v+2 for k,v in base['Site:GroundTemperature:BuildingSurface'][name].items())
    assert s.patch(model,doc,{'floor_u':.2})['Site:GroundTemperature:BuildingSurface']==base['Site:GroundTemperature:BuildingSurface']
    assert model==base and doc.approved_revision is None


def test_current_report_becomes_stale_after_ranges_or_physics_change(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc,_,_=sample();sig=s.signature(doc)
    j=store.new_job(doc.id,'sensitivity',doc.revision);j.update(status='complete',input_signature=sig,result={'rankings':[]});store.put_job(j)
    assert s.state(doc)['current']
    doc.settings.wall_u=.9
    assert s.state(doc)['stale'] and not s.state(doc)['current']
    doc,_,_=sample();doc=s.configure(doc,[dict(key='floor_u',low=.3,high=1.2,availability='unavailable')])
    assert s.state(doc)['stale']


def test_native_case_preserves_every_map_caster_and_15_minute_step(tmp_path,monkeypatch):
    doc,model,weather=sample()
    model['Shading:Building:Detailed']={'neighbor':{'vertices':[{'vertex_x_coordinate':0}]}}
    recorded=[]
    def native(compiled,directory,weather):
        recorded.append(copy.deepcopy(compiled));directory.mkdir(parents=True,exist_ok=True)
        s.dump(directory/'input.epJSON',compiled)
        return dict(heating_kwh=123,cooling_kwh=4,input_sha256=ground.file_hash(directory/'input.epJSON'))
    monkeypatch.setattr(store,'DATA',tmp_path);monkeypatch.setattr(s,'native',native)
    root=tmp_path/'analysis';root.mkdir()
    result=s.solve_case(model,Path(weather['path']),ground.file_hash(weather['path']),root,'wall-low',{'wall_u':.4},doc)
    assert recorded[0]['Timestep']['step']['number_of_timesteps_per_hour']==4
    assert recorded[0]['Shading:Building:Detailed']==model['Shading:Building:Detailed']
    assert recorded[0]['BuildingSurface:Detailed']==model['BuildingSurface:Detailed']
    assert 'Schedule:File:Shading' not in recorded[0]
    again=s.solve_case(model,Path(weather['path']),ground.file_hash(weather['path']),root,'wall-low-again',{'wall_u':.4},doc)
    assert again['cached'] and len(recorded)==1 and again['cache_id']==result['cache_id']
    s.solve_case(model,Path(weather['path']),ground.file_hash(weather['path']),root,'wall-high',{'wall_u':1.8},doc)
    assert len(recorded)==2


def test_api_revision_guard_availability_merge_dedup_and_no_approval(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend import app as api
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc,_,_=sample();doc=store.save(doc)
    calls=[];monkeypatch.setattr(api.POOL,'submit',lambda *args:calls.append(args))
    client=TestClient(api.app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{doc.id}/sensitivity'
    cfg=dict(revision=doc.revision,parameters=[dict(key='wall_u',low=.4,high=1.8,availability='unavailable',note='Doklady nedostupné.')])
    assert client.post(url+'/configure',json={**cfg,'revision':999}).status_code==409
    r=client.post(url+'/configure',json=cfg);assert r.status_code==200,r.text
    d=store.get(doc.id);assert d.revision==2 and d.approved_revision is None
    assert d.rooms==doc.rooms and d.settings==doc.settings
    r=client.post(url+'/configure',json=dict(revision=d.revision,parameters=[dict(key='floor_u',low=.2,high=1.2,availability='unavailable')]))
    assert r.status_code==200 and len(store.get(doc.id).sensitivity['parameters'])==2
    d=store.get(doc.id);source=store.new_job(doc.id,'simulation',d.revision);source['status']='complete';store.put_job(source)
    body=dict(revision=d.revision,source_job_id=source['id'],acknowledge_test_assumptions=True)
    assert client.post(url+'/run',json={**body,'acknowledge_test_assumptions':False}).status_code==422
    a=client.post(url+'/run',json=body);b=client.post(url+'/run',json=body)
    assert a.status_code==b.status_code==200 and a.json()['id']==b.json()['id'] and len(calls)==1
    assert store.get(doc.id).approved_revision is None


def test_automatic_analysis_follows_successful_authorized_comparison_only(tmp_path,monkeypatch):
    from backend import app as api
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc,_,_=sample()
    calls=[];monkeypatch.setattr(api.POOL,'submit',lambda *args:calls.append(args))
    def compare(job,doc):job['status']='complete';store.put_job(job)
    monkeypatch.setattr(energy,'compare',compare)
    job=store.new_job(doc.id,'simulation',doc.revision);api.compare_with_sensitivity(job,doc)
    assert len(calls)==1 and calls[0][0]==s.execute
    assert store.get_job(job['id'])['sensitivity_job_id']==calls[0][1]['id']
    doc.settings.sensitivity_auto=False;job=store.new_job(doc.id,'simulation',doc.revision);api.compare_with_sensitivity(job,doc)
    assert len(calls)==1


def test_execute_rejects_changed_reference_before_any_native_case(tmp_path,monkeypatch):
    doc,model,weather=sample();monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    src=tmp_path/'runs/ref/baseline';src.mkdir(parents=True)
    changed=copy.deepcopy(model);changed['Material']['wall']['conductivity']*=2
    s.dump(src/'input.epJSON',changed);(src.parent/'weather.epw').write_bytes(Path(weather['path']).read_bytes())
    source=dict(id='ref',project_id=doc.id,kind='simulation',status='complete',result={'variants':[]});store.put_job(source)
    job=store.new_job(doc.id,'sensitivity',doc.revision);calls=[]
    monkeypatch.setattr(s,'native',lambda *args:calls.append(args))
    s.execute(job,doc,'ref')
    assert job['status']=='failed' and 'fyzikálnímu' in job['error'] and not calls


def test_rank_is_range_impact_not_probability_and_covers_all_measure_ids():
    doc,_,_=sample();params=s.configuration(doc)[:1]
    refs={'baseline':dict(heating_kwh=100,cooling_kwh=5),'custom-measure':dict(heating_kwh=60,cooling_kwh=10)}
    cases={'wall_u-low':{'baseline':dict(heating_kwh=70,cooling_kwh=8),'custom-measure':dict(heating_kwh=50,cooling_kwh=12)},'wall_u-high':{'baseline':dict(heating_kwh=120,cooling_kwh=4),'custom-measure':dict(heating_kwh=65,cooling_kwh=9)}}
    row=s.rank(params,cases,refs)[0]
    assert row['heating_span_kwh']==50 and row['heating_span_percent']==50
    assert row['cooling_span_kwh']==4
    assert row['variant_savings']==[dict(variant_id='custom-measure',min_kwh=20,max_kwh=55,positive_in_tested_cases=True)]
    params[0]['availability']='unavailable'
    assert 'ponechat interval' in s.rank(params,cases,refs)[0]['action']


def test_malformed_sensitivity_cannot_be_saved_through_general_document_api():
    from backend.models import Document
    doc,_,_=sample();data=doc.model_dump(mode='json');data['sensitivity']={'parameters':[dict(key='not-physical',low=0,high=1)]}
    with pytest.raises(ValueError):Document.model_validate(data)


def test_native_annual_oat_reduces_heating_for_better_wall_without_geometry_change(tmp_path):
    if not energy.binary().exists():pytest.skip('EnergyPlus unavailable')
    doc,model,weather=sample();better=s.patch(model,doc,{'wall_u':.4})
    reference=s.native(model,tmp_path/'base',Path(weather['path']))
    case=s.native(better,tmp_path/'better-wall',Path(weather['path']))
    assert len(case['monthly'])==12 and case['heating_kwh']<reference['heating_kwh']
    assert '** Severe **' not in case['diagnostics'] and 'not fully enclosed' not in case['diagnostics']
    assert model['BuildingSurface:Detailed']==better['BuildingSurface:Detailed']


def test_live_progress_cannot_overwrite_simultaneous_completion(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc,model,weather=sample()
    job=store.new_job(doc.id,'sensitivity',doc.revision);job.update(status='running',source_job_id='ref',result={'keep':1});store.put_job(job)
    root=tmp_path/'sensitivity'/job['id'];root.mkdir(parents=True);s.dump(root/'project.json',doc.model_dump(mode='json'));(root/'weather.epw').write_bytes(Path(weather['path']).read_bytes())
    src=tmp_path/'runs/ref/baseline';src.mkdir(parents=True);s.dump(src/'input.epJSON',model)
    compiled=s.patch(model,doc,{'wall_u':.4});cid=s.digest(dict(method=s.METHOD,model=compiled,weather=s.fingerprint(root/'weather.epw'),binary=s.fingerprint(energy.binary())))
    case=tmp_path/'sensitivity-cache/cases'/cid;case.mkdir(parents=True);(case/'process.log').write_text('Continuing Simulation at 11/17/2025 for ANNUAL')
    original=Path.open
    def opened(path,*args,**kwargs):
        if path==case/'process.log':
            final=store.get_job(job['id']);final.update(status='complete',progress='finished',result={'keep':2});store.put_job(final)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',opened)
    class OneLoop:
        done=False
        def is_set(self):return self.done
        def wait(self,seconds):self.done=True
    s.monitor_progress(job['id'],OneLoop())
    final=store.get_job(job['id']);assert final['status']=='complete' and final['result']=={'keep':2} and final['progress']=='finished'


def test_workflow_does_not_repeat_unavailable_evidence_requests(tmp_path,monkeypatch):
    from backend import workflow
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc,_,_=sample()
    assert {'construction','windows','operation'}<={q['id'] for q in workflow.plan(doc)['questions']}
    params=[dict(key=k,low=lo,high=hi,availability='unavailable',note='Uživatel: nemám a nedodám.') for k,lo,hi in [('wall_u',.4,1.8),('window_u',.8,2.8),('air_changes',.2,1.)]]
    doc=s.configure(doc,params)
    plan=workflow.plan(doc)
    assert not {'construction','windows','operation'}&{q['id'] for q in plan['questions']}
    assert next(x for x in plan['steps'] if x['id']=='sensitivity')['status']=='needs_reference'


def test_zero_initial_equipment_gains_use_actual_floor_faces():
    doc,model,_=sample();doc.settings.gains_w_m2=0
    for name,item in model['OtherEquipment'].items():item.update(design_level_calculation_method='EquipmentLevel',design_level=0)
    changed=s.patch(model,doc,{'gains_w_m2':4})
    assert changed['OtherEquipment']['living']['design_level']==pytest.approx(42*4)
    assert model['OtherEquipment']['living']['design_level']==0


def test_export_contains_exact_inputs_and_verified_hash_manifest(tmp_path,monkeypatch):
    import zipfile
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    job=store.new_job('package-test','sensitivity',1);job.update(status='complete');store.put_job(job)
    root=tmp_path/'sensitivity'/job['id'];root.mkdir(parents=True)
    case=tmp_path/'sensitivity-cache/cases'/('a'*64);case.mkdir(parents=True)
    for name in ['input.epJSON','result.json','eplusout.err','eplusout.sql','process.log']:(case/name).write_text('unit fixture '+name)
    reference=tmp_path/'runs/ref/baseline';reference.mkdir(parents=True)
    for name in ['input.epJSON','eplusout.err','eplusout.sql']:(reference/name).write_bytes((case/name).read_bytes())
    paths=['backend/sensitivity.py','backend/energy.py','backend/ground.py','backend/models.py','scripts/replay_sensitivity.py']
    for name in paths:
        p=root/'source'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('unit source fixture '+name)
    s.dump(root/'results.json',dict(reference={'baseline':dict(cache_id='a'*64,input_sha256=ground.file_hash(case/'input.epJSON'))},cases={},source_job_id='ref',revision=1))
    (root/'weather.epw').write_text('unit weather fixture')
    archive=s.package('package-test',job['id'])
    with zipfile.ZipFile(archive) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert manifest['revision']==1 and 'weather.epw' in z.namelist()
        for name,expected in manifest['files'].items():assert __import__('hashlib').sha256(z.read(name)).hexdigest()==expected
        assert z.read('cases/'+'a'*64+'/input.epJSON')==(case/'input.epJSON').read_bytes()
    assert s.package('package-test',job['id'])==archive
    with pytest.raises(ValueError):s.package('other-project',job['id'])
