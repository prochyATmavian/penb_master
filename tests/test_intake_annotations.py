"""Drawing answers retain original page coordinates and user statements."""
import copy,hashlib,json
import fitz
import pytest
from fastapi.testclient import TestClient
from backend import intake_questions as q,intake_audit as audit,source_data as sd,store
from backend.app import app
from test_intake_audit import building,reviews


@pytest.fixture
def annotated_project(building):
    out=building.model_copy(deep=True);pdf=fitz.open()
    for floor in range(1,4):
        page=pdf.new_page(width=400,height=300);page.insert_text((30,30),f'Synthetic floor plan {floor}')
        page.draw_rect(fitz.Rect(60,60,300,240))
    raw=pdf.tobytes();pdf.close()
    folder=store.DATA/'evidence'/out.id/'plans';folder.mkdir()
    (folder/'plans.pdf').write_bytes(raw)
    out.evidence.append(dict(id='plans',filename='plans.pdf',pages=3,kind='document',sha256=hashlib.sha256(raw).hexdigest()))
    facts=[dict(id=f'plan-{page}',label=f'Synthetic floor {page}',category='geometry',subject=f'Floor {page}',
        property='plan_sheet_availability',status='documented',value={'title':f'Floor {page}'},unit='text',state='existing',
        note='Synthetic drawing title identifies this source page, without any heating declaration.',
        source_refs=[dict(asset_id='plans',page=page,locator='Synthetic printed plan title',method='visual')],
        requirement_links=[dict(requirement_id='geometry.plans',role='value'),dict(requirement_id='zones.use',role='context')]) for page in range(1,4)]
    out=sd.record(out,sd.Record(revision=out.revision,facts=facts,pages=[dict(asset_id=asset['id'],page=page,
        status='extracted' if asset['id']=='plans' else 'no_model_data',method='visual' if asset['id']=='plans' else 'text',
        fact_ids=[f'plan-{page}'] if asset['id']=='plans' else [],
        note='Entire synthetic page inspected; explicit facts retained separately.') for asset in out.evidence for page in range(1,asset['pages']+1)]))
    out=audit.record(out,audit.Record(revision=out.revision,source_manifest_sha256=audit.state(out)['source_manifest_sha256'],reviews=reviews(out)))
    return audit.finish(out,audit.Finish(revision=out.revision,audit_sha256=audit.state(out)['audit_sha256']))


def form_parts(doc):
    form=q.state(doc);question=next(item for item in form['questions'] if item['requirement_id']=='zones.use')
    return form,question,question['picker_fields'][0]


def region(doc,**patch):
    sha=next(asset['sha256'] for asset in doc.evidence if asset['id']=='plans')
    return dict(id='room-region',asset_id='plans',page=2,source_sha256=sha,category='unheated',label='Synthetic room',
        polygon=[[.1,.2],[.4,.2],[.4,.6],[.1,.6]],**patch)


def body(doc,regions):
    form,question,field=form_parts(doc)
    return q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[
        dict(question_id=question['id'],value={'selections':{field['id']:{'regions':regions}}})])


def test_heating_question_displays_all_registered_original_plan_sheets(annotated_project):
    form,question,field=form_parts(annotated_project)
    assert field['dataset']=='plan_regions'
    assert field['option_ids']==['heated','indirect','unheated','unknown']
    assert [(ref['asset_id'],ref['page'],ref['label']) for ref in question['references']]==[
        ('plans',1,'Floor 1'),('plans',2,'Floor 2'),('plans',3,'Floor 3')]
    assert all(ref['kind']=='drawing' and len(ref['sha256'])==64 for ref in question['references'])
    assert 'Nevybrané prostory' in question['instruction']


