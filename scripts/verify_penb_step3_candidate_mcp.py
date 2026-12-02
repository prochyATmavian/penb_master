"""Read three candidate schemas through real MCP stdio and isolated HTTP.

This is a transport/schema test, not a deployment, calculation or PENB issue.
The HTTP allowlist has only three GET routes.  FastAPI's lifespan is never
entered, every SQLite connection is forbidden, and store.DATA is redirected
to a temporary directory.  No installed plugin source is changed or run.
"""
from __future__ import annotations

import argparse
import ast
import asyncio
from datetime import datetime, timezone
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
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
CALLS = {
    'get_penb_schema': '/api/penb/schema',
    'get_penb_working_schema': '/api/penb/assessment-schema',
    'get_penb_workflow_schema': '/api/penb/workflow-schema',
}
METHOD = 'CSN730331-1:2020-source-declared-seasonal-electric-H-TV-v1'
TIME_BASIS = 'EN15193-Eq10-operating-times-before-FD-FO-FC'
SOURCES = [
    'integrations/mcp_server.py', 'backend/app.py', 'backend/store.py',
    'backend/penb.py', 'backend/penb_assessment.py',
    'backend/penb_assessment_models.py', 'backend/penb_workflow.py',
    'backend/penb_assessment_calc.py', 'backend/penb_verification_scope.py',
    'backend/penb_heat_pump_seasonal.py',
    'backend/penb_seasonal_heat_pump_acceptance.py',
    'backend/penb_lighting.py', 'backend/penb_lighting_acceptance.py',
]


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha(path):
    return sha_bytes(path.read_bytes())


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False) + '\n', encoding='utf-8')
    if json.loads(path.read_text(encoding='utf-8')) != value:
        raise AssertionError('JSON readback differs: ' + str(path))


def source_manifest():
    names = SOURCES + [str(Path(__file__).relative_to(ROOT))]
    return {name: sha(ROOT/name) for name in names}


def tool_source(path):
    text = path.read_text(encoding='utf-8')
    tree = ast.parse(text)
    rows = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in CALLS:
            segment = ast.get_source_segment(text, node)
            # Docstrings are part of the exact source identity, not ignored.
            rows[node.name] = dict(sha256=sha_bytes(segment.encode()),
                                   line=node.lineno, source=segment)
    return rows


def installed_comparison(canonical_path):
    base = Path.home()/'.codex/plugins/cache/rebuild-local-dev/rebuild-assistant'
    requested = base/'0.8.96/server/mcp_server.py'
    rows = []
    # Only specific known bridge files are read. No configuration, credentials
    # or cache installation state is changed.
    for version in ['0.8.96', '0.8.97']:
        path = base/version/'server/mcp_server.py'
        row = dict(version=version, path=str(path), available=path.is_file())
        if path.is_file():
            candidate = tool_source(canonical_path)
            installed = tool_source(path)
            row.update(sha256=sha(path),
                       whole_source_equal_to_candidate=sha(path)==sha(canonical_path),
                       schema_tool_source_comparison={name: dict(
                           installed_sha256=installed.get(name, {}).get('sha256'),
                           candidate_sha256=candidate.get(name, {}).get('sha256'),
                           equal=installed.get(name, {}).get('sha256') == candidate.get(name, {}).get('sha256'))
                           for name in CALLS})
        rows.append(row)
    return dict(requested_version='0.8.96', requested_path=str(requested),
                requested_version_available=requested.is_file(), versions=rows,
                installed_bridge_executed=False, installation_performed=False,
                deployment_performed=False, cache_modified=False,
                meaning='Read-only source comparison; candidate transport does not certify the running or installed API/plugin.')


def field_ref(value):
    if '$ref' in value:
        return value['$ref']
    return next((row['$ref'] for row in value.get('anyOf', []) if '$ref' in row), None)


