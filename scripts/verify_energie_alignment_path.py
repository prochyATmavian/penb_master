"""Synthetic combined route through the new source-backed input alternatives.

This is implementation/replay QA, not an Energie whole-building acceptance.
Run against a frozen engine directory to prevent concurrent edits from being
mistaken for a reproducible calculation. No user projects are read or changed.
"""
import argparse,json,sys,shutil,hashlib,subprocess
from pathlib import Path


def verify(engine,out):
    sys.path[:0]=[str(engine),str(engine/'tests')]
    from backend import store,penb_workflow,penb_assessment as a
    from backend.models import demo_document
    from backend.penb_assessment_models import PreviewRequest,RunRequest
    from backend.penb_project_adapter import room_volume
    from backend import penb_climate
    from test_penb_workflow import supplied,replace
    from test_penb_ground import slab
    from test_epb_building import BASIS
    from scripts.package_penb_runtime import package
    out.mkdir(exist_ok=False,parents=True);store.DATA=out/'data';store.init()
    draft=demo_document('synthetic-combined-alignment');draft.rooms=draft.rooms[:1]
    draft.name='SYNTHETIC: tlak, kapacita, okrajová izolace, prosklení a palivo'
    draft=store.save(draft)
    doc=supplied(draft,address='SYNTHETIC integration fixture; no real property')
    volume=room_volume(doc,doc.rooms[0]);area=42.
    def zone(row):
        use=row['value']['calculation']['zones']['living'];use['infiltration_air_changes']=0
        use['lighting_heat_fraction']=.65
        use['lighting_hourly']=dict(daylight_basis=BASIS,unshaded_daylight_factor_percent=1,
            shading_multiplier=1,absence_method='profile_occupancy',parameters=dict(source_basis=BASIS,
            specific_power_w_m2_lx=.032,light_source_factor=.86,maintenance_factor=.8,
            constant_illuminance_factor=1,occupancy_control_factor=.8,occupancy_dependency='standard_piecewise',
            daylight_method='explicit_indoor_lux_shortfall',controls_standby_power_w=0,emergency_charging_power_w=0))
        use['internal_capacity']=dict(source_basis=BASIS,method='declared_aggregate_internal',
            capacity_j_m2k=165000,separately_modelled_internal_mass_excluded=True)
        use['pressure_infiltration']=dict(wind_speed_multiplier=.8,wind_basis=BASIS,
            balanced_background_flows_only_confirmed=True,
            envelope=dict(method='EN16798-7:2017-explicit-envelope-leaks',source_basis=BASIS,
                n50_air_changes_h=.6,air_volume_m3=volume,exponent=.667,
                other_pressure_dependent_paths_absent_confirmed=True,
                paths=[dict(id='wind-low',fraction=.25,height_m=.5,wind_pressure_coefficient=.5),
                    dict(id='wind-high',fraction=.25,height_m=2,wind_pressure_coefficient=.5),
                    dict(id='lee-low',fraction=.25,height_m=.5,wind_pressure_coefficient=-.3),
                    dict(id='lee-high',fraction=.25,height_m=2,wind_pressure_coefficient=-.3)]))
    doc=replace(doc,'zones',zone)
    def reference_area(row):
        row['value']['value_m2']=area;row['value']['calculation']['energy_reference_area_m2']=area
    doc=replace(doc,'reference_area',reference_area)
    def glazing(row):
        row['value']['calculation']['constructions']['window']['glazing_optics']=dict(
            source_basis=BASIS,glass_solar_transmittance=.5,glazing_fraction=.75,glass_g_basis='normal_incidence',
            incidence_correction_factor=.9,incidence_correction_basis=BASIS)
    doc=replace(doc,'openings',glazing)
    def heating(row):
        g=row['value']['calculation']['heating'];g['fuel_energy_basis']='gross_calorific_value'
        g['fuel_hhv_lhv_ratio']=1.11
    doc=replace(doc,'heating',heating)
    climate=penb_climate.hourly()
    outside=[sum(h['temperature_c'] for h in climate if h['month']==m)/len([h for h in climate if h['month']==m]) for m in range(1,13)]
    ground=slab(area_m2=area,exposed_perimeter_m=26,perimeter_bridge_w_mk=0,
        source_basis=dict(BASIS,title='SYNTHETIC42m2 ground/slab integration',locator='A42m2 P26m Rfloor1.83m2K/W; floor declaration Rse0; soil equivalent Rse0.04; hourly Rsi1/5.83; explicit vertical edge0.2m,0.034W/mK,0.9m'),
        floor_resistance_m2k_w=1/.5-.17,interior_surface_resistance_m2k_w=.17,
        exterior_surface_resistance_m2k_w=.04,floor_u_exterior_surface_resistance_m2k_w=0,
        hourly_interior_surface_resistance_m2k_w=1/5.83,
        external_mean_c=sum(h['temperature_c'] for h in climate)/8760,
        external_amplitude_k=(max(outside)-min(outside))/2,
        minimum_temperature_month=outside.index(min(outside))+1,
        monthly_internal_temperatures_c=[20.]*12,monthly_external_temperatures_c=outside,
        monthly_temperature_basis=dict(BASIS,title='MPO2022 monthly means from original hourly temperature',sha256=penb_climate.EXPECTED_SHA256,
            locator='C.4/F.2; true calendar-month hourly means; declared constant interior20C'),
        method='ISO-13370:2017-slab-annex-D-edge-insulation',
        edge_insulation=[dict(source_basis=BASIS,orientation='vertical',thickness_m=.2,
            conductivity_w_mk=.034,width_or_depth_m=.9,
            small_compared_to_building_width_confirmed=True,
            junction_psi_already_includes_this_insulation=False)])
    doc=replace(doc,'boundaries',lambda row:row['value']['calculation'].update(ground_slabs={'living':ground.model_dump(mode='json')}))
    doc=store.save(doc,expected=draft.revision);before=doc.model_dump_json()
    workflow=penb_workflow.report(doc)
    if not workflow['calculation']['ready_for_working_preview']:raise ValueError(json.dumps(workflow['building_inputs'],ensure_ascii=False))
    preview=a.preview(doc,PreviewRequest(revision=doc.revision))
    request=RunRequest(revision=doc.revision,configuration=None,preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft')
    job=store.new_job(doc.id,'penb-assessment',doc.revision);a.worker(job,doc,request,preview)
    job=store.get_job(job['id'])
    if job['status']!='complete':raise ValueError(job.get('error'))
    result=job['result'];assert not result['can_issue']
    assert result['internal_capacity_audit']['living']['capacity_j_m2k']==165000
    assert result['lighting_audit']['living']['actual']['maintenance_power_correction']==1
    assert result['lighting_audit']['living']['reference']['maintenance_power_correction']==.8
    assert not result['lighting_audit']['living']['legacy_constant_daylight_branch_used']
    for case in result['cases'].values():
        assert case['thermal']['pressure_airflow_audit']['thermal_feedback_integrated']
        assert case['thermal']['maximum_whole_zone_balance_error_w']<1e-4
        assert case['systems']['fuel_energy_output_basis']=='net_calorific_value'
    assert result['cases']['actual']['systems']['aggregate_fuel_basis_audit']['heating']['conversion_factor']==1/1.11
    for key in ['reference','retrofit']:
        assert result['cases'][key]['systems']['aggregate_fuel_basis_audit']['heating']['conversion_factor']==1
    assert result['cases']['heat_pump']['systems']['aggregate_fuel_basis_audit']['heating'] is None
    assert all(v=='' for v in result['signature_block'].values())
    assert store.get(doc.id).model_dump_json()==before
    source=store.DATA/'penb-assessments'/doc.id/job['id']
    for name in ['report.pdf','result.json','replay.zip','configuration.json','protocol-data.json','manifest.json']:
        shutil.copy2(source/name,out/name)
    runtime=package(result,out/'runtime')
    import zipfile
    with zipfile.ZipFile(runtime['path']) as z:z.extractall(out/'standalone-engine')
    rerun=subprocess.run([sys.executable,str(out/'standalone-engine/scripts/replay_penb_assessment.py'),str(out/'replay.zip')],
        cwd=out/'standalone-engine',capture_output=True,text=True,timeout=1800)
    (out/'replay-stdout.txt').write_text(rerun.stdout);(out/'replay-stderr.txt').write_text(rerun.stderr)
    if rerun.returncode:raise ValueError(rerun.stderr)
    repeated=json.loads(rerun.stdout);assert repeated['status']=='reproduced'
    report=dict(synthetic=True,building_inputs_complete=True,annual_cases=len(result['cases']),
        standalone_replay=repeated,signature_empty=True,project_unchanged=True,
        pressure_thermal_feedback=True,ground_edge_insulation=True,glazing_fraction=True,
        ground_periodic_edge_method='H.5',virtual_ground_boundary='F.2-from-C.4',
        hourly_lighting_controls=True,normal_incidence_glazing_correction=True,
        source_implementation_sha256=result['implementation_sha256'],fuel_output_basis='net_calorific_value',
        complete_vendor_comparisons_accepted=0,can_issue=False,
        meaning='Combined implementation, document and independent-process reproducibility QA; not a validated Czech PENB')
    (out/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--engine',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();verify(args.engine.resolve(),args.output.resolve())
