"""Pure costs of explicit physical hourly imports and actual exports.

No statutory carrier index is decoded here. The caller must supply physical
ports from its own separately reviewed calculation with an explicit boundary.
Shape, arithmetic, identical before/after ownership and source digests do not
authenticate a meter book, accept a technical design or validate a PENB method.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from .models import Model
from .penb_alternative_models import Candidate, Economics
from .penb_normative import Basis


METHOD = 'explicit-physical-hourly-import-export-cashflow-v1'
BOOK_TYPE = 'physical_import_export_hourly_v1'
YEAR = 8760
_MONTH_HOURS = (744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744)
EnergyBasis = Literal['electricity_AC', 'fuel_LHV', 'fuel_HHV', 'delivered_heat']
Direction = Literal['import', 'actual_export']
HourlyEnergy = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0)]
Hour = Annotated[int, Field(strict=True, ge=1, le=YEAR)]


class PhysicalPort(Model):
    direction: Direction
    port_id: str = Field(min_length=1, max_length=200)
    energy_basis: EnergyBasis
    hourly_kwh: list[HourlyEnergy] = Field(min_length=YEAR, max_length=YEAR)


class PhysicalBook(Model):
    book_type: Literal['physical_import_export_hourly_v1']
    scope: Literal['regulated_only', 'whole_building_including_other_load']
    ownership_id: str = Field(min_length=1, max_length=200)
    hour_of_year: list[Hour] = Field(min_length=YEAR, max_length=YEAR)
    ports: list[PhysicalPort] = Field(min_length=1, max_length=100)
    other_load_profile_kwh: list[HourlyEnergy] | None = Field(default=None,
        min_length=YEAR, max_length=YEAR, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def clock_inventory_and_scope(self):
        if self.hour_of_year != list(range(1, YEAR + 1)):
            raise ValueError('Physical cost books require the exact ordered 8760-hour clock.')
        keys = [(row.direction, row.port_id) for row in self.ports]
        if len(keys) != len(set(keys)):
            raise ValueError('A physical import/export port can appear only once in a book.')
        if self.scope == 'whole_building_including_other_load':
            if self.other_load_profile_kwh is None:
                raise ValueError('Whole-building costs require the explicit unchanged other_load profile.')
        elif self.other_load_profile_kwh is not None:
            raise ValueError('Regulated-only costs must not carry an unregulated other_load profile.')
        if not self.ownership_id.strip() or any(not p.port_id.strip() for p in self.ports):
            raise ValueError('Physical ownership and port identifiers must have an explicit name.')
        return self


class _PrimaryPair(Model):
    before: float = Field(strict=True, allow_inf_nan=False, ge=-1e14, le=1e14)
    after: float = Field(strict=True, allow_inf_nan=False, ge=-1e14, le=1e14)


def _validation_data(value):
    """Revalidate nested/previously constructed objects without bool coercion."""
    if isinstance(value, BaseModel):
        return _validation_data(value.model_dump(mode='python', warnings=False))
    if isinstance(value, dict):
        return {key: _validation_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_validation_data(item) for item in value]
    return value


def digest(value):
    if isinstance(value, BaseModel):
        value = value.model_dump(mode='json')
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _sum(values, label):
    try:
        value = math.fsum(values)
    except (OverflowError, ValueError) as exc:
        raise ValueError(label + ' exceeds finite cost-book arithmetic.') from exc
    if not math.isfinite(value):
        raise ValueError(label + ' must remain a finite result.')
    return value


def _product(a, b, label):
    value = a * b
    if not math.isfinite(value):
        raise ValueError(label + ' exceeds finite cost-book arithmetic.')
    return value


def _key(port):
    return port.direction, port.port_id, port.energy_basis


def _cost_book(book, economics, side):
    tariffs = {_key(row): row for row in economics.tariffs}
    ports = {_key(row): row for row in book.ports}
    if set(ports) != set(tariffs):
        raise ValueError('Physical ports must exactly match the sourced tariff inventory, '
            'including direction, energy basis and explicitly zero-valued ports.')
    by_direction = {'import': [], 'actual_export': []}
    totals = []
    for key in sorted(ports):
        port, tariff = ports[key], tariffs[key]
        if tariff.hourly_tariff is None:
            cost = [_product(v, tariff.czk_per_kwh, 'Hourly physical port cost') for v in port.hourly_kwh]
            price = dict(czk_per_kwh=tariff.czk_per_kwh)
        else:
            cost = []
            start = 0
            blocks = getattr(tariff.hourly_tariff,side)
            for block in blocks:
                cost.extend(_product(v,block.czk_per_kwh,'Hourly physical port cost')
                            for v in port.hourly_kwh[start:block.end_hour])
                start=block.end_hour
            price = dict(hourly_tariff_sha256=digest(tariff.hourly_tariff),
                         hourly_tariff_side=side,price_blocks=len(blocks))
        by_direction[port.direction].append(cost)
        totals.append(dict(direction=port.direction, port_id=port.port_id,
            energy_basis=port.energy_basis, annual_energy_kwh=_sum(port.hourly_kwh, 'Annual physical energy'),
            annual_cost_or_credit_czk=_sum(cost, 'Annual physical port cost'),**price))
    imports = [_sum((row[i] for row in by_direction['import']), 'Hourly import cost') for i in range(YEAR)]
    exports = [_sum((row[i] for row in by_direction['actual_export']), 'Hourly actual-export credit') for i in range(YEAR)]
    net = [_sum((a, -b), 'Hourly net physical cost') for a, b in zip(imports, exports)]
    months = []
    offset = 0
    for month, hours in enumerate(_MONTH_HOURS, 1):
        end = offset + hours
        imp = _sum(imports[offset:end], 'Monthly import cost')
        exp = _sum(exports[offset:end], 'Monthly actual-export credit')
        months.append(dict(month=month, hours=hours, import_cost_czk=imp,
            actual_export_credit_czk=exp, net_variable_cost_czk=_sum((imp, -exp), 'Monthly net cost')))
        offset = end
    imp = _sum(imports, 'Annual physical import cost')
    exp = _sum(exports, 'Annual actual-export credit')
    return dict(port_totals=totals, hourly_import_cost_czk=imports,
        hourly_actual_export_credit_czk=exports, hourly_net_variable_cost_czk=net,
        months=months, annual_import_cost_czk=imp, annual_actual_export_credit_czk=exp,
        annual_net_variable_cost_czk=_sum((imp, -exp), 'Annual net physical cost'))


def compare(before, after, economics):
    """Finite physical cost arithmetic only; source/method acceptance is external.

    Before and after must explicitly include every priced port, using a zero
    vector where a carrier is physically absent. This prevents disappearance
    of zero-valued prices or silent omission of a newly introduced carrier.
    """
    a = PhysicalBook.model_validate(_validation_data(before))
    b = PhysicalBook.model_validate(_validation_data(after))
    e = Economics.model_validate(_validation_data(economics))
    if (a.scope, a.ownership_id, a.other_load_profile_kwh) != (
            b.scope, b.ownership_id, b.other_load_profile_kwh):
        raise ValueError('Physical comparison needs identical before/after ownership, scope and other_load inputs.')
    before_cost = _cost_book(a, e, 'before')
    after_cost = _cost_book(b, e, 'after')
    fixed = [dict(port_id=t.port_id, energy_basis=t.energy_basis, **t.fixed_supply_charges.model_dump(mode='json'))
             for t in e.tariffs if t.fixed_supply_charges is not None]
    before_fixed = _sum((row['before_czk_per_year'] for row in fixed),'Before fixed supply charges')
    after_fixed = _sum((row['after_czk_per_year'] for row in fixed),'After fixed supply charges')
    saving = _sum((before_cost['annual_import_cost_czk'], -after_cost['annual_import_cost_czk'],
        after_cost['annual_actual_export_credit_czk'], -before_cost['annual_actual_export_credit_czk'],
        before_fixed,-after_fixed,-e.annual_fixed_om_delta_czk), 'Net annual monetary saving')
    return dict(method=METHOD, book_type=BOOK_TYPE, hours=YEAR, calendar='nonleap_hour_ending_1_to_8760',
        scope=a.scope, ownership_id=a.ownership_id,
        before_book_sha256=digest(a), after_book_sha256=digest(b), economics_sha256=digest(e),
        before=before_cost, after=after_cost, annual_fixed_om_delta_czk=e.annual_fixed_om_delta_czk,
        annual_saving_czk=saving,
        costing_boundary=('physical_imports_minus_actual_exports_plus_fixed_supply_and_OM_delta' if fixed
                          else 'physical_imports_minus_actual_exports_plus_fixed_OM_delta'),
        **(dict(fixed_supply_charges=dict(ports=fixed,before_czk_per_year=before_fixed,after_czk_per_year=after_fixed))
           if fixed else {}),
        primary_energy_used_for_costing=False, statutory_carrier_index_used_for_costing=False,
        technical_source_accepted=False, energy_methods_accepted=False, full_czech_penb_validated=False,
        can_issue=False)


def derive_assessment(candidate, *, before_book, after_book,
                      before_nonrenewable_primary_kwh, after_nonrenewable_primary_kwh,
                      energy_calculation_basis, replacement_book=None):
    """Wrap existing scalar criteria without accepting the supplied source pair.

    This helper does not derive primary energy from monetary costs, decide
    technical feasibility or replace provider review. The original candidate
    carries no supplied annual savings or before/after energy targets.
    """
    from .penb_measures import Alternative, calculate
    proposal = Candidate.model_validate(_validation_data(candidate))
    if proposal.technical.declaration != 'proposed_feasible':
        raise ValueError('A cashflow-derived assessment requires an explicitly proposed feasible design.')
    e = proposal.economics
    if proposal.family == 'district_heat' and e.district_comparison_design_ref is None:
        raise ValueError('The district-heat criterion requires its explicit sourced comparison design.')
    primary = _PrimaryPair.model_validate(dict(before=before_nonrenewable_primary_kwh,
        after=after_nonrenewable_primary_kwh))
    energy_basis = Basis.model_validate(_validation_data(energy_calculation_basis))
    if replacement_book is not None and proposal.family != 'district_heat':
        raise ValueError('A separate replacement book belongs only to the district heat criterion.')
    costs = compare(before_book if replacement_book is None else replacement_book, after_book, e)
    # For district heat the before tariff describes the new non-alternative
    # replacement. The ecological comparison still uses the assessed baseline.
    # Section 7(2) tests the payback of replacing district heat with that source.
    saving = costs['annual_saving_czk']
    if proposal.family == 'district_heat':
        saving = -saving
    inputs = Alternative.model_validate(dict(id=proposal.id, system=proposal.family,
        technically_feasible=True, technical_basis=proposal.source_basis.model_dump(mode='json'),
        economics=dict(comparison='non_alternative_replacement' if proposal.family == 'district_heat' else 'alternative_investment',
            investment_czk=e.investment_czk, annual_saving_czk=saving,
            lifetime_years=e.lifetime_years, basis=e.source_basis.model_dump(mode='json')),
        before_nonrenewable_primary_kwh=primary.before, after_nonrenewable_primary_kwh=primary.after,
        energy_calculation_basis=energy_basis.model_dump(mode='json')))
    return dict(method=METHOD, source_candidate=proposal.model_dump(mode='json'),
        cashflow=costs, derived_assessment=calculate(inputs),
        **(dict(cashflow_case_roles={'before': 'replacement', 'after': 'after'})
           if replacement_book is not None else {}),
        technical_source_accepted=False, energy_methods_accepted=False,
        full_czech_penb_validated=False, can_issue=False)
