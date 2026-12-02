"""Exercise candidate step4 stateless MCP calculations over isolated HTTP.

Canonical MCP stdio talks to a fresh loopback-only allowlisted HTTP bridge,
which invokes actual FastAPI routes through TestClient without its lifespan.
Every SQLite connection and project-store operation is forbidden. No installed
plugin, production API, annual thermal solver or native application is used.
"""
from __future__ import annotations

import argparse
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import traceback
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
GETS = {
    'get_penb_schema': '/api/penb/schema',
    'get_penb_working_schema': '/api/penb/assessment-schema',
    'get_penb_workflow_schema': '/api/penb/workflow-schema',
}
POSTS = {
    'calculate_penb_pv_storage_physics': '/api/penb/photovoltaic/storage-physics',
    'calculate_penb_pv_grid_export': '/api/penb/accounting/photovoltaic-grid-export',
    'calculate_penb_pv_battery_subsystem': '/api/penb/accounting/photovoltaic-battery',
}
SOURCES = [
    'integrations/mcp_server.py', 'backend/app.py', 'backend/store.py',
    'backend/penb.py', 'backend/penb_assessment.py',
    'backend/penb_assessment_models.py', 'backend/penb_workflow.py',
    'backend/penb_pv_storage.py', 'backend/penb_pv_export.py',
    'backend/penb_pv_export_project.py', 'backend/penb_pv_accounting.py',
    'backend/penb_battery_book.py', 'backend/penb_battery_project.py',
    'backend/penb_protocol_acceptance.py',
]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False)+'\n', encoding='utf-8')
    assert json.loads(path.read_text(encoding='utf-8')) == value


def manifest():
    return {name: sha((ROOT/name).read_bytes())
            for name in SOURCES+[str(Path(__file__).relative_to(ROOT))]}


def fixture_inputs():
    # Exact operands from the authored test fixtures, not copied predictions.
    basis = dict(title='Authored step4 isolated transport source operands',
                 edition='2026-10-28', sha256='d'*64,
                 locator='Synthetic two-hour physical battery and one-hour grid case; no building authenticity claim')
    battery = dict(source_basis=basis, capacity_basis=basis, power_basis=basis,
        efficiencies_basis=basis, standing_loss_basis=basis,
        auxiliary_boundary_basis=basis, rated_capacity_kwh=1., usable_capacity_kwh=1.,
        charge_power_kw=2., discharge_power_kw=2.,
        power_limit_definition='source_declared_ac_limits',
        charge_efficiency=.8, discharge_efficiency=.5,
        self_discharge_fraction_per_hour=0.,
        conversion_boundary='ac_bus_to_stored_energy_and_back_to_ac_bus',
        external_auxiliary_ownership='already_embedded_in_served_end_use_loads')
    storage = dict(method='source-declared-hourly-PV-only-storage-physics-v1',
        source_basis=basis, dispatch_control_basis=basis,
        interval_definition='one_hour_interval_energy_kwh',
        dispatch_order='direct_EPB_then_nonEPB_battery_remaining_EPB_then_nonEPB_PV_surplus_battery_then_DHW',
        pv_net_production_kwh=[2.,0.], epb_electricity_kwh={'heating':[0.,1.]},
        non_epb_electricity_kwh=[0.,0.], dhw_useful_demand_kwh=[0.,0.],
        state_boundary='periodic_lowest_fixed_point', battery=battery)
    export = dict(method='CZ264-2024-hourly-PV-grid-export-only-benefit',
        assessment_role='actual', benefit_selection='claim_actual_grid_export_only',
        physical=dict(method='CZ264-2024-hourly-PV-no-export-benefit',
            source_basis=basis, pv_net_production_kwh=[10.],
            epb_electricity_kwh={'heating':[1.]}, non_epb_electricity_kwh=[2.]),
        evidence=dict(source_basis=basis, grid_connection_basis=basis,
            production_location='on_assessed_building',
            producer_allocation='only_assessed_building', connection='surplus_to_public_grid',
            surplus_handling='all_unconsumed_net_AC_production_exported_to_grid',
            non_epb_local_benefit='not_claimed'))
    physical_year=deepcopy(storage)
    physical_year.update(pv_net_production_kwh=[2.,0.]*4380,
        epb_electricity_kwh={'heating':[0.,.25]*4380},
        non_epb_electricity_kwh=[0.,.75]*4380,dhw_useful_demand_kwh=[0.]*8760)
    method='PV-only-battery-source-declared-annual-AC-output-shared-input-v1'
    specification=dict(method=method,source_basis=basis,battery=deepcopy(battery),
        dispatch_control_basis=basis,dispatch_order=physical_year['dispatch_order'],
        loss_allocation_basis=basis,
        allocation_method='source_declared_annual_AC_output_proportional_shared_input',
        loss_destination='outside_conditioned_system_no_recoverable_room_heat',
        export_benefit='not_claimed')
    book=dict(method=method,spec=specification,physical=physical_year)
    return storage, export, book


