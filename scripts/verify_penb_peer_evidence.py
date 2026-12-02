"""Verify independent hourly evidence; never converts agreement to PENB approval.

Checks complete ordered time series, every surface node and conduction link,
current source/input hashes and original printed comparisons independently of
the comparison summary flags. No thermal solver is run or modified here.
"""
import argparse
import csv
import gzip
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CASES=('940','600','640','900','600FF','900FF')
DATA=ROOT/'validation/penb/iso52016-current-2026-10-19'


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(p.read_text())
def loadz(p):return json.loads(gzip.decompress(p.read_bytes()))


def finite_array(value,count,label):
    if not isinstance(value,list) or len(value)!=count:
        raise ValueError('Incomplete node/link array: '+label)
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in value):
        raise ValueError('Non-finite node/link value: '+label)
    return value


def check_step(row,number,layout):
    if row['hour_of_year']!=number:raise ValueError('Missing, duplicated or unordered hour')
    entries=row['surfaces']
    ids=[s['surface_id'] for s in entries]
    if len(ids)!=len(set(ids)) or set(ids)!=set(layout):raise ValueError('Missing or duplicated surface')
    maximum=dict(surface_node_k=0.,conduction_w=0.)
    for entry in entries:
        sid=entry['surface_id'];n=layout[sid]
        for field,count,key in [('node_temperature_c',n,'surface_node_k'),
                                ('conduction_towards_inside_w',n-1,'conduction_w')]:
            a=finite_array(entry['own'][field],count,sid+'/'+field)
            b=finite_array(entry['peer'][field],count,sid+'/'+field)
            maximum[key]=max(maximum[key],*(abs(x-y) for x,y in zip(a,b)))
    return maximum


def printed_comparisons(case,r,target):
    rows=[];j=target['all_cases'].index(case)
    ts=[h['operative_temperature_c'] for h in r['hourly']]
    powers=[h['power_w'] for h in r['hourly']]
    def add(metric,own,expected,decimals):
        rows.append(dict(case=case,metric=metric,calculated=own,published=expected,
            difference=own-expected,within_printed_precision=abs(own-expected)<.5*10**-decimals,
            numerical_acceptance_tolerance=None,solved=False))
    offset=0
    for n,hours in enumerate([744,672,744,720,744,720,744,744,720,744,720,744]):
        add(f'month{n+1:02}.mean_operative_c',math.fsum(ts[offset:offset+hours])/hours,
            target['monthly_mean_operative_c_rows'][n][j],1);offset+=hours
    add('annual_mean_operative_c',math.fsum(ts)/8760,target['annual_mean_operative_c'][j],1)
    if case in target['controlled_cases']:
        k=target['controlled_cases'].index(case)
        for service in ['heating','cooling']:
            add('annual_'+service+'_kwh',r['annual_'+service+'_need_kwh'],target['annual_'+service+'_kwh'][k],0)
            for n,month in enumerate(r['monthly']):
                add(f'month{n+1:02}.'+service+'_kwh',month[service+'_need_kwh'],target['monthly_'+service+'_kwh_rows'][n][k],0)
            add('peak_'+service+'_w',max(powers) if service=='heating' else -min(powers),target['peak_'+service+'_w'][k],0)
        for n,v in enumerate(target['january4_power_w_rows']):add(f'January_04.hour{n+1:02}.power_w',powers[72+n],v[k],0)
    else:
        k=target['free_floating_cases'].index(case)
        for key,v in [('maximum',max(ts)),('minimum',min(ts)),('mean',math.fsum(ts)/8760)]:
            add('free_floating_'+key+'_c',v,target['free_floating_'+key+'_c'][k],1)
        for n,v in enumerate(target['january4_ff_operative_c_rows']):add(f'January_04.hour{n+1:02}.operative_c',ts[72+n],v[k],1 if k==0 else 2)
    return rows


def required_hourly_reports(result):
    """ISO 52016-1 §7.2.4 reports, independently of printed target coverage.

    Printed tables 33/34 only provide January values. July is nevertheless
    a required report, so absence of a published July target is not a pass.
    Hour numbers denote the ending hour, matching the original annual trace.
    """
    hours = result['hourly']
    if len(hours) != 8760:
        raise ValueError('Required daily reports need one complete non-leap year')
    reports = {}
    origin = datetime(2001, 1, 1)
    for month, day, label in [(1, 4, 'January_04'), (7, 27, 'July_27')]:
        offset = (datetime(2001, month, day) - origin).days * 24
        rows = []
        for hour, sample in enumerate(hours[offset:offset+24], 1):
            power = sample['power_w']; operative = sample['operative_temperature_c']
            if not all(isinstance(v, (float, int)) and not isinstance(v, bool)
                       and math.isfinite(v) for v in [power, operative]):
                raise ValueError('Non-finite required daily report')
            rows.append(dict(hour_ending=hour, hour_of_year=offset+hour,
                power_w=power, heating_need_kwh=max(power, 0.)/1000,
                cooling_need_kwh=max(-power, 0.)/1000,
                operative_temperature_c=operative))
        reports[label] = dict(month=month, day=day, hours=rows,
            heating_need_kwh=math.fsum(r['heating_need_kwh'] for r in rows),
            cooling_need_kwh=math.fsum(r['cooling_need_kwh'] for r in rows),
            printed_targets_available=label == 'January_04',
            normative_acceptance_established=False)
    return reports


