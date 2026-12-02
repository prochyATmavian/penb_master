"""Independent physical/service-boundary witnesses; no annual M2 solver."""
from copy import deepcopy
from fractions import Fraction as F
import math

import pytest

from backend import epb_building, penb_local_cold_main as main, penb_systems
from backend.penb_active_systems import ActiveSystems, METHOD as ACTIVE
from backend.penb_assessment_models import Assessment
from test_penb_active_ahu_annual import native, basis
from test_penb_local_generator_interval15316 import profile
from test_penb_cooling_storage_dispatch import case as cold_request
from test_penb_cooling_storage_state import request as state_request
from test_penb_pipeline_technologies import controls


def reference_policy():
    return dict(method='CZ264-2024-local-heating-residential-cold-reference-v1',
        source_basis=basis('independent-reference-policy'), heating_generation_efficiency=.92,
        heating_distribution_efficiency=.9, heating_emission_efficiency=.88, heating_carrier='gas',
        cooling_policy='residential_no_reference_cooling_or_cold_storage',actual_source_or_storage_inherited=False,
        reference_auxiliary=dict(source_basis=basis('independently-authored-reference-auxiliary'),
            pump_rated_power_w=20.,pump_power_basis='control_adjusted_average',pump_control_factor=.54,
            regulation_power_w=0.,other_power_w=0.,operating_fraction=1.,operation='when_service_demand'),
        reference_auxiliary_topology_basis=basis('independent-topology-working-not-normative-attestation'),
        reference_auxiliary_topology='independently_source_declared_reference_not_actual_hydraulic_base')


def context(*, cooling=False):
    case, services = native()
    raw=case.model_dump(mode='json');z=raw['zones'][0]
    z['internal_convective_fraction']=.4
    if cooling:
        z['cooling_capacity_w']=10000.
        for h in z['hours']:
            h['temperature_c']=35.;h['cooling_enabled']=True
    case=epb_building.Building.model_validate(raw)
    meta=services['zones']['Z1']
    meta.update(residential=True,mechanical_ventilation=False,mechanical_flow_m3_h=[0.]*8760,
        outdoor_flow_m3_h=[0.]*8760,lighting_kwh=[0.]*8760,reference_lighting_kwh=[0.]*8760,dhw_l=[0.]*8760)
    services.update(other_electricity_kwh=[0.]*8760,pv_irradiation_w_m2=[1000.]*8760)
    power=-100. if cooling else 1000.
    thermal=dict(engine=epb_building.VERSION,implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        input_sha256=main.physical_sha(case),hours_calculated=8760,warmup_hours=744,
        hourly=[dict(zones={'Z1':dict(power_w=power,air_temperature_c=22.,
            radiant_temperature_c=22.,operative_temperature_c=22.)}) for _ in range(8760)],
        annual_heating_need_kwh=0. if cooling else 8760.,annual_cooling_need_kwh=876. if cooling else 0.,
        zones=[dict(id='Z1',annual_heating_need_kwh=0. if cooling else 8760.,
            annual_cooling_need_kwh=876. if cooling else 0.)])
    cfg=Assessment(zones={'Z1':dict(profile_id='Obyt1',residential=True,cooling_enabled=cooling)},
        constructions={'wall':dict(kind='wall',u_w_m2k=.3,capacity_j_m2k=100000.)},
        reference_un20={'wall':.3},reference_values_basis='Independent synthetic reference inputs',
        heating=dict(kind='boiler',carrier='gas',performance=1.,distribution_efficiency=1.,
            emission_efficiency=1.,auxiliary_active_w=0.), hot_water=dict(enabled=False))
    return case,services,thermal,cfg


def local_design(case,services,**changes):
    p=profile(useful_auxiliary_heat_fraction=0.,burner_auxiliary_kw=.2,
        blower_auxiliary_kw=0.,standby_auxiliary_kw=0.)
    p['loss_factors']['pilot_loss_percent']=0.
    value=dict(method='source-owned-annual-local-generation-main-v1',system_id=p['system_id'],
        source_basis=basis('annual-local'),role='actual',physical_input_sha256=main.physical_sha(case),
        services_sha256=main.digest(services),period_id='2001-authored-annual-source',
        calendar='hourly_nonleap_local_standard_time_no_DST',clock_basis=basis('calendar'),
        zone_id='Z1',profile=p,operating_basis=basis('operating-conditions'),availability_basis=basis('availability'),
        available_operation_hours=[1.]*8760,exhaust_temperature_basis=basis('source-exhaust'),
        exhaust_temperature_c=[30.]*8760,
        heat_delivery_boundary='native_room_need_or_existing_EN15316_2_emitter_input_no_water_circuit',
        heat_delivery_boundary_basis=basis('source-boundary'),nominal_useful_output_kw=8.,
        nameplate_basis=basis('explicit-output-nameplate'),additional_heat_convective_fraction=.4,
        additional_heat_mix_basis=basis('source-added-heat-mix'))
    value.update(changes)
    return value


