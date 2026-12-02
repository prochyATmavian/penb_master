"""Own pump units, printed88b and allocated (not additional) fan89."""
import pytest
from backend import penb_liquid_loop_recovery as loop,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_heat_recovery import spec as plate_spec
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def spec(**updates):
    raw=plate_spec();raw.update(method=loop.METHOD,recovery_type='PUMP_CIRC',specific_pump_energy=.03,specific_pump_energy_unit='Wh/m3',specific_pump_energy_basis=BASIS,
        maximum_recovery_output_kw=5.,maximum_recovery_output_basis=BASIS,minimum_pump_part_load=.5,part_load_basis=BASIS,
        pump_enabled=True,enabled_schedule_basis=BASIS,auxiliary_boundary='printed88b_signed_Q77_actual_supply_volume_no_second_operating_fraction',
        zero_flow_and_standby_boundary='printed88b_zero_at_zero_supply_volume_standby_is_separate_source_controls',
        stopped_and_motor_heat_boundary='source_declared_no_transfer_when_pump_disabled_motor_heat_outside_treated_air',stopped_and_motor_heat_basis=BASIS,
        air_boundary='two_air_streams_coupled_only_by_liquid_no_dry_air_cross_leak_or_external_condensate_drain')
    raw.update(updates)
    if raw['heat_recovery_control']=='controlled_liquid_loop':raw['loop_temperature_control_interpretation']='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required'
    return raw


def allocation(**updates):
    raw=dict(method=loop.PRESSURE_METHOD,source_basis=BASIS,recovery_design_pressure_drop_SUP_plus_ETA_pa=300.,
        supply_design_pressure_pa=400.,extract_design_pressure_pa=600.,pressure_basis=BASIS,
        electricity_boundary='already_owned_SUP_plus_ETA_fan72_electricity_excludes_aux87_no_second_purchased_energy')
    raw.update(updates);return raw


def single(raw=None,**updates):
    args=dict(k=0,outdoor_c=10.,before_temperature_c=10.,before_x=.003,return_temperature_c=20.,return_x=.006,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    args.update(updates);return loop.hour(loop.Source.model_validate(raw or spec()),**args)


def apply(raw,**updates):
    d=raw['devices'][0];d['heat_recovery']=spec(**updates);d['heat_recovery_fan_pressure_allocation']=allocation()
    d['unit_air_boundary']='all_outdoor_tight_liquid_loop_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    return raw


def test_88b_own_units_and_partload_exponent_are_not_a_thousandfold_default_guess():
    r=single();expected=100*.03/1000*.5**2.5
    assert r['pump_auxiliary_electricity88b_kwh']==pytest.approx(expected,abs=1e-15)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(100*1.204*.000279*3)
    other=single(spec(specific_pump_energy_unit='kWh/m3'))
    assert other['pump_auxiliary_electricity88b_kwh']==pytest.approx(expected*1000)
    r=single(spec(maximum_recovery_output_kw=.15))
    ratio=(100*1.204*.000279*3)/.15
    assert r['pump_auxiliary_electricity88b_kwh']==pytest.approx(100*.03/1000*ratio**2.5)


def test_cooling88b_keeps_the_printed_signed_heat_and_minimum_not_an_unstated_abs():
    r=single(outdoor_c=30.,before_temperature_c=30.)
    assert r['signed_recovery_part_load']<0 and r['literal88b_signed_cooling_uses_minimum_part_load']
    assert r['actual_pump_part_load88b']==.5
    assert r['pump_auxiliary_electricity88b_kwh']==pytest.approx(100*.03/1000*.5**2.5)


def test_disabled_loop_and_source_capacity_are_not_hidden_heat_or_clipped_nominal_outputs():
    r=single(spec(pump_enabled=False));assert r['signed_recovered_total_heat77_kwh']==r['pump_auxiliary_electricity88b_kwh']==0.
    r=single(spec(maximum_recovery_output_kw=.01))
    assert 'liquid_loop_actual_transfer_exceeds_own_maximum_recovery_output'in r['requirements']
    assert r['signed_recovered_total_heat77_kwh']>.01
    r=single(supply_m3_h=0.);assert r['pump_auxiliary_electricity88b_kwh']==0.


def test_controlled_liquid_loop_uses_explicit_temperature_interpretation_and_actual_heat_load():
    r=single(spec(heat_recovery_control='controlled_liquid_loop'),required_upstream_c=11.5)
    assert r['selected_upstream_temperature_c']==11.5 and r['controlled39_or_indirect48_interpretation_review_required']
    assert abs(r['heat_exchange_residual_kwh'])<1e-14


def test_89_is_the_same_existing_two_fan_budget_subset_and_never_auxiliary_or_new_energy():
    r=loop.fan_allocation(loop.FanPressureAllocation.model_validate(allocation()),existing_fan_electricity_kwh=.2)
    assert r['allocated_recovery_fan_electricity89_kwh']==pytest.approx(.06)
    assert r['remaining_fan_electricity_kwh']==pytest.approx(.14)and r['additional_purchased_electricity_kwh']==0.
    with pytest.raises(ValueError):loop.FanPressureAllocation.model_validate(allocation(recovery_design_pressure_drop_SUP_plus_ETA_pa=1200.))


@pytest.mark.parametrize('kind',['plate','rotor','liquid'])
def test_current89_works_for_each_physical_recovery_without_changing_either_fan(kind):
    from test_penb_detailed_heat_recovery import apply as plate_apply
    from test_penb_rotary_heat_recovery import apply as rotor_apply
    physical,p,s=source();raw=p.model_dump(mode='json');{'plate':plate_apply,'rotor':rotor_apply,'liquid':apply}[kind](raw)
    raw['devices'][0]['heat_recovery_fan_pressure_allocation']=allocation();p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];a=u['heat_recovery']['fan_pressure_allocation89']
    assert a['allocated_recovery_fan_electricity89_kwh']==pytest.approx(.3*(47+48)*800/3600000)
    assert u['total_fan_electricity_kwh']==pytest.approx((47+48)*800/3600000)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.mark.parametrize('fault',['missing_unit','missing_capacity','wrong_core','pressure_without_recovery','wrong_fan_pressure'])
