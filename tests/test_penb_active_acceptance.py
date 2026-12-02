"""Real native active-AHU fixed point and independent integrity mutations.

The source case is deliberately analytical.  Its acceptance is a fresh
composition proof, never a commercial comparison or a national-method PASS.
"""
from copy import deepcopy
import hashlib

import pytest

from backend import penb_active_acceptance as binding
from backend import penb_active_composition as composition
from backend import penb_active_coupling as coupling
from backend.penb_active_systems import ActiveSystems
from backend.penb_assessment_models import Generator
from test_penb_active_ahu_annual import native, profile, basis, steam_parameters
from test_penb_assessment import service_fixture
from test_penb_pipeline_technologies import profile as cooling_profile, controls


def context(*, role='actual', steam=False, solar_system=None, separate_reference_flow=False, with_duct=False,
            with_recirculation=False):
    physical, services = native()
    configuration, _, _ = service_fixture()
    source_use = next(iter(configuration.zones.values())).model_copy(deep=True)
    source_use.residential = False
    source_use.mechanical_ventilation = True
    source_use.infiltration_air_changes = .1
    source_use.fan_count = 2
    configuration.zones = {'Z1': source_use}
    configuration.heating = Generator(kind='boiler', carrier='gas', performance=.95,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.,
        recoverable_distribution_fraction=0.)
    meta = services['zones']['Z1']
    meta.update(lighting_kwh=[.01]*8760, reference_lighting_kwh=[.01]*8760,
                dhw_l=[0.]*8760)
    if separate_reference_flow:
        meta['reference_outdoor_flow_m3_h'] = [flow/2 for flow in meta['mechanical_flow_m3_h']]
    services.update(other_electricity_kwh=[0.]*8760,
                    pv_irradiation_w_m2=[0.]*8760)
    if solar_system is not None and solar_system.serve_dhw:
        from test_penb_solar_electric_composition import prepared
        water_cfg, water_services, _ = prepared()
        configuration.hot_water = water_cfg.hot_water
        configuration.pv = water_cfg.pv
        meta['dhw_l'] = water_services['zones']['z']['dhw_l']
        services['pv_irradiation_w_m2'] = water_services['pv_irradiation_w_m2']
    raw = profile(physical, services, **(steam_parameters() if steam else {})).model_dump(mode='json')
    if role != 'actual':
        raw['role'] = role
        z = raw['zones'][0]
        z.update(sensible_recovery_efficiency=.30, moisture_recovery_efficiency=.20,
            reference_annual_heating_recovery_efficiency=.30,
            reference_annual_moisture_recovery_efficiency=.20,
            reference_recovery_parameter_basis=basis('independently-authored-legal-reference-scalars'),
            reference_hourly_recovery_method_basis=basis('independently-authored-reference-hourly-method'))
    if with_recirculation:
        from backend import penb_recirculation_design
        from test_penb_active_recirculation_main import source
        _, template, _ = source()
        group=template.central_groups[0].model_dump(mode='json')
        group.update(room_ids=['Z1'],equipment_owner_room_id='Z1',critical_room_id='Z1')
        group['recirculation'].update(nominal_supply_flow_m3_h=200.,
            actual_supply_flow_by_zone={'Z1':[200.]*8760}, design_required_outdoor_flow_by_zone={'Z1':50.})
        raw['zones'][0]['flow_scope']=penb_recirculation_design.BRANCH
        raw.update(central_groups=[group],moisture_network=template.moisture_network.model_dump(mode='json'))
    compressor = cooling_profile(physical, services).compressor
    coil = dict(zone_id='Z1', source_basis=basis('coil-source'),
        heating_distribution_efficiency=1., heating_distribution_basis=basis('heater-boundary'),
        heating_source='building_heating_plant',
        cooling_method='EN16798-13-demand-following-air-compressor' if role == 'actual' else 'CZ-reference-constant-EER',
        cooling_source=compressor.model_dump(mode='json') if role == 'actual' else None,
        reference_seasonal_eer=None if role == 'actual' else 2.7,
        cooling_control='enabled_interval_request_following_f_op_1_no_heat_reuse',
        cooling_control_basis=basis('coil-control'), cooling_distribution_efficiency=1.,
        cooling_emission_efficiency=1., cooling_network_basis=basis('coil-not-room'),
        external_cooling_controls=controls(False))
    active = ActiveSystems.model_validate(dict(method='source-owned-active-systems-composition-v1',
        ahu={role:raw}, coil_supplies={role:[coil]}))
    if with_duct:
        from types import SimpleNamespace
        from test_penb_ahu_duct_main import network
        duct = network(SimpleNamespace(ahu={'actual': active.ahu[role]}))
        duct['role'] = role
        active = ActiveSystems.model_validate(dict(active.model_dump(mode='json'), supply_ducts={role: duct}))
    compiled = dict(actual=physical, services=deepcopy(services),
        configuration_sha256=binding.digest(configuration.model_dump(mode='json')),
        pipeline_active_systems=active.model_dump(mode='json'),
        pipeline_active_original_services=deepcopy(services))
    solar_context = None
    if solar_system is not None:
        from backend import penb_solar_thermal_main
        compiled['pipeline_solar_thermal'] = solar_system.model_dump(mode='json')
        if role == 'actual':
            solar_context = penb_solar_thermal_main.context(configuration, solar_system)
    calculated = coupling.coupled_systems(physical, services, configuration,
        active_systems=active, compiled=compiled, is_reference=role != 'actual',
        reference_purpose=role if role != 'actual' else None, solar_context=solar_context)
    return configuration, compiled, calculated


