"""Execute new registered PENB tools through the installed local plugin.

This checks the transport and real computations, not complete PENB acceptance.
Contains only public reference data / synthetic law arithmetic, never house
files. Expected source values stay outside the production calculation call.
"""
import argparse
import asyncio
import gzip
import json
from pathlib import Path

from rebuild_operation import execute

ROOT = Path(__file__).resolve().parents[1]


async def verify(plugin,output=None):
    p = ROOT / 'validation/penb/epb-2026/BEST600-hourly-input.json.gz'
    case = json.loads(gzip.decompress(p.read_bytes()))
    boiler=json.loads((ROOT/'validation/penb/boiler-2013/components.json').read_text())['input']
    distribution=json.loads((ROOT/'validation/penb/distribution-2014/components.json').read_text())['input']
    envelope = dict(purpose='classification', requirement_regime='existing_or_changed',
        norm_basis=dict(title='Synthetic law-arithmetic test, not norm-table content',
            edition='2025 arithmetic fixture', sha256='a' * 64, locator='Synthetic input values'),
        norm_catalogue_number='520674', design_outdoor_c=-15,
        vertical_window_area_m2=20, vertical_facade_area_m2=100, window_un20_w_m2k=1.5,
        elements=[dict(id='wall', area_m2=80, un20_w_m2k=.30, boundary='outdoors', reduction_b=1, design_indoor_c=20),
            dict(id='window', area_m2=20, un20_w_m2k=1.5, boundary='outdoors', reduction_b=1, design_indoor_c=20)])
    primary = dict(purpose='classification', requirement_regime='existing_or_changed',
        zones=[dict(id='a', residential=True, reference_area_m2=100, reference_heating_need_kwh=3500),
            dict(id='b', residential=False, reference_area_m2=50, reference_heating_need_kwh=4500)],
        reference_delivered_by_end_use_kwh=dict(heating=1000, lighting=100))
    calls = [('get_penb_compliance_register', {}), ('get_penb_normative_capabilities', {}),
        ('calculate_penb_hourly_zone', dict(case=case, include_hourly=False)),
        ('calculate_penb_reference_envelope', dict(case=envelope)),
        ('calculate_penb_reference_primary', dict(case=primary)),
        ('calculate_penb_alternative',dict(case=dict(id='synthetic-alternative',system='heat_pump',technically_feasible=False,technical_basis=envelope['norm_basis']))),
        ('calculate_penb_ground_slab',dict(case=dict(method='ISO-13370:2017-slab-no-edge-insulation',source_basis=envelope['norm_basis'],
            area_m2=100,exposed_perimeter_m=40,wall_thickness_m=.4,floor_resistance_m2k_w=4,
            ground_conductivity_w_mk=2,ground_volumetric_capacity_j_m3k=2e6,interior_surface_resistance_m2k_w=.17,
            exterior_surface_resistance_m2k_w=.04,perimeter_bridge_w_mk=.05,internal_mean_c=20,
            internal_amplitude_k=0,external_mean_c=10,external_amplitude_k=10,minimum_temperature_month=1))),
        ('calculate_penb_ground_basement',dict(case=dict(method='ISO-13370:2017-basement',source_basis=envelope['norm_basis'],
            operation='heated',area_m2=100,exposed_perimeter_m=40,wall_thickness_m=.4,basement_depth_m=2,
            floor_resistance_m2k_w=4,wall_resistance_m2k_w=1,ground_conductivity_w_mk=2,ground_volumetric_capacity_j_m3k=2e6,
            interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
            wall_interior_surface_resistance_m2k_w=.13,wall_exterior_surface_resistance_m2k_w=.04,
            perimeter_bridge_w_mk=0,internal_mean_c=20,internal_amplitude_k=0,external_mean_c=10,
            external_amplitude_k=10,minimum_temperature_month=1))),
        ('calculate_penb_solar_perez',dict(case=dict(method='ISO-52010:2017-Perez-component',source_basis=envelope['norm_basis'],
            epsilon_coefficient=1.104,latitude_deg=50,longitude_deg=15,utc_offset_hours=1,day_of_year=[172],hour_ending=[13],
            diffuse_horizontal_w_m2=[100],direct_normal_w_m2=[400],ground_reflectivity=.2,planes={'S':dict(azimuth_deg=180,tilt_deg=90)}))),
        ('calculate_penb_heating_circuit',dict(case=dict(method='EN-15316-1:2017-operating-conditions',source_basis=envelope['norm_basis'],
            control='constant_flow',energy_input_kwh=4,available_hours=1,internal_c=20,nominal_power_kw=8,
            nominal_emitter_air_delta_k=15,nominal_water_delta_k=5,emitter_exponent=1.1,
            water_capacity_kwh_m3k=1.16,mixing_valve=False,mixing_delta_k=2))),
        ('calculate_penb_boiler',dict(case=boiler)),
        ('calculate_penb_heating_distribution',dict(case=distribution)),
        ('calculate_penb_ground_allocation',dict(case=dict(method='ISO-13370:2017-slab-annex-E',source_basis=envelope['norm_basis'],
            slab=dict(method='ISO-13370:2017-slab-no-edge-insulation',source_basis=envelope['norm_basis'],area_m2=100,
                exposed_perimeter_m=40,wall_thickness_m=.4,floor_resistance_m2k_w=4,ground_conductivity_w_mk=2,
                ground_volumetric_capacity_j_m3k=2e6,interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
                perimeter_bridge_w_mk=0,internal_mean_c=20,internal_amplitude_k=0,external_mean_c=10,external_amplitude_k=10,minimum_temperature_month=1),
            rooms={'edge':dict(area_m2=60,region='perimeter'),'centre':dict(area_m2=40,region='central')}))),
        ('select_penb_reference_value',dict(case=dict(element='ceiling',adjacent='unheated_attic_uninsulated_roof',source_basis=envelope['norm_basis']))),
        ('calculate_penb_construction_capacity',dict(case=dict(method='iso52016_b14',source_basis=envelope['norm_basis'],mass_class='I',capacity_class='heavy'))),
        ('get_penb_enex_status',{}),('run_penb_reference_tests', {})]
    receipts = []
    for tool, args in calls:
        receipts.append(await execute(plugin, tool, args))
    by_name = {x['tool']: x['result'] for x in receipts}
    assert not by_name['get_penb_compliance_register']['can_generate_unsigned_penb']
    assert not by_name['calculate_penb_hourly_zone']['can_issue']
    assert abs(by_name['calculate_penb_hourly_zone']['annual_heating_need_kwh'] - 5384.667145430414) < .0001
    assert abs(by_name['calculate_penb_reference_envelope']['mean_u_reference_w_m2k'] - .392) < 1e-12
    assert by_name['calculate_penb_reference_primary']['nonrenewable_primary_reference_kwh'] == 847
    assert not by_name['run_penb_reference_tests']['full_czech_penb_validated']
    assert by_name['calculate_penb_alternative']['status']=='technically_infeasible'
    assert by_name['calculate_penb_ground_slab']['reviewed_clause_scope']
    basement=by_name['calculate_penb_ground_basement']
    assert basement['monthly_periodic_available'] and not basement['can_issue']
    assert basement['basement_floor_u_w_m2k']<by_name['calculate_penb_ground_slab']['u_ground_w_m2k']
    assert by_name['run_penb_reference_tests']['original_410_checks']['passed']==407
    assert by_name['run_penb_reference_tests']['original_410_checks']['unexplained_failed']==0
    assert by_name['calculate_penb_solar_perez']['epsilon_coefficient']==1.104
    assert not by_name['calculate_penb_solar_perez']['can_issue']
    assert by_name['select_penb_reference_value']['required_un20_w_m2k']==.30
    assert by_name['select_penb_reference_value']['recommended_u_w_m2k']==.20
    assert not by_name['select_penb_reference_value']['can_issue']
    assert by_name['calculate_penb_construction_capacity']['nodal_capacity_j_m2k']==[0,0,0,0,175000]
    assert not by_name['get_penb_enex_status']['can_submit']
    circuit=by_name['calculate_penb_heating_circuit']
    assert abs(circuit['distribution_supply_c']-circuit['distribution_return_c']-2.5)<1e-12
    assert circuit['maximum_energy_balance_error_kwh']<1e-12 and not circuit['can_issue']
    assert by_name['run_penb_reference_tests']['heating_circuit_comparison']['mismatching_intervals']==13
    assert by_name['run_penb_reference_tests']['heating_circuit_comparison']['unexplained_differences']==0
    assert by_name['run_penb_reference_tests']['heating_circuit_comparison']['source_iteration_replay']['matching_intervals']==2850
    assert by_name['run_penb_reference_tests']['basement_wall_comparison']['published_precision_matches']==7
    assert by_name['run_penb_reference_tests']['boiler_component_comparison']['matching_quantities']==6
    assert by_name['run_penb_reference_tests']['distribution_component_comparison']['matching_quantities']==10
    dist=by_name['calculate_penb_heating_distribution']
    assert abs(dist['pipe_loss_kwh']-.54375)<1e-12 and dist['maximum_balance_error_kwh']<1e-10
    assert not dist['can_issue'] and not dist['final_en15316_3_validated']
    assert by_name['run_penb_reference_tests']['iso52016_climate_suite']['source_issue_audit']['official_corrigendum'] is False
    boiler_result=by_name['calculate_penb_boiler']
    assert boiler_result['maximum_balance_error_kwh']<1e-8 and not boiler_result['can_issue']
    assert abs(boiler_result['full_loss_kw']-7.649451728842723)<1e-9
    allocated=by_name['calculate_penb_ground_allocation']
    assert allocated['maximum_monthly_flow_balance_error_w']<1e-10 and not allocated['can_issue']
    assert all(m['external_periodic_flow_w']==0 for m in allocated['rooms']['centre']['monthly'])
    assert by_name['run_penb_reference_tests']['iso52016_climate_suite']['executed_cases']==6
    assert not by_name['run_penb_reference_tests']['iso52016_climate_suite']['full_normative_suite_validated']
    out = Path(output) if output else ROOT / 'artifacts/penb-national/plugin-0.8.24-execution.json'
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(dict(installed_plugin=str(Path(plugin).resolve()),
        transport_and_component_execution_verified=True, complete_czech_penb=False,
        can_issue=False, mutated_project=False, receipts=receipts), ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(dict(receipt=str(out), operations=len(receipts),
        reference_summary=by_name['run_penb_reference_tests']['summary'],
        transport_verified=True, full_penb=False, mutated_project=False)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--plugin', required=True)
    parser.add_argument('--output')
    args=parser.parse_args()
    asyncio.run(verify(args.plugin,args.output))