def schema_checks(payloads, check):
    general = payloads['get_penb_schema']
    working = payloads['get_penb_working_schema']
    workflow = payloads['get_penb_workflow_schema']
    for key in ['photovoltaic_storage_physics','photovoltaic_grid_export','photovoltaic_battery_subsystem']:
        check('same_component_contract_in_both_schemas_'+key, general[key] == working[key])
        request = general[key]['request']
        check('schema_rejects_extra_input_'+key, request.get('additionalProperties') is False)
        check('schema_no_client_approval_switch_'+key,
              not ({'approved','verified','accepted','can_issue'} & set(request['properties'])))
        check('schema_does_not_issue_PENB_'+key, general[key]['can_issue'] is False)
    storage = general['photovoltaic_storage_physics']
    check('storage_physics_explicitly_not_statutory_method',
          storage['statutory_storage_weighting_and_export_acceptance'] is False)
    check('storage_input_requires_source_and_clock',
          {'source_basis','dispatch_control_basis','interval_definition','state_boundary',
           'pv_net_production_kwh','epb_electricity_kwh','non_epb_electricity_kwh',
           'dhw_useful_demand_kwh'} <= set(storage['request']['required']))
    export = general['photovoltaic_grid_export']
    check('export_is_explicit_no_storage_selected_route',
          export['PV_storage_supported'] is False and export['other_onsite_non_EPB_use_benefit'] is False)
    check('export_typed_project_field', export['building_configuration_field']=='pv.grid_export_evidence'
          and export['workflow_group']=='renewables')
    fields = workflow['fields_by_group']['renewables']
    check('workflow_owns_PV_configuration', 'pv' in fields)
    check('working_workflow_configuration_roundtrip', working['configuration']==workflow['configuration'])
    book=general['photovoltaic_battery_subsystem']
    check('battery_project_source_field_and_group',book['building_configuration_field']=='pv.battery_subsystem'
          and book['workflow_group']=='renewables')
    check('battery_contract_keeps_engineering_and_physical_boundaries',
          book['source_defined_port_model_is_not_prescribed_CSN_SOC_equation'] is True
          and book['physical_ports_are_not_allocated_service_inputs'] is True
          and book['production_must_not_be_derived_from_allocated_book'] is True)
    check('battery_contract_rejects_unreviewed_preheat_export',book['preheater_and_export_benefit_supported'] is False)
    check('battery_spec_requires_sources_and_loss_ownership',
          {'source_basis','battery','dispatch_control_basis','dispatch_order','loss_allocation_basis',
           'allocation_method','loss_destination','export_benefit'} <= set(book['spec']['required']))
    check('battery_request_requires_spec_and_physical_inputs',
          {'method','spec','physical'} <= set(book['request']['required']))
    pv=working['configuration']['$defs']['Photovoltaic']['properties']
    check('working_model_exposes_opt_in_battery_subsystem', 'battery_subsystem' in pv)


