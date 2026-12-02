"""Ordered M5 cooling/heating/humidity cuts and one source/water budget."""
from copy import deepcopy
import pytest
from backend import penb_m5_coil_boundary as b8,penb_unit_treatment as unit,penb_humidity_path as air
from test_penb_m5_cooling_boundary import unit_request
from test_penb_unit_treatment import BASIS,steam_source


def request(kind='steam',position='after_humidifier'):
    raw=unit_request()
    raw['cooling_coil']['m5_intermediate_boundary']['scope']=b8.ORDERED_CHAIN
    raw.update(actual_before_coils=dict(temperature_c=30.,humidity_ratio_kg_kg=.005),
        required_minimum_supply_humidity_ratio_kg_kg=.007,
        required_maximum_supply_humidity_ratio_kg_kg=.01,
        heating_coil_position=position)
    if kind=='steam':
        raw.update(humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=1.,energy_carrier='electricity'),steam_generation=steam_source())
    else:
        raw.update(humidifier=dict(kind='adiabatic',source_basis=BASIS,maximum_water_kg_h=1.,design_water_kg_h=1.,
            design_airflow_m3_h=100.,specific_pump_energy_wh_m3=.1,pump_control='SPEED'),
            adiabatic_reheat_service='humidity',adiabatic_reheat_allocation_basis=BASIS)
    return raw


