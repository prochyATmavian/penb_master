"""Intake workflow contracts; all confirmations/measurements here are synthetic."""
import copy,importlib.util,json,sys
from datetime import date,timedelta
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import intake_flow as f,intake_agent as agent,data_collection as c,drawing_workspace as w,store
from backend.models import Document,Room
from backend.app import app


def model():
    d=Document(id='synthetic-intake',name='SYNTHETIC intake',rooms=[Room(id='r',name='Synthetic room',polygon=[(0,0),(6,0),(6,4),(0,4)],height=3,story=1)])
    d.evidence=[dict(id='pdf',filename='synthetic.pdf',kind='document',pages=2,sha256='a'*64)]
    view=w.View(id='p',asset_id='pdf',page=1,name='Synthetic plan',kind='plan',page_size=(600,400),image_extent=(600,400),crop=(0,0,600,400),m_per_unit=.01,scale_denominator=100)
    section=view.model_copy(update=dict(id='s',page=2,name='Synthetic section',kind='section'))
    features=[w.Feature(id='wall',name='Synthetic wall',code='S1',kind='wall',view_id='p',points=[(0,0),(600,0)]),w.Feature(id='window',name='Synthetic window',code='W1',kind='window',view_id='p',points=[(100,0),(250,0)],edge_dimensions={0:w.Dimension(value_m=1.5,method='explicit_dimension')})]
    d.reconstruction=dict(drawing_workspace=w.Workspace(geometry_sha256='synthetic',source_hashes={'pdf':'a'*64},views=[view,section],features=features).model_dump(mode='json'))
    return d


def reviewed(d):
    for phase in f.PHASES:
        d=f.record_review(d,f.ReviewRequest(revision=d.revision,phase=phase,content_sha256=f.signatures(d)[phase],checked=True,note='Synthetic human UI test only.'))
    return d


def test_review_order_exact_content_and_downstream_staleness():
    d=model();before=d.model_dump()
    with pytest.raises(ValueError,match='přepisu'):f.record_review(d,f.ReviewRequest(revision=d.revision,phase='links',content_sha256=f.signatures(d)['links'],checked=True))
    d=reviewed(d);assert all(x['current'] for x in f.review_state(d).values())
    assert before['rooms']==d.model_dump()['rooms'] and d.model_review is None
    out=d.model_copy(deep=True);out.reconstruction['drawing_workspace']['links']=[dict(id='link',plan_wall_id='wall',section_view_id='s',note='Synthetic link')]
    check=f.review_state(out);assert check['extraction']['current'] and not check['links']['current'] and not check['materials']['current']
    out=d.model_copy(deep=True);out.rooms[0].height+=.1;assert all(not x['current'] for x in f.review_state(out).values())
    out=d.model_copy(deep=True);out.revision+=1;assert all(x['current'] for x in f.review_state(out).values())
    out.reconstruction['drawing_workspace']['features'][0]['properties']['material']='Synthetic material'
    check=f.review_state(out);assert check['extraction']['current'] and check['links']['current'] and not check['materials']['current']


def test_changed_extracted_value_or_missing_action_reopens_human_extraction_review():
    d=model();d.source_data=dict(version=1,facts=[dict(id='wall-u',status='missing',value=None,next_action='Zjistit U obvodové stěny.')],pages=[])
    d=reviewed(d)
    for changes in [dict(value=.7,status='estimated'),dict(next_action='Doložit nové zateplení a nechat specialistu určit U.')]:
        out=d.model_copy(deep=True);out.source_data['facts'][0].update(changes)
        assert all(not r['current'] for r in f.review_state(out).values())
    assert all(r['current'] for r in f.review_state(d).values())


def test_reference_precedence_fallback_and_no_silent_model_change():
    d=model();before=d.model_dump();q=f.ReferenceRequest(revision=d.revision,feature_id='window',length_m=1.51,author='SYNTHETIC tester',measured_on=date.today(),note='Synthetic measurement between two jambs.')
    p=f.reference_preview(d,q);assert p['priority']=='explicit_dimension' and p['difference_m']==pytest.approx(.01)
    d.reconstruction['drawing_workspace']['features'][1]['edge_dimensions']={}
    assert f.reference_preview(d,q)['priority']=='printed_scale'
    d.reconstruction['drawing_workspace']['views'][0].update(m_per_unit=None,scale_denominator=None)
    p=f.reference_preview(d,q);assert p['priority']=='reference_measurement' and p['derived_m_per_unit']==pytest.approx(1.51/150)
    out=f.record_reference(d,q);assert out.rooms==d.rooms and out.reconstruction==d.reconstruction and out.construction_inputs is None
    assert not out.intake_flow['references'][0]['model_changed'] and not f.state(out)['reviews']['extraction']['current']
    with pytest.raises(ValueError,match='budoucnosti'):f.reference_preview(d,q.model_copy(update=dict(measured_on=date.today()+timedelta(days=1))))
    assert before['rooms']==out.model_dump()['rooms']


