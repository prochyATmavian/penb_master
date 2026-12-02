"""Bounded §7 CHP upgrade assessment, with physical rather than index costs.

An already selected CHP is part of the post-steps-1–3 baseline, never a
fictional technically excluded source. A different proposed product is solved
separately by the existing coupled calculator. This module does not replace
the closed alternatives method, add a selected alternative to the package,
or confer whole-PENB/vendor approval.
"""
from __future__ import annotations

from copy import deepcopy
import base64
import binascii
import gzip
import hashlib
import json
import math
from numbers import Real
from pathlib import Path
from typing import Literal
import zlib

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_chp_annual import AnnualCHP
from .penb_chp_national import NationalPolicy

METHOD = 'source-bound-post-steps-1-3-CHP-upgrade-physical-cashflow-1'
CONTEXT_METHOD = 'self-contained-source-bound-CHP-H-pair-context-2'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
YEAR = 8760
WITNESS_METHOD = 'bounded-gzip-base64-strict-JSON-missing-active-case-fields-1'
MAX_WITNESS_BYTES = 160 * 1024 * 1024
MAX_COMPRESSED_WITNESS_BYTES = 64 * 1024 * 1024
COMPACT_CASE_KEYS = {'thermal', 'systems', 'recoverable_loss_iterations',
    'maximum_recoverable_iteration_difference_kwh', 'internal_gain_recovery_audit'}
NATIVE_CASE_KEYS = {'physical_input', 'active_normalized_base'}
Finite = dict(strict=True, allow_inf_nan=False)


class Economics(Model):
    investment_czk: float = Field(gt=0, le=1e14, **Finite)
    lifetime_years: float = Field(gt=0, le=500, **Finite)
    gas_lhv_czk_kwh: float = Field(ge=0, le=1e6, **Finite)
    electric_import_czk_kwh: float = Field(ge=0, le=1e6, **Finite)
    export_czk_kwh: float = Field(ge=0, le=1e6, **Finite)
    # Candidate minus baseline annual fixed/O&M cost, separately sourced.
    annual_fixed_cost_delta_czk: float = Field(ge=-1e14, le=1e14, **Finite)
    basis: Basis


class AlternativeCHPNameplate(Model):
    system_id: str = Field(min_length=1, max_length=100)
    nominal_thermal_output_kw: float = Field(gt=0, le=1e6, **Finite)
    nominal_gross_electric_output_kw: float = Field(ge=0, le=1e6, **Finite)
    source_basis: Basis


class AlternativeCHPBackup(Model):
    heating: Literal['absent', 'base_heating_source']
    humidity: Literal['absent', 'base_heating_source']
    dhw: Literal['absent', 'base_DHW_source']
    source_basis: Basis


class CHPInstallationDesign(Model):
    assessment_id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    source_basis: Basis
    technical_basis: Basis
    after_chp: AnnualCHP
    after_national: NationalPolicy
    after_nameplate: AlternativeCHPNameplate
    after_backup: AlternativeCHPBackup

    @model_validator(mode='after')
    def source_identity(self):
        if self.after_chp.role != 'actual' or self.after_national.assessment_role != 'actual':
            raise ValueError('An H alternative is an actual candidate, never a relabelled national reference.')
        if self.after_nameplate.system_id != self.after_chp.system_id:
            raise ValueError('The alternative documentary nameplate belongs to another CHP source.')
        if self.after_chp.fuel_carrier != 'gas' or self.after_national.fuel_carrier != 'gas':
            raise ValueError('This bounded physical-price comparison supports an NG CHP only.')
        return self


class CHPAlternativeProposal(CHPInstallationDesign):
    economics: Economics


class PhysicalCashBook(Model):
    gas_lhv_import_kwh: float = Field(ge=0, **Finite)
    grid_import_kwh: float = Field(ge=0, **Finite)
    CHP_grid_export_kwh: float = Field(ge=0, **Finite)
    PV_grid_export_kwh: float = Field(ge=0, **Finite)
    total_grid_export_kwh: float = Field(ge=0, **Finite)
    source_book_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')

    @model_validator(mode='after')
    def separated_exports(self):
        _close(self.total_grid_export_kwh,
               math.fsum([self.CHP_grid_export_kwh, self.PV_grid_export_kwh]),
               'Physical CHP/PV exports')
        return self


def _plain(value):
    """Known JSON types only; no lossy default=str/pickle or dynamic classes."""
    if isinstance(value, Model):
        return _plain(value.model_dump(mode='json'))
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value):
            raise ValueError('Review-context mappings need explicit string keys.')
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, Real):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError('A persisted review context cannot contain nonfinite operands.')
        return number
    # The compiler uses numpy vectors; only this known array type is decoded.
    import numpy as np
    if isinstance(value, np.ndarray):
        return _plain(value.tolist())
    raise ValueError('Unsupported persisted CHP review-context type: ' + type(value).__name__)


