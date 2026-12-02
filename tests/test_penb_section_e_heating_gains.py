"""Independent annual energy and source-attribution oracles for heating."""

from itertools import combinations
from copy import deepcopy

import pytest

from backend import epb_building as thermal, penb_section_e_heating_gains as annual
from test_penb_section_e_independent import BASIS, reduced_case, source_services


def test_three_sources_keep_their_heat_split_and_carry_effects_through_midnight():
    people = [0.]*8760
    lighting = [0.]*8760
    solar = [0.]*8760
    people[23] = 1100.
    lighting[22] = 470.
    solar[23] = 600.
    raw = reduced_case([a+b for a,b in zip(people,lighting,strict=True)]).model_dump(mode='json')
    zone = raw['zones'][0]
    zone.update(internal_convective_fraction=.4,temperature_control=dict(kind='air',source_basis=BASIS))
    zone['surfaces'][0].update(kind='window',boundary='outdoors',hce_w_m2k=10.,window_solar_transmittance=.5)
    for n,hour in enumerate(zone['hours']):
        i = (n-744)%8760
        total = people[i]+lighting[i]
        hour['internal_convective_fraction'] = (.4*people[i]+.8*lighting[i])/total if total else None
        hour['irradiation_w_m2']['dummy'] = solar[i]*2
    case = thermal.Building.model_validate(raw)
    initial = case.model_dump_json()
    native = thermal.calculate(case,include_hourly=True)
    actual = dict(physical_input=case,thermal=native,applied_recoveries_kwh={'Z1':[0.]*8760})
    services = source_services(people,lighting=lighting)
    result = annual.calculate(actual,services,light_fractions={'Z1':.8})

    # Inner surface plus air capacitance. A fraction of the radiant gain
    # escapes through the massless face before reaching the air.
    outside_g = 1/(1.+1/10.)
    radiant_to_air = 2.5/(2.5+outside_g)
    total_g = 10.+2.5*outside_g/(2.5+outside_g)
    vectors = {
        'people':[q*(.4+.6*radiant_to_air) for q in people],
        'lighting_technology':[q*(.8+.2*radiant_to_air) for q in lighting],
        'solar':solar,
    }
    def solve(groups):
        previous = 20.
        annual_need = 0.
        for n in range(9504):
            gain = sum(vectors[group][(n-744)%8760] for group in groups)
            rhs = 100.*previous+gain
            load = max(0.,20.*(100.+total_g)-rhs)
            previous = (rhs+load)/(100.+total_g)
            if n>=744:
                annual_need += load/1000
        return annual_need
    needs = {frozenset(groups):solve(groups) for size in range(4) for groups in combinations(vectors,size)}
    for row in result['scenarios']:
        assert row['heating_need_kwh'] == pytest.approx(needs[frozenset(row['retained_sources'])],abs=1e-7)
    all_sources = frozenset(vectors)
    for group in all_sources:
        others = all_sources-{group}
        marginal = (needs[frozenset()]-needs[frozenset({group})])/3
        marginal += sum(needs[frozenset({other})]-needs[frozenset({other,group})] for other in others)/6
        marginal += (needs[others]-needs[all_sources])/3
        assert result['useful_gains_kwh'][group] == pytest.approx(marginal,abs=1e-7)
    assert native['hourly'][24]['zones']['Z1']['power_w'] < 20.*total_g
    assert result['total_useful_gains_kwh'] == pytest.approx(needs[frozenset()]-needs[all_sources],abs=1e-7)
    assert abs(result['balance_error_kwh']) < 1e-8
    assert result['losses_kwh'] == pytest.approx(dict(envelope=(total_g-10.)*20.*8.76,
        ventilation=200.*8.76,infiltration=0.,total=needs[frozenset()]),abs=1e-7)
    assert result['loss_audit']['input_sha256'] == result['scenarios'][0]['input_sha256']
    assert case.model_dump_json()==initial
    assert 'unavailable_reason' in annual.calculate(actual,services,light_fractions={'Z1':.1})


