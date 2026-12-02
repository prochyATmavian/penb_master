"""Conditional questions retain source accounting; unknown never means absent."""
import copy
import json
import pytest
from fastapi.testclient import TestClient
from backend import intake_questions as q, intake_audit as audit, source_data as sd, store, intake_flow, intake_agent
from backend.app import app
from test_intake_audit import building, finished, add_source, fact, read_pages, reviews

def answer(d, values):
    s=q.state(d)
    return q.record(d,q.Record(revision=d.revision,questionnaire_sha256=s['questionnaire_sha256'],
        answers=[dict(question_id=k,value=v) for k,v in values.items()]))

def test_requires_completed_first_pass_and_retains_other_source_values(building):
    assert not q.state(building)['available']
    d=finished(sd.record(building,sd.Record(revision=1,facts=[fact()])))
    s=q.state(d);assert s['available']
    assert all(x['type']=='text' for x in s['questions'])
    assert not any(x['requirement_id'] in ('climate.dataset','profiles.normative','zones.assignment') for x in s['questions'])
    assert next(x for x in s['questions'] if x['requirement_id']=='heating.sources')['condition']=='heating'
    assert next(x for x in s['questions'] if x['requirement_id']=='cooling.presence')['condition']=='cooling'
    d=answer(d,{'gate-mechanical':False,'gate-cooling':None})
    assert d.source_data['facts'][0]['value']==1.2
    assert not audit.state(d)['complete'] and q.state(d)['available']
    assert q.state(d)['answers']['gate-cooling']['value'] is None
    assert 'gate-pv' in {g['id'] for g in q.state(d)['gates']}
    assert not d.intake_flow.get('reviews') and d.approved_revision is None

def test_autosave_preserves_the_source_audit_and_publishes_one_scoped_batch(building):
    d=store.save(finished(building))
    stats=audit.state(d)
    base=f'/api/projects/{d.id}/intake-flow'
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    for question_id,value in [('gate-mechanical',False),('gate-cooling',False)]:
        form=q.state(d)
        response=client.post(base+'/answers/autosave',json=dict(
            revision=d.revision,questionnaire_sha256=form['questionnaire_sha256'],
            answers=[dict(question_id=question_id,value=value)]))
        assert response.status_code==200,response.text
        assert response.json()['form']['answers'][question_id]['pending']
        d=store.get(d.id)
        assert len(d.evidence)==1 and not store.jobs(d.id)
        report=audit.state(d)
        assert report['complete'] and report['audit_sha256']==stats['audit_sha256']
    assert intake_flow.state(d)['answer_work']['pending']==2
    updated,metadata=intake_agent.prepare_analysis(d)
    assert metadata['analysis_scope']=='supplement' and metadata['answer_count']==2
    assert not q.pending_entries(updated) and len(updated.evidence)==2
    report=audit.state(updated)
    assert report['original_counts']==stats['original_counts']
    assert report['answer_counts']['pages']==1
    assert 0<report['counts']['reviewed_requirements']<stats['counts']['requirements']
    missing={row['id'] for row in report['rows'] if not row['reviewed']}
    assert missing==set(updated.evidence[-1]['owner_requirement_ids'])
    assert intake_agent.prepare_analysis(updated)[0].revision==updated.revision
    assert len(store.get(d.id).evidence)==2

def test_batch_sources_persistence_and_yes_no_unknown_switch(building):
    d=finished(building);s=q.state(d)
    child=next(x for x in s['questions'] if x['condition']=='mechanical')
    selected={'document':{'asset_id':'building','page':1}}
    with pytest.raises(ValueError,match='přítomnosti'):answer(d,{child['id']:selected})
    with pytest.raises(ValueError,match='přítomnosti'):answer(d,{'gate-mechanical':False,child['id']:selected})
    d=answer(d,{'gate-mechanical':True,child['id']:selected,'gate-cooling':False})
    assert len(d.evidence)==2 and len(q.ledger(d)['asset_ids'])==1
    d=store.save(d);d=store.get(d.id)
    assert q.state(d)['answers'][child['id']]['value']==selected
    d=answer(d,{'gate-mechanical':False})
    assert not q.active(child,{k:v['value'] for k,v in q.state(d)['answers'].items()})
    d=answer(d,{'gate-mechanical':None})
    assert not q.active(child,{k:v['value'] for k,v in q.state(d)['answers'].items()})
    d=answer(d,{'gate-mechanical':True})
    assert q.active(child,{k:v['value'] for k,v in q.state(d)['answers'].items()})
    assert q.state(d)['answers'][child['id']]['value']==selected
    assert len(q.ledger(d)['history'])==3
    assert intake_flow.ledger(d).questionnaire==q.ledger(d)

def test_edited_guidance_keeps_audit_receipt_and_open_form_valid(building):
    d=finished(building)
    before=q.state(d)
    receipt=audit.state(d)['receipt']
    question=next(x for x in before['questions'] if x['requirement_id']=='identity.scope')
    instruction='V objednávce ověřte rozsah hodnocené budovy, aby se PENB vztahoval ke správným částem.'
    path=store.DATA/'intake-question-guidance'/f'{d.id}.json'
    path.parent.mkdir()
    requested=['Ověřený rozsah hodnocené budovy']
    path.write_text(json.dumps(dict(external_sha256=before['external_sha256'],instructions={question['id']:instruction},
        requested_values={question['id']:requested},
        references={question['id']:[dict(asset_id='building',page=1,label='Poloha na výkrese')]})))
    after=q.state(d)
    assert after['questionnaire_sha256']==before['questionnaire_sha256']
    assert audit.state(d)['receipt']==receipt
    edited=next(x for x in after['questions'] if x['id']==question['id'])
    assert edited['instruction']==instruction
    assert edited['references']==[dict(asset_id='building',page=1,label='Poloha na výkrese',filename='building.txt')]
    assert edited['requested_values']==requested
    assert 'pomocí ventilátorů' in next(g for g in after['gates'] if g['id']=='gate-mechanical')['instruction']

    selected={'document':{'asset_id':'building','page':1}}
    updated=q.record(d,q.Record(revision=d.revision,questionnaire_sha256=before['questionnaire_sha256'],
        answers=[dict(question_id=question['id'],value=selected)]))
    saved=q.state(updated)
    assert saved['pending_analysis']
    assert saved['answers'][question['id']]['value']==selected
    assert saved['answers'][question['id']]['selected_document']['filename']=='building.txt'
    assert 'instruction' not in saved['answers'][question['id']]['question']
    assert saved['answers'][question['id']]['question']['missing']==requested
    assert next(x for x in saved['questions'] if x['id']==question['id'])['instruction']==instruction

