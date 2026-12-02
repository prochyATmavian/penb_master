"""Authored 51/52 operands, independent energy/root and attained-state checks."""
import math
from copy import deepcopy
import pytest
from backend import penb_extract_adiabatic as ac,penb_humidity_path as moisture
from backend import penb_detailed_heat_recovery as hr,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_heat_recovery import spec as hr_spec


def spec(**updates):
    r=dict(method=ac.METHOD,source_basis=BASIS,physical_evaporator_id='EA1',efficiency=.9,efficiency_basis=BASIS,
        maximum_evaporation_kg_h=10.,rating_basis=BASIS,operation_fraction=1.,operation_basis=BASIS,
        required_supply_distribution_inlet_temperature_c=23.,distribution_temperature_requirement_basis=BASIS,
        wet_bulb_method='ASHRAE_SI_liquid_energy_equation_with_ISO52016_saturation_iterated',psychrometric_basis=BASIS,
        position='after_distribution_and_any_upstream_ETA_fan_before_same_HR',position_basis=BASIS,
        temperature_symbols_interpretation='printed51_distribution_state_no_upstream_extract_fan_heat',
        auxiliary_energy_boundary='extract_adiabatic_auxiliary_already_in_same_unit87_not_added_again',
        existing_auxiliary_allocation_kwh=.001,auxiliary_basis=BASIS,
        water_boundary='actual_external_evaporated_water_at_ETA_not_extra_room_source_no_liquid_carryover',water_basis=BASIS)
    r.update(updates);return r


def single(raw=None,**updates):
    args=dict(k=0,before_extract_c=26.,before_extract_x=.008,before_supply_c=35.,recovery_efficiency=.7,
        supply_m3_h=100.,extract_m3_h=100.,rho_kg_m3=1.204,cp_kwh_kgk=.000279)
    args.update(updates);return ac.hour(ac.Source.model_validate(raw or spec()),**args)


def test_wetbulb_satisfies_independent_enthalpy_water_equation():
    r=ac.wet_bulb(26.,.008);w=r['temperature_c'];ws=r['saturation_x']
    hin=1.006*26+.008*(2501+1.86*26)
    hout=1.006*w+ws*(2501+1.86*w)
    assert hout==pytest.approx(hin+(ws-.008)*4.186*w,abs=1e-11)
    assert 0<w<26 and abs(r['energy_equation_residual_kj_kg'])<1e-11
    delta=1e-4;observed=(ac.wet_bulb(26+delta,.008)['temperature_c']-ac.wet_bulb(26-delta,.008)['temperature_c'])/(2*delta)
    assert r['derivative_by_dry_temperature']==pytest.approx(observed,abs=1e-9)


@pytest.mark.parametrize('target,capacity',[(23.,10.),(27.,10.),(23.,.01)])
def test_literal51_52_demand_efficiency_actual_capacity_and_analytic_temperature_derivative(target,capacity):
    raw=spec(required_supply_distribution_inlet_temperature_c=target,maximum_evaporation_kg_h=capacity)
    r=single(raw);wb=ac.wet_bulb(26.,.008);tw=wb['temperature_c'];xs=wb['saturation_x']
    desired=max((target-35)/.7+35,26-.9*(26-tw))
    water=1.204*100*(xs-.008)*(26-desired)/(26-tw)
    real=min(water,capacity);t=26-real/(1.204*100)*((26-tw)/(xs-.008))
    assert r['desired_extract_temperature51_c']==pytest.approx(desired,abs=1e-12)
    assert r['actual_evaporated_water_kg_h']==pytest.approx(real,abs=1e-13)
    assert r['actual_extract_after_temperature_c']==pytest.approx(t,abs=1e-12)
    assert r['actual_extract_after_humidity_ratio_kg_kg']==pytest.approx(.008+real/(1.204*100),abs=1e-15)
    delta=1e-4;a=single(raw,before_extract_c=26+delta);b=single(raw,before_extract_c=26-delta)
    assert r['derivative_by_before_extract_temperature']==pytest.approx((a['actual_extract_after_temperature_c']-b['actual_extract_after_temperature_c'])/(2*delta),abs=1e-8)
    assert r['additional_electricity_kwh']==0.
    assert bool(r['requirements'])==(capacity<water)


@pytest.mark.parametrize('updates',[dict(supply_m3_h=0.),dict(extract_m3_h=0.,before_extract_c=None,before_extract_x=None),dict(recovery_efficiency=0.),dict(before_supply_c=10.)])
def test_off_no_two_sided_flow_or_no_cooling_request_is51b_52b(updates):
    r=single(**updates);assert r['equation']=='51b/52b'and r['actual_evaporated_water_kg_h']==0.


