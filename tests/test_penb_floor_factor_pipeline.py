"""Explicit national wet-floor factor alongside real hourly PV intake.

Only authored synthetic source facts are used; they say nothing about the
controller or construction of the user's real Vranov building.
"""
from copy import deepcopy

import pytest

from backend.models import Document
from backend.penb_assessment_models import Assessment
from backend import penb_workflow
from test_penb_emission_main_pipeline import (
    prepared_api_case as original_case,source_payload,BASIS as ORIGINAL_BASIS,
)


METHOD='CSN730331-1:2020-A24-wet-floor-reference-room-v1'
BASIS={**ORIGINAL_BASIS,'title':'SYNTHETIC A24 wet-floor/reference-room selection facts',
    'locator':'Authored wet hydronic floor with reference-room control, all served source zones; explicit A24 method, not a claim about an actual product or Vranov controls'}
PV_BASIS={**ORIGINAL_BASIS,'title':'SYNTHETIC3.8kWp free-rear PV on assessed building',
    'locator':'Authored3.8kWpSTC,180degazimuth35degtilt,free rear,documented absent PV obstacles; single-building allocation, optional export benefit waived'}


def factor_input():
    return dict(method=METHOD,source_basis=deepcopy(BASIS),selection_basis=deepcopy(BASIS),
        emitter='wet_hydronic_floor',controller='reference_room',served_zone_ids=['z'])


def selected_pv():
    from backend.penb_assessment_models import Photovoltaic
    return Photovoltaic(capacity_kwp=3.8,inverter_kw=10.,azimuth_deg=180.,tilt_deg=35.,
        normative_production=dict(method='EN15316-4-3:2019-method6',source_basis=PV_BASIS,
            peak_power=dict(peak_power_kw=3.8,source_basis=PV_BASIS),
            performance=dict(method='hourly_free_rear',mounting='free_rear',source_basis=PV_BASIS),
            shading='documented_absent'),accounting_evidence=dict(
                method='CZ264-2024-hourly-PV-no-export-benefit',source_basis=PV_BASIS,
                production_location='on_assessed_building',producer_allocation='only_assessed_building'))


def prepared_api_case(tmp_path,monkeypatch,*,pv=True):
    client,doc,body=original_case(tmp_path,monkeypatch,enabled=False)
    payload=source_payload(doc,enabled=False);rows={r['key']:r for r in payload['inputs']}
    heating=rows['heating']['value']['calculation']
    heating.pop('heating_emission',None)
    heating['heating']['emission_efficiency']=.83
    heating['heating_emission_factor']=factor_input()
    if pv:
        from test_penb_solar_acceptance import _context
        _,source,_,_=_context()
        rows['climate']['value']['calculation']['solar_perez']=source.solar_perez.model_dump(mode='json')
        rows['renewables']['value'].update(installed=True,produces_electricity=True,
            details=dict(method='Explicit synthetic hourly method6PV',peak_power_kwp=3.8))
        rows['renewables']['value']['calculation']['pv']=selected_pv().model_dump(mode='json')
    response=client.post('/api/projects/'+doc.id+'/penb/inputs',json=payload)
    assert response.status_code==200,response.text[:2000]
    doc=Document.model_validate(response.json())
    return client,doc,{**body,'revision':doc.revision}


@pytest.fixture
def context(tmp_path,monkeypatch):return prepared_api_case(tmp_path,monkeypatch)


@pytest.fixture(autouse=True)
def no_annual_solver(monkeypatch):
    from backend import epb_building,penb_hourly,penb_pipeline_calculation
    def forbidden(*args,**kwargs):pytest.fail('Factor source/schema tests must not run annual physics.')
    for module in (epb_building,penb_hourly,penb_pipeline_calculation):monkeypatch.setattr(module,'calculate',forbidden)


def configuration(client,doc,body):
    p=client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',json=body)
    assert p.status_code==200,p.text[:2000]
    value=p.json();assert value['ready_to_calculate'],value.get('blockers')
    return Assessment.model_validate(value['configuration']),value


def test_national_floor_factor_and_PV_are_explicitly_stored_and_hourly_ready(context):
    client,doc,body=context
    schema=client.get('/api/penb/pipeline/schema');assert schema.status_code==200 and METHOD in schema.text
    cfg,p=configuration(client,doc,body)
    assert cfg.heating_emission_factor.model_dump(mode='json')==factor_input()
    assert cfg.heating_emission is None and cfg.heating.emission_efficiency==.83
    assert cfg.pv.capacity_kwp==3.8 and cfg.pv.normative_production is not None
    assert cfg.pv.accounting_evidence is not None and cfg.pv.battery_kwh==0
    assert penb_workflow.configuration(doc).heating_emission_factor.model_dump(mode='json')==factor_input()
    assert not p['can_issue']


@pytest.mark.parametrize('mutation',['wrong_eta','foreign_zone','wrong_emitter','wrong_controller','missing_selection','claimed_approval'])
def test_wrong_or_unproven_table_selection_cannot_be_promoted(context,mutation):
    client,doc,body=context
    cfg,_=configuration(client,doc,body);raw=cfg.model_dump(mode='json')
    factor=raw['heating_emission_factor']
    if mutation=='wrong_eta':raw['heating']['emission_efficiency']=.88
    elif mutation=='foreign_zone':factor['served_zone_ids']=['other']
    elif mutation=='wrong_emitter':factor['emitter']='radiator'
    elif mutation=='wrong_controller':factor['controller']='none'
    elif mutation=='missing_selection':factor.pop('selection_basis')
    else:factor['accepted']=True
    with pytest.raises(ValueError):Assessment.model_validate(raw)


def test_independent_floor_oracle_has_no_exterior_denominator_and_counts_efficiency_once():
    from scripts.validate_penb_floor_factor import independent_hour
    r=independent_hour(.033589375167271895,0.,.2,.3)
    assert r['gas_heating_kwh']==pytest.approx(.033589375167271895/.83/.9/.9,abs=1e-15)
    assert r['pv_kwh']==0 and r['grid_regulated_kwh']==.2 and r['grid_all_kwh']==.5


def test_independent_PV_oracle_prioritises_EPB_then_other_load_and_preserves_gas():
    from scripts.validate_penb_floor_factor import independent_hour
    a=independent_hour(1.,0.,.2,.3);b=independent_hour(1.,1000.,.2,.3)
    assert a['gas_heating_kwh']==b['gas_heating_kwh']
    assert b['pv_kwh']==3.8 and b['onsite_regulated_kwh']==.2
    assert b['grid_regulated_kwh']==b['grid_all_kwh']==0
    assert b['export_kwh']==3.3