def test_new_audit_supplies_its_own_question_guidance(building):
    d=read_pages(building)
    fixture=reviews(d)
    instruction='V seznamu místností nebo u správce ověřte vytápěné prostory, aby se seskupily do tepelných zón.'
    finding=next(r for r in fixture if r['requirement_id']=='zones.use')['findings'][0]
    finding['owner_instruction']=instruction
    finding['owner_references']=[dict(asset_id='building',page=1,label='Poloha místnosti v přízemí')]
    finding['owner_fields']=[dict(id='heating',label='Režim vytápění',dataset='heating_regime')]
    report=audit.state(d)
    d=audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=report['source_manifest_sha256'],reviews=fixture))
    d=audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=audit.state(d)['audit_sha256']))
    form=q.state(d)
    questions={x['requirement_id']:x for x in form['questions']}
    assert questions['zones.use']['instruction']==instruction
    assert questions['zones.use']['references'][0]['filename']=='building.txt'
    dataset=questions['zones.use']['picker_fields'][0]['dataset']
    assert 'unheated' in {option['id'] for option in form['picker_catalogue'][dataset]}
    assert 'na mapě' in questions['identity.address']['instruction']

def test_element_question_requires_every_declared_element_on_a_marked_plan():
    marks=[dict(code='O1',x=.31,y=.46,box=[.27,.44,.35,.48])]
    ref=dict(asset_id='plan',page=1,label='Okno v přízemí',kind='plan',marks=marks)
    finding=dict(part='Okno v přízemí',status='missing',missing=['Solární faktor g'],
        next_action='Vyžádat hodnotu z technického listu.',owner_plan_elements=['O1'],owner_references=[ref])
    assert audit.Finding.model_validate(finding).owner_references[0].marks[0].box==(.27,.44,.35,.48)
    with pytest.raises(ValueError,match='Každý prvek'):
        audit.Finding.model_validate({**finding,'owner_plan_elements':['O1','O2']})
    with pytest.raises(ValueError,match='musí mít vyznačené prvky'):
        audit.OwnerReference.model_validate({**ref,'marks':[]})

def test_shading_saves_one_occurrence_of_a_repeated_plan_mark(building):
    d=finished(building)
    before=q.state(d)
    question=next(item for item in before['questions'] if item['requirement_id']=='shading.devices')
    key=question['id']
    path=store.DATA/'intake-question-guidance'/f'{d.id}.json'
    path.parent.mkdir()
    path.write_text(json.dumps(dict(external_sha256=before['external_sha256'],fields={key:[
        dict(id='present',label='Přítomnost stínění',dataset='yes_no'),
        dict(id='location',label='Výkres stínění',dataset='source',when=['present','yes']),
    ]},references={key:[dict(asset_id='building',page=1,label='Půdorys přízemí',kind='plan',
        marks=[dict(code='O1',x=.2,y=.4),dict(code='O1',x=.7,y=.4)])]})))
    form=q.state(d)
    edited=next(item for item in form['questions'] if item['id']==key)
    assert [field['dataset'] for field in edited['picker_fields']]==['yes_no','plan_elements']
    choices=q.plan_choices(edited['references'])
    first, second=choices
    for invalid in ([],[first,first],['unknown']):
        with pytest.raises(ValueError,match='platné vyznačené prvky'):
            answer(d,{key:{'selections':{'present':'yes','location':invalid}}})
    selection={'selections':{'present':'yes','location':[second]}}
    updated=answer(d,{key:selection})
    entry=q.state(updated)['answers'][key]
    assert entry['value']==selection
    assert entry['chosen_values'][1]['mode']=='plan'
    assert entry['chosen_values'][1]['elements']==[choices[second]]
    assert choices[second]['x']==.7
    assert choices[second]['page']==1
    assert choices[second]['filename']=='building.txt'

def test_estimate_is_a_saved_answer_and_does_not_assert_equipment(building):
    d=finished(building)
    form=q.state(d)
    technical=next(x for x in form['questions'] if x['requirement_id']=='lighting.installed')
    identity=next(x for x in form['questions'] if x['requirement_id']=='identity.address')
    ventilation=next(x for x in form['questions'] if x['condition']=='mechanical')
    estimate={'use_estimate':True}
    assert technical['estimate_allowed'] and not identity['estimate_allowed']
    assert next(x for x in form['questions'] if x['requirement_id']=='shading.obstacles')['hidden']
    with pytest.raises(ValueError,match='skutečné potvrzení'):answer(d,{identity['id']:estimate})
    with pytest.raises(ValueError,match='přítomnosti'):answer(d,{'gate-mechanical':estimate,ventilation['id']:estimate})
    updated=answer(d,{'gate-mechanical':estimate,technical['id']:estimate})
    saved=q.state(updated)
    assert saved['answers']['gate-mechanical']['value']==estimate
    assert saved['answers'][technical['id']]['value']==estimate
    assert {r['question']['id'] for r in q.estimate_requests(updated)}=={'gate-mechanical',technical['id']}
    assert not q.active(ventilation,{'gate-mechanical':estimate})

