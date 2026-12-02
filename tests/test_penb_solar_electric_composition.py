"""Independent electric/thermal producer books, not whole-building acceptance.

An authored complete8760 thermal service port isolates the electric carrier
composer; the actual unchanged collector/store is separately exercised on
its full8760 cycle. No annual thermal solver or vendor target is used.
"""
from copy import deepcopy
import numpy as np
import pytest
from backend import penb_solar_thermal_services as services,penb_solar_thermal_main as main
from backend import penb_pv_accounting,penb_systems,penb_solar_thermal_hourly
from backend.penb_assessment_models import Generator,HotWater,Photovoltaic
from backend.penb_normative import CZ_NREN
from test_penb_assessment import service_fixture
from test_penb_solar_thermal_hourly import spec
from test_penb_pv15316_integration import selected_pv,BASIS
from test_penb_battery_book import spec as battery_spec


def prepared(battery=False):
    cfg,s,t=service_fixture()
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.8,
        distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.)
    cfg.hot_water=HotWater(enabled=True,hot_c=55.,cold_c=10.,storage_l=0.,pipe_length_m=0.,
        generator=Generator(kind='boiler',carrier='gas',performance=.5,
            distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.))
    s['zones']['z']['dhw_l']=[3600/(4.18*45)]*8760
    s['zones']['z']['lighting_kwh']=[.25]*8760
    s['pv_irradiation_w_m2']=[1000.,0.]*4380
    cfg.pv=selected_pv()
    cfg.pv.accounting_evidence=penb_pv_accounting.AccountingEvidence(method=penb_pv_accounting.METHOD,
        source_basis=BASIS,production_location='on_assessed_building',producer_allocation='only_assessed_building')
    if battery:cfg.pv.battery_subsystem=battery_spec()
    # Normal validation, not post-validation mutation of incompatible inputs.
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    return cfg,s,t


def fixed_thermal_port(ctx,configuration,thermal,meta,heat,water,dhw,*,detailed_water=None,fitout=None):
    # H1 -> solar.4 -> gas.6/.8=.75;
    # W1 -> solar.6 -> gas.4/.5=.8;
    # collector electricity.02H+.03W, lighting.25 =.30kWh.
    assert heat==pytest.approx(np.ones((1,8760)))
    assert water==pytest.approx(np.ones((1,8760)))
    h=np.full(8760,.4);w=np.full(8760,.6)
    return dict(heating=h,dhw=w,heating_by_zone=np.array([h]),dhw_by_zone=np.array([w]),residual_heating_by_zone=heat-h,
        residual_dhw_by_zone=dhw-w,pump_heating=np.full(8760,.02),pump_dhw=np.full(8760,.03),
        audit=dict(hourly=[dict(heating_kwh=.4,dhw_kwh=.6,pump_kwh=.05,controller_kwh=0.)for _ in range(8760)],
            SYNTHETIC_PORT_WITNESS=True,real_collector_or_normative_acceptance_claimed=False))


@pytest.mark.parametrize('battery',[False,True])
def test_two_forms_of_solar_energy_are_never_erased_or_double_counted(battery,monkeypatch):
    cfg,s,t=prepared(battery);main.validate(cfg,spec())
    monkeypatch.setattr(main,'service_ports',fixed_thermal_port)
    before=deepcopy(s)
    out=services.calculate(t,s,cfg,solar_context={'system':spec()})
    own=out['carrier_end_uses_kwh']['onsite_solar_thermal']
    assert own['heating']==pytest.approx(.4*8760)
    assert own['dhw']==pytest.approx(.6*8760)
    assert sum(own.values())==pytest.approx(8760.)
    assert out['carriers']['gas']==pytest.approx(1.55*8760)
    assert out['zones']['z']['heating_generator_input_kwh']==pytest.approx(.75*8760)
    assert out['zones']['z']['heating_kwh']==pytest.approx((.75+.4)*8760)
    assert out['auxiliary_by_end_use_kwh']==pytest.approx(dict(heating=.02*8760,dhw=.03*8760))
    assert all(v==0. for v in out['primary_carrier_end_uses_kwh']['onsite_solar_thermal'].values())
    assert out['maximum_carrier_use_balance_error_kwh']<1e-9
    assert CZ_NREN['onsite_solar_thermal']==0. and s==before
    if battery:
        book=out['photovoltaic_battery_subsystem']['calculation']
        assert book['allocated_carrier_end_uses_kwh']['onsite_solar_thermal']['dhw']==pytest.approx([.6]*8760)
        assert out['annual_delivered_kwh']==pytest.approx(2.85*8760+book['annual_battery_loss_kwh'])
        assert out['annual_nonrenewable_primary_kwh']==pytest.approx(1.55*8760)
        assert book['annual_battery_loss_kwh']>0
    else:
        book=out['photovoltaic_accounting']['calculation']
        assert book['annual']['delivered_kwh']==pytest.approx(2.85*8760)
        assert out['annual_delivered_kwh']==pytest.approx(2.85*8760)
        assert out['annual_nonrenewable_primary_kwh']==pytest.approx((1.55+.15*2.1)*8760)
    assert out['annual_delivered_kwh']==pytest.approx(book['annual']['delivered_kwh'])
    assert out['annual_nonrenewable_primary_kwh']==pytest.approx(book['annual']['nonrenewable_primary_kwh'])


