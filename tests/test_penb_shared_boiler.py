"""Independent device-time and thermodynamic ledgers, not old draft targets."""
import numpy as np
import pytest
from backend import penb_shared_supply as shared,penb_boiler,penb_systems
from test_penb_boiler import equipment,BASIS
from test_penb_assessment import service_fixture


def configuration():
    temperatures=dict(source_basis=BASIS,mean_water_c=60,return_water_c=50,ambient_c=20)
    return shared.Supply(method='declared_performance_shared_time_budget',source_basis=BASIS,
        service_priority='dhw_first',sources=[dict(id='common',kind='boiler',carrier='gas',source_basis=BASIS,
        performance_basis='gross_calorific_value',heating_performance=1,dhw_performance=1,
        heating_available_kw=10,dhw_available_kw=10,available_hours=1,
        auxiliary_active_w=0,auxiliary_standby_w=0,standby_heating_fraction=.6,
        boiler=dict(equipment=equipment(),heating=temperatures,dhw=temperatures,standby=temperatures,recoverable_zone_id='z'))])


def test_shared_boiler_spends_one_device_hour_and_counts_standby_once():
    c=configuration();r=shared.evaluate([2.],[1.],c)
    # .2 h heating, .1 h DHW, .7 h standby. At full load loss=7/3 kW;
    # idle loss=37/300 kW; auxiliary .1 kW active and .01 idle.
    idle_fuel=37/300-.005
    full_fuel=10+7/3-.05
    h_fuel=.2*full_fuel+.7*.6*idle_fuel
    w_fuel=.1*full_fuel+.7*.4*idle_fuel
    assert r['heating']['generator_input']==pytest.approx([h_fuel/1.11])
    assert r['dhw']['generator_input']==pytest.approx([w_fuel/1.11])
    assert r['heating']['auxiliary']+r['dhw']['auxiliary']==pytest.approx([.037])
    # Full-load service intervals and idle are physically different from a
    # boiler modulating at mean beta=.3 on its separate three-point curve.
    assert r['heating']['generator_input']+r['dhw']['generator_input']==pytest.approx([(.3*full_fuel+.7*idle_fuel)/1.11])
    assert r['heating']['recoverable']['z']+r['dhw']['recoverable']['z']==pytest.approx([37/300*.8*.5+.037*.4])
    assert r['audit']['sources'][0]['maximum_hourly_runtime']==pytest.approx(.3)
    assert r['audit']['maximum_allocation_error_kwh']<1e-12
    assert not r['audit']['equipment_performance_is_declared']


def test_all_idle_and_off_do_not_create_second_standby_or_fuel():
    cfg=configuration();r=shared.evaluate([0],[0],cfg)
    assert r['heating']['generator_input']+r['dhw']['generator_input']==pytest.approx([(37/300-.005)/1.11])
    assert r['heating']['auxiliary']+r['dhw']['auxiliary']==pytest.approx([.01])
    cfg.sources[0].available_hours=0
    off=shared.evaluate([0],[0],cfg)
    assert off['heating']['generator_input']+off['dhw']['generator_input']==pytest.approx([0])


@pytest.mark.parametrize('change',[dict(heating_performance=.9),dict(auxiliary_active_w=10),dict(heating_available_kw=11)])
def test_shared_boiler_rejects_double_factors_and_excess_capacity(change):
    cfg=configuration().model_dump(mode='json');cfg['sources'][0].update(change)
    with pytest.raises(ValueError):shared.Supply.model_validate(cfg)


def test_service_temperature_affects_only_its_physical_operation():
    cfg=configuration();cfg.sources[0].boiler.equipment.full_correction_fraction_per_k=.001
    base=shared.evaluate([2],[1],cfg)
    cfg.sources[0].boiler.dhw.mean_water_c=80
    changed=shared.evaluate([2],[1],cfg)
    assert changed['dhw']['generator_input'][0]>base['dhw']['generator_input'][0]
    assert changed['heating']['generator_input']==pytest.approx(base['heating']['generator_input'])


def test_annual_shared_boiler_room_recovery_contains_both_services():
    cfg,services,thermal=service_fixture()
    cfg.heating.performance=1;cfg.heating.auxiliary_active_w=0
    cfg.hot_water.enabled=True;cfg.hot_water.storage_l=0;cfg.hot_water.pipe_length_m=0
    cfg.hot_water.hot_c=60;cfg.hot_water.cold_c=10
    cfg.hot_water.generator.performance=1;cfg.hot_water.generator.auxiliary_active_w=0
    services['zones']['z']['dhw_l']=[3600/(4.18*50)]*8760
    cfg.shared_heating_dhw_supply=configuration()
    r=penb_systems.calculate(thermal,services,cfg)
    component=shared.evaluate(np.ones(8760),np.ones(8760),cfg.shared_heating_dhw_supply)
    h,w=component['heating'],component['dhw']
    assert r['carriers']['gas']==pytest.approx(float((h['generator_input']+w['generator_input']).sum()))
    assert np.array(r['recoverable_zone_kwh']['z'])==pytest.approx(h['recoverable']['z']+w['recoverable']['z'])
    assert r['maximum_carrier_use_balance_error_kwh']<1e-8
    assert r['shared_heating_dhw_dispatch']['detailed_boiler_sources']==['common']
