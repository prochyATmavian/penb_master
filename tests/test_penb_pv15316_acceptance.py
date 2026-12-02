"""Independent arithmetic acceptance for supplied ČSN EN 15316-4-3:2019.

The test author directly viewed printed 2, 13, 37–46, 71–74 of catalogue
508725, not the implementation author's numerical targets. Equations 62/63,
65/66 and 68/69 use interval irradiation in kWh/m² and Iref=1 kW/m².
These authored controls verify selected PV production only, not a photovoltaic
product test certificate, the solar transposition module or the whole PENB.
"""
import copy
import importlib
import math

import numpy as np
import pytest


SOURCE_SHA = 'a09ee3ea954fbb99c0cf8c73b6df1a0674d3cd1679b9e072718116a31d653f84'
BASIS = dict(title='Authored independent PV arithmetic control', edition='2026-10-27',
             sha256='1' * 64, locator='acceptance001/authored numeric cases')


@pytest.fixture
def engine():
    return importlib.import_module('backend.penb_pv15316')


@pytest.fixture(autouse=True)
def no_annual_thermal_solves(monkeypatch):
    from backend import epb_building, epb_research, penb_hourly
    def forbidden(*args, **kwargs):
        raise AssertionError('PV arithmetic acceptance must not invoke annual thermal solvers')
    for module in [epb_building, epb_research, penb_hourly]:
        monkeypatch.setattr(module, 'calculate', forbidden)


def payload(method='hourly', irradiation=None):
    if irradiation is None:
        irradiation = [0., .4, 1.2] if method == 'hourly' else ([1100.] if method == 'annual' else [20., 10.] + [0.] * 10)
    return dict(method=method, source_basis=copy.deepcopy(BASIS),
                peak_power=dict(source_basis=copy.deepcopy(BASIS), peak_power_kw=5.),
                performance=dict(method='declared', source_basis=copy.deepcopy(BASIS),
                                 mounting='strongly_ventilated', factor=.8),
                azimuth_deg=180., tilt_deg=35., shading='already_included',
                irradiation_kwh_m2=irradiation)


def result(engine, data):
    return engine.calculate(engine.PVProduction.model_validate(data))


def test_annual_horizontal_control_uses_equations_62_and_63_once(engine):
    data = payload('annual')
    data.pop('irradiation_kwh_m2')
    data.update(horizontal_irradiation_kwh_m2=[1000.], tilt_factor=1.1)
    data['peak_power']['peak_power_kw'] = 4.
    before = copy.deepcopy(data)
    r = result(engine, data)
    assert r['equation'] == 62
    assert r['series']['plane_irradiation_kwh_m2'] == pytest.approx([1100.])
    assert r['series']['production_kwh'] == pytest.approx([3520.])
    assert r['period_total_kwh'] == pytest.approx(3520., abs=1e-10)
    assert data == before


def test_monthly_horizontal_control_preserves_monthly_tilt_factors(engine):
    data = payload('monthly')
    data.pop('irradiation_kwh_m2')
    data.update(horizontal_irradiation_kwh_m2=[10., 20.] + [0.] * 10,
                tilt_factor=[2., .5] + [1.] * 10)
    data['peak_power']['peak_power_kw'] = 3.
    r = result(engine, data)
    assert r['equation'] == 65
    np.testing.assert_allclose(r['series']['production_kwh'], [48., 24.] + [0.] * 10,
                               rtol=0, atol=1e-12)
    assert r['period_total_kwh'] == pytest.approx(72., abs=1e-12)


def test_hourly_free_rear_uses_explicit_factor_one_without_extra_inverter_clip(engine):
    data = payload()
    data['performance'] = dict(method='hourly_free_rear', mounting='free_rear', source_basis=BASIS)
    r = result(engine, data)
    assert r['equation'] == 68
    assert r['resolved_performance_factor'] == 1.
    # Last interval is 1.2 kWh/m², so 5 kWp gives 6 kWh; no invented 5 kW cap.
    assert r['series']['production_kwh'] == pytest.approx([0., 2., 6.], abs=1e-12)
    assert r['period_total_kwh'] == pytest.approx(8., abs=1e-12)
    assert r['extra_inverter_clip_applied'] is False
    assert r['additional_temperature_correction_applied'] is False


def test_hourly_declared_performance_includes_conversion_and_temperature_effects_once(engine):
    r = result(engine, payload())
    assert r['series']['production_kwh'] == pytest.approx([0., 1.6, 4.8], abs=1e-12)
    assert r['period_total_kwh'] == pytest.approx(6.4, abs=1e-12)


