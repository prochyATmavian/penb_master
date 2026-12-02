"""Acceptance boundaries for the DEKSOFT whole-chain campaign."""
import copy
import json
import subprocess
import sys
from scripts import validate_penb_deksoft_e2e as audit


def test_complete_monthly_product_path_rejects_instead_of_silently_switching_method():
    r = audit.product_input_contract()
    assert r['status'] == 'unsupported'
    assert not r['same_input_full_product_path'] and not r['fallback_to_hourly']
    assert any(e['path'] == 'method' for e in r['errors'])


def test_rounded_sum_consistency_is_not_independent_acceptance():
    text = 'Q (kWh)\t' + '\t'.join(['1']*12) + '\t12\n'
    r = audit.printed_sum_consistency(text)
    assert len(r) == 1 and r[0]['possible_consistency']
    assert r[0]['independent_calculation'] is False
    assert not audit.printed_sum_consistency(text.replace('\t12\n', '\t100\n'))[0]['possible_consistency']


def test_reference_ground_targets_do_not_enter_prediction(monkeypatch):
    before = audit.reference_ground_predictions()
    original = audit.legacy.extract
    def changed_targets():
        inputs, targets = original()
        altered = copy.deepcopy(targets)
        altered['monthly']['reference']['heating'] = ['999999']*12
        return inputs, altered
    monkeypatch.setattr(audit.legacy, 'extract', changed_targets)
    assert audit.reference_ground_predictions() == before
    assert before['monthly_minimum_interpretation_normatively_accepted'] is False


def test_derived_reference_ground_interpretations_remain_separate():
    r = audit.run()
    checks = r['reference_ground']['checks']
    physical = [c for c in checks if c['metric'].startswith('physical_')]
    vendor = [c for c in checks if c['metric'].startswith('vendor_')]
    assert len(physical) == len(vendor) == 24
    assert all(c['strict_status'] == 'fail' for c in physical)
    assert all(c['strict_status'] == 'pass' for c in vendor)
    assert r['full_same_input_e2e_status'].startswith('FAIL')
    assert not r['full_czech_penb_validated'] and not r['can_issue']


def test_conditional_classes_never_become_upstream_validation():
    r = audit.run()['accounting']
    assert not r['independent_building_calculation']
    assert r['classes']['nonrenewable_primary']['energy_class'] == 'A'
    assert r['classes']['delivered']['energy_class'] == 'A'
    assert r['classes']['mean_u']['energy_class'] == 'C'
    assert all(not c['independent_upstream_result'] for c in r['classes'].values())


def test_campaign_cli_cannot_report_success_when_product_path_is_unsupported():
    r = subprocess.run([sys.executable, str(audit.ROOT/'scripts/validate_penb_deksoft_e2e.py')],
        cwd=audit.ROOT, capture_output=True, text=True)
    assert r.returncode == 2, r.stderr
    summary = json.loads(r.stdout)
    assert summary['product_path'] == 'unsupported' and not summary['can_issue']


def test_vendor_coverage_does_not_merge_reference_purposes_or_claim_product_acceptance():
    r = audit.vendor_sample_coverage()
    assert len(r['cases']) == 6 and r['accepted_independent_full_building_cases'] == 0
    bd = next(c for c in r['cases'] if c['building'] == 'bd1' and c['method'] == 'monthly')
    required = bd['indicators']['requirement_reference']['celkem primární neob. energ.'][3]
    classified = bd['indicators']['classification_reference']['celkem primární neob. energ.'][3]
    assert audit.legacy.number(required) == 343392
    assert audit.legacy.number(classified) == 209210
    assert all(not c['our_independent_building_result'] for c in r['cases'])