def test_no_missing_units_inferred_rating_or_pressure_inconsistency(fault):
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if fault=='missing_unit':d['heat_recovery'].pop('specific_pump_energy_unit')
    elif fault=='missing_capacity':d['heat_recovery'].pop('maximum_recovery_output_kw')
    elif fault=='wrong_core':d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    elif fault=='pressure_without_recovery':
        d.pop('heat_recovery');d['unit_air_boundary']='all_outdoor_no_AHU_internal_leakage_recirculation_recovery_or_ground_preheater'
    else:
        from test_penb_ahu_fan_products import product,control
        d['fan_operating_control']=control('CONST_PRES')
        d['supply_fan'].pop('per_fan_specific_power_ws_m3');d['extract_fan'].pop('per_fan_specific_power_ws_m3')
        d['supply_fan']['product_performance']=product('CONST_PRES',nominal_AHU_flow_m3_h=100.);d['extract_fan']['product_performance']=product('CONST_PRES',nominal_AHU_flow_m3_h=100.)
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_None_keeps_the_complete_before29_source_hour():
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before29-penb_detailed_ahu_core.py'
    sp=importlib.util.spec_from_file_location('backend._before29_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,s=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


@pytest.fixture(scope='module')
def executed():
    from backend.penb_active_systems import ActiveSystems
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'])
    raw['ahu']['actual']['devices'][0]['auxiliary_ventilation_electricity_kwh']=[.01]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_native_year_coil_carrier_pump_and_fans_are_derived_once_from_same_source(executed):
    cfg,compiled,active,r=executed;eta=.3*(48/47)**.4;tr=(44*20+4*10)/48;ts=10+eta*(tr-10)
    heat=1.204*47*.000279*(20-ts)*8760;aux=47*.03/1000*.5**2.5*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(heat,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+heat)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(((47+48)*800/3600000+.01)*8760+aux,abs=1e-8)
    p=acceptance.evaluate(cfg,compiled,r);assert p['verified'],p


def test_G_PDF_and_no_gain_show_pump_and_same_fan_allocation_without_second_purchase(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;t=reporting.systems_table(dict(cases={'actual':r}),closed());row=t['active_AHU'][0];h=row['heat_recovery']
    assert h['method']==loop.METHOD and h['annual']['pump_auxiliary_electricity88b_kwh']>0
    assert h['fan_pressure_allocation89']['annual_allocated_fan_electricity_kwh']==pytest.approx(.3*(47+48)*800/3600000*8760)
    text=pdf.active_ahu_heat_recovery_note(row);assert 'Wh/m³'in text and 'čerpadla'in text and 'další dodanou energii'in text
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)


def test_public_schema_has_loop_pump_units_and_own_pressure89_source():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        response=client.get('/api/penb/pipeline/schema');assert response.status_code==200
        assert loop.METHOD in response.text and loop.PRESSURE_METHOD in response.text and 'specific_pump_energy_unit'in response.text


@pytest.mark.parametrize('field',['specific_pump_energy','maximum_recovery_output_kw','pressure','numeric_airflow','non_boolean_switch'])
def test_semantic_pump_switch_does_not_allow_boolean_numeric_operands(field):
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if field=='pressure':d['heat_recovery_fan_pressure_allocation']['supply_design_pressure_pa']=True
    elif field=='numeric_airflow':d['network']['actual_supply_duct_inlet_m3_h'][0]=True
    elif field=='non_boolean_switch':d['heat_recovery']['pump_enabled']=1
    else:d['heat_recovery'][field]=True
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_89_design_pressures_match_own_controlled_product_before_any_year_runs():
    from test_penb_ahu_fan_products import product,control
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['fan_operating_control']=control('CONST_PRES')
    for side,pressure in [('supply',400.),('extract',600.)]:
        d[side+'_fan'].pop('per_fan_specific_power_ws_m3')
        d[side+'_fan']['product_performance']=product('CONST_PRES',nominal_AHU_flow_m3_h=100.,design_pressure_pa=pressure)
    models.AnnualDetailedAHU.model_validate(raw)
    d['heat_recovery_fan_pressure_allocation']['supply_design_pressure_pa']=410.
    with pytest.raises(ValueError,match='odlišný návrhový tlak'):models.AnnualDetailedAHU.model_validate(raw)


def test_G_89_rejects_a_second_or_mismatched_purchase_of_the_same_fan_energy(executed):
    from copy import deepcopy
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    cfg,compiled,active,r=executed;t=reporting.systems_table(dict(cases={'actual':r}),closed());row=deepcopy(t['active_AHU'][0])
    row['heat_recovery']['fan_pressure_allocation89']['additional_purchased_electricity_kwh']=1.
    with pytest.raises(ValueError,match='89'):pdf.active_ahu_heat_recovery_note(row)
    row['heat_recovery']['fan_pressure_allocation89']['additional_purchased_electricity_kwh']=0.
    row['heat_recovery']['fan_pressure_allocation89']['annual_allocated_fan_electricity_kwh']+=1.
    with pytest.raises(ValueError,match='89'):pdf.active_ahu_heat_recovery_note(row)
