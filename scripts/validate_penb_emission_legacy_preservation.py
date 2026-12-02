#!/usr/bin/env python3
"""Replay six immutable old service cases, with the new emission opt-in absent.

Reuses the existing SQL/thermal-forbidden worker. Expected values come from a
complete pre-change backend, not from the new branch or a vendor energy total.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-emission-main-2026-10-29'
INPUT=ROOT/'artifacts/penb-systems-step4-2026-10-28/preservation/attempt001/same-authored-inputs.json.gz'
INPUT_SHA='35bac7a6d9aa8772183a1886896a2f26796611160c095b3134d35de9a698a72f'
WORKER=ROOT/'artifacts/penb-thermal-store-2026-10-28/preservation/preserve_six_gas001.py'
OLD=ROOT/'artifacts/penb-independent-closures-2026-10-29/frozen-source002'


def run(name):
    if Path(name).name!=name:raise ValueError('Use a new simple artifact name.')
    dest=OUT/name;dest.mkdir(parents=True,exist_ok=False)
    assert hashlib.sha256(INPUT.read_bytes()).hexdigest()==INPUT_SHA
    source=json.loads(gzip.decompress(INPUT.read_bytes()))
    assert len(source)==6 and all(not c['configuration'].get('heating_emission') for c in source)
    for key in ['penb_assessment_models.py','penb_assessment_calc.py','penb_systems.py']:
        expected=OUT/'baseline-source'/key
        assert (OLD/'backend'/key).read_bytes()==expected.read_bytes()
    executions=[]
    for label,engine in [('baseline',OLD),('current',ROOT)]:
        target=dest/(label+'.json.gz')
        result=subprocess.run([sys.executable,str(WORKER),'worker',str(engine),str(INPUT),str(target)],
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=120)
        executions.append(dict(label=label,returncode=result.returncode,stderr=result.stderr[-2500:]))
        assert result.returncode==0,executions[-1]
    left,right=[json.loads(gzip.decompress((dest/(label+'.json.gz')).read_bytes())) for label in ('baseline','current')]
    numbers=0;mismatches=[];metadata=[]
    def compare(a,b,path=''):
        nonlocal numbers
        if type(a) in (int,float):
            numbers+=1
            if type(a)!=type(b) or a!=b:mismatches.append(dict(path=path,old=a,new=b))
        elif isinstance(a,dict):
            assert set(a)==set(b),(path,set(a)^set(b))
            for key in a:compare(a[key],b[key],path+'/'+key)
        elif isinstance(a,list):
            assert len(a)==len(b)
            for i,(x,y) in enumerate(zip(a,b)):compare(x,y,path+'/'+str(i))
        elif a!=b:metadata.append(dict(path=path,old=a,new=b))
    compare(left,right)
    receipt=dict(status='passed' if not mismatches else 'failed',cases=6,hours_per_case=8760,
        numeric_values_compared=numbers,exact_numeric_mismatches=mismatches,
        nonnumeric_metadata_changes=metadata,input_sha256=INPUT_SHA,executions=executions,
        SQL_and_room_solver_calls_forbidden=True,new_emission_optin_absent=True,
        new_method_accepted_by_this_preservation=False,can_issue=False)
    (dest/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(status=receipt['status'],numeric_values=numbers,mismatches=len(mismatches),metadata_changes=len(metadata))))
    assert not mismatches


if __name__=='__main__':run(sys.argv[1])