def test_negative_room_recovery_keeps_its_signed_effect_when_people_are_removed():
    raw = reduced_case([60.]*8760).model_dump(mode='json')
    raw['zones'][0].update(internal_convective_fraction=.4,temperature_control=dict(kind='air',source_basis=BASIS))
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    actual = dict(physical_input=case,thermal=native,applied_recoveries_kwh={'Z1':[-.04]*8760})
    result = annual.calculate(actual,source_services([100.]*8760))
    assert result['useful_gains_kwh'] == pytest.approx(dict(solar=0.,people=100*8.76,lighting_technology=-40*8.76))
    assert result['actual_heating_need_kwh'] == pytest.approx(140*8.76)
    assert result['without_gains_heating_need_kwh'] == pytest.approx(200*8.76)
    assert result['total_useful_gains_kwh'] == pytest.approx(60*8.76)


def test_source_in_one_zone_reduces_heating_in_another_zone():
    raw = reduced_case([0.]*8760).model_dump(mode='json')
    first = raw['zones'][0]
    second = deepcopy(first)
    second['id'] = 'Z2'
    second['surfaces'][0]['id'] = 'Z2-face'
    for hour in second['hours']:
        hour['internal_gains_w'] = 600.
    raw['zones'].append(second)
    raw['thermal_links'] = [dict(id='shared-junction',zone_a='Z1',zone_b='Z2',
        conductance_w_k=5.,source_basis=BASIS)]
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    services = source_services([0.]*8760)
    services['zones']['Z2'] = source_services([0.]*8760,equipment=[600.]*8760)['zones']['Z1']
    actual = dict(physical_input=case,thermal=native,applied_recoveries_kwh={'Z1':[0.]*8760,'Z2':[0.]*8760})
    report = annual.calculate(actual,services)
    # Z2 has 15 W/K of heat transfer and is free-running at 700/15 °C.
    # Z1 requires 200 W minus the gain flowing in from Z2 at 5 W/K.
    heat_w = 200.-5.*(700./15.-20.)
    assert report['actual_heating_need_kwh'] == pytest.approx(heat_w*8.76)
    assert report['without_gains_heating_need_kwh'] == pytest.approx(400.*8.76)
    assert report['useful_gains_kwh'] == pytest.approx(dict(solar=0.,people=0.,
        lighting_technology=(400.-heat_w)*8.76))
    assert report['losses_kwh'] == pytest.approx(dict(envelope=0.,infiltration=0.,ventilation=3504.,total=3504.))
    assert report['loss_audit']['interzone']['net_kwh'] == pytest.approx(0.)


def _connected_case(*, heating_in_second=False, only_wall_faces=False):
    raw = reduced_case([0.]*8760).model_dump(mode='json')
    first = raw['zones'][0]
    second = deepcopy(first)
    second['id'] = 'Z2'
    second['surfaces'][0]['id'] = 'Z2-face'
    for zone in (first,second):
        zone['temperature_control'] = dict(kind='air',source_basis=BASIS)
        if only_wall_faces:
            zone['surfaces'] = []
    if not heating_in_second:
        second['heating_capacity_w'] = 0.
    raw['zones'].append(second)
    return raw


def _connected_report(raw):
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    services = source_services([0.]*8760)
    services['zones']['Z2'] = deepcopy(services['zones']['Z1'])
    return annual.calculate(dict(physical_input=case,thermal=native,
        applied_recoveries_kwh={'Z1':[0.]*8760,'Z2':[0.]*8760}),services)


@pytest.mark.parametrize('connection',['junction','balanced_air','directed_air'])
def test_loss_to_free_running_zone_is_separate_from_exterior_losses(connection):
    raw = _connected_case()
    if connection=='junction':
        raw['thermal_links'] = [dict(id='junction',zone_a='Z1',zone_b='Z2',conductance_w_k=5.,source_basis=BASIS)]
    elif connection=='balanced_air':
        raw['air_links'] = [dict(id='air',zone_a='Z1',zone_b='Z2',flow_m3_h=5./.34,
            air_capacity_wh_m3k=.34,source_basis=BASIS)]
    else:
        raw['directed_airflow'] = dict(method='iso52016_one_way_airflow',source_basis=BASIS,air_capacity_wh_m3k=.34,
            transfers=[dict(id='air',source_zone='Z1',target_zone='Z2',flow_m3_h=20.)],
            outdoor_supply_m3_h={'Z1':20.,'Z2':0.},outdoor_exhaust_m3_h={'Z1':0.,'Z2':20.})
    report = _connected_report(raw)
    # In the balanced cases the passive room is at 5×20/(10+5) °C.
    # In the directed case the inlet heat leaves the hot room as 20 m³/h
    # of air at 20 °C and crosses the exterior only in the unheated room.
    expected = (20.*.34*20. if connection=='directed_air' else 5.*(20.-100./15.))*8.76
    assert report['losses_kwh'] == pytest.approx(dict(envelope=0.,ventilation=1752.,infiltration=0.,total=1752.),abs=1e-7)
    internal = report['loss_audit']['interzone']
    key = 'junctions' if connection=='junction' else 'air'
    assert internal['zones']['Z1'][key] == pytest.approx(expected)
    assert internal['net_kwh'] == pytest.approx(expected)
    assert report['without_gains_heating_need_kwh'] == pytest.approx(1752.+expected)


