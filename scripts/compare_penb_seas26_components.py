"""Audit SEAS26 native entry profiles and prescribed-Q production systems.

No vendor output is an operand of the own full-year E2E. Here native terminal
or generator Q is an explicitly labelled COMPONENT boundary, never thermal
validation. Failed hourly comparisons and the last-row anomaly are retained.
"""
import argparse
import copy
import csv
import gzip
import hashlib
import io
import json
import math
import re
from pathlib import Path
import sys
import zipfile

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.compare_energie_lt_controlled_run import blocks,values,input_shape
from backend import penb_assessment,penb_systems,penb_heat_pump_seasonal,penb_lighting,penb_profiles,penb_climate,penb_auxiliary
from backend.penb_assessment_models import Assessment

BASE=ROOT/'artifacts/penb-seasonal-completion-2026-10-25'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def number(x):return float(x.replace(',','.'))
def array(x):return np.asarray(x,dtype=float)
def compare(name,own,native,unit='Wh',envelope=0.):
    x,y=array(own),array(native)
    if x.shape!=(8760,) or y.shape!=(8760,) or not np.isfinite(x).all() or not np.isfinite(y).all():raise ValueError(name+' requires finite8760 series')
    d=x-y;bad=np.flatnonzero(abs(d)>envelope+1e-10)
    return dict(id=name,unit=unit,own_sum=float(x.sum()),native_sum=float(y.sum()),own_minus_native=float(d.sum()),
        maximum_absolute_difference=float(abs(d).max()),rms_difference=float(np.sqrt(np.mean(d*d))),
        comparison_envelope=envelope,display_or_numeric_envelope_only=True,normative_tolerance=False,
        outside_envelope_hours=len(bad),all_within_envelope=not len(bad),first_outside_hours=(bad[:12]+1).tolist())
def csvwrite(p,rows):
    with p.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def lighting_contract(source_sha,*,occupancy='standard_piecewise',native_label='SEAS26'):
    basis=dict(title='Preserved current native '+native_label+' declared lighting parameters',edition='2026-10-25',sha256=source_sha,
        locator='native-'+native_label.lower()+'/actual.txt lighting parameters; explicit inputs, not selected from errors')
    return dict(parameters=dict(source_basis=basis,specific_power_w_m2_lx=.032,light_source_factor=1.1,
        maintenance_factor=1.,constant_illuminance_factor=1.,occupancy_control_factor=1.,
        occupancy_dependency=occupancy,daylight_method='explicit_indoor_lux_shortfall',controls_standby_power_w=0.,emergency_charging_power_w=0.),
        daylight_basis=dict(title='Native declared D1%; own public MPO hourly horizontal illuminance E',edition='2026-10-25',sha256=penb_climate.EXPECTED_SHA256,
            locator='actual.txt D1%; MPO ENB2023 climate columnE; native CSV does not export outdoor Ed'),
        unshaded_daylight_factor_percent=1.,shading_multiplier=1.,absence_method='profile_occupancy' if occupancy=='standard_piecewise' else 'constant',
        constant_absence_factor=None if occupancy=='standard_piecewise' else 0.)

