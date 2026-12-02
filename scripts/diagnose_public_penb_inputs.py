"""One-factor attribution of corrections to the public-house working input.

Neither published energy consumption nor an acceptance target is read.
The preliminary and corrected source calculations are preserved unchanged.
"""
import argparse
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building


def read(p):return json.loads(gzip.decompress(p.read_bytes()))
def run(campaign,out):
    if out.exists():raise ValueError('Use a fresh attribution destination')
    out.mkdir()
    before=read(campaign/'public-calculation/actual-input.json.gz')
    after=read(campaign/'public-calculation-v2/actual-input.json.gz')
    a=copy.deepcopy(before);b=copy.deepcopy(after)
    for doc in [a,b]:
        for h in doc['zones'][0]['hours']:
            h.pop('airflow_m3_h');h.pop('internal_gains_w')
    if a!=b:raise ValueError('More than the two declared thermal inputs changed')
    rows=[]
    for changes in ['ventilation_only','lighting_only']:
        c=copy.deepcopy(before)
        field='airflow_m3_h' if changes=='ventilation_only' else 'internal_gains_w'
        for h,new in zip(c['zones'][0]['hours'],after['zones'][0]['hours']):h[field]=new[field]
        encoded=json.dumps(c,separators=(',',':')).encode()
        (out/(changes+'-input.json.gz')).write_bytes(gzip.compress(encoded,mtime=0))
        r=epb_building.calculate(epb_building.Building.model_validate(c),include_hourly=False)
        (out/(changes+'-result.json')).write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
        rows.append(dict(change=changes,heating_need_kwh=r['annual_heating_need_kwh'],
            input_sha256=hashlib.sha256(encoded).hexdigest()))
        print(changes,r['annual_heating_need_kwh'],flush=True)
    def thermal(folder):return read(campaign/folder/'actual-result.json.gz')['thermal']['annual_heating_need_kwh']
    old,new=thermal('public-calculation'),thermal('public-calculation-v2')
    total=new-old;v=rows[0]['heating_need_kwh']-old;l=rows[1]['heating_need_kwh']-old
    result=dict(baseline_kwh=old,corrected_kwh=new,total_change_kwh=total,
        ventilation_only_change_kwh=v,lighting_only_change_kwh=l,
        interaction_kwh=total-v-l,cases=rows,
        changes_selected_from_physical_inputs_not_energy_results=True,
        published_energy_targets_read=False,thermal_kernel_modified=False,
        whole_penb_validated=False,can_issue=False)
    (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--campaign',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.campaign.resolve(),a.output.resolve())