def test_short_actionable_tasks_u_is_not_a_site_measurement_and_target_guard():
    d=model();state=c.state(d);q=c.Change(revision=d.revision,collection_sha256=state['collection_sha256'],operation='prepare');d=c.apply(d,c.Apply(**q.model_dump(),preview_sha256=c.preview(d,q)['preview_sha256']))
    s=f.state(d);assert len(s['tasks'])<12
    assert all(t['route']=='specialist' for t in s['tasks'] if t['id'].startswith('u-'))
    with pytest.raises(ValueError,match='existující'):f.record_gap(d,f.GapRequest(revision=d.revision,gap=f.Gap(id='bad',action='Změřit výšku místnosti',route='site',target_kind='element',target_id='invented')))
    with pytest.raises(ValueError,match='prohlídku'):f.record_gap(d,f.GapRequest(revision=d.revision,gap=f.Gap(id='photos',action='Nafotit skutečnou budovu',route='site',target_id=d.id,status='resolved',resolution='Synthetic unsupported photo completion.')))
    assert not s['ready_for_handoff'] and not s['references']


def test_api_human_round_preservation_and_generic_write_protection(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model());client=TestClient(app,base_url='http://127.0.0.1:8765');url='/api/projects/'+d.id+'/intake-flow'
    state=client.get(url).json();assert [step['id'] for step in state['steps']]==['sources','complete','building','actual','penb'] and len(state['reviews'])==3
    q=dict(revision=d.revision,phase='extraction',content_sha256=state['reviews']['extraction']['content_sha256'],checked=True)
    response=client.post(url+'/reviews',json=q);assert response.status_code==200,response.text
    saved=Document.model_validate(response.json());assert saved.revision==d.revision+1 and saved.rooms==d.rooms and saved.approved_revision is None
    assert client.post(url+'/reviews',json=q).status_code==409
    forged=saved.model_copy(deep=True);forged.intake_flow['reviews'].append({**forged.intake_flow['reviews'][0], 'id':'fake'})
    with pytest.raises(ValueError):store.save(forged,expected=saved.revision,actor='codex')
    old_client=saved.model_copy(deep=True);old_client.intake_flow=None
    retained=store.save(old_client,expected=saved.revision,actor='legacy-client');assert retained.intake_flow==saved.intake_flow
    old=copy.deepcopy(retained.intake_flow);retained.intake_flow['reviews'][0]['note']='tampered'
    with pytest.raises(ValueError):f.preserve(saved,retained,'human-ui')
    assert old['reviews'][0]['note']==saved.intake_flow['reviews'][0]['note']


def test_source_handoff_preserves_provenance_and_does_not_calculate(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);d=model();p=f.handoff(d)
    assert not p['ready'] and p['sources'][0]['sha256']=='a'*64 and p['geometry']['rooms'][0]['height']==3
    assert p['processing']==dict(normative_profiles_selected=False,calculation_performed=False,energy_inputs_applied=False,responsibility='PENB masters sestaví a přezkoumají skutečné normové vstupy.')
    with pytest.raises(ValueError,match='doplňte'):f.prepare_handoff(d,f.HandoffRequest(revision=d.revision,snapshot_sha256=p['snapshot_sha256']))
    # Only test atomic frozen export; actual readiness requires real human/expert data.
    frozen={**p,'ready':True,'blockers':[]};monkeypatch.setattr(f,'handoff',lambda doc:frozen)
    out=f.prepare_handoff(d,f.HandoffRequest(revision=d.revision,snapshot_sha256=p['snapshot_sha256']))
    receipt=out.intake_flow['handoffs'][0];path=tmp_path/'intake-handoffs'/d.id/(receipt['id']+'.json')
    assert f.read_handoff(out,receipt['id'])==frozen
    assert json.loads(path.read_text())==frozen and out.rooms==d.rooms and out.penb==d.penb


def test_job_queue_is_user_started_scoped_and_cancelable_without_real_cli(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model());monkeypatch.setattr(agent.model_feedback,'codex_binary',lambda:'/synthetic/codex')
    class NoThread:
        def __init__(self,**kwargs):pass
        def start(self):pass
    monkeypatch.setattr(agent.threading,'Thread',NoThread)
    job=agent.start(d,agent.Run(revision=d.revision,stage='analysis'),'http://127.0.0.1:8765')
    assert job['authorization']['action']=='user-started-building-intake' and job['status']=='queued'
    with pytest.raises(ValueError,match='probíhá'):agent.start(d,agent.Run(revision=d.revision,stage='analysis'),'http://127.0.0.1:8765')
    with pytest.raises(ValueError):agent.cancel('other',job['id'])
    assert agent.cancel(d.id,job['id'])['status']=='cancelled'
    text=agent.prompt(d,'analysis');assert 'tři nezávislé' in text and '3D model nyní nepřepisuj' in text and 'geometrický přepis neaplikuj' in text
    command=agent.command(tmp_path/'out.txt');assert 'rebuild_feedback' not in ' '.join(command) and 'integrations/intake_mcp.py' in ' '.join(command)
    assert 'features.multi_agent_v2=true' in command