@pytest.fixture(scope='module')
def chain():
    return context()


def test_real_9504_to_8760_active_composition_is_freshly_reproduced(chain):
    configuration, compiled, calculated = chain
    proof = binding.evaluate(configuration, compiled, calculated)
    assert proof['verified'], proof
    assert proof['source_book_recomputed'] and proof['unchanged_non_gain_operands_verified']
    assert not proof['identity']
    assert proof['current_AHU_freshly_predicted'] and proof['current_attained_AHU_states_met']
    assert calculated['thermal']['hours_calculated'] == 8760
    assert calculated['current_ahu_result']['zones']['Z1']['moisture_steps'] == 9504
    assert proof['iterations'] <= 40
    assert not proof['source_methods_accepted'] and not proof['whole_PENB_accepted']
    assert not proof['can_issue']


def test_actual_ahu_keeps_its_outdoor_flow_when_reference_flow_is_separate():
    configuration, compiled, calculated = context(separate_reference_flow=True)
    proof = binding.evaluate(configuration, compiled, calculated)
    assert proof['verified'], proof
    meta = compiled['services']['zones']['Z1']
    normalized = calculated['active_normalized_base'].zones[0]
    assert [hour.airflow_m3_h for hour in normalized.hours[744:]] == pytest.approx(
        [flow+.1*meta['volume_m3'] for flow in meta['mechanical_flow_m3_h']])


@pytest.mark.parametrize('with_duct', [False, True])
def test_reference_ahu_replays_with_its_own_outdoor_flow(with_duct):
    from backend.penb_project_adapter import reference_service_flows
    configuration, compiled, calculated = context(role='classification', separate_reference_flow=True,
                                                  with_duct=with_duct)
    proof = binding.evaluate(configuration, compiled, calculated, reference=True, purpose='classification')
    assert proof['verified'], proof
    services = compiled['services']
    meta = services['zones']['Z1']
    normalized = calculated['active_normalized_base'].zones[0]
    assert [hour.airflow_m3_h for hour in normalized.hours[744:]] == pytest.approx(
        [flow+.1*meta['volume_m3'] for flow in meta['reference_outdoor_flow_m3_h']])
    assert calculated['current_ahu_result']['services_sha256'] == binding.digest(reference_service_flows(services))
    assert calculated['systems']['reference_ventilation_fan_audit']['Z1']['profile_peak_flow_m3_h'] == 50.
    if with_duct:
        book = calculated['current_ahu_result']['post_AHU_distribution']
        source = compiled['pipeline_active_systems']['supply_ducts']['classification']
        assert book['source_profile_sha256'] == binding.digest(source)
        assert book['services_sha256'] == binding.digest(reference_service_flows(services))
        assert book['dry_air_and_water_flow_unchanged']
        assert book['paths'][0]['hourly'][0]['native_air_heat_capacity_kw_k'] == pytest.approx(
            50. * normalized.air_capacity_wh_m3k / 1000.)


