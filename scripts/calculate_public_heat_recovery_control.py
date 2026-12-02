"""Compare independently calculated recovery boundary variants, all 8760 hours.

Uses the prior physical input, never a vendor hourly temperature as an operand
in our thermal solver. Read native outputs only after calculating both modes.
"""
import argparse
import copy
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building,penb_profiles
from scripts.validate_public_penb_native import read_export,series,comparison,dump


def run(base,export,output):
    output.mkdir(parents=True,exist_ok=False)
    original=json.loads(gzip.decompress(base.read_bytes()))
    profile=penb_profiles.expand('Obyt2')['hours']
    results={};models={}
    for mode in ['current_air','previous_hour_air']:
        raw=copy.deepcopy(original);z=raw['zones'][0]
        z['ventilation_heat_recovery']=dict(source_basis=dict(title='Explicit balanced recovery boundary comparison',
            edition='DEKSOFT8.1.4 observed supply-temperature identity,2026-10-23',
            sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            locator='eta=.90; current vs previous hour extract air; vendor identity is not normative acceptance'),
            sensible_efficiency=.9,extract_temperature_basis=mode)
        annual=z['hours'][-8760:]
        for n,(h,p) in enumerate(zip(annual,profile)):
            q=p['air_changes_h']*441.83 if 7<=n%24<19 else 0
            h['mechanical_airflow_m3_h']=q
            h['airflow_m3_h']=max(0,h['airflow_m3_h']-q*.1)
        z['hours']=copy.deepcopy(annual[-744:])+annual
        model=epb_building.Building.model_validate(raw)
        result=epb_building.calculate(model,include_hourly=True)
        for suffix,value in [('input',model.model_dump(mode='json')),('result',result)]:
            (output/f'{mode}-{suffix}.json.gz').write_bytes(gzip.compress(json.dumps(value,separators=(',',':')).encode(),mtime=0))
        models[mode]=model;results[mode]=result
        print(mode,result['annual_heating_need_kwh'],flush=True)
    data=read_export(export)
    native=series(data,'Z1','Phi_HC_ld_un_ztc_t','W')
    air=series(data,'Z1','theta_int_a_ztc_t (3)','°C')
    report=dict(schema='public-house-explicit-heat-recovery-comparison-1',
        base_input_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),
        native_export_sha256=hashlib.sha256(export.read_bytes()).hexdigest(),
        source_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        native_heating_need_kwh=math.fsum(max(0,p) for p in native)/1000,
        variants={},can_issue=False,normative_six_case_suite_accepted=False)
    for mode,r in results.items():
        report['variants'][mode]=dict(heating_need_kwh=r['annual_heating_need_kwh'],
            delta_kwh=r['annual_heating_need_kwh']-report['native_heating_need_kwh'],
            power=comparison('hourly thermal load',[h['zones']['Z1']['power_w'] for h in r['hourly']],native,'W',1e-6),
            air=comparison('air temperature',[h['zones']['Z1']['air_temperature_c'] for h in r['hourly']],air,'°C',1e-8),
            maximum_energy_balance_error_w=r['maximum_whole_zone_balance_error_w'],
            recovery_audit=r['heat_recovery_audit'])
    dump(output/'comparison.json',report)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base-input',type=Path,required=True);p.add_argument('--native-export',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.base_input,a.native_export,a.output)
