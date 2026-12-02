"""Explicit monthly emission intake; never an automatic Eq20 repair.

The annual worker witness lives in scripts/validate_penb_emission_warm.py.
These tests exercise only stored inputs, schema and physical preflight.
"""
from copy import deepcopy
from datetime import datetime,timedelta
import math

import pytest

from backend import penb_emission_main as main, penb_workflow
from backend.models import Document
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from test_penb_emission_main_pipeline import (
    BASIS as ORIGINAL_BASIS, POLICY, emission_input as hourly_input,
    prepared_api_case as hourly_case, source_payload,
)


METHOD = 'CSN-EN15316-2:2018-project-monthly-heating-v1'
BASIS = {**ORIGINAL_BASIS,
    'title':'SYNTHETIC monthly embedded-heating emission integration source',
    'locator':'Explicit calendar-month EN15316-2 Eq1–15 selection for the whole emission stage; positive embedded increment0.4K; no hourly Eq20 or automatic fallback'}


def emission_input():
    value = hourly_input()
    value.update(method=METHOD,source_basis=deepcopy(BASIS),
        period_id='synthetic-MPO2001-explicit-calendar-month-emission',
        convective_fraction_basis=deepcopy(BASIS),auxiliary_absence_basis=deepcopy(BASIS),
        reference_policy_basis=deepcopy(BASIS))
    value['corrections'].update(source_basis=deepcopy(BASIS),embedded_k=.4)
    return value


def prepared_api_case(tmp_path,monkeypatch):
    client,doc,body = hourly_case(tmp_path,monkeypatch)
    value = source_payload(doc)
    rows = {row['key']:row for row in value['inputs']}
    rows['heating']['value']['calculation']['heating_emission'] = emission_input()
    response = client.post('/api/projects/'+doc.id+'/penb/inputs',json=value)
    assert response.status_code == 200,response.text[:1800]
    doc = Document.model_validate(response.json())
    return client,doc,{**body,'revision':doc.revision}


@pytest.fixture
def context(tmp_path,monkeypatch):
    return prepared_api_case(tmp_path,monkeypatch)


@pytest.fixture(autouse=True)
def no_thermal_solver(monkeypatch):
    from backend import epb_building,penb_hourly,penb_pipeline_calculation
    def forbidden(*args,**kwargs):
        pytest.fail('Monthly source/preflight tests must not run annual physics.')
    for module in (epb_building,penb_hourly,penb_pipeline_calculation):
        monkeypatch.setattr(module,'calculate',forbidden)


def preview(client,doc,body):
    response = client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',json=body)
    assert response.status_code == 200,response.text[:1800]
    return response.json()


def test_explicit_monthly_selection_preserves_nonzero_embedded_and_complete_physical_clock(context):
    client,doc,body = context
    schema = client.get('/api/penb/pipeline/schema')
    assert schema.status_code == 200 and METHOD in schema.text
    p = preview(client,doc,body)
    assert p['ready_to_calculate'],p.get('blockers')
    assert not p['can_issue']
    cfg = Assessment.model_validate(p['configuration'])
    assert cfg.heating_emission.model_dump(mode='json') == emission_input()
    assert cfg.heating_emission.corrections.period_increment() == pytest.approx(1.7)
    assert cfg.heating.emission_efficiency == 1
    assert penb_workflow.configuration(doc).heating_emission.method == METHOD
    case = compile_project(doc,cfg)['actual']
    request = main.prepare_request(case,cfg)
    assert request['method'] == METHOD and len(request['periods']) == 12
    assert sum(row['hours'] for row in request['periods']) == 8760
    hours = case.zones[0].hours[744:]
    assert any(h.temperature_c >= h.heating_setpoint_c+1.3 for h in hours)
    assert all(h.heating_setpoint_c == 20 for h in hours)


def test_monthly_method_does_not_silently_relabel_the_old_hourly_method(context):
    client,doc,body = context
    payload = source_payload(doc)
    rows = {row['key']:row for row in payload['inputs']}
    spec = emission_input();spec['method'] = hourly_input()['method']
    rows['heating']['value']['calculation']['heating_emission'] = spec
    response = client.post('/api/projects/'+doc.id+'/penb/inputs',json=payload)
    if response.status_code == 200:
        current = Document.model_validate(response.json())
        p = preview(client,current,{**body,'revision':current.revision})
        assert not p['ready_to_calculate']
    else:
        assert response.status_code in (400,422)


def test_monthly_setpoint_schedule_requires_its_own_supported_method(context):
    client,doc,body=context
    cfg=Assessment.model_validate(preview(client,doc,body)['configuration'])
    case=compile_project(doc,cfg)['actual'].model_copy(deep=True)
    case.zones[0].hours[744].heating_setpoint_c=19.
    with pytest.raises(ValueError,match='constant source setpoint'):
        main.prepare_request(case,cfg)


def test_independent_decimal_oracle_uses_all_month_weather_and_keeps_warm_positive_loads():
    from scripts.validate_penb_emission_warm import independent_monthly
    hours=[]
    for i in range(8760):
        dt=datetime(2001,1,1)+timedelta(hours=i)
        hours.append(dict(month=dt.month,heating_setpoint_c=20.,temperature_c=0.))
    heat=[1.]*8760
    # Exactly-equal or warmer instantaneous boundaries do not enter the
    # explicit monthly formula's denominator, and their room needs stay1kWh.
    hours[0]['temperature_c']=21.7
    hours[1]['temperature_c']=25.
    periods,rows=independent_monthly(hours,heat)
    january=periods[0]
    mean=(21.7+25.)/744
    expected=744*(1+1.7/(21.7-mean))
    assert january['mean_outdoor_temperature_c']==pytest.approx(mean,abs=1e-15)
    assert january['required_emission_input_kwh']==pytest.approx(expected,abs=1e-12)
    assert len(rows)==8760 and rows[0]['original_M2_output_kwh']==rows[1]['original_M2_output_kwh']==1
    assert rows[0]['required_emission_input_kwh']==rows[1]['required_emission_input_kwh']>1
    assert math.fsum(row['required_emission_input_kwh'] for row in rows[:744])==pytest.approx(expected,abs=1e-12)


def test_independent_monthly_oracle_never_conceals_a_whole_month_outside_method_domain():
    from scripts.validate_penb_emission_warm import independent_monthly
    hours=[dict(month=(datetime(2001,1,1)+timedelta(hours=i)).month,
        heating_setpoint_c=20.,temperature_c=22.) for i in range(8760)]
    with pytest.raises(AssertionError):
        independent_monthly(hours,[1.]*8760)


@pytest.mark.parametrize('mutation',['pump','recoveries','pv','battery','emission_eta'])
def test_monthly_allocation_cannot_be_used_as_hourly_nonlinear_physics(context,mutation):
    client,doc,body = context
    cfg = Assessment.model_validate(preview(client,doc,body)['configuration'])
    raw = cfg.model_dump(mode='json')
    if mutation == 'pump':raw['heating']['auxiliary_active_w'] = 30
    elif mutation == 'recoveries':raw['heating']['recoverable_distribution_fraction'] = .5
    elif mutation == 'pv':raw['pv']['capacity_kwp'] = 3.8
    elif mutation == 'battery':raw['pv']['battery_kwh'] = 11
    else:raw['heating']['emission_efficiency'] = .88
    with pytest.raises(ValueError):
        main.validate_configuration(Assessment.model_validate(raw))