def digest(value):
    return hashlib.sha256(json.dumps(_plain(value), sort_keys=True,
        ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _proposal(value):
    # Existing model objects are revalidated too, including nested test points.
    return CHPAlternativeProposal.model_validate(_validation_data(value))


def _validation_data(value):
    # Unlike the canonical JSON projection, Python mode preserves a mutated
    # bool in a float field so strict revalidation rejects it instead of 1.0.
    if isinstance(value, Model):
        return _validation_data(value.model_dump(mode='python'))
    if isinstance(value, dict):
        return {k: _validation_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_validation_data(v) for v in value]
    return _plain(value)


def _number(value, label, *, nonnegative=True):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(float(value)):
        raise ValueError(label + ' must be finite source data, not a flag or string.')
    value = float(value)
    if nonnegative and value < 0:
        raise ValueError(label + ' cannot be negative.')
    return value


def _close(a, b, label):
    a, b = _number(a, label, nonnegative=False), _number(b, label, nonnegative=False)
    # Independent float-summation consistency, not a vendor/model tolerance.
    if abs(a-b) > 16 * YEAR * math.ulp(1.) * max(1., abs(a), abs(b)):
        raise ValueError(label + ' does not reproduce its source rows.')


def _vector(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != YEAR:
        raise ValueError(label + ' needs the complete 8760-hour physical book.')
    return [_number(v, label) for v in value]


def _physical_cost_series(systems):
    """Meter/resource book AFTER CHP and PV; not the statutory Edel index.

    Fresh physics/selected-method review must precede use for H acceptance.
    The retained national *physical* import book contains all CHP fuel and
    backup fuel. Its electricity book is pre-PV, so electricity comes from
    the final residual-PV hourly grid_all port instead.
    """
    from . import penb_active_chp_bridge as bridge
    from . import penb_chp_annual as annual, penb_chp_national as national
    if not isinstance(systems, dict):
        raise ValueError('Missing current CHP systems book.')
    physical = systems.get('CHP_annual_physical')
    account = systems.get('CHP_national_accounting')
    composition = systems.get('CHP_PV_composition')
    if (not isinstance(physical, dict) or physical.get('method') != annual.METHOD
            or physical.get('role') != 'actual' or physical.get('delivered_fuel_energy_basis') != 'net_calorific_value'
            or not isinstance(account, dict) or account.get('method') != national.METHOD
            or account.get('role') != 'actual' or not isinstance(composition, dict)
            or composition.get('method') != bridge.METHOD
            or composition.get('final_physical_grid_import_port') != 'unchanged_residual_PV_hourly_grid_all_kwh'):
        raise ValueError('Physical costs need the actual CHP and final residual-PV boundary.')
    imports = account.get('physical_carrier_import_series_kwh')
    if not isinstance(imports, dict) or 'gas' not in imports:
        raise ValueError('Physical cash flow requires the full imported LHV gas book.')
    for carrier, values in imports.items():
        v = _vector(values, 'Physical imports/' + carrier)
        if carrier not in {'gas', 'electricity'} and any(v):
            raise ValueError('No source-defined tariff for physical imported carrier ' + carrier)
    gas = _vector(imports['gas'], 'Full imported LHV gas')
    source_fuel = _vector(physical.get('series', {}).get('fuel_input_lhv_kwh'), 'Full CHP fuel')
    chp_export = _vector(physical.get('series', {}).get('physical_grid_export_kwh'), 'CHP physical export')
    for imported, fuel in zip(gas, source_fuel):
        if imported < fuel:
            raise ValueError('Physical gas imports excluded part of actual CHP production fuel.')
    _close(math.fsum(gas), account.get('annual_physical_carrier_import_kwh', {}).get('gas'), 'Annual full gas')
    rows = systems.get('hourly')
    if not isinstance(rows, list) or len(rows) != YEAR:
        raise ValueError('Final physical electricity cash flow needs all 8760 source rows.')
    grid, pv_exports, combined = [], [], []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or type(row.get('hour_of_year')) is not int or row['hour_of_year'] != i+1:
            raise ValueError('Physical electricity rows have an incomplete or changed clock.')
        grid.append(_number(row.get('grid_all_kwh'), 'Final grid import'))
        pv_exports.append(_number(row.get('export_kwh'), 'Physical PV-only export'))
        _close(row.get('CHP_physical_grid_export_kwh'), chp_export[i], 'Current CHP export row')
        total = _number(row.get('total_physical_grid_export_kwh'), 'Combined physical grid export')
        _close(total, math.fsum([chp_export[i], pv_exports[-1]]), 'Separated source export row')
        combined.append(total)
    return gas, grid, chp_export, pv_exports, combined


def hourly_cost_book(systems, ownership_id, original_other_load_kwh):
    """Use the original non-EPB load and final meter-side flows for H tariffs."""
    from .penb_alternative_cashflow import BOOK_TYPE, PhysicalBook

    gas, grid, _, _, exports = _physical_cost_series(systems)
    original_load = _vector(original_other_load_kwh, 'Original non-EPB load')
    physical = systems['CHP_annual_physical']['series']
    direct = _vector(physical.get('non_EPB_self_use_kwh'), 'CHP supply to non-EPB load')
    residual = _vector(physical.get('non_EPB_grid_input_kwh'), 'Non-EPB load before residual PV')
    for supplied, remaining, expected in zip(direct, residual, original_load):
        _close(math.fsum((supplied, remaining)), expected, 'Original non-EPB load')
    return PhysicalBook(
        book_type=BOOK_TYPE, scope='whole_building_including_other_load',
        ownership_id=ownership_id, hour_of_year=list(range(1, YEAR + 1)),
        other_load_profile_kwh=original_load,
        ports=[
            dict(direction='import', port_id='gas', energy_basis='fuel_LHV', hourly_kwh=gas),
            dict(direction='import', port_id='grid', energy_basis='electricity_AC', hourly_kwh=grid),
            dict(direction='actual_export', port_id='grid', energy_basis='electricity_AC', hourly_kwh=exports),
        ],
    )


def physical_cost_book(systems):
    gas, grid, chp_export, pv_exports, combined = _physical_cost_series(systems)
    return PhysicalCashBook(gas_lhv_import_kwh=math.fsum(gas), grid_import_kwh=math.fsum(grid),
        CHP_grid_export_kwh=math.fsum(chp_export), PV_grid_export_kwh=math.fsum(pv_exports),
        total_grid_export_kwh=math.fsum(combined), source_book_sha256=digest(systems))


def calculate_comparison(proposal, *, before_book, after_book, before_primary_kwh,
                         after_primary_kwh, source_inputs=None):
    """Pure finite §7 arithmetic. This alone is not source-method acceptance."""
    p = _proposal(proposal)
    a, b = PhysicalCashBook.model_validate(_validation_data(before_book)), PhysicalCashBook.model_validate(_validation_data(after_book))
    e = p.economics
    def cost(book):
        return math.fsum([book.gas_lhv_import_kwh*e.gas_lhv_czk_kwh,
            book.grid_import_kwh*e.electric_import_czk_kwh,
            -book.total_grid_export_kwh*e.export_czk_kwh])
    before_cost = _number(cost(a), 'Baseline variable cost', nonnegative=False)
    after_cost = _number(cost(b), 'Candidate variable cost', nonnegative=False)
    saving = _number(math.fsum([before_cost, -after_cost, -e.annual_fixed_cost_delta_czk]),
        'Net annual monetary saving', nonnegative=False)
    before = _number(before_primary_kwh, 'Baseline primary energy', nonnegative=False)
    after = _number(after_primary_kwh, 'Candidate primary energy', nonnegative=False)
    payback = e.investment_czk/saving if saving > 0. else None
    if payback is not None and not math.isfinite(payback):
        raise ValueError('Finite positive saving produces a nonfinite payback; do not serialize infinity.')
    economic = saving > 0. and payback < e.lifetime_years
    ecological = after <= before
    inputs = dict(id=p.assessment_id, system='cogeneration', technically_feasible=True,
        technical_basis=p.technical_basis.model_dump(mode='json'),
        economics=dict(comparison='alternative_investment', investment_czk=e.investment_czk,
            annual_saving_czk=saving, lifetime_years=e.lifetime_years, basis=e.basis.model_dump(mode='json')),
        before_nonrenewable_primary_kwh=before, after_nonrenewable_primary_kwh=after,
        energy_calculation_basis=p.source_basis.model_dump(mode='json'))
    return dict(id=p.assessment_id, system='cogeneration', technical=True, economic=economic,
        ecological=ecological, simple_payback_years=payback, all_feasible=economic and ecological,
        status='assessed', inputs=inputs, source_inputs=deepcopy(source_inputs),
        inputs_origin='fresh_source_bound_comparison',
        reason='nonpositive_annual_saving' if saving <= 0. else 'payback_not_shorter_than_life' if not economic else 'positive_saving_and_payback_shorter_than_life',
        economic_derivation=dict(annual_saving_czk=saving, annual_before_cost_czk=before_cost,
            annual_after_cost_czk=after_cost, annual_fixed_cost_delta_czk=e.annual_fixed_cost_delta_czk,
            physical_cost_boundary='all_LHV_gas_and_final_grid_imports_minus_actual_CHP_plus_PV_exports',
            statutory_Edel_carriers_used_as_cost_inputs=False,
            before_book=a.model_dump(mode='json'), after_book=b.model_dump(mode='json'),
            tariffs_and_cost_basis=e.model_dump(mode='json')),
        source_url='https://e-sbirka.gov.cz/sb/2020/264', source_locator='§7(1)–(4), §8; SEI 01/2021 §9.1–9.2, current unchanged H process',
        scope=METHOD, can_issue=False, full_czech_penb_validated=False)


def _source_alternative(configuration, p):
    from .penb_measures import Alternative
    matches = [r for r in configuration.alternative_assessments if r.id == p.assessment_id]
    if len(matches) != 1:
        raise ValueError('The proposal must match exactly one original H source assessment.')
    row = Alternative.model_validate(_validation_data(matches[0]))
    if row.system != 'cogeneration' or row.technically_feasible is not True:
        raise ValueError('A declared technically possible CHP proposal cannot replace another family or a technical exclusion.')
    if row.technical_basis.model_dump(mode='json') != p.technical_basis.model_dump(mode='json'):
        raise ValueError('The CHP alternative technical installation evidence changed.')
    if (row.economics is not None or row.before_nonrenewable_primary_kwh is not None
            or row.after_nonrenewable_primary_kwh is not None or row.energy_calculation_basis is not None):
        raise ValueError('Fresh CHP H operands must not inherit previous gas-to-CHP outcomes or authored target savings.')
    return row.model_dump(mode='json')


def proposal_operands(proposal):
    raw = _proposal(proposal).model_dump(mode='json')
    raw['after_chp'].pop('physical_input_sha256')
    raw['after_chp'].pop('services_sha256')
    return raw


def _active_operands(active):
    raw = _plain(active)
    for group in ['ahu', 'chp']:
        for profile in raw.get(group, {}).values():
            profile.pop('physical_input_sha256', None)
            profile.pop('services_sha256', None)
    for profile in raw.get('alternative_chp', {}).values():
        profile['after_chp'].pop('physical_input_sha256', None)
        profile['after_chp'].pop('services_sha256', None)
    return raw


def _computational_operands(value):
    if isinstance(value, dict):
        return {k: _computational_operands(v) for k, v in value.items()
                if not (k.endswith('_basis') or k in {'basis', 'system_id', 'device_id', 'period_id'})}
    if isinstance(value, list):
        return [_computational_operands(v) for v in value]
    return value


def _candidate_design(p, active_systems, compiled):
    # Deferred import is intentional: ActiveSystems owns this proposal field.
    from .penb_active_systems import ActiveSystems
    from .penb_active_composition import physical_sha
    active = ActiveSystems.model_validate(_validation_data(active_systems))
    if 'actual' not in active.chp:
        raise ValueError('This bounded alternative upgrades an already selected actual CHP.')
    raw = deepcopy(active.model_dump(mode='json'))
    raw.pop('alternative_chp', None)  # Never recursively calculate alternatives.
    raw['chp']['actual'] = p.after_chp.model_dump(mode='json')
    raw['chp_national']['actual'] = p.after_national.model_dump(mode='json')
    raw['chp_nameplates']['actual'] = p.after_nameplate.model_dump(mode='json')
    raw['chp_backup']['actual'] = p.after_backup.model_dump(mode='json')
    if (p.after_chp.physical_input_sha256 != physical_sha(compiled['actual'])
            or p.after_chp.services_sha256 != digest(compiled['pipeline_active_original_services'])):
        raise ValueError('Candidate CHP origin hashes must be derived from the current post-steps-1–3 compilation.')
    baseline = deepcopy(active.chp['actual'].model_dump(mode='json'))
    for key in ['physical_input_sha256', 'services_sha256']:
        baseline.pop(key)
    candidate = deepcopy(raw['chp']['actual'])
    for key in ['physical_input_sha256', 'services_sha256']:
        candidate.pop(key)
    if _computational_operands(baseline) == _computational_operands(candidate):
        raise ValueError('A retained identical CHP is not a separately proposed investment upgrade.')
    return active, ActiveSystems.model_validate(raw)


def _fresh_case_review(configuration, compiled, active, case):
    from . import penb_active_acceptance as binding, penb_active_scope as scope
    local = dict(compiled, pipeline_active_systems=active.model_dump(mode='json'))
    proof = binding.evaluate(configuration, local, case)
    if not proof['verified']:
        raise ValueError('Fresh CHP H source/selected-method review failed: ' + '; '.join(proof['reasons']))
    method = scope._chp_selected_statutory_rule(active, 'actual', case, proof)
    reasons = list(proof['reasons']) + list(method['reasons'])
    if not proof['verified'] or not method['verified']:
        raise ValueError('Fresh CHP H source/selected-method review failed: ' + '; '.join(reasons))
    if 'actual' in active.ahu:
        reasons = scope._ahu_method(configuration, local, active, 'actual', case, proof)
        if reasons:
            raise ValueError('Fresh CHP H companion AHU method failed: ' + '; '.join(reasons))
    return dict(binding=proof, selected_CHP_method=method, companion_AHU_method_checked='actual' in active.ahu)


def review_pair(*, proposal, baseline_case, candidate_case, configuration, compiled, active_systems):
    """Reproduce both source books without another thermal PDE execution."""
    p = _proposal(proposal)
    source = _source_alternative(configuration, p)
    if digest(configuration.model_dump(mode='json')) != compiled.get('configuration_sha256'):
        raise ValueError('H baseline configuration differs from the post-steps-1–3 compilation.')
    active, candidate = _candidate_design(p, active_systems, compiled)
    if digest(compiled.get('pipeline_active_systems')) != digest(active):
        raise ValueError('The H baseline installed design differs from its recorded compiled source anchor.')
    services = compiled.get('pipeline_active_original_services')
    if not isinstance(services, dict) or digest(services) != digest(compiled.get('services')):
        # Reporting attribution is stripped by the existing fresh binding;
        # executable service identity is checked there as well.
        from .penb_active_acceptance import _services_without_reporting
        if not isinstance(services, dict) or digest(_services_without_reporting(services)) != digest(_services_without_reporting(compiled.get('services'))):
            raise ValueError('The H comparison changed the original executable service boundary.')
    before_review = _fresh_case_review(configuration, compiled, active, baseline_case)
    after_review = _fresh_case_review(configuration, compiled, candidate, candidate_case)
    before_book, after_book = physical_cost_book(baseline_case['systems']), physical_cost_book(candidate_case['systems'])
    assessment = calculate_comparison(p, before_book=before_book, after_book=after_book,
        before_primary_kwh=baseline_case['systems']['annual_nonrenewable_primary_kwh'],
        after_primary_kwh=candidate_case['systems']['annual_nonrenewable_primary_kwh'], source_inputs=source)
    proof = dict(method=METHOD, implementation_sha256=IMPLEMENTATION_SHA256,
        proposal_sha256=digest(p), proposal_operands_sha256=digest(proposal_operands(p)),
        configuration_sha256=digest(configuration), original_physical_sha256=hashlib.sha256(compiled['actual'].model_dump_json().encode()).hexdigest(),
        original_services_sha256=digest(services), baseline_source_design_sha256=digest(active),
        baseline_system_id=active.chp['actual'].system_id, candidate_system_id=p.after_chp.system_id,
        candidate_source_design_sha256=digest(candidate), baseline_case_sha256=digest(baseline_case),
        candidate_case_sha256=digest(candidate_case), baseline_book_sha256=before_book.source_book_sha256,
        candidate_book_sha256=after_book.source_book_sha256, baseline_stage='recommended_package_after_steps_1_to_3',
        physical_cashflow_not_statutory_Edel=True, both_source_books_freshly_recomputed=True,
        baseline_review=before_review, candidate_review=after_review,
        whole_PENB_or_other_alternative_families_accepted=False)
    return dict(verified=True, reasons=[], assessment=assessment, proof=proof,
        baseline_review=before_review, candidate_review=after_review,
        before_physical_cost_book=before_book.model_dump(mode='json'), after_physical_cost_book=after_book.model_dump(mode='json'))


def run(*, proposal, baseline_case, configuration, compiled, active_systems, progress=None):
    """Solve exactly the source-defined CHP B actual case, then freshly review."""
    from .penb_active_coupling import coupled_systems
    p = _proposal(proposal)
    _source_alternative(configuration, p)
    active, candidate = _candidate_design(p, active_systems, compiled)
    # Check the retained baseline before spending time on the candidate solve.
    _fresh_case_review(configuration, compiled, active, baseline_case)
    # Main reporting may already have appended gain-attribution labels to
    # compiled.services. Reuse exactly the original executable service book;
    # never make those labels a new CHP source-origin hash.
    local = dict(compiled, services=compiled['pipeline_active_original_services'],
        pipeline_active_systems=candidate.model_dump(mode='json'))
    case = coupled_systems(compiled['actual'], compiled['pipeline_active_original_services'],
        configuration, active_systems=candidate, compiled=local, progress=progress)
    reviewed = review_pair(proposal=p, baseline_case=baseline_case, candidate_case=case,
        configuration=configuration, compiled=compiled, active_systems=active)
    return dict(reviewed, candidate_case=case, paired_review=deepcopy(reviewed))


def make_review_context(*, configuration, compiled, active_systems, source_active_systems, baseline_case,
                        candidate_case, candidate_case_key, baseline_case_key='recommended_package'):
    """Persist missing proof operands alongside the closed compact result.

    Compact retains annual source books but drops hourly thermal/service and
    active fixed-point fields. Only those missing operands are compressed;
    native Building strings retain their exact explicit typed representation.
    """
    from .epb_building import Building
    if baseline_case_key != 'recommended_package':
        raise ValueError('This H comparison must use the actual current recommended package after steps 1–3.')
    native = {}
    for key, case in [(baseline_case_key, baseline_case), (candidate_case_key, candidate_case)]:
        physical, normalized = case.get('physical_input'), case.get('active_normalized_base')
        if not isinstance(physical, Building) or not isinstance(normalized, Building):
            raise ValueError('Persisting H review needs both exact typed native Building inputs.')
        native[key] = dict(physical_input_native_json=physical.model_dump_json(),
            active_normalized_base_native_json=normalized.model_dump_json(),
            missing_case_witness=pack_case_witness(case))
    retained = {k: v for k, v in compiled.items() if k != 'actual'}
    return dict(method=CONTEXT_METHOD, configuration=_plain(configuration), compiled=_plain(retained),
        actual_input_native_json=compiled['actual'].model_dump_json(),
        active_systems=_plain(active_systems), source_active_systems=_plain(source_active_systems),
        case_native_inputs=native)


def _case_witness(case):
    if not isinstance(case, dict) or not isinstance(case.get('thermal'), dict) or not isinstance(case.get('systems'), dict):
        raise ValueError('Missing full case operands for the compact-result witness.')
    if not {'hourly', 'partition_hourly'} <= set(case['thermal']) or not {'hourly', 'recoverable_zone_kwh'} <= set(case['systems']):
        raise ValueError('The full native case is missing the exact fields removed by closed compact().')
    payload = dict(case_fields={k: v for k, v in case.items()
        if k not in COMPACT_CASE_KEYS | NATIVE_CASE_KEYS},
        thermal_fields={k: case['thermal'][k] for k in ['hourly', 'partition_hourly']},
        systems_fields={k: case['systems'][k] for k in ['hourly', 'recoverable_zone_kwh']})
    _validate_case_witness(payload)
    return payload


def _validate_case_witness(payload):
    if (not isinstance(payload, dict) or set(payload) != {'case_fields', 'thermal_fields', 'systems_fields'}
            or any(not isinstance(v, dict) for v in payload.values())):
        raise ValueError('Unknown compressed active-case witness schema.')
    if set(payload['thermal_fields']) != {'hourly', 'partition_hourly'} or set(payload['systems_fields']) != {'hourly', 'recoverable_zone_kwh'}:
        raise ValueError('The compact-result witness lost exact thermal/service fields.')
    if set(payload['case_fields']) & (COMPACT_CASE_KEYS | NATIVE_CASE_KEYS):
        raise ValueError('A compressed witness cannot override compact annual fields or native Building inputs.')
    required = {'applied_recoveries_kwh', 'active_supply_iteration_difference', 'applied_ahu_result',
        'current_ahu_result', 'active_origin_physical_input_sha256'}
    if not required <= set(payload['case_fields']):
        raise ValueError('Compressed witness lacks the active source/fixed-point case fields.')
    thermal = payload['thermal_fields']['hourly']
    partitions = payload['thermal_fields']['partition_hourly']
    systems = payload['systems_fields']['hourly']
    if (not isinstance(thermal, list) or len(thermal) != YEAR or any(not isinstance(v, dict) for v in thermal)
            or not isinstance(partitions, list) or len(partitions) != YEAR or any(not isinstance(v, list) for v in partitions)
            or not isinstance(systems, list) or len(systems) != YEAR):
        raise ValueError('Compressed active case must preserve all 8760 thermal, partition and service hours.')
    for i, row in enumerate(systems):
        if not isinstance(row, dict) or type(row.get('hour_of_year')) is not int or row['hour_of_year'] != i+1:
            raise ValueError('Compressed service witness contains a missing or changed hourly clock.')
    for label, mapping in [('service recoverable heat', payload['systems_fields']['recoverable_zone_kwh']),
                           ('applied recoverable heat', payload['case_fields']['applied_recoveries_kwh'])]:
        if not isinstance(mapping, dict) or not mapping:
            raise ValueError('Compressed witness needs the full zone inventory for ' + label)
        for zone, values in mapping.items():
            if not isinstance(zone, str) or not isinstance(values, list) or len(values) != YEAR:
                raise ValueError('Compressed zone witness requires exactly 8760 values for ' + label)
            for v in values:
                _number(v, label, nonnegative=False)


def pack_case_witness(case):
    """Bounded deterministic compression of exactly what closed compact drops."""
    payload = _plain(_case_witness(case))
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode()
    if len(raw) > MAX_WITNESS_BYTES:
        raise ValueError('The expanded compact-case witness exceeds the explicit 160 MiB case bound.')
    compressed = gzip.compress(raw, mtime=0)
    if len(compressed) > MAX_COMPRESSED_WITNESS_BYTES:
        raise ValueError('Compressed compact-case witness exceeds the explicit transport bound.')
    return dict(method=WITNESS_METHOD, gzip_base64=base64.b64encode(compressed).decode('ascii'),
        compressed_sha256=hashlib.sha256(compressed).hexdigest(),
        uncompressed_sha256=hashlib.sha256(raw).hexdigest(),
        compressed_size_bytes=len(compressed), uncompressed_size_bytes=len(raw))


def unpack_case_witness(record):
    """Strict size/SHA/base64/gzip/finite-JSON decoder; no code/type imports."""
    keys = {'method', 'gzip_base64', 'compressed_sha256', 'uncompressed_sha256',
        'compressed_size_bytes', 'uncompressed_size_bytes'}
    if not isinstance(record, dict) or set(record) != keys or record.get('method') != WITNESS_METHOD:
        raise ValueError('Missing or unknown bounded compressed active-case witness.')
    size, packed_size = record['uncompressed_size_bytes'], record['compressed_size_bytes']
    if type(size) is not int or not 0 < size <= MAX_WITNESS_BYTES or type(packed_size) is not int or not 0 < packed_size <= MAX_COMPRESSED_WITNESS_BYTES:
        raise ValueError('Invalid or oversized declared compressed/expanded active-case byte counts.')
    for key in ['compressed_sha256', 'uncompressed_sha256']:
        value = record[key]
        if not isinstance(value, str) or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
            raise ValueError('The compressed case witness needs exact lowercase SHA256 values.')
    encoded = record['gzip_base64']
    if not isinstance(encoded, str) or len(encoded) != 4*((packed_size+2)//3):
        raise ValueError('Compressed witness base64 length differs from the bounded declared bytes.')
    try:
        packed = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError('Compressed active-case witness is not valid strict base64.') from error
    if len(packed) != packed_size or hashlib.sha256(packed).hexdigest() != record['compressed_sha256']:
        raise ValueError('Compressed active-case bytes or SHA differ from their declaration.')
    try:
        decoder = zlib.decompressobj(16+zlib.MAX_WBITS)
        raw = decoder.decompress(packed, size+1)
    except zlib.error as error:
        raise ValueError('Invalid gzip active-case witness.') from error
    if len(raw) != size or not decoder.eof or decoder.unconsumed_tail or decoder.unused_data:
        raise ValueError('Gzip case witness is oversized, truncated, concatenated or has trailing bytes.')
    if hashlib.sha256(raw).hexdigest() != record['uncompressed_sha256']:
        raise ValueError('Expanded active-case witness SHA changed.')
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError('Duplicate key in compressed active-case JSON: ' + key)
            value[key] = item
        return value
    def finite_float(text):
        value = float(text)
        if not math.isfinite(value):
            raise ValueError('Nonfinite number in compressed active-case JSON.')
        return value
    def finite_int(text):
        if len(text) > 64:
            raise ValueError('Oversized integer in compressed active-case JSON.')
        return int(text)
    def constant(text):
        raise ValueError('Nonfinite JSON constant in compressed active-case witness: ' + text)
    try:
        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=pairs,
            parse_float=finite_float, parse_int=finite_int, parse_constant=constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('Invalid strict finite UTF-8 active-case JSON witness.') from error
    _validate_case_witness(payload)
    return payload


def _restore_case(raw, native):
    from .epb_building import Building
    from .penb_active_ahu_models import BoundActiveSupply
    case = dict(raw)
    missing = unpack_case_witness(native.get('missing_case_witness'))
    def merge(target, fields):
        for field, value in fields.items():
            if field in target and digest(target[field]) != digest(value):
                raise ValueError('Existing full/compact case field conflicts with its compressed source witness: ' + field)
            target[field] = value
    merge(case, missing['case_fields'])
    for section, witness in [('thermal', 'thermal_fields'), ('systems', 'systems_fields')]:
        if not isinstance(case.get(section), dict):
            raise ValueError('The compact H case lost its retained annual ' + section + ' book.')
        case[section] = dict(case[section])
        merge(case[section], missing[witness])
    for field, key in [('physical_input', 'physical_input_native_json'),
                       ('active_normalized_base', 'active_normalized_base_native_json')]:
        if not isinstance(native.get(key), str):
            raise ValueError('Missing exact native Building JSON in persisted H context.')
        restored = Building.model_validate_json(native[key])
        if field in case and case[field] is not None and digest(case[field]) != digest(restored):
            raise ValueError('The persisted native case differs from its current result case.')
        case[field] = restored
    for field in ['applied_ahu_result', 'current_ahu_result']:
        if case.get(field) is not None:
            book = dict(case[field]); supplies = book.get('bound_supply_by_zone')
            if not isinstance(supplies, dict):
                raise ValueError('Persisted AHU case lost its explicit typed supply inventory.')
            book['bound_supply_by_zone'] = {z: BoundActiveSupply.model_validate(_plain(v)) for z, v in supplies.items()}
            case[field] = book
    return case


def review_from_result(result, configuration, assessment_id):
    """Re-evaluate persisted H source context; never trust cached PASS fields."""
    answer = dict(verified=False, reasons=[], assessment=None,
        baseline_case_key='recommended_package', candidate_case_key=None, proof=None)
    try:
        from .penb_assessment_models import Assessment
        from .penb_active_systems import ActiveSystems
        from .epb_building import Building
        configuration = Assessment.model_validate(_validation_data(configuration))
        record = result['chp_alternative_cases'][assessment_id]
        p = _proposal(record['proposal'])
        if p.assessment_id != assessment_id or record.get('baseline_case_key') != 'recommended_package':
            raise ValueError('The H candidate does not identify its correct assessment and post-steps-1–3 baseline.')
        key = record.get('candidate_case_key')
        if key != 'alternative_chp_' + assessment_id:
            raise ValueError('The H candidate result key must be unique and assessment-bound.')
        _source_alternative(configuration, p)
        context = record['review_context']
        if context.get('method') != CONTEXT_METHOD:
            raise ValueError('Unknown persisted H source context method.')
        source_active = ActiveSystems.model_validate(context['source_active_systems'])
        anchor = result['evidence_workflow']['active_systems_intake']['active_systems_sha256']
        if digest(source_active) != anchor:
            raise ValueError('The original CHP alternative source differs from the recorded intake design.')
        original = source_active.alternative_chp.get(assessment_id)
        if original is None or proposal_operands(original) != proposal_operands(p):
            raise ValueError('The H candidate proposal changed source operands outside server-derived origin hashes.')
        cfg = Assessment.model_validate(context['configuration'])
        wanted = (result.get('combined_measures_review') or {}).get('configuration_sha256')
        if wanted is None or digest(cfg) != wanted:
            raise ValueError('The retained H baseline is not the current combined package configuration.')
        # Source assessments are not silently rewritten by the package.
        if _source_alternative(cfg, p) != _source_alternative(configuration, p):
            raise ValueError('The H baseline package changed the original assessment source data.')
        compiled = deepcopy(context['compiled'])
        compiled['actual'] = Building.model_validate_json(context['actual_input_native_json'])
        active = ActiveSystems.model_validate(context['active_systems'])
        if _active_operands(active) != _active_operands(source_active):
            raise ValueError('The H baseline plant changed original source operands beyond server-derived role hashes.')
        source_proposal = active.alternative_chp.get(assessment_id) if hasattr(active, 'alternative_chp') else None
        if source_proposal is None or proposal_operands(source_proposal) != proposal_operands(p):
            raise ValueError('The post-steps-1–3 active source context lost its declared H proposal.')
        native = context['case_native_inputs']
        baseline = _restore_case(result['cases']['recommended_package'], native['recommended_package'])
        candidate = _restore_case(result['cases'][key], native[key])
        reviewed = review_pair(proposal=p, baseline_case=baseline, candidate_case=candidate,
            configuration=cfg, compiled=compiled, active_systems=active)
        answer.update(reviewed, baseline_case_key='recommended_package', candidate_case_key=key)
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as error:
        answer['reasons'].append(str(error))
    return answer
