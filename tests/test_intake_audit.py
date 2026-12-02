"""Synthetic source fixtures: exhaustive accounting is not semantic certification."""
import copy, hashlib, importlib.util, io, sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from backend import actual_state, intake_audit as audit, source_data as sd, store, intake_agent, intake_flow, intake_questions
from backend.models import Document, Room
from backend.app import app


@pytest.fixture
def building(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path);store.init()
    d=Document(id='synthetic-penb-intake', name='SYNTHETIC PENB intake')
    return add_source(d, 'building', 'Synthetic source: window Uw 1.2; g is not stated.\n')


def add_source(d, id, text, suffix='txt'):
    d=d.model_copy(deep=True);folder=store.DATA/'evidence'/d.id/id;folder.mkdir(parents=True)
    filename=id+'.'+suffix;raw=text.encode();(folder/filename).write_bytes(raw)
    d.evidence.append(dict(id=id,filename=filename,pages=1,kind='document' if suffix=='txt' else 'ifc',sha256=hashlib.sha256(raw).hexdigest()))
    return d


def fact(id='window-uw', **patch):
    return dict(id=id,label='Uw celého okna',category='openings',subject='Všechna okna syntetického objektu',
        property='window_uw',status='documented',value=1.2,unit='W/m2K',state='existing',
        source_refs=[dict(asset_id='building',page=1,locator='Synthetic window record',method='text')],
        requirement_links=[dict(requirement_id='openings.windows',role='value')],
        note='Synthetic source states whole-window Uw; solar g is not provided.',**patch)


def read_pages(d):
    return sd.record(d, sd.Record(revision=d.revision,pages=[dict(asset_id=e['id'],page=1,
        status='no_model_data',method='text',note='Synthetic source fully inspected; registered source data considered separately.') for e in d.evidence]))


def reviews(d):
    result=[]
    for spec in audit.coverage.CATALOG:
        linked=audit.linked_facts(d,spec['id'])
        result.append(dict(requirement_id=spec['id'],scope_note='All distinct parts and supplied sources of this synthetic building were checked.',
            findings=[dict(part=spec['default_part'],status='partial' if linked else 'missing',
                fact_ids=[f['id'] for f in linked],missing=['Synthetic missing value for '+spec['id']],
                next_action='Supply the exact synthetic missing value for this part.',route=spec['route'])]))
    return result


def assessed(d):
    s=audit.state(d)
    return audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=s['source_manifest_sha256'],reviews=reviews(d)))


def finished(d):
    d=assessed(read_pages(d));s=audit.state(d)
    return audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=s['audit_sha256']))


def test_cannot_finish_with_unread_pages_or_unreviewed_requirements(building):
    d=assessed(building);s=audit.state(d)
    assert not s['can_finish'] and s['counts']['reviewed_requirements']==len(audit.coverage.CATALOG)
    with pytest.raises(ValueError,match='listy'):audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=s['audit_sha256']))
    d=read_pages(building);s=audit.state(d)
    assert not s['can_finish'] and s['counts']['reviewed_pages']==1
    assert s['counts']['reviewed_requirements']==0


def test_complete_first_pass_has_all_gaps_and_survives_reload_without_human_acceptance(building):
    d=sd.record(building,sd.Record(revision=1,facts=[fact()]))
    d=store.save(finished(d));s=audit.state(store.get(d.id))
    assert s['complete'] and s['counts']['requirements']==len(audit.coverage.CATALOG)
    assert s['counts']['remaining']==len(audit.coverage.CATALOG)
    assert not s['semantic_extraction_certified'] and not s['can_generate_valid_penb']
    assert not d.intake_flow.get('reviews') and d.approved_revision is None
    row=audit.state(d,'openings.windows')
    assert row['facts'][0]['value']==1.2 and row['rows'][0]['findings'][0]['status']=='partial'
    assert intake_flow.handoff(d)['source_registry']['facts'][0]['id']=='window-uw'
    intake=intake_flow.state(d)
    assert not intake['ready_for_handoff'] and len(intake['building_input_gaps'])==len(audit.coverage.CATALOG)-1
    assert intake['needs_map_context']