def test_annual_heating_approval_replays_sources_and_rejects_balanced_tampering(monkeypatch):
    from backend import penb_section_e_acceptance as acceptance
    from test_penb_assessment import service_fixture

    raw = _connected_case()
    raw['thermal_links'] = [dict(id='junction',zone_a='Z1',zone_b='Z2',conductance_w_k=5.,source_basis=BASIS)]
    people = [30.]*8760
    for hour in raw['zones'][0]['hours']:
        hour['internal_gains_w'] = 30.
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    services = source_services(people)
    services['zones']['Z2'] = source_services([0.]*8760)['zones']['Z1']
    actual = dict(physical_input=case,thermal=native,applied_recoveries_kwh={z:[0.]*8760 for z in ('Z1','Z2')})
    cfg = service_fixture()[0]
    use = next(iter(cfg.zones.values()))
    cfg.zones = {z:use.model_copy(deep=True) for z in ('Z1','Z2')}
    cfg.include_gain_attribution = True
    compiled = dict(actual=case,services=services)
    report = annual.calculate(actual,services,light_fractions=annual.lighting_fractions(cfg))
    attribution = dict(section_E=dict(heating_annual_gains=report,data_available=False,
        blocking_reasons=['interzone_interface_reporting_not_supported']))
    run = annual.calculate
    replay_count = []
    def counted(*args,**kwargs):
        replay_count.append(True)
        return run(*args,**kwargs)
    monkeypatch.setattr(annual,'calculate',counted)
    review = acceptance.annual_reviewer(dict(cases={'actual':actual},interior_gain_attribution=attribution),cfg,compiled)
    outcome = acceptance.evaluate(actual,attribution,configuration=cfg,compiled=compiled,_annual_E_review=review)
    assert outcome['reporting_convention_verified'],outcome
    assert review()==report
    assert len(replay_count)==1
    assert not outcome['other_used_thermal_methods_accepted_by_this_review']

    altered = deepcopy(attribution)
    losses = altered['section_E']['heating_annual_gains']['losses_kwh']
    losses['envelope'] += 50.
    losses['ventilation'] -= 50.
    outcome = acceptance.evaluate(actual,altered,configuration=cfg,compiled=compiled)
    assert not outcome['reporting_convention_verified']
    assert 'přepočtu' in outcome['reasons'][0]
    cfg.zones['Z1'].cooling_enabled = True
    outcome = acceptance.evaluate(actual,attribution,configuration=cfg,compiled=compiled)
    assert not outcome['reporting_convention_verified']
    assert 'chlazením' in outcome['reasons'][0]
    assert len(replay_count)==2


