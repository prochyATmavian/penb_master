"""Independent clock-budget examples and carrier/service integration."""
import pytest
from backend import penb_shared_supply as shared,penb_systems
from test_epb_building import BASIS
from test_penb_assessment import service_fixture


def test_joint_heat_pump_map_respects_interpolation_and_hourly_priority():
    from types import SimpleNamespace

    import numpy as np

    from backend.penb_joint_heat_pump_map import dispatch

    # Electrical input is affine inside the documented triangle. At
    # Q_H=.4, Q_W=.5, it is smallest if the pump uses the entire hour.
    settings = [dict(heating_output_kw=h,dhw_output_kw=w,electricity_kw=.15*h+.35*w-.04)
        for h,w in ((.2,.2),(.8,.2),(.2,.8))]
    points = [shared.ModulatingJointPoint(source_inlet_c=0.,heating_outlet_c=35.,dhw_outlet_c=55.,
        powered=hour!=3,settings=settings) for hour in range(5)]
    pump = SimpleNamespace(joint_points=points,interpolation_cells=[(0,1,2)],
        joint_priority=['dhw_first','heating_first','dhw_first','dhw_first','dhw_first'])
    needs = {'heating': np.array([.4,.85,.75,.4,0.]), 'dhw': np.array([.5,.7,.75,.5,.5])}
    budget = np.array([1.,.75,1.,1.,1.])
    hours,outputs,electricity = dispatch(pump,needs,budget)
    assert hours == pytest.approx([1.,.75,1.,0.,0.])
    assert outputs['heating'] == pytest.approx([.4,.6,.25,0.,0.])
    assert outputs['dhw'] == pytest.approx([.5,.15,.75,0.,0.])
    assert electricity == pytest.approx([.195,.1125,.26,0.,0.])

    pump.interpolation_cells = []
    discrete_hours,discrete,discrete_electricity = dispatch(pump,needs,budget)
    assert discrete_hours[0] == pytest.approx(.625)
    assert discrete['heating'][0] == pytest.approx(.125)
    assert discrete['dhw'][0] == pytest.approx(.5)
    assert discrete_electricity[0] == pytest.approx(.16875)


def source(**changes):
    return dict(id='common',kind='heat_pump',carrier='electricity',source_basis=BASIS,
        performance_basis='cop',heating_performance=4,dhw_performance=2,
        heating_available_kw=8,dhw_available_kw=4,available_hours=1,
        auxiliary_active_w=100,auxiliary_standby_w=10,standby_heating_fraction=.5,**changes)


def configuration(**changes):
    return shared.Supply(method='declared_performance_shared_time_budget',source_basis=BASIS,
        service_priority='dhw_first',sources=[source(**changes)])


def test_two_services_use_the_same_hour_once_and_separate_cops():
    # 4 kWh H takes .5 h at 8 kW; 2 kWh W takes .5 h at 4 kW.
    r=shared.evaluate([4],[2],configuration())
    assert r['heating']['generator_input']==pytest.approx([1])
    assert r['dhw']['generator_input']==pytest.approx([1])
    assert r['heating']['ambient']==pytest.approx([3])
    assert r['dhw']['ambient']==pytest.approx([1])
    assert r['heating']['auxiliary']==pytest.approx([.05])
    assert r['dhw']['auxiliary']==pytest.approx([.05])
    assert r['audit']['sources'][0]['maximum_hourly_runtime']==1
    with pytest.raises(ValueError,match='nemohou současně'):
        shared.evaluate([8],[4],configuration())  # individually feasible, jointly impossible


def test_priority_cascade_and_standby_have_no_double_accounting():
    cfg=configuration();extra=source();extra['id']='backup';extra.update(kind='resistance',
        heating_performance=1,dhw_performance=1,performance_basis='delivered_heat_ratio',
        heating_available_kw=4,dhw_available_kw=4,auxiliary_active_w=0,auxiliary_standby_w=0)
    cfg.sources.append(shared.Source.model_validate(extra))
    r=shared.evaluate([8,0],[2,0],cfg)
    assert r['heating']['generator_input']==pytest.approx([5,0])  # 4/4 HP + 4 resistance
    assert r['dhw']['generator_input']==pytest.approx([1,0])
    assert r['heating']['auxiliary'][1]+r['dhw']['auxiliary'][1]==pytest.approx(.01)
    assert r['audit']['maximum_allocation_error_kwh']<1e-10


def test_monthly_boiler_fuel_audit_rederives_calorific_conversion():
    from backend.penb_document import _monthly_shared_source_balance

    cfg = configuration()
    boiler = dict(source(), kind='boiler', carrier='gas', performance_basis='gross_calorific_value',
                  fuel_hhv_lhv_ratio=1.1, heating_performance=.9, dhw_performance=.8)
    cfg.sources[0] = shared.Source.model_validate(boiler)
    heating, dhw = [4.] * 12, [2.] * 12
    efficiencies = [.8] + [.9] * 11
    audit = shared.evaluate(heating, dhw, cfg, period_hours=[24.] * 12,
        source_monthly_efficiency={'common': {'heating': efficiencies}})['audit']
    audit['generator_output_required_kwh_by_service'] = {'heating': heating, 'dhw': dhw}
    plant = audit['sources'][0]
    plant['monthly_availability'] = {'heating_efficiency': efficiencies}
    fuel = plant['services']['heating']
    assert fuel['period_flows']['carrier_input_kwh'][0] == pytest.approx(4. / .8 / 1.1)
    assert _monthly_shared_source_balance(audit)

    fuel['fuel_basis_audit']['fuel_hhv_lhv_ratio'] = 1.2
    assert not _monthly_shared_source_balance(audit)


def test_annual_shared_plant_is_in_the_actual_carrier_and_primary_ledgers():
    cfg,services,thermal=service_fixture()
    cfg.heating.performance=1;cfg.heating.auxiliary_active_w=0
    cfg.hot_water.enabled=True;cfg.hot_water.storage_l=0;cfg.hot_water.pipe_length_m=0
    cfg.hot_water.hot_c=60;cfg.hot_water.cold_c=10
    cfg.hot_water.generator.performance=1;cfg.hot_water.generator.auxiliary_active_w=0
    services['zones']['z']['dhw_l']=[3600/(4.18*50)]*8760  # exactly 1 kWh/h W
    cfg.shared_heating_dhw_supply=configuration()
    r=penb_systems.calculate(thermal,services,cfg)
    # 1 kWh H + 1 kWh W: grid .25+.5 + pump (.125+.25)*.1
    # + standby .625*.01; ambient .75+.5; total 2.04375 kWh/h.
    assert r['carriers']['electricity']==pytest.approx(.79375*8760,abs=1e-7)
    assert r['carriers']['ambient']==pytest.approx(1.25*8760,abs=1e-7)
    assert r['annual_delivered_kwh']==pytest.approx(2.04375*8760,abs=1e-7)
    assert sum(r['auxiliary_by_end_use_kwh'].values())==pytest.approx(.04375*8760,abs=1e-7)
    assert r['shared_heating_dhw_dispatch']['shared_device_time_counted_once']
    assert r['maximum_carrier_use_balance_error_kwh']<1e-8