def test_schema_contract(payloads, check):
    general = payloads['get_penb_schema']
    working = payloads['get_penb_working_schema']
    workflow = payloads['get_penb_workflow_schema']
    configuration = working['configuration']
    definitions = configuration['$defs']
    properties = configuration['properties']
    check('working_and_workflow_configuration_identical', configuration == workflow['configuration'])
    check('generic_and_direct_workflow_identical', general['evidence_workflow'] == workflow)
    check('no_PENB_issuance_promoted_by_schema',
          working['can_issue'] is False and working['full_czech_penb_validated'] is False
          and workflow['can_issue'] is False)

    hp = general['seasonal_heat_pump_verification']
    advertised = working['seasonal_heat_pump']
    evidence = definitions['SeasonalHeatPumpEvidence']
    check('typed_HP_evidence_path', field_ref(properties['seasonal_heat_pump_evidence']) == '#/$defs/SeasonalHeatPumpEvidence')
    check('HP_configuration_and_result_paths', hp['configuration_path'] == 'seasonal_heat_pump_evidence'
          and hp['result_path'] == advertised['result_path'] == 'verification_scope.seasonal_heat_pump_acceptance'
          and advertised['evidence_path'] == 'seasonal_heat_pump_evidence')
    check('HP_evidence_schema_method', evidence['properties']['method']['const'] == METHOD)
    # The root evidence schema is repeated with a different ref scope in the
    # general tool, so compare its actual properties/required facts directly.
    for location, schema in [('generic', hp['evidence_schema']), ('working', advertised['evidence_schema'])]:
        check('HP_evidence_schema_matches_' + location,
              schema['properties'] == evidence['properties'] and schema['required'] == evidence['required'])
    required_hp = {'input_basis', 'heating_allocation', 'dhw_allocation', 'heating_profile',
                   'dhw_profile', 'heating', 'hot_water', 'heating_pump', 'dhw_pump'}
    check('HP_evidence_requires_separate_services_and_source_facts', required_hp <= set(evidence['required']))
    allocation = definitions['SeasonalSourceAllocation']
    check('HP_allocation_requires_coverage_and_operating_basis',
          {'source_basis', 'annual_coverage_basis', 'operating_conditions_basis', 'generator_id',
           'service', 'allocation_method', 'assigned_service_fraction'} <= set(allocation['required']))
    share = allocation['properties']['assigned_service_fraction']
    check('HP_selected_allocation_is_single_source_only', share['minimum'] == 1 and share['maximum'] == 1)
    for name in ['Generator', 'HeatingSource']:
        check('HP_seasonal_profile_typed_for_' + name,
              field_ref(definitions[name]['properties']['seasonal_heat_pump']) == '#/$defs/SeasonalHeatPump')
    check('HP_source_facts_are_not_approval', hp['source_facts_are_not_approval'] is True
          and advertised['input_preview_is_not_result_acceptance'] is True
          and advertised['actual_factors_never_inherited_by_reference'] is True)
    check('HP_evidence_has_no_client_acceptance_switch',
          not ({'approved', 'accepted', 'verified', 'can_issue'} & set(evidence['properties'])))

    lighting = general['lighting_project']
    project = definitions['ProjectLighting']
    check('lighting_project_path_is_nested_ZoneUse',
          lighting['configuration_path'] == 'zones.<zone_id>.lighting_hourly'
          and field_ref(definitions['ZoneUse']['properties']['lighting_hourly']) == '#/$defs/ProjectLighting')
    check('lighting_project_schema_matches_general',
          lighting['configuration_schema']['properties'] == project['properties'])
    check('actual_and_reference_daylight_inputs_separate',
          all(field_ref(project['properties'][name]) == '#/$defs/SuppliedDaylightFactors'
              for name in ['daylight_factors', 'reference_daylight_factors']))
    supplied = definitions['SuppliedDaylightFactors']
    hour = definitions['DaylightFactorHour']
    required_daylight = {'time_basis', 'operating_time_source_basis', 'purpose', 'source_basis',
                        'external_daylight_method', 'external_method_source_basis', 'control_point',
                        'control_source_basis', 'shading_source_basis', 'hours',
                        'climate_sha256', 'profile_sha256', 'calendar_sha256'}
    check('supplied_daylight_source_contract_required', required_daylight <= set(supplied['required']))
    check('explicit_pre_control_operating_time_basis', supplied['properties']['time_basis']['const'] == TIME_BASIS)
    check('daylight_supply_not_percent_D_or_FD', supplied['properties']['input_definition']['const']
          == 'daylight_portion_supply_factor_FDS_before_FDC_and_tD'
          and lighting['daylight_factor_percent_is_not_daylight_supply_factor'] is True)
    check('night_is_explicit_not_day_complement',
          {'daylight_time_fraction', 'night_time_fraction', 'daylight_supply_factor',
           'daylight_control_factor', 'required_illuminance_lx'} <= set(hour['required'])
          and 'default' not in hour['properties']['night_time_fraction'])
    check('source_series_calendar_is_full_8760', supplied['properties']['hours']['minItems'] == 8760
          and supplied['properties']['hours']['maxItems'] == 8760)
    point = definitions['DaylightControlPoint']
    check('control_reference_point_coordinates_are_typed',
          {'source_basis', 'source_point_id', 'point_role', 'coordinate_frame', 'x_m', 'y_m', 'height_m'}
          <= set(point['required']) and point['properties']['point_role']['const']
          == 'artificial_light_control_reference_point_on_workplane')
    check('external_daylight_geometry_validation_not_implied',
          lighting['imported_factor_transfer_is_not_external_daylight_geometry_validation'] is True)

    groups = workflow['fields_by_group']
    hp_owners = [group for group, fields in groups.items() if 'seasonal_heat_pump_evidence' in fields]
    zones_owners = [group for group, fields in groups.items() if 'zones' in fields]
    check('workflow_HP_evidence_owned_by_heating_only', hp_owners == ['heating'])
    check('workflow_lighting_nested_input_owned_by_zones', zones_owners == ['zones']
          and 'lighting_hourly' not in workflow['configuration_field_policy']['allowed_fields'])
    check('workflow_cannot_replace_evidence_with_approval',
          workflow['storage'] == 'record_penb_inputs.inputs[].value.calculation'
          and workflow['configuration_field_policy']['optional_fields_are_required'] is False)