@pytest.mark.parametrize('kind',['steam','adiabatic'])
@pytest.mark.parametrize('position',['before_humidifier','after_humidifier'])
def test_each_real_treatment_cut_closes_heat_water_and_single_generation(kind,position):
    raw=request(kind,position);original=deepcopy(raw);out=unit.calculate(raw)
    mass=1.204*47.;water=mass*.002;latent=water*.680
    assert out['served_cooling_kwh']==pytest.approx(mass*.000279*10.,abs=1e-12)
    assert out['generated_humidifier_water_kg']==pytest.approx(water,abs=1e-12)
    assert out['actual_supply_humidity_ratio_kg_kg']==pytest.approx(.007,abs=1e-14)
    assert out['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-10)
    assert out['served_heating_kwh']==pytest.approx(latent if kind=='adiabatic' else 0.,abs=1e-12)
    assert out['coil_useful_heat_by_service_kwh']['humidity']==pytest.approx(latent if kind=='adiabatic' else 0.,abs=1e-12)
    assert out['steam_electricity_kwh']==pytest.approx(latent if kind=='steam' else 0.,abs=1e-12)
    assert out['humidifier_pump_electricity_kwh']==pytest.approx(.01*water**2.5 if kind=='adiabatic' else 0.,abs=1e-12)
    assert out['condensed_coil_water_kg']==0.
    assert abs(out['air_side_first_law_residual_kwh'])<1e-12
    assert not out['requirements'] and out['final_SUP_existing_physical_saturation_checked']
    chain=out['ordered_M5_treatment_chain'];assert chain['upstream_reheater_actual_heat_used']==(position=='before_humidifier')
    assert chain['stages'].index('heating')<chain['stages'].index('humidification') if position=='before_humidifier' else chain['stages'].index('heating')>chain['stages'].index('humidification')
    assert raw==original


def test_old_declared_scope_still_rejects_new_chain_and_final_phase_is_not_relaxed():
    raw=request();raw['cooling_coil']['m5_intermediate_boundary']['scope']='only_cooling_intermediate_no_humidifier_no_exact_intermediate_phase_claim'
    with pytest.raises(ValueError,match='B8'):unit.calculate(raw)
    raw=unit_request();raw['cooling_coil']['m5_intermediate_boundary']['scope']=b8.ORDERED_CHAIN
    raw.update(heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None)
    with pytest.raises(ValueError,match='konečný přívod'):unit.calculate(raw)


def test_upstream_reheater_carries_approximate_cooling_cut_into_real_humidity_boundary():
    raw=unit_request();raw['cooling_coil']['m5_intermediate_boundary']['scope']=b8.ORDERED_CHAIN
    raw['heating_coil_position']='before_humidifier'
    out=unit.calculate(raw)
    cold=out['cooling_request_details']
    assert cold['humidity_ratio_kg_kg']>air.humidity_ratio(cold['temperature_c'],100.,101325.)
    assert out['served_heating_kwh']>0 and out['m5_coil_intermediate_approximation_applied']
    assert out['actual_supply_temperature_c']==pytest.approx(20.)
    assert abs(out['air_side_first_law_residual_kwh'])<1e-12


@pytest.mark.parametrize('position',['before_humidifier','after_humidifier'])
def test_water_control_preserves_real_heater_capacity_and_reports_unmet_request(position):
    raw=request('adiabatic',position)
    raw['required_minimum_supply_humidity_ratio_kg_kg']=.018
    raw['required_maximum_supply_humidity_ratio_kg_kg']=.02
    raw['heating_coil']['available_useful_capacity_kw']=[.01]*8760
    out=unit.calculate(raw)
    assert 0.<out['generated_humidifier_water_kg']<1.204*47.*(.018-.005)
    assert out['served_heating_kwh']<=.01
    assert out['actual_supply_humidity_ratio_kg_kg']<=air.humidity_ratio(out['actual_supply_temperature_c'],100.,101325.)+1e-12
    assert out['unmet_humidification_water_kg']>0.
    assert 'actual_unit_humidification_target_unmet'in out['requirements']
    assert abs(out['air_side_first_law_residual_kwh'])<1e-12
    cap=out['ordered_M5_treatment_chain']['attainable_water_cap']
    assert cap['actual_heater_capacity_and_final_SUP_limit_preserved']
    assert cap['accepted_water_kg']==out['generated_humidifier_water_kg']


def test_native_year_ordered_B8_reheater_and_adiabatic_unit_reaches_module6(record_property):
    import math
    from backend import epb_building,penb_active_composition as comp,penb_active_coupling as coupled
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_normative import CZ_NREN
    from test_penb_detailed_ahu_main import context
    from test_penb_cooling_generation import interval
    cfg,compiled,active=context(isolated_passive=True)
    cfg.hot_water.enabled=False
    physical=compiled['actual'].model_dump(mode='json')
    for zone in physical['zones']:
        for hour in zone['hours']:hour['temperature_c']=30.
    physical=epb_building.Building.model_validate(physical);compiled['actual']=physical
    raw=active.model_dump(mode='json');profile=raw['ahu']['actual']
    profile.update(physical_input_sha256=comp.physical_sha(physical),outdoor_relative_humidity_percent=[20.]*8760,
        humidity_dispatch_order=['U1'])
    device=profile['devices'][0]
    chosen=request('adiabatic','before_humidifier')
    for key in ('cooling_coil','humidifier','heating_coil_position','adiabatic_reheat_service','adiabatic_reheat_allocation_basis'):
        device[key]=deepcopy(chosen[key])
    device.update(humidity_control='source_selected_critical_room',critical_room_id='Z1',
        dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=BASIS)
    device['documentary_rating']['nominal_cooling_output_kw']=10.
    device['documentary_rating']['nominal_humidifier_input_kw']=1.
    for zone in profile['zones']:
        zone['minimum_zone_rh_percent']=[40. if zone['zone_id']=='Z1' else 0.]*8760
    compressor=interval()['compressor'];compressor.update(maximum_outlet_c=30.,validity_basis=BASIS)
    device['source'].update(cooling_method='EN16798-13-demand-following-air-compressor',cooling_source=compressor)
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    out=coupled.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    book=out['systems'];ahu=out['current_ahu_result'];rows=ahu['detailed_device_records']['U1'];ports=book['active_systems_source_ports']
    assert len(rows)==8760 and ahu['all_requested_states_met'],ahu['requirements']
    heat=latent=pump=0.
    for k,row in enumerate(rows):
        assert row['ordered_M5_treatment_chain']['stages']==['cooling','heating','humidification','fan']
        assert abs(row['air_side_first_law_residual_kwh'])<1e-11
        assert row['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-8)
        assert row['actual_supply_humidity_ratio_kg_kg']<=air.humidity_ratio(20.,100.,101325.)+1e-12
        own_water=row['generated_humidifier_water_kg'];latent+=own_water*.680
        expected_pump=.01*own_water**2.5
        assert row['humidifier_pump_electricity_kwh']==pytest.approx(expected_pump,abs=1e-12)
        pump+=expected_pump
        heat+=math.fsum(row['coil_useful_heat_by_service_kwh'].values())
        assert row['steam_electricity_kwh']==0.
    assert latent>0 and sum(row['served_cooling_kwh'] for row in rows)>0
    room_heat=math.fsum(z['power_w']/1000 for row in out['thermal']['hourly'] for z in row['zones'].values() if z['power_w']>0.)
    gas=(room_heat+heat)/.95
    fans=(47.+48.)*800./3600000*8760
    electricity=fans+pump+ports['coil_cooling_electricity_kwh']
    assert ports['humidity_electricity_kwh']==pytest.approx(pump,abs=1e-7)
    assert ports['heating_coil_generator_need_kwh']+ports['humidity_coil_generator_need_kwh']==pytest.approx(heat,abs=1e-7)
    assert book['carriers']['gas']==pytest.approx(gas,abs=1e-6)
    assert book['carriers']['electricity']==pytest.approx(electricity,abs=1e-6)
    assert book['annual_delivered_kwh']==pytest.approx(gas+electricity,abs=1e-6)
    assert book['annual_nonrenewable_primary_kwh']==pytest.approx(gas*CZ_NREN['gas']+electricity*CZ_NREN['electricity'],abs=1e-6)
    record_property('hours_checked',len(rows));record_property('adiabatic_reheat_kwh',latent)
    record_property('gas_kwh',gas);record_property('electricity_kwh',electricity)
