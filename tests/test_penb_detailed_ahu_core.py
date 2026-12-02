"""Independent actual units, passive recipients, pressure and full water book."""
import ast,hashlib,math
from copy import deepcopy
from pathlib import Path
import pytest
from backend import epb_building as b,penb_detailed_ahu_models as m,penb_detailed_ahu_core as core
from backend.penb_active_ahu_models import digest
from test_penb_active_ahu_annual import native
from test_penb_duct_pressure import envelope
from test_penb_duct_leakage_flow import request as hourly_flow
from test_penb_unit_treatment import heater,steam_source
from test_penb_cooling_storage_state import BASIS


def coil_source(zid='Z1'):
    return dict(zone_id=zid,source_basis=BASIS,heating_distribution_efficiency=1.,heating_distribution_basis=BASIS,
        heating_source='building_heating_plant',cooling_method='absent_no_cooling_or_dehumidification',cooling_source=None,
        cooling_control='enabled_interval_request_following_f_op_1_no_heat_reuse',cooling_control_basis=BASIS,
        cooling_distribution_efficiency=1.,cooling_emission_efficiency=1.,cooling_network_basis=BASIS,reference_seasonal_eer=None,
        external_cooling_controls=dict(control_powers_kw=[0.],controls_operation_fraction=0.,ownership_basis=BASIS,
            boundary='only_external_controls_not_already_in_product_EER',external_rejection_device='absent_internal_condenser_fans_in_product_EER',
            external_heat_rejection_distribution='absent',source_basis=BASIS))


def source(altitude=0.):
    initial,_=native();raw=initial.model_dump(mode='json');prototype=raw['zones'][0]
    zones=[];services=dict(zones={});profiles=[]
    for zid,req,bg,x in [('Z1',10.,0.,.006),('Z2',30.,0.,.008),('Z3',0.,5.,.005)]:
        z=deepcopy(prototype);z.update(id=zid,name='authored '+zid,temperature_control=dict(kind='air',source_basis=BASIS))
        env=envelope()
        if altitude:env['altitude_density']=dict(method='EN16798-7:2017-table-11-altitude',altitude_m=float(altitude),source_basis=BASIS,same_reference_density_for_known_flows_confirmed=True)
        z['pressure_infiltration']=dict(envelope=env,wind_speed_multiplier=1.,wind_basis=BASIS,balanced_background_flows_only_confirmed=True)
        for h in z['hours']:h.update(airflow_m3_h=req+bg,wind_speed_m_s=0.)
        zones.append(z)
        services['zones'][zid]=dict(volume_m3=100.,residential=False,mechanical_ventilation=bool(req),
            mechanical_flow_m3_h=[req]*8760,outdoor_flow_m3_h=[req or bg]*8760,
            infiltration_flow_m3_h=0.,fan_count=2 if req else 0,fan_sfp_ws_m3=800.)
        profiles.append(dict(zone_id=zid,source_basis=BASIS,air_volume_m3=100.,site_altitude_m=float(altitude),
            initial_humidity_ratio_kg_kg=x,initialization_basis=BASIS,minimum_zone_rh_percent=[0.]*8760,
            maximum_zone_rh_percent=[100.]*8760,internal_water_kg_h=[0.]*8760,internal_water_basis=BASIS,
            balanced_outdoor_background_m3_h=[bg]*8760,background_flow_basis=BASIS,
            background_water_volume_boundary='ISO52016_Table20_equivalent_volume_at_288_reference_density',
            additional_room_convective_gain_w=[0.]*8760,room_heat_basis=BASIS))
    raw['zones']=zones;physical=b.Building.model_validate(raw);flow=hourly_flow();terminals=[]
    for t in flow['terminals']:
        t=deepcopy(t);t['requested_supply_flow_m3_h']=[t['requested_supply_flow_m3_h']]*8760
        t['requested_extract_M5_signed_m3_h']=[t['requested_extract_M5_signed_m3_h']]*8760;terminals.append(t)
    device=dict(physical_device_id='U1',source_basis=BASIS,equipment_owner_room_id='Z1',source=coil_source(),
        source_network_boundary='generation_to_coil_water_or_refrigerant_excludes_air_distribution',source_network_boundary_basis=BASIS,
        network=dict(physical_network_id='NET-U1',source_basis=BASIS,actual_supply_duct_inlet_m3_h=[47.]*8760,
            actual_extract_duct_outlet_m3_h=[48.]*8760,actual_operating_flow_basis=BASIS,terminals=terminals,
            extract_water_interpretation='source_declared_normalized_mass_mixing',interpretation_basis=BASIS,
            wall_heat_boundary='source_documented_adiabatic_no_conductive_heat_or_water_exchange',wall_boundary_basis=BASIS),
        supply_fan=dict(nominal_flow_m3_h=100.,per_fan_specific_power_ws_m3=800.,product_basis=BASIS),
        extract_fan=dict(nominal_flow_m3_h=100.,per_fan_specific_power_ws_m3=800.,product_basis=BASIS),supply_fan_air_heat_fraction=0.,fan_heat_basis=BASIS,
        unit_air_boundary='all_outdoor_no_AHU_internal_leakage_recirculation_recovery_or_ground_preheater',unit_air_boundary_basis=BASIS,
        supply_target_temperature_c=[20.]*8760,temperature_control_basis=BASIS,humidity_control='no_room_humidity_control',critical_room_id=None,humidity_control_basis=BASIS,
        cooling_coil=None,heating_coil=heater(),heating_coil_position='after_humidifier',heating_coil_position_basis=BASIS,
        humidifier=None,steam_generation=None,adiabatic_reheat_service=None,adiabatic_reheat_allocation_basis=None,
        dehumidification_reheat_service=None,dehumidification_reheat_allocation_basis=None,auxiliary_ventilation_electricity_kwh=[0.]*8760,auxiliary_basis=BASIS)
    profile=dict(method=m.METHOD,system_id='AUTHORED-detailed-network',source_basis=BASIS,role='actual',
        physical_input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),services_sha256=digest(services),
        period_id='2001-authored',calendar='hourly_nonleap_local_standard_time_no_DST',clock_basis=BASIS,
        warmup='repeat_final_744_hours_of_same_year',outdoor_relative_humidity_percent=[50.]*8760,humidity_climate_basis=BASIS,
        pressure_boundary='independent_explicit_native_room_envelopes_no_interzone_pressure_links',pressure_boundary_basis=BASIS,
        zones=profiles,devices=[device],humidity_dispatch_order=[],
        humidity_dispatch_method='source_declared_sequential_remaining_actual_room_need_after_all_unit_temperature_baselines',humidity_dispatch_basis=BASIS,
        hygienic_flow_boundary='same_M5_reference_volume_as_source_terminal_requests',hygienic_flow_basis=BASIS)
    return physical,m.AnnualDetailedAHU.model_validate(profile),services


