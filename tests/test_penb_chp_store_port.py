"""Independent hourly CHP charge and Method A stock witnesses."""
from copy import deepcopy

import pytest

from backend import penb_chp_store_port as direct
from test_penb_chp import demand_request
from test_penb_solar_thermal_hourly import spec
from test_penb_stratified_store15316 import basis, heater, layout


def charger(*, net=False, on_c=55., off_c=60.):
    profile = demand_request(net=net).profile
    element = dict(heater(profile.device_id, layer=1, kw=4), on_c=on_c, off_c=off_c)
    store = layout([element])
    store.simultaneous_dhw = 'report_shortfall_no_concurrent_backup'
    return dict(layout=store, profile=profile,
                control='whole_hour_heat_led_deenergize_below_minimum', control_basis=basis(),
                product_to_store_boundary='generator_test_outlet_equals_direct_tank_inlet',
                product_to_store_boundary_basis=basis())


def hour(**changes):
    return dict(dict(id='1', start_layer_temperatures_c=[40., 40.],
                     available_power_kw=2., availability_basis=basis(), ambient_c=40.), **changes)


def test_charge_with_no_draw_and_use_stock_later():
    unit = charger()
    first = direct.calculate(unit, hour())
    assert first['control_mode'] == 'continuous_charge'
    assert first['CHP_charge_kwh'] == 2.
    tank = first['tank']
    assert tank['layer_temperatures_end_c'] == pytest.approx([40. + 2./.232]*2)
    assert tank['stored_energy_change_kwh'] == pytest.approx(2.)
    assert tank['heating_output_kwh'] == tank['dhw_output_kwh'] == 0.
    assert first['CHP_fuel_lhv_kwh'] == pytest.approx(4.15)
    assert first['CHP']['electric_output_kwh'] == pytest.approx(1.)
    assert first['CHP']['auxiliary_electricity_kwh'] == pytest.approx(.06)
    assert first['CHP']['net_electric_terminal_kwh'] == pytest.approx(.94)
    assert first['CHP']['recoverable_generation_loss_kwh'] == pytest.approx(.2)

    second = direct.calculate(unit, hour(id='2', available_power_kw=0.,
        start_layer_temperatures_c=tank['layer_temperatures_end_c'], heating_draw_kwh=.5))
    assert second['tank']['heating_output_kwh'] == .5
    assert second['tank']['stored_energy_change_kwh'] == pytest.approx(-.5)
    assert second['storage_stock_start_relative_to_cold_inlet_kwh'] == first['storage_stock_end_relative_to_cold_inlet_kwh']
    assert second['storage_stock_end_relative_to_cold_inlet_kwh'] == pytest.approx(
        first['storage_stock_start_relative_to_cold_inlet_kwh'] + 1.5)
    assert second['CHP_charge_kwh'] == second['CHP_fuel_lhv_kwh'] == 0.


def test_full_year_propagates_one_stock_and_reconciles_heat_fuel_and_electricity():
    shared = dict(availability_basis=basis(), ambient_c=40.)
    hours = [dict(shared, id=str(index+1), available_power_kw=0. if index % 2 else 2.,
                  heating_draw_kwh=2. if index % 2 else 0.) for index in range(8760)]
    result = direct.calculate_schedule(dict(charger=charger(), initial_layer_temperatures_c=[40., 40.],
                                             hours=hours))
    assert result['full_year']
    assert result['initial_stock_kwh'] == pytest.approx(result['final_stock_kwh'])
    assert result['storage_balance_residual_kwh'] == pytest.approx(0., abs=1e-9)
    assert result['totals']['CHP_charge_kwh'] == result['totals']['heating_output_kwh'] == 8760.
    assert result['totals']['CHP_fuel_lhv_kwh'] == pytest.approx(4380*4.15)
    assert result['totals']['net_electric_terminal_kwh'] == pytest.approx(4380*.94)


