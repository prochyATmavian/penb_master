"""Actual MCP dispatch through the real HTTP ASGI API, without a live project."""
import asyncio
import importlib.util
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend import penb_extended_methods as methods
from test_penb_construction_boundaries import BASIS,gap,ventilation
from test_penb_opening_transmittance import opening
from test_penb_construction_preparation import request
from test_penb_opening_record import metadata
from test_penb_thermal_bridge_inventory import inventory
from test_penb_bridge_coupling import request as bridge_coupling_request
from test_penb_ahu_duct16798 import request as duct_request
from test_penb_ahu_recirculation import request as recirculation_request
from test_penb_duct_leakage_flow import request as leaky_flow_request
from test_penb_duct_pressure import request as duct_pressure_request
from test_penb_leaky_duct_states import request as duct_states_request
from test_penb_leaky_duct_water import request as duct_water_request
from test_penb_unit_treatment import request as unit_treatment_request


@pytest.fixture
def bridge(monkeypatch,tmp_path):
    from backend import store
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-construction-mcp')
    path=Path(__file__).resolve().parents[1]/'integrations/mcp_server.py'
    spec=importlib.util.spec_from_file_location('construction_mcp_bridge',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        def http(path,method='GET',body=None,**kwargs):
            response=client.request(method,'/api'+path,json=body)
            response.raise_for_status();return response.json()
        monkeypatch.setattr(module,'call',http)
        yield module


def unpack(reply):
    # FastMCP returns (content, structuredContent) for an annotated dict tool.
    if isinstance(reply,tuple):return reply[1]
    if isinstance(reply,dict):return reply
    return json.loads(next(r.text for r in reply if r.type=='text'))


def test_fixed_operation_schemas_match_actual_API_and_MCP_dispatch(bridge):
    tools=asyncio.run(bridge.mcp.list_tools())
    schema=next(r for r in tools if r.name=='calculate_penb_extended_method').inputSchema
    choices=schema['properties']['operation']['enum']
    assert set(choices)==set(methods.OPERATIONS)
    inventory=unpack(asyncio.run(bridge.mcp.call_tool('get_penb_extended_methods',{})))
    assert set(inventory['operations'])==set(choices)


def test_current_functional_ledger_is_available_through_the_real_MCP_and_API(bridge):
    result=unpack(asyncio.run(bridge.mcp.call_tool('get_penb_functional_inventory',{})))
    assert result['retained_area_count']==23 and result['remaining_functions']
    assert not result['can_begin_full_flow_test_campaign'] and not result['can_issue']


@pytest.mark.parametrize('operation,payload',[
    ('construction_surface_iso6946',dict(method='ISO6946-table7',source_basis=BASIS,side='internal',heat_flow='horizontal')),
    ('construction_air_gap_iso6946',gap()),
    ('construction_ventilated_assembly_iso6946',ventilation(1000)),
    ('opening_transmittance_iso10077',opening()),
    ('construction_prepare_input',request()),
    ('opening_calculation_record_iso10077',dict(calculation=opening(),metadata=metadata(opening()))),
    ('thermal_bridge_inventory',inventory()),
    ('thermal_bridge_prepare_input',inventory()),
    ('thermal_bridge_boundary_couplings',bridge_coupling_request()),
    ('tight_supply_duct',duct_request()),
    ('tight_AHU_recirculation',recirculation_request()),
    ('detailed_duct_leakage_flow',leaky_flow_request()),
    ('detailed_duct_pressure',duct_pressure_request()),
    ('adiabatic_leaky_duct_state',duct_states_request()),
    ('leaky_duct_room_water',duct_water_request()),
    ('central_unit_treatment',unit_treatment_request()),
    ('opening_shutter_declared_resistance',dict(method='ISO10077-declared-additional-shutter-resistance',
        source_basis=BASIS,opening_u_w_m2k=1.1,additional_resistance_m2k_w=.15,resistance_basis=BASIS,
        closed_time_fraction=.5,operating_fraction_basis=BASIS)),
])
def test_real_tool_dispatch_equals_pure_typed_result(bridge,operation,payload):
    arguments=dict(operation=operation,payload=payload)
    reply=unpack(asyncio.run(bridge.mcp.call_tool('calculate_penb_extended_method',arguments)))
    assert reply==methods.calculate(arguments)
    assert reply['can_issue'] is False


def test_real_MCP_native_pressure_preparation_consumes_its_own_8760_flow_recipes(bridge):
    from test_penb_duct_native import annual_flow_request
    reply=unpack(asyncio.run(bridge.mcp.call_tool('calculate_penb_extended_method',
        dict(operation='native_duct_pressure_prepare',payload=annual_flow_request()))))
    assert reply['bound_by_zone']['Z3']['actual_room_supply_reference_m3_h']==pytest.approx([1.,.5]*4380)
    assert reply['bound_by_zone']['Z2']['actual_room_extract_reference_m3_h']==pytest.approx([24.,12.]*4380)
    assert not reply['actual_AHU_water_coils_and_fans_calculated']and not reply['can_issue']


def test_unknown_or_executable_name_is_rejected_by_mcp_before_http(bridge,monkeypatch):
    def forbidden(*args,**kwargs):pytest.fail('Unknown operation reached HTTP')
    monkeypatch.setattr(bridge,'call',forbidden)
    with pytest.raises(Exception,match='operation|literal|validation'):
        asyncio.run(bridge.mcp.call_tool('calculate_penb_extended_method',dict(operation='exec',payload={})))