async def run_stdio(api, output, check):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = dict(os.environ, REBUILD_API=api, REBUILD_WORKSPACE=str(ROOT),
               NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost',
               OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1',
               VECLIB_MAXIMUM_THREADS='1', PYTHONDONTWRITEBYTECODE='1')
    params = StdioServerParameters(command=str(ROOT/'.venv/bin/python'),
        args=[str(ROOT/'integrations/mcp_server.py')], cwd=ROOT, env=env)
    payloads = {}
    envelopes = {}
    with (output/'mcp-stderr.log').open('w', encoding='utf-8') as log:
        async with stdio_client(params, errlog=log) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                initialized = await session.initialize()
                dump(output/'mcp-initialize.json', initialized.model_dump(mode='json'))
                listed = await session.list_tools()
                dump(output/'mcp-tools-list.json', listed.model_dump(mode='json'))
                check('three_read_tools_advertised', set(CALLS) <= {t.name for t in listed.tools})
                for name in CALLS:
                    result = await session.call_tool(name, {})
                    check('successful_actual_stdio_call_' + name, not result.isError)
                    text = '\n'.join(row.text for row in result.content if row.type == 'text')
                    payload = json.loads(text)
                    check('stdio_schema_is_object_' + name, isinstance(payload, dict))
                    payloads[name] = payload
                    envelopes[name] = result.model_dump(mode='json')
    return payloads, envelopes


