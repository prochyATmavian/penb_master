"""Exercise the packaged local MCP transport, without editing any project."""
import asyncio
import hashlib
import json
import math
import sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from check_local_plugin import PLUGIN, validate_package


async def verify():
    package = validate_package()
    description = 'Analytical symmetric equal-temperature two-path leak problem'
    basis = dict(title=description, edition='2026-10-21',
                 locator='Synthetic analytical component check, not normative acceptance',
                 sha256=hashlib.sha256(description.encode()).hexdigest())
    request = dict(envelope=dict(method='EN16798-7:2017-explicit-envelope-leaks',
        source_basis=basis, n50_air_changes_h=1.2, air_volume_m3=100,
        exponent=.67, other_pressure_dependent_paths_absent_confirmed=True,
        paths=[dict(id='windward', fraction=.5, height_m=0, wind_pressure_coefficient=.5),
               dict(id='leeward', fraction=.5, height_m=0, wind_pressure_coefficient=-.5)]),
        hours=[dict(outdoor_c=20, indoor_c=20, site_wind_m_s=2,
                    other_supply_reference_m3_h=0, other_extract_reference_m3_h=0)])
    light=dict(parameters=dict(source_basis=basis,specific_power_w_m2_lx=.032,
        light_source_factor=1.7,maintenance_factor=1,constant_illuminance_factor=1,
        occupancy_control_factor=1,occupancy_dependency='standard_piecewise',
        daylight_method='explicit_indoor_lux_shortfall',controls_standby_power_w=0,emergency_charging_power_w=0),
        floor_area_m2=90,lighting_heat_fraction=.8,required_lux_includes_usage_and_area_factor_confirmed=True,
        hours=[dict(required_illuminance_lx=75,absence_factor=0,indoor_daylight_lx=25)])
    params = StdioServerParameters(command=str(ROOT / '.venv/bin/python'),
        args=[str(PLUGIN / 'scripts/launch_mcp.py')], cwd=str(PLUGIN))
    receipts = []
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            catalogue = await client.list_tools()
            tools = {t.name: t for t in catalogue.tools}
            assert 'Annex D' in tools['calculate_penb_ground_slab'].description
            assert 'calculate_penb_pressure_airflow' in tools
            for name, args in [('get_penb_schema', {}),
                               ('calculate_penb_pressure_airflow', dict(case=request)),
                               ('calculate_penb_lighting_hourly', dict(case=light))]:
                answer = await client.call_tool(name, args)
                assert not answer.isError, answer
                parsed = json.loads('\n'.join(c.text for c in answer.content if c.type == 'text'))
                receipts.append(dict(tool=name, result=parsed))
    schema, airflow, light_result = [r['result'] for r in receipts]
    assert 'pressure_airflow_component' in schema
    assert 'lighting_component' in schema
    assert 'monthly_external_temperatures_c' in schema['normative_ground_slab']['properties']
    row = airflow['hourly'][0]
    # Closed form uses symmetry, independent of the implementation's root solver.
    expected = (1.2 * 100 / 50**.67) / 2 * 1.204**.67
    assert math.isclose(row['infiltration_m3_h'], expected, rel_tol=1e-12)
    assert abs(row['reference_pressure_pa']) < 1e-10
    assert row['mass_balance_error_kg_h'] < 1e-10
    assert not airflow['can_issue'] and not airflow['thermal_feedback_integrated']
    assert math.isclose(light_result['hourly'][0]['total_wh'],195.84,rel_tol=1e-12)
    assert math.isclose(light_result['hourly'][0]['internal_heat_wh'],156.672,rel_tol=1e-12)
    record = dict(package=package, version=json.loads((PLUGIN/'plugin.json').read_text())['version'],
        verified_source_path=str(PLUGIN), installed_host_metadata_refreshed=False,
        actual_mcp_calls=len(receipts), tools_discovered=len(tools),
        annex_d_tool_description_current=True, pressure_request=request,
        pressure_result=airflow, analytical_infiltration_m3_h=expected,
        lighting_result=light_result,
        project_mutated=False, complete_penb_accepted=False)
    out = ROOT/'artifacts/penb-energie-lt-live-2026-10-21/plugin-package-execution.json'
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({k:v for k,v in record.items() if k not in ('pressure_request','pressure_result','lighting_result')}, ensure_ascii=False))


if __name__ == '__main__':
    asyncio.run(verify())