def test_annotations_autosave_reload_and_publish_without_approving_or_changing_geometry(annotated_project):
    doc=store.save(annotated_project);before=copy.deepcopy(doc.source_data);receipt=audit.state(doc)['receipt']
    marks=[region(doc),{**region(doc),'id':'floor-three','page':3,'category':'indirect'}]
    request=body(doc,marks)
    response=TestClient(app,base_url='http://127.0.0.1:8765').post(f'/api/projects/{doc.id}/intake-flow/answers/autosave',json=request.model_dump(mode='json'))
    assert response.status_code==200,response.text
    saved=store.get(doc.id);form,question,field=form_parts(saved)
    entry=form['answers'][question['id']];chosen=entry['chosen_values'][0]
    assert entry['value']['selections'][field['id']]['regions']==marks
    assert chosen['mode']=='regions' and chosen['basis']=='user_selection'
    assert chosen['regions'][0]['filename']=='plans.pdf' and chosen['regions'][0]['page']==2
    assert chosen['coverage']=='marked_regions_only' and chosen['unmarked']=='unknown'
    assert saved.source_data==before and audit.state(saved)['receipt']==receipt
    assert saved.rooms==doc.rooms and saved.building==doc.building and saved.approved_revision is None
    published=q.publish_pending(saved)
    asset=next(asset for asset in published.evidence if asset.get('owner_questionnaire'))
    text=(store.DATA/'evidence'/published.id/asset['id']/asset['filename']).read_text()
    payload=json.loads(text[text.index('{\n'):])
    assert payload['answers'][0]['chosen_values'][0]==chosen


@pytest.mark.parametrize('patch',[
    dict(page=4),dict(asset_id='building'),dict(category='arbitrary'),dict(source_sha256='0'*64),
    dict(polygon=[[0,0],[1,1],[1,0],[0,1]]),dict(polygon=[[-.1,0],[.5,0],[.2,.5]]),
])
def test_invalid_or_stale_annotation_is_rejected(annotated_project,patch):
    doc=annotated_project
    with pytest.raises(ValueError):q.record(doc,body(doc,[{**region(doc),**patch}]))


def test_last_mark_can_be_removed_without_claiming_no_heating(annotated_project):
    doc=q.record(annotated_project,body(annotated_project,[region(annotated_project)]),defer=True)
    updated=q.record(doc,body(doc,[]),defer=True)
    form,question,field=form_parts(updated)
    chosen=form['answers'][question['id']]['chosen_values'][0]
    assert chosen['regions']==[] and chosen['unmarked']=='unknown'
    assert updated.source_data==annotated_project.source_data


def test_generic_marking_question_uses_its_own_drawing_and_categories(annotated_project):
    doc=annotated_project;items=reviews(doc)
    finding=next(row for row in items if row['requirement_id']=='shading.devices')['findings'][0]
    finding.update(route='owner',owner_fields=[dict(id='scope',label='Vyznačte clony v podkladu',dataset='plan_regions',option_ids=['marked'])],
        owner_references=[dict(asset_id='plans',page=3,label='Third floor shading drawing',kind='drawing')])
    doc=audit.record(doc,audit.Record(revision=doc.revision,source_manifest_sha256=audit.state(doc)['source_manifest_sha256'],reviews=items))
    doc=audit.finish(doc,audit.Finish(revision=doc.revision,audit_sha256=audit.state(doc)['audit_sha256']))
    question=next(item for item in q.state(doc)['questions'] if item['requirement_id']=='shading.devices')
    assert [ref['page'] for ref in question['references']]==[3]
    mark={**region(doc),'page':3,'category':'marked'}
    form=q.state(doc)
    out=q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[dict(
        question_id=question['id'],value={'selections':{'scope':{'regions':[mark]}}})]))
    assert q.state(out)['answers'][question['id']]['chosen_values'][0]['regions'][0]['category']=='marked'


def prepare_body(doc,**patch):
    from backend import intake_annotations as annotations
    form,question,field=form_parts(doc);mark=region(doc)
    page=dict(asset_id=mark['asset_id'],page=mark['page'],source_sha256=mark['source_sha256'],status='complete',gaps=[],note='All synthetic room areas on this sheet were reviewed.',regions=[dict(id='p2-room',label='Synthetic room',room_code='201',polygon=mark['polygon'],basis='inferred',note='Source-bound display outline, not metric geometry.')])
    return annotations.Prepare.model_validate(dict(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],question_id=question['id'],pages=[page],**patch))


