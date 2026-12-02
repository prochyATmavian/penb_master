"""Real HTTP of explicit cold-store component ports; no annual/building run."""
from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from scripts.penb_six_methods_test_api import app
from backend import epb_building, store
from backend import penb_cooling_storage_state as cold

BASE = '/api/penb/extended-methods'
FIXTURES = Path(__file__).resolve().parents[1] / 'artifacts/penb-photo-corrections-2026-10-29/cold-storage001'


def fixture(name):
    if name=='losses':
        # Fresh authored supply-boundary witness; preserve the historical
        # return-labelled artifact rather than silently migrating its meaning.
        return json.loads((FIXTURES.parents[1] / 'penb-cold-storage-PCM-2026-11-11/losses-supply-request.json').read_text())
    return json.loads((FIXTURES / (name+'-request001.json')).read_text())


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Cold-store HTTP must not mutate a building or invoke an annual M2/PDE calculation.')
    monkeypatch.setattr(store,'save',forbidden)
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    return TestClient(app,base_url='http://127.0.0.1:8765')


@pytest.mark.parametrize('name,operation,calculate',[
    ('product','cooling_storage_product',cold.product_parameters),
    ('cw','cooling_storage_state_trajectory',cold.calculate_state_trajectory),
    ('ice','cooling_storage_state_trajectory',cold.calculate_state_trajectory),
    ('pcm0','cooling_storage_state_trajectory',cold.calculate_state_trajectory),
    ('pcm-interpreted','cooling_storage_state_trajectory',cold.calculate_state_trajectory),
    ('losses','cooling_storage_interval_losses',cold.calculate_interval_losses),
    ('pump','cooling_storage_pump',cold.calculate_pump),
])
def test_typed_cold_storage_fixtures_through_HTTP_match_actual_component(client,name,operation,calculate):
    request=fixture(name);before=deepcopy(request)
    response=client.post(BASE+'/calculate',json=dict(operation=operation,payload=request))
    assert response.status_code==200,response.text
    assert response.json()==calculate(request)
    assert request==before
    assert response.json()['can_issue'] is False
    assert response.json()['whole_storage_method_accepted'] is False
    assert response.json()['source_review']['repaired_pdf_sha256']==cold.REPAIRED_SOURCE_SHA256


def test_contract_exposes_distinct_state_and_legacy_cyclic_domains(client):
    r=client.get(BASE)
    assert r.status_code==200,r.text
    contract=r.json()
    assert {'cooling_storage_product','cooling_storage_state_trajectory',
        'cooling_storage_interval_losses','cooling_storage_pump','cyclic_cooling_storage'}<=set(contract['operations'])
    current=contract['cooling_storage_hourly_state']
    assert not current['whole_storage_method_accepted']
    assert not current['native_vendor_parity']
    assert not current['can_issue']
    assert 'PCM' in ' '.join(current['printed_source_issues'])


@pytest.mark.parametrize('mutation',['clock_gap','float_hour','numeric_text_cp','boolean_heat',
    'bad_source_hash','approval_override','PCM_interpretation_override','unknown_state'])
def test_HTTP_rejects_inconsistent_clock_units_and_fabricated_method_acceptance(client,mutation):
    request=fixture('pcm-interpreted' if mutation=='PCM_interpretation_override' else 'cw')
    if mutation=='clock_gap':request['exchanges'][1]['hour']=3
    elif mutation=='float_hour':request['exchanges'][0]['hour']=1.0
    elif mutation=='numeric_text_cp':request['product']['liquid_specific_heat_kwh_kgk']='0.001'
    elif mutation=='boolean_heat':request['exchanges'][0]['distribution_heat_removed_kwh']=True
    elif mutation=='bad_source_hash':request['source_basis']['sha256']='invented-source'
    elif mutation=='approval_override':request['whole_storage_method_accepted']=True
    elif mutation=='PCM_interpretation_override':request['initial_state']['literal_printed_general_PCM_equations_verified']=True
    else:request['initial_state']['kind']='normative_auto_dispatch'
    r=client.post(BASE+'/calculate',json=dict(operation='cooling_storage_state_trajectory',payload=request))
    assert r.status_code==422,r.text
    assert 'terminal_state' not in r.json()


def test_HTTP_preserves_PCM_interpretation_flag_instead_of_approving_normative_route(client):
    r=client.post(BASE+'/calculate',json=dict(operation='cooling_storage_state_trajectory',payload=fixture('pcm-interpreted')))
    assert r.status_code==200,r.text
    result=r.json()
    assert result['state_method']['literal_printed_general_PCM_equations_verified'] is False
    assert 'interpretation' in result['state_method']['classification']
    assert result['whole_PENB_accepted'] is False
    assert result['native_vendor_parity'] is False


def test_HTTP_roundoff_in_unlimited_CW_step_is_not_a_capacity_shortfall(client):
    r=client.post(BASE+'/calculate',json=dict(operation='cooling_storage_state_trajectory',payload=fixture('cw')))
    assert r.status_code==200,r.text
    result=r.json()
    assert result['requested_ports_all_attained']
    assert result['absolute_unapplied_heat_kwh']==0.
    assert result['maximum_balance_error_kwh']<=result['maximum_balance_roundoff_budget_kwh']
    assert result['energy_balance_within_roundoff_budget']
    assert all(not row['capacity_limit_applied'] for row in result['hourly'])


def test_HTTP_reports_unapplied_energy_and_keeps_first_law_after_phase_capacity_limit(client):
    request=fixture('ice')
    request['exchanges']=request['exchanges'][:1]
    request['exchanges'][0]['distribution_heat_removed_kwh']=100.
    r=client.post(BASE+'/calculate',json=dict(operation='cooling_storage_state_trajectory',payload=request))
    assert r.status_code==200,r.text
    result=r.json();row=result['hourly'][0]
    assert row['net_heat_applied_to_state_kwh']==pytest.approx(1.1)
    assert row['unapplied_net_heat_kwh']==pytest.approx(98.9)
    assert row['net_heat_applied_to_state_kwh']+row['unapplied_net_heat_kwh']==pytest.approx(100.)
    assert not result['requested_ports_all_attained']
    assert not result['generator_dispatch_or_capacity_verified']
    assert not result['can_issue']


def test_HTTP_periodic_flag_cannot_introduce_free_terminal_storage(client):
    request=fixture('cw');request['terminal_condition']='require_same_state_as_initial'
    r=client.post(BASE+'/calculate',json=dict(operation='cooling_storage_state_trajectory',payload=request))
    assert r.status_code==422,r.text
    assert 'periodic storage state' in r.json()['detail']