def test_closed_answer_validates_fields_and_keeps_values_units_and_source(building):
    d=finished(building)
    form=q.state(d)
    question=next(x for x in form['questions'] if x['requirement_id']=='lighting.installed')
    key=question['id']
    fields=[dict(id='present',label='Svítidla jsou osazena',dataset='yes_no'),
            dict(id='power',label='Příkon svítidel',dataset='small_power',when=['present','yes']),
            dict(id='control',label='Ovládání svítidel',dataset='source',when=['present','yes']),
            dict(id='length',label='Délka pásku',dataset='length',when=['present','yes'])]
    path=store.DATA/'intake-question-guidance'/f'{d.id}.json'
    path.parent.mkdir()
    path.write_text(json.dumps(dict(external_sha256=form['external_sha256'],fields={key:fields})))
    assert q.state(d)['questionnaire_sha256']!=form['questionnaire_sha256']
    with pytest.raises(ValueError):
        answer(d,{key:'Nejednoznačný text'})
    with pytest.raises(ValueError,match='zobrazené pole'):
        answer(d,{key:{'selections':{'present':'no','power':'3.5'}}})
    with pytest.raises(ValueError,match='zobrazené pole'):
        answer(d,{key:{'selections':{'present':'yes'}}})
    with pytest.raises(ValueError,match='platný podklad'):
        answer(d,{key:{'document':{'asset_id':'building','page':2}}})
    selected={'selections':{'present':'yes','power':'3.5','control':'@source','length':'@estimate'},
              'documents':{'control':{'asset_id':'building','page':1}}}
    with pytest.raises(ValueError,match='možnost z nabídky'):
        answer(d,{key:{**selected,'selections':{**selected['selections'],'power':'3.55'}}})
    updated=answer(d,{key:selected})
    entry=q.state(updated)['answers'][key]
    options={field['field_id']:field for field in entry['chosen_values']}
    assert entry['value']==selected
    assert options['power']['option']['value']==3.5 and options['power']['option']['unit']=='W'
    assert options['control']['document']['page']==1
    assert q.estimate_requests(updated)[0]['fields']==[options['length']]
    changed=answer(updated,{key:{'selections':{'present':'no'}}})
    assert q.state(changed)['answers'][key]['chosen_values'][0]['option']['value'] is False


def test_numeric_fields_accept_decimals_within_bounds_and_keep_legacy_choices(building):
    d=finished(building)
    form=q.state(d)
    key=next(item['id'] for item in form['questions'] if item['requirement_id']=='lighting.installed')
    path=store.DATA/'intake-question-guidance'/f'{d.id}.json'
    path.parent.mkdir()
    path.write_text(json.dumps(dict(external_sha256=form['external_sha256'],fields={key:[
        dict(id='eer',label='Chladicí faktor EER',dataset='efficiency_ratio'),
        dict(id='count',label='Počet zařízení',dataset='count'),
        dict(id='limit',label='Doložená hodnota',dataset='efficiency_ratio',option_ids=['1.0','1.1','1.2','1.3','1.4']),
    ]})))
    question=next(item for item in q.state(d)['questions'] if item['id']==key)
    eer,count,limit=question['picker_fields']
    assert eer['numeric_input']==dict(min=1,max=8,unit='',integer=False)
    assert count['numeric_input']['integer']
    assert 'numeric_input' not in limit
    selection={'eer':3.27,'count':2,'limit':'1.4'}
    for invalid in (dict(eer=.99),dict(eer=8.01),dict(count=2.5),dict(limit=1.45)):
        with pytest.raises(ValueError):
            answer(d,{key:{'selections':{**selection,**invalid}}})
    for value in (3.27,'3.2'):
        updated=answer(d,{key:{'selections':{**selection,'eer':value}}})
        chosen=q.state(updated)['answers'][key]['chosen_values']
        assert chosen[0]['option']['value']==float(value)
        assert chosen[1]['option']['unit']=='ks'

def test_purpose_collects_the_decision_date_only_for_applicable_events(building):
    d=finished(building)
    question=next(item for item in q.state(d)['questions'] if item['requirement_id']=='purpose.assessment')
    key=question['id']
    fields=question['picker_fields']
    assert [field['dataset'] for field in fields]==['purpose','building_state','decision_event','decision_date']
    sale={'purpose':'sale','state':'existing'}
    answer(d,{key:{'selections':sale}})
    with pytest.raises(ValueError,match='zobrazené pole'):
        answer(d,{key:{'selections':{**sale,'decision_date':'2025-03-12'}}})
    awaiting={'purpose':'permit','state':'proposed','decision_event':'permit_application_not_yet_decided'}
    answer(d,{key:{'selections':awaiting}})
    final={**awaiting,'decision_event':'permit_became_final'}
    with pytest.raises(ValueError,match='zobrazené pole'):
        answer(d,{key:{'selections':final}})
    for invalid in ('2025-02-29','9999-01-01','12.3.2025'):
        with pytest.raises(ValueError,match='platné rozhodné datum'):
            answer(d,{key:{'selections':{**final,'decision_date':invalid}}})
    selected={**final,'decision_date':'2025-03-12'}
    updated=answer(d,{key:{'selections':selected}})
    entry=q.state(updated)['answers'][key]
    assert entry['value']=={'selections':selected}
    assert entry['chosen_values'][-1]['option']==dict(value='2025-03-12',unit='datum')


def test_answer_remains_editable_after_audit_moves_to_technical_preparation(building):
    d=finished(building)
    question=next(item for item in q.state(d)['questions'] if item['requirement_id']=='purpose.assessment')
    key=question['id']
    waiting={'selections':{'purpose':'permit','state':'proposed','decision_event':'permit_application_not_yet_decided'}}
    d=answer(d,{key:waiting})
    d=read_pages(add_source(d,'new-note','Additional synthetic information for the recheck.'))
    revised_reviews=reviews(d)
    finding=next(row for row in revised_reviews if row['requirement_id']=='purpose.assessment')['findings'][0]
    finding.update(route='specialist',next_action='Prepare the permit assessment based on the supplied answer.')
    d=audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],
                                  reviews=revised_reviews))
    d=audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=audit.state(d)['audit_sha256']))
    form=q.state(d)
    saved=next(item for item in form['questions'] if item['id']==key)
    assert saved['saved_only'] and not saved['hidden']
    assert form['answers'][key]['value']==waiting
    change={'selections':{**waiting['selections'],'decision_event':'permit_became_final','decision_date':'2025-03-12'}}
    updated=q.record(d,q.Record(revision=d.revision,questionnaire_sha256=form['questionnaire_sha256'],
                    answers=[dict(question_id=key,value=change)]),defer=True)
    assert q.state(updated)['answers'][key]['value']==change
    assert q.ledger(updated)['history'][-1]['value']==waiting

