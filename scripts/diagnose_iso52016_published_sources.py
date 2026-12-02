"""Forensic reproduction of documented source defects, NEVER acceptance.

Current norm inputs, solver and targets remain unmodified. Historical nodal
patterns are a separately labelled hypothesis derived from EPB comment31;
the erroneous 1.453 W/m2 gain is documented in the 2026 application guide.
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


def diagnose(out):
    data=ROOT/'validation/penb/iso52016-current-2026-10-19'
    metadata=json.loads((data/'source.json').read_text())
    current_nodes=solver._nodes
    # Exact old distributions need a separately verified old equation source;
    # these hypotheses do not become new normative targets or engine choices.
    old_patterns=dict(I=[0,0,0,1,0],E=[0,1,0,0,0],IE=[0,.5,0,.5,0],
                      D=[0,.25,.5,.25,0],M=[0,0,1,0,0])
    def diagnostic_nodes(surface):
        mass,conductance=current_nodes(surface)
        if surface.kind=='opaque':mass=surface.capacity_j_m2k*np.array(old_patterns[surface.mass_class])
        return mass,conductance
    cases=[]
    for entry in metadata['cases']:
        raw=json.loads(gzip.decompress((data/entry['input_file']).read_bytes()))
        variants=[]
        for gain_mode,nodes_mode in [('current_200W','current'),('published_1.453W_m2','current'),
                                     ('current_200W','historical_hypothesis'),('published_1.453W_m2','historical_hypothesis')]:
            case=solver.HourlyZone.model_validate(raw)
            if gain_mode.startswith('published'):
                for hour in case.hours:hour.internal_gains_w=1.453*case.floor_area_m2
            solver._nodes=current_nodes if nodes_mode=='current' else diagnostic_nodes
            try:r=solver.calculate(case,include_hourly=True)
            finally:solver._nodes=current_nodes
            variants.append(dict(gain_mode=gain_mode,nodes_mode=nodes_mode,
                heating_kwh=r['annual_heating_need_kwh'],cooling_kwh=r['annual_cooling_need_kwh'],
                operative_mean_c=float(np.mean([h['operative_temperature_c'] for h in r['hourly']])),
                peak_heating_w=max(h['power_w'] for h in r['hourly']),
                peak_cooling_w=-min(h['power_w'] for h in r['hourly'])))
        cases.append(dict(id=entry['id'],variants=variants))
    result=dict(scope='Source-error attribution only, not historical norm acceptance or normative-engine calibration',
        current_solver_implementation_sha256=solver.IMPLEMENTATION_SHA256,
        original_inputs_unchanged=True,original_targets_unchanged=True,normative_acceptance=False,
        historical_distribution_is_hypothesis=True,
        documented_wrong_gain_w_m2=1.453,correct_normative_total_gain_w=200,
        source_guide_sha256=hashlib.sha256((ROOT/'validation/penb/iso52016-source-issues-2022/application-guide.pdf').read_bytes()).hexdigest(),cases=cases)
    out.parent.mkdir(exist_ok=True,parents=True);out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    for c in cases:print(c['id'],json.dumps(c['variants']))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();diagnose(a.output)
