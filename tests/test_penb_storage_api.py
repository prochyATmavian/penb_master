"""Actual HTTP component boundaries, without DB, startup or thermal solver."""
from copy import deepcopy
import asyncio
import hashlib
import json
import pytest
from fastapi.testclient import TestClient
from backend import store,epb_building,penb_hourly
from backend.app import app
from test_penb_pv_storage import request,battery
from test_penb_battery_book import request as battery_book_request


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail('Pure storage API must not touch projects or a thermal solver')
    for module,name in [(store,'init'),(store,'save'),(store,'get'),
                        (epb_building,'calculate'),(penb_hourly,'calculate')]:
        monkeypatch.setattr(module,name,forbidden)
    return TestClient(app,base_url='http://127.0.0.1:8765')


def test_schema_exposes_typed_physical_boundary_and_no_statutory_promotion(client):
    c=client.get('/api/penb/schema').json()['photovoltaic_storage_physics']
    assert not c['statutory_storage_weighting_and_export_acceptance']
    assert not c['can_issue']
    assert 'initial_battery_soc_kwh' in c['request']['properties']
    assert 'standing_loss_basis' in c['request']['$defs']['Battery']['properties']


def test_HTTP_storage_uses_conversion_losses_and_no_free_opening_energy(client):
    body=request([2.,0.],[0.,1.],battery=battery()).model_dump(mode='json')
    response=client.post('/api/penb/photovoltaic/storage-physics',json=body)
    assert response.status_code==200,response.text
    r=response.json()
    assert r['hourly'][0]['battery_charge_ac_kwh']==1.25
    assert r['hourly'][1]['battery_discharge_ac_kwh']==.5
    assert r['hourly'][1]['grid_epb_kwh']==.5
    assert r['initial_battery_soc_kwh']==r['final_battery_soc_kwh']==0.
    assert not r['statutory_accounting_accepted'] and not r['can_issue']
    assert not r['central_DHW_loss_or_fuel_recalculated']


def test_HTTP_export_uses_only_grid_surplus_and_discloses_current_input_owner(client):
    from test_penb_pv_export import request as export_request
    schema=client.get('/api/penb/assessment-schema').json()['photovoltaic_grid_export']
    assert schema['building_configuration_field']=='pv.grid_export_evidence'
    assert schema['source_facts_are_not_approval']
    assert schema['workflow_group']=='renewables'
    body=export_request([10.],{'heating':[1.]},[2.]).model_dump(mode='json')
    response=client.post('/api/penb/accounting/photovoltaic-grid-export',json=body)
    assert response.status_code==200,response.text
    r=response.json()
    assert r['series']['grid_export_kwh']==[7.]
    assert r['grid_export_benefit_kwh']==pytest.approx(14.7)
    assert r['series']['nonrenewable_primary_kwh']==pytest.approx([-14.7])
    assert not r['onsite_non_epb_optional_benefit_claimed']
    assert not r['can_issue']


@pytest.mark.parametrize('path',['/api/penb/schema','/api/penb/assessment-schema'])
def test_schema_exposes_current_battery_subsystem_input_and_result_ownership(client,path):
    c=client.get(path).json()['photovoltaic_battery_subsystem']
    assert c['building_configuration_field']=='pv.battery_subsystem'
    assert c['workflow_group']=='renewables'
    assert c['result_path']=='verification_scope.photovoltaic_accounting_acceptance'
    assert c['component_result_path']=='cases.actual.systems.photovoltaic_battery_subsystem'
    assert c['physical_ports_are_not_allocated_service_inputs']
    assert c['input_preview_is_not_result_acceptance'] and c['source_facts_are_not_approval']
    assert not c['preheater_and_export_benefit_supported'] and not c['can_issue']
    assert 'loss_allocation_basis' in c['spec']['properties']
    assert 'physical' in c['request']['properties']
    assert c['annual_D_zero_with_positive_C_or_loss_requires_unimplemented_sourced_fallback']


def test_battery_endpoint_openapi_is_typed_and_MCP_wrapper_forwards_same_request(client,monkeypatch):
    from integrations import mcp_server
    schema=client.get('/openapi.json').json()
    route=schema['paths']['/api/penb/accounting/photovoltaic-battery']['post']
    reference=route['requestBody']['content']['application/json']['schema']['$ref'].split('/')[-1]
    properties=schema['components']['schemas'][reference]['properties']
    assert set(properties)=={'method','spec','physical'}
    received=[]
    def capture(path,method='GET',body=None,**kwargs):
        received.append((path,method,body))
        return {'synthetic_routing_test_only':True}
    monkeypatch.setattr(mcp_server,'call',capture)
    body={'synthetic_routing_operand':True}
    assert mcp_server.calculate_penb_pv_battery_subsystem(body,include_hourly=True)=={'synthetic_routing_test_only':True}
    assert received==[('/penb/accounting/photovoltaic-battery','POST',body)]
    tool=next(t for t in asyncio.run(mcp_server.mcp.list_tools()) if t.name=='calculate_penb_pv_battery_subsystem')
    include=tool.inputSchema['properties']['include_hourly']
    assert include['type']=='boolean' and include['default'] is False
    assert 'compact' in tool.description and 'include_hourly=True' in tool.description