def evaluated(p=None,c=None,altitude=0.):
    physical,profile,services=source(altitude)
    if p is not None:profile=m.AnnualDetailedAHU.model_validate(p)
    if c is not None:physical=c
    prepared=core.Prepared(profile,physical);previous={z.zone_id:z.initial_humidity_ratio_kg_kg for z in profile.zones}
    out=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in profile.zones},previous=previous,weather=physical.zones[0].hours[744])
    return profile,prepared,out


def test_real_source_hour_has_one_unit_and_a_passive_naturally_ventilated_recipient():
    p,prepared,r=evaluated();u=r['units']['U1'];xe=r['rooms']['Z1']['outdoor_humidity_ratio_kg_kg']
    assert not hasattr(p.zones[2],'heating_coil')and not hasattr(p.zones[2],'humidifier')
    assert prepared.supply['Z3'][0]==pytest.approx(1.)and prepared.extract['Z3'][0]==0.
    assert u['served_heating_kwh']==pytest.approx(1.204*47*.000279*10.,abs=1e-13)
    assert u['supply_fan_electricity_kwh']==pytest.approx(47*800/3600000,abs=1e-14)
    assert u['extract_fan_electricity_kwh']==pytest.approx(48*800/3600000,abs=1e-14)
    assert r['rooms']['Z3']['actual_humidity_ratio_kg_kg']==pytest.approx((100*.005+6*xe)/106.,abs=1e-12)
    assert r['rooms']['Z3']['actual_outgoing_dry_air_mass_kg_h']==pytest.approx(1.204*6,abs=1e-10)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert r['pressure']['Z1']['infiltration_mass_kg_h']==pytest.approx(1.204*10.,abs=1e-10)
    assert 'input'not in u # no9504 copies of8760 product arrays


