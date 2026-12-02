"""Independent acceptance of the named, approximate H-only reporting route.

Only the module fixture makes two annual calls: a reduced analytic RC actual
and its no-gain counterfactual. Every acceptance review itself is solver-free.
This is not proof of a unique ČSN attribution algorithm or other thermal scopes.
"""
import copy
import hashlib
from pathlib import Path

import pytest

from backend import epb_building as thermal
from backend import penb_gain_attribution as gains
from backend import penb_section_e_acceptance as review
from test_penb_section_e_independent import reduced_case, source_services


@pytest.fixture(scope='module')
def complete_current_case():
    base, physical = reduced_case([90.] * 8760), reduced_case([100.] * 8760)
    services = source_services([20.] * 8760, [30.] * 8760, [40.] * 8760)
    ledger = gains.build_source_ledger(base, physical, services, {'Z1': [.01] * 8760})
    actual = thermal.calculate(physical, include_hourly=True)
    attribution = gains.calculate(physical, actual, source_ledger=ledger, services=services)
    # Independent DC solution: H=10 W/K, Ti=20, actual gains100 W.
    assert actual['annual_heating_need_kwh'] == pytest.approx(100. * 8.760, rel=0, abs=1e-7)
    assert attribution['heating_without_interior_gains_kwh'] == pytest.approx(200. * 8.760, rel=0, abs=1e-7)
    assert attribution['effective_interior_gains_kwh'] == pytest.approx(100. * 8.760, rel=0, abs=1e-7)
    assert gains.complete_reporting_data(attribution['section_E'])
    return {'physical_input': physical, 'thermal': actual}, attribution


def evaluate_without_solver(monkeypatch, case, attribution):
    def forbidden(*args, **kwargs):
        raise AssertionError('An acceptance review must not start or fit a thermal calculation.')
    monkeypatch.setattr(thermal, 'calculate', forbidden)
    return review.evaluate(case, attribution)


def rejected(result):
    assert result['status'] == 'method_evidence_missing'
    assert result['reporting_convention_verified'] is False
    assert result['reasons']
    assert result['can_issue'] is False


def test_complete_current_bound_daily_source_ledger_is_accepted_for_its_named_scope(complete_current_case, monkeypatch):
    case, attribution = complete_current_case
    before = copy.deepcopy(attribution)
    result = evaluate_without_solver(monkeypatch, case, attribution)
    assert result['status'] == 'verified_component_for_declared_scope'
    assert result['reporting_convention_verified']
    assert not result['reasons']
    assert result['daily_source_split_is_approximate']
    assert result['unique_normative_attribution_algorithm_claimed'] is False
    assert result['other_used_thermal_methods_accepted_by_this_review'] is False
    assert result['can_issue'] is False
    assert result['source_code_sha256'] == hashlib.sha256(Path(gains.__file__).read_bytes()).hexdigest()
    assert attribution == before


@pytest.mark.parametrize('damage', [
    'actual_thermal_hash', 'actual_attribution_hash', 'reconciliation_hash',
    'counterfactual_hash', 'counterfactual_implementation', 'counterfactual_hours',
    'clip', 'exact_daily_claim', 'actual_annual', 'actual_section_annual',
    'effective_annual', 'daily_actual_Q', 'daily_clock', 'missing_day',
    'zone_missing', 'hour_missing', 'loss_sum', 'gain_source_vector',
    'unsupported_scope', 'cooling_applicable', 'missing_section',
    'section_clipped', 'section_exact_daily_claim', 'duplicate_zone',
    'missing_counterfactual', 'nan_daily_Q', 'daily_nogain_bridge',
    'daily_effect_bridge',
])
def test_rejects_false_missing_or_unbound_reporting_operands(complete_current_case, monkeypatch, damage):
    original_case, original_attribution = complete_current_case
    case, attribution = copy.deepcopy(original_case), copy.deepcopy(original_attribution)
    section = attribution['section_E']
    if damage == 'actual_thermal_hash': case['thermal']['input_sha256'] = '0' * 64
    elif damage == 'actual_attribution_hash': attribution['actual_input_sha256'] = '0' * 64
    elif damage == 'reconciliation_hash': section['audit']['source_reconciliation']['actual_input_sha256'] = '0' * 64
    elif damage == 'counterfactual_hash': attribution['counterfactual_input_sha256'] = '0' * 64
    elif damage == 'counterfactual_implementation': attribution['counterfactual_thermal_implementation_sha256'] = '0' * 64
    elif damage == 'counterfactual_hours': attribution['additional_annual_hours_calculated'] = 8759
    elif damage == 'clip': attribution['values_clipped'] = True
    elif damage == 'exact_daily_claim': attribution['daily_allocation_is_approximate'] = False
    elif damage == 'actual_annual': attribution['actual_heating_kwh'] += 1.
    elif damage == 'actual_section_annual': section['heating']['heating_need_kwh'] += 1.
    elif damage == 'effective_annual': attribution['effective_interior_gains_kwh'] += 1.
    elif damage == 'daily_actual_Q': attribution['zones'][0]['daily'][0]['actual_heating_kwh'] += .1
    elif damage == 'daily_clock': attribution['zones'][0]['daily'][0]['day'] = 0
    elif damage == 'missing_day': attribution['zones'][0]['daily'].pop()
    elif damage == 'zone_missing': attribution['zones'] = []
    elif damage == 'hour_missing': case['thermal']['hourly'].pop()
    elif damage == 'loss_sum': section['heating']['losses_kwh']['total'] += 1.
    elif damage == 'gain_source_vector': section['audit']['source_ledger']['zones']['Z1']['sources_w']['people'][0] += 1.
    elif damage == 'unsupported_scope': section['scope_supported'] = False
    elif damage == 'cooling_applicable': section['cooling']['applicable'] = True
    elif damage == 'section_clipped': section['values_clipped'] = True
    elif damage == 'section_exact_daily_claim': section['daily_allocation_is_approximate'] = False
    elif damage == 'duplicate_zone': attribution['zones'].append(copy.deepcopy(attribution['zones'][0]))
    elif damage == 'missing_section': attribution['section_E'] = None
    elif damage == 'missing_counterfactual': del attribution['counterfactual_input_sha256']
    elif damage == 'nan_daily_Q': attribution['zones'][0]['daily'][0]['actual_heating_kwh'] = float('nan')
    elif damage == 'daily_nogain_bridge': attribution['zones'][0]['daily'][0]['heating_without_interior_gains_kwh'] += .1
    elif damage == 'daily_effect_bridge': attribution['zones'][0]['daily'][0]['effective_interior_gains_kwh'] += .1
    rejected(evaluate_without_solver(monkeypatch, case, attribution))