def test_late_photos_and_estimates_are_reviewed_without_reopening_owner_questions(building):
    building.rooms=[Room(id='room',name='Synthetic room',polygon=[(0,0),(5,0),(5,5),(0,5)])]
    d=store.save(finished(building));old=audit.state(d);old_questions=intake_questions.external_signature(d)
    old_pages=sd.assess(d)['page_counts']
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}'
    photo=io.BytesIO();Image.new('RGB',(80,60),'#468566').save(photo,'PNG')
    uploaded=client.post(url+'/assets',files={'files':('synthetic-actual.png',photo.getvalue(),'image/png')},data={'role':'actual-photo'})
    assert uploaded.status_code==200,uploaded.text
    d=store.get(d.id);state=actual_state.state(d);assert state['photo_count']==1 and not state['ready']
    assert audit.state(d)['audit_sha256']==old['audit_sha256'] and intake_questions.external_signature(d)==old_questions
    assert 'Zapracovat fotografie v kroku Reálný stav.' in intake_flow.state(d)['blockers']
    assert sd.assess(d)['page_counts']==old_pages
    job=store.new_job(d.id,'intake-agent',d.revision)
    job.update(stage='actual',status='running',**intake_agent.prepare_actual(d));store.put_job(job)
    aid=state['photos'][0]['id']
    body=dict(revision=d.revision,job_id=job['id'],input_sha256=state['input_sha256'],
        photos=[dict(asset_id=aid,observation='The synthetic photo shows a comparable window frame.')],facts=[dict(id='estimated-photo-g',
            property='glass_g',category='openings',subject='Synthetic window',status='estimated',value=.55,unit='1',
            note='Working estimate based on a comparable glazing assembly in the building.',
            source_refs=[dict(asset_id=aid,page=1,locator='Synthetic window area',method='visual')],
            requirement_links=[dict(requirement_id='openings.windows',role='value')])])
    assert client.post(url+'/actual-state',json={**body,'photos':[body['photos'][0],body['photos'][0]]}).status_code==422
    assert intake_agent.finalize_job({**job},'Summary without saved review')['status']=='failed'
    saved=client.post(url+'/actual-state',json=body);assert saved.status_code==200,saved.text
    d=store.get(d.id);assert actual_state.state(d)['current']
    assert d.source_data['facts'][-1]['actual_state'] and d.source_data['facts'][-1]['status']=='estimated'
    assert intake_flow.handoff(d)['actual_state']['estimates'][0]['value']==.55
    pending=intake_flow.state(d)['actual_state']
    assert pending['current'] and not pending['completed']
    approval_url=url+'/intake-flow/approve-actual'
    assert client.post(approval_url,json=dict(revision=d.revision,content_sha256='premature',checked=True)).status_code==422
    assert audit.state(d)['complete'] and audit.state(d)['audit_sha256']==old['audit_sha256']
    assert intake_questions.external_signature(d)==old_questions
    completed=intake_agent.finalize_job(job,'Completed review')
    assert completed['result']['estimate_count']==1
    store.put_job(completed)
    state=intake_flow.state(d)
    assert 'Schválit 3D model po zapracování fotografií.' in state['blockers']
    approval=dict(revision=d.revision,content_sha256=state['actual_state']['approval_sha256'],checked=True)
    assert client.post(approval_url,json={**approval,'content_sha256':'previous-model'}).status_code==422
    response=client.post(approval_url,json=approval)
    assert response.status_code==200,response.text
    d=store.get(d.id)
    approved=intake_flow.state(d)
    assert approved['actual_state']['approved']
    assert 'Schválit 3D model po zapracování fotografií.' not in approved['blockers']
    assert 'Schválit 3D model po zapracování fotografií.' not in intake_flow.handoff(d)['blockers']
    assert approved['can_prepare_penb'] and not approved['ready_for_handoff']
    response=client.post(url+'/intake-flow/run',json=dict(revision=d.revision,stage='penb',execution='chat',request_id='penb-click'))
    assert response.status_code==200,response.text
    penb_job=response.json()
    assert penb_job['stage']=='penb' and penb_job['status']=='queued'
    assert intake_agent.active_penb_preparation(d.id)
    assert intake_agent.finalize_job(penb_job,'Chybí ověřené výpočtové vstupy.')['result']['technical_blockers']
    changed_geometry=d.model_copy(deep=True)
    changed_geometry.rooms[0].height+=.15
    assert not intake_flow.state(changed_geometry)['actual_state']['approved']
    more=d.model_copy(deep=True)
    more.evidence.append({**more.evidence[-1],'id':'additional-photo'})
    assert not intake_flow.state(more)['actual_state']['approved']
    assert not d.approved_revision and not d.photo_evidence.get('annotations')