def test_decimal_percentages_and_material_estimates_are_scoped(building):
    d=read_pages(building)
    fixture=reviews(d)
    next(row for row in fixture if row['requirement_id']=='openings.windows')['findings'][0]['route']='documents'
    report=audit.state(d)
    d=audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=report['source_manifest_sha256'],reviews=fixture))
    d=audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=audit.state(d)['audit_sha256']))
    form=q.state(d)
    key=next(x['id'] for x in form['questions'] if x['requirement_id']=='openings.windows')
    fields=[dict(id='frame',label='Materiál rámu',dataset='frame_material'),
            dict(id='glass',label='Typ zasklení',dataset='glazing_type',thermal_assembly='window',frame_field='frame'),
            dict(id='door',label='Provedení dveří',dataset='door_type'),
            dict(id='gate',label='Provedení vrat',dataset='gate_type'),
            dict(id='area',label='Průsvitný podíl vedlejšího panelu',dataset='percent'),
            dict(id='basis',label='Báze solárního faktoru',dataset='g_basis')]
    path=store.DATA/'intake-question-guidance'/f'{d.id}.json'
    path.parent.mkdir()
    path.write_text(json.dumps(dict(external_sha256=form['external_sha256'],fields={key:fields})))
    form=q.state(d)
    question=next(x for x in form['questions'] if x['id']==key)
    assert [field['id'] for field in question['picker_fields']]==['frame','glass','door','gate','area']
    types={'frame':'aluminium','glass':'triple_low_e_soft','door':'wood_solid','gate':'sectional_aluminium'}
    for invalid in (-.1,100.1,'0.125',True):
        with pytest.raises(ValueError):
            answer(d,{key:{'selections':{**types,'area':invalid}}})
    for value in (0,37.125):
        updated=answer(d,{key:{'selections':{**types,'area':value}}})
        saved=q.state(updated)['answers'][key]
        chosen={field['field_id']:field for field in saved['chosen_values']}
        assert chosen['area']['option']=={'value':value,'unit':'%'}
        estimates={field['field_id']:field for field in q.estimate_requests(updated)[0]['fields']}
        derived={field_id:field['reference_estimate'] for field_id,field in estimates.items()}
        assert derived['frame']['property']=='glazing_fraction' and derived['frame']['value']==.8
        assert derived['glass']['property']=='glass_solar_transmittance' and derived['glass']['value']==.57
        assert derived['glass']['status']=='estimated' and '6b' in derived['glass']['source']['title']
        thermal=estimates['glass']['thermal_estimate']
        assert thermal['property']=='window_uw' and thermal['value']==1.6 and '6e' in thermal['source']['title']
        assert derived['door']['property']=='door_ud' and derived['door']['value']==3.0
        assert derived['gate']['property']=='door_ud' and 'value' not in derived['gate']
        assert 'Hörmann' in derived['gate']['source']['title']


def test_consumes_documented_choices_with_provenance_without_owner_confirmation(building):
    raw={**fact('existing-glass'),'property':'window_type','value':'trojsklo s měkkou nízkoemisní vrstvou','unit':'text'}
    d=read_pages(sd.record(building,sd.Record(revision=building.revision,facts=[raw])))
    fixture=reviews(d)
    opening=next(row for row in fixture if row['requirement_id']=='openings.windows')['findings'][0]
    opening['route']='documents'
    opening['owner_fields']=[
        dict(id='glass',label='Typ zasklení',dataset='glazing_type',
             documented_choice=dict(value='triple_low_e_soft',fact_ids=['existing-glass'])),
        dict(id='area',label='Potřebná plocha',dataset='percent'),
    ]
    report=audit.state(d)
    d=audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=report['source_manifest_sha256'],reviews=fixture))
    d=audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=audit.state(d)['audit_sha256']))
    form=q.state(d)
    question=next(x for x in form['questions'] if x['requirement_id']=='openings.windows')
    assert [f['id'] for f in question['picker_fields']]==['area']
    assert question['documented_choices']=={'glass':'triple_low_e_soft'} and not form['answers']
    entry=q.estimate_requests(d)[0]
    assert entry['source_state']=='existing' and entry['asset_id']=='building'
    assert entry['fields'][0]['fact_ids']==['existing-glass'] and entry['fields'][0]['source_refs'][0]['page']==1
    with pytest.raises(ValueError,match='zobrazené pole'):
        answer(d,{question['id']:{'selections':{'glass':'double','area':20}}})
    assert q.state(answer(d,{question['id']:{'selections':{'area':20}}}))['pending_analysis']

def test_map_pin_saves_coordinates_and_identity_source_without_reopening_original_scope(building):
    d=store.save(finished(building))
    receipt=audit.state(d)['receipt']
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    url='/api/projects/'+d.id+'/intake-flow/location'
    body=dict(revision=d.revision,address='  Zkušební adresa  ',latitude=49.948467,longitude=14.521422)
    response=client.post(url,json=body)
    assert response.status_code==200,response.text
    updated=store.get(d.id)
    assert updated.settings.latitude==body['latitude'] and updated.settings.longitude==body['longitude']
    assert updated.settings.location_label=='Zkušební adresa'
    location=intake_flow.state(updated)['location']
    assert {key:location[key] for key in ('address','latitude','longitude')}==dict(address='Zkušební adresa',latitude=49.948467,longitude=14.521422)
    assert location['asset_id']==updated.evidence[-1]['id'] and updated.evidence[-1]['map_location']
    assert updated.evidence[:-1]==d.evidence
    assert audit.state(updated)['original_counts']==audit.state(d)['original_counts']
    assert audit.state(updated)['receipt'] is None
    assert receipt in [entry.model_dump(mode='json') for entry in audit.ledger(updated).receipts]
    assert client.post(url,json=body).status_code==409