async def stdio_calls(api, output, check):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = dict(os.environ, REBUILD_API=api, REBUILD_WORKSPACE=str(ROOT),
        NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
        OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1',
        VECLIB_MAXIMUM_THREADS='1', PYTHONDONTWRITEBYTECODE='1')
    params = StdioServerParameters(command=str(ROOT/'.venv/bin/python'),
        args=[str(ROOT/'integrations/mcp_server.py')], cwd=ROOT, env=env)
    schemas, envelopes, calculations = {}, {}, {}
    storage, export, book = fixture_inputs()
    dump(output/'input-operands.json',dict(storage=storage, grid_export=export,
        battery_year=dict(request_canonical_sha256=sha(canonical(book)),intervals=8760,
            factored_source_operands=dict(PV_repeat=[2.,0.],heating_repeat=[0.,.25],
                nonEPB_repeat=[0.,.75],repeat_count=4380,DHW_all_zero=True,
                spec=book['spec']),large_input_expanded_only_in_memory=True)))
    with (output/'mcp-stderr.log').open('w',encoding='utf-8') as log:
        async with stdio_client(params,errlog=log) as (reader,writer):
            async with ClientSession(reader,writer) as session:
                init = await session.initialize()
                dump(output/'mcp-initialize.json',init.model_dump(mode='json'))
                listed = await session.list_tools()
                dump(output/'mcp-tools-list.json',listed.model_dump(mode='json'))
                check('six_candidate_tools_advertised',
                      set(GETS)|set(POSTS) <= {tool.name for tool in listed.tools})
                battery_tool=next(tool for tool in listed.tools if tool.name=='calculate_penb_pv_battery_subsystem')
                check('battery_tool_defaults_to_compact_boolean_opt_in',
                      battery_tool.inputSchema['properties']['include_hourly']['type']=='boolean'
                      and battery_tool.inputSchema['properties']['include_hourly']['default'] is False
                      and 'include_hourly' not in battery_tool.inputSchema.get('required',[]))
                for name in GETS:
                    result = await session.call_tool(name,{})
                    check('actual_stdio_schema_success_'+name,not result.isError)
                    payload=json.loads('\n'.join(row.text for row in result.content if row.type=='text'))
                    schemas[name]=payload;envelopes[name]=result.model_dump(mode='json')
                for name,case in [('calculate_penb_pv_storage_physics',storage),
                                  ('calculate_penb_pv_grid_export',export),
                                  ('calculate_penb_pv_battery_subsystem',book)]:
                    result=await session.call_tool(name,{'case':case})
                    check('actual_stdio_calculation_success_'+name,not result.isError)
                    wire='\n'.join(row.text for row in result.content if row.type=='text')
                    payload=json.loads(wire)
                    if name=='calculate_penb_pv_battery_subsystem':
                        compact=payload
                        calculations[name+'_compact']=compact
                        envelopes[name+'_compact']=result.model_dump(mode='json')
                        default_wire_bytes=len(wire.encode())
                        check('battery_default_response_is_compact',compact['response_mode']=='compact'
                              and compact['hourly_arrays_included'] is False)
                        check('battery_default_response_bounded_below_50KB',default_wire_bytes<50000)
                        def has_annual_array(value):
                            if isinstance(value,list):
                                return len(value)>=8760 or any(has_annual_array(v) for v in value)
                            return isinstance(value,dict) and any(has_annual_array(v) for v in value.values())
                        check('battery_default_has_no_8760_arrays_or_input_echo',not has_annual_array(compact)
                              and not ({'input','physical','hourly','series','allocated_carrier_end_uses_kwh',
                                        'terminal_carrier_end_uses_kwh'} & set(compact)))
                        result=await session.call_tool(name,{'case':case,'include_hourly':True})
                        check('battery_explicit_include_hourly_returns_full_success',not result.isError)
                        wire='\n'.join(row.text for row in result.content if row.type=='text')
                        payload=json.loads(wire)
                        check('battery_compact_full_result_canonical_SHA_matches',
                              compact['full_result_sha256']==sha(canonical(payload)))
                        for field in ['annual','monthly','terminal_annual','allocation_weights',
                                      'annual_battery_input_by_slot_kwh','annual_battery_output_by_slot_kwh',
                                      'annual_battery_loss_by_slot_kwh','annual_charge_input_kwh',
                                      'annual_terminal_battery_output_kwh','annual_battery_loss_kwh',
                                      'annual_charge_minus_output_minus_loss_residual_kwh',
                                      'source_review','input_sha256','implementation_sha256']:
                            check('battery_compact_preserves_'+field,compact[field]==payload[field])
                        check('battery_compact_preserves_every_original_safety_boolean',
                              all(compact.get(k)==v for k,v in payload.items() if type(v) is bool))
                        check('battery_compact_source_spec_has_no_replaced_facts',compact['source_operands']==payload['input']['spec'])
                        check('battery_compact_nonEPB_annual_inputs_exact',compact['non_epb_annual_input_book']==
                              {k:math.fsum(v) for k,v in payload['non_epb_input_book'].items()})
                        check('battery_compact_preserves_physical_boundary_and_hashes',
                              all(v==payload['physical'][k] for k,v in compact['physical_boundary'].items()))
                        check('battery_compact_summary_is_not_cached_acceptance',compact['summary_is_not_cached_acceptance'] is True)
                        previous=json.loads(gzip.decompress((output.parent/'run004/mcp-call-envelopes.json.gz').read_bytes()))
                        prior_hash=previous[name]['text_sha256']
                        check('battery_explicit_full_preserves_prior_verified_21MB_wire_hash',sha(wire.encode())==prior_hash)
                        envelopes[name]=dict(isError=result.isError,text_sha256=sha(wire.encode()),
                            text_bytes=len(wire.encode()),full8760_result_parsed_not_dumped=True,
                            default_compact_wire_bytes=default_wire_bytes,
                            default_compact_wire_sha256=sha(canonical(compact)),
                            summary=battery_summary(payload))
                    else:envelopes[name]=result.model_dump(mode='json')
                    calculations[name]=payload
                bad=[]
                altered=deepcopy(storage);altered['approved']=True
                bad.append(('storage_extra_approval','calculate_penb_pv_storage_physics',altered))
                altered=deepcopy(storage);altered['pv_net_production_kwh'][0]=True
                bad.append(('storage_boolean_energy','calculate_penb_pv_storage_physics',altered))
                altered=deepcopy(export);altered['evidence']['verified']=True
                bad.append(('export_extra_approval','calculate_penb_pv_grid_export',altered))
                altered=deepcopy(export);altered['physical']['pv_net_production_kwh'][0]=True
                bad.append(('export_boolean_energy','calculate_penb_pv_grid_export',altered))
                altered=deepcopy(book);altered['spec']['approved']=True
                bad.append(('battery_extra_approval','calculate_penb_pv_battery_subsystem',altered))
                altered=deepcopy(book);altered['physical']['pv_net_production_kwh'][0]=True
                bad.append(('battery_boolean_energy','calculate_penb_pv_battery_subsystem',altered))
                altered=deepcopy(book)
                for key in ['pv_net_production_kwh','non_epb_electricity_kwh','dhw_useful_demand_kwh']:
                    altered['physical'][key]=altered['physical'][key][:2]
                altered['physical']['epb_electricity_kwh']['heating']=altered['physical']['epb_electricity_kwh']['heating'][:2]
                bad.append(('battery_short_period','calculate_penb_pv_battery_subsystem',altered))
                for label,name,case in bad:
                    result=await session.call_tool(name,{'case':case})
                    envelopes[label]=result.model_dump(mode='json')
                    check('invalid_input_returns_MCP_isError_'+label,result.isError is True)
                    message='\n'.join(row.text for row in result.content if row.type=='text')
                    check('invalid_input_preserves_HTTP422_'+label,'HTTP 422' in message)
    return schemas,calculations,envelopes


