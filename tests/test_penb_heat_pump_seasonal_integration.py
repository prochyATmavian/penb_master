"""Annual production systems path, independent H/DHW and reference ledgers.

Terminal heat is prescribed to isolate downstream conversion. These are not
whole-building thermal acceptance or independent vendor annual results.
"""
import copy

import pytest

from backend import penb_systems
from backend.penb_assessment_models import Assessment, Generator, HeatingSource, HeatingSupply, HotWater
from backend.penb_heat_pump_seasonal import METHOD, SeasonalHeatPump
from test_penb_assessment import service_fixture
from test_penb_heat_pump_seasonal import BASIS, factor


def seasonal(heating=3., dhw=2.):
    return SeasonalHeatPump(method=METHOD, heating=factor(heating), dhw=factor(dhw))


def configured():
    cfg, services, thermal = service_fixture()
    cfg.heating = Generator(kind='heat_pump', carrier='electricity', performance=1,
        distribution_efficiency=.9, emission_efficiency=.8, auxiliary_active_w=100,
        seasonal_heat_pump=seasonal())
    cfg.hot_water = HotWater(enabled=True, storage_l=0, pipe_length_m=0, hot_c=60, cold_c=10,
        generator=Generator(kind='heat_pump', carrier='electricity', performance=1,
            distribution_efficiency=1, emission_efficiency=1, auxiliary_active_w=0,
            seasonal_heat_pump=seasonal()))
    services['zones']['z']['dhw_l'] = [3600 / (4.18 * 50)] * 8760  # 1 kWh/h useful W
    # Normal complete schema boundary, not post-validation extra attributes.
    return Assessment.model_validate(cfg.model_dump(mode='json')), services, thermal