def test_new_external_document_and_revisions_reopen_scope(building):
    d=answer(finished(building),{'gate-mechanical':False});s=q.state(d)
    changed=add_source(d,'new-document','New external equipment schedule.')
    assert not q.state(changed)['available']
    with pytest.raises(ValueError,match='změnily'):q.record(changed,q.Record(revision=changed.revision,questionnaire_sha256=s['questionnaire_sha256'],answers=[dict(question_id='gate-cooling',value=True)]))
    with pytest.raises(ValueError,match='revizí'):q.record(d,q.Record(revision=999,questionnaire_sha256=s['questionnaire_sha256'],answers=[dict(question_id='gate-cooling',value=True)]))

def test_documented_presence_partial_absence_and_unknown_are_distinct(building):
    f=fact();f.update(id='ventilation',property='mechanical_ventilation_present',value=False,scope='unassigned',
        requirement_links=[dict(requirement_id='ventilation.parameters',role='context')])
    d=sd.record(building,sd.Record(revision=1,facts=[f]));assert not q.presence(d)['mechanical']['documented']
    f['scope']='whole_building';d=sd.record(building,sd.Record(revision=1,facts=[f]));assert q.presence(d)['mechanical']['value'] is False
    d=finished(d);s=q.state(d);gate=next(g for g in s['gates'] if g['id']=='gate-mechanical')
    assert gate['known']['documented']
    with pytest.raises(ValueError,match='dokládají'):answer(d,{'gate-mechanical':True})

def test_api_saves_a_single_batch_source_with_no_approval(building):
    d=store.save(finished(building));client=TestClient(app,base_url='http://127.0.0.1:8765');base='/api/projects/'+d.id+'/intake-flow'
    s=client.get(base+'/questions').json();body=dict(revision=d.revision,questionnaire_sha256=s['questionnaire_sha256'],answers=[dict(question_id='gate-mechanical',value=False),dict(question_id='gate-cooling',value=None)])
    r=client.post(base+'/answers',json=body);assert r.status_code==200,r.text
    doc=r.json();assert len(doc['evidence'])==2 and doc['approved_revision'] is None
    s=client.get(base+'/questions').json();assert s['available'] and s['pending_analysis']
    assert s['answers']['gate-mechanical']['value'] is False
    assert client.post(base+'/answers',json=body).status_code==409

def test_owner_answer_does_not_migrate_between_existing_and_proposed_state(building):
    d=answer(finished(building),{'gate-mechanical':False})
    assert q.state(d)['answers']['gate-mechanical']['value'] is False
    changed=d.model_copy(deep=True)
    changed.source_data['model_context']={'state':'proposed'}
    assert not q.state(changed)['answers'] and not q.state(changed)['available']

def test_no_then_reanalysis_then_yes_restores_the_same_dormant_parameters(building):
    d=answer(finished(building),{'gate-mechanical':False})
    before=next(x for x in q.state(d)['questions'] if x['condition']=='mechanical')
    asset=q.ledger(d)['asset_ids'][-1]
    f=fact();f.update(id='owner-no-vzt',property='mechanical_ventilation_present',value=False,scope='whole_building',
        source_refs=[dict(asset_id=asset,page=1,locator='Original owner batch answer gate-mechanical',method='text')],
        requirement_links=[dict(requirement_id='ventilation.parameters',role='not_applicable')])
    d=sd.record(d,sd.Record(revision=d.revision,facts=[f]));d=read_pages(d);rs=reviews(d)
    for r in rs:
        if r['requirement_id']=='ventilation.parameters':r['findings'][0].update(status='not_applicable',missing=[],next_action='')
    d=audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=rs))
    d=audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=audit.state(d)['audit_sha256']))
    assert audit.state(d)['complete'] and before in q.state(d)['questions']
    d=answer(d,{'gate-mechanical':True})
    assert q.active(before,{k:v['value'] for k,v in q.state(d)['answers'].items()})

def test_absence_cannot_hide_documented_equipment_parameters(building):
    positive=fact();positive.update(id='flow',property='design_airflow',value=490,category='systems',
        requirement_links=[dict(requirement_id='ventilation.parameters',role='value')])
    negative=fact();negative.update(id='no-vzt',property='mechanical_ventilation_present',value=False,scope='whole_building',
        requirement_links=[dict(requirement_id='ventilation.parameters',role='not_applicable')])
    d=sd.record(building,sd.Record(revision=1,facts=[positive,negative]));d=read_pages(d);rs=reviews(d)
    row=next(r for r in rs if r['requirement_id']=='ventilation.parameters');row['findings'][0].update(status='not_applicable',missing=[],next_action='')
    with pytest.raises(ValueError,match='odporuje'):audit.record(d,audit.Record(revision=1,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=rs))
    row['findings'][0].update(status='conflict',missing=['Potvrdit skutečnou přítomnost a parametry VZT'],next_action='Porovnat původní projekt a sdělení správce.')
    d=audit.record(d,audit.Record(revision=1,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=rs));d=audit.finish(d,audit.Finish(revision=1,audit_sha256=audit.state(d)['audit_sha256']))
    gate=next(g for g in q.state(d)['gates'] if g['id']=='gate-mechanical')
    assert gate['known']==dict(value=True,documented=True,conflict=True)

def test_known_presence_preserves_unknown_coverage_and_hides_specialist_choices(building):
    f=fact();f.update(id='cooling-present',property='cooling_present',value=True,category='systems',
        requirement_links=[dict(requirement_id='cooling.presence',role='value')])
    d=finished(sd.record(building,sd.Record(revision=1,facts=[f])));s=q.state(d)
    scope=next(x for x in s['questions'] if x['requirement_id']=='cooling.presence')
    assert scope['condition']=='cooling' and scope['missing']
    assert q.active(scope,{'gate-cooling':True})
    assert next(g for g in s['gates'] if g['id']=='gate-cooling')['known']['value'] is True
    assert all(x['route'] not in ('specialist','model') for x in s['questions'])


