"""Independent rational present-value and remaining-life economic witnesses."""
from copy import deepcopy
from fractions import Fraction as F

import pytest

from backend import penb_economics15459 as econ

BASIS = dict(title='Independent source-declared synthetic economic data', edition='2026-test',
             sha256='a'*64, locator='Explicit real prices and years; no vendor or national tariff claim')


def case(**changes):
    value = dict(method=econ.METHOD, id='variant', physical_assessment_boundary='Synthetic same building and assessed services',
        source_basis=BASIS, economic_assumptions_basis=BASIS, horizon_years=3,
        currency='CZK', price_basis='real_base_year_currency', real_discount_rate_fraction=.1,
        cashflow_timing='end_of_year_i_discounted_by_Eq1',
        replacement_at_terminal_boundary='no_purchase_for_service_after_horizon', area_m2=100.,
        components=[dict(id='plant', source_basis=BASIS, initial_cost=1000., service_life_years=2,
            replacement_cost_real_escalation_fraction=0., residual_method='provided_terminal_value',
            residual_basis=BASIS, provided_terminal_residual_value=0.)],
        annual_costs=[dict(id='energy', category='energy', source_basis=BASIS,
            base_year_annual_cost=100., real_annual_escalation_fraction=0.)], cost_events=[])
    value.update(changes)
    return value


def test_global_cost_matches_independent_discounted_cashflow_table():
    c = case(); before = deepcopy(c)
    r = econ.calculate(c)
    costs = [F(100), F(1100), F(100)]
    discount = [F(10,11)**year for year in (1,2,3)]
    expected = F(1000) + sum(x*y for x,y in zip(costs,discount))
    assert r['global_cost'] == pytest.approx(float(expected), abs=1e-10)
    assert [x['future_real_cost'] for x in r['annual_cashflows']] == [100.,1100.,100.]
    assert [x['year'] for x in r['replacements']] == [2]
    assert r['global_cost_per_m2_year'] == pytest.approx(float(expected/F(300)))
    assert c == before


def test_zero_discount_annuity_limit_and_negative_real_discount_are_defined():
    assert econ.present_value_factor(0., 20) == 20.
    assert econ.present_value_factor(.1, 3) == pytest.approx(float(sum(F(10,11)**y for y in (1,2,3))))
    assert econ.discount_factor(-.1, 2) == pytest.approx(float(F(10,9)**2))
    c = case(real_discount_rate_fraction=0.)
    assert econ.calculate(c)['global_cost'] == 2300.


def test_text_remaining_life_is_not_the_erroneous_elapsed_fraction():
    c = case(horizon_years=2, annual_costs=[])
    item = c['components'][0]
    item.update(service_life_years=10, residual_method='linear_remaining_life_text_6_4_6_2')
    item.pop('provided_terminal_residual_value')
    r = econ.calculate(c)
    residual = r['residuals'][0]
    assert residual['remaining_service_life_fraction'] == .8
    assert residual['terminal_real_value'] == 800.
    assert r['global_cost'] == pytest.approx(float(F(1000) - F(800)*F(10,11)**2))
    assert 'Printed Eq3/6' in r['residual_source_disclosure']
    assert not r['regulatory_cost_optimal_default_selected']


def test_provided_terminal_value_is_not_grown_or_rederived():
    c = case(horizon_years=2, annual_costs=[])
    item = c['components'][0]
    item.update(service_life_years=10, replacement_cost_real_escalation_fraction=.5,
                provided_terminal_residual_value=200.)
    r = econ.calculate(c)
    assert r['residuals'][0]['terminal_real_value'] == 200.
    assert r['discounted_terminal_residual'] == pytest.approx(float(F(200)*F(10,11)**2))


def test_replacements_and_escalation_use_their_real_occurrence_years():
    c = case(horizon_years=5, real_discount_rate_fraction=0., annual_costs=[])
    c['components'][0].update(replacement_cost_real_escalation_fraction=.1,
                              residual_method='linear_remaining_life_text_6_4_6_2')
    c['components'][0].pop('provided_terminal_residual_value')
    r = econ.calculate(c)
    replacements = [F(1000)*F(11,10)**year for year in (2,4)]
    residual = replacements[-1] / 2
    assert [x['year'] for x in r['replacements']] == [2,4]
    assert [x['future_real_cost'] for x in r['replacements']] == pytest.approx([float(x) for x in replacements])
    assert r['residuals'][0]['terminal_real_value'] == pytest.approx(float(residual))
    assert r['global_cost'] == pytest.approx(float(F(1000)+sum(replacements)-residual))


def test_no_replacement_for_service_after_exact_terminal_boundary():
    c = case(horizon_years=4, annual_costs=[])
    r = econ.calculate(c)
    assert [x['year'] for x in r['replacements']] == [2]
    c['components'][0]['residual_method'] = 'linear_remaining_life_text_6_4_6_2'
    c['components'][0].pop('provided_terminal_residual_value')
    assert econ.calculate(c)['residuals'][0]['terminal_real_value'] == 0.


def test_independent_annual_growth_and_disposal_do_not_share_one_rate():
    c = case(horizon_years=3)
    c['components'][0]['service_life_years'] = 100
    c['annual_costs'][0]['real_annual_escalation_fraction'] = .02
    c['cost_events'] = [dict(id='demolition', category='disposal', source_basis=BASIS, year=3,
                             base_year_cost=200., real_annual_escalation_fraction=.05)]
    r = econ.calculate(c)
    expected = F(1000) + sum(F(100)*(F(102,100)*F(10,11))**y for y in (1,2,3)) + F(200)*(F(105,100)*F(10,11))**3
    assert r['global_cost'] == pytest.approx(float(expected))


