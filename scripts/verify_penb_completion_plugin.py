"""Verify the installed local plugin and numerical airflow through real MCP.

Only a synthetic input is created; no project document is written.
"""
import asyncio,gzip,hashlib,json,sys
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-completion-3-9'
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from test_penb_directed_airflow import case as airflow_case
from test_penb_foreign_methods import geometry,water_distribution,weather
from test_epb_building import BASIS
from test_penb_distribution import circuit
from test_penb_ground import basement
from backend.penb_current_validation import report_html


async def verify(plugin):
    manifest=json.loads((plugin/'plugin.json').read_text())
    assert manifest['version']=='0.8.30'
    source=ROOT/'integrations/mcp_server.py'
    assert source.read_bytes()==(plugin/'server/mcp_server.py').read_bytes()
    fixture=OUT/'synthetic-directed-airflow.json.gz'
    case=airflow_case();case.partition_coupling='annex_d_iterated'
    fixture.write_bytes(gzip.compress(case.model_dump_json().encode(),mtime=0))
    heating=circuit().model_dump(mode='json')
    heating['pump'].update(design_flow_m3_h=1.2,design_pressure_kpa=30,design_electric_kw=None,
        eei_estimation=dict(method='EN15316-3:2017-wet-rotor-EEI',source_basis=BASIS,energy_efficiency_index=.2))
    calls=[('calculate_penb_heating_distribution',dict(case=dict(circuit=heating,emitter_input_kwh=1,zone_air_c={'z':20}))),
        ('calculate_penb_ground_basement',dict(case=basement().model_dump(mode='json'))),('get_penb_schema',{}),
        ('calculate_penb_pipe_transmittance',dict(case=geometry().model_dump(mode='json'))),
        ('calculate_penb_dhw_distribution',dict(case=dict(distribution=water_distribution().model_dump(mode='json'),downstream_heat_kwh=1,zone_air_c={'z':20}))),
        ('calculate_penb_solar_weather',dict(case=weather())),
        ('get_penb_working_schema',{}),('get_penb_workflow_schema',{}),
        ('calculate_penb_construction_capacity',dict(case=dict(method='iso52016_b14',source_basis=BASIS,mass_class='D',capacity_class='medium'))),
        ('calculate_epb_research_building',dict(case_file=str(fixture.resolve()),include_hourly=False)),
        ('run_penb_reference_tests',{}),('get_penb_compliance_register',{}),('get_penb_enex_status',{})]
    receipts=[]
    params=StdioServerParameters(command='python3',args=[str(plugin/'scripts/launch_mcp.py')],cwd=str(plugin))
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as client:
            await client.initialize();catalogue=await client.list_tools()
            for name,arguments in calls:
                answer=await client.call_tool(name,arguments)
                assert not answer.isError,answer
                value=json.loads('\n'.join(c.text for c in answer.content if c.type=='text'))
                receipts.append(dict(tool=name,arguments=arguments,result=value))
    by_tool={r['tool']:r['result'] for r in receipts}
    assert len(catalogue.tools)==151
    assert abs(by_tool['calculate_penb_heating_distribution']['pump_calculation']['hydraulic_power_w']-10)<1e-10
    assert by_tool['calculate_penb_ground_basement']['monthly_periodic_available']
    assert abs(by_tool['calculate_penb_pipe_transmittance']['linear_transmittance_w_mk']-.1986339938932166)<1e-12
    assert abs(by_tool['calculate_penb_dhw_distribution']['generator_required_kwh']-1.1411096)<1e-12
    assert by_tool['calculate_penb_solar_weather']['epsilon_coefficient']==1.014
    config=by_tool['get_penb_working_schema']['configuration']
    assert 'dhw_distribution' in config['properties']
    assert 'ground_basements' in config['properties'] and 'element_shading' in config['properties']
    assert 'annex_d_iterated' in config['properties']['zone_coupling']['enum']
    assert 'directed_airflow' in config['properties'] and 'boiler' in config['$defs']['Source']['properties']
    assert by_tool['calculate_penb_construction_capacity']['capacity_j_m2k']==110000
    building=by_tool['calculate_epb_research_building']
    assert abs(building['annual_heating_need_kwh']-4555.2)<1e-7
    assert building['coupling_audit']['method']=='annex_d_iterated'
    assert building['monthly_zone_balance']['maximum_hourly_balance_error_w']<1e-5
    assert building['directed_airflow_audit']['maximum_volume_balance_error_m3_h']==0
    report=by_tool['run_penb_reference_tests'];suite=report['hourly_verification_suite']
    hand=report['international_method_checks']
    assert hand['checks']==15 and hand['passed_checks']==15
    assert hand['independently_published_acceptance_cases']==0
    assert report['public_precision_review']['simultaneous_rounding_feasible']
    assert report['public_precision_review']['strict_mismatches_preserved']
    assert report['validation_policy']=='current_editions_only' and not report['historical_drafts_executed']
    assert suite['executed_cases']==6 and suite['summary']['comparisons']==340
    assert not suite['all_cases_accepted'] and not suite['can_issue']
    assert suite['input_transcription_source']['source_text_authorized_review_pending'] is False
    assert not by_tool['get_penb_compliance_register']['can_generate_unsigned_penb']
    payload=dict(installed_plugin=str(plugin),version=manifest['version'],tools=len(catalogue.tools),actual_calls=len(receipts),
        transport_and_component_execution_verified=True,project_mutated=False,full_czech_penb_validated=False,receipts=receipts)
    (OUT/'plugin-execution.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    (OUT/'reference-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    (OUT/'reference-report.html').write_text(report_html(report))
    print(json.dumps({k:v for k,v in payload.items() if k!='receipts'},ensure_ascii=False))


if __name__=='__main__':asyncio.run(verify(Path(sys.argv[1]).resolve()))