def test_direct_charge_api_reports_state_transfer_and_rejects_duplicate_hours():
    from fastapi.testclient import TestClient
    from backend.app import app

    hours = [dict(id=str(index+1), available_power_kw=2. if index == 0 else 0.,
                  heating_draw_kwh=.5 if index else 0., availability_basis=basis(),
                  ambient_c=40.) for index in range(2)]
    body = direct.Schedule.model_validate(dict(charger=charger(), initial_layer_temperatures_c=[40., 40.],
                                               hours=hours)).model_dump(mode='json')
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/penb/thermal-storage/chp-direct-charge'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['totals']['CHP_charge_kwh'] == 2. and result['totals']['heating_output_kwh'] == .5
    assert not result['full_year'] and not result['method_normative_acceptance']
    body['hours'][1]['id'] = '1'
    assert client.post(url, json=body).status_code == 422


@pytest.mark.parametrize('temps,power,off_c,mode', [
    ([40., 40.], .5, 60., 'deenergized_below_minimum'),
    ([55., 55.], 2., 58., 'deenergized_below_minimum'),
    ([60., 60.], 2., 60., 'deenergized_no_charge_request'),
    ([40., 40.], 0., 60., 'deenergized_unavailable'),
])
def test_off_states_commit_no_fuel_electricity_or_heat(temps, power, off_c, mode):
    result = direct.calculate(charger(off_c=off_c),
        hour(start_layer_temperatures_c=temps, available_power_kw=power))
    assert result['control_mode'] == mode
    assert result['tank']['layer_temperatures_end_c'] == temps
    assert result['CHP_charge_kwh'] == result['CHP_fuel_lhv_kwh'] == 0.
    for key in ('electric_output_kwh', 'auxiliary_electricity_kwh',
                'recoverable_generation_loss_kwh', 'net_electric_terminal_kwh'):
        assert result['CHP'][key] == 0.


def test_new_charge_and_prescribed_solar_are_stock_not_current_h_or_tv_delivery():
    result = direct.calculate(charger(net=True), hour(start_layer_temperatures_c=[30., 30.],
        heating_draw_kwh=1., dhw_draw_kwh=1.,
        accepted_solar_input_kwh=.5, accepted_solar_basis=basis()))
    assert result['tank']['heating_output_kwh'] == result['tank']['dhw_output_kwh'] == 0.
    assert result['tank']['heating_shortfall_kwh'] == result['tank']['dhw_shortfall_kwh'] == 1.
    assert result['tank']['stored_energy_change_kwh'] == pytest.approx(2.5)
    assert result['CHP_charge_kwh'] == 2.
    assert result['CHP']['net_electric_terminal_kwh'] == pytest.approx(.95)
    assert result['CHP']['auxiliary_electricity_kwh'] == 0.


def test_headroom_sets_the_committed_continuous_output_and_source_resources():
    result = direct.calculate(charger(on_c=53., off_c=55.),
        hour(start_layer_temperatures_c=[50., 50.]))
    heat = .232 * 5.
    electricity = heat * (2. / 4.)
    loss = .3 + heat * ((2. - .3) / 4.)
    aux = .02 + heat * ((.1 - .02) / 4.)
    assert result['CHP_charge_kwh'] == pytest.approx(heat)
    assert result['tank']['layer_temperatures_end_c'] == pytest.approx([55., 55.])
    assert result['CHP_fuel_lhv_kwh'] == pytest.approx(heat + electricity + loss)
    assert result['CHP']['net_electric_terminal_kwh'] == pytest.approx(electricity - aux)


@pytest.mark.parametrize('change,match', [
    ('wrong_device', 'shodným ID'),
    ('concurrent_dhw', 'Eq17'),
    ('power', 'překračuje'),
    ('unbound_solar', 'doložené přijaté teplo'),
    ('unbound_fuel', 'poměr a jeho doklad'),
])
def test_unsupported_or_unbound_ports_fail_before_dispatch(change, match):
    model, interval = charger(), hour()
    if change == 'wrong_device':
        model['profile'].device_id = 'unrelated'
    elif change == 'concurrent_dhw':
        model['layout'].simultaneous_dhw = 'eq17_supplementary_energy_correction'
    elif change == 'power':
        interval['available_power_kw'] = 5.
    elif change == 'unbound_solar':
        interval['accepted_solar_input_kwh'] = 1.
    else:
        model['profile'].fuel_energy_basis = 'gross_calorific_value'
    with pytest.raises(ValueError, match=match):
        direct.calculate(deepcopy(model), deepcopy(interval))


