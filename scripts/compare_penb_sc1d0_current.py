"""Read-only current three-way comparison, preserving every native endpoint.

No solver calls, input substitutions, inferred vendor outputs or normative
tolerances. Own fuel is separated from its explicitly booked service pumps;
LT fuel columns already omit the separately exported auxiliary electricity.
"""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import numpy as np
from openpyxl import load_workbook
sys.path.insert(0,str(Path(__file__).resolve().parent))
from compare_energie_lt_controlled_run import blocks, values


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def js(p):return json.loads(p.read_text())
def gz(p):return json.loads(gzip.decompress(p.read_bytes()))
def rows(p):return list(csv.DictReader(gzip.decompress(p.read_bytes()).decode().splitlines()))
def series(rs,key):return np.array([float(r[key]) for r in rs])


def read_dek(path):
    w=load_workbook(path,read_only=True,data_only=True)
    data={}
    for s in w:
        rs=list(s.values)
        assert [r[0] for r in rs[3:]]==list(range(1,8761))
        data[s.title]={k:np.array([r[i] for r in rs[3:]],dtype=object)
                       for i,k in enumerate(rs[1])}
    w.close()
    d=data['Z1']
    keys={'need':'Phi_HC_ld_un_ztc_t','air':'theta_int_a_ztc_t (3)',
          'radiant':'theta_int_r_mn_ztc_t (3)','operative':'theta_int_op3_ztc_t',
          'natural_flow':'V_nd_arg','infiltration_flow':'q_V_lea_in'}
    a={k:np.array(d[v],dtype=float) for k,v in keys.items()}
    a.update(H_fuel=np.array(data['K1']['Q_H_gen'],dtype=float),
             TV_fuel=np.array(data['K1']['Q_W_gen'],dtype=float),
             lighting=np.array(data['Z1-L1']['Qel_item'],dtype=float))
    return a


def read_own(archive,role,result):
    rs=rows(archive/(role+'-zones.csv.gz'))
    sr=rows(archive/(role+'-systems.csv.gz'))
    assert len(rs)==len(sr)==8760
    assert [int(r['hour_of_year']) for r in rs]==list(range(1,8761))
    assert [int(r['hour_of_year']) for r in sr]==list(range(1,8761))
    physical=gz(archive/(role+'-physical-input.json.gz'))['zones'][0]
    hours=physical['hours'][physical['warmup_hours']:]
    sv=gz(archive/'services.json.gz')['zones']['Z1']
    q=series(rs,'power_w')
    draw=np.array(sv['dhw_l'],dtype=float) if 'dhw_l' in sv else None
    # Retrieve the preserved actual draw from the explicit TV physical source.
    if draw is None:
        draw=np.array([r['dhw_kwh'] for r in sr],dtype=float)
        raise ValueError('Explicit hourly DHW draw not found; do not infer it from delivered heat')
    ha=(q>0)*13.6; wa=(draw>0)*3.
    a=dict(need=q,air=series(rs,'air_temperature_c'),radiant=series(rs,'radiant_temperature_c'),
           operative=series(rs,'operative_temperature_c'),
           natural_flow=np.array([h['airflow_m3_h'] for h in hours]),
           infiltration_flow=np.zeros(8760),
           H_fuel=series(sr,'heating_kwh')*1000-ha,
           TV_fuel=series(sr,'dhw_kwh')*1000-wa,
           lighting=series(sr,'lighting_kwh')*1000,
           auxiliary=ha+wa,total=series(sr,'delivered_kwh')*1000,
           primary=series(sr,'nonrenewable_primary_kwh')*1000)
    # Fail if an assumed source pump ownership differs from the actual ledger.
    system=result['cases'][role]['systems']
    assert abs(a['H_fuel'].sum()/1000-system['carrier_end_uses_kwh']['gas']['heating'])<1e-7
    assert abs(a['TV_fuel'].sum()/1000-system['carrier_end_uses_kwh']['gas']['dhw'])<1e-7
    assert abs(ha.sum()/1000-system['auxiliary_by_end_use_kwh']['heating'])<1e-7
    assert abs(wa.sum()/1000-system['auxiliary_by_end_use_kwh']['dhw'])<1e-7
    return a,np.array([h['month'] for h in hours])


def read_lt(block):
    mapping=dict(need='Energy need for heating [Wh]',air='Internal air temperature [C]',
        operative='Internal operative temperature [C]',outdoor_flow_display='Total flow of external air to zone [m3/h]',
        H_fuel='Energy use for heating [Wh]',TV_fuel='Energy use for hot water preparation [Wh]',
        lighting='Energy use for lighting (+ appliances) [Wh]',
        auxiliary='Energy use for auxiliary devices including warm/cold air transport [Wh]',
        total='Total energy use [Wh]',primary='Non-renewable primary energy use [Wh]')
    a={k:values(block,v) for k,v in mapping.items()}
    a['radiant']=2*a['operative']-a['air']
    return a


