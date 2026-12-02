"""Run the frozen synthetic CHP control through the actual main calculator.

Only a temporary restored source bundle is used. The production database,
baseline009 archive and declared common-case product parameters are immutable.
This integration run does not claim a vendor result or a completed PENB.
"""
import argparse,gzip,hashlib,json,sys,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_project_adapter,penb_pipeline_sources,penb_workflow
from backend import penb_pipeline_calculation,penb_active_systems,penb_chp_annual,penb_chp_national
from backend import penb_active_composition,penb_active_acceptance
from backend.penb_assessment_models import Assessment
from backend.models import Document

FROZEN=ROOT/'artifacts/penb-active-systems-2026-10-28/common-CHP-control-before-native001.json'
BASE=ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path):return json.loads(path.read_text())
def source_map():return {str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'backend').glob('*.py'))}


def active_design(compiled):
    raw=read(FROZEN);spec=raw['CHP'];account=raw['accounting'];digest=sha(FROZEN)
    basis=dict(title='Frozen authored synthetic CHP control before native vendor calculations',edition='2026-10-28',
        locator='common-CHP-control-before-native001.json; not a real manufacturer/building fact',sha256=digest)
    points={}
    for key in ['chp100_sup0','chp100_sup100']:
        point=spec[key]
        points[key]=dict(source_basis=basis,thermal_output_kw=point['heat_kw'],electric_output_kw=point['electric_kw'],
            thermal_efficiency=point['heat_kw']/point['fuel_kw'],electric_efficiency=point['electric_kw']/point['fuel_kw'],
            auxiliary_power_kw=spec['internal_auxiliary_kw'],overall_net_efficiency=None)
    p=penb_chp_annual.AnnualCHP(method=penb_chp_annual.METHOD,system_id=raw['case_id'],source_basis=basis,role='actual',
        physical_input_sha256=hashlib.sha256(compiled['actual'].model_dump_json().encode()).hexdigest(),
        services_sha256=penb_chp_annual.digest(compiled['services']),period_id='CZ-MPO-nonleap-standard-control-year',
        calendar='hourly_nonleap_local_standard_time_no_DST',clock_basis=basis,warmup='repeat_final_744_hours_of_same_year',
        profile=dict(role='actual',device_id=raw['case_id'],source_basis=basis,product_test_basis='EN50465',technology='CEG',
            fuel_code='NG',fuel_energy_basis='net_calorific_value',electrical_output_boundary='gross_product_output_with_separate_auxiliary',
            package_scope='tested_mCHP_with_integrated_supplementary_heat_no_store',
            minimum_continuous_thermal_output_kw=spec['minimum_continuous_thermal_output_kw'],operating_domain_basis=basis,
            standby=dict(source_basis=basis,thermal_output_kw=0.,electric_output_kw=0.,standing_heat_loss_kw=spec['standby_fuel_kw'],
                pilot_thermal_input_kw=0.,auxiliary_power_kw=spec['internal_auxiliary_kw']),
            location=spec['location'],recoverable_zone_id=None,**points),
        availability=[True]*8760,availability_basis=basis,controller='heat_led_continuous_standby_below_minimum_no_heat_store',
        controller_basis=basis,heat_service_priority=['dhw','heating','humidity'],
        generator_heat_boundary='current_generator_side_after_emission_distribution_and_storage',heat_requirements_basis=basis,
        all_heat_recipients_inside_assessed_building_basis=basis,
        electrical_service_priority=['heating','dhw','cooling','ventilation','lighting','humidity'],electrical_dispatch_basis=basis,
        electrical_dispatch_stage='usable_NET_CHP_before_PV_or_electric_storage',
        electrical_load_boundary='EPB_services_excluding_this_CHP_internal_auxiliaries',fuel_carrier='gas',fuel_carrier_basis=basis)
    policy=penb_chp_national.NationalPolicy(method=penb_chp_national.METHOD,source_basis=basis,assessment_role='actual',
        allocation_criterion=account['fuel_allocation_criterion'],allocation_basis=basis,a_W=account['aW'],a_Q=account['aQ'],
        factor_source_basis=basis,fuel_carrier='gas',fuel_carrier_basis=basis,
        source_ledger_boundary='excludes_this_CHP_fuel_before_any_local_electricity_allocation',
        national_delivered_rule='gross_EPB_electric_service_plus_CHP_fuel_minus_excluded_production_resources',
        fuel_export_exclusion='allocated_resources_for_grid_and_nonEPB_energy_outside_EPB_boundary_CZ4_9',non_epb_boundary_basis=basis,
        generator_auxiliary_boundary='gross_product_with_external_auxiliary_service_consumption',
        export_benefit_selection='waive_optional_grid_export_benefit')
    return penb_active_systems.ActiveSystems(method=penb_active_systems.METHOD,chp={'actual':p},chp_national={'actual':policy},
        chp_nameplates={'actual':dict(system_id=raw['case_id'],nominal_thermal_output_kw=spec['thermal_output_kw'],
            nominal_gross_electric_output_kw=spec['chp100_sup0']['electric_kw'],source_basis=basis)},
        chp_backup={'actual':dict(heating='absent',dhw='absent',humidity='absent',source_basis=basis)})


