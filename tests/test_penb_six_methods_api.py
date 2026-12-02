"""Typed HTTP/MCP transport of source components, without project DB/PDE."""
from copy import deepcopy
import asyncio

import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend import store, epb_building, epb_research, penb_hourly, penb_assessment_calc
from backend import penb_extended_methods as methods
from backend import penb_economics15459 as economics
from backend import penb_cooling_storage16798 as cold_storage
from test_penb_economics15459 import case as economics_case, comparison
from test_penb_cooling_storage16798 import case as storage_case
from test_penb_emission15316 import request as emission_request, ports as emission_ports

BASE = '/api/penb/extended-methods'


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('These standalone source-component API checks must not use a project DB or annual M2/PDE solver.')
    for module, name in [(store, 'connect'), (store, 'init'), (store, 'save'),
                         (store, 'get'), (store, 'list_projects'),
                         (epb_building, 'calculate'), (epb_research, 'calculate'),
                         (penb_hourly, 'calculate'), (penb_assessment_calc, 'calculate')]:
        monkeypatch.setattr(module, name, forbidden)
    # App lifespan initializes storage; no lifespan/context-manager startup.
    return TestClient(app, base_url='http://127.0.0.1:8765')


def test_GET_contract_has_fixed_typed_operation_schemas_and_preserved_limits(client):
    response = client.get(BASE)
    assert response.status_code == 200, response.text
    contract = response.json()
    assert contract == methods.contract()
    assert set(contract['operations']) == set(methods.OPERATIONS)
    assert {'economic_global_cost', 'economic_comparison', 'cyclic_cooling_storage',
            'emission_hourly_prepare', 'emission_hourly_complete', 'emission_hourly_m2_pair'} <= set(contract['operations'])
    assert contract['request_schema']['additionalProperties'] is False
    for name in ('economic_global_cost', 'economic_comparison', 'cyclic_cooling_storage'):
        assert contract['operations'][name]['additionalProperties'] is False
    assert not contract['mutates_building'] and not contract['whole_PENB_accepted']
    assert not contract['native_vendor_parity'] and not contract['can_issue']
    assert contract['source_registration_is_not_method_acceptance']
    assert contract['economic_global_cost_does_not_replace_statutory_alternative_simple_payback']


@pytest.mark.parametrize('operation,payload_factory,calculate', [
    ('economic_global_cost', economics_case, economics.calculate),
    ('economic_comparison', comparison, economics.compare_cases),
    ('cyclic_cooling_storage', storage_case, cold_storage.calculate),
])
def test_HTTP_matches_actual_typed_component_without_mutating_source_payload(client, operation, payload_factory, calculate):
    payload = payload_factory(); before = deepcopy(payload)
    expected = calculate(payload)
    response = client.post(BASE + '/calculate', json=dict(operation=operation, payload=payload))
    assert response.status_code == 200, response.text
    assert response.json() == expected
    assert payload == before
    assert response.json()['can_issue'] is False
    assert response.json()['native_vendor_parity'] is False


@pytest.mark.parametrize('operation', ['unknown_calculator', '__import__', 'energyplus', '/tmp/script.py'])
def test_dynamic_or_unknown_operation_is_not_executed(client, operation):
    response = client.post(BASE + '/calculate', json=dict(operation=operation, payload={}))
    assert response.status_code == 422, response.text


@pytest.mark.parametrize('change', ['outer_extra', 'payload_extra', 'bad_source_hash', 'numeric_text', 'nominal_price', 'wrong_storage_clock'])
def test_HTTP_rejects_extra_fields_units_and_invalid_provenance_shape(client, change):
    body = dict(operation='economic_global_cost', payload=economics_case())
    if change == 'outer_extra':
        body['project_id'] = 'not-a-project-mutation'
    elif change == 'payload_extra':
        body['payload']['caller_method_accepted'] = True
    elif change == 'bad_source_hash':
        body['payload']['source_basis'] = {**body['payload']['source_basis'], 'sha256': 'not-a-source-hash'}
    elif change == 'numeric_text':
        body['payload']['real_discount_rate_fraction'] = '0.1'
    elif change == 'nominal_price':
        body['payload']['price_basis'] = 'nominal_without_inflation_conversion'
    else:
        body = dict(operation='cyclic_cooling_storage', payload=storage_case(period='hour', days=1))
    response = client.post(BASE + '/calculate', json=body)
    assert response.status_code == 422, response.text
    assert 'global_cost' not in response.json()
    assert 'required_generator_extraction_kwh' not in response.json()


