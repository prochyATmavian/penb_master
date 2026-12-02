"""Compare every hour/node/heat flow, preserving original printed targets.

Uses CPython observation of a completed production timestep; neither solver
nor its input is monkeypatched. Raw public-peer outputs must already exist.
"""
import argparse
import csv
import gzip
import hashlib
import inspect
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_hourly as solver
from backend.penb_hourly_trace import trace_hour
from backend.epb_arithmetic import fractions


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def compare_case(case_id, campaign):
    original=ROOT/'validation/penb/iso52016-current-2026-10-19'/f'{case_id}-input.json.gz'
    peer=campaign/f'peer-{case_id}'
    meta=json.loads((peer/'summary.json').read_text())
    if meta['input_sha256']!=digest(original):raise ValueError('Not the same source input.')
    other=json.loads(gzip.decompress((peer/'nodes.json.gz').read_bytes()))
    if len(other)!=8760 or [r['hour'] for r in other]!=list(range(8760)):
        raise ValueError('Missing, unordered or duplicated peer hours.')
    case=solver.HourlyZone.model_validate(json.loads(gzip.decompress(original.read_bytes())))
    out=campaign/f'comparison-{case_id}'
    out.mkdir(exist_ok=False)
    maxima=dict(power_w=0.,air_k=0.,surface_node_k=0.,conduction_w=0.,
        exterior_convection_w=0.,exterior_radiation_w=0.,absorbed_solar_w=0.,
        interior_convection_w=0.,interior_radiation_w=0.,storage_w=0.,
        peer_source_gain_w=0.,peer_source_solar_w=0.,peer_source_hve_w_k=0.,
        production_node_balance_w=0.)
    first_failure=None;compared=0;nodes_compared=0;links_compared=0
    source_lines,first_line=inspect.getsourcelines(solver.calculate)
    # The assignment happens after the hour has been solved and checked,
    # and before the previous state is overwritten.
    observation=first_line+next(i for i,line in enumerate(source_lines) if line.strip()=='old = actual')
    fields=['hour_of_year','month','hour_ending','own_power_w','peer_power_w','difference_w',
            'own_air_c','peer_air_c','maximum_node_difference_k','maximum_conduction_difference_w']
    cf=(out/'hourly-comparison.csv').open('w',newline='')
    writer=csv.DictWriter(cf,fieldnames=fields);writer.writeheader()
    trace_file=gzip.open(out/'nodal-flows.jsonl.gz','wt',encoding='utf-8')
    def observe(frame,event,arg):
        nonlocal compared,first_failure,nodes_compared,links_compared
        if frame.f_code is not solver.calculate.__code__:return None
        if event!='line' or frame.f_lineno!=observation:return observe
        loc=frame.f_locals;n=int(loc['annual_hour_index'])
        if n<0:return observe
        p=other[n];h=loc['hour'];actual=loc['actual'];old=loc['old']
        if compared!=n:raise ArithmeticError('Observation skipped an hour.')
        if set(p['nodes'])!={s.id for s in case.surfaces}:raise ValueError('Different peer surfaces.')
        temp=np.empty_like(actual);temp[0]=p['air_c']
        old_peer=np.full_like(actual,np.nan)
        old_peer[0]=other[n-1]['air_c'] if n else old[0]
        for s,a,b in zip(case.surfaces,loc['first'],loc['last']):
            if len(p['nodes'][s.id])!=b-a+1:raise ValueError('Different node topology.')
            temp[a:b+1]=p['nodes'][s.id]
            old_peer[a:b+1]=other[n-1]['nodes'][s.id] if n else old[a:b+1]
        node_error=float(np.max(abs(actual-temp)));power_error=abs(float(loc['power'])-p['hvac_w'])
        maxima['power_w']=max(maxima['power_w'],power_error)
        maxima['air_k']=max(maxima['air_k'],abs(float(actual[0])-p['air_c']))
        maxima['surface_node_k']=max(maxima['surface_node_k'],node_error)
        nodes_compared+=len(actual)-1
        params=dict(case=case,hour=h,annual_hour_index=n,surfaces=case.surfaces,
            first=loc['first'],last=loc['last'],capacity=loc['capacity'],
            fractions_internal=fractions(case.internal_convective_fraction,'conservative_binary64',internal=True),
            fractions_solar=fractions(case.solar_convective_fraction,'conservative_binary64'),
            fractions_hvac=fractions(case.heating_convective_fraction if loc['power']>=0 else case.cooling_convective_fraction,'conservative_binary64'))
        own_trace=trace_hour(**params,actual=actual,old=old,power=loc['power'])
        peer_trace=trace_hour(**params,actual=temp,old=old_peer,power=p['hvac_w'])
        maxima['production_node_balance_w']=max(maxima['production_node_balance_w'],own_trace['maximum_node_balance_error_w'])
        flows=[];hour_link_error=0.
        for left,right in zip(own_trace['surfaces'],peer_trace['surfaces']):
            links_compared+=len(left['conduction_towards_inside_w'])
            err=max(abs(a-b) for a,b in zip(left['conduction_towards_inside_w'],right['conduction_towards_inside_w']))
            maxima['conduction_w']=max(maxima['conduction_w'],err);hour_link_error=max(hour_link_error,err)
            for metric,key in [('exterior_convection_w','exterior_convection_w'),
                ('exterior_radiation_w','exterior_radiation_w'),('absorbed_solar_w','absorbed_solar_w'),
                ('interior_convection_w','convection_to_air_w'),('interior_radiation_w','interior_radiation_into_surface_w')]:
                maxima[metric]=max(maxima[metric],abs(left[key]-right[key]))
            if n:
                maxima['storage_w']=max(maxima['storage_w'],max(abs(a-b) for a,b in zip(left['node_storage_w'],right['node_storage_w'])))
            flows.append(dict(surface_id=left['surface_id'],own=left,peer=right))
        for metric,key,expected in [
            ('peer_source_gain_w','internal_gain_w',h.internal_gains_w),
            ('peer_source_solar_w','transmitted_solar_w',own_trace['transmitted_solar_w']),
            ('peer_source_hve_w_k','hve_w_k',h.airflow_m3_h*case.air_capacity_wh_m3k)]:
            maxima[metric]=max(maxima[metric],abs(p[key]-expected))
        if (case.heating_capacity_w and p['heating_setpoint_c']!=h.heating_setpoint_c
                or case.cooling_capacity_w and p['cooling_setpoint_c']!=h.cooling_setpoint_c):
            raise ValueError('Peer thermostat schedule differs.')
        if first_failure is None and (power_error>1e-6 or node_error>1e-8):
            first_failure=dict(hour_of_year=n+1,power_difference_w=power_error,node_difference_k=node_error)
        writer.writerow(dict(hour_of_year=n+1,month=h.month,hour_ending=h.hour_ending,
            own_power_w=loc['power'],peer_power_w=p['hvac_w'],difference_w=float(loc['power'])-p['hvac_w'],
            own_air_c=float(actual[0]),peer_air_c=p['air_c'],maximum_node_difference_k=node_error,
            maximum_conduction_difference_w=hour_link_error))
        trace_file.write(json.dumps(dict(hour_of_year=n+1,air_own=own_trace,peer_air_c=p['air_c'],surfaces=flows),separators=(',',':'))+'\n')
        compared+=1
        return observe
    try:
        if sys.gettrace() is not None:raise RuntimeError('Do not overwrite an active debugger.')
        sys.settrace(observe)
        result=solver.calculate(case)
    finally:
        sys.settrace(None);cf.close();trace_file.close()
    if compared!=8760:raise ArithmeticError('Incomplete annual observation.')
    (out/'own-result.json.gz').write_bytes(gzip.compress(json.dumps(result,separators=(',',':')).encode(),mtime=0))
    targets=json.loads((ROOT/'validation/penb/iso52016-current-2026-10-19/published-targets.json').read_text())
    table=[]
    if case_id in targets['controlled_cases']:
        j=targets['controlled_cases'].index(case_id)
        for n,h in enumerate(result['hourly'][72:96]):
            expected=targets['january4_power_w_rows'][n][j]
            table.append(dict(hour_ending=n+1,own_w=h['power_w'],peer_w=other[72+n]['hvac_w'],
                published_w=expected,difference_w=h['power_w']-expected,
                within_printed_precision=abs(h['power_w']-expected)<.5))
    m=dict(case=case_id,input_sha256=digest(original),producer_sha256=digest(Path(__file__)),
        implementation_sha256=solver.IMPLEMENTATION_SHA256,
        peer_input_contract=meta,hours=compared,surface_nodes_compared=nodes_compared,
        conduction_links_compared=links_compared,maxima=maxima,first_numerical_disagreement=first_failure,
        independent_equations_agree=first_failure is None,
        annual_heating_kwh=result['annual_heating_need_kwh'],annual_cooling_kwh=result['annual_cooling_need_kwh'],
        january04_published_comparisons=table,
        first_printed_disagreement=next((r for r in table if not r['within_printed_precision']),None),
        normative_tolerance=None,numerical_limits_are_not_normative=True,
        flow_postprocessing_shared=True,initial_peer_storage_hour_not_independently_compared=True,
        original_inputs_and_targets_unchanged=True,production_solver_modified=False,
        normative_source_interpretation_accepted=False,can_issue=False)
    (out/'summary.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in m.items() if k not in ['january04_published_comparisons','peer_input_contract']},ensure_ascii=False),flush=True)
    return m


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign',type=Path,required=True)
    p.add_argument('--cases',nargs='+',default=['940','600','640','900','600FF','900FF'])
    a=p.parse_args();reports=[compare_case(c,a.campaign.resolve()) for c in a.cases]
    (a.campaign/'hourly-peer-summary.json').write_text(json.dumps(dict(cases=reports,
        hours=sum(r['hours'] for r in reports),all_independent_equations_agree=all(r['independent_equations_agree'] for r in reports),
        printed_targets_are_not_oracle=True,full_penb_validated=False),ensure_ascii=False,indent=2)+'\n')