@pytest.mark.parametrize('which', ['case_none', 'attribution_none', 'case_empty', 'attribution_empty', 'physical_untyped'])
def test_missing_or_untyped_payload_is_a_blocker_not_an_exception(complete_current_case, monkeypatch, which):
    case, attribution = complete_current_case
    if which == 'case_none': case = None
    elif which == 'attribution_none': attribution = None
    elif which == 'case_empty': case = {}
    elif which == 'attribution_empty': attribution = {}
    elif which == 'physical_untyped': case = {'physical_input': case['physical_input'].model_dump(mode='json'), 'thermal': case['thermal']}
    rejected(evaluate_without_solver(monkeypatch, case, attribution))


def test_actual_physical_change_cannot_reuse_the_previous_source_receipt(complete_current_case, monkeypatch):
    original, attribution = complete_current_case
    case = {'physical_input': original['physical_input'].model_copy(deep=True), 'thermal': original['thermal']}
    case['physical_input'].zones[0].hours[-1].internal_gains_w += 1.
    rejected(evaluate_without_solver(monkeypatch, case, attribution))


@pytest.mark.parametrize('damage,expected', [
    ('case_none', 'Chybí hodnocený výpočtový případ'),
    ('physical_none', 'Chybí skutečný typovaný tepelný vstup'),
    ('thermal_none', 'Chybí skutečný tepelný výsledek'),
    ('attribution_none', 'Chybí interior_gain_attribution:'),
    ('attribution_empty', 'Chybí interior_gain_attribution:'),
    ('missing_hash', 'Část E není svázána'),
    ('section_none', 'Chybí výkaz interior_gain_attribution.section_E'),
    ('section_absent', 'Chybí výkaz interior_gain_attribution.section_E'),
    ('source_rows_missing', 'separate_hourly_gain_sources_missing'),
])
def test_missing_current_reporting_operands_give_actionable_blockers_without_solver(
        complete_current_case, monkeypatch, damage, expected):
    """Incomplete jobs need precise repair instructions, never a Python traceback.

    The positive source-bound fixture still has to pass every original numeric
    and hash check; these guards do not invent a reporting result or waive E.
    """
    case, attribution = copy.deepcopy(complete_current_case)
    if damage == 'case_none': case = None
    elif damage == 'physical_none': case['physical_input'] = None
    elif damage == 'thermal_none': case['thermal'] = None
    elif damage == 'attribution_none': attribution = None
    elif damage == 'attribution_empty': attribution = {}
    elif damage == 'missing_hash': del attribution['actual_input_sha256']
    elif damage == 'section_none': attribution['section_E'] = None
    elif damage == 'section_absent': del attribution['section_E']
    elif damage == 'source_rows_missing':
        attribution['section_E'] = dict(data_available=False, scope_supported=True,
            blocking_reasons=['separate_hourly_gain_sources_missing'])
    before = copy.deepcopy((case, attribution))
    result = evaluate_without_solver(monkeypatch, case, attribution)
    rejected(result)
    assert len(result['reasons']) == 1 and expected in result['reasons'][0]
    assert 'NoneType' not in result['reasons'][0]
    assert (case, attribution) == before