def test_saturation_zero_efficiency_and_below_freezing_are_not_nan_or_invented_phase():
    x=moisture.humidity_ratio(26.,100.,101325.);r=single(before_extract_x=x)
    assert r['actual_evaporated_water_kg_h']==0. and r['actual_extract_after_temperature_c']==26.
    assert single(spec(efficiency=0.))['actual_evaporated_water_kg_h']==0.
    r=single(spec(required_supply_distribution_inlet_temperature_c=0.),before_extract_c=1.,before_extract_x=0.)
    assert r['requirements']==['extract_adiabatic_liquid_wet_bulb_domain_required']


def recovery_spec():
    return hr_spec(nominal_temperature_effectiveness=.7,
        air_boundary='normative_M5_ports_tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed')


def apply(raw):
    d=raw['devices'][0];d['heat_recovery']=recovery_spec();d['extract_adiabatic_cooling']=spec()
    d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    d['auxiliary_ventilation_electricity_kwh']=[.002]*8760
    return raw


@pytest.mark.parametrize('fault',['no_HR','controlled_HR','dry_exterior','frost','auxiliary','runtime','role'])
def test_missing_source_incompatible_boundary_runtime_role_or_duplicate_auxiliary_rejects(fault):
    _,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if fault=='no_HR':d['heat_recovery']=None
    elif fault=='controlled_HR':d['heat_recovery'].update(heat_recovery_control='controlled_bypass',controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required')
    elif fault=='dry_exterior':d['heat_recovery']['air_boundary']='tight_core_all_outdoor_no_internal_leakage_recirculation_moisture_transfer_or_condensate'
    elif fault=='frost':d['heat_recovery']['frost_protection'].update(method='INDIRECT_BYPASS',minimum_outdoor_temperature_c=None,maximum_outdoor_temperature_c=None,indirect_limit_interpretation='printed48c')
    elif fault=='auxiliary':d['extract_adiabatic_cooling']['existing_auxiliary_allocation_kwh']=.003
    elif fault=='runtime':d['extract_adiabatic_cooling']['operation_fraction']=.5
    else:raw['role']='classification'
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_actual_core_water_source_is_external_extract_and_same_fan_auxiliary_once():
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));p=models.AnnualDetailedAHU.model_validate(raw)
    weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=35.))
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={'Z1':26.,'Z2':26.,'Z3':26.},previous={'Z1':.008,'Z2':.008,'Z3':.008},weather=weather)
    u=r['units']['U1'];a=u['heat_recovery']['extract_adiabatic_cooling'];book=r['device_air_books']['U1']
    assert a['actual_evaporated_water_kg_h']>0 and not a['requirements']
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert book['actual_extract_total_water_after_HR_kg_h']==pytest.approx(book['previous_return_water_kg_h']+a['actual_evaporated_water_kg_h'])
    assert u['auxiliary_ventilation_electricity_kwh']==.002
    assert u['total_fan_electricity_kwh']==pytest.approx((47+48)*800/3600000)
    assert r['rooms']['Z1']['actual_supply_humidity_ratio_kg_kg']==pytest.approx(u['actual_supply_humidity_ratio_kg_kg'])


@pytest.mark.parametrize('kind',['plate','rotary','loop','OTHER'])
def test_each_current_NOCTRL_recovery_consumes_same_evaporated_return_water(kind):
    from backend import penb_rotary_heat_recovery as rotary,penb_liquid_loop_recovery as loop,penb_other_heat_recovery as other
    from test_penb_rotary_heat_recovery import spec as rotor_spec
    from test_penb_liquid_loop_recovery import spec as loop_spec
    from test_penb_other_heat_recovery import spec as other_spec
    cls,raw,producer=hr.Source,recovery_spec(),hr.hour
    if kind=='rotary':
        cls,raw,producer=rotary.Source,rotor_spec(),rotary.hour
        raw['air_boundary']='normative_M5_ports_no_dry_air_cross_leakage_carryover_or_purge_exterior_exhaust_phase_not_claimed'
    elif kind=='loop':
        cls,raw,producer=loop.Source,loop_spec(),loop.hour
        raw['air_boundary']='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed'
    elif kind=='OTHER':cls,raw,producer=other.Source,other_spec(),other.hour
    raw['nominal_temperature_effectiveness']=.7
    args=dict(k=0,outdoor_c=35.,before_temperature_c=35.,before_x=.008,return_temperature_c=26.,return_x=.008,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=.02,rho_kg_m3=1.204,cp_kwh_kgk=.000279,
        required_upstream_c=23.,extract_adiabatic_cooling=ac.Source.model_validate(spec()))
    if kind=='rotary':args['outdoor_x']=.008
    r=producer(cls.model_validate(raw),**args);e=r['extract_adiabatic_cooling']
    assert e['actual_evaporated_water_kg_h']>0
    assert r['extract_before_recovery_humidity_ratio_kg_kg']==e['actual_extract_after_humidity_ratio_kg_kg']
    outgoing=r['normative_total_exhaust_water_ratio_kg_kg_dry']*1.204*100
    assert outgoing+r['water_transfer_kg_h']==pytest.approx(.008*1.204*100+e['actual_evaporated_water_kg_h'],abs=1e-12)
    assert abs(r['dry_reference_heat_exchange_residual_kwh'])<1e-12


