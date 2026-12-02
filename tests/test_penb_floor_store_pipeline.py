"""Prepared two-zone source input for the actual annual API/worker witness."""
from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from backend import store,penb
from backend.app import app
from backend.models import Document,Room,Opening
from backend.penb_assessment_models import Assessment,HotWater,Generator
from backend.penb_normative import Basis
from test_penb_workflow import supplied
from test_penb_emission_main_pipeline import source_payload,no_daylight
from test_penb_floor_factor_pipeline import factor_input,selected_pv
from test_penb_thermal_store_project import spec as selected_store
from test_penb_legal_scope import request as legal_request

BASIS=dict(title='SYNTHETIC two-zone wet-floor TV/PV/store prepared source',edition='2026-10-29',
    sha256='8'*64,locator='Authored adjacent80m2+48m2 rooms with independent current wet-floor/reference-room facts; separate gasDHW,160L generic store1W/K,2kW continuously modulated cap80C; not an attestation of Vranov or an authenticated Drazice product.')


def prepared_api_case(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-floor-store')
    store.init()
    doc=Document(id='floor-store-multizone-pipeline',name='SYNTHETIC two-zone wet-floor PV/DHW store',rooms=[
        Room(id='z',name='Authored80m2 heated zone with store',polygon=[(0,0),(10,0),(10,8),(0,8)],
            height=2.7,floor_boundary='outdoors',openings=[
                Opening(id='window-z',wall=0,offset=2,width=2,height=1.4,sill=1),
                Opening(id='door-z',kind='door',wall=3,offset=1,width=.9,height=2.1,sill=0)]),
        Room(id='z2',name='Authored48m2 heated adjoining zone',polygon=[(10,0),(16,0),(16,8),(10,8)],
            height=2.7,floor_boundary='outdoors',openings=[
                Opening(id='window-z2',wall=1,offset=2,width=1.5,height=1.4,sill=1)])])
    doc=store.save(doc)
    doc=store.save(supplied(doc,profile='Obyt2',residential=True),expected=doc.revision)
    client=TestClient(app,base_url='http://127.0.0.1')
    payload=source_payload(doc,enabled=False);rows={r['key']:r for r in payload['inputs']}
    rows['geometry']['value']['opening_inventory_method']='Authored exact two-zone inventory: two windows and one exterior door; shared opaque partition at x10.'
    rows['reference_area']['value'].update(value_m2=140.,method='Explicit authored external reference-area fact; distinct from128m2 netfloor area.')
    rows['reference_area']['value']['calculation']['energy_reference_area_m2']=140.
    for use in rows['zones']['value']['calculation']['zones'].values():
        use.update(cooling_enabled=False,mechanical_ventilation=False,heating_convective_fraction=.4,
            hvac_gain_fraction_basis=deepcopy(BASIS),lighting_hourly=no_daylight().model_dump(mode='json'))
    heat=rows['heating']['value']['calculation']
    heat['heating']['emission_efficiency']=.83
    heat['heating_emission_factor']=factor_input()
    heat['heating_emission_factor']['served_zone_ids']=['z','z2']
    heat['heating_emission_factor']['source_basis']=deepcopy(BASIS)
    water=HotWater(enabled=True,generator=Generator(kind='boiler',carrier='gas',performance=.9,
        distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.),hot_c=55.,cold_c=10.,
        storage_l=100.,storage_loss_wh_l_day=2.,pipe_length_m=5.,pipe_loss_wh_m_day=50.,
        pipe_loss_operation='continuous',pipe_loss_basis=Basis.model_validate(BASIS),recoverable_loss_fraction=0.)
    rows['dhw']['value'].update(installed=True,details='Authored separate fixednetgasDHW with continuous aggregate losses; source water draws retained.')
    rows['dhw']['value']['calculation']['hot_water']=water.model_dump(mode='json')
    pv=selected_pv();preheater=selected_store(zone_id='z')
    # All dimensions/losses/control/placement are declared scenario operands.
    # No manufacturer loss value is inferred merely from the Drazice brand.
    pv.thermal_preheater=preheater
    rows['renewables']['value'].update(installed=True,produces_electricity=True,
        details='Authored3.8kWp method6PV with current160L2kW partial-draw store; no battery and noexportbenefit.')
    rows['renewables']['value']['calculation']['pv']=pv.model_dump(mode='json')
    from test_penb_solar_acceptance import _context
    _,solar,_,_=_context()
    rows['climate']['value']['calculation']['solar_perez']=solar.solar_perez.model_dump(mode='json')
    response=client.post('/api/projects/'+doc.id+'/penb/inputs',json=payload)
    assert response.status_code==200,response.text[:3000]
    doc=Document.model_validate(response.json())
    legal=legal_request(purpose='new_building',area=140.)
    legal['building_id']=doc.id
    return client,doc,dict(revision=doc.revision,legal_scope=legal)


@pytest.fixture(autouse=True)
def no_annual_solver(monkeypatch):
    from backend import epb_building,penb_pipeline_calculation
    def forbidden(*args,**kwargs):pytest.fail('Source API test must not run annual physics.')
    for module in [epb_building,penb_pipeline_calculation]:monkeypatch.setattr(module,'calculate',forbidden)


def test_two_zone_source_intake_selects_factor_and_current_store_without_approval(tmp_path,monkeypatch):
    client,doc,body=prepared_api_case(tmp_path,monkeypatch)
    response=client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',json=body)
    assert response.status_code==200,response.text[:2000]
    p=response.json();assert p['ready_to_calculate'],p['blockers']
    cfg=Assessment.model_validate(p['configuration'])
    assert set(cfg.zones)==set(cfg.heating_emission_factor.served_zone_ids)=={'z','z2'}
    assert cfg.hot_water.enabled and cfg.pv.thermal_preheater.zone_id=='z'
    assert cfg.pv.thermal_preheater.store.volume_l==160.
    assert cfg.pv.thermal_preheater.heater_ac_power_kw==2.
    assert cfg.heating.emission_efficiency==.83 and cfg.heating_emission is None
    assert not p['can_issue']
