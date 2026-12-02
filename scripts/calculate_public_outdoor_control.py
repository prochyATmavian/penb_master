"""Prospective isolation of basement coupling, not a physical house scenario.

Only the two former ground elements become outdoor opaque surfaces in both
programs. Geometry, nominal U, capacity, schedules, gains and remaining
envelope are preserved. Alternative exterior-film conventions and air heat
capacities are explicit diagnostics, never fitted production defaults.
"""
import argparse, copy, gzip, hashlib, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building


def run(base, output):
    output.mkdir(parents=True,exist_ok=False)
    original=json.loads(gzip.decompress(base.read_bytes()))
    summary=dict(purpose=__doc__,native_outputs_used_as_operands=False,
        base_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),
        producer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        implementation_sha256=epb_building.IMPLEMENTATION_SHA256,variants={},can_issue=False)
    for films,cp in [('nodal',.3364511111111111),('declared_6946',.3364511111111111),('nodal',.33),('declared_6946',.33)]:
        raw=copy.deepcopy(original);z=raw['zones'][0];z['ground']=None;z['air_capacity_wh_m3k']=cp
        for s in z['surfaces']:
            if s['boundary']!='ground':continue
            wall=s['ground_role']=='wall';u=.176 if wall else .111
            rsi=(.13 if wall else .17) if films=='declared_6946' else 1/(s['hci_w_m2k']+s['hri_w_m2k'])
            rse=.04 if films=='declared_6946' else 1/24.14
            s.update(boundary='outdoors',ground_role=None,resistance_m2k_w=1/u-rsi-rse,
                sky_view=.5 if wall else 0.,solar_absorptance=0.,window_solar_transmittance=0.,solar_plane='HOR')
        name=films+('_cp033' if cp==.33 else '_cp033645')
        model=epb_building.Building.model_validate(raw)
        (output/(name+'-input.json.gz')).write_bytes(gzip.compress(model.model_dump_json().encode(),mtime=0))
        r=epb_building.calculate(model,include_hourly=True)
        (output/(name+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(r,separators=(',',':')).encode(),mtime=0))
        summary['variants'][name]=dict(heating_need_kwh=r['annual_heating_need_kwh'],
            maximum_energy_balance_error_w=r['maximum_whole_zone_balance_error_w'])
        print(name,summary['variants'][name],flush=True)
    (output/'prospective.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--base',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.base,a.output)
