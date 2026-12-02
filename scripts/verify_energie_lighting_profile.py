"""Separate MPO profile reconstruction from vendor lighting output validation.

The binary32 candidate diagnoses printed/native input precision only; it is
never installed as a normative rounding rule or calibrated against energy.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_climate,penb_profiles,penb_energie_lighting_replay,penb_energie_live
from backend.penb_energie_system_replay import blocks,number,comparison


def verify(out):
    penb_energie_live.verified()
    source=blocks();header,rows=source[0]
    profile=penb_profiles.expand('Obyt2')
    required=[h['illuminance_lx']*h['lighting_usage'] for h in profile['hours']]
    design=profile['design_occupancy_m2_unit']
    exact=[1-design/h['occupancy_m2_person'] for h in profile['hours']]
    printed_double=[1-design/round(h['occupancy_m2_person'],2) for h in profile['hours']]
    printed_single=[float(np.float32(1)-np.float32(design)/np.float32(round(h['occupancy_m2_person'],2))) for h in profile['hours']]
    def input_check(values,column,half_unit):
        expected=[number(r[column]) for r in rows]
        differences=[i+1 for i,(a,b) in enumerate(zip(values,expected)) if abs(a-b)>half_unit+1e-12]
        return dict(hours=8760,matching_hours=8760-len(differences),first_differences=differences[:12],
            maximum_absolute_difference=max(abs(a-b) for a,b in zip(values,expected)),
            printed_half_unit=half_unit,independent_energy_output_validation=False)
    cases={}
    for label,(out_header,out_rows) in zip(['actual','reference'],source[1:]):
        own_rows=[list(r) for r in rows]
        for n,r in enumerate(own_rows):r[6]=repr(required[n]);r[65]=repr(exact[n])
        # All required-lux/absence inputs are generated from original MPO
        # source profiles here, with no copied vendor lighting input cells.
        result=penb_energie_lighting_replay.calculate((header,own_rows),label)
        values=np.array([h['total_wh'] for h in result['result']['hourly']])
        target=np.array([number(r[out_header.index('Energy use for lighting (+ appliances) [Wh]')]) for r in out_rows])
        cases[label]=comparison('lighting_from_original_MPO_profile',values,target,.0005,
            source='Half printed 0.001Wh output unit; full precision original profile without vendor FA substitution',
            conditional_inputs=['declared_native_daylight_percent_and_power','MPO_required_lux_and_occupancy','MPO_illuminance'])
    report=dict(status='profile_precision_diagnosis',can_issue=False,
        required_lux=input_check(required,6,1e-12),absence_full_precision=input_check(exact,65,.5e-7),
        absence_two_decimal_density_double=input_check(printed_double,65,.5e-7),
        absence_two_decimal_density_binary32=input_check(printed_single,65,.5e-7),
        candidate_is_proven_native_internal_arithmetic=False,
        candidate_is_normative_rounding_rule=False,engine_changed=False,
        source_profile_sha256=penb_profiles.PROFILE_SHA,source_climate_sha256=penb_climate.EXPECTED_SHA256,
        cases=cases,
        reason='Požadované lx se shodují ve všech hodinách, ale nativní absence se v 1575 hodinách liší od plné přesnosti původního profilu MPO.',
        proposed_resolution='Ověřit přesnost převodu nativní hustoty obsazenosti, přičemž variantu s dvoumístným vstupem a binary32 ponechat pouze diagnostickou a neměnit normový profil podle výsledků výrobce.')
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ['cases']},ensure_ascii=False))
    print(json.dumps({k:{x:v[x] for x in ['matching_hours','annual_difference_kwh']} for k,v in cases.items()}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();verify(a.output)
