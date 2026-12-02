"""Post-run descriptive D0 comparisons; vendor output never feeds a solver."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,gzip,hashlib,json,math,sys
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import run_penb_closure_document as common
from scripts.validate_public_penb_native import read_export,series
from scripts.compare_energie_lt_controlled_run import blocks,values
BASE=ROOT/'artifacts/penb-closure-2026-10-26'

def metric(a,b,unit):
    a,b=np.asarray(a,dtype=float),np.asarray(b,dtype=float)
    if a.shape!=(8760,) or b.shape!=(8760,) or not np.isfinite(a).all() or not np.isfinite(b).all():raise ValueError('Every comparison requires 8760 finite mapped hours.')
    d=a-b
    return dict(unit=unit,hours=8760,maximum_absolute_difference=float(abs(d).max()),rms_difference=float(np.sqrt(np.mean(d*d))),signed_difference_sum=math.fsum(d),first_maximum_hour=int(np.argmax(abs(d))+1),exact_equal_hours=int(np.count_nonzero(d==0)),normative_tolerance=False,acceptance_score_not_assigned=True)

def compare(folder):
    completed=common.read(folder/'execution-completed.json');pre=common.read(folder/'predeclared.json')
    assert completed['annual_calls']==3 and completed['native_outputs_loaded'] is False
    assert completed['predeclared_sha256']==common.sha(folder/'predeclared.json')
    assert common.source_map()==completed['backend_sources_sha256']
    results={}
    for row in completed['cases']:
        path=folder/row['result_path'];assert common.sha(path)==row['result_sha256'];results[row['name']]=json.loads(gzip.decompress(path.read_bytes()))
    common.dump(folder/'native-comparison-start.json',dict(started_at=datetime.now(timezone.utc).isoformat(),own_execution_completed_sha256=common.sha(folder/'execution-completed.json'),all_three_own_solves_finished_before_native_read=True,script_sha256=common.sha(Path(__file__))))
    vendor=BASE/'document/DEK-SC1D0-20261026-001'
    paths={'actual':vendor/'data_hodnocena_budova_1008137.xlsx','classification':vendor/'data_referencni_budova_klasifikace_1008137.xlsx','requirement':vendor/'data_referencni_budova_pozadavek_1008137.xlsx'}
    native={k:read_export(p) for k,p in paths.items()}
    services=common.read(folder/'baseline-services.json');p_services=common.read(folder/'p023-services.json')
    own_full=common.read(BASE/'document/SC1D0-full002/result.json');dek={}
    for purpose in ['actual','classification','requirement']:
        key='air33-actual' if purpose=='actual' else 'air33-classification';r=results[key];n=native[purpose]
        hours=[h['zones']['Z1'] for h in r['hourly']];metrics={}
        for field,label,unit in [('power_w','Phi_HC_ld_un_ztc_t','W'),('air_temperature_c','theta_int_a_ztc_t (3)','°C'),('radiant_temperature_c','theta_int_r_mn_ztc_t (3)','°C'),('operative_temperature_c','theta_int_op3_ztc_t','°C')]:
            metrics[field]=metric([h[field] for h in hours],series(n,'Z1',label,unit),unit)
        light=services['zones']['Z1']['lighting_kwh' if purpose=='actual' else 'reference_lighting_kwh']
        metrics['lighting_wh']=metric(np.array(light)*1000,series(n,'Z1-L1','Qel_item','W'),'Wh over each one-hour step')
        q=series(n,'Z1','Phi_HC_ld_un_ztc_t','W');native_h=math.fsum(max(0,v) for v in q)/1000
        baseline_key='actual' if purpose=='actual' else 'reference' if purpose=='classification' else 'reference_requirement'
        physical=common.read(folder/('baseline-'+purpose+'-input.json'));hs=physical['zones'][0]['hours'][744:]
        nativegains=np.array([series(n,'Z1',k,'W') for k in ['Phi_sol_ztc_t','Phi_int_A_t','Phi_int_Oc_t','Phi_int_L_t','Phi_int_W_t']]).sum(axis=0)
        contract=dict(flow_8760_exact=series(n,'Z1','V_nd_arg','m3/h')==[h['airflow_m3_h'] for h in hs],weather_8760_exact=series(n,'Z1','theta_sup_v_nat','°C')==[h['temperature_c'] for h in hs],hourly_gains_max_serialization_error_w=float(abs(nativegains-np.array([h['internal_gains_w'] for h in hs])).max()))
        dek[purpose]=dict(native_input_output_path=str(paths[purpose].relative_to(ROOT)),native_sha256=common.sha(paths[purpose]),native_heating_kwh=native_h,original_norm_air_heating_kwh=own_full['cases'][baseline_key]['thermal']['annual_heating_need_kwh'],air33_proxy_heating_kwh=r['annual_heating_need_kwh'],before_difference_kwh=own_full['cases'][baseline_key]['thermal']['annual_heating_need_kwh']-native_h,after_difference_kwh=r['annual_heating_need_kwh']-native_h,all8760=metrics,unchanged_other_input_contract=contract)
    reference_fields=['Phi_HC_ld_un_ztc_t','theta_int_a_ztc_t (3)','theta_int_r_mn_ztc_t (3)','theta_int_op3_ztc_t']
    refs_exact=all(native['classification']['Z1'][f]['values']==native['requirement']['Z1'][f]['values'] for f in reference_fields)
    raw=BASE/'systems/native-D0-run001/native-after-run/Demo LT 2026_HodinovaData_Zona01.csv'
    input_block,actual,reference=blocks(raw);r=results['p023-actual'];hours=[h['zones']['Z1'] for h in r['hourly']]
    energy={}
    for field,label,unit in [('power_w','Energy need for heating [Wh]','Wh over each one-hour step'),('air_temperature_c','Internal air temperature [C]','°C'),('operative_temperature_c','Internal operative temperature [C]','°C')]:
        energy[field]=metric([h[field] for h in hours],values(actual,label),unit)
    native_q=values(actual,'Energy need for heating [Wh]');native_h=float(native_q.sum()/1000)
    energy['radiant_temperature_c']=dict(status='not_independently_exported',native_field_absent=True,all8760_compared=False,reason='The native CSV exports operative and air temperature, not mean radiant temperature. No inferred Tr is passed off as an independent observation.')
    energy['lighting_wh']=metric(np.array(p_services['zones']['Z1']['lighting_kwh'])*1000,values(actual,'Energy use for lighting (+ appliances) [Wh]'),'Wh over each one-hour step')
    report=dict(schema='SC1D0-source-convention-causal-comparison/v1',completed_at=datetime.now(timezone.utc).isoformat(),own_execution_completed_sha256=common.sha(folder/'execution-completed.json'),predeclared_sha256=common.sha(folder/'predeclared.json'),native_loaded_only_after_all_three_own_solves=True,
        DEK=dek,DEK_requirement_and_classification_native_thermal_arrays_identical=refs_exact,
        Energie_actual=dict(raw_path=str(raw.relative_to(ROOT)),raw_sha256=common.sha(raw),native_heating_kwh=native_h,original_exact_p_heating_kwh=own_full['cases']['actual']['thermal']['annual_heating_need_kwh'],p023_proxy_heating_kwh=r['annual_heating_need_kwh'],before_difference_kwh=own_full['cases']['actual']['thermal']['annual_heating_need_kwh']-native_h,after_difference_kwh=r['annual_heating_need_kwh']-native_h,all8760=energy,native_printed_precision_is_not_normative_tolerance=True),
        exactly_three_new_own_annuals=True,native_annuals=0,additional_annuals_for_comparison=0,climate_or_mass_fitted=False,production_default_modified=False,diagnostic_profiles_are_not_CSN_default=True,complete_PENB_or_normative_acceptance=False,can_issue=False)
    common.dump(folder/'causal-comparison.json',report)
    print(json.dumps(dict(DEK={k:{f:v[f] for f in ['before_difference_kwh','after_difference_kwh']} for k,v in dek.items()},Energie={f:report['Energie_actual'][f] for f in ['before_difference_kwh','after_difference_kwh']},comparison_sha256=common.sha(folder/'causal-comparison.json')),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args();compare(a.output.resolve())
