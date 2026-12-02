"""Analytical current-MethodA witnesses, not a claimed whole-PENB acceptance."""
import copy
import numpy as np
import pytest
from backend import penb_stratified_store15316 as tank


def basis():
    return dict(title='Independent authored water-store witness',edition='2026-11-02',
        locator='Synthetic physical dimensions and control; not an installed product or national default',sha256='a'*64)


def heater(sid='grid',layer=1,kw=10,heating=True,dhw=True):
    return dict(physical_source_id=sid,source_basis=basis(),control_basis=basis(),layer=layer,
        thermal_power_kw=kw,on_c=55,off_c=60,serves_heating=heating,serves_dhw=dhw,connection='direct')


def layout(heaters=None,layers=2):
    return tank.Layout.model_validate(dict(method=tank.METHOD,source_basis=basis(),control_basis=basis(),
        store=dict(physical_store_id='one tank',source_basis=basis(),method_selection_basis=basis(),
            connection_basis=basis(),recoverable_basis=basis(),density_kg_m3=1000,
            specific_heat_wh_kg_k=1.16,layers_bottom_to_top=[dict(volume_l=100,loss_w_k=0,
                connection_factor=1,additional_connection_loss_w_k=0) for _ in range(layers)],
            connection_method='declared_aggregate',recoverable_fraction=0,maximum_c=100),
        heaters_in_priority_order=heaters or [],withdrawal_order='DHW_circulation_then_heating',
        simultaneous_dhw='eq17_supplementary_energy_correction',cold_c=10,required_dhw_c=50,
        heating_minimum_c=30,heating_connection_layer=1,solar_connection_layer=1))


def one(s,t,**kw):
    defaults=dict(dt=1,dhw=0,heating=0,circulation=0,solar=0,
        available={h.physical_source_id:10 for h in s.heaters_in_priority_order},ambient=10)
    defaults.update(kw)
    return tank.step(s,t,**defaults)


def test_dhw_piston_draw_has_independent_exact_energy_and_position():
    s=layout();r=one(s,[30,60],dhw=2.32)
    assert r['drawn_volume_l']==pytest.approx(40)
    assert r['layer_temperatures_end_c']==pytest.approx([22,48])
    assert r['dhw_output_kwh']==pytest.approx(2.32)
    assert r['stored_energy_change_kwh']==pytest.approx(-2.32)
    assert abs(r['balance_residual_kwh'])<1e-12


def test_selected_heating_takeoff_can_use_only_connected_layers():
    s=layout();s.heating_connection_layer=2
    r=one(s,[40,60],heating=1)
    assert r['layer_temperatures_end_c']==pytest.approx([40,60-1/.116])
    s.heating_connection_layer=1
    r=one(s,[40,60],heating=2)
    assert r['heating_output_kwh']==pytest.approx(1.16)
    assert r['heating_shortfall_kwh']==pytest.approx(.84)
    assert r['layer_temperatures_end_c']==pytest.approx([30,60])


def test_dhw_first_then_circulation_condition_is_not_pipe_loss_double_count():
    s=layout();r=one(s,[40,60],dhw=1,circulation=.3)
    assert r['circulation_output_kwh']==0
    assert r['circulation_suppressed_during_draw_kwh']==.3
    r=one(s,[40,60],circulation=.3)
    assert r['layer_temperatures_end_c']==pytest.approx([40,60-.3/.116])
    assert r['circulation_output_kwh']==.3


def test_one_source_budget_shared_by_simultaneous_dhw_and_store_recharge():
    s=layout([heater(kw=2)]);r=one(s,[10,10],dhw=1,available={'grid':2})
    h=r['heaters'][0]
    assert r['dhw_output_kwh']==pytest.approx(1)
    assert h['simultaneous_dhw_heat_kwh']==pytest.approx(1)
    assert h['stored_input_heat_kwh']==pytest.approx(1)
    assert h['total_source_heat_kwh']==pytest.approx(2)
    assert r['stored_energy_change_kwh']==pytest.approx(1)
    assert np.dot(s.store.capacities(),r['layer_temperatures_end_c'])-2.32==pytest.approx(1)


def test_simultaneous_dhw_budget_cannot_be_promised_again_to_heating():
    s=layout([heater(kw=2)]);r=one(s,[30,30],dhw=1.5,heating=2,available={'grid':2})
    assert r['dhw_output_kwh']==pytest.approx(1.5)
    assert r['heating_output_kwh']==pytest.approx(.5)
    assert r['heater_input_kwh']==pytest.approx(2)
    assert r['heating_shortfall_kwh']==pytest.approx(1.5)
    assert r['balance_residual_kwh']==pytest.approx(0,abs=1e-12)


def test_source_priority_and_mix_after_each_input_changes_next_actual_need():
    s=layout([heater('first',1,100),heater('second',2,100,False,True)])
    s.heating_connection_layer=1
    r=one(s,[10,10],available={'first':20,'second':20})
    assert r['heater_input_kwh']==pytest.approx(11.6)
    assert r['heaters'][0]['total_source_heat_kwh']==pytest.approx(11.6)
    assert r['heaters'][1]['total_source_heat_kwh']==0
    assert r['layer_temperatures_end_c']==pytest.approx([60,60])
    # Solar enters before either backup; it must prevent redundant charging.
    r=one(s,[10,10],solar=11.6,available={'first':20,'second':20})
    assert r['heater_input_kwh']==0