def test_HTTP_battery_book_assigns_common_losses_once_and_preserves_physical_ports(client,monkeypatch):
    body=battery_book_request(loads={'heating':[0.,.25]*4380},other=[0.,.75]*4380,
        carriers={'gas':{'dhw':[.1]*8760}}).model_dump(mode='json')
    response=client.post('/api/penb/accounting/photovoltaic-battery',json=body)
    assert response.status_code==200,response.text[:500]
    r=response.json()
    assert r['allocation_weights']=={'heating':.5,'non_epb':.5}
    assert r['annual_charge_input_kwh']==5475.
    assert r['annual_terminal_battery_output_kwh']==2190.
    assert r['annual_battery_loss_kwh']==pytest.approx(3285.)
    assert r['annual_battery_input_by_slot_kwh']['heating']==2737.5
    assert r['annual']['delivered_kwh']-r['terminal_annual']['delivered_kwh']==pytest.approx(1642.5)
    assert r['annual']['nonrenewable_primary_kwh']==r['terminal_annual']['nonrenewable_primary_kwh']
    assert r['allocated_carrier_end_uses_kwh']['gas']==body['physical']['other_carriers_kwh']['gas']
    assert r['physical']['hourly'][1]['pv_net_production_kwh']==0.
    assert r['allocated_carrier_end_uses_kwh']['onsite_solar']['heating'][1]>.25
    assert r['assigned_input_is_not_same_hour_PV_generation_or_actual_charge']
    assert r['loss_allocation_is_source_declared_engineering_convention']
    assert not r['CSN_battery_SOC_equation_claimed']
    assert not r['optional_export_benefit_applied'] and not r['conditioned_loss_heat_recovery_performed']
    assert not r['preheater_method_accepted'] and not r['can_issue']
    # Actual full API object is returned unchanged by explicit MCP full mode.
    # Default MCP display omits every8760-row input/physical/carrier echo.
    from integrations import mcp_server
    calls=[]
    def capture(path,method='GET',body=None,**kwargs):
        calls.append((path,method,body))
        return r
    monkeypatch.setattr(mcp_server,'call',capture)
    compact=mcp_server.calculate_penb_pv_battery_subsystem(body)
    assert compact['response_mode']=='compact' and not compact['hourly_arrays_included']
    assert compact['summary_is_not_cached_acceptance']
    assert compact['full_result_sha256']==hashlib.sha256(json.dumps(r,sort_keys=True,
        ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
    for key in ['annual','monthly','terminal_annual','allocation_weights','source_review',
            'annual_charge_input_kwh','annual_terminal_battery_output_kwh','annual_battery_loss_kwh',
            'input_sha256','implementation_sha256']:
        assert compact[key]==r[key]
    assert compact['non_epb_annual_input_book']['battery_loss_kwh']==pytest.approx(1642.5)
    assert compact['non_epb_annual_input_book']['battery_output_kwh']==1095.
    assert compact['source_operands']==r['input']['spec']
    assert all(compact[key]==value for key,value in r.items() if type(value) is bool)
    assert 'input' not in compact and 'physical' not in compact
    def no_hourly_echo(value):
        if isinstance(value,dict):
            for item in value.values():no_hourly_echo(item)
        elif isinstance(value,list):
            assert len(value)<8760
            for item in value:no_hourly_echo(item)
    no_hourly_echo(compact)
    assert len(json.dumps(compact).encode('utf-8'))<50000
    assert mcp_server.calculate_penb_pv_battery_subsystem(body,include_hourly=True) is r
    assert calls==[('/penb/accounting/photovoltaic-battery','POST',body)]*2


@pytest.mark.parametrize('mutation',['approval','missing_loss_source','short_clock','preheater',
    'diagnostic_opening','mismatched_battery','zero_capacity','boolean_energy'])
def test_HTTP_battery_book_rejects_incomplete_or_out_of_scope_requests(client,mutation):
    body=battery_book_request().model_dump(mode='json')
    if mutation=='approval':body['statutory_accounting_accepted']=True
    elif mutation=='missing_loss_source':body['spec'].pop('loss_allocation_basis')
    elif mutation=='short_clock':
        p=body['physical']
        for key in ['non_epb_electricity_kwh','pv_net_production_kwh','dhw_useful_demand_kwh']:
            p[key]=p[key][:2]
        p['epb_electricity_kwh']={k:v[:2] for k,v in p['epb_electricity_kwh'].items()}
    elif mutation=='preheater':
        from test_penb_pv_storage import preheater
        body['physical']['preheater']=preheater(8760).model_dump(mode='json')
    elif mutation=='diagnostic_opening':
        from test_penb_pv_storage import diagnostic
        body['physical'].update(diagnostic())
    elif mutation=='mismatched_battery':body['physical']['battery']['charge_efficiency']=.9
    elif mutation=='zero_capacity':body['spec']['battery']['usable_capacity_kwh']=0.
    else:body['physical']['pv_net_production_kwh'][0]=True
    assert client.post('/api/penb/accounting/photovoltaic-battery',json=body).status_code==422


def test_HTTP_battery_book_does_not_invent_zero_output_loss_shares(client):
    from test_penb_battery_book import spec
    body=battery_book_request(pv=[1.]*8760,loads={'heating':[0.]*8760},other=[0.]*8760,
        specification=spec(battery=battery(self_discharge_fraction_per_hour=.01))).model_dump(mode='json')
    response=client.post('/api/penb/accounting/photovoltaic-battery',json=body)
    assert response.status_code==422
    assert 'náhradní alokace' in response.json()['detail']


@pytest.mark.parametrize('mutation',['approval','boolean_energy','negative_capacity','ambiguous_initial'])
def test_HTTP_rejects_fake_approval_and_inconsistent_operands(client,mutation):
    body=request([2.,0.],[0.,1.],battery=battery()).model_dump(mode='json')
    if mutation=='approval':body['statutory_accounting_accepted']=True
    elif mutation=='boolean_energy':body['pv_net_production_kwh'][0]=True
    elif mutation=='negative_capacity':body['battery']['usable_capacity_kwh']=-1.
    else:body['initial_battery_soc_kwh']=.3
    assert client.post('/api/penb/photovoltaic/storage-physics',json=body).status_code==422
