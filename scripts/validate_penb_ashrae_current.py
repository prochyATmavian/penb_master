#!/usr/bin/env python3
"""Audit public ASHRAE native sources and run fully explicit normalized cases.

No ISO fixture is silently used for a missing native operand. Example:
  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    .venv/bin/python scripts/validate_penb_ashrae_current.py --case captured-940.json \
      --receipt independent-dek-940.json --output /tmp/ashrae-run.json
Without --case this performs the useful source/profile/equivalence audit only;
it explicitly reports zero numerical cases executed.
"""
import argparse
import gzip
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_ashrae_tests as suite


def source_audit():
    profile = ROOT / 'artifacts/penb-seasonal-completion-2026-10-25/thermal/sources/940-zone-profile.csv'
    decoded = suite.decode_zone_profile(profile, floor_area_m2=48, volume_m3=129.6)
    original = ROOT / 'validation/penb/iso52016-current-2026-10-19/940-input.json.gz'
    iso = json.loads(gzip.decompress(original.read_bytes()))
    tmy=suite.decode_original_tmy_temperature_ghi(suite.DATA/'companion-2017/DRYCOLD.TMY')
    tmy_records=tmy.pop('records')
    annual_iso=iso['hours'][iso['warmup_hours']:]
    native_means=[-1.69,-.60,3.56,9.31,14.04,18.16,22.69,21.16,16.85,9.49,3.49,-.71]
    tmy['comparison']=dict(native_monthly_screen_mean_c=native_means,
        twelve_native_screen_means_equal_rounded_tmy=[round(r['temperature_mean_c'],2)==v for r,v in zip(tmy['monthly'],native_means)],
        native_monthly_checksum_is_hourly_equivalence=False,
        iso_temperature_different_hours=sum(a['temperature_c']!=b['temperature_c'] for a,b in zip(tmy_records,annual_iso)),
        iso_horizontal_irradiance_different_hours=sum(a['ghi_w_m2']!=b['irradiation_w_m2']['HOR'] for a,b in zip(tmy_records,annual_iso)),
        iso_horizontal_annual_kwh_m2=sum(h['irradiation_w_m2']['HOR'] for h in annual_iso)/1000,
        iso_horizontal_maximum_absolute_difference_w_m2=max(abs(a['ghi_w_m2']-b['irradiation_w_m2']['HOR']) for a,b in zip(tmy_records,annual_iso)),
        new_read_of_old_iso_input=True,new_numerical_model_test=False)
    # Fresh native UI observations transferred by the parent agent. CSV confirms
    # only its exported operands; the UI observations are not a newly run test.
    native = dict(floor_area_m2=48., air_furniture_capacity_j_m2k=2780.,
                  warmup_hours=336, internal_convective_fraction=.4,
                  solar_convective_fraction=.1, heating_convective_fraction=1.,
                  cooling_convective_fraction=1.)
    known = [dict(operand=k, native_captured=v, original_iso=iso[k], exactly_equal=v == iso[k],
                  evidence_kind='fresh_native_UI_reading_transferred_by_parent',
                  numerical_test=False) for k, v in native.items()]
    hours = decoded.pop('hours')
    for key in ('internal_gains_w', 'airflow_m3_h', 'heating_setpoint_c', 'cooling_setpoint_c'):
        lhs = [row[key] for row in hours]
        rhs = [row[key] for row in iso['hours'][iso['warmup_hours']:]]
        known.append(dict(operand=key, evidence_kind='fresh_supported_native_CSV_export',
                          native_first_day=lhs[:24], original_iso_first_day=rhs[:24],
                          different_annual_hours=sum(a != b for a, b in zip(lhs, rhs)),
                          maximum_absolute_operand_difference=max(abs(a-b) for a,b in zip(lhs,rhs)),
                          exactly_equal=lhs == rhs, numerical_test=False))
    return dict(native_inventory=suite.native_inventory(), original_2017_tmy_climate_audit=tmy, captured_940_profile=decoded,
                captured_940_zone=dict(floor_area_external_m2=48., floor_area_internal_m2=48.,
                    volume_external_m3=129.6, volume_internal_m3=129.6,
                    c_int_j_m2k=2780., mechanical_ventilation=False, n50_h=0.,
                    ventilation_ach=.41, ventilation_flow_m3_h=53.136,
                    control_temperature='operative', warmup_hours=336,
                    source_efficiency_mode='fixed', emission_efficiency=1., distribution_efficiency=1.,
                    auxiliary_energy=False,
                    source_kind='fresh_native_UI_reading_by_parent_2026-10-25'),
                same_number_iso_comparison=dict(original_iso_path=str(original), original_iso_sha256=suite.sha(original),
                    operands=known, same_number_means_equivalence=False, original_iso_modified=False),
                unresolved_940_operands=['unrounded physical R and exact native nodal conductances, especially floor outer link',
                    'surface films, sky treatment, solar optics and plane irradiance method',
                    'native hourly solar components/plane irradiance and air heat capacity; temperature only matches12 displayed monthly checksums',
                    'native warmup order, initialization and source schedule prefix'],
                official_2017_companion=dict(path=str(suite.DATA / '140-2017-AccompanyingFiles.zip'),
                    sha256=suite.sha(suite.DATA / '140-2017-AccompanyingFiles.zip'),
                    informative_example_inputs_adopted=False,
                    reason='The primary accompanying README expressly excludes informative example inputs from developing new results.'),
                source_evidence_is_new_test_execution=False)