def opening_source_question(building,requirement,part=None):
    d=read_pages(building);items=reviews(d)
    finding=next(item for item in items if item['requirement_id']==requirement)['findings'][0]
    finding['route']='owner'
    if part:finding['part']=part
    d=audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=items))
    d=audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=audit.state(d)['audit_sha256']))
    form=q.state(d)
    key=next(item['id'] for item in form['questions'] if item['requirement_id']==requirement)
    path=store.DATA/'intake-question-guidance'/f'{d.id}.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(dict(external_sha256=form['external_sha256'],fields={key:[
        dict(id='product_source',label='Doklad konstrukce výplně',dataset='source')]})))
    form=q.state(d)
    return d,next(item for item in form['questions'] if item['id']==key)


@pytest.mark.parametrize('requirement',['openings.windows','openings.doors'])
def test_opening_manual_choices_stay_explicit_while_missing_parameters_are_estimated(building,requirement):
    d,question=opening_source_question(building,requirement)
    fields=question['picker_fields'];parent=fields[0]
    assert parent['manual_available']
    manual={field['dataset']:field for field in fields[1:]}
    assert set(manual)=={'frame_material','glazing_type'}
    assert 'opening_panel' not in manual  # Hidden construction is not a mandatory owner input.
    values={'frame_material':'pvc','glazing_type':'double_low_e_soft','opening_panel':'wood_solid'}
    selections={parent['id']:'@manual',**{field['id']:values[dataset] for dataset,field in manual.items()}}
    raw_before=copy.deepcopy(d.source_data);receipt=audit.state(d)['receipt']
    body=q.Record(revision=d.revision,questionnaire_sha256=q.state(d)['questionnaire_sha256'],
        answers=[dict(question_id=question['id'],value=dict(selections=selections))])
    saved=q.record(d,body,defer=True)
    entry=q.state(saved)['answers'][question['id']]
    assert entry['value']=={'selections':selections}
    assert entry['chosen_values'][0]['mode']=='manual'
    assert all(field['basis']=='user_selection' for field in entry['chosen_values'])
    assert all(field['mode']=='choice' for field in entry['chosen_values'][1:])
    assert all(field['reference_estimate']['status']=='estimated' for field in entry['chosen_values'][1:])
    glass=next(field for field in entry['chosen_values'] if field['dataset']=='glazing_type')
    assert glass['thermal_estimate']['value']==1.7 and glass['thermal_estimate']['status']=='estimated'
    assert [field['option']['value'] for field in entry['chosen_values'][1:]]==[values[field['dataset']] for field in fields[1:]]
    assert q.estimate_requests(saved)==[]
    assert saved.source_data==raw_before and audit.state(saved)['receipt']==receipt
    assert saved.approved_revision is None and not saved.intake_flow.get('reviews')
    published=q.publish_pending(saved)
    estimates=q.estimate_requests(published)
    assert len(estimates)==1 and len(estimates[0]['fields'])==2
    assert published.intake_flow['questionnaire']['answers'][question['id']]['value']=={'selections':selections}
    asset=next(e for e in published.evidence if e.get('owner_questionnaire'))
    text=(store.DATA/'evidence'/published.id/asset['id']/asset['filename']).read_text()
    payload=json.loads(text[text.index('{\n'):])
    assert payload['answers'][0]['chosen_values']==entry['chosen_values']


def test_unknown_manual_property_is_not_an_estimate_and_invalid_values_are_rejected(building):
    d,question=opening_source_question(building,'openings.windows')
    parent,*children=question['picker_fields']
    selections={parent['id']:'@manual',**{field['id']:'@unknown' for field in children}}
    saved=answer(d,{question['id']:{'selections':selections}})
    chosen=q.state(saved)['answers'][question['id']]['chosen_values']
    assert all(field['mode']=='unknown' and field['value'] is None for field in chosen[1:])
    assert q.estimate_requests(saved)==[]
    for invalid in ('@estimate','arbitrary-property'):
        with pytest.raises(ValueError):
            answer(d,{question['id']:{'selections':{**selections,children[0]['id']:invalid}}})
    with pytest.raises(ValueError,match='zobrazené pole'):
        answer(d,{question['id']:{'selections':{parent['id']:'@manual'}}})


def test_opening_source_mode_and_pending_legacy_answer_stay_editable(building):
    d,question=opening_source_question(building,'openings.windows')
    parent=question['picker_fields'][0]['id'];key=question['id']
    form=q.state(d)
    legacy=q.record(d,q.Record(revision=d.revision,questionnaire_sha256=form['questionnaire_sha256'],
        answers=[dict(question_id=key,value={'selections':{parent:'@estimate'}})]),defer=True)
    assert q.state(legacy)['answers'][key]['value']=={'selections':{parent:'@estimate'}}
    assert q.state(legacy)['questionnaire_sha256']!=form['questionnaire_sha256']
    value={'selections':{parent:'@source'},'documents':{parent:{'asset_id':'building','page':1}}}
    updated=answer(legacy,{key:value})
    chosen=q.state(updated)['answers'][key]['chosen_values']
    assert len(chosen)==1 and chosen[0]['mode']=='document' and chosen[0]['document']['page']==1
    assert q.estimate_requests(updated)==[]


def test_manual_mode_is_rejected_for_an_unrelated_document_question(building):
    d=finished(building);form=q.state(d)
    key=next(item['id'] for item in form['questions'] if item['requirement_id']=='lighting.installed')
    path=store.DATA/'intake-question-guidance'/f'{d.id}.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(dict(external_sha256=form['external_sha256'],fields={key:[
        dict(id='source',label='Doklad svítidel',dataset='source')]})))
    with pytest.raises(ValueError):answer(d,{key:{'selections':{'source':'@manual'}}})