@pytest.mark.parametrize('room_first', [False, True])
def test_local_residual_water_closes_detailed_room_and_network_ledger(room_first):
    from backend.penb_fitout_active_humidity import Hour
    from backend.penb_humidity_path import MaterialAbsorption, humidity_ratio

    physical,p,_=source()
    prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},
        weather=physical.zones[0].hours[744])
    material=MaterialAbsorption(method='externally_calculated_material_exchange',water_kg_h=.001,source_basis=BASIS)
    out=core.hour(prepared,**args,local_humidity={'Z1':Hour(55.,None,material,(.02, 0.) if room_first else None)})
    zone=out['rooms']['Z1'];local=zone['local_residual_humidity'];audit=out['water']
    target=humidity_ratio(20.,55.,101325.)
    required=(zone['air_water_storage_coefficient_kg']+zone['actual_outgoing_dry_air_mass_kg_h'])*(target-local['before_local_humidity_ratio_kg_kg'])
    expected = min(.02, required) if room_first else required
    assert required>0. and local['added_water_kg']==pytest.approx(expected)
    den = zone['air_water_storage_coefficient_kg'] + zone['actual_outgoing_dry_air_mass_kg_h']
    assert zone['actual_humidity_ratio_kg_kg']==pytest.approx(local['before_local_humidity_ratio_kg_kg'] + expected / den)
    assert audit['local_treatment_water_kg_h']==pytest.approx(expected)
    assert audit['material_adsorption_kg_h']==.001
    assert abs(audit['global_balance_residual_kg'])<1e-10


def test_actual_return_mixes_current_temperature_and_frozen_previous_water_including_outside_intake():
    p,prepared,r=evaluated();a=r['device_air_books']['U1'];xe=r['rooms']['Z1']['outdoor_humidity_ratio_kg_kg']
    assert a['actual_extract_outlet_temperature_c']==pytest.approx((44*20+4*10)/48,abs=1e-12)
    assert a['actual_extract_outlet_humidity_ratio_kg_kg']==pytest.approx((20*.006+24*.008+4*xe)/48,abs=1e-12)
    assert not r['units']['U1']['requirements']


@pytest.mark.parametrize('returned',[47.,49.])
def test_ducted_recirculation_requires_available_extract_and_positive_outdoor_intake(returned):
    _,profile,_=source()
    raw=profile.model_dump(mode='json')
    raw['devices'][0].update(unit_air_boundary=m.RECIRCULATION_BOUNDARY,
        recirculation=dict(source_basis=BASIS,position=m.RECIRCULATION_BOUNDARY,
            extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',
            return_reference_flow_m3_h=[returned]*8760))
    with pytest.raises(ValueError,match='Hodina 1: vratný průtok'):
        m.AnnualDetailedAHU.model_validate(raw)


def test_actual_supersaturated_return_does_not_silently_become_an_accepted_vapour_stream():
    physical,p,s=source();prepared=core.Prepared(p,physical)
    out=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={'Z1':.05,'Z2':.05,'Z3':.005},weather=physical.zones[0].hours[744])
    assert 'extract_mixture_condensation_method_required'in out['units']['U1']['requirements']
    assert 'extract_donor_condensation_method_required'in out['units']['U1']['requirements']
    assert out['device_air_books']['U1']['actual_extract_outlet_humidity_ratio_kg_kg']>.04


