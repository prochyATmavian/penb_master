"""Actual casing paths/fan versus duct flow, analytical selected no-HR source."""
from copy import deepcopy
import pytest
from backend import penb_ahu_envelope_leakage as casing,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_composition as composition,penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def envelope(inside=False):
    def path(side,zid):return dict(physical_path_id='unit-casing-'+side,source_basis=BASIS,
        destination='thermal_zone'if zid else 'outside_thermal_model',thermal_zone_id=zid,fraction_of_actual_casing_leak=1.)
    return dict(method=casing.METHOD,source_basis=BASIS,reference_flow_boundary='M5_Table27_common_reference_volume_and_density',
        supply_casing_correction=1.1,extract_casing_correction=1.05,correction_basis=BASIS,
        supply_paths=[path('SUP','Z3'if inside else None)],extract_paths=[path('ETA','Z1'if inside else None)],
        supply_state_boundary='after_complete_unit_supply_treatment_including_declared_supply_fan_heat',
        extract_state_boundary='before_complete_unit_extract_discharge_without_heat_recovery_or_recirculation',physical_location_and_stage_basis=BASIS,
        casing_wall_boundary='source_documented_no_conductive_casing_wall_heat_or_water_exchange',wall_boundary_basis=BASIS)


@pytest.mark.parametrize('inside',[False,True])
def test_one_actual_unit_hour_owns_full_unit_coil_fans_and_real_room_casing_streams(inside):
    physical,p,s=source();raw=p.model_dump(mode='json');raw['devices'][0]['external_casing_leakage']=envelope(inside)
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    r=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];assert u['actual_unit_supply_m3_h']==pytest.approx(51.7)and u['actual_unit_extract_m3_h']==pytest.approx(50.4)
    assert u['served_heating_kwh']==pytest.approx(1.204*51.7*.000279*10,abs=1e-12)
    assert u['total_fan_electricity_kwh']==pytest.approx((51.7+50.4)*800/3600000,abs=1e-12)
    assert prepared.supply['Z1'][0]==pytest.approx(10.)
    assert prepared.supply['Z3'][0]==pytest.approx(5.7 if inside else 1.)
    assert prepared.extract['Z1'][0]==pytest.approx(22.4 if inside else 20.)
    assert r['pressure']['Z1']['infiltration_mass_kg_h']==pytest.approx(1.204*(12.4 if inside else 10.),abs=1e-8)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert not u['requirements']