def displayed_940_diagnostic(*, variant='base'):
    """Runable screen-operand experiment, explicitly retaining unresolved inputs.

    This does not pretend that ISO solar/climate data equal native ASHRAE data.
    Rounded-U perturbations are a sensitivity experiment, never acceptance limits.
    """
    import copy
    original=ROOT/'validation/penb/iso52016-current-2026-10-19/940-input.json.gz'
    data=json.loads(gzip.decompress(original.read_bytes()))
    profile=ROOT/'artifacts/penb-seasonal-completion-2026-10-25/thermal/sources/940-zone-profile.csv'
    schedule=suite.decode_zone_profile(profile,floor_area_m2=48,volume_m3=129.6)['hours']
    annual=copy.deepcopy(data['hours'][data['warmup_hours']:])
    for hour, control in zip(annual,schedule): hour.update(control)
    data.update(name='940 displayed-native operands with declared ISO-weather diagnostic substitutions',
        method='ASHRAE-140-2017-inputs/ISO-52016-1-nodal-method',case_id='940',
        control_temperature='operative',volume_m3=129.6,input_status='declared_diagnostic_substitution',
        iso_fixture_operands_reused=True,air_furniture_capacity_j_m2k=2780,warmup_hours=336,
        warmup_policy='repeat_first_days' if variant=='repeat_first_days' else 'previous_year_tail',
        warmup_basis=dict(title='Declared diagnostic 14-day sequence; native ordering not yet captured',
            edition='diagnostic-not-native-verified',sha256=suite.sha(profile),locator=str(profile)),
        source_basis=dict(title='Native DEKSOFT940 UI operands plus explicitly declared diagnostic substitutions',
            edition='ASHRAE140-2017 vendor fixture, viewed2026-10-25',sha256=suite.NATIVE['940'][1],
            locator='artifacts/penb-seasonal-completion-2026-10-25/thermal/940-capture-and-required-operands.json'),
        assumptions_and_mismatches=[
            'Native geometry, displayed U, capacities/classes, absorptance, c_int, profile, outdoor floor and operative control are captured.',
            'All8760 ISO temperatures exactly equal raw official2017 DRYCOLD.TMY; native12 monthly means agree at display precision, but full native hourly temperature equivalence is not yet proven.',
            'ISO surface-plane irradiance is provisionally retained and differs from raw DRYCOLD GHI on4677hours; annualHOR1848.549624 vs rawGHI1831.821389kWhm-2. Native transposition is unresolved.',
            'hci/hri/hce/hre and sky_view/deltaT use previously source-reviewed ISO test operands as declared method choices; native fixed-longwave implementation is unresolved.',
            'R is algebraically derived from displayed three-decimal U minus both declared film resistances; NOT recovered native layer resistance.',
            'Opaque nodal links use ISO52016 general6/3/3/6 network; native floor special h1 and exact layer distribution are unresolved.',
            'Effective window g=.71 is retained as an explicit optical substitution; native only confirms normal-incidence g=.79 and no frame/shading.',
            'Initial20C, air heat capacity and ideal finite H/C capacities are retained from ISO fixture and explicitly unresolved for native.',
            'Warmup336h is confirmed, but its ordering is a declared diagnostic policy, not a native equivalence claim.'
        ])
    sign=-1 if variant=='u_minus_half_display_unit' else 1 if variant=='u_plus_half_display_unit' else 0
    for surface in data['surfaces']:
        key=surface['id']
        if key=='floor': u,capacity,mass=.039,112000,'I'
        elif key=='roof': u,capacity,mass=.319,9104,'D'
        elif surface['kind']=='window': u,capacity,mass=2.984,0,'I'
        else: u,capacity,mass=.508,140865,'I'
        model=suite.penb_hourly.HourlySurface.model_validate(surface)
        surface.update(resistance_m2k_w=suite.displayed_u_resistance(u+sign*.0005,model),
                       capacity_j_m2k=capacity,mass_class=mass,nodal_conductance=None)
        if surface['kind']=='window' and variant=='effective_g_0711':
            surface['window_solar_transmittance']=.711
    data['hours']=(copy.deepcopy(annual[:336]) if data['warmup_policy']=='repeat_first_days'
                   else copy.deepcopy(annual[-336:]))+annual
    if variant!='base':
        data['assumptions_and_mismatches'].append('Sensitivity variant '+variant+'; half display unit presumes nearest rounding only for this experiment, never a normative/vendor tolerance.')
    return suite.AshraeZone.model_validate(data)


