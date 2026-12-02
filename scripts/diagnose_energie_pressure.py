"""Source-choice diagnostics of a pressure component, not a full PENB validation.

Native air temperatures are explicitly imposed component boundaries only.
No inferred height, lag, or fitted coefficient is promoted to production.
"""
import sys,json,numpy as np,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from backend import penb_pressure_airflow as p,penb_climate
from compare_energie_lt_controlled_run import blocks,values
base=Path('validation/penb/energie-lt-current-2026-10-21');csv=base/'run-001/Demo LT 2026_HodinovaData_Zona01.csv'
f=Path('validation/penb/kcad-current-2026-10-21/help-text.json');basis=dict(title='Energie2026 help1023/1022/540 + original LT2026.0 source geometry and options',sha256=hashlib.sha256(f.read_bytes()).hexdigest(),locator='Height=externalV300/referenceArea120=2.5m; crossventilation yes; shielding high; urban; no exterior roof behind attic',edition='2026.11 help; 2026.0LT source fixture')
c=p.DefaultPaths(source_basis=basis,n50_air_changes_h=.6,air_volume_m3=234,zone_height_m=2.5,zone_base_height_m=0,outdoor_facade_area_m2=193.6,outdoor_roof_area_m2=0,roof_tilt_deg=0,shielding='shielded',cross_ventilation=True,terrain='urban',informative_default_selection_basis=basis,meteorological_roughness_and_topography_one_confirmed=True,site_topography_one_confirmed=True,geometry_is_external_air_boundary_confirmed=True,balanced_background_flows_only_confirmed=True)
t=p.ThermalEnvelope.model_validate(p.default_paths(c)['thermal_envelope']);fn=p.solver(t.envelope);native=blocks(csv)[1];te=values(native,'External air temperature [C]');ti=values(native,'Internal air temperature [C]');total=values(native,'Total flow of external air to zone [m3/h]');wind=np.array([h['wind_m_s'] for h in penb_climate.hourly()]);reference_flow=total*293.15/(te+273.15);expected=reference_flow-70.2
rows=[fn(p.Hour(outdoor_c=float(a),indoor_c=float(b),site_wind_m_s=float(w*t.wind_speed_multiplier),other_supply_reference_m3_h=0,other_extract_reference_m3_h=0)) for a,b,w in zip(te,ti,wind)]
q=np.array([x['infiltration_equivalent_reference_m3_h'] for x in rows]);e=q-expected
result=dict(component_only=True,native_air_temperature_used_as_component_boundary=True,native_air_not_used_as_full_thermal_input=True,source_selection=c.model_dump(mode='json'),thermal_envelope=t.model_dump(mode='json'),csv_sha256=hashlib.sha256(csv.read_bytes()).hexdigest(),native_reference_flow_mean_m3_h=float(expected.mean()),own_reference_flow_mean_m3_h=float(q.mean()),maximum_difference_m3_h=float(abs(e).max()),rms_difference_m3_h=float(np.sqrt((e**2).mean())),native_flow_printed_decimals=2,accepted=False,can_issue=False,hours=[dict(hour=i+1,ours=float(a),native=float(b),difference=float(a-b)) for i,(a,b) in enumerate(zip(q,expected))])
dest=Path('artifacts/penb-thermal-cause-2026-10-21/pressure-component.json');dest.write_text(json.dumps(result));print(json.dumps({k:v for k,v in result.items() if k not in ['hours','source_selection','thermal_envelope']}))
weather=penb_climate.hourly();te_exact=np.array([x['temperature_c'] for x in weather]);q_bounds=[]
for i,(a,b,w) in enumerate(zip(te_exact,ti,wind)):
 samples=[b-.005,b,b+.005]
 if b-.005<=a<=b+.005:samples.append(a)
 qs=[fn(p.Hour(outdoor_c=float(a),indoor_c=float(tt),site_wind_m_s=float(w*t.wind_speed_multiplier),other_supply_reference_m3_h=0,other_extract_reference_m3_h=0))['infiltration_equivalent_reference_m3_h'] for tt in samples]
 q_bounds.append([min(qs),max(qs)])
expected_low=(total-.005)*293.15/(te_exact+273.15)-70.2;expected_high=(total+.005)*293.15/(te_exact+273.15)-70.2;lo,hi=np.array(q_bounds).T;miss=np.maximum(lo-expected_high,expected_low-hi);bad=np.flatnonzero(miss>1e-8)
result['precision_review']=dict(native_air_temperature_precision_c=.01,native_total_flow_precision_m3_h=.01,source_outdoor_max_print_error_c=float(abs(te_exact-te).max()),temperature_and_flow_rounding_propagated=True,arbitrary_tolerance_added=False,outside_rounding_envelope_hours=int(bad.size),outside_rounding_envelope_max_m3_h=float(max(0,miss.max())),first_outside_hours=(bad[:15]+1).tolist(),minimum_sample_included_when_interval_spans_outdoor=True)
dest.write_text(json.dumps(result));print(json.dumps(result['precision_review']))
options={'previous_hour_air':np.r_[ti[0],ti[:-1]],'current_operative':values(native,'Internal operative temperature [C]'),'source_heating_setpoint':np.full(8760,20.)}
checks=[]
for label,temperature in options.items():
 qv=np.array([fn(p.Hour(outdoor_c=float(a),indoor_c=float(b),site_wind_m_s=float(w*t.wind_speed_multiplier),other_supply_reference_m3_h=0,other_extract_reference_m3_h=0))['infiltration_equivalent_reference_m3_h'] for a,b,w in zip(te_exact,temperature,wind)]);ee=qv-expected
 checks.append(dict(alternative=label,maximum_error_m3_h=float(abs(ee).max()),rms_error_m3_h=float(np.sqrt((ee**2).mean())),source_confirmed=False))
result['input_temperature_diagnostics']=checks;dest.write_text(json.dumps(result));print(json.dumps(checks))
physical=c.model_copy(deep=True);physical.zone_height_m=234/90;tt=p.ThermalEnvelope.model_validate(p.default_paths(physical)['thermal_envelope']);ff=p.solver(tt.envelope)
qq=np.array([ff(p.Hour(outdoor_c=float(a),indoor_c=float(b),site_wind_m_s=float(w*tt.wind_speed_multiplier),other_supply_reference_m3_h=0,other_extract_reference_m3_h=0))['infiltration_equivalent_reference_m3_h'] for a,b,w in zip(te_exact,ti,wind)]);ee=qq-expected
result['net_geometry_alternative']=dict(height_derivation='source air volume234/internal floor area90',height_m=physical.zone_height_m,maximum_error_m3_h=float(abs(ee).max()),rms_error_m3_h=float(np.sqrt((ee**2).mean())),native_algorithm_choice_confirmed=False,source_temperature_used_as_component_boundary_only=True);dest.write_text(json.dumps(result));print(json.dumps(result['net_geometry_alternative']))
