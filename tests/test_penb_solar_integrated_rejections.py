"""Concrete result-binding reasons after the None source bridge.

Reuse exactly the seventeen existing authored-report mutants; their prescribed
powers test bindings only. No annual thermal prediction is produced here.
Every mutant must first clear the fresh source preservation gate, then fail
at the intended downstream check rather than at a masked source revision.
"""
import pytest

from backend import penb_solar_acceptance as accept
from test_penb_solar_acceptance import (
    test_result_binding_rejects_stale_role_or_heat_reports as existing_result_mutant,
)


EXPECTED_REASONS = {
    'missing_role': 'missing_result_role',
    'purpose_swap': 'stale_solar_physical_input',
    'input_sha': 'stale_solar_result_identity',
    'kernel_sha': 'unreviewed_result_kernel',
    'source_plane': 'stale_solar_physical_input',
    'monthly_window': 'solar_monthly_heat_ledger',
    'annual_window': 'solar_annual_heat_ledger',
    'monthly_opaque': 'solar_monthly_heat_ledger',
    'annual_opaque': 'solar_annual_heat_ledger',
    'mode_swap': 'solar_mode_heat_ledger',
    'wrong_gains': 'changed_coupled_gains',
    'wrong_gain_mix': 'changed_gain_mixture',
    'gain_iteration': 'unclosed_coupled_gains',
    'missing_hour': 'result_clock',
    'bool_result_clock': 'result_clock',
    'cooling_power': 'cooling_outside_scope',
    'np_infinite': 'solar_annual_heat_ledger',
}


@pytest.mark.parametrize('mutation,expected_reason', EXPECTED_REASONS.items())
def test_exact_integrated_result_reason_after_fresh_source_gate(monkeypatch, mutation, expected_reason):
    observed = []
    production_evaluate = accept.evaluate

    def capture(*args, **kwargs):
        report = production_evaluate(*args, **kwargs)
        observed.append(report)
        return report

    monkeypatch.setattr(accept, 'evaluate', capture)
    existing_result_mutant(mutation)
    assert len(observed) == 1
    report = observed[0]
    assert report['source_preservation']['verified'] is True, report['reasons']
    assert report['source_preservation']['typed_None_ports_verified'] is True
    assert report['literal_reviewed_sources_match'] is False
    assert report['reasons'][0]['code'] == expected_reason, report['reasons']
    assert report['status'] != 'verified_component_for_declared_scope'
    assert report['heat_results_checked'] is False
    assert report['whole_room_solver_verified'] is False
    assert report['can_issue'] is False