def test_producer_heat_cannot_be_forged_as_a_generic_input_carrier():
    with pytest.raises(ValueError):Generator(kind='district',carrier='onsite_solar_thermal',performance=1.)
    with pytest.raises(ValueError):
        penb_pv_accounting.Request(method=penb_pv_accounting.METHOD,source_basis=BASIS,
            epb_electricity_kwh={'lighting':[1.]},non_epb_electricity_kwh=[0.],pv_net_production_kwh=[1.],
            other_carriers_kwh={'onsite_solar':{'dhw':[1.]}})


def test_public_grid_export_uses_only_pv_surplus_after_solar_pump(monkeypatch):
    from test_penb_pv_export_project import evidence

    cfg,s,t=prepared()
    cfg.pv.accounting_evidence=None
    cfg.pv.grid_export_evidence=evidence()
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    main.validate(cfg,spec())
    monkeypatch.setattr(main,'service_ports',fixed_thermal_port)
    out=services.calculate(t,s,cfg,solar_context={'system':spec()})
    physical=out['photovoltaic_accounting']['input']
    book=out['photovoltaic_grid_export']['calculation']
    assert physical['epb_electricity_kwh']['heating']==pytest.approx([.02]*8760)
    assert physical['epb_electricity_kwh']['dhw']==pytest.approx([.03]*8760)
    assert physical['epb_electricity_kwh']['lighting']==pytest.approx([.25]*8760)
    assert physical['other_carriers_kwh']['onsite_solar_thermal']['dhw']==pytest.approx([.6]*8760)
    expected=np.maximum(0.,np.asarray(physical['pv_net_production_kwh'])-.30)
    assert expected.sum()>0.
    assert book['series']['grid_export_kwh']==pytest.approx(expected)
    assert out['export_credit_kwh']==pytest.approx(2.1*expected.sum())
    assert out['annual_nonrenewable_primary_kwh']==pytest.approx(
        out['annual_primary_before_export_kwh']-out['export_credit_kwh'])


def test_actual_8760_collector_store_cycle_reaches_the_joint_electric_book():
    cfg,s,t=prepared(True);system=spec(substeps_per_hour=1)
    system.collector.linear_loss_w_m2k=system.collector.quadratic_loss_w_m2k2=system.collector.loop_loss_w_k=0.
    ctx=dict(system=system,irradiance=[800.,0.]*4380,outdoor=[10.]*8760,
        source=dict(SYNTHETIC_CLIMATE=True,not_actual_building_or_normative_climate=True))
    out=services.calculate(t,s,cfg,solar_context=ctx);plant=out['solar_thermal'];a=plant['annual']
    assert len(plant['hourly'])==8760 and plant['periodic_temperature_error_k']<1e-8
    assert a['accepted_solar_kwh']==pytest.approx(a['heating_kwh']+a['dhw_kwh']+a['store_loss_kwh'],abs=1e-6)
    assert out['carriers']['onsite_solar_thermal']==pytest.approx(a['heating_kwh']+a['dhw_kwh'],abs=1e-7)
    assert sum(out['auxiliary_by_end_use_kwh'].values())==pytest.approx(a['pump_kwh']+a['controller_kwh'],abs=1e-7)
    battery=out['photovoltaic_battery_subsystem']['calculation']
    assert out['annual_delivered_kwh']==pytest.approx(battery['annual']['delivered_kwh'],abs=1e-7)
    assert out['annual_nonrenewable_primary_kwh']==pytest.approx(battery['annual']['nonrenewable_primary_kwh'],abs=1e-7)
    assert not plant['method_normative_acceptance']


def test_old_no_solar_path_does_not_gain_an_extra_zero_carrier():
    cfg,s,t=prepared(False);out=penb_systems.calculate(t,s,cfg)
    assert 'onsite_solar_thermal'not in out['carriers']