def public_weather_940_diagnostic(*, epsilon=1.014, effective_g=.71, component_policy='current_iso_residual_dhi'):
    """Public2017 weather + explicit current solar-method reconstruction.

    Native GHI's12 rounded monthly values match; DNI/DHI reconstruction is
    intentionally NOT described as native hourly equivalence.
    """
    import copy
    from decimal import Decimal,ROUND_HALF_UP
    import numpy as np
    from backend import penb_solar_iso
    case=displayed_940_diagnostic()
    data=case.model_dump(mode='json')
    rows=(suite.DATA/'companion-2017/DRYCOLD.TMY').read_text(encoding='ascii').splitlines()
    ghi=np.array([float((Decimal(int(r[54:58]))/Decimal('3.6')).quantize(Decimal(1),rounding=ROUND_HALF_UP)) for r in rows])
    raw_dni=np.array([0. if int(r[24:28])==9999 else float((Decimal(int(r[24:28]))/Decimal('3.6')).quantize(Decimal(1),rounding=ROUND_HALF_UP)) for r in rows])
    day=np.arange(8760)//24+1;hour=np.arange(8760)%24+1
    geometry=penb_solar_iso.sun_path(day,hour,39.76,-104.86,-7)
    sine=np.sin(np.radians(geometry['altitude_deg']))
    # Explicit diagnostic method choices, not claimed source-native operands:
    # missing raw DNI is zero only on4020 records with exactly zero GHI;
    # midpoint-below-horizon DNI is zero; diffuse is residual then nonnegative,
    # and all reconstructed diffuse records are rounded half-up to1W/m2.
    if component_policy=='native_36_monthly_fingerprint_candidate':
        source=suite.DATA.parents[0]/'solar-2019/DRYCOLD-input.json.gz'
        if suite.sha(source)!='5b699d2073e529a5856f1ad9b8e8a5a88f91b50e4c68703ab5063bf2aefe77d0':
            raise ValueError('Changed independent EPB2019 weather INPUT; expected results are never read.')
        dhi=np.array(json.loads(gzip.decompress(source.read_bytes()))['diffuse_horizontal_w_m2'],dtype=float)
        sine_start=(np.sin(geometry['declination_rad'])*np.sin(geometry['latitude_rad'])+
            np.cos(geometry['declination_rad'])*np.cos(geometry['latitude_rad'])*np.cos(geometry['omega_rad']+np.radians(7.5)))
        dni=np.where(sine_start>0,raw_dni,0.)
    elif component_policy=='current_iso_residual_dhi':
        dni=np.where(sine>0,raw_dni,0.)
        dhi=np.floor(np.maximum(0,ghi-dni*sine)+.5)
    else:raise ValueError('Unknown declared component policy.')
    raw_residual=ghi-dni*sine
    planes=dict(NV=dict(azimuth_deg=0,tilt_deg=90),EV=dict(azimuth_deg=90,tilt_deg=90),
                SV=dict(azimuth_deg=180,tilt_deg=90),WV=dict(azimuth_deg=270,tilt_deg=90),
                HOR=dict(azimuth_deg=0,tilt_deg=0))
    solar=penb_solar_iso.transpose(day,hour,dhi,dni,planes,latitude_deg=39.76,longitude_deg=-104.86,
                                utc_offset_hours=-7,ground_reflectivity=.2,epsilon_coefficient=epsilon)
    annual=data['hours'][336:]
    for n,row in enumerate(annual):
        row['irradiation_w_m2']={key:value['total_w_m2'][n] for key,value in solar['planes'].items()}
    data['hours']=copy.deepcopy(annual[-336:])+annual
    for surface in data['surfaces']:
        if surface['kind']=='window':surface['window_solar_transmittance']=effective_g
    data['assumptions_and_mismatches']=[x for x in data['assumptions_and_mismatches']
        if not x.startswith('ISO surface-plane irradiance')]
    data['assumptions_and_mismatches'].extend([
        'All solar planes are newly computed by current penb_solar_iso source-backed Perez component; no old ISO fixture plane values are used.',
        'Raw2017 TMY GHI is hourly half-up rounded1W/m2; its12 monthly displays equal native940 GHI. This is partial fingerprint, not hourly export proof.',
        'Raw2017 DNI is hourly half-up rounded1W/m2, missing9999→0 only with GHI0, and midpoint-below-horizon DNI→0. This still differs from native monthly DNI.',
        'DHI is a declared diagnostic reconstruction: round_half_up(max(0,GHI−DNI*sin(ISO52010 midpoint altitude)),1W/m2); it differs from native monthly DHI.',
        'TMY solar-hour record order is treated as local standard-time index for this explicit diagnostic; native solar-time conversion remains unresolved.',
        'Ground reflectivity.2 is source2017 reference choice; native albedo not captured. epsilon='+str(epsilon)+'; effective windowg='+str(effective_g)
    ])
    if component_policy=='native_36_monthly_fingerprint_candidate':
        data['assumptions_and_mismatches']=[x for x in data['assumptions_and_mismatches']
            if not x.startswith(('Raw2017 DNI is','DHI is a declared'))]
        data['assumptions_and_mismatches'].extend([
            'DHI is the separate publicEPB2019 DRYCOLD weather INPUT (not expected results); 11 native DHI monthly values match decimal half-up exactly; May69.945 is on the half-display-unit tie (native69.94).',
            'DNI is raw half-up rounded1W filtered tozero when ISO52010 solar altitude at START of hour is nonpositive; all12 native monthly DNI display values match.',
            'The36 monthly TMY-GHI / EPB-DHI / hour-start-DNI fingerprints identify a candidate weather reconstruction (35exact decimal displays plus1half-unit tie), not proof of8760 native rows or normative approval.'
        ])
    data['name']='940 public2017-TMY/Perez diagnostic '+component_policy+'; native8760-row equivalence unresolved'
    month=np.array([r['month'] for r in annual]);native_dhi=[18.39,26.88,46.14,57.11,69.94,63.38,60.03,55.20,39.94,26.28,20.91,16.32]
    native_dni=[170.98,150.46,203.10,193.83,210.03,222.05,237.23,212.63,211.91,209.29,155.69,162.55]
    audit=dict(method='public2017-raw-weather/current-ISO52010-Perez',component_policy=component_policy,
        source_temperature_ghi_sha256=suite.sha(suite.DATA/'companion-2017/DRYCOLD.TMY'),
        solar_implementation_sha256=penb_solar_iso.IMPLEMENTATION_SHA256,
        epsilon_coefficient=epsilon,ground_reflectivity=.2,
        ghi_annual_kwh_m2=float(ghi.sum()/1000),dni_annual_kwh_m2=float(dni.sum()/1000),dhi_annual_kwh_m2=float(dhi.sum()/1000),
        dni_monthly_kwh_m2=[float(dni[month==m].sum()/1000) for m in range(1,13)],
        dhi_monthly_kwh_m2=[float(dhi[month==m].sum()/1000) for m in range(1,13)],
        native_dni_monthly_screen_kwh_m2=native_dni,native_dhi_monthly_screen_kwh_m2=native_dhi,
        direct_horizontal_component_identity_maximum_difference_w_m2=float(np.max(np.abs(ghi-(dhi+dni*sine)))),
        direct_horizontal_component_identity_annual_difference_kwh_m2=float(np.sum(ghi-(dhi+dni*sine))/1000),
        ghi_not_renormalized_into_dni_or_dhi=True,
        missing_raw_dni_records=int(sum(int(r[24:28])==9999 for r in rows)),
        raw_positive_dni_below_midpoint_horizon=int(np.sum((raw_dni>0)&(sine==0))),
        raw_negative_dhi_residual_records=int(np.sum(raw_residual<0)),
        negative_dhi_residual_total_wh_m2=float(np.minimum(0,raw_residual).sum()),
        plane_annual_kwh_m2={key:sum(value['total_w_m2'])/1000 for key,value in solar['planes'].items()},
        plane_negative_value_counts={key:value['negative_total_values'] for key,value in solar['planes'].items()},
        normative_acceptance=False,native_hourly_equivalence=False,old_iso_planes_used=False)
    audit['native_dni_monthly_display_matches']=[round(float(dni[month==m].sum()/1000),2)==v for m,v in enumerate(native_dni,1)]
    audit['native_dhi_monthly_display_matches_under_python_round']=[round(float(dhi[month==m].sum()/1000),2)==v for m,v in enumerate(native_dhi,1)]
    audit['native_display_rounding_caveat']='MayDHI=69.945kWhm-2 is exactly at half-unit display tie; native69.94 vs decimalhalf-up69.95. No normative/vendor tolerance inferred.'
    return suite.AshraeZone.model_validate(data),audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', action='append', type=Path, default=[])
    parser.add_argument('--receipt', action='append', type=Path, default=[])
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--include-hourly', action='store_true')
    parser.add_argument('--screen-940-diagnostic', action='store_true')
    parser.add_argument('--public-weather-940-diagnostic', action='store_true')
    parser.add_argument('--native-fingerprint-weather-940-diagnostic', action='store_true')
    args = parser.parse_args()
    receipts = [suite.EquivalenceReceipt.model_validate_json(p.read_text()) for p in args.receipt]
    executions = []
    for path in args.case:
        case = suite.AshraeZone.model_validate_json(gzip.decompress(path.read_bytes()).decode() if path.suffix=='.gz' else path.read_text())
        comparisons = [suite.compare_receipt(case, receipt, root=ROOT)
                       for receipt in receipts if receipt.case_id == case.case_id]
        executions.append(dict(case_path=str(path), case_file_sha256=suite.sha(path),
            source_equivalence=comparisons,
            calculation=suite.execute(case, include_hourly=args.include_hourly)))
    if args.screen_940_diagnostic:
        from backend import penb_hourly_verifier
        for variant in ('base','u_minus_half_display_unit','u_plus_half_display_unit','effective_g_0711','repeat_first_days'):
            case=displayed_940_diagnostic(variant=variant)
            result=suite.execute(case,include_hourly=True,trace_hours=[0,7,8759])
            independent=None
            if variant=='base':
                peer=penb_hourly_verifier.solve(case.model_dump(mode='json'))
                independent=dict(hours_compared=len(peer['hourly']),
                    maximum_absolute_differences={key:max(abs(a[key]-b[key]) for a,b in zip(result['hourly'],peer['hourly']))
                        for key in ('power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c')},
                    shared_input_transcription=True,validates_native_input_equivalence=False,normative_acceptance=False)
            if not args.include_hourly: result.pop('hourly')
            path=args.output.parent/('940-screen-diagnostic-'+variant+'-input.json.gz')
            path.write_bytes(gzip.compress(case.model_dump_json().encode(),mtime=0))
            executions.append(dict(variant=variant,case_path=str(path),case_file_sha256=suite.sha(path),
                                   source_equivalence=[],independent_equation_check=independent,calculation=result))
    if args.public_weather_940_diagnostic or args.native_fingerprint_weather_940_diagnostic:
        from backend import penb_hourly_verifier
        for epsilon,effective_g in ((1.014,.71),(1.041,.71),(1.014,.711)):
            case,weather_audit=public_weather_940_diagnostic(epsilon=epsilon,effective_g=effective_g,
                component_policy='native_36_monthly_fingerprint_candidate' if args.native_fingerprint_weather_940_diagnostic else 'current_iso_residual_dhi')
            result=suite.execute(case,include_hourly=True,trace_hours=[0,7,8759])
            peer=penb_hourly_verifier.solve(case.model_dump(mode='json'))
            independent=dict(hours_compared=len(peer['hourly']),
                maximum_absolute_differences={key:max(abs(a[key]-b[key]) for a,b in zip(result['hourly'],peer['hourly']))
                    for key in ('power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c')},
                validates_native_input_equivalence=False,normative_acceptance=False)
            if not args.include_hourly:result.pop('hourly')
            label=('native-fingerprint-weather' if args.native_fingerprint_weather_940_diagnostic else 'public-weather')+'-epsilon-'+str(epsilon)+'-g-'+str(effective_g)
            path=args.output.parent/('940-'+label+'-input.json.gz')
            path.write_bytes(gzip.compress(case.model_dump_json().encode(),mtime=0))
            executions.append(dict(variant=label,case_path=str(path),case_file_sha256=suite.sha(path),
                source_equivalence=[],weather_audit=weather_audit,
                independent_equation_check=independent,calculation=result))
    report = dict(reviewed_at='2026-10-25', family=suite.FAMILY, audit=source_audit(),
        cases_executed=len(executions), executions=executions,
        status='executed_not_accepted' if executions else 'source_audited_no_numerical_case_executed',
        normative_acceptance=False, vendor_equivalence_accepted=False,
        full_czech_penb_validated=False, can_issue=False,
        normative_tolerance=None, project_vendor_tolerance=None,
        prior_iso_inputs_targets_and_tolerances_modified=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    restored = json.loads(args.output.read_text())
    if restored['cases_executed'] != len(executions):
        raise ArithmeticError('Saved audit verification failed.')
    print(json.dumps(dict(output=str(args.output), cases_executed=len(executions), status=report['status'])))


if __name__ == '__main__':
    main()