def _wall():
    return dict(id='shared',zone_a='Z1',zone_b='Z2',area_m2=10.,resistance_m2k_w=1.,
        capacity_j_m2k=0.,mass_class='M',hci_a_w_m2k=2.5,hri_a_w_m2k=5.13,
        hci_b_w_m2k=2.5,hri_b_w_m2k=5.13,source_basis=BASIS)


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_previous_surface'])
def test_shared_wall_loss_accounts_for_radiant_heating_at_the_inside_face(coupling):
    raw = _connected_case(only_wall_faces=True)
    raw['partition_coupling'] = coupling
    raw['partitions'] = [_wall()]
    raw['zones'][0]['heating_convective_fraction'] = .7
    report = _connected_report(raw)
    # Independent steady circuit. Indoor air A is held at 20 °C. The wall
    # surface A receives 30% of the heat at the face, the other 70% at air A.
    # From surface A the series resistances are wall, film B, room B to outside.
    face_a_to_outside = 1./10.+1./25.+1./10.
    heating_w = (200.*(25.*face_a_to_outside+1.)+25.*20.)/(25.*face_a_to_outside+1.-.3)
    expected = (heating_w-200.)*8.76
    assert report['losses_kwh'] == pytest.approx(dict(envelope=0.,ventilation=1752.,infiltration=0.,total=1752.),abs=1e-6)
    internal = report['loss_audit']['interzone']
    assert internal['net_kwh'] == pytest.approx(expected,abs=1e-6)
    assert report['without_gains_heating_need_kwh'] == pytest.approx(heating_w*8.76,abs=1e-6)
    if coupling=='annex_d_previous_surface':
        assert internal['partition_balance']['local_partition_boundary_kwh'] == pytest.approx(expected,abs=1e-6)
        assert internal['partition_balance']['local_partition_storage_kwh'] == 0.
    else:
        assert internal['partition_balance']['shared_face_one_heating_kwh'] == pytest.approx(expected,abs=1e-6)


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_previous_surface'])
def test_simultaneously_heated_zones_account_for_storage_using_the_selected_model(coupling):
    raw = _connected_case(heating_in_second=True,only_wall_faces=True)
    raw['partitions'] = [dict(_wall(),capacity_j_m2k=360000.)]
    raw['partition_coupling'] = coupling
    # The wall is at steady 20 °C until the final hour. It stores heat in
    # one centre node, linked to each room through its half-wall and film.
    raw['zones'][0]['hours'][-1]['heating_setpoint_c'] = 30.
    report = _connected_report(raw)
    g = 10./(.5+1./2.5)
    capacity_wh_k = 360000.*10./3600.
    # In D.2 the copy takes the prescribed neighbour surface from the
    # preceding hour. Its distant half-wall has no neighbouring air film.
    g_other = 20. if coupling=='annex_d_previous_surface' else g
    delta_wall = g*10./(capacity_wh_k+g+g_other)
    expected_storage = capacity_wh_k*delta_wall/1000.
    internal = report['loss_audit']['interzone']
    partition = internal['partition_balance']
    if coupling=='annex_d_previous_surface':
        assert partition['local_partition_storage_kwh'] == pytest.approx(expected_storage)
        expected_boundary = g_other*delta_wall/1000.
        assert partition['local_partition_boundary_kwh'] == pytest.approx(expected_boundary)
    else:
        assert partition['shared_storage_both_heating_kwh'] == pytest.approx(expected_storage)
        assert partition['shared_face_one_heating_kwh'] == 0.
        expected_boundary = 0.
    assert internal['net_kwh'] == pytest.approx(expected_storage+expected_boundary)
    assert report['losses_kwh']['ventilation'] == pytest.approx(3504.1)


def test_operatively_controlled_bridge_remains_separate_from_exterior_bridge():
    from test_epb_building import analytic_case
    from test_penb_operative_bridge import link

    raw = analytic_case(outside=5.).model_dump(mode='json')
    raw['operative_bridge_links'] = [
        link('interior','Z1','Z2',2.).model_dump(mode='json'),
        link('exterior','Z1',None,1.).model_dump(mode='json')]
    report = _connected_report(raw)
    # Both zones heat to operative 20/16 °C. The junction's ±8 W cancels.
    internal = report['loss_audit']['interzone']
    assert internal['zones']['Z1']['junctions'] == pytest.approx(8.*8.76)
    assert internal['zones']['Z2']['junctions'] == pytest.approx(-8.*8.76)
    assert internal['net_kwh'] == pytest.approx(0.,abs=1e-7)
    assert report['losses_kwh']['envelope'] == pytest.approx(15.*8.76)
    assert report['losses_kwh']['total'] == pytest.approx(276.5*8.76)


def test_shared_exterior_unconditioned_space_is_on_the_envelope_boundary():
    raw = _connected_case(heating_in_second=True)
    for hour in raw['zones'][1]['hours']:
        hour['heating_setpoint_c'] = 16.
    raw['external_unconditioned'] = [dict(id='external-buffer',
        method='ISO52016-1:2017-external-unconditioned-58-59',source_basis=BASIS,
        temperature_limit_basis=BASIS,temperature_limit_factor=1.,
        direct_gains_basis=BASIS,direct_gains_w=[0.]*9504,
        external_conductance_w_k=[15.]*12,zone_conductance_w_k={'Z1':[5.]*12,'Z2':[10.]*12},
        junction_conductance_w_k={'Z1':5.,'Z2':10.})]
    report = _connected_report(raw)
    # (5×20 + 10×16)/(5+10+15) is the buffer temperature. Because both
    # adjacent rooms heat, its 15 W/K external boundary receives 130 W.
    assert report['losses_kwh']['envelope'] == pytest.approx(130.*8.76)
    assert report['losses_kwh']['total'] == pytest.approx((130.+200.+160.)*8.76)
    assert 'interzone' not in report['loss_audit']