def cold_design(case,services,kind='CW'):
    src=state_request(kind)
    product=src['product'];product['heat_loss_w_k']=0.
    initial=src['initial_state']
    circuit=dict(source_basis=basis('independent-circuit'),rho_kg_m3=1000.,cp_kwh_kgk=.001,
        volume_flow_m3_h=10.,electric_power_kw=.2,heat_transfer_limit_kw=10.,positive_temperature_difference_k=5.)
    source=7. if kind=='CW' else -10. if kind=='ICE' else -5. if kind=='PCM0' else 0.
    return dict(method='source-owned-annual-cold-storage-main-v1',system_id='authored-cold-store',
        source_basis=basis('annual-cold'),role='actual',physical_input_sha256=main.physical_sha(case),
        services_sha256=main.digest(services),period_id='2001-authored-annual-source',
        calendar='hourly_nonleap_local_standard_time_no_DST',clock_basis=basis('calendar'),zone_id='Z1',
        system_boundary_basis=basis('cold-system-boundary'),control_strategy_basis=basis('cold-control'),
        generation_model_basis=basis('actual-compressor-method'),product=product,initial_state=initial,
        compressor=dict(source_basis=basis('compressor-product'),performance_basis=basis('EN14511-point'),
            validity_basis=basis('product-validity'),performance_route='EN14511_nominal_EER_Eq20c',
            heat_rejection='AIR_C_COND',rated_eer=4.,rated_capacity_kw=10.,rated_evaporator_outlet_c=source,
            rated_condenser_inlet_c=35.,capacity_correction_k=0.,capacity_correction_basis=basis('capacity'),
            minimum_ambient_c=-40.,maximum_ambient_c=60.,minimum_outlet_c=-20.,maximum_outlet_c=25.,
            minimum_condenser_inlet_c=20.,electricity_boundary='product_input_includes_integrated_condenser_fans_and_controls'),
        control='CONT',dispatch_priority='storage_first',temperature_limit_c=None,
        generation_circuit=circuit,distribution_circuit={**circuit,'electric_power_kw':.1},
        generation_loop_heat_loss_w_k=0.,distribution_loop_heat_loss_w_k=0.,
        hourly=[dict(hour_of_year=i+1,source_basis=basis('source-control'),required_supply_temperature_c=20.,
            ambient_temperature_c=30.,generator_supply_temperature_c=source,generator_available_hours=1.,
            charge_allowed=True,charge_target_cooling_kwh=.5,time_control_allowed=True,
            load_prediction_factor=1.,external_controls={**controls(False),'control_powers_kw':[]}) for i in range(8760)],
        state_boundary='solve_periodic_stock',room_recovery_fraction=0.,pump_room_heat_fraction=0.,
        ambient_temperature_source='source_hourly_external_boundary',room_heat_convective_fraction=.4,
        room_heat_mix_basis=basis('explicit-store-room-heat-mixture'))


def active(**families):
    return ActiveSystems(method=ACTIVE,local_cold_reference={'classification':reference_policy()},**families)


