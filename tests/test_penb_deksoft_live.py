"""Regression evidence for a real vendor sample, including retained failures."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('deksoft_live_benchmark', ROOT/'scripts/validate_penb_deksoft_live.py')
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


def test_capture_originals_are_unchanged_and_not_invented_vendor_files():
    manifest = json.loads((benchmark.DATA/'source-manifest.json').read_text())
    for name, meta in manifest['files'].items():
        assert hashlib.sha256((benchmark.DATA/name).read_bytes()).hexdigest() == meta['sha256'], name
    assert (benchmark.DATA/'rd1-monthly-original.dkp').read_bytes().startswith(b'U2FsdGVkX1')


def test_original_input_dhw_chain_matches_all_published_months():
    inputs, expected = benchmark.extract()
    result = benchmark.run(inputs, expected)
    checks = [r for r in result['checks'] if r['scope'] == 'source_input_dhw_chain']
    assert len(checks) == 12*6+2
    assert all(r['strict_status'] == 'pass' for r in checks)
    assert inputs['net_floor_area_m2'] == 161
    assert inputs['reference_area_m2'] == 192
    assert result['water_totals']['thermal'] == pytest.approx(3834.6843766707066)


def test_water_predictions_do_not_read_expected_targets():
    inputs, expected = benchmark.extract()
    changed_targets = copy.deepcopy(expected)
    changed_targets['monthly']['actual']['water_thermal'] = ['999999']*12
    original = benchmark.run(inputs, expected)
    changed = benchmark.run(inputs, changed_targets)
    assert changed['water_totals'] == original['water_totals']
    assert all(c['strict_status'] == 'fail' for c in changed['checks']
               if c['metric'].startswith('water_thermal.month'))
    warmer = copy.deepcopy(inputs)
    warmer['water_hot_c'] += 5
    assert benchmark.run(warmer, expected)['water_totals']['useful'] > original['water_totals']['useful']


def test_season_difference_is_preserved_in_both_actual_and_reference_cases():
    result = benchmark.run(*benchmark.extract())
    assert result['diagnostics']['actual']['difference_kwh'] > 30
    assert result['diagnostics']['reference']['difference_kwh'] > 70
    for case, month in [('RD1 actual', 7), ('RD1 reference', 7)]:
        check = next(r for r in result['checks'] if r['case'] == case
                     and r['metric'] == f'continuous_balance_need.month{month}')
        assert check['deksoft'] == 0 and check['calculated'] > 3
        assert check['strict_status'] == 'fail'
        assert check['supplied_boundary_inputs']
    assert all(d['not_a_full_building_recalculation'] for d in result['diagnostics'].values())


def test_registered_mcp_and_local_production_components_agree():
    receipt = json.loads((benchmark.DATA/'mcp-receipts.json').read_text())
    result = benchmark.run(*benchmark.extract())
    assert result['reference_primary_result'] == receipt['primary']['result']
    assert result['exterior_reference_result'] == receipt['exterior']['result']
    assert result['reference_primary_result']['nonrenewable_primary_reference_kwh'] == pytest.approx(12987.76166790625)
    assert not result['reference_primary_result']['can_issue']
