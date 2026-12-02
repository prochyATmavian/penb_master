import copy
import pytest
from backend import intake_questions as q
from test_intake_audit import building,finished

def lighting(doc):
    form=q.state(doc);question=next(item for item in form['questions'] if item['requirement_id']=='lighting.installed')
    source=next(field for field in question['picker_fields'] if field['dataset']=='source')
    devices=next(field for field in question['picker_fields'] if field['dataset']=='equipment')
    return form,question,source['id'],devices['id']

def test_explicit_lighting_estimate_preserves_incomplete_known_parameters(building):
    doc=finished(building);form,question,source,devices=lighting(doc);before=copy.deepcopy(doc.model_dump())
    known=dict(selections={source:'@manual',devices:dict(equipment=[dict(id='strip',values=dict(kind='led_strip',led_power_w_m=8.5,led_length_m='není určeno',count='-'))])})
    value=dict(use_estimate=True,known_answer=known)
    out=q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[dict(question_id=question['id'],value=value)]))
    entry=q.ledger(out)['answers'][question['id']]
    assert entry['value']==value
    gear=next(item for item in entry['chosen_values'] if item['mode']=='equipment')
    assert gear['basis']=='user_entry' and gear['devices'][0]['parameters']['led_power_w_m']['value']==8.5
    assert gear['devices'][0]['parameters']['led_power_w_m']['unit']=='W/m'
    assert 'led_length_m' in gear['devices'][0]['missing_fields']
    assert 'led_length_m' not in gear['devices'][0]['parameters'] and gear['devices'][0]['unknown_inputs']['led_length_m']['input']=='není určeno'
    assert 'count' in gear['devices'][0]['missing_fields'] and 'count' not in gear['devices'][0]['parameters']
    request=next(item for item in q.estimate_requests(out) if item['question']['id']==question['id'])
    assert request['known_answer']==known and request['known_values']==entry['chosen_values']
    assert out.source_data==doc.source_data and out.approved_revision==doc.approved_revision
    assert doc.model_dump()==before
    # The same incomplete device is not accepted as a completed manual answer without the explicit request.
    with pytest.raises(ValueError):
        q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[dict(question_id=question['id'],value=known)]))

def test_estimate_context_does_not_bypass_parameter_or_source_validation(building):
    doc=finished(building);form,question,source,devices=lighting(doc)
    for bad in [dict(kind='led_strip',led_power_w_m=-1),dict(kind='led_strip',cop=4)]:
        value=dict(use_estimate=True,known_answer=dict(selections={source:'@manual',devices:dict(equipment=[dict(id='one',values=bad)])}))
        with pytest.raises(ValueError):q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[dict(question_id=question['id'],value=value)]))
    with pytest.raises(ValueError):q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[dict(question_id=question['id'],value=dict(use_estimate=True,known_answer=dict(document=dict(asset_id='missing',page=1))))]))
    identity=next(item for item in form['questions'] if item['requirement_id']=='identity.address')
    with pytest.raises(ValueError,match='skutečné potvrzení'):
        q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[dict(question_id=identity['id'],value=dict(use_estimate=True))]))
