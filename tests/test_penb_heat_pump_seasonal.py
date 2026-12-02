"""Independent seasonal identities and rejected ambiguous input contracts.

Source examples are selected arithmetic operands, not vendor annual targets
or acceptance of the product/building from which documentation was captured.
"""
import copy
from fractions import Fraction
import json

import numpy as np
import pytest
from pydantic import ValidationError

from backend import penb_heat_pump_seasonal as hp


BASIS = dict(title='Synthetic explicit seasonal arithmetic test basis', edition='2026 test only',
             sha256='a' * 64, locator='Declared test operands; no product or whole-building acceptance')


def factor(value=3., **changes):
    raw = dict(method='declared_operating_factor', source_basis=BASIS, applicability_basis=BASIS,
        input_definition='czech_penb_seasonal_operating_factor', catalogue_scop_used=False,
        unit_internal_auxiliaries_included=True, regulation_treatment='included_in_operating_factor',
        regulation_basis=BASIS, seasonal_factor=value)
    raw.update(changes)
    return hp.SeasonalFactor.model_validate(raw)


def product(coefficient=.83, **changes):
    raw = factor().model_dump(mode='python')
    raw.update(method='nominal_cop_times_seasonal_coefficient', seasonal_factor=None,
        nominal_cop=4.6, nominal_rating_conditions='A2/W35 according to declared EN14511 rating',
        seasonal_coefficient=coefficient, seasonal_coefficient_basis=BASIS)
    raw.update(changes)
    return hp.SeasonalFactor.model_validate(raw)


def profile(heating=None, dhw=None):
    return hp.SeasonalHeatPump(method=hp.METHOD, heating=heating or factor(), dhw=dhw)


def test_independent_conversion_and_environment_identity():
    r = hp.evaluate(profile(), [0., 3., 6.], service='heating')
    assert r['electricity_input_kwh'] == pytest.approx([0., 1., 2.])
    assert r['source_heat_kwh'] == pytest.approx([0., 2., 4.])
    assert r['maximum_energy_balance_error_kwh'] == 0
    assert r['included_auxiliary_electricity_kwh'] is None
    assert r['external_auxiliary_ownership'] == 'outside_this_component'
    assert not r['source_share_eligibility_assessed']
    assert not r['hourly_dynamic_cop_calculated']
    assert not r['can_issue'] and not r['full_czech_penb_validated']


def test_services_have_distinct_factors_without_a_heating_to_dhw_fallback():
    p = profile(dhw=factor(2.))
    h = hp.evaluate(p, [6.], service='heating')
    w = hp.evaluate(p, [6.], service='dhw')
    assert h['electricity_input_kwh'] == pytest.approx([2.])
    assert w['electricity_input_kwh'] == pytest.approx([3.])
    assert w['source_heat_kwh'] == pytest.approx([3.])
    with pytest.raises(ValueError, match='Chybí samostatný'):
        hp.evaluate(profile(), [0.], service='dhw')


def test_sei_published_multiplication_example_retains_unrounded_factors():
    # SEI public response: COP_nom=4.6, fH=.83, fW=.685. Fraction arithmetic
    # is an independent oracle; no rounded 3.82 / 3.15 becomes an operand.
    p = profile(heating=product(), dhw=product(.685))
    assert p.heating.factor() == pytest.approx(float(Fraction(46, 10) * Fraction(83, 100)))
    assert p.dhw.factor() == pytest.approx(float(Fraction(46, 10) * Fraction(685, 1000)))
    h = hp.evaluate(p, [3818.], service='heating')
    w = hp.evaluate(p, [3151.], service='dhw')
    assert h['unit_electricity_input_kwh'] == pytest.approx([1000.], abs=1e-11)
    assert w['unit_electricity_input_kwh'] == pytest.approx([1000.], abs=1e-11)
    assert h['source_heat_kwh'] == pytest.approx([2818.])
    assert w['source_heat_kwh'] == pytest.approx([2151.])
    assert not h['factor_audit']['intermediate_rounding']


def test_captured_dek_form_operands_are_independent_service_inputs_only():
    # Saved form values H2.91/W2.10 establish fields, not their derivation or
    # a normative product default. Deliberately selected exact output totals.
    p = profile(heating=factor(2.91), dhw=factor(2.10))
    assert hp.evaluate(p, [2910.], service='heating')['electricity_input_kwh'] == pytest.approx([1000.])
    assert hp.evaluate(p, [2100.], service='dhw')['electricity_input_kwh'] == pytest.approx([1000.])


