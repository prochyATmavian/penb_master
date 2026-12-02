"""Source-first composition witnesses; never a whole-PENB/vendor acceptance.

The joint-year test actually solves9504 native inputs. Additional finite
dispatch tests consume its current physical/thermal source and explicitly
authored service operands, without pretending a changed lighting schedule was
thermally recompiled. Expected values predate this file and use Fraction.
"""
from copy import deepcopy
from fractions import Fraction as F
import gzip,hashlib,json,math
from pathlib import Path

import pytest

from backend import epb_building,penb_active_ahu_annual as AHU
from backend import penb_active_composition as composition,penb_active_coupling as coupling
from backend import penb_active_acceptance as integrity,penb_active_systems as design
from backend import penb_pipeline_services as main,penb_chp_annual as CHP
from backend import penb_pv_accounting
from backend.penb_assessment_models import Generator,HotWater,Photovoltaic
from test_penb_active_ahu_annual import native,profile,basis,coil,steam_parameters
from test_penb_assessment import service_fixture
from test_penb_chp_annual import profile as chp_profile
from test_penb_chp_national import policy as chp_policy
from test_penb_pipeline_technologies import profile as cooling_profile,controls
from test_penb_pv15316_integration import selected_pv
from test_penb_battery_book import spec as battery_spec

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28/combinations'
TARGET_SHA='6e964b9400baddb5e2b318cfadd67cc6bf81fee8874d4b08f23251f3d2e9fca0'


def dump(name,value):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/name).write_text(json.dumps(composition.plain(value),ensure_ascii=False,sort_keys=True,indent=2)+'\n')