def test_local_fuel_and_auxiliary_enter_existing_PV_carrier_ledger_once():
    from test_penb_pv15316_integration import selected_pv, BASIS
    from backend.penb_pv_accounting import AccountingEvidence, METHOD
    case,services,thermal,cfg=context()
    pv=selected_pv();pv.accounting_evidence=AccountingEvidence(method=METHOD,source_basis=BASIS,
        production_location='on_assessed_building',producer_allocation='only_assessed_building')
    cfg.pv=pv
    selected=active(local_generation={'actual':local_design(case,services)})
    result=penb_systems.calculate(thermal,services,cfg,
        local_cold_context=main.RuntimeContext(selected,case,case,'actual'))
    # 1kWh /(.8) fuel; burner .2kW*(1/8h)=.025kWh. PV meets that exact new electric load.
    assert result['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(8760*float(F(5,4)))
    assert result['carrier_end_uses_kwh']['electricity']['heating']==0.
    assert result['carrier_end_uses_kwh']['onsite_solar']['heating']==pytest.approx(8760*float(F(1,40)))
    assert result['end_uses']['heating']==pytest.approx(8760*float(F(51,40)))
    assert result['auxiliary_by_end_use_kwh']['heating']==pytest.approx(219.)
    assert result['maximum_carrier_use_balance_error_kwh']<1e-12


def test_local_burner_load_is_used_by_cyclic_pv_battery_and_its_fresh_replay():
    from backend import penb_battery_book, penb_battery_project, penb_pv_accounting
    from test_penb_battery_book import spec
    from test_penb_pv15316_integration import BASIS, selected_pv

    case, services, thermal, cfg = context()
    services['pv_irradiation_w_m2'] = [17.5, 0.] * 4380
    pv = selected_pv()
    pv.accounting_evidence = penb_pv_accounting.AccountingEvidence(
        method=penb_pv_accounting.METHOD, source_basis=BASIS,
        production_location='on_assessed_building', producer_allocation='only_assessed_building')
    pv.battery_subsystem = spec()
    cfg.pv = pv
    selected = active(local_generation={'actual': local_design(case, services)})
    result = penb_systems.calculate(thermal, services, cfg,
        local_cold_context=main.RuntimeContext(selected, case, case, 'actual'))

    # Two hours: PV .0875 kWh; burner .025 kWh in each hour. Charge
    # .0625 kWh AC, then discharge .025 at .8 × .5 round-trip efficiency.
    pair_count = 4380
    battery = result['photovoltaic_battery_subsystem']['calculation']
    assert result['hourly'][0]['battery_charge_kwh'] == pytest.approx(.0625)
    assert result['hourly'][1]['battery_discharge_kwh'] == pytest.approx(.025)
    assert result['storage']['initial_battery_kwh'] == pytest.approx(result['storage']['final_battery_kwh'])
    assert result['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(8760 * 1.25)
    assert result['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(0., abs=1e-9)
    assert result['carrier_end_uses_kwh']['onsite_solar']['heating'] == pytest.approx(pair_count * .0875)
    assert battery['annual_battery_loss_by_slot_kwh']['heating'] == pytest.approx(pair_count * .0375)
    assert result['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(8760 * .025)
    assert result['export_credit_kwh'] == 0.

    compiled = dict(actual=case, services=services, pipeline_active_original_services=services,
        pipeline_active_systems=selected.model_dump(mode='json'))
    cases = {'actual': dict(physical_input=case, thermal=thermal, systems=result)}
    _, _, projected = penb_battery_project.upstream_view(cfg, compiled, cases)
    replay = projected['actual']['systems']
    replay_inputs = replay['photovoltaic_accounting']['input']
    assert replay_inputs['epb_electricity_kwh']['heating'] == pytest.approx([.025] * 8760)
    assert replay_inputs['other_carriers_kwh']['gas']['heating'] == pytest.approx([1.25] * 8760)
    assert replay['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(pair_count * .025)
    assert replay['local_cold_source_ports'] is result['local_cold_source_ports']
    rebuilt = penb_battery_book.physical_request(pv.battery_subsystem,
        epb_electricity_kwh=replay_inputs['epb_electricity_kwh'],
        non_epb_electricity_kwh=replay_inputs['non_epb_electricity_kwh'],
        pv_net_production_kwh=replay_inputs['pv_net_production_kwh'],
        other_carriers_kwh=replay_inputs['other_carriers_kwh'])
    assert rebuilt.model_dump(mode='json') == result['photovoltaic_battery_subsystem']['input']['physical']

    reference = main.recalculate_bound(cfg, compiled, cases['actual'], reference=True, purpose='classification')
    assert 'photovoltaic_battery_subsystem' not in reference and 'local_cold_source_ports' not in reference
    assert reference['storage']['totals']['pv_kwh'] == reference['storage']['totals']['battery_charge_kwh'] == 0.


def test_room_setpoint_and_inlet_air_use_distinct_current_source_operands():
    case,services,thermal,cfg=context()
    value=case.model_dump(mode='json')
    for hour in value['zones'][0]['hours']:
        hour['heating_setpoint_c']=30.
        hour['cooling_setpoint_c']=35.
    case=epb_building.Building.model_validate(value)
    thermal['input_sha256']=main.physical_sha(case)
    # Native room air stays22C. The source chimney test is20C with .5pp/K.
    for definition,temperature,fuel in (
            ('air_heater_inlet_air',22.,F(100,79)),
            ('air_heater_room_setpoint',30.,F(4,3))):
        raw=local_design(case,services)
        raw['profile']['loss_factors'].update(air_temperature_definition=definition,
            test_air_temperature_c=20.,temperature_correction_percent_points_per_k=.5)
        selected=active(local_generation={'actual':raw})
        result=penb_systems.calculate(thermal,services,cfg,
            local_cold_context=main.RuntimeContext(selected,case,case,'actual'))
        book=result['local_cold_source_ports']['local_generation']
        assert book['requests'][0]['actual_air_temperature_c']==temperature
        assert book['hourly'][0]['fuel_input_kwh']==pytest.approx(float(fuel))
        assert book['annual']['fuel_input_kwh']==pytest.approx(8760*float(fuel))
        assert book['physical_input_sha256']==main.physical_sha(case)
        assert book['source_profile_sha256']==main.digest(main.AnnualLocalGeneration.model_validate(raw))
        assert book['actual_air_temperature_operand']==(
            'current_physical_hour_heating_setpoint_c' if definition=='air_heater_room_setpoint'
            else 'current_native_hour_air_temperature_c')


def test_explicit_v3_primary_companion_proof_reaches_hourly_ports_and_scope(monkeypatch):
    from backend import penb_local_generation15316 as local
    case,services,thermal,cfg=context()
    raw=local_design(case,services)
    raw['profile']['method']=local.PROFILE_METHOD_TR
    raw['profile']['formula_policy']['modulation_losses']='component_losses_at_current_input_TR_B3'
    selected=active(local_generation={'actual':raw})
    result=penb_systems.calculate(thermal,services,cfg,
        local_cold_context=main.RuntimeContext(selected,case,case,'actual'))
    book=result['local_cold_source_ports']['local_generation'];review=book['source_review']
    assert review['selected_primary_AnnexB_balance_derivation_verified'] is True
    assert review['selected_primary_AnnexB_component_loss_law_used'] is True
    proof=review['selected_primary_AnnexB_proof']
    assert proof['selected_photo_bundle_sha256']==local.TR_ANNEX_B_BUNDLE_SHA256
    assert proof['selected_source_review_sha256']==local.TR_ANNEX_B_REVIEW_SHA256
    assert review['source_provenance']['selected_primary_companion']==proof
    assert all(h['selected_primary_AnnexB_balance_derivation_verified'] is True
        and h['selected_primary_AnnexB_proof_sha256']==main.digest(proof)
        and h['source_provenance_sha256']==main.digest(review['source_provenance']) for h in book['hourly'])
    assert book['hourly'][0]['fuel_input_kwh']==pytest.approx(1.25)
    assert not any(review[k] for k in ('whole_standard_verified','national_reference_verified',
        'official_EN_corrigendum_verified','whole_PENB_accepted','can_issue'))
    # The source-review projection cannot relabel a verified companion as missing.
    monkeypatch.setattr(main,'evaluate',lambda *a,**kw:dict(verified=True,reasons=[],
        source_design_sha256=main.digest(selected),local_generation_source_review=review))
    scope=main.scope_overlay(dict(components=[]),cfg,
        {'pipeline_active_systems':selected.model_dump(mode='json')})
    row=scope['components'][0]
    assert row['selected_primary_AnnexB_balance_derivation_verified'] is True
    assert row['source_review']['selected_primary_AnnexB_proof']==proof
    assert 'verified against the selected readable primary companion AnnexB' in row['reason']
    assert row['status']=='method_evidence_missing'  # broader/case gate stays explicit
    assert scope['active_systems_method_extension']['whole_PENB_accepted'] is False


def test_cold_store_year_uses_current_compressor_and_pump_ports_before_ledger():
    case,services,thermal,cfg=context(cooling=True)
    design = cold_design(case, services)
    design['hourly'][0]['distribution_return_temperature_c'] = 25.
    design['hourly'][0]['external_controls'].update(control_powers_kw=[.04], controls_operation_fraction=.25)
    selected=active(cold_storage={'actual':design})
    result=penb_systems.calculate(thermal,services,cfg,
        local_cold_context=main.RuntimeContext(selected,case,case,'actual'))
    book=result['local_cold_source_ports']['cold_storage'];physical=book['calculation']
    assert physical['hourly'][0]['distribution_return_temperature_c'] == 25.
    assert physical['cyclic_state_closed'] and physical['storage_state_domain_satisfied']
    assert physical['totals']['required_generator_extraction_kwh']==pytest.approx(876.)
    # .1/4 + .1/50*(.2+.1), literal independent source-point and hydraulic numbers.
    expected=8760*float(F(1,40)+F(3,5000))+.01
    assert result['end_uses']['cooling']==pytest.approx(expected)
    assert result['carrier_end_uses_kwh']['electricity']['cooling']==pytest.approx(expected)
    assert book['annual_electricity_by_port_kwh'] == pytest.approx(dict(
        compressor=219., generation_pump=3.504, distribution_pump=1.752, external_controls=.01))
    table = main.systems_table({'cases': {'actual': {'systems': result}}},
        {'services': [{'service': 'cooling'}]})
    row, = table['cold_storage']
    assert row['annual_total_electricity_kwh'] == pytest.approx(expected)
    assert row['annual_electricity_by_port_kwh'] == book['annual_electricity_by_port_kwh']
    assert book['anonymous_EER_or_capacity_substitution'] is False
    breakdown = book['annual_electricity_by_port_kwh']
    breakdown['generation_pump'] += .01
    breakdown['distribution_pump'] -= .01
    assert sum(breakdown.values()) == pytest.approx(expected)
    with pytest.raises(ValueError, match='electricity: generation_pump'):
        main.systems_table({'cases': {'actual': {'systems': result}}},
            {'services': [{'service': 'cooling'}]})


def test_cold_store_and_pv_battery_keep_distinct_stocks_and_replay_cooling_load():
    from backend import penb_battery_project, penb_pv_accounting
    from test_penb_battery_book import spec
    from test_penb_pv15316_integration import BASIS, selected_pv

    case, services, thermal, cfg = context(cooling=True)
    services['pv_irradiation_w_m2'] = [7.18, 0.] * 4380
    design = cold_design(case, services)
    for index, (hour, load) in enumerate(zip(design['hourly'], thermal['hourly'], strict=True)):
        charging = index % 2 == 0
        load['zones']['Z1']['power_w'] = 0. if charging else -100.
        hour.update(charge_allowed=charging, charge_target_cooling_kwh=.1,
                    generator_available_hours=1. if charging else 0.)
        if charging:
            hour['external_controls'].update(control_powers_kw=[.04], controls_operation_fraction=.25)
    thermal['annual_cooling_need_kwh'] = thermal['zones'][0]['annual_cooling_need_kwh'] = 438.
    selected = active(cold_storage={'actual': design})
    cfg.pv = selected_pv()
    cfg.pv.accounting_evidence = penb_pv_accounting.AccountingEvidence(
        method=penb_pv_accounting.METHOD, source_basis=BASIS,
        production_location='on_assessed_building', producer_allocation='only_assessed_building')
    cfg.pv.battery_subsystem = spec()
    result = penb_systems.calculate(thermal, services, cfg,
        local_cold_context=main.RuntimeContext(selected, case, case, 'actual'))

    # .1 kWh of cold is stored in hour one and withdrawn in hour two.
    # Direct AC use is .025 + .0004 + .01 kWh. The AC battery receives .0005
    # and returns .0002 kWh for the distribution pump in the second hour.
    gross = [.0354, .0002] * 4380
    cold = result['local_cold_source_ports']['cold_storage']
    assert cold['electricity_kwh'] == pytest.approx(gross)
    thermal_rows = cold['calculation']['hourly']
    assert thermal_rows[0]['extra_charging_heat_removed_kwh'] == pytest.approx(.1)
    assert thermal_rows[1]['storage_supplied_cooling_kwh'] == pytest.approx(.1)
    assert thermal_rows[1]['required_generator_extraction_kwh'] == 0.
    assert cold['calculation']['cyclic_state_closed']
    assert result['storage']['initial_battery_kwh'] == pytest.approx(result['storage']['final_battery_kwh'])
    assert result['hourly'][0]['battery_charge_kwh'] == pytest.approx(.0005)
    assert result['hourly'][1]['battery_discharge_kwh'] == pytest.approx(.0002)
    assert result['carrier_end_uses_kwh']['electricity']['cooling'] == pytest.approx(0., abs=1e-8)
    assert result['carrier_end_uses_kwh']['onsite_solar']['cooling'] == pytest.approx(.0359 * 4380)
    battery = result['photovoltaic_battery_subsystem']['calculation']
    assert battery['annual_battery_loss_by_slot_kwh']['cooling'] == pytest.approx(.0003 * 4380)

    compiled = dict(actual=case, services=services, pipeline_active_original_services=services,
        pipeline_active_systems=selected.model_dump(mode='json'))
    cases = {'actual': dict(physical_input=case, thermal=thermal, systems=result)}
    _, _, projected = penb_battery_project.upstream_view(cfg, compiled, cases)
    replay = projected['actual']['systems']
    assert replay['photovoltaic_accounting']['input']['epb_electricity_kwh']['cooling'] == pytest.approx(gross)
    assert replay['local_cold_source_ports']['cold_storage'] is cold
    table = main.systems_table({'cases': {'actual': {'systems': result}}},
        {'services': [{'service': 'cooling'}]})
    row, = table['cold_storage']
    assert row['annual_total_electricity_kwh'] == pytest.approx(.0356 * 4380)


def test_partial_hour_generator_and_hydraulic_availability_share_one_physical_budget():
    case,services,_,_=context(cooling=True)
    raw=cold_design(case,services)
    raw['compressor']['rated_capacity_kw']=100.
    raw['generation_circuit'].update(volume_flow_m3_h=.2,heat_transfer_limit_kw=1.)
    for h in raw['hourly']:h['generator_available_hours']=.1
    points=main.compressor_operating_points(main.AnnualColdStorage.model_validate(raw),case)
    assert points[0]['maximum_model_power_kw']==pytest.approx(100.)
    assert points[0]['generation_hydraulic_power_kw']==pytest.approx(1.)
    assert points[0]['bounded_instantaneous_generation_power_kw']==pytest.approx(1.)
    assert points[0]['available_extraction_kwh']==pytest.approx(.1)


def test_cold_storage_rejects_incomplete_clock_before_dispatch(monkeypatch):
    case, services, thermal, _ = context(cooling=True)
    design = cold_design(case, services)
    monkeypatch.setattr(main, 'compressor_operating_points',
        lambda *args: pytest.fail('Invalid room clock reached annual compressor calculation.'))
    with pytest.raises(ValueError, match='exactly 8760 hours'):
        main.calculate_cold_storage(design, case=case, thermal=thermal, services=services,
            needs={design['zone_id']: {'cooling': [.1] * 8759}})


def test_only_unavoidable_useful_auxiliary_excess_enters_the_room_feedback_port():
    case,services,thermal,cfg=context()
    for row in thermal['hourly']:row['zones']['Z1']['power_w']=0.
    thermal['annual_heating_need_kwh']=0.;thermal['zones'][0]['annual_heating_need_kwh']=0.
    raw=local_design(case,services)
    raw['profile'].update(burner_auxiliary_kw=0.,blower_auxiliary_kw=.2,
        useful_auxiliary_heat_fraction=.8)
    selected=active(local_generation={'actual':raw})
    result=penb_systems.calculate(thermal,services,cfg,
        local_cold_context=main.RuntimeContext(selected,case,case,'actual'))
    book=result['local_cold_source_ports']['local_generation']
    assert book['annual']['useful_heat_delivered_kwh']==0.
    assert book['annual']['fuel_input_kwh']==0.
    assert result['recoverable_zone_kwh']['Z1']==pytest.approx([.16]*8760)
    assert result['end_uses']['heating']==pytest.approx(.2*8760)
    assert book['only_additional_excess_enters_room_recovery']


def test_signed_store_room_port_and_stock_loss_use_the_same_native_room_and_couple(monkeypatch):
    case,services,thermal,cfg=context(cooling=True)
    raw=case.model_dump(mode='json')
    for h in raw['zones'][0]['hours']:h['internal_gains_w']=100.
    case=epb_building.Building.model_validate(raw)
    thermal['input_sha256']=main.physical_sha(case)
    design=cold_design(case,services)
    design['product'].update(location='CLG_STO_LOC_CND',heat_loss_w_k=1.)
    design.update(room_recovery_fraction=.5,pump_room_heat_fraction=0.,
        ambient_temperature_source='current_native_room_air_temperature')
    for h in design['hourly']:h['ambient_temperature_c']=None
    selected=active(cold_storage={'actual':design})
    called=[]
    def native_operand_stub(physical,**kwargs):
        called.append(physical.model_copy(deep=True))
        result=deepcopy(thermal);result['input_sha256']=main.physical_sha(physical)
        return result
    monkeypatch.setattr(epb_building,'calculate',native_operand_stub)
    result=main.coupled_systems(case,services,cfg,designs=selected,compiled={'actual':case})
    assert len(called)==2
    row=result['systems']['local_cold_source_ports']['cold_storage']['calculation']['hourly'][0]
    # Target stock.5 of1kWh puts water at10C; actual room22C gives .012kWh to tank.
    assert row['tank_environment_heat_gain_kwh']==pytest.approx(.012)
    assert row['zone_heat_gain_kwh']==pytest.approx(-.006)
    assert called[1].zones[0].hours[744].internal_gains_w==pytest.approx(94.)
    assert called[1].zones[0].hours[744].internal_convective_fraction is None
    assert called[1].zones[0].internal_convective_fraction==.4
    assert result['systems']['local_cold_source_ports']['cold_storage_binding']['current_physical_input_sha256']==main.physical_sha(called[1])
    assert result['maximum_recoverable_iteration_difference_kwh']<1e-6


@pytest.mark.parametrize('base,mix,sink',[(10.,.7,-1.),(1.,.4,-2.)])
def test_signed_store_room_port_rejects_incompatible_mixture_or_native_negative_total(base,mix,sink):
    with pytest.raises(ValueError):main.recovery_fraction(base,mix,sink,.4)


def test_positive_source_room_heat_weights_an_implicit_different_native_base_mixture():
    assert main.recovery_fraction(100.,None,10.,.7)==pytest.approx(float(F(74,110)))
    assert main.recovery_fraction(100.,None,0.,.7) is None


@pytest.mark.parametrize('kind',['CW','ICE','PCM0','PCMg'])
def test_cyclic_stock_solver_composes_all_explicit_state_branches_without_initial_fitting(kind):
    request=cold_request(kind,terminal_condition='report_prescribed_initial_state')
    before=deepcopy(request)
    result,proof=main.solve_cyclic_storage(request)
    assert result['cyclic_state_closed'] and proof['cyclic_state_closed']
    assert result['initial_cooling_stock_kwh']==pytest.approx(result['terminal_cooling_stock_kwh'])
    assert request==before
    if kind.startswith('PCM'):
        assert not result['full_storage_normative_method_accepted']


@pytest.mark.parametrize('mutation',['role','physical','services','clock','availability','capacity','omitted_hour'])
def test_source_context_and_power_hour_fail_closed(mutation):
    case,services,thermal,cfg=context()
    raw=local_design(case,services)
    if mutation=='role':raw['role']='classification'
    elif mutation=='physical':raw['physical_input_sha256']='f'*64
    elif mutation=='services':raw['services_sha256']='e'*64
    elif mutation=='clock':raw['calendar']='DST_actual'
    elif mutation=='availability':raw['available_operation_hours'][0]=1.1
    elif mutation=='capacity':raw['available_operation_hours'][0]=.01
    else:raw['available_operation_hours'].pop()
    with pytest.raises(ValueError):
        selected=active(local_generation={'actual':raw})
        penb_systems.calculate(thermal,services,cfg,
            local_cold_context=main.RuntimeContext(selected,case,case,'actual'))


def test_reference_auxiliary_is_explicit_and_separate_from_neutral_actual_zero():
    _,_,_,cfg=context()
    policy=main.ReferencePolicy.model_validate(reference_policy())
    own=main.reference_configuration(cfg,policy)
    assert cfg.heating.auxiliary_input is None and cfg.heating.auxiliary_active_w==0.
    assert own.heating.auxiliary_input.pump_rated_power_w==20.
    from backend.penb_auxiliary import evaluate
    values,_=evaluate(own.heating.auxiliary_input,[1.,0.],reference=True)
    assert values.tolist()==[.02,0.]
    bad=reference_policy();bad.pop('reference_auxiliary')
    with pytest.raises(ValueError):main.ReferencePolicy.model_validate(bad)


def test_local_source_reference_dispatch_and_replay_use_reference_fan_flow():
    case,services,_,cfg=context()
    services['zones']['Z1'].update(mechanical_ventilation=True,mechanical_flow_m3_h=[60.]*8760,
                                 outdoor_flow_m3_h=[60.]*8760,reference_outdoor_flow_m3_h=[30.]*8760)
    cfg.zones['Z1'].mechanical_ventilation=True
    selected=active(local_generation={'actual':local_design(case,services)})
    compiled=dict(actual=case,services=services,pipeline_active_original_services=services,
                  pipeline_active_systems=selected.model_dump(mode='json'))
    result=main.coupled_systems(case,services,cfg,designs=selected,compiled=compiled,
                                is_reference=True,reference_purpose='classification')
    replay=main.recalculate_bound(cfg,compiled,result,reference=True,purpose='classification')
    assert replay==result['systems']
    assert replay['reference_ventilation_fan_audit']['Z1']['profile_peak_flow_m3_h']==30.
    assert 'local_cold_source_ports' not in replay
    assert services['zones']['Z1']['mechanical_flow_m3_h']==[60.]*8760


def prepared_source_case(tmp_path, monkeypatch):
    """Real saved intake/next-save API fixture; this function runs no PDE."""
    import hashlib,json
    from backend import penb,store,penb_workflow,penb_project_adapter
    from backend.models import Document
    from test_penb_emission_main_pipeline import prepared_api_case
    client,doc,body=prepared_api_case(tmp_path,monkeypatch,enabled=False)
    records=deepcopy(list(penb.input_map(doc).values()));groups={r['key']:r for r in records}
    zone=groups['zones']['value']['calculation']['zones']['z'];zone['cooling_enabled']=True
    heating=groups['heating']['value']['calculation']['heating']
    heating.update(kind='boiler',carrier='gas',performance=1.,distribution_efficiency=1.,
        emission_efficiency=1.,auxiliary_active_w=0.,auxiliary_input=None,recoverable_distribution_fraction=0.)
    groups['cooling']['value'].update(installed=True,
        details='Authored source-owned water cold-storage/controller and EN14511 product; no anonymous seasonal EER.',
        calculation=dict(cooling_eer=2.7,cooling_distribution=.85,cooling_emission=.85))
    # Obtain only the current geometry/services. The one-save preparer below
    # binds the future actual/reference contexts after adding registered facts.
    draft=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=records))
    cfg=penb_workflow.configuration(draft);compiled=penb_project_adapter.compile_project(draft,cfg)
    physical=compiled['actual'];services=compiled['services']
    local=local_design(physical,services);local['zone_id']='z'
    local['profile']['loss_factors']['nominal_fuel_input_kw']=30.
    local['profile']['system_id']=local['system_id']='SYNTHETIC-local-air-heater'
    local['nominal_useful_output_kw']=24.
    cold=cold_design(physical,services);cold['zone_id']='z'
    cold['product'].update(volume_l=1000.,heat_loss_w_k=.2)
    cold['initial_state']['active_mass_kg']=1000.
    cold['compressor'].update(capacity_correction_k=60.,minimum_ambient_c=-40.)
    for row in cold['hourly']:row['charge_target_cooling_kwh']=5.
    reference=reference_policy()
    # Independent source-declared mean control/fan operands, no actual air
    # heater fan -> hydraulic pump conversion and no rated->mean inference.
    reference['reference_auxiliary'].update(pump_rated_power_w=0.,regulation_power_w=5.,other_power_w=10.)
    prepared_source=dict(local_generation={'actual':local},cold_storage={'actual':cold},
        local_cold_reference={'classification':deepcopy(reference),'requirement':deepcopy(reference)})
    source_bytes=json.dumps(dict(kind='SYNTHETIC CONTROLLED SOURCE SPECIFICATION',
        real_building_or_product_attestation=False,operands=prepared_source),sort_keys=True).encode()
    source_sha=hashlib.sha256(source_bytes).hexdigest()
    asset=dict(id='local-cold-authored-original',filename='local-cold-controlled-source.json',kind='document',
        sha256=source_sha,bytes=len(source_bytes),pages=1,preview=False)
    doc.evidence.append(asset)
    source=store.DATA/'evidence'/doc.id/asset['id']/asset['filename'];source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(source_bytes)
    doc.source_data=dict(version=1,facts=[],pages=[dict(asset_id=asset['id'],page=1,status='extracted',
        method='text',note='Controlled fictional source data, not a manufacturer or specialist attestation.',
        fact_ids=[],sha256=source_sha)])
    doc=store.save(doc,expected=doc.revision)
    for group in ('heating','cooling'):
        groups[group]['source_refs']=[dict(asset_id=asset['id'],page=1)]
        groups[group]['source_note']='Controlled authored source specification, original bytes registered; not a real product attestation.'
    groups['heating']['value']['pipeline_systems']=dict(local_generation=prepared_source['local_generation'],
        local_cold_reference=prepared_source['local_cold_reference'])
    groups['cooling']['value']['pipeline_systems']=dict(cold_storage=prepared_source['cold_storage'])
    pending=dict(revision=doc.revision,inputs=records,legal_scope=body['legal_scope'])
    response=client.post('/api/projects/'+doc.id+'/penb/pipeline/prepare-active-inputs',json=pending)
    assert response.status_code==200,response.text[:1800]
    prepared=response.json()
    response=client.post('/api/projects/'+doc.id+'/penb/inputs',json=prepared['configuration'])
    assert response.status_code==200,response.text[:1800]
    doc=Document.model_validate(response.json())
    body=dict(revision=doc.revision,legal_scope=body['legal_scope'])
    return client,doc,body,prepared


def test_source_owned_next_save_preparer_and_preview_bind_both_families_and_references(tmp_path,monkeypatch):
    from backend import epb_building
    def forbidden(*args,**kwargs):pytest.fail('Source intake must not execute an annual M2 solver.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    client,doc,body,prepared=prepared_source_case(tmp_path,monkeypatch)
    response=client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',json=body)
    assert response.status_code==200,response.text[:2000]
    preview=response.json()
    assert preview['ready_to_calculate'],preview['blockers']
    assert {r['subsystem'] for r in prepared['source_design_changes']}=={'local_generation','cold_storage'}
    assert preview['operand_source_binding_verified']
    assert not preview['can_issue']
