"""Real typed HTTP boundary; component calls may not start DB or annual rooms."""
from copy import deepcopy
import asyncio
import hashlib
import json
import pytest
from fastapi.testclient import TestClient
from backend import store,epb_building,penb_hourly,penb_assessment_calc
from backend import penb_thermal_store15316 as core
from backend.app import app


def request(n=1,periodic=False):
    basis=dict(title='Synthetic thermal store API fixture',edition='2026',
        sha256='0'*64,locator='Explicit synthetic input; not building evidence')
    return dict(method=core.METHOD,source_basis=basis,availability_basis=basis,
        boundary_basis=basis,store=dict(source_basis=basis,volume_basis=basis,
            thermal_properties_basis=basis,loss_basis=basis,connection_basis=basis,
            method_selection_basis=basis,volume_l=100,density_kg_m3=1000,
            specific_heat_wh_kg_k=1.16,heat_loss_w_k=1,connection_factor=1,
            additional_connection_loss_w_k=0,connection_method='declared_aggregate',
            recoverable_fraction=.75,recoverable_basis=basis),
        heater=dict(source_basis=basis,control_basis=basis,thermal_power_kw=2,
            on_c=50,off_c=60),time_step_hours=1,cold_c=10,required_outlet_c=60,
        required_dhw_heat_kwh=[.1]*n,available_heater_heat_kwh=[0.]*n,
        ambient_c=[20.]*n,state_boundary=('periodic_temperature' if periodic
            else 'prescribed_initial_temperature'),
        initial_temperature_c=None if periodic else 60.)