def source(*,dhw=True,steam=False,wet=False,infiltration=.1,pump=False,role='actual'):
    physical,services=native();cfg,_,_=service_fixture()
    for h in physical.zones[0].hours:
        h.airflow_m3_h=100.+100.*infiltration
        if wet:
            h.temperature_c=30.;h.heating_enabled=True;h.cooling_enabled=True
            h.heating_setpoint_c=26.;h.cooling_setpoint_c=26.
    if wet:
        physical.zones[0].heating_capacity_w=10000.;physical.zones[0].cooling_capacity_w=10000.
        physical.zones[0].initial_temperature_c=26.
    physical=epb_building.Building.model_validate(physical.model_dump(mode='python'))
    use=next(iter(cfg.zones.values())).model_copy(deep=True)
    use.residential=False;use.mechanical_ventilation=True;use.infiltration_air_changes=infiltration;use.fan_count=2
    cfg.zones={'Z1':use}
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.95,distribution_efficiency=1.,emission_efficiency=1.,
        auxiliary_active_w=0.,recoverable_distribution_fraction=0.)
    if pump:
        from backend.penb_auxiliary import Auxiliary
        cfg.heating.auxiliary_input=Auxiliary(source_basis=basis('authored-20W-AHU-only-pump'),
            pump_rated_power_w=20.,pump_power_basis='unregulated_rated',pump_control_factor=1.,
            regulation_power_w=0.,other_power_w=0.,operating_fraction=1.,operation='when_service_demand')
    cfg.hot_water=HotWater(enabled=dhw,hot_c=60.,cold_c=10.,storage_l=0.,storage_loss_wh_l_day=0.,
        pipe_length_m=0.,pipe_loss_wh_m_day=0.,generator=Generator(kind='boiler',carrier='gas',performance=.95,
            distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.,recoverable_distribution_fraction=0.))
    meta=services['zones']['Z1'];meta.update(lighting_kwh=[.01]*8760,reference_lighting_kwh=[.01]*8760,
        dhw_l=[3600/(4.18*50)]*2+[0.]*8758 if dhw else [0.]*8760)
    services.update(other_electricity_kwh=[0.]*8760,pv_irradiation_w_m2=[0.]*8760)
    opts=dict(unrecovered_flow_m3_h=[100.*infiltration]*8760,auxiliary_electricity_kwh=[0.]*8760,
        heating_coil_position='before_humidifier',heating_coil_position_basis=basis('heater-before-steam'))
    if steam:opts.update(steam_parameters(),maximum_zone_rh_percent=[100.]*8760)
    if wet:opts.update(supply_target_temperature_c=[18.]*8760,maximum_zone_rh_percent=[40.]*8760,
        cooling_coil=coil(minimum_fluid_inlet_c=[4.]*8760).model_dump(mode='json'),
        dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=basis('external-gas-reheat-humidity-purpose'))
    raw=profile(physical,services,**opts).model_dump(mode='json')
    if role!='actual':
        raw['role']=role;z=raw['zones'][0]
        z.update(sensible_recovery_efficiency=.3,moisture_recovery_efficiency=.2,
            reference_annual_heating_recovery_efficiency=.3,reference_annual_moisture_recovery_efficiency=.2,
            reference_recovery_parameter_basis=basis('separate-legal-annual-reference-parameters'),
            reference_hourly_recovery_method_basis=basis('explicit-role-candidate-hourly-predictor-not-national-acceptance'))
        if steam:z['steam_generation'].update(performance=dict(method='264-2020-Annex1-Table1-electric-steam-reference',
            role=role+'_reference',technology='electric_electrode_or_resistance_steam',carrier_selection_basis=basis('reference-electric-carrier')),
            energy_method=dict(method='source-declared-useful-output-to-electricity-input-ratio',
                useful_output_definition='ISO52016-produced-steam-latent-effect',
                input_definition='generator_electricity_including_declared_integrated_auxiliaries',
                definition_basis=basis('explicit-reference-ISOlatent-over-.70-boundary')))
    compressor=cooling_profile(physical,services).compressor if wet else None
    if compressor is not None:
        # The selected product explicitly permits the required4C fluid at30C
        # ambient; the old5C minimum is a different product boundary.
        compressor.minimum_outlet_c=4.
    coilmap=dict(zone_id='Z1',source_basis=basis('external-coil-source'),heating_distribution_efficiency=1.,
        heating_distribution_basis=basis('useful-heater-port-no-second-emission-loss'),heating_source='building_heating_plant',
        cooling_method='EN16798-13-demand-following-air-compressor' if wet else 'absent_no_cooling_or_dehumidification',
        cooling_source=compressor.model_dump(mode='json') if wet else None,reference_seasonal_eer=None,
        cooling_control='enabled_interval_request_following_f_op_1_no_heat_reuse',cooling_control_basis=basis('source-demand-following-control'),
        cooling_distribution_efficiency=1.,cooling_emission_efficiency=1.,cooling_network_basis=basis('coil-only-no-terminal-duplication'),
        external_cooling_controls=controls(False) if wet else {**controls(False),'control_powers_kw':[]})
    active=design.ActiveSystems.model_validate(dict(method=design.METHOD,ahu={role:raw},coil_supplies={role:[coilmap]}))
    compiled=dict(actual=physical,services=deepcopy(services),configuration_sha256=integrity.digest(cfg.model_dump(mode='json')),
        pipeline_active_systems=active.model_dump(mode='json'),pipeline_active_original_services=deepcopy(services))
    return cfg,compiled,active


def attach_CHP(active,physical,services,*,capacity=4.,backup=False,role='actual'):
    raw=chp_profile(physical,services,net=True,role=role).model_dump(mode='json')
    raw.update(availability=[True]*8760,heat_service_priority=['dhw','heating','humidity'])
    p=raw['profile'];p.update(minimum_continuous_thermal_output_kw=.0001,location='EXT',recoverable_zone_id=None)
    p['standby'].update(standing_heat_loss_kw=0.,pilot_thermal_input_kw=0.,auxiliary_power_kw=0.)
    for name,power in [('chp100_sup0',capacity/2),('chp100_sup100',capacity)]:
        p[name].update(thermal_output_kw=power,electric_output_kw=power/2,thermal_efficiency=.6,electric_efficiency=.3,
            auxiliary_power_kw=None,overall_net_efficiency=None)
    result=active.model_copy(deep=True);result.chp={role:CHP.AnnualCHP.model_validate(raw)}
    result.chp_national={role:chp_policy().model_copy(update={'assessment_role':role})}
    result.chp_backup={role:design.CHPBackup(heating='base_heating_source' if backup else 'absent',
        humidity='base_heating_source' if backup else 'absent',dhw='base_DHW_source' if backup else 'absent',
        source_basis=basis('explicit-installed-backup' if backup else 'explicit-absent-backup'))}
    return design.ActiveSystems.model_validate(result.model_dump(mode='json'))


