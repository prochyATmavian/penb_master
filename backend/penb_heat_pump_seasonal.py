"""Explicit Czech PENB seasonal electric heat-pump accounting.

Selected method documented by current Energie help199/348 and the public
SEI calculation example: COP_year = COP_nominal * seasonal coefficient.
Alternatively a source-backed Czech operating factor is declared directly.
No coefficient table, catalogue SCOP, dispatch/share, backup or cycling is
inferred. Required output is heat ALREADY assigned to this generator after
distribution/emission/storage accounting. A seasonal factor allocated over
steps is not a dynamic COP or a declaration of hourly available capacity.
"""
import hashlib
import math
from numbers import Real
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis


METHOD = 'CSN730331-1:2020-explicit-seasonal-electric'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SEI_SOURCE = 'https://sei.gov.cz/?page_id=3476'
REGULATION_SOURCE = 'https://deksoft.eu/technicke-forum/pdf?id=152'
Nonnegative = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]
OperatingFactor = Annotated[float, Field(strict=True, ge=1, allow_inf_nan=False)]
Service = Literal['heating', 'dhw']


class SeasonalFactor(Model):
    """One service's final operating factor, not a generic catalogue SCOP.

    source_basis records the factor/COP, applicability_basis records why its
    conditions apply to this system. A coefficient has its own exact source.
    Regulation is explicitly located and never applied again by this helper.
    The selected boundary includes unit-internal auxiliary electricity.
    """
    method: Literal['declared_operating_factor', 'nominal_cop_times_seasonal_coefficient']
    source_basis: Basis
    applicability_basis: Basis
    input_definition: Literal['czech_penb_seasonal_operating_factor']
    catalogue_scop_used: Literal[False]
    unit_internal_auxiliaries_included: Literal[True]
    regulation_treatment: Literal['included_in_operating_factor', 'accounted_in_distribution_or_emission',
                                 'no_additional_correction_applicable']
    regulation_basis: Basis
    seasonal_factor: OperatingFactor | None = None
    nominal_cop: OperatingFactor | None = None
    nominal_rating_conditions: str | None = Field(default=None, min_length=3, max_length=200)
    seasonal_coefficient: Positive | None = None
    seasonal_coefficient_basis: Basis | None = None

    @model_validator(mode='after')
    def complete_method(self):
        nominal = [self.nominal_cop, self.nominal_rating_conditions,
                   self.seasonal_coefficient, self.seasonal_coefficient_basis]
        if self.method == 'declared_operating_factor':
            if self.seasonal_factor is None or any(v is not None for v in nominal):
                raise ValueError('Přímý sezonní faktor musí být úplný a nesmí současně obsahovat druhý převod z jmenovitého COP.')
        elif self.seasonal_factor is not None or any(v is None for v in nominal):
            raise ValueError('Převod vyžaduje jmenovité COP, zkušební podmínky a doložený sezonní činitel; nikoli souběžný přímý faktor.')
        value = self.factor()
        if not math.isfinite(value) or value < 1:
            raise ValueError('Výsledný sezonní faktor musí být konečný a nejméně1; zápornou energii okolí nelze oříznout.')
        return self

    def factor(self):
        if self.method == 'declared_operating_factor':
            return self.seasonal_factor
        return self.nominal_cop * self.seasonal_coefficient


class SeasonalHeatPump(Model):
    method: Literal['CSN730331-1:2020-explicit-seasonal-electric']
    heating: SeasonalFactor | None = None
    dhw: SeasonalFactor | None = None

    @model_validator(mode='after')
    def at_least_one_service(self):
        if self.heating is None and self.dhw is None:
            raise ValueError('Sezonní TČ vyžaduje alespoň jeden samostatně doložený provozní faktor vytápění nebo TV.')
        return self


class AuxiliaryAccounting(Model):
    """Optional energy operands, per same calculation step as required heat.

    Included electricity is a NONADDITIVE subset of Q/factor. External
    electricity is added once. Its thermal feedback stays with the caller;
    it is never silently injected into heat output or subtracted from fuel.
    A scalar is constant ENERGY per step, not watts or an annual total.
    """
    source_basis: Basis
    included_in_factor_kwh: Nonnegative | list[Nonnegative] | None = None
    additional_external_kwh: Nonnegative | list[Nonnegative]
    external_thermal_effects_handled_by_caller: Literal[True]


def _energy_vector(raw, *, n=None, scalar=False):
    if isinstance(raw, (Real, np.number)):
        if not scalar or n is None:
            raise ValueError('Potřeba TČ vyžaduje výslovnou nenulovou řadu výpočtových kroků.')
        values = [raw] * n
    else:
        try:
            values = list(raw)
        except TypeError as exc:
            raise ValueError('Energie TČ nemá tvar jednorozměrné řady.') from exc
    if not values or len(values) > 8760 or n is not None and len(values) != n:
        raise ValueError('Řady energií TČ musí mít stejnou nenulovou délku nejvýše8760 kroků.')
    if any(isinstance(v, (bool, np.bool_)) or not isinstance(v, Real) for v in values):
        raise ValueError('Energie TČ vyžaduje skutečná čísla; řetězce, logické hodnoty ani vnořené řady nejsou přípustné.')
    array = np.asarray(values, dtype=float)
    if not np.isfinite(array).all() or np.any(array < 0):
        raise ValueError('Energie TČ musí být konečná a nezáporná.')
    return array


