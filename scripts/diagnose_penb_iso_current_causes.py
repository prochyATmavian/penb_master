#!/usr/bin/env python3
"""Current ISO six-case and per-hour source-conflict diagnosis; no backend edits.

Original inputs/targets are immutable. Counterfactuals are predetermined source
alternatives or explicitly labelled unit/double-counting negative controls.
Nothing is tuned to published outputs. Independent equation agreement does not
accept the current standard's numerical reference conflicts.
"""
from pathlib import Path
import argparse,datetime,gzip,hashlib,json,math,sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_hourly,penb_iso_tests
DATA=penb_iso_tests.DATA


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def display_path(path):
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def save(path,value):
    text=json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    path.write_bytes(gzip.compress(text,mtime=0) if path.suffix=='.gz' else text+b'\n')


def air_balance_components(case,trace):
    conv=math.fsum(s['convection_to_air_w'] for s in trace['surfaces'])
    internal=case.internal_convective_fraction*trace['internal_gain_w']
    solar=case.solar_convective_fraction*trace['transmitted_solar_w']
    # fH=fC=1 in these prescribed tests. Eq38 solved for ideal air input.
    recovered=trace['air_storage_w']-conv-trace['ventilation_into_air_w']-trace['bridges_into_air_w']-internal-solar
    return dict(air_storage_w=trace['air_storage_w'],surface_convection_into_air_w=conv,
        ventilation_into_air_w=trace['ventilation_into_air_w'],bridges_into_air_w=trace['bridges_into_air_w'],
        internal_convective_gain_w=internal,solar_convective_gain_w=solar,
        recovered_hvac_w=recovered,recovery_minus_actual_hvac_w=recovered-trace['hvac_power_w'],
        air_capacity_j_k=case.floor_area_m2*case.air_furniture_capacity_j_m2k,
        air_temperature_change_k=trace['air_c']-trace['previous_air_c'])


def lag_and_distribution_audit(case,traces):
    chain=[]
    for before,after in zip(traces,traces[1:]):
        prior={s['surface_id']:s['node_temperature_c'] for s in before['surfaces']}
        errors=[abs(before['air_c']-after['previous_air_c'])]
        errors.extend(abs(a-b) for s in after['surfaces'] for a,b in zip(prior[s['surface_id']],s['previous_node_temperature_c']))
        chain.append(max(errors))
    capacity=case.floor_area_m2*case.air_furniture_capacity_j_m2k
    errors=[abs(capacity*(t['air_c']-t['previous_air_c'])/3600-t['air_storage_w']) for t in traces]
    surface_errors=[abs(c*(v-old)/3600-storage) for t in traces for s in t['surfaces']
        for c,v,old,storage in zip(s['node_capacity_j_k'],s['node_temperature_c'],s['previous_node_temperature_c'],s['node_storage_w'])]
    area=sum(s.area_m2 for s in case.surfaces)
    return dict(air_capacity_j_k=capacity,air_capacity_over_dt_w_k=capacity/3600,
        capacity_j_m2k=case.air_furniture_capacity_j_m2k,
        equivalent_capacity_wh_m2k=case.air_furniture_capacity_j_m2k/3600,
        maximum_previous_state_chain_error_k=max(chain,default=0),
        maximum_air_storage_formula_error_w=max(errors),maximum_surface_storage_formula_error_w=max(surface_errors),
        air_and_surface_previous_actual_heated_state_used=True,
        total_interior_surface_area_m2=area,window_fraction_of_radiant_distribution=sum(s.area_m2 for s in case.surfaces if s.kind=='window')/area,
        solar_radiant_fraction=1-case.solar_convective_fraction,
        internal_radiant_fraction=1-case.internal_convective_fraction,
        maximum_solar_radiant_allocation_sum_error_w=max(abs(sum(s['solar_radiant_gain_w'] for s in t['surfaces'])-(1-case.solar_convective_fraction)*t['transmitted_solar_w']) for t in traces),
        physical_surface_capacity_j_k=sum(s.area_m2*s.capacity_j_m2k for s in case.surfaces),
        each_surface_capacity_allocation=[dict(id=s.id,capacity_j_m2k=s.capacity_j_m2k,mass_class=s.mass_class,
            physical_capacity_j_k=s.area_m2*s.capacity_j_m2k) for s in case.surfaces],
        primary_radiant_area_denominator_confirmation='Requested from parent; numerical conservation does not by itself confirm the primary equation.')


