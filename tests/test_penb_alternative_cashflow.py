"""Independent cash-book arithmetic, not annual physics or method acceptance."""
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import math

import pytest
from pydantic import ValidationError

from backend.penb_alternative_cashflow import (
    BOOK_TYPE, Economics, PhysicalBook, YEAR, compare, derive_assessment,
)
from backend.penb_alternative_models import Candidate


def basis():
    return dict(title='Authored physical cashflow example', edition='test-v1',
        sha256='a' * 64, locator='Synthetic operand source, no accepted method')


def ref():
    return dict(fact_id='authored-design', target_path='/penb/authored-design',
        asset_sha256='a' * 64, locator='Synthetic design')


def economics():
    return dict(investment_czk=100000., lifetime_years=20., annual_fixed_om_delta_czk=75.,
        source_basis=basis(), tariffs=[
            dict(direction='import', port_id='gas', energy_basis='fuel_LHV', czk_per_kwh=2.5, source_basis=basis()),
            dict(direction='import', port_id='grid', energy_basis='electricity_AC', czk_per_kwh=6., source_basis=basis()),
            dict(direction='actual_export', port_id='pv', energy_basis='electricity_AC', czk_per_kwh=1.25, source_basis=basis()),
        ])


def books():
    # Distinct explicit hour sequences, all sourced before comparison. Values
    # are authored arithmetic inputs, not readings or normative physics.
    def book(offset):
        return dict(book_type=BOOK_TYPE, scope='regulated_only', ownership_id='same-regulated-building',
            hour_of_year=list(range(1, YEAR + 1)), ports=[
                dict(direction='import', port_id='gas', energy_basis='fuel_LHV',
                    hourly_kwh=[float(Decimal('0.1') * ((h % 3) + 1 - offset)) for h in range(YEAR)]),
                dict(direction='import', port_id='grid', energy_basis='electricity_AC',
                    hourly_kwh=[float(Decimal('0.2') * ((h % 4) + 1) + Decimal('0.1') * offset) for h in range(YEAR)]),
                dict(direction='actual_export', port_id='pv', energy_basis='electricity_AC',
                    hourly_kwh=[float(Decimal('0.05') * ((h % 5) + offset)) for h in range(YEAR)]),
            ])
    return book(0), book(1)


def decimal_cost(book, prices):
    tariff = {(t['direction'], t['port_id'], t['energy_basis']): Decimal(str(t['czk_per_kwh'])) for t in prices['tariffs']}
    imports = Decimal(0); exports = Decimal(0)
    for p in book['ports']:
        amount = sum((Decimal(str(v)) for v in p['hourly_kwh']), Decimal(0))
        cost = amount * tariff[p['direction'], p['port_id'], p['energy_basis']]
        if p['direction'] == 'import': imports += cost
        else: exports += cost
    return imports, exports


def test_complete_8760_costs_match_independent_decimal_book_not_energy_indices():
    before, after = books(); prices = economics()
    original = deepcopy((before, after, prices))
    result = compare(before, after, prices)
    ai, ae = decimal_cost(before, prices); bi, be = decimal_cost(after, prices)
    expected = ai - bi + be - ae - Decimal(str(prices['annual_fixed_om_delta_czk']))
    assert result['annual_saving_czk'] == pytest.approx(float(expected), abs=1e-8, rel=0)
    for name, imp, exp in [('before', ai, ae), ('after', bi, be)]:
        row = result[name]
        assert row['annual_import_cost_czk'] == pytest.approx(float(imp), abs=1e-8, rel=0)
        assert row['annual_actual_export_credit_czk'] == pytest.approx(float(exp), abs=1e-8, rel=0)
        assert len(row['hourly_net_variable_cost_czk']) == YEAR
        assert len(row['months']) == 12 and sum(m['hours'] for m in row['months']) == YEAR
        assert math.fsum(m['import_cost_czk'] for m in row['months']) == pytest.approx(float(imp), abs=1e-8, rel=0)
        assert math.fsum(row['hourly_actual_export_credit_czk']) == pytest.approx(float(exp), abs=1e-8, rel=0)
    assert (before, after, prices) == original
    assert result['technical_source_accepted'] is False and result['energy_methods_accepted'] is False
    assert result['full_czech_penb_validated'] is False and result['can_issue'] is False
    assert not result['primary_energy_used_for_costing'] and not result['statutory_carrier_index_used_for_costing']
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('fixed_delta,expected', [(0., 0.), (35., -35.), (-35., 35.)])
def test_identical_energy_has_zero_variable_difference_and_om_delta_is_applied_once(fixed_delta, expected):
    before, _ = books(); prices = economics(); prices['annual_fixed_om_delta_czk'] = fixed_delta
    result = compare(before, deepcopy(before), prices)
    assert result['annual_saving_czk'] == expected
    assert result['before_book_sha256'] == result['after_book_sha256']