def test_reference_chp_replays_with_its_own_ventilation_electrical_load():
    from backend.penb_project_adapter import reference_service_flows

    role='classification'
    cfg,compiled,active=source(dhw=False,role=role)
    services=compiled['services']
    services['zones']['Z1']['reference_outdoor_flow_m3_h']=[50.]*8760
    compiled['pipeline_active_original_services']=deepcopy(services)
    profile=active.ahu[role].model_copy(update={'services_sha256':integrity.digest(services)})
    active=active.model_copy(update={'ahu':{role:profile}})
    active=attach_CHP(active,compiled['actual'],services,backup=True,role=role)
    _,_,_,result,proof=solve(cfg,compiled,active,role=role)
    book=result['systems']
    assert proof['verified']
    assert book['CHP_annual_physical']['services_sha256']==integrity.digest(reference_service_flows(services))
    assert book['reference_ventilation_fan_audit']['Z1']['profile_peak_flow_m3_h']==50.


def solve(cfg,compiled,active,*,role='actual'):
    compiled=deepcopy(compiled);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled,
        is_reference=role!='actual',reference_purpose=None if role=='actual' else role)
    proof=integrity.evaluate(cfg,compiled,result,reference=role!='actual',purpose=None if role=='actual' else role)
    assert proof['verified'],proof
    return cfg,compiled,active,result,proof


@pytest.fixture(scope='module')
def joint():
    cfg,compiled,active=source();active=attach_CHP(active,compiled['actual'],compiled['services'])
    value=solve(cfg,compiled,active);result=value[3]
    # Exact native bytes, not sorted reporting JSON, preserve nested map order.
    (OUT/'joint-native-input.json.gz').write_bytes(gzip.compress(result['physical_input'].model_dump_json().encode(),mtime=0))
    (OUT/'joint-source-design.json.gz').write_bytes(gzip.compress(active.model_dump_json().encode(),mtime=0))
    dump('joint-year-summary.json',dict(thermal_hours=result['thermal']['hours_calculated'],
        moisture_steps=result['current_ahu_result']['zones']['Z1']['moisture_steps'],
        AHU=result['current_ahu_result']['zones']['Z1']['annual'],CHP=result['systems']['CHP_annual_physical']['annual'],
        delivered=result['systems']['annual_delivered_kwh'],end_uses=result['systems']['end_uses'],
        proof=value[4],normative_reference_accepted=False,vendor_comparison=False,can_issue=False))
    return value


def test_targets_are_frozen_before_composition_tests():
    path=OUT/'independent-targets-before-tests001.json'
    assert hashlib.sha256(path.read_bytes()).hexdigest()==TARGET_SHA
    assert json.loads(path.read_text())['production_modules_imported'] is False


def test_joint_9504_native_AHU_CHP_and_simultaneous_DHW_matches_independent_heat_targets(joint):
    cfg,compiled,active,r,proof=joint;target=json.loads((OUT/'independent-targets-before-tests001.json').read_text())['dry_joint']
    assert r['thermal']['hours_calculated']==8760 and r['thermal']['warmup_hours']==744
    assert r['current_ahu_result']['zones']['Z1']['moisture_steps']==9504
    assert r['thermal']['annual_heating_need_kwh']==pytest.approx(float(F(target['room_H_annual_kwh'])),abs=1e-6)
    assert r['current_ahu_result']['zones']['Z1']['annual']['served_heating_kwh']==pytest.approx(float(F(target['AHU_H_annual_kwh'])),abs=1e-6)
    book=r['systems']['CHP_annual_physical']
    for field,t in [('useful_heat_output_kwh','CHP_annual_heat_kwh'),('fuel_input_lhv_kwh','CHP_annual_fuel_kwh'),
                    ('usable_NET_electricity_kwh','CHP_annual_NET_kwh')]:
        assert book['annual'][field]==pytest.approx(float(F(target[t])),abs=1e-6)
    assert book['hourly'][0]['heat_by_service_kwh']['dhw']==pytest.approx(1.)
    assert book['hourly'][0]['heat_by_service_kwh']['heating']==pytest.approx(float(F(target['total_H_kwh_per_hour'])))
    assert book['annual']['backup_heat_required_kwh']==0.
    assert r['systems']['carrier_end_uses_kwh']['gas']['dhw']>0
    assert proof['source_book_recomputed'] and not proof['whole_PENB_accepted']


