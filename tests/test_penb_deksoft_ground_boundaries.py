"""Frozen live controls, prospective prediction and physical limits."""
import copy
import hashlib
import json

import pytest
from scripts import validate_penb_deksoft_ground_boundaries as audit
from scripts import validate_penb_deksoft_ventilation as previous
from scripts import validate_penb_deksoft_independent as physical


def test_new_live_controls_and_original_rd1_calculation_boundaries_match_without_relaxation():
    r = audit.run()
    assert r['summary'] == dict(pass_count=576, checks_count=576, fail_count=0)
    assert sum(c['pass_count'] for c in r['older_new_metrics'].values()) == 384
    assert sum(c['checks_count'] for c in r['older_new_metrics'].values()) == 384
    assert not r['production_engine_modified'] and not r['coefficients_fitted']
    assert not r['normative_ground_interpretation_accepted'] and not r['can_issue']


def test_unseen_depth_prediction_replays_exactly_and_rejected_first_hypothesis_is_retained():
    r = audit.run()
    assert r['cases']['annual_depth_1m']['prospective_monthly_exactly_reproduced']
    assert r['cases']['monthly_zero_bridges']['prospective_monthly_exactly_reproduced']
    assert not r['cases']['annual_zero_bridges']['prospective_monthly_exactly_reproduced']
    assert any(c['strict_status'] == 'fail' for c in r['initial_rejected_hypothesis'])
    p = audit.read('ground-depth1-prospective.json')
    assert p['vendor_result_not_yet_requested']


def test_monthly_redistribution_has_zero_annual_energy_and_separate_winter_effect():
    inputs = audit.extract_inputs('annual_depth_1m')
    result = audit.predict(inputs)
    for mode, ti in [('heating', 20), ('cooling', 22)]:
        dt = [ti - t for t in inputs['physical']['pressure']['climate']['temperature_c']]
        delta = [(row['htr_calculation_w_k'] - row['htr_average_w_k']) * t * d * 24 / 1000
            for row, t, d in zip(result['monthly'][mode], dt, physical.DAYS)]
        assert sum(delta) == pytest.approx(0, abs=1e-10)
        assert delta[0] < 0 and delta[6] > 0


def test_without_edge_insulation_average_and_calculation_boundaries_coincide():
    inputs = audit.extract_inputs('annual_depth_1m')
    inputs['physical']['envelope']['slab']['edge_insulation'] = []
    result = audit.predict(inputs)
    assert result['edge_h_w_k'] == 0
    assert all(m['htr_average_w_k'] == m['htr_calculation_w_k']
        for mode in result['monthly'].values() for m in mode)


def test_prediction_never_reads_target_protocol_rows(monkeypatch):
    inputs = audit.extract_inputs('annual_depth_1m')
    monkeypatch.setattr(audit.parse, 'protocol_row', lambda *a, **kw: (_ for _ in ()).throw(
        AssertionError('An expected protocol cannot be an operand.')))
    assert audit.predict(inputs)['monthly']['heating'][0]['transmission_kwh'] > 0


def test_previous_600_checks_are_unchanged_and_new_sources_keep_their_hashes():
    assert previous.run()['summary'] == dict(pass_count=600, checks_count=600, fail_count=0)
    manifest = audit.read('source-manifest.json')
    assert not manifest['protected_full_standards_retained']
    for name, digest in manifest['source_sha256'].items():
        assert hashlib.sha256((audit.ROOT / name).read_bytes()).hexdigest() == digest