def test_explicit_zero_port_still_requires_its_own_tariff():
    before, after = books(); prices = economics()
    for book in (before, after): book['ports'][-1]['hourly_kwh'] = [0.] * YEAR
    totals = compare(before, after, prices)['before']['port_totals']
    zero_export = next(row for row in totals if row['direction'] == 'actual_export' and row['port_id'] == 'pv')
    assert zero_export['annual_energy_kwh'] == 0 and zero_export['annual_cost_or_credit_czk'] == 0
    prices['tariffs'].pop()
    with pytest.raises(ValueError, match='exactly match'):
        compare(before, after, prices)


@pytest.mark.parametrize('mutation', ['missing', 'unexpected', 'direction', 'basis', 'name'])
def test_ports_must_match_the_exact_common_tariff_inventory(mutation):
    before, after = books()
    if mutation == 'missing': after['ports'].pop()
    elif mutation == 'unexpected':
        extra = deepcopy(after['ports'][0]); extra['port_id'] = 'unpriced'; after['ports'].append(extra)
    elif mutation == 'direction': after['ports'][0]['direction'] = 'actual_export'
    elif mutation == 'basis': after['ports'][0]['energy_basis'] = 'fuel_HHV'
    else: after['ports'][0]['port_id'] = 'renamed-gas'
    with pytest.raises(ValueError, match='exactly match'):
        compare(before, after, economics())


def test_duplicate_physical_port_cannot_hide_another_basis_or_double_count():
    before, after = books(); extra = deepcopy(after['ports'][0]); extra['energy_basis'] = 'fuel_HHV'
    after['ports'].append(extra)
    with pytest.raises(ValidationError, match='only once'):
        compare(before, after, economics())


@pytest.mark.parametrize('mutation', ['missing-hour', 'duplicate-hour', 'shifted', 'boolean-hour', 'string-hour'])
def test_costing_requires_an_exact_ordered_integer_hour_clock(mutation):
    before, after = books()
    if mutation == 'missing-hour': after['hour_of_year'].pop()
    elif mutation == 'duplicate-hour': after['hour_of_year'][1] = 1
    elif mutation == 'shifted': after['hour_of_year'] = after['hour_of_year'][1:] + [1]
    elif mutation == 'boolean-hour': after['hour_of_year'][0] = True
    else: after['hour_of_year'][0] = '1'
    with pytest.raises(ValidationError): compare(before, after, economics())


@pytest.mark.parametrize('value', [True, False, '1', float('nan'), float('inf'), -1.])
def test_physical_energy_values_are_strict_finite_nonnegative(value):
    before, after = books(); after['ports'][0]['hourly_kwh'][300] = value
    with pytest.raises(ValidationError): compare(before, after, economics())


@pytest.mark.parametrize('field,value', [('scope', 'whole_building_including_other_load'),
    ('ownership_id', 'another-building')])
def test_changed_scope_or_owner_is_not_the_same_cost_comparison(field, value):
    before, after = books(); after[field] = value
    if field == 'scope': after['other_load_profile_kwh'] = [0.] * YEAR
    with pytest.raises(ValueError, match='identical before/after'):
        compare(before, after, economics())


