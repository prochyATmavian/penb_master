"""Analytical identities plus frozen original-input vendor regressions."""
import copy
import hashlib
import json
import math

import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend import penb_monthly_balance as monthly,epb_ground
from scripts import validate_penb_deksoft_independent as replay


def zone():
    b=dict(title='Synthetic analytical case, no vendor outputs',edition='Independent conservation check',sha256='a'*64,locator='100 m² U1; 100 m² floor, Cm100000, climate0; no gains/airflow')
    return monthly.Zone.model_validate(dict(name='Analytical monthly case',method='ISO-52016-1:2017-6.6-reviewed-monthly-heating',
        scope='single_zone_continuous_heating_explicit_monthly_boundaries',climate_basis=b,profile_basis=b,parameter_basis=b,
        floor_area_m2=100,capacity_j_m2k=100000,air_capacity_wh_m3k=.33,heating_setpoint_c=20,
        outdoor_bridges_w_k=0,utilization_a0=1,utilization_tau0_h=15,
        surfaces=[dict(id='wall',kind='opaque',boundary='outdoors',area_m2=100,u_w_m2k=1,solar_plane='wall',solar_aperture_m2=0,sky_loss_w=0)],
        ground=dict(source_basis=b,method='steady_coupling_annual_outdoor_temperature',coupling_w_k=10,
            annual_outdoor_temperature_c=10,seasonal_adjusted_coupling_w_k=12,seasonal_adjustment_basis=b),
        climate=[dict(month=n,hours=d*24,temperature_c=0,irradiation_kwh_m2=dict(wall=0)) for n,d in enumerate(replay.DAYS,1)],
        operation=[dict(month=n,internal_gains_w=0,mechanical_flow_m3_h=0,infiltration_flow_m3_h=0,heat_recovery_efficiency=0) for n in range(1,13)]))


def test_energy_balance_is_closed_and_uses_distinct_annual_and_seasonal_ground_boundaries():
    case=zone();base=monthly.calculate(case)
    assert base['annual_heating_need_kwh']==pytest.approx((100*20+10*10)*8760/1000)
    # Seasonal adjustment changes capacitance response, never static heat flow.
    changed=case.model_dump();changed['ground']['seasonal_adjusted_coupling_w_k']=24
    out=monthly.calculate(monthly.Zone.model_validate(changed))
    assert out['annual_heating_need_kwh']==base['annual_heating_need_kwh']
    assert out['monthly'][0]['time_constant_h']<base['monthly'][0]['time_constant_h']
    for row in out['monthly']:
        assert row['losses_kwh']==pytest.approx(row['outdoor_transmission_kwh']+row['ground_transmission_kwh']+row['ventilation_kwh'])
    assert not out['seasonal_equipment_duration_computed'] and not out['can_issue']


def test_monthly_heating_setback_matches_analytic_free_decay_and_lower_thermostat():
    raw = zone().model_dump()
    raw['ground'] = None
    raw['heating_intermittency'] = dict(method='ISO-52016-1-6.6.11.3-A', source_basis=raw['profile_basis'],
        boundary='nonoverlapping_weekly_periods_with_time_averaged_gains_and_airflow',
        periods=[dict(period='night', duration_h=8., repetitions_per_week=7, reduced_setpoint_c=None)])
    case = monthly.Zone.model_validate(raw)
    month = monthly.calculate(case)['monthly'][0]
    tau = 1e7/(3600*100)
    free_mean = 20*tau/8*(1-math.exp(-8/tau))
    assert month['heating_calculation_temperature_c'] == pytest.approx((16*20+8*free_mean)/24)
    assert month['heating_need_kwh'] == pytest.approx(month['heating_calculation_temperature_c']*100*744/1000)
    raw['heating_intermittency']['periods'][0]['reduced_setpoint_c'] = 18.
    month = monthly.calculate(monthly.Zone.model_validate(raw))['monthly'][0]
    time_to_low = tau*math.log(20/18)
    reduced_degree_hours = tau*(20-18)+(8-time_to_low)*18
    assert month['heating_calculation_temperature_c'] == pytest.approx((16*20+reduced_degree_hours)/24)
    with pytest.raises(ValueError, match='společný model'):
        monthly.calculate(case, partition_conductance_w_k=25.)


def test_monthly_unoccupied_period_weights_two_complete_thermal_balances():
    from backend.penb_document import _monthly_heating_flow_summary, _monthly_utilized_gain_sources

    raw = zone().model_dump()
    raw['ground'] = None
    raw['operation'][0]['internal_gains_w'] = 150.
    raw['unoccupied_months'] = [dict(raw['operation'][0], fraction=.25, heating_setpoint_c=12.,
        internal_gains_w=0., infiltration_flow_m3_h=25., source_basis=raw['profile_basis'],
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    case = monthly.Zone.model_validate(raw)
    rows = monthly.calculate(case)['monthly']
    jan = rows[0]
    occupied = jan['occupancy_modes']['occupied']
    vacant = jan['occupancy_modes']['unoccupied']
    assert vacant['heating_need_kwh'] == pytest.approx((100+25*.33)*12*744/1000)
    assert jan['heating_need_kwh'] == pytest.approx(.75*occupied['heating_need_kwh']+.25*vacant['heating_need_kwh'])
    assert _monthly_heating_flow_summary({'z':rows})['annual_building_balance_checked']
    assert _monthly_utilized_gain_sources(rows)[0]['reconciled']
    assert 'occupancy_modes' not in rows[1]
    with pytest.raises(ValueError, match='společný model'):
        monthly.calculate(case, partition_conductance_w_k=5.)

    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=dict(source_basis=raw['profile_basis'], carrier='gas', efficiency=.9,
            input_boundary='delivered_energy_net_calorific_value_for_fuels',
            auxiliary_electricity_kwh=[0.]*12), dhw=None,
        lighting=dict(source_basis=raw['profile_basis'], electricity_kwh=[100.]*12,
            usable_heat_fraction=.8, unoccupied_full_month_electricity_kwh={1: 20.}))
    with pytest.raises(ValueError, match='deklarované měsíce'):
        monthly.Zone.model_validate(raw)
    raw['unoccupied_months'][0]['system_gain_boundary'] = 'separate_lighting_same_monthly_average_recovered_system_heat'
    result = monthly.calculate(monthly.Zone.model_validate(raw))
    jan = result['monthly'][0]
    assert jan['lighting_electricity_kwh'] == 80.
    assert jan['lighting_internal_kwh'] == 64.
    assert jan['occupancy_modes']['unoccupied']['lighting_internal_kwh'] == 16.
    assert result['delivered_energy']['annual_carrier_kwh_by_service']['lighting']['electricity'] == 1180.
    assert _monthly_utilized_gain_sources(result['monthly'])[0]['reconciled']


def test_monthly_coupled_unoccupied_period_closes_partition_in_both_modes(monkeypatch):
    raw = zone().model_dump()
    first, second = copy.deepcopy(raw), copy.deepcopy(raw)
    second['heating_setpoint_c'] = 18.
    for data, temperature in ((first, 12.), (second, 16.)):
        data['unoccupied_months'] = [dict(data['operation'][0], fraction=.25, heating_setpoint_c=temperature,
            source_basis=raw['profile_basis'],
            system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=raw['profile_basis'],
        temperature_boundary='connected_zones_share_occupied_and_unoccupied_intervals',
        zones={'a': first, 'b': second},
        partitions=[dict(zone_a='a', zone_b='b', conductance_w_k=25., source_basis=raw['profile_basis'])])
    result = monthly.calculate_building(monthly.Building.model_validate(body))
    a = result['zones']['a']['monthly'][0]
    b = result['zones']['b']['monthly'][0]
    for mode, expected in [('occupied', 37.2), ('unoccupied', -74.4)]:
        assert a['occupancy_modes'][mode]['interzone_transmission_kwh'] == pytest.approx(expected)
        assert b['occupancy_modes'][mode]['interzone_transmission_kwh'] == pytest.approx(-expected)
    assert a['interzone_transmission_kwh'] == pytest.approx(.75*37.2-.25*74.4)
    assert result['monthly'][0]['interzone_residual_kwh'] == pytest.approx(0.)
    setback = copy.deepcopy(body)
    setback['zones']['a']['heating_intermittency'] = dict(method='ISO-52016-1-6.6.11.3-A',
        source_basis=raw['profile_basis'], boundary='nonoverlapping_weekly_periods_with_time_averaged_gains_and_airflow',
        periods=[dict(period='night', duration_h=8., repetitions_per_week=7, reduced_setpoint_c=15.)])
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=setback)
    assert response.status_code == 422
    assert response.json()['code'] == 'penb_coupled_setback_requires_hourly'
    assert response.json()['setback_zone_ids'] == ['a']
    second['unoccupied_months'][0]['fraction'] = .5
    with pytest.raises(ValueError, match='shodný časový podíl'):
        monthly.calculate_building(monthly.Building.model_validate(body))

    body['temperature_boundary'] = 'documented_joint_occupancy_calendar'
    body['occupancy_calendar'] = [dict(month=1, source_basis=raw['profile_basis'], states=[
        dict(fraction=.375, unoccupied_zones=[]), dict(fraction=.125, unoccupied_zones=['a']),
        dict(fraction=.375, unoccupied_zones=['b']), dict(fraction=.125, unoccupied_zones=['a','b'])])]
    result = monthly.calculate_building(monthly.Building.model_validate(body))
    a = result['zones']['a']['monthly'][0]
    b = result['zones']['b']['monthly'][0]
    assert [row['balance']['interzone_transmission_kwh'] for row in a['occupancy_states']] == pytest.approx(
        [37.2, -111.6, 74.4, -74.4])
    assert a['interzone_transmission_kwh'] == pytest.approx(18.6)
    assert b['interzone_transmission_kwh'] == pytest.approx(-18.6)
    from backend.penb_document import _monthly_utilized_gain_sources
    assert _monthly_utilized_gain_sources([a])[0]['reconciled']
    building = monthly.Building.model_validate(body)
    vacancy = {zid: {mode.month: mode for mode in z.unoccupied_months} for zid,z in building.zones.items()}
    scenarios = monthly._joint_occupancy_scenarios(building, vacancy)
    heat_need = monthly.heating_need
    solve_count = 0

    def count_solve(*args):
        nonlocal solve_count
        solve_count += 1
        return heat_need(*args)

    with monkeypatch.context() as patch:
        patch.setattr(monthly, 'heating_need', count_solve)
        recovered = monthly.calculate(building.zones['b'], occupancy_scenarios=scenarios['b'],
            occupancy_zone_id='b', dhw_recovered=[6.]+[0.]*11,
            dhw_recovered_mode_delta={1: {'a': (2., -6.)}})['monthly'][0]
    assert solve_count == 4 + 11
    assert [row['balance']['recoverable_dhw_internal_gain_kwh'] for row in recovered['occupancy_states']] == [8., 0., 8., 0.]
    assert recovered['recoverable_dhw_internal_gain_kwh'] == pytest.approx(6.)
    heating = copy.deepcopy(body)
    basis = raw['profile_basis']
    for data in heating['zones'].values():
        data['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
            gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
            dhw=None, lighting=None,
            heating=dict(source_basis=basis, carrier='gas', efficiency=.8,
                input_boundary='delivered_energy_net_calorific_value_for_fuels',
                auxiliary_electricity_kwh=[0.]*12))
    heating['independent_heating_transfer'] = {'a': dict(source_basis=basis,
        emission_efficiency=1., distribution_efficiency=1.,
        loss_boundary='distribution_and_emission_losses_unrecovered')}
    heating['heating_pipes_by_owner'] = {'a': [dict(id='pipe-to-b', kind='pipe', source_basis=basis,
        length_m=10., linear_transmittance_w_mk=.2, mean_water_c=[50.]*12, mean_surroundings_c=[20.]*12,
        operating_hours=[100.]*12, operating_boundary='maintained_water_temperature_no_separate_cooldown',
        receiving_zone='b', recoverable_fraction=.5, unoccupied_full_month_operation={
            1: dict(operating_hours=0., mean_water_c=50., mean_surroundings_c=20.)})]}
    routed = monthly.calculate_building(monthly.Building.model_validate(heating))
    a, b = (routed['zones'][key] for key in ('a', 'b'))
    assert 'recoverable_heating_pipe_gain_kwh' not in a['monthly'][0]
    assert [state['balance']['recoverable_heating_pipe_gain_kwh'] for state in
            b['monthly'][0]['occupancy_states']] == [3., 0., 3., 0.]
    assert b['monthly'][0]['recoverable_heating_pipe_gain_kwh'] == 2.25
    assert a['heating_thermal_operands']['distribution_loss_kwh'][0] == 4.5
    assert _monthly_utilized_gain_sources(b['monthly'])[0]['reconciled']
    body['occupancy_calendar'][0]['states'][0]['unoccupied_zones'] = ['a']
    with pytest.raises(ValueError, match='nesouhlasí'):
        monthly.calculate_building(monthly.Building.model_validate(body))


def test_monthly_utilized_gain_attribution_preserves_sources_and_legacy_totals():
    from backend.penb_document import _monthly_utilized_gain_sources

    data = zone().model_dump()
    data['operation'][0]['internal_gains_w'] = 100.
    legacy = monthly.calculate(monthly.Zone.model_validate(data))['monthly']
    data['operation'][0]['internal_gain_sources'] = dict(
        source_basis=data['profile_basis'], people_w=60., lighting_and_equipment_w=40.)
    rows = monthly.calculate(monthly.Zone.model_validate(data))['monthly']
    split = _monthly_utilized_gain_sources(rows)[0]
    assert split['source_split_available'] and split['reconciled']
    assert split['utilized_kwh']['people'] == pytest.approx(60.*744/1000*rows[0]['gain_utilization'])
    assert rows[0]['heating_need_kwh'] == legacy[0]['heating_need_kwh']
    legacy_split = _monthly_utilized_gain_sources(legacy)[0]
    assert legacy_split['reconciled'] and not legacy_split['source_split_available']
    assert legacy_split['utilized_kwh']['unclassified_internal'] == pytest.approx(
        rows[0]['utilized_net_gains_kwh'])
    data['operation'][0]['internal_gain_sources']['people_w'] = 65.
    with pytest.raises(ValueError, match='souhrnným vnitřním ziskům'):
        monthly.Zone.model_validate(data)


def test_monthly_infiltration_bypasses_recovery_and_remains_local_to_the_changed_month():
    data=zone().model_dump();data['operation'][0].update(infiltration_flow_m3_h=100,heat_recovery_efficiency=1)
    base=monthly.calculate(zone());changed=monthly.calculate(monthly.Zone.model_validate(data))
    assert changed['monthly'][0]['heating_need_kwh']-base['monthly'][0]['heating_need_kwh']==pytest.approx(.33*100*20*744/1000)
    assert changed['monthly'][0]['infiltration_kwh'] == pytest.approx(.33*100*20*744/1000)
    assert changed['monthly'][0]['mechanical_ventilation_kwh'] == 0.
    assert changed['monthly'][1:]==base['monthly'][1:]
    data['operation'][0]['natural_ventilation'] = dict(
        source_basis=data['profile_basis'], incremental_outdoor_flow_m3_h=25.)
    ventilated = monthly.calculate(monthly.Zone.model_validate(data))
    january = ventilated['monthly'][0]
    extra = .33*25*20*744/1000
    assert january['natural_ventilation_kwh'] == pytest.approx(extra)
    assert january['infiltration_kwh'] == pytest.approx(changed['monthly'][0]['infiltration_kwh'])
    assert january['heating_need_kwh'] == pytest.approx(changed['monthly'][0]['heating_need_kwh']+extra)


def test_monthly_window_shade_uses_irradiation_weighted_closed_fraction():
    data = zone().model_dump()
    data['surfaces'].append(dict(id='window', kind='window', boundary='outdoors',
        area_m2=10., u_w_m2k=1., solar_plane='wall', solar_aperture_m2=5., sky_loss_w=0.))
    data['climate'][0]['irradiation_kwh_m2']['wall'] = 40.
    unshaded = monthly.calculate(monthly.Zone.model_validate(data))
    data['window_shades'] = {'window': dict(source_basis=data['parameter_basis'],
        aperture_boundary='open_device_aperture_with_other_shading_retained',
        closed_to_open_solar_transmittance=.2, closed_irradiation_fraction=[.5]+[0.]*11)}
    shaded = monthly.calculate(monthly.Zone.model_validate(data))
    assert unshaded['monthly'][0]['window_solar_kwh'] == 200.
    assert shaded['monthly'][0]['window_solar_kwh'] == 120.
    assert shaded['monthly'][0]['window_shade_reduction_kwh'] == 80.
    assert shaded['monthly'][0]['heating_need_kwh'] > unshaded['monthly'][0]['heating_need_kwh']
    assert shaded['envelope_inputs']['window_shades'] == data['window_shades']
    data['window_shades']['wall'] = data['window_shades'].pop('window')
    with pytest.raises(ValueError, match='venkovnímu oknu'):
        monthly.Zone.model_validate(data)

    from backend.penb_solar_weather import DistantShading, RectangularWindowShading, rectangular_window_sunlit_fraction
    shade = RectangularWindowShading(source_basis=data['parameter_basis'], width_m=2., height_m=2.,
                                    overhang_depth_m=1., right_fin_depth_m=1.)
    # At normal azimuth and 45° altitude, the one-metre overhang covers
    # half the opening. At near-zero altitude the right fin does likewise
    # at 45° azimuth, and leaves the opening clear from the opposite side.
    assert list(rectangular_window_sunlit_fraction(shade, 180., [45.], [180.])) == pytest.approx([.5])
    assert list(rectangular_window_sunlit_fraction(shade, 180., [.000001]*2, [225., 135.])) == pytest.approx([.5, 1.])
    skyline = DistantShading(method='iso52010_distant_method1', source_basis=data['parameter_basis'],
        surface_base_height_m=0., surface_vertical_height_m=2., skyline=[
            dict(upper_azimuth_deg=360., obstacle_height_m=2., horizontal_distance_m=1.)])
    assert list(rectangular_window_sunlit_fraction(shade, 180., [45.], [180.], distant=skyline)) == pytest.approx([0.])
    offset = shade.model_copy(update={'overhang_gap_above_m': .25, 'right_fin_gap_m': .25})
    assert list(rectangular_window_sunlit_fraction(offset, 180., [45.], [180.])) == pytest.approx([.625])
    assert list(rectangular_window_sunlit_fraction(offset, 180., [.000001], [225.])) == pytest.approx([.625])
    overhang = shade.model_copy(update={'right_fin_depth_m': 0.})
    extended = overhang.model_copy(update={'overhang_extension_right_m': 1.})
    baseline_shadow = next(rectangular_window_sunlit_fraction(overhang, 180., [30.], [225.]))
    extended_shadow = next(rectangular_window_sunlit_fraction(extended, 180., [30.], [225.]))
    assert extended_shadow < baseline_shadow


def test_normative_gain_ratio_limit_is_distinct_from_continuous_balance_and_calendar_season():
    at=monthly.heating_need(100,200,2);above=monthly.heating_need(100,200.0001,2)
    assert at['heating_need_kwh']>0 and at['heating_cutoff_reason'] is None
    assert above['heating_need_kwh']==0 and above['raw_continuous_need_kwh']>0
    assert above['heating_cutoff_adjustment_kwh'] == above['raw_continuous_need_kwh']
    assert at['heating_cutoff_adjustment_kwh'] == 0.
    assert monthly.heating_need(-1,1,2)['heating_need_kwh']==0
    assert monthly.heating_need(100,-10,2)['heating_need_kwh']==110


def test_api_validates_complete_months_and_exposes_new_method_without_changing_historical_method():
    client=TestClient(app,base_url='http://127.0.0.1:8765');raw=zone().model_dump()
    out=client.post('/api/penb/monthly-zone',json=raw)
    assert out.status_code==200,out.text
    assert out.json()['annual_heating_need_kwh']==monthly.calculate(zone())['annual_heating_need_kwh']
    raw['operation'].pop()
    assert client.post('/api/penb/monthly-zone',json=raw).status_code==422
    schema=client.get('/api/penb/schema').json()
    assert schema['reviewed_monthly_heating_zone'] and schema['steady_ground_slab']


def test_rd1_original_inputs_reproduce_all_77_targets_without_thermal_needs_as_operands():
    result=replay.run()
    assert len(result['checks'])==77 and all(c['strict_status']=='pass' for c in result['checks'])
    assert result['prediction']['htr_total_w_k']==pytest.approx(101.74194895790819)
    assert result['prediction']['pv']['peak_kwp']==pytest.approx(1.71)
    assert not result['full_building_heating_computed'] and not result['full_czech_penb_validated']
    assert not result['normative_table_selection_independently_validated']
    inputs=result['inputs']
    changed=copy.deepcopy(inputs);changed['slab']['edge_insulation']=[]
    assert replay.predict(changed)['ground']['steady_coefficient_w_k']>result['prediction']['ground']['steady_coefficient_w_k']
    changed=copy.deepcopy(inputs);changed['pv']['gross_area_m2']*=2
    assert replay.predict(changed)['pv']['annual_generation_kwh']==pytest.approx(2*result['prediction']['pv']['annual_generation_kwh'])
    changed=copy.deepcopy(inputs);changed['lighting']['occupancy_factor']=0
    assert replay.predict(changed)['lighting']['annual_electricity_kwh']==0
    assert replay.predict(changed)['monthly_people_kwh']==result['prediction']['monthly_people_kwh']


def test_frozen_new_capture_integrity_and_steady_ground_has_no_periodic_assumptions():
    manifest=json.loads((replay.DATA/'source-manifest.json').read_text())
    for name,meta in manifest['files'].items():
        assert hashlib.sha256((replay.DATA/name).read_bytes()).hexdigest()==meta['sha256'],name
    g=epb_ground.calculate_steady(epb_ground.SteadySlab.model_validate(replay.extract_inputs()['slab']))
    assert not g['periodic_flow_computed']
    assert not any('capacity' in key or 'temperature' in key for key in replay.extract_inputs()['slab'])
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    response=client.post('/api/penb/ground/slab',json=replay.extract_inputs()['slab'])
    assert response.status_code==200,response.text
    assert response.json()==g


def test_monthly_building_partition_is_equal_and_opposite_at_distinct_setpoints():
    warm = zone()
    cold = monthly.Zone.model_validate(dict(warm.model_dump(), heating_setpoint_c=16.))
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=warm.parameter_basis.model_dump(),
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'warm': warm.model_dump(), 'cold': cold.model_dump()},
        partitions=[dict(zone_a='warm', zone_b='cold', conductance_w_k=25.,
                         source_basis=warm.parameter_basis.model_dump())])
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=body)
    assert response.status_code == 200, response.text
    out = response.json()
    assert out['zones']['warm']['annual_heating_need_kwh'] == pytest.approx((2100+100)*8.76)
    assert out['zones']['cold']['annual_heating_need_kwh'] == pytest.approx((1660-100)*8.76)
    assert out['zones']['warm']['monthly'][0]['time_constant_h'] == pytest.approx(1e7/(3600*137))
    assert out['zones']['warm']['monthly'][0]['interzone_transmission_kwh'] == pytest.approx(74.4)
    assert out['zones']['cold']['monthly'][0]['interzone_transmission_kwh'] == pytest.approx(-74.4)
    assert all(r['interzone_residual_kwh'] == 0. for r in out['monthly'])
    from backend.penb_document import _monthly_heating_flow_summary
    summary = _monthly_heating_flow_summary({key: zone['monthly'] for key, zone in out['zones'].items()})
    assert summary['annual_building_balance_checked']
    assert summary['annual_building']['interzone_transmission_kwh'] == 0.
    assert summary['annual_building']['heating_need_kwh'] == pytest.approx(out['annual_heating_need_kwh'])
    reversed_pair = dict(body['partitions'][0], zone_a='cold', zone_b='warm')
    body['partitions'].append(reversed_pair)
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422


def test_monthly_zone_equipment_requires_active_service_and_reviewed_source():
    from types import SimpleNamespace
    from backend.penb_monthly_project import MonthlyLightingMetadata, VentilationMetadata, _monthly_zone_equipment

    basis = zone().parameter_basis
    building = SimpleNamespace(zones={
        'served': SimpleNamespace(fans=True, services=SimpleNamespace(lighting=True)),
        'other': SimpleNamespace(fans=None, services=SimpleNamespace(lighting=None)),
    })
    ventilation = VentilationMetadata(nominal_flow_m3_h=280., source_basis=basis)
    lighting = MonthlyLightingMetadata(light_source_type='LED', average_required_illuminance_lx=300., source_basis=basis)
    binding = {'source_hashes': {'asset': basis.sha256}}
    result = _monthly_zone_equipment(building, {'served': ventilation}, {'served': lighting}, binding)
    assert not result['ventilation']['missing'] and not result['lighting']['missing']
    assert result['ventilation']['records']['served']['nominal_flow_m3_h'] == 280.
    assert result['lighting']['records']['served']['average_required_illuminance_lx'] == 300.
    assert _monthly_zone_equipment(building, {}, {}, None)['ventilation']['missing'] == ['served']
    with pytest.raises(ValueError, match='aktivní'):
        _monthly_zone_equipment(building, {'other': ventilation}, {}, binding)
    with pytest.raises(ValueError, match='originál'):
        _monthly_zone_equipment(building, {}, {'served': lighting}, None)


def test_monthly_fan_energy_uses_mechanical_flow_and_calendar_once():
    raw = zone().model_dump()
    raw['operation'][0].update(mechanical_flow_m3_h=100., infiltration_flow_m3_h=80., heat_recovery_efficiency=.5)
    raw['fans'] = dict(source_basis=raw['parameter_basis'], count=2,
        flow_boundary='each_fan_moves_the_declared_mean_mechanical_flow',
        specific_power_ws_m3=900., control_factor=.8)
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=raw['parameter_basis'],
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'one': raw, 'two': copy.deepcopy(raw)}, partitions=[])
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    electricity = result['fan_electricity']
    assert electricity['actual_monthly_kwh'] == pytest.approx([59.52] + [0.]*11)
    assert electricity['reference_annual_kwh'] == pytest.approx(86.8)
    assert result['zones']['one']['monthly'][0]['hve_w_k'] == pytest.approx(.33*(50+80))
    body['zones']['two'].pop('fans')
    incomplete = client.post('/api/penb/monthly-building-heating', json=body).json()
    assert incomplete['fan_electricity'] == {'missing_mechanical_zone_ids': ['two']}


def test_monthly_service_book_adds_lighting_heat_and_carriers_once():
    base = zone()
    raw = base.model_dump()
    series = lambda value: [value]+[0.]*11
    supply = dict(source_basis=raw['parameter_basis'], carrier='gas',
        input_boundary='delivered_energy_net_calorific_value_for_fuels',
        efficiency=.8, auxiliary_electricity_kwh=series(2.))
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, dhw=dict(supply=dict(supply, carrier='electricity'),
            drawn_l=series(1000.), temperature_lift_k=40.,
            unrecovered_storage_and_distribution_kwh=series(5.)),
        lighting=dict(source_basis=raw['parameter_basis'], electricity_kwh=series(20.),
                      usable_heat_fraction=.5))
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=raw['parameter_basis'],
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'one': raw, 'two': copy.deepcopy(raw)}, partitions=[])
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    one = result['zones']['one']
    assert one['monthly'][0]['internal_kwh'] == 10.
    assert one['monthly'][0]['heating_need_kwh'] < monthly.calculate(base)['monthly'][0]['heating_need_kwh']
    delivered = result['delivered_energy']
    assert len(delivered['monthly']) == 12
    january = delivered['monthly'][0]['carrier_kwh_by_service']
    assert january['heating'] == pytest.approx({'gas': 2*one['monthly'][0]['heating_need_kwh']/.8, 'electricity': 4.})
    assert january['dhw']['electricity'] == pytest.approx(2*((1000*4.18*40/3600+5)/.8+2))
    assert january['lighting']['electricity'] == 40.
    assert delivered['annual_nonrenewable_primary_kwh'] == pytest.approx(
        delivered['annual_delivered_kwh']+1.1*(4+january['dhw']['electricity']+40))
    monthly_efficiency = copy.deepcopy(body)
    services = monthly_efficiency['zones']['one']['services']
    services['heating']['efficiency'] = [.5] + [.8]*11
    services['dhw']['supply']['efficiency'] = [.75] + [.8]*11
    response = client.post('/api/penb/monthly-building-heating', json=monthly_efficiency)
    assert response.status_code == 200, response.text
    measured = response.json()['delivered_energy']['monthly']
    assert measured[0]['carrier_kwh_by_service']['heating'] == pytest.approx({
        'gas': one['monthly'][0]['heating_need_kwh']*(1/.5+1/.8), 'electricity': 4.})
    assert measured[0]['carrier_kwh_by_service']['dhw']['electricity'] == pytest.approx(
        (1000*4.18*40/3600+5)*(1/.75+1/.8)+4)
    assert measured[1:] == delivered['monthly'][1:]
    services['heating']['efficiency'].pop()
    assert client.post('/api/penb/monthly-building-heating', json=monthly_efficiency).status_code == 422
    body['zones']['two']['operation'][0]['mechanical_flow_m3_h'] = 10.
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422