def test_generation85_feedback_derivative_includes_actual_wet_bulb_and52_capacity():
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=35.))
    args=dict(k=0,temperatures={'Z1':26.,'Z2':26.,'Z3':26.},previous={'Z1':.008,'Z2':.008,'Z3':.008},weather=weather)
    a=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    args['temperatures']['Z1']+=.0001;b=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    observed=-(b['recipient_convective_heat_w']-a['recipient_convective_heat_w'])/.0001
    assert a['own_room_heat_feedback_coefficient_w_k']==pytest.approx(observed,abs=2e-6)


def test_upstream_extract_fan_heat_is_never_silently_substituted_for_printed51_distribution_state():
    raw=recovery_spec();raw['extract_upstream_fan_air_heat_fraction']=.5
    args=dict(k=0,outdoor_c=35.,before_temperature_c=35.,before_x=.008,return_temperature_c=26.,return_x=.008,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=.02,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=23.)
    with pytest.raises(ValueError,match='Tištěná51'):hr.hour(hr.Source.model_validate(raw),**args,extract_adiabatic_cooling=ac.Source.model_validate(spec()))
    s=ac.Source.model_validate(spec(temperature_symbols_interpretation='source_declared51_52_on_actual_after_fan_state_normative_review_required'))
    r=hr.hour(hr.Source.model_validate(raw),**args,extract_adiabatic_cooling=s);e=r['extract_adiabatic_cooling']
    assert e['actual_extract_before_temperature_c']==pytest.approx(26+.01/(1.204*100*.000279))
    assert e['after_fan_51_interpretation_review_required']and r['extract_upstream_fan_air_heat_kwh']==.01
    assert abs(r['dry_reference_heat_exchange_residual_kwh'])<1e-12


def test_absent_option_preserves_complete_old_source_hour_and_serialization():
    import importlib.util
    from pathlib import Path
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before39-penb_detailed_ahu_core.py')
    sp=importlib.util.spec_from_file_location('backend._before39_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,_=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert 'extract_adiabatic_cooling'not in p.devices[0].model_dump(mode='json')
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


def test_API_exposes_source_without_mutating_any_project():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        r=client.get('/api/penb/pipeline/schema');assert r.status_code==200 and ac.METHOD in r.text


@pytest.fixture(scope='module')
def executed():
    from backend import epb_building,penb_active_composition as composition,penb_active_coupling as coupling
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');phys=compiled['actual'].model_dump(mode='json')
    for z in phys['zones']:
        for h in z['hours']:h['temperature_c']=35.
    physical=epb_building.Building.model_validate(phys);compiled['actual']=physical;p=apply(raw['ahu']['actual'])
    p['physical_input_sha256']=composition.physical_sha(physical);p['outdoor_relative_humidity_percent']=[20.]*8760
    d=p['devices'][0];d['supply_target_temperature_c']=[26.]*8760
    d['extract_adiabatic_cooling']['required_supply_distribution_inlet_temperature_c']=26.
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_native_year_water_carrier_and_source_integrity(executed):
    from backend import penb_active_acceptance as acceptance
    cfg,compiled,active,r=executed;rows=r['current_ahu_result']['detailed_device_records']['U1']
    assert len(rows)==8760 and sum(h['heat_recovery']['extract_adiabatic_cooling']['actual_evaporated_water_kg_h']for h in rows)>0
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    assert r['systems']['end_uses']['ventilation']==pytest.approx(((47+48)*800/3600000+.002)*8760,abs=1e-7)
    assert r['systems']['end_uses']['humidity']==0.
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_PDF_and_fresh_no_gain_preserve_evaporator_water_and_same_auxiliary(executed):
    import json,os
    from pathlib import Path
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    note=pdf.active_ahu_extract_adiabatic_note(row);assert 'Nepřímé adiabatické chlazení odvodu51/52'in note
    a=row['extract_adiabatic_cooling']['annual'];assert a['actual_evaporated_water_kg_h']>0 and a['additional_electricity_kwh']==0.
    assert a['existing_auxiliary_allocation_kwh']==pytest.approx(.001*8760)
    bad=deepcopy(row);bad['extract_adiabatic_cooling']['annual']['actual_evaporated_water_kg_h']+=1.
    with pytest.raises(ValueError):pdf.active_ahu_extract_adiabatic_note(bad)
    if os.environ.get('REBUILD_CAPTURE_EXTRACT_G')=='1':
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-extract-adiabatic-G-source.json').write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)

