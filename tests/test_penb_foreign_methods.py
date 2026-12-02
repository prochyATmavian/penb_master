"""Final-edition equation checks and physical contracts, never draft targets."""
import copy,math
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_pipe as pipe,penb_distribution as heating,penb_dhw_distribution as dhw,penb_solar_weather as solar
from backend.app import app
from test_penb_distribution import circuit,BASIS
from test_penb_assessment import service_fixture


def geometry(method='insulated_air'):
    raw=dict(method=method,source_basis=BASIS,pipe_outer_diameter_m=.02)
    if method in ['insulated_air','embedded_insulated']:
        raw.update(insulation_thickness_m=.02,insulation_conductivity_w_mk=.04)
    if method=='embedded_insulated':raw.update(embedding_conductivity_w_mk=1.5,centre_depth_m=.1)
    else:raw['external_coefficient_w_m2k']=8
    if method=='bare_cylindrical':raw.update(pipe_inner_diameter_m=.016,pipe_conductivity_w_mk=50)
    return pipe.Geometry.model_validate(raw)


@pytest.mark.parametrize('method,expected',[
    ('insulated_air',.1986339938932166),('embedded_insulated',.2186973033496558),
    ('bare_cylindrical',.5024754259327817),('bare_approximate',.5026548245743669)])
def test_final_pipe_equations_against_independent_cylindrical_resistance(method,expected):
    r=pipe.calculate(geometry(method))
    assert r['linear_transmittance_w_mk']==pytest.approx(expected,rel=0,abs=1e-14)
    assert r['international_equation_reviewed'] and not r['can_issue']


def test_pipe_geometry_propagates_into_actual_circuit_and_equivalent_length():
    raw=circuit().model_dump(mode='json');p=raw['pipes'][0]
    p.update(geometry=geometry().model_dump(mode='json'),linear_transmittance_w_mk=None,equivalent_length_m=2)
    c=heating.Circuit.model_validate(raw)
    r=heating.calculate(heating.Hour(circuit=c,emitter_input_kwh=1,zone_air_c={'z':20}))
    assert r['pipe_loss_kwh']==pytest.approx(.1986339938932166*12*20/1000)
    assert r['pipes'][0]['geometry_calculation']['international_equation_reviewed']
    raw['pipes'][0]['linear_transmittance_w_mk']=.2
    with pytest.raises(ValueError,match='odporuje'):heating.Circuit.model_validate(raw)


@pytest.mark.parametrize('change',[dict(pipe_inner_diameter_m=.02),dict(external_coefficient_w_m2k=None),dict(pipe_conductivity_w_mk=50)])
def test_pipe_does_not_ignore_unknown_or_contradictory_geometry(change):
    raw=geometry().model_dump(mode='json');raw.update(change)
    with pytest.raises(ValueError):pipe.Geometry.model_validate(raw)


def test_actual_pump_curve_replaces_estimates_and_preserves_energy_at_intermediate_flow():
    raw=circuit().model_dump(mode='json');p=raw['pump']
    p.update(control_c1=1,control_c2=0,power_curve=[dict(flow_m3_h=0,electrical_kw=.004),dict(flow_m3_h=.5,electrical_kw=.012),dict(flow_m3_h=1,electrical_kw=.02)])
    c=heating.Circuit.model_validate(raw)
    # 1 kWh / (1 kWh/m3K * 20 K) = 0.05 m3/h; measured interpolation = 4.8 W.
    r=heating.calculate(heating.Hour(circuit=c,emitter_input_kwh=1,zone_air_c={'z':20}))
    assert r['auxiliary_electricity_kwh']==pytest.approx(.0048)
    assert r['generator_required_kwh']==pytest.approx(1.0376)
    assert r['maximum_balance_error_kwh']<1e-12
    p['hydraulic_correction']=1.2
    with pytest.raises(ValueError,match='nahrazuje'):heating.Circuit.model_validate(raw)


def water_distribution(zone='z'):
    return dhw.Distribution.model_validate(dict(method='EN-15316-3:2017-explicit-dhw-distribution',source_basis=BASIS,
        hot_water_c=60,specific_heat_kwh_kgk=.001163,water_density_kg_m3=990,
        circulation=[dict(id='loop',length_m=10,equivalent_length_m=2,linear_transmittance_w_mk=.2,
            ambient_zone_id=zone,recoverable_fraction=1,operating_hours=.5,mean_water_c=55,off_mean_water_c=30)],
        stubs=[dict(id='tap',source_basis=BASIS,length_m=2,water_volume_m3=.001,taps_per_hour=2,
            ambient_zone_id=zone,recoverable_fraction=1)],
        pump=dict(source_basis=BASIS,electrical_power_w=20,operating_hours=.5,to_water_fraction=.5,to_room_fraction=.25,room_zone_id=zone)))