def test_correcting_legacy_photo_scope_restores_exact_audit_and_keeps_photo_approval(building):
    building.rooms=[Room(id='room',name='Synthetic room',polygon=[(0,0),(5,0),(5,5),(0,5)])]
    d=store.save(finished(building))
    original=audit.state(d)['audit_sha256']
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}'
    photo=io.BytesIO();Image.new('RGB',(80,60),'#468566').save(photo,'PNG')
    assert client.post(url+'/assets',files={'files':('legacy-photo.png',photo.getvalue(),'image/png')},data={'role':'photo'}).status_code==200
    d=store.get(d.id)
    assert not audit.state(d)['complete']
    photos,fingerprint=actual_state.inputs(d)
    job=store.new_job(d.id,'intake-agent',d.revision)
    job.update(stage='actual',status='running',**intake_agent.prepare_actual(d));store.put_job(job)
    body=actual_state.Record(revision=d.revision,job_id=job['id'],input_sha256=fingerprint,
        photos=[dict(asset_id=photos[0]['id'],observation='The synthetic source confirms the exterior wall.')])
    d=store.save(actual_state.record(d,body,job),expected=d.revision,actor='photo-evidence')
    store.put_job(intake_agent.finalize_job(job,'The photograph was reviewed.'))
    token=intake_flow.state(d)['actual_state']['approval_sha256']
    assert client.post(url+'/intake-flow/approve-actual',json=dict(revision=d.revision,content_sha256=token,checked=True)).status_code==200
    approved=store.get(d.id)
    corrected=approved.model_copy(deep=True)
    corrected.evidence[-1]['actual_state_photo']=True
    assert audit.state(corrected)['complete'] and audit.state(corrected)['audit_sha256']==original
    state=intake_flow.state(corrected)['actual_state']
    assert state['approved'] and state['approval_sha256']==token
    assert corrected.photo_evidence==approved.photo_evidence and corrected.intake_flow==approved.intake_flow
    corrected.evidence[-1]['sha256']='d'*64
    assert not intake_flow.state(corrected)['actual_state']['approved']


def test_analysis_resumes_saved_pages_then_completes_assessment_and_opens_questionnaire(building,monkeypatch):
    from backend import intake_questions
    doc=store.save(add_source(building,'second','Synthetic source with no further model data.'))
    job=store.new_job(doc.id,'intake-agent',doc.revision)
    job.update(stage='analysis',api='http://127.0.0.1:8765');store.put_job(job)
    steps=[]

    def attempt(active,folder,prompt,timeout):
        current=store.get(doc.id)
        current_audit=audit.state(current)
        phase=active['analysis_phase']
        steps.append((phase,current_audit['counts']['reviewed_pages'],current_audit['counts']['reviewed_requirements']))
        if phase=='sources':
            source=next(p for p in current_audit['inventory'] if p['status']=='unreviewed')
            page=dict(asset_id=source['asset_id'],page=source['page'],status='no_model_data',method='text',
                      note='Synthetic source inspected in a bounded background attempt.')
            store.save(sd.record(current,sd.Record(revision=current.revision,pages=[page])),expected=current.revision,actor='source-data')
            return '',False # Codex stopped after saving, before it could return an answer.
        assert 'Čtení všech listů je doloženo' in prompt
        pending={row['id'] for row in current_audit['rows'] if not row['reviewed']}
        batch=[r for r in reviews(current) if r['requirement_id'] in pending][:26]
        validated=audit.record(current,audit.Record(revision=current.revision,
            source_manifest_sha256=current_audit['source_manifest_sha256'],reviews=batch))
        store.save(validated,expected=current.revision,actor='intake-flow')
        return 'Synthetic assessment saved',True

    monkeypatch.setattr(intake_agent,'run_attempt',attempt)
    intake_agent.worker(job)
    assert steps==[('sources',0,0),('sources',1,0),('requirements',2,0),('requirements',2,26)]
    job=store.get_job(job['id'])
    current=store.get(doc.id)
    assert job['status']=='complete' and job['result']['audit_complete']
    assert audit.state(current)['counts']['reviewed_requirements']==52
    questionnaire=intake_questions.state(current)
    assert questionnaire['available'] and questionnaire['questions']
    assert current.approved_revision is None