def test_hhv_is_converted_once_only_after_source_energy_balance():
    unit = charger()
    unit['profile'].fuel_energy_basis = 'gross_calorific_value'
    unit.update(fuel_hhv_lhv_ratio=1.1, fuel_hhv_lhv_basis=basis())
    result = direct.calculate(unit, hour())
    assert result['CHP']['fuel_input_kwh'] == pytest.approx(4.15)
    assert result['CHP_fuel_lhv_kwh'] == pytest.approx(4.15 / 1.1)


def joint_request(*, available_power=2., irradiation=500., opening=(30., 30.)):
    return dict(charger=charger(), hour=hour(start_layer_temperatures_c=list(opening),
                available_power_kw=available_power),
        collector=dict(product=spec().collector, solar_heat_exchanger_w_k=250.,
                       connection_basis=basis(), interpretation_basis=basis()),
        solar=dict(previous_return_c=30., incident_irradiance_w_m2=irradiation,
                   outdoor_c=12., source_basis=basis()))


def test_short_joint_interval_scales_power_and_preserves_collector_boundary():
    request = joint_request()
    request['duration_hours'] = .25
    with pytest.raises(ValueError, match='regulaci kogenerace'):
        direct.calculate_joint(request)
    request['charger']['control'] = 'whole_interval_heat_led_deenergize_below_minimum'
    result = direct.calculate_joint(request)
    assert result['CHP_charge_kwh'] == pytest.approx(.5)
    assert result['CHP_fuel_lhv_kwh'] == pytest.approx(4.15 / 4)
    assert result['CHP']['electric_output_kwh'] == pytest.approx(.25)
    collector = result['collector']
    assert collector['pump_runtime_h'] == pytest.approx(.25)
    assert collector['pump_kwh'] == pytest.approx(.005)
    assert collector['controller_kwh'] == pytest.approx(.00025)
    assert collector['collector_kwh'] - collector['loop_loss_kwh'] == pytest.approx(
        collector['accepted_solar_kwh'])


def test_split_hour_preserves_demands_and_carries_both_thermal_states():
    request = joint_request(opening=(60., 60.))
    request['charger']['control'] = 'whole_interval_heat_led_deenergize_below_minimum'
    request['hour'].update(heating_draw_kwh=1., dhw_draw_kwh=1.)
    split = dict(request=request, profile_basis=basis(), portions=[
        dict(duration_fraction=.25, heating_fraction=.5, dhw_fraction=.75),
        dict(duration_fraction=.75, heating_fraction=.5, dhw_fraction=.25)])
    result = direct.calculate_joint_split(split)
    first, second = result['subintervals']
    assert first['dhw_requested_kwh'] == .75 and second['dhw_requested_kwh'] == .25
    assert second['tank']['layer_temperatures_start_c'] == first['tank']['layer_temperatures_end_c']
    assert second['collector']['previous_return_c'] == first['collector']['return_c']
    assert result['totals']['heating_requested_kwh'] == result['totals']['dhw_requested_kwh'] == 1.
    assert result['storage_balance_residual_kwh'] == pytest.approx(0., abs=1e-9)
    split['portions'][1]['dhw_fraction'] = .5
    with pytest.raises(ValueError, match='právě celou hodinu i oba odběry'):
        direct.calculate_joint_split(split)