def test_all_building_other_load_is_explicit_unchanged_and_not_included_twice():
    before, after = books()
    for book in (before, after):
        book['scope'] = 'whole_building_including_other_load'
        book['other_load_profile_kwh'] = [.123] * YEAR
    result = compare(before, after, economics())
    # The profile checks ownership only. Imports already include it, so it
    # must not be added to purchased electricity a second time.
    baseline_result = compare(*books(), economics())
    assert result['annual_saving_czk'] == baseline_result['annual_saving_czk']
    after['other_load_profile_kwh'][1] += .01
    with pytest.raises(ValueError, match='identical before/after'):
        compare(before, after, economics())
    after.pop('other_load_profile_kwh')
    with pytest.raises(ValidationError, match='explicit unchanged'):
        compare(before, after, economics())
    before, after = books(); before['other_load_profile_kwh'] = [0.] * YEAR
    with pytest.raises(ValidationError, match='must not carry'):
        compare(before, after, economics())


@pytest.mark.parametrize('value', [True, '6', float('nan'), float('inf'), -1.])
def test_tariff_prices_are_revalidated_from_the_strict_h1_domain(value):
    before, after = books(); prices = economics(); prices['tariffs'][0]['czk_per_kwh'] = value
    with pytest.raises(ValidationError): compare(before, after, prices)


def test_statutory_index_or_saved_acceptance_cannot_masquerade_as_a_physical_book():
    before, after = books()
    for bad in [dict(carriers={'electricity': 100}, annual_delivered_kwh=100),
            dict(after, book_type='statutory_carrier_index'), dict(after, approved=True),
            dict(after, tariffs=economics()['tariffs']), dict(after, verified=True)]:
        with pytest.raises(ValidationError): compare(before, bad, economics())