def complete_emission_payload():
    request = emission_request()
    original, adjusted = emission_ports(request)
    return dict(request=request, original=original, adjusted=adjusted,
                outdoor_temperature_c=[0., 5.], auxiliaries=[])


@pytest.mark.parametrize('change', ['clock', 'role', 'base_hash', 'adjustment_hash', 'same_M2_run', 'outdoor_length'])
def test_HTTP_hourly_completion_cannot_relabel_foreign_clock_or_second_M2(client, change):
    payload = complete_emission_payload()
    if change == 'clock':
        payload['adjusted']['hours'] = [2, 3]
    elif change == 'role':
        payload['adjusted']['role'] = 'classification'
    elif change == 'base_hash':
        payload['original']['physical_input_sha256'] = '3'*64
    elif change == 'adjustment_hash':
        payload['adjusted']['applied_adjustment_sha256'] = '4'*64
    elif change == 'same_M2_run':
        payload['adjusted']['physical_input_sha256'] = payload['original']['physical_input_sha256']
    else:
        payload['outdoor_temperature_c'] = [0.]
    response = client.post(BASE + '/calculate', json=dict(operation='emission_hourly_complete', payload=payload))
    assert response.status_code == 422, response.text


def test_HTTP_source_bound_two_response_completion_has_no_hidden_annual_run(client):
    payload = complete_emission_payload()
    response = client.post(BASE + '/calculate', json=dict(operation='emission_hourly_complete', payload=payload))
    assert response.status_code == 200, response.text
    assert response.json() == methods.calculate(dict(operation='emission_hourly_complete', payload=payload))
    assert response.json()['can_issue'] is False


def test_HTTP_schema_has_no_dynamic_name_or_file_execution_parameter(client):
    schema = client.get('/openapi.json').json()
    route = schema['paths'][BASE + '/calculate']['post']
    name = route['requestBody']['content']['application/json']['schema']['$ref'].split('/')[-1]
    body = schema['components']['schemas'][name]
    assert body['additionalProperties'] is False
    assert set(body['properties']) == {'operation', 'payload'}


def test_MCP_routes_exact_payload_and_returns_contract_without_network(monkeypatch):
    from integrations import mcp_server as bridge
    calls = []
    sentinel = {'synthetic_transport_only': True}
    def capture(path, method='GET', body=None, **kwargs):
        calls.append((path, method, deepcopy(body), kwargs)); return sentinel
    monkeypatch.setattr(bridge, 'call', capture)
    assert bridge.get_penb_extended_methods() is sentinel
    assert calls == [('/penb/extended-methods', 'GET', None, {})]
    calls.clear()
    payload = economics_case(); before = deepcopy(payload)
    assert bridge.calculate_penb_extended_method('economic_global_cost', payload) is sentinel
    assert calls == [('/penb/extended-methods/calculate', 'POST',
                       {'operation': 'economic_global_cost', 'payload': before}, {'timeout_s': 90})]
    assert payload == before
    calls.clear()
    assert bridge.calculate_penb_extended_method('emission_hourly_m2_pair', {'synthetic': 'schema-is-validated-by-server'}) is sentinel
    assert calls[0][3] == {'timeout_s': 120}


def test_MCP_fixed_enum_matches_server_and_does_not_create_approval_input():
    from integrations import mcp_server as bridge
    tool = next(t for t in asyncio.run(bridge.mcp.list_tools()) if t.name == 'calculate_penb_extended_method')
    schema = tool.inputSchema
    assert set(schema['properties']['operation']['enum']) == set(methods.OPERATIONS)
    assert 'method_accepted' not in schema['properties']
    assert {'operation', 'payload'} <= set(schema['required'])