@pytest.mark.parametrize('ordered_humidification', [False, True])
def test_multiple_real_units_mix_at_one_room_without_repeating_water_storage(ordered_humidification):
    physical,p,s=source();raw=p.model_dump(mode='json');other=deepcopy(raw['devices'][0]);other.update(physical_device_id='U2',equipment_owner_room_id='Z2')
    other['source']['zone_id']='Z2';other['network']['physical_network_id']='NET-U2'
    other['network']['actual_supply_duct_inlet_m3_h']=[23.5]*8760;other['network']['actual_extract_duct_outlet_m3_h']=[24.]*8760
    other['supply_target_temperature_c']=[24.]*8760
    for t in other['network']['terminals']:
        t['physical_terminal_id']+='-U2'
        for loc in [*t['supply_leak_locations'],*t['extract_leak_locations']]:loc['leakage_path_id']+='-U2'
    raw['devices'].append(other)
    if ordered_humidification:
        from backend.penb_fitout_active_humidity import Hour
        from backend.penb_humidity_path import MaterialAbsorption

        for device, limit in zip(raw['devices'], [.01, .2], strict=True):
            device.update(humidity_control='source_selected_critical_room', critical_room_id='Z1',
                humidifier=dict(kind='steam', source_basis=BASIS, maximum_water_kg_h=limit, energy_carrier='electricity'),
                steam_generation=steam_source())
        raw['humidity_dispatch_order'] = ['U1', 'U2']
        raw['zones'][0]['minimum_zone_rh_percent'] = [39.] * 8760
        profile = m.AnnualDetailedAHU.model_validate(raw)
        prepared = core.Prepared(profile, physical)
        previous = {z.zone_id: z.initial_humidity_ratio_kg_kg for z in profile.zones}
        r = core.hour(prepared, k=0, temperatures={z.zone_id: 20. for z in profile.zones}, previous=previous,
            weather=physical.zones[0].hours[744], local_humidity={'Z1': Hour(39., None,
                MaterialAbsorption(method='ISO52016-B20-default-zero', water_kg_h=0.), (.005, 0.))})
        zone = r['rooms']['Z1']
        pressure = .39 * 611.2 * math.exp(17.62 * 20 / (243.12 + 20))
        target = .622 * pressure / (101325. - pressure)
        outdoor = zone['outdoor_humidity_ratio_kg_kg']
        room_need = 1.204 * (130 * target - 100 * previous['Z1'] - 30 * outdoor)
        expected_second = (room_need - .005 - .01 * 10 / 47) * 23.5 / 5
        assert 0. < expected_second < .2
        assert zone['local_residual_humidity']['added_water_kg'] == pytest.approx(.005)
        assert r['units']['U1']['generated_humidifier_water_kg'] == pytest.approx(.01)
        assert r['units']['U2']['generated_humidifier_water_kg'] == pytest.approx(expected_second)
        assert zone['actual_humidity_ratio_kg_kg'] == pytest.approx(target)
    else:
        _,prepared,r=evaluated(raw,physical)
    assert prepared.supply['Z1'][0]==pytest.approx(15.)
    assert r['pressure']['Z1']['infiltration_mass_kg_h']==pytest.approx(1.204*15.,abs=1e-9)
    if not ordered_humidification:
        assert r['rooms']['Z1']['actual_supply_temperature_c']==pytest.approx((10*20+5*24)/15,abs=1e-12)
    assert r['rooms']['Z1']['air_water_storage_coefficient_kg']==pytest.approx(120.4)
    assert sum(u['total_fan_electricity_kwh']for u in r['units'].values())==pytest.approx((47+48+23.5+24)*800/3600000)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.mark.parametrize('altitude',[0.,1600.])
