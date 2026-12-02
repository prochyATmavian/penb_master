"""Isolated vendor-coefficient experiment; it does not change any PENB.

The sole substituted operand is the capacity identified from exported native
air equations by diagnose_penb_sc1d0_air_balance.py. No consumption fitting,
normative default replacement, target alteration or production job occurs.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS']:
    os.environ[key]='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from openpyxl import load_workbook
from backend import epb_building


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def run(archive,dek,diagnosis,out):
    out.mkdir(exist_ok=False,parents=True)
    d=json.loads(diagnosis.read_text())
    capacity=d['deksoft_diagnostic']['inferred_volumetric_capacity_wh_m3k']
    assert abs(capacity-.33)<1e-12
    # Normalize only the inferred float-print rounding, not the measured load.
    value=.33
    plan=dict(scope='diagnostic_only_not_a_normative_or_production_run',
              operand='zones[0].air_capacity_wh_m3k',diagnostic_capacity=value,
              observed_capacity=capacity,diagnosis_sha256=sha(diagnosis),
              original_source_values_preserved=True,consumption_fitting=False,
              script_sha256=sha(Path(__file__)))
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    receipts={}
    for own_role,native_role in [('actual','actual'),('reference','reference-classification'),
                                  ('reference_requirement','reference-requirement')]:
        src=archive/(own_role+'-physical-input.json.gz')
        data=json.loads(gzip.decompress(src.read_bytes()))
        assert len(data['zones'])==1 and not data['partitions'] and not data['internal_masses']
        original=data['zones'][0]['air_capacity_wh_m3k']
        data['zones'][0]['air_capacity_wh_m3k']=value
        raw=json.dumps(data,ensure_ascii=False,sort_keys=True).encode()
        (out/(own_role+'-diagnostic-input.json.gz')).write_bytes(gzip.compress(raw,mtime=0))
        r=epb_building.calculate(epb_building.Building.model_validate(data),include_hourly=True)
        (out/(own_role+'-diagnostic-result.json.gz')).write_bytes(gzip.compress(
            json.dumps(r,ensure_ascii=False,allow_nan=False).encode(),mtime=0))
        p=dek/(native_role+'.xlsx')
        w=load_workbook(p,read_only=True,data_only=True);rs=list(w['Z1'].values);w.close()
        assert [row[0] for row in rs[3:]]==list(range(1,8761))
        h=rs[1]
        metrics={}
        for key,nkey in [('power_w','Phi_HC_ld_un_ztc_t'),
                         ('air_temperature_c','theta_int_a_ztc_t (3)'),
                         ('radiant_temperature_c','theta_int_r_mn_ztc_t (3)'),
                         ('operative_temperature_c','theta_int_op3_ztc_t')]:
            a=np.array([row['zones']['Z1'][key] for row in r['hourly']])
            b=np.array([row[h.index(nkey)] for row in rs[3:]],dtype=float)
            delta=a-b
            metrics[key]=dict(max_abs=float(abs(delta).max()),rms=float(np.sqrt(np.mean(delta**2))),
                              bias=float(delta.mean()),sum_difference=float(delta.sum()),
                              original_endpoint_difference=float(delta[-1]))
        receipts[own_role]=dict(source_sha256=sha(src),native_sha256=sha(p),
            original_source_capacity=original,diagnostic_capacity=value,hours=8760,
            annual_heating_need_kwh=r['annual_heating_need_kwh'],metrics=metrics,
            only_one_source_operand_substituted=True)
    receipt=dict(plan=plan,roles=receipts,new_diagnostic_annual_runs=3,
                 normative_acceptance=False,complete_penb_accepted=False,
                 production_sources_or_results_modified=False)
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2,allow_nan=False)+'\n')
    print(json.dumps(receipts,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ['archive','dek','diagnosis','output']:p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args();run(a.archive,a.dek,a.diagnosis,a.output)