def test_split_resolves_affected_volume_limit_for_a_documented_tapping_profile():
    request = joint_request(opening=(60., 60.), available_power=0., irradiation=0.)
    request['charger']['control'] = 'whole_interval_heat_led_deenergize_below_minimum'
    request['charger']['layout'].heaters_in_priority_order[0].layer = 2
    request['charger']['layout'].heating_connection_layer = 2
    request['hour']['dhw_draw_kwh'] = 9.
    with pytest.raises(direct.tank.FinerStepRequired, match='6.2'):
        direct.calculate_joint(request)
    result = direct.calculate_joint_split(dict(request=request, profile_basis=basis(), portions=[
        dict(duration_fraction=.5, heating_fraction=.5, dhw_fraction=.5),
        dict(duration_fraction=.5, heating_fraction=.5, dhw_fraction=.5)]))
    assert result['totals']['dhw_output_kwh'] == pytest.approx(9.)
    assert all(row['tank']['drawn_volume_l'] < 100. for row in result['subintervals'])


def test_joint_charging_commits_once_after_closed_collector_feedback(monkeypatch):
    original = direct.penb_chp.calculate_demand
    dispatch_calls = []

    def counted(request):
        dispatch_calls.append(request.intervals[0].requested_heat_kwh)
        return original(request)

    monkeypatch.setattr(direct.penb_chp, 'calculate_demand', counted)
    request = joint_request()
    combined = direct.calculate_joint(request)
    solar_only = direct.calculate_joint(joint_request(available_power=0.))
    tank = combined['tank']
    collector = combined['collector']
    q = collector['accepted_solar_kwh']
    assert dispatch_calls == [2., 0.]
    assert 0. < q < solar_only['collector']['accepted_solar_kwh']
    assert collector['return_c'] > solar_only['collector']['return_c']
    assert combined['CHP_charge_kwh'] == 2.
    assert combined['CHP_fuel_lhv_kwh'] == pytest.approx(4.15)
    assert combined['CHP']['net_electric_terminal_kwh'] == pytest.approx(.94)
    assert tank['heating_output_kwh'] == tank['dhw_output_kwh'] == 0.
    assert tank['stored_energy_change_kwh'] == pytest.approx(2. + q)
    assert collector['collector_kwh'] - collector['loop_loss_kwh'] == pytest.approx(q, abs=1e-11)
    assert abs(tank['balance_residual_kwh']) < 1e-10
    assert collector['pump_kwh'] == pytest.approx(.02)
    assert collector['controller_kwh'] == pytest.approx(.001)

    # Independent return-temperature and collector balance from known inputs.
    bottom = 30. + (2. + q) / .232
    returned = bottom + q * (1000. / 250. - 1. / (3.6 * .12 * 1.16))
    mean = (30. + returned) / 2. + 1000. * q / (2. * .12 * 4186.)
    expected = (6. * (.8 * 500. - 3. * (mean - 12.) - .01 * (mean - 12.)**2)
                - 2. * (mean - 12.)) / 1000.
    assert collector['return_c'] == pytest.approx(returned)
    assert q == pytest.approx(expected, abs=1e-11)


def test_joint_solar_has_exactly_one_owner():
    request = joint_request()
    request['hour'].update(accepted_solar_input_kwh=1., accepted_solar_basis=basis())
    with pytest.raises(ValueError, match='předepsaným solárním vstupem'):
        direct.calculate_joint(request)


def joint_schedule(count):
    seed = joint_request()
    first = {key:value for key,value in seed['hour'].items() if key != 'start_layer_temperatures_c'}
    weather = {key:value for key,value in seed['solar'].items() if key != 'previous_return_c'}
    return dict(charger=seed['charger'], collector=seed['collector'],
        initial_layer_temperatures_c=seed['hour']['start_layer_temperatures_c'],
        initial_collector_return_c=seed['solar']['previous_return_c'],
        hours=[dict(first, id=str(index+1), available_power_kw=2. if index == 0 else 0.,
                    heating_draw_kwh=.5 if index == 1 else 0.,
                    solar=dict(weather, incident_irradiance_w_m2=500. if index < 2 else 0.))
               for index in range(count)])