@pytest.mark.parametrize('mounting,factor,expected', [
    ('non_ventilated', .70, [0., 1.4, 4.2]),
    ('moderately_ventilated', .75, [0., 1.5, 4.5]),
    ('strongly_ventilated', .80, [0., 1.6, 4.8]),
])
def test_explicit_informative_c4_selection_is_not_an_implicit_czech_default(engine, mounting, factor, expected):
    data = payload()
    data['performance'] = dict(method='annex_c4', mounting=mounting, source_basis=BASIS)
    r = result(engine, data)
    assert r['resolved_performance_factor'] == factor
    np.testing.assert_allclose(r['series']['production_kwh'], expected, rtol=0, atol=1e-12)


def test_peak_power_from_net_area_and_coefficient_is_alternative_not_addition(engine):
    data = payload(irradiation=[.5, 1.])
    data['peak_power'] = dict(source_basis=BASIS, net_area_m2=20., peak_power_coefficient_kw_m2=.15)
    r = result(engine, data)
    assert r['resolved_peak_power_kw'] == pytest.approx(3., abs=1e-12)
    assert r['series']['production_kwh'] == pytest.approx([1.2, 2.4], abs=1e-12)


def test_annual_and_monthly_agree_when_the_same_period_energies_and_factors_are_used(engine):
    annual = result(engine, payload('annual', [120.]))
    monthly = result(engine, payload('monthly', [10.] * 12))
    assert annual['period_total_kwh'] == pytest.approx(480., abs=1e-12)
    assert monthly['period_total_kwh'] == annual['period_total_kwh']


def test_hourly_8760_sum_is_full_year_not_one_hour_repeated_scaling(engine):
    # Authored day: 0 for 8h, .5 for 8h, .25 for 8h = 6 kWh/m²/day.
    # 365 days ×6 ×5kWp ×.8 = 8760kWh, no thermal simulation.
    r = result(engine, payload(irradiation=([0.] * 8 + [.5] * 8 + [.25] * 8) * 365))
    assert r['full8760hour_year'] is True
    assert len(r['series']['production_kwh']) == 8760
    assert r['period_total_kwh'] == pytest.approx(8760., abs=1e-10)


@pytest.mark.parametrize('method,irradiation', [('annual', [10.]), ('monthly', [10.] * 12), ('hourly', [10.])])
def test_annual_or_monthly_results_are_not_mislabeled_full_hourly_year(engine, method, irradiation):
    assert result(engine, payload(method, irradiation))['full8760hour_year'] is False


@pytest.mark.parametrize('key', ['source_input_kwh', 'thermal_gain_kwh', 'auxiliary_kwh',
                                 'thermal_loss_kwh', 'recoverable_thermal_loss_kwh'])
def test_selected_pv_output_does_not_invent_thermal_or_auxiliary_energy(engine, key):
    r = result(engine, payload())
    assert r['series'][key] == [0., 0., 0.]


def test_net_electricity_is_not_solar_radiation_added_to_building_energy_balance(engine):
    r = result(engine, payload(irradiation=[1.]))
    assert r['series']['production_kwh'] == pytest.approx([4.])
    assert r['primary_energy_calculated'] is False
    assert r['electrical_storage_model_used'] is False
    assert r['export_eligibility_verified'] is False
    assert r['can_issue'] is False
    review = r['source_review']
    assert review['source_sha256'] == SOURCE_SHA
    assert review['can_issue'] is False
    assert review['whole_PENB_accepted'] is False


@pytest.mark.parametrize('bad', [-.1, math.nan, math.inf, -math.inf, True, '0.5'])
def test_invalid_irradiation_cannot_silently_become_energy(engine, bad):
    with pytest.raises((ValueError, TypeError)):
        result(engine, payload(irradiation=[bad]))


@pytest.mark.parametrize('bad', [-1., 0., math.nan, math.inf, True, '5'])
def test_invalid_peak_power_is_rejected(engine, bad):
    data = payload(); data['peak_power']['peak_power_kw'] = bad
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


@pytest.mark.parametrize('bad', [-1., 0., .69, 1.01, math.nan, math.inf, True, '.8'])
def test_invalid_or_outside_selected_performance_factor_is_rejected(engine, bad):
    data = payload(); data['performance']['factor'] = bad
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


@pytest.mark.parametrize('method,irradiation', [('annual', []), ('annual', [1., 2.]),
    ('monthly', [1.] * 11), ('monthly', [1.] * 13), ('hourly', []), ('hourly', [1.] * 8761)])
def test_temporal_axes_are_explicit_and_not_fabricated(engine, method, irradiation):
    with pytest.raises((ValueError, TypeError)):
        result(engine, payload(method, irradiation))