@pytest.mark.parametrize('role', ['classification', 'requirement'])
def test_reference_recirculation_separates_outdoor_flow_from_total_fan_flow(role):
    cfg,compiled,result=context(role=role,separate_reference_flow=True,with_recirculation=True)
    rows=result['current_ahu_result']['zones']['Z1']['hourly']
    assert all(row['actual_fresh_flow_m3_h']==pytest.approx(50.) for row in rows)
    assert all(row['actual_recirculated_flow_m3_h']==pytest.approx(150.) for row in rows)
    fan_kwh=8760*2*200.*1500./3600000
    assert result['systems']['reference_ventilation_fan_audit']['Z1']['annual_electricity_kwh']==pytest.approx(fan_kwh)
    assert result['systems']['end_uses']['ventilation']==pytest.approx(fan_kwh+8760*.001)
    recirculation = result['systems']['active_systems_source_ports']['active_AHU']['recirculation']
    device, = recirculation['devices']
    assert device['annual_actual_fresh_air_m3'] == pytest.approx(8760*50.)
    assert device['annual_actual_recirculated_air_m3'] == pytest.approx(8760*150.)
    assert device['annual_total_supply_air_m3'] == pytest.approx(8760*200.)
    proof=binding.evaluate(cfg,compiled,result,reference=True,purpose=role)
    assert proof['verified'],proof


@pytest.mark.parametrize('mutation', ['geometry','surface','outdoor_flow','setpoint','base_gain',
    'source_profile','services','configuration','thermal_engine','thermal_rows','thermal_power',
    'source_book','current_AHU','applied_supply_source','applied_water','recovery','origin',
    'normalized_base','reported_gain_error','reported_supply_error','iteration','caller_PASS'])
def test_changed_results_and_rehashed_non_source_operands_do_not_pass(chain, mutation):
    configuration, compiled, calculated = deepcopy(chain)
    physical = calculated['physical_input']
    if mutation == 'geometry': physical.zones[0].floor_area_m2 += 1.
    elif mutation == 'surface': physical.zones[0].surfaces[0].resistance_m2k_w += .1
    elif mutation == 'outdoor_flow': physical.zones[0].hours[744].airflow_m3_h += 1.
    elif mutation == 'setpoint': physical.zones[0].hours[744].heating_setpoint_c += 1.
    elif mutation == 'base_gain': physical.zones[0].hours[744].internal_gains_w += 1.
    elif mutation == 'source_profile': compiled['pipeline_active_systems']['ahu']['actual']['zones'][0]['supply_target_temperature_c'][0] += 1.
    elif mutation == 'services': compiled['services']['zones']['Z1']['dhw_l'][0] += 1.
    elif mutation == 'configuration': configuration.heating.performance = .8
    elif mutation == 'thermal_engine': calculated['thermal']['implementation_sha256'] = 'a'*64
    elif mutation == 'thermal_rows': calculated['thermal']['hourly'].pop()
    elif mutation == 'thermal_power': calculated['thermal']['hourly'][0]['zones']['Z1']['power_w'] += 10.
    elif mutation == 'source_book': calculated['systems']['annual_delivered_kwh'] += 1.
    elif mutation == 'current_AHU': calculated['current_ahu_result']['all_requested_states_met'] = False
    elif mutation == 'applied_supply_source':
        calculated['applied_ahu_result']['bound_supply_by_zone']['Z1'].source_profile_sha256 = 'b'*64
    elif mutation == 'applied_water': calculated['applied_ahu_result']['zones']['Z1']['hourly'][0]['supply_humidity_ratio_kg_kg'] = True
    elif mutation == 'recovery': calculated['applied_recoveries_kwh']['Z1'][0] += .1
    elif mutation == 'origin': calculated['active_origin_physical_input_sha256'] = 'c'*64
    elif mutation == 'normalized_base': calculated['active_normalized_base'].zones[0].floor_area_m2 += 1.
    elif mutation == 'reported_gain_error': calculated['maximum_recoverable_iteration_difference_kwh'] = .01
    elif mutation == 'reported_supply_error': calculated['active_supply_iteration_difference']['temperature_k'] = .01
    elif mutation == 'iteration': calculated['recoverable_loss_iterations'] = True
    else:
        calculated['source_book_recomputed'] = calculated['verified'] = True
        calculated['systems']['annual_delivered_kwh'] += 1.
    if mutation not in {'thermal_engine'}:
        calculated['thermal']['input_sha256'] = composition.physical_sha(physical)
    proof = binding.evaluate(configuration, compiled, calculated)
    assert not proof['verified'], (mutation, proof)
    assert proof['reasons'] and not proof['source_methods_accepted']