def battery_summary(result):
    return {key:result[key] for key in ['method','intervals','annual','terminal_annual',
        'allocation_weights','annual_battery_input_by_slot_kwh','annual_battery_output_by_slot_kwh',
        'annual_battery_loss_by_slot_kwh','annual_charge_input_kwh','annual_terminal_battery_output_kwh',
        'annual_battery_loss_kwh','annual_charge_minus_output_minus_loss_residual_kwh',
        'assigned_input_is_not_same_hour_PV_generation_or_actual_charge',
        'loss_allocation_is_source_declared_engineering_convention','CSN_battery_SOC_equation_claimed',
        'non_EPB_battery_input_excluded_from_EPBindices','conditioned_loss_heat_recovery_performed',
        'preheater_method_accepted','optional_export_benefit_applied','export_credit_kwh',
        'production_unchanged','documentary_authenticity_or_full_PENB_accepted','can_issue',
        'input_sha256','implementation_sha256']}


def calculation_checks(results,check):
    storage=results['calculate_penb_pv_storage_physics']
    a,b=storage['hourly']
    near=lambda a,b: math.isclose(a,b,rel_tol=64*sys.float_info.epsilon,
                                 abs_tol=64*sys.float_info.epsilon)
    for key,wanted in [('battery_charge_ac_kwh',1.25),('battery_charge_loss_kwh',.25),
                       ('grid_export_kwh',.75)]:
        check('wire_storage_first_hour_'+key,near(a[key],wanted))
    for key,wanted in [('battery_discharge_ac_kwh',.5),('battery_discharge_loss_kwh',.5),
                       ('grid_epb_kwh',.5)]:
        check('wire_storage_second_hour_'+key,near(b[key],wanted))
    check('wire_storage_cyclic_stock_zero',storage['initial_battery_soc_kwh']==storage['final_battery_soc_kwh']==0.)
    check('wire_storage_does_not_approve_statutory_accounting',storage['statutory_accounting_accepted'] is False
          and storage['normative_state_boundary_accepted'] is False
          and storage['electrical_storage_loss_allocation_to_statutory_services_accepted'] is False)
    check('wire_storage_not_annual_or_whole_PENB',storage['intervals']==2
          and storage['annual_physical_totals'] is None and storage['whole_PENB_accepted'] is False
          and storage['can_issue'] is False)
    export=results['calculate_penb_pv_grid_export']
    for key,wanted in [('pv_epb_kwh',1.),('pv_non_epb_kwh',2.),('assessment_export_kwh',9.),
                       ('grid_export_kwh',7.),('grid_export_benefit_kwh',14.7),
                       ('nonrenewable_primary_kwh',-14.7)]:
        check('wire_export_scalar_'+key,near(export['series'][key][0],wanted))
    check('wire_export_keeps_nonEPB_benefit_waived',export['onsite_non_epb_optional_benefit_claimed'] is False)
    check('wire_export_current_selected_factor',export['source_review']['factors']['substituted_grid_step_B']==2.1
          and export['source_review']['k_exp_represents_selected_flow_not_national_default'] is True)
    check('wire_export_keeps_delivered_book',export['period_totals']['delivered_kwh']==1.
          and export['delivered_energy_unchanged_by_optional_export_benefit'] is True)
    check('wire_export_not_annual_or_whole_PENB',export['intervals']==1 and export['annual'] is None
          and export['whole_PENB_accepted'] is False and export['can_issue'] is False
          and export['building_source_authenticity_or_whole_method_acceptance'] is False)
    book=results['calculate_penb_pv_battery_subsystem']
    for key,wanted in [('annual_charge_input_kwh',5475.),('annual_terminal_battery_output_kwh',2190.),
                       ('annual_battery_loss_kwh',3285.)]:
        check('wire_8760_battery_book_'+key,near(book[key],wanted))
    # A subtraction of large annual operands has an operand-scaled rounding
    # bound, not a tiny absolute bound based only on its near-zero residual.
    # This is binary64 transport consistency, never a normative/vendor tolerance.
    C,D,L=(book[key] for key in ['annual_charge_input_kwh',
        'annual_terminal_battery_output_kwh','annual_battery_loss_kwh'])
    cancellation_budget=64*sys.float_info.epsilon*max(1.,abs(C)+abs(D)+abs(L))
    check('wire_battery_closed_annual_stock_operand_scaled_roundoff',
          abs(book['annual_charge_minus_output_minus_loss_residual_kwh'])<=cancellation_budget)
    check('wire_battery_weights_include_nonEPB',book['allocation_weights']=={'heating':.5,'non_epb':.5})
    check('wire_battery_annual_input_loss_book',near(book['annual']['delivered_kwh'],2737.5)
          and near(book['annual']['nonrenewable_primary_kwh'],0.)
          and near(book['annual_battery_loss_by_slot_kwh']['heating'],1642.5)
          and near(book['annual_battery_loss_by_slot_kwh']['non_epb'],1642.5))
    check('wire_battery_keeps_generation_separate',book['physical']['series']['pv_net_production_kwh']==[2.,0.]*4380
          and book['assigned_input_is_not_same_hour_PV_generation_or_actual_charge'] is True
          and book['production_unchanged'] is True)
    check('wire_battery_is_source_declared_not_CSN_SOC_or_full_PENB',book['intervals']==8760
          and book['loss_allocation_is_source_declared_engineering_convention'] is True
          and book['CSN_battery_SOC_equation_claimed'] is False
          and book['documentary_authenticity_or_full_PENB_accepted'] is False and book['can_issue'] is False)
    check('wire_battery_no_export_preheat_or_heat_recovery',book['optional_export_benefit_applied'] is False
          and book['export_credit_kwh']==0. and book['preheater_method_accepted'] is False
          and book['conditioned_loss_heat_recovery_performed'] is False)