def main(out):
    out.mkdir(parents=True,exist_ok=False)
    source=json.loads((DATA/'source.json').read_text())
    tracked=[DATA/'source.json',DATA/'published-targets.json',Path(penb_hourly.__file__),ROOT/'backend/penb_hourly_trace.py',ROOT/'backend/epb_arithmetic.py']
    tracked.extend(DATA/c['input_file'] for c in source['cases'])
    before={str(p.relative_to(ROOT)):sha(p) for p in tracked}
    fresh=penb_iso_tests.run(include_nodal_trace=True)
    save(out/'six-current-fresh.json',fresh)
    input940=next(case for case in source['cases'] if case['id']=='940')
    raw=json.loads(gzip.decompress((DATA/input940['input_file']).read_bytes()))
    fresh940=next(case for case in fresh['cases'] if case['id']=='940')
    source_gains={hour['internal_gains_w'] for hour in raw['hours']}
    if len(source_gains)!=1:
        raise ValueError('Diagnostika vyžaduje jednotný výchozí vnitřní zisk případu 940.')
    source_gain=next(iter(source_gains))
    source_capacity=raw['air_furniture_capacity_j_m2k']
    # These choices are fixed from reviewed source facts/unit identities, not
    # selected by searching for a low residual against published outcomes.
    # Adding rho*c*V/A is deliberately WRONG:10000 already includes zone air.
    extra_air=raw['air_capacity_wh_m3k']*3600*129.6/raw['floor_area_m2']
    definitions=[
        ('prescribed_200W',dict(gain=source_gain,capacity=source_capacity), 'Current prescribed transcription'),
        ('source_density_69_744W',dict(gain=1.453*48,capacity=10000), 'Literal contradictory source density; not adopted'),
        ('unit_negative_control_2780J',dict(gain=200,capacity=2780), 'Wrong ISO value; separately confirmed nativeDEK2.78kJ/(m2K) is not this normative ISO input'),
        ('unit_roundtrip_2_78Wh_10008J',dict(gain=200,capacity=2.78*3600), 'Only a dimensional conversion/rounding negative control; not prescribed10000 replacement'),
        ('wrong_double_count_air',dict(gain=200,capacity=10000+extra_air), 'Diagnostic erroneous extra zone air on top of air+furniture capacity'),
        ('wrong_double_count_air_low_gain',dict(gain=1.453*48,capacity=10000+extra_air), 'Same negative control plus literal source-density alternative'),
        ('physical_floor_112000_not_class110000',dict(gain=200,capacity=10000,floor_capacity=112000), 'Physical floor layer versus prescribed medium-class capacity; not adopted'),
    ]
    predictions={}
    for name,values,basis in definitions:
        case=penb_hourly.HourlyZone.model_validate(raw)
        case.air_furniture_capacity_j_m2k=values['capacity']
        for hour in case.hours:hour.internal_gains_w=values['gain']
        if 'floor_capacity' in values:
            next(s for s in case.surfaces if s.id=='floor').capacity_j_m2k=values['floor_capacity']
        result=penb_hourly.calculate(case,trace_hours=list(range(72,96)))
        result.update(diagnostic_basis=basis,normative_acceptance=False)
        path=out/(name+'-result.json.gz');save(path,result)
        predictions[name]=(case,result,path)
    # Comparison only after all predetermined forward variants were calculated.
    targets=json.loads((DATA/'published-targets.json').read_text())
    j=targets['controlled_cases'].index('940');published=[r[j] for r in targets['january4_power_w_rows']]
    base_case,base,_=predictions['prescribed_200W'];base_trace={t['hour_ending']:t for t in base['nodal_trace']}
    reference_trace=fresh940['selected_day_nodal_trace'][:24]
    if len(base['nodal_trace'])!=24 or reference_trace!=base['nodal_trace']:
        raise RuntimeError('Výchozí stopa 940 se liší od stejného případu aktuální sady ISO.')
    variant_reports=[]
    for name,(case,result,path) in predictions.items():
        rows=[]
        for hour,target,trace in zip(range(1,25),published,result['nodal_trace']):
            balance=air_balance_components(case,trace);reference=air_balance_components(base_case,base_trace[hour])
            delta={key:balance[key]-reference[key] for key in ('air_storage_w','surface_convection_into_air_w','ventilation_into_air_w','bridges_into_air_w','internal_convective_gain_w','solar_convective_gain_w')}
            reconstructed_delta=delta['air_storage_w']-sum(delta[k] for k in delta if k!='air_storage_w')
            rows.append(dict(hour_ending=hour,published_power_w=target,calculated_power_w=trace['hvac_power_w'],
                residual_w=trace['hvac_power_w']-target,source_printed_integer_interval_contains_prediction=abs(trace['hvac_power_w']-target)<.5,
                heating_setpoint_c=case.hours[744+72+hour-1].heating_setpoint_c,
                operative_temperature_c=trace['operative_c'],balance=balance,
                delta_from_prescribed=dict(components=delta,power_w=trace['hvac_power_w']-base_trace[hour]['hvac_power_w'],
                    power_from_component_differences_w=reconstructed_delta,
                    direct_internal_gain_effect_on_required_power_w=-delta['internal_convective_gain_w'],
                    other_effects_including_history_w=reconstructed_delta+delta['internal_convective_gain_w'])))
        error=np.array([r['residual_w'] for r in rows])
        variant_reports.append(dict(name=name,basis=next(d[2] for d in definitions if d[0]==name),
            result_path=display_path(path),result_sha256=sha(path),
            gain_total_w=case.hours[0].internal_gains_w,air_furniture_capacity_j_m2k=case.air_furniture_capacity_j_m2k,
            annual_heating_kwh=result['annual_heating_need_kwh'],annual_cooling_kwh=result['annual_cooling_need_kwh'],
            jan04_rmse_w=float(np.sqrt(np.mean(error**2))),jan04_max_absolute_residual_w=float(np.max(abs(error))),
            january04=rows,lag_units_distribution=lag_and_distribution_audit(case,result['nodal_trace']),
            normative_acceptance=False,adopted_as_source_correction=False))
    unit_checks=[]
    for k,caseid in enumerate(targets['controlled_cases']):
        maximum=max(r[k] for r in targets['january4_power_w_rows'])
        unit_checks.append(dict(case_id=caseid,january04_maximum_numeric_cell=maximum,
            annual_peak_heating_w=targets['peak_heating_w'][k],same_watt_magnitude=maximum==targets['peak_heating_w'][k],
            one_hour_energy_relation='W /1000 ×1h =kWh; no extra1000 is inserted into input gains/capacity.'))
    after={str(p.relative_to(ROOT)):sha(p) for p in tracked}
    if before!=after:raise RuntimeError('Frozen production source/original fixture changed during diagnosis.')
    result=dict(generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        scope='Current normativeISO six cases and source-defined940 per-step diagnosis; no ASHRAE case executed',
        evidence_kind='new_actual_numerical_executions_and_read_only_source_review',
        fresh_current_iso=dict(path=display_path(out/'six-current-fresh.json'),summary=fresh['summary'],
            independent_checks=fresh['independent_equation_checks'],normative_acceptance=False),
        source_conflict=dict(source_gain_total_w=200,source_density_w_m2=1.453,floor_area_m2=48,density_implied_total_w=69.744,
            source_locator='CurrentCSN508210§7.2.2.13p126 plus publicEPB ApplicationGuide2026p17ERRATUM',
            official_correction=False,neither_documented_gain_resolves_day=True),
        hourly_power_unit_crosscheck=unit_checks,variants940=variant_reports,
        baseline_940_bound_to_current_suite=True,baseline_940_input_sha256=input940['input_sha256'],
        equation_units=dict(capacity='J/K divided by3600seconds givesW/K; previous actual state appears once.',
            air_capacity_default='10000J/(m2K)×48m2=480000J/K=133.333333W/K per1h step',
            potentially_ambiguous_external_UI_conversion='10000J/(m2K)=2.7777778Wh/(m2K);2.78kJ/(m2K)wouldinsteadbe2780J. Exact external UI unit needs rereading.',
            radiant_internal_distribution='Numerically area-weighted across171.6m2 including12m2windows; primary denominator confirmation remains requested.'),
        conclusions=['Two contradictory source gain literals predict different histories; neither reproduces published24hours.',
            'Per-step component deltas distinguish direct convective gain from dynamic storage/surface/ventilation-history changes.',
            'No differentC_air, extra-air term, physical-floor substitution or expected output was adopted into the frozen model.',
            'The existing primary current capacity review identifies10000 as air+furniture; further primary confirmation of Eq63 and radiant denominator requested.',
            'No production bug is inferred from a numerically better wrong-input counterfactual.'],
        source_and_target_integrity=before,production_files_unchanged=True,original_inputs_unchanged=True,
        original_targets_unchanged=True,thresholds_changed=False,normative_acceptance=False,shared_kernel_patch_proposed=False)
    save(out/'causal-report.json',result)
    print(json.dumps(dict(output=str(out/'causal-report.json'),fresh_iso_summary=fresh['summary'],variants940=len(variant_reports))))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    main(parser.parse_args().output.resolve())
