"""Hand reconciliations of the direct store's committed electrical ports."""
from copy import deepcopy

import pytest

from backend import penb_chp_store_electricity as electric
from test_penb_chp_store_port import charger, joint_schedule
from test_penb_stratified_store15316 import basis


PRIORITY = ['lighting', 'ventilation', 'cooling', 'dhw', 'heating', 'humidity']


def load(hour_id, recipient='dhw', other=0., **services):
    return dict(hour_id=hour_id, collector_auxiliary_service=recipient, non_epb_load_kwh=other,
                service_load_kwh=dict.fromkeys(PRIORITY, 0.) | services)


def electrical(*hours):
    return dict(method=electric.METHOD, load_basis=basis(), priority_basis=basis(),
                collector_auxiliary_service_basis=basis(), electrical_service_priority=PRIORITY[:],
                load_boundary='service_loads_before_chp_and_without_chp_or_collector_auxiliaries',
                hours=list(hours))


def test_joint_electricity_api_dispatches_only_matching_hours():
    from fastapi.testclient import TestClient
    from backend.app import app

    client = TestClient(app, base_url='http://127.0.0.1:8765')
    path = '/api/penb/thermal-storage/chp-solar-joint-electricity'
    request = electric.Request.model_validate(dict(
        schedule=joint_schedule(1), electricity=electrical(load('1'))))
    body = request.model_dump(mode='json')
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['hourly'][0]['collector_controller_kwh'] == .001
    assert result['hourly'][0]['electric_bus_balance_residual_kwh'] == pytest.approx(0.)
    assert result['can_issue'] is False
    body['electricity']['hours'][0]['hour_id'] = '2'
    assert client.post(path, json=body).status_code == 422


@pytest.mark.parametrize(('net','product','aux','export'), [(False, 1., .06, .219), (True, .95, 0., .229)])
def test_committed_gross_and_net_use_regulated_then_other_load_and_export(net, product, aux, export, monkeypatch):
    thermal = joint_schedule(3)
    thermal['charger'] = charger(net=net)
    thermal['hours'][0].update(heating_draw_kwh=1., dhw_draw_kwh=1.)
    inputs = electrical(load('1', other=.1, lighting=.1, ventilation=.3, cooling=.2),
                        load('2', 'heating', .2, heating=.2), load('3', 'heating'))
    original = electric.store.calculate_joint_schedule
    invocations = []
    def observe(schedule):
        invocations.append(schedule)
        return original(schedule)
    monkeypatch.setattr(electric.store, 'calculate_joint_schedule', observe)
    result = electric.calculate(thermal, inputs)
    assert len(invocations) == 1
    first, second, dark = result['hourly']
    assert first['gross_or_NET_product_electricity_kwh'] == pytest.approx(product)
    assert first['gross_electric_output_kwh'] == (None if net else pytest.approx(product))
    assert first['net_product_electric_output_kwh'] == (pytest.approx(product) if net else None)
    assert first['external_generator_auxiliary_kwh'] == pytest.approx(aux)
    assert first['usable_NET_electricity_kwh'] == pytest.approx(product - aux)
    assert first['electric_self_use_by_service_kwh'] == pytest.approx(
        dict(lighting=.1, ventilation=.3, cooling=.2, dhw=.021, heating=0., humidity=0.))
    assert first['non_EPB_self_use_kwh'] == .1
    assert first['physical_grid_export_kwh'] == pytest.approx(export)
    assert first['total_grid_input_kwh'] == 0.
    assert second['usable_NET_electricity_kwh'] == second['physical_grid_export_kwh'] == 0.
    assert second['residual_EPBelectric_by_service_kwh']['heating'] == pytest.approx(.221)
    assert second['total_grid_input_kwh'] == pytest.approx(.421)
    assert dark['collector_pump_kwh'] == 0.
    assert dark['residual_EPBelectric_by_service_kwh']['heating'] == dark['total_grid_input_kwh'] == .001
    assert result['totals']['total_grid_input_kwh'] == pytest.approx(.422)
    assert result['totals']['collector_controller_kwh'] == .003
    assert result['service_totals']['residual_EPBelectric_by_service_kwh']['heating'] == pytest.approx(.222)
    assert result['service_totals']['electric_self_use_by_service_kwh']['dhw'] == pytest.approx(.021)
    for service in PRIORITY:
        totals = result['service_totals']
        assert totals['electrical_load_by_service_kwh'][service] == pytest.approx(
            totals['electric_self_use_by_service_kwh'][service] + totals['residual_EPBelectric_by_service_kwh'][service])
    for service in ('heating', 'dhw'):
        totals = result['store']['totals']
        assert totals[f'{service}_requested_kwh'] == pytest.approx(
            totals[f'{service}_output_kwh'] + totals[f'{service}_shortfall_kwh'])
    assert result['store']['hourly'][0]['tank']['heating_shortfall_kwh'] == 1.
    assert result['store']['hourly'][0]['tank']['dhw_shortfall_kwh'] == 1.
    assert all(abs(row['electric_bus_balance_residual_kwh']) < 1e-12 for row in result['hourly'])
    assert not result['method_normative_acceptance'] and not result['can_issue']