def test_final_dhw_active_idle_and_stubs_with_once_only_auxiliary_recovery():
    r=dhw.calculate(dhw.Hour(distribution=water_distribution(),downstream_heat_kwh=1,zone_air_c={'z':20}))
    assert r['circulation_active_loss_kwh']==pytest.approx(.042)
    assert r['circulation_off_loss_kwh']==pytest.approx(.012)
    assert r['stub_loss_kwh']==pytest.approx(.0921096)
    assert r['auxiliary_electricity_kwh']==pytest.approx(.01)
    assert r['generator_required_kwh']==pytest.approx(1.1411096)
    assert r['recoverable_to_room_kwh']==pytest.approx(.1486096)
    assert r['unrecoverable_kwh']==pytest.approx(.0025)
    assert r['generator_required_kwh']+r['auxiliary_electricity_kwh']==pytest.approx(1+r['recoverable_to_room_kwh']+r['unrecoverable_kwh'])
    assert r['maximum_balance_error_kwh']<1e-12 and not r['aggregate_pipe_parameters_used']


def test_off_circulation_still_loses_heat_and_missing_off_temperature_is_rejected():
    c=water_distribution();c.circulation[0].operating_hours=0.;c.pump=None;c.stubs=[]
    r=dhw.calculate(dhw.Hour(distribution=c,downstream_heat_kwh=0,zone_air_c={'z':20}))
    assert r['pipe_loss_kwh']==pytest.approx(.024)
    raw=c.model_dump();raw['circulation'][0]['off_mean_water_c']=None
    with pytest.raises(ValueError,match='mimo provoz'):dhw.Distribution.model_validate(raw)


def test_dhw_annual_ledger_replaces_aggregate_pipe_loss_but_retains_tank_and_source():
    from backend import penb_systems
    cfg,s,t=service_fixture();cfg.hot_water.enabled=True;cfg.hot_water.generator.performance=1;cfg.hot_water.generator.auxiliary_active_w=0
    cfg.hot_water.storage_l=100;cfg.hot_water.storage_loss_wh_l_day=2
    s['zones']['z']['dhw_l']=[1]*8760
    for h in t['hourly']:h['zones']['z']['air_temperature_c']=20
    cfg.dhw_distribution=water_distribution()
    r=penb_systems.calculate(t,s,cfg)
    downstream=4.18*50/3600+200/24000
    expected=8760*(downstream+.1461096-.005)
    assert r['carriers']['gas']==pytest.approx(expected)
    assert r['auxiliary_by_end_use_kwh']['dhw']==pytest.approx(87.6)
    assert r['dhw_distribution']['annual_flows_kwh']['circulation_off_loss_kwh']==pytest.approx(105.12)
    assert sum(r['recoverable_zone_kwh']['z'])==pytest.approx(8760*.1486096)
    cfg.hot_water.pipe_loss_wh_m_day=1900;cfg.hot_water.pipe_length_m=9999
    other=penb_systems.calculate(t,s,cfg)
    assert other['end_uses']['dhw']==pytest.approx(r['end_uses']['dhw'])


def weather():
    return dict(method='ISO-52010:2017-weather-and-distant-shading',source_basis=BASIS,
        latitude_deg=50,longitude_deg=15,utc_offset_hours=1,day_of_year=[172],hour_ending=[13],
        global_horizontal_w_m2=[100],beam_input='horizontal',beam_w_m2=[0],
        ground_reflectivity=.2,planes={'H':dict(azimuth_deg=0,tilt_deg=0)},illuminance_method='iso52010_method1')


def test_measured_horizontal_and_normal_radiation_give_same_plane_outputs():
    raw=weather();raw.update(global_horizontal_w_m2=[500],beam_w_m2=[400])
    horizontal=solar.calculate(solar.Weather.model_validate(raw))
    raw.update(beam_input='normal',beam_w_m2=horizontal['weather_preparation']['direct_normal_w_m2'])
    normal=solar.calculate(solar.Weather.model_validate(raw))
    assert normal['planes']['H']['total_w_m2']==pytest.approx(horizontal['planes']['H']['total_w_m2'])
    assert normal['weather_preparation']['diffuse_horizontal_w_m2']==pytest.approx([100])
    assert normal['planes']['H']['unshaded_illuminance_lx']==pytest.approx([57500])
    assert normal['epsilon_coefficient']==1.014 and normal['international_equations_reviewed']


