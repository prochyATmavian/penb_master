import pytest
from backend import penb_renewable_dispatch as hub
from test_penb_renewable_dispatch import producer, request, battery


def test_hybrid_surplus_converter_has_separate_losses_without_losing_resources():
    # 10 AC in, 1 direct load, .5 stored via .8*.5 conversion.
    # 7.75 AC remains: .8*.75 converter passes 4.65, dissipates 3.1.
    p = producer('chp','chp',[10.],electricity_resource_factor=.7,
        battery=battery(capacity_kwh=.5, charge_kw=100., discharge_kw=100.,
            charge_efficiency=.5, discharge_efficiency=1., ac_dc_efficiency=.8,
            dc_ac_efficiency=.75, surplus_path='through_AC_DC_and_DC_AC'))
    row = hub.calculate(request([p]))['hourly'][0]['producers']['chp']
    assert row['battery_charge_input_kwh'] == pytest.approx(1.25)
    assert row['storage_end_kwh'] == pytest.approx(.5)
    assert row['export_kwh'] == pytest.approx(7.75*.8*.75)
    assert row['conversion_loss_kwh'] == pytest.approx(7.75*(1-.8*.75))
    assert row['export_resource_kwh'] == pytest.approx(7.75*.7)


def test_opening_sample_is_an_explicit_boundary_then_next_interval_can_charge():
    p = producer(values=[4.,4.,0.], battery=battery(capacity_kwh=5.,
        charge_efficiency=1., discharge_efficiency=1., ac_dc_efficiency=1.,
        dc_ac_efficiency=1., first_sample='opening_state_only'))
    r = hub.calculate(request([p],electrical_loads_kwh={'lighting':[1.,1.,2.]}))
    a,b,c=[h['producers']['pv']for h in r['hourly']]
    assert a['storage_end_kwh'] == 0.
    assert a['export_kwh'] == 3.
    assert b['storage_end_kwh'] == 3.
    assert c['battery_discharge_output_kwh'] == 2.
    assert c['storage_end_kwh'] == 1.


def test_periodic_boundary_cannot_silently_skip_an_interval():
    with pytest.raises(ValueError,match='Periodická'):
        battery_raw=battery(boundary='periodic',initial_kwh=None,
            initial_resource_factor=None,first_sample='opening_state_only')
        hub.calculate(request([producer(battery=battery_raw)]))


def test_dc_source_cannot_receive_a_second_ac_dc_conversion():
    p=producer(electricity_boundary='DC_before_inverter',battery=battery(
        surplus_path='through_AC_DC_and_DC_AC'))
    with pytest.raises(ValueError,match='AC/DC/AC'):
        hub.calculate(request([p]))


def test_explicit_converter_controls_reach_current_M6_without_modifying_services():
    from copy import deepcopy
    from test_penb_renewable_project import configured
    from backend import penb_systems, penb_renewable_project as project
    cfg, compiled, cases = configured()
    p = cfg.renewable_hub.producers[0]
    p.battery = hub.Battery.model_validate(battery(capacity_kwh=.01,
        first_sample='opening_state_only', surplus_path='through_AC_DC_and_DC_AC'))
    services = compiled['services']
    before = deepcopy(services)
    out = penb_systems.calculate(cases['actual']['thermal'], services, cfg)
    physical = out['renewable_dispatch']['physical']
    first = physical['hourly'][0]['producers']['pv']
    assert first['battery_charge_input_kwh'] == 0.
    assert first['export_kwh'] > 0.
    assert first['conversion_loss_kwh'] > 0.
    assert out['export_credit_kwh'] == pytest.approx(2.1*physical['grid_export_kwh'])
    assert services == before
    assert project.validate_output(out)


def test_complete_discharge_cannot_turn_roundoff_into_negative_next_hour_production():
    opening=.0108989101089891
    assert opening-(opening*.95)/.95<0  # binary cancellation in the old code
    p=producer(values=[0.,0.],battery=battery(initial_kwh=opening,
        initial_resource_factor=.7,discharge_efficiency=.95,dc_ac_efficiency=1.))
    result=hub.calculate(request([p]))
    a,b=[h['producers']['pv']for h in result['hourly']]
    assert a['battery_discharge_output_kwh']==pytest.approx(opening*.95)
    assert a['storage_end_kwh']==0.
    assert b['battery_discharge_output_kwh']==0.
    assert b['storage_end_kwh']==0.
    assert all(v>=0 for h in result['hourly']for v in h['producers']['pv']['battery_electricity_by_service_kwh'].values())


def test_PENB_only_dispatch_keeps_profile_heat_but_does_not_invent_equipment_electricity():
    from copy import deepcopy
    from test_penb_renewable_project import configured
    from backend import penb_systems,penb_renewable_project as project
    cfg,compiled,cases=configured()
    services=deepcopy(compiled['services'])
    services['other_electricity_kwh']=[1.]*8760
    original=deepcopy(services)
    cfg.renewable_hub.electricity_dispatch_boundary='PENB_assessed_services_only'
    out=penb_systems.calculate(cases['actual']['thermal'],services,cfg)
    request=out['renewable_dispatch']['input']
    assert request['non_epb_load_kwh']==[0.]*8760
    assert services==original
    assert out['renewable_dispatch']['non_EPB_electrical_demand_in_dispatch']is False
    assert project.validate_output(out)


def test_selected_export_benefit_waiver_is_one_shared_budget_and_does_not_clip_grid_flow():
    from copy import deepcopy
    from backend import penb_renewable_project as project
    vec=lambda x:[float(x)]+[0.]*8759
    sources=[producer('PV1',values=vec(20.)),producer('PV2',values=vec(20.))]
    loads={u:vec(1. if u=='lighting'else 0.)for u in hub.USES}
    raw=request(sources,electrical_loads_kwh=loads,non_epb_load_kwh=vec(0.),grid_export_benefit=True)
    selected=hub.Request.model_validate(raw);physical=hub.calculate(selected)
    base=dict(renewable_source_ports=dict(before_PV_carrier_end_uses_kwh={
        'electricity':loads,'gas':{u:vec(3. if u=='heating'else 0.)for u in hub.USES}}),
        hourly=[dict(hour_of_year=i+1)for i in range(8760)])
    saved=deepcopy(physical)
    limited=project._post(base,selected,physical,export_benefit_limit='declared_double_gross_step_demand')
    full=project._post(base,selected,physical)
    # 3 gas +1 gross assessed electricity -> optional shared credit budget8.
    # The first producer serves1, exports19; second exports20. Physical39
    # stays39, while the voluntarily claimed benefit is8*2.1, only once.
    book=limited['renewable_dispatch']
    assert physical==saved
    assert physical['grid_export_kwh']==39.
    assert book['credited_export_by_producer_kwh']['PV1'][0]==8.
    assert book['credited_export_by_producer_kwh']['PV2'][0]==0.
    assert limited['export_credit_kwh']==pytest.approx(16.8)
    assert full['export_credit_kwh']==pytest.approx(39.*2.1)
    assert limited['annual_delivered_kwh']==full['annual_delivered_kwh']
    assert project.validate_output(limited)