def test_ai_prepared_spaces_are_separate_from_user_heating_and_survive_other_flow_writes(annotated_project):
    from backend import intake_annotations as annotations,intake_flow
    doc=store.save(annotated_project);before=q.state(doc);receipt=audit.state(doc)['receipt']
    request=prepare_body(doc)
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    response=client.post(f'/api/projects/{doc.id}/intake-flow/prepared-regions',json=request.model_dump(mode='json'))
    assert response.status_code==200,response.text
    saved=store.get(doc.id);form,question,field=form_parts(saved)
    assert form['answers']==before['answers'] and saved.source_data==doc.source_data
    assert audit.state(saved)['receipt']==receipt and saved.approved_revision is None
    candidate=question['prepared_regions'][0]
    assert candidate['room_code']=='201' and 'category' not in candidate
    assert form['questionnaire_sha256']!=before['questionnaire_sha256']
    assert intake_flow.ledger(saved).prepared_regions
    mark={**region(saved),'candidate_id':candidate['id']}
    selected=q.record(saved,body(saved,[mark]),defer=True)
    form,question,field=form_parts(selected);chosen=form['answers'][question['id']]['chosen_values'][0]['regions'][0]
    assert chosen['category']=='unheated' and chosen['geometry_basis']=='inferred' and chosen['room_code']=='201'
    assert chosen['scope']=='identified_space' and chosen['selection_geometry_only']
    assert form['answers'][question['id']]['chosen_values'][0]['coverage']=='selected_spaces'
    assert selected.source_data==saved.source_data and selected.building==saved.building


def test_forged_prepared_outline_is_rejected_and_selected_geometry_is_preserved(annotated_project):
    from backend import intake_annotations as annotations
    prepared=annotations.prepare(annotated_project,prepare_body(annotated_project))
    selected=q.record(prepared,body(prepared,[{**region(prepared),'candidate_id':'p2-room'}]),defer=True)
    with pytest.raises(ValueError,match='plocha se změnila'):
        q.record(prepared,body(prepared,[{**region(prepared),'candidate_id':'p2-room','polygon':[[.2,.2],[.5,.2],[.5,.5],[.2,.5]]}]))
    new=prepare_body(selected).model_copy(deep=True)
    new.pages[0].regions[0].polygon=[(.2,.2),(.5,.2),(.5,.5),(.2,.5)]
    updated=annotations.prepare(selected,new)
    assert form_parts(updated)[1]['prepared_regions'][0]['polygon']==form_parts(selected)[1]['prepared_regions'][0]['polygon']
    assert q.state(updated)['answers']==q.state(selected)['answers']


def test_preparation_checks_revision_source_and_disallows_heating_declarations(annotated_project):
    from backend import intake_annotations as annotations
    request=prepare_body(annotated_project)
    stale=request.model_copy(update={'revision':999})
    with pytest.raises(ValueError):annotations.prepare(annotated_project,stale)
    wrong=request.model_copy(deep=True);wrong.pages[0].source_sha256='0'*64
    with pytest.raises(ValueError):annotations.prepare(annotated_project,wrong)
    raw=request.model_dump(mode='json');raw['pages'][0]['regions'][0]['category']='heated'
    with pytest.raises(ValueError):annotations.Prepare.model_validate(raw)


def test_background_preparation_stops_after_no_progress_without_reopening_audit(annotated_project,monkeypatch,tmp_path):
    from backend import intake_agent
    doc=store.save(annotated_project);receipt=audit.state(doc)['receipt'];calls=[]
    job=store.new_job(doc.id,'intake-agent',doc.revision);job.update(stage='analysis');store.put_job(job)
    def attempt(*args):calls.append(args[2]);return 'No source-bound outline could be saved.',False
    monkeypatch.setattr(intake_agent,'run_attempt',attempt)
    intake_agent.prepare_region_choices(job,tmp_path)
    assert len(calls)==1 and 'record_intake_prepared_regions' in calls[0]
    assert audit.state(store.get(doc.id))['receipt']==receipt
