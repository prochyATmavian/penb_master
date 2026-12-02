"""Isolate DEKSOFT's observed profile-mean convention; never used by the engine.

Inputs come from the prepared controlled model, not fitted vendor outputs.
This diagnostic is intentionally NOT a normative alternative to Annex D.3.
"""
import csv
import json
import math
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/penb-monthly-boundaries-2026-11-12'


def integral_temperature(setpoint, reduced, duration, repeats, outside, capacity, h):
    # Closed-form integral of the cooling trajectory. A negative equivalent
    # H/tau has no physical RC interpretation; the observed vendor outcome
    # for that month is the unreduced setpoint, recorded as a diagnostic.
    if h <= 0:
        return setpoint,capacity/(3600*h)
    tau=capacity/(3600*h)
    crossing=duration
    if outside < reduced < setpoint:
        crossing=min(duration,-tau*math.log((reduced-outside)/(setpoint-outside)))
    integral=outside*crossing+(setpoint-outside)*tau*(-math.expm1(-crossing/tau))
    integral+=reduced*(duration-crossing)
    return setpoint+(integral-duration*setpoint)*repeats/168.,tau


def run():
    request=json.loads((OUT/'coupled/e2e/request.json').read_text())
    result=json.loads((OUT/'coupled/e2e/result.json').read_text())
    targets=json.loads((OUT/'vendor-coupled-targets.json').read_text())
    raw=request['comparison']['actual'];schedule=raw['zones']['Z1']['heating_intermittency']['periods'][0]
    setpoint=raw['zones']['Z1']['heating_setpoint_c'];reduced=schedule['reduced_setpoint_c']
    duration=schedule['duration_h'];repeats=schedule['repetitions_per_week']
    nominal=setpoint+(reduced-setpoint)*duration*repeats/168.
    rows=[];checks=[]
    for role in ('actual','classification','requirement'):
        book=result['actual'] if role=='actual' else result['references'][role]['building']
        zones=book['zones'];h1=zones['Z1']['htr_outdoors_w_k'];h2=zones['Z2']['htr_outdoors_w_k']
        hi=book['partition_inputs'][0]['conductance_w_k']
        source=targets['zonal']['actual' if role=='actual' else 'reference']
        for i,climate in enumerate(raw['zones']['Z1']['climate']):
            te=climate['temperature_c'];hours=climate['hours']
            heff=h1+hi*(nominal-setpoint)/(nominal-te)
            t,tau=integral_temperature(setpoint,reduced,duration,repeats,te,80*165000.,heff)
            q1=(h1*(t-te)+hi*(t-setpoint))*hours/1000
            q2=(h2*(setpoint-te)+hi*(setpoint-nominal))*hours/1000
            row=dict(role=role,month=i+1,outdoor_c=te,profile_mean_Z1_c=nominal,
                vendor_reproduced_Z1_calculation_c=t,vendor_reproduced_tau_profile_h=tau,
                vendor_reproduced_Z1_need_kwh=q1,vendor_reproduced_Z2_need_kwh=q2,
                vendor_reproduced_building_need_kwh=q1+q2,
                own_building_need_kwh=book['monthly'][i]['heating_need_kwh'],
                asymmetric_partition_residual_kwh=hi*(t-nominal)*hours/1000,
                own_partition_residual_kwh=sum(z['monthly'][i]['interzone_transmission_kwh'] for z in zones.values()))
            rows.append(row)
            for key,value,target,tolerance in [
                ('Z1.temperature',t,source['Z1']['calculation_temperature_c'][i],.005001),
                ('Z1.heat',q1,source['Z1']['need'][i],.500001),
                ('Z2.heat',q2,source['Z2']['need'][i],.500001),
                ('building.heat',q1+q2,targets['roles'][role]['need'][i],.500001)]:
                checks.append(dict(role=role,month=i+1,metric=key,reproduced=value,printed=target,tolerance=tolerance,passed=abs(value-target)<=tolerance))
        annual=sum(r['vendor_reproduced_building_need_kwh'] for r in rows if r['role']==role)
        expected=targets['overview'][role]['heating_need_kwh']
        checks.append(dict(role=role,metric='annual.heat',reproduced=annual,printed=expected,tolerance=.05,passed=abs(annual-expected)<=.05))
    report=dict(diagnostic_only=True,used_by_production_calculation=False,parity_achieved=False,
        vendor_process_reproduced=all(c['passed'] for c in checks),checks=checks,rows=rows,
        source_calculation_id=targets['calculation_id'],
        source_clauses=['ČSN EN ISO52016-1:2019 D.3/D.1 p176','6.6.11.6 p114','6.6.11.3 Eq140–150 p111–113'],
        conclusion='The vendor uses nominal schedule means for adjacent zones and equivalent H/tau before setback; this reproduces its monthly output. Annex D.3 requires adjacent actual monthly mean temperatures. Neither vendor equality nor this diagnostic grants normative acceptance of the new coupled-setback generalization.')
    (OUT/'coupled/vendor-process-diagnosis.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    with (OUT/'coupled/vendor-process-diagnosis.csv').open('w') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    print(json.dumps(dict(vendor_process_reproduced=report['vendor_process_reproduced'],checks=len(checks),failed=[c for c in checks if not c['passed']],production_parity=False),ensure_ascii=False,indent=2))
    if not report['vendor_process_reproduced']:raise SystemExit(1)

if __name__=='__main__':run()
