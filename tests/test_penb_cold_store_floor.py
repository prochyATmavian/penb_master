"""Independent ISO/TR 52019-2 Annex E and ISO 13370 path balances."""
import calendar
import hashlib
import math

import pytest

from backend import penb_cold_store_floor as frost


SOURCE_BYTES = b'{"title":"Synthetic cold store specialist report","design_indoor_c":-20}'
BASIS = dict(title='Synthetic cold store floor and climate test', edition='Test fixture v1',
    locator='Explicit layer split, geometry, heater and conditions',
    sha256=hashlib.sha256(SOURCE_BYTES).hexdigest())
AREA = 100.
PERIMETER = 40.
WALL_THICKNESS = .30
CONDUCTIVITY = 1.5
R_BELOW = .15
R_ABOVE = 5.
ROOM_FILM = .17
EXTERIOR_FILM = .04
PLANE = 5.
ROOM = -20.
EFFICIENCY = .9
SOIL_CAPACITY = 1.8e6


def request(outdoor, *, r_above=R_ABOVE, power=5000., edge_insulation=None, junction=None):
    heater = None if power is None else dict(source_basis=BASIS, rated_thermal_power_w=power,
        electric_to_heat_efficiency=EFFICIENCY)
    return frost.Request(source_basis=BASIS, plane_temperature_c=PLANE, room_temperature_c=ROOM,
        room_surface_resistance_m2k_w=ROOM_FILM, resistance_above_plane_m2k_w=r_above,
        lower_path=dict(source_basis=BASIS, area_m2=AREA, exposed_perimeter_m=PERIMETER,
            wall_thickness_m=WALL_THICKNESS, ground_conductivity_w_mk=CONDUCTIVITY,
            floor_resistance_m2k_w=R_BELOW, exterior_surface_resistance_m2k_w=EXTERIOR_FILM,
            edge_insulation=[] if edge_insulation is None else [edge_insulation],
            **({'junction': junction} if junction is not None else {})),
        outdoor_conditions=outdoor, heater=heater)


def steady(temperature):
    return dict(method='steady', outdoor_temperature_c=temperature)


def geometry_oracle():
    characteristic = AREA / (PERIMETER / 2)
    thickness = WALL_THICKNESS + CONDUCTIVITY * (R_BELOW + EXTERIOR_FILM)
    assert thickness < characteristic  # This fixture selects the lightly insulated branch.
    coefficient = 2 * CONDUCTIVITY / (math.pi * characteristic + thickness)
    u_ground = coefficient * math.log(1 + math.pi * characteristic / thickness)
    return thickness, u_ground


def room_flux(r_above=R_ABOVE):
    return AREA * (PLANE - ROOM) / (ROOM_FILM + r_above)


@pytest.mark.parametrize('temperature', [-10., 8.])
def test_steady_heat_balances_both_paths_with_signed_soil_flow(temperature):
    result = frost.calculate(request(steady(temperature)))
    assert len(result['rows']) == 1
    row, = result['rows']
    _, u_ground = geometry_oracle()
    expected_ground = AREA * u_ground * (PLANE - temperature)
    expected_heat = room_flux() + expected_ground
    assert row['heat_to_room_w'] == pytest.approx(room_flux())
    assert row['heat_to_ground_w'] == pytest.approx(expected_ground)
    assert row['required_plane_heat_w'] == pytest.approx(expected_heat)
    assert row['electrical_input_w'] == pytest.approx(expected_heat / EFFICIENCY)
    assert row['setpoint_feasible'] is True
    assert row['balance_residual_w'] == pytest.approx(0., abs=1e-12)
    assert result['annual_electricity_kwh'] is None


def test_insulation_above_the_heater_changes_only_the_room_path():
    row, = frost.calculate(request(steady(-10.)))['rows']
    insulated, = frost.calculate(request(steady(-10.), r_above=10.))['rows']
    assert insulated['heat_to_ground_w'] == row['heat_to_ground_w']
    assert insulated['heat_to_room_w'] == pytest.approx(room_flux(10.))
    assert insulated['heat_to_room_w'] < row['heat_to_room_w']


@pytest.mark.parametrize('temperature,power,capacity_adequate', [(-10., 10., False), (20., 5000., True)])
def test_fixed_plane_cannot_be_maintained_by_an_undersized_or_heat_only_source(
        temperature, power, capacity_adequate):
    row, = frost.calculate(request(steady(temperature), power=power))['rows']
    assert row['setpoint_feasible'] is False
    assert row['electrical_input_w'] is None
    if capacity_adequate:
        assert row['heat_to_room_w'] + row['heat_to_ground_w'] < 0
    else:
        assert row['required_plane_heat_w'] > power