def test_signed_radiant_room_source_is_separate_even_with_a_shared_wall():
    from test_penb_signed_room_heat import port

    raw = _connected_case(heating_in_second=True,only_wall_faces=True)
    raw['partitions'] = [_wall()]
    raw['zones'][0]['signed_room_system_heat'] = dict(port(),convective_w=[0.]*8760,radiant_w=[60.]*8760)
    report = _connected_report(raw)
    assert report['losses_kwh']['total'] == pytest.approx(400.*8.76)
    audit = report['loss_audit']
    assert audit['interzone']['net_kwh'] == pytest.approx(0.,abs=1e-7)
    assert audit['room_system_exchange']['net_loss_kwh'] == pytest.approx(-60.*8.76)
    assert report['without_gains_heating_need_kwh'] == pytest.approx(340.*8.76)


def test_active_duct_pressure_uses_attained_unbalanced_flows_and_keeps_room_heat_separate():
    from test_penb_duct_native import case as duct_case
    from test_penb_signed_room_heat import port

    raw = duct_case(temperature=15.).model_dump(mode='json')
    raw['zones'][0]['signed_room_system_heat'] = dict(port(),convective_w=[-30.]*8760,radiant_w=[-20.]*8760)
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    report = annual.calculate(dict(physical_input=case,thermal=native,applied_recoveries_kwh={'Z1':[0.]*8760}),
        source_services([0.]*8760))
    # The one leak admits precisely the missing 50 m³/h at reference
    # density. The 50 m³/h mechanical stream enters the room at 15 °C.
    infiltration = 50.*1.204*.279*10.*8.76
    ventilation = 50.*.34*5.*8.76
    assert report['losses_kwh'] == pytest.approx(dict(envelope=0.,ventilation=ventilation,
        infiltration=infiltration,total=ventilation+infiltration),abs=2e-6)
    audit = report['loss_audit']
    assert audit['zones']['Z1']['active_duct_pressure']['hourly_flow_recipe_sha256']=='c'*64
    assert audit['room_system_exchange']['net_loss_kwh'] == pytest.approx(50.*8.76)
    assert report['without_gains_heating_need_kwh'] == pytest.approx(infiltration+ventilation+50.*8.76)


def test_detailed_heating_counts_balanced_natural_flow_as_ventilation():
    from test_penb_duct_native import case as duct_case

    raw = duct_case(temperature=15.).model_dump(mode='json')
    zone = raw['zones'][0]
    port = zone['active_ahu_supply']
    port.update(unrecovered_flow_m3_h=[5.]*8760,
        device_supply={'unit':dict(flow_m3_h=[50.]*8760,temperature_c=[15.]*8760)})
    for hour in zone['hours']:
        hour['airflow_m3_h'] += 5.
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    book = dict(zones={'Z1':dict(hourly=[dict(natural_background_flow_m3_h=5.)]*8760)})
    report = annual.calculate(dict(physical_input=case,thermal=native,applied_ahu_result=book,
        applied_recoveries_kwh={'Z1':[0.]*8760}),source_services([0.]*8760))
    natural = 5.*.34*10.*8.76
    mechanical = 50.*.34*5.*8.76
    pressure = 50.*1.204*.279*10.*8.76
    assert report['losses_kwh'] == pytest.approx(dict(envelope=0.,ventilation=natural+mechanical,
        infiltration=pressure,total=natural+mechanical+pressure),abs=2e-6)
    row = report['loss_audit']['zones']['Z1']['active_duct_pressure']
    assert row['natural_ventilation_loss_kwh'] == pytest.approx(natural)