def test_heater_heat_exchanger_uses_accepted_stored_heat_and_equations43_45():
    raw=layout([heater(kw=1)]).model_dump(mode='json')
    raw['heaters_in_priority_order'][0].update(connection='heat_exchanger',heat_exchanger_w_k=500,mass_flow_kg_s=.1)
    s=tank.Layout.model_validate(raw);r=one(s,[30,30]);h=r['heaters'][0]
    assert h['stored_input_heat_kwh']==pytest.approx(1)
    t=r['layer_temperatures_end_c'][0]
    assert h['source_mean_fluid_c']==pytest.approx(t+2)
    assert h['source_return_fluid_c']==pytest.approx(max(t,t+2-1/(3.6*.1*1.16)))


def test_signed_indoor_exchange_is_not_solar_or_electricity():
    s=layout();s.store.recoverable_fraction=.8
    for x in s.store.layers_bottom_to_top:x.loss_w_k=1
    r=one(s,[10,10],ambient=20)
    assert r['signed_loss_kwh']==pytest.approx(-.02)
    assert r['ambient_heat_gain_kwh']==pytest.approx(.02)
    assert r['solar_input_kwh']==r['heater_input_kwh']==0
    assert r['recoverable_to_room_kwh']==pytest.approx(-.016)


def test_additional_connection_losses_only_in_no_draw_no_circulation_step():
    s=layout();s.store.connection_method='detailed_no_draw_no_circulation'
    for x in s.store.layers_bottom_to_top:x.additional_connection_loss_w_k=1
    assert one(s,[60,60])['signed_loss_kwh']==pytest.approx(.1)
    assert one(s,[60,60],dhw=.1)['signed_loss_kwh']==0
    assert one(s,[60,60],circulation=.1)['signed_loss_kwh']==0


def test_full_turnover_requires_finer_actual_step_not_clipping():
    with pytest.raises(tank.FinerStepRequired,match='6.2'):
        one(layout(),[60,60],dhw=11.6)


def test_external_solar_input_must_already_respect_tank_temperature_cutout():
    with pytest.raises(tank.FinerStepRequired,match='zdrojů'):
        one(layout(),[99,99],solar=1)


def request(periodic=False):
    s=layout([heater(kw=2)]).model_dump(mode='json')
    return dict(method=tank.METHOD,layout=s,interval_basis=basis(),availability_basis=basis(),boundary_basis=basis(),
        time_step_hours=1,required_dhw_heat_kwh=[.5]*24,required_heating_heat_kwh=[.2]*24,
        circulation_no_draw_heat_kwh=[0]*24,solar_heat_kwh=[0]*24,
        available_source_heat_kwh={'grid':[2]*24},ambient_c=[10]*24,
        state_boundary='periodic_temperatures' if periodic else 'prescribed_initial_temperatures',
        initial_layer_temperatures_c=None if periodic else [60,60])


def test_prescribed_stock_not_claimed_to_be_annual_renewable_energy():
    r=tank.calculate(request())
    assert r['single_physical_store']
    assert not r['source_energy_origin_inferred']
    assert not r['can_issue']
    a=r['totals']
    assert a['heater_input_kwh']-a['dhw_output_kwh']-a['heating_output_kwh']==pytest.approx(a['stored_energy_change_kwh'],abs=1e-10)


def test_periodic_single_budget_annual_heat_book_without_opening_stock():
    r=tank.calculate(request(True));a=r['totals']
    assert r['periodic_temperature_residual_k']<1e-8
    assert a['heater_input_kwh']==pytest.approx(a['dhw_output_kwh']+a['heating_output_kwh'],abs=1e-8)
    assert r['source_heat_totals_kwh']['grid']==pytest.approx(a['heater_input_kwh'])


@pytest.mark.parametrize('mutate',[
    lambda r:r['layout']['heaters_in_priority_order'].append(copy.deepcopy(r['layout']['heaters_in_priority_order'][0])),
    lambda r:r['available_source_heat_kwh'].update(unknown=[1]*24),
    lambda r:r['layout']['heaters_in_priority_order'][0].update(layer=2),
    lambda r:r['layout']['heaters_in_priority_order'][0].update(connection='heat_exchanger'),
    lambda r:r['layout']['store']['layers_bottom_to_top'][0].update(additional_connection_loss_w_k=1),
    lambda r:r.update(ambient_c=[10]*23),
])
def test_invalid_physical_budgets_and_connections_rejected(mutate):
    r=request();mutate(r)
    with pytest.raises(ValueError):tank.Request.model_validate(r)


def test_source_conversion_uses_committed_heat_once_for_shared_heating_and_water():
    s = layout([heater(sid='boiler', kw=2)])
    conversion = dict(source_basis=basis(), carrier='gas', efficiency_to_store_ports=.8,
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        external_active_auxiliary_w=40., runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')
    body = dict(method=tank.METHOD, layout=s, interval_basis=basis(), availability_basis=basis(),
        boundary_basis=basis(), time_step_hours=1., required_dhw_heat_kwh=[1.5],
        required_heating_heat_kwh=[2.], circulation_no_draw_heat_kwh=[0.], solar_heat_kwh=[0.],
        available_source_heat_kwh={'boiler': [2.]}, ambient_c=[20.],
        state_boundary='prescribed_initial_temperatures', initial_layer_temperatures_c=[30.,30.],
        source_conversions={'boiler': conversion})
    result = tank.calculate(body)
    heater_row = result['hourly'][0]['heaters'][0]
    assert heater_row['simultaneous_dhw_heat_kwh'] == pytest.approx(1.5)
    assert heater_row['stored_input_heat_kwh'] == pytest.approx(.5)
    book = result['source_carrier_accounting']['boiler']
    assert book['carrier_input_kwh'] == pytest.approx(2.5)
    assert book['auxiliary_electricity_kwh'] == pytest.approx(.04)
    assert book['intervals'][0]['active_runtime_h'] == pytest.approx(1.)
    with pytest.raises(ValueError, match='fyzické zdroje zásobníku'):
        tank.calculate(dict(body, source_conversions={'other': conversion}))