def test_context_does_not_become_uw_and_all_known_values_must_be_accounted_for(building):
    d=sd.record(building,sd.Record(revision=1,facts=[fact()]))
    review=next(r for r in reviews(d) if r['requirement_id']=='openings.windows')
    review['findings'][0]['fact_ids']=[]
    body=lambda:audit.Record(revision=1,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=[review])
    with pytest.raises(ValueError,match='všechny uložené'):audit.record(d,body())
    review['findings'][0].update(fact_ids=['window-uw'],status='missing')
    with pytest.raises(ValueError,match='Doložený údaj'):audit.record(d,body())
    review['findings'][0]['status']='partial'
    assert audit.record(d,body()).source_data==d.source_data
    context=fact();context.update(value='dvojsklo',requirement_links=[dict(requirement_id='openings.windows',role='context')])
    d=sd.record(building,sd.Record(revision=1,facts=[context]))
    review['findings'][0]['status']='documented'
    with pytest.raises(ValueError,match='nikoli pouze kontext'):audit.record(d,body())


def test_unclassified_data_cannot_get_lost_and_later_batches_preserve_previous_reviews(building):
    unclassified=fact();unclassified['requirement_links']=[]
    d=sd.record(building,sd.Record(revision=1,facts=[unclassified]));d=assessed(read_pages(d));s=audit.state(d)
    assert s['unclassified_fact_ids']==['window-uw'] and not s['can_finish']
    d=finished(building);before=copy.deepcopy(d.intake_flow['audit']['reviews'])
    single=reviews(d)[0]
    d=audit.record(d,audit.Record(revision=1,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=[single]))
    assert set(d.intake_flow['audit']['reviews'])==set(before)
    assert d.intake_flow['audit']['receipts']


def test_new_fact_reopens_its_review_new_source_reopens_scope_and_keeps_previous_data(building):
    d=finished(building)
    changed=sd.record(d,sd.Record(revision=1,facts=[fact()]))
    s=audit.state(changed)
    assert not s['complete'] and s['counts']['reviewed_requirements']==len(audit.coverage.CATALOG)-1
    assert next(r for r in s['rows'] if r['id']=='openings.windows')['stale']
    changed=add_source(changed,'new-source','Synthetic roof insulation is stated here.')
    s=audit.state(changed)
    assert not s['complete'] and s['counts']['reviewed_requirements']==0
    assert changed.source_data['facts'][0]['value']==1.2 and changed.intake_flow['audit']['receipts']


def test_unknown_is_not_absence_and_specialist_choice_cannot_mask_missing_geometry(building):
    d=read_pages(building);review=reviews(d)[0]
    review['findings'][0]['status']='not_applicable'
    def save():return audit.record(d,audit.Record(revision=1,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=[review]))
    with pytest.raises(ValueError,match='neznámé není'):save()
    review=next(r for r in reviews(d) if r['requirement_id']=='geometry.levels')
    review['findings'][0]['status']='to_decide'
    with pytest.raises(ValueError,match='Odborná volba'):save()
    review['findings'][0]['status']='to_derive'
    with pytest.raises(ValueError,match='Dopočet modelu'):save()


def test_api_revision_frozen_source_manifest_and_download_export(building):
    d=store.save(read_pages(building));client=TestClient(app,base_url='http://127.0.0.1:8765')
    url='/api/projects/'+d.id+'/intake-flow/audit';s=client.get(url).json()
    response=client.post(url,json=dict(revision=d.revision,source_manifest_sha256=s['source_manifest_sha256'],reviews=reviews(d)))
    assert response.status_code==200,response.text
    assert client.post(url,json=dict(revision=d.revision,source_manifest_sha256=s['source_manifest_sha256'],reviews=reviews(d))).status_code==409
    s=response.json();response=client.post(url+'/finish',json=dict(revision=s['revision'],audit_sha256=s['audit_sha256']))
    assert response.status_code==200,response.text
    assert response.json()['complete']
    exported=client.get(url+'/export');assert exported.status_code==200 and exported.json()['audit']['complete']
    current=store.get(d.id);changed=add_source(current,'second','Synthetic second document.')
    with pytest.raises(ValueError,match='Sada podkladů'):audit.record(changed,audit.Record(revision=changed.revision,source_manifest_sha256=s['source_manifest_sha256'],reviews=reviews(changed)))


