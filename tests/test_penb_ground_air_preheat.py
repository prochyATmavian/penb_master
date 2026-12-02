"""Actual AnnexC ground-air source; authored analytical component/native cases."""
import math
from copy import deepcopy
import pytest
from backend import penb_ground_air_preheat as ground,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def spec(**updates):
    r=dict(method=ground.METHOD,source_basis=BASIS,soil_conductivity_w_mk=1.5,soil_density_kg_m3=1400.,soil_capacity_j_kgk=1400.,burial_depth_m=0.,soil_basis=BASIS,
        pipe_inner_diameter_m=.2,pipe_outer_diameter_m=.22,pipe_length_m=10.,identical_parallel_pipes=1,geometry_basis=BASIS,
        phase_method='source_declared_minimum_month_time',minimum_month_time_h=350.,phase_basis=BASIS,
        heat_transmittance_method='documented_inner_area_U_W_m2K',documented_inner_area_U_w_m2k=.2,transmittance_basis=BASIS,
        mean_air_temperature_method='outside_air_temperature_C6_allowed_simplification',ground_preheat_control='NO_CTRL',control_basis=BASIS,
        bypass_state_interpretation='source_declared_full_flow_C1_performance_then_explicit_dry_mass_bypass_mixing',bypass_state_basis=BASIS,
        maximum_outlet_relative_humidity_percent=100.,humidity_limit_basis=BASIS,atmospheric_pressure_pa=101325,atmospheric_pressure_basis=BASIS,
        exchanger_pressure_accounting='already_in_source_owned_whole_system_fan_pressure_or_SFP_not_second_electricity',pressure_accounting_basis=BASIS)
    r.update(updates);return r


def constant_stats(temperature=10.):
    return dict(annual_outdoor_mean_c=temperature,maximum_monthly_outdoor_mean_c=temperature,soil_depth_damping_xi=0.,phase_radians=math.pi)


def single(value=None,**updates):
    s=ground.Source.model_validate(value or spec());args=dict(k=0,outdoor_c=0.,outdoor_x=.002,actual_whole_unit_flow_m3_h=100.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_temperature_c=20.)
    args.update(updates);return ground.hour(s,constant_stats(),**args)


def test_C1_C6_and_W_to_kW_conversion_match_independent_air_capacity():
    r=single();area=math.pi*.2*10;capacity=100*1.204*.000279
    expected=10*(1-math.exp(-(.2*area/1000)/capacity))
    assert r['selected_upstream_temperature_c']==pytest.approx(expected,abs=1e-13)
    assert r['signed_sensible_ground_heat_kwh']==pytest.approx(capacity*expected,abs=1e-14)
    velocity=100/3600/(math.pi*.2**2/4)
    assert r['inside_convection_w_m2k']==pytest.approx(4.13*velocity**.75/.2**.25)
    assert r['actual_condensate_drain_kg_h']==0.


def test_printed_C5_is_explicit_and_not_silently_replaced_with_the_dimensional_formula():
    d=spec();d.pop('documented_inner_area_U_w_m2k');d.update(heat_transmittance_method='printed_C5_numeric_expression_dimensional_review_required',pipe_conductivity_w_mk=.4)
    r=single(d);hi=r['inside_convection_w_m2k'];expected=1/(math.log(.22/.2)/(2*math.pi*.4)+1/hi)
    assert r['inner_area_U_w_m2k']==pytest.approx(expected,abs=1e-13)
    dimensional=1/(.2/(2*.4)*math.log(.22/.2)+1/hi)
    assert abs(dimensional-expected)>.01
    assert r['pipe_C5_dimensional_interpretation_review_required']


def test_C2_C3_C4_use_depth_phase_and_actual_climate_year_not_a_fixed_soil_temperature():
    physical,p,s=source();d=spec(burial_depth_m=2.)
    for z in physical.zones:
        for h in z.hours:
            if h.month==1:h.temperature_c=-10.
            elif h.month==7:h.temperature_c=30.
    source_=ground.Source.model_validate(d);stats=ground.climate(source_,physical.zones[0].hours[744:])
    xi=2*math.sqrt(math.pi*1400*1400/(1.5*8760*3600));phase=math.pi*(2*350/8760+1)
    assert stats['annual_outdoor_mean_c']==10. and stats['maximum_monthly_outdoor_mean_c']==30.
    assert stats['soil_depth_damping_xi']==pytest.approx(xi)
    r=ground.hour(source_,stats,k=0,outdoor_c=-10.,outdoor_x=.001,actual_whole_unit_flow_m3_h=100.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_temperature_c=20.)
    assert r['ground_temperature_c']==pytest.approx(10+20*math.exp(-xi)*math.cos(-xi-phase),abs=1e-13)


