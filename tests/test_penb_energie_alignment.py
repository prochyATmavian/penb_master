"""Current native evidence, no target fitting or legacy-norm acceptance."""
import math
import copy
import pytest
from backend import epb_ground,epb_building,penb_auxiliary,penb_capacity
from backend.penb_energie_system_replay import calculate as system_replay
from test_penb_ground import slab
from test_epb_building import analytic_case,BASIS
from backend import penb_pressure_airflow as pressure


def edge(**changes):
    values=dict(source_basis=BASIS,orientation='vertical',thickness_m=.2,conductivity_w_mk=.034,
        width_or_depth_m=.9,small_compared_to_building_width_confirmed=True,
        junction_psi_already_includes_this_insulation=False)
    if changes.get('orientation')=='horizontal':values['horizontal_location']='internal'
    return {**values,**changes}


def test_current_annex_H5_edge_periodic_response_and_c4_virtual_boundary():
    c=slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',area_m2=60,exposed_perimeter_m=32,
        wall_thickness_m=.5,floor_resistance_m2k_w=2.346,perimeter_bridge_w_mk=0,edge_insulation=[edge()])
    r=epb_ground.calculate(c)
    # Independent published-equation arithmetic for this declared synthetic
    # boundary; neither the native outputs nor the implementation select it.
    assert r['external_periodic_coefficient_w_k']==pytest.approx(7.737907912478899)
    assert r['periodic_phase_lag_months']==2
    assert r['edge_periodic_alternatives'][0]['equation']=='H.5'
    assert r['virtual_boundary_method']=='F.2-from-C.4'
    january=r['monthly'][0]
    assert january['virtual_temperature_c']==pytest.approx(10-10*7.737907912478899/r['steady_coefficient_w_k'])
    # C.3 is retained as a different diagnostic, never substituted in F.2.
    assert january['harmonic_c3_heat_flow_w']!=pytest.approx(january['heat_flow_w'])