def test_private_mcp_has_no_signatures_or_penb_and_rejects_other_project(monkeypatch):
    monkeypatch.setenv('REBUILD_INTAKE_PROJECT','synthetic-intake');monkeypatch.setenv('REBUILD_INTAKE_STAGE','model')
    sys.path.insert(0,str(Path('integrations').resolve()))
    spec=importlib.util.spec_from_file_location('isolated_intake_bridge',Path('integrations/intake_mcp.py'));module=importlib.util.module_from_spec(spec)
    import mcp_server as bridge
    before=bridge.call
    try:
        spec.loader.exec_module(module)
        module.original_call=lambda path,method='GET',body=None:dict(path=path)
        assert module.scoped_call('/drawing-workspace/schema')['path']=='/drawing-workspace/schema'
        assert 'record_intake_reference' not in module.TOOLS and 'run_penb_pipeline' not in module.TOOLS
        assert not any(x.startswith(('accept_','approve_')) for x in module.TOOLS)
        for path in ['/projects/another','/projects/synthetic-intake/penb','/projects/synthetic-intake/intake-flow/reviews']:
            with pytest.raises(ValueError):module.scoped_call(path,'POST',{})
        def edit_drawing_workspace(project_id,operation,payload):return 'must not reach'
        with pytest.raises(ValueError):module.scoped(edit_drawing_workspace)('synthetic-intake','set_link',dict(link=dict(status='confirmed')))
    finally:bridge.call=before;sys.path.pop(0)


def test_empty_intake_before_any_geometry_is_a_valid_first_step():
    d=Document(id='empty',name='Synthetic empty intake')
    s=f.state(d);assert s['counts']['features']==0 and not s['has_model'] and not s['ready_for_handoff']
    assert len(s['steps'])==5 and not f.handoff(d)['geometry']['rooms']


def test_incomplete_floor_topology_keeps_source_review_readable_but_quantities_blocked():
    d=model();d.rooms[0].elevation=0
    d.rooms.append(Room(id='upper',name='Synthetic partial upper floor',polygon=[(0,0),(5,0),(5,4),(0,4)],height=3,story=2,elevation=3))
    before=d.model_dump()
    with pytest.raises(ValueError,match='překryvy'):c.takeoff(d)
    s=c.state(d)
    assert not s['quantity_available'] and 'překryvy' in s['quantity_issue']
    assert s['summary']['energy_area_m2'] is None and s['summary']['accepted_energy_area_m2'] is None
    assert not s['collection_ready_for_transfer'] and s['targets']
    intake=f.state(d)
    assert not intake['ready_for_handoff'] and any('Výpočet výměr' in b for b in intake['blockers'])
    out=f.record_gap(d,f.GapRequest(revision=d.revision,gap=f.Gap(id='roof-height',action='Zaměřit skutečnou výšku horního podlaží.',route='site',target_id=d.id)))
    assert out.intake_flow['gaps']['roof-height']['status']=='open'
    assert d.model_dump()==before and out.rooms==d.rooms and out.settings==d.settings
    q=c.Change(revision=d.revision,collection_sha256=s['collection_sha256'],operation='prepare')
    with pytest.raises(ValueError,match='překryvy'):c.preview(d,q)


def test_background_worker_completion_is_not_a_human_review(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model());job=store.new_job(d.id,'intake-agent',d.revision);job.update(stage='analysis',api='http://127.0.0.1:8765');store.put_job(job)
    before=store.get(d.id).model_dump_json();monkeypatch.setattr(agent,'command',lambda output:['synthetic-cli'])
    monkeypatch.setenv('_','/synthetic/non-utf8-\udcac')
    class SyntheticProcess:
        returncode=0
        def __init__(self,*args,**kwargs):
            assert kwargs['env']['REBUILD_INTAKE_PROJECT']==d.id and '_' not in kwargs['env']
        def communicate(self,text,timeout):assert timeout==agent.ANALYSIS_ATTEMPT_SECONDS and d.id in text
        def poll(self):return 0
    monkeypatch.setattr(agent.subprocess,'Popen',SyntheticProcess)
    agent.worker(job);result=store.get_job(job['id'])
    assert result['status']=='failed' and result['result']['human_reviewed'] is False
    assert not result['result']['audit_complete'] and 'neuzavřel úplný rozbor' in result['error']
    assert store.get(d.id).model_dump_json()==before