def test_long_text_is_never_silently_clipped_and_requires_complete_read_ranges(building):
    d=add_source(building,'long-source','Synthetic text. '*1300+'\nUw at the very end = 1.1 W/m2K')
    d=store.save(d);client=TestClient(app,base_url='http://127.0.0.1:8765');base='/api/projects/'+d.id+'/assets/long-source'
    inspection=client.get(base+'/inspection').json()
    assert inspection['text_truncated'] and len(inspection['text'])==12000
    offset=0;text='';ranges=[]
    while True:
        chunk=client.get(base+'/text-chunk',params=dict(offset=offset,limit=7000)).json()
        text+=chunk['text'];ranges.append([chunk['offset'],chunk['end']])
        if chunk['next_offset'] is None:break
        offset=chunk['next_offset']
    assert text.endswith('Uw at the very end = 1.1 W/m2K') and len(text)==inspection['text_total_characters']
    page=dict(asset_id='long-source',page=1,status='no_model_data',method='text',note='Synthetic full long-text review; ranges are recorded.')
    with pytest.raises(ValueError,match='úplné čtení'):sd.record(d,sd.Record(revision=d.revision,pages=[page]))
    page['text_ranges']=[ranges[0],ranges[-1]]
    with pytest.raises(ValueError,match='nepokrývají'):sd.record(d,sd.Record(revision=d.revision,pages=[page]))
    page['text_ranges']=ranges
    assert sd.record(d,sd.Record(revision=d.revision,pages=[page])).source_data['pages'][0]['text_ranges']==ranges


def test_unread_native_model_is_part_of_first_pass_and_unreadable_file_blocks_finish(building):
    d=add_source(building,'model','SYNTHETIC IFC fixture, not a valid IFC model.','ifc')
    assert {p['asset_id'] for p in audit.state(d)['inventory']}=={'building','model'}
    assert {p['asset_id'] for p in sd.inventory(d)}=={'building'}
    d=finished(d);assert audit.state(d)['complete']
    path=store.DATA/'evidence'/d.id/'model'/'model.ifc';path.write_text('Changed source bytes.')
    s=audit.state(d);assert not s['complete'] and any(p['read_error'] for p in s['inventory'])


def test_downstream_stage_cannot_start_before_full_audit(building,monkeypatch):
    monkeypatch.setattr(intake_agent.model_feedback,'codex_binary',lambda:'/synthetic/codex')
    for stage in ['model','materials','zones','systems','penb']:
        with pytest.raises(ValueError,match='první průchod'):intake_agent.start(building,intake_agent.Run(revision=1,stage=stage),'http://127.0.0.1:8765')
    text=intake_agent.prompt(building,'analysis')
    for phrase in ['finish_intake_audit','read_evidence_text','requirement_id','malé dávky','VŠECHNY požadavky','první neprověřenou']:
        assert phrase in text
    assert 'Běžné čtení textu nikdy nepopisuj jako tři nezávislé přepisy' in text


def test_method_contract_is_exact_but_loaded_one_branch_at_a_time():
    from backend.penb_assessment_models import Assessment
    schema=Assessment.model_json_schema()
    group=audit.contract('heating')
    assert 'heating' in [f['id'] for f in group['fields']] and group['schema'] is None
    field=audit.contract('heating','heating')
    assert field['schema']==schema['properties']['heating'] and '$defs' not in field
    name=field['dependent_definitions'][0]
    assert audit.contract('heating','heating',name)['schema']==schema['$defs'][name]
    for args in [('unknown',),('heating','pv'),('heating','heating','DoesNotExist')]:
        with pytest.raises(ValueError):audit.contract(*args)


def test_one_building_run_prepares_all_internal_stages_without_human_approval(building,monkeypatch):
    d=store.save(finished(building))
    monkeypatch.setattr(intake_agent.model_feedback,'codex_binary',lambda:'/synthetic/codex')
    class NoThread:
        def __init__(self,**kwargs):pass
        def start(self):pass
    monkeypatch.setattr(intake_agent.threading,'Thread',NoThread)
    job=intake_agent.start(d,intake_agent.Run(revision=d.revision,stage='building'),'http://127.0.0.1:8765')
    assert job['status']=='queued' and job['stage']=='building'
    text=intake_agent.prompt(d,'building')
    assert text.index('1. pracovní 3D') < text.index('2. přiřazení materiálů') < text.index('3. tepelné zóny') < text.index('4. soustavy')
    assert 'Nevytvářej lidská potvrzení ani odborné přijetí' in text
    saved=store.get(d.id);assert not saved.intake_flow.get('reviews') and saved.approved_revision is None