def test_final_method1_clearness_branches_and_literal_extraterrestrial_denominator():
    assert solar.diffuse_fraction_method1([.1,.5,.9])==pytest.approx([.991,.65915,.165])
    raw=weather();raw.update(beam_input='derive_method1',beam_w_m2=None)
    r=solar.calculate(solar.Weather.model_validate(raw));p=r['weather_preparation']
    assert p['maximum_input_balance_error_w_m2']<1e-10
    assert p['clearness_denominator']=='I_ext from formula 27, literal formula 24'
    assert sum([p['diffuse_horizontal_w_m2'][0],p['direct_normal_w_m2'][0]*math.sin(math.radians(r['geometry']['altitude_deg'][0]))])==pytest.approx(100)


def test_distant_shading_fraction_by_geometry_with_segment_edges_and_north_wrap():
    s=solar.DistantShading.model_validate(dict(method='iso52010_distant_method1',source_basis=BASIS,
        surface_base_height_m=1,surface_vertical_height_m=2,
        skyline=[dict(upper_azimuth_deg=180,obstacle_height_m=0,horizontal_distance_m=1),
            dict(upper_azimuth_deg=360,obstacle_height_m=3,horizontal_distance_m=1)]))
    assert solar.direct_shading(s,[45]*4,[0,179.99,180,359])==pytest.approx([1,1,.5,.5])
    assert solar.direct_shading(s,[0,90],[200,200])==pytest.approx([0,1])


def test_shading_is_applied_to_direct_plus_circumsolar_once_and_diffuse_is_retained():
    raw=weather();raw['planes']['H']['tilt_deg']=90
    raw['distant_shading']={'H':dict(method='iso52010_distant_method1',source_basis=BASIS,
        surface_base_height_m=0,surface_vertical_height_m=2,
        skyline=[dict(upper_azimuth_deg=360,obstacle_height_m=100,horizontal_distance_m=1)])}
    r=solar.calculate(solar.Weather.model_validate(raw));p=r['planes']['H']
    assert p['direct_shading_factor']==[0]
    assert p['shaded_total_w_m2']==pytest.approx(p['diffuse_w_m2'])
    assert p['unshaded_illuminance_lx']==pytest.approx(np.asarray(p['unshaded_total_w_m2'])*115)


@pytest.mark.parametrize('change',[dict(beam_w_m2=[110]),dict(diffuse_horizontal_w_m2=[50]),dict(beam_w_m2=[float('nan')]),dict(hour_ending=[1],beam_w_m2=[1])])
def test_inconsistent_weather_cannot_be_silently_fixed(change):
    raw=weather();raw.update(change)
    with pytest.raises(ValueError):solar.calculate(solar.Weather.model_validate(raw))


def test_new_local_api_contracts_execute_without_issuance():
    with TestClient(app,base_url='http://127.0.0.1') as client:
        schema=client.get('/api/penb/schema').json()
        assert {'solar_weather_component','pipe_geometry','dhw_distribution_component'}<=set(schema)
        for route,body,check in [('/penb/solar/weather',weather(),'international_equations_reviewed'),
            ('/penb/systems/pipe',geometry().model_dump(mode='json'),'international_equation_reviewed'),
            ('/penb/systems/dhw-distribution',dict(distribution=water_distribution().model_dump(mode='json'),downstream_heat_kwh=1,zone_air_c={'z':20}),'international_equations_reviewed')]:
            response=client.post('/api'+route,json=body);assert response.status_code==200,response.text
            assert response.json()[check] and not response.json()['can_issue']


def test_hand_check_manifest_is_not_published_normative_acceptance(tmp_path,monkeypatch):
    import json,shutil
    from backend import penb_foreign_validation as v
    r=v.run()
    assert r['checks']==15 and r['passed_checks']==15
    assert r['independently_published_acceptance_cases']==0 and not r['can_issue']
    shutil.copytree(v.DATA,tmp_path/'cases');monkeypatch.setattr(v,'DATA',tmp_path/'cases')
    p=v.DATA/'cases.json';p.write_text(p.read_text()+' ')
    with pytest.raises(ValueError,match='Změněné'):v.run()
