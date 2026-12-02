"""Real packaged stdio MCP -> isolated loopback API -> retained calculation books.

The optional pair executes two native annual M2 calculations. It does not run
a project assessment, create a building, or replace whole-PENB acceptance.
"""
import argparse
import asyncio
import gzip
import hashlib
import json
import math
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
ARTIFACT = ROOT/'artifacts/penb-six-standards-2026-10-29'
OUTPUT = ARTIFACT/('integration-repeat-'+str(time.time_ns()))
CORRECTIONS = ROOT/'artifacts/penb-photo-corrections-2026-10-29'
LOCAL_COLD = ROOT/'artifacts/penb-local-cold-closure-2026-10-29'
EXPECTED_OPERATIONS = 26


def read(path):
    return json.loads(Path(path).read_text())


def write(name, value):
    path = OUTPUT/name
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if path.suffix == '.gz':
        path.write_bytes(gzip.compress(raw, mtime=0))
    else:
        path.write_bytes(raw)
    return dict(path=str(path.relative_to(ROOT)), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


async def main(paired, corrected_pages=False, local_cold=False, companion_annex=False):
    server = ROOT/'integrations/plugins/rebuild-assistant/server/mcp_server.py'
    env = dict(os.environ, REBUILD_API='http://127.0.0.1:8869',
        OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', VECLIB_MAXIMUM_THREADS='1')
    parameters = StdioServerParameters(command=str(ROOT/'.venv/bin/python'), args=[str(server)], env=env)
    results = []
    async with stdio_client(parameters) as (stream_in, stream_out):
        async with ClientSession(stream_in, stream_out, read_timeout_seconds=timedelta(seconds=180)) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert {'get_penb_extended_methods', 'calculate_penb_extended_method'} <= {t.name for t in tools.tools}

            async def invoke(name, arguments):
                answer = await session.call_tool(name, arguments)
                if answer.isError:
                    raise ValueError('MCP calculation failed: '+str(answer.content)[:300])
                # FastMCP serializes these dictionary results as JSON text as well
                # as a structured result. Read the actual returned transport data.
                texts = [c.text for c in answer.content if c.type == 'text']
                return json.loads(''.join(texts))

            contract = await invoke('get_penb_extended_methods', {})
            assert len(contract['operations']) == EXPECTED_OPERATIONS
            results.append(dict(operation='get_penb_extended_methods', artifact=write('contract.json.gz', contract)))
            cases = [
                ('periodic_construction', read(ARTIFACT/'vendor001/wall-request001.json')),
                ('economic_comparison', read(ARTIFACT/'economics-cold-store001/economics-comparison-request001.json')),
                ('cyclic_cooling_storage', read(ARTIFACT/'economics-cold-store001/cooling-storage-request001.json')),
            ]
            observations = read(ARTIFACT/'emission-local001/component-results001.json')['cases']
            operations = {'emission-period-Eq8':'emission_period',
                'corrected-local-ONOFF':'local_generator_onoff', 'water-stove-room-led':'local_stove'}
            cases += [(operations[r['id']], r['input']) for r in observations if r['id'] in operations]
            if corrected_pages:
                local_cases = read(CORRECTIONS/'local-source001/component-replay001.json')['cases']
                local_operations = {'raw-loss-corrections': 'local_generator_loss_factors',
                    'nonlinear-ONOFF': 'local_generator_derived_onoff',
                    'minimum-modulation-auxiliary-heat': 'local_generator_modulation_corrections',
                    'continuous-modulation': 'local_generator_modulating'}
                cases += [(local_operations[c['id']], c['request']) for c in local_cases
                    if c['id'] in local_operations]
                # Fuel-rating is independently exercised as a strict typed transport input.
                basis = read(CORRECTIONS/'local-source001/vendor-flat-predeclared001.json')['source_basis']
                cases += [('local_generator_fuel_rating', dict(
                    source_basis=basis, fuel_energy_basis='net_calorific_value',
                    quantity_unit='m3', measured_quantity_per_hour=1.5,
                    net_calorific_value_kwh_per_quantity=10.))]
                cold_ops = {'cw': 'cooling_storage_state_trajectory',
                    'ice': 'cooling_storage_state_trajectory', 'pcm0': 'cooling_storage_state_trajectory',
                    'pcm-interpreted': 'cooling_storage_state_trajectory',
                    'product': 'cooling_storage_product', 'losses': 'cooling_storage_interval_losses',
                    'pump': 'cooling_storage_pump'}
                cases += [(op, read(CORRECTIONS/f'cold-storage001/{name}-request001.json'))
                    for name, op in cold_ops.items()]
            if local_cold:
                local_cases = read(LOCAL_COLD/'local001/component-replay001.json')['cases']
                cases += [('local_generator_interval', c['request']) for c in local_cases]
                cases += [('cooling_storage_dispatch', read(LOCAL_COLD/f'cold001/{name}-cycle-request001.json'))
                    for name in ('cw', 'ice', 'pcm0', 'pcm')]
            if companion_annex:
                companion_cases = read(LOCAL_COLD/'local002/component-replay001.json')['cases']
                assert companion_cases, 'No companion-annex component input was supplied.'
                cases += [('local_generator_interval', c['request']) for c in companion_cases]
            for operation, payload in cases:
                value = await invoke('calculate_penb_extended_method', dict(operation=operation, payload=payload))
                book_id = str(len(results)).zfill(2)+'-'+operation
                saved_output = write(book_id+'-response.json.gz', value)
                assert not value.get('can_issue', False)
                if corrected_pages or local_cold or companion_annex:
                    # A transport check against the same frozen implementation is
                    # not an independent mathematical or vendor oracle.
                    from backend.penb_extended_methods import calculate as direct
                    assert value == direct(dict(operation=operation, payload=payload))
                if operation == 'economic_comparison':
                    assert value['global_cost_saving'] == 3000. and value['discounted_payback_first_whole_year'] == 4
                if operation == 'local_stove':
                    assert math.isclose(value['fuel_input_kwh'], 6.25, abs_tol=1e-12, rel_tol=0)
                    assert math.isclose(value['available_water_heat_kwh'], 3., abs_tol=1e-12, rel_tol=0)
                results.append(dict(operation=operation, input=write(book_id+'-request.json.gz', payload),
                    output=saved_output))
            paired_result = None
            if paired:
                preparation = read(ARTIFACT/'emission-local001/M2-pair-prepared001.json')
                payload = preparation['original_request_without_physical']
                p = ARTIFACT/'emission-local001/M2-original-physical-input001.json.gz'
                payload['physical'] = json.loads(gzip.decompress(p.read_bytes()))
                value = await invoke('calculate_penb_extended_method',
                    dict(operation='emission_hourly_m2_pair', payload=payload))
                expected = dict(original=20.*100/13*8.760, adjusted=21.3*100/13*8.760,
                    emission_input=21.7*100/13*8.760)
                actual = dict(original=value['thermal_results']['original']['annual_heating_need_kwh'],
                    adjusted=value['thermal_results']['adjusted']['annual_heating_need_kwh'],
                    emission_input=value['emission']['totals']['required_emission_input_kwh'])
                assert all(abs(actual[k]-expected[k]) <= 1e-7 for k in expected)
                assert value['source_receipt']['native_M2_calls'] == 2
                assert value['source_receipt']['only_heating_setpoints_changed']
                assert all(len(r['hourly']) == 8760 for r in value['thermal_results'].values())
                assert not value['whole_PENB_accepted'] and not value['can_issue']
                paired_result = dict(analytical_circuit_expected=expected, actual=actual,
                    tolerance_kwh=1e-7, source_receipt=value['source_receipt'],
                    input=write('M2-pair-request.json.gz', payload), output=write('M2-pair-response.json.gz', value),
                    actual_native_hourly_output_books_retained=True)
    receipt = dict(schema='rebuild.six-source-packaged-MCP-integration/v1',
        server_sha256=hashlib.sha256(server.read_bytes()).hexdigest(),
        isolated_API='http://127.0.0.1:8869', project_store_or_originals_mutated=False,
        isolated_api_source_sha256=hashlib.sha256((ROOT/'scripts/penb_six_methods_test_api.py').read_bytes()).hexdigest(),
        component_operations=results, paired_M2=paired_result,
        corrected_pages_transport=corrected_pages,
        local_cold_transport=local_cold,
        companion_annex_transport=companion_annex,
        direct_comparison_is_transport_only=True,
        actual_M2_calls=2 if paired else 0, passed=True,
        method_components_are_not_complete_PENB_acceptance=True, can_issue=False)
    write('receipt001.json', receipt)
    print(json.dumps(dict(passed=True, output=str(OUTPUT.relative_to(ROOT)), component_operations=len(cases), actual_M2_calls=receipt['actual_M2_calls'],
        retained_native_hourly_books=bool(paired_result), whole_PENB_accepted=False)))


def run_isolated(paired, corrected_pages=False, local_cold=False, companion_annex=False):
    global OUTPUT
    if corrected_pages:
        OUTPUT = CORRECTIONS/('integration-repeat-'+str(time.time_ns()))
    if local_cold or companion_annex:
        OUTPUT = LOCAL_COLD/('transport-'+str(time.time_ns()))
    # Never reuse, stop, or modify an unrelated listener on the test port.
    with socket.socket() as probe:
        if probe.connect_ex(('127.0.0.1', 8869)) == 0:
            raise RuntimeError('Port8869 is in use; no existing server was changed.')
    env = dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1',
        MKL_NUM_THREADS='1', VECLIB_MAXIMUM_THREADS='1')
    OUTPUT.mkdir(parents=True)
    with (OUTPUT/'isolated-api.log').open('ab') as log:
        child = subprocess.Popen([str(ROOT/'.venv/bin/python'), '-m', 'uvicorn',
            'scripts.penb_six_methods_test_api:app', '--host', '127.0.0.1',
            '--port', '8869', '--no-access-log'], cwd=ROOT, env=env,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    try:
        for _ in range(100):
            if child.poll() is not None:
                raise RuntimeError('Isolated API exited; inspect its log.')
            try:
                with urllib.request.urlopen('http://127.0.0.1:8869/api/penb/extended-methods', timeout=1) as r:
                    assert len(json.load(r)['operations']) == EXPECTED_OPERATIONS
                break
            except OSError:
                time.sleep(.05)
        else:
            raise RuntimeError('Isolated API did not become ready.')
        asyncio.run(main(paired, corrected_pages, local_cold, companion_annex))
    finally:
        child.terminate()
        child.wait(timeout=10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--paired-m2', action='store_true')
    parser.add_argument('--corrected-pages', action='store_true')
    parser.add_argument('--local-cold', action='store_true')
    parser.add_argument('--companion-annex', action='store_true')
    args = parser.parse_args()
    run_isolated(args.paired_m2, args.corrected_pages, args.local_cold, args.companion_annex)