def execute(output):
    started=datetime.now(timezone.utc).isoformat()
    checks=[];guard_attempts=[];requests=[];originals=[]
    before=manifest();dump(output/'source-before.json',before)
    def check(name,passed):
        checks.append(dict(id=name,passed=bool(passed)));dump(output/'checks.json',checks)
        if not passed:raise AssertionError(name)
    def forbidden(name):
        def fail(*args,**kwargs):
            guard_attempts.append(name)
            raise AssertionError('Forbidden execution in isolated transport: '+name)
        return fail
    original_connect=sqlite3.connect
    sqlite3.connect=forbidden('sqlite3.connect')
    server=thread=client=None
    try:
        with tempfile.TemporaryDirectory(prefix='penb-step4-transport-') as temporary:
            temporary=Path(temporary)
            from backend import store
            original_data=store.DATA;store.DATA=temporary/'isolated-data'
            for name in ['connect','init','save','list_projects']:
                originals.append((store,name,getattr(store,name)))
                setattr(store,name,forbidden('store.'+name))
            from backend import app as backend_app
            from backend import penb_assessment_calc,penb_assessment,penb_hourly,epb_research
            for module,name in [(penb_assessment_calc,'calculate'),(penb_assessment,'worker'),
                                (penb_hourly,'calculate'),(epb_research,'calculate')]:
                originals.append((module,name,getattr(module,name)))
                setattr(module,name,forbidden(module.__name__+'.'+name))
            from fastapi.testclient import TestClient
            # No context manager: the actual FastAPI lifespan is not entered.
            client=TestClient(backend_app.app,base_url='http://127.0.0.1')
            class Handler(BaseHTTPRequestHandler):
                protocol_version='HTTP/1.1'
                def log_message(self,*args):pass
                def deny(self):
                    requests.append(dict(method=self.command,path=self.path,allowed=False,status=405))
                    self.send_response(405);self.send_header('Content-Length','0');self.end_headers()
                do_PUT=do_PATCH=do_DELETE=do_HEAD=do_OPTIONS=deny
                def dispatch(self):
                    parsed=urlsplit(self.path)
                    allowed=GETS.values() if self.command=='GET' else POSTS.values()
                    if parsed.path not in allowed or parsed.query or parsed.scheme or parsed.netloc:
                        self.deny();return
                    if self.command=='POST':
                        length=int(self.headers.get('Content-Length','0'))
                        if not 0<length<2000000:self.deny();return
                        raw=self.rfile.read(length);body=json.loads(raw)
                        response=client.post(parsed.path,json=body)
                    else:raw=b'';response=client.get(parsed.path)
                    payload=response.content
                    requests.append(dict(method=self.command,path=self.path,allowed=True,
                        status=response.status_code,request_sha256=sha(raw),
                        response_sha256=sha(payload),response_bytes=len(payload)))
                    self.send_response(response.status_code)
                    self.send_header('Content-Type','application/json')
                    self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
                do_GET=do_POST=dispatch
            server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.daemon_threads=True
            thread=threading.Thread(target=server.serve_forever,name='penb-step4-isolated-http',daemon=True)
            thread.start();api='http://127.0.0.1:'+str(server.server_port)
            schemas,calculations,envelopes=asyncio.run(stdio_calls(api,output,check))
            dump(output/'battery-8760-result-summary.json',
                 battery_summary(calculations['calculate_penb_pv_battery_subsystem']))
            schema_checks(schemas,check);calculation_checks(calculations,check)
            check('exactly_three_schema_GETs_and_eleven_calculation_POSTs',len(requests)==14
                  and sum(r['method']=='GET' for r in requests)==3
                  and sum(r['method']=='POST' for r in requests)==11)
            check('only_allowlisted_requests',all(r['allowed'] for r in requests))
            check('expected_HTTP_statuses_200_and_rejected422',
                  [r['status'] for r in requests]==[200]*7+[422]*7)
            check('no_DB_startup_worker_or_annual_solver_executed',guard_attempts==[])
            check('no_project_data_files_written',not any(temporary.rglob('*')))
            check('HTTP_origin_is_fresh_loopback_not_production',server.server_address[0]=='127.0.0.1'
                  and server.server_port!=8765)
            for name,value in [*schemas.items(),*calculations.items()]:
                if name=='calculate_penb_pv_battery_subsystem':
                    dump(output/'battery-8760-result-summary.json',battery_summary(value))
                    continue
                if name=='calculate_penb_pv_battery_subsystem_compact':
                    dump(output/'battery-8760-compact-response.json',value)
                    continue
                (output/(name+'.json.gz')).write_bytes(gzip.compress(canonical(value),mtime=0))
            (output/'mcp-call-envelopes.json.gz').write_bytes(gzip.compress(canonical(envelopes),mtime=0))
            after=manifest();dump(output/'source-after.json',after)
            check('candidate_bridge_API_models_and_helpers_unchanged',before==after)
            receipt=dict(status='PASS',started_utc=started,finished_utc=datetime.now(timezone.utc).isoformat(),
                scope='Canonical candidate MCP stdio -> fresh loopback HTTP -> actual stateless FastAPI schemas and component calculations',
                HTTP_origin=api,checks=len(checks),failures=sum(not c['passed'] for c in checks),
                exact_GET_calls=list(GETS),exact_POST_calls=list(POSTS),
                backend_lifespan_entered=False,production_API_contacted=False,
                SQLite_connections=0,project_reads=0,project_writes=0,
                annual_thermal_solver_executed=False,native_apps_used=False,
                battery_8760_accounting_executed=True,battery_large_result_parsed_not_dumped=True,
                battery_MCP_default_is_compact_with_complete_result_hash=True,
                battery_explicit_full_mode_unchanged=True,
                battery_annual_stock_residual_budget='64*binary64_epsilon*max(1,abs(C)+abs(D)+abs(L)); cancellation/serialization consistency only, not normative or vendor tolerance',
                installed_plugin_executed=False,software_installed=False,deployment_performed=False,
                whole_building_PENB_validated=False,vendor_parity_claimed=False,
                methods_normatively_validated_by_this_transport=False,
                source_manifest=before,guard_attempts=guard_attempts,
                limitation='Only candidate transport, schema preservation, exact small input/result semantics and rejected inputs; physical storage remains explicitly nonstatutory and whole-PENB acceptance remains false.')
            dump(output/'receipt.json',receipt)
            print(json.dumps(dict(status='PASS',checks=len(checks),receipt=str(output/'receipt.json'),
                                  sha256=sha((output/'receipt.json').read_bytes()))))
    finally:
        if server is not None:server.shutdown();server.server_close()
        if thread is not None:thread.join(timeout=5)
        if client is not None:client.close()
        for module,name,original in reversed(originals):setattr(module,name,original)
        if 'store' in locals():store.DATA=original_data
        sqlite3.connect=original_connect
        dump(output/'guard-attempts.json',guard_attempts)
        dump(output/'http-requests.json',requests)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();output=args.output.resolve()
    if ROOT not in output.parents:parser.error('--output must be inside the workspace')
    output.mkdir(parents=True,exist_ok=False)
    try:execute(output)
    except BaseException as error:
        dump(output/'failure.json',dict(status='FAIL',error_type=type(error).__name__,
             error=str(error),traceback=traceback.format_exc()))
        raise


if __name__=='__main__':main()
