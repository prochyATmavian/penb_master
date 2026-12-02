"""Normative D.3 witness, prepared source -> project API -> both references/PDF.

The witness uses 45-digit Decimal integration of the method-A exterior decay,
not the production setback, coupling or gain-utilization functions. It reads
vendor targets only after our E2E calculation. Vendor parity is reported
separately; a known vendor discrepancy never turns into an acceptance test.
"""
import csv
import hashlib
import json
import shutil
import sys
from decimal import Decimal, localcontext
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from scripts import validate_penb_monthly_boundaries_e2e as e2e
from scripts.diagnose_penb_monthly_coupled_vendor import integral_temperature

OUT=ROOT/'artifacts/penb-coupled-norm-2026-11-12'
PREVIOUS=e2e.BASE_OUT


def save(path,data):
    target=OUT/path;target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')


def decimal_witness(outdoor,h1,h2,hp,hours):
    """Input-only zero-gain Eq139/140–150 + D.1; lower thermostat at15C."""
    with localcontext() as context:
        context.prec=45
        D=lambda value:Decimal(str(value))
        te=D(outdoor);comfort=D(20);low=D(15);duration=D(8)
        tau=D(80)*D(165000)/(D(3600)*D(h1))
        crossing=duration
        if te<low:
            crossing=min(duration,-tau*((low-te)/(comfort-te)).ln())
        degree_hours=te*crossing+(comfort-te)*tau*(1-(-crossing/tau).exp())
        degree_hours+=low*(duration-crossing)
        t=(D(16)*comfort+degree_hours)/24
        q1=(D(h1)*(t-te)+D(hp)*(t-comfort))*D(hours)/1000
        q2=(D(h2)*(comfort-te)+D(hp)*(comfort-t))*D(hours)/1000
        return {key:float(value) for key,value in dict(temperature_c=t,time_constant_h=tau,
            Z1_need_kwh=q1,Z2_need_kwh=q2,building_need_kwh=q1+q2,
            interzone_Z1_kwh=D(hp)*(t-comfort)*D(hours)/1000).items()}


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    for name in ('vendor-targets.json','vendor-buffer-targets.json','vendor-coupled-targets.json'):
        shutil.copy2(PREVIOUS/name,OUT/name)
    e2e.BASE_OUT=OUT
    for name in ('baseline','buffer','coupled'):
        try:e2e.run(name)
        except SystemExit as exc:
            if name!='coupled' or exc.code!=1:raise
            # Preserve the failed DEK parity report, then decide by the norm.
    result=json.loads((OUT/'coupled/e2e/result.json').read_text())
    request=json.loads((OUT/'coupled/e2e/request.json').read_text())
    targets=json.loads((OUT/'vendor-coupled-targets.json').read_text())
    climates=request['comparison']['actual']['zones']['Z1']['climate']
    checks=[];rows=[];annual=[]
    def check(role,month,metric,actual,expected,tolerance=1e-8):
        checks.append(dict(role=role,month=month,metric=metric,actual=actual,
            expected=expected,tolerance=tolerance,passed=abs(actual-expected)<=tolerance))
    for role in ('actual','classification','requirement'):
        # Geometry and U are the explicit common inputs; no vendor demands
        # or our calculated H are used to derive these independent operands.
        h1,h2,hp=(69.06,23.34,8.1) if role=='actual' else (44.8448,15.7472,49.14)
        book=result['actual'] if role=='actual' else result['references'][role]['building']
        total=0.;nominal=20.-5.*8./24.
        for i,climate in enumerate(climates):
            w=decimal_witness(climate['temperature_c'],h1,h2,hp,climate['hours'])
            a,b=[book['zones'][z]['monthly'][i] for z in ('Z1','Z2')]
            values=dict(temperature_c=a['heating_calculation_temperature_c'],time_constant_h=a['time_constant_h'],
                Z1_need_kwh=a['heating_need_kwh'],Z2_need_kwh=b['heating_need_kwh'],
                building_need_kwh=book['monthly'][i]['heating_need_kwh'],interzone_Z1_kwh=a['interzone_transmission_kwh'])
            for metric,expected in w.items():check(role,i+1,metric,values[metric],expected)
            check(role,i+1,'D1.reciprocal',a['interzone_transmission_kwh']+b['interzone_transmission_kwh'],0.)
            check(role,i+1,'heating.mean_equals_calculation',a['actual_mean_temperature_c'],w['temperature_c'])
            efficiency=(.95*.89*.88 if role=='actual' else .92*.9*.88)
            gas=book['delivered_energy']['monthly'][i]['carrier_kwh_by_service']['heating']['gas']
            check(role,i+1,'M6.gas',gas,w['building_need_kwh']/efficiency)
            total+=w['building_need_kwh']
            te=climate['temperature_c'];hours=climate['hours']
            hvendor=h1+hp*(nominal-20.)/(nominal-te)
            tvendor,tau_vendor=integral_temperature(20.,15.,8.,7,te,80.*165000.,hvendor)
            vendor_q1=(h1*(tvendor-te)+hp*(tvendor-20.))*hours/1000.
            vendor_q2=(h2*(20.-te)+hp*(20.-nominal))*hours/1000.
            source=targets['zonal']['actual' if role=='actual' else 'reference']
            vendor_T2=20.-(source['Z2']['need'][i]*1000./hours-h2*(20.-te))/hp
            rounding=.5*1000./hours/hp
            vendor_T1=source['Z1']['calculation_temperature_c'][i]
            rows.append(dict(role=role,month=i+1,outdoor_c=te,**w,
                vendor_temperature_c=vendor_T1,
                vendor_Z1_kwh=source['Z1']['need'][i],vendor_Z2_kwh=source['Z2']['need'][i],
                vendor_building_kwh=targets['roles'][role]['need'][i],
                reconstructed_vendor_temperature_c=tvendor,reconstructed_vendor_tau_h=tau_vendor,
                reconstructed_vendor_Z1_kwh=vendor_q1,reconstructed_vendor_Z2_kwh=vendor_q2,
                reconstructed_vendor_partition_residual_kwh=hp*(tvendor-nominal)*hours/1000.,
                adjacent_mean_inferred_from_vendor_Z2_c=vendor_T2,
                adjacent_mean_inference_rounding_k=rounding,
                vendor_Z2_consistent_with_nominal_mean=abs(vendor_T2-nominal)<=rounding,
                vendor_Z2_incompatible_with_its_own_Z1_heating_mean=abs(vendor_T2-vendor_T1)>rounding+.005001,
                required_adjacent_mean_c=w['temperature_c']))
        # Annual tolerance is the sum of the12 monthly tolerances; Jacobi
        # neighbour temperatures are converged to the requested1e-10K.
        check(role,'annual','building.need',book['annual_heating_need_kwh'],total,12e-8)
        vendor=targets['overview'][role]['heating_need_kwh']
        annual.append(dict(role=role,norm_and_own_need_kwh=total,vendor_need_kwh=vendor,
            difference_kwh=total-vendor,difference_percent=100.*(total-vendor)/vendor))
    save('normative-witness.json',dict(passed=all(c['passed'] for c in checks),
        independent_method='45-digit Decimal integral plus reciprocal D.1; explicit input geometry/U; no production thermal functions',
        checks=checks,annual=annual,rows=rows,whole_PENB_accepted=False))
    with (OUT/'monthly-norm-versus-deksoft.csv').open('w') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    vendor_checks=[]
    for row in rows:
        role=row['role'];month=row['month'];s=targets['zonal']['actual' if role=='actual' else 'reference']
        for metric,value,target,tol in (
            ('temperature',row['reconstructed_vendor_temperature_c'],s['Z1']['calculation_temperature_c'][month-1],.005001),
            ('Z1',row['reconstructed_vendor_Z1_kwh'],s['Z1']['need'][month-1],.500001),
            ('Z2',row['reconstructed_vendor_Z2_kwh'],s['Z2']['need'][month-1],.500001),
            ('building',row['reconstructed_vendor_Z1_kwh']+row['reconstructed_vendor_Z2_kwh'],row['vendor_building_kwh'],.500001)):
            vendor_checks.append(dict(role=role,month=month,metric=metric,actual=value,printed=target,
                tolerance=tol,passed=abs(value-target)<=tol))
    for role in ('actual','classification','requirement'):
        observed=sum(row['reconstructed_vendor_Z1_kwh']+row['reconstructed_vendor_Z2_kwh'] for row in rows if row['role']==role)
        expected=targets['overview'][role]['heating_need_kwh']
        vendor_checks.append(dict(role=role,month='annual',metric='building',actual=observed,
            printed=expected,tolerance=.05,passed=abs(observed-expected)<=.05))
    save('vendor-cause-witness.json',dict(passed=all(c['passed'] for c in vendor_checks),checks=vendor_checks,
        used_by_production=False,source_calculation_id=targets['calculation_id'],
        finding='For this two-zone control, adjacent nominal profile mean18.333C, rather than the heating mean required by6.6.11.6/D.1, reproduces vendor Z2. Its equivalent H/tau also differs from Eq139. Both are observed output conventions, not a claim about proprietary source code.'))
    assert all(c['passed'] for c in checks),[c for c in checks if not c['passed']]
    assert all(c['passed'] for c in vendor_checks)
    assert all(r['vendor_Z2_consistent_with_nominal_mean'] and
        r['vendor_Z2_incompatible_with_its_own_Z1_heating_mean'] for r in rows)
    print(json.dumps(dict(normative_checks=len(checks),vendor_cause_checks=len(vendor_checks),annual=annual),indent=2))


if __name__=='__main__':run()
