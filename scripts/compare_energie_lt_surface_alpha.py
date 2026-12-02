"""Diagnostic alpha experiment, preserving native input drift and all targets.

The native example has no actual-window solar input, sky delta=0 and n50=0.
Its 70 reported profile columns are inputs; native energy need is read only
after our independent thermal calculation. Rounded surface U is a separate
source interpretation, never selected automatically because of agreement.
"""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import verify_energie_lt_thermal as source
from backend import epb_building as kernel,penb_energie_system_replay as native


def read(path):
    records=list(csv.reader(path.read_text(encoding='cp1250').splitlines(),delimiter=';'))
    starts=[i for i,r in enumerate(records) if r and r[0]=='Hour'];result=[]
    if len(starts)!=3:raise ValueError('Three native input/actual/reference tables required')
    for start,end in zip(starts,starts[1:]+[len(records)]):
        rows=[r for r in records[start+1:end] if r and r[0].isdigit()]
        if [r[0] for r in rows]!=[str(i) for i in range(1,8761)]:raise ValueError('Incomplete native year')
        result.append((records[start],rows))
    return result


def run(files,out):
    out.mkdir(parents=True,exist_ok=True)
    if list(out.iterdir()):raise ValueError('Use an empty diagnostic destination')
    path=files/'Demo LT 2026_HodinovaData_Zona01.csv';blocks=read(path)
    original=native.blocks();previous=read(ROOT/'artifacts/penb-thermal-cause-2026-10-21/native-no-window-solar-sky0/files'/path.name)
    if blocks[0][0]!=previous[0][0]:raise ValueError('Controlled native header changed')
    if blocks[0][0][:64]!=original[0][0][:64] or blocks[0][0][65:67]!=original[0][0][65:67]:
        raise ValueError('A consumed source profile column changed')
    if (original[0][0][64],blocks[0][0][64])!=('Natural ventilation: total air flow [m3/h]',
            'Natural ventilation: total air flow in [m3/h]'):
        raise ValueError('Unreviewed total-inflow header change')
    if blocks[0][1]!=previous[0][1]:raise ValueError('Profile drift prevents this comparison')
    results=[]
    for label,idx in [('actual',1),('reference',2)]:
        modes=['physical_layer_R','declared_saved_surface_U'] if label=='actual' else ['reference_R']
        for mode in modes:
            case,_,_=source.build(label,attic_method='capacitive_coupled',
                input_block=(original[0][0],blocks[0][1]))
            # The declared sky-temperature difference is a GLOBAL boundary,
            # including the separately modelled unconditioned attic.
            for zone in case.zones:zone.sky_temperature_difference_k=0
            for s in case.zones[0].surfaces:
                if s.kind=='window' and label=='actual':s.window_solar_transmittance=0
                elif s.kind=='opaque' and s.boundary=='outdoors':
                    s.solar_absorptance=0
                    if mode=='declared_saved_surface_U':
                        s.resistance_m2k_w=1/(.2 if s.id.startswith('plinth') else .16)-.17
            stem=label+'-'+mode
            (out/(stem+'-input.json.gz')).write_bytes(gzip.compress(case.model_dump_json().encode(),mtime=0))
            calculated=kernel.calculate(case,include_hourly=True)
            q=np.array([h['zones']['RD']['power_w'] for h in calculated['hourly']])
            # Expected power is deliberately not supplied to the solver.
            header,rows=blocks[idx];col=header.index('Energy need for heating [Wh]')
            expected=np.array([native.number(r[col]) for r in rows]);error=q-expected
            row=dict(case=label,variant=mode,our_need_kwh=float(q.sum()/1000),
                vendor_need_kwh=float(expected.sum()/1000),difference_percent=float(100*error.sum()/expected.sum()),
                rms_hourly_difference_w=float(np.sqrt(np.mean(error**2))),
                maximum_hourly_difference_w=float(abs(error).max()),
                maximum_whole_zone_balance_error_w=calculated['maximum_whole_zone_balance_error_w'],
                normative_acceptance=False,vendor_heat_need_used_as_input=False,reference_glazing_zeroed=False)
            (out/(stem+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(calculated).encode(),mtime=0))
            results.append(row);print(json.dumps(row),flush=True)
    report=dict(scope='Native alpha experiment with additional input drift: diagnostic, not whole-building acceptance',
        kernel_sha256=kernel.IMPLEMENTATION_SHA256,
        comparison_script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        native_csv_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),cases=results,
        source_profiles_first70_fields_identical=True,missing_native_header_field=blocks[0][0][-1],
        native_surface_U_rounded=True,native_other_input_bytes_also_changed=True,
        native_profile_header_not_identical_to_original_fixture=True,
        expected_outputs_modified=False,coefficients_fitted=False,can_issue=False,whole_building_accepted=False)
    (out/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--files',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True);a=p.parse_args();run(a.files.resolve(),a.output_dir.resolve())