def execute(args, output):
    started = datetime.now(timezone.utc).isoformat()
    checks = []
    source_before = source_manifest()
    installed_before = installed_comparison(ROOT/'integrations/mcp_server.py')
    dump(output/'source-before.json', source_before)
    dump(output/'installed-source-comparison.json', installed_before)

    def check(name, passed, **facts):
        checks.append(dict(id=name, passed=bool(passed), **facts))
        dump(output/'checks.json', checks)
        if not passed:
            raise AssertionError(name)

    guard_attempts = []
    requests = []
    original_sqlite_connect = sqlite3.connect

    def forbidden_sqlite(*unused_args, **unused_kwargs):
        guard_attempts.append('sqlite3.connect')
        raise AssertionError('Transport schema test may not open any SQLite database')

    def forbidden(name):
        def fail(*unused_args, **unused_kwargs):
            guard_attempts.append(name)
            raise AssertionError('Forbidden execution in schema test: ' + name)
        return fail

    # Forbid SQLite even during backend import. Import reads source hashes but
    # must not initialize a saved project. This is a dedicated one-shot process.
    sqlite3.connect = forbidden_sqlite
    server = None
    thread = None
    client = None
    originals = []
    temporary_path = None
    try:
        with tempfile.TemporaryDirectory(prefix='penb-step3-schema-') as temporary:
            temporary_path = Path(temporary)
            from backend import store
            original_store_data = store.DATA
            store.DATA = temporary_path/'isolated-data'
            for name in ['connect', 'init', 'save', 'list_projects']:
                originals.append((store, name, getattr(store, name)))
                setattr(store, name, forbidden('store.'+name))
            from backend import app as backend_app
            from backend import penb_assessment_calc, penb_assessment, penb_hourly, epb_research
            for module, name in [(penb_assessment_calc, 'calculate'), (penb_assessment, 'worker'),
                                 (penb_hourly, 'calculate'), (epb_research, 'calculate')]:
                originals.append((module, name, getattr(module, name)))
                setattr(module, name, forbidden(module.__name__+'.'+name))
            from fastapi.testclient import TestClient
            # Deliberately NOT used as a context manager: Starlette runs
            # lifespan only on __enter__, which would initialize real jobs.
            client = TestClient(backend_app.app, base_url='http://127.0.0.1')

            class Handler(BaseHTTPRequestHandler):
                protocol_version = 'HTTP/1.1'

                def log_message(self, format, *values):
                    return

                def deny(self):
                    requests.append(dict(method=self.command, path=self.path,
                                         allowed=False, status=405))
                    self.send_response(405)
                    self.send_header('Content-Length', '0')
                    self.end_headers()

                do_POST = deny
                do_PUT = deny
                do_PATCH = deny
                do_DELETE = deny
                do_HEAD = deny
                do_OPTIONS = deny

                def do_GET(self):
                    parsed = urlsplit(self.path)
                    if parsed.path not in CALLS.values() or parsed.query or parsed.scheme or parsed.netloc:
                        self.deny()
                        return
                    response = client.get(parsed.path)
                    payload = response.content
                    requests.append(dict(method='GET', path=self.path, allowed=True,
                                         status=response.status_code,
                                         response_sha256=sha_bytes(payload), bytes=len(payload)))
                    self.send_response(response.status_code)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            server.daemon_threads = True
            thread = threading.Thread(target=server.serve_forever, name='penb-step3-schema-readonly', daemon=True)
            thread.start()
            api = 'http://127.0.0.1:' + str(server.server_port)
            payloads, envelopes = asyncio.run(run_stdio(api, output, check))
            test_schema_contract(payloads, check)
            check('HTTP_requests_exactly_three_expected_GETs',
                  [(r['method'], r['path']) for r in requests] == [('GET', p) for p in CALLS.values()]
                  and all(r['allowed'] and r['status'] == 200 for r in requests))
            check('no_DB_startup_worker_or_annual_solver_invoked', guard_attempts == [])
            check('no_files_written_to_isolated_store', not any(temporary_path.rglob('*')))
            check('loopback_only', server.server_address[0] == '127.0.0.1')
            for name, value in payloads.items():
                # Schema and raw envelopes contain no building or licensed
                # full-text data. Deterministic gzip keeps exact wire evidence.
                (output/(name+'.json.gz')).write_bytes(gzip.compress(canonical(value), mtime=0))
            (output/'mcp-call-envelopes.json.gz').write_bytes(gzip.compress(canonical(envelopes), mtime=0))
            dump(output/'http-requests.json', requests)
            source_after = source_manifest()
            dump(output/'source-after.json', source_after)
            check('frozen_candidate_sources_unchanged', source_before == source_after)
            installed_after = installed_comparison(ROOT/'integrations/mcp_server.py')
            check('installed_sources_not_changed', installed_before == installed_after)
            receipt = dict(
                status='PASS', started_utc=started,
                finished_utc=datetime.now(timezone.utc).isoformat(),
                scope='Candidate source transport: actual MCP stdio -> isolated loopback HTTP -> actual FastAPI GET schema routes',
                backend_lifespan_entered=False, production_API_contacted=False,
                sqlite_connections=0, project_reads=0, project_writes=0,
                POST_requests=0, annual_solver_executed=False,
                software_installed=False, deployment_performed=False,
                whole_building_PENB_validated=False, vendor_parity_claimed=False,
                methods_normatively_validated_by_this_transport_test=False,
                exact_calls=list(CALLS), HTTP_origin=api,
                checks=len(checks), failures=sum(not row['passed'] for row in checks),
                source_manifest=source_before, installed_source_comparison=installed_before,
                schema_payloads={name: dict(canonical_json_sha256=sha_bytes(canonical(payload)),
                    gzip_file=name+'.json.gz', gzip_sha256=sha(output/(name+'.json.gz')))
                    for name, payload in payloads.items()},
                guard_attempts=guard_attempts,
                limitation='Three stateless schema reads prove candidate bridge delivery and typed evidence ownership; no installed-runtime, calculation, whole-PENB or external-software agreement is inferred.')
            dump(output/'receipt.json', receipt)
            print(json.dumps(dict(status=receipt['status'], checks=receipt['checks'],
                                  receipt=str(output/'receipt.json'), sha256=sha(output/'receipt.json'))))
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        if client is not None:
            client.close()
        for module, name, original in reversed(originals):
            setattr(module, name, original)
        if 'store' in locals():
            store.DATA = original_store_data
        sqlite3.connect = original_sqlite_connect
        dump(output/'guard-attempts.json', guard_attempts)
        dump(output/'http-requests.json', requests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True,
                        help='New workspace output directory; existing evidence is never overwritten.')
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT not in output.parents:
        parser.error('--output must be inside the workspace')
    output.mkdir(parents=True, exist_ok=False)
    try:
        execute(args, output)
    except BaseException as exc:
        dump(output/'failure.json', dict(status='FAIL', error_type=type(exc).__name__,
                                        error=str(exc), traceback=traceback.format_exc()))
        raise


if __name__ == '__main__':
    main()