def test_joint_schedule_keeps_collector_return_and_one_store_over_full_year():
    result = direct.calculate_joint_schedule(dict(joint_schedule(8760), source_stock_diagnostic=True))
    first, second = result['hourly'][:2]
    assert result['full_year'] and not result['method_normative_acceptance']
    assert first['CHP_charge_kwh'] == 2.
    assert first['collector']['accepted_solar_kwh'] > 0. and second['collector']['accepted_solar_kwh'] > 0.
    assert second['collector']['previous_return_c'] == first['collector']['return_c']
    assert second['tank']['layer_temperatures_start_c'] == first['tank']['layer_temperatures_end_c']
    assert result['totals']['heating_output_kwh'] == pytest.approx(.5)
    assert result['totals']['CHP_fuel_lhv_kwh'] == pytest.approx(4.15)
    assert result['collector_totals']['controller_kwh'] == pytest.approx(8.76)
    assert result['storage_balance_residual_kwh'] == pytest.approx(0., abs=1e-9)
    audit = result['source_stock_diagnostic']
    assert audit['charge_kwh_by_origin']['chp'] == 2.
    assert max(map(abs, audit['balance_residual_kwh_by_origin'].values())) < 1e-9


def test_annual_joint_schedule_retains_split_and_hourly_energy_with_heat_origins():
    request = joint_schedule(8760)
    request['charger']['control'] = 'whole_interval_heat_led_deenergize_below_minimum'
    request['source_stock_diagnostic'] = True
    request['split_hours'] = {'1': dict(profile_basis=basis(), portions=[
        dict(duration_fraction=.25, heating_fraction=.5, dhw_fraction=.75),
        dict(duration_fraction=.75, heating_fraction=.5, dhw_fraction=.25)])}
    result = direct.calculate_joint_schedule(request)
    first, second = result['hourly'][:2]
    assert result['full_year'] and len(result['hourly']) == 8760
    assert len(first['subintervals']) == 2
    assert second['collector']['previous_return_c'] == first['collector']['return_c']
    assert second['tank']['layer_temperatures_start_c'] == first['tank']['layer_temperatures_end_c']
    assert result['collector_totals']['controller_kwh'] == pytest.approx(8.76)
    assert result['storage_balance_residual_kwh'] == pytest.approx(0., abs=1e-9)
    assert max(map(abs, result['source_stock_diagnostic']['balance_residual_kwh_by_origin'].values())) < 1e-9
    boundary = result['state_boundary_diagnostic']
    assert boundary['closing_layer_temperatures_c'] == result['hourly'][-1]['tank']['layer_temperatures_end_c']
    assert boundary['closing_collector_return_c'] == result['hourly'][-1]['collector']['return_c']
    assert boundary['net_stock_change_kwh'] == pytest.approx(.116 * sum(boundary['layer_temperature_change_k']))
    request['split_hours']['outside'] = request['split_hours'].pop('1')
    with pytest.raises(ValueError, match='existující hodiny'):
        direct.calculate_joint_schedule(request)


def test_missing_required_split_identifies_offending_schedule_hour():
    request = joint_schedule(2)
    request['initial_layer_temperatures_c'] = [60., 60.]
    layout = request['charger']['layout']
    layout.heaters_in_priority_order[0].layer = layout.heating_connection_layer = 2
    request['hours'][1]['dhw_draw_kwh'] = 9.
    with pytest.raises(direct.tank.FinerStepRequired, match='Hodina 2:.*6.2'):
        direct.calculate_joint_schedule(request)


