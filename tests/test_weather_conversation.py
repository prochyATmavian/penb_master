import json
import pytest
from fastapi.testclient import TestClient
from backend import store,energy,weather_selection as w,workflow,location_search
from backend.models import Document,Settings,demo_document
from backend.app import app


@pytest.fixture
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    catalog=[]
    for name,lat,lon in [('east',49,17),('west',49,15)]:
        p=tmp_path/(name+'.epw');p.write_text('test-weather')
        catalog.append(dict(id=p.name,name=name,latitude=lat,longitude=lon,elevation=300,path=str(p)))
    monkeypatch.setattr(energy,'weather_catalog',lambda:catalog)
    return TestClient(app,base_url='http://127.0.0.1:8765')


def test_nearest_is_computed_from_location_and_recomputed_after_move(local):
    d=demo_document('nearest');d.settings=Settings(weather_mode='nearest',latitude=49,longitude=16.9)
    d=store.save(d);assert d.settings.weather=='east.epw'
    assert d.weather_selection['method']=='nearest' and d.weather_selection['station']['distance_km']<8
    ep,weather=energy.epjson(d);assert weather['id']=='east.epw'
    assert ep['Site:Location']['location']['longitude']==16.9
    d.settings.longitude=15.1;d=store.save(d,expected=d.revision)
    assert d.settings.weather=='west.epw'
    # Calculation must use nearest even if an obsolete station string is present.
    d.settings.weather='east.epw';_,weather=energy.epjson(d);assert weather['id']=='west.epw'


def test_manual_override_and_missing_location_do_not_claim_nearest(local):
    d=Document(id='weather',name='Weather',settings=Settings(weather_mode='nearest'))
    a=w.preview(d);assert a['station'] is None and a['needs_location']
    with pytest.raises(ValueError,match='lokalitu'):w.resolve(d)
    d.settings=Settings(weather_mode='manual',weather='west.epw',latitude=49,longitude=17)
    assert w.resolve(d)['id']=='west.epw' and w.preview(d)['method']=='manual'
    assert w.distance_km(49,17,49,17)==0


def test_map_location_is_reused_without_requiring_manual_entry(local,monkeypatch):
    from backend import site_context
    d=Document(id='mapped',name='Mapped',site_context={'bundle_id':'source','target_name':'House'})
    monkeypatch.setattr(site_context,'bundle',lambda _: (None,{},None))
    monkeypatch.setattr(site_context,'frame',lambda _: (None,None,49,17))
    assert w.preview(d)['location']['source']=='map-context'
    assert w.preview(d)['station']['id']=='east.epw'


def test_conversation_stores_words_and_distinguishes_estimates_without_changing_geometry(local):
    d=store.save(demo_document('conversation'));before=d.model_dump(mode='json')
    body=dict(revision=d.revision,description='Stěny mají 20 cm izolace, okna trojskla, přesnou podlahu nevím.',facts={'window_description':'Trojskla s dřevěným rámem.','address':'Village','latitude':49,'longitude':17},parameters={'wall_insulation_mm':200},assumed_parameters={'window_u':1.1},unknown_fields=['construction','windows','operation'])
    r=local.post(f'/api/projects/{d.id}/description',json=body);assert r.status_code==200,r.text
    after=r.json();assert after['rooms']==before['rooms'] and after['reconstruction']==before['reconstruction']
    assert after['brief']['parameter_sources']['wall_insulation_mm']['basis']=='user'
    assert after['brief']['parameter_sources']['window_u']['basis']=='assumed'
    assert after['settings']['parameter_basis']=='mixed' and after['settings']['weather']=='east.epw'
    assert after['brief']['entries'][0]['description']==body['description']
    plan=workflow.plan(store.get(d.id));assert not any(q['id'] in ['construction','windows','operation','location'] for q in plan['questions'])
    assert local.post(f'/api/projects/{d.id}/description',json=body).status_code==409


def test_new_empty_project_requests_location_and_weather_selection_is_revision_guarded(local):
    d=local.post('/api/projects',json={'name':'New'}).json();assert d['settings']['weather_mode']=='nearest'
    assert d['weather_selection']['method']=='location-required'
    assert local.get(f"/api/projects/{d['id']}/weather-selection").json()['station'] is None
    r=local.post(f"/api/projects/{d['id']}/weather-selection",json={'revision':d['revision'],'mode':'nearest'})
    assert r.status_code==422
    r=local.post(f"/api/projects/{d['id']}/weather-selection",json={'revision':d['revision'],'mode':'manual','weather':'west.epw'})
    assert r.status_code==200 and r.json()['settings']['weather']=='west.epw'
    assert local.post(f"/api/projects/{d['id']}/weather-selection",json={'revision':d['revision'],'mode':'manual','weather':'west.epw'}).status_code==409


def test_cuzk_address_lookup_keeps_multiple_candidates_for_clarification(monkeypatch):
    class Response:
        def raise_for_status(self):pass
        def json(self):return dict(spatialReference={'wkid':4326},candidates=[dict(address='Village A',location={'x':16,'y':49},score=90),dict(address='Village B',location={'x':17,'y':50},score=90)])
    class Client:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,url,params):
            assert url==location_search.URL and params['outSR']==4326
            return Response()
    monkeypatch.setattr(location_search.httpx,'Client',Client)
    a=location_search.search('Village');assert len(a['candidates'])==2 and a['read_only']
    assert a['candidates'][0]['latitude']==49


def test_settings_require_coordinate_pair_and_reject_conflicting_provenance(local):
    d=demo_document('bad')
    with pytest.raises(ValueError):Settings(latitude=49)
    body=workflow.DescriptionRequest(revision=1,description='Unknown',parameters={'window_u':1.1},assumed_parameters={'window_u':1.2})
    with pytest.raises(ValueError,match='současně'):workflow.describe(d,body)
