import json,copy,re
import pytest
from fastapi.testclient import TestClient
from backend import intake_technologies as tech,intake_equipment as eq,intake_questions as q,intake_audit as audit,store,source_data as sd
from backend.app import app
from test_intake_audit import building,finished,fact

def visible(requirement,**values):return {f['id'] for f in eq.visible_fields(eq.fields(requirement),values)}

def test_parameters_follow_device_type_and_explicit_subsystems():
    gas=visible('heating.sources',kind='gas_boiler')
    assert 'power_kw' in gas and not {'cop','scop','input_power_kw','volume_l','auxiliary_power_w'}&gas
    assert 'auxiliary_power_w' in visible('heating.sources',kind='gas_boiler',has_auxiliary='yes')
    assert 'volume_l' in visible('heating.sources',kind='gas_boiler',has_storage='yes')
    assert {'cop','scop','input_power_kw'}<=visible('heating.sources',kind='heat_pump')
    assert not {'cop','efficiency_percent','power_kw'}&visible('dhw.storage',kind='storage')
    assert 'recovery_percent' not in visible('ventilation.coverage',kind='exhaust_fan')
    assert 'recovery_percent' in visible('ventilation.coverage',kind='ventilation_recovery')
    assert 'eer' not in visible('cooling.presence',kind='free_cooling')
    assert 'eer' in visible('cooling.presence',kind='air_conditioner')
    for kind,parameter in [('pv_panels','pv_kwp'),('inverter','inverter_kw'),('battery','battery_kwh'),('solar_thermal','collector_area_m2')]:
        assert visible('renewables.presence',kind=kind)&{'pv_kwp','inverter_kw','battery_kwh','collector_area_m2'}=={parameter}
    assert 'led_power_w_m' in visible('lighting.system',kind='led_strip') and 'lighting_power_w' not in visible('lighting.system',kind='led_strip')
    schema=dict(id='equipment',label='Zařízení',equipment_fields=eq.fields('heating.sources'))
    with pytest.raises(ValueError):eq.chosen(eq.Selection(equipment=[dict(id='gas',values=dict(label='Kotel',kind='gas_boiler',cop=4))]),schema)

def record(doc,**kwargs):
    return tech.record(doc,tech.Record(revision=doc.revision,schema_sha256=tech.SCHEMA_HASH,**kwargs))

def test_inventory_works_before_the_first_analysis_and_preserves_explicit_unknowns(building):
    before=copy.deepcopy(building.model_dump())
    out=record(building,respondent_name='SYNTHETIC správce',respondent_role='manager',assessment_state='existing',
        responses={'heating':dict(presence='yes',kinds=['gas_boiler'],scope='Celý syntetický dům'),
                   'cooling':dict(presence='no'),'pv':dict(presence='unknown')})
    assert not q.state(out)['available'] and not audit.state(out)['complete']
    asset=out.evidence[-1];assert asset['technology_inventory'] and not out.approved_revision
    assert out.source_data==building.source_data and building.model_dump()==before
    assert tech.state(out)['completed']==3 and tech.state(out)['value']['respondent_role']=='manager'
    processed=finished(out);form=q.state(processed)
    assert form['answers']['gate-heating']['value'] is True
    assert form['answers']['gate-cooling']['value'] is False
    assert form['answers']['gate-pv']['value'] is None
    assert 'gate-mechanical' not in form['answers']
    child=next(item for item in form['questions'] if item['requirement_id']=='heating.sources')
    assert q.active(child,{key:a['value'] for key,a in form['answers'].items()})
    again=record(processed,responses={'heating':dict(presence='no')})
    assert tech.stored(again)['history'][0]['responses']['heating']['presence']=='yes'
    assert len(again.evidence)==len(out.evidence)+1

def test_inventory_does_not_hide_a_documented_presence_conflict(building):
    source={**fact(id='source-heating'),'label':'Existující zdroj','category':'systems','property':'heating_present','value':True,'unit':'boolean', 'scope':'whole_building',
        'requirement_links':[dict(requirement_id='heating.sources',role='value')]}
    doc=finished(sd.record(building,sd.Record(revision=building.revision,facts=[source])))
    out=record(doc,responses={'heating':dict(presence='no')},assessment_state='existing')
    form=q.state(out);gate=next(g for g in form['gates'] if g['condition']=='heating')
    assert gate['known']['conflict'] and not gate['known']['documented']
    child=next(item for item in form['questions'] if item['requirement_id']=='heating.sources')
    assert child['presence_conflict'] and q.active(child,{'gate-heating':False})
    assert doc.source_data==out.source_data

def test_offline_questionnaire_is_project_bound_and_script_safe(building):
    doc=store.save(building);doc.name='SYNTHETIC </script><script>bad()</script>'
    store.save(doc,expected=doc.revision)
    client=TestClient(app,base_url='http://127.0.0.1:8765');base=f'/api/projects/{doc.id}/intake-flow/technologies'
    response=client.get(base+'/questionnaire');assert response.status_code==200
    html=response.text
    assert 'attachment' in response.headers['content-disposition']
    assert '/*REBUILD_DATA*/null' not in html and '<script>bad()' not in html
    assert 'rebuild-technology-inventory-v1' in html and 'fetch(' not in html
    data=json.loads(re.search(r'const data=(.*);\nconst value=',html).group(1))
    assert data['project_id']==doc.id and data['project_name']==doc.name
    body={**data['value'],'revision':data['revision'],'schema_sha256':data['schema_sha256']}
    body['responses']['heating']=dict(presence='yes',kinds=['gas_boiler'],scope='',notes='')
    saved=client.post(base,json=body);assert saved.status_code==200,saved.text
    assert client.post(base,json=body).status_code==409

@pytest.mark.parametrize('patch',[
    {'responses':{'heating':dict(presence='no',kinds=['gas_boiler'])}},
    {'responses':{'heating':dict(presence='yes',kinds=['battery'])}},
    {'responses':{'invented':dict(presence='unknown')}},
])
def test_invalid_inventory_is_rejected(patch):
    with pytest.raises(ValueError):tech.Inventory.model_validate(patch)