def evaluate(profile: SeasonalHeatPump, required_kwh, *, service: Service,
             auxiliary: AuxiliaryAccounting | None = None):
    """Account allocated generator output, without choosing its service share.

    Root integration normally leaves auxiliary=None and keeps its existing
    external pump/control ledger. Supplying additional_external_kwh here
    transfers ownership of that electricity to this result; never add it a
    second time in the caller. Factor-internal auxiliary is diagnostic only.
    """
    c = SeasonalHeatPump.model_validate(profile.model_dump(mode='python')
        if isinstance(profile, SeasonalHeatPump) else profile)
    if service not in ['heating', 'dhw']:
        raise ValueError('Sezonní TČ podporuje jen samostatné služby vytápění a TV.')
    performance = getattr(c, service)
    if performance is None:
        raise ValueError('Chybí samostatný doložený sezonní faktor služby ' + service + '.')
    need = _energy_vector(required_kwh)
    factor = performance.factor()
    unit_electricity = need / factor
    environment = need - unit_electricity
    external = np.zeros(len(need))
    included = None
    auxiliary_basis = None
    if auxiliary is not None:
        a = AuxiliaryAccounting.model_validate(auxiliary.model_dump(mode='python')
            if isinstance(auxiliary, AuxiliaryAccounting) else auxiliary)
        external = _energy_vector(a.additional_external_kwh, n=len(need), scalar=True)
        if a.included_in_factor_kwh is not None:
            included = _energy_vector(a.included_in_factor_kwh, n=len(need), scalar=True)
            if np.any(included > unit_electricity):
                raise ValueError('Diagnostika zahrnutých pomocných energií překračuje celou elektřinu již obsaženou v sezonním faktoru.')
        auxiliary_basis = a.source_basis.model_dump(mode='json')
    electricity = unit_electricity + external
    if not np.isfinite(electricity).all():
        raise ValueError('Odvozená elektřina TČ není konečná; ověřte jednotky a rozsah vstupů.')
    # This is the unit energy identity and an accounting identity. The last
    # external operand is not a claim that all external heat is unrecoverable.
    unit_error = float(np.max(abs(unit_electricity + environment - need)))
    accounting_error = float(np.max(abs(electricity + environment - need - external)))
    scale = max(1., float(np.max(need)), float(np.max(electricity)))
    if max(unit_error, accounting_error) > 1e-12 * scale:
        raise ArithmeticError('Bilance sezonního TČ, okolí a pomocné elektřiny se neuzavírá.')
    return dict(method=c.method, service=service, seasonal_operating_factor=factor,
        required_output_kwh=need, unit_electricity_input_kwh=unit_electricity,
        electricity_input_kwh=electricity, source_heat_kwh=environment,
        external_auxiliary_electricity_kwh=external,
        included_auxiliary_electricity_kwh=included,
        included_auxiliary_is_nonadditive=True,
        additional_regulation_multiplier=1.,
        maximum_unit_balance_error_kwh=unit_error,
        maximum_accounting_balance_error_kwh=accounting_error,
        maximum_energy_balance_error_kwh=max(unit_error, accounting_error),
        factor_audit=dict(**performance.model_dump(mode='json'), effective_factor=factor,
            no_default_coefficients_used=True, intermediate_rounding=False),
        auxiliary_source_basis=auxiliary_basis,
        external_auxiliary_ownership='included_in_this_result' if auxiliary is not None else 'outside_this_component',
        external_auxiliary_thermal_effects_calculated=False,
        allocation_is_given_not_calculated=True, source_share_eligibility_assessed=False,
        capacity_and_shared_runtime_assessed=False,
        hourly_dynamic_cop_calculated=False, detailed_cycling_required_by_this_method=False,
        catalogue_scop_used=False, complete_standard_accepted=False,
        full_czech_penb_validated=False, can_issue=False,
        profile_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        implementation_sha256=IMPLEMENTATION_SHA256)


class Request(Model):
    profile: SeasonalHeatPump
    service: Service
    required_output_kwh: list[Nonnegative] = Field(min_length=1, max_length=8760)
    auxiliary: AuxiliaryAccounting | None = None


def calculate(request: Request):
    c = Request.model_validate(request.model_dump(mode='python') if isinstance(request, Request) else request)
    result = evaluate(c.profile, c.required_output_kwh, service=c.service, auxiliary=c.auxiliary)
    try:
        totals = {key: float(math.fsum(value)) for key, value in result.items()
                  if key.endswith('_kwh') and isinstance(value, np.ndarray)}
    except OverflowError as exc:
        raise ValueError('Součet energií sezonního TČ není konečný; ověřte jednotky a rozsah vstupů.') from exc
    if not all(math.isfinite(value) for value in totals.values()):
        raise ValueError('Součet energií sezonního TČ není konečný; ověřte jednotky a rozsah vstupů.')
    output = {key: value.tolist() if isinstance(value, np.ndarray) else value for key, value in result.items()}
    output['period_totals_kwh'] = totals
    output['input_sha256'] = hashlib.sha256(c.model_dump_json().encode()).hexdigest()
    return output