def test_manual_opening_autosave_api_keeps_selection_and_no_estimate_request(building):
    d,question=opening_source_question(building,'openings.doors')
    doc=store.save(d);form=q.state(doc)
    selections={field['id']:'@manual' if field.get('manual_available') else '@unknown'
                for field in question['picker_fields']}
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    response=client.post(f'/api/projects/{doc.id}/intake-flow/answers/autosave',json=dict(
        revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],
        answers=[dict(question_id=question['id'],value={'selections':selections})]))
    assert response.status_code==200,response.text
    saved=store.get(doc.id)
    assert q.state(saved)['answers'][question['id']]['value']=={'selections':selections}
    assert q.estimate_requests(saved)==[]
    assert audit.state(saved)['complete'] and q.state(saved)['pending_analysis']


@pytest.mark.parametrize('project_id',['unrelated-new-project','another-building'])
@pytest.mark.parametrize('requirement,frame,glass,expected_u,expected_g,expected_fraction',[
    ('openings.windows','aluminium','double_coating_unknown',3.3,.76,.8),
    ('openings.doors','pvc','triple_coating_unknown',2.0,.68,.7),
])
def test_default_opening_estimates_are_project_independent(building,project_id,requirement,frame,glass,expected_u,expected_g,expected_fraction):
    import shutil
    shutil.copytree(store.DATA/'evidence'/building.id,store.DATA/'evidence'/project_id)
    building=building.model_copy(update=dict(id=project_id,name='A different synthetic building'))
    d,question=opening_source_question(building,requirement)
    fields=question['picker_fields']
    selections={field['id']:'@manual' if field.get('manual_available') else frame if field['dataset']=='frame_material' else glass for field in fields}
    out=answer(d,{question['id']:{'selections':selections}})
    assert out.id==project_id and q.state(out)['opening_estimate_policy']=='missing-opening-parameters-v1'
    request=q.estimate_requests(out)[0]
    chosen={field['dataset']:field for field in request['fields']}
    thermal=chosen['glazing_type']['thermal_estimate']
    assert thermal['value']==expected_u and thermal['status']=='estimated'
    assert chosen['glazing_type']['reference_estimate']['value']==expected_g
    assert chosen['frame_material']['reference_estimate']['value']==expected_fraction
    assert thermal['source']['url'] and thermal['assumption'] and thermal['uncertainty']
    assert out.source_data==d.source_data and out.approved_revision is None
    assert out.intake_flow['questionnaire']['answers'][question['id']]['value']=={'selections':selections}


def test_legacy_manual_answer_gets_default_estimates_without_rewriting_its_original(building):
    d,question=opening_source_question(building,'openings.doors')
    selections={field['id']:'@manual' if field.get('manual_available') else 'pvc' if field['dataset']=='frame_material' else 'triple_coating_unknown' for field in question['picker_fields']}
    s=q.state(d)
    out=q.record(d,q.Record(revision=d.revision,questionnaire_sha256=s['questionnaire_sha256'],
        answers=[dict(question_id=question['id'],value={'selections':selections})]),defer=True)
    entry=out.intake_flow['questionnaire']['answers'][question['id']]
    for field in entry['chosen_values']:
        for key in ('reference_estimate','thermal_estimate','estimate_policy'):field.pop(key,None)
    out=q.publish_pending(out)
    entry=out.intake_flow['questionnaire']['answers'][question['id']]
    original=copy.deepcopy(entry)
    asset=next(e for e in out.evidence if e['id']==entry['asset_id'])
    path=store.DATA/'evidence'/out.id/asset['id']/asset['filename'];raw=path.read_bytes()
    fields=q.estimate_requests(out)[0]['fields']
    assert next(field for field in fields if field['dataset']=='glazing_type')['thermal_estimate']['value']==2.0
    assert out.intake_flow['questionnaire']['answers'][question['id']]==original and path.read_bytes()==raw


def test_declared_product_values_take_precedence_over_default_opening_estimates(building):
    from backend.penb_input_coverage import INDEX
    part=INDEX['openings.windows']['default_part']
    d=add_source(building,'product','Synthetic product: whole-window Uw 1.05 W/m2K; glass g 0.49.')
    known=[]
    for key,value,unit in [('window_uw',1.05,'W/m2K'),('glass_solar_transmittance',.49,'1')]:
        known.append(dict(id='product_'+key,label=key,subject=part,property=key,status='documented',value=value,unit=unit,state='existing',
            source_refs=[dict(asset_id='product',page=1,locator='Synthetic declared product values',method='text')],
            requirement_links=[dict(requirement_id='openings.windows',role='value')],note='Actual statement in the synthetic product source.'))
    d=sd.record(d,sd.Record(revision=d.revision,facts=known))
    d,question=opening_source_question(d,'openings.windows')
    selections={field['id']:'@manual' if field.get('manual_available') else 'pvc' if field['dataset']=='frame_material' else 'triple_coating_unknown' for field in question['picker_fields']}
    out=answer(d,{question['id']:{'selections':selections}})
    requests=q.estimate_requests(out)
    assert len(requests)==1
    assert [field['dataset'] for field in requests[0]['fields']]==['frame_material']
    assert out.source_data==d.source_data


def test_assessed_opening_estimates_do_not_recur_in_later_processing(building):
    d,question=opening_source_question(building,'openings.windows')
    selections={field['id']:'@manual' if field.get('manual_available') else 'pvc' if field['dataset']=='frame_material' else 'triple_coating_unknown' for field in question['picker_fields']}
    out=answer(d,{question['id']:{'selections':selections}})
    asset_id=out.intake_flow['questionnaire']['answers'][question['id']]['asset_id']
    facts=[]
    for key,value,unit in [('window_uw',2.0,'W/m2K'),('glass_solar_transmittance',.68,'1'),('glazing_fraction',.7,'1')]:
        facts.append(dict(id='processed_'+key,label=key,subject=question['part'],property=key,status='estimated',value=value,unit=unit,state='existing',
            source_refs=[dict(asset_id=asset_id,page=1,locator='Derived catalogue estimate from the supplied type',method='text')],
            requirement_links=[dict(requirement_id='openings.windows',role='value')],note='A processed synthetic estimate, not a claimed observation.'))
    out=sd.record(out,sd.Record(revision=out.revision,facts=facts));out=read_pages(out)
    report=audit.state(out)
    out=audit.record(out,audit.Record(revision=out.revision,source_manifest_sha256=report['source_manifest_sha256'],reviews=reviews(out)))
    out=audit.finish(out,audit.Finish(revision=out.revision,audit_sha256=audit.state(out)['audit_sha256']))
    assert q.estimate_requests(out)==[] and audit.state(out)['complete']
    frame=next(field for field in question['picker_fields'] if field['dataset']=='frame_material')
    changed=answer(out,{question['id']:{'selections':{**selections,frame['id']:'aluminium'}}})
    requests=q.estimate_requests(changed)
    assert len(requests)==1  # A changed visible type requires a fresh derived estimate.
    glass=next(field for field in requests[0]['fields'] if field['dataset']=='glazing_type')
    assert glass['thermal_estimate']['value']==2.5
    assert changed.source_data==out.source_data