def test_negative_terminal_is_a_separate_generator_grid_port():
    thermal = joint_schedule(1)
    thermal['hours'][0]['solar']['incident_irradiance_w_m2'] = 0.
    product = thermal['charger']['profile']
    product.chp100_sup0.auxiliary_power_kw = 2.2
    product.chp100_sup0.overall_net_efficiency = None
    result = electric.calculate(thermal, electrical(load('1', other=.2, lighting=.1)))
    row, = result['hourly']
    assert row['gross_electric_output_kwh'] == pytest.approx(1.)
    assert row['external_generator_auxiliary_kwh'] == pytest.approx(1.11)
    assert row['generator_auxiliary_grid_input_kwh'] == pytest.approx(.11)
    assert row['EPB_grid_input_kwh'] == pytest.approx(.101)
    assert row['non_EPB_grid_input_kwh'] == pytest.approx(.2)
    assert row['total_grid_input_kwh'] == pytest.approx(.411)
    assert row['usable_NET_electricity_kwh'] == row['physical_grid_export_kwh'] == row['EPB_self_use_kwh'] == 0.


def split_schedule_and_load():
    thermal = joint_schedule(1)
    thermal['charger'] = charger(on_c=32.)
    thermal['charger']['control'] = 'whole_interval_heat_led_deenergize_below_minimum'
    thermal['hours'][0]['solar']['incident_irradiance_w_m2'] = 0.
    thermal['split_hours'] = {'1': dict(profile_basis=basis(), portions=[
        dict(duration_fraction=.5, heating_fraction=.5, dhw_fraction=.5) for _ in range(2)])}
    inputs = electrical(load('1', other=.1, lighting=.4))
    inputs['split_hours'] = {'1': dict(source_basis=basis(), portions=[
        dict(service_load_fraction=dict.fromkeys(PRIORITY, fraction), non_epb_load_fraction=fraction)
        for fraction in (0., 1.)])}
    return thermal, inputs


def test_split_hour_does_not_credit_loads_outside_generation_interval():
    thermal, inputs = split_schedule_and_load()
    result = electric.calculate(thermal, inputs)
    row, = result['hourly']
    first, second = row['subintervals']
    assert first['gross_electric_output_kwh'] == pytest.approx(.5)
    assert second['gross_electric_output_kwh'] == 0.
    assert first['external_generator_auxiliary_kwh'] == pytest.approx(.03)
    assert first['physical_grid_export_kwh'] == pytest.approx(.4695)
    assert first['EPB_self_use_kwh'] == pytest.approx(.0005)
    assert second['total_grid_input_kwh'] == pytest.approx(.5005)
    assert row['electric_self_use_by_service_kwh']['lighting'] == 0.
    assert row['residual_EPBelectric_by_service_kwh']['lighting'] == pytest.approx(.4)
    assert row['non_EPB_self_use_kwh'] == 0.
    assert row['total_grid_input_kwh'] == pytest.approx(.5005)
    assert row['collector_controller_kwh'] == pytest.approx(.001)
    assert row['physical_grid_export_kwh'] == pytest.approx(.4695)
    assert row['electric_bus_balance_residual_kwh'] == pytest.approx(0.)


@pytest.mark.parametrize('fault', ['hour', 'count', 'fraction_sum'])
def test_split_loads_must_cover_exact_thermal_clock_and_demands(fault, monkeypatch):
    thermal, inputs = split_schedule_and_load()
    profile = inputs['split_hours']['1']
    if fault == 'hour':
        inputs['split_hours']['2'] = inputs['split_hours'].pop('1')
    elif fault == 'count':
        profile['portions'].insert(0, deepcopy(profile['portions'][0]))
    else:
        profile['portions'][0]['service_load_fraction']['lighting'] = .1
    monkeypatch.setattr(electric.store, 'calculate_joint_schedule',
                        lambda *_: pytest.fail('Invalid split loads must fail before solving.'))
    with pytest.raises(ValueError):
        electric.calculate(thermal, inputs)


def test_electrical_balance_reuses_thermal_result_only_for_the_same_schedule(monkeypatch):
    request = electric.Request.model_validate(dict(
        schedule=joint_schedule(1), electricity=electrical(load('1'))))
    committed = electric.store.calculate_joint_schedule(request.schedule)
    monkeypatch.setattr(electric.store, 'calculate_joint_schedule',
        lambda *_: pytest.fail('The committed thermal schedule must not be solved twice.'))
    result = electric.allocate_committed(request, committed)
    assert result['store'] is committed
    other = request.model_copy(deep=True)
    other.schedule.hours[0].ambient_c += 1.
    with pytest.raises(ValueError, match='stejnému fyzickému zadání'):
        electric.allocate_committed(other, committed)


@pytest.mark.parametrize('fault', ['order', 'missing_service', 'negative', 'boolean', 'duplicate_priority'])
def test_invalid_downstream_boundary_rejected_before_solving(fault, monkeypatch):
    thermal = joint_schedule(2)
    inputs = electrical(load('1'), load('2'))
    if fault == 'order':
        inputs['hours'].reverse()
    elif fault == 'missing_service':
        inputs['hours'][0]['service_load_kwh'].pop('humidity')
    elif fault == 'negative':
        inputs['hours'][0]['service_load_kwh']['humidity'] = -.1
    elif fault == 'boolean':
        inputs['hours'][0]['non_epb_load_kwh'] = True
    else:
        inputs['electrical_service_priority'][0] = 'humidity'
    before = deepcopy(inputs)
    monkeypatch.setattr(electric.store, 'calculate_joint_schedule',
                        lambda *_: pytest.fail('Invalid electric inputs must fail before solving.'))
    with pytest.raises(ValueError):
        electric.calculate(thermal, inputs)
    assert inputs == before
