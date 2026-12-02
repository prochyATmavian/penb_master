"""Independent recurrence and source-boundary checks; no new acceptance limit."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from backend import penb_ashrae_tests as suite, penb_hourly

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'artifacts/penb-seasonal-completion-2026-10-25/thermal/sources/940-zone-profile.csv'


def basis():
    return dict(title='Independent synthetic resistance/capacity experiment', edition='synthetic-not-normative',
                sha256='a'*64, locator='tests/test_penb_ashrae_tests.py')


def sample(*, warmup=336, policy='previous_year_tail', case_id='600FF'):
    months = [m for m, count in enumerate(penb_hourly.MONTH_HOURS, 1) for _ in range(count)]
    annual = [dict(month=month, hour_ending=n % 24+1,
                   temperature_c=5 + 8*np.sin(n/170), irradiation_w_m2={'test': 0},
                   heating_setpoint_c=20, cooling_setpoint_c=27, airflow_m3_h=13.7,
                   internal_gains_w=30 + n % 31) for n, month in enumerate(months)]
    prefix = annual[-warmup:] if policy == 'previous_year_tail' else annual[:warmup]
    return dict(name='Independent synthetic case; not the actual ASHRAE case',
        method='ASHRAE-140-2017-inputs/ISO-52016-1-nodal-method', case_id=case_id,
        control_temperature='operative', volume_m3=129.6, input_status='synthetic_verification',
        iso_fixture_operands_reused=False, assumptions_and_mismatches=['Synthetic independent verification; not native input'], scope='single_zone_outdoor_sensible', source_basis=basis(),
        solar_data_policy='nonnegative', floor_area_m2=48,
        air_furniture_capacity_j_m2k=2780, air_capacity_wh_m3k=.34,
        internal_convective_fraction=1, solar_convective_fraction=1,
        heating_convective_fraction=1, cooling_convective_fraction=1,
        heating_capacity_w=0, cooling_capacity_w=0, thermal_bridges_w_k=1.3,
        sky_temperature_difference_k=0, initial_temperature_c=12,
        warmup_hours=warmup, warmup_policy=policy if warmup else 'none', warmup_basis=basis(),
        surfaces=[dict(id='test', kind='window', boundary='outdoors', area_m2=11,
            resistance_m2k_w=1.7, capacity_j_m2k=0, mass_class='I', solar_absorptance=0,
            window_solar_transmittance=0, solar_plane='test', hci_w_m2k=3,
            hri_w_m2k=5, hce_w_m2k=20, hre_w_m2k=4, sky_view=0)],
        hours=copy.deepcopy(prefix + annual))


@pytest.mark.parametrize('warmup,policy', [(0,'none'), (336,'previous_year_tail'), (336,'repeat_first_days')])
def test_actual_kernel_matches_independent_scalar_rc_every_hour(warmup, policy):
    case = suite.AshraeZone.model_validate(sample(warmup=warmup, policy=policy))
    result = suite.execute(case)
    # Two massless surface nodes reduce exactly to a series thermal resistance.
    # Radiative self-exchange cancels for one surface; capacity is only air.
    surface = case.surfaces[0]
    h_surface = surface.area_m2 / (surface.resistance_m2k_w + 1/surface.hci_w_m2k
                                  + 1/(surface.hce_w_m2k+surface.hre_w_m2k))
    h_vent = case.hours[0].airflow_m3_h * case.air_capacity_wh_m3k + case.thermal_bridges_w_k
    capacity_dt = case.floor_area_m2 * case.air_furniture_capacity_j_m2k / 3600
    old = case.initial_temperature_c
    expected = []
    for n, hour in enumerate(case.hours):
        air = (capacity_dt * old + (h_surface+h_vent)*hour.temperature_c + hour.internal_gains_w) / (capacity_dt+h_surface+h_vent)
        inner = air - h_surface*(air-hour.temperature_c)/(surface.area_m2*surface.hci_w_m2k)
        if n >= warmup:
            expected.append((air, (air+inner)/2))
        old = air
    actual = np.array([[h['air_temperature_c'], h['operative_temperature_c']] for h in result['hourly']])
    # Internal numerical equivalence only; inherited verifier's established
    # 1e-8 K criterion is not a newly invented ASHRAE/vendor acceptance limit.
    assert np.max(np.abs(actual-np.array(expected))) < 1e-8
    assert len(actual) == 8760
    assert result['annual_heating_need_kwh'] == result['annual_cooling_need_kwh'] == 0
    assert result['implementation_sha256'] == penb_hourly.IMPLEMENTATION_SHA256
    assert not result['normative_acceptance'] and not result['iso_fixture_reused']
    assert not result['expected_outputs_used_as_solver_inputs']


def test_operative_control_with_336_warmup_is_really_executed():
    data = sample(case_id='940')
    data['heating_capacity_w'] = data['cooling_capacity_w'] = 1e6
    for hour in data['hours']:
        hour['temperature_c'] = -5
    case = suite.AshraeZone.model_validate(data)
    result = suite.execute(case)
    assert result['annual_heating_need_kwh'] > 0
    assert all(abs(row['operative_temperature_c']-20) < 1e-8 for row in result['hourly'])
    assert result['annual_balance']['internal_gains_kwh'] == pytest.approx(sum(h.internal_gains_w for h in case.hours[336:])/1000)


@pytest.mark.parametrize('mutation,match', [
    (lambda d: d.update(method='ISO-52016-1:2017-6.5-sensible'), 'literal'),
    (lambda d: d.update(control_temperature='air'), 'literal'),
    (lambda d: d.update(warmup_hours=335), 'whole warmup days'),
    (lambda d: d['hours'].__setitem__(0, dict(d['hours'][0], temperature_c=44)), 'declared source sequence'),
    (lambda d: d.update(heating_capacity_w=1), 'Free-floating'),
    (lambda d: d['hours'][336].update(month=2), 'Invalid annual'),
])
def test_input_family_missing_native_decisions_and_invalid_sequences_fail_closed(mutation, match):
    data = sample()
    mutation(data)
    with pytest.raises(ValidationError, match=match):
        suite.AshraeZone.model_validate(data)


def test_original_public_inventory_has_six_distinct_payloads_and_exposes_page_error():
    result = suite.native_inventory()
    assert result['unique_native_payloads'] == 6
    assert result['published_900_anchor_returns_900FF']
    assert all(c['encrypted_openssl_salted'] and not c['operands_decoded'] for c in result['cases'])
    assert next(c for c in result['cases'] if c['case_id']=='900')['source_kind']=='unlinked_public_candidate'


def test_profile_decode_uses_actual_csv_not_iso_schedule():
    decoded = suite.decode_zone_profile(PROFILE, floor_area_m2=48, volume_m3=129.6)
    hours = decoded['hours']
    assert len(hours) == 8760
    assert [h['heating_setpoint_c'] for h in hours[:24]] == [10]*7+[20]*16+[10]
    assert all(h['cooling_setpoint_c']==27 for h in hours)
    assert all(h['internal_gains_w']==200.016 for h in hours)
    assert all(h['airflow_m3_h']==53.136 for h in hours)
    assert not decoded['control_temperature_in_csv']
    assert not decoded['radiant_fractions_in_csv']


def test_nonuniform_week_fails_before_unverified_holiday_interpretation(tmp_path):
    import csv
    with PROFILE.open(encoding='utf-8-sig') as file:
        rows = list(csv.reader(file, delimiter=';'))
    rows[9+24][11]='19'
    path=tmp_path/'varying.csv'
    with path.open('w',encoding='utf-8-sig') as file:
        csv.writer(file,delimiter=';').writerows(rows)
    with pytest.raises(ValueError,match='calendar mapping'):
        suite.decode_zone_profile(path,floor_area_m2=48,volume_m3=129.6)


def test_receipt_hash_equality_does_not_fabricate_independent_evidence(tmp_path):
    case=suite.AshraeZone.model_validate(sample())
    source=tmp_path/'source.txt';source.write_text('Independent source capture, tests only')
    hashes={name:suite.canonical_sha(value) for name,value in suite.operand_groups(case).items()}
    data=dict(family=suite.FAMILY,case_id='600FF',producer='REBUILD',capture_method='same normalized model',
              group_sha256=hashes,evidence=[dict(path=str(source),sha256=suite.sha(source),locator='test source',role='capture')],
              unresolved_operands=[],independently_transcribed_from_native=False)
    receipt=suite.EquivalenceReceipt.model_validate(data)
    result=suite.compare_receipt(case,receipt,root=tmp_path)
    assert result['all_operand_hashes_equal']
    assert not result['equivalence_ready_for_review'] and not result['normative_acceptance']
    assert result['project_vendor_tolerance'] is None
    # A physical difference is recorded even when other groups match.
    data['producer']='DEKSOFT';data['group_sha256']['surfaces']='b'*64
    result=suite.compare_receipt(case,suite.EquivalenceReceipt.model_validate(data),root=tmp_path)
    assert not result['all_operand_hashes_equal'] and not result['group_matches']['surfaces']
    source.write_text('Changed source')
    with pytest.raises(ValueError,match='Changed or missing evidence'):
        suite.compare_receipt(case,receipt,root=tmp_path)


def test_variable_warmup_full_opaque_network_against_independent_elimination(tmp_path):
    import os
    from backend import penb_hourly_verifier
    data=sample(case_id='940')
    template=data['surfaces'][0]
    data['surfaces']=[dict(template,id='heavy',kind='opaque',resistance_m2k_w=1.8,
                           area_m2=30,capacity_j_m2k=140865,mass_class='I',solar_absorptance=.6),
                      dict(template,id='distributed',kind='opaque',resistance_m2k_w=2.8,
                           area_m2=48,capacity_j_m2k=110000,mass_class='D',solar_absorptance=.4),
                      template]
    data['internal_convective_fraction']=.4
    data['solar_convective_fraction']=.1
    data['sky_temperature_difference_k']=11
    data['heating_capacity_w']=data['cooling_capacity_w']=1e6
    data['surfaces'][2]['window_solar_transmittance']=.71
    for n,hour in enumerate(data['hours']):
        hour['irradiation_w_m2']['test']=max(0,600*np.sin((hour['hour_ending']-6)*np.pi/12))
        hour['heating_setpoint_c']=10 if hour['hour_ending']<=7 or hour['hour_ending']==24 else 20
    # Re-establish the explicitly declared prefix after modifying annual data.
    data['hours'][:336]=copy.deepcopy(data['hours'][-336:])
    case=suite.AshraeZone.model_validate(data)
    actual=suite.execute(case,trace_hours=[0,7,8759])
    expected=penb_hourly_verifier.solve(case.model_dump(mode='json'),trace_hours=[0,7,8759])
    errors={key:max(abs(a[key]-b[key]) for a,b in zip(actual['hourly'],expected['hourly']))
            for key in ('power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c')}
    assert errors['power_w']<1e-6
    assert max(v for k,v in errors.items() if k!='power_w')<1e-8
    assert len(expected['hourly'])==8760
    # Explicitly requested agent output only; ordinary/sharded tests use tmp.
    target=Path(os.environ.get('REBUILD_ASHRAE_AUDIT_DIR',tmp_path))
    target.mkdir(parents=True,exist_ok=True)
    report=dict(kind='new_test_execution_synthetic_not_native_940',hours_compared=8760,warmup_hours=336,
                independent_formulation='surface Thomas elimination plus two-variable air/radiation balance',
                differences=errors,expected_published_outputs_used=False,source_transcription_verified=False,
                normative_acceptance=False,project_vendor_tolerance=None,
                production_sha256=penb_hourly.IMPLEMENTATION_SHA256,adapter_sha256=suite.sha(Path(suite.__file__)))
    (target/'synthetic-independent-metrics.json').write_text(json.dumps(report,indent=2)+'\n')


def test_original_tmy_is_decoded_by_primary_field_positions_not_matched_to_outputs():
    path=suite.DATA/'companion-2017/DRYCOLD.TMY'
    assert suite.sha(path)=='e1f4efc2476706d03eb2e4fd249b1a5ffe84ca961a9977e2e0db9ac5f67b6dbd'
    weather=suite.decode_original_tmy_temperature_ghi(path)
    assert len(weather['records'])==8760
    assert weather['records'][0]['temperature_c']==0
    assert weather['records'][23]['temperature_c']==-4.4
    assert [round(m['temperature_mean_c'],2) for m in weather['monthly']]==[-1.69,-.60,3.56,9.31,14.04,18.16,22.69,21.16,16.85,9.49,3.49,-.71]
    assert weather['annual_ghi_kwh_m2']==pytest.approx(1831.8213888888893)
    assert not weather['solar_transposition_verified']
    assert weather['time_policy']=='untransformed_original_TMY_solar_record_order'


def test_displayed_u_identity_preserves_declared_films_without_claiming_native_layers():
    surface=suite.AshraeZone.model_validate(sample()).surfaces[0]
    resistance=suite.displayed_u_resistance(.508,surface)
    u=1/(resistance+1/(surface.hci_w_m2k+surface.hri_w_m2k)+1/(surface.hce_w_m2k+surface.hre_w_m2k))
    assert u==pytest.approx(.508)
    with pytest.raises(ValueError,match='nonpositive'):
        suite.displayed_u_resistance(1000,surface)
