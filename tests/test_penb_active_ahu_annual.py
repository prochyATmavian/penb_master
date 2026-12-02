"""Independent active-coil and real9504/8760 source-bound annual witnesses."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib,json
import math
from pathlib import Path
import pytest
from backend import epb_building,penb_active_ahu_annual as a
from backend import penb_active_ahu_models as port

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28/ahu'


def basis(label):
    return dict(title='Independent fictional active-AHU input '+label,edition='2026-10-28',
        locator='Authored analytical source '+label+'; not a real property or vendor approval',sha256=hashlib.sha256(label.encode()).hexdigest())


def coil(**change):
    d=dict(source_basis=basis('coil'),fluid_boundary_basis=basis('fluid'),constants_basis=basis('B8-explicit-selected-values'),
        bypass_factor=.1,temperature_efficiency=.8,saturation_c1=11.9083,saturation_c2=4110.34,saturation_c3=235.,
        minimum_fluid_inlet_c=[7.]*8760,available_useful_capacity_kw=[10.]*8760,
        controller='modulate_fluid_temperature_to_required_exchange_with_documented_cold_limit')
    d.update(change);return a.CoolingCoil.model_validate(d)


def native():
    months=[12]*744+[m for m,n in enumerate([744,672,744,720,744,720,744,744,720,744,720,744],1) for _ in range(n)]
    hours=[dict(month=m,hour_ending=i%24+1,temperature_c=10.,irradiation_w_m2={'none':0.},
        heating_setpoint_c=20.,cooling_setpoint_c=26.,airflow_m3_h=110.,internal_gains_w=0.,
        heating_enabled=True,cooling_enabled=False) for i,m in enumerate(months)]
    surface=dict(id='analytical-adiabatic-face',kind='opaque',boundary='adiabatic',area_m2=10.,
        resistance_m2k_w=1.,capacity_j_m2k=0.,mass_class='D',solar_absorptance=0.,
        window_solar_transmittance=0.,solar_plane='none',hci_w_m2k=2.5,hri_w_m2k=5.13,
        hce_w_m2k=0.,hre_w_m2k=0.,sky_view=0.)
    zone=dict(id='Z1',name='Analytical room',method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass',
        source_basis=basis('zone'),solar_data_policy='nonnegative',floor_area_m2=40.,air_furniture_capacity_j_m2k=10000.,
        air_capacity_wh_m3k=.34,internal_convective_fraction=1.,solar_convective_fraction=1.,heating_convective_fraction=1.,
        cooling_convective_fraction=1.,heating_capacity_w=10000.,cooling_capacity_w=0.,thermal_bridges_w_k=0.,
        sky_temperature_difference_k=0.,initial_temperature_c=20.,warmup_hours=744,surfaces=[surface],hours=hours)
    case=epb_building.Building.model_validate(dict(name='Analytical source-bound active AHU year',
        method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',source_basis=basis('building'),
        zones=[zone],partition_coupling='uncoupled_iso52016'))
    services=dict(zones={'Z1':dict(volume_m3=100.,residential=False,mechanical_ventilation=True,mechanical_flow_m3_h=[100.]*8760,
        outdoor_flow_m3_h=[100.]*8760,fan_count=2,fan_sfp_ws_m3=800.)})
    return case,services


def profile(case,services,**zone_changes):
    z=dict(zone_id='Z1',source_basis=basis('AHU'),control_basis=basis('supply-targets'),
        flow_scope='single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',air_volume_m3=100.,site_altitude_m=0.,
        initial_humidity_ratio_kg_kg=.004,initialization_basis=basis('initial-condition'),
        minimum_zone_rh_percent=[0.]*8760,maximum_zone_rh_percent=[100.]*8760,
        internal_water_kg_h=[0.]*8760,internal_water_basis=basis('no-internal-water'),
        unrecovered_flow_m3_h=[10.]*8760,unrecovered_flow_basis=basis('explicit-infiltration-stream'),
        supply_target_temperature_c=[20.]*8760,sensible_recovery_efficiency=.5,moisture_recovery_efficiency=0.,
        reference_annual_heating_recovery_efficiency=None,reference_annual_moisture_recovery_efficiency=None,
        reference_recovery_parameter_basis=None,reference_hourly_recovery_method_basis=None,
        recovery_operation_fraction=[1.]*8760,recovery_basis=basis('separate-H-and-moisture-recovery'),cooling_coil=None,
        heating_coil=dict(source_basis=basis('heater'),fluid_boundary_basis=basis('heating-fluid'),temperature_efficiency=.8,
            maximum_fluid_inlet_c=[40.]*8760,available_useful_capacity_kw=[10.]*8760,
            controller='modulate_useful_heat_to_supply_target_with_documented_hot_limit'),humidifier=None,steam_generation=None,
        heating_coil_position='after_humidifier',heating_coil_position_basis=basis('actual-heater-after-humidity-stage'),
        adiabatic_reheat_service=None,adiabatic_reheat_allocation_basis=None,
        dehumidification_reheat_service=None,dehumidification_reheat_allocation_basis=None,
        supply_fan_temperature_rise_k=[0.]*8760,fan_heat_basis=basis('source-documented-fan-heat-exclusion'),
        fan_heat_method='source_documented_zero_outside_air',fan_heat_fraction_to_supply=None,fan_heat_fraction_basis=None,
        fan_energy_accounting='existing_ventilation_ledger_once',auxiliary_electricity_kwh=[.001]*8760,
        auxiliary_accounting='additional_ventilation_electricity',auxiliary_basis=basis('separate-control-electricity'),
        additional_room_convective_gain_w=[0.]*8760,room_heat_basis=basis('AHU-outside-zone-no-direct-room-transfer'))
    z.update(zone_changes)
    return a.AnnualAHU.model_validate(dict(method=a.METHOD,system_id='AHU1',source_basis=basis('annual-system'),role='actual',
        physical_input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),services_sha256=a.digest(services),
        period_id='2001-fictional-standard-year',calendar='hourly_nonleap_local_standard_time_no_DST',clock_basis=basis('calendar'),
        warmup='repeat_final_744_hours_of_same_year',outdoor_relative_humidity_percent=[50.]*8760,
        humidity_climate_basis=basis('source-RH-calendar'),zones=[z]))


@pytest.fixture(scope='module')
def chain():
    case,services=native();thermal=epb_building.calculate(case,include_hourly=True);p=profile(case,services)
    result=a.calculate(p,case=case,thermal=thermal,services=services,role='actual')
    return p,case,thermal,services,result


def test_primary_hand_witness_preexists_and_eq81_is_not_latent_only():
    target=json.loads((OUT/'independent-targets-before-implementation.json').read_text())
    assert target['authored_before_implementation']
    r=a.cooling_purpose_requirements(flow_m3_h=100.,density_kg_m3=1.204,before_c=30.,ahu_target_c=18.,request_c=12.,
        before_x=.012,uncontrolled_dx=.001,request_x=.007)
    assert r['total_coil_kwh']==pytest.approx(float(F('1.0140088')),abs=1e-14)
    assert r['dehumidification_kwh']==pytest.approx(float(F('.5290376')),abs=1e-14)
    assert r['cooling_kwh']==pytest.approx(float(F('.4849712')),abs=1e-14)
    assert r['dehumidification_kwh']!=pytest.approx(float(F('.40936')))


@pytest.mark.parametrize('reqT,ahuT',[(35.,18.),(12.,-10.)])
def test_nonphysical_eq81_split_is_not_silently_clamped(reqT,ahuT):
    with pytest.raises(ValueError):a.cooling_purpose_requirements(flow_m3_h=100.,density_kg_m3=1.204,
        before_c=30.,ahu_target_c=ahuT,request_c=reqT,before_x=.012,uncontrolled_dx=.001,request_x=.007)


def test_dry_predictive_coil_matches_hand_capacity_and_never_substitutes_room_need():
    r=a.cooling_hour(coil(),index=0,flow_m3_h=100.,density_kg_m3=1.204,before_c=30.,before_x=.002,
        ahu_target_c=20.,maximum_supply_x=.01)
    assert r['temperature_c']==pytest.approx(20.,abs=1e-12)
    assert r['humidity_ratio_kg_kg']==.002
    assert r['total_coil_kwh']==pytest.approx(float(F('.335916')),abs=1e-12)
    assert r['cooling_kwh']==pytest.approx(r['total_coil_kwh'])
    assert r['dehumidification_kwh']==0.
    assert r['unmet_cooling_kwh']<1e-10
    assert r['purpose_allocation_accepted']


def test_real_capacity_limit_changes_achieved_state_and_exposes_unmet_request():
    r=a.cooling_hour(coil(available_useful_capacity_kw=[.1]*8760),index=0,flow_m3_h=100.,density_kg_m3=1.204,
        before_c=30.,before_x=.002,ahu_target_c=20.,maximum_supply_x=.01)
    assert r['total_coil_kwh']==pytest.approx(.1,abs=1e-12)
    assert r['temperature_c']==pytest.approx(30.-.1/.0335916,abs=1e-12)
    assert r['unmet_cooling_kwh']==pytest.approx(.235916,abs=1e-12)
    assert not r['purpose_allocation_accepted']


def test_actual_native_year_and_hand_thermal_energy_are_separate_from_carrier_input(chain):
    p,case,thermal,services,r=chain;z=r['zones']['Z1'];h=z['hourly'];bound=r['bound_supply_by_zone']['Z1']
    assert len(h)==8760 and z['moisture_steps']==9504
    assert [row['hour_of_year'] for row in h]==list(range(1,8761))
    assert z['warmup_hours']==744 and not z['unmet_hours'] and not r['requirements']
    assert max(abs(row['supply_temperature_c']-20.) for row in h)<1e-12
    expected=float(F('1.204')*F(100)*F('.000279')*F(5)*F(8760))
    assert z['annual']['served_heating_kwh']==pytest.approx(expected,abs=1e-6)
    assert z['annual']['coil_useful_heat_by_service_kwh']['heating']==pytest.approx(expected,abs=1e-6)
    assert z['annual']['auxiliary_ventilation_electricity_kwh']==pytest.approx(8.76,abs=1e-12)
    assert z['annual']['steam_electricity_kwh']==0.
    assert z['annual']['maximum_water_balance_residual_kg']<1e-12
    assert not r['heating_cooling_carrier_energy_calculated'] and not r['full_PENB_accepted']
    assert not r['can_issue']
    assert bound.eligible_flow_m3_h==services['zones']['Z1']['mechanical_flow_m3_h']
    assert bound.unrecovered_flow_m3_h==p.zones[0].unrecovered_flow_m3_h
    assert bound.unrecovered_flow_m3_h!=services['zones']['Z1']['outdoor_flow_m3_h']
    assert r['source_profile_sha256']==a.digest(p.model_dump(mode='json'))


def test_active_port_is_signed_ventilation_forcing_not_a_recoverable_room_gain(chain):
    _,case,_,_,r=chain;z=case.zones[0].model_copy(deep=True);z.active_ahu_supply=r['bound_supply_by_zone']['Z1']
    port.validate_zone(z)
    assert port.forcing(z,z.hours[744],744)==pytest.approx(340.)
    z.active_ahu_supply.supply_temperature_c[0]=5.
    assert port.forcing(z,z.hours[744],744)==pytest.approx(-170.)
    z.active_ahu_supply.additional_room_convective_gain_w[0]=-50.
    assert port.forcing(z,z.hours[744],744)==pytest.approx(-220.)


@pytest.mark.parametrize('change',['role','profile_hash','thermal_hash','engine','implementation','services','rows','moisture_volume','clock','warmup','thermal_bool'])
def test_stale_foreign_and_incomplete_boundary_is_never_accepted(chain,change):
    p,case,thermal,services,_=chain;p=p.model_copy(deep=True);case=case.model_copy(deep=True);thermal=deepcopy(thermal);services=deepcopy(services)
    if change=='role':p.role='classification'
    elif change=='profile_hash':p.physical_input_sha256='a'*64
    elif change=='thermal_hash':thermal['input_sha256']='b'*64
    elif change=='engine':thermal['engine']='stale'
    elif change=='implementation':thermal['implementation_sha256']='c'*64
    elif change=='services':services['zones']['Z1']['mechanical_flow_m3_h'][0]+=1.
    elif change=='rows':thermal['hourly'].pop()
    elif change=='moisture_volume':p.zones[0].air_volume_m3=99.
    elif change in ('clock','warmup'):
        if change=='clock':case.zones[0].hours[744].hour_ending=2
        else:case.zones[0].hours[0].temperature_c+=1.
        p.physical_input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest();thermal['input_sha256']=p.physical_input_sha256
    else:thermal['hourly'][0]['zones']['Z1']['air_temperature_c']=True
    with pytest.raises(ValueError):a.calculate(p,case=case,thermal=thermal,services=services,role='actual')


@pytest.mark.parametrize('change',['RH_bool','missing_hour','duplicate_zone','fan_without_book','RH_range','old_ref_moisture','steam_missing_energy'])
def test_explicit_schema_and_energy_boundaries_reject_missing_or_fabricated_inputs(chain,change):
    p,case,thermal,services,_=chain;raw=p.model_dump(mode='python')
    if change=='RH_bool':raw['outdoor_relative_humidity_percent'][0]=True
    elif change=='missing_hour':raw['zones'][0]['supply_target_temperature_c'].pop()
    elif change=='duplicate_zone':raw['zones'].append(deepcopy(raw['zones'][0]))
    elif change=='fan_without_book':raw['zones'][0]['supply_fan_temperature_rise_k'][0]=1.
    elif change=='RH_range':raw['zones'][0]['minimum_zone_rh_percent'][0]=101.
    elif change=='old_ref_moisture':raw['role']='classification'
    else:raw['zones'][0]['humidifier']=dict(kind='steam',source_basis=basis('steam'),maximum_water_kg_h=1.,energy_carrier='electricity')
    with pytest.raises(ValueError):
        a.calculate(raw,case=case,thermal=thermal,services=services,role='actual')


def test_fan_heat_requires_the_same_electric_book_and_is_not_extra_electricity(chain):
    p,case,thermal,services,_=chain;p=p.model_copy(deep=True);z=p.zones[0]
    z.fan_heat_method='existing_fan_book_sensible_fraction';z.fan_heat_fraction_to_supply=.5;z.fan_heat_fraction_basis=a.Basis.model_validate(basis('motor-placement'))
    electricity=.02;rise=electricity*.5/(1.204*100*.000279);z.supply_fan_temperature_rise_k=[rise]*8760
    with pytest.raises(ValueError,match='fan'):a.calculate(p,case=case,thermal=thermal,services=services,role='actual')
    book={'Z1':[electricity]*8760}
    result=a.calculate(p,case=case,thermal=thermal,services=services,role='actual',fan_electricity_by_zone_kwh=book)
    h=result['zones']['Z1']['hourly'][0]
    assert h['supply_temperature_c']==pytest.approx(20.,abs=1e-12)
    assert h['served_heating_kwh']==pytest.approx(.167958-.01,abs=1e-8)
    assert h['auxiliary_ventilation_electricity_kwh']==.001
    assert result['fan_electricity_owner']=='existing_ventilation_ledger_once'
    book['Z1'][0]=electricity*2
    with pytest.raises(ValueError,match='temperature rise'):a.calculate(p,case=case,thermal=thermal,services=services,role='actual',fan_electricity_by_zone_kwh=book)


def steam_parameters():
    return dict(humidifier=dict(kind='steam',source_basis=basis('electrical-steam'),maximum_water_kg_h=1.,energy_carrier='electricity'),
        steam_generation=dict(source_basis=basis('steam-energy-boundary'),
            performance=dict(method='documented-electric-steam-generation-efficiency',role='actual',technology='electric_electrode_or_resistance_steam',generation_efficiency=.86,source_basis=basis('steam-test-efficiency')),
            energy_method=dict(method='EN16798-Eq82-direct-delivered-steam-input')),
        minimum_zone_rh_percent=[40.]*8760,maximum_zone_rh_percent=[60.]*8760)


def test_annual_steam_uses_EN82_once_and_independent_room_water_balance(chain):
    _,case,thermal,services,_=chain;p=profile(case,services,**steam_parameters())
    r=a.calculate(p,case=case,thermal=thermal,services=services,role='actual');z=r['zones']['Z1']
    # Independent saturation formula, not the production moisture helper.
    def x(t,rh):
        partial=611.2*math.exp(17.62*t/(243.12+t))*rh/100
        return .622*partial/(101325-partial)
    expected_water=1.204*100*(1.1*(x(20,40)-x(10,50)))
    expected_electricity=expected_water*.680*8760
    assert z['annual']['steam_electricity_kwh']==pytest.approx(expected_electricity,abs=1e-7)
    assert z['annual']['steam_electricity_kwh']!=pytest.approx(expected_electricity/.86)
    assert all(h['steam_generation_receipt']['applied_efficiency'] is None for h in z['hourly'])
    assert max(abs(h['actual_zone']['actual_relative_humidity_percent']-40.) for h in z['hourly'])<1e-9
    assert not z['unmet_hours'] and r['all_requested_states_met']
    assert z['annual']['maximum_water_balance_residual_kg']<1e-12


def test_heater_capacity_uses_actual_post_adiabatic_humidifier_inlet():
    c=a.HeatingCoil.model_validate(dict(source_basis=basis('heater-test'),fluid_boundary_basis=basis('physical-inlet'),
        temperature_efficiency=1.,maximum_fluid_inlet_c=[25.]*8760,available_useful_capacity_kw=[10.]*8760,
        controller='modulate_useful_heat_to_supply_target_with_documented_hot_limit'))
    r=a.heating_hour(c,index=0,flow_m3_h=100.,density_kg_m3=1.204,cooled_c=20.,humidity_temperature_drop_k=5.,target_c=25.)
    assert r['actual_air_inlet_temperature_c']==15.
    assert r['served_kwh']==pytest.approx(float(F('.335916')),abs=1e-12)
    assert r['unmet_kwh']==0.
    assert r['fluid_limited_available_kwh']==pytest.approx(float(F('.335916')),abs=1e-12)


def test_steam_capacity_shortfall_is_reported_as_actual_low_humidity_not_ideal_setpoint(chain):
    _,case,thermal,services,_=chain;values=steam_parameters();values['humidifier']['maximum_water_kg_h']=.01
    p=profile(case,services,**values);r=a.calculate(p,case=case,thermal=thermal,services=services,role='actual');z=r['zones']['Z1']
    assert z['annual']['unmet_humidification_water_kg']>0
    assert z['annual']['steam_electricity_kwh']==pytest.approx(.01*.680*8760,abs=1e-7)
    assert all(h['actual_zone']['actual_relative_humidity_percent']<40. for h in z['hourly'])
    assert len(z['unmet_hours'])==8760 and not r['all_requested_states_met']


def test_reference_annual_parameters_are_distinct_from_hourly_nominal_effectiveness(chain):
    _,case,thermal,services,_=chain;values=steam_parameters()
    values.update(sensible_recovery_efficiency=.6,moisture_recovery_efficiency=.2,
        reference_annual_heating_recovery_efficiency=.3,reference_annual_moisture_recovery_efficiency=.2,
        reference_recovery_parameter_basis=basis('reference-annual-law-parameters'),
        reference_hourly_recovery_method_basis=basis('source-declared-hourly-controller-not-self-approved'))
    raw=profile(case,services).model_dump(mode='python');raw['role']='classification';raw['zones'][0].update(values)
    raw['zones'][0]['steam_generation'].update(performance=dict(method='264-2020-Annex1-Table1-electric-steam-reference',
        role='classification_reference',technology='electric_electrode_or_resistance_steam',carrier_selection_basis=basis('reference-electricity')),
        energy_method=dict(method='source-declared-useful-output-to-electricity-input-ratio',
            useful_output_definition='EN16798-produced-steam-vapour-energy',
            input_definition='generator_electricity_including_declared_integrated_auxiliaries',definition_basis=basis('explicit-ratio-definition')))
    p=a.AnnualAHU.model_validate(raw)
    r=a.calculate(p,case=case,thermal=thermal,services=services,role='classification')
    first=r['zones']['Z1']['hourly'][0];receipt=first['steam_generation_receipt']
    assert receipt['applied_efficiency']==.70
    assert first['steam_electricity_kwh']==pytest.approx(receipt['generated_water_kg']*.680/.70)
    assert p.zones[0].sensible_recovery_efficiency!=p.zones[0].reference_annual_heating_recovery_efficiency
    assert 'caller must independently accept' in r['reference_recovery_application']
    assert not r['full_PENB_accepted']


@pytest.fixture(scope='module')
def wet_chain():
    case,services=native()
    for h in case.zones[0].hours:h.temperature_c=30.;h.heating_enabled=False;h.cooling_enabled=True
    case.zones[0].heating_capacity_w=0.;case.zones[0].cooling_capacity_w=10000.;case.zones[0].initial_temperature_c=26.
    case=epb_building.Building.model_validate(case.model_dump(mode='python'))
    thermal=epb_building.calculate(case,include_hourly=True)
    return case,services,thermal


def test_annual_uncontrolled_coil_drying_is_cooling_purpose_not_automatic_humidity(wet_chain):
    case,services,thermal=wet_chain
    p=profile(case,services,supply_target_temperature_c=[18.]*8760,cooling_coil=coil().model_dump(mode='python'))
    r=a.calculate(p,case=case,thermal=thermal,services=services,role='actual');z=r['zones']['Z1']
    assert z['annual']['served_cooling_kwh']>0
    assert z['annual']['coil_cooling_by_service_kwh']['humidity']==pytest.approx(0.,abs=1e-8)
    assert z['annual']['coil_cooling_by_service_kwh']['cooling']==pytest.approx(z['annual']['served_cooling_kwh'])
    assert any(h['cooling_request_details']['uncontrolled_dx']>0 for h in z['hourly'])
    assert not z['unmet_hours'] and r['all_requested_states_met']


def test_annual_controlled_dehumidification_has_actual_wet_coil_and_nonlatent_purpose(wet_chain):
    case,services,thermal=wet_chain
    p=profile(case,services,supply_target_temperature_c=[18.]*8760,maximum_zone_rh_percent=[40.]*8760,
        cooling_coil=coil(minimum_fluid_inlet_c=[4.]*8760).model_dump(mode='python'),
        dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=basis('explicit-external-reheat-humidity-purpose'))
    r=a.calculate(p,case=case,thermal=thermal,services=services,role='actual');z=r['zones']['Z1'];first=z['hourly'][0]
    assert z['annual']['coil_cooling_by_service_kwh']['humidity']>0
    assert first['coil_cooling_by_service_kwh']['humidity']>0
    assert first['served_heating_kwh']>0
    assert first['supply_temperature_c']==pytest.approx(18.,abs=1e-9)
    assert max(abs(h['actual_zone']['actual_relative_humidity_percent']-40.) for h in z['hourly'])<1e-7
    assert not z['unmet_hours'] and r['all_requested_states_met']
    assert z['annual']['maximum_water_balance_residual_kg']<1e-12
    assert z['annual']['coil_useful_heat_by_service_kwh']['humidity']==pytest.approx(z['annual']['served_heating_kwh'])
    assert z['annual']['coil_useful_heat_by_service_kwh']['heating']==pytest.approx(0.,abs=1e-8)
    assert z['annual']['coil_unallocated_reheat_kwh']==0.


def test_controlled_RH_external_reheat_is_not_silently_reclassified_as_space_heating(wet_chain):
    case,services,thermal=wet_chain
    p=profile(case,services,supply_target_temperature_c=[18.]*8760,maximum_zone_rh_percent=[40.]*8760,
        cooling_coil=coil(minimum_fluid_inlet_c=[4.]*8760).model_dump(mode='python'))
    r=a.calculate(p,case=case,thermal=thermal,services=services,role='actual');z=r['zones']['Z1']
    assert z['annual']['coil_unallocated_reheat_kwh']>0
    assert z['annual']['coil_useful_heat_by_service_kwh']['heating']==pytest.approx(0.,abs=1e-8)
    assert r['all_requested_states_met'] and not r['thermal_and_carrier_ports_complete']
    assert 'dehumidification_reheat_end_use_source_required' in z['requirements']


def test_raw_source_origin_stays_stable_outside_effective_native_rebinding(chain):
    p,case,thermal,services,_=chain;origin=a.digest(p.model_dump(mode='json'))
    first=a.calculate(p,case=case,thermal=thermal,services=services,role='actual',source_origin_profile_sha256=origin)
    rebound=case.model_copy(deep=True);rebound.zones[0].active_ahu_supply=first['bound_supply_by_zone']['Z1']
    rebound=epb_building.Building.model_validate(rebound.model_dump(mode='python'))
    fresh_thermal=epb_building.calculate(rebound,include_hourly=True)
    effective=p.model_copy(deep=True);effective.physical_input_sha256=hashlib.sha256(rebound.model_dump_json().encode()).hexdigest()
    second=a.calculate(effective,case=rebound,thermal=fresh_thermal,services=services,role='actual',source_origin_profile_sha256=origin)
    assert first['source_profile_sha256']==second['source_profile_sha256']==origin
    assert first['effective_profile_sha256']!=second['effective_profile_sha256']
    assert second['bound_supply_by_zone']['Z1'].source_profile_sha256==origin
    assert 'effective_profile_sha256' not in second['bound_supply_by_zone']['Z1'].model_dump(mode='json')
    assert max(abs(h['supply_temperature_c']-20.) for h in second['zones']['Z1']['hourly'])<1e-10
    assert first['zones']['Z1']['annual']['served_heating_kwh']==pytest.approx(second['zones']['Z1']['annual']['served_heating_kwh'],abs=1e-6)
    assert fresh_thermal['annual_heating_need_kwh']<thermal['annual_heating_need_kwh']


def test_actual_heater_before_steam_supports_physical_cold_air_without_bypassing_phase_guard(chain):
    _,case,_,services,_=chain;case=case.model_copy(deep=True)
    for h in case.zones[0].hours:h.temperature_c=-5.
    case=epb_building.Building.model_validate(case.model_dump(mode='python'))
    thermal=epb_building.calculate(case,include_hourly=True)
    values=steam_parameters();values.update(sensible_recovery_efficiency=0.,heating_coil_position='before_humidifier',
        heating_coil_position_basis=basis('source-documented-preheater-before-steam'))
    p=profile(case,services,**values)
    r=a.calculate(p,case=case,thermal=thermal,services=services,role='actual')
    assert r['all_requested_states_met']
    assert all(h['supply_temperature_c']==pytest.approx(20.,abs=1e-10) for h in r['zones']['Z1']['hourly'])
    assert max(abs(h['actual_zone']['actual_relative_humidity_percent']-40.) for h in r['zones']['Z1']['hourly'])<1e-8
    assert r['zones']['Z1']['annual']['served_heating_kwh']==pytest.approx(.0335916*25*8760,abs=1e-6)
    after=p.model_copy(deep=True);after.zones[0].heating_coil_position='after_humidifier'
    with pytest.raises(ValueError,match='phase/condensation'):a.calculate(after,case=case,thermal=thermal,services=services,role='actual')


def test_declared_missing_fan_or_intermediate_phase_limits_are_not_bypassed(chain):
    _,case,thermal,services,_=chain;p=profile(case,services)
    p.zones[0].initial_humidity_ratio_kg_kg=.49;p.zones[0].moisture_recovery_efficiency=.8
    with pytest.raises(ValueError,match='recovery outlet is supersaturated'):
        a.calculate(p,case=case,thermal=thermal,services=services,role='actual')
    with pytest.raises(ValueError,match='non-bypassed'):
        coil(temperature_efficiency=.99,bypass_factor=.5)


def test_native_interzone_air_flow_cannot_silently_lose_its_moisture_boundary():
    case,services=native();second=case.zones[0].model_copy(deep=True);second.id='Z2';case.zones.append(second)
    case.partition_coupling='simultaneous_research';case.air_links=[epb_building.AirLink(id='explicit-air',zone_a='Z1',zone_b='Z2',
        flow_m3_h=5.,air_capacity_wh_m3k=.34,source_basis=a.Basis.model_validate(basis('interzone-airflow')))]
    case=epb_building.Building.model_validate(case.model_dump(mode='python'))
    services['zones']['Z2']=deepcopy(services['zones']['Z1']);thermal=epb_building.calculate(case,include_hourly=True)
    p=profile(case,services)
    with pytest.raises(ValueError,match='moisture network'):
        a.calculate(p,case=case,thermal=thermal,services=services,role='actual')


@pytest.mark.parametrize('orphan',['heater','adiabatic'])
def test_orphan_arrangement_or_allocation_is_not_silently_ignored(chain,orphan):
    p,*_=chain;raw=p.model_dump(mode='python')
    if orphan=='heater':raw['zones'][0].update(heating_coil=None,heating_coil_position_basis=None)
    else:raw['zones'][0]['adiabatic_reheat_service']='humidity'
    with pytest.raises(ValueError):a.AnnualAHU.model_validate(raw)