def test_existing_report_only_gain_attribution_does_not_replace_executable_services(chain):
    configuration, compiled, calculated = deepcopy(chain)
    compiled['services']['zones']['Z1'].update(hourly_gain_sources_w={'existing-label':[0.]*8760},
        gain_sources_stage='actually_applied_coupled_actual_input')
    proof = binding.evaluate(configuration, compiled, calculated)
    assert proof['verified'], proof
    compiled['services']['zones']['Z1']['mechanical_flow_m3_h'][0] += 1.
    assert not binding.evaluate(configuration, compiled, calculated)['verified']


def test_proof_is_read_only_and_does_not_trust_saved_green_flags(chain):
    configuration, compiled, calculated = chain
    before = binding.digest(dict(configuration=configuration.model_dump(mode='json'),
        compiled=composition.plain(compiled), calculated=composition.plain(calculated)))
    assert binding.evaluate(configuration, compiled, calculated)['verified']
    after = binding.digest(dict(configuration=configuration.model_dump(mode='json'),
        compiled=composition.plain(compiled), calculated=composition.plain(calculated)))
    assert before == after


def test_reference_binding_does_not_self_approve_legal_generation_or_recovery_methods():
    configuration, compiled, calculated = context(role='classification')
    proof = binding.evaluate(configuration, compiled, calculated,
        reference=True, purpose='classification')
    assert proof['verified'], proof
    review = proof['reference_method_review']
    assert review['applicable'] and not review['method_accepted'] and review['reasons']
    assert review['zones'][0]['annual_heating_recovery_parameter'] == .30
    assert review['zones'][0]['annual_moisture_recovery_parameter'] == .20
    assert not binding.evaluate(configuration, compiled, calculated,
        reference=True, purpose='requirement')['verified']


def test_nonzero_steam_is_reproduced_through_the_main_source_book():
    configuration, compiled, calculated = context(steam=True)
    assert calculated['systems']['end_uses']['humidity'] > 0.
    assert calculated['current_ahu_result']['zones']['Z1']['annual']['steam_electricity_kwh'] > 0.
    proof = binding.evaluate(configuration, compiled, calculated)
    assert proof['verified'], proof
    assert proof['current_attained_AHU_states_met']


def test_missing_original_services_or_active_design_is_never_inferred(chain):
    for field in ('pipeline_active_original_services','pipeline_active_systems'):
        configuration, compiled, calculated = deepcopy(chain)
        compiled.pop(field)
        assert not binding.evaluate(configuration, compiled, calculated)['verified']


def test_wrong_server_role_is_not_an_acceptance_flag(chain):
    configuration, compiled, calculated = chain
    assert not binding.evaluate(configuration, compiled, calculated, purpose='classification')['verified']
    assert not binding.evaluate(configuration, compiled, calculated,
        reference=True, purpose='actual')['verified']
    assert not binding.evaluate(configuration, compiled, calculated, reference=0)['verified']


