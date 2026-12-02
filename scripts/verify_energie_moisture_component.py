"""Bounded moisture comparison at an explicitly imposed thermal boundary.

Native air temperature is used ONLY to isolate this moisture component; the
second run uses our own thermal output. Neither accepts a whole PENB.
"""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import penb_moisture as m,penb_climate
from compare_energie_lt_controlled_run import blocks,values


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def run():
    folder=ROOT/'artifacts/penb-thermal-cause-2026-10-21';out=folder/'moisture-component';out.mkdir(exist_ok=True)
    csv=folder/'native-no-window-solar-sky0/files/Demo LT 2026_HodinovaData_Zona01.csv'
    data=blocks(csv);weather=penb_climate.hourly()
    expected=values(data[1],'Internal air relative humidity [%]')
    native_t=values(data[1],'Internal air temperature [C]')
    own_file=folder/'corrected-full-pipeline/no-window-solar-sky0-actual-result.json.gz'
    own_result=json.loads(gzip.decompress(own_file.read_bytes()))
    own_t=[h['zones']['RD']['air_temperature_c'] for h in own_result['thermal']['hourly']]
    val=lambda index:np.array([float(r[index].replace(',','.')) for r in data[0][1]])
    gains=val(10)*90/1000;mass_flows=val(64)*1.204
    source_basis=dict(title='Preserved current LT source input profiles and thermal test boundary',edition='2026.0LT',sha256=sha(csv),
        locator='Input10 moisture g/h/m2, input64 natural reference flow, Vair234, Af90; native temperature only for the component test')
    runs=[]
    for name,temperatures,imposed in [('isolated_component',native_t,True),('own_thermal_boundary',own_t,False)]:
        hours=[]
        for i,(w,t) in enumerate(zip(weather,temperatures)):
            hours.append(dict(air_temperature_c=float(t),minimum_relative_humidity_percent=0,maximum_relative_humidity_percent=100,
                internal_moisture_kg_h=float(gains[i]),material_absorption_kg_h=0,
                supplies=[dict(id='declared_natural_reference_flow',dry_air_mass_flow_kg_h=float(mass_flows[i]),
                    humidity_ratio_kg_kg=m.humidity_ratio(w['temperature_c'],w['relative_humidity_percent'],101325))]))
        c=m.Request(method='ISO52016-1:2017-6.5.14-one-zone-moisture',scope='untreated_air_balanced_dry_mass_no_surface_condensation',
            source_basis=source_basis,air_volume_m3=234,initial_humidity_ratio_kg_kg=.006,control='free_floating',warmup_hours=744,
            hours=hours[-744:]+hours)
        result=m.calculate(c);q=np.array([h['relative_humidity_percent'] for h in result['hourly']]);e=q-expected
        (out/(name+'-input.json.gz')).write_bytes(gzip.compress(c.model_dump_json().encode(),mtime=0))
        (out/(name+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(result).encode(),mtime=0))
        row=dict(id=name,native_air_temperature_used_as_component_boundary=imposed,
            native_air_temperature_used_as_full_thermal_input=False,
            matching_printed_precision_hours=int(np.sum(abs(e)<=.005)),hours=8760,
            maximum_difference_relative_humidity_percentage_points=float(abs(e).max()),
            rms_difference_relative_humidity_percentage_points=float(np.sqrt(np.mean(e**2))),
            maximum_water_balance_error_kg=result['maximum_moisture_balance_error_kg'],
            arbitrary_tolerance_added=False,accepted=False,can_issue=False,
            outdoor_moisture_derivation='Equation77 saturation expression at MPO input T/RH and explicit101325Pa; complete M1-13 input conversion is not independently accepted')
        runs.append(row);print(json.dumps(row),flush=True)
    (out/'verification.json').write_text(json.dumps(dict(cases=runs,scope='Moisture component, not full HVAC or PENB',
        native_source_sha256=sha(csv),own_thermal_result_sha256=sha(own_file),implementation_sha256=m.IMPLEMENTATION_SHA256,
        whole_building_accepted=False,can_issue=False),ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':run()