def test_monthly_c4_integrates_actual_month_hours_and_accounts_for_heater_efficiency_once():
    outside = [-4., -3., 0., 2., 4., 6., 7., 7., 5., 3., 0., -2.]
    conditions = dict(method='monthly_c4', outdoor_monthly_c=outside,
        soil_volumetric_capacity_j_m3k=SOIL_CAPACITY)
    result = frost.calculate(request(conditions))
    hours = [calendar.monthrange(2001, month)[1] * 24 for month in range(1, 13)]
    outside_mean = math.fsum(t * h for t, h in zip(outside, hours)) / 8760
    thickness, u_ground = geometry_oracle()
    penetration = math.sqrt(3.15e7 * CONDUCTIVITY / (math.pi * SOIL_CAPACITY))
    h_periodic = .37 * PERIMETER * CONDUCTIVITY * math.log1p(penetration / thickness)
    expected_total = 0.
    assert len(result['rows']) == 12
    for row, month_temperature, month_hours in zip(result['rows'], outside, hours):
        ground = AREA * u_ground * (PLANE - outside_mean) + h_periodic * (outside_mean - month_temperature)
        expected_power = room_flux() + ground
        assert row['heat_to_ground_w'] == pytest.approx(ground)
        assert row['heat_to_room_w'] == pytest.approx(room_flux())
        assert row['required_plane_heat_w'] == pytest.approx(expected_power)
        assert row['electrical_input_w'] == pytest.approx(expected_power / EFFICIENCY)
        assert row['hours'] == month_hours
        assert row['electrical_input_kwh'] == pytest.approx(expected_power * month_hours / (1000 * EFFICIENCY))
        expected_total += expected_power * month_hours / (1000 * EFFICIENCY)
    assert result['annual_electricity_kwh'] == pytest.approx(expected_total)
    annual = result['annual_fixed_plane_balance_kwh']
    assert annual['heat_to_room_kwh'] == pytest.approx(room_flux()*8.76)
    assert annual['heat_to_ground_kwh'] == pytest.approx(AREA*u_ground*(PLANE-outside_mean)*8.76)
    assert annual['required_plane_heat_kwh'] == pytest.approx(expected_total*EFFICIENCY)

    no_heater = frost.calculate(request(conditions, power=None))
    assert no_heater['annual_electricity_kwh'] is None
    assert all(row['electrical_input_w'] is None for row in no_heater['rows'])


def test_monthly_vertical_edge_uses_annex_d_steady_and_h5_periodic_corrections_once():
    edge = dict(source_basis=BASIS, orientation='vertical', thickness_m=.10,
        conductivity_w_mk=.04, width_or_depth_m=.40, small_compared_to_building_width_confirmed=True,
        junction_psi_already_includes_this_insulation=False)
    conditions = dict(method='monthly_c4', outdoor_monthly_c=[-4.]*6 + [6.]*6,
        soil_volumetric_capacity_j_m3k=SOIL_CAPACITY)
    result = frost.calculate(request(conditions, edge_insulation=edge))
    thickness, u_ground = geometry_oracle()
    span = 2 * edge['width_or_depth_m']
    extra_thickness = edge['thickness_m'] * (CONDUCTIVITY / edge['conductivity_w_mk'] - 1)
    psi = -CONDUCTIVITY / math.pi * (math.log(1 + span / thickness)
        - math.log(1 + span / (thickness + extra_thickness)))
    steady_conductance = AREA * u_ground + PERIMETER * psi
    penetration = math.sqrt(3.15e7 * CONDUCTIVITY / (math.pi * SOIL_CAPACITY))
    blend = math.exp(-span / penetration)
    periodic_conductance = .37 * PERIMETER * CONDUCTIVITY * (
        (1 - blend) * math.log(1 + penetration / (thickness + extra_thickness))
        + blend * math.log(1 + penetration / thickness))
    outside_mean = (-4. * 181 + 6. * 184) / 365
    assert result['below_plane_ground']['steady_coefficient_w_k'] == pytest.approx(steady_conductance)
    assert result['external_periodic_coefficient_w_k'] == pytest.approx(periodic_conductance)
    assert result['rows'][0]['heat_to_ground_w'] == pytest.approx(
        steady_conductance * (PLANE - outside_mean) + periodic_conductance * (outside_mean + 4.))


@pytest.mark.parametrize('conditions', [steady(-10.), dict(method='monthly_c4',
    outdoor_monthly_c=[-4.]*6 + [6.]*6, soil_volumetric_capacity_j_m3k=SOIL_CAPACITY)])
def test_explicit_junction_psi_uses_current_outdoor_temperature_without_changing_floor_u(conditions):
    psi = .04
    plain = frost.calculate(request(conditions))
    with_junction = frost.calculate(request(conditions, junction=dict(psi_w_mk=psi, source_basis=BASIS)))
    assert with_junction['below_plane_ground']['u_ground_w_m2k'] == plain['below_plane_ground']['u_ground_w_m2k']
    assert with_junction['external_periodic_coefficient_w_k'] == plain['external_periodic_coefficient_w_k']
    for base, adjusted in zip(plain['rows'], with_junction['rows']):
        bridge = PERIMETER * psi * (PLANE - base['outdoor_temperature_c'])
        assert adjusted['heat_to_ground_w'] == base['heat_to_ground_w']
        assert adjusted['heat_to_room_w'] == base['heat_to_room_w']
        assert adjusted['heat_through_junction_w'] == pytest.approx(bridge)
        assert adjusted['required_plane_heat_w'] - base['required_plane_heat_w'] == pytest.approx(bridge)


