from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import environment as e, store, weather_selection, workflow, site_context, energy, ground
from backend.models import Document, demo_document
from backend.app import app


def assessment(topic,status='estimated'):
    return dict(topic=topic,status=status,value='Explicit provisional scenario' if status!='missing' else None,
        sources=['User-selected evidence page 2'],uncertainty='No independent survey; provisional range.',
        next_action='Verify against available evidence and compare sensitivity.',working_range='Limited to current geometry and stated scenario.')


@pytest.fixture
def climate(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    epw=tmp_path/'local.epw';epw.write_text('Header and weather data')
    selection=dict(location=dict(latitude=49,longitude=17),station=dict(id='local.epw',name='Local'),method='nearest',needs_location=False)
    monkeypatch.setattr(weather_selection,'preview',lambda d:selection.copy())
    monkeypatch.setattr(weather_selection,'resolve',lambda d:dict(path=str(epw)))
    monkeypatch.setattr(site_context,'state',lambda d:dict(current=True))
    return epw


def test_required_all_routes_and_constant_soil_cannot_finish_assessment(climate):
    doc=demo_document('environment');before=doc.model_dump()
    state=e.state(doc)
    assert state['required'] and len(state['items'])==7 and not state['assessment_complete']
    assert not state['ready_for_energy_interpretation'] and doc.model_dump()==before
    reviewed=e.record(doc,e.Request(revision=1,items=[assessment(t) for t in e.TOPICS]))
    state=e.state(reviewed)
    assert state['current'] and state['assessment_complete']
    assert not state['ready_for_energy_interpretation'] # EPW mock cannot compile physics; no invented seasonal profile
    assert all(step['required'] for step in e.steps(reviewed))
    for docs in [False,True]:
        d=Document(id='route'+str(docs),name='Empty',evidence=[dict(id='pdf',kind='document',sha256='a',pages=1,filename='plan.pdf')] if docs else [])
        plan=workflow.plan(d)
        assert not plan['energy_ready'] and plan['environment']['required']
        assert next(s for s in plan['steps'] if s['id'] in ('context','site_context'))['required']
        assert {s['id'] for s in plan['steps']} >= {'weather','environment_assessment','ground_model'}


def test_review_stales_on_inputs_weather_bytes_and_cannot_refresh_untouched_old_items(climate):
    doc=Document(id='freshness',name='Test')
    doc=e.record(doc,e.Request(revision=1,items=[assessment(t) for t in e.TOPICS]))
    assert e.state(doc)['current']
    doc.settings.ground_temperature+=1
    assert not e.state(doc)['current']
    updated=e.record(doc,e.Request(revision=1,items=[assessment('ground')]))
    assert e.state(updated)['current'] and not e.state(updated)['assessment_complete']
    assert {i['topic'] for i in updated.environment_review['items']}=={'ground'}
    climate.write_text('Same station header but different hourly weather')
    assert not e.state(updated)['current']


def test_seasonal_profiles_are_checked_with_exact_solver_contract(climate,monkeypatch):
    doc=Document(id='soil',name='Soil');doc.settings.ground_mode='seasonal-foundation';doc.ground_model={'profiles':{'baseline':{'converged':True}}}
    monkeypatch.setattr('backend.geometry.validate',lambda d:dict(valid=True))
    monkeypatch.setattr(energy,'epjson',lambda *a,**k:({'BuildingSurface:Detailed':{'floor':{'outside_boundary_condition':'Ground'}}},{'path':str(climate)}))
    def stale(*a,**k):raise ValueError('Sezónní zemina je zastaralá: počasí se změnilo.')
    monkeypatch.setattr(ground,'apply_boundary',stale)
    assert not e.runtime(doc)['ground']['seasonal_current']
    assert 'zastaralá' in e.runtime(doc)['ground']['reason']
    monkeypatch.setattr(ground,'apply_boundary',lambda *a,**k:None)
    doc=e.record(doc,e.Request(revision=1,items=[assessment(t) for t in e.TOPICS]))
    assert e.state(doc)['ready_for_energy_interpretation']
    doc.building={'facade_contacts':[{'energy_applied':False,'boundary_type':'party'}]}
    doc=e.record(doc,e.Request(revision=1,items=[assessment(t) for t in e.TOPICS]))
    assert not e.state(doc)['ready_for_energy_interpretation']


def test_api_revision_no_geometry_mutation_and_validation(climate):
    doc=store.save(Document(id='environment-api',name='Test'))
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{doc.id}/environment'
    assert client.get(url).json()['required']
    body=dict(revision=doc.revision,items=[assessment('site')]);response=client.post(url,json=body)
    assert response.status_code==200,response.text
    saved=response.json();assert saved['rooms']==doc.model_dump(mode='json')['rooms'] and saved['approved_revision'] is None
    assert client.post(url,json=body).status_code==409
    assert client.get(url+'/export').status_code==200
    with pytest.raises(ValueError):e.Request(revision=1,items=[{**assessment('ground'),'working_range':None}])
    with pytest.raises(ValueError):e.Request(revision=1,items=[{**assessment('ground','documented'),'sources':[]}])
