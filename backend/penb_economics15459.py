"""Source-declared EN15459-1 annual global-cost and payback components.

This is an economic assessment, not a thermal or statutory PENB calculator.
All amounts use one currency and real base-year prices. Rates are fractions,
not percentages. No tariffs, discount rate, lifetime or tax rule are guessed.
The printed Eq3/6 residual fraction conflicts with the remaining-life text;
the two supported residual choices are therefore named and disclosed.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis

METHOD = 'EN15459-1:2018-source-declared-real-annual-global-cost-v1'
SOURCE_SHA256 = '9ee28b58aca7f331ff922cb797aa24cc077c1c8cd79c18b38cecaf1306f7256d'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Number = Annotated[float, Field(strict=True, ge=-1e15, le=1e15)]
Amount = Annotated[float, Field(strict=True, ge=0, le=1e15)]
Rate = Annotated[float, Field(strict=True, gt=-.99, le=1)]
Identifier = Annotated[str, Field(min_length=1, max_length=100)]
Category = Literal['energy', 'operation', 'maintenance', 'tax', 'disposal', 'other', 'export_revenue']


class AnnualCost(Model):
    id: Identifier
    category: Category
    source_basis: Basis
    base_year_annual_cost: Number
    real_annual_escalation_fraction: Rate

    @model_validator(mode='after')
    def sign(self):
        if self.category == 'export_revenue':
            if self.base_year_annual_cost > 0:
                raise ValueError('Export revenue is an explicit nonpositive cost; no energy/export eligibility is inferred.')
        elif self.base_year_annual_cost < 0:
            raise ValueError('Ordinary annual costs must be nonnegative; identify export revenue separately.')
        return self


class CostEvent(Model):
    id: Identifier
    category: Category
    source_basis: Basis
    year: int = Field(strict=True, ge=1, le=100)
    base_year_cost: Number
    real_annual_escalation_fraction: Rate

    @model_validator(mode='after')
    def sign(self):
        if self.category == 'export_revenue':
            if self.base_year_cost > 0:
                raise ValueError('Revenue is a nonpositive economic cost.')
        elif self.base_year_cost < 0:
            raise ValueError('Ordinary cost events must be nonnegative.')
        return self


class Component(Model):
    id: Identifier
    source_basis: Basis
    initial_cost: Amount
    service_life_years: int = Field(strict=True, ge=1, le=100)
    replacement_cost_real_escalation_fraction: Rate
    residual_method: Literal['provided_terminal_value', 'linear_remaining_life_text_6_4_6_2']
    residual_basis: Basis
    # Already valued at terminal year in real currency; do not escalate twice.
    provided_terminal_residual_value: Amount | None = None

    @model_validator(mode='after')
    def residual(self):
        if (self.residual_method == 'provided_terminal_value') != (self.provided_terminal_residual_value is not None):
            raise ValueError('Provide a terminal residual exactly for the explicitly provided-value method.')
        return self


class Case(Model):
    method: Literal['EN15459-1:2018-source-declared-real-annual-global-cost-v1']
    id: Identifier
    physical_assessment_boundary: str = Field(min_length=5, max_length=2000)
    source_basis: Basis
    economic_assumptions_basis: Basis
    horizon_years: int = Field(strict=True, ge=1, le=100)
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    price_basis: Literal['real_base_year_currency']
    real_discount_rate_fraction: Rate
    cashflow_timing: Literal['end_of_year_i_discounted_by_Eq1']
    replacement_at_terminal_boundary: Literal['no_purchase_for_service_after_horizon']
    area_m2: Annotated[float, Field(strict=True, gt=0, le=1e9)] | None = None
    components: list[Component] = Field(min_length=1, max_length=1000)
    annual_costs: list[AnnualCost] = Field(max_length=1000)
    cost_events: list[CostEvent] = Field(max_length=10000)

    @model_validator(mode='after')
    def identifiers_and_years(self):
        ids = [r.id for r in [*self.components, *self.annual_costs, *self.cost_events]]
        if len(ids) != len(set(ids)):
            raise ValueError('Each component, stream and event needs its own unique cost identity.')
        if any(r.year > self.horizon_years for r in self.cost_events):
            raise ValueError('A cost event outside the common assessment horizon is not silently omitted.')
        return self


class Comparison(Model):
    baseline: Case
    proposed: Case
    assessed_option_lifetime_years: int = Field(strict=True, ge=1, le=100)
    lifetime_basis: Basis

    @model_validator(mode='after')
    def common_boundary(self):
        for field in ('physical_assessment_boundary', 'horizon_years', 'currency', 'price_basis',
                      'real_discount_rate_fraction', 'cashflow_timing', 'replacement_at_terminal_boundary'):
            if getattr(self.baseline, field) != getattr(self.proposed, field):
                raise ValueError('Economic alternatives require the same boundary and financial period: ' + field)
        return self


def discount_factor(rate: float, year: int) -> float:
    if isinstance(rate, bool) or not math.isfinite(rate) or not -.99 < rate <= 1:
        raise ValueError('A finite fractional discount rate in the supported domain is required.')
    if type(year) is not int or not 0 <= year <= 100:
        raise ValueError('The discount year must be an integer from0 to100.')
    return (1 + rate) ** (-year)


def present_value_factor(rate: float, years: int) -> float:
    """Eq2 with its continuous zero-rate limit; annual year-end payments."""
    discount_factor(rate, years)
    return float(years) if rate == 0 else -math.expm1(-years * math.log1p(rate)) / rate


def calculate(case: Case | dict):
    c = Case.model_validate(case)
    initial = math.fsum(r.initial_cost for r in c.components)
    annual = {i: [] for i in range(1, c.horizon_years + 1)}
    replacements, residuals = [], []
    for stream in c.annual_costs:
        for i in annual:
            value = stream.base_year_annual_cost * (1 + stream.real_annual_escalation_fraction) ** i
            annual[i].append(dict(id=stream.id, category=stream.category, kind='recurring',
                                  future_real_cost=value, present_cost=value * discount_factor(c.real_discount_rate_fraction, i)))
    for event in c.cost_events:
        value = event.base_year_cost * (1 + event.real_annual_escalation_fraction) ** event.year
        annual[event.year].append(dict(id=event.id, category=event.category, kind='event',
                                      future_real_cost=value, present_cost=value * discount_factor(c.real_discount_rate_fraction, event.year)))
    for component in c.components:
        last_purchase = 0
        for year in range(component.service_life_years, c.horizon_years, component.service_life_years):
            value = component.initial_cost * (1 + component.replacement_cost_real_escalation_fraction) ** year
            row = dict(id=component.id, category='replacement', kind='replacement', year=year,
                       future_real_cost=value, present_cost=value * discount_factor(c.real_discount_rate_fraction, year))
            annual[year].append(row)
            replacements.append(row)
            last_purchase = year
        remaining_fraction = max(0., (component.service_life_years - (c.horizon_years - last_purchase)) / component.service_life_years)
        if component.residual_method == 'provided_terminal_value':
            terminal = component.provided_terminal_residual_value
        else:
            terminal = component.initial_cost * (1 + component.replacement_cost_real_escalation_fraction) ** last_purchase * remaining_fraction
        residuals.append(dict(id=component.id, method=component.residual_method, last_purchase_year=last_purchase,
                              remaining_service_life_fraction=remaining_fraction, terminal_real_value=terminal,
                              present_value=terminal * discount_factor(c.real_discount_rate_fraction, c.horizon_years)))
    rows = [dict(year=i, discount_factor=discount_factor(c.real_discount_rate_fraction, i), entries=entries,
                 future_real_cost=math.fsum(r['future_real_cost'] for r in entries),
                 present_cost=math.fsum(r['present_cost'] for r in entries)) for i, entries in annual.items()]
    present_costs = math.fsum(r['present_cost'] for r in rows)
    present_residual = math.fsum(r['present_value'] for r in residuals)
    global_cost = math.fsum([initial, present_costs, -present_residual])
    return dict(method=METHOD, implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        currency=c.currency, horizon_years=c.horizon_years, price_basis=c.price_basis,
        initial_investment=initial, discounted_future_costs=present_costs,
        discounted_replacements=math.fsum(r['present_cost'] for r in replacements),
        discounted_terminal_residual=present_residual, global_cost=global_cost,
        global_cost_per_m2_year=global_cost / (c.area_m2 * c.horizon_years) if c.area_m2 else None,
        annual_cashflows=rows, replacements=replacements, residuals=residuals,
        source_basis=c.source_basis.model_dump(mode='json'),
        residual_source_disclosure=contract()['residual_source_disclosure'],
        source_prices_or_lifetimes_authenticated=False, regulatory_cost_optimal_default_selected=False,
        whole_PENB_accepted=False, native_vendor_parity=False, can_issue=False)


def constant_annuity_payback(baseline, proposed, investment, discount_rate):
    """§6.4.7 Eq9 for a verified constant annual cost difference."""
    result=dict(method='EN15459-1 §6.4.7 Eq9',years=None,annual_real_saving=None)
    if any(entry['kind']!='recurring' and entry['future_real_cost']!=0.
           for case in (baseline,proposed) for row in case['annual_cashflows'] for entry in row['entries']):
        return dict(result,status='non_recurring_cashflows')
    savings=[a['future_real_cost']-b['future_real_cost']
             for a,b in zip(baseline['annual_cashflows'],proposed['annual_cashflows'])]
    saving=savings[0]
    if any(not math.isclose(v,saving,rel_tol=1e-12,abs_tol=0.) for v in savings):
        return dict(result,status='annual_saving_varies')
    result['annual_real_saving']=saving
    if baseline['global_cost']<=proposed['global_cost']:
        return dict(result,status='global_cost_not_lower')
    if investment<=0.:
        return dict(result,status='no_incremental_investment',years=0.)
    if saving<=0.:
        return dict(result,status='no_positive_saving')
    ratio=investment/saving
    if discount_rate>0. and (not math.isfinite(ratio) or ratio*discount_rate>=1.):
        return dict(result,status='no_finite_payback')
    if not math.isfinite(ratio):
        return dict(result,status='outside_horizon')
    years=ratio if discount_rate==0. else -math.log1p(-ratio*discount_rate)/math.log1p(discount_rate)
    if years>baseline['horizon_years'] and not math.isclose(years,baseline['horizon_years'],abs_tol=1e-12,rel_tol=0.):
        return dict(result,status='outside_horizon')
    return dict(result,status='calculated',years=min(years,baseline['horizon_years']))


def compare_cases(comparison: Comparison | dict):
    c = Comparison.model_validate(comparison)
    baseline, proposed = calculate(c.baseline), calculate(c.proposed)
    investment_difference = proposed['initial_investment'] - baseline['initial_investment']
    remaining = investment_difference
    cashflows, first_year = [], (0 if remaining <= 0 else None)
    for a, b in zip(baseline['annual_cashflows'], proposed['annual_cashflows']):
        saving = a['present_cost'] - b['present_cost']
        remaining -= saving
        cashflows.append(dict(year=a['year'], discounted_saving=saving, unrecovered_investment=remaining))
        if first_year is None and remaining <= 0:
            first_year = a['year']
    saving = baseline['global_cost'] - proposed['global_cost']
    return dict(method=METHOD, baseline=baseline, proposed=proposed, global_cost_saving=saving,
        cost_effective_over_horizon=saving > 0,
        discounted_payback_first_whole_year=first_year,
        discounted_constant_annuity_payback=constant_annuity_payback(
            baseline,proposed,investment_difference,c.baseline.real_discount_rate_fraction),
        discounted_payback_before_assessed_lifetime=(first_year is not None and first_year < c.assessed_option_lifetime_years),
        assessed_option_lifetime_years=c.assessed_option_lifetime_years,
        discounted_payback_cashflows=cashflows,
        payback_includes_terminal_residual=False,
        payback_disclosure='Eq8/10 first whole reporting year and separate Eq9 only for constant annuity without non-recurring costs. Terminal residual is a global-cost item, not an operating cash receipt.',
        whole_PENB_accepted=False, native_vendor_parity=False, can_issue=False)


def contract():
    return dict(method=METHOD, source_standard='ČSN EN15459-1:2018', source_sha256=SOURCE_SHA256,
        scope='Real annual Eq1/2/4/5/7 global costs and Eq8/10 whole-year and Eq9 constant-annuity comparison, explicit source-valued or text-selected terminal residual.',
        source_locators=['5.3.1.4–5 Eq1/2 p19–20', '5.3.4.1 Eq3–6 p21–22 and Czech notes8–12',
                         '6.3.2 Table6 p23', '6.4.6.1–3 Eq7 p30', '6.4.7 Eq8/9 p31'],
        residual_source_disclosure='Printed Eq3/6 uses elapsed fraction (TC-nLS)/LS, whereas6.4.6.2 explicitly describes remaining service life and Figure3 depreciates toward zero. The named text-selected route uses remaining life; this is a disclosed source interpretation, not an official corrigendum. The provided-terminal-value route does not infer that choice.',
        unsupported=['Monthly cost timing', 'Tax/finance rules or national discount/tariff/lifetime defaults',
                     'Automatic proof of tariff, technology lifetime or energy-price applicability', 'Direct nativeDEK/Energie full-cost-equivalence mapping'],
        input_schema=Case.model_json_schema(), comparison_schema=Comparison.model_json_schema(),
        independent_component_tests_required=True, whole_PENB_accepted=False, native_vendor_parity=False, can_issue=False)
