"""Recalculate sealed native experiments from source inputs after the Fsky fix.

Annual agreement is diagnostic, not an invented acceptance tolerance. Native
heating or air-temperature results never enter the thermal solver.
"""
import argparse
import gzip
import hashlib
import html
import json
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building,penb_systems,penb_energie_system_replay as native
from backend.penb_normative import Basis
from compare_energie_lt_controlled_run import blocks,values
from verify_energie_lt_thermal import build,source_sky_views

FOLDER=ROOT/'artifacts/penb-thermal-cause-2026-10-21'
BASELINE=ROOT/'artifacts/penb-completion-2026-10-21/native-zero-leakage/files'
CSV='Demo LT 2026_HodinovaData_Zona01.csv'


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def save(path,value):
    raw=json.dumps(value,ensure_ascii=False,allow_nan=False).encode()
    path.write_bytes(gzip.compress(raw,mtime=0))


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    if (out/'sealed-manifest.json').exists():raise ValueError('Do not overwrite a sealed recalculation')
    source_sky_views()
    source_hashes={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'backend').glob('*.py')}
    rows=[]
    experiments=[('baseline',BASELINE),('no-window-solar',FOLDER/'native-no-window-solar/files'),
                 ('no-window-solar-sky0',FOLDER/'native-no-window-solar-sky0/files'),
                 ('no-bridges',FOLDER/'native-zero-bridges/files')]
    original_header=native.blocks()[0][0]
    baseline_profiles=blocks(BASELINE/CSV)[0]
    for name,folder in experiments:
        data=blocks(folder/CSV)
        if data[0]!=baseline_profiles:raise ValueError('Controlled input profiles changed: '+name)
        # Headers in the native export contain extra/renamed labels; the 70
        # complete numerical records were already compared above, by index.
        profile=(original_header,data[0][1])
        profile_path=out/(name+'-input-profile.json.gz');save(profile_path,profile)
        basis=dict(title='Preserved current LT input profiles only',edition='2026.0LT',sha256=sha(profile_path),
            locator='70 original input columns; no native calculated heat, temperature or air flow')
        labels=['actual','reference'] if name=='baseline' else ['actual']
        for label in labels:
            case,services,audit=build(label,attic_method='capacitive_coupled',input_block=profile)
            case.source_basis=Basis.model_validate(basis)
            for z in case.zones:z.source_basis=Basis.model_validate(basis)
            if name.startswith('no-window-solar'):
                for s in case.zones[0].surfaces:
                    if s.kind=='window':s.window_solar_transmittance=0
            if name.endswith('sky0'):
                for z in case.zones:z.sky_temperature_difference_k=0
            if name=='no-bridges':
                for z in case.zones:z.thermal_bridges_w_k=0
                for link in case.thermal_links:link.conductance_w_k=0
            # Every case explicitly has n50=0 in the isolated native source;
            # neither a measured nor a native calculated flow is substituted.
            audit['unresolved']=[r for r in audit['unresolved'] if r['id']!='infiltration']
            stem=name+'-'+label
            save(out/(stem+'-input.json.gz'),case.model_dump(mode='json'))
            thermal=epb_building.calculate(case,include_hourly=True)
            config,_=native.inputs();config.zones={'RD':config.zones['z']}
            meta=dict(mechanical_flow_m3_h=[0]*8760,lighting_kwh=services['lighting_kwh'],
                reference_lighting_kwh=services['lighting_kwh'],dhw_l=services['dhw_l'],fan_sfp_ws_m3=1500,fan_count=2,residential=True)
            service_input=dict(zones={'RD':meta},other_electricity_kwh=[0]*8760,pv_irradiation_w_m2=[0]*8760)
            systems=penb_systems.calculate(thermal,service_input,config,reference=label=='reference')
            # The independent thermal/system predictions are complete before
            # any target values are extracted for comparison.
            target=data[1 if label=='actual' else 2]
            expected=values(target,'Energy need for heating [Wh]')
            prediction=np.array([r['zones']['RD']['power_w'] for r in thermal['hourly']])
            error=prediction-expected
            worst=np.argsort(abs(error))[-12:][::-1]
            row=dict(id=stem,case=label,source_csv_sha256=sha(folder/CSV),source_input_profile_sha256=sha(profile_path),
                our_heating_need_kwh=float(prediction.sum()/1000),vendor_heating_need_kwh=float(expected.sum()/1000),
                heating_difference_kwh=float(error.sum()/1000),heating_difference_percent=float(100*error.sum()/expected.sum()),
                maximum_hourly_power_difference_w=float(abs(error).max()),rms_hourly_power_difference_w=float(np.sqrt((error**2).mean())),
                mean_absolute_hourly_power_difference_w=float(abs(error).mean()),
                heating_matching_source_output_precision_hours=int(np.sum(abs(error)<=.0005)),
                our_delivered_kwh=systems['annual_delivered_kwh'],vendor_delivered_kwh=float(values(target,'Total energy use [Wh]').sum()/1000),
                maximum_energy_balance_residual_w=thermal['maximum_whole_zone_balance_error_w'],
                largest_hourly_differences=[dict(hour=int(i+1),ours_w=float(prediction[i]),native_w=float(expected[i]),difference_w=float(error[i])) for i in worst],
                source_precision_is_normative_tolerance=False,whole_building_accepted=False,can_issue=False,**audit)
            save(out/(stem+'-result.json.gz'),dict(thermal=thermal,systems=systems,services=service_input,configuration=config.model_dump(mode='json')))
            rows.append(row)
            print(json.dumps({k:row[k] for k in ['id','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent','rms_hourly_power_difference_w','our_delivered_kwh','vendor_delivered_kwh']}),flush=True)
    if any(sha(ROOT/name)!=value for name,value in source_hashes.items()):raise ValueError('Engine changed during recalculation')
    result=dict(complete=False,can_issue=False,whole_buildings_accepted=0,root_cause='Explicit native main-zone Fsky=0 was replaced by a geometric default0.5',
        production_fix='Declared source factors including zero survive actual, reference and retrofit; default remains geometric only when absent',
        native_heating_or_temperature_outputs_used_as_input=False,coefficients_fitted=False,expected_targets_modified=False,
        source_hashes=source_hashes,kernel_sha256=epb_building.IMPLEMENTATION_SHA256,cases=rows)
    (out/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    esc=lambda x:html.escape(str(x))
    body=''.join('<tr>'+''.join('<td>'+esc(r[k] if isinstance(r[k],str) else round(r[k],6))+'</td>' for k in
        ['id','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent','rms_hourly_power_difference_w'])+'</tr>' for r in rows)
    (out/'verification.html').write_text('<!doctype html><html lang="cs"><meta charset="utf-8"><title>Oprava převodu viditelnosti oblohy</title>'
        '<style>body{font:16px/1.5 system-ui;max-width:1200px;margin:35px auto;color:#203e39}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:9px}aside{background:#fff0d2;padding:18px}</style>'
        '<h1>Příčina původního rozdílu 4,4 %</h1><p>Převod přepsal výslovný činitel viditelnosti oblohy0 výchozí hodnotou0,5; původní zadání bylo znovu přečteno v nativních formulářích všech16prvků.</p>'
        '<aside>Roční shoda není normová přejímka; hodinové rozdíly zůstávají viditelné a úplný PENB není přijatý.</aside>'
        '<table><tr><th>Případ</th><th>Náš výpočet kWh</th><th>Energie kWh</th><th>Rozdíl %</th><th>Hodinová RMS W</th></tr>'+body+'</table>'
        '<p><a href="verification.json">Vstupy, rozdíly, zdroje a zbývající ověření</a></p></html>')
    files={p.name:sha(p) for p in out.iterdir() if p.is_file()}
    (out/'sealed-manifest.json').write_text(json.dumps(dict(files=files,producer_sha256=sha(Path(__file__))),indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output-dir',type=Path,required=True)
    run(parser.parse_args().output_dir.resolve())
