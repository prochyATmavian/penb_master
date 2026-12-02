"""Literal47b/90, actual upstream heater, separate free extraction/formal77."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest
from backend import penb_ahu_frost_preheat as frost,penb_detailed_heat_recovery as recovery
from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_heat_recovery import spec as hr_spec,single as hr_hour,apply as hr_apply
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def spec(**updates):
    r=dict(method=frost.METHOD,source_basis=BASIS,maximum_electric_input_kw=3.,rating_basis=BASIS,operation_fraction=1.,runtime_basis=BASIS,
        generator_boundary='direct_electric_resistance_all_input_to_same_air_no_separate_loss_or_second_M3_heat',
        inlet_boundary='same_outdoor_air_without_ground_preheater_all_outdoor_fODA1',formula47_boundary='printed47b_SUP_over_ETA_ratio_not_silently_inverted',
        control_electricity_boundary='controls91_separately_in_existing_unit_auxiliary_not_inferred_here',boundary_basis=BASIS)
    r.update(updates);return r


def product(**updates):
    p=hr_spec(heat_recovery_control='controlled_bypass',nominal_temperature_effectiveness=.7)
    p['frost_protection']=dict(method='INDIRECT_PREHEAT',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=0.,preheater=spec())
    p.update(updates);return p


def single(raw=None,**updates):
    args=dict(outdoor_c=-10.,before_temperature_c=-10.)
    args.update(updates);return hr_hour(raw or product(),**args)


def test_balanced47b90_and77_do_not_mislabel_purchased_heat_as_all_free_recovery():
    r=single();p=r['frost_preheater'];cs=1.204*100*.000279
    assert p['requested_frost_inlet_temperature_c']==0.
    assert p['actual_useful_heat_kwh']==p['electricity90_kwh']==pytest.approx(cs*10.)
    assert r['selected_upstream_temperature_c']==14.
    assert r['actual_free_extract_recovery_sensible_heat_kwh']==pytest.approx(cs*14.)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(cs*24.)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(r['actual_free_extract_recovery_sensible_heat_kwh']+p['actual_useful_heat_kwh'])
    assert r['extract_after_recovery_temperature_c']==6. and abs(r['heat_exchange_residual_kwh'])<1e-12
    assert not r['requirements']


@pytest.mark.parametrize('eta',[.0,.3,.7])
def test_indirect_preheater_return_feedback_is_chained_including_zero_core_effectiveness(eta):
    raw=product(nominal_temperature_effectiveness=eta);r=single(raw)
    step=1e-4;a=single(raw,return_temperature_c=20.+step);b=single(raw,return_temperature_c=20.-step)
    finite=(a['selected_upstream_temperature_c']-b['selected_upstream_temperature_c'])/(2*step)
    assert r['supply_temperature_derivative_by_extract_before_recovery']==pytest.approx(finite,abs=1e-8)
    assert finite==pytest.approx(2*eta-1.,abs=1e-8)


def test_literal47b_keeps_the_printed_SUP_over_ETA_ratio():
    r=single(product(nominal_temperature_effectiveness=.3),supply_m3_h=80.,extract_m3_h=100.)
    assert r['frost_preheater']['requested_frost_inlet_temperature_c']==4.
    assert r['frost_preheater']['actual_useful_heat_kwh']==pytest.approx(1.204*80*.000279*14.)


@pytest.mark.parametrize('capacity,fraction',[(.1,1.),(3.,0.),(.4,.5)])
def test_own_useful_output_and_runtime_limit_without_ideal_missing_heat(capacity,fraction):
    raw=product();raw['frost_protection']['preheater'].update(maximum_electric_input_kw=capacity,operation_fraction=fraction)
    r=single(raw);p=r['frost_preheater'];served=min(1.204*100*.000279*10.,capacity*fraction)
    assert p['actual_useful_heat_kwh']==p['electricity90_kwh']==served
    assert p['unmet_useful_heat_kwh']==pytest.approx(1.204*100*.000279*10.-served)
    assert 'actual_frost_preheater_capacity_or_runtime_target_unmet'in r['requirements']
    assert abs(p['preheater_air_electric_first_law_residual_kwh'])<1e-12


@pytest.mark.parametrize('qs,qe',[(0.,0.),(0.,100.),(100.,0.)])
def test_no_two_sided_recovery_has_no_fictitious_frost_heater_demand(qs,qe):
    r=single(supply_m3_h=qs,extract_m3_h=qe,return_temperature_c=20. if qe else None,return_x=.003 if qe else None)
    p=r['frost_preheater'];assert p['electricity90_kwh']==p['actual_useful_heat_kwh']==0.
    assert p['requested_frost_inlet_temperature_c']is None
    if not qs:assert p['actual_after_preheater_temperature_c']is None


def test_no_heat_is_inferred_when_inlet_is_already_warm_enough():
    r=single(outdoor_c=10.,before_temperature_c=10.)
    assert r['frost_preheater']['actual_useful_heat_kwh']==r['frost_preheater_electricity90_kwh']==0.


def test_subhour_mean_flow_is_not_multiplied_by_runtime_a_second_time():
    raw=product();raw['frost_protection']['preheater']['operation_fraction']=.5
    r=single(raw,supply_m3_h=50.,extract_m3_h=50.);p=r['frost_preheater']
    assert p['electricity90_kwh']==pytest.approx(1.204*50*.000279*10.)
    assert p['actual_air_heat_increase_kwh']==pytest.approx(p['electricity90_kwh'])
    assert p['available_useful_heat_kwh']==1.5


def test_positive_but_unrepresentable_air_capacity_rejects_instead_of_dividing_by_zero():
    with pytest.raises(ValueError,match='kapacitu'):
        frost.hour(frost.Source.model_validate(spec()),k=0,before_c=-10.,required_hr_supply_c=20.,extract_inlet_c=20.,minimum_exhaust_c=0.,
            supply_m3_h=1e-323,extract_m3_h=100.,rho_kg_m3=1.204,cp_kwh_kgk=.000279)


@pytest.mark.parametrize('recipient',['Z1','Z3'])
def test_same_preheater_feedback_enters_implicit_85_own_temperature_coefficient(recipient):
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    from test_penb_ahu_generation_loss import spec as loss_spec
    physical,p,_=source();raw=p.model_dump(mode='json');hr_apply(raw);raw['devices'][0]['heat_recovery']=product()
    raw['devices'][0]['normative_generation_loss']=loss_spec(recipient_thermal_zone_id=recipient,method=RECOVERY_METHOD)
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={'Z1':20.,'Z2':20.,'Z3':20.},previous={'Z1':.003,'Z2':.003,'Z3':.003},weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=-10.)))
    a=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    args['temperatures'][recipient]+=.001;b=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    finite=-(b['recoverable_M2_heat_kwh']-a['recoverable_M2_heat_kwh'])*1e6
    assert a['own_room_heat_feedback_coefficient_w_k']==pytest.approx(finite,abs=1e-7)


def test_live_schema_route_exposes_own_preheater_operands_without_creating_a_project():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1')as client:r=client.get('/api/penb/pipeline/schema')
    assert r.status_code==200
    s=str(r.json()['request'])
    assert frost.METHOD in s and 'INDIRECT_PREHEAT'in s and 'maximum_electric_input_kw'in s


@pytest.mark.parametrize('fault',['orphan','missing','wrong_control','ground','wrong_runtime','rotor','loop','non_outdoor_component','bool_capacity'])
def test_incompatible_or_unsupported_source_routes_reject_explicitly(fault):
    physical,p,_=source();raw=p.model_dump(mode='json');hr_apply(raw);d=raw['devices'][0];d['heat_recovery']=product()
    if fault=='orphan':d['heat_recovery']['frost_protection']['method']='DIRECT'
    elif fault=='missing':d['heat_recovery']['frost_protection'].pop('preheater')
    elif fault=='wrong_control':d['heat_recovery']['heat_recovery_control']='NO_CTRL'
    elif fault=='ground':
        from test_penb_ground_air_preheat import apply
        apply(raw);d['heat_recovery']=product()
        d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    elif fault=='wrong_runtime':d['heat_recovery']['frost_protection']['preheater']['operation_fraction']=.5
    elif fault in ('rotor','loop'):
        from test_penb_rotary_heat_recovery import spec as rot
        from test_penb_liquid_loop_recovery import spec as loop
        h=rot()if fault=='rotor'else loop();h['frost_protection']=d['heat_recovery']['frost_protection'];d['heat_recovery']=h
    elif fault=='bool_capacity':d['heat_recovery']['frost_protection']['preheater']['maximum_electric_input_kw']=True
    else:
        with pytest.raises(ValueError,match='venkovní'):single(before_temperature_c=0.)
        return
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_legacy_full_recovery_hour_and_typed_source_serialization_are_unchanged():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before32-penb_detailed_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before32_recovery',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=hr_spec();s=recovery.Source.model_validate(raw);prior=old.Source.model_validate(raw)
    assert s.model_dump(mode='json')==prior.model_dump(mode='json')
    args=dict(k=0,outdoor_c=0.,before_temperature_c=0.,before_x=.002,return_temperature_c=20.,return_x=.003,supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=.02,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    assert recovery.hour(s,**args)==old.hour(prior,**args)


@pytest.fixture(scope='module')
def executed():
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_composition import physical_sha
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:h.temperature_c=-10.
    compiled['actual']=physical;raw=active.model_dump(mode='json');p=raw['ahu']['actual'];p['physical_input_sha256']=physical_sha(physical)
    hr_apply(p);p['devices'][0]['heat_recovery']=product()
    for z in p['zones']:z['minimum_zone_rh_percent']=[0.]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_cold_source_year_counts_preheater_in_ventilation_and_only_remaining_coil_in_gas(executed):
    cfg,compiled,active,r=executed;tr=(44*20.-4*10.)/48;fp=20.-tr*47/48;eta=.7*(48/47)**.4;ts=fp+eta*(tr-fp)
    pre=1.204*47*.000279*(fp+10.)*8760;coil=1.204*47*.000279*(20.-ts)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(coil,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+coil)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(95*800/3600000*8760+pre,abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_same_year_G_PDF_free_recovery_and_fresh_no_gain_are_distinct(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0];h=row['heat_recovery'];a=h['frost_preheater']['annual']
    assert a['electricity90_kwh']==a['actual_useful_heat_kwh']>0
    assert h['annual']['signed_recovered_total_heat77_kwh']==pytest.approx(h['annual']['actual_free_extract_recovery_sensible_heat_kwh']+a['actual_useful_heat_kwh'])
    assert 'Formální teplo77'in pdf.active_ahu_heat_recovery_note(row)
    assert 'čistý podepsaný přenos'in pdf.active_ahu_frost_preheat_note(row)
    bad=deepcopy(row);bad['heat_recovery']['frost_preheater']['annual']['electricity90_kwh']*=2
    with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