def test_inapplicable_opening_catalogues_do_not_supply_a_fabricated_number():
    from backend import intake_choices as picker
    for assembly in ('roof_window','rooflight'):
        estimate=picker.glazing_thermal_estimate(assembly,'triple_coating_unknown','pvc')
        assert 'value' not in estimate
    assert 'value' not in picker.glazing_thermal_estimate('window','triple_coating_unknown','wood_aluminium')


def test_documented_frame_is_used_with_a_manual_glazing_choice(building):
    raw={**fact('known-frame'),'property':'frame_material','value':'pvc','unit':'text'}
    d=read_pages(sd.record(building,sd.Record(revision=building.revision,facts=[raw])))
    items=reviews(d)
    opening=next(row for row in items if row['requirement_id']=='openings.windows')['findings'][0]
    opening.update(route='owner',owner_fields=[
        dict(id='frame',label='Doložený rám',dataset='frame_material',documented_choice=dict(value='pvc',fact_ids=['known-frame'])),
        dict(id='product',label='Doklad výplně',dataset='source'),
    ])
    d=audit.record(d,audit.Record(revision=d.revision,source_manifest_sha256=audit.state(d)['source_manifest_sha256'],reviews=items))
    d=audit.finish(d,audit.Finish(revision=d.revision,audit_sha256=audit.state(d)['audit_sha256']))
    question=next(item for item in q.state(d)['questions'] if item['requirement_id']=='openings.windows')
    fields=question['picker_fields']
    assert [field['dataset'] for field in fields]==['source','glazing_type']
    glass=fields[1]
    assert glass['frame_field']=='frame' and question['documented_choices']=={'frame':'pvc'}
    out=answer(d,{question['id']:{'selections':{'product':'@manual',glass['id']:'double_coating_unknown'}}})
    derived=[field for request in q.estimate_requests(out) for field in request['fields'] if field['dataset']=='glazing_type']
    assert len(derived)==1 and derived[0]['thermal_estimate']['value']==2.7
    assert out.source_data==d.source_data


@pytest.mark.parametrize('part,assembly',[('Střešní okna','roof_window'),('Střešní světlíky','rooflight')])
def test_source_only_roof_question_keeps_catalogue_applicability(building,part,assembly):
    d,question=opening_source_question(building,'openings.windows',part=part)
    fields=question['picker_fields']
    glass=next(field for field in fields if field['dataset']=='glazing_type')
    assert glass['thermal_assembly']==assembly
    selections={field['id']:'@manual' if field.get('manual_available') else 'pvc' if field['dataset']=='frame_material' else 'triple_coating_unknown' for field in fields}
    out=answer(d,{question['id']:{'selections':selections}})
    candidate=next(field for field in q.estimate_requests(out)[0]['fields'] if field['dataset']=='glazing_type')['thermal_estimate']
    assert candidate['assembly']==assembly and 'value' not in candidate


@pytest.mark.parametrize('scope,control',[('some','manual'),('all','automatic'),('@unknown','@unknown'),('none',None)])
def test_legacy_shading_source_offers_a_manual_form_and_preserves_exact_answers(building,scope,control):
    d,question=opening_source_question(building,'shading.devices')
    source,*manual=question['picker_fields']
    assert source['manual_available'] and 'Vyplnit formulář' in question['instruction']
    fields={field['dataset']:field for field in manual}
    assert set(fields)=={'shading_scope','shade_control'}
    selections={source['id']:'@manual',fields['shading_scope']['id']:scope}
    if control is not None:selections[fields['shade_control']['id']]=control
    before=copy.deepcopy(d.source_data);receipt=audit.state(d)['receipt']
    s=q.state(d)
    pending=q.record(d,q.Record(revision=d.revision,questionnaire_sha256=s['questionnaire_sha256'],
        answers=[dict(question_id=question['id'],value={'selections':selections})]),defer=True)
    assert pending.source_data==before and audit.state(pending)['receipt']==receipt
    out=q.publish_pending(pending)
    entry=q.state(out)['answers'][question['id']]
    assert entry['value']=={'selections':selections}
    assert all(field.get('basis')=='user_selection' for field in entry['chosen_values'])
    assert not q.estimate_requests(out) and out.approved_revision is None
    assert not out.intake_flow.get('reviews')
    chosen={field['dataset']:field for field in entry['chosen_values'][1:]}
    if scope=='@unknown':assert chosen['shading_scope']['mode']=='unknown' and chosen['shading_scope']['value'] is None
    else:assert chosen['shading_scope']['option']['value']==scope
    assert ('shade_control' in chosen)==(control is not None)
    asset=next(asset for asset in out.evidence if asset['id']==entry['asset_id'])
    text=(store.DATA/'evidence'/out.id/asset['id']/asset['filename']).read_text()
    payload=json.loads(text[text.index('{\n'):])
    assert payload['answers'][0]['chosen_values']==entry['chosen_values']
    source_answer={'selections':{source['id']:'@source'},'documents':{source['id']:{'asset_id':'building','page':1}}}
    changed=answer(out,{question['id']:source_answer})
    chosen=q.state(changed)['answers'][question['id']]['chosen_values']
    assert len(chosen)==1 and chosen[0]['mode']=='document' and chosen[0]['document']['page']==1