def compare(archive,dek,lt,out):
    out.mkdir(parents=True,exist_ok=False)
    result=js(archive/'result.json')
    input_lt,actual_lt,reference_lt=blocks(lt)
    books={};pairs={};months={};sources={str(lt):sha(lt)}
    for role,native in [('actual','actual'),('reference','reference-classification'),
                         ('reference_requirement','reference-requirement')]:
        own,month=read_own(archive,role,result)
        d=read_dek(dek/(native+'.xlsx'))
        l=read_lt(actual_lt if role=='actual' else reference_lt)
        parties=dict(rebuild=own,deksoft=d,energie_LT=l)
        books[role]={k:{metric:float(v.sum()/1000) for metric,v in a.items()
                       if metric in ['need','H_fuel','TV_fuel','lighting','auxiliary','total','primary']}
                     for k,a in parties.items()}
        pairs[role]={}
        for first,second in [('rebuild','deksoft'),('rebuild','energie_LT'),('deksoft','energie_LT')]:
            a,b=parties[first],parties[second];metrics={}
            for metric in sorted(a.keys()&b.keys()):
                diff=a[metric]-b[metric]
                energy=metric in ['need','H_fuel','TV_fuel','lighting','auxiliary','total','primary']
                metrics[metric]=dict(hours=8760,max_abs=float(abs(diff).max()),
                    rms=float(np.sqrt(np.mean(diff**2))),bias=float(diff.mean()),
                    sum_difference_kwh=float(diff.sum()/1000) if energy else None,
                    endpoint8760_first=float(a[metric][-1]),endpoint8760_second=float(b[metric][-1]),
                    monthly_difference_kwh=[float(diff[month==m].sum()/1000) for m in range(1,13)] if energy else None)
            pairs[role][first+' minus '+second]=metrics
        months[role]=[{ 'month':m,**{p:{k:float(v[month==m].sum()/1000) for k,v in a.items()
                            if k in ['need','H_fuel','TV_fuel','lighting','auxiliary','total','primary']}
                            for p,a in parties.items()}} for m in range(1,13)]
        for f in [archive/(role+'-zones.csv.gz'),archive/(role+'-systems.csv.gz'),dek/(native+'.xlsx')]:sources[str(f)]=sha(f)
    xml=ET.fromstring((dek/'enex.xml').read_bytes())
    xml_map={'delivered':'celkovaDodanaEnergie','nonrenewable_primary':'neobnovitelnaPrimarniEnergie',
             'heating':'vytapeni','dhw':'teplaVoda','lighting':'osvetleni','mean_u':'soucinitelProstupuTepla'}
    indicators={}
    for key,tag in xml_map.items():
        # These direct root children refer to actual indicators, not construction U.
        node=xml.find(tag)
        if node is None:raise ValueError('Missing native indicator '+tag)
        observed=float(node.text);own=result['indicators']['actual'][key]
        indicators[key]=dict(own=own['actual'],deksoft=observed,
            difference=own['actual']-observed,own_class=own['energy_class'],
            deksoft_class=node.attrib.get('zatrideni'),
            same_class=own['energy_class']==node.attrib.get('zatrideni'),
            xml_decimal_places=len(node.text.split('.')[1]) if '.' in node.text else 0)
    report=dict(case='SC1D0_COMMON_P023_SITE300_20261030',source004_sha256='7a47d84db287d0a581382d63868c69cb11818d8fb1aadfed6b4c7ddccdb8d379',
        actual_and_two_reference_roles=books,pairs=pairs,monthly=months,
        native_ENEX_indicator_comparison=indicators,
        strict_effective_input_equivalence=False,
        no_input_or_expected_result_fitting=True,source_and_raw_endpoints_retained=True,
        no_solver_calls=True,normative_acceptance=False,complete_penb_accepted=False,
        engineering_annual_target_kwh=3,engineering_target_is_normative_tolerance=False,
        limitations=['DEKSOFT native air balance uses0.33; source CSN altitude300 gives0.32684967474775983.',
                     'Energie LT altitude/internal warmup remain unproven; its output endpoint service fields repeat hour1.',
                     'LT exposes a single reference output; two own/dek roles are equal for this selected synthetic case only.',
                     'LT exported outdoor-temperature volume and DEK20C reference volume are distinct representations and are not compared as equal flow columns.',
                     'DEK hourly files do not directly expose auxiliary/total/primary; annual actual XML indicators compared separately.'],
        own_document_status=result['document_status'],own_pipeline_readiness=result.get('pipeline_readiness'),
        sources=sources)
    for f in [archive/'result.json',archive/'services.json.gz',dek/'enex.xml',Path(__file__)]:report['sources'][str(f)]=sha(f)
    (out/'comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(json.dumps({'annual':books,'indicators':indicators},ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ['archive','dek','lt','output']:p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args();compare(a.archive,a.dek,a.lt,a.output)