def test_repeated_actual_water_recurrence_retains_balanced_background_and_density(altitude):
    physical,p,s=source(altitude);prepared=core.Prepared(p,physical);prev={z.zone_id:z.initial_humidity_ratio_kg_kg for z in p.zones}
    rm=1.204*(1-.00651*altitude/293.)**4.255;ri=1.204*(1-.00651*altitude/288.)**4.255
    for k in range(8):
        r=core.hour(prepared,k=k,temperatures={z.zone_id:20. for z in p.zones},previous=prev,weather=physical.zones[0].hours[744+k])
        xe=r['rooms']['Z1']['outdoor_humidity_ratio_kg_kg']
        expected={'Z1':(ri*100*prev['Z1']+rm*20*xe)/(ri*100+rm*20),
            'Z2':(ri*100*prev['Z2']+rm*30*xe)/(ri*100+rm*30),
            'Z3':(ri*100*prev['Z3']+(rm+ri*5)*xe)/(ri*100+rm+ri*5)}
        for zid,x in expected.items():assert r['rooms'][zid]['actual_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-12)
        assert abs(r['water']['global_balance_residual_kg'])<1e-12
        prev=expected


def test_common_room_controller_uses_its_actual_background_and_unit_capacity_once():
    physical,p,s=source();raw=p.model_dump(mode='json');d=raw['devices'][0]
    d.update(humidity_control='source_selected_critical_room',critical_room_id='Z1',
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.002,energy_carrier='electricity'),steam_generation=steam_source())
    raw['zones'][0]['minimum_zone_rh_percent']=[70.]*8760;raw['humidity_dispatch_order']=['U1']
    _,_,r=evaluated(raw,physical);u=r['units']['U1']
    assert u['generated_humidifier_water_kg']==pytest.approx(.002)
    assert u['steam_electricity_kwh']==pytest.approx(.002*.68,abs=1e-13)
    assert r['water']['actual_source_treatment_water_kg_h']==pytest.approx(.002,abs=1e-12)
    assert r['rooms']['Z1']['below_minimum']
    assert r['humidity_controls']['U1']['selected_room_ids']==['Z1']
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_unit_supply_fan_heat_reduces_only_its_own_coil_heat():
    physical,p,s=source();raw=p.model_dump(mode='json');raw['devices'][0]['supply_fan_air_heat_fraction']=.5
    _,_,r=evaluated(raw,physical);u=r['units']['U1']
    assert u['served_heating_kwh']==pytest.approx(1.204*47*.000279*10.-47*800/3600000*.5,abs=1e-12)
    assert u['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-12)
    assert u['extract_fan_electricity_kwh']==pytest.approx(48*800/3600000)
    assert abs(u['air_side_first_law_residual_kwh'])<1e-12


@pytest.mark.parametrize('fault',['phantom_owner','phantom_leak','duplicate_device','duplicate_terminal','missing_priority','wrong_steam_role','bad_leak_partition','boolean_capacity'])
def test_source_design_guards(fault):
    physical,p,s=source();raw=p.model_dump(mode='json');d=raw['devices'][0]
    if fault=='phantom_owner':d['equipment_owner_room_id']='fake'
    elif fault=='phantom_leak':d['network']['terminals'][0]['supply_leak_locations'][0]['thermal_zone_id']='fake'
    elif fault=='duplicate_device':raw['devices'].append(deepcopy(d))
    elif fault=='duplicate_terminal':d['network']['terminals'][1]['physical_terminal_id']=d['network']['terminals'][0]['physical_terminal_id']
    elif fault=='missing_priority':d['humidity_control']='source_selected_critical_room';d['critical_room_id']='Z1'
    elif fault=='wrong_steam_role':raw['role']='classification';d.update(humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.002,energy_carrier='electricity'),steam_generation=steam_source())
    elif fault=='bad_leak_partition':d['network']['terminals'][0]['supply_leakage_factor']=1.3
    elif fault=='boolean_capacity':d['heating_coil']['available_useful_capacity_kw'][0]=True
    with pytest.raises(ValueError):m.AnnualDetailedAHU.model_validate(raw)


def test_shared_coil_source_contract_preserves_the_preexisting_routes():
    root=Path(__file__).resolve().parents[1]
    old=ast.parse((root/'artifacts/penb-functional-continuation-2026-11-01/penb_active_systems-before-detailed-network.py').read_text())
    new=ast.parse((root/'backend/penb_coil_source_models.py').read_text())
    before=next(n for n in old.body if isinstance(n,ast.ClassDef)and n.name=='CoilSupply')
    after=next(n for n in new.body if isinstance(n,ast.ClassDef)and n.name=='CoilSupply')
    method = next(n for n in after.body if isinstance(n, ast.AnnAssign) and n.target.id == 'cooling_method')
    shared = next(item for item in method.annotation.slice.elts if item.value == 'shared_hydronic_generation_dispatch')
    method.annotation.slice.elts.remove(shared)
    validator = next(n for n in after.body if isinstance(n, ast.FunctionDef) and n.name == 'source_route')
    guard = validator.body.pop(0)
    assert isinstance(guard, ast.If) and not guard.orelse
    assert ast.unparse(guard.test) == "self.cooling_method == 'shared_hydronic_generation_dispatch'"
    assert ast.dump(before,include_attributes=False)==ast.dump(after,include_attributes=False)