def verify(campaign):
    source=load(DATA/'source.json');target=load(DATA/source['targets_file'])
    if sha(DATA/source['targets_file'])!=source['targets_sha256']:raise ValueError('Original printed targets changed')
    if sha((DATA/source['climate_file']).resolve())!=source['climate_sha256']:raise ValueError('Original climate changed')
    expected={c['id']:c['input_sha256'] for c in source['cases']}
    summary=[];ledger=[];files={}
    for case in CASES:
        original=DATA/f'{case}-input.json.gz';raw=loadz(original)
        if sha(original)!=expected[case]:raise ValueError('Original source input changed: '+case)
        folder=campaign/f'comparison-{case}';peer=campaign/f'peer-{case}'
        c=load(folder/'summary.json');p=load(peer/'summary.json')
        for field,path in [('producer_sha256',ROOT/'scripts/compare_iso_hourly_peer.py')]:
            if c[field]!=sha(path):raise ValueError('Comparison producer changed: '+case)
        for field,path in [('adapter_sha256',ROOT/'scripts/diagnose_iso_hourly_peer.py'),
            ('peer_utils_sha256',ROOT/'validation/penb/pybuildingenergy-2.1.0/source/src/pybuildingenergy/source/utils.py')]:
            if p[field]!=sha(path):raise ValueError('Peer producer changed: '+case+'/'+field)
        if c['input_sha256']!=expected[case] or p['input_sha256']!=expected[case]:raise ValueError('Not identical inputs')
        implementation=hashlib.sha256((ROOT/'backend/penb_hourly.py').read_bytes()+
            sha(ROOT/'backend/epb_arithmetic.py').encode()+sha(ROOT/'backend/penb_hourly_trace.py').encode()).hexdigest()
        if c['implementation_sha256']!=implementation:raise ValueError('Thermal implementation changed')
        r=loadz(folder/'own-result.json.gz')
        if len(r['hourly'])!=8760:raise ValueError('Incomplete own result')
        layout={s['id']:2 if s['kind']=='window' else 5 for s in raw['surfaces']}
        node_max=link_max=0.;hours=0
        with gzip.open(folder/'nodal-flows.jsonl.gz','rt') as f:
            for hours,line in enumerate(f,1):
                maxima=check_step(json.loads(line),hours,layout)
                node_max=max(node_max,maxima['surface_node_k']);link_max=max(link_max,maxima['conduction_w'])
        if hours!=8760:raise ValueError('Incomplete nodal evidence')
        with (peer/'hourly.csv').open() as f:peer_hours=list(csv.DictReader(f))
        if len(peer_hours)!=8760:raise ValueError('Incomplete independent result')
        power=max(abs(a['power_w']-float(b['Q_HC'])) for a,b in zip(r['hourly'],peer_hours))
        air=max(abs(a['air_temperature_c']-float(b['T_air'])) for a,b in zip(r['hourly'],peer_hours))
        if not all(math.isfinite(v) for v in [power,air,node_max,link_max]):raise ValueError('Non-finite comparison')
        if max(power,link_max)>1e-6 or max(air,node_max)>1e-8:raise ArithmeticError('Independent numerical disagreement')
        summary.append(dict(case=case,hours=hours,surface_nodes=hours*sum(layout.values()),
            conduction_links=hours*sum(n-1 for n in layout.values()),maximum_power_w=power,
            maximum_air_k=air,maximum_surface_node_k=node_max,maximum_conduction_w=link_max,
            annual_heating_kwh=r['annual_heating_need_kwh'],annual_cooling_kwh=r['annual_cooling_need_kwh'],
            required_daily_reports=required_hourly_reports(r),
            independent_numerical_comparison_passed=True,source_transcription_verified_independently=False,
            original_targets_accepted=False))
        ledger.extend(printed_comparisons(case,r,target))
        for root in [peer,folder]:
            for path in root.rglob('*'):
                if path.is_file():files[str(path.relative_to(ROOT))]=sha(path)
    result=dict(cases=summary,hours=sum(c['hours'] for c in summary),
        surface_nodes=sum(c['surface_nodes'] for c in summary),conduction_links=sum(c['conduction_links'] for c in summary),
        independent_numerical_comparison_passed=True,shared_source_input_transcription=True,
        reconstruction_of_flows_shared=True,first_storage_hour_uses_shared_previous_state=True,
        published_comparisons=len(ledger),outside_printed_precision=sum(not v['within_printed_precision'] for v in ledger),
        comparisons_are_not_independent_bug_count=True,normative_acceptance_tolerance=None,
        printed_targets_sha256=source['targets_sha256'],original_inputs_and_targets_unchanged=True,
        whole_penb_validated=False,can_issue=False,ledger=ledger,files=files)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--campaign',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise ValueError('Use a fresh evidence destination')
    r=verify(a.campaign.resolve());a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in r.items() if k not in ['ledger','files','cases']}))