def test_CHP_capacity_limit_requires_declared_backup_and_converts_backup_once(joint):
    cfg,compiled,_,r,_=joint;physical=r['physical_input'];services=compiled['services']
    limited=attach_CHP(joint[2],physical,services,capacity=.1)
    with pytest.raises(ValueError,match='unserved dhw heat.*explicitly installed'):
        main.calculate(r['thermal'],services,cfg,case=physical,active_systems=limited,ahu_result=r['current_ahu_result'])
    limited=attach_CHP(limited,physical,services,capacity=.1,backup=True)
    out=main.calculate(r['thermal'],services,cfg,case=physical,active_systems=limited,ahu_result=r['current_ahu_result'])
    book=out['CHP_annual_physical'];h=book['hourly'][0]
    assert h['heat_by_service_kwh']['dhw']==pytest.approx(.1)
    assert h['backup_by_service_kwh']['dhw']==pytest.approx(.9)
    assert h['backup_by_service_kwh']['heating']==pytest.approx(float(F('.201958')))
    assert out['carriers']['gas']==pytest.approx(book['annual']['fuel_input_lhv_kwh']+
        math.fsum(book['annual_backup_by_service_kwh'].values())/.95)
    assert all(abs(h['electric_bus_balance_residual_kwh'])<1e-12 for h in book['hourly'])
    dump('limited-CHP-backup-summary.json',dict(first_hour=h,annual=book['annual'],annual_backup=book['annual_backup_by_service_kwh'],
        source_declaration=limited.chp_backup['actual'],can_issue=False))


def test_only_AHU_heater_still_operates_external_service_pump():
    cfg,compiled,active=source(dhw=False,infiltration=0.,pump=True)
    *_,r,proof=solve(cfg,compiled,active)
    assert r['thermal']['annual_heating_need_kwh']==pytest.approx(0.,abs=1e-6)
    assert r['current_ahu_result']['zones']['Z1']['annual']['served_heating_kwh']>1000.
    assert r['systems']['auxiliary_by_end_use_kwh']['heating']==pytest.approx(175.2)
    assert r['systems']['auxiliary_input_audit']['heating']['operating_hours']==8760.
    dump('AHU-only-heater-pump-summary.json',dict(proof=proof,AHU=r['current_ahu_result']['zones']['Z1']['annual'],
        room_H=r['thermal']['annual_heating_need_kwh'],aux=r['systems']['auxiliary_input_audit'],can_issue=False))


@pytest.mark.parametrize('role',['actual','classification','requirement'])
def test_steam_plus_gas_all_roles_keep_own_generation_and_moisture_boundaries(role):
    cfg,compiled,active=source(dhw=False,steam=True,role=role)
    *_,r,proof=solve(cfg,compiled,active,role=role)
    book=r['current_ahu_result'];a=book['zones']['Z1']['annual']
    assert a['steam_electricity_kwh']>0 and a['coil_useful_heat_by_service_kwh']['heating']>0
    assert r['systems']['end_uses']['humidity']==pytest.approx(a['steam_electricity_kwh'])
    assert r['systems']['carrier_end_uses_kwh']['gas']['heating']>0
    assert not book['requirements'] and proof['verified'] and not proof['source_methods_accepted']
    if role!='actual':
        z=active.ahu[role].zones[0]
        assert z.steam_generation.energy_method.useful_output_definition=='ISO52016-produced-steam-latent-effect'
        assert z.reference_annual_moisture_recovery_efficiency==.2
        assert z.steam_generation.performance.role==role+'_reference'
        assert not proof['reference_method_review']['method_accepted']
    dump(role+'-steam-gas-summary.json',dict(role=role,AHU=a,delivered=r['systems']['end_uses'],proof=proof,
        reference_candidate_only=role!='actual',can_issue=False))