def test_annex_H2_location_and_H5_limits_are_explicit():
    base=epb_ground.calculate(slab())
    tiny=epb_ground.calculate(slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',
        edge_insulation=[edge(width_or_depth_m=1e-10)]))
    assert tiny['external_periodic_coefficient_w_k']==pytest.approx(base['external_periodic_coefficient_w_k'],rel=1e-9)
    inside=epb_ground.calculate(slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',edge_insulation=[edge(orientation='horizontal')]))
    outside=epb_ground.calculate(slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',edge_insulation=[edge(orientation='horizontal',horizontal_location='external')]))
    assert inside['external_periodic_coefficient_w_k']==outside['external_periodic_coefficient_w_k']
    assert inside['periodic_phase_lag_months']==1 and outside['periodic_phase_lag_months']==2
    with pytest.raises(ValueError):epb_ground.EdgeInsulation.model_validate(edge(orientation='horizontal',horizontal_location=None))
    with pytest.raises(ValueError):slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',edge_insulation=[edge()],external_lag_months=1)


def test_H1_table_is_a_separate_explicit_choice_not_fitted_depth():
    c=slab(periodic_penetration_method='H.1_table',periodic_soil_category='sand_gravel')
    assert c.periodic_penetration_depth_m==3.2
    assert c.periodic_penetration_depth_m!=slab().periodic_penetration_depth_m
    with pytest.raises(ValueError):slab(periodic_penetration_method='H.1_table')
    with pytest.raises(ValueError):slab(periodic_penetration_depth_m=3.2)
    with pytest.raises(ValueError):slab(periodic_penetration_method='H.1_table',periodic_soil_category='clay_silt',periodic_penetration_depth_m=3.2)


def test_F2_uses_declared_monthly_c4_temperatures_not_harmonic_phase():
    temps=[1,3,6,10,14,18,19,18,15,10,5,1]
    c=slab(monthly_internal_temperatures_c=[20]*12,monthly_external_temperatures_c=temps,monthly_temperature_basis=BASIS)
    r=epb_ground.calculate(c)
    # F.2 in constant indoor conditions reduces to this independent scalar
    # expression, including the monthly versus annual bridge difference.
    h=r['external_periodic_coefficient_w_k'];au=c.area_m2*r['u_ground_w_m2k'];bridge=c.exposed_perimeter_m*c.perimeter_bridge_w_mk
    for t,m in zip(temps,r['monthly']):
        assert m['virtual_temperature_c']==pytest.approx(c.external_mean_c+(h+bridge)/au*(t-c.external_mean_c))
    assert r['monthly_temperature_method']=='explicit_monthly_means'
    with pytest.raises(ValueError):slab(monthly_external_temperatures_c=temps)


def test_current_vendor_ground_steady_result_and_annex_f_resistance_identity():
    c=slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',area_m2=60,exposed_perimeter_m=32,
        wall_thickness_m=.5,floor_resistance_m2k_w=2.346,perimeter_bridge_w_mk=0,
        edge_insulation=[edge()])
    r=epb_ground.calculate(c)
    # Original current Demo LT2026 report, Ground section, R=2.346 printed
    # in the construction protocol; annual climate is NOT tested by this cell.
    assert abs(r['u_ground_w_m2k']-.212)<=.0005
    assert abs(r['steady_coefficient_w_k']-12.743)<=.0005
    assert abs(r['edge_insulation_psi_w_mk']-(-.114))<=.0005
    assert r['virtual_layer_resistance_m2k_w']+2.346+.25+.17==pytest.approx(1/r['u_ground_w_m2k'])
    for m in r['monthly']:
        assert 60*r['u_ground_w_m2k']*(m['internal_temperature_c']-m['virtual_temperature_c'])==pytest.approx(m['heat_flow_w'])
    assert not r['can_issue']


def test_annex_d_uses_strongest_alternative_and_never_sums_two_insulations():
    first=edge();second=edge(orientation='horizontal')
    a=epb_ground.calculate(slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',edge_insulation=[first]))
    both=epb_ground.calculate(slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',edge_insulation=[first,second]))
    assert both['u_ground_w_m2k']==a['u_ground_w_m2k']
    assert both['edge_insulation_psi_w_mk']==min(e['psi_w_mk'] for e in both['edge_insulation'])
    assert both['steady_coefficient_w_k']==pytest.approx(100*both['u_ground_w_m2k']+40*.05)


@pytest.mark.parametrize('changes',[
    dict(edge_insulation=[edge()]),
    dict(method='ISO-13370:2017-slab-annex-D-edge-insulation'),
    dict(method='ISO-13370:2017-slab-annex-D-edge-insulation',edge_insulation=[{**edge(),'conductivity_w_mk':3}]),
    dict(method='ISO-13370:2017-slab-annex-D-edge-insulation',edge_insulation=[{**edge(),'junction_psi_already_includes_this_insulation':True}]),
])
def test_inapplicable_and_double_counted_edge_details_are_rejected(changes):
    with pytest.raises(ValueError):slab(**changes)


def test_pump_reference_correction_does_not_reduce_controls_or_operation_twice():
    c=penb_auxiliary.Auxiliary(source_basis=BASIS,pump_rated_power_w=10,pump_control_factor=.83,
        regulation_power_w=2,other_power_w=3,operating_fraction=.5,operation='when_service_demand')
    actual,a=penb_auxiliary.evaluate(c,[0,1,2]);ref,r=penb_auxiliary.evaluate(c,[0,1,2],reference=True)
    assert actual.tolist()==pytest.approx([0,.00665,.00665])
    assert ref.tolist()==pytest.approx([0,.0052,.0052])
    assert r['operating_hours']==1
    assert r['pump_control_factor']==.54 and a['pump_control_factor']==.83


def test_declared_internal_capacity_is_not_an_envelope_scaling_instruction():
    c=penb_capacity.InternalCapacity(source_basis=BASIS,method='declared_aggregate_internal',
        capacity_j_m2k=165000,separately_modelled_internal_mass_excluded=True)
    assert c.capacity_j_m2k==165000
    with pytest.raises(ValueError):penb_capacity.InternalCapacity(source_basis=BASIS,method='air_furniture_only',
        capacity_j_m2k=165000,separately_modelled_internal_mass_excluded=True)


def test_native_DHW_and_pumps_match_every_hour_without_accepting_thermal_solver():
    r=system_replay()
    for case in r['cases'].values():
        checks={x['metric']:x for x in case['checks']}
        for metric in ['dhw_fuel','auxiliary_electricity']:
            assert checks[metric]['matching_hours']==8760
        assert checks['heating_fuel']['first_differing_hours']==[8760]
        assert checks['heating_fuel']['matching_hours']==8759
        assert checks['lighting_electricity']['matching_hours']==8756
        assert checks['lighting_electricity']['first_differing_hours']==[3643,3908,4148,8760]
        assert case['lighting_solver_executed']
        assert not case['thermal_solver_executed']
        assert case['dhw_aggregate_loss_audit']['pipe_loss_operation']=='draw_hours'
        anomaly=case['native_export_consistency']
        assert anomaly['last_hour_fuel_wh']==anomaly['first_hour_fuel_wh']
        assert anomaly['last_hour_heating_need_wh']!=anomaly['first_hour_heating_need_wh']
    assert r['complete_vendor_buildings_accepted']==0 and not r['can_issue']


def test_zero_mass_unheated_buffer_and_symmetric_conductive_link_close_each_zone():
    raw=analytic_case().model_dump(mode='json')
    raw['partition_coupling']='simultaneous_research'
    raw['zones'][1].update(unconditioned=True,floor_area_m2=0,air_furniture_capacity_j_m2k=0,heating_capacity_w=0,cooling_capacity_w=0)
    for h in raw['zones'][1]['hours']:h.update(heating_enabled=False,cooling_enabled=False)
    raw['thermal_links']=[dict(id='junction',zone_a=raw['zones'][0]['id'],zone_b=raw['zones'][1]['id'],conductance_w_k=1.2,source_basis=BASIS)]
    c=epb_building.Building.model_validate(raw);result=epb_building.calculate(c)
    assert result['maximum_whole_zone_balance_error_w']<1e-6
    assert result['monthly_zone_balance']['maximum_hourly_balance_error_w']<1e-6
    assert result['capacity_audit']['zones'][1]['air_furniture_j_k']==0
    assert result['zones'][1]['annual_heating_need_kwh']==0
    invalid=copy.deepcopy(raw);invalid['zones'][1]['unconditioned']=False
    with pytest.raises(ValueError):epb_building.Building.model_validate(invalid)


def pressure_case(paths,**changes):
    envelope=dict(method='EN16798-7:2017-explicit-envelope-leaks',source_basis=BASIS,n50_air_changes_h=.6,
        air_volume_m3=234,exponent=.667,paths=paths,other_pressure_dependent_paths_absent_confirmed=True)
    hour=dict(outdoor_c=20,indoor_c=20,site_wind_m_s=0,
        other_supply_reference_m3_h=0,other_extract_reference_m3_h=0)
    return pressure.Request(envelope=envelope,hours=[{**hour,**changes}])


def test_pressure_component_recovers_measured_n50_at_50Pa_with_mass_conservation():
    req=pressure_case([dict(id='single',fraction=1,height_m=0,wind_pressure_coefficient=0)],other_supply_reference_m3_h=.6*234)
    result=pressure.calculate(req);h=result['hourly'][0]
    assert h['reference_pressure_pa']==pytest.approx(50,abs=1e-9)
    assert h['exfiltration_m3_h']==pytest.approx(.6*234,abs=1e-9)
    assert h['infiltration_m3_h']==0 and h['mass_balance_error_kg_h']<1e-8
    assert not result['thermal_feedback_integrated'] and not result['can_issue']


def test_symmetric_wind_pressure_has_independently_derived_flow_and_does_not_cancel_infiltration():
    paths=[dict(id='wind',fraction=.5,height_m=0,wind_pressure_coefficient=1),dict(id='lee',fraction=.5,height_m=0,wind_pressure_coefficient=-1)]
    req=pressure_case(paths,site_wind_m_s=4)
    r=pressure.calculate(req);h=r['hourly'][0]
    expected=.5*(.6*234/50**.667)*(.5*1.204*4**2)**.667
    assert h['reference_pressure_pa']==pytest.approx(0,abs=1e-10)
    assert h['infiltration_m3_h']==pytest.approx(expected,abs=1e-10)
    assert h['exfiltration_m3_h']==pytest.approx(expected,abs=1e-10)
    assert h['infiltration_heat_transfer_w_k']==pytest.approx(expected*1.204*.279)


def test_stack_pressure_preserves_mass_even_when_incoming_and_outgoing_volumes_differ():
    req=pressure_case([dict(id='low',fraction=.5,height_m=0,wind_pressure_coefficient=0),
        dict(id='high',fraction=.5,height_m=5,wind_pressure_coefficient=0)],outdoor_c=-10)
    h=pressure.calculate(req)['hourly'][0]
    assert h['infiltration_mass_kg_h']==pytest.approx(h['exfiltration_mass_kg_h'],abs=1e-8)
    assert h['infiltration_m3_h']<h['exfiltration_m3_h']
    assert h['paths'][0]['flow_m3_h']>0 and h['paths'][1]['flow_m3_h']<0


@pytest.mark.parametrize('controlled',[True,False])
def test_hourly_pressure_thermal_feedback_matches_closed_form_wind_and_energy_equations(controlled):
    from scipy.optimize import brentq
    raw=analytic_case().model_dump(mode='json');raw['zones']=raw['zones'][:1];raw['partitions']=[]
    z=raw['zones'][0];z['thermal_bridges_w_k']=10
    z['surfaces']=[dict(id='no-exterior-flux',kind='opaque',boundary='adiabatic',area_m2=10,
        resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',solar_absorptance=0,
        window_solar_transmittance=0,solar_plane='dummy',hci_w_m2k=2.5,hri_w_m2k=5.13,
        hce_w_m2k=0,hre_w_m2k=0,sky_view=0)]
    envelope=pressure_case([dict(id='wind',fraction=.5,height_m=0,wind_pressure_coefficient=1),
        dict(id='lee',fraction=.5,height_m=0,wind_pressure_coefficient=-1)]).envelope.model_dump(mode='json')
    z['pressure_infiltration']=dict(envelope=envelope,wind_speed_multiplier=1,wind_basis=BASIS,
        balanced_background_flows_only_confirmed=True)
    for h in z['hours']:h.update(wind_speed_m_s=4,airflow_m3_h=0,internal_gains_w=0 if controlled else 100,
        heating_enabled=controlled,cooling_enabled=False)
    # Independent reduction of a two-path network: eliminate pressure from
    # rho_e*(p-pref)^n = rho_i*(p+pref)^n, then solve the scalar heat balance.
    re=1.204*293.15/273.15;p=.5*re*16;n=.667;coefficient=.6*234/50**n
    def conductance(t):
        ri=1.204*293.15/(t+273.15);ratio=(re/ri)**(1/n)
        return re*.279*coefficient/2*(2*p/(ratio+1))**n
    expected_t=20 if controlled else brentq(lambda t:(10+conductance(t))*t-100,0,20)
    expected_heat=(10+conductance(20))*20 if controlled else 0
    result=epb_building.calculate(epb_building.Building.model_validate(raw),include_hourly=True)
    for h in result['hourly']:
        assert h['zones']['Z1']['air_temperature_c']==pytest.approx(expected_t,abs=1e-7)
        assert h['zones']['Z1']['power_w']==pytest.approx(expected_heat,abs=2e-6)
    audit=result['pressure_airflow_audit']
    assert audit['thermal_feedback_integrated'] and not audit['full_normative_validation']
    assert audit['maximum_temperature_iteration_error_k']<1e-7
    assert audit['maximum_flow_heat_iteration_error_w']<1e-6
    assert audit['maximum_mass_balance_error_kg_h']<1e-7
    assert result['maximum_whole_zone_balance_error_w']<1e-6


def test_pressure_api_remains_a_component_and_rejects_incomplete_or_duplicate_methods():
    from fastapi.testclient import TestClient
    from backend.app import app
    from backend.penb_assessment_models import ZoneUse
    req=pressure_case([dict(id='only',fraction=1,height_m=0,wind_pressure_coefficient=0)])
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post('/api/penb/ventilation/pressure',json=req.model_dump(mode='json'))
        assert response.status_code==200,response.text
        assert not response.json()['can_issue']
        bad=req.model_dump(mode='json');bad['envelope']['paths'][0]['fraction']=.5
        assert client.post('/api/penb/ventilation/pressure',json=bad).status_code==422
    explicit=dict(envelope=req.envelope,wind_speed_multiplier=1,wind_basis=BASIS,balanced_background_flows_only_confirmed=True)
    with pytest.raises(ValueError,match='současně'):
        ZoneUse(profile_id='Obyt2',infiltration_air_changes=.1,pressure_infiltration=explicit)



def test_declared_hhv_and_lhv_descriptions_give_identical_czech_fuel_energy_once():
    from backend.penb_assessment_models import Generator,HeatingSource
    from backend.penb_fuel_basis import to_net
    from test_penb_assessment import service_fixture
    from backend import penb_systems
    cfg,services,thermal=service_fixture()
    cfg.heating=Generator(kind='boiler',performance=.9,distribution_efficiency=1,emission_efficiency=1,
        auxiliary_active_w=0,fuel_energy_basis='gross_calorific_value',fuel_hhv_lhv_ratio=1.11)
    gross=penb_systems.calculate(thermal,services,cfg)
    cfg.heating=Generator(kind='boiler',performance=.999,distribution_efficiency=1,emission_efficiency=1,
        auxiliary_active_w=0,fuel_energy_basis='net_calorific_value')
    net=penb_systems.calculate(thermal,services,cfg)
    assert gross['carriers']['gas']==pytest.approx(8760/.999)
    assert gross['carriers']==pytest.approx(net['carriers'])
    assert gross['annual_nonrenewable_primary_kwh']==pytest.approx(net['annual_nonrenewable_primary_kwh'])
    assert gross['aggregate_fuel_basis_audit']['heating']['conversion_factor']==pytest.approx(1/1.11)
    assert net['aggregate_fuel_basis_audit']['heating']['conversion_factor']==1
    reference=penb_systems.calculate(thermal,services,cfg,reference=True)
    assert reference['aggregate_fuel_basis_audit']['heating']['input_basis']=='net_calorific_value'
    assert reference['aggregate_fuel_basis_audit']['heating']['conversion_factor']==1
    for basis,ratio in [('gross_calorific_value',None),('net_calorific_value',1.11)]:
        with pytest.raises(ValueError):to_net([1],basis,ratio)
    with pytest.raises(ValueError,match='poměr'):
        HeatingSource(id='missing-ratio',kind='boiler',carrier='gas',source_basis=BASIS,
            dedicated_to_heating=True,performance=.9,performance_basis='gross_calorific_value',
            available_power_kw=1,auxiliary_active_w=0,auxiliary_operation='continuous_modulation_when_supplying')



def test_explicit_glazing_geometry_applies_frame_once_and_retains_glazed_door_in_reference():
    from test_penb_surface_assignments import fixture
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_calc import reference
    from backend.penb_assessment_models import Assessment,Construction
    doc,cfg=fixture();doc.rooms[0].openings[0].kind='door';doc.rooms[0].openings[0].sill=0
    cfg.constructions['glass-door']=Construction(kind='door',u_w_m2k=.9,capacity_j_m2k=0,
        glazing_optics=dict(source_basis=BASIS,glass_solar_transmittance=.55,glazing_fraction=.67))
    cfg.reference_un20['glass-door']=1.7;cfg.opening_constructions['w1']='glass-door'
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'));compiled=compile_project(doc,cfg)
    ref,_=reference(compiled,cfg)
    actual={s.id:s for z in compiled['actual'].zones for s in z.surfaces};refs={s.id:s for z in ref.zones for s in z.surfaces}
    doors=[e for e in compiled['envelope'] if e['construction']=='glass-door'];assert doors
    for door in doors:
        a,r=actual[door['id']],refs[door['id']]
        assert a.capacity_j_m2k==0 and a.kind=='window'
        assert a.window_solar_transmittance==pytest.approx(.55*.67*cfg.fixed_shading_factor)
        assert r.window_solar_transmittance==pytest.approx(.5*.67*cfg.fixed_shading_factor)
    with pytest.raises(ValueError,match='rám'):
        Construction(kind='window',u_w_m2k=.9,capacity_j_m2k=0,effective_solar_transmittance=.55,
            glazing_optics=dict(source_basis=BASIS,glass_solar_transmittance=.55,glazing_fraction=.67))



def test_floor_U_soil_equivalent_thickness_and_hourly_film_are_distinct_contexts():
    from backend.models import demo_document
    from penb_examples import candidate
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_calc import reference
    doc=demo_document('separate-ground-films');doc.rooms=doc.rooms[:1];cfg=candidate(doc)
    g=slab(area_m2=42,exposed_perimeter_m=26,perimeter_bridge_w_mk=0,
        floor_resistance_m2k_w=1/.5-.17,interior_surface_resistance_m2k_w=.17,
        exterior_surface_resistance_m2k_w=.04,floor_u_exterior_surface_resistance_m2k_w=0,
        hourly_interior_surface_resistance_m2k_w=1/5.83)
    cfg.ground_slabs={'living':g};compiled=compile_project(doc,cfg)
    result=epb_ground.calculate(g)
    assert result['equivalent_thickness_m']==pytest.approx(.4+2*(.17+g.floor_resistance_m2k_w+.04))
    assert result['virtual_layer_resistance_m2k_w']+g.floor_resistance_m2k_w+.25+1/5.83==pytest.approx(1/result['u_ground_w_m2k'])
    ref,_=reference(compiled,cfg)
    rg=ref.zones[0].ground
    assert rg.floor_resistance_m2k_w==pytest.approx(1/(.7*.45)-.17)
    assert rg.exterior_surface_resistance_m2k_w==.04
    assert rg.hourly_interior_surface_resistance_m2k_w==pytest.approx(1/5.83)