def test_included_auxiliary_is_diagnostic_and_external_electricity_added_once():
    a = hp.AuxiliaryAccounting(source_basis=BASIS, included_in_factor_kwh=[.2, 0.],
        additional_external_kwh=[.1, .05], external_thermal_effects_handled_by_caller=True)
    r = hp.evaluate(profile(heating=factor(4.)), [4., 0.], service='heating', auxiliary=a)
    assert r['unit_electricity_input_kwh'] == pytest.approx([1., 0.])
    assert r['included_auxiliary_electricity_kwh'] == pytest.approx([.2, 0.])
    assert r['electricity_input_kwh'] == pytest.approx([1.1, .05])
    assert r['source_heat_kwh'] == pytest.approx([3., 0.])
    assert sum(r['electricity_input_kwh']) == pytest.approx(1.15)
    assert r['included_auxiliary_is_nonadditive']
    assert r['external_auxiliary_ownership'] == 'included_in_this_result'
    assert not r['external_auxiliary_thermal_effects_calculated']


def test_external_auxiliary_scalar_is_kwh_per_step_not_annual_total_or_watts():
    a = hp.AuxiliaryAccounting(source_basis=BASIS, additional_external_kwh=.0136,
        external_thermal_effects_handled_by_caller=True)
    r = hp.evaluate(profile(), [3., 3.], service='heating', auxiliary=a)
    assert r['electricity_input_kwh'] == pytest.approx([1.0136, 1.0136])
    assert sum(r['external_auxiliary_electricity_kwh']) == pytest.approx(.0272)


@pytest.mark.parametrize('treatment', ['included_in_operating_factor',
    'accounted_in_distribution_or_emission', 'no_additional_correction_applicable'])
def test_regulation_is_located_without_being_applied_twice(treatment):
    r = hp.evaluate(profile(heating=factor(3., regulation_treatment=treatment)), [3.], service='heating')
    assert r['electricity_input_kwh'] == pytest.approx([1.])
    assert r['additional_regulation_multiplier'] == 1
    with pytest.raises(ValidationError):
        factor(3., regulation_multiplier=1.06)


def test_zero_and_unity_factor_limits_do_not_create_environmental_heat():
    r = hp.evaluate(profile(heating=factor(1.)), [0., 1., 5.], service='heating')
    assert r['electricity_input_kwh'] == pytest.approx([0., 1., 5.])
    assert r['source_heat_kwh'] == pytest.approx([0., 0., 0.])


def test_low_allocated_load_does_not_implicitly_require_a_cycling_model(monkeypatch):
    from backend import penb_heat_pump
    monkeypatch.setattr(penb_heat_pump, 'evaluate', lambda *a, **k: pytest.fail('Unexpected detailed method'))
    r = hp.evaluate(profile(), [1e-12, 0.], service='heating')
    assert r['electricity_input_kwh'][0] == pytest.approx(1e-12 / 3, rel=1e-12, abs=0)
    assert not r['detailed_cycling_required_by_this_method']
    assert not r['capacity_and_shared_runtime_assessed']


def test_8760_steps_equal_independent_annual_arithmetic():
    q = np.tile([0., 4., 8., 12.], 2190)
    r = hp.calculate(hp.Request(profile=profile(heating=factor(4.)), service='heating', required_output_kwh=q.tolist()))
    assert len(r['electricity_input_kwh']) == 8760
    assert r['period_totals_kwh']['required_output_kwh'] == 52560
    assert r['period_totals_kwh']['unit_electricity_input_kwh'] == 13140
    assert r['period_totals_kwh']['source_heat_kwh'] == 39420
    assert r['maximum_energy_balance_error_kwh'] == 0


@pytest.mark.parametrize('value', [0., .99, -1., float('inf'), float('nan'), True, '3.0'])
def test_invalid_direct_factors_never_become_resistance_or_catalogue_fallbacks(value):
    with pytest.raises(ValidationError):
        factor(value)


