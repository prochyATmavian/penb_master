"""Input-led corrections to the public-house research comparison.

The sealed earlier input is reused, never its energy outputs. All corrections
are justified by explicit native input fields or current profile data, before
opening the native result export. The last optional comparison stage reads
that export only after all thermal calculations are finished. This is not a
replacement for the ordinary production geometry/PENB document path.
"""
import argparse
import copy
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building, penb_profiles, penb_climate, penb_solar_iso
import numpy as np
from backend.penb_normative import Basis
from scripts.validate_public_penb_native import lighting_component, read_export, series, comparison, dump


def build_input(original, lighting, changes):
    raw=copy.deepcopy(original)
    zone=raw['zones'][0]
    profile=penb_profiles.expand('Obyt2')['hours']
    annual=zone['hours'][-8760:]
    if 'lighting' in changes:
        for h,p,l in zip(annual,profile,lighting['hourly']):
            h['internal_gains_w']=163.64*(p['equipment_w_m2']+p['people_sensible_w_m2'])+l['internal_heat_wh']
    if 'ventilation' in changes:
        for n,(h,p) in enumerate(zip(annual,profile)):
            on=7<=n%24<19
            h['airflow_m3_h']=p['air_changes_h']*441.83*(.1 if on else 1.)+.05*441.83
    if 'no_extra_infiltration' in changes:
        for h in annual:h['airflow_m3_h']-=.05*441.83
    if 'ground_input_films' in changes:
        # UI conversion of ground U to construction-layer resistance uses
        # Rsi=.17 (floor), .13 (wall), Rse=0. The nodal ground solver still
        # retains its ISO52016 interior film, explicitly distinct from U's
        # declared film convention. Never subtract exterior soil twice.
        ground=zone['ground']
        ground['floor_resistance_m2k_w']=1/.111-.17
        ground['wall_resistance_m2k_w']=1/.176-.13
        for s in zone['surfaces']:
            if s['boundary']=='ground':
                s['resistance_m2k_w']=ground['floor_resistance_m2k_w' if s['ground_role']=='floor' else 'wall_resistance_m2k_w']
    if 'native_solar_coefficient' in changes:
        weather=penb_climate.hourly();days=[n//24+1 for n in range(8760)];hours=[n%24+1 for n in range(8760)]
        geometry=penb_solar_iso.sun_path(days,hours,49.74,15.34,1)
        up=np.sin(np.radians(geometry['altitude_deg']))
        beam=np.array([h['beam_horizontal_w_m2'] for h in weather])
        dni=np.divide(beam,up,out=np.zeros_like(beam),where=up>0)
        from scripts.calculate_public_penb_hlusickova import ELEMENTS
        planes={f'a{az}t{tilt}':dict(azimuth_deg=az,tilt_deg=tilt)
            for _,_,_,boundary,_,_,az,tilt in ELEMENTS if boundary=='outdoors' and tilt!=180}
        planes['HOR']=dict(azimuth_deg=0,tilt_deg=0)
        calculation=penb_solar_iso.calculate(penb_solar_iso.SolarInput(
            source_basis=Basis(title='Observed native K coefficient for identical-input diagnostic',
                edition='DEKSOFT8.1.4,2026-10-23',sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                locator='Basic data: solar sky-brightness K=1.041 rad^-3, not acceptance of national normative choice'),
            method='ISO-52010:2017-Perez-component',epsilon_coefficient=1.041,
            latitude_deg=49.74,longitude_deg=15.34,utc_offset_hours=1,day_of_year=days,hour_ending=hours,
            diffuse_horizontal_w_m2=[h['diffuse_horizontal_w_m2'] for h in weather],
            direct_normal_w_m2=dni.tolist(),ground_reflectivity=.2,planes=planes))
        for n,h in enumerate(annual):
            h['irradiation_w_m2']={key:value['total_w_m2'][n] for key,value in calculation['planes'].items()}
    if 'replay_incorrect_native_zero_bridges' in changes:
        zone['thermal_bridges_w_k']=0.
    if 'separate_lighting_gain_split' in changes:
        for h,p,l in zip(annual,profile,lighting['hourly']):
            base=163.64*(p['equipment_w_m2']+p['people_sensible_w_m2'])
            heat=l['internal_heat_wh']
            h['internal_convective_fraction']=(.4*base+.5*heat)/(base+heat) if base+heat else .4
    zone['hours']=copy.deepcopy(annual[-744:])+annual
    return epb_building.Building.model_validate(raw)


def run(base, output, native_export=None):
    output.mkdir(parents=True,exist_ok=False)
    original=json.loads(gzip.decompress(base.read_bytes()))
    basis=Basis(title='Recorded input contract for public house Hlusickova A',edition='2026-10-23',
        sha256=hashlib.sha256(base.read_bytes()).hexdigest(),locator='Sealed tabular physical input; native controls and current MPO profile, not final consumption')
    lighting=lighting_component(penb_profiles.expand('Obyt2'),basis)
    variants=[('lighting', ['lighting']),
        ('ventilation', ['lighting','ventilation']),
        ('matched_zero_infiltration', ['lighting','ventilation','no_extra_infiltration']),
        ('ground_input_films', ['lighting','ventilation','no_extra_infiltration','ground_input_films']),
        ('native_solar_coefficient', ['lighting','ventilation','no_extra_infiltration','ground_input_films','native_solar_coefficient']),
        ('separate_lighting_gain_split', ['lighting','ventilation','no_extra_infiltration','ground_input_films','native_solar_coefficient','separate_lighting_gain_split']),
        ('diagnostic_zero_bridges', ['lighting','ventilation','no_extra_infiltration','ground_input_films','native_solar_coefficient','replay_incorrect_native_zero_bridges'])]
    results={};models={}
    for name,changes in variants:
        model=build_input(original,lighting,changes)
        r=epb_building.calculate(model,include_hourly=True)
        (output/(name+'-input.json.gz')).write_bytes(gzip.compress(model.model_dump_json().encode(),mtime=0))
        (output/(name+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(r,separators=(',',':')).encode(),mtime=0))
        results[name]=r;models[name]=model
        print(name,r['annual_heating_need_kwh'],flush=True)
    report=dict(base_input_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),
        source_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        thermal_implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        variants={n:dict(changes=changes,heating_need_kwh=results[n]['annual_heating_need_kwh']) for n,changes in variants},
        corrected_lighting_kwh=lighting['total_kwh'],same_inputs_to_native_fully_proven=False,
        unknowns=['Per-source radiative/convective splits versus constant zone fraction .4',
            'Native exterior/ground raw resistance and capacity fields require a complete input export',
            'Physical DHW tank/pipe geometry missing; aggregate equivalent is not a reference-building input',
            'Actual heating/DHW auxiliary equipment missing'],
        full_normative_suite_accepted=False,can_issue=False)
    if native_export:
        # Deliberate ordering: no native output is read above this line.
        data=read_export(native_export)
        native=series(data,'Z1','Phi_HC_ld_un_ztc_t','W')
        report['native_export_sha256']=hashlib.sha256(native_export.read_bytes()).hexdigest()
        report['native_heating_need_kwh']=math.fsum(max(0,v) for v in native)/1000
        report['thermal_comparisons']={n:comparison(n,[h['zones']['Z1']['power_w'] for h in r['hourly']],native,'W',1e-6) for n,r in results.items()}
        model=models['native_solar_coefficient'];hours=model.zones[0].hours[-8760:]
        report['input_boundary_checks']=[
            comparison('total_internal_gains',[h.internal_gains_w for h in hours],
                [sum(parts) for parts in zip(*(series(data,'Z1',key,'W') for key in ['Phi_int_A_t','Phi_int_Oc_t','Phi_int_L_t','Phi_int_W_t']))],'W',1e-8),
            comparison('transmitted_solar',[sum(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane] for s in model.zones[0].surfaces if s.boundary=='outdoors') for h in hours],
                series(data,'Z1','Phi_sol_ztc_t','W'),'W',1e-7),
            comparison('effective_airflow_at_declared_reference',[h.airflow_m3_h for h in hours],
                [v+q*.1 for v,q in zip(series(data,'Z1','V_nd_arg','m3/h'),series(data,'Z1','V_nd_VZT_1','m3/h'))],'m3/h',1e-8)]
    dump(output/'comparison.json',report)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-input',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--native-export',type=Path)
    args=parser.parse_args()
    run(args.base_input.resolve(),args.output.resolve(),args.native_export.resolve() if args.native_export else None)