@pytest.fixture
def client(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail('Standalone thermal store cannot use a project DB or annual room solver')
    for module,name in [(store,'connect'),(store,'init'),(store,'save'),(store,'get'),
            (store,'list_projects'),(epb_building,'calculate'),
            (penb_hourly,'calculate'),(penb_assessment_calc,'calculate')]:
        monkeypatch.setattr(module,name,forbidden)
    # No context-manager startup: app.lifespan initializes the project DB.
    return TestClient(app,base_url='http://127.0.0.1:8765')


@pytest.mark.parametrize('path',['/api/penb/schema','/api/penb/assessment-schema'])
def test_schema_exposes_same_bounded_current_method(client,path):
    contract=client.get(path).json()['thermal_storage']
    assert contract==core.contract()
    assert not contract['can_issue']
    assert contract['signed_loss_and_output_preserved']
    assert contract['requires_finer_profile_for_full_turnover']
    assert not contract['source_review']['whole_method_or_PENB_accepted']


def test_openapi_request_is_typed_and_not_a_project_mutation(client):
    schema=client.get('/openapi.json').json()
    route=schema['paths']['/api/penb/thermal-storage']['post']
    ref=route['requestBody']['content']['application/json']['schema']['$ref'].split('/')[-1]
    body=schema['components']['schemas'][ref]
    assert body['additionalProperties'] is False
    assert {'store','heater','required_dhw_heat_kwh','state_boundary'}<=body['properties'].keys()
    assert 'project_id' not in body['properties']


def test_HTTP_draw_heater_signed_loss_order_and_source_identity(client):
    body=request();body.update(required_dhw_heat_kwh=[1.],available_heater_heat_kwh=[1.],
        initial_temperature_c=50.,ambient_c=[10.])
    response=client.post('/api/penb/thermal-storage',json=body)
    assert response.status_code==200,response.text
    r=response.json();row=r['hourly'][0]
    assert row['dhw_output_kwh']==pytest.approx(.8)
    assert row['heater_input_heat_kwh']==1
    assert row['temperature_after_draw_c']<row['temperature_after_charge_c']
    assert row['temperature_end_c']<row['temperature_after_charge_c']
    assert row['recoverable_to_room_kwh']==pytest.approx(row['signed_loss_kwh']*.75)
    assert abs(row['balance_residual_kwh'])<1e-12
    assert r['source_review']['catalogue']=='522970'
    assert not r['electricity_input_or_PV_origin_inferred'] and not r['can_issue']


def test_HTTP_runs_actual8760_periodic_store_without_DB_or_room_solver(client):
    response=client.post('/api/penb/thermal-storage',json=request(8760,True))
    assert response.status_code==200,response.text[:500]
    r=response.json()
    assert len(r['hourly'])==8760 and r['state_solver']['map_evaluations']>2
    assert r['final_temperature_c']==pytest.approx(r['initial_temperature_c'],abs=1e-11)
    assert r['totals']['heater_input_heat_kwh']==0
    assert r['totals']['ambient_heat_gain_kwh']>0
    assert r['totals']['dhw_output_kwh']>0
    assert r['ambient_gain_is_not_PV'] and not r['electricity_input_or_PV_origin_inferred']
    assert not r['can_issue']


def test_HTTP_nonclosing_one_hour_thermostat_cycle_is_explicit422(client):
    # A repeated one-hour window cannot close this thermostat's multi-hour
    # cycle. Core must refuse it, not manufacture a free starting stock.
    body=request(1,True)
    body.update(required_dhw_heat_kwh=[0.],available_heater_heat_kwh=[2.])
    response=client.post('/api/penb/thermal-storage',json=body)
    assert response.status_code==422,response.text
    assert 'periodická teplotní hranice' in response.json()['detail']
    assert 'hourly' not in response.json()


def test_MCP_default_compact_preserves_flags_hash_and_explicit_full_result(client,monkeypatch):
    from integrations import mcp_server
    body=request(8760,True)
    response=client.post('/api/penb/thermal-storage',json=body)
    assert response.status_code==200,response.text[:500]
    result=response.json();calls=[]
    def capture(path,method='GET',body=None,**kwargs):
        calls.append((path,method,body));return result
    monkeypatch.setattr(mcp_server,'call',capture)
    compact=mcp_server.calculate_penb_thermal_storage(body)
    assert compact['response_mode']=='compact' and not compact['hourly_arrays_included']
    assert compact['complete_8760_hour_year'] and compact['supplied_period_hours']==8760
    assert compact['summary_is_not_cached_acceptance']
    digest=lambda value:hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
    assert compact['full_result_sha256']==digest(result)
    assert compact['input_sha256']==digest(result['input'])
    for key in ['totals','state_solver','source_review','implementation_sha256']:
        assert compact[key]==result[key]
    assert all(compact[key]==value for key,value in result.items() if type(value) is bool)
    assert 'input' not in compact and 'hourly' not in compact
    def no_big_lists(value):
        if isinstance(value,dict):
            for item in value.values():no_big_lists(item)
        elif isinstance(value,list):
            assert len(value)<8760
            for item in value:no_big_lists(item)
    no_big_lists(compact)
    assert len(json.dumps(compact).encode('utf-8'))<20000
    assert mcp_server.calculate_penb_thermal_storage(body,include_hourly=True) is result
    assert calls==[('/penb/thermal-storage','POST',body)]*2


def test_MCP_tool_declares_opt_in_full_technical_mode():
    from integrations import mcp_server
    tool=next(t for t in asyncio.run(mcp_server.mcp.list_tools())
        if t.name=='calculate_penb_thermal_storage')
    assert tool.inputSchema['properties']['include_hourly']==dict(default=False,title='Include Hourly',type='boolean')
    assert 'compact' in tool.description and 'include_hourly=True' in tool.description
    assert 'Pure local calculation' in tool.description


def test_MCP_short_profile_is_not_relabelled_as_annual(client,monkeypatch):
    from integrations import mcp_server
    body=request();result=client.post('/api/penb/thermal-storage',json=body).json()
    monkeypatch.setattr(mcp_server,'call',lambda *args,**kwargs:result)
    r=mcp_server.calculate_penb_thermal_storage(body)
    assert r['supplied_period_hours']==1 and not r['complete_8760_hour_year']


@pytest.mark.parametrize('mutation',['cp_J','cp_arbitrary','boolean_energy',
    'turnover_equal','turnover_excess','unstable_loss','missing_source',
    'negative_water','mismatched_clock','double_connections','factor_above5','fake_approval'])
def test_HTTP_rejects_units_scope_and_approval_errors(client,mutation):
    body=deepcopy(request())
    if mutation=='cp_J':body['store']['specific_heat_wh_kg_k']=4180
    elif mutation=='cp_arbitrary':body['store']['specific_heat_wh_kg_k']=1.163
    elif mutation=='boolean_energy':body['required_dhw_heat_kwh']=[True]
    elif mutation=='turnover_equal':
        body['required_outlet_c']=50;body['required_dhw_heat_kwh']=[4.64]
    elif mutation=='turnover_excess':body['required_dhw_heat_kwh']=[6]
    elif mutation=='unstable_loss':body['store']['heat_loss_w_k']=1000
    elif mutation=='missing_source':body.pop('availability_basis')
    elif mutation=='negative_water':body['initial_temperature_c']=-1
    elif mutation=='mismatched_clock':body['ambient_c']=[20,20]
    elif mutation=='double_connections':body['store']['additional_connection_loss_w_k']=1
    elif mutation=='factor_above5':body['store']['connection_factor']=6
    else:body['can_issue']=True
    assert client.post('/api/penb/thermal-storage',json=body).status_code==422
