"""Prescribed Table4 M5 cut versus optional full dry exhaust physics."""
import importlib.util
from pathlib import Path
import pytest
from backend import penb_detailed_heat_recovery as plate,penb_rotary_heat_recovery as rotor,penb_liquid_loop_recovery as loop
from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_heat_recovery import spec as plate_spec,single as plate_hour
from test_penb_rotary_heat_recovery import spec as rotor_spec,single as rotor_hour
from test_penb_liquid_loop_recovery import spec as loop_spec,single as loop_hour
from test_penb_detailed_ahu_core import source
from test_penb_detailed_ahu_main import context

BOUNDARIES={
 'plate':'normative_M5_ports_tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed',
 'rotor':'normative_M5_ports_no_dry_air_cross_leakage_carryover_or_purge_exterior_exhaust_phase_not_claimed',
 'loop':'normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed'}


def test_Table4_supply_and_energy_do_not_pretend_to_solve_an_unprescribed_exterior_phase():
    raw=plate_spec(nominal_temperature_effectiveness=.7)
    args=dict(outdoor_c=0.,before_temperature_c=0.,return_temperature_c=20.,return_x=.01)
    dry=plate_hour(raw,**args);raw['air_boundary']=BOUNDARIES['plate'];m=plate_hour(raw,**args)
    assert 'recovery_exhaust_condensation_or_ice_method_required'in dry['requirements']
    assert m['requirements']==[]
    assert m['selected_upstream_temperature_c']==dry['selected_upstream_temperature_c']==14.
    assert m['signed_recovered_total_heat77_kwh']==dry['signed_recovered_total_heat77_kwh']
    assert m['heat_exchange_residual_kwh']is None and abs(m['dry_reference_heat_exchange_residual_kwh'])<1e-14
    assert m['extract_after_recovery_temperature_c']is m['extract_after_recovery_humidity_ratio_kg_kg']is None
    assert m['normative_total_exhaust_water_ratio_kg_kg_dry']==.01 and m['exterior_exhaust_physics_claimed']is False
    assert 'recovery_exhaust_condensation_or_ice_method_required'in m['exterior_exhaust_diagnostics']


@pytest.mark.parametrize('kind',['plate','rotor','loop'])
def test_explicit_new_boundary_is_typed_for_each_source_with_unchanged_formal_heat_and_auxiliary(kind):
    spec,run={'plate':(plate_spec,plate_hour),'rotor':(rotor_spec,rotor_hour),'loop':(loop_spec,loop_hour)}[kind]
    raw=spec();physical=run(raw);raw['air_boundary']=BOUNDARIES[kind];modular=run(raw)
    for key in ['selected_upstream_temperature_c','selected_upstream_humidity_ratio_kg_kg','signed_recovered_sensible_heat_kwh','signed_recovered_latent_heat_kwh','signed_recovered_total_heat77_kwh','water_transfer_kg_h']:
        assert modular[key]==physical[key]
    for key in ('rotor_auxiliary_electricity88a_kwh','pump_auxiliary_electricity88b_kwh'):
        if key in physical:assert modular[key]==physical[key]
    assert modular['exterior_exhaust_physics_claimed']is False


def test_source_applicability_supply_phase_and_available_water_constraints_remain_required():
    raw=plate_spec(nominal_temperature_effectiveness=.9);raw['air_boundary']=BOUNDARIES['plate']
    r=plate_hour(raw,outdoor_c=30.,before_temperature_c=30.,before_x=.02,return_temperature_c=10.,return_x=.003)
    assert 'recovery_supply_condensation_or_ice_method_required'in r['requirements']
    r=plate_hour(raw,outdoor_c=-30.,before_temperature_c=-30.)
    assert 'recovery_outdoor_state_outside_documented_frost_free_domain'in r['requirements']
    raw=rotor_spec();raw['air_boundary']=BOUNDARIES['rotor']
    r=rotor_hour(raw,supply_m3_h=500.,extract_m3_h=20.,before_x=.001,outdoor_x=.001)
    assert 'rotary_exhaust_water_transfer_exceeds_available_vapour'in r['requirements']


@pytest.mark.parametrize('humidity',[.003,.01])
@pytest.mark.parametrize('control',['NO_CTRL','controlled_bypass'])
def test_old_complete_physical_source_hour_has_not_been_reinterpreted(humidity,control):
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before30-penb_detailed_heat_recovery.py'
    sp=importlib.util.spec_from_file_location('backend._before30_plate',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    s=plate.Source.model_validate(plate_spec(nominal_temperature_effectiveness=.7,heat_recovery_control=control))
    args=dict(k=0,outdoor_c=0.,before_temperature_c=0.,before_x=.002,return_temperature_c=20.,return_x=humidity,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=.01,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=10.)
    assert plate.hour(s,**args)==old.hour(s,**args)


@pytest.fixture(scope='module',params=['plate','rotor','loop'])
def executed(request):
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_composition import physical_sha
    from test_penb_detailed_heat_recovery import apply
    from test_penb_rotary_heat_recovery import apply as rotor_apply
    from test_penb_liquid_loop_recovery import apply as loop_apply
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:h.temperature_c=0.
    compiled['actual']=physical;raw=active.model_dump(mode='json');p=raw['ahu']['actual']
    {'plate':apply,'rotor':rotor_apply,'loop':loop_apply}[request.param](p,nominal_temperature_effectiveness=.8)
    p['physical_input_sha256']=physical_sha(physical);p['devices'][0]['heat_recovery']['air_boundary']=BOUNDARIES[request.param]
    for z in p['zones']:z['internal_water_kg_h']=[.2 if z['zone_id']in('Z1','Z2')else 0.]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_cold_moist_year_uses_same_prescribed_supply_coil_carrier_and_total_water_cut(executed):
    cfg,compiled,active,r=executed;tr=44*20/48;eta=.8*(48/47)**.4
    if active.ahu['actual'].devices[0].heat_recovery.method==rotor.METHOD:eta*=1.0182-.0352*(1+.276)**(-2.7)
    ts=eta*tr
    coil=1.204*47*.000279*(20-ts)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(coil,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+coil)/.95,abs=2e-6)
    rows=r['current_ahu_result']['detailed_device_records']['U1']
    assert all(h['heat_recovery']['extract_after_recovery_temperature_c']is None for h in rows)
    assert any(any('saturation'in d or 'condensation'in d for d in h['heat_recovery']['exterior_exhaust_diagnostics'])for h in rows)
    assert all(not h['requirements']for h in rows)
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-11
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_fresh_no_gain_G_and_PDF_disclose_what_the_selected_module_boundary_does_not_claim(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;table=reporting.systems_table(dict(cases={'actual':r}),closed());row=table['active_AHU'][0];h=row['heat_recovery']
    assert h['exterior_exhaust_physics_claimed']is False and h['maximum_heat_exchange_residual_kwh']is None
    assert h['maximum_dry_reference_heat_exchange_residual_kwh']<1e-12
    assert 'Fázové rozdělení vnějšího odpadního proudu'in pdf.active_ahu_heat_recovery_note(row)
    from copy import deepcopy
    bad=deepcopy(row);bad['heat_recovery']['exterior_exhaust_physics_claimed']=True
    with pytest.raises(ValueError,match='hranice'):pdf.active_ahu_heat_recovery_note(bad)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