def test_default_C1_phase_requires_a_unique_supported_minimum_month():
    physical,p,s=source();d=spec();d.pop('minimum_month_time_h');d['phase_method']='unique_minimum_month_C1_default_table';d=ground.Source.model_validate(d)
    with pytest.raises(ValueError,match='Nejednoznačné'):ground.climate(d,physical.zones[0].hours[744:])
    for h in physical.zones[0].hours:
        if h.month==1:h.temperature_c=-10.
    assert ground.climate(d,physical.zones[0].hours[744:])['minimum_month_time_h']==350.


def test_C7_to_C10_condensate_is_removed_water_and_not_an_ideal_steam_need():
    r=single(spec(documented_inner_area_U_w_m2k=100.),outdoor_c=30.,outdoor_x=.02)
    t=r['full_exchanger_temperature_c'];sat=611.2*math.exp(17.62*t/(243.12+t));x=.622*sat/(101325-sat)
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-14)
    assert r['actual_condensate_drain_kg_h']==pytest.approx(100*1.204*(.02-x),abs=1e-13)
    assert r['actual_condensate_drain_kg_h']>1.
    assert r['signed_sensible_ground_heat_kwh']<0.


def test_bypass_has_explicit_dry_mass_heat_and_water_mixing():
    a=single(spec(documented_inner_area_U_w_m2k=100.),outdoor_c=30.,outdoor_x=.02)
    b=single(spec(documented_inner_area_U_w_m2k=100.,ground_preheat_control='BYPASS'),outdoor_c=30.,outdoor_x=.02,required_upstream_temperature_c=25.)
    fraction=(25-30)/(a['full_exchanger_temperature_c']-30)
    assert b['selected_upstream_temperature_c']==25.
    assert b['actual_condensate_drain_kg_h']==pytest.approx(a['actual_condensate_drain_kg_h']*fraction,abs=1e-13)
    assert b['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(.02+fraction*(a['selected_upstream_humidity_ratio_kg_kg']-.02),abs=1e-14)
    assert b['signed_sensible_ground_heat_kwh']==pytest.approx(100*1.204*.000279*(-5),abs=1e-14)


def test_zero_flow_carries_neither_sensible_heat_nor_condensate():
    r=single(actual_whole_unit_flow_m3_h=0.)
    assert r['signed_sensible_ground_heat_kwh']==r['actual_condensate_drain_kg_h']==0.
    assert r['selected_upstream_temperature_c']==0. and r['selected_upstream_humidity_ratio_kg_kg']==.002


def apply(raw):
    d=raw['devices'][0];d['ground_air_preheater']=spec()
    d['unit_air_boundary']='all_outdoor_no_AHU_internal_leakage_recirculation_or_recovery_with_source_owned_ground_preheater'
    return raw


@pytest.mark.parametrize('fault',['missing_source','contradictory_boundary','two_U_methods','bad_geometry','missing_phase'])
def test_no_implicit_ground_installation_geometry_U_or_phase(fault):
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0];g=d['ground_air_preheater']
    if fault=='missing_source':d.pop('ground_air_preheater')
    elif fault=='contradictory_boundary':d['unit_air_boundary']='all_outdoor_no_AHU_internal_leakage_recirculation_recovery_or_ground_preheater'
    elif fault=='two_U_methods':g['pipe_conductivity_w_mk']=.4
    elif fault=='bad_geometry':g['pipe_outer_diameter_m']=.1
    elif fault=='missing_phase':g.pop('minimum_month_time_h')
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_current_wet_source_hour_closes_actual_room_water_with_separate_ground_drain():
    physical,p,s=source()
    for z in physical.zones:z.hours[744].temperature_c=30.
    raw=apply(p.model_dump(mode='json'));raw['devices'][0]['ground_air_preheater']['documented_inner_area_U_w_m2k']=100.
    raw['outdoor_relative_humidity_percent'][0]=80.
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];g=u['ground_air_preheater']
    assert g['actual_condensate_drain_kg_h']>.5
    assert r['water']['actual_ground_condensate_drain_kg_h']==g['actual_condensate_drain_kg_h']
    assert abs(r['water']['actual_source_treatment_water_kg_h'])<1e-12
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert u['served_heating_kwh']==pytest.approx(1.204*47*.000279*(20-g['selected_upstream_temperature_c']),abs=1e-13)
    assert not u['requirements']