def test_active_recirculation_and_unit_feedback_stay_inside_the_room_balance():
    from test_penb_active_ahu_D2 import bound

    seed = reduced_case([0.]*8760)
    raw = seed.model_dump(mode='json')
    port = bound(seed.zones[0],15.,8.)
    port.update(recirculated_flow_m3_h=[20.]*8760,recirculation_basis=BASIS,recirculation_device_id='unit',
        convective_heat_feedback=dict(method='source-derived-signed-unit-M2-own-temperature-affine-feedback-v1',
            source_basis=BASIS,coefficient_w_k=[2.]*8760,reference_room_temperature_c=[19.]*8760))
    raw['zones'][0].update(active_ahu_supply=port,temperature_control=dict(kind='air',source_basis=BASIS))
    case = thermal.Building.model_validate(raw)
    report = annual.calculate(dict(physical_input=case,thermal=thermal.calculate(case,include_hourly=True),
        applied_recoveries_kwh={'Z1':[0.]*8760}),source_services([0.]*8760))
    ventilation = 10.*5.*8.76
    local = (20.*.34*5.-(8.-2.*(20.-19.)))*8.76
    assert report['losses_kwh']['ventilation'] == pytest.approx(ventilation)
    assert report['loss_audit']['room_system_exchange']['net_loss_kwh'] == pytest.approx(local)
    assert report['without_gains_heating_need_kwh'] == pytest.approx(ventilation+local)
    assert not report['active_supply_recomputed']
    old = annual.legacy_ventilation_projection(report,'no-reported-gains-heating-hours-v1')
    assert old['losses_kwh']['ventilation'] == pytest.approx(ventilation+local)
    assert 'room_system_exchange' not in old['loss_audit']


def test_annual_heating_losses_split_pressure_infiltration_from_balanced_ventilation():
    from test_penb_pressure_density import case as pressure_case

    raw = reduced_case([0.]*8760).model_dump(mode='json')
    zone = raw['zones'][0]
    envelope = pressure_case()['envelope']
    envelope['exponent'] = 1.
    zone.update(thermal_bridges_w_k=2.,cooling_capacity_w=1e4,
        temperature_control=dict(kind='air',source_basis=BASIS),pressure_infiltration=dict(
            envelope=envelope,wind_speed_multiplier=1.,wind_basis=BASIS,balanced_background_flows_only_confirmed=True))
    for hour in zone['hours']:
        hour.update(wind_speed_m_s=4.,cooling_enabled=True)
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    report = annual.calculate(dict(physical_input=case,thermal=native,applied_recoveries_kwh={'Z1':[0.]*8760}),
        source_services([0.]*8760))

    # Both wind openings are at the same height and have linear pressure
    # response. Equating mass flows fixes the indoor pressure algebraically.
    rho_out = 1.204*293.15/273.15
    rho_in = 1.204
    wind_pressure = .5*rho_out*4.**2
    indoor_pressure = wind_pressure*(rho_out-rho_in)/(rho_out+rho_in)
    incoming_mass = 1.2*rho_out*(wind_pressure-indoor_pressure)
    infiltration = incoming_mass*.279*20.*8.76
    assert report['losses_kwh'] == pytest.approx(dict(envelope=40.*8.76,ventilation=200.*8.76,
        infiltration=infiltration,total=240.*8.76+infiltration),abs=1e-6)
    assert report['loss_audit']['zones']['Z1']['hours'] == 8760
    assert report['losses_kwh']['total'] == pytest.approx(report['actual_heating_need_kwh'])


def test_heating_loss_rows_exclude_hours_with_cooling():
    raw = reduced_case([0.]*8760).model_dump(mode='json')
    zone = raw['zones'][0]
    zone.update(cooling_capacity_w=1e4,temperature_control=dict(kind='air',source_basis=BASIS))
    for n,hour in enumerate(zone['hours']):
        hour.update(temperature_c=40. if n%2 else 0.,cooling_enabled=True,cooling_setpoint_c=20.)
    case = thermal.Building.model_validate(raw)
    native = thermal.calculate(case,include_hourly=True)
    report = annual.calculate(dict(physical_input=case,thermal=native,applied_recoveries_kwh={'Z1':[0.]*8760}),
        source_services([0.]*8760,infiltration_m3_h=5.))

    assert native['annual_cooling_need_kwh'] == pytest.approx(876.)
    assert report['loss_audit']['zones']['Z1']['hours'] == 4380
    assert report['losses_kwh'] == pytest.approx(dict(envelope=0.,ventilation=(10.-5.*.34)*20.*4.38,
        infiltration=5.*.34*20.*4.38,total=876.))
