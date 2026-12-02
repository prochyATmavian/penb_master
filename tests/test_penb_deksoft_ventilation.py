"""Exact input interventions distinguish source precision from engine error."""
import hashlib
import json
import pytest

from scripts import validate_penb_deksoft_ventilation as replay


def test_all_exact_input_controls_and_subsequent_quantities_match():
    r = replay.run()
    assert r['summary'] == dict(pass_count=600, checks_count=600, fail_count=0)
    assert r['historical_strict_summary'] == dict(pass_count=239, checks_count=240, fail_count=1)
    assert not r['historical_targets_or_tolerances_modified']
    assert all(c['prospective_pressure_exactly_reproduced'] for c in r['cases'].values())
    # The pre-correction rounded-Rf forecast is retained, never overwritten.
    assert r['cases']['zero_leakage_no_recovery']['prospective_monthly_exactly_reproduced'] is False
    assert r['cases']['explicit_area_repeat']['prospective_monthly_exactly_reproduced'] is True
    assert not r['production_solver_modified'] and not r['coefficients_fitted']
    assert not r['can_issue'] and not r['full_actual_reference_penb_validated']
    assert not r['normative_monthly_heating_need_validated']


def test_same_printed_climate_is_not_the_same_unrounded_vendor_input():
    r = replay.run()['climate_precision_experiment']
    assert r['same_printed_temperature_and_wind']
    assert r['different_vendor_infiltration']
    assert r['exact_small_case_pass_count'] == 48
    assert not r['original_unrounded_climate_reconstructed_or_used']
    case = replay.predict(replay.extract_inputs('height0_n50_0.6'))
    march = case['pressure']['cooling']['hourly'][2]
    assert march['infiltration_equivalent_reference_m3_h'] == pytest.approx(3.548849593764807)
    assert replay.controls.target_rows((replay.DATA/'height0-n50-0.6-exact-actual.txt').read_text(),
        'Vlea,in (m3/h)')['cooling'][2] == '3,5'


def test_source_n50_scales_mass_and_volume_without_changing_pressure():
    large = replay.predict(replay.extract_inputs('height0_n50_6'))
    small = replay.predict(replay.extract_inputs('height0_n50_0.6'))
    for mode in ['heating', 'cooling']:
        for a, b in zip(large['pressure'][mode]['hourly'], small['pressure'][mode]['hourly']):
            assert a['reference_pressure_pa'] == pytest.approx(b['reference_pressure_pa'], abs=1e-10)
            for metric in ['infiltration_m3_h', 'infiltration_mass_kg_h', 'infiltration_equivalent_reference_m3_h']:
                assert a[metric] == pytest.approx(10*b[metric], abs=1e-8)


def test_zero_leakage_and_recovery_controls_separate_heat_terms():
    rec = replay.predict(replay.extract_inputs('zero_leakage'))
    none = replay.predict(replay.extract_inputs('zero_leakage_no_recovery'))
    for mode in ['heating', 'cooling']:
        for p in rec['pressure'][mode]['hourly']:
            assert p['reference_pressure_pa'] is None
            assert p['infiltration_m3_h'] == p['infiltration_mass_kg_h'] == 0
        for h in none['monthly'][mode]:
            assert h['hve_w_k'] == pytest.approx(.33*127.2)
    for a, b in zip(rec['monthly']['heating'], none['monthly']['heating']):
        assert a['hve_w_k'] == pytest.approx(.33*127.2*.15)
        assert a['reported_average_time_constant_h'] > b['reported_average_time_constant_h']
        assert a['htr_average_w_k'] == b['htr_average_w_k']
    # Dynamic donor mass heat and the explicitly declared monthly .33
    # convention remain separate, rather than silently relabelling either.
    normal = replay.predict(replay.extract_inputs('normal'))
    incoming = normal['pressure']['heating']['hourly'][0]
    monthly = normal['monthly']['heating'][0]
    assert monthly['hve_w_k'] == pytest.approx(.33*(127.2*.15+incoming['infiltration_m3_h']))
    assert monthly['hve_w_k'] != pytest.approx(.33*(127.2*.15+incoming['infiltration_equivalent_reference_m3_h']))
    assert monthly['ventilation_kwh'] == pytest.approx(monthly['hve_w_k']*21.3*744/1000)


def test_original_floor_U_is_used_instead_of_rounded_derived_Rf():
    inputs = replay.extract_inputs('zero_leakage_no_recovery')
    r = inputs['floor_resistance_derivation']
    assert r['original_construction_u_w_m2k'] == .234
    assert r['construction_internal_film_m2k_w'] == .17
    assert r['construction_external_air_film_m2k_w'] == 0
    assert r['rounded_derived_preview_m2k_w'] == 4.104
    assert r['raw_floor_resistance_m2k_w'] == 1/.234-.17
    result = replay.predict(inputs)
    assert result['monthly']['heating'][3]['reported_average_time_constant_h'] == pytest.approx(51.54978020320846)


def test_manual_input_receipts_and_original_archives_are_preserved():
    manifest = replay.read('source-manifest.json')
    for name, digest in manifest['source_files_sha256'].items():
        assert hashlib.sha256((replay.DATA/name).read_bytes()).hexdigest() == digest
    assert manifest['climate_entry_method'] == 'manual visible monthly input fields'
    assert not manifest['csv_upload_completed']
    for entry in manifest['prospective_receipts']:
        assert entry['predicted_before_output_capture']
    for name, digest in manifest['historical_artifacts_sha256'].items():
        assert hashlib.sha256((replay.ROOT/name).read_bytes()).hexdigest() == digest
