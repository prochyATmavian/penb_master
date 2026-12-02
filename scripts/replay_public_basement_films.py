"""Recalculate declared basement film contexts without fitting vendor energy.

The canonical input is frozen before the thermal calculation. The zero-gain
case is a NEW diagnostic and cannot be compared to a vendor's original house.
"""
import argparse, copy, gzip, hashlib, json, math, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building
from scripts.validate_public_penb_native import read_export,series


def save(p,v):
    p.write_bytes(gzip.compress(json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode(),mtime=0))


def run(base,contract,output):
    output.mkdir(parents=True,exist_ok=False)
    original=json.loads(gzip.decompress(base.read_bytes()))
    declared=json.loads(contract.read_text())['parameters']
    variants={}
    for name in ['legacy_input_replay','separate_films','isolated_zero_gains']:
        raw=copy.deepcopy(original);z=raw['zones'][0]
        if name!='legacy_input_replay':z['ground']=copy.deepcopy(declared)
        if name=='isolated_zero_gains':
            z.update(thermal_bridges_w_k=0,ventilation_heat_recovery=None)
            for h in z['hours']:
                h.update(internal_gains_w=0,airflow_m3_h=0,mechanical_airflow_m3_h=0,
                    heating_setpoint_c=20,cooling_setpoint_c=80,heating_enabled=True,cooling_enabled=False)
            for s in z['surfaces']:
                if s['boundary']!='ground':
                    s.update(boundary='adiabatic',hce_w_m2k=0,hre_w_m2k=0,
                        solar_absorptance=0,sky_view=0,window_solar_transmittance=0)
        model=epb_building.Building.model_validate(raw)
        save(output/(name+'-input.json.gz'),model.model_dump(mode='json'))
        result=epb_building.calculate(model,include_hourly=True)
        save(output/(name+'-result.json.gz'),result)
        variants[name]=dict(heating_need_kwh=result['annual_heating_need_kwh'],
            maximum_balance_error_w=result['maximum_whole_zone_balance_error_w'],
            input_sha256=hashlib.sha256((output/(name+'-input.json.gz')).read_bytes()).hexdigest(),
            result_sha256=hashlib.sha256((output/(name+'-result.json.gz')).read_bytes()).hexdigest())
        print(name,variants[name],flush=True)
    old=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23/explicit-heat-recovery-v1/previous_hour_air-result.json.gz'
    old_result=json.loads(gzip.decompress(old.read_bytes()))
    current=json.loads(gzip.decompress((output/'legacy_input_replay-result.json.gz').read_bytes()))
    error=max(abs(a['zones']['Z1']['power_w']-b['zones']['Z1']['power_w'])
              for a,b in zip(current['hourly'],old_result['hourly']))
    if error>1e-9:raise ArithmeticError('Explicit legacy inputs changed their physical hourly result')
    native=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23/run-1007186/data_hodnocena_budova_1007186.xlsx'
    data=read_export(native)
    native_heat=math.fsum(max(0,q) for q in series(data,'Z1','Phi_HC_ld_un_ztc_t','W'))/1000
    report=dict(variants=variants,legacy_hourly_maximum_power_change_w=error,
        comparison_to_previously_recorded_DEKSOFT=dict(calculation_id='1007186',
            native_heating_kwh=native_heat,
            legacy_difference_kwh=variants['legacy_input_replay']['heating_need_kwh']-native_heat,
            separate_films_difference_kwh=variants['separate_films']['heating_need_kwh']-native_heat,
            native_recalculated_this_campaign=False,complete_hourly_input_equivalence_proven=False),
        native_outputs_used_as_calculation_operands=False,production_parameters_fitted=False,
        isolated_zero_gain_native_results_available=False,can_issue=False,
        thermal_implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        producer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        canonical_contract_sha256=hashlib.sha256(contract.read_bytes()).hexdigest())
    (output/'comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['base','contract','output']:p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();run(a.base.resolve(),a.contract.resolve(),a.output.resolve())
