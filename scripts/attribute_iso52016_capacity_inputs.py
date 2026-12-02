"""Source attribution only: never replaces the current standard inputs/targets.

The prescribed class inputs are preserved. Alternative physical layer sums are
independently calculated from tables23/24; a separately labelled old D pattern
tests EPB comment31 and cannot be used by the production calculation.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_hourly as solver

def run(out):
    data=ROOT/'validation/penb/iso52016-current-2026-10-19'
    manifest=json.loads((data/'source.json').read_text())
    base_nodes=solver._nodes
    def draft_d(surface):
        mass,links=base_nodes(surface)
        if surface.kind=='opaque' and surface.mass_class=='D':
            mass=surface.capacity_j_m2k*np.array([0,.25,.5,.25,0])
        return mass,links
    layers={
        'light_wall':[(.012,950,840),(.066,12,840),(.009,530,900)],
        'heavy_wall':[(.1,1400,1000),(.0615,10,1400),(.009,530,900)],
        'roof':[(.01,950,840),(.1118,12,840),(.019,530,900)],
        'light_floor':[(.025,650,1200)],'heavy_floor':[(.08,1400,1000)]}
    sums={k:sum(t*r*c for t,r,c in v) for k,v in layers.items()}
    results=[]
    for item in manifest['cases']:
        raw=json.loads(gzip.decompress((data/item['input_file']).read_bytes()))
        for mode in ['prescribed_classes','physical_layer_sums','physical_layer_sums_draft_D_diagnostic']:
            c=solver.HourlyZone.model_validate(raw)
            if mode!='prescribed_classes':
                for s in c.surfaces:
                    if s.kind=='window':continue
                    key=('heavy_' if item['id'].startswith('9') else 'light_')+('floor' if s.id=='floor' else 'wall')
                    s.capacity_j_m2k=sums['roof' if s.id=='roof' else key]
            solver._nodes=draft_d if mode.endswith('diagnostic') else base_nodes
            try:r=solver.calculate(c,include_hourly=True)
            finally:solver._nodes=base_nodes
            results.append(dict(case=item['id'],mode=mode,input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
                capacities_j_m2k={s.id:s.capacity_j_m2k for s in c.surfaces},
                heating_kwh=r['annual_heating_need_kwh'],cooling_kwh=r['annual_cooling_need_kwh'],
                mean_operative_c=float(np.mean([h['operative_temperature_c'] for h in r['hourly']])),
                peak_heating_w=max(h['power_w'] for h in r['hourly']),peak_cooling_w=-min(h['power_w'] for h in r['hourly']),
                monthly=r['monthly'],january04=r['hourly'][72:96]))
            print(item['id'],mode,results[-1]['heating_kwh'],results[-1]['cooling_kwh'],flush=True)
    value=dict(scope='Provenance of current-standard published result conflicts, not a replacement acceptance suite',
        prescribed_inputs_unchanged=True,published_targets_unchanged=True,production_solver_modified=False,
        current_normative_acceptance=False,can_issue=False,
        physical_layer_source='Authenticated CSN508210 tables23/24; mass=sum(thickness*density*heat_capacity), insulation under floor has zero capacity',
        layers=layers,calculated_layer_capacities_j_m2k=sums,
        draft_pattern_is_historical_attribution_only=True,results=results)
    if out.exists():raise ValueError('Use a fresh evidence destination')
    out.parent.mkdir(exist_ok=True,parents=True);out.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    run(p.parse_args().output)