@pytest.mark.parametrize('inside',[False,True])
def test_whole_unit_steam_production_includes_water_that_later_leaves_by_casing_and_duct_leaks(inside):
    from test_penb_unit_treatment import steam_source
    physical,p,s=source();raw=p.model_dump(mode='json');d=raw['devices'][0]
    d.update(external_casing_leakage=envelope(inside),humidity_control='source_selected_critical_room',critical_room_id='Z1',
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.002,energy_carrier='electricity'),steam_generation=steam_source())
    raw['zones'][0]['minimum_zone_rh_percent']=[70.]*8760;raw['humidity_dispatch_order']=['U1']
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    r=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];delivered=sum(z['actual_system_added_water_kg_h']for z in r['rooms'].values())
    assert u['generated_humidifier_water_kg']==pytest.approx(.002)
    assert u['steam_electricity_kwh']==pytest.approx(.002*.68,abs=1e-13)
    assert delivered==pytest.approx(.002*(45.7 if inside else 41.)/51.7,abs=1e-12)
    path=r['device_air_books']['U1']['actual_unit_external_casing']['supply_paths'][0]
    assert path['actual_unit_treatment_added_water_kg_h']==pytest.approx(.002*4.7/51.7,abs=1e-12)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_cached_casing_flows_never_mutate_retained_attained_hour_states():
    physical,p,s=source();raw=p.model_dump(mode='json');raw['devices'][0]['external_casing_leakage']=envelope(True)
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    a=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    retained=a['device_air_books']['U1']['actual_unit_external_casing'];before=deepcopy(retained)
    b=core.hour(prepared,k=1,temperatures={'Z1':22.,'Z2':20.,'Z3':20.},previous={'Z1':.007,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[745])
    assert retained==before
    assert retained['extract_paths'][0]['actual_temperature_c']==20.
    assert b['device_air_books']['U1']['actual_unit_external_casing']['extract_paths'][0]['actual_temperature_c']==22.


@pytest.mark.parametrize('fault',['unknown_room','same_path','missing_casing_path','incomplete_share','fan_capacity','wrong_stage','raw_class'])
def test_source_casing_facts_cannot_be_invented_or_applied_at_another_boundary(fault):
    physical,p,s=source();raw=p.model_dump(mode='json');raw['devices'][0]['external_casing_leakage']=envelope(True);d=raw['devices'][0];c=d['external_casing_leakage']
    if fault=='unknown_room':c['supply_paths'][0]['thermal_zone_id']='FAKE'
    elif fault=='same_path':c['supply_paths'][0]['physical_path_id']=d['network']['terminals'][0]['physical_terminal_id']
    elif fault=='missing_casing_path':c['supply_paths']=[]
    elif fault=='incomplete_share':c['supply_paths'][0]['fraction_of_actual_casing_leak']=.5
    elif fault=='fan_capacity':d['supply_fan']['nominal_flow_m3_h']=50.
    elif fault=='wrong_stage':c['supply_state_boundary']='before_coils'
    elif fault=='raw_class':c['supply_casing_correction']='L2'
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_subhourly_operation_does_not_hide_a_fan_operating_point_above_its_valid_source_rating():
    from test_penb_ahu_flow_control import control
    physical,p,s=source();raw=p.model_dump(mode='json');d=raw['devices'][0]
    d['external_casing_leakage']=envelope();d['network']['operating_flow_control']=control('ON/OFF_CTRL',
        nominal_supply_flow_m3_h=94.,nominal_extract_flow_m3_h=96.,operation_fraction=[.5]*8760).model_dump(mode='json')
    with pytest.raises(ValueError,match='za chodu'):models.AnnualDetailedAHU.model_validate(raw)


@pytest.fixture(scope='module',params=[False,True],ids=['casing_outdoors','casing_real_room'])
def executed_casing(request):
    inside=request.param
    cfg,compiled,active=context(isolated_passive=inside)
    if inside:assert 'Z3'not in active.ahu['actual'].devices[0].network.room_ids()
    raw=active.model_dump(mode='json');raw['ahu']['actual']['devices'][0]['external_casing_leakage']=envelope(inside)
    active=type(active).model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r,inside


def test_real_annual_native_source_generator_and_fresh_binding_consume_casing_streams(executed_casing):
    cfg,compiled,active,r,inside=executed_casing
    room=((12.4 if inside else 10.)*1.204*.279*10+5*.34*10)*8.760;unit=1.204*51.7*.000279*10*8760
    assert r['thermal']['annual_heating_need_kwh']==pytest.approx(room,abs=2e-6)
    assert r['systems']['end_uses']['heating']==pytest.approx((room+unit)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx((51.7+50.4)*800/3600000*8760,abs=1e-7)
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-11
    if inside:
        assert r['physical_input'].zones[2].active_ahu_supply is not None
        assert r['physical_input'].zones[2].active_ahu_supply.eligible_flow_m3_h[0]==pytest.approx(4.7)
        assert not compiled['services']['zones']['Z3']['mechanical_ventilation']
    from backend.penb_detailed_ahu_services import formal_fan_rows
    rows=formal_fan_rows(r['systems']);assert [x['operating_mean_flow_m3_h']for x in rows]==pytest.approx([51.7,50.4])
    summary=r['systems']['active_systems_source_ports']['active_AHU']['detailed_distribution']['devices'][0]['external_casing_leakage']
    assert summary['annual_supply_casing_leak_m3']==pytest.approx(4.7*8760,abs=1e-7)
    assert summary['annual_extract_casing_intake_m3']==pytest.approx(2.4*8760,abs=1e-7)
    assert summary['transport_is_subset_of_unit_budget_not_second_room_gain_or_source_input']
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['can_issue']and not proof['source_methods_accepted']


def test_casing_source_uses_the_same_M2_need_and_fresh_no_gain_witness(executed_casing):
    from test_penb_detailed_ahu_main import test_current_M2_view_keeps_real_room_heat_separate_from_whole_unit_source_heat,test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    source=executed_casing[:4]
    test_current_M2_view_keeps_real_room_heat_separate_from_whole_unit_source_heat(source)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(source)
