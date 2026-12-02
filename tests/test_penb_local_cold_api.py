"""New typed source ports through HTTP; separate from mathematical witnesses."""
from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from scripts.penb_six_methods_test_api import app
from backend import store,epb_building
from backend import penb_local_generation15316 as local
from backend import penb_cooling_storage_dispatch as cold
from test_penb_local_generator_interval15316 import interval
from test_penb_cooling_storage_dispatch import case

BASE='/api/penb/extended-methods'


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail('An interval/controller component must not mutate a project or run an annual building solver.')
    monkeypatch.setattr(store,'save',forbidden)
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    return TestClient(app)


@pytest.mark.parametrize('operation,factory,calculate',[
    ('local_generator_interval',interval,local.calculate_interval),
    ('cooling_storage_dispatch',case,cold.calculate),
])
def test_interval_and_controller_preserve_typed_inputs_outputs_and_scope(client,operation,factory,calculate):
    payload=factory();before=deepcopy(payload)
    r=client.post(BASE+'/calculate',json=dict(operation=operation,payload=payload))
    assert r.status_code==200,r.text
    assert r.json()==calculate(payload)
    assert payload==before
    assert not r.json()['can_issue']
    assert not r.json()['whole_PENB_accepted']
    if operation=='local_generator_interval':
        assert r.json()['physical_energy_balance_closed']
        assert not r.json()['formal_standard_interpretation_verified']
    else:
        assert not r.json()['whole_storage_normative_method_accepted']


@pytest.mark.parametrize('mutation',['fake_acceptance','numeric_text','bad_clock','missing_interpretation_source'])
def test_local_interval_rejects_hidden_approval_and_incoherent_source_clock(client,mutation):
    payload=interval()
    if mutation=='fake_acceptance':payload['formal_standard_interpretation_verified']=True
    elif mutation=='numeric_text':payload['profile']['useful_auxiliary_heat_fraction']='0.8'
    elif mutation=='bad_clock':payload['hour_of_year']=1.0
    else:payload['profile']['formula_policy'].pop('source_basis')
    r=client.post(BASE+'/calculate',json=dict(operation='local_generator_interval',payload=payload))
    assert r.status_code==422,r.text


@pytest.mark.parametrize('mutation',['fake_acceptance','numeric_text','clock_gap','missing_circuit_spread'])
def test_cold_dispatch_rejects_hidden_approval_and_unbounded_hydraulics(client,mutation):
    payload=case()
    if mutation=='fake_acceptance':payload['whole_storage_normative_method_accepted']=True
    elif mutation=='numeric_text':payload['hourly'][0]['generator_eer']='3.0'
    elif mutation=='clock_gap':payload['hourly'][1]['hour']=3
    else:payload['distribution_circuit'].pop('positive_temperature_difference_k')
    r=client.post(BASE+'/calculate',json=dict(operation='cooling_storage_dispatch',payload=payload))
    assert r.status_code==422,r.text


def test_contract_does_not_equate_controller_or_conservation_with_normative_acceptance(client):
    r=client.get(BASE)
    assert r.status_code==200,r.text
    value=r.json()
    assert len(value['operations'])==26
    assert {'local_generator_interval','cooling_storage_dispatch'}<=set(value['operations'])
    assert value['disclosed_source_interpretations_are_not_normative_acceptance']
    assert not value['whole_PENB_accepted']
    assert not value['can_issue']