@pytest.fixture(scope='module')
def wet_joint():
    cfg,compiled,active=source(dhw=False,wet=True)
    return solve(cfg,compiled,active)


def test_controlled_wet_AHU_routes_cooling_and_external_reheat_to_explicit_humidity_purpose(wet_joint):
    cfg,compiled,active,r,proof=wet_joint
    a=r['current_ahu_result']['zones']['Z1']['annual'];s=r['systems']
    assert a['coil_cooling_by_service_kwh']['humidity']>0
    assert a['coil_cooling_by_service_kwh']['cooling']>0
    assert a['coil_useful_heat_by_service_kwh']['humidity']>0
    assert a['coil_useful_heat_by_service_kwh']['heating']==pytest.approx(0.,abs=1e-6)
    assert a['coil_unallocated_reheat_kwh']==0.
    assert s['carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(a['coil_useful_heat_by_service_kwh']['humidity']/.95)
    assert s['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(r['thermal']['annual_heating_need_kwh']/.95)
    assert s['carrier_end_uses_kwh']['electricity']['humidity']>0
    assert proof['verified'] and not proof['whole_PENB_accepted']
    dump('actual-wet-cooling-DHU-external-reheat-summary.json',dict(AHU=a,services=s['end_uses'],
        carrier_end_uses=s['carrier_end_uses_kwh'],proof=proof,dehumidification_reference_65_accepted=False,can_issue=False))


def test_wet_AHU_and_CHP_share_H_and_humidity_heat_without_an_invented_backup(wet_joint):
    cfg,compiled,active,r,_=deepcopy(wet_joint)
    active=attach_CHP(active,compiled['actual'],compiled['services'])
    current=main.calculate(r['thermal'],compiled['services'],cfg,case=r['physical_input'],active_systems=active,
        ahu_result=r['current_ahu_result'])
    annual=current['CHP_annual_physical'];coil=r['current_ahu_result']['zones']['Z1']['annual']
    assert annual['annual_heat_by_service_kwh']['humidity']==pytest.approx(coil['coil_useful_heat_by_service_kwh']['humidity'])
    assert annual['annual_heat_by_service_kwh']['heating']==pytest.approx(r['thermal']['annual_heating_need_kwh'])
    assert annual['annual']['backup_heat_required_kwh']==0.
    assert annual['annual']['fuel_input_lhv_kwh']==pytest.approx(annual['annual']['useful_heat_output_kwh']/.6)
    assert annual['annual']['usable_NET_electricity_kwh']==pytest.approx(annual['annual']['useful_heat_output_kwh']/2)
    compiled['pipeline_active_systems']=active.model_dump(mode='json');r['systems']=current
    proof=integrity.evaluate(cfg,compiled,r)
    assert proof['verified'],proof
    dump('actual-wet-AHU-CHP-summary.json',dict(proof=proof,CHP=annual['annual'],
        heat_by_service=annual['annual_heat_by_service_kwh'],dehumidification_reference_65_accepted=False,can_issue=False))


def pv_composition(joint,*,battery=False,irradiation=True,lighting=1.):
    cfg,compiled,active,r,_=deepcopy(joint);cfg.hot_water.enabled=False
    services=compiled['services'];services['zones']['Z1']['lighting_kwh']=[lighting]*8760
    services['zones']['Z1']['dhw_l']=[0.]*8760
    services['pv_irradiation_w_m2']=[400. if i%2==0 and irradiation else 0. for i in range(8760)]
    cfg.pv=selected_pv();cfg.pv.accounting_evidence=penb_pv_accounting.AccountingEvidence(method=penb_pv_accounting.METHOD,
        source_basis=basis('explicit-PV-on-same-building'),production_location='on_assessed_building',producer_allocation='only_assessed_building')
    if battery:cfg.pv.battery_subsystem=battery_spec()
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    physical=r['physical_input'];active.ahu['actual'].services_sha256=design.digest(services)
    active.chp['actual'].services_sha256=design.digest(services)
    fresh=composition.predict_ahu(active,cfg,services,physical,r['thermal'],'actual')
    return main.calculate(r['thermal'],services,cfg,case=physical,active_systems=active,ahu_result=fresh)


def test_CHP_then_direct_PV_uses_only_residual_and_does_not_relabel_fuel(joint):
    out=pv_composition(joint);book=out['CHP_annual_physical']
    residual=1.+float(F(2)*F(100)*F(800)/3600/1000)-float(F('.201958')/2)
    pv=out['photovoltaic_source_accounting']['input'] if 'photovoltaic_source_accounting' in out else out['photovoltaic_accounting']['input']
    assert sum(row[0] for row in pv['epb_electricity_kwh'].values())==pytest.approx(residual)
    assert out['hourly'][0]['pv_kwh']==2. and out['hourly'][1]['pv_kwh']==0.
    assert out['hourly'][0]['grid_all_kwh']==pytest.approx(0.)
    assert out['hourly'][1]['grid_all_kwh']==pytest.approx(residual)
    assert out['CHP_PV_composition']['CHP_fuel_is_not_onsite_solar']
    assert book['annual']['fuel_input_lhv_kwh']==pytest.approx(float(F('.201958')*8760/F('.6')))
    dump('CHP-direct-PV-summary.json',dict(residual_per_hour_kwh=residual,first_hours=out['hourly'][:2],
        CHP=book['annual'],source_order=out['CHP_PV_composition'],can_issue=False))


def test_PV_only_battery_charges_from_solar_residual_not_CHP_and_keeps_heat_unchanged(joint):
    out=pv_composition(joint,battery=True);book=out['photovoltaic_battery_subsystem'];r=book['calculation']
    residual=1.+float(F(2)*F(100)*F(800)/3600/1000)-float(F('.201958')/2)
    charge=2.-residual;discharge=charge*.8*.5
    assert r['physical']['hourly'][0]['battery_charge_ac_kwh']==pytest.approx(charge)
    assert r['physical']['hourly'][1]['battery_discharge_ac_kwh']==pytest.approx(discharge)
    assert r['physical']['hourly'][1]['grid_epb_kwh']==pytest.approx(residual-discharge)
    assert r['annual_charge_input_kwh']==pytest.approx(charge*4380)
    assert r['annual_terminal_battery_output_kwh']==pytest.approx(discharge*4380)
    assert r['annual_battery_loss_kwh']==pytest.approx((charge-discharge)*4380)
    assert out['CHP_PV_composition']['source_order']=='CHP_NET_before_PV_then_PV_only_battery'
    assert not out['CHP_PV_composition']['thermal_preheat_feedback_included']
    assert all(h['immersion_kwh']==h['preheat_delivered_kwh']==0. for h in out['hourly'])
    assert out['CHP_annual_physical']['annual']['useful_heat_output_kwh']==pytest.approx(float(F('.201958')*8760))
    dump('CHP-PV-battery-summary.json',dict(expected_residual=residual,expected_charge=charge,expected_output=discharge,
        annual_battery_loss=r['annual_battery_loss_kwh'],annual_charge=r['annual_charge_input_kwh'],
        annual_output=r['annual_terminal_battery_output_kwh'],CHP=out['CHP_annual_physical']['annual'],can_issue=False))


def test_zero_PV_cannot_charge_PV_only_battery_even_with_positive_CHP_generation(joint):
    out=pv_composition(joint,battery=True,irradiation=False,lighting=.01)
    assert out['CHP_annual_physical']['annual']['usable_NET_electricity_kwh']>0
    assert out['CHP_annual_physical']['annual']['physical_grid_export_kwh']>0
    r=out['photovoltaic_battery_subsystem']['calculation']
    assert r['annual_charge_input_kwh']==r['annual_terminal_battery_output_kwh']==r['annual_battery_loss_kwh']==0.


def test_active_sources_refuse_undeclared_thermal_preheater_feedback(joint):
    cfg,compiled,active,r,_=deepcopy(joint);cfg.pv.immersion_kw=1.
    with pytest.raises(ValueError,match='shared current thermal-store loop'):
        main.calculate(r['thermal'],compiled['services'],cfg,case=r['physical_input'],active_systems=active,ahu_result=r['current_ahu_result'])
