"""Causal controls and a prospective holdout for the RD1 vendor adapter."""
import copy
import hashlib
import pytest

from scripts import validate_penb_deksoft_infiltration_controls as replay
from scripts import validate_penb_deksoft_airflow as initial


def test_original_difference_and_prospective_window_intervention_are_reproduced():
    r = replay.run()
    assert r['summary'] == dict(pass_count=239, checks_count=240, fail_count=1)
    assert r['cases']['original']['pass_count'] == 48
    assert r['cases']['roof_window_18_holdout']['pass_count'] == 48
    assert r['prospective_holdout_exactly_reproduced']
    assert r['altitude_intervention_invariant_at_printed_precision']
    assert r['restored_output_equal_original_at_printed_precision']
    assert r['maximum_mass_balance_error_kg_h'] < 1e-7
    failures = [c for case in r['cases'].values() for c in case['checks'] if c['strict_status'] != 'pass']
    assert [(c['case'], c['metric']) for c in failures] == [
        ('height_0_unshielded cooling', 'reference_infiltration.month3')]
    assert failures[0]['difference'] == pytest.approx(-.05115040623519329)
    assert not r['can_issue'] and not r['full_actual_reference_penb_validated']
    assert not r['normative_monthly_wind_distribution_validated']
    assert not r['general_vendor_mapping_validated']


def test_compatibility_allocation_does_not_rewrite_physical_window_classification():
    vendor = replay.extract_inputs('original')
    geometric = initial.extract_inputs()
    assert sum(s['area_m2'] for s in vendor['facade']) == pytest.approx(155.4)
    assert sum(s['area_m2'] for s in vendor['roof']) == pytest.approx(118.4)
    assert sum(s['area_m2'] for s in geometric['roof']) == pytest.approx(122)
    assert {s['id'] for s in vendor['facade']} >= {'VYP-9', 'VYP-13'}
    assert vendor['altitude_form_m'] == 300
    assert vendor['n50_h'] == .6
    assert vendor['volume_m3'] == 424
    req = replay.requests(vendor)
    assert 'altitude_density' not in req['heating']['envelope']
    assert req['heating']['hours'][0]['site_wind_m_s'] == pytest.approx(3.6 * .9)


def test_zero_stack_wind_control_obeys_analytical_scaling_without_target_input():
    mild = replay.extract_inputs('height_0_mild')
    unshielded = replay.extract_inputs('height_0_unshielded')
    assert mild['height_m'] == unshielded['height_m'] == 0
    base = replay.predict(replay.requests(unshielded))
    changed = replay.predict(replay.requests(mild))
    # With all paths at z=0 and balanced other mass, scaling v by k scales
    # every pressure by k² and all volume/mass flows by k^(2n).
    n = mild['reviewed_defaults']['exponent']
    for mode in base:
        for a, b in zip(base[mode]['hourly'], changed[mode]['hourly']):
            assert b['reference_pressure_pa'] == pytest.approx(a['reference_pressure_pa'] * .9**2, abs=1e-10)
            assert b['infiltration_equivalent_reference_m3_h'] == pytest.approx(
                a['infiltration_equivalent_reference_m3_h'] * .9**(2*n), abs=1e-9)
    doubled = copy.deepcopy(mild)
    doubled['n50_h'] *= 2
    predicted = replay.predict(replay.requests(doubled))
    assert predicted['heating']['hourly'][0]['infiltration_mass_kg_h'] == pytest.approx(
        2 * changed['heating']['hourly'][0]['infiltration_mass_kg_h'])


def test_visible_inputs_and_holdout_receipt_are_immutable_and_restored():
    manifest = replay.read(replay.DATA / 'source-manifest.json')
    assert manifest['prospective']['predicted_before_output_capture']
    for name, digest in manifest['source_files_sha256'].items():
        assert hashlib.sha256((replay.DATA / name).read_bytes()).hexdigest() == digest
    before = replay.extract_inputs('original')
    restored = replay.read(replay.DATA / 'restored-zone-form.json')
    assert replay.independent.value(restored, 'Průměrná výška zóny') == before['height_m'] == 4.5
    surfaces = replay.read(replay.DATA / 'restored-surfaces-form.json')
    v9 = next(row for row in surfaces if row['text'].startswith('VYP-9\t'))
    assert replay.original.number(v9['fields'][5]['value']) == 1.8