def test_existing_recovery_gate_dispatches_to_the_new_source_owned_review(chain):
    from backend import penb_recovery_binding
    configuration, compiled, calculated = chain
    proof = penb_recovery_binding.evaluate(configuration, compiled, calculated)
    assert proof['verified'], proof
    assert proof['method'] == binding.METHOD
    assert proof['current_AHU_thermal_and_carrier_ports_complete']
    assert not proof['source_methods_accepted']


def test_native_solar_and_active_ahu_replay_the_same_feedback_and_carriers():
    from backend import penb_solar_thermal_main
    from test_penb_solar_thermal_hourly import spec

    system = spec(serve_dhw=False)
    configuration, compiled, result = context(solar_system=system)
    assert result['thermal']['hours_calculated'] == 8760
    assert result['systems']['carriers']['onsite_solar_thermal'] > 0.
    proof = binding.evaluate(configuration, compiled, result)
    assert proof['verified'], proof
    solar = penb_solar_thermal_main._review_selected(
        configuration, compiled, {'cases': {'actual':result}}, system)
    assert solar['verified'], solar


def test_layered_store_with_native_ahu_counts_storage_and_coil_ports_once():
    from test_penb_solar_shared_store import system

    selected = system(8760, indoor=True)
    selected.method_a_store.thermal_zone_id = 'Z1'
    cfg, compiled, result = context(solar_system=selected)
    systems = result['systems']
    solar = systems['solar_thermal']
    coil_heat = systems['active_systems_source_ports']['heating_coil_generator_need_kwh']
    assert coil_heat > 0
    assert solar['original_H_generator_need_kwh'] == pytest.approx(solar['residual_H_generator_need_kwh'])
    assert systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(
        (solar['residual_H_generator_need_kwh'] + coil_heat) / .95)
    rows = solar['hourly']
    assert sum(row['resistance_input_kwh'] for row in rows) > 0
    assert systems['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw'] == pytest.approx(
        sum(row['accepted_solar_kwh'] for row in rows))
    assert sum(systems['photovoltaic_accounting']['input']['epb_electricity_kwh']['dhw']) == pytest.approx(
        sum(row['resistance_input_kwh'] + row['pump_kwh'] + row['controller_kwh'] for row in rows))
    assert sum(result['applied_recoveries_kwh']['Z1']) != 0
    assert result['applied_recoveries_kwh']['Z1'] == pytest.approx(
        [row['recoverable_to_room_kwh'] for row in rows], abs=1e-6)
    proof = binding.evaluate(cfg, compiled, result)
    assert proof['verified'], proof


def test_layered_store_reference_with_active_ahu_counts_one_tank():
    from test_penb_solar_shared_store import system

    selected = system(8760, indoor=True)
    selected.method_a_store.thermal_zone_id = 'Z1'
    cfg, compiled, result = context(role='classification', solar_system=selected)
    systems = result['systems']
    loss = 7 * 300 * 365 / 1000
    assert systems['reference_physical_storage_audit']['physical_volume_l'] == 300.
    assert systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'] == pytest.approx(loss)
    assert systems['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx((8760 + loss) / .88)
    assert systems['active_systems_source_ports']['heating_coil_generator_need_kwh'] > 0
    assert result['applied_recoveries_kwh']['Z1'] == pytest.approx([.8 * loss / 8760] * 8760)
    assert 'solar_thermal' not in systems
    assert 'onsite_solar_thermal' not in systems['carriers']
    assert cfg.hot_water.storage_l == 0.
    proof = binding.evaluate(cfg, compiled, result, reference=True, purpose='classification')
    assert proof['verified'], proof
    from backend import penb_pipeline_services
    replay = penb_pipeline_services.recalculate_bound(cfg, compiled, result,
        reference=True, purpose='classification')
    assert binding.digest(replay) == binding.digest(systems)