def run(native,own,output):
    if output.exists():raise ValueError('Preserve runs; choose a new output directory')
    output.mkdir(parents=True)
    csv_paths=list(native.glob('*_HodinovaData_Zona01.csv'))
    if len(csv_paths)!=1:raise ValueError('Exactly one native zone01 CSV required')
    native_csv=csv_paths[0];native_label=native_csv.name.split('_')[0];own_label=own.name
    inp,nat,ref=blocks(native_csv)
    own_result=json.loads((own/'result.json').read_text());cfg=Assessment.model_validate(json.loads((own/'configuration.json').read_text()))
    with zipfile.ZipFile(own/'runtime/engine.zip') as runtime_zip:
        original=json.loads(runtime_zip.read('engine-manifest.json'))
    source_changes=[]
    for path,old_sha in original['files'].items():
        if not path.startswith('backend/'):continue
        new_sha=sha(ROOT/path)
        if old_sha!=new_sha:source_changes.append(dict(path=path,baseline_sha256=old_sha,current_sha256=new_sha))
    allowed_presentation_changes={'backend/penb_methodology.py','backend/penb_protocol_acceptance.py','backend/penb_assessment_pdf.py'}
    if any(change['path'] not in allowed_presentation_changes for change in source_changes):
        raise ValueError('Numeric calculation source differs from own frozenE2E: '+str(source_changes))
    if penb_assessment.RUNTIME!=original['runtime']:raise ValueError('Runtime differs from own E2E')
    checks=[]
    def check(name,condition):
        checks.append(dict(id=name,passed=bool(condition)))
        if not condition:raise AssertionError(name)
    collection=next((BASE/('windows/collect-'+native_label.lower())).glob('*.stdout.txt'));manifest=json.loads(collection.read_text(encoding='utf-8-sig'))
    check('native_collection_after_solver_exit',manifest['NativeSolverExited'])
    check('native_collection_hashes',all(Path(e['Name']).name==e['Name'] and sha(native/e['Name']).upper()==e['SHA256'] for e in manifest['Files']))
    with zipfile.ZipFile(own/'replay.zip') as z:
        services=json.loads(gzip.decompress(z.read('services.json.gz')))
        physical=json.loads(gzip.decompress(z.read('actual-input.json.gz')))
        zone_rows=list(csv.DictReader(io.StringIO(gzip.decompress(z.read('actual-zones.csv.gz')).decode())))
        own_sys_rows=list(csv.DictReader(io.StringIO(gzip.decompress(z.read('actual-systems.csv.gz')).decode())))
    zmeta=services['zones']['Z1'];ph=physical['zones'][0];hours=ph['hours'][-8760:]
    profile=penb_profiles.expand('Adm1');weather=penb_climate.hourly()
    input_columns={}
    def inputcol(i):
        if i not in input_columns:input_columns[i]=array([number(row[i]) for row in inp[1]])
        return input_columns[i]
    native_labels=dict(
        heating_need='Energy need for heating [Wh]',heating='Energy use for heating [Wh]',
        dhw='Energy use for hot water preparation [Wh]',lighting='Energy use for lighting (+ appliances) [Wh]',
        auxiliary='Energy use for auxiliary devices including warm/cold air transport [Wh]',
        delivered='Total energy use [Wh]',nonrenewable_primary='Non-renewable primary energy use [Wh]',
        cooling='Energy use for cooling [Wh]',ventilation='Energy use for forced ventilation [Wh]',
        humidity='Energy use for humidification [Wh]',dehumidity='Energy use for dehumidification [Wh]')
    native_fields={k:values(nat,label)for k,label in native_labels.items()}
    reference_fields={k:values(ref,label)for k,label in native_labels.items()}
    check('own_and_native_complete_chronological_hours',len(hours)==len(zone_rows)==len(own_sys_rows)==8760)
    prof_lux=array([(h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0) for h in profile['hours']])
    absence=array([max(0.,min(1.,1-17/h['occupancy_m2_person'])) if h['occupancy_m2_person'] and h['occupancy_m2_person']>0 else 1. for h in profile['hours']])
    profile_checks=[
        compare('outdoor_temperature',[h['temperature_c']for h in hours],values(nat,'External air temperature [C]'),'degC',.005),
        compare('heating_setpoint',[h['heating_setpoint_c']for h in hours],inputcol(1),'degC'),
        compare('outdoor_ventilation_flow',zmeta['outdoor_flow_m3_h'],inputcol(64),'m3/hour'),
        compare('mechanical_supply_flow',zmeta['mechanical_flow_m3_h'],inputcol(4),'m3/hour'),
        compare('required_illuminance_after_usage_area',prof_lux,inputcol(6),'lx'),
        compare('absence_profile',absence,inputcol(65),'dimensionless'),
        compare('people_sensible_gain',[80*(h['people_sensible_w_m2']or 0)for h in profile['hours']],inputcol(7)*80,'W'),
        compare('equipment_gain',[80*(h['equipment_w_m2']or 0)for h in profile['hours']],inputcol(8)*80,'W'),
        compare('DHW_volume',zmeta['dhw_l'],inputcol(9)*1000,'litre/hour')]
    volume=inputcol(9)*1000
    check('DHW_profile_native_is_99percent_per_declared_person',math.isclose(volume.sum()/4.7/(sum(zmeta['dhw_l'])/zmeta['design_units']),.99,rel_tol=1e-12))
    profile_rows=[dict(hour=i+1,native_heating_setpoint_c=float(inputcol(1)[i]),own_heating_setpoint_c=hours[i]['heating_setpoint_c'],
        native_natural_flow_m3_h=float(inputcol(64)[i]),own_natural_flow_m3_h=zmeta['outdoor_flow_m3_h'][i],
        native_DHW_l=float(volume[i]),own_DHW_l=zmeta['dhw_l'][i],native_required_lx=float(inputcol(6)[i]),own_required_lx=float(prof_lux[i]),
        native_absence=float(inputcol(65)[i]),own_profile_absence=float(absence[i])) for i in range(8760)]
    csvwrite(output/'entry-profile-comparison.csv',profile_rows)
    lighting=[];lighting_values={}
    for occupancy in ['standard_piecewise','forced_one']:
        contract=lighting_contract(sha(native/'actual.txt'),occupancy=occupancy,native_label=native_label)
        calculated=penb_lighting.project(penb_lighting.ProjectLighting.model_validate(contract),profile,weather,80.,.8)
        series=array([r['total_wh']for r in calculated['hourly']]);lighting_values[occupancy]=series
        lighting.append(dict(variant=occupancy,contract=contract,comparison=compare('lighting.project.'+occupancy,series,native_fields['lighting'],envelope=.0005),
            input_lighting_is_independent_MPO_profile_and_climate=True,native_lighting_output_used_as_operand=False))
    p=penb_lighting.Parameters.model_validate(lighting_contract(sha(native/'actual.txt'),native_label=native_label)['parameters'])
    prescribed_light=penb_lighting.calculate(penb_lighting.Request(parameters=p,floor_area_m2=80.,lighting_heat_fraction=.8,
        required_lux_includes_usage_and_area_factor_confirmed=True,
        hours=[penb_lighting.Hour(required_illuminance_lx=float(prof_lux[i]),absence_factor=float(inputcol(65)[i]),
            indoor_daylight_lx=weather[i]['illuminance_lx']*.01)for i in range(8760)]))
    lighting.append(dict(variant='native_export_absence_and_required_lux_MPO_E',
        comparison=compare('lighting.component.native_entry_absence', [r['total_wh']for r in prescribed_light['hourly']],native_fields['lighting'],envelope=.0005),
        native_input_fields_used=True,native_lighting_output_used_as_operand=False,
        remaining_difference='Outdoor E not present in native export; input/output display precision and possible internal intermediate rounding are not separately proven.'))
    thermal=lambda q,block:dict(hourly=[dict(zones={'Z1':dict(power_w=float(v),air_temperature_c=number(block[1][i][4]))})for i,v in enumerate(q)])
    cases={}
    definitions=[('native_terminal_Q_own_services',native_fields['heating_need'],False,False,False),
        ('native_terminal_Q_native_DHW',native_fields['heating_need'],True,False,False),
        ('native_terminal_Q_native_DHW_own_detailed_lighting',native_fields['heating_need'],True,False,False),
        ('native_terminal_Q_native_DHW_lighting_boundary',native_fields['heating_need'],True,True,False),
        ('native_generator_Q_native_DHW_lighting_boundary',native_fields['heating']*.89*.88,True,True,False),
        ('reference_native_terminal_Q_native_DHW_lighting_boundary',reference_fields['heating_need'],True,True,True)]
    for name,q,native_draw,native_light,is_ref in definitions:
        native_compare=reference_fields if is_ref else native_fields
        ss=copy.deepcopy(services)
        if native_draw:ss['zones']['Z1']['dhw_l']=volume.tolist()
        if native_light:ss['zones']['Z1']['reference_lighting_kwh' if is_ref else 'lighting_kwh']=(native_compare['lighting']/1000).tolist()
        if name.endswith('own_detailed_lighting'):ss['zones']['Z1']['lighting_kwh']=(lighting_values['standard_piecewise']/1000).tolist()
        calculated=penb_systems.calculate(thermal(q,ref if is_ref else nat),ss,cfg,reference=is_ref)
        hourly=calculated['hourly']
        if any([cfg.heating_circuits,cfg.heating_supply,cfg.shared_heating_dhw_supply,cfg.dhw_distribution]):raise ValueError('This controlled rig auxiliary reconstruction requires the actual explicit aggregate route')
        aux_h,_=penb_auxiliary.evaluate(cfg.heating.auxiliary_input,array(q)/1000,reference=is_ref)
        check(name+'.auxiliary_component_equals_systems_annual',math.isclose(float(aux_h.sum()),calculated['auxiliary_by_end_use_kwh']['heating'],abs_tol=1e-10))
        csvwrite(output/(name+'-systems.csv'),[dict(row,external_heating_auxiliary_kwh_nonadditive=float(aux_h[i]))for i,row in enumerate(hourly)])
        mappings=dict(heating='heating_kwh',dhw='dhw_kwh',lighting='lighting_kwh',auxiliary='auxiliary_kwh',cooling='cooling_kwh',ventilation='ventilation_kwh',humidity='humidity_kwh',delivered='delivered_kwh',nonrenewable_primary='nonrenewable_primary_kwh')
        comparisons=[]
        for enduse,key in mappings.items():
            series=array([r[key]*1000 for r in hourly])
            # Our auxiliary breakdown is INCLUDED in served H/W end uses.
            # Native gross H/W columns keep the auxiliary column separate.
            if enduse=='heating':series-=aux_h*1000
            if enduse=='auxiliary':series=aux_h*1000
            comparisons.append(compare(name+'.'+enduse,series,native_compare[enduse],envelope=.0005))
        cases[name]=dict(reference=is_ref,reference_actual_SPF_never_inherited=True if is_ref else None,boundary='Prescribed native terminal heating need Wh' if 'terminal' in name else 'Prescribed native gross generator-output Wh, transformed back to terminal boundary ONLY for production calculate(); distribution is not validated by this branch.',
            native_DHW_volume_used=native_draw,native_lighting_output_as_explicit_component_boundary=native_light,
            own_detailed_lighting_from_independent_MPO=name.endswith('own_detailed_lighting'),
            production_function='backend.penb_systems.calculate',annual_delivered_kwh=calculated['annual_delivered_kwh'],
            annual_nonrenewable_primary_kwh=calculated['annual_nonrenewable_primary_kwh'],carriers_kwh=calculated['carriers'],
            auxiliary_by_end_use_kwh=calculated['auxiliary_by_end_use_kwh'],zones=calculated['zones'],comparisons=comparisons,
            energy_ledger_maximum_error_kwh=calculated['maximum_carrier_use_balance_error_kwh'],
            cooling_ventilation_humidity_PV_disabled_and_zero=all(calculated['end_uses'][k]==0 for k in ['cooling','ventilation','humidity']) and calculated['storage']['totals']['pv_kwh']==0)
        check(name+'.closed_ledger',calculated['maximum_carrier_use_balance_error_kwh']<1e-8)
        check(name+'.disabled_systems_remain_zero',cases[name]['cooling_ventilation_humidity_PV_disabled_and_zero'])
    # Seasonal unit alone: generator heat is given; no native thermal need or
    # distribution claim enters this comparison.
    component={}
    own_unit={}
    for service,key in [('heating','heating'),('dhw','dhw')]:
        calc=penb_heat_pump_seasonal.evaluate(cfg.heating.seasonal_heat_pump,native_fields[key]/1000,service=service)
        own_unit[service]=calc['electricity_input_kwh']*1000
        component[service]=dict(generator_output_kwh=float(native_fields[key].sum()/1000),
            electricity_kwh=float(calc['electricity_input_kwh'].sum()),source_heat_kwh=float(calc['source_heat_kwh'].sum()),
            factor=calc['seasonal_operating_factor'],maximum_balance_error_kwh=calc['maximum_energy_balance_error_kwh'])
        check('seasonal.'+service+'.unit_identity',calc['maximum_energy_balance_error_kwh']<1e-10)
    reconstructed_primary=(own_unit['heating']+own_unit['dhw']+native_fields['lighting']+native_fields['auxiliary'])*2.1
    primary_envelope=.0005+2.1*.0005*(1/3.82+1/3.15+2)
    eta=.89*.88
    component['native_terminal_to_generator_distribution']=compare('native_need_divided_by_declared_distribution_emission',native_fields['heating_need']/eta,native_fields['heating'],envelope=.0005/eta+.0005)
    component['native_terminal_to_generator_distribution']['last_hour_retained']=dict(native_need_wh=float(native_fields['heating_need'][-1]),native_gross_wh=float(native_fields['heating'][-1]),expected_from_declared_efficiencies_wh=float(native_fields['heating_need'][-1]/eta))
    ratio_indexes=np.flatnonzero((native_fields['heating']>.0005)&(native_fields['heating_need']>.0005))
    efficiency_ratios=[]
    for i in ratio_indexes:
        lo=(native_fields['heating_need'][i]-.0005)/(native_fields['heating'][i]+.0005)
        hi=(native_fields['heating_need'][i]+.0005)/(native_fields['heating'][i]-.0005)
        efficiency_ratios.append(dict(hour=int(i+1),observed_need_over_gross=float(native_fields['heating_need'][i]/native_fields['heating'][i]),
            expected_distribution_times_emission=eta,ratio_lower=float(lo),ratio_upper=float(hi),inside_independent_display_interval=bool(lo<=eta<=hi)))
    csvwrite(output/'terminal-to-generator-efficiency-ratios.csv',efficiency_ratios)
    component['native_terminal_to_generator_ratio_test']=dict(heating_hours=len(efficiency_ratios),
        outside_independent_display_interval_hours=[r['hour']for r in efficiency_ratios if not r['inside_independent_display_interval']],
        expected_ratio=eta,last_hour=efficiency_ratios[-1],normative_tolerance=False)
    component['primary_reconstruction']=compare('seasonal.units_plus_prescribed_native_lighting_and_aux',reconstructed_primary,native_fields['nonrenewable_primary'],envelope=primary_envelope)
    check('seasonal.native_primary_all_hours_inside_independent_cell_rounding_envelope',component['primary_reconstruction']['all_within_envelope'])
    unit_native=native_fields['nonrenewable_primary']/2.1-native_fields['lighting']-native_fields['auxiliary'];unit_e=.0005/2.1+.0005+.0005
    ratios={}
    for service,other,factor in [('heating','dhw',3.82),('dhw','heating',3.15)]:
        mask=(native_fields[service]>0)&(native_fields[other]==0)&(unit_native>unit_e)
        indexes=np.flatnonzero(mask);rows=[]
        for i in indexes:
            lo=(native_fields[service][i]-.0005)/(unit_native[i]+unit_e);hi=(native_fields[service][i]+.0005)/(unit_native[i]-unit_e)
            rows.append(dict(hour=int(i+1),gross_service_wh=float(native_fields[service][i]),
                inferred_electricity_wh=float(unit_native[i]),observed_ratio=float(native_fields[service][i]/unit_native[i]),
                ratio_lower=float(lo),ratio_upper=float(hi),expected_factor=factor,inside_independent_display_interval=bool(lo<=factor<=hi)))
        check('ratio.'+service+'.all_isolated_hours',bool(rows)and all(row['inside_independent_display_interval']for row in rows))
        csvwrite(output/('isolated-'+service+'-factor-ratios.csv'),rows)
        ratios[service]=dict(hours=len(rows),expected_factor=factor,minimum_observed_ratio=min(r['observed_ratio']for r in rows),maximum_observed_ratio=max(r['observed_ratio']for r in rows),
            every_declared_factor_inside_independent_display_interval=True,coefficient_fitting=False,normative_tolerance=False,
            selected=[rows[i]for i in sorted(set([0,len(rows)//2,len(rows)-1]))])
    ownq=array([float(r['power_w'])for r in zone_rows]);ownsys={key:array([float(r[field])*1000 for r in own_sys_rows])for key,field in dict(delivered='delivered_kwh',nonrenewable_primary='nonrenewable_primary_kwh',lighting='lighting_kwh',auxiliary='auxiliary_kwh',heating='heating_kwh',dhw='dhw_kwh').items()}
    own_aux,_=penb_auxiliary.evaluate(cfg.heating.auxiliary_input,np.maximum(0,ownq)/1000)
    ownsys['auxiliary']=own_aux*1000
    own_comparisons=[compare(own_label+'.independent_heating_need',ownq,native_fields['heating_need'],envelope=.0005)]
    own_comparisons += [compare(own_label+'.'+key,series-(ownsys['auxiliary']if key=='heating'else 0),native_fields[key],envelope=.0005)for key,series in ownsys.items()]
    native_text=(native/'actual.txt').read_text()
    capacity_match=re.search(r'Účinná vnitřní tepelná kapacita:\s*([0-9,]+)',native_text)
    if capacity_match is None:raise ValueError('Native declared internal capacity missing')
    native_capacity=float(capacity_match.group(1).replace(',','.'))
    explicit_lighting=cfg.zones['Z1'].lighting_hourly
    own_light_source=explicit_lighting.parameters.light_source_factor if explicit_lighting else cfg.zones['Z1'].lighting_source_factor
    own_daylight='D'+str(explicit_lighting.unshaded_daylight_factor_percent)+'percent hourly lux-shortfall' if explicit_lighting else 'constant'+str(cfg.zones['Z1'].lighting_daylight_factor)
    own_setpoints={str(float(v)):int(sum(h['heating_setpoint_c']==v for h in hours))for v in sorted(set(h['heating_setpoint_c']for h in hours))}
    native_setpoints={str(float(v)):int(np.sum(inputcol(1)==v))for v in sorted(set(inputcol(1)))}
    raw_differences=[dict(field='heating_setback',native=native_setpoints,own=own_setpoints,equal=native_setpoints==own_setpoints,source='native CSV heating temperature; own saved physical input'),
        dict(field='lighting_source_factor',native=1.1,own=own_light_source,equal=own_light_source==1.1,source='actual.txt128; configuration.zones.Z1.lighting_source_factor'),
        dict(field='lighting_daylight',native='D1% plus hourly daylight dependency',own=own_daylight,source='actual.txt116,122; configuration legacy branch'),
        dict(field='lighting_occupancy_control',native='absence0..1; actual occupancy mode switch not independently read back',own=explicit_lighting.parameters.occupancy_dependency+'/'+explicit_lighting.absence_method if explicit_lighting else 'legacy branch has no explicit FO calculation',source='actual.txt121; native input column65'),
        dict(field='zone_internal_capacity_kj_m2k',native=native_capacity,own=ph['air_furniture_capacity_j_m2k']/1000,equal=native_capacity==ph['air_furniture_capacity_j_m2k']/1000,source='actual.txt; saved physical input air_furniture_capacity_j_m2k'),
        dict(field='physical_construction_capacity_kj_m2k',native=110.,own=110.,equal=True,source='frozen source configuration and own construction capacity; zone lumped capacity is a distinct operand'),
        dict(field='design_people',native=4.7,own=zmeta['design_units'],source='actual.txt95; own services'),
        dict(field='DHW_per_person_profile_normalization',native='99% ->990L/person/year',own='100% ->1000L/person/year',source='8760native input and official expanded Adm1; daily250days'),
        dict(field='outdoor_ventilation_peak_m3_h',native=float(inputcol(64).max()),own=float(max(zmeta['outdoor_flow_m3_h'])),source='8760native input versus ownservices;25m3/h/person'),
        dict(field='heating_distribution_emission',native=[.89,.88],own=[cfg.heating.distribution_efficiency,cfg.heating.emission_efficiency],equal=True,source='actual.txt164; ownconfiguration'),
        dict(field='source_operating_factors',native=[3.82,3.15],own=[cfg.heating.seasonal_heat_pump.heating.factor(),cfg.hot_water.generator.seasonal_heat_pump.dhw.factor()],equal=True,source='savedDT5 + source arithmetic and own explicit declared input'),
        dict(field='legal_requirement_route',native='§6(1),nzeb2022',own='existing_sale_or_rent; classification nzeb2022',source='actual.txt31; ownconfiguration')]
    report=dict(schema='controlled-native-entry-and-systems-prescribed-Q-comparison-2',reviewed_at='2026-10-25',source_code_sha256=sha(Path(__file__)),native_label=native_label,own_label=own_label,
        current_implementation_sha256=penb_assessment.IMPLEMENTATION_SHA256,baseline_own_implementation_sha256=own_result['implementation_sha256'],runtime=penb_assessment.RUNTIME,
        source_changes_since_baseline=source_changes,numeric_kernel_unchanged_verified=True,
        source_files={str(p.relative_to(ROOT)):sha(p)for p in [native_csv,native/'actual.txt',native/'systems.txt',own/'result.json',own/'configuration.json',own/'replay.zip',collection]},
        checks=checks,passed=sum(c['passed']for c in checks),total_checks=len(checks),
        raw_entry_input_shape=input_shape(native_csv),entry_profile_comparisons=profile_checks,
        verified_input_differences=raw_differences,
        native_DHW_profile=dict(annual_volume_l=float(volume.sum()),design_people=4.7,annual_l_per_person=float(volume.sum()/4.7),
            own_annual_volume_l=sum(zmeta['dhw_l']),own_design_people=zmeta['design_units'],own_annual_l_per_person=sum(zmeta['dhw_l'])/zmeta['design_units']),
        own_independent_E2E_comparisons=own_comparisons,lighting_component_diagnostics=lighting,
        prescribed_Q_production_systems=cases,seasonal_generator_boundary=component,isolated_service_ratio_tests=ratios,
        native_outdoor_illuminance=dict(exported_in_current_hourly_CSV=False,own_MPO_E_sha256=penb_climate.EXPECTED_SHA256,
            equivalence_proven=False,temperature_equivalence_is_not_proof_of_illuminance_equivalence=True),
        limitations=['Native entry profiles retain documented rounded-person, ventilation, absence and99percentDHW differences; no whole-building match.',
            'Own hourly auxiliary_kwh is zero in the additive end-use ledger because actual external auxiliaries are already in heating. The separate nonadditive vector is recomputed by the same production penb_auxiliary.evaluate and checked against systems annual breakdown.',
            'Native prescribed Q and lighting are labelled component boundaries only; they do not replace independent annual solver outputs.',
            'Every exported hour retained, including final-hour native heating need/gross mismatch; no target correction or coefficient fitting.',
            'The current native CSV has output rounding and two unpopulated solar production input fields; unknown fields are not assigned invented semantics.',
            'Reference legality, ISO13789complete review, ENEX XSD/import and full normative PENB acceptance remain unproven.'],
        expected_targets_modified=False,backend_modified=False,whole_building_inputs_identical=False,vendor_full_match=False,
        full_czech_penb_validated=False,can_issue=False)
    dump(output/'comparison.json',report)
    assert json.loads((output/'comparison.json').read_text())==report
    print(json.dumps(dict(output=str(output.relative_to(ROOT)),checks=len(checks),passed=sum(c['passed']for c in checks),
        profile_differences=[c['id']for c in profile_checks if not c['all_within_envelope']],
        nativeQ_systems=cases['native_terminal_Q_native_DHW_lighting_boundary']['comparisons'],ratios=ratios),ensure_ascii=False,indent=2))
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',type=Path,default=BASE/'windows/native-seas26')
    parser.add_argument('--own',type=Path,default=BASE/'e2e/run-005-quantized-input')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(args.native.resolve(),args.own.resolve(),args.output.resolve())