def test_joint_stock_tags_follow_draws_and_signed_losses_without_changing_physics():
    request = joint_schedule(3)
    request['initial_layer_temperatures_c'] = [40., 40.]
    for layer in request['charger']['layout'].store.layers_bottom_to_top:
        layer.loss_w_k = 10.
    request['hours'][0]['ambient_c'] = 70.
    request['hours'][1].update(ambient_c=20., dhw_draw_kwh=.7)
    request['hours'][1]['solar']['incident_irradiance_w_m2'] = 0.
    request['hours'][2]['ambient_c'] = 20.
    baseline = direct.calculate_joint_schedule(request)
    assert 'source_stock_diagnostic' not in baseline
    result = direct.calculate_joint_schedule(dict(request, source_stock_diagnostic=True))
    ledger = [row.pop('source_stock_diagnostic') for row in result['hourly']]
    summary = result.pop('source_stock_diagnostic')
    assert result == baseline
    first, second, third = ledger
    first_row = result['hourly'][0]
    solar = first_row['collector']['accepted_solar_kwh']
    pre_loss_temperature = 40. + (2. + solar) / .232
    ambient = 2. * .010 * (70. - pre_loss_temperature)
    expected = {'chp': 2., 'collector': solar, 'initial': .232 * 30.,
                'unattributed_ambient': ambient}
    assert first['closing_stock_kwh_by_origin'] == pytest.approx(expected)
    assert first['signed_loss_kwh_by_origin']['unattributed_ambient'] == pytest.approx(-ambient)
    assert second['opening_stock_kwh_by_origin'] == first['closing_stock_kwh_by_origin']
    assert third['opening_stock_kwh_by_origin'] == second['closing_stock_kwh_by_origin']
    total = sum(expected.values())
    for origin, energy in expected.items():
        assert second['heating_withdrawal_kwh_by_origin'][origin] == pytest.approx(.5*energy/total)
        assert second['dhw_withdrawal_kwh_by_origin'][origin] == pytest.approx(.7*energy/total)
        assert second['signed_loss_kwh_by_origin'][origin] > 0.
        assert third['signed_loss_kwh_by_origin'][origin] > 0.
    assert summary['maximum_hourly_source_balance_residual_kwh'] < 1e-12
    assert summary['used_for_statutory_coverage'] is False


def test_joint_stock_diagnostic_refuses_negative_opening_enthalpy():
    request = joint_schedule(1)
    request['initial_layer_temperatures_c'] = [5., 30.]
    request['hours'][0]['available_power_kw'] = 0.
    request['hours'][0]['solar']['incident_irradiance_w_m2'] = 0.
    assert direct.calculate_joint_schedule(request)['hourly']
    with pytest.raises(ValueError, match='nezápornou entalpii'):
        direct.calculate_joint_schedule(dict(request, source_stock_diagnostic=True))


def test_joint_schedule_api_rejects_a_second_solar_input():
    from fastapi.testclient import TestClient
    from backend.app import app

    client = TestClient(app, base_url='http://127.0.0.1:8765')
    path = '/api/penb/thermal-storage/chp-solar-joint-schedule'
    body = direct.JointSchedule.model_validate(dict(joint_schedule(2),
        source_stock_diagnostic=True)).model_dump(mode='json')
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['collector_totals']['accepted_solar_kwh'] > 0.
    assert result['source_stock_diagnostic']['charge_kwh_by_origin']['chp'] == 2.
    assert not result['method_normative_acceptance']
    body['hours'][1].update(accepted_solar_input_kwh=.1, accepted_solar_basis=basis())
    assert client.post(path, json=body).status_code == 422


def test_joint_without_irradiation_keeps_same_chp_and_stock_as_prescribed_zero():
    request = joint_request(irradiation=0.)
    result = direct.calculate_joint(request)
    baseline = direct.calculate(request['charger'], request['hour'])
    assert result['CHP'] == baseline['CHP']
    assert result['tank']['layer_temperatures_end_c'] == baseline['tank']['layer_temperatures_end_c']
    assert result['collector']['accepted_solar_kwh'] == result['collector']['pump_kwh'] == 0.
    assert result['collector']['controller_kwh'] == .001


def test_joint_rejects_ambiguous_hour_without_committing_any_chp(monkeypatch):
    # Solar alone just crosses 39 °C and prevents a start. A running CHP
    # reduces solar output enough for the same pre-charge sensor to permit
    # a start. This input needs a more detailed controller or a shorter step.
    request = joint_request(irradiation=560.)
    request['charger'] = charger(on_c=39.)
    monkeypatch.setattr(direct.penb_chp, 'calculate_demand',
        lambda _: pytest.fail('An ambiguous hour committed generator resources.'))
    with pytest.raises(ArithmeticError, match='právě jeden přípustný'):
        direct.calculate_joint(request)