def test_export_income_remains_a_negative_economic_cost_not_primary_credit():
    c = case(real_discount_rate_fraction=0.)
    c['annual_costs'].append(dict(id='export', category='export_revenue', source_basis=BASIS,
                                base_year_annual_cost=-50., real_annual_escalation_fraction=0.))
    r = econ.calculate(c)
    assert r['global_cost'] == 2150.
    assert not r['whole_PENB_accepted'] and not r['native_vendor_parity'] and not r['can_issue']
    assert 'primary_energy' not in r


def comparison(lifetime=10):
    a = case(id='baseline', horizon_years=10, real_discount_rate_fraction=0.)
    b = case(id='upgrade', horizon_years=10, real_discount_rate_fraction=0.)
    for c in (a,b): c['components'][0]['service_life_years']=100
    a['components'][0]['initial_cost']=0.; a['annual_costs'][0]['base_year_annual_cost']=1000.
    b['components'][0]['initial_cost']=2000.; b['annual_costs'][0]['base_year_annual_cost']=500.
    return dict(baseline=a,proposed=b,assessed_option_lifetime_years=lifetime,lifetime_basis=BASIS)


def test_payback_uses_discounted_cost_difference_with_common_boundary():
    r = econ.compare_cases(comparison())
    assert r['global_cost_saving'] == 3000.
    assert r['discounted_payback_first_whole_year'] == 4
    assert r['discounted_payback_before_assessed_lifetime']
    assert not r['payback_includes_terminal_residual']
    assert not econ.compare_cases(comparison(lifetime=4))['discounted_payback_before_assessed_lifetime']


def test_terminal_residual_does_not_fake_operating_payback():
    d = comparison(); d['proposed']['annual_costs'][0]['base_year_annual_cost']=1000.
    d['proposed']['components'][0]['provided_terminal_residual_value']=5000.
    r = econ.compare_cases(d)
    assert r['cost_effective_over_horizon']
    assert r['discounted_payback_first_whole_year'] is None


@pytest.mark.parametrize('field,value', [('horizon_years',True),('real_discount_rate_fraction',True),
    ('real_discount_rate_fraction','0.1'),('real_discount_rate_fraction',-1.),('real_discount_rate_fraction',float('nan')),
    ('currency','CZK/EUR'),('price_basis','nominal_without_inflation_input'),('horizon_years',101)])
def test_invalid_dimensions_rates_and_implicit_defaults_rejected(field,value):
    d=case();d[field]=value
    with pytest.raises(ValueError):econ.Case.model_validate(d)


@pytest.mark.parametrize('change', ['duplicate','outside_horizon','negative_cost','positive_revenue','missing_residual','unneeded_residual'])
def test_double_counting_or_ambiguous_cost_conventions_rejected(change):
    d=case()
    if change=='duplicate':d['annual_costs'][0]['id']='plant'
    elif change=='outside_horizon':d['cost_events']=[dict(id='event',category='other',source_basis=BASIS,year=4,base_year_cost=10.,real_annual_escalation_fraction=0.)]
    elif change=='negative_cost':d['annual_costs'][0]['base_year_annual_cost']=-1.
    elif change=='positive_revenue':d['annual_costs'][0]['category']='export_revenue'
    elif change=='missing_residual':d['components'][0].pop('provided_terminal_residual_value')
    else:d['components'][0]['residual_method']='linear_remaining_life_text_6_4_6_2'
    with pytest.raises(ValueError):econ.Case.model_validate(d)


@pytest.mark.parametrize('field,value',[('currency','EUR'),('horizon_years',9),('physical_assessment_boundary','Different building'),('real_discount_rate_fraction',.03)])
def test_comparison_rejects_incomparable_boundaries(field,value):
    d=comparison();d['proposed'][field]=value
    with pytest.raises(ValueError):econ.Comparison.model_validate(d)


@pytest.mark.parametrize('rate',[0.,.1,-.1])
def test_eq9_constant_cashflow_satisfies_annuity_identity(rate):
    request=comparison()
    for variant in ('baseline','proposed'):
        request[variant]['real_discount_rate_fraction']=rate
    result=econ.compare_cases(request)
    value=result['discounted_constant_annuity_payback']
    assert value['status']=='calculated'
    years=value['years']
    recovered=500*years if rate==0 else 500*(1-(1+rate)**(-years))/rate
    assert recovered==pytest.approx(2000.)
    assert result['discounted_payback_first_whole_year']-1 < years <= result['discounted_payback_first_whole_year']


def test_eq9_distinguishes_nonconstant_and_nonfinite_payback():
    request=comparison()
    request['proposed']['annual_costs'][0]['real_annual_escalation_fraction']=.01
    assert econ.compare_cases(request)['discounted_constant_annuity_payback']['status']=='annual_saving_varies'
    request=comparison()
    request['proposed']['components'][0]['service_life_years']=3
    assert econ.compare_cases(request)['discounted_constant_annuity_payback']['status']=='non_recurring_cashflows'
    request=comparison()
    for variant in ('baseline','proposed'):
        request[variant]['real_discount_rate_fraction']=.25
    request['proposed']['components'][0]['provided_terminal_residual_value']=5000.
    assert econ.compare_cases(request)['discounted_constant_annuity_payback']['status']=='no_finite_payback'
