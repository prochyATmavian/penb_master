"""Infer a testable supply-temperature identity from a native hourly export.

Conditional diagnostic: native air temperatures are operands, so this does not
independently validate the zone solver, recovery standard or complete PENB.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.validate_public_penb_native import read_export,series,dump


def diagnose(path,output):
    data=read_export(path)
    air=series(data,'Z1','theta_int_a_ztc_t (3)','°C')
    outside=series(data,'Z1','theta_sup_v_vzt_1','°C')
    supply=series(data,'Z1','theta_sup_v_vzt_1_rc','°C')
    flow=series(data,'Z1','V_nd_VZT_1','m3/h')
    operative=series(data,'Z1','theta_int_op3_ztc_t','°C')
    on=[n for n,q in enumerate(flow) if q>0 and n>0]
    candidates={'previous_hour_air':[air[n-1] for n in on],
        'current_air':[air[n] for n in on],
        'previous_hour_operative':[operative[n-1] for n in on],
        'fixed_20c':[20.]*len(on)}
    result=dict(schema='native-recovery-boundary-diagnostic-1',
        source=path.name,source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        source_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        independent_thermal_validation=False,can_issue=False,
        efficiency=.9,formula='T_supply[n]=(1-efficiency)*T_out[n]+efficiency*T_extract[n]',
        hours_checked=len(on),candidates={},examples=[])
    for name,extract in candidates.items():
        errors=[.1*outside[n]+.9*t-supply[n] for n,t in zip(on,extract)]
        result['candidates'][name]=dict(maximum_absolute_difference_k=max(map(abs,errors)),
            rms_difference_k=math.sqrt(math.fsum(e*e for e in errors)/len(errors)))
    for n in on[:12]:
        result['examples'].append(dict(hour=n+1,outside_c=outside[n],supply_c=supply[n],
            previous_air_c=air[n-1],current_air_c=air[n],
            implied_extract_c=(supply[n]-.1*outside[n])/.9))
    dump(output,result)
    print(json.dumps({k:result[k] for k in ['hours_checked','candidates']}))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--export',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();diagnose(a.export,a.output)