def execute(output):
    output=output.resolve()
    if not output.is_relative_to(ROOT/'artifacts'):raise ValueError('Integration outputs must be isolated artifacts.')
    output.mkdir(parents=True,exist_ok=False);before=source_map();control_before=sha(FROZEN);baseline_before=sha(BASE)
    with zipfile.ZipFile(BASE) as archive:
        files={n:archive.read(n) for n in archive.namelist()}
    cfg=Assessment.model_validate_json(files['configuration.json']);doc=Document.model_validate_json(files['project.json'])
    with penb_pipeline_sources.restore(json.loads(files['source-index.json']),files):
        compiled=penb_project_adapter.compile_project(doc,cfg);compiled['input_review']=penb_workflow.report(doc)
        active=active_design(compiled)
        (output/'active-systems.json').write_text(active.model_dump_json(indent=2))
        result=penb_pipeline_calculation.calculate(compiled,cfg,source_document=doc,active_systems=active,
            progress=lambda k,i:print(json.dumps({'case':k,'iteration':i}),flush=True))
        actual=result['cases']['actual'];systems=actual['systems'];physical=systems['CHP_annual_physical']
        assert set(result['cases'])>={'actual','reference','reference_requirement'}
        assert physical['annual']['useful_heat_output_kwh']>0 and physical['annual']['fuel_input_lhv_kwh']>0
        assert physical['annual']['usable_NET_electricity_kwh']>0
        assert physical['annual']['backup_heat_required_kwh']<1e-9,physical['annual']['backup_heat_required_kwh']
        assert max(h['useful_heat_output_kwh'] for h in physical['hourly'])<read(FROZEN)['CHP']['chp100_sup0']['heat_kw']
        for h in physical['hourly']:
            penb_chp_annual._close(h['fuel_input_source_basis_kwh'],h['useful_heat_output_kwh']+h['gross_or_NET_product_electricity_kwh']+h['source_generation_loss_kwh'],'Current main CHP fuel balance')
        acceptance=penb_active_acceptance.evaluate(cfg,compiled,actual)
        summary=dict(synthetic=True,real_building=False,common_control_sha256=control_before,baseline009_archive_sha256=baseline_before,
            energy_reference_area_m2=result['energy_reference_area_m2'],reference_cases=list(result['cases']),
            actual=dict(thermal_heating_need_kwh=actual['thermal']['annual_heating_need_kwh'],
                delivered_kwh=systems['annual_delivered_kwh'],primary_kwh=systems['annual_nonrenewable_primary_kwh'],
                CHP_annual=physical['annual'],CHP_annual_heat_by_service_kwh=physical['annual_heat_by_service_kwh']),
            fresh_active_acceptance=acceptance,production_database_used=False,baseline_modified=False,
            common_control_modified=False,source_code_stable_during_run=source_map()==before,
            vendor_comparison_performed=False,whole_PENB_accepted=False,can_issue=False)
        (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
        for name,value in [('actual-systems.json.gz',systems),('main-calculated.json.gz',result),('compiled.json.gz',compiled)]:
            (output/name).write_bytes(gzip.compress(json.dumps(penb_active_composition.plain(value),ensure_ascii=False,separators=(',',':'),allow_nan=False).encode(),mtime=0))
        (output/'backend-source-at-start.json').write_text(json.dumps(before,indent=2))
        assert sha(FROZEN)==control_before and sha(BASE)==baseline_before
        assert acceptance['verified'],acceptance['reasons']
        print(json.dumps({'main_active_CHP':True,'actual_and_two_references':True,'fresh_active_acceptance':acceptance['verified'],
            'no_backup_required':True,'delivered_kwh':systems['annual_delivered_kwh'],'primary_kwh':systems['annual_nonrenewable_primary_kwh'],
            'source_code_stable':summary['source_code_stable_during_run']},ensure_ascii=False),flush=True)
        return summary


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    try:execute(a.output)
    except Exception:
        import traceback
        if a.output.exists():(a.output/'failure.txt').write_text(traceback.format_exc())
        raise
