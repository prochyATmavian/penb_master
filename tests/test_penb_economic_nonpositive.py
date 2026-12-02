"""A cost increase is valid source data, separate from primary energy."""
import json
from fractions import Fraction

import pytest

from backend.penb_measures import Alternative, calculate


def comparison(system='heat_pump', *, investment=100_000, saving=0):
    basis = dict(title='Fictional source cost comparison', edition='test',
                 sha256='a' * 64, locator='CZK/year; primary energy separately')
    return dict(id='NONPOSITIVE-' + system, system=system,
                technically_feasible=True, technical_basis=basis,
                economics=dict(comparison=('non_alternative_replacement'
                    if system == 'district_heat' else 'alternative_investment'),
                    investment_czk=investment, annual_saving_czk=saving,
                    lifetime_years=15, basis=basis),
                before_nonrenewable_primary_kwh=1000,
                after_nonrenewable_primary_kwh=900,
                energy_calculation_basis=basis)


@pytest.mark.parametrize('system', ['renewables', 'cogeneration', 'heat_pump'])
def test_more_expensive_operation_does_not_require_invented_positive_saving(system):
    # Independent purchased-energy/cost books: 310 before, 345 after.
    before = 100 * Fraction(5, 2) + 10 * 6
    after = 90 * Fraction(5, 2) + 20 * 6
    assert before - after == -35
    result = calculate(Alternative.model_validate(
        comparison(system, saving=float(before - after))))
    assert result['inputs']['economics']['annual_saving_czk'] == -35
    assert result['economic'] is False and result['ecological'] is True
    assert result['simple_payback_years'] is None
    assert result['status'] == 'assessed' and result['unverified'] == []
    assert result['all_feasible'] is False and result['can_issue'] is False
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('system,investment,saving', [
    ('heat_pump', 0, 0), ('heat_pump', 0, -35),
    ('district_heat', 100_000, 0), ('district_heat', 100_000, -35),
])
def test_unresolved_criterion_is_not_missing_cash_or_automatic_approval(
        system, investment, saving):
    result = calculate(Alternative.model_validate(
        comparison(system, investment=investment, saving=saving)))
    assert result['economic'] is None and result['simple_payback_years'] is None
    assert result['economic_criterion_status'] == 'criterion_unresolved'
    assert result['status'] == 'incomplete' and result['all_feasible'] is None
    assert result['ecological'] is True
    assert result['unverified'] == [result['economic_explanation']]
    assert result['inputs']['economics']['annual_saving_czk'] == saving
    assert result['can_issue'] is False
    json.dumps(result, allow_nan=False)


def test_zero_annual_saving_with_positive_investment_is_assessed_without_division():
    result = calculate(Alternative.model_validate(comparison(saving=0)))
    assert result['economic'] is False and result['simple_payback_years'] is None
    assert result['status'] == 'assessed' and result['unverified'] == []
    json.dumps(result, allow_nan=False)