@pytest.mark.parametrize('changes', [dict(nominal_cop=None), dict(nominal_rating_conditions=None),
    dict(seasonal_coefficient=None), dict(seasonal_coefficient_basis=None),
    dict(seasonal_factor=3.), dict(seasonal_coefficient=0.),
    dict(seasonal_coefficient=-1.), dict(nominal_cop=1., seasonal_coefficient=.9),
    dict(nominal_cop=1e308, seasonal_coefficient=1e308)])
def test_incomplete_ambiguous_or_unphysical_nominal_products_are_rejected(changes):
    with pytest.raises(ValidationError):
        product(**changes)


@pytest.mark.parametrize('changes', [dict(nominal_cop=4.), dict(seasonal_coefficient=.8),
    dict(catalogue_scop_used=True), dict(input_definition='manufacturer_catalogue_scop'),
    dict(unit_internal_auxiliaries_included=False), dict(scop=4.)])
def test_catalogue_and_second_performance_paths_are_not_accepted_implicitly(changes):
    with pytest.raises(ValidationError):
        factor(**changes)


@pytest.mark.parametrize('missing', ['source_basis', 'applicability_basis', 'input_definition',
    'catalogue_scop_used', 'unit_internal_auxiliaries_included', 'regulation_treatment', 'regulation_basis'])
def test_source_applicability_and_auxiliary_regulation_boundaries_are_required(missing):
    raw = factor().model_dump(); raw.pop(missing)
    with pytest.raises(ValidationError):
        hp.SeasonalFactor.model_validate(raw)


@pytest.mark.parametrize('q', [[], [-1.], [float('inf')], [float('nan')], [True],
    [1., True], ['3.'], [[3.]], [0.] * 8761, 1.])
def test_energy_inputs_have_strict_shapes_numbers_and_signs(q):
    with pytest.raises(ValueError):
        hp.evaluate(profile(), q, service='heating')


@pytest.mark.parametrize('kwargs', [dict(included_in_factor_kwh=[1.1, 0.]),
    dict(included_in_factor_kwh=[0., .1]), dict(additional_external_kwh=[.1]),
    dict(included_in_factor_kwh=[0.])])
def test_auxiliary_rows_cannot_exceed_unit_input_or_shift_time(kwargs):
    a = hp.AuxiliaryAccounting.model_validate(dict(source_basis=BASIS,
        additional_external_kwh=[0., 0.], external_thermal_effects_handled_by_caller=True) | kwargs)
    with pytest.raises(ValueError):
        hp.evaluate(profile(heating=factor(4.)), [4., 0.], service='heating', auxiliary=a)


def test_mutated_models_are_revalidated_at_the_calculation_boundary():
    p = profile(); p.heating.seasonal_factor = .5
    with pytest.raises(ValueError):
        hp.evaluate(p, [3.], service='heating')
    a = hp.AuxiliaryAccounting(source_basis=BASIS, additional_external_kwh=0.,
        external_thermal_effects_handled_by_caller=True)
    a.additional_external_kwh = -1.
    with pytest.raises(ValueError):
        hp.evaluate(profile(), [3.], service='heating', auxiliary=a)


def test_empty_profile_and_unrelated_service_are_not_silently_inferred():
    with pytest.raises(ValueError):
        hp.SeasonalHeatPump(method=hp.METHOD)
    with pytest.raises(ValueError):
        hp.evaluate(profile(), [3.], service='cooling')


def test_finite_steps_cannot_overflow_the_reported_period_sum():
    with pytest.raises(ValueError, match='Součet energií'):
        hp.calculate(hp.Request(profile=profile(heating=factor(1.)), service='heating',
                                required_output_kwh=[1e308, 1e308]))


def test_inputs_are_immutable_and_json_replay_has_stable_hashes():
    request = hp.Request(profile=profile(), service='heating', required_output_kwh=[0., 3., 6.])
    before = copy.deepcopy(request.model_dump())
    a = hp.calculate(request)
    b = hp.calculate(hp.Request.model_validate_json(request.model_dump_json()))
    assert a == b
    assert request.model_dump() == before
    assert len(a['input_sha256']) == len(a['profile_sha256']) == len(a['implementation_sha256']) == 64
    json.dumps(a, allow_nan=False)
    array = np.array([3.])
    r = hp.evaluate(profile(), array, service='heating')
    r['required_output_kwh'][0] = 999.
    assert array.tolist() == [3.]