@pytest.mark.parametrize('change', [
    {'horizontal_irradiation_kwh_m2': [1.]},
    {'tilt_factor': 1.1},
    {'irradiation_kwh_m2': None},
    {'irradiation_kwh_m2': None, 'horizontal_irradiation_kwh_m2': [1.]},
    {'irradiation_kwh_m2': None, 'horizontal_irradiation_kwh_m2': [1.], 'tilt_factor': 1.1},
])
def test_ambiguous_or_untransposed_hourly_radiation_is_rejected(engine, change):
    data = payload(); data.update(change)
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


@pytest.mark.parametrize('tilt_factor', [-1., math.nan, math.inf, True, [1.], [1.] * 13])
def test_invalid_monthly_tilt_factors_are_rejected(engine, tilt_factor):
    data = payload('monthly'); data.pop('irradiation_kwh_m2')
    data.update(horizontal_irradiation_kwh_m2=[10.] * 12, tilt_factor=tilt_factor)
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


@pytest.mark.parametrize('power', [
    {}, {'net_area_m2': 20.}, {'peak_power_coefficient_kw_m2': .15},
    {'peak_power_kw': 5., 'net_area_m2': 20., 'peak_power_coefficient_kw_m2': .15},
    {'net_area_m2': .5, 'peak_power_coefficient_kw_m2': .15},
    {'net_area_m2': 20., 'peak_power_coefficient_kw_m2': .03},
    {'net_area_m2': 20., 'peak_power_coefficient_kw_m2': .26},
])
def test_missing_conflicting_or_outside_hourly_area_basis_is_rejected(engine, power):
    data = payload(); data['peak_power'] = dict(source_basis=BASIS, **power)
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


@pytest.mark.parametrize('method', ['annual', 'monthly'])
def test_explicit_hourly_free_rear_rule_cannot_be_transferred_to_other_methods(engine, method):
    data = payload(method)
    data['performance'] = dict(method='hourly_free_rear', mounting='free_rear', source_basis=BASIS)
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


@pytest.mark.parametrize('performance', [
    dict(method='declared', mounting='strongly_ventilated'),
    dict(method='declared', mounting='free_rear', factor=.8),
    dict(method='annex_c4', mounting='free_rear'),
    dict(method='annex_c4', mounting='strongly_ventilated', factor=.8),
    dict(method='hourly_free_rear', mounting='non_ventilated'),
    dict(method='hourly_free_rear', mounting='free_rear', factor=1.),
])
def test_conflicting_performance_choices_are_rejected(engine, performance):
    data = payload(); data['performance'] = dict(source_basis=BASIS, **performance)
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


@pytest.mark.parametrize('field,value', [('inverter_kw', 1.), ('temperature_coefficient_per_k', -.004),
    ('battery_kwh', 5.), ('thermal_gain_fraction', .2), ('export_credit', True)])
def test_unimplemented_additional_physics_is_not_silently_accepted(engine, field, value):
    data = payload(); data[field] = value
    with pytest.raises((ValueError, TypeError)):
        result(engine, data)


def test_partial_result_retains_all_resolved_inputs_for_quality_control(engine):
    data = payload(); r = result(engine, data)
    assert r['input'] == engine.PVProduction.model_validate(data).model_dump(mode='json')
    assert r['irradiation_is_interval_energy'] is True
    assert len(r['implementation_sha256']) == 64
    assert r['source_review']['full_text_read'] is False


def test_building_adapter_rejects_claim_of_already_shaded_weather_it_cannot_supply(engine):
    data = payload()
    spec = dict(method='EN15316-4-3:2019-method6', source_basis=BASIS,
                peak_power=data['peak_power'], performance=data['performance'], shading='already_included')
    with pytest.raises((ValueError, TypeError)):
        engine.HourlyProductionSpec.model_validate(spec)


def test_building_adapter_accepts_only_source_bound_absence_of_pv_obstacles(engine):
    data = payload()
    spec = dict(method='EN15316-4-3:2019-method6', source_basis=BASIS,
                peak_power=data['peak_power'], performance=data['performance'], shading='documented_absent')
    validated = engine.HourlyProductionSpec.model_validate(spec)
    assert validated.shading == 'documented_absent'
    assert validated.source_basis.sha256 == BASIS['sha256']


def test_standalone_component_accepts_direct_already_shaded_plane_irradiation(engine):
    data = payload(irradiation=[.2, .1])
    data['shading'] = 'already_included'
    r = result(engine, data)
    assert r['series']['production_kwh'] == pytest.approx([.8, .4], abs=1e-12)
    assert r['input']['shading'] == 'already_included'
