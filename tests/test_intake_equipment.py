import copy,io,json,hashlib
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from backend import intake_questions as q,intake_equipment as equipment,intake_audit as audit,store,intake_agent
from backend.app import app
from test_intake_audit import building,finished

def source_question(doc):
    form=q.state(doc);question=next(x for x in form['questions'] if x['requirement_id']=='heating.sources')
    source=next(f for f in question['picker_fields'] if f['dataset']=='source')
    manual=next(f for f in question['picker_fields'] if f['dataset']=='equipment')
    return form,question,source,manual

def test_multiple_device_parameters_save_units_and_explicit_unknowns(building):
    doc=finished(building);form,question,source,manual=source_question(doc)
    previous=copy.deepcopy(doc.model_dump())
    devices=[dict(id='boiler',values=dict(label='Kotel v kotelně',kind='gas_boiler',manufacturer='SYNTHETIC',model='BOILER 24',power_kw=24.7,count=2,fuel='gas')),
             dict(id='tank',values=dict(label='Zásobník',kind='storage',volume_l=175.5,service='dhw'))]
    out=q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[
        dict(question_id='gate-heating',value=True),dict(question_id=question['id'],value=dict(selections={source['id']:'@manual',manual['id']:{'equipment':devices}}))]),defer=True)
    entry=q.ledger(out)['answers'][question['id']];chosen=next(c for c in entry['chosen_values'] if c['mode']=='equipment')
    assert chosen['basis']=='user_entry' and len(chosen['devices'])==2
    assert chosen['devices'][0]['parameters']['power_kw']['value']==24.7
    assert chosen['devices'][0]['parameters']['power_kw']['unit']=='kW'
    assert 'cop' not in chosen['devices'][0]['missing_fields'] and 'cop' not in chosen['devices'][0]['parameters']
    assert chosen['devices'][1]['parameters']['volume_l']['unit']=='l'
    assert out.source_data==doc.source_data and out.building==doc.building and out.approved_revision==doc.approved_revision
    assert audit.state(out)['audit_sha256']==audit.state(doc)['audit_sha256']
    published=q.publish_pending(out);asset=published.evidence[-1]
    raw=(store.DATA/'evidence'/doc.id/asset['id']/asset['filename']).read_text()
    assert 'BOILER 24' in raw and 'missing_fields' in raw and '"mode": "equipment"' in raw
    assert doc.model_dump()==previous

@pytest.mark.parametrize('values',[
    dict(label='Kotel',power_kw=-1),dict(label='Kotel',power_kw='24.7'),dict(label='Kotel',count=1.5),
    dict(label='Kotel',fuel='invented'),dict(label='Kotel',arbitrary=1),dict(power_kw=24),
])
def test_invalid_nameplate_inputs_are_rejected(values):
    field=dict(id='equipment',label='Zařízení',equipment_fields=equipment.fields('heating.sources'))
    with pytest.raises(ValueError):equipment.chosen(equipment.Selection(equipment=[dict(id='one',values=values)]),field)

def test_unknown_optional_numbers_save_without_an_estimate_request(building):
    doc=finished(building);form,question,source,manual=source_question(doc)
    value=dict(selections={source['id']:'@manual',manual['id']:dict(equipment=[dict(id='main',values=dict(
        label='Zdroj v technické místnosti',kind='district',count='-',power_kw='není určeno'))])})
    out=q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[
        dict(question_id='gate-heating',value=True),dict(question_id=question['id'],value=value)]),defer=True)
    entry=q.ledger(out)['answers'][question['id']]
    device=next(c for c in entry['chosen_values'] if c['mode']=='equipment')['devices'][0]
    assert entry['value']==value and 'use_estimate' not in entry['value']
    assert device['unknown_inputs']['count']['input']=='-'
    assert device['unknown_inputs']['power_kw']['input']=='není určeno'
    assert {'count','power_kw'}<=set(device['missing_fields'])
    assert 'count' not in device['parameters'] and 'power_kw' not in device['parameters']
    assert not any(item['question']['id']==question['id'] for item in q.estimate_requests(out))
    assert out.source_data==doc.source_data and out.settings==doc.settings and out.approved_revision==doc.approved_revision

def test_question_attachment_preserves_original_and_only_reopens_its_requirement(building):
    doc=store.save(finished(building));form,question,source,manual=source_question(doc)
    old_signature=form['external_sha256'];old_data=copy.deepcopy(doc.source_data)
    raw=io.BytesIO();Image.new('RGB',(180,120),'#38654a').save(raw,'PNG');raw=raw.getvalue()
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    url=f'/api/projects/{doc.id}/intake-flow/questions/{question["id"]}/attachments'
    response=client.post(url,data=dict(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],field_id=source['id']),
        files=[('files',('SYNTHETIC-LABEL.png',raw,'image/png'))])
    assert response.status_code==200,response.text
    body=response.json();updated=store.get(doc.id);asset=updated.evidence[-1]
    assert body['form']['available'] and body['form']['external_sha256']==old_signature
    assert asset['owner_question_id']==question['id'] and asset['owner_field_id']==source['id']
    assert asset['owner_requirement_ids']==['heating.sources'] and asset['kind']=='photo'
    assert asset['sha256']==hashlib.sha256(raw).hexdigest()
    assert (store.DATA/'evidence'/doc.id/asset['id']/asset['filename']).read_bytes()==raw
    assert body['attachments'][0]['preview_url'] and body['attachments'][0]['pages']==1
    report=audit.state(updated)
    assert report['original_counts']==audit.state(doc)['original_counts']
    assert {r['id'] for r in report['rows'] if not r['reviewed']}=={'heating.sources'}
    assert updated.source_data==old_data and not q.ledger(updated).get('answers')
    assert intake_agent.prepare_analysis(updated)[1]['analysis_scope']=='supplement'
    # The scoped original may be selected after upload without a new full audit.
    f=body['form'];saved=client.post(f'/api/projects/{doc.id}/intake-flow/answers/autosave',json=dict(revision=updated.revision,
        questionnaire_sha256=f['questionnaire_sha256'],answers=[dict(question_id='gate-heating',value=True),
        dict(question_id=question['id'],value=dict(selections={source['id']:'@source'},documents={source['id']:dict(asset_id=asset['id'],page=1)}))]))
    assert saved.status_code==200,saved.text
    current=store.get(doc.id)
    assert q.ledger(current)['answers'][question['id']]['chosen_values'][0]['document']['sha256']==asset['sha256']
    stale=client.post(url,data=dict(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],field_id=source['id']),
        files=[('files',('SYNTHETIC-LABEL.png',raw,'image/png'))])
    assert stale.status_code==409 and len(store.get(doc.id).evidence)==len(current.evidence)