def test_input_digests_change_for_hour_or_price_mutation_without_granting_acceptance():
    before, after = books(); prices = economics(); result = compare(before, after, prices)
    canonical = json.dumps(PhysicalBook.model_validate(before).model_dump(mode='json'),
        ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    assert result['before_book_sha256'] == hashlib.sha256(canonical).hexdigest()
    after['ports'][0]['hourly_kwh'][1] += .01
    changed = compare(before, after, prices)
    assert changed['after_book_sha256'] != result['after_book_sha256']
    assert changed['before_book_sha256'] == result['before_book_sha256']
    prices['tariffs'][0]['czk_per_kwh'] += .01
    repriced = compare(before, after, prices)
    assert repriced['economics_sha256'] != changed['economics_sha256']
    assert repriced['after_book_sha256'] == changed['after_book_sha256']
    assert repriced['annual_saving_czk'] != changed['annual_saving_czk']


def test_preconstructed_models_cannot_bypass_nested_mutation_validation():
    a, b = (PhysicalBook.model_validate(x) for x in books())
    e = Economics.model_validate(economics())
    b.ports[0].hourly_kwh[1] = True
    with pytest.raises(ValidationError): compare(a, b, e)
    b.ports[0].hourly_kwh[1] = .1
    e.tariffs[0].czk_per_kwh = True
    with pytest.raises(ValidationError): compare(a, b, e)


def test_derived_result_overflow_rejects_instead_of_serializing_infinity():
    before, after = books(); after['ports'][0]['hourly_kwh'] = [1e308] * YEAR
    with pytest.raises(ValueError, match='finite'):
        compare(before, after, economics())


def test_missing_hourly_energy_and_duplicate_tariffs_are_not_silent_zeroes():
    before, after = books(); after['ports'][0]['hourly_kwh'].pop()
    with pytest.raises(ValidationError): compare(before, after, economics())
    before, after = books(); prices = economics(); prices['tariffs'].append(deepcopy(prices['tariffs'][0]))
    with pytest.raises(ValidationError, match='one unambiguous price'):
        compare(before, after, prices)


def test_direct_four_term_difference_preserves_small_export_credit_next_to_large_imports():
    before, after = books(); prices = economics(); prices['annual_fixed_om_delta_czk'] = 0.
    for book in (before, after):
        for port in book['ports']: port['hourly_kwh'] = [0.] * YEAR
        book['ports'][0]['hourly_kwh'][0] = 4e15  # 1e16 CZK of gas in each case
    after['ports'][2]['hourly_kwh'][0] = .8  # exactly 1 CZK actual-export credit
    result = compare(before, after, prices)
    assert result['annual_saving_czk'] == 1.


def candidate(family='heat_pump', investment=100000.):
    provider = {'heat_pump':'heat_pump_seasonal_v1', 'district_heat':'district_heat_v1',
        'cogeneration':'chp_upgrade_v1', 'renewables':'renewables_pv_v1'}[family]
    prices = economics(); prices['investment_czk'] = investment
    if family == 'district_heat': prices['district_comparison_design_ref'] = ref()
    return dict(id='authored-' + family, family=family, source_basis=basis(),
        technical=dict(declaration='proposed_feasible', finding='Authored technical design, not accepted by this pure arithmetic.', source_refs=[ref()]),
        design=dict(provider_id=provider, source_ref=ref()), economics=prices)


@pytest.mark.parametrize('family', ['renewables', 'cogeneration', 'heat_pump'])
def test_scalar_wrapper_preserves_negative_cash_saving_and_separate_ecological_benefit(family):
    before, _ = books(); proposal = candidate(family); proposal['economics']['annual_fixed_om_delta_czk'] = 35.
    result = derive_assessment(proposal, before_book=before, after_book=deepcopy(before),
        before_nonrenewable_primary_kwh=1000., after_nonrenewable_primary_kwh=900., energy_calculation_basis=basis())
    row = result['derived_assessment']
    assert row['inputs']['economics']['annual_saving_czk'] == -35.
    assert row['technical'] is True and row['economic'] is False and row['ecological'] is True
    assert row['status'] == 'assessed' and row['simple_payback_years'] is None
    assert result['technical_source_accepted'] is False and result['energy_methods_accepted'] is False
    assert result['source_candidate'] == Candidate.model_validate(proposal).model_dump(mode='json')


@pytest.mark.parametrize('family,investment', [('heat_pump',0.), ('district_heat',100000.)])
def test_scalar_wrapper_keeps_unresolved_criterion_as_unresolved(family, investment):
    before, _ = books(); proposal = candidate(family, investment)
    if family == 'district_heat':
        proposal['economics']['annual_fixed_om_delta_czk'] = -35.
    row = derive_assessment(proposal, before_book=before, after_book=deepcopy(before),
        before_nonrenewable_primary_kwh=1000., after_nonrenewable_primary_kwh=900., energy_calculation_basis=basis())['derived_assessment']
    assert row['economic'] is None and row['status'] == 'incomplete'
    assert row['economic_criterion_status'] == 'criterion_unresolved'


@pytest.mark.parametrize('family,expected', [('heat_pump', True), ('district_heat', False)])
def test_scalar_wrapper_preserves_the_existing_family_specific_positive_criterion(family, expected):
    before, _ = books(); proposal = candidate(family,100.)
    proposal['economics']['annual_fixed_om_delta_czk'] = 100. if family == 'district_heat' else -100.
    row = derive_assessment(proposal, before_book=before, after_book=deepcopy(before),
        before_nonrenewable_primary_kwh=1000., after_nonrenewable_primary_kwh=900., energy_calculation_basis=basis())['derived_assessment']
    assert row['inputs']['economics']['comparison'] == ('non_alternative_replacement' if family == 'district_heat' else 'alternative_investment')
    assert row['simple_payback_years'] == 1. and row['economic'] is expected


@pytest.mark.parametrize('value', [True, '1000', float('nan'), float('inf')])
def test_primary_energy_for_scalar_wrapper_is_strict_and_never_used_as_a_price(value):
    with pytest.raises(ValidationError):
        derive_assessment(candidate(), before_book=books()[0], after_book=books()[1],
            before_nonrenewable_primary_kwh=value, after_nonrenewable_primary_kwh=900., energy_calculation_basis=basis())


def test_wrapper_cannot_invent_a_district_comparison_or_technical_design():
    proposal = candidate('district_heat'); proposal['economics'].pop('district_comparison_design_ref')
    with pytest.raises(ValueError, match='explicit sourced comparison design'):
        derive_assessment(proposal, before_book=books()[0], after_book=books()[1],
            before_nonrenewable_primary_kwh=1000., after_nonrenewable_primary_kwh=900., energy_calculation_basis=basis())
    proposal = candidate(); proposal['technical']['declaration'] = 'source_excluded'
    proposal.pop('design'); proposal.pop('economics')
    with pytest.raises(ValueError, match='explicitly proposed feasible'):
        derive_assessment(proposal, before_book=books()[0], after_book=books()[1],
            before_nonrenewable_primary_kwh=1000., after_nonrenewable_primary_kwh=900., energy_calculation_basis=basis())


def test_fixed_supply_charge_can_change_even_at_zero_consumption_and_is_not_om():
    before,after=books()
    prices=economics()
    for book in (before,after):
        book['ports'][0]['hourly_kwh']=[0.]*YEAR
    base=compare(before,after,prices)
    prices['tariffs'][0]['fixed_supply_charges']=dict(
        source_basis=basis(),before_czk_per_year=1200.,after_czk_per_year=0.)
    prices['tariffs'][1]['fixed_supply_charges']=dict(
        source_basis=basis(),before_czk_per_year=200.,after_czk_per_year=500.)
    got=compare(before,after,prices)
    assert got['annual_saving_czk']==pytest.approx(base['annual_saving_czk']+900.)
    assert got['fixed_supply_charges']['before_czk_per_year']==1400.
    assert got['fixed_supply_charges']['after_czk_per_year']==500.
    assert got['annual_fixed_om_delta_czk']==base['annual_fixed_om_delta_czk']
    assert got['before']==base['before'] and got['after']==base['after']
    prices['tariffs'][-1]['fixed_supply_charges']=prices['tariffs'][0]['fixed_supply_charges']
    with pytest.raises(ValueError,match='pouze k odběrnému místu'):
        compare(before,after,prices)


def test_hourly_tariff_prices_real_hours_and_distinct_before_after_schedules():
    before,after=books()
    prices=economics()
    for book,index in ((before,743),(after,744)):
        book['ports'][1]['hourly_kwh']=[0.]*YEAR
        book['ports'][1]['hourly_kwh'][index]=10.
    tariff=prices['tariffs'][1]
    tariff.pop('czk_per_kwh')
    hourly=dict(source_basis=basis(),calendar='nonleap_hour_ending_1_to_8760',
        before=[dict(end_hour=744,czk_per_kwh=7.),dict(end_hour=8760,czk_per_kwh=5.)],
        after=[dict(end_hour=744,czk_per_kwh=8.),dict(end_hour=8760,czk_per_kwh=2.)])
    tariff['hourly_tariff']=hourly
    result=compare(before,after,prices)
    for side,cost,index in [('before',70.,743),('after',20.,744)]:
        book=result[side]
        grid=next(p for p in book['port_totals'] if p['port_id']=='grid')
        assert grid['annual_energy_kwh']==10. and grid['annual_cost_or_credit_czk']==cost
        assert grid['hourly_tariff_side']==side and grid['price_blocks']==2
        assert book['hourly_import_cost_czk'][index]>=cost
    hourly['after'][-1]['end_hour']=8759
    with pytest.raises(ValueError,match='8 760 hodin'):
        compare(before,after,prices)
    hourly['after'][-1]['end_hour']=8760
    tariff['czk_per_kwh']=5.
    with pytest.raises(ValueError,match='právě jednu'):
        compare(before,after,prices)