def test_monthly_comparison_separates_actual_and_two_reference_primary_ledgers():
    raw = zone().model_dump()
    basis = raw['parameter_basis']
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=dict(source_basis=basis, carrier='electricity', efficiency=1.,
                     input_boundary='delivered_energy_net_calorific_value_for_fuels',
                     auxiliary_electricity_kwh=[0.]*12),
        dhw=None, lighting=None)
    building = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=basis,
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': raw}, partitions=[])
    classification = copy.deepcopy(building)
    classification['zones']['z']['surfaces'][0]['u_w_m2k'] = .5
    requirement = copy.deepcopy(building)
    requirement['zones']['z']['surfaces'][0]['u_w_m2k'] = .6
    body = dict(method='monthly-declared-czech-reference-comparison-v1', actual=building,
        classification=dict(source_basis=basis, building=classification),
        requirement=dict(source_basis=basis, building=requirement), requirement_regime='existing_or_changed',
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=110.)})
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    indicators = result['indicators']
    assert indicators['nonrenewable_primary']['actual_kwh_m2a'] == pytest.approx(2.1*2100*8.76/110)
    assert indicators['nonrenewable_primary']['reference_kwh_m2a'] == pytest.approx(.6*1100*8.76/110)
    assert result['references']['requirement']['primary']['nonrenewable_primary_reference_kwh'] == pytest.approx(.97*1300*8.76)
    assert not result['can_issue'] and not result['reference_inputs_independently_verified']
    hygienic = copy.deepcopy(body)
    hygienic['zones']['z']['hygienic_airflow'] = dict(
        source_basis=basis, occupied_m3_h=[25.]+[0.]*11)
    actual_zone = hygienic['actual']['zones']['z']
    actual_zone['operation'][0]['mechanical_flow_m3_h'] = 25.
    actual_zone['fans'] = dict(source_basis=basis, count=1, specific_power_ws_m3=720.,
        control_factor=1., flow_boundary='each_fan_moves_the_declared_mean_mechanical_flow')
    for purpose in ('classification', 'requirement'):
        ref_zone = hygienic[purpose]['building']['zones']['z']
        ref_zone['operation'][0]['natural_ventilation'] = dict(
            source_basis=basis, incremental_outdoor_flow_m3_h=25.)
    nominal = client.post('/api/penb/monthly-comparison', json=hygienic)
    assert nominal.status_code == 200
    elevated = copy.deepcopy(hygienic)
    elevated['zones']['z']['residential'] = True
    elevated['actual']['zones']['z']['operation'][0]['mechanical_flow_m3_h'] = 40.
    assert client.post('/api/penb/monthly-comparison', json=elevated).status_code == 422
    elevated['zones']['z']['higher_mechanical_airflow_basis'] = basis
    higher = client.post('/api/penb/monthly-comparison', json=elevated)
    assert higher.status_code == 200, higher.text
    higher = higher.json()
    assert higher['higher_mechanical_airflow_basis_by_zone']['z'] == basis
    assert higher['actual']['annual_heating_need_kwh'] > nominal.json()['actual']['annual_heating_need_kwh']
    assert higher['references']['classification']['building']['annual_heating_need_kwh'] == (
        nominal.json()['references']['classification']['building']['annual_heating_need_kwh'])
    elevated['classification']['building']['zones']['z']['operation'][0]['natural_ventilation'][
        'incremental_outdoor_flow_m3_h'] = 40.
    assert client.post('/api/penb/monthly-comparison', json=elevated).status_code == 422
    ref_zone['operation'][0]['natural_ventilation']['incremental_outdoor_flow_m3_h'] = 20.
    ref_zone['operation'][0]['infiltration_flow_m3_h'] = 5.
    response = client.post('/api/penb/monthly-comparison', json=hygienic)
    assert response.status_code == 422 and 'Hygienický průtok' in response.text
    from types import SimpleNamespace
    from backend import penb_monthly_project, penb_profiles
    profile = penb_profiles.expand('Obyt1')
    profile_case = copy.deepcopy(body)
    for building_case in (profile_case['actual'], *(profile_case[p]['building'] for p in ('classification', 'requirement'))):
        for month in building_case['zones']['z']['operation']:
            rates = [hour['air_changes_h'] or 0. for hour in profile['hours'] if hour['month'] == month['month']]
            flow = sum(rates)*200./len(rates)
            if flow:
                month['natural_ventilation'] = dict(source_basis=basis, incremental_outdoor_flow_m3_h=flow)
    request = SimpleNamespace(comparison=monthly.Comparison.model_validate(profile_case),
                              mpo_hygienic_airflow={'z': None})
    records = {'profiles': {'status': 'normative', 'value': {'profile_ids': ['Obyt1']}}}
    assignments = {'z': {'profile_id': 'Obyt1'}}
    audit = {'zone_quantities': [dict(zone_id='z', internal_floor_area_m2=100., air_volume_m3=200.)]}
    derived = penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    assert derived.zones['z'].hygienic_airflow.source_basis.sha256 == penb_profiles.PROFILE_SHA
    assert len(derived.zones['z'].hygienic_airflow.occupied_m3_h) == 12
    audit['zone_quantities'][0]['air_volume_m3'] = 210.
    with pytest.raises(ValueError, match='Hygienický průtok'):
        penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    profile = penb_profiles.expand('Adm1')
    records['profiles']['value']['profile_ids'] = ['Adm1', 'Sport5', 'Vzd8', 'Zdr7', 'Zdr1', 'Ubyt3']
    assignments['z']['profile_id'] = 'Adm1'
    with pytest.raises(ValueError, match='doložený návrhový počet'):
        penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    for building_case in (profile_case['actual'], *(profile_case[p]['building'] for p in ('classification', 'requirement'))):
        for month in building_case['zones']['z']['operation']:
            hours = [hour for hour in profile['hours'] if hour['month'] == month['month']]
            # Adm1 specifies 17 m²/person at design occupancy.
            flow = sum(hour['flow_m3_h_unit']*10.*17./hour['occupancy_m2_person']
                       for hour in hours if hour['flow_m3_h_unit'])/len(hours)
            month['natural_ventilation'] = dict(source_basis=basis, incremental_outdoor_flow_m3_h=flow)
    request.comparison = monthly.Comparison.model_validate(profile_case)
    request.mpo_hygienic_airflow['z'] = 10.
    derived = penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    assert derived.zones['z'].hygienic_airflow.occupied_m3_h[0] == pytest.approx(
        profile_case['actual']['zones']['z']['operation'][0]['natural_ventilation']['incremental_outdoor_flow_m3_h'])
    assignments['z']['profile_id'] = 'Sport5'
    request.mpo_hygienic_airflow['z'] = None
    with pytest.raises(ValueError, match='kladnou plochu'):
        penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    sport = penb_profiles.expand('Sport5')
    floor_basis_m2 = 60.
    expected = []
    for month in range(1, 13):
        days = [day for day in sport['days'] if day['month'] == month]
        expected.append(floor_basis_m2 * sum(2.5 if day['day_type'] == 5 else 5. for day in days)/len(days))
    for building_case in (profile_case['actual'], *(profile_case[p]['building'] for p in ('classification', 'requirement'))):
        for month, flow in zip(building_case['zones']['z']['operation'], expected, strict=True):
            month['natural_ventilation']['incremental_outdoor_flow_m3_h'] = flow
    request.comparison = monthly.Comparison.model_validate(profile_case)
    request.mpo_hygienic_airflow['z'] = floor_basis_m2
    derived = penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    assert derived.zones['z'].hygienic_airflow.occupied_m3_h == pytest.approx(expected)
    assert 'doložená plocha 60 m²' in derived.zones['z'].hygienic_airflow.source_basis.locator
    for profile_id, operating_hours in [('Vzd8', {1: 9}), ('Zdr7', {1: 15, 2: 16, 3: 16, 4: 16})]:
        assignments['z']['profile_id'] = profile_id
        calendar = penb_profiles.expand(profile_id)['days']
        expected = []
        for month in range(1, 13):
            days = [day for day in calendar if day['month'] == month]
            active_hours = sum(operating_hours.get(day['day_type'], 0) for day in days)
            expected.append(90.*floor_basis_m2*active_hours/(24*len(days)))
        for building_case in (profile_case['actual'], *(profile_case[p]['building'] for p in ('classification', 'requirement'))):
            for month, flow in zip(building_case['zones']['z']['operation'], expected, strict=True):
                month['natural_ventilation'] = (dict(source_basis=basis, incremental_outdoor_flow_m3_h=flow)
                                                if flow else None)
        request.comparison = monthly.Comparison.model_validate(profile_case)
        derived = penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
        assert derived.zones['z'].hygienic_airflow.occupied_m3_h == pytest.approx(expected)
        assert '!D9:F10,G24' in derived.zones['z'].hygienic_airflow.source_basis.locator
    assignments['z']['profile_id'] = 'Zdr1'
    request.mpo_hygienic_airflow['z'] = None
    with pytest.raises(ValueError, match='kladný počet lůžek'):
        penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    calendar = penb_profiles.expand('Zdr1')['days']
    expected = []
    for month in range(1, 13):
        days = [day for day in calendar if day['month'] == month]
        weekdays = sum(day['day_type'] == 1 for day in days)
        expected.append(25.*8*(1.-.25*6*weekdays/(24*len(days))))
    for building_case in (profile_case['actual'], *(profile_case[p]['building'] for p in ('classification', 'requirement'))):
        for month, flow in zip(building_case['zones']['z']['operation'], expected, strict=True):
            month['natural_ventilation'] = dict(source_basis=basis, incremental_outdoor_flow_m3_h=flow)
    request.comparison = monthly.Comparison.model_validate(profile_case)
    request.mpo_hygienic_airflow['z'] = 8.
    derived = penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    assert derived.zones['z'].hygienic_airflow.occupied_m3_h == pytest.approx(expected)
    assignments['z']['profile_id'] = 'Ubyt3'
    with pytest.raises(ValueError, match='jednotku m2'):
        penb_monthly_project._monthly_mpo_airflows(request, records, assignments, audit)
    aux = dict(source_basis=basis, pump_base_definition='documented_unregulated_equivalent_operating_mean',
        pump_base_w=[100.]+[0.]*11, pump_operating_hours=[100.]+[0.]*11,
        other_auxiliary_electricity_kwh=[2.]+[0.]*11)
    body['reference_heating_auxiliary'] = {'classification': {'z': aux},
        'requirement': {'z': dict(aux, pump_operating_hours=[200.]+[0.]*11)}}
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['references']['classification']['reference_primary_accounting_kwh']['auxiliary'] == pytest.approx(7.4)
    req = result['references']['requirement']
    assert req['reference_primary_accounting_kwh']['auxiliary'] == pytest.approx(12.8)
    assert req['reference_primary_accounting_kwh']['heating'] == pytest.approx(1300*8.76)
    assert req['heating_auxiliary_audit']['z']['pump_electricity_kwh'][0] == pytest.approx(10.8)
    vacant_case = copy.deepcopy(body)
    for physical in (vacant_case['actual'], vacant_case['classification']['building'],
                     vacant_case['requirement']['building']):
        room = physical['zones']['z']
        room['unoccupied_months'] = [dict(room['operation'][0], fraction=.25, heating_setpoint_c=12.,
            source_basis=basis, system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    vacant = vacant_case['reference_heating_auxiliary']['classification']['z']
    vacant['unoccupied_full_month_operation'] = {'1': dict(pump_base_w=40.,
        pump_full_month_operating_hours=50., other_full_month_auxiliary_electricity_kwh=0.)}
    checked = client.post('/api/penb/monthly-comparison', json=vacant_case)
    assert checked.status_code == 200, checked.text
    vacancy_ref = checked.json()['references']
    assert vacancy_ref['classification']['reference_primary_accounting_kwh']['auxiliary'] == pytest.approx(5.82)
    assert vacancy_ref['requirement']['reference_primary_accounting_kwh']['auxiliary'] == pytest.approx(12.8)
    from backend.penb_document import _monthly_reference_auxiliary_matches
    audits = {purpose: ref['heating_auxiliary_audit'] for purpose, ref in vacancy_ref.items()}
    reference_months = {role: copy.deepcopy(vacancy_ref[purpose]['building']['delivered_energy']['monthly'])
                        for purpose, role in (('classification', 'reference'), ('requirement', 'reference_requirement'))}
    assert _monthly_reference_auxiliary_matches(audits, vacancy_ref, reference_months)
    reference_months['reference'][0]['auxiliary_kwh_by_service']['heating'] -= 1.
    reference_months['reference'][1]['auxiliary_kwh_by_service']['heating'] += 1.
    assert not _monthly_reference_auxiliary_matches(audits, vacancy_ref, reference_months)
    from backend.penb_monthly_project import _reference_heating_auxiliary_sources
    comparison = monthly.Comparison.model_validate(vacant_case)
    assert not _reference_heating_auxiliary_sources(comparison, None)['verified']
    reviewed = {'source_hashes': {'reference-pump-design': basis['sha256']}}
    review = _reference_heating_auxiliary_sources(comparison, reviewed)
    assert review['verified'] and review['by_purpose']['requirement']['z']['matched_reviewed_source']
    with pytest.raises(ValueError, match='originál v přezkoumaných'):
        _reference_heating_auxiliary_sources(comparison, {'source_hashes': {}})
    vacant['unoccupied_full_month_operation']['1']['pump_full_month_operating_hours'] = 900.
    assert client.post('/api/penb/monthly-comparison', json=vacant_case).status_code == 422
    body['reference_heating_auxiliary'].pop('requirement')
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    body.pop('reference_heating_auxiliary')
    body['reference_efficiencies'] = dict(source_basis=basis,
        method='annex_1_table_1_heating_inside_system_boundary_and_dhw_generation')
    reference_services = body['classification']['building']['zones']['z']['services']
    reference_services['heating']['auxiliary_electricity_kwh'] = [10.]+[0.]*11
    reference_services['dhw'] = dict(supply=dict(reference_services['heating']),
        drawn_l=[1000.]+[0.]*11, temperature_lift_k=40.,
        unrecovered_storage_and_distribution_kwh=[5.]+[0.]*11)
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    for matched in (building, requirement):
        matched['zones']['z']['services']['dhw'] = copy.deepcopy(reference_services['dhw'])
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    ref = response.json()['references']['classification']
    heating = 1100*8.76/(.92*.90*.88)
    water = (1000*4.18*40/3600+5)/.88
    assert ref['reference_primary_accounting_kwh'] == pytest.approx(
        dict(heating=heating, dhw=water, auxiliary=20.))
    assert ref['primary']['nonrenewable_primary_reference_kwh'] == pytest.approx(.6*(heating+water+2.1*20))
    assert ref['building']['delivered_energy']['annual_delivered_kwh'] == pytest.approx(heating+water+20.)
    indicators = response.json()['indicators']
    assert indicators['heating']['reference_kwh_m2a'] == pytest.approx((heating+10.)/110)
    assert indicators['dhw']['reference_kwh_m2a'] == pytest.approx((water+10.)/110)
    assert 'lighting' not in indicators and 'ventilation' not in indicators
    inventory = dict(source_basis=basis, storage_volume_l=400., inside_pipe_length_m=10.,
        operating_boundary='continuously_hot_storage_and_inside_distribution_no_recovery')
    body['reference_efficiencies']['dhw_loss_inventory'] = {'z': inventory}
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    for matched in (classification, requirement):
        matched['zones']['z']['services']['dhw']['unrecovered_storage_and_distribution_kwh'] = [0.]*12
    for volume, factor in [(400., 7.), (401., 5.)]:
        inventory['storage_volume_l'] = volume
        response = client.post('/api/penb/monthly-comparison', json=body)
        assert response.status_code == 200, response.text
        ref = response.json()['references']['classification']
        losses = ref['water_loss_audit']
        assert losses['storage_wh_l_day'] == factor
        assert losses['zones']['z']['storage_kwh'][1] == pytest.approx(volume*factor*28/1000)
        assert losses['zones']['z']['inside_distribution_kwh'][0] == pytest.approx(10*150*31/1000)
        assert ref['reference_primary_accounting_kwh']['dhw'] == pytest.approx(
            (1000*4.18*40/3600+(volume*factor+10*150)*365/1000)/.88)
    inventory.update(operating_boundary='continuously_hot_storage_and_draw_only_distribution_no_recovery',
        outside_pipe_length_m=25.,monthly_draw_hours=[31.]+[0.]*11)
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    for side in response.json()['references'].values():
        zone_loss=side['water_loss_audit']['zones']['z']
        assert zone_loss['inside_distribution_kwh'] == pytest.approx([10*150*31/24000]+[0.]*11)
        assert zone_loss['outside_pipe_length_m']==25. and not any(zone_loss['outside_distribution_kwh'])
        assert sum(zone_loss['storage_kwh'])==pytest.approx(401*5*365/1000)
    inventory['monthly_draw_hours']=[31.,1.]+[0.]*10
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    inventory['monthly_draw_hours']=[745.]+[0.]*11
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    inventory['monthly_draw_hours']=[31.]+[0.]*11
    before_recovery=response.json()
    inventory.update(operating_boundary='continuously_hot_storage_and_draw_only_distribution_with_recovery',
        recovery_basis=basis,storage_recovery_by_zone={'z':.4},inside_distribution_recovery_by_zone={'z':.2})
    response=client.post('/api/penb/monthly-comparison',json=body)
    assert response.status_code==200,response.text
    recovered_january=401*5*31/1000*.4+10*150*31/24000*.2
    for role,side in response.json()['references'].items():
        assert side['building']['zones']['z']['monthly'][0]['recoverable_dhw_internal_gain_kwh']==pytest.approx(recovered_january)
        original=before_recovery['references'][role]
        assert side['reference_primary_accounting_kwh']['dhw']==pytest.approx(original['reference_primary_accounting_kwh']['dhw'])
        assert side['reference_primary_accounting_kwh']['heating']<original['reference_primary_accounting_kwh']['heating']
    inventory['inside_distribution_recovery_by_zone']={'wrong':.2}
    assert client.post('/api/penb/monthly-comparison',json=body).status_code==422
    inventory['inside_distribution_recovery_by_zone']={'z':.2}
    body['reference_lighting'] = {'z': dict(source_basis=basis,
        method='monthly_reference_lighting_from_typical_use_day_and_night',
        lit_area_m2=90., illuminance_lx=200.,
        daylight_operating_hours=[100.]+[0.]*11, night_operating_hours=[50.]+[0.]*11)}
    raw['services']['lighting'] = dict(source_basis=basis, electricity_kwh=[30.]+[0.]*11,
                                      usable_heat_fraction=.6)
    for residential, factor, daylight in [(False, 1.1, 1.), (True, 1.7, .8)]:
        body['zones']['z']['residential'] = residential
        response = client.post('/api/penb/monthly-comparison', json=body)
        assert response.status_code == 200, response.text
        ref = response.json()['references']['classification']
        energy = 90*.032*200*factor*(100*daylight+50)/1000
        assert ref['reference_primary_accounting_kwh']['lighting'] == pytest.approx(energy)
        indicator = response.json()['indicators']['lighting']
        assert indicator['reference_kwh_m2a'] == pytest.approx(energy/110)
        assert indicator['actual_kwh_m2a'] == pytest.approx(30./110)
        assert indicator['energy_class'] == 'A'
        assert ref['building']['zones']['z']['monthly'][0]['internal_kwh'] == pytest.approx(.8*energy+recovered_january)
        assert ref['lighting_audit']['z']['electricity_kwh'][1:] == [0.]*11
    reference_services['lighting'] = copy.deepcopy(raw['services']['lighting'])
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    reference_services['lighting'] = None
    for side in ('actual', 'classification', 'requirement'):
        target = body[side] if side == 'actual' else body[side]['building']
        z = target['zones']['z']
        z['unoccupied_months'] = [dict(z['operation'][0], fraction=.25, heating_setpoint_c=12.,
            source_basis=basis, system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    body['reference_lighting']['z']['unoccupied_full_month_hours'] = {1: dict(daylight_h=20., night_h=10.)}
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    power = 90*.032*200*1.7
    expected = power*(.75*(.8*100+50)+.25*(.8*20+10))/1000
    for ref in response.json()['references'].values():
        assert ref['reference_primary_accounting_kwh']['lighting'] == pytest.approx(expected)
        assert ref['lighting_audit']['z']['electricity_kwh'][0] == pytest.approx(expected)
        assert ref['building']['zones']['z']['monthly'][0]['lighting_internal_kwh'] == pytest.approx(.8*expected)
    occupant=copy.deepcopy(body)
    occupant['zones']['z']['lighting_user_decision_basis']=basis
    assert client.post('/api/penb/monthly-comparison',json=occupant).status_code==422
    occupant['actual']['zones']['z']['services']['lighting']=None
    response=client.post('/api/penb/monthly-comparison',json=occupant)
    assert response.status_code==200,response.text
    result=response.json()
    assert result['actual_reference_lighting_audit']['z']['electricity_kwh'][0]==pytest.approx(expected)
    assert result['indicators']['lighting']['actual_kwh_m2a']==pytest.approx(expected/110.)
    assert result['actual']['zones']['z']['monthly'][0]['lighting_internal_kwh']==pytest.approx(.8*expected)
    missing_spec=copy.deepcopy(occupant)
    del missing_spec['zones']['z']['lighting_user_decision_basis']
    missing_spec['zones']['z']['lighting_new_building_no_spec_basis']=basis
    assert client.post('/api/penb/monthly-comparison',json=missing_spec).status_code==422
    missing_spec['requirement_regime']='nzeb_2022'
    assert client.post('/api/penb/monthly-comparison',json=missing_spec).status_code==422
    missing_spec['lighting_new_building_route']=dict(method='CZ264:2024-explicit-requirement-route',
        source_basis=basis,purpose='new_building_from_2022',exemptions_claimed=False)
    response=client.post('/api/penb/monthly-comparison',json=missing_spec)
    assert response.status_code==200,response.text
    result=response.json()
    lighting=result['actual_reference_lighting_audit']['z']
    assert lighting['new_building_no_spec_source_basis']==basis
    assert lighting['electricity_kwh'][0]==pytest.approx(expected)
    assert result['indicators']['lighting']['actual_kwh_m2a']==pytest.approx(expected/110.)
    assert result['actual']['zones']['z']['monthly'][0]['lighting_internal_kwh']==pytest.approx(.8*expected)
    del occupant['reference_lighting']
    assert client.post('/api/penb/monthly-comparison',json=occupant).status_code==422
    body['reference_lighting']['z']['unoccupied_full_month_hours'][1]['night_h'] = 740.
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    body['reference_lighting']['z']['unoccupied_full_month_hours'][1]['night_h'] = 10.
    for side in ('actual', 'classification', 'requirement'):
        target = body[side] if side == 'actual' else body[side]['building']
        target['zones']['z']['services']['dhw']['unoccupied_full_month_drawn_l'] = {1: 0.}
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    for ref in response.json()['references'].values():
        zone_result = ref['building']['zones']['z']
        water = zone_result['dhw_thermal_operands']
        assert water['drawn_l'][0] == 750.
        assert water['useful_draw_kwh'][0] == pytest.approx(750*4.18*40/3600)
        assert zone_result['monthly'][0]['recoverable_dhw_internal_gain_kwh'] == pytest.approx(recovered_january)
    inventory['unoccupied_full_month_draw_hours'] = {1: 0.}
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    for ref in response.json()['references'].values():
        zone_result = ref['building']['zones']['z']
        modes = zone_result['monthly'][0]['occupancy_modes']
        assert ref['water_loss_audit']['zones']['z']['inside_distribution_operating_hours'][0] == pytest.approx(23.25)
        assert modes['occupied']['recoverable_dhw_internal_gain_kwh'] == pytest.approx(recovered_january)
        assert modes['unoccupied']['recoverable_dhw_internal_gain_kwh'] == pytest.approx(401*5*31/1000*.4)
    inventory['unoccupied_full_month_draw_hours'][1] = 1.
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    inventory['unoccupied_full_month_draw_hours'][1] = 0.
    # Derived reference losses retain the same separate storage and pipe
    # operands in the reference audit and in each pump concurrency balance.
    pump = dict(id='reference DHW pump', source_basis=basis, electrical_power_w=[0.]*12,
        operating_hours=[0.]*12, to_water_fraction=.5, to_room_fraction=0.,
        occupancy_water_heat_boundary='documented_concurrent_dhw_demand_without_inter_mode_storage',
        unoccupied_full_month_operation={1: dict(source_basis=basis, electrical_power_w=100., operating_hours=80.)})
    for matched in (classification, requirement):
        matched['dhw_pumps_by_owner'] = {'z': [pump]}
        matched['zones']['z']['services']['dhw']['supply']['auxiliary_electricity_kwh'] = [0.]*12
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 200, response.text
    storage = 401*5*31/1000
    occupied_pipe = 10*150*31/24000
    occupied_need = 1000*4.18*40/3600+storage+occupied_pipe
    vacant_need = storage-4.
    for ref in response.json()['references'].values():
        losses = ref['water_loss_audit']['zones']['z']['occupancy_mode_losses']['1']
        assert losses['occupied'] == pytest.approx(dict(storage_kwh=storage,
            inside_distribution_kwh=occupied_pipe, gross_loss_kwh=storage+occupied_pipe, electric_trace_kwh=0.))
        assert losses['unoccupied'] == pytest.approx(dict(storage_kwh=storage,
            inside_distribution_kwh=0., gross_loss_kwh=storage, electric_trace_kwh=0.))
        result = ref['building']['zones']['z']['dhw_thermal_operands']
        assert result['reference_full_month_loss_modes']['1'] == losses
        modes = result['pump_occupancy_mode_thermal_balance']['1']
        assert modes['occupied']['generator_need_kwh'] == pytest.approx(occupied_need)
        assert modes['unoccupied']['generator_need_kwh'] == pytest.approx(vacant_need)
        assert result['generator_need_kwh'][0] == pytest.approx(.75*occupied_need+.25*vacant_need)
        assert ref['building']['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw'] == pytest.approx(
            {'gas': (.75*occupied_need+.25*vacant_need)/.88, 'electricity': 2.})
    inventory['storage_volume_l'] = 0.
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 422 and 'při neobsazenosti' in response.text
    inventory['storage_volume_l'] = 401.
    for matched in (classification, requirement):
        del matched['dhw_pumps_by_owner']
        matched['zones']['z']['services']['dhw']['supply']['auxiliary_electricity_kwh'] = [10.]+[0.]*11
    zero_loss = dict(gross_loss_kwh=0., electric_trace_kwh=0.)
    reference_water = classification['zones']['z']['services']['dhw']
    reference_water['documented_full_month_loss_modes'] = {1: dict(source_basis=basis,
        occupied=zero_loss, unoccupied=zero_loss, monthly_electric_trace_kwh=0.)}
    response = client.post('/api/penb/monthly-comparison', json=body)
    assert response.status_code == 422 and 'patří pouze hodnocené budově' in response.text
    del reference_water['documented_full_month_loss_modes']
    body['actual']['zones']['z']['unoccupied_months'][0]['fraction'] = 1.
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422
    body['actual']['zones']['z']['unoccupied_months'][0]['fraction'] = .25
    body['classification']['building']['zones']['z']['surfaces'][0]['area_m2'] = 99
    assert client.post('/api/penb/monthly-comparison', json=body).status_code == 422


def monthly_project_case(project_id):
    from backend import penb_exchange
    from test_penb import complete, demo_document

    project = complete(demo_document(project_id), dhw=dict(installed=False))
    audit = penb_exchange.geometry_exchange(project)['audit']
    raw = zone().model_dump()
    basis = raw['parameter_basis']
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=dict(source_basis=basis, carrier='gas', efficiency=.9,
                     input_boundary='delivered_energy_net_calorific_value_for_fuels',
                     auxiliary_electricity_kwh=[0.]*12), dhw=None, lighting=None)
    building = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=basis, temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={q['zone_id']: dict(raw, floor_area_m2=q['internal_floor_area_m2'], surfaces=[]) for q in audit['zone_quantities']},
        partitions=[])
    faces = {}
    pairs = set()
    for face in audit['surfaces']:
        zid = face['space_ids'][0]
        if face['boundary'] == 'Outdoors':
            faces[face['source_surface']] = zid
            if face['opaque_area_m2'] > 1e-8:
                building['zones'][zid]['surfaces'].append(dict(raw['surfaces'][0],
                    id=face['source_surface'], area_m2=face['opaque_area_m2']))
        elif face['boundary'] == 'Surface':
            pairs.add(tuple(sorted(face['space_ids'])))
    for opening in audit['openings']:
        zid = faces.get(opening['parent_surface'])
        if zid is not None:
            building['zones'][zid]['surfaces'].append(dict(raw['surfaces'][0],
                id=opening['source_opening'], area_m2=opening['area_m2'],
                kind='window' if opening['kind']=='Window' else 'opaque'))
    building['partitions'] = [dict(zone_a=a, zone_b=b, conductance_w_k=20., source_basis=basis)
                              for a, b in sorted(pairs)]
    comparison = dict(method='monthly-declared-czech-reference-comparison-v1', actual=building,
        classification=dict(source_basis=basis, building=copy.deepcopy(building)),
        zones={zid: dict(source_basis=basis, residential=False, energy_reference_area_m2=30.)
               for zid in building['zones']})
    return project, audit, raw, comparison, faces


def reviewed_monthly_body(project, audit, comparison, basis):
    from backend import source_data
    from backend.penb_monthly_project import Inputs

    inputs = Inputs.model_validate(dict(geometry_sha256=audit['xml_sha256'], comparison=comparison)).model_dump(mode='json')
    path = '/penb/monthly_source_cases/fitout'
    project = project.model_copy(update={'penb': dict(project.penb, monthly_source_cases={'fitout': inputs})})
    ref = dict(fact_id='fitout', target_path=path, asset_sha256=basis['sha256'], locator='Monthly typical use and fitout')
    project = source_data.record(project, source_data.Record(revision=project.revision, facts=[
        dict(id=ref['fact_id'], subject='Synthetic monthly typical use', property='whole_monthly_case',
            status='documented', value=inputs, unit='JSON', scope='whole_building', disposition='use',
            source_refs=[dict(asset_id='profile-input', page=1, locator='Test operating hours', method='text')],
            targets=[path], note='Synthetic source for the future service handoff.')],
        pages=[dict(asset_id='profile-input', page=1, status='extracted', method='text',
            note='Reviewed synthetic monthly operating hours.', fact_ids=[ref['fact_id']])]))
    return project, dict(inputs, revision=project.revision, source_ref=ref)


@pytest.mark.parametrize('mode', ['operating_design', 'annual_total', 'systems'])
def test_project_annual_lighting_separates_monthly_heat_electricity_and_references(
        monkeypatch, tmp_path, mode):
    from backend import store
    from test_penb_declared_profiles import register_profile_source

    project, audit, _, comparison, _ = monthly_project_case('monthly-annual-lighting')
    basis, source = register_profile_source(project, tmp_path, monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt', pages=1)
    zid = next(iter(comparison['zones']))
    comparison['requirement'] = copy.deepcopy(comparison['classification'])
    comparison['requirement_regime'] = 'nzeb_2022'
    comparison['reference_lighting'] = {zid: dict(source_basis=basis,
        method='monthly_reference_lighting_from_typical_use_day_and_night',
        lit_area_m2=10., illuminance_lx=300.,
        daylight_operating_hours=[100.]*12, night_operating_hours=[60.]*12)}
    lighting = dict(method='typical_use_annual_lighting_redistributed', source_basis=basis,
        redistribution_source_basis=basis, monthly_redistribution=[1.5, .5]+[1.]*10,
        usable_heat_fraction=.75)
    if mode != 'operating_design':
        lighting['annual_electricity_kwh'] = 120.
        comparison['reference_lighting'][zid].update(
            monthly_redistribution=[.5, 1.5]+[1.]*10, redistribution_source_basis=basis)
    else:
        # 200 W × 0.8 × 0.5 × (0.5 × 1000 h + 750 h) + 20 kWh.
        lighting['operating_design'] = dict(power_w=200., constant_illuminance_factor=.8,
            occupancy_factor=.5, daylight_factor=.5, daylight_hours=1000.,
            night_hours=750., auxiliary_electricity_kwh=20.)
    if mode == 'systems':
        lighting = dict(method='independent_monthly_lighting_systems', systems=dict(
            main=dict(lighting, lit_area_m2=5.),
            window=dict(lighting, lit_area_m2=5., usable_heat_fraction=.2, annual_electricity_kwh=60.,
                        monthly_redistribution=[.5, 1.5]+[1.]*10)))
        reference = comparison['reference_lighting'][zid]
        comparison['reference_lighting'][zid] = dict(method='independent_monthly_reference_lighting_systems',
            source_basis=basis, systems=dict(main=dict(reference, lit_area_m2=5.),
                window=dict(reference, lit_area_m2=5., monthly_redistribution=[1.]*12,
                    daylight_operating_hours=[80.]*12, night_operating_hours=[0.]*12)))
    comparison['actual']['zones'][zid] = copy.deepcopy(comparison['actual']['zones'][zid])
    comparison['actual']['zones'][zid]['services']['lighting'] = lighting
    project, body = reviewed_monthly_body(project, audit, comparison, basis)
    monkeypatch.setattr(store, 'get', lambda project_id: project)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/projects/monthly-annual-lighting/penb/monthly-comparison'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    expected = [17.5, 12.5]+[15.]*10 if mode == 'systems' else [15., 5.]+[10.]*10
    heat = [11.75, 5.25]+[8.5]*10 if mode == 'systems' else [v*.75 for v in expected]
    actual = result['actual']['zones'][zid]
    assert [row['lighting_electricity_kwh'] for row in actual['monthly']] == expected
    assert [row['internal_kwh'] for row in actual['monthly']] == heat
    assert result['actual']['delivered_energy']['annual_carrier_kwh_by_service']['lighting']['electricity'] == sum(expected)
    for role in ('classification', 'requirement'):
        ref = result['references'][role]['building']
        reference_months = [row['lighting_electricity_kwh'] for row in ref['zones'][zid]['monthly']]
        assert reference_months[0] == pytest.approx(16.896 if mode == 'operating_design' else 8.448)
        assert sum(reference_months) == pytest.approx(12*(12.672 if mode == 'systems' else 16.896))
    handoff = result['protocol_data']['module_4_annual_lighting_handoff'][zid]
    assert handoff['monthly_electricity_kwh'] == expected
    if mode == 'systems':
        assert handoff['systems']['main']['input']['redistribution_source_basis'] == basis
        refs = result['protocol_data']['module_4_reference_lighting_redistribution']
        assert set(refs['classification'][zid]['systems']) == {'main', 'window'}
        wrong_areas = copy.deepcopy(body)
        wrong_areas['comparison']['reference_lighting'][zid]['systems']['window']['lit_area_m2'] = 6.
        assert client.post(url, json=wrong_areas).status_code == 422
    else:
        assert handoff['input']['redistribution_source_basis'] == basis
    assert client.post(url+'/verify', json=dict(request=body,
        protocol_sha256=result['protocol_sha256'])).json()['protocol_reproduced']

    unbound = dict(body)
    unbound.pop('source_ref')
    rejected = client.post(url, json=unbound)
    assert rejected.status_code == 422
    assert 'přezkoumané podklady' in rejected.text
    missing_reference = copy.deepcopy(body)
    missing_reference['comparison'].pop('reference_lighting')
    assert client.post(url, json=missing_reference).status_code == 422
    bad_weights = copy.deepcopy(body)
    bad_lighting = bad_weights['comparison']['actual']['zones'][zid]['services']['lighting']
    if mode == 'systems':
        bad_lighting = bad_lighting['systems']['main']
    bad_lighting['monthly_redistribution'][0] = 1.
    assert client.post(url, json=bad_weights).status_code == 422


def test_project_monthly_lighting_preserves_distinct_vacancy_modes_and_reference_schedules(monkeypatch, tmp_path):
    from backend import store
    from test_penb_declared_profiles import register_profile_source

    project, audit, _, comparison, _ = monthly_project_case('monthly-lighting-vacancy')
    basis, source = register_profile_source(project, tmp_path, monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt', pages=1)
    zid = next(iter(comparison['zones']))
    actual = comparison['actual']['zones'][zid] = copy.deepcopy(comparison['actual']['zones'][zid])
    occupied = dict(actual['operation'][0], fraction=.25, heating_setpoint_c=12., source_basis=basis,
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')
    comparison['classification']['building']['zones'][zid]['unoccupied_months'] = [occupied]
    for building in (comparison['actual'], comparison['classification']['building']):
        building.update(temperature_boundary='documented_joint_occupancy_calendar',
            occupancy_calendar=[dict(month=1, source_basis=basis, states=[
                dict(fraction=.75, unoccupied_zones=[]), dict(fraction=.25, unoccupied_zones=[zid])])])
    comparison['requirement'] = copy.deepcopy(comparison['classification'])
    comparison['requirement_regime'] = 'nzeb_2022'
    actual['unoccupied_months'] = [dict(occupied,
        system_gain_boundary='separate_lighting_same_monthly_average_recovered_system_heat')]
    series = dict(method='monthly_lighting_system_from_declared_series', source_basis=basis, lit_area_m2=5.)
    actual['services']['lighting'] = dict(method='independent_monthly_lighting_systems', systems=dict(
        main=dict(series, electricity_kwh=[100.]*12, usable_heat_fraction=.8,
            unoccupied_full_month_electricity_kwh={1: 20.}),
        standby=dict(series, electricity_kwh=[40.]*12, usable_heat_fraction=.25),
        annual=dict(method='typical_use_annual_lighting_redistributed', source_basis=basis,
            redistribution_source_basis=basis, monthly_redistribution=[1.]*12,
            lit_area_m2=3., annual_electricity_kwh=60., usable_heat_fraction=.5)))
    ref = dict(method='monthly_reference_lighting_from_typical_use_day_and_night', source_basis=basis,
        lit_area_m2=5., illuminance_lx=300., daylight_operating_hours=[100.]*12, night_operating_hours=[60.]*12)
    comparison['reference_lighting'] = {zid: dict(method='independent_monthly_reference_lighting_systems',
        source_basis=basis, systems=dict(
            main=dict(ref, unoccupied_full_month_hours={1: dict(daylight_h=20., night_h=10.)}),
            standby=dict(ref, daylight_operating_hours=[80.]*12, night_operating_hours=[0.]*12),
            annual=dict(ref, lit_area_m2=3., daylight_operating_hours=[50.]*12, night_operating_hours=[0.]*12)))}
    project, body = reviewed_monthly_body(project, audit, comparison, basis)
    monkeypatch.setattr(store, 'get', lambda project_id: project)
    url = '/api/projects/monthly-lighting-vacancy/penb/monthly-comparison'
    with TestClient(app, base_url='http://127.0.0.1:8765') as client:
        response = client.post(url, json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        actual = result['actual']['zones'][zid]
        jan, feb = actual['monthly'][:2]
        # Each system contributes its own heat fraction in each mode. A single
        # blended fraction for the whole zone would not preserve these values.
        assert [state['balance']['lighting_internal_kwh'] for state in jan['occupancy_states']] == pytest.approx([92.5, 28.5])
        assert jan['lighting_internal_kwh'] == pytest.approx(.75*92.5+.25*28.5)
        assert jan['lighting_electricity_kwh'] == pytest.approx(.75*145+.25*65)
        assert feb['lighting_electricity_kwh'] == pytest.approx(145.)
        assert result['actual']['monthly'][0]['interzone_residual_kwh'] == pytest.approx(0.)
        occupied, vacant = (state['balance'] for state in jan['occupancy_states'])
        assert jan['heating_need_kwh'] == pytest.approx(.75*occupied['heating_need_kwh']+.25*vacant['heating_need_kwh'])
        delivered = result['actual']['delivered_energy']
        assert delivered['monthly'][0]['carrier_kwh_by_service']['lighting']['electricity'] == pytest.approx(125.)
        assert delivered['annual_carrier_kwh_by_service']['lighting']['electricity'] == pytest.approx(125.+11*145.)
        handoff = result['protocol_data']['module_4_annual_lighting_handoff'][zid]
        assert handoff['systems']['main']['monthly_electricity_kwh'][0] == pytest.approx(80.)
        assert handoff['systems']['main']['occupied_full_month_electricity_kwh'][0] == pytest.approx(100.)
        assert handoff['monthly_electricity_kwh'][0] == pytest.approx(125.)
        assert handoff['monthly_heat_gains_kwh'][0] == pytest.approx(76.5)
        for purpose in ('classification', 'requirement'):
            reference = result['references'][purpose]
            month = reference['building']['zones'][zid]['monthly'][0]
            # 52.8 W for each five square metre section and 31.68 W for the
            # last section; this is the non-residential national convention.
            expected = (52.8*(.75*160+.25*30+80)+31.68*50)/1000
            assert month['lighting_electricity_kwh'] == pytest.approx(expected)
            assert month['lighting_internal_kwh'] == pytest.approx(expected*.8)
            audit_row = result['protocol_data']['module_4_reference_lighting_redistribution'][purpose][zid]
            assert audit_row['electricity_kwh'][0] == pytest.approx(expected)
            assert audit_row['systems']['main']['unoccupied_full_month_electricity_kwh']['1'] == pytest.approx(52.8*.030)
        assert client.post(url+'/verify', json=dict(request=body,
            protocol_sha256=result['protocol_sha256'])).json()['protocol_reproduced']

        invalid = copy.deepcopy(body)
        invalid['comparison']['actual']['zones'][zid]['services']['lighting']['systems']['main'][
            'unoccupied_full_month_electricity_kwh']['2'] = 20.
        reject = client.post(url, json=invalid)
        assert reject.status_code == 422 and 'deklarované měsíce neobsazenosti' in reject.text


def test_project_monthly_dhw_combines_documented_draws_before_losses_and_generation(monkeypatch, tmp_path):
    from backend import penb, store
    from test_penb_declared_profiles import register_profile_source

    project, audit, _, comparison, _ = monthly_project_case('monthly-dhw-demands')
    records = penb.input_map(project)
    records['dhw']['value'] = dict(installed=True, details='Synthetic monthly draw control')
    project = penb.save_inputs(project, penb.Configuration(revision=project.revision, inputs=list(records.values())))
    basis, source = register_profile_source(project, tmp_path, monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt', pages=1)
    zid = next(iter(comparison['zones']))
    comparison['actual']['zones'][zid] = copy.deepcopy(comparison['actual']['zones'][zid])
    supply = comparison['actual']['zones'][zid]['services']['heating']
    water = dict(supply=dict(supply, carrier='electricity', efficiency=.8), temperature_lift_k=40.,
                 unrecovered_storage_and_distribution_kwh=[5.]+[0.]*11)
    draws = [500., 1100.]+[0.]*10
    comparison['actual']['zones'][zid]['services']['dhw'] = dict(water, demands=dict(
        showers=dict(method='annual_volume', source_basis=basis, annual_volume_l=1200.,
                     monthly_shares=[.25, .75]+[0.]*10),
        cleaning=dict(method='specific_daily_volume', source_basis=basis, unit='pracoviště',
                      units=2., litres_per_unit_per_day=10., operating_days=[10, 10]+[0]*10)))
    ref_zones = comparison['classification']['building']['zones']
    ref_zones[zid] = copy.deepcopy(ref_zones[zid])
    ref_zones[zid]['services']['dhw'] = dict(water, drawn_l=draws)
    comparison['requirement'] = copy.deepcopy(comparison['classification'])
    comparison['requirement_regime'] = 'nzeb_2022'
    project, body = reviewed_monthly_body(project, audit, comparison, basis)
    monkeypatch.setattr(store, 'get', lambda project_id: project)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/projects/monthly-dhw-demands/penb/monthly-comparison'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    useful = 500.*4.18*40./3600
    assert result['actual']['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']['electricity'] == (
        pytest.approx((useful+5.)/.8))
    for role in ('classification', 'requirement'):
        zone = result['references'][role]['building']['zones'][zid]
        assert zone['dhw_thermal_operands']['useful_draw_kwh'][0] == pytest.approx(useful)
    handoff = result['protocol_data']['dhw_loss_operands_by_case']['actual']['thermal_operands_by_owner'][zid]
    assert handoff['module_4_water_demand']['drawn_l'] == draws
    assert set(handoff['module_4_water_demand']['demands']) == {'cleaning', 'showers'}
    assert client.post(url+'/verify', json=dict(request=body,
        protocol_sha256=result['protocol_sha256'])).json()['protocol_reproduced']

    missing_source = dict(body)
    missing_source.pop('source_ref')
    rejected = client.post(url, json=missing_source)
    assert rejected.status_code == 422 and 'přezkoumané podklady' in rejected.text
    wrong_calendar = copy.deepcopy(body)
    wrong_calendar['comparison']['actual']['zones'][zid]['services']['dhw']['demands']['cleaning']['operating_days'][1] = 29
    rejected = client.post(url, json=wrong_calendar)
    assert rejected.status_code == 422 and 'počet dní v měsíci' in rejected.text
    wrong_reference = copy.deepcopy(body)
    wrong_reference['comparison']['requirement']['building']['zones'][zid]['services']['dhw']['drawn_l'][0] = 501.
    rejected = client.post(url, json=wrong_reference)
    assert rejected.status_code == 422 and 'shodný měsíční odběr' in rejected.text


@pytest.mark.parametrize('mechanical', [False, True])
def test_project_monthly_future_lighting_matches_both_references_and_proof(monkeypatch, tmp_path, mechanical):
    from io import BytesIO
    from pypdf import PdfReader
    from backend import penb, store
    from backend.penb_monthly_project import _monthly_future_fitout
    from test_penb_declared_profiles import register_profile_source
    from test_penb_future_fitout import scope

    project, audit, _, comparison, _ = monthly_project_case('monthly-future-lighting')
    basis, source = register_profile_source(project, tmp_path, monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt', pages=1)
    zid = next(iter(comparison['zones']))
    records = penb.input_map(project)
    zone_data = records['zones']['value']
    assignment = next(row for row in zone_data['assignments'] if row['zone_id'] == zid)
    assignment['profile_id'] = 'Adm1'
    records['profiles']['value']['profile_ids'].append('Adm1')
    future_services = dict(lighting=dict(status='unspecified'), heating=dict(status='specified'))
    if mechanical:
        future_services['ventilation'] = dict(status='unspecified',
            fan_design=dict(nominal_flow_m3_h=160., fan_count=2, source_basis=basis))
        records['ventilation']['value']['mode'] = 'mechanical'
        comparison['zones'][zid]['hygienic_airflow'] = dict(source_basis=basis, occupied_m3_h=[50.]*12)
        for case in (comparison['actual'], comparison['classification']['building']):
            zone = case['zones'][zid]
            zone['fans'] = dict(source_basis=basis, count=2, specific_power_ws_m3=1500., control_factor=.7,
                flow_boundary='each_fan_moves_the_declared_mean_mechanical_flow')
            zone['operation'] = [dict(row, mechanical_flow_m3_h=50., heat_recovery_efficiency=.3)
                                  for row in zone['operation']]
    zone_data['calculation'] = {'zones': {zid: dict(profile_id='Adm1',
        mechanical_ventilation=mechanical, future_fitout=scope(basis, **future_services))}}
    project = penb.save_inputs(project, penb.Configuration(revision=project.revision, inputs=list(records.values())))
    assert penb.required_timestep(project) == 'monthly_or_hourly'
    assert 'future_fitout' not in penb.monthly_unsupported_systems(project)
    comparison['zones'][zid]['future_fitout_lighting'] = dict(intended_profile_id='Adm1', source_basis=basis)
    comparison['actual']['zones'][zid]['profile_basis'] = basis
    comparison['classification']['building']['zones'][zid]['profile_basis'] = basis
    comparison['requirement'] = copy.deepcopy(comparison['classification'])
    comparison['requirement_regime'] = 'nzeb_2022'
    comparison['reference_lighting'] = {zid: dict(source_basis=basis,
        method='monthly_reference_lighting_from_typical_use_day_and_night',
        lit_area_m2=10., illuminance_lx=300.,
        daylight_operating_hours=[100.]*12, night_operating_hours=[60.]*12)}
    project, body = reviewed_monthly_body(project, audit, comparison, basis)
    monkeypatch.setattr(store, 'get', lambda project_id: project)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/projects/monthly-future-lighting/penb/monthly-comparison'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    expected = 10. * .032 * 300. * 1.1 * 160. / 1000.
    roles = [result['actual'], *(result['references'][role]['building'] for role in ('classification','requirement'))]
    for role in roles:
        assert role['zones'][zid]['monthly'][0]['lighting_electricity_kwh'] == pytest.approx(expected)
        assert role['zones'][zid]['monthly'][0]['lighting_internal_kwh'] == pytest.approx(.8*expected)
        if mechanical:
            zone = role['zones'][zid]
            assert zone['fan_electricity']['monthly'][0]['actual_kwh'] == pytest.approx(2.*1500.*.7*50.*744./3600000.)
            assert zone['monthly'][0]['hve_w_k'] == pytest.approx(.33*50.*.7)
    handoff = result['protocol_data']['module_3_future_fitout_handoff'][zid]
    assert handoff['intended_profile_id'] == 'Adm1'
    assert handoff['original_assets'][0]['sha256'] == basis['sha256']
    assert result['protocol_data']['actual_reference_lighting_audit'][zid]['future_fitout_source_basis'] == basis
    verification = client.post(url+'/verify', json=dict(request=body, protocol_sha256=result['protocol_sha256']))
    assert verification.json()['protocol_reproduced']
    pdf = client.post(url+'/pdf', json=body)
    assert pdf.status_code == 200, pdf.text
    text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert 'Referenční výpočet budoucího osvětlení' in text
    assert zid not in result['zone_equipment']['lighting']['missing']
    if mechanical:
        fan_handoff = handoff['monthly_reference_ventilation']
        assert fan_handoff['roles'] == ['actual', 'classification', 'requirement']
        assert fan_handoff['fan_design']['nominal_flow_m3_h'] == 160.
        assert zid not in result['zone_equipment']['ventilation']['missing']
        assert 'Referenční výpočet budoucí VZT' in text
    bound = {'source_hashes': {'profile-input': basis['sha256']}}
    cmp = monthly.Comparison.model_validate(comparison)
    facts = cmp.zones[zid]
    for wrong in (None, facts.future_fitout_lighting.model_copy(update={'intended_profile_id':'Adm2'})):
        cmp.zones[zid] = facts.model_copy(update={'future_fitout_lighting':wrong})
        with pytest.raises(ValueError, match='neodpovídá doloženému rozsahu'):
            _monthly_future_fitout(project, cmp, penb.input_map(project), {zid:assignment}, bound)
    if mechanical:
        cmp.zones[zid] = facts
        cmp.actual.zones[zid].operation[0].heat_recovery_efficiency = .6
        with pytest.raises(ValueError, match='ZZT budoucí VZT'):
            _monthly_future_fitout(project, cmp, penb.input_map(project), {zid:assignment}, bound)


@pytest.mark.parametrize(('shared','outside','mixed'), [
    (False, False, None), (True, False, None), (False, True, None),
    (False, False, 'separate'), (False, False, 'same_tank'), (False, False, 'connected')])
def test_project_monthly_future_heating_and_water_reach_three_roles_and_report(monkeypatch, tmp_path, shared, outside, mixed):
    from io import BytesIO
    from pypdf import PdfReader
    from backend import penb, store
    from test_penb_declared_profiles import register_profile_source
    from test_penb_future_fitout import scope

    project, audit, _, comparison, _ = monthly_project_case('monthly-future-thermal')
    basis, source = register_profile_source(project, tmp_path, monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt', pages=1)
    owner, other, *_ = comparison['zones']
    recipients = (owner, other) if shared else (owner,)
    records = penb.input_map(project)
    zone_data = records['zones']['value']
    records['profiles']['value']['profile_ids'].append('Adm1')
    heat_aux = dict(source_basis=basis,pump_rated_power_w=13.6,pump_power_basis='control_adjusted_average',
        pump_control_factor=.68,regulation_power_w=2.,other_power_w=1.,operation='when_service_demand',operating_fraction=.5)
    water_aux = dict(source_basis=basis,pump_rated_power_w=10.,pump_control_factor=.8,regulation_power_w=1.,
        other_power_w=0.,operation='continuous',operating_fraction=.25)
    connected = mixed == 'connected'
    heat_design = dict(carrier='gas' if connected else 'pellets',auxiliary=heat_aux,distribution_boundary='outside' if outside else 'inside',
        indoor_distribution_recovery_fraction=0. if outside else .5)
    same_tank = mixed in ('same_tank', 'connected')
    future_volume = 450. if shared or same_tank else 300. if mixed else 400.
    water_design = dict(carrier='gas' if connected else 'electricity',auxiliary=water_aux,hot_c=60.,cold_c=10.,storage_l=future_volume,
        pipe_inside_m=8.,pipe_outside_m=2.,pipe_operation='draw_hours',storage_recovery_fraction=.25,
        indoor_pipe_recovery_fraction=.5)
    runtime = {'actual': [60.]*12, 'classification': [55.]*12, 'requirement': [65.]*12}
    zones = {}
    for i,zid in enumerate(recipients):
        next(row for row in zone_data['assignments'] if row['zone_id']==zid)['profile_id']='Adm1'
        water = dict(water_design)
        if shared:
            water['shared_storage'] = dict(id='TV-common',ambient_zone_id=other,
                standing_loss_share=[.4,.6][i],source_basis=basis)
        elif same_tank:
            water['shared_storage'] = dict(id='actual-tank',ambient_zone_id=other,
                standing_loss_share=2./3.,source_basis=basis)
        services = dict(dhw=dict(status='distribution_only' if connected else 'unspecified',dhw_design=water))
        operation = dict(dhw=dict(source_basis=basis,pipe_operating_hours=[40.]*12))
        if zid==owner:
            services['heating'] = dict(status='distribution_only',heating_design=heat_design)
            operation['heating'] = dict(source_basis=basis,auxiliary_operating_hours=runtime)
        if connected:
            for detail in operation.values():
                detail['existing_shared_generator'] = True
        comparison['zones'][zid]['future_fitout_thermal_operations'] = operation
        zones[zid] = dict(profile_id='Adm1',future_fitout=scope(basis,**services))
        for building in (comparison['actual'], comparison['classification']['building']):
            zone = building['zones'][zid]
            zone['profile_basis'] = basis
            zone['services'] = copy.deepcopy(zone['services'])
            zone['services']['heating'] = dict(zone['services']['heating'],source_basis=basis)
            if connected and building is comparison['actual']:
                zone['services']['heating']['efficiency'] = 1.
            zone['services']['dhw'] = dict(supply=dict(zone['services']['heating']),drawn_l=[200.]*12,
                temperature_lift_k=50.,unrecovered_storage_and_distribution_kwh=[0.]*12)
    if mixed:
        records['dhw']['value'].update(installed=True,details='Synthetic shared source and existing 150 litre store.')
        actual = comparison['actual']
        central = dict(id='actual-boiler',kind='boiler',carrier='gas',source_basis=basis,
            performance_basis='net_calorific_value',heating_performance=.8,dhw_performance=.9,
            heating_available_kw=12.,dhw_available_kw=6.,available_hours=.5,
            auxiliary_active_w=100.,auxiliary_standby_w=10.,standby_heating_fraction=.25)
        ports = [other, owner] if connected else [other]
        actual.update(shared_supply=dict(method='declared_performance_shared_time_budget',
            source_basis=basis,service_priority='dhw_first',sources=[central]),shared_standby_owner_zone=other,
            shared_service_zones=dict(source_basis=basis,heating=ports,dhw=ports),
            shared_generation_auxiliary_allocation=dict(source_basis=basis,active_services_by_month=['heating_and_dhw']*12))
        for building in (actual,comparison['classification']['building']):
            services = building['zones'][other]['services'] = copy.deepcopy(building['zones'][other]['services'])
            services['heating']['efficiency'] = 1. if building is actual else .9
            services['dhw'] = dict(supply=dict(services['heating']),drawn_l=[150.]*12,temperature_lift_k=50. if same_tank else 45.,
                unrecovered_storage_and_distribution_kwh=[8. if building is actual and not same_tank else 0.]*12)
        if same_tank:
            actual['dhw_loss_recovery_by_owner'] = {other:dict(source_basis=basis,
                gross_storage_and_distribution_loss_kwh=[8.]*12,recoverable_fraction_by_receiving_zone={other:.25})}
        ordinary_storage = dict(source_basis=basis,storage_volume_l=150.,inside_pipe_length_m=0.,
            operating_boundary='continuously_hot_storage_and_inside_distribution_no_recovery',
            physical_storage_shares=[dict(physical_storage_id='actual-tank',ambient_zone_id=other,
                total_storage_l=450. if same_tank else 150.,standby_loss_share=1./3. if same_tank else 1.)])
        if same_tank:
            ordinary_storage.update(operating_boundary='continuously_hot_storage_and_inside_distribution_with_recovery',
                recovery_basis=basis,storage_recovery_by_zone={other:.25})
            ordinary_storage['physical_storage_shares'][0]['actual_monthly_standby_loss_kwh'] = [24.]*12
        comparison['reference_efficiencies'] = dict(source_basis=basis,
            method='annex_1_table_1_heating_inside_system_boundary_and_dhw_generation',
            dhw_loss_inventory={other:ordinary_storage})
    zone_data['calculation'] = {'zones':zones}
    project = penb.save_inputs(project,penb.Configuration(revision=project.revision,inputs=list(records.values())))
    assert penb.required_timestep(project) == 'monthly_or_hourly'
    assert 'future_fitout' not in penb.monthly_unsupported_systems(project)
    comparison['requirement'] = copy.deepcopy(comparison['classification'])
    comparison['requirement_regime'] = 'nzeb_2022'
    project, body = reviewed_monthly_body(project,audit,comparison,basis)
    monkeypatch.setattr(store,'get',lambda project_id:project)
    client = TestClient(app,base_url='http://127.0.0.1:8765')
    url = '/api/projects/monthly-future-thermal/penb/monthly-comparison'
    response = client.post(url,json=body)
    assert response.status_code == 200,response.text
    result = response.json()
    roles = {'actual': result['actual'], **{role:value['building'] for role,value in result['references'].items()}}
    reference_storage = future_volume*(2./3. if same_tank else 1.)*(5. if shared or mixed else 7.)*31./1000.
    pipe_loss = 8.*150.*40./24000.
    for role, building in roles.items():
        storage_total = 16. if same_tank and role=='actual' else reference_storage
        z = building['zones'][owner]
        row = z['monthly'][0]
        aux = (13.6/.68*.54+2.+1.)*runtime[role][0]/1000.
        expected_recovery = (.5*pipe_loss if shared or same_tank else .25*storage_total+.5*pipe_loss)
        assert row['recoverable_dhw_internal_gain_kwh'] == pytest.approx(expected_recovery)
        # Independent ISO monthly utilization from the known loss and time constant.
        heating_recovery = row.get('recoverable_heating_pipe_gain_kwh',0.)
        gamma = (expected_recovery+heating_recovery)/row['losses_kwh']
        exponent = 1.+row['time_constant_h']/15.
        eta = (1.-gamma**exponent)/(1.-gamma**(exponent+1.))
        need = row['losses_kwh']*(1.-eta*gamma)
        assert row['heating_need_kwh'] == pytest.approx(need)
        eta_distribution = 1. if outside else .9
        assert heating_recovery == pytest.approx(.5*(need/.88/eta_distribution-need/.88))
        delivered = z['delivered_energy']['monthly'][0]['carrier_kwh_by_service']
        routed = connected and role == 'actual'
        owner_heat = need/(.88*eta_distribution)
        owner_water = 200.*4.18*50./3600.+storage_total*(.4 if shared else 1.)+pipe_loss
        water_electric = (10.*.54+1.)*.25*744./1000.
        if not routed:
            assert delivered['heating']['pellets' if role=='actual' else 'gas'] == pytest.approx(owner_heat/.92)
            assert delivered['heating']['electricity'] == pytest.approx(aux)
            if role=='actual':
                assert delivered['dhw']['electricity'] == pytest.approx(owner_water/.88+water_electric)
            else:
                assert delivered['dhw']['gas'] == pytest.approx(owner_water/.88)
                assert delivered['dhw']['electricity'] == pytest.approx(water_electric)
        rows = result['protocol_data']['monthly_future_thermal_audit'][role]
        assert sum(rows[zid]['dhw']['storage_kwh'][0] for zid in recipients) == pytest.approx(storage_total)
        if shared:
            assert building['zones'][other]['monthly'][0]['recoverable_dhw_internal_gain_kwh'] == pytest.approx(
                .25*storage_total+.5*pipe_loss)
        if mixed:
            assert rows[owner]['dhw']['total_reference_storage_volume_l'] == 450.
            physical = building['zones'][other]
            gross = 8. if role=='actual' else 150.*5.*31./1000.
            assert physical['dhw_thermal_operands']['gross_loss_kwh'][0] == pytest.approx(gross)
            if same_tank:
                assert rows[owner]['dhw']['physical_storage_id'] == 'actual-tank'
                assert rows[owner]['dhw']['storage_loss_origin'] == ('declared_existing_storage' if role=='actual' else 'annex_1_table_1')
                assert physical['monthly'][0]['recoverable_dhw_internal_gain_kwh'] == pytest.approx(.25*(gross+storage_total))
            if role!='actual':
                losses = result['references'][role]['water_loss_audit']
                assert losses['total_storage_volume_l'] == 450.
                assert set(losses['zones']) == {other}
            else:
                shared_book = building['shared_supply_audit']
                assert shared_book['service_zones'] == {use:sorted(ports) for use in ('heating','dhw')}
                required_h = physical['monthly'][0]['heating_need_kwh']
                required_w = 150.*4.18*(50. if same_tank else 45.)/3600.+gross
                total_h = required_h + (owner_heat if routed else 0.)
                total_w = required_w + (owner_water if routed else 0.)
                assert shared_book['generator_output_required_kwh_by_service']['heating'][0] == pytest.approx(total_h)
                assert shared_book['generator_output_required_kwh_by_service']['dhw'][0] == pytest.approx(total_w)
                plant = physical['delivered_energy']['monthly'][0]['carrier_kwh_by_service']
                assert plant['heating']['gas'] == pytest.approx(required_h/.8)
                assert plant['dhw']['gas'] == pytest.approx(required_w/.9)
                runtime_hours = total_h/12.+total_w/6.
                total_aux = runtime_hours*.1+(744.*.5-runtime_hours)*.01
                assert plant['heating']['electricity'] == pytest.approx(total_aux*required_h/(total_h+total_w))
                assert plant['dhw']['electricity'] == pytest.approx(total_aux*required_w/(total_h+total_w))
                if routed:
                    assert delivered['heating']['gas'] == pytest.approx(owner_heat/.8)
                    assert delivered['dhw']['gas'] == pytest.approx(owner_water/.9)
                    assert delivered['heating']['electricity'] == pytest.approx(total_aux*owner_heat/(total_h+total_w)+aux)
                    assert delivered['dhw']['electricity'] == pytest.approx(total_aux*owner_water/(total_h+total_w)+water_electric)
                    for use, power in (('heating',aux),('dhw',water_electric)):
                        assert shared_book['downstream_auxiliary_kwh_by_service'][use][owner][0] == pytest.approx(power)
                        assert rows[owner][use]['existing_shared_generator_ids'] == ['actual-boiler']
                        assert 'generation_efficiency' not in rows[owner][use]
    assert {'service':'heating','target':owner} not in result['protocol_data']['generator_ratings']['missing']
    if mixed:
        schedule = result['protocol_data']['system_schedule_by_case']['actual']
        assert schedule['monthly_shared_source_balances_checked']
        checked = {row['zone_id']:row['shared_generation'] for row in schedule['rows'] if row['service']=='heating'}
        assert checked[other] and checked[owner] == connected
    verification = client.post(url+'/verify',json=dict(request=body,protocol_sha256=result['protocol_sha256']))
    assert verification.json()['protocol_reproduced']
    pdf = client.post(url+'/pdf',json=body)
    assert pdf.status_code == 200,pdf.text
    pdf_text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert 'Referenční výpočet budoucí soustavy' in pdf_text
    if connected:
        assert 'Doložený společný zdroj actual-boiler' in pdf_text
    invalid = monthly.Comparison.model_validate(comparison)
    invalid.zones[owner].future_fitout_thermal_operations['heating'].auxiliary_operating_hours['actual'][0] = 400.
    from backend import penb_monthly_fitout_thermal
    selected = penb_monthly_fitout_thermal.bind(invalid,result['module_3_future_fitout_handoff'],{basis['sha256']})
    with pytest.raises(ValueError,match='přesahuje doložený časový rozpočet'):
        monthly.compare(invalid,fitout_thermal=selected)
    if connected:
        handoff = result['module_3_future_fitout_handoff']
        invalid.zones[owner].future_fitout_thermal_operations['heating'].existing_shared_generator = False
        with pytest.raises(ValueError, match='musí odpovídat doloženému rozvodu'):
            penb_monthly_fitout_thermal.bind(invalid,handoff,{basis['sha256']})
        invalid.zones[owner].future_fitout_thermal_operations['heating'].existing_shared_generator = True
        handoff[owner]['services']['heating']['status'] = 'unspecified'
        with pytest.raises(ValueError, match='doložte instalovaný společný zdroj'):
            penb_monthly_fitout_thermal.bind(invalid,handoff,{basis['sha256']})


@pytest.mark.parametrize(('method','shared','storage_boundary','heat'), [
    (1,False,'part_of_solar_plant',False), (1,True,'separate_downstream',False),
    (2,True,'part_of_solar_plant',False), (2,False,'separate_downstream',False),
    (2,False,'non_dhw_solar_buffer',False), (2,False,'part_of_solar_plant',True),
    (2,True,'separate_downstream',True),
    (2,True,'shared_solar_tank',False),
])
def test_project_monthly_future_water_uses_existing_solar_and_backup(monkeypatch,tmp_path,method,shared,storage_boundary,heat):
    from io import BytesIO
    from pypdf import PdfReader
    from backend import penb, store
    from backend.penb_document import _monthly_system_schedule
    from test_penb_declared_profiles import register_profile_source
    from test_penb_future_fitout import scope
    from test_penb_solar_thermal_method1 import monthly_building as method1_building
    from test_penb_solar_thermal15316 import monthly_combined_recovered_solar_building, monthly_parallel_solar_building

    project_id = 'monthly-future-water-solar'
    project, audit, _, comparison, _ = monthly_project_case(project_id)
    basis, source = register_profile_source(project,tmp_path,monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt',pages=1)
    owner,other,*_ = comparison['zones']
    records = penb.input_map(project)
    records['dhw']['value'].update(installed=True,details='Doložený solární ohřev a plynový dohřev.')
    records['profiles']['value']['profile_ids'].append('Adm1')
    zone_data = records['zones']['value']
    next(row for row in zone_data['assignments'] if row['zone_id']==owner)['profile_id'] = 'Adm1'
    multizone = storage_boundary == 'shared_solar_tank'
    if multizone:
        storage_boundary = 'part_of_solar_plant'
    tank = 300. if storage_boundary == 'part_of_solar_plant' else 200.
    auxiliary = dict(source_basis=basis,pump_rated_power_w=10.,pump_control_factor=.8,regulation_power_w=1.,
        other_power_w=0.,operation='continuous',operating_fraction=.25)
    design = dict(carrier='gas',hot_c=60.,cold_c=10.,storage_l=tank,pipe_inside_m=24.,pipe_outside_m=0.,
        pipe_operation='draw_hours',storage_recovery_fraction=0.,indoor_pipe_recovery_fraction=.5,auxiliary=auxiliary)
    if multizone:
        design['shared_storage'] = dict(id='solar-tank',ambient_zone_id=owner,standing_loss_share=.6,source_basis=basis)
    future_services = dict(dhw=dict(status='distribution_only',dhw_design=design))
    if heat:
        future_services['heating'] = dict(status='distribution_only',heating_design=dict(carrier='gas',
            auxiliary=auxiliary,distribution_boundary='inside',indoor_distribution_recovery_fraction=0.))
    zone_data['calculation'] = {'zones':{owner:dict(profile_id='Adm1',future_fitout=scope(basis,**future_services))}}
    actual = comparison['actual']
    for building in (actual, comparison['classification']['building']):
        zone = building['zones'][owner]
        zone['profile_basis'] = basis
        zone['services'] = copy.deepcopy(zone['services'])
        if heat:
            zone['services']['heating'].update(source_basis=basis,efficiency=1. if building is actual and shared else .83)
        zone['services']['dhw'] = dict(supply=dict(zone['services']['heating'],source_basis=basis,
            efficiency=1. if building is actual and shared else .79),drawn_l=[950.*3600./(4.18*50.)]*12,
            temperature_lift_k=50.,unrecovered_storage_and_distribution_kwh=[0.]*12)
        if multizone:
            known = building['zones'][other]
            known['services'] = copy.deepcopy(known['services'])
            known['services']['dhw'] = copy.deepcopy(zone['services']['dhw'])
            known['services']['dhw']['drawn_l'] = [100.*3600./(4.18*50.)]*12
    if multizone:
        comparison['reference_efficiencies'] = dict(source_basis=basis,
            method='annex_1_table_1_heating_inside_system_boundary_and_dhw_generation',
            dhw_loss_inventory={other:dict(source_basis=basis,storage_volume_l=120.,inside_pipe_length_m=0.,
                operating_boundary='continuously_hot_storage_and_inside_distribution_no_recovery',
                physical_storage_shares=[dict(physical_storage_id='solar-tank',total_storage_l=300.,
                    ambient_zone_id=owner,standby_loss_share=.4)])})
    operation = dict(source_basis=basis,pipe_operating_hours=[50.]*12,
        existing_shared_generator=shared,existing_solar_dhw_storage=storage_boundary)
    separate_solar_dhw = storage_boundary == 'separate_downstream'
    recovered_solar_storage = .2 if method==1 or heat else 0.
    if separate_solar_dhw:
        operation['solar_reference_storage'] = dict(physical_storage_id='solar-tank',volume_l=300.,
            ambient_zone_id=owner if recovered_solar_storage else None,standby_loss_share=1.,
            recovery_fraction=recovered_solar_storage)
    comparison['zones'][owner]['future_fitout_thermal_operations'] = {'dhw':operation}
    if heat:
        comparison['zones'][owner]['future_fitout_thermal_operations']['heating'] = dict(source_basis=basis,
            existing_shared_generator=shared,existing_solar_heating=True)
    comparison['requirement'] = copy.deepcopy(comparison['classification'])
    comparison['requirement_regime'] = 'nzeb_2022'
    field = 'solar_thermal_method1' if method==1 else 'solar_thermal'
    if method==1:
        installation = method1_building()[field]
    elif heat:
        installation = monthly_combined_recovered_solar_building('PAR')[field]
        installation['future_heating_zone_ids'] = [owner]
    else:
        installation = monthly_parallel_solar_building()[field]
    installation['zone_id'] = owner
    if multizone:
        installation.update(served_zone_ids=[owner,other],zonal_distribution_basis=basis)
    method_input = installation[f'method{method}']
    method_input.update(source_basis=basis,climate_basis=actual['zones'][owner]['climate_basis'])
    if multizone:
        method_input['system']['storage_ambient'] = dict(location='HS',source_basis=basis,heated_room_temperature_c=20.)
    for month in method_input['periods' if method==1 else 'months']:
        month['outdoor_temperature_c'] = 0.
        if multizone:
            month['services']['dhw']['low_temperature_c'] = 30.
        if method==1 and shared:
            month.update(nominal_backup_auxiliary_kwh=0.,nominal_backup_losses_kwh=0.)
    if method==1 and shared:
        installation.pop('backup_auxiliary_basis')
        installation.pop('backup_thermal_loss_basis')
    actual[field] = installation
    if shared:
        boiler = dict(id='real-boiler',kind='boiler',carrier='gas',source_basis=basis,
            performance_basis='net_calorific_value',heating_performance=.83,dhw_performance=.79,
            heating_available_kw=12.,dhw_available_kw=6.,available_hours=.5,
            auxiliary_active_w=100.,auxiliary_standby_w=10.,standby_heating_fraction=0.)
        actual.update(shared_supply=dict(method='declared_performance_shared_time_budget',source_basis=basis,
            service_priority='dhw_first',sources=[boiler]),shared_standby_owner_zone=owner,
            shared_service_zones=dict(source_basis=basis,heating=[owner] if heat else [],dhw=[owner,other] if multizone else [owner]),
            shared_generation_auxiliary_allocation=dict(source_basis=basis,
                active_services_by_month=['heating_and_dhw' if heat else 'dhw']*12))
    registered_field = field if method==1 else 'solar_thermal_monthly'
    records['renewables']['value'].update(installed=True,produces_electricity=False,**{registered_field:installation})
    project = penb.save_inputs(project,penb.Configuration(revision=project.revision,inputs=list(records.values())))
    project, body = reviewed_monthly_body(project,audit,comparison,basis)
    monkeypatch.setattr(store,'get',lambda project_id:project)
    client = TestClient(app,base_url='http://127.0.0.1:8765')
    url = f'/api/projects/{project_id}/penb/monthly-comparison'
    response = client.post(url,json=body)
    assert response.status_code == 200,response.text
    result = response.json()
    assessed = result['actual']
    report = result['protocol_data']['system_schedule_by_case']['actual']
    assert report['monthly_solar_thermal_balance_checked']
    assert report['monthly_shared_source_balances_checked']
    binding = result['project_solar_thermal_binding']
    assert binding['future_zones_by_service'] == {use:[owner] for use in future_services}
    before = report['solar_thermal']['future_service_handoff']['source_input']
    solar = report['solar_thermal'][f'method{method}']
    recorded = before['periods'][0]['dhw_need_kwh'] if method==1 else before['months'][0]['services']['dhw']['required_distribution_heat_kwh']
    assert recorded == 1000.
    pipes = 24.*150.*50./24000.
    rate = 5. if separate_solar_dhw else 7.
    ref_storage = tank*(.6 if multizone else 1.)*rate*31./1000.
    extra_storage = 300.*rate*31./1000. if separate_solar_dhw else 0.
    tank_loss = 0. if storage_boundary == 'part_of_solar_plant' else ref_storage
    water = assessed['zones'][owner]['dhw_thermal_operands']
    demand = 950.+pipes+tank_loss
    total_demand = demand+(100. if multizone else 0.)
    demand_share = demand/total_demand
    assert water['generator_need_kwh'][0] == pytest.approx(demand)
    assert water['gross_loss_kwh'][0] == pytest.approx(pipes+tank_loss)
    assert assessed['zones'][owner]['monthly'][0]['recoverable_dhw_internal_gain_kwh'] == pytest.approx(pipes*.5)
    flows = solar['periods'][0] if method==1 else solar['monthly'][0]['services']['dhw']
    assert flows['solar_output_kwh'] > 0.
    exchange = flows['backup_store_loss_kwh'] if method==2 else 0.
    if method==2:
        assert exchange > 0.
        assert water['solar_backup_store_exchange_kwh'][0] == pytest.approx(exchange*demand_share)
    assert flows['solar_output_kwh']+flows['backup_output_kwh'] == pytest.approx(total_demand+exchange)
    local_electricity = (10.*.54+1.)*.25*744./1000.
    backup_output = sum(flows[key] for key in ('backup_output_kwh','backup_pipe_loss_kwh','backup_losses_kwh'))
    heat_backup = 0.
    if heat:
        heat_flows = solar['monthly'][0]['services']['heating']
        heat_backup = sum(heat_flows[key] for key in ('backup_output_kwh','backup_pipe_loss_kwh','backup_losses_kwh'))
        heating_need = assessed['zones'][owner]['monthly'][0]['heating_need_kwh']
        heat_demand = heating_need/.88/.9
        assert heat_flows['solar_output_kwh']+heat_flows['backup_output_kwh'] == pytest.approx(
            heat_demand+heat_flows['backup_store_loss_kwh'])
        assert assessed['zones'][owner]['monthly'][0]['recoverable_solar_system_gain_kwh'] == pytest.approx(
            flows['recoverable_heat_kwh']+heat_flows['recoverable_heat_kwh'],abs=1e-9)
        assert report['solar_thermal']['recovery_iteration']['maximum_residual_kwh'] <= 1e-9
        assert flows['allocated_collector_area_m2']+heat_flows['allocated_collector_area_m2'] == pytest.approx(4.)
    if shared:
        run_hours = backup_output/6.+heat_backup/12.
        boiler_electricity = .1*run_hours+.01*(744.*.5-run_hours)
        backup_electricity = boiler_electricity*backup_output/(backup_output+heat_backup)
    else:
        backup_electricity = flows['backup_auxiliary_kwh']
    delivery = assessed['zones'][owner]['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']
    assert delivery == pytest.approx(dict(gas=backup_output/.79*demand_share,
        onsite_solar_thermal=flows['solar_output_kwh']*demand_share,
        electricity=(flows['solar_auxiliary_kwh']+backup_electricity)*demand_share+local_electricity))
    if heat:
        heat_delivery = assessed['zones'][owner]['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['heating']
        allocated = boiler_electricity-backup_electricity if shared else heat_flows['backup_auxiliary_kwh']
        assert heat_delivery == pytest.approx(dict(gas=heat_backup/.83,onsite_solar_thermal=heat_flows['solar_output_kwh'],
            electricity=heat_flows['solar_auxiliary_kwh']+allocated+local_electricity))
    for ref in result['references'].values():
        zonal = ref['building']['zones'][owner]
        assert zonal['dhw_thermal_operands']['gross_loss_kwh'][0] == pytest.approx(ref_storage+extra_storage+pipes)
        assert zonal['monthly'][0]['recoverable_dhw_internal_gain_kwh'] == pytest.approx(
            pipes*.5+extra_storage*recovered_solar_storage)
        assert 'onsite_solar_thermal' not in zonal['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']
        if multizone:
            assert ref['water_loss_audit']['total_storage_volume_l'] == 300.
            assert ref['building']['zones'][other]['dhw_thermal_operands']['gross_loss_kwh'][0] == pytest.approx(
                120.*7.*31./1000.)
    changed = dict(binding,future_zones_by_service={})
    assert not _monthly_system_schedule(assessed,changed)['monthly_solar_thermal_balance_checked']
    verification = client.post(url+'/verify',json=dict(request=body,protocol_sha256=result['protocol_sha256']))
    assert verification.json()['protocol_reproduced']
    pdf = client.post(url+'/pdf',json=body)
    assert pdf.status_code == 200,pdf.text
    printed = ' '.join(' '.join(page.extract_text().split()) for page in PdfReader(BytesIO(pdf.content)).pages)
    assert ('Ztráta zásobníku je v solární bilanci.' if tank_loss == 0. else
            'Samostatný zásobník je v bilanci rozvodu.') in printed


def test_monthly_future_water_keeps_draw_dependent_loss_in_its_occupancy_state():
    from backend.penb_future_fitout import WaterDesign
    from backend.penb_monthly_fitout_thermal import _water_losses

    raw = zone().model_dump()
    basis = raw['profile_basis']
    supply = dict(source_basis=basis,carrier='gas',efficiency=.88,auxiliary_electricity_kwh=[0.]*12,
        input_boundary='delivered_energy_net_calorific_value_for_fuels')
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, lighting=None, dhw=dict(supply=supply,drawn_l=[200.]*12,temperature_lift_k=50.,
            unrecovered_storage_and_distribution_kwh=[0.]*12,unoccupied_full_month_drawn_l={1:0.}))
    raw['unoccupied_months'] = [dict(raw['operation'][0],fraction=.25,heating_setpoint_c=12.,source_basis=basis,
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    design = WaterDesign.model_validate(dict(carrier='gas',hot_c=60.,cold_c=10.,storage_l=400.,
        pipe_inside_m=8.,pipe_outside_m=2.,pipe_operation='draw_hours',storage_recovery_fraction=.25,
        indoor_pipe_recovery_fraction=.5,auxiliary=dict(source_basis=basis,pump_rated_power_w=0.,
            pump_control_factor=1.,regulation_power_w=0.,other_power_w=0.,operating_fraction=1.,operation='continuous')))
    op = monthly.MonthlyFutureThermalOperation(source_basis=basis,pipe_operating_hours=[40.]*12,
        unoccupied_pipe_operating_hours={1:0.})
    deltas = {}
    gross, recovery, modes, audit = _water_losses('z',monthly.Zone.model_validate(raw),design,op,7.,deltas)
    tank, pipe = 400.*7.*31./1000., 8.*150.*40./24000.
    assert modes[1]['occupied']['gross_loss_kwh'] == pytest.approx(tank+pipe)
    assert modes[1]['unoccupied']['gross_loss_kwh'] == pytest.approx(tank)
    assert gross[0] == pytest.approx(tank+.75*pipe)
    assert gross[0]*recovery['z'][0] == pytest.approx(.25*tank+.75*.5*pipe)
    assert deltas['z'][1]['z'] == pytest.approx((.25*.5*pipe,-.75*.5*pipe))
    assert audit['inside_distribution_operating_hours'][0] == 30.


def test_monthly_project_binds_revision_geometry_and_declared_scope(monkeypatch, tmp_path):
    from io import BytesIO
    from pypdf import PdfReader
    from backend import penb_exchange, store
    from test_penb import complete, heating_with_chp

    project, audit, raw, comparison, faces = monthly_project_case('monthly-project-test')
    building = comparison['actual']
    basis = raw['parameter_basis']
    body = dict(revision=project.revision, geometry_sha256=audit['xml_sha256'], comparison=comparison)
    monkeypatch.setattr(store, 'get', lambda project_id: project)
    before = project.model_dump_json()
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/projects/monthly-project-test/penb/monthly-comparison'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    original_project=project
    project=complete(project,dhw=dict(installed=False),heating=heating_with_chp())
    rejected_chp=client.post(url,json=dict(body,revision=project.revision))
    assert rejected_chp.status_code==422 and 'electricity_generation_present' in rejected_chp.text
    project=original_project
    result = response.json()
    assert result['project_geometry_bound'] and result['energy_reference_area_m2'] == 90.
    protocol = result['protocol_data']
    assert protocol['calculation_interval'] == 'monthly' and protocol['revision'] == project.revision
    assert protocol['calculation_input_sha256'] == result['input_sha256']
    assert protocol['geometry_sha256'] == audit['xml_sha256']
    assert protocol['identification']['declared_identity']['address'] == 'SYNTHETIC TEST'
    mechanical = copy.deepcopy(body)
    zones = mechanical['comparison']['actual']['zones']
    selected = next(iter(zones))
    zones[selected]['operation'] = copy.deepcopy(zones[selected]['operation'])
    zones[selected]['operation'][0]['mechanical_flow_m3_h'] = 50.
    zones[selected]['fans'] = dict(source_basis=basis, count=1, specific_power_ws_m3=720.,
        control_factor=1., flow_boundary='each_fan_moves_the_declared_mean_mechanical_flow')
    rejected = client.post(url, json=mechanical)
    assert rejected.status_code == 422 and 'přirozené větrání' in rejected.text
    natural_project = project
    project = complete(project, dhw=dict(installed=False),
                       ventilation=dict(mode='mechanical', details='Synthetic documented fan'))
    rejected = client.post(url+'/pdf', json=dict(body, revision=project.revision))
    assert rejected.status_code == 422 and 'vyžaduje měsíční mechanický průtok' in rejected.text
    accepted = client.post(url, json=dict(mechanical, revision=project.revision))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()['actual']['zones'][selected]['fan_electricity']['monthly'][0]['actual_kwh'] == pytest.approx(7.44)
    project = natural_project
    from backend import penb_profiles
    sourced_air = copy.deepcopy(body)
    sourced_air['mpo_hygienic_airflow'] = {selected: None}
    quantities = next(row for row in audit['zone_quantities'] if row['zone_id'] == selected)
    profile = penb_profiles.expand('Obyt1')
    for case in (sourced_air['comparison']['actual'], sourced_air['comparison']['classification']['building']):
        selected_zone = case['zones'][selected]
        selected_zone['operation'] = copy.deepcopy(selected_zone['operation'])
        for row in selected_zone['operation']:
            rates = [hour['air_changes_h'] or 0. for hour in profile['hours'] if hour['month'] == row['month']]
            flow = math.fsum(rates)*quantities['air_volume_m3']/len(rates)
            row['natural_ventilation'] = dict(source_basis=basis, incremental_outdoor_flow_m3_h=flow)
    project = project.model_copy(deep=True)
    inputs = {row['key']: row['value'] for row in project.penb['inputs']}
    inputs['profiles']['profile_ids'].append('Obyt1')
    next(row for row in inputs['zones']['assignments'] if row['zone_id'] == selected)['profile_id'] = 'Obyt1'
    response_air = client.post(url, json=sourced_air)
    assert response_air.status_code == 200, response_air.text
    air_report = response_air.json()
    assert air_report['protocol_data']['mpo_hygienic_airflow_by_zone'] == air_report['mpo_hygienic_airflow_by_zone']
    assert air_report['protocol_sha256'] != result['protocol_sha256']
    project = natural_project
    from backend import penb_climate
    weather = copy.deepcopy(body)
    project = project.model_copy(deep=True)
    climate = next(row for row in project.penb['inputs'] if row['key'] == 'climate')['value']
    climate['sha256'] = penb_climate.EXPECTED_SHA256
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            zone_case['climate_basis']['sha256'] = penb_climate.EXPECTED_SHA256
    rejected = client.post(url, json=weather)
    assert rejected.status_code == 422 and 'neodpovídá hodinovým datům MPO' in rejected.text
    temperatures = penb_climate.monthly_mean_temperatures()
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            for month, temperature in zip(zone_case['climate'], temperatures, strict=True):
                month['temperature_c'] = temperature
    accepted_weather = client.post(url, json=weather)
    assert accepted_weather.status_code == 200, accepted_weather.text
    invalid_plane = client.post(url, json=dict(weather, mpo_unshaded_horizontal_planes=['wall']))
    assert invalid_plane.status_code == 422 and 'pouze vodorovné plochy' in invalid_plane.text
    roofs = {face['source_surface'] for face in audit['surfaces'] if face['construction'] == 'roof'}
    irradiation = penb_climate.monthly_horizontal_irradiation()
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            for surface in zone_case['surfaces']:
                if surface['id'] in roofs:
                    surface['solar_plane'] = 'horizontal'
            for month, exposure in zip(zone_case['climate'], irradiation, strict=True):
                month['irradiation_kwh_m2']['horizontal'] = exposure
    weather['mpo_unshaded_horizontal_planes'] = ['horizontal']
    checked = client.post(url, json=weather)
    assert checked.status_code == 200, checked.text
    assert checked.json()['protocol_data']['mpo_horizontal_irradiation']['monthly_kwh_m2'] == list(irradiation)
    assert checked.json()['protocol_data']['mpo_horizontal_irradiation']['monthly_kwh_m2_by_plane'] == {
        'horizontal': list(irradiation)}
    roof_c5 = client.post(url, json=dict(weather, mpo_c5_shading_by_plane={
        'horizontal': dict(value=.5, source_basis=basis)}))
    assert roof_c5.status_code == 422 and 'pouze na roviny průsvitných výplní' in roof_c5.text
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            zone_case['climate'][0]['irradiation_kwh_m2']['horizontal'] = 0.
    rejected = client.post(url, json=weather)
    assert rejected.status_code == 422 and 'neodpovídá součtu hodinových dat MPO' in rejected.text
    from backend import penb_monthly_project, penb_solar
    _, _, _, orientations = penb_monthly_project.exterior_geometry(penb_exchange.geometry_exchange(project))
    opening = next(row for row in audit['openings'] if row['kind'] == 'Window'
                   and row['parent_surface'] in faces)
    wall = opening['parent_surface']
    weather.pop('mpo_unshaded_horizontal_planes')
    weather['mpo_unshaded_tilted_planes'] = ['test-wall']
    hourly_exposure = penb_solar.mpo_perez(penb_climate.hourly(), {'test-wall': orientations[wall]})['planes']['test-wall']
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            for surface in zone_case['surfaces']:
                if surface['id'] in (wall, opening['source_opening']):
                    surface['solar_plane'] = 'test-wall'
            start = 0
            for month in zone_case['climate']:
                end = start + month['hours']
                month['irradiation_kwh_m2']['test-wall'] = math.fsum(hourly_exposure[start:end])/1000.
                start = end
    checked = client.post(url, json=weather)
    assert checked.status_code == 200, checked.text
    proof = checked.json()['protocol_data']['mpo_tilted_irradiation']
    assert proof['planes']['test-wall']['tilt_deg'] == pytest.approx(90.)
    weather['mpo_unshaded_tilted_planes'] = ['wall']
    rejected = client.post(url, json=weather)
    assert rejected.status_code == 422 and 'sklon a azimut' in rejected.text
    weather.pop('mpo_unshaded_tilted_planes')
    weather['mpo_distant_shading_by_plane'] = {'test-wall': dict(
        method='iso52010_distant_method1', source_basis=basis, surface_base_height_m=0.,
        surface_vertical_height_m=3., skyline=[dict(
            upper_azimuth_deg=360., obstacle_height_m=100., horizontal_distance_m=1.)])}
    rejected = client.post(url, json=weather)
    assert rejected.status_code == 422 and 'neodpovídá přepočtu MPO' in rejected.text
    diffuse = penb_solar.mpo_perez(penb_climate.hourly(),
        {'test-wall': orientations[wall]})['plane_components']['test-wall']['diffuse_w_m2']
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            start = 0
            for month in zone_case['climate']:
                end = start + month['hours']
                month['irradiation_kwh_m2']['test-wall'] = math.fsum(diffuse[start:end])/1000.
                start = end
    shaded = client.post(url, json=weather)
    assert shaded.status_code == 200, shaded.text
    proof = shaded.json()['protocol_data']['mpo_tilted_irradiation']
    assert proof['distant_shading_by_plane']['test-wall']['source_basis'] == basis
    assert proof['skyline_datum_by_plane']['test-wall']['status']=='missing_gbxml_datum'
    from lxml import etree
    bound=copy.deepcopy(weather)
    for case in (bound['comparison']['actual'],bound['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            for surface in zone_case['surfaces']:
                if surface['id']==opening['source_opening']:
                    surface['solar_plane']='wall'
    ns={'g':penb_exchange.NS}
    root=etree.fromstring(penb_exchange.geometry_exchange(project)['xml'].encode())
    host=next(face for face in root.findall('g:Campus/g:Surface',ns)
        if face.findtext('g:Name',namespaces=ns)==wall)
    heights=[float(point.findall('g:Coordinate',ns)[2].text)
        for point in host.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)]
    skyline=bound['mpo_distant_shading_by_plane']['test-wall']
    skyline.update(gbxml_to_skyline_datum_offset_m=0.,surface_base_height_m=min(heights),
        surface_vertical_height_m=max(heights)-min(heights))
    valid=client.post(url,json=bound)
    assert valid.status_code==200,valid.text
    assert valid.json()['protocol_data']['mpo_fixed_shading_aperture_review']['actual']['undeclared_apertures']==[wall]
    bound['mpo_aperture_fixed_shading_by_role']={'actual':{wall:True}}
    doubled=client.post(url,json=bound)
    assert doubled.status_code==422 and 'v ozáření i solární apertuře' in doubled.text
    bound['mpo_aperture_fixed_shading_by_role']['actual'][wall]=False
    single=client.post(url,json=bound)
    assert single.status_code==200,single.text
    assert single.json()['protocol_data']['mpo_fixed_shading_aperture_review']['actual']['declared_without_fixed_shading']==[wall]
    datum=valid.json()['protocol_data']['mpo_tilted_irradiation']['skyline_datum_by_plane']['test-wall']
    assert datum==dict(status='geometry_checked',source_surface_ids=[wall],
        geometry_sha256=audit['xml_sha256'])
    skyline['gbxml_to_skyline_datum_offset_m']=.1
    wrong_datum=client.post(url,json=bound)
    assert wrong_datum.status_code==422 and 'společné výškové nule' in wrong_datum.text
    assert sum(proof['monthly_kwh_m2_by_plane']['test-wall']) < math.fsum(hourly_exposure)/1000.
    shade_window = opening['source_opening']
    shade_owner = faces[wall]
    weather['mpo_hourly_window_shades'] = {'actual': {shade_window: dict(
        source_basis=basis, closed_to_open_solar_transmittance=.25,
        closed_intervals=[dict(first_hour=1, last_hour=372)])}}
    with_shade = client.post(url, json=weather)
    assert with_shade.status_code == 200, with_shade.text
    shade_evidence = with_shade.json()['protocol_data']['envelope_inputs_by_zone']['actual'][shade_owner]['window_shades'][shade_window]
    assert shade_evidence['closed_irradiation_fraction'][0] == pytest.approx(
        math.fsum(diffuse[:372])/math.fsum(diffuse[:744]))
    assert shade_evidence['closed_irradiation_fraction'][1:] == [0.]*11
    shade_audit = with_shade.json()['protocol_data']['mpo_window_shade_audit']['actual'][shade_window]
    assert shade_audit['schedule']['closed_intervals'] == [dict(first_hour=1, last_hour=372)]
    assert [row['closed_hours'] for row in shade_audit['months']] == [372]+[0]*11
    january = shade_audit['months'][0]
    assert january['irradiation_while_closed_kwh_m2'] == pytest.approx(math.fsum(diffuse[:372])/1000.)
    assert january['effective_irradiation_kwh_m2'] == pytest.approx(
        (.25*math.fsum(diffuse[:372])+math.fsum(diffuse[372:744]))/1000.)
    automatic = weather['mpo_hourly_window_shades']['actual'][shade_window]
    automatic.pop('closed_intervals')
    automatic['iso_manual_initial_closed'] = False
    controlled = client.post(url, json=weather)
    assert controlled.status_code == 200, controlled.text
    recorded = controlled.json()['protocol_data']['envelope_inputs_by_zone']['actual'][shade_owner]['window_shades'][shade_window]
    closed = False
    weighted = []
    for value in diffuse[:744]:
        if value > 300.:
            closed = True
        elif value < 200.:
            closed = False
        if closed:
            weighted.append(value)
    assert recorded['closed_irradiation_fraction'][0] == pytest.approx(math.fsum(weighted)/math.fsum(diffuse[:744]))
    assert controlled.json()['protocol_sha256'] != with_shade.json()['protocol_sha256']
    weather['mpo_hourly_window_shades']['classification'] = {shade_window: dict(automatic, closed_to_open_solar_transmittance=.3)}
    invalid_reference = client.post(url, json=weather)
    assert invalid_reference.status_code == 422 and 'Referenční řízení clony' in invalid_reference.text
    weather['mpo_hourly_window_shades']['classification'][shade_window] = dict(
        source_basis=basis, closed_to_open_solar_transmittance=.3,
        closed_intervals=[dict(first_hour=1, last_hour=372)])
    invalid_schedule = client.post(url, json=weather)
    assert invalid_schedule.status_code == 422 and 'Referenční řízení clony' in invalid_schedule.text
    del weather['mpo_hourly_window_shades']['classification']
    automatic['closed_intervals'] = []
    assert client.post(url, json=weather).status_code == 422
    del weather['mpo_hourly_window_shades']
    weather['mpo_c5_shading_by_plane'] = {'test-wall': dict(value=.5, source_basis=basis)}
    conflicting = client.post(url, json=weather)
    assert conflicting.status_code == 422 and 'bez současného stínění překážkami' in conflicting.text
    del weather['mpo_distant_shading_by_plane']
    weather['mpo_unshaded_tilted_planes'] = ['test-wall']
    mixed_plane = client.post(url, json=weather)
    assert mixed_plane.status_code == 422 and 'pouze na roviny průsvitných výplní' in mixed_plane.text
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            for surface in zone_case['surfaces']:
                if surface['id'] == wall:
                    surface['solar_plane'] = 'wall'
            start = 0
            for month in zone_case['climate']:
                end = start + month['hours']
                month['irradiation_kwh_m2']['test-wall'] = .5*math.fsum(hourly_exposure[start:end])/1000.
                start = end
    simplified = client.post(url, json=weather)
    assert simplified.status_code == 200, simplified.text
    protocol_c5 = simplified.json()['protocol_data']
    assert protocol_c5['mpo_c5_shading_by_plane']['test-wall']['value'] == .5
    assert sum(protocol_c5['mpo_tilted_irradiation']['monthly_kwh_m2_by_plane']['test-wall']) == pytest.approx(
        .5*math.fsum(hourly_exposure)/1000.)
    weather['mpo_c5_shading_by_plane']['test-wall']['value'] = .8
    assert client.post(url, json=weather).status_code == 422
    del weather['mpo_c5_shading_by_plane']
    weather['mpo_eq69_direct_shading_by_plane'] = {'test-wall': dict(value=.5, source_basis=basis)}
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            for surface in zone_case['surfaces']:
                if surface['id'] == wall:
                    surface['solar_plane'] = 'test-wall'
    rejected = client.post(url, json=weather)
    assert rejected.status_code == 422 and 'pouze okna' in rejected.text
    beam = penb_solar.mpo_perez(penb_climate.hourly(), {'test-wall': orientations[wall]},
        include_pure_beam=True)['pure_beam_by_plane']['test-wall']
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            for surface in zone_case['surfaces']:
                if surface['id'] == wall:
                    surface['solar_plane'] = 'wall'
            start = 0
            for month in zone_case['climate']:
                end = start + month['hours']
                month['irradiation_kwh_m2']['test-wall'] = math.fsum(
                    total-.5*direct for total, direct in zip(hourly_exposure[start:end], beam[start:end]))/1000.
                start = end
    detailed = client.post(url, json=weather)
    assert detailed.status_code == 200, detailed.text
    eq69 = detailed.json()['protocol_data']
    assert eq69['mpo_eq69_direct_shading_by_plane']['test-wall']['value'] == .5
    assert sum(eq69['mpo_tilted_irradiation']['monthly_kwh_m2_by_plane']['test-wall']) > .5*math.fsum(hourly_exposure)/1000.
    from backend.penb_solar_weather import RectangularWindowShading, rectangular_window_sunlit_fraction
    del weather['mpo_eq69_direct_shading_by_plane']
    width, height = penb_monthly_project.rectangular_window_dimensions(
        penb_exchange.geometry_exchange(project), shade_window)
    near = RectangularWindowShading(source_basis=basis, width_m=width, height_m=height, overhang_depth_m=.4)
    weather['mpo_near_shading_by_plane'] = {'test-wall': near.model_dump(mode='json')}
    solar = penb_solar.mpo_perez(penb_climate.hourly(), {'test-wall': orientations[wall]})
    geometry, components = solar['geometry'], solar['plane_components']['test-wall']
    factors = rectangular_window_sunlit_fraction(near, orientations[wall]['azimuth_deg'],
        geometry['altitude_deg'], geometry['azimuth_north_clockwise_deg'])
    exposure = [factor*direct + diffuse for factor, direct, diffuse in zip(
        factors, components['direct_and_circumsolar_w_m2'], components['diffuse_w_m2'])]
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            start = 0
            for month in zone_case['climate']:
                end = start + month['hours']
                month['irradiation_kwh_m2']['test-wall'] = math.fsum(exposure[start:end])/1000.
                start = end
    response_near = client.post(url, json=weather)
    assert response_near.status_code == 200, response_near.text
    assert response_near.json()['protocol_data']['mpo_tilted_irradiation']['near_shading_by_plane']['test-wall']['overhang_depth_m'] == .4
    weather['mpo_near_shading_by_plane']['test-wall']['width_m'] *= 2.
    assert client.post(url, json=weather).status_code == 422
    weather['mpo_near_shading_by_plane']['test-wall']['width_m'] = width
    del weather['mpo_unshaded_tilted_planes']
    weather['mpo_distant_shading_by_plane'] = {'test-wall': dict(
        method='iso52010_distant_method1', source_basis=basis, surface_base_height_m=0.,
        surface_vertical_height_m=height, skyline=[dict(
            upper_azimuth_deg=360., obstacle_height_m=100., horizontal_distance_m=1.)])}
    for case in (weather['comparison']['actual'], weather['comparison']['classification']['building']):
        for zone_case in case['zones'].values():
            start = 0
            for month in zone_case['climate']:
                end = start + month['hours']
                month['irradiation_kwh_m2']['test-wall'] = math.fsum(diffuse[start:end])/1000.
                start = end
    combined_shading = client.post(url, json=weather)
    assert combined_shading.status_code == 200, combined_shading.text
    combined_proof = combined_shading.json()['protocol_data']['mpo_tilted_irradiation']
    assert combined_proof['combined_shading_planes'] == ['test-wall']
    optical=copy.deepcopy(weather)
    sid=shade_window
    pane=next(surface for z in optical['comparison']['actual']['zones'].values()
        for surface in z['surfaces'] if surface['id']==sid)
    optical['mpo_unshaded_window_optics_by_role']={'actual':{sid:dict(
        source_basis=basis,glass_solar_transmittance=.5,glazing_fraction=.8)}}
    ref_optical=dict(source_basis=basis,glass_solar_transmittance=.5,glazing_fraction=.8,
        glass_g_basis='normal_incidence',incidence_correction_factor=.9,incidence_correction_basis=basis)
    optical['mpo_unshaded_window_optics_by_role']['classification']={sid:ref_optical}
    ref_pane=next(surface for z in optical['comparison']['classification']['building']['zones'].values()
        for surface in z['surfaces'] if surface['id']==sid)
    ref_pane['solar_aperture_m2']=ref_pane['area_m2']*.36
    pane['solar_aperture_m2']=pane['area_m2']*.4
    optics_result=client.post(url,json=optical)
    assert optics_result.status_code==200,optics_result.text
    aperture=optics_result.json()['protocol_data']['mpo_fixed_shading_aperture_review']['actual']
    assert aperture['numerically_verified_window_apertures'][sid]['solar_aperture_m2']==pytest.approx(pane['solar_aperture_m2'])
    ref_optical['glass_solar_transmittance']=.6
    ref_pane['solar_aperture_m2']=ref_pane['area_m2']*.432
    wrong_reference=client.post(url,json=optical)
    assert wrong_reference.status_code==422 and 'g_R = 0,5' in wrong_reference.text
    ref_optical['glass_solar_transmittance']=.5
    ref_pane['solar_aperture_m2']=ref_pane['area_m2']*.36
    pane['solar_aperture_m2']*=.75
    duplicated_aperture=client.post(url,json=optical)
    assert duplicated_aperture.status_code==422 and 'neodpovídá doložené optice' in duplicated_aperture.text
    january = combined_proof['monthly_obstacle_ratios_by_plane']['test-wall'][0]
    assert january['total_irradiation_ratio'] == pytest.approx(
        math.fsum(diffuse[:744])/math.fsum(hourly_exposure[:744]))
    project = natural_project
    assert protocol['interzone_partition_inputs_by_case']['actual'] == building['partitions']
    assert all(z['services']['heating']['efficiency']==.9
               for z in protocol['system_inputs_by_zone']['actual'].values())
    scheduled_efficiency = copy.deepcopy(body)
    efficiency = [.75, .8, .85] + [.9]*9
    owner = next(iter(scheduled_efficiency['comparison']['actual']['zones']))
    scheduled_zone = scheduled_efficiency['comparison']['actual']['zones'][owner]
    scheduled_zone['services'] = copy.deepcopy(scheduled_zone['services'])
    scheduled_zone['services']['heating']['efficiency'] = efficiency
    scheduled_result = client.post(url, json=scheduled_efficiency)
    assert scheduled_result.status_code == 200, scheduled_result.text
    scheduled_protocol = scheduled_result.json()['protocol_data']
    assert scheduled_protocol['system_inputs_by_zone']['actual'][owner]['services']['heating']['efficiency'] == efficiency
    assert all(row['services']['heating']['efficiency'] == .9
               for zone_id, row in scheduled_protocol['system_inputs_by_zone']['actual'].items() if zone_id != owner)
    assert scheduled_protocol['monthly_delivered_by_case']['reference'] == protocol['monthly_delivered_by_case']['reference']
    assert protocol['monthly_delivered_by_case']['actual'] == result['actual']['delivered_energy']['monthly']
    assert protocol['monthly_thermal_balance_by_zone']['reference'].keys() == building['zones'].keys()
    assert sum(protocol['annual_delivered_by_carrier_and_use_kwh']['gas'].values()) == pytest.approx(
        result['actual']['delivered_energy']['annual_delivered_kwh'])
    assert sum(protocol['annual_primary_by_carrier_and_use_kwh']['gas'].values()) == pytest.approx(
        result['actual']['delivered_energy']['annual_nonrenewable_primary_kwh'])
    graphic = protocol['graphical_indicator_data']
    delivered = graphic['classification_indicators']['delivered']
    assert delivered['energy_class'] == protocol['indicators']['delivered']['energy_class']
    assert delivered['upper_bounds_A_to_F']['B'] == pytest.approx(.9*delivered['classification_reference'])
    assert graphic['delivered_by_carrier']['gas']['share_percent'] == pytest.approx(100.)
    assert graphic['classification_indicators']['mean_u']['status'] == 'not_calculated'
    assert not protocol['complete_protocol'] and not protocol['can_issue']
    water_body=copy.deepcopy(body)
    actual_water=water_body['comparison']['actual']
    owner=next(iter(actual_water['zones']))
    supply=actual_water['zones'][owner]['services']['heating']
    actual_water['zones'][owner]['services']['dhw']=dict(
        supply=supply,drawn_l=[1000.]+[0.]*11,temperature_lift_k=40.,
        unrecovered_storage_and_distribution_kwh=[0.]*12)
    water_body['comparison']['classification']['building']['zones'][owner]['services']['dhw']=copy.deepcopy(
        actual_water['zones'][owner]['services']['dhw'])
    actual_water['dhw_physical_losses_by_owner']={owner:[dict(
        id='tank-protocol',kind='tank',source_basis=basis,conductance_w_k=2.,
        operating_boundary='maintained_water_temperature_no_separate_cooldown',
        mean_water_c=[60.]*12,mean_surroundings_c=[20.]*12,operating_hours=[250.]+[0.]*11,
        receiving_zone=owner,recoverable_fraction=.5)]}
    assert client.post(url, json=water_body).status_code == 422
    project_without_water = project
    project = complete(project, dhw=dict(installed=True, details='Synthetic storage test'))
    for suffix in ('', '/pdf'):
        missing_water = client.post(url+suffix, json=dict(body, revision=project.revision))
        assert missing_water.status_code == 422
        assert 'Měsíční příprava teplé vody' in missing_water.text
    calculated=client.post(url,json=dict(water_body, revision=project.revision))
    assert calculated.status_code==200,calculated.text
    project = project_without_water
    water_result=calculated.json()
    loss_book=water_result['protocol_data']['dhw_loss_operands_by_case']
    assert loss_book['actual']['thermal_operands_by_owner'][owner]['gross_loss_kwh'][0]==20.
    assert loss_book['actual']['thermal_operands_by_owner'][owner]['generator_need_kwh'][0]==pytest.approx(1000*4.18*40/3600+20)
    physical=loss_book['actual']['recovery_audit']['physical_components_by_owner'][owner][0]
    assert physical['input']['id']=='tank-protocol' and physical['potential_internal_gain_kwh'][0]==10.
    assert loss_book['reference']['thermal_operands_by_owner'][owner]['gross_loss_kwh'][0]==0.
    kinds = {face['source_surface']: face['construction'] for face in audit['surfaces']}
    kinds.update({opening['source_opening']: 'window' if opening['kind']=='Window' else 'door'
                  for opening in audit['openings']})
    selections = {surface['id']: dict(element=kinds[surface['id']], adjacent='outdoors',
        source_basis=basis, tilt_deg=0. if kinds[surface['id']]=='roof' else None)
        for z in building['zones'].values() for surface in z['surfaces']}
    source = dict(source_basis=dict(basis, edition='2025'), design_outdoor_c=-12.,
        zone_design_temperatures_c={zid: 20. for zid in building['zones']})
    comparison.update(requirement=dict(source_basis=basis, building=copy.deepcopy(building)),
                      requirement_regime='existing_or_changed')
    derived = client.post(url, json=dict(body, exterior_reference=source))
    assert derived.status_code == 200, derived.text
    pdf = client.post(url+'/pdf', json=dict(body, exterior_reference=source))
    assert pdf.status_code == 200 and pdf.headers['content-type'] == 'application/pdf'
    reader = PdfReader(BytesIO(pdf.content))
    assert len(reader.pages) == 1
    printed = reader.pages[0].extract_text()
    assert 'Pracovní výpočetní příloha PENB' in printed
    assert 'Požadavková ref.' in printed
    assert derived.json()['input_sha256'] in printed
    for case_months in derived.json()['protocol_data']['monthly_delivered_by_case'].values():
        value = case_months[0]['delivered_kwh']
        assert f'{value:,.1f}'.replace(',', ' ').replace('.', ',') in printed
    (tmp_path/'monthly-annex.pdf').write_bytes(pdf.content)
    pump_case = copy.deepcopy(body)
    pump = dict(source_basis=basis, pump_base_definition='documented_unregulated_equivalent_operating_mean',
        pump_base_w=[100.]+[0.]*11, pump_operating_hours=[100.]+[0.]*11,
        other_auxiliary_electricity_kwh=[2.]+[0.]*11)
    pump_case['comparison']['reference_heating_auxiliary'] = {
        purpose: {zid: pump for zid in building['zones']} for purpose in ('classification', 'requirement')}
    pump_pdf = client.post(url+'/pdf', json=pump_case)
    assert pump_pdf.status_code == 200, pump_pdf.text
    pump_text = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(pump_pdf.content)).pages)
    assert 'Referenční pomocná elektřina vytápění po měsících' in pump_text
    assert 'Vazba podkladů na přezkoumané originály není doložena.' in pump_text
    assert '5,4' in pump_text and '7,4' in pump_text
    assert 'reference_requirement' in derived.json()['protocol_data']['monthly_delivered_by_case']
    audit_u = derived.json()['exterior_reference_audit']
    exterior_walls = {f['source_surface']: f['gross_area_m2'] for f in audit['surfaces']
                      if f['boundary']=='Outdoors' and f['construction']=='wall'}
    assert audit_u['classification']['analytic_vertical_facade_area_m2'] == pytest.approx(sum(exterior_walls.values()))
    assert audit_u['classification']['analytic_vertical_window_area_m2'] == pytest.approx(sum(
        o['area_m2'] for o in audit['openings'] if o['kind']=='Window' and o['parent_surface'] in exterior_walls))
    assert not audit_u['classification']['external_dimensions_independently_verified']
    wall_id = next(sid for sid in selections if kinds[sid]=='wall')
    assert next(r for r in audit_u['classification']['elements'] if r['id']==wall_id)['u_reference_w_m2k'] == pytest.approx(.21)
    assert next(r for r in audit_u['requirement']['elements'] if r['id']==wall_id)['u_reference_w_m2k'] == pytest.approx(.30)
    protocol_f = derived.json()['protocol_data']['envelope_inputs_by_zone']
    assert next(p['u_w_m2k'] for z in protocol_f['reference'].values()
                for p in z['exterior'] if p['id']==wall_id) == pytest.approx(.21)
    assert next(p['u_w_m2k'] for z in protocol_f['actual'].values()
                for p in z['exterior'] if p['id']==wall_id) == pytest.approx(1.)
    assert derived.json()['references']['classification']['building']['annual_heating_need_kwh'] < response.json()['references']['classification']['building']['annual_heating_need_kwh']
    selections[wall_id]['element'] = 'door'
    assert client.post(url, json=dict(body, exterior_reference=dict(source, selections=selections))).status_code == 422
    selections[wall_id]['element'] = 'wall'
    roof_id = next(sid for sid in selections if kinds[sid]=='roof')
    selections[roof_id]['tilt_deg'] = 45.
    assert client.post(url, json=dict(body, exterior_reference=dict(source, selections=selections))).status_code == 422
    assert client.post(url, json=dict(body, exterior_reference=dict(source, vertical_window_area_m2=0.))).status_code == 422
    assert project.model_dump_json() == before
    assert client.post(url, json=dict(body, geometry_sha256='f'*64)).status_code >= 400
    assert client.post(url, json=dict(body, revision=project.revision+1)).status_code >= 400
    route = dict(method='CZ264:2024-explicit-requirement-route', source_basis=basis,
                 purpose='existing_sale_or_rent', exemptions_claimed=False)
    assert client.post(url, json=dict(body, requirement_route=route)).status_code == 422
    sale = dict(comparison, requirement=None, requirement_regime=None)
    sale_result = client.post(url, json=dict(body, comparison=sale, requirement_route=route))
    assert sale_result.status_code == 200, sale_result.text
    assert not sale_result.json()['protocol_data']['requirement_assessment']['applicable']
    sale_pdf = client.post(url+'/pdf', json=dict(body, comparison=sale, requirement_route=route))
    assert sale_pdf.status_code == 200, sale_pdf.text
    assert 'Prodej nebo pronájem' in PdfReader(BytesIO(sale_pdf.content)).pages[-1].extract_text()
    route['purpose'] = 'new_building_from_2022'
    assert client.post(url, json=dict(body, requirement_route=route)).status_code == 422
    project = complete(project, purpose=dict(purpose='new_building', assessed_state='proposed'),
                       dhw=dict(installed=False))
    body['revision'] = project.revision
    assert client.post(url, json=dict(body, requirement_route=route)).status_code == 422
    comparison['requirement_regime'] = 'nzeb_2022'
    # More efficient actual sources ensure the two energetic checks pass;
    # absence of a supported Uem prevents the overall new-building pass.
    for monthly_zone in comparison['requirement']['building']['zones'].values():
        monthly_zone['services']['heating']['efficiency'] = .1
    reviewed = client.post(url, json=dict(body, requirement_route=route))
    assert reviewed.status_code == 200, reviewed.text
    assessment = reviewed.json()['protocol_data']['requirement_assessment']
    assert assessment['missing_indicators'] == ['mean_u']
    assert all(check['satisfied'] for check in assessment['checks'])
    assert assessment['all_applicable_requirements_satisfied'] is None
    requirement_pdf = client.post(url+'/pdf', json=dict(body, requirement_route=route))
    assert requirement_pdf.status_code == 200, requirement_pdf.text
    printed_requirements = PdfReader(BytesIO(requirement_pdf.content)).pages[-1].extract_text()
    assert 'Plnění požadavků na energetickou náročnost' in printed_requirements
    assert 'Nelze uzavřít' in printed_requirements and 'Chybí' in printed_requirements
    assert 'Neobnovitelná primární energie' in printed_requirements
    (tmp_path/'monthly-I.pdf').write_bytes(requirement_pdf.content)
    ground_areas = {f['source_surface']: f['gross_area_m2'] for f in audit['surfaces'] if f['boundary']=='Ground'}
    exterior_areas = {p['id']: p['area_m2'] for z in building['zones'].values() for p in z['surfaces']}
    evidence = dict(source_basis=basis, exterior_areas_m2=exterior_areas, ground_areas_m2=ground_areas,
        ground_boundary='source_design_conductance_with_reference_floor_minimum_included',
        actual_bridge_boundary='monthly_outdoor_bridge_sum_covers_all_design_envelope_bridges_once',
        ground_design_conductance_by_case_w_k={
            role: {sid: 10. for sid in ground_areas} for role in ('actual', 'classification', 'requirement')})
    envelope = client.post(url, json=dict(body, requirement_route=route, exterior_reference=source,
                                          mean_envelope=evidence))
    assert envelope.status_code == 200, envelope.text
    result = envelope.json()
    actual_u = (sum(exterior_areas.values())+10*len(ground_areas))/(sum(exterior_areas.values())+sum(ground_areas.values()))
    assert result['indicators']['mean_u']['actual_w_m2k'] == pytest.approx(actual_u)
    schedule = result['protocol_data']['envelope_schedule']
    assert {row['id']: row['area_m2'] for row in schedule['exterior']} == pytest.approx(exterior_areas)
    assert {row['id']: row['area_m2'] for row in schedule['ground']} == pytest.approx(ground_areas)
    assert all(row['construction_u_w_m2k'] is None and
               row['design_conductance_by_case_w_k']['actual'] == 10. for row in schedule['ground'])
    for row in schedule['exterior']:
        references = row['reference_u_by_purpose_w_m2k']
        assert row['required_un20_w_m2k'] > 0
        assert row['ratio_actual_to_classification_reference'] == pytest.approx(
            row['construction_u_w_m2k']/references['classification'])
        assert set(references) == {'classification', 'requirement'}
    mean_graphic = result['protocol_data']['graphical_indicator_data']['classification_indicators']['mean_u']
    assert mean_graphic['actual'] == pytest.approx(actual_u)
    assert mean_graphic['classification_reference'] == result['mean_envelope']['classification']['mean_u_w_m2k']
    checks = {row['indicator']: row for row in result['requirement_assessment']['checks']}
    assert checks['mean_u']['actual'] == pytest.approx(actual_u)
    assert checks['mean_u']['maximum'] == result['protocol_data']['mean_envelope']['requirement']['mean_u_w_m2k']
    evidence['ground_construction_u'] = {sid: dict(source_basis=basis, u_w_m2k=.31) for sid in ground_areas}
    with_ground_u = dict(body, requirement_route=route, exterior_reference=source, mean_envelope=evidence)
    updated = client.post(url, json=with_ground_u)
    assert updated.status_code == 200, updated.text
    updated_result = updated.json()
    assert updated_result['mean_envelope'] == result['mean_envelope']
    assert all(row['construction_u_w_m2k'] == .31 for row in
               updated_result['protocol_data']['envelope_schedule']['ground'])
    transfer_case = copy.deepcopy(with_ground_u)
    transfer_case['comparison']['actual']['independent_heating_transfer'] = {
        zid: dict(source_basis=basis, emission_efficiency=.9, distribution_efficiency=.8,
            loss_boundary='distribution_and_emission_losses_unrecovered')
        for zid in comparison['actual']['zones']}
    pdf = client.post(url+'/pdf', json=transfer_case)
    assert pdf.status_code == 200, pdf.text
    pages = PdfReader(BytesIO(pdf.content)).pages
    ground_pages = [page.extract_text() for page in pages if 'H ref. klas.' in page.extract_text()]
    assert any('0,31' in page and 'U konstrukce' in page for page in ground_pages)
    assert any('Tepelná bilance rozvodů a sdílení' in page.extract_text() for page in pages)
    (tmp_path/'monthly-F.pdf').write_bytes(pdf.content)
    evidence['ground_design_conductance_by_case_w_k']['requirement'].pop(next(iter(ground_areas)))
    assert client.post(url, json=dict(body, requirement_route=route, exterior_reference=source,
                                      mean_envelope=evidence)).status_code == 422
    import hashlib
    from backend import source_data
    def save(draft, *, expected, **kwargs):
        assert expected == project.revision
        return draft.model_copy(update={'revision': expected+1})

    monkeypatch.setattr(store, 'save', save)
    inputs = {key: value for key, value in body.items() if key != 'revision'}
    inputs['comparison'] = copy.deepcopy(comparison)
    sourced_zone = inputs['comparison']['actual']['zones'][owner]
    sourced_zone['services'] = copy.deepcopy(sourced_zone['services'])
    sourced_zone['services']['heating']['efficiency'] = efficiency
    from backend.penb_alternative_intake import digest
    text = b'Authored synthetic monthly calculation input schedule.'
    sha = hashlib.sha256(text).hexdigest()
    inputs['technical_exclusions'] = dict(
        baseline_sha256=digest(monthly.Building.model_validate(inputs['comparison']['actual']).model_dump(mode='json')),
        assessments=[dict(family=family, conclusion='installation_or_connection_not_feasible',
            finding='Synthetic source states that this installation cannot be implemented.',
            assessor='Synthetic tester', source_basis=dict(basis, sha256=sha))
            for family in ('renewables', 'cogeneration', 'district_heat', 'heat_pump')])
    proposed = copy.deepcopy(comparison['actual'])
    for zone_values in proposed['zones'].values():
        zone_values['services']['heating']['efficiency'] = 1.
    inputs['recommendation'] = dict(baseline_sha256=inputs['technical_exclusions']['baseline_sha256'],
        source_basis=dict(basis, sha256=sha),
        measures=[dict(id='generator', description='Improve generator efficiency in the synthetic case.',
            technical_feasibility_basis=dict(basis, sha256=sha), reporting_step='systems')],
        realization='Use the documented equipment.', costs='Obtain a quote for the whole measure.',
        financing='Pay from the synthetic investment budget.', building=proposed)
    inputs['generator_ratings'] = [dict(service='heating', zone_id=zid, kind='boiler',
        carrier='gas', nominal_output_kw=8., source_basis=dict(basis, sha256=sha))
        for zid in comparison['actual']['zones']]
    inputs['document_identity'] = dict(source_basis=dict(basis, sha256=sha),
        municipality='Brno', municipality_part='Město', street='SYNTHETIC TEST', postal_code='602 00',
        house_number='15', cadastral_territory='Testovací katastr', parcel_numbers=['1/2'],
        predominant_use='Bydlení', construction_period='1990', building_heritage_protected=False,
        territory_heritage_protected=False, building_description='Doložený syntetický objekt pro zkoušku.',
        external_conditioned_volume_m3=280., zone_reference_areas_m2={
            zid: value['energy_reference_area_m2'] for zid,value in comparison['zones'].items()},
        part_of_project_documentation=False)
    registered = client.post(url.rsplit('/', 1)[0]+'/monthly-source-cases',
        json=dict(revision=project.revision, case_id='monthly-case', inputs=inputs))
    assert registered.status_code == 200, registered.text
    receipt = registered.json()
    assert not receipt['source_fact_created']
    registered_project = project.model_copy(update={'revision': receipt['revision'],
        'penb': dict(project.penb, monthly_source_cases={'monthly-case': receipt['inputs']})})
    monkeypatch.setattr(store, 'DATA', tmp_path)
    original = tmp_path/'evidence'/registered_project.id/'monthly-source'/'source.txt'
    original.parent.mkdir(parents=True)
    original.write_bytes(text)
    registered_project.evidence.append(dict(id='monthly-source', filename='source.txt', kind='document',
        sha256=sha, bytes=len(text), pages=1))
    ref = dict(fact_id='monthly-comparison', target_path=receipt['target_path'],
        asset_sha256=sha, locator='Whole monthly comparison')
    source_record = source_data.Record(revision=receipt['revision'], facts=[
        dict(id=ref['fact_id'], subject='Monthly input schedule', property='whole_monthly_case',
             status='documented', value=receipt['inputs'], unit='JSON',
             source_refs=[dict(asset_id='monthly-source', page=1, locator='Whole schedule', method='text')],
             targets=[receipt['target_path']], scope='whole_building', disposition='use',
             note='Authored synthetic monthly source and no energy approval.')],
        pages=[dict(asset_id='monthly-source', page=1, status='extracted', method='text',
                    note='Reviewed synthetic monthly inputs.', fact_ids=[ref['fact_id']])])
    registered_project = source_data.record(registered_project, source_record)
    monkeypatch.setattr(store, 'get', lambda project_id: registered_project)
    sourced = dict(inputs, revision=registered_project.revision, source_ref=ref)
    bound = client.post(url, json=sourced)
    assert bound.status_code == 200, bound.text
    protocol = bound.json()['protocol_data']
    assert protocol['project_operands_sha256'] == receipt['inputs_sha256']
    assert protocol['project_source_binding']['source_page_binding_verified']
    assert not protocol['generator_ratings']['missing']
    assert {row['zone_id'] for row in protocol['generator_ratings']['records']} == set(comparison['actual']['zones'])
    assert all(row['nominal_output_kw'] == 8. for row in protocol['generator_ratings']['records'])
    from backend.penb_monthly_project import MonthlyGeneratorRating, _monthly_generator_ratings
    declaration = MonthlyGeneratorRating.model_validate(inputs['generator_ratings'][0])
    with pytest.raises(ValueError, match='originál'):
        _monthly_generator_ratings(monthly.Building.model_validate(comparison['actual']), [declaration], None)
    readiness = protocol['document_readiness']
    assert readiness['source_operands_verified'] and readiness['annual_energy_balances_checked']
    assert readiness['sections']['A']['status'] == 'working_data_available'
    for schedule in protocol['system_schedule_by_case'].values():
        assert schedule['annual_carrier_and_auxiliary_balances_checked']
        assert all(row['source_inputs']['carrier'] == 'gas' and not row['shared_generation']
                   for row in schedule['rows'] if row['service'] == 'heating')
    assert readiness['sections']['F']['missing'] == ['mean_envelope', 'formal_envelope_schedule']
    for role, zones in protocol['annual_gain_operands_by_case_and_zone'].items():
        for zone_id, operands in zones.items():
            months = protocol['monthly_thermal_balance_by_zone'][role][zone_id]
            assert operands['monthly_gain_balance_checked']
            assert operands['declared_internal_kwh'] == pytest.approx(sum(
                row['declared_internal_kwh'] for row in months))
    from backend.penb_document import _monthly_gain_operands
    assert not _monthly_gain_operands({'actual': {'z': [dict(months[0],
        gains_kwh=months[0]['gains_kwh'] + 1.)]}})['actual']['z']['monthly_gain_balance_checked']
    for role, flow in protocol['heating_flow_by_case'].items():
        assert flow['monthly_balances_checked'] and flow['annual_building_balance_checked']
        assert flow['annual_building']['heating_need_kwh'] == pytest.approx(sum(
            row['heating_need_kwh'] for months in protocol['monthly_thermal_balance_by_zone'][role].values()
            for row in months))
    from backend.penb_document import _monthly_heating_flow_summary
    broken_flow = dict(months[0], heating_need_kwh=months[0]['heating_need_kwh'] + 1.)
    assert not _monthly_heating_flow_summary({'z': [broken_flow]})['monthly_balances_checked']
    section_e = protocol['section_E_working']
    assert section_e['reconciled'] and not section_e['formal_attribution_accepted']
    assert section_e['heating_need_kwh'] == pytest.approx(bound.json()['actual']['annual_heating_need_kwh'])
    assert section_e['heating_need_kwh_m2'] == pytest.approx(
        section_e['heating_need_kwh']/protocol['energy_reference_area_m2'])
    assert readiness['sections']['E']['missing'] == ['formal_thermal_flow_attribution']
    assert readiness['sections']['K']['status'] == 'awaiting_specialist'
    assert not any(protocol['signature_block'].values())
    assert not readiness['complete_unsigned_document_ready']
    from backend.penb_document import _monthly_document_review
    corrupted = copy.deepcopy(protocol)
    corrupted['monthly_delivered_by_case']['reference'][0]['delivered_kwh'] += 1.
    assert _monthly_document_review(corrupted, bound.json())['sections']['D']['status'] == 'incomplete'
    assert protocol['identification']['formal_identity']['cadastral_territory'] == 'Testovací katastr'
    assert protocol['working_sections']['H'] == 'alternative_review'
    assessments = protocol['alternative_review']['assessments']
    assert len(assessments) == 4
    assert all(row['technical'] is False and row['economic'] is None and row['ecological'] is None
        for row in assessments)
    assert not protocol['alternative_review']['annual_alternative_calculation_performed']
    assert protocol['working_sections']['J'] == 'recommendation_review'
    recommendation = protocol['recommendation_review']
    assert len(recommendation['monthly_delivered']) == 12
    assert recommendation['heating_need_saving_kwh'] == 0.
    assert recommendation['delivered_energy_saving_kwh'] == pytest.approx(
        bound.json()['actual']['delivered_energy']['annual_delivered_kwh']
        - section_e['heating_need_kwh'])
    assert not recommendation['independent_savings_added']
    with_sections = client.post(url+'/pdf', json=sourced)
    assert with_sections.status_code == 200
    reader = PdfReader(BytesIO(with_sections.content))
    graphic_page, first, *details, second = [page.extract_text() for page in reader.pages]
    detail_text = '\n'.join(details)
    for heading in ('B · Dodaná energie', 'C · Primární energie', 'D · Měsíční dodaná energie',
                    'E · Roční tepelná bilance', 'F · Konstrukce obálky', 'G · Technické systémy'):
        assert heading in detail_text
    assert 'PRACOVNÍ NÁHLED' in graphic_page and 'Rozdělení dodané energie' in graphic_page
    assert 'Energonošitel a dodávka' in detail_text and 'Pomocná elektřina' in detail_text
    assert 'Účinnost 0,900' in detail_text
    assert 'Účinnost I–XII: 0,750 / 0,800 / 0,850' in ' '.join(detail_text.split())
    assert 'Jmenovitý výkon 8,000 kW' in detail_text
    assert 'Tepelná bilance rozvodů a sdílení' in detail_text
    assert 'Samostatná bilance chybí' in ' '.join(detail_text.split())
    assert 'Zemní plyn' in graphic_page and 'SYNTHETIC TEST' in graphic_page
    assert '602 00 Brno' in graphic_page and 'Testovací katastr' in graphic_page
    assert 'A · Identifikace a popis budovy' in detail_text
    assert 'Pracovní výpočetní příloha PENB' in first
    assert 'Posouzení alternativních systémů' in second and 'Doporučený soubor opatření' in second
    assert 'Neposouzeno' in second and 'Use the documented equipment.' in second
    assert receipt['inputs_sha256'] in second
    (tmp_path/'monthly-HJ.pdf').write_bytes(with_sections.content)
    verification = dict(request=sourced, protocol_sha256=bound.json()['protocol_sha256'])
    verified = client.post(url+'/verify', json=verification)
    assert verified.status_code == 200, verified.text
    assert verified.json()['protocol_reproduced'] and not verified.json()['can_issue']
    assert verified.json()['project_operands_sha256'] == receipt['inputs_sha256']
    assert client.post(url+'/verify', json=dict(verification, protocol_sha256='0'*64)).status_code == 422
    unbound = {key: value for key, value in sourced.items() if key != 'source_ref'}
    assert client.post(url+'/verify', json=dict(verification, request=unbound)).status_code == 422
    altered = copy.deepcopy(sourced)
    altered['comparison']['actual']['zones'][owner]['services']['heating']['efficiency'] = .6
    assert client.post(url, json=altered).status_code == 422
    original.write_bytes(text.replace(b'Authored', b'Modified'))
    assert client.post(url, json=sourced).status_code == 422
    assert client.post(url+'/verify', json=verification).status_code == 422
    monkeypatch.setattr(store, 'get', lambda project_id: project)
    project = complete(project, cooling=dict(installed=True, details='Synthetic cooling'))
    hourly_only = dict(body, revision=project.revision)
    for suffix, payload in (('', hourly_only), ('/pdf', hourly_only),
                            ('/verify', dict(request=hourly_only, protocol_sha256='0'*64))):
        response = client.post(url+suffix, json=payload)
        assert response.status_code == 422, response.text
        assert response.json()['code'] == 'penb_project_requires_hourly'
        assert response.json()['service_reasons'] == {'cooling': 'present'}
        assert response.json()['hourly_preview_path'] == '/api/projects/monthly-project-test/penb/pipeline/preview'

    project = complete(project, renewables=dict(installed=True, produces_electricity=False,
        details='Synthetic non-electric solar heat installation'))
    response = client.post(url, json=dict(body, revision=project.revision))
    assert response.status_code == 422, response.text
    assert response.json()['code'] == 'penb_monthly_system_not_supported'
    assert response.json()['unsupported_systems'] == ['non_electric_renewables']
    assert response.json()['hourly_preview_path'] == '/api/projects/monthly-project-test/penb/pipeline/preview'

    # Simulate stored typed sidecars after intake. Their operands are read
    # by the hourly composer, not by the monthly calculation.
    records = {row['key']: row for row in project.penb['inputs']}
    records['renewables']['value']['installed'] = False
    records['heating']['value']['calculation'] = {'heating_emissions_by_zone': {'z': {}}}
    records['ventilation']['value']['pipeline_systems'] = {'ahu': {'actual': {'system_id': 'ahu'}}}
    records['heating']['value']['pipeline_systems'] = {'local_generation': {'actual': {'system_id': 'heat'}}}
    for suffix, payload in (('', dict(body, revision=project.revision)),
                            ('/pdf', dict(body, revision=project.revision)),
                            ('/verify', dict(request=dict(body, revision=project.revision), protocol_sha256='0'*64))):
        response = client.post(url+suffix, json=payload)
        assert response.status_code == 422, response.text
        assert response.json()['code'] == 'penb_monthly_system_not_supported'
        assert response.json()['unsupported_systems'] == ['heating_emissions_by_zone', 'ahu', 'local_generation']

    records['ventilation']['value'].pop('pipeline_systems')
    records['heating']['value'].pop('pipeline_systems')
    records['heating']['value']['calculation'] = {'heating_emission': {}}
    response = client.post(url, json=dict(body, revision=project.revision))
    assert response.status_code == 422, response.text
    assert response.json()['code'] == 'penb_monthly_system_not_supported'
    assert response.json()['unsupported_systems'] == ['heating_emission']

    records['heating']['value']['calculation'] = {'heating_circuits': [{'id': 'hourly-distribution'}]}
    records['dhw']['value']['calculation'] = {'dhw_distribution': {'hourly': True}}
    payload = dict(body, revision=project.revision)
    overview = client.get('/api/projects/monthly-project-test/penb')
    assert overview.status_code == 200, overview.text
    assert overview.json()['monthly_unsupported_systems'] == ['dhw_distribution', 'heating_circuits']
    assert overview.json()['required_timestep'] == 'monthly_or_hourly'
    for suffix, args in (('', payload), ('/pdf', payload),
                         ('/verify', dict(request=payload, protocol_sha256='0'*64))):
        routed = client.post(url+suffix, json=args)
        assert routed.status_code == 422, routed.text
        assert routed.json()['unsupported_systems'] == ['dhw_distribution', 'heating_circuits']
        assert routed.json()['hourly_preview_path'] == '/api/projects/monthly-project-test/penb/pipeline/preview'


def test_monthly_shared_plant_allocates_one_runtime_and_carrier_budget():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.penb_assessment_pdf import create_monthly_working_pdf
    from backend.penb_document import _monthly_system_schedule, prepare_monthly

    raw = zone().model_dump()
    basis = raw['parameter_basis']
    supply = dict(source_basis=basis, carrier='gas', efficiency=1.,
        input_boundary='delivered_energy_net_calorific_value_for_fuels', auxiliary_electricity_kwh=[0.]*12)
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, dhw=dict(supply=supply, drawn_l=[1000.]*12, temperature_lift_k=40.,
            unrecovered_storage_and_distribution_kwh=[0.]*12), lighting=None)
    plant = dict(id='boiler', kind='boiler', carrier='gas', source_basis=basis,
        performance_basis='net_calorific_value', heating_performance=.8, dhw_performance=.9,
        heating_available_kw=10., dhw_available_kw=5., available_hours=.5,
        auxiliary_active_w=100., auxiliary_standby_w=10., standby_heating_fraction=.25)
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=basis,
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': raw}, partitions=[], shared_standby_owner_zone='z',
        shared_supply=dict(method='declared_performance_shared_time_budget', source_basis=basis,
                           service_priority='dhw_first', sources=[plant]))
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=body)
    assert response.status_code == 200, response.text
    out = response.json()
    january = out['delivered_energy']['monthly'][0]
    h = 2.1*744
    w = 1000*4.18*40/3600
    runtime = h/10+w/5
    assert january['carrier_kwh_by_service']['heating']['gas'] == pytest.approx(h/.8)
    assert january['carrier_kwh_by_service']['dhw']['gas'] == pytest.approx(w/.9)
    assert sum(january['auxiliary_kwh_by_service'].values()) == pytest.approx(runtime*.1+(372-runtime)*.01)
    assert out['shared_supply_audit']['period'] == 'monthly'
    operating_calendar = copy.deepcopy(body)
    operating_calendar['zones']['z']['climate'][0]['temperature_c'] = 30.
    operating_calendar['zones']['z']['services']['dhw']['drawn_l'][0] = 0.
    operating_calendar['shared_supply']['sources'][0]['heating_available_kw'] = 2.
    operating_calendar['shared_supply']['sources'].append(dict(
        plant, id='backup', auxiliary_active_w=60., auxiliary_standby_w=5.))
    legacy_response = client.post('/api/penb/monthly-building-heating', json=operating_calendar)
    assert legacy_response.status_code == 200, legacy_response.text
    allocation = dict(source_basis=basis, active_services_by_month=['heating_and_dhw']*12)
    operating_calendar['shared_generation_auxiliary_allocation'] = allocation
    response = client.post('/api/penb/monthly-building-heating', json=operating_calendar)
    assert response.status_code == 200, response.text
    split = response.json()
    old_months = legacy_response.json()['delivered_energy']['monthly']
    new_months = split['delivered_energy']['monthly']
    shared_audit = split['shared_supply_audit']
    allocation_audit = shared_audit['generation_auxiliary_allocation']
    assert allocation_audit['input'] == allocation
    assert allocation_audit['generator_output_kwh_by_service']['heating'][0] == 0.
    assert allocation_audit['generator_output_kwh_by_service']['dhw'][0] == 0.
    assert new_months[0]['auxiliary_kwh_by_service']['heating'] == pytest.approx(372.*.015/2)
    assert new_months[0]['auxiliary_kwh_by_service']['dhw'] == pytest.approx(372.*.015/2)
    assert all(source['services']['heating']['period_flows']['generator_output_kwh'][1] > 0.
               for source in shared_audit['sources'])
    heat = 2.1*672
    first_source_heat = (336.-w/5.)*2.
    second_source_hours = (heat-first_source_heat)/10.
    auxiliary = 336.*.1+second_source_hours*.06+(336.-second_source_hours)*.005
    assert new_months[1]['auxiliary_kwh_by_service']['heating'] == pytest.approx(auxiliary*heat/(heat+w))
    assert new_months[1]['auxiliary_kwh_by_service']['dhw'] == pytest.approx(auxiliary*w/(heat+w))
    for actual, original in zip(new_months, old_months, strict=True):
        assert sum(actual['auxiliary_kwh_by_service'].values()) == pytest.approx(
            sum(original['auxiliary_kwh_by_service'].values()))
        for use in ('heating', 'dhw'):
            assert actual['carrier_kwh_by_service'][use]['gas'] == original['carrier_kwh_by_service'][use]['gas']
    protocol = _monthly_system_schedule(split)
    assert protocol['shared_generation_auxiliary_allocation'] == allocation_audit
    assert protocol['monthly_shared_source_balances_checked']
    altered = copy.deepcopy(split)
    for book in (altered['delivered_energy'], altered['zones']['z']['delivered_energy']):
        for index, shift in enumerate((.01, -.01)):
            row = book['monthly'][index]
            for use, delta in (('heating', shift), ('dhw', -shift)):
                row['auxiliary_kwh_by_service'][use] += delta
                row['carrier_kwh_by_service'][use]['electricity'] += delta
    altered_schedule = _monthly_system_schedule(altered)
    assert altered_schedule['annual_carrier_and_auxiliary_balances_checked']
    assert not altered_schedule['monthly_shared_source_balances_checked']
    electric_backup = copy.deepcopy(operating_calendar)
    electric_backup['shared_supply']['sources'][1].update(kind='resistance', carrier='electricity',
        performance_basis='delivered_heat_ratio', heating_performance=1., dhw_performance=1.)
    response = client.post('/api/penb/monthly-building-heating', json=electric_backup)
    assert response.status_code == 200, response.text
    mixed = response.json()
    assert mixed['delivered_energy']['monthly'][1]['carrier_kwh_by_service']['heating']['electricity'] > (
        mixed['delivered_energy']['monthly'][1]['auxiliary_kwh_by_service']['heating'])
    assert _monthly_system_schedule(mixed)['monthly_shared_source_balances_checked']
    reference = {key: value for key, value in operating_calendar.items() if not key.startswith('shared_')}
    comparison = monthly.compare(monthly.Comparison.model_validate(dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=operating_calendar,
        classification=dict(source_basis=basis, building=reference),
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)})))
    comparison.update(project_id='test-monthly-auxiliary', revision=1, geometry_sha256='b'*64,
        envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
        generator_ratings={'records': [], 'missing': []}, zone_equipment={key: {'records': {}, 'missing': []}
                                                         for key in ('ventilation', 'lighting')})
    report = prepare_monthly(comparison, project_name='Měsíční pomocná energie', identity=None)
    pdf = PdfReader(BytesIO(create_monthly_working_pdf(report, 'Měsíční pomocná energie')))
    printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
    assert 'pomocnou elektřinu před rozdělením podle rovnice 30' in printed
    assert 'Pomocná elektřina společné výroby po rozdělení podle rovnice 30' in printed
    allocation_audit['allocated_kwh_by_service']['heating'][0] += .01
    assert not _monthly_system_schedule(split)['monthly_shared_source_balances_checked']
    allocation['active_services_by_month'][0] = 'dhw'
    response = client.post('/api/penb/monthly-building-heating', json=operating_calendar)
    assert response.status_code == 200, response.text
    january = response.json()['delivered_energy']['monthly'][0]['auxiliary_kwh_by_service']
    assert january['heating'] == 0.
    assert january['dhw'] == pytest.approx(372.*.015)
    allocation['active_services_by_month'][0] = 'none'
    assert client.post('/api/penb/monthly-building-heating', json=operating_calendar).status_code == 422
    scheduled = copy.deepcopy(body)
    scheduled['shared_supply']['sources'][0]['available_hours'] = 1.
    scheduled['shared_supply']['sources'].append(dict(plant, id='backup', heating_performance=1.,
        dhw_performance=1., auxiliary_active_w=0., auxiliary_standby_w=0.))
    scheduled['shared_source_availability'] = {'boiler': dict(
        source_basis=basis, available_hours=[0.]+[350.]*11)}
    response = client.post('/api/penb/monthly-building-heating', json=scheduled)
    assert response.status_code == 200, response.text
    result = response.json()
    months = result['delivered_energy']['monthly']
    assert months[0]['carrier_kwh_by_service']['heating']['gas'] == pytest.approx(h)
    assert months[0]['carrier_kwh_by_service']['dhw']['gas'] == pytest.approx(w)
    assert months[1]['carrier_kwh_by_service']['heating']['gas'] == pytest.approx(2.1*672/.8)
    assert result['shared_supply_audit']['sources'][0]['monthly_availability']['available_hours'][0] == 0.
    calendar = scheduled['shared_source_availability']['boiler']
    calendar['heating_available_kw'] = [10., 2.]+[10.]*10
    calendar['dhw_available_kw'] = [5., 2.]+[5.]*10
    response = client.post('/api/penb/monthly-building-heating', json=scheduled)
    assert response.status_code == 200, response.text
    result = response.json()
    february = result['delivered_energy']['monthly'][1]['carrier_kwh_by_service']
    primary_heat = (350.-w/2.)*2.
    assert february['heating']['gas'] == pytest.approx(primary_heat/.8 + 2.1*672-primary_heat)
    assert february['dhw']['gas'] == pytest.approx(w/.9)
    assert result['shared_supply_audit']['sources'][0]['monthly_availability']['heating_available_kw'][1] == 2.
    sources = result['shared_supply_audit']['sources']
    for index, required in enumerate(result['shared_supply_audit']['generator_output_required_kwh_by_service']['heating']):
        heating_flows = [source['services']['heating']['period_flows'] for source in sources]
        assert sum(flow['generator_output_kwh'][index] for flow in heating_flows) == pytest.approx(required)
        assert sum(flow['generator_output_coverage_fraction'][index] for flow in heating_flows) == pytest.approx(1.)
    assert sources[0]['services']['heating']['period_flows']['generator_output_kwh'][1] == pytest.approx(primary_heat)
    assert sum(service['period_flows']['active_hours'][1] for service in sources[0]['services'].values()) == pytest.approx(350.)
    with_efficiency = copy.deepcopy(scheduled)
    varied = with_efficiency['shared_source_availability']['boiler']
    varied['heating_efficiency'] = [.8, .7] + [.8]*10
    varied['dhw_efficiency'] = [.9, .85] + [.9]*10
    response = client.post('/api/penb/monthly-building-heating', json=with_efficiency)
    assert response.status_code == 200, response.text
    varied_result = response.json()
    source = varied_result['shared_supply_audit']['sources'][0]
    for service, output, efficiency in (('heating', primary_heat, .7), ('dhw', w, .85)):
        flows = source['services'][service]['period_flows']
        assert flows['carrier_input_kwh'][1] == pytest.approx(output/efficiency)
        for key in ('generator_output_kwh', 'active_hours', 'auxiliary_kwh'):
            assert flows[key] == sources[0]['services'][service]['period_flows'][key]
    assert _monthly_system_schedule(varied_result)['monthly_shared_source_balances_checked']
    source['monthly_availability']['dhw_efficiency'][1] = .9
    assert not _monthly_system_schedule(varied_result)['monthly_shared_source_balances_checked']
    varied['dhw_efficiency'][1] = 1.05
    response = client.post('/api/penb/monthly-building-heating', json=with_efficiency)
    assert response.status_code == 200, response.text
    lhv = response.json()['shared_supply_audit']['sources'][0]['services']['dhw']
    assert lhv['period_flows']['carrier_input_kwh'][1] == pytest.approx(w/1.05)
    with_efficiency['shared_supply']['sources'][0].update(
        performance_basis='gross_calorific_value', fuel_hhv_lhv_ratio=1.1)
    assert client.post('/api/penb/monthly-building-heating', json=with_efficiency).status_code == 422
    calendar['heating_available_kw'][1] = 11.
    assert client.post('/api/penb/monthly-building-heating', json=scheduled).status_code == 422
    calendar['heating_available_kw'][1] = 2.
    scheduled['shared_source_availability']['boiler']['available_hours'][1] = 673.
    assert client.post('/api/penb/monthly-building-heating', json=scheduled).status_code == 422
    schedule = _monthly_system_schedule(out)
    assert schedule['annual_carrier_and_auxiliary_balances_checked']
    assert schedule['monthly_shared_source_balances_checked']
    assert _monthly_system_schedule(result)['monthly_shared_source_balances_checked']
    source_tampered = copy.deepcopy(result)
    flows = source_tampered['shared_supply_audit']['sources'][0]['services']['heating']['period_flows']
    flows['generator_output_kwh'][1] -= 1.
    flows['generator_output_kwh'][2] += 1.
    assert not _monthly_system_schedule(source_tampered)['monthly_shared_source_balances_checked']
    source_tampered = copy.deepcopy(result)
    hours = source_tampered['shared_supply_audit']['sources'][0]['services']['heating']['period_flows']['active_hours']
    hours[1] += 1.
    hours[2] -= 1.
    assert not _monthly_system_schedule(source_tampered)['monthly_shared_source_balances_checked']
    assert schedule['shared_sources'] == out['shared_supply_audit']['sources']
    assert all(row['shared_generation'] and row['source_inputs'] is None for row in schedule['rows']
               if row['service'] in ('heating', 'dhw'))
    corrupted = copy.deepcopy(out)
    corrupted['delivered_energy']['annual_auxiliary_kwh_by_service']['heating'] += 1.
    assert not _monthly_system_schedule(corrupted)['annual_carrier_and_auxiliary_balances_checked']
    transfer = dict(source_basis=basis, distribution_efficiency=.8, emission_efficiency=.9,
                    loss_boundary='distribution_and_emission_losses_unrecovered')
    body['shared_heating_transfer'] = {'z': transfer}
    distributed = client.post('/api/penb/monthly-building-heating', json=body)
    assert distributed.status_code == 200, distributed.text
    result = distributed.json()
    required = h/(.8*.9)
    assert result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['heating']['gas'] == pytest.approx(required/.8)
    audit = result['shared_supply_audit']['heating_transfer_by_zone']['z']
    assert audit['generator_output_required_kwh'][0] == pytest.approx(required)
    assert audit['emission_loss_kwh'][0]+audit['distribution_loss_kwh'][0] == pytest.approx(required-h)
    pump = dict(id='H-pump', source_basis=basis, electrical_power_w=[100.]*12,
        operating_hours=[100.]*12, to_water_fraction=.5, to_room_fraction=0.,
        water_heat_boundary='documented_concurrent_with_distribution_heat_demand')
    body['heating_pumps_by_owner'] = {'z': [pump]}
    pumped = client.post('/api/penb/monthly-building-heating', json=body)
    assert pumped.status_code == 200, pumped.text
    current = pumped.json()
    month = current['delivered_energy']['monthly'][0]
    assert month['carrier_kwh_by_service']['heating']['gas'] == pytest.approx((required-5.)/.8)
    assert current['heating_pump_audit']['owners']['z']['electricity_kwh'][0] == 10.
    assert month['auxiliary_kwh_by_service']['heating'] > 10.
    assert current['shared_supply_audit']['heating_transfer_by_zone']['z']['pump_heat_used_kwh'][0] == 5.
    raw = body['zones']['z']
    raw['unoccupied_months'] = [dict(raw['operation'][0], fraction=.25, heating_setpoint_c=0.,
        source_basis=basis, system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    original_boundary = body['temperature_boundary']
    body['temperature_boundary'] = 'documented_joint_occupancy_calendar'
    body['occupancy_calendar'] = [dict(month=1, source_basis=basis, states=[
        dict(fraction=.75, unoccupied_zones=[]), dict(fraction=.25, unoccupied_zones=['z'])])]
    pump['unoccupied_full_month_operation'] = {1: dict(source_basis=basis,
        electrical_power_w=200., operating_hours=100.)}
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422
    pump['occupancy_water_heat_boundary'] = 'documented_concurrent_heating_demand_without_inter_mode_storage'
    pumped = client.post('/api/penb/monthly-building-heating', json=body)
    assert pumped.status_code == 200, pumped.text
    current = pumped.json()
    audit = current['shared_supply_audit']['heating_transfer_by_zone']['z']
    occupied, vacant = audit['pump_occupancy_mode_thermal_balance']['1']
    assert occupied['pump_heat_used_kwh'] == 5.
    assert vacant['pump_heat_used_kwh'] == 0.
    assert vacant['pump_heat_unused_kwh'] == 10.
    assert audit['pump_heat_used_kwh'][0] == 3.75
    assert audit['pump_heat_unused_kwh'][0] == 2.5
    assert current['shared_supply_audit']['generator_output_required_kwh_by_service']['heating'][0] == pytest.approx(
        .75*(required-5.))
    assert _monthly_system_schedule(current)['annual_thermal_transfer_balances_checked']
    mode_balance = audit.pop('pump_occupancy_mode_thermal_balance')
    assert not _monthly_system_schedule(current)['annual_thermal_transfer_balances_checked']
    audit['pump_occupancy_mode_thermal_balance'] = mode_balance
    # Equal and opposite weighted errors preserve the monthly generator total.
    occupied['generator_need_kwh'] -= 1.
    vacant['generator_need_kwh'] += 3.
    assert not _monthly_system_schedule(current)['annual_thermal_transfer_balances_checked']
    raw.pop('unoccupied_months')
    body.pop('occupancy_calendar')
    body['temperature_boundary'] = original_boundary
    pump.pop('unoccupied_full_month_operation')
    pump.pop('occupancy_water_heat_boundary')
    pump.pop('water_heat_boundary')
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422
    body.pop('heating_pumps_by_owner')
    pipe = dict(id='H-pipe', kind='pipe', source_basis=basis, length_m=10.,
        linear_transmittance_w_mk=.2, mean_water_c=[50.]*12, mean_surroundings_c=[20.]*12,
        operating_hours=[100.]*12, operating_boundary='maintained_water_temperature_no_separate_cooldown',
        receiving_zone='z', recoverable_fraction=.5)
    body['heating_pipes_by_owner'] = {'z': [pipe]}
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422
    transfer['distribution_efficiency'] = 1.
    detailed = client.post('/api/penb/monthly-building-heating', json=body)
    assert detailed.status_code == 200, detailed.text
    out = detailed.json()
    thermal = out['zones']['z']['monthly'][0]
    assert thermal['recoverable_heating_pipe_gain_kwh'] == 3.
    assert out['heating_distribution_audit']['gross_loss_kwh_by_owner']['z'][0] == 6.
    expected = thermal['heating_need_kwh']/.9 + 6.
    assert out['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['heating']['gas'] == pytest.approx(expected/.8)
    hours = [m['hours'] - 100. for m in raw['climate']]
    pipe.update(operating_boundary='maintained_temperature_and_documented_off_intervals',
        cooldown=dict(source_basis=basis, water_volume_m3=.05, pipe_heat_capacity_j_k=0.,
            water_density_kg_m3=1000., specific_heat_kwh_kgk=.001,
            initial_water_c=[50.]*12, intervals_by_month=[[dict(count=1, duration_h=h)] for h in hours]))
    cooled = client.post('/api/penb/monthly-building-heating', json=body)
    assert cooled.status_code == 200, cooled.text
    part = cooled.json()['heating_distribution_audit']['pipes_by_owner']['z'][0]
    import math
    end_delta = 30.*math.exp(-.002*hours[0]/.05)
    assert part['off_loss_kwh'][0] == pytest.approx(.002*hours[0]*(30.+end_delta)/2)
    pipe['cooldown']['intervals_by_month'][0][0]['duration_h'] -= 1
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422
    body.pop('heating_pipes_by_owner')
    body['shared_heating_transfer'] = {}
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422
    body.pop('shared_heating_transfer')
    plant['available_hours'] = .2
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422

    from test_penb_heat_pump_seasonal_integration import seasonal
    plant.update(kind='heat_pump', carrier='electricity', performance_basis='cop',
                 heating_performance=4., dhw_performance=2., available_hours=.5)
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422
    plant.update(performance_basis='seasonal_operating_factor', heating_performance=1.,
                 dhw_performance=1., seasonal_heat_pump=seasonal(4., 2.).model_dump(mode="json"))
    hp_response = client.post('/api/penb/monthly-building-heating', json=body)
    assert hp_response.status_code == 200, hp_response.text
    book = hp_response.json()['delivered_energy']
    january = book['monthly'][0]
    expected_electricity = h/4+w/2+runtime*.1+(372-runtime)*.01
    assert january['carrier_kwh_by_service']['heating']['ambient'] == pytest.approx(h*.75)
    assert january['carrier_kwh_by_service']['dhw']['ambient'] == pytest.approx(w*.5)
    assert january['delivered_kwh'] == pytest.approx(expected_electricity+h*.75+w*.5)
    assert book['annual_nonrenewable_primary_kwh'] == pytest.approx(2.1*sum(
        row['carrier_kwh_by_service'][use]['electricity'] for row in book['monthly'] for use in ('heating', 'dhw')))


def test_monthly_dhw_gross_losses_stay_with_owner_and_heat_the_receiving_zone():
    raw=zone().model_dump()
    basis=raw['parameter_basis']
    series=lambda value:[value]+[0.]*11
    supply=dict(source_basis=basis,carrier='gas',input_boundary='delivered_energy_net_calorific_value_for_fuels',
                efficiency=.8,auxiliary_electricity_kwh=series(0.))
    raw['services']=dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply,dhw=None,lighting=None)
    owner=copy.deepcopy(raw)
    owner['services']['dhw']=dict(supply=supply,drawn_l=series(1000.),temperature_lift_k=40.,
                                  unrecovered_storage_and_distribution_kwh=series(0.))
    body=dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',applicability_basis=basis,
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'water':owner,'room':raw},partitions=[],
        dhw_loss_recovery_by_owner={'water':dict(source_basis=basis,gross_storage_and_distribution_loss_kwh=series(40.),
                                                recoverable_fraction_by_receiving_zone={'room':.5})})
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    url='/api/penb/monthly-building-heating'
    response=client.post(url,json=body)
    assert response.status_code==200,response.text
    out=response.json()
    water,room=out['zones']['water'],out['zones']['room']
    assert water['delivered_energy']['annual_carrier_kwh_by_service']['dhw']['gas']==pytest.approx(
        (1000*4.18*40/3600+40)/.8)
    assert room['monthly'][0]['recoverable_dhw_internal_gain_kwh']==20.
    assert room['monthly'][0]['internal_kwh']==20.
    assert room['annual_heating_need_kwh']<water['annual_heating_need_kwh']
    assert room['monthly'][1]['heating_need_kwh']==water['monthly'][1]['heating_need_kwh']
    recovery=body['dhw_loss_recovery_by_owner']['water']
    recovery['recoverable_fraction_by_receiving_zone']['water']=.51
    assert client.post(url,json=body).status_code==422
    del recovery['recoverable_fraction_by_receiving_zone']['water']
    owner['services']['dhw']['unrecovered_storage_and_distribution_kwh'][0]=40.
    assert client.post(url,json=body).status_code==422
    owner['services']['dhw']['unrecovered_storage_and_distribution_kwh'][0]=0.
    del body['dhw_loss_recovery_by_owner']
    component=dict(source_basis=basis,operating_boundary='maintained_water_temperature_no_separate_cooldown',
                   mean_water_c=[60.]*12,mean_surroundings_c=[20.]*12,operating_hours=series(250.),
                   receiving_zone='room')
    tank=dict(component,id='tank-A',kind='tank',conductance_w_k=2.,recoverable_fraction=.25)
    pipe=dict(component,id='pipe-A',kind='pipe',length_m=10.,linear_transmittance_w_mk=.2,recoverable_fraction=.75)
    body['dhw_physical_losses_by_owner']={'water':[tank,pipe]}
    physical=client.post(url,json=body)
    assert physical.status_code==200,physical.text
    out_physical=physical.json()
    assert out_physical['delivered_energy']==out['delivered_energy']
    audit=out_physical['dhw_loss_recovery_audit']['physical_components_by_owner']['water']
    assert [row['gross_loss_kwh'][0] for row in audit]==[20.,20.]
    assert [row['potential_internal_gain_kwh'][0] for row in audit]==[5.,15.]
    alternate = copy.deepcopy(body)
    alternate['temperature_boundary'] = 'documented_joint_occupancy_calendar'
    alternate['zones']['water']['unoccupied_months'] = [dict(owner['operation'][0],
        fraction=.25, heating_setpoint_c=15., source_basis=basis,
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    alternate['occupancy_calendar'] = [dict(month=1, source_basis=basis, states=[
        dict(fraction=.75, unoccupied_zones=[]), dict(fraction=.25, unoccupied_zones=['water'])])]
    alternate['dhw_physical_losses_by_owner']['water'][1]['unoccupied_full_month_operation'] = {
        1: dict(operating_hours=0., mean_water_c=60., mean_surroundings_c=20.)}
    response = client.post(url,json=alternate)
    assert response.status_code == 200, response.text
    output = response.json()
    assert output['zones']['water']['dhw_thermal_operands']['gross_loss_kwh'][0] == pytest.approx(35.)
    receiving = output['zones']['room']['monthly'][0]
    assert [state['balance']['recoverable_dhw_internal_gain_kwh']
            for state in receiving['occupancy_states']] == pytest.approx([20., 5.])
    assert receiving['recoverable_dhw_internal_gain_kwh'] == pytest.approx(16.25)
    pipe['id']='tank-A'
    assert client.post(url,json=body).status_code==422
    pipe['id']='pipe-A'
    pipe['operating_hours'][0]=745.
    assert client.post(url,json=body).status_code==422
    import math
    pipe['operating_hours']=[742.]+[m['hours'] for m in raw['climate'][1:]]
    tank['operating_hours']=series(250.)
    pipe['operating_boundary']='maintained_temperature_and_documented_off_intervals'
    pipe['cooldown']=dict(source_basis=basis,water_volume_m3=.01,pipe_heat_capacity_j_k=2000.,
        water_density_kg_m3=1000.,specific_heat_kwh_kgk=.00116,initial_water_c=[60.]*12,
        intervals_by_month=[[dict(count=2,duration_h=1.)]]+[[] for _ in range(11)])
    cooled=client.post(url,json=body)
    assert cooled.status_code==200,cooled.text
    pipe_audit=cooled.json()['dhw_loss_recovery_audit']['physical_components_by_owner']['water'][1]
    capacity=.01*1000*.00116*3.6e6+2000
    end_minus_ambient=40*math.exp(-2*3600/capacity)
    off=2*2*(40+end_minus_ambient)/2/1000
    assert pipe_audit['off_loss_kwh']==pytest.approx([off]+[0.]*11)
    assert pipe_audit['gross_loss_kwh'][0]==pytest.approx(2*40*742/1000+off)
    assert pipe_audit['potential_internal_gain_kwh'][0]==pytest.approx(pipe_audit['gross_loss_kwh'][0]*.75)
    alternate_pipe = copy.deepcopy(pipe)
    alternate_pipe['unoccupied_full_month_operation'] = {
        1: dict(operating_hours=740., mean_water_c=55., mean_surroundings_c=20.)}
    alternate['dhw_physical_losses_by_owner']['water'][1] = alternate_pipe
    assert client.post(url,json=alternate).status_code == 422
    alternate_pipe['unoccupied_full_month_cooldown'] = {
        1: dict(initial_water_c=55., intervals=[dict(count=2, duration_h=2.)])}
    response = client.post(url,json=alternate)
    assert response.status_code == 200, response.text
    actual = response.json()
    audited = actual['dhw_loss_recovery_audit']['physical_components_by_owner']['water'][1]
    vacant_off = 2*2*2*(35+35*math.exp(-2*7200/capacity))/2/1000
    vacant_total = 2*35*740/1000+vacant_off
    assert audited['off_loss_kwh'][0] == pytest.approx(.75*off+.25*vacant_off)
    assert audited['occupancy_mode_loss']['1']['unoccupied_kwh'] == pytest.approx(vacant_total)
    receiver = actual['zones']['room']['monthly'][0]['occupancy_states'][1]['balance']
    assert receiver['recoverable_dhw_internal_gain_kwh'] == pytest.approx(5.+.75*vacant_total)
    alternate_pipe['unoccupied_full_month_cooldown'][1]['intervals'][0]['count'] = 3
    assert client.post(url,json=alternate).status_code == 422
    pipe['cooldown']['intervals_by_month'][0][0]['count']=3
    assert client.post(url,json=body).status_code==422
    pipe['cooldown']['intervals_by_month'][0][0]['count']=2
    stub=dict(id='stub-A',kind='stub',source_basis=basis,
        operating_boundary='full_stagnant_water_cooldown_per_tap',water_volume_m3=.002,
        water_density_kg_m3=1000.,specific_heat_kwh_kgk=.00116,hot_water_c=55.,
        mean_surroundings_c=[20.]*12,monthly_tap_count=[40]+[0]*11,
        receiving_zone='room',recoverable_fraction=.5)
    body['dhw_physical_losses_by_owner']['water'].append(stub)
    with_stub=client.post(url,json=body)
    assert with_stub.status_code==200,with_stub.text
    result=with_stub.json()
    report=result['dhw_loss_recovery_audit']['physical_components_by_owner']['water'][-1]
    expected=.002*1000*.00116*(55-20)*40
    assert report['active_loss_kwh']==[0.]*12
    assert report['off_loss_kwh']==pytest.approx([expected]+[0.]*11)
    previous=cooled.json()['zones']['water']['dhw_thermal_operands']['generator_need_kwh'][0]
    assert result['zones']['water']['dhw_thermal_operands']['generator_need_kwh'][0]==pytest.approx(previous+expected)
    previous_gain=cooled.json()['zones']['room']['monthly'][0]['recoverable_dhw_internal_gain_kwh']
    assert result['zones']['room']['monthly'][0]['recoverable_dhw_internal_gain_kwh']==pytest.approx(previous_gain+.5*expected)
    stub['mean_surroundings_c'][0]=60.
    assert client.post(url,json=body).status_code==422
    stub['mean_surroundings_c'][0]=20.
    pipe.pop('cooldown')
    pipe.update(heat_source='electric_trace',operating_boundary='maintained_water_temperature_no_separate_cooldown',
                operating_hours=[m['hours'] for m in raw['climate']])
    traced=client.post(url,json=body)
    assert traced.status_code==200,traced.text
    trace_result=traced.json()['zones']['water']
    operands=trace_result['dhw_thermal_operands']
    trace=2*40*744/1000
    assert operands['electric_trace_kwh'][0]==pytest.approx(trace)
    assert operands['generator_need_kwh'][0]==pytest.approx(1000*4.18*40/3600+20+expected)
    january=trace_result['delivered_energy']['monthly'][0]
    assert january['carrier_kwh_by_service']['dhw']==pytest.approx(dict(gas=operands['generator_need_kwh'][0]/.8,electricity=trace))
    assert january['auxiliary_kwh_by_service']['dhw']==pytest.approx(trace)
    pipe['operating_hours'][0]=743.
    assert client.post(url,json=body).status_code==422
    pipe['operating_hours'][0]=744.
    supply['efficiency']=1.
    raw['services']['heating']['efficiency']=1.
    owner['services']['heating']['efficiency']=1.
    plant=dict(id='boiler',kind='boiler',carrier='gas',source_basis=basis,performance_basis='net_calorific_value',
               heating_performance=.8,dhw_performance=.9,heating_available_kw=20.,dhw_available_kw=20.,
               available_hours=1.,auxiliary_active_w=0.,auxiliary_standby_w=0.,standby_heating_fraction=.5)
    body.update(shared_supply=dict(method='declared_performance_shared_time_budget',source_basis=basis,service_priority='dhw_first',sources=[plant]),
                shared_standby_owner_zone='water')
    common=client.post(url,json=body)
    assert common.status_code==200,common.text
    january=common.json()['zones']['water']['delivered_energy']['monthly'][0]
    assert january['carrier_kwh_by_service']['dhw']==pytest.approx(dict(gas=operands['generator_need_kwh'][0]/.9,electricity=trace))
    pump=dict(id='pump-A',source_basis=basis,electrical_power_w=series(40.),operating_hours=series(100.),
              to_water_fraction=.5,to_room_fraction=.25,room_zone_id='room')
    body['dhw_pumps_by_owner']={'water':[pump]}
    pumped=client.post(url,json=body)
    assert pumped.status_code==200,pumped.text
    pump_result=pumped.json()
    water=pump_result['zones']['water']
    values=water['dhw_thermal_operands']
    assert values['pump_electricity_kwh'][0]==4.
    assert values['pump_heat_to_water_kwh'][0]==2.
    assert values['generator_need_kwh'][0]==pytest.approx(operands['generator_need_kwh'][0]-2.)
    delivered=water['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']
    assert delivered==pytest.approx(dict(gas=values['generator_need_kwh'][0]/.9,electricity=trace+4.))
    room=pump_result['zones']['room']['monthly'][0]['recoverable_dhw_internal_gain_kwh']
    assert room==pytest.approx(common.json()['zones']['room']['monthly'][0]['recoverable_dhw_internal_gain_kwh']+1.)
    pump['to_room_fraction']=.6
    assert client.post(url,json=body).status_code==422
    pump['to_room_fraction']=.25
    pump['electrical_power_w'][0]=40000.
    assert client.post(url,json=body).status_code==422


def test_independent_monthly_heating_pump_counts_room_gain_and_electricity_once():
    raw = zone().model_dump()
    basis = raw['parameter_basis']
    supply = dict(source_basis=basis, carrier='gas', efficiency=.8,
        input_boundary='delivered_energy_net_calorific_value_for_fuels', auxiliary_electricity_kwh=[0.]*12)
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, dhw=None, lighting=None)
    pump = dict(id='H-pump', source_basis=basis, electrical_power_w=[100.]*12,
        operating_hours=[100.]*12, to_water_fraction=0., to_room_fraction=.25, room_zone_id='z')
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=basis, temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': raw}, partitions=[], heating_pumps_by_owner={'z': [pump]})
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/penb/monthly-building-heating'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    january = result['zones']['z']['monthly'][0]
    assert january['recoverable_heating_pump_gain_kwh'] == 2.5
    ledger = result['delivered_energy']['monthly'][0]
    assert ledger['carrier_kwh_by_service']['heating'] == pytest.approx(
        {'gas': january['heating_need_kwh']/.8, 'electricity': 10.})
    supply['auxiliary_electricity_kwh'][0] = 1.
    assert client.post(url, json=body).status_code == 422
    supply['auxiliary_electricity_kwh'][0] = 0.
    pump.update(to_water_fraction=.5, water_heat_boundary='documented_concurrent_with_distribution_heat_demand')
    body['independent_heating_transfer'] = {'z': dict(source_basis=basis,
        emission_efficiency=.9, distribution_efficiency=1.,
        loss_boundary='distribution_and_emission_losses_unrecovered')}
    body['heating_pipes_by_owner'] = {'z': [dict(id='pipe', kind='pipe', source_basis=basis, length_m=10.,
        linear_transmittance_w_mk=.2, mean_water_c=[50.]*12, mean_surroundings_c=[20.]*12,
        operating_hours=[100.]*12, operating_boundary='maintained_water_temperature_no_separate_cooldown',
        receiving_zone='z', recoverable_fraction=.5)]}
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    local = result['zones']['z']
    useful = local['monthly'][0]['heating_need_kwh']
    operands = local['heating_thermal_operands']
    assert local['monthly'][0]['recoverable_heating_pipe_gain_kwh'] == 3.
    assert operands['distribution_loss_kwh'][0] == 6.
    assert operands['pump_heat_used_kwh'][0] == 5.
    source_need = useful/.9 + 6. - 5.
    assert operands['generator_output_required_kwh'][0] == pytest.approx(source_need)
    from backend.penb_document import _monthly_system_schedule
    schedule = _monthly_system_schedule(result)
    transfer = next(row['thermal_transfer'] for row in schedule['rows'] if row['service']=='heating')
    assert schedule['annual_thermal_transfer_balances_checked']
    assert transfer['declared_distribution_efficiency'] is None
    assert transfer['distribution_method'] == 'component_pipe_losses'
    assert transfer['distribution_loss_kwh'] == pytest.approx(72.)
    assert transfer['applied_pump_heat_kwh'] == pytest.approx(60.)
    assert transfer['calculated_annual_distribution_ratio'] < 1.
    assert result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['heating'] == pytest.approx(
        {'gas': source_need/.8, 'electricity': 10.})
    generator_need = local['heating_thermal_operands']['generator_output_required_kwh']
    generator_need[0] += 1.
    generator_need[1] -= 1.
    assert not _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    pipe = body['heating_pipes_by_owner']['z'][0]
    pipe['unoccupied_full_month_operation'] = {1: dict(
        operating_hours=0., mean_water_c=50., mean_surroundings_c=20.)}
    assert client.post(url, json=body).status_code == 422
    raw['unoccupied_months'] = [dict(raw['operation'][0], fraction=.25,
        heating_setpoint_c=12., source_basis=basis,
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    local = result['zones']['z']
    january = local['monthly'][0]
    assert january['occupancy_modes']['occupied']['recoverable_heating_pipe_gain_kwh'] == 3.
    assert january['occupancy_modes']['unoccupied']['recoverable_heating_pipe_gain_kwh'] == 0.
    assert january['recoverable_heating_pipe_gain_kwh'] == 2.25
    assert local['heating_thermal_operands']['distribution_loss_kwh'][0] == 4.5
    assert result['heating_distribution_audit']['pipes_by_owner']['z'][0]['occupancy_mode_loss']['1'] == {
        'occupied_kwh': 6., 'unoccupied_kwh': 0., 'weighted_kwh': 4.5}
    assert result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['heating'] == pytest.approx(
        {'gas': (january['heating_need_kwh']/.9+4.5-5.)/.8, 'electricity': 10.})

    pipe['operating_boundary'] = 'maintained_temperature_and_documented_off_intervals'
    pipe['cooldown'] = dict(source_basis=basis, water_volume_m3=.04,
        pipe_heat_capacity_j_k=2000., water_density_kg_m3=1000.,
        specific_heat_kwh_kgk=.00116, initial_water_c=[50.]*12,
        intervals_by_month=[[dict(count=(month['hours']-100)//2, duration_h=2.)] for month in raw['climate']])
    pipe['unoccupied_full_month_operation'][1].update(
        operating_hours=400., mean_water_c=35.)
    pipe['unoccupied_full_month_cooldown'] = {
        1: dict(initial_water_c=35., intervals=[dict(count=86, duration_h=4.)])}
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    capacity = 40.*.00116*3.6e6+2000.
    occupied_off = 2.*644.*(30.+30.*math.exp(-2.*2.*3600./capacity))/2./1000.
    unoccupied_off = 2.*344.*(15.+15.*math.exp(-2.*4.*3600./capacity))/2./1000.
    weighted = .75*(6.+occupied_off)+.25*(12.+unoccupied_off)
    january = result['zones']['z']['monthly'][0]
    assert january['occupancy_modes']['occupied']['recoverable_heating_pipe_gain_kwh'] == pytest.approx((6.+occupied_off)*.5)
    assert january['occupancy_modes']['unoccupied']['recoverable_heating_pipe_gain_kwh'] == pytest.approx((12.+unoccupied_off)*.5)
    assert result['zones']['z']['heating_thermal_operands']['distribution_loss_kwh'][0] == pytest.approx(weighted)
    pipe['unoccupied_full_month_cooldown'][1]['intervals'][0]['count'] -= 1
    assert client.post(url, json=body).status_code == 422

    pipe['unoccupied_full_month_cooldown'][1]['intervals'][0]['count'] += 1
    raw['unoccupied_months'][0]['heating_setpoint_c'] = 0.
    pump['unoccupied_full_month_operation'] = {1: dict(source_basis=basis,
        electrical_power_w=1000., operating_hours=100.)}
    pump['occupancy_water_heat_boundary'] = 'documented_concurrent_heating_demand_without_inter_mode_storage'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    operands = result['zones']['z']['heating_thermal_operands']
    occupied, vacant = operands['pump_occupancy_mode_thermal_balance']['1']
    vacant_pipe = 12.+unoccupied_off
    assert occupied['pump_heat_used_kwh'] == 5.
    assert vacant['useful_heat_kwh'] == 0.
    assert vacant['pump_heat_used_kwh'] == pytest.approx(vacant_pipe)
    assert vacant['pump_heat_unused_kwh'] == pytest.approx(50.-vacant_pipe)
    assert operands['generator_output_required_kwh'][0] == pytest.approx(.75*occupied['generator_need_kwh'])
    assert _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']


@pytest.mark.parametrize('service', ['heating', 'dhw'])
def test_monthly_pump_occupancy_follows_service_owner(service):
    owner, receiver = zone().model_dump(), zone().model_dump()
    basis = owner['parameter_basis']
    for values, fraction in ((owner, .25), (receiver, .5)):
        supply = dict(source_basis=basis, carrier='gas', efficiency=.8,
            input_boundary='delivered_energy_net_calorific_value_for_fuels',
            auxiliary_electricity_kwh=[0.]*12)
        values['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
            gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
            heating=supply, dhw=dict(supply=supply, drawn_l=[1000.]*12,
                temperature_lift_k=40., unrecovered_storage_and_distribution_kwh=[0.]*12), lighting=None)
        values['unoccupied_months'] = [dict(values['operation'][0], fraction=fraction,
            heating_setpoint_c=16., source_basis=basis,
            system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    pump = dict(id='pump', source_basis=basis, electrical_power_w=[100.]*12, operating_hours=[100.]*12,
        to_water_fraction=0., to_room_fraction=.25, room_zone_id='receiver',
        unoccupied_full_month_operation={
            1: dict(source_basis=basis, electrical_power_w=50., operating_hours=40.)})
    pump_key = 'heating_pumps_by_owner' if service == 'heating' else 'dhw_pumps_by_owner'
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1', applicability_basis=basis,
        temperature_boundary='documented_joint_occupancy_calendar', zones={'owner': owner, 'receiver': receiver},
        partitions=[], occupancy_calendar=[dict(month=1, source_basis=basis, states=[
            dict(fraction=.375, unoccupied_zones=[]),
            dict(fraction=.125, unoccupied_zones=['owner']),
            dict(fraction=.375, unoccupied_zones=['receiver']),
            dict(fraction=.125, unoccupied_zones=['owner','receiver'])])],
        **{pump_key: {'owner': [pump]}})
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/penb/monthly-building-heating'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    row = result['zones']['receiver']['monthly'][0]
    gain_key = 'recoverable_heating_pump_gain_kwh' if service == 'heating' else 'recoverable_dhw_internal_gain_kwh'
    assert [state['balance'][gain_key] for state in row['occupancy_states']] == [2.5, .5, 2.5, .5]
    assert row[gain_key] == 2.
    rows = result['zones']['owner']['delivered_energy']['monthly']
    assert rows[0]['auxiliary_kwh_by_service'][service] == 8.
    assert rows[1]['auxiliary_kwh_by_service'][service] == 10.
    assert result['zones']['receiver']['delivered_energy']['monthly'][0]['auxiliary_kwh_by_service'][service] == 0.
    pump['unoccupied_full_month_operation'][1]['operating_hours'] = 745.
    assert client.post(url, json=body).status_code == 422
    pump['unoccupied_full_month_operation'][1]['operating_hours'] = 40.
    pump['to_water_fraction'] = .2
    assert client.post(url, json=body).status_code == 422
    pump['to_water_fraction'] = 0.
    body['temperature_boundary'] = 'both_zones_continuously_maintained_at_their_declared_setpoints'
    body.pop('occupancy_calendar')
    response = client.post(url, json=body)
    assert response.status_code == 422
    assert 'společný kalendář' in response.text


def test_monthly_dhw_pump_water_heat_checks_simultaneous_mode_demand():
    raw = zone().model_dump()
    basis = raw['parameter_basis']
    supply = dict(source_basis=basis, carrier='gas', efficiency=.8,
        input_boundary='delivered_energy_net_calorific_value_for_fuels',
        auxiliary_electricity_kwh=[0.]*12)
    litres_for_8_kwh = 8.*3600/(4.18*40.)
    water = dict(supply=supply, drawn_l=[litres_for_8_kwh]*12,
        unoccupied_full_month_drawn_l={1: 0.}, temperature_lift_k=40.,
        unrecovered_storage_and_distribution_kwh=[0.]*12)
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, dhw=water, lighting=None)
    raw['unoccupied_months'] = [dict(raw['operation'][0], fraction=.5, heating_setpoint_c=16.,
        source_basis=basis,
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    pump = dict(id='DHW pump', source_basis=basis, electrical_power_w=[0.]*12,
        operating_hours=[0.]*12, to_water_fraction=.5, to_room_fraction=.25, room_zone_id='z',
        occupancy_water_heat_boundary='documented_concurrent_dhw_demand_without_inter_mode_storage',
        unoccupied_full_month_operation={1: dict(source_basis=basis, electrical_power_w=100., operating_hours=80.)})
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1', applicability_basis=basis,
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': raw}, partitions=[], dhw_pumps_by_owner={'z': [pump]})
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/penb/monthly-building-heating'
    # Aggregate subtraction would incorrectly report 4 kWh draw less 2 kWh heat.
    response = client.post(url, json=body)
    assert response.status_code == 422
    assert 'při neobsazenosti' in response.text
    water['unoccupied_full_month_drawn_l'][1] = litres_for_8_kwh/2
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    operand = result['zones']['z']['dhw_thermal_operands']
    assert operand['generator_need_kwh'][0] == pytest.approx(4.)
    assert operand['pump_electricity_kwh'][0] == pytest.approx(4.)
    assert operand['pump_heat_to_water_kwh'][0] == pytest.approx(2.)
    modes = operand['pump_occupancy_mode_thermal_balance']['1']
    assert modes['occupied']['generator_need_kwh'] == pytest.approx(8.)
    assert modes['unoccupied']['generator_need_kwh'] == pytest.approx(0.)
    assert result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw'] == pytest.approx(
        {'gas': 5., 'electricity': 4.})
    fixed = dict(id='fixed pump', source_basis=basis, electrical_power_w=[20.]*12,
        operating_hours=[50.]*12, to_water_fraction=.5, to_room_fraction=0.)
    body['dhw_pumps_by_owner']['z'].append(fixed)
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'při neobsazenosti' in response.text
    body['dhw_pumps_by_owner']['z'].pop()
    water['unrecovered_storage_and_distribution_kwh'][0] = 3.
    assert 'fyzické nebo nulové ztráty' in client.post(url, json=body).text
    aggregate = dict(source_basis=basis,
        occupied=dict(gross_loss_kwh=4., electric_trace_kwh=1.),
        unoccupied=dict(gross_loss_kwh=2., electric_trace_kwh=1.),
        monthly_electric_trace_kwh=1.)
    water['documented_full_month_loss_modes'] = {1: aggregate}
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    operand = result['zones']['z']['dhw_thermal_operands']
    assert operand['documented_full_month_loss_modes']['1'] == aggregate
    assert operand['pump_occupancy_mode_thermal_balance']['1']['occupied']['generator_need_kwh'] == pytest.approx(11.)
    assert operand['pump_occupancy_mode_thermal_balance']['1']['unoccupied']['generator_need_kwh'] == pytest.approx(1.)
    assert operand['generator_need_kwh'][0] == pytest.approx(6.)
    assert result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw'] == pytest.approx(
        {'gas': 7.5, 'electricity': 5.})
    from backend.penb_document import _monthly_system_schedule
    assert _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    del operand['documented_full_month_loss_modes']
    assert not _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    saved_pumps = body.pop('dhw_pumps_by_owner')
    no_pump = client.post(url, json=body)
    assert no_pump.status_code == 200, no_pump.text
    no_pump = no_pump.json()
    assert _monthly_system_schedule(no_pump)['annual_thermal_transfer_balances_checked']
    no_pump['zones']['z']['dhw_thermal_operands']['documented_full_month_loss_modes']['1']['occupied'][
        'gross_loss_kwh'] += 1.
    assert not _monthly_system_schedule(no_pump)['annual_thermal_transfer_balances_checked']
    body['dhw_pumps_by_owner'] = saved_pumps
    aggregate['monthly_electric_trace_kwh'] = .5
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'neodpovídá měsíčnímu součtu' in response.text
    aggregate['monthly_electric_trace_kwh'] = 1.
    water['unrecovered_storage_and_distribution_kwh'][0] = 2.
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'neodpovídá měsíčnímu součtu' in response.text
    water['unrecovered_storage_and_distribution_kwh'][0] = 3.
    water['unoccupied_full_month_drawn_l'][1] = 0.
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'při neobsazenosti' in response.text
    del water['documented_full_month_loss_modes']
    water['unrecovered_storage_and_distribution_kwh'][0] = 0.

    # One owner has different tank losses in the two states. A trace-heated
    # pipe appears in both gross losses and trace, so it is no pump heat sink.
    body['dhw_physical_losses_by_owner'] = {'z': [
        dict(id='tank', kind='tank', source_basis=basis, conductance_w_k=1.,
             mean_water_c=[50.]*12, mean_surroundings_c=[20.]*12, operating_hours=[100.]*12,
             operating_boundary='maintained_water_temperature_no_separate_cooldown',
             unoccupied_full_month_operation={1: dict(operating_hours=200., mean_water_c=50., mean_surroundings_c=20.)}),
        dict(id='trace', kind='pipe', source_basis=basis, length_m=10., linear_transmittance_w_mk=.2,
             mean_water_c=[50.]*12, mean_surroundings_c=[20.]*12,
             operating_hours=[month['hours'] for month in raw['climate']], heat_source='electric_trace',
             operating_boundary='maintained_water_temperature_no_separate_cooldown')]}
    zero_loss = dict(gross_loss_kwh=0., electric_trace_kwh=0.)
    water['documented_full_month_loss_modes'] = {1: dict(source_basis=basis,
        occupied=zero_loss, unoccupied=zero_loss, monthly_electric_trace_kwh=0.)}
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'Fyzický soupis ztrát TV nahrazuje' in response.text
    physical = body.pop('dhw_physical_losses_by_owner')
    body['dhw_loss_recovery_by_owner'] = {'z': dict(source_basis=basis,
        gross_storage_and_distribution_loss_kwh=[0.]*12, recoverable_fraction_by_receiving_zone={'z': 0.})}
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'Hrubou ztrátu TV nelze přičíst' in response.text
    del body['dhw_loss_recovery_by_owner']
    body['dhw_physical_losses_by_owner'] = physical
    del water['documented_full_month_loss_modes']
    water['unoccupied_full_month_drawn_l'][1] = 0.
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    operand = response.json()['zones']['z']['dhw_thermal_operands']
    modes = operand['pump_occupancy_mode_thermal_balance']['1']
    assert modes['occupied']['generator_need_kwh'] == pytest.approx(11.)
    assert modes['unoccupied']['generator_need_kwh'] == pytest.approx(2.)
    assert operand['generator_need_kwh'][0] == pytest.approx(6.5)
    result = response.json()
    assert _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    thermal = result['zones']['z']['dhw_thermal_operands']
    mode_balance = thermal.pop('pump_occupancy_mode_thermal_balance')
    assert not _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    thermal['pump_occupancy_mode_thermal_balance'] = mode_balance
    tampered = mode_balance['1']
    tampered['occupied']['generator_need_kwh'] += 1.
    tampered['unoccupied']['generator_need_kwh'] -= 1.
    assert not _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    body['dhw_physical_losses_by_owner']['z'].append(
        dict(id='stub', kind='stub', source_basis=basis, water_volume_m3=.001,
             water_density_kg_m3=1000., specific_heat_kwh_kgk=.00116, hot_water_c=50.,
             monthly_tap_count=[10]*12, mean_surroundings_c=[20.]*12,
             operating_boundary='full_stagnant_water_cooldown_per_tap'))
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'rozpis odběrů slepé větve' in response.text
    components = body['dhw_physical_losses_by_owner']['z']
    stub = components[-1]
    stub.update(monthly_tap_count=[200]+[10]*11, receiving_zone='z', recoverable_fraction=.5)
    stub['unoccupied_full_month_tap_count'] = {2: dict(source_basis=basis, tap_count=0)}
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'doložený měsíc neobsazenosti' in response.text
    stub['unoccupied_full_month_tap_count'] = {1: dict(source_basis=basis, tap_count=1)}
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'vyžaduje odběr TV v daném režimu' in response.text
    stub['unoccupied_full_month_tap_count'][1]['tap_count'] = 0
    tank_vacant = components[0]['unoccupied_full_month_operation'][1]
    tank_vacant['operating_hours'] = 100.
    # The weighted monthly need stays positive, but the vacant pump produces
    # 4 kWh against only 3 kWh of concurrent tank loss.
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'při neobsazenosti' in response.text

    tank_vacant['operating_hours'] = 200.
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    expected_stub = .001*1000.*.00116*30.*200
    zone_result = result['zones']['z']
    operand = zone_result['dhw_thermal_operands']
    modes = operand['pump_occupancy_mode_thermal_balance']['1']
    assert modes['occupied']['generator_need_kwh'] == pytest.approx(11.+expected_stub)
    assert modes['unoccupied']['generator_need_kwh'] == pytest.approx(2.)
    assert operand['generator_need_kwh'][0] == pytest.approx(.5*(13.+expected_stub))
    assert zone_result['monthly'][0]['recoverable_dhw_internal_gain_kwh'] == pytest.approx(1.+.25*expected_stub)
    room_modes = zone_result['monthly'][0]['occupancy_modes']
    assert room_modes['occupied']['recoverable_dhw_internal_gain_kwh'] == pytest.approx(.5*expected_stub)
    assert room_modes['unoccupied']['recoverable_dhw_internal_gain_kwh'] == pytest.approx(2.)
    assert _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']

    water['unoccupied_full_month_drawn_l'][1] = litres_for_8_kwh/2.
    stub['unoccupied_full_month_tap_count'][1]['tap_count'] = 40
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['dhw_loss_recovery_audit']['physical_components_by_owner']['z'][-1]
    assert audit['occupancy_mode_loss']['1'] == pytest.approx(dict(
        occupied_kwh=expected_stub, unoccupied_kwh=expected_stub/5., weighted_kwh=.6*expected_stub))
    zone_result = result['zones']['z']
    assert zone_result['dhw_thermal_operands']['generator_need_kwh'][0] == pytest.approx(8.5+.6*expected_stub)
    assert zone_result['monthly'][0]['recoverable_dhw_internal_gain_kwh'] == pytest.approx(1.+.3*expected_stub)


def test_monthly_fixed_dhw_pump_cannot_credit_heat_across_occupancy_states():
    raw = zone().model_dump()
    basis = raw['parameter_basis']
    supply = dict(source_basis=basis, carrier='gas', efficiency=.8,
        input_boundary='delivered_energy_net_calorific_value_for_fuels', auxiliary_electricity_kwh=[0.]*12)
    litres_for_8_kwh = 8.*3600/(4.18*40.)
    water = dict(supply=supply, drawn_l=[litres_for_8_kwh]*12, temperature_lift_k=40.,
        unrecovered_storage_and_distribution_kwh=[0.]*12, unoccupied_full_month_drawn_l={1: 0.})
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, dhw=water, lighting=None)
    raw['unoccupied_months'] = [dict(raw['operation'][0], fraction=.5, heating_setpoint_c=16.,
        source_basis=basis,
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    pump = dict(id='fixed DHW pump', source_basis=basis, electrical_power_w=[100.]+[0.]*11,
        operating_hours=[40.]+[0.]*11, to_water_fraction=.5, to_room_fraction=0.)
    body = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1', applicability_basis=basis,
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': raw}, partitions=[], dhw_pumps_by_owner={'z': [pump]})
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/penb/monthly-building-heating'

    # The monthly draw is 4 kWh and pump heat is 2 kWh, but the
    # entire vacant-state credit has no simultaneous draw or losses.
    response = client.post(url, json=body)
    assert response.status_code == 422 and 'při neobsazenosti' in response.text
    water['unoccupied_full_month_drawn_l'][1] = litres_for_8_kwh/4.
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    operand = result['zones']['z']['dhw_thermal_operands']
    modes = operand['pump_occupancy_mode_thermal_balance']['1']
    assert modes['occupied']['generator_need_kwh'] == pytest.approx(6.)
    assert modes['unoccupied']['generator_need_kwh'] == pytest.approx(0.)
    assert operand['generator_need_kwh'][0] == pytest.approx(3.)
    from backend.penb_document import _monthly_system_schedule
    assert _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    mode_balance = operand.pop('pump_occupancy_mode_thermal_balance')
    assert not _monthly_system_schedule(result)['annual_thermal_transfer_balances_checked']
    operand['pump_occupancy_mode_thermal_balance'] = mode_balance

    # When the draw is identical, only a split of the loss operands can
    # establish differing demand for a fixed pump.
    water['unoccupied_full_month_drawn_l'][1] = litres_for_8_kwh/4.
    water['drawn_l'][0] = litres_for_8_kwh/4.
    water['unrecovered_storage_and_distribution_kwh'][0] = 1.
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    constant = response.json()
    assert 'pump_occupancy_mode_thermal_balance' not in constant['zones']['z']['dhw_thermal_operands']
    assert _monthly_system_schedule(constant)['annual_thermal_transfer_balances_checked']
    water['documented_full_month_loss_modes'] = {1: dict(source_basis=basis,
        occupied=dict(gross_loss_kwh=2., electric_trace_kwh=0.),
        unoccupied=dict(gross_loss_kwh=0., electric_trace_kwh=0.), monthly_electric_trace_kwh=0.)}
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    modes = response.json()['zones']['z']['dhw_thermal_operands']['pump_occupancy_mode_thermal_balance']['1']
    assert modes['occupied']['generator_need_kwh'] == pytest.approx(2.)
    assert modes['unoccupied']['generator_need_kwh'] == pytest.approx(0.)


def test_monthly_feasible_district_and_heat_pump_compare_separate_source_cases():
    from backend import penb_monthly_project as project
    from test_penb_heat_pump_seasonal_integration import seasonal

    z = zone().model_dump()
    basis = z['parameter_basis']
    z['surfaces'].append(dict(id='window', kind='window', boundary='outdoors',
        area_m2=5., u_w_m2k=1., solar_plane='wall', solar_aperture_m2=2., sky_loss_w=0.))
    for month in z['climate']:
        month['irradiation_kwh_m2']['wall'] = 20.
    supply = dict(source_basis=basis, carrier='gas', efficiency=.8,
        input_boundary='delivered_energy_net_calorific_value_for_fuels', auxiliary_electricity_kwh=[0.]*12)
    z['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, dhw=None, lighting=None)
    building = dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=basis, temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': z}, partitions=[])
    baseline = monthly.Building.model_validate(building)
    actual = monthly.calculate_building(baseline)
    district = copy.deepcopy(building)
    district['zones']['z']['services']['heating'].update(carrier='district_efficient_other', efficiency=1.)
    replacement = copy.deepcopy(building)
    replacement['zones']['z']['services']['heating']['efficiency'] = 1.
    fields = dict(conclusion='technically_feasible', finding='Synthetic assessor confirms the installation can be implemented.',
        assessor='Synthetic test', source_basis=basis, investment_czk=80000., lifetime_years=10.,
        annual_fixed_om_delta_czk=0., before_prices_czk_kwh={'gas': [2.]*12})
    row = project._feasible_alternative(baseline, actual, project.MonthlyFeasibleAlternative.model_validate(
        dict(fields, family='district_heat', building=district, replacement=replacement,
            after_prices_czk_kwh={'district_efficient_other': [3.]*12})))
    q = actual['annual_heating_need_kwh']
    assert row['inputs']['economics']['annual_saving_czk'] == pytest.approx(q)
    assert row['inputs']['before_nonrenewable_primary_kwh'] == pytest.approx(q/.8)
    assert row['replacement_case_sha256'] != actual['input_sha256']
    shaded = baseline.model_copy(deep=True)
    shaded.zones['z'].window_shades['window'] = monthly.MonthlyWindowShade(
        source_basis=basis, aperture_boundary='open_device_aperture_with_other_shading_retained',
        closed_to_open_solar_transmittance=.2, closed_irradiation_fraction=[.5]*12)
    shaded_actual = monthly.calculate_building(shaded)
    assert shaded_actual['annual_heating_need_kwh'] > q
    item = project.MonthlyFeasibleAlternative.model_validate(
        dict(fields, family='district_heat', building=district, replacement=replacement,
            after_prices_czk_kwh={'district_efficient_other': [3.]*12}))
    shaded_row = project._feasible_alternative(shaded, shaded_actual, item, inherited_shades={'window'})
    assert shaded_row['costs_czk']['before'] == pytest.approx(2.*shaded_actual['annual_heating_need_kwh'])
    assert shaded_row['costs_czk']['after'] == pytest.approx(3.*shaded_actual['annual_heating_need_kwh'])
    assert not item.building.zones['z'].window_shades
    item.building.zones['z'].window_shades['window'] = shaded.zones['z'].window_shades['window'].model_copy(
        update={'closed_to_open_solar_transmittance': .6})
    with pytest.raises(ValueError, match='mění doloženou hodinovou clonu'):
        project._feasible_alternative(shaded, shaded_actual, item, inherited_shades={'window'})

    from types import SimpleNamespace
    baseline_sha = project.intake.digest(baseline.model_dump(mode='json'))
    recommendation = project.MonthlyRecommendation.model_validate(dict(
        baseline_sha256=baseline_sha, source_basis=basis, building=replacement,
        measures=[dict(id='generator', description='Improve efficiency of the test boiler.',
            technical_feasibility_basis=basis, reporting_step='systems')],
        realization='Install the upgraded boiler.', costs='Use the documented equipment price.',
        financing='Pay from the test project budget.'))
    req = SimpleNamespace(comparison=SimpleNamespace(actual=baseline,zones={}), recommendation=recommendation,
        mpo_hourly_window_shades={'actual': {'window': None}})
    report = project._recommendation(req, {'source_hashes': {'source': basis['sha256']}}, shaded_actual, shaded)
    assert report['baseline_sha256'] == baseline_sha
    assert report['effective_baseline_sha256'] != baseline_sha
    assert report['inherited_hourly_window_shade_ids'] == ['window']
    assert report['heating_need_saving_kwh'] == pytest.approx(0.)
    assert report['delivered_energy_saving_kwh'] == pytest.approx(.25*shaded_actual['annual_heating_need_kwh'])
    req.comparison.zones={'z':monthly.ComparisonZone(source_basis=basis,residential=False,
        energy_reference_area_m2=110.,lighting_user_decision_basis=basis)}
    req.comparison.reference_lighting={'z':monthly.ReferenceLighting(source_basis=basis,
        method='monthly_reference_lighting_from_typical_use_day_and_night',lit_area_m2=90.,illuminance_lx=200.,
        daylight_operating_hours=[100.]*12,night_operating_hours=[50.]*12)}
    lit_baseline,_=monthly.with_assessed_reference_lighting(shaded,req.comparison)
    lit_actual=monthly.calculate_building(lit_baseline)
    report=project._recommendation(req,{'source_hashes':{'source':basis['sha256']}},lit_actual,shaded)
    assert report['heating_need_saving_kwh']==pytest.approx(0.)
    assert report['delivered_energy_saving_kwh']==pytest.approx(.25*lit_actual['annual_heating_need_kwh'])
    assert report['monthly_delivered'][0]['carrier_kwh_by_service']['lighting']['electricity']==pytest.approx(
        90*.032*200*1.1*150/1000)
    altered_district = copy.deepcopy(district)
    altered_district['zones']['z']['surfaces'][0]['u_w_m2k'] = .5
    altered_replacement = copy.deepcopy(replacement)
    altered_replacement['zones']['z']['ground']['annual_outdoor_temperature_c'] += 1.
    for candidate, counterfactual in ((altered_district, replacement), (district, altered_replacement)):
        item = project.MonthlyFeasibleAlternative.model_validate(dict(
            fields, family='district_heat', building=candidate, replacement=counterfactual,
            after_prices_czk_kwh={'district_efficient_other': [3.]*12}))
        with pytest.raises(ValueError, match='musí zachovat obálku'):
            project._feasible_alternative(baseline, actual, item)

    hp = copy.deepcopy(replacement)
    hp.update(shared_standby_owner_zone='z',
        shared_supply=dict(method='declared_performance_shared_time_budget', source_basis=basis,
            service_priority='dhw_first', sources=[dict(id='hp', kind='heat_pump', carrier='electricity',
                source_basis=basis, performance_basis='seasonal_operating_factor',
                heating_performance=1., dhw_performance=1., heating_available_kw=10.,
                dhw_available_kw=0., available_hours=1., auxiliary_active_w=0.,
                auxiliary_standby_w=0., standby_heating_fraction=1.,
                seasonal_heat_pump=seasonal(4., 2.).model_dump(mode='json'))]))
    row = project._feasible_alternative(baseline, actual, project.MonthlyFeasibleAlternative.model_validate(
        dict(fields, family='heat_pump', building=hp, after_prices_czk_kwh={'electricity': [4.]*12})))
    assert row['costs_czk']['after'] == pytest.approx(q)
    assert row['inputs']['economics']['annual_saving_czk'] == pytest.approx(q*1.5)
    assert row['ecological']

    after_prices = {'electricity': [4.]*12}
    paid = dict(fields, family='heat_pump', building=hp, after_prices_czk_kwh=after_prices,
        before_fixed_energy_charges_czk=[100.]*12, after_fixed_energy_charges_czk=[40.]*12)
    paid['annual_fixed_om_delta_czk'] = 200.
    paid['discount_timing'] = dict(source_basis=basis, real_annual_rate=.05,
        convention='repeat_source_year_month_end_energy_and_year_end_maintenance')
    row = project._feasible_alternative(baseline, actual, project.MonthlyFeasibleAlternative.model_validate(paid))
    assert row['inputs']['economics']['annual_saving_czk'] == pytest.approx(q*1.5+720.-200.)
    costs = row['monthly_costs_czk']
    assert costs['fixed_energy_charges_documented']
    assert costs['after'][0]['fixed_czk'] == 40.
    assert sum(month['total_czk'] for month in costs['before']) == pytest.approx(row['costs_czk']['before'])
    discounted = row['monthly_discounted_economics']
    flows = discounted['recurring_saving_by_calendar_month_czk']
    assert sum(flows) == pytest.approx(row['inputs']['economics']['annual_saving_czk'])
    expected = [flows[n % 12]/1.05**((n+1)/12) for n in range(120)]
    assert discounted['net_present_savings_czk'] == pytest.approx(sum(expected)-80000.)
    first = next(n for n in range(1,121) if sum(expected[:n]) >= 80000.)
    assert discounted['first_recovery_month'] == first
    paid.pop('after_fixed_energy_charges_czk')
    with pytest.raises(ValueError, match='obě porovnávané'):
        project.MonthlyFeasibleAlternative.model_validate(paid)


def test_monthly_hourly_alternative_checks_baseline_before_dispatch(monkeypatch):
    from types import SimpleNamespace
    from backend import penb_monthly_project as project, penb_alternative_study as studies
    from backend.penb_normative import Basis

    source_basis = Basis.model_validate(zone().model_dump()['parameter_basis'])
    item = project.HourlyMonthlyAlternative(family='renewables', conclusion='technically_feasible_hourly',
        source_basis=source_basis, study_id='study', candidate_id='pv',
        hourly_baseline_configuration_sha256='a'*64)
    doc = SimpleNamespace(id='building', model_dump_json=lambda: '{}')
    request = SimpleNamespace(revision=2, geometry_sha256='c'*64, comparison=SimpleNamespace(
        zones={'z': SimpleNamespace(energy_reference_area_m2=100., residential=True)},
        actual=SimpleNamespace(zones={'z': zone()})))
    proposal = SimpleNamespace(id='pv', family='renewables', source_basis=source_basis,
        technical=SimpleNamespace(declaration='proposed_feasible'),
        design=SimpleNamespace(provider_id='renewables_pv_v1'))
    binding = {'before_configuration_sha256': 'a'*64}
    compiled = dict(geometry_audit={'xml_sha256': 'c'*64}, energy_reference_area_m2=100.,
        actual=SimpleNamespace(zones=[SimpleNamespace(id='z', floor_area_m2=100.)]),
        services={'zones': {'z': {'residential': True}}})
    prepared = {'binding': binding, 'before': {'compiled': compiled}}
    monkeypatch.setattr(studies, '_source', lambda *a: (
        doc, SimpleNamespace(candidates=[proposal]), {'source_intake_complete': True}))
    monkeypatch.setattr(studies, 'preview', lambda *a: {
        'candidates': [dict(id='pv', ready_to_calculate=True, binding=binding)]})
    calls = []
    monkeypatch.setattr(studies, '_provider', lambda *a: SimpleNamespace(
        prepare=lambda *a: prepared, run=lambda *a: calls.append(a)))
    monkeypatch.setattr(studies, '_review_pair', lambda *a: dict(binding=binding,
        comparison={'derived_assessment': {'before_hourly': 100., 'after_hourly': 80.}}))
    assert project._hourly_alternative(doc, request, item)['before_and_after_calculated_hourly']
    assert calls == [('building', 2, 'study', 'pv')]
    with pytest.raises(ValueError, match='výchozí stav'):
        project._hourly_alternative(doc, request,
            item.model_copy(update={'hourly_baseline_configuration_sha256': 'b'*64}))
    compiled['geometry_audit']['xml_sha256'] = 'd'*64
    with pytest.raises(ValueError, match='analytické geometrie'):
        project._hourly_alternative(doc, request, item)
    compiled['geometry_audit']['xml_sha256'] = request.geometry_sha256
    compiled['actual'].zones[0].floor_area_m2 = 99.
    with pytest.raises(ValueError, match='plochou nebo obytným využitím'):
        project._hourly_alternative(doc, request, item)
    compiled['actual'].zones[0].floor_area_m2 = 100.
    compiled['services']['zones']['z']['residential'] = False
    with pytest.raises(ValueError, match='plochou nebo obytným využitím'):
        project._hourly_alternative(doc, request, item)
    assert len(calls) == 1