@pytest.mark.parametrize('stage',['analysis','building','model','materials','zones','systems','penb'])
def test_private_stage_tools_are_real_and_cannot_approve_or_cross_projects(stage,monkeypatch):
    monkeypatch.setenv('REBUILD_INTAKE_PROJECT','synthetic-project');monkeypatch.setenv('REBUILD_INTAKE_STAGE',stage)
    sys.path.insert(0,str(Path('integrations').resolve()))
    import mcp_server as bridge
    previous=bridge.call
    try:
        spec=importlib.util.spec_from_file_location('synthetic_intake_'+stage,Path('integrations/intake_mcp.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        module.original_call=lambda path,method='GET',body=None:dict(path=path,project_id='synthetic-project')
        assert {'get_intake_audit','record_intake_audit','finish_intake_audit','read_evidence_text'}<=set(module.TOOLS)
        assert 'run_penb_pipeline' not in module.TOOLS
        assert ('preview_penb_pipeline' in module.TOOLS)==(stage in ('building','penb'))
        if stage=='building':
            assert {'apply_document_building','apply_data_collection','apply_thermal_zoning'}<=set(module.TOOLS)
        if stage=='analysis':
            assert not {'edit_drawing_workspace','get_drawing_workspace_schema','get_document_building_schema'}&set(module.TOOLS)
            def record_source_data(project_id,expected_revision,facts):return dict(project_id=project_id,revision=expected_revision+1)
            with pytest.raises(ValueError,match='trasy'):
                module.scoped(record_source_data)('synthetic-project',1,[dict(property='source_2d_trace',value={'A':[],'B':[],'C':[]})])
            assert module.scoped(record_source_data)('synthetic-project',1,[dict(property='source_2d_trace',disposition='exclude')])['revision']==2
        assert not any(name.startswith(('approve_','accept_','complete_visit')) for name in module.TOOLS)
        with pytest.raises(ValueError):module.scoped_call('/projects/other/intake-flow/audit')
        with pytest.raises(ValueError):module.scoped_call('/projects/synthetic-project/intake-flow/reviews','POST',{})
        if stage=='penb':assert module.scoped_call('/penb/normative')['path']=='/penb/normative'
        else:
            with pytest.raises(ValueError):module.scoped_call('/projects/synthetic-project/penb/pipeline/run','POST',{})
        # Mutation replies must not replay the whole growing source ledger.
        def record_intake_gap(project_id,expected_revision,gap):
            return dict(id=project_id,revision=expected_revision+1,source_data={'large':'x'*100000})
        compact=module.scoped(record_intake_gap)('synthetic-project',1,{'id':'synthetic-gap'})
        assert compact==dict(project_id='synthetic-project',revision=2,gap_id='synthetic-gap',saved=True)
    finally:
        bridge.call=previous;sys.path.pop(0)


def test_real_values_on_a_deferred_page_keep_analysis_running(building,monkeypatch):
    page=dict(asset_id='building',page=1,status='deferred',method='text',
              note='Synthetic small details require original-source region inspection.')
    doc=store.save(sd.record(building,sd.Record(revision=building.revision,pages=[page])))
    job=store.new_job(doc.id,'intake-agent',doc.revision)
    job.update(stage='analysis',api='http://127.0.0.1:8765');store.put_job(job)
    attempts=[]
    def attempt(active,folder,prompt,timeout):
        current=store.get(doc.id);phase=active['analysis_phase'];attempts.append(phase)
        if phase=='source_details':
            assert 'region=' in prompt and 'max_dimension=3000' in prompt and 'rotation=180' in prompt
            number=attempts.count('source_details')
            if number<=3:
                entry=fact(id='detail-'+str(number));entry['value']=1.2+number
                updated=sd.record(current,sd.Record(revision=current.revision,facts=[entry]))
            else:
                updated=sd.record(current,sd.Record(revision=current.revision,pages=[{**page,'status':'extracted',
                    'fact_ids':['detail-1','detail-2','detail-3']}]))
        else:
            report=audit.state(current)
            updated=audit.record(current,audit.Record(revision=current.revision,
                source_manifest_sha256=report['source_manifest_sha256'],reviews=reviews(current)))
        store.save(updated,expected=current.revision,actor='source-data' if phase=='source_details' else 'intake-flow')
        return 'Synthetic values saved',True
    monkeypatch.setattr(intake_agent,'run_attempt',attempt)
    intake_agent.worker(job)
    result=store.get_job(job['id'])
    assert attempts==['source_details']*4+['requirements']
    assert result['status']=='complete' and audit.state(store.get(doc.id))['complete']
    assert [item['new_facts'] for item in result['analysis_attempts'][:3]]==[1,1,1]
    assert store.get(doc.id).approved_revision is None


def test_five_unreadable_details_do_not_block_all_52_penb_reviews(building,monkeypatch):
    doc=building
    for number in range(2,19):doc=add_source(doc,'sheet-'+str(number),'Synthetic drawing detail.')
    pages=[dict(asset_id=e['id'],page=1,status='deferred' if i<5 else 'no_model_data',method='text',
                note='Synthetic fully attempted source; its remaining small detail is explicitly unreadable.')
           for i,e in enumerate(doc.evidence)]
    doc=store.save(sd.record(doc,sd.Record(revision=doc.revision,pages=pages)))
    job=store.new_job(doc.id,'intake-agent',doc.revision)
    job.update(stage='analysis',api='http://127.0.0.1:8765');store.put_job(job)
    phases=[]
    def attempt(active,folder,prompt,timeout):
        phase=active['analysis_phase'];phases.append(phase)
        if phase=='requirements':
            assert 'Neoznačuj je za prověřené' in prompt
            current=store.get(doc.id);report=audit.state(current)
            updated=audit.record(current,audit.Record(revision=current.revision,
                source_manifest_sha256=report['source_manifest_sha256'],reviews=reviews(current)))
            store.save(updated,expected=current.revision,actor='intake-flow')
        return 'Synthetic genuinely unreadable detail remains',True
    monkeypatch.setattr(intake_agent,'run_attempt',attempt)
    intake_agent.worker(job)
    result=store.get_job(job['id']);report=audit.state(store.get(doc.id))
    assert phases==['source_details','source_details','requirements']
    assert report['counts']['reviewed_pages']==13 and report['counts']['reviewed_requirements']==52
    assert not report['complete'] and result['status']=='failed'
    assert 'Ve dvou navazujících' not in result['error']
    assert result['analysis_blocked_phases']==['source_details']


def test_note_rewrites_duplicate_facts_and_repeated_values_are_not_new_work(building):
    before=sd.record(building,sd.Record(revision=building.revision,facts=[fact()]))
    tokens=intake_agent.audit_progress(audit.state(before),before)
    rewritten=before.model_copy(deep=True)
    rewritten.source_data['facts'][0]['note']='Rewritten description with no newly inspected value.'
    duplicate=copy.deepcopy(rewritten.source_data['facts'][0]);duplicate['id']='duplicate'
    rewritten.source_data['facts'].append(duplicate)
    assert intake_agent.audit_progress(audit.state(rewritten),rewritten)==tokens
    changed=before.model_copy(deep=True);changed.source_data['facts'][0]['value']=1.3
    new=intake_agent.audit_progress(audit.state(changed),changed)
    assert new-tokens
    seen=tokens|new
    assert not intake_agent.audit_progress(audit.state(before),before)-seen


def test_failed_overview_switches_to_details_and_cancellation_prevents_followup(building,monkeypatch,tmp_path):
    doc=store.save(building);job=store.new_job(doc.id,'intake-agent',doc.revision)
    job.update(stage='analysis',api='http://127.0.0.1:8765');store.put_job(job)
    phases=[]
    def attempt(active,folder,prompt,timeout):
        phases.append(active['analysis_phase'])
        if active['analysis_phase']=='source_details':
            saved=store.get_job(job['id']);saved['cancel_requested']=True;store.put_job(saved)
        return '',False
    monkeypatch.setattr(intake_agent,'run_attempt',attempt)
    intake_agent.worker(job)
    assert phases==['sources','source_details']
    assert store.get_job(job['id'])['status']=='cancelled'