def test_normative_unit_loss_uses_current_post_ground_state_before_coils():
    from test_penb_ahu_generation_loss import spec as loss_spec
    physical,p,s=source()
    for z in physical.zones:z.hours[744].temperature_c=30.
    raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['ground_air_preheater']['documented_inner_area_U_w_m2k']=100.;d['normative_generation_loss']=loss_spec()
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1']
    assert u['normative_generation_loss']['supply_before_treatment_temperature_c']==u['ground_air_preheater']['selected_upstream_temperature_c']
    assert u['normative_generation_loss']['supply_before_treatment_temperature_c']<15.
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_None_keeps_the_complete_before26_source_hour():
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before26-penb_detailed_ahu_core.py'
    spec_=importlib.util.spec_from_file_location('backend._before26_core',path);old=importlib.util.module_from_spec(spec_);spec_.loader.exec_module(old)
    physical,p,s=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


@pytest.fixture(scope='module')
def executed():
    from backend.penb_active_composition import physical_sha
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:
            if h.month==1:h.temperature_c=-10.
            elif h.month==7:h.temperature_c=30.
    compiled['actual']=physical;raw=active.model_dump(mode='json');raw['ahu']['actual']=apply(raw['ahu']['actual']);raw['ahu']['actual']['physical_input_sha256']=physical_sha(physical)
    raw['ahu']['actual']['devices'][0]['supply_target_temperature_c']=[30. if h.month==7 else 20. for h in physical.zones[0].hours[744:]]
    active=type(active).model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual9504_ground_source_changes_the_same_coil_and_carrier_year_without_duplicate_M2_heat(executed):
    cfg,compiled,active,r=executed
    factor=1-math.exp(-(.2*math.pi*.2*10/1000)/(1.204*47*.000279));phase=math.pi*(2*350/8760+1)
    expected=0.;net=0.
    for k,h in enumerate(compiled['actual'].zones[0].hours[744:]):
        tg=10+20*math.cos(2*math.pi*k/8760-phase);t=h.temperature_c+factor*(tg-h.temperature_c)
        expected+=1.204*47*.000279*max((30. if h.month==7 else 20.)-t,0.);net+=1.204*47*.000279*(t-h.temperature_c)
    source_=r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']
    assert source_==pytest.approx(expected,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+expected)/.95,abs=2e-6)
    rows=r['current_ahu_result']['detailed_device_records']['U1']
    assert sum(h['ground_air_preheater']['signed_sensible_ground_heat_kwh']for h in rows)==pytest.approx(net,abs=1e-8)
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-11
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof


def test_G_and_fresh_no_gain_use_the_same_ground_source_and_climate(executed):
    from backend import penb_active_reporting as reporting
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed
    t=reporting.systems_table(dict(cases={'actual':r}),closed());g=t['active_AHU'][0]['ground_air_preheater']
    assert g['method']==ground.METHOD and g['ground_heat_not_added_again_to_M2_or_M3']
    assert g['fan_pressure_already_owned_no_second_electricity']
    assert not g['C5_dimensional_interpretation_review_required']
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)


def test_heating_only_unit_retains_an_impossible_summer_supply_target_requirement():
    physical,p,s=source()
    for z in physical.zones:z.hours[744].temperature_c=30.
    p=models.AnnualDetailedAHU.model_validate(apply(p.model_dump(mode='json')))
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert r['units']['U1']['numeric_supply_temperature_c']>20.
    assert 'actual_unit_supply_temperature_target_unmet'in r['units']['U1']['requirements']
    assert r['units']['U1']['served_cooling_kwh']==0.


def test_actual_preheater_cannot_silently_overwrite_independent_Czech_reference():
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));raw['role']='classification'
    with pytest.raises(ValueError,match='referenční volbu'):models.AnnualDetailedAHU.model_validate(raw)


def test_source_schema_exposes_preheater_and_both_U_source_choices():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        response=client.get('/api/penb/pipeline/schema')
        assert response.status_code==200
        assert ground.METHOD in response.text and 'ground_air_preheater'in response.text
        assert 'printed_C5_numeric_expression_dimensional_review_required'in response.text
        assert 'documented_inner_area_U_W_m2K'in response.text


def test_PDF_keeps_ground_heat_and_condensate_separate_and_exposes_unverified_C5():
    from backend.penb_assessment_pdf import active_ahu_ground_preheat_note
    row=dict(physical_device_id='U1',ground_air_preheater=dict(method=ground.METHOD,ground_heat_not_added_again_to_M2_or_M3=True,
        fan_pressure_already_owned_no_second_electricity=True,C5_dimensional_interpretation_review_required=True,
        annual=dict(signed_sensible_ground_heat_kwh=20.,preheating_sensible_kwh=120.,precooling_sensible_kwh=100.,actual_condensate_drain_kg_h=12.)))
    text=active_ahu_ground_preheat_note(row)
    assert '0,120'in text and '0,100'in text and '12,000'in text and 'normové ověření'in text
    row['ground_air_preheater']['annual']['signed_sensible_ground_heat_kwh']=120.
    with pytest.raises(ValueError):active_ahu_ground_preheat_note(row)
    assert active_ahu_ground_preheat_note({})is None