def test_annual_electricity_is_unavailable_when_any_month_exceeds_source_power():
    outside = [-4., -3., 0., 2., 4., 6., 7., 7., 5., 3., 0., -2.]
    conditions = dict(method='monthly_c4', outdoor_monthly_c=outside,
        soil_volumetric_capacity_j_m3k=SOIL_CAPACITY)
    result = frost.calculate(request(conditions, power=700.))
    assert {row['setpoint_feasible'] for row in result['rows']} == {True, False}
    assert result['annual_electricity_kwh'] is None


def hourly_conditions(monthly, *, shift=0.):
    conditions = dict(method='monthly_c4', outdoor_monthly_c=monthly,
        soil_volumetric_capacity_j_m3k=SOIL_CAPACITY)
    hours = [calendar.monthrange(2001, month)[1] * 24 for month in range(1, 13)]
    outdoor = [temperature + delta for temperature, length in zip(monthly, hours)
        for delta in [-shift, shift] * (length // 2)]
    outside_mean = math.fsum(outdoor) / 8760
    thickness, u_ground = geometry_oracle()
    penetration = math.sqrt(3.15e7 * CONDUCTIVITY / (math.pi * SOIL_CAPACITY))
    h_periodic = .37 * PERIMETER * CONDUCTIVITY * math.log1p(penetration / thickness)
    ground = [AREA * u_ground * (PLANE - outside_mean) + h_periodic * (outside_mean - temperature)
        for temperature, length in zip(monthly, hours) for _ in range(length)]
    return conditions, outdoor, ground


def test_hourly_heater_uses_dynamic_upper_flow_monthly_ground_and_hourly_junction():
    conditions, outdoor, ground = hourly_conditions([-4., -3., 0., 2., 4., 6., 7., 7., 5., 3., 0., -2.], shift=2.)
    upper = [300., 650.] * 4380
    psi = .04
    case = request(conditions, junction=dict(psi_w_mk=psi, source_basis=BASIS))
    result = frost.hourly_power(case, upper, outdoor, include_hourly=True)
    assert result['available'] is True
    assert result['negative_required_hours'] == result['insufficient_power_hours'] == 0
    expected_total = []
    assert len(result['hourly']) == 8760
    for row, to_upper, to_ground, external_c in zip(result['hourly'], upper, ground, outdoor):
        through_junction = PERIMETER * psi * (PLANE - external_c)
        need = to_upper + to_ground + through_junction
        assert row['heat_to_upper_w'] == to_upper
        assert row['heat_to_ground_w'] == pytest.approx(to_ground)
        assert row['heat_through_junction_w'] == pytest.approx(through_junction)
        assert row['required_plane_heat_w'] == pytest.approx(need)
        assert row['electrical_input_w'] == pytest.approx(need / EFFICIENCY)
        expected_total.append(need / EFFICIENCY / 1000)
    assert result['annual_electricity_kwh'] == pytest.approx(math.fsum(expected_total))


def test_hourly_heater_flags_both_negative_and_above_capacity_hours_without_annual_claim():
    conditions, outdoor, ground = hourly_conditions([-8.]*6 + [30.]*6)
    upper = [300., 650.] * 4380
    power = 700.
    result = frost.hourly_power(request(conditions, power=power), upper, outdoor, include_hourly=True)
    required = [to_upper + to_ground for to_upper, to_ground in zip(upper, ground)]
    negative = sum(value < 0 for value in required)
    insufficient = sum(value > power for value in required)
    assert negative > 0 and insufficient > 0
    assert result['negative_required_hours'] == negative
    assert result['insufficient_power_hours'] == insufficient
    assert result['annual_electricity_kwh'] is None
    for row, need in zip(result['hourly'], required):
        if need < 0 or need > power:
            assert row['electrical_input_w'] is None


def test_hourly_heater_does_not_infer_missing_equipment_or_annual_steady_electricity():
    conditions, outdoor, _ = hourly_conditions([0.]*12)
    upper = [400.] * 8760
    missing = frost.hourly_power(request(conditions, power=None), upper, outdoor, include_hourly=True)
    assert missing['annual_electricity_kwh'] is None
    assert all(row['electrical_input_w'] is None for row in missing['hourly'])

    steady_result = frost.hourly_power(request(steady(0.)), upper, outdoor, include_hourly=True)
    assert steady_result['available'] is False
    assert steady_result.get('annual_electricity_kwh') is None


def test_hourly_heater_rejects_mismatched_climate_calendar_means():
    conditions, outdoor, _ = hourly_conditions([0.]*12)
    outdoor[:24] = [12.] * 24
    with pytest.raises(ValueError):
        frost.hourly_power(request(conditions), [400.] * 8760, outdoor, include_hourly=True)


def test_standalone_monthly_heater_requires_explicit_climate_means():
    case = request(dict(method='monthly_c4', soil_volumetric_capacity_j_m3k=SOIL_CAPACITY))
    with pytest.raises(ValueError):
        frost.calculate(case)


def ledger_operands(*, role='actual', use='cooling_auxiliary', solar=False):
    from test_penb_assessment import service_fixture
    from test_penb_pv15316_integration import selected_pv

    config, services, thermal = service_fixture()
    config.cooling_eer = config.cooling_distribution = config.cooling_emission = 1.
    services['zones']['z']['residential'] = False
    if solar:
        config.pv = selected_pv()
        services['pv_irradiation_w_m2'][0] = 100.  # 5 kWp × 0.10 kWh/m² gives 0.50 kWh.
    for row in thermal['hourly']:
        row['zones']['z']['power_w'] = 0.
    thermal['hourly'][0]['zones']['z']['power_w'] = -300.
    thermal['input_sha256'] = BASIS['sha256']
    auxiliary = [.4, *([0.] * 8759)]
    services['cold_store_floor_power'] = dict(role=role, thermal_input_sha256=thermal['input_sha256'],
        cooling_auxiliary_by_zone_kwh={'z': auxiliary} if use == 'cooling_auxiliary' else {},
        shared_non_epb_kwh=auxiliary if use == 'outside_epb_technology' else [0.] * 8760,
        floors={})
    return config, services, thermal


@pytest.mark.parametrize('solar', [False, True])
@pytest.mark.parametrize('use', ['cooling_auxiliary', 'outside_epb_technology'])
def test_frost_electricity_enters_cooling_or_only_physical_shared_bus_once(use, solar):
    from backend import penb_systems

    config, services, thermal = ledger_operands(use=use, solar=solar)
    result = penb_systems.calculate(thermal, services, config)
    cooling_auxiliary = .4 if use == 'cooling_auxiliary' else 0.
    cooling = .3 + cooling_auxiliary
    production = .5 if solar else 0.
    expected_solar = min(cooling, production)
    expected_grid = cooling - expected_solar
    assert result['annual_delivered_kwh'] == pytest.approx(cooling)
    assert result['annual_nonrenewable_primary_kwh'] == pytest.approx(expected_grid * 2.1)
    assert result['carrier_end_uses_kwh']['electricity']['cooling'] == pytest.approx(expected_grid)
    assert result['carrier_end_uses_kwh']['onsite_solar']['cooling'] == pytest.approx(expected_solar)
    assert result['end_uses']['cooling'] == result['zones']['z']['cooling_kwh'] == pytest.approx(cooling)
    assert result['end_uses']['auxiliary'] == 0.
    assert result['auxiliary_by_end_use_kwh'].get('cooling', 0.) == pytest.approx(cooling_auxiliary)
    assert result['hourly'][0]['grid_all_kwh'] == pytest.approx(.7 - production)
    assert result['hourly'][0]['other_load_kwh'] == pytest.approx(.4 - cooling_auxiliary)
    assert result['hourly'][0]['grid_regulated_kwh'] == pytest.approx(expected_grid)
    assert all(row['delivered_kwh'] == 0. for row in result['hourly'][1:])
    assert thermal['hourly'][0]['zones']['z']['power_w'] == -300.


def test_frost_electricity_reference_uses_own_role_and_table4_auxiliary_weight_once():
    from backend import penb_systems

    config, services, thermal = ledger_operands(role='classification', solar=True)
    result = penb_systems.calculate(thermal, services, config, reference=True, reference_purpose='classification')
    cooling = .3 / (2.7 * .85 * .85)
    assert result['reference_primary_accounting_kwh']['cooling'] == pytest.approx(cooling)
    assert result['reference_primary_accounting_kwh']['auxiliary'] == pytest.approx(.4)
    assert result['end_uses']['cooling'] == pytest.approx(cooling + .4)
    assert result['annual_nonrenewable_primary_kwh'] == pytest.approx((cooling + .4) * 2.1)
    assert result['carriers']['onsite_solar'] == 0.


@pytest.mark.parametrize('field,value', [('role', 'classification'), ('thermal_input_sha256', '0'*64)])
def test_frost_electricity_rejects_wrong_role_or_stale_thermal_binding(field, value):
    from backend import penb_systems

    config, services, thermal = ledger_operands()
    services['cold_store_floor_power'][field] = value
    with pytest.raises(ValueError):
        penb_systems.calculate(thermal, services, config)


@pytest.fixture
def protected_floor_project(tmp_path, monkeypatch):
    from backend import store
    from backend.models import Document, Room
    from backend.penb_declared_profiles import Profile
    from backend.penb_envelope import DesignConditions
    from backend.penb_project_adapter import compile_project
    from backend.penb_temperature_control import TemperatureControl
    from penb_examples import candidate

    monkeypatch.setattr(store, 'DATA', tmp_path)
    doc = Document(id='protected-cold-floor', name='Synthetic protected cold floor', rooms=[Room(
        id='cold', name='Freezer', height=3, floor_boundary='ground',
        polygon=[(0, 0), (10, 0), (10, 10), (0, 10)])], evidence=[
        dict(id='cold-report', filename='report.json', kind='document', sha256=BASIS['sha256'])])
    path = tmp_path/'evidence'/doc.id/'cold-report'/'report.json'
    path.parent.mkdir(parents=True)
    path.write_bytes(SOURCE_BYTES)
    config = candidate(doc)
    use = config.zones['cold']
    use.residential = use.heating_enabled = False
    use.cooling_enabled = True
    use.profile_id = 'DECLARED:cold-floor'
    use.temperature_control = TemperatureControl(kind='air', source_basis=BASIS)
    use.declared_profile = Profile(id=use.profile_id, label='Synthetic protected floor cooling',
        purpose='building_specific_use', source_basis=BASIS, hours=[dict(month=m, day=d, hour_ending=h,
            cooling_c=ROOM, air_changes_h=.3) for m in range(1, 13)
            for d in range(1, calendar.monthrange(2001, m)[1] + 1) for h in range(1, 25)])
    config.constructions['floor'].u_w_m2k = 1 / (R_ABOVE + R_BELOW + ROOM_FILM + EXTERIOR_FILM)
    preliminary = compile_project(doc, config)
    rows = preliminary['envelope']
    floor_id = next(row['id'] for row in rows if row['boundary'] == 'Ground')

    roles = {}
    for role, above, plane in [('actual', 5., 5.), ('classification', 6., 6.), ('requirement', 6., 7.)]:
        balance = request(steady(-10.), r_above=above).model_dump(mode='json')
        balance.update(plane_temperature_c=plane, room_surface_resistance_m2k_w=.10)
        roles[role] = dict(balance=balance, capacity_j_m2k=0., mass_class='I',
            floor_u_exterior_resistance_m2k_w=EXTERIOR_FILM, floor_u_interior_resistance_m2k_w=ROOM_FILM)
    reference_floor_u = 1 / (6. + R_BELOW + ROOM_FILM + EXTERIOR_FILM)
    config.envelope_design = DesignConditions(source_basis=BASIS, outdoor_temperature_c=-12,
        zone_temperatures_c={'cold': ROOM}, refrigerated_zones={'cold': dict(design_indoor_c=ROOM,
            source_basis=BASIS, protected_floor=dict(element_id=floor_id, by_role=roles),
            normative_u_by_element={row['id']: dict(required_u_w_m2k=reference_floor_u if row['id'] == floor_id else .11,
                source_basis=BASIS) for row in rows})})
    config.reference_selection_policy = 'source_checked_geometry'
    return doc, config, floor_id, reference_floor_u


def configure_project_heater_accounting(config, classification):
    selected = config.envelope_design.refrigerated_zones['cold'].protected_floor
    selected.energy_accounting = frost.EnergyAccounting(classification=classification, source_basis=BASIS,
        equipment_id='heater1', losses_outside_conditioned_space=True,
        electricity_excluded_from_existing_inputs=True, shared_electric_bus=True if classification == 'outside_epb_technology' else None)
    for plane in selected.by_role.values():
        plane.balance.plane_temperature_c = 15.
        plane.balance.outdoor_conditions = frost.MonthlyClimate(method='monthly_c4',
            soil_volumetric_capacity_j_m3k=SOIL_CAPACITY)
        plane.passive_fabric = frost.PassiveFabric(source_basis=BASIS, heat_flow_direction='upward', edge_insulation=[])
    return selected


@pytest.mark.parametrize('parameter,changed', [('rated_thermal_power_w', 6000.), ('electric_to_heat_efficiency', .8)])
def test_project_heater_rejects_changed_reference_equipment(protected_floor_project, parameter, changed):
    from backend.penb_project_adapter import compile_project

    doc, config, floor_id, _ = protected_floor_project
    selected = configure_project_heater_accounting(config, 'cooling_auxiliary')
    assert floor_id in compile_project(doc, config)['cold_store_floor_audit']
    setattr(selected.by_role['classification'].balance.heater, parameter, changed)
    with pytest.raises(ValueError):
        compile_project(doc, config)


def test_project_rejects_construction_film_in_upward_design_balance(protected_floor_project):
    from backend.penb_project_adapter import compile_project

    doc, config, _, _ = protected_floor_project
    selected = configure_project_heater_accounting(config, 'cooling_auxiliary')
    selected.by_role['actual'].balance.room_surface_resistance_m2k_w = ROOM_FILM
    with pytest.raises(ValueError, match='návrhový tok vzhůru'):
        compile_project(doc, config)


@pytest.mark.parametrize('upper_resistance,expected_h', [(4.75, 15.79155152), (3.71, 18.89466226)])
def test_passive_floor_characterization_counts_soil_once(upper_resistance, expected_h):
    plane = frost.HourlyPlane(balance=request(steady(-10.), r_above=upper_resistance),
        capacity_j_m2k=0., mass_class='I', floor_u_exterior_resistance_m2k_w=EXTERIOR_FILM,
        passive_fabric=frost.PassiveFabric(source_basis=BASIS, heat_flow_direction='upward', edge_insulation=[]))
    passive = frost.passive_ground(plane)
    assert passive['u_ground_w_m2k'] * AREA == pytest.approx(expected_h, abs=1e-7)
    assert passive['characterization_audit']['steady_coefficient_w_k'] == pytest.approx(expected_h, abs=1e-7)


@pytest.mark.parametrize('uem_convention', [None, 'deksoft_20_c'])
def test_compiled_protected_floor_uses_only_above_plane_resistance_and_each_role(protected_floor_project, uem_convention):
    from backend import penb_assessment_calc,penb_reference_calculation as reference
    from backend.penb_project_adapter import compile_project

    doc, config, floor_id, reference_floor_u = protected_floor_project
    config.envelope_design.refrigerated_zones['cold'].uem_temperature_convention = uem_convention
    for plane in config.envelope_design.refrigerated_zones['cold'].protected_floor.by_role.values():
        plane.passive_fabric=frost.PassiveFabric(source_basis=BASIS,heat_flow_direction='downward',edge_insulation=[])
    compiled = compile_project(doc, config)
    assert next(row for row in compiled['envelope'] if row['id'] == floor_id)['boundary'] == 'Ground'
    assert floor_id in compiled['cold_store_floor_audit']
    before = compiled['actual'].model_dump_json()
    refs = reference.build_references(compiled, config, requirement_regime='existing_or_changed',
        selection_policy=config.reference_selection_policy)
    assert refs['classification']['limits'][floor_id] == reference_floor_u
    assert refs['requirement']['limits'][floor_id] == reference_floor_u
    for role, case, above, plane in [
            ('actual', compiled['actual'], 5., 5.),
            ('classification', refs['classification']['case'], 6., 6.),
            ('requirement', refs['requirement']['case'], 6., 7.)]:
        zone, = case.zones
        floor = next(surface for surface in zone.surfaces if surface.id == floor_id)
        assert floor.boundary == 'prescribed', role
        assert floor.monthly_boundary_c == [plane] * 12
        assert (floor.hci_w_m2k, floor.hri_w_m2k) == (5., 5.13)
        assert compiled['cold_store_floor_audit'][floor_id]['roles'][role]['construction_u_interior_resistance_m2k_w'] == ROOM_FILM
        assert zone.ground is None
        assert floor.solar_absorptance == floor.window_solar_transmittance == floor.sky_view == 0.
        outside_resistance = 1 / (floor.hce_w_m2k + floor.hre_w_m2k)
        assert outside_resistance == pytest.approx(above / 12)
        resistances = [1 / conductance for conductance in floor.nodal_conductance.conductances_w_m2k]
        assert resistances == pytest.approx([above / 12, above / 3, above / 3, above / 6])
        assert math.fsum([outside_resistance, *resistances]) == pytest.approx(above)
        assert not any(surface.boundary == 'ground' for surface in zone.surfaces)
        assert zone.signed_room_system_heat is None
        envelope = penb_assessment_calc.envelope_indicator(compiled,case,configuration=config,
            reference_u=refs[role]['limits'] if role!='actual' else None, reference_purpose=role)
        floor_u = next(row for row in envelope['elements'] if row['id']==floor_id)
        thickness = WALL_THICKNESS+2*(above+R_BELOW+.17+.04)
        assert floor_u['u_assessed_w_m2k'] == pytest.approx(2/(.457*(2*AREA/PERIMETER)+thickness))
        assert floor_u['reduction_b']==1.
        assert floor_u['minimum_reference_ground_h_w_k'] == 0.
        characterization = floor_u['ground_characterization_audit']
        reduction = characterization['temperature_reduction_equivalence']
        assert reduction['b_with_effective_ground_u'] == floor_u['reduction_b']
        construction_u = compiled['cold_store_floor_audit'][floor_id]['roles'][role]['construction_u_w_m2k']
        assert AREA * construction_u * reduction['b_with_construction_u_at_same_design_temperature_difference'] == pytest.approx(floor_u['htr_w_k'])
        assert characterization['independent_czech_application_acceptance_complete'] is False
    assert compiled['actual'].model_dump_json() == before


def test_cold_ground_floor_table_selects_construction_resistance_before_soil(protected_floor_project):
    from backend import epb_building, penb_reference_calculation as reference
    from backend.penb_project_adapter import compile_project
    from backend.penb_refrigerated_envelope import CladdingTable1

    doc, config, floor_id, _ = protected_floor_project
    cold = config.envelope_design.refrigerated_zones['cold']
    del cold.normative_u_by_element[floor_id]
    cold.cladding_table_1 = {floor_id: CladdingTable1(source_basis=BASIS)}
    reference_r = 4.15  # ČSN 14 8102 Table 1, band D, floor on ground.
    for role in ('classification', 'requirement'):
        cold.protected_floor.by_role[role].balance.resistance_above_plane_m2k_w = reference_r - R_BELOW
    compiled = compile_project(doc, config)
    refs = reference.build_references(compiled, config, requirement_regime='existing_or_changed',
        selection_policy=config.reference_selection_policy)
    normative_u = 1 / (reference_r + ROOM_FILM + EXTERIOR_FILM)
    audit = compiled['refrigerated_envelope_audit'][floor_id]
    assert audit['table_1_column'] == 'floor_on_ground'
    assert audit['changed_limit_u_w_m2k'] == pytest.approx(.7 * normative_u)
    ledger = compiled['cold_store_floor_audit'][floor_id]['roles']
    assert ledger['actual']['construction_u_w_m2k'] == pytest.approx(1 / (R_ABOVE + R_BELOW + ROOM_FILM + EXTERIOR_FILM))
    for role, model in refs.items():
        assert model['limits'][floor_id] == pytest.approx(normative_u)
        assert ledger[role]['construction_u_w_m2k'] == pytest.approx(normative_u)
        floor = next(s for s in model['case'].zones[0].surfaces if s.id == floor_id)
        assert floor.boundary == 'prescribed'
        from_plane = 1 / (floor.hce_w_m2k + floor.hre_w_m2k)
        through_nodes = math.fsum(1 / value for value in floor.nodal_conductance.conductances_w_m2k)
        assert from_plane + through_nodes == pytest.approx(reference_r - R_BELOW)
        result = epb_building.calculate(model['case'])
        assert result['hours_calculated'] == 8760
    # An identical total U from different films must not hide an incorrect R.
    plane = cold.protected_floor.by_role['requirement']
    plane.balance.resistance_above_plane_m2k_w += .01
    plane.floor_u_exterior_resistance_m2k_w -= .01
    with pytest.raises(ValueError, match='odpor vrstev a povrchové odpory'):
        compile_project(doc, config)


@pytest.mark.parametrize('capacity', [0., 175000.])
@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_previous_surface'])
def test_hourly_protected_floor_supplies_only_its_boundary_heat_to_controlled_room(
        protected_floor_project, capacity, coupling):
    from backend import epb_building
    from backend.penb_project_adapter import compile_project

    doc, config, floor_id, _ = protected_floor_project
    if capacity:
        plane=config.envelope_design.refrigerated_zones['cold'].protected_floor.by_role['actual']
        plane.capacity_j_m2k=capacity
        plane.mass_class='M'
    case = compile_project(doc, config)['actual']
    case.partition_coupling = coupling
    zone, = case.zones
    floor = next(surface for surface in zone.surfaces if surface.id == floor_id)
    if capacity:
        # A boundary step after the December warm-up isolates the response
        # of the documented centre node without a pre-existing warm slab.
        floor.monthly_boundary_c[-1]=ROOM
    zone.surfaces = [floor]
    zone.initial_temperature_c = ROOM
    zone.thermal_bridges_w_k = 0.
    zone.cooling_capacity_w = 5000.
    zone.cooling_convective_fraction = 1.
    zone.hours = [hour.model_copy(update=dict(airflow_m3_h=0., internal_gains_w=0.,
        cooling_setpoint_c=ROOM, heating_setpoint_c=-50.)) for hour in zone.hours]
    output = epb_building.calculate(case, include_hourly=True, boundary_conduction_surface_ids=(floor_id,))
    expected_room=[]; expected_plane=[]
    middle=ROOM
    g_plane=AREA/(R_ABOVE/2)
    g_room=AREA/(R_ABOVE/2+1/floor.hci_w_m2k)
    storage=AREA*capacity/3600
    for hour in zone.hours[744:]:
        boundary=floor.monthly_boundary_c[hour.month-1]
        middle=(storage*middle+g_plane*boundary+g_room*ROOM)/(storage+g_plane+g_room)
        expected_room.append(g_room*(middle-ROOM))
        expected_plane.append(g_plane*(boundary-middle))
    assert output['hours_calculated'] == 8760
    assert output['maximum_whole_zone_balance_error_w'] < 1e-6
    assert list(output['boundary_conduction_hourly_w']) == [floor_id]
    assert output['boundary_conduction_hourly_w'][floor_id] == pytest.approx(expected_plane, abs=1e-8)
    for row, expected in zip(output['hourly'],expected_room):
        assert row['zones']['cold']['air_temperature_c'] == pytest.approx(ROOM)
        assert row['zones']['cold']['power_w'] == pytest.approx(-expected,abs=1e-8)
    flow, = output['boundary_flow_audit']['surfaces']
    assert flow['surface_id'] == floor_id
    assert flow['conduction_net_kwh'] == pytest.approx(math.fsum(expected_plane)/1000)
    assert math.fsum(expected_plane)-math.fsum(expected_room) == pytest.approx(storage*(middle-ROOM),abs=1e-7)
    assert output['annual_balance']['internal_gains_kwh'] == 0.
    assert output['annual_cooling_need_kwh'] == pytest.approx(math.fsum(expected_room)/1000)


@pytest.mark.parametrize('annual', [False, True])
def test_protected_floor_project_endpoint_returns_scoped_hourly_balance(protected_floor_project,monkeypatch,annual):
    from fastapi.testclient import TestClient
    from backend import store
    from backend.app import app

    doc, config, floor_id, _ = protected_floor_project
    if annual:
        plane = config.envelope_design.refrigerated_zones['cold'].protected_floor.by_role['actual']
        plane.balance.plane_temperature_c = 15.
        plane.balance.outdoor_conditions = frost.MonthlyClimate(method='monthly_c4',
            soil_volumetric_capacity_j_m3k=SOIL_CAPACITY)
        plane.passive_fabric=frost.PassiveFabric(source_basis=BASIS,heat_flow_direction='upward',edge_insulation=[])
    monkeypatch.setattr(store,'get',lambda project_id:doc)
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    url=f'/api/projects/{doc.id}/penb/cold-store-floor/hourly'
    data=dict(revision=doc.revision,configuration=config.model_dump(mode='json'))
    response=client.post(url,json=data,params={'include_hourly': annual})
    assert response.status_code==200, response.json()
    result=response.json()
    assert result['role']=='actual'
    assert result['thermal']['hours_calculated']==8760
    assert floor_id in result['floor_audit']
    assert result['standardized_ground_uem_verified'] is result['can_issue'] is False
    heater = result['heater_audit'][floor_id]
    assert heater['available'] is annual
    if annual:
        envelope=result['passive_envelope_characterization']
        assert envelope['mean_u_w_m2k'] > 0.
        ground=next(row for row in envelope['elements'] if row['id']==floor_id)
        assert ground['ground_characterization_audit']['standardized_steady_slab']['interior_surface_resistance_m2k_w']==.10
        assert heater['negative_required_hours'] == heater['insufficient_power_hours'] == 0
        trace = result['thermal']['boundary_conduction_hourly_w'][floor_id]
        assert len(heater['hourly']) == len(trace) == 8760
        assert [row['heat_to_upper_w'] for row in heater['hourly']] == trace
        assert heater['annual_electricity_kwh'] == pytest.approx(math.fsum(
            row['electrical_input_w'] for row in heater['hourly'])/1000)
        assert heater['penb_service_and_carrier_allocation_computed'] is False
    else:
        assert heater['annual_electricity_kwh'] is None
        assert 'boundary_conduction_hourly_w' not in result['thermal']


def test_cold_store_floor_is_exposed_through_local_api():
    from fastapi.testclient import TestClient
    from backend.app import app

    client = TestClient(app, base_url='http://127.0.0.1:8765')
    assert 'cold_store_ground_floor' in client.get('/api/penb/schema').json()
    case = request(steady(-10.)).model_dump(mode='json')
    response = client.post('/api/penb/ground/cold-store-floor', json=case)
    assert response.status_code == 200
    assert response.json()['rows'][0]['heat_to_room_w'] == pytest.approx(room_flux())
    assert response.json()['penb_service_and_carrier_allocation_computed'] is False


def test_source_bound_project_accounts_for_distinct_actual_and_reference_heater_flows(protected_floor_project):
    from backend.penb_pipeline_calculation import calculate
    from backend.penb_project_adapter import compile_project

    doc,config,floor_id,_=protected_floor_project
    configure_project_heater_accounting(config, 'cooling_auxiliary')
    config.requirement_reference_regime = 'nzeb_2022'
    compiled = compile_project(doc, config)
    result = calculate(compiled, config)
    accounted={}
    for role, case_id in [('actual', 'actual'), ('classification', 'reference'), ('requirement', 'reference_requirement')]:
        case = result['cases'][case_id]
        systems = case['systems']
        ledger=systems['cold_store_floor_energy_accounting']
        power = ledger['floors'][floor_id]
        assert ledger['role']==role
        assert ledger['thermal_input_sha256']==case['thermal']['input_sha256']
        assert systems['auxiliary_by_end_use_kwh']['cooling']==pytest.approx(power['annual_electricity_kwh'])
        assert power['reference_recalculated_on_its_own_thermal_trace'] is (role!='actual')
        accounted[role]=power['annual_electricity_kwh']
    assert accounted['actual']>accounted['classification']>0.
    assert accounted['classification'] == pytest.approx(accounted['requirement'])