def test_production_actual_h_and_dhw_use_different_factors_after_losses_and_external_aux_once():
    cfg, services, thermal = configured()
    r = penb_systems.calculate(thermal, services, cfg)
    h_output = 1 / (.9 * .8)
    heating_electricity = h_output / 3 + .1
    water_electricity = 1 / 2
    ambient = h_output * (1 - 1 / 3) + 1 * (1 - 1 / 2)
    assert r['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(8760 * heating_electricity)
    assert r['carrier_end_uses_kwh']['electricity']['dhw'] == pytest.approx(8760 * water_electricity)
    assert r['carriers']['electricity'] == pytest.approx(8760 * (heating_electricity + water_electricity))
    assert r['carriers']['ambient'] == pytest.approx(8760 * ambient)
    assert r['auxiliary_by_end_use_kwh'] == pytest.approx(dict(heating=876., dhw=0.))
    assert r['annual_delivered_kwh'] == pytest.approx(8760 * (h_output + 1 + .1))
    assert r['annual_nonrenewable_primary_kwh'] == pytest.approx(8760 * (heating_electricity + water_electricity) * 2.1)
    assert r['maximum_carrier_use_balance_error_kwh'] < 1e-8
    assert r['seasonal_heat_pump_audit']['heating']['seasonal_operating_factor'] == 3
    assert r['seasonal_heat_pump_audit']['dhw']['seasonal_operating_factor'] == 2


def test_reference_is_independent_boiler_h_dhw_and_never_inherits_actual_factors():
    cfg, services, thermal = configured()
    before = copy.deepcopy(cfg.model_dump())
    r = penb_systems.calculate(thermal, services, cfg, reference=True)
    # Independent source equations, not a second call to the seasonal helper.
    h_gas = 1 / (.92 * .90 * .88)
    w_gas = 1 / .88
    reference_aux = .1 * .54
    assert r['carriers']['gas'] == pytest.approx(8760 * (h_gas + w_gas))
    assert r['carriers']['electricity'] == pytest.approx(8760 * reference_aux)
    assert r['carriers']['ambient'] == 0
    assert r['annual_delivered_kwh'] == pytest.approx(8760 * (h_gas + w_gas + reference_aux))
    assert r['seasonal_heat_pump_audit'] == {}
    assert cfg.model_dump() == before
    cfg.heating.seasonal_heat_pump = seasonal(5., 4.)
    cfg.hot_water.generator.seasonal_heat_pump = seasonal(5., 4.)
    changed = penb_systems.calculate(thermal, services, cfg, reference=True)
    assert changed['carriers'] == pytest.approx(r['carriers'])
    assert changed['end_uses'] == pytest.approx(r['end_uses'])


def test_dhw_factor_changes_only_dhw_electricity_and_environment_not_heating():
    cfg, services, thermal = configured()
    base = penb_systems.calculate(thermal, services, cfg)
    cfg.hot_water.generator.seasonal_heat_pump = seasonal(3., 4.)
    changed = penb_systems.calculate(thermal, services, cfg)
    assert changed['carrier_end_uses_kwh']['electricity']['heating'] == base['carrier_end_uses_kwh']['electricity']['heating']
    assert changed['carrier_end_uses_kwh']['electricity']['dhw'] == pytest.approx(8760 / 4)
    assert base['carriers']['electricity'] - changed['carriers']['electricity'] == pytest.approx(2190)
    assert changed['carriers']['ambient'] - base['carriers']['ambient'] == pytest.approx(2190)
    assert changed['annual_delivered_kwh'] == pytest.approx(base['annual_delivered_kwh'])


def test_explicit_seasonal_path_preserves_legacy_scalar_results_for_equivalent_inputs():
    cfg, services, thermal = configured()
    seasonal_result = penb_systems.calculate(thermal, services, cfg)
    cfg.heating.seasonal_heat_pump = None
    cfg.heating.performance = 3
    cfg.hot_water.generator.seasonal_heat_pump = None
    cfg.hot_water.generator.performance = 2
    cfg = Assessment.model_validate(cfg.model_dump(mode='json'))
    legacy_result = penb_systems.calculate(thermal, services, cfg)
    assert legacy_result['carriers'] == pytest.approx(seasonal_result['carriers'])
    assert legacy_result['end_uses'] == pytest.approx(seasonal_result['end_uses'])
    assert legacy_result['auxiliary_by_end_use_kwh'] == pytest.approx(seasonal_result['auxiliary_by_end_use_kwh'])
    assert legacy_result['hourly'] == seasonal_result['hourly']


def test_heating_source_dispatch_uses_seasonal_profile_and_external_source_aux_once():
    cfg, services, thermal = configured()
    cfg.heating.seasonal_heat_pump = None
    source = HeatingSource(id='seasonal-hp', source_basis=BASIS, dedicated_to_heating=True,
        kind='heat_pump', carrier='electricity', performance=None,
        performance_basis='seasonal_operating_factor', available_power_kw=10,
        auxiliary_active_w=20, auxiliary_operation='continuous_modulation_when_supplying',
        seasonal_heat_pump=seasonal())
    cfg.heating_supply = HeatingSupply(dispatch='priority', source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only', sources=[source])
    cfg = Assessment.model_validate(cfg.model_dump(mode='json'))
    r = penb_systems.calculate(thermal, services, cfg)
    h_output = 1 / (.9 * .8)
    assert r['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(8760 * (h_output / 3 + .02 + .1))
    assert r['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(8760 * .12)
    assert r['carrier_end_uses_kwh']['ambient']['heating'] == pytest.approx(8760 * h_output * (1 - 1 / 3))
    detail = r['heating_source_dispatch']['sources'][0]['equipment_calculation']
    assert detail['seasonal_operating_factor'] == 3
    assert not detail['hourly_dynamic_cop_calculated']
    assert r['maximum_carrier_use_balance_error_kwh'] < 1e-8
    ref = penb_systems.calculate(thermal, services, cfg, reference=True)
    assert ref['carriers']['gas'] == pytest.approx(8760 * (1 / (.92 * .90 * .88) + 1 / .88))
    assert ref['carriers']['ambient'] == 0


def test_seasonal_heating_source_still_respects_capacity_and_declared_backup():
    cfg, services, thermal = configured()
    cfg.heating.seasonal_heat_pump = None
    cfg.heating.distribution_efficiency = cfg.heating.emission_efficiency = 1
    hp = HeatingSource(id='hp', source_basis=BASIS, dedicated_to_heating=True,
        kind='heat_pump', carrier='electricity', performance=None,
        performance_basis='seasonal_operating_factor', available_power_kw=.5,
        auxiliary_active_w=0, auxiliary_operation='continuous_modulation_when_supplying',
        seasonal_heat_pump=seasonal())
    backup = HeatingSource(id='backup', source_basis=BASIS, dedicated_to_heating=True,
        kind='resistance', carrier='electricity', performance=1,
        performance_basis='delivered_heat_ratio', available_power_kw=1,
        auxiliary_active_w=0, auxiliary_operation='continuous_modulation_when_supplying')
    cfg.heating_supply = HeatingSupply(dispatch='priority', source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only', sources=[hp, backup])
    r = penb_systems.calculate(thermal, services, cfg)
    assert r['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(8760 * (.5 / 3 + .5 + .1))
    assert r['carrier_end_uses_kwh']['ambient']['heating'] == pytest.approx(8760 * .5 * (1 - 1 / 3))
    cfg.heating_supply.sources = [hp]
    with pytest.raises(ValueError, match='nepokryjí'):
        penb_systems.calculate(thermal, services, cfg)


@pytest.mark.parametrize('service', ['heating', 'dhw'])
def test_absent_service_factor_fails_without_cross_service_fallback(service):
    cfg, services, thermal = configured()
    incomplete = SeasonalHeatPump(method=METHOD, heating=None if service == 'heating' else factor(),
                                  dhw=None if service == 'dhw' else factor(2.))
    if service == 'heating':
        cfg.heating.seasonal_heat_pump = incomplete
    else:
        cfg.hot_water.generator.seasonal_heat_pump = incomplete
    with pytest.raises(ValueError):
        cfg = Assessment.model_validate(cfg.model_dump(mode='json'))
        penb_systems.calculate(thermal, services, cfg)
