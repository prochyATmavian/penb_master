"""Source Eq85/86 signs, units, Table4 M2 coupling; no vendor fit."""
from copy import deepcopy
import pytest
from backend import penb_ahu_generation_loss as losses,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def spec(location='COND',**updates):
    d=dict(method=losses.METHOD,source_basis=BASIS,
        supply_envelope=dict(area_m2=2.,transmittance=.5,transmittance_unit='W/(m2.K)',source_basis=BASIS),
        extract_envelope=dict(area_m2=3.,transmittance=.002,transmittance_unit='kW/(m2.K)',source_basis=BASIS),
        supply_casing_correction=1.1,extract_casing_correction=1.05,correction_basis=BASIS,location=location,
        recipient_thermal_zone_id='Z3'if location=='COND'else None,
        unconditioned_surrounding_temperature_c=None if location=='COND'else 5.,surrounding_temperature_basis=BASIS,
        M2_heat_allocation='source_declared_all_convective',heat_allocation_basis=BASIS,
        air_interface='Table4_terminal_and_duct_leak_air_ports_with_separate_standardized_unit_boundary_cut',
        return_state_at_zero_extract_temperature_c=20.,zero_extract_state_basis=BASIS)
    d.update(updates);return d


def one(d=None,ts=10.,te=25.,tr=20.,q=100.,duration=1.):
    return losses.hour(losses.Loss.model_validate(d or spec()),k=0,supply_distribution_m3_h=q,extract_distribution_m3_h=q,
        rho_kg_m3=1.204,cp_kwh_kg_k=.000279,supply_before_treatment_temperature_c=ts,
        extract_before_HR_temperature_c=te,recipient_temperature_c=tr,duration_h=duration)


def test_conditioned_exact_signed_equation85a_excludes_extract_leakage():
    r=one();expected=.001*(-10)+.006*5+10*1.204*.000279*(-10)
    assert r['generation_loss_kwh']==pytest.approx(expected,abs=1e-14)
    assert r['recoverable_M2_heat_kwh']==r['generation_loss_kwh']
    assert r['extract_leakage_kwh']==0. and r['M3_coil_heat_added_again_kwh']==0.
    assert r['recipient_convective_heat_w']==pytest.approx(1000*expected)
    assert expected<0 # negative room heat is preserved


def test_unconditioned85b_contains_BOTH_casing_leakage_terms_but86b_no_recovery():
    r=one(spec('UNCOND'));expected=.001*5+.006*20+10*1.204*.000279*5+5*1.204*.000279*20
    assert r['generation_loss_kwh']==pytest.approx(expected,abs=1e-14)
    assert r['extract_leakage_kwh']==pytest.approx(5*1.204*.000279*20)
    assert r['recoverable_M2_heat_kwh']==0.


@pytest.mark.parametrize('dt',[-10.,0.,10.])
def test_positive_negative_zero_and_dimensional_W_vs_kW_are_identical(dt):
    a=spec(supply_casing_correction=1.,extract_casing_correction=1.)
    b=deepcopy(a);b['supply_envelope'].update(transmittance=.0005,transmittance_unit='kW/(m2.K)')
    assert one(a,ts=20+dt,te=20+dt)['generation_loss_kwh']==pytest.approx(.007*dt)
    assert one(a,ts=20+dt,te=20+dt)==one(b,ts=20+dt,te=20+dt)


def test_no_flow_does_not_multiply_off_printed_conduction_and_uses_declared_no_extract_state():
    r=one(q=0.,te=None,duration=.25)
    assert r['generation_loss_kwh']==pytest.approx(-.01*.25)
    assert r['supply_leakage_kwh']==r['extract_leakage_kwh']==0.
    assert not r['operating_fraction_multiplied_again']


@pytest.mark.parametrize('fault',['unknown_room','outside_as_COND','both_locations','raw_class','double_physics','fan_peak','wrong_heat_port'])
def test_impossible_source_facts_are_not_guessed(fault):
    physical,p,s=source();raw=p.model_dump(mode='json');d=raw['devices'][0];d['normative_generation_loss']=spec();v=d['normative_generation_loss']
    if fault=='unknown_room':v['recipient_thermal_zone_id']='FAKE'
    elif fault=='outside_as_COND':v['recipient_thermal_zone_id']=None
    elif fault=='both_locations':v['unconditioned_surrounding_temperature_c']=10.
    elif fault=='raw_class':v['supply_casing_correction']='L2'
    elif fault=='double_physics':
        from test_penb_ahu_unit_casing import envelope
        d['external_casing_leakage']=envelope()
    elif fault=='fan_peak':d['supply_fan']['nominal_flow_m3_h']=50.
    elif fault=='wrong_heat_port':v['M2_heat_allocation']='add_to_M3_again'
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.mark.parametrize('location',['COND','UNCOND'])
def test_actual_hour_uses_precoil_SUP_state_current_return_and_corrected_unit_flows(location):
    physical,p,s=source();raw=p.model_dump(mode='json');raw['devices'][0]['normative_generation_loss']=spec(location)
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    r=core.hour(prepared,k=0,temperatures={'Z1':20.,'Z2':20.,'Z3':22.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];l=u['normative_generation_loss'];te=(44*20+4*10)/48
    expected=.001*(10-(22 if location=='COND'else 5))+.006*(te-(22 if location=='COND'else 5))
    expected+=4.7*1.204*.000279*(10-(22 if location=='COND'else 5))
    if location=='UNCOND':expected+=2.4*1.204*.000279*(te-5)
    assert l['generation_loss_kwh']==pytest.approx(expected,abs=1e-13)
    assert l['supply_before_treatment_temperature_c']==10. # final supply20 is wrong here
    assert u['served_heating_kwh']==pytest.approx(1.204*51.7*.000279*10)
    assert u['actual_unit_extract_m3_h']==pytest.approx(50.4)
    assert prepared.supply['Z3'][0]==pytest.approx(1.,abs=1e-13) # no invented unit casing room-air port
    assert r['rooms']['Z3']['normative_unit_recoverable_convective_heat_w']==pytest.approx(1000*expected if location=='COND'else 0.)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert 'standardized_unit_module_cut_water_kg_h'in r['water']
    assert not l['whole_physical_building_water_closure_claimed']


def test_module_cut_water_accounts_for_corrected_steam_production_without_fake_room_air():
    from test_penb_unit_treatment import steam_source
    physical,p,s=source();raw=p.model_dump(mode='json');d=raw['devices'][0]
    d.update(normative_generation_loss=spec(),humidity_control='source_selected_critical_room',critical_room_id='Z1',
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.002,energy_carrier='electricity'),steam_generation=steam_source())
    raw['zones'][0]['minimum_zone_rh_percent']=[70.]*8760;raw['humidity_dispatch_order']=['U1']
    p=models.AnnualDetailedAHU.model_validate(raw);r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert r['units']['U1']['generated_humidifier_water_kg']==pytest.approx(.002)
    assert sum(z['actual_system_added_water_kg_h']for z in r['rooms'].values())==pytest.approx(.002*41/51.7)
    assert r['water']['standardized_unit_module_cut_water_kg_h']==pytest.approx(-.002*4.7/51.7,abs=1e-12)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.fixture(scope='module',params=['COND','UNCOND'])
def executed(request):
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json')
    raw['ahu']['actual']['devices'][0]['normative_generation_loss']=spec(request.param)
    active=type(active).model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r,request.param


def test_source9504_native8760_M2_and_carrier_get_signed_heat_once(executed):
    cfg,compiled,active,r,loc=executed
    base=(10*1.204*.279*10+5*.34*10)*8.760
    te=(44*20+4*10)/48
    loss=.001*(10-20)+.006*(te-20)+4.7*1.204*.000279*(10-20)
    expected_room=base-loss*8760 if loc=='COND'else base
    assert r['thermal']['annual_heating_need_kwh']==pytest.approx(expected_room,abs=2e-6)
    unit=1.204*51.7*.000279*10*8760
    assert r['systems']['end_uses']['heating']==pytest.approx((expected_room+unit)/.95,abs=2e-6)
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(unit,abs=2e-7)
    if loc=='COND':
        port=r['physical_input'].zones[2].active_ahu_supply
        assert port is not None and not any(port.eligible_flow_m3_h)
        assert port.additional_room_convective_gain_w[0]==pytest.approx(loss*1000)
        assert not compiled['services']['zones']['Z3']['mechanical_ventilation']
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['can_issue']
    assert r['recoverable_loss_iterations']<6


def test_reporting_and_own_no_gain_witness_retain_the_same_M2_source(executed):
    from test_penb_detailed_ahu_main import test_current_M2_view_keeps_real_room_heat_separate_from_whole_unit_source_heat,test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    from backend import penb_active_reporting as reporting
    from test_penb_active_reporting import closed
    cfg,compiled,active,r,loc=executed
    test_current_M2_view_keeps_real_room_heat_separate_from_whole_unit_source_heat(executed[:4])
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed[:4])
    t=reporting.systems_table(dict(cases={'actual':r}),closed())
    row=t['active_AHU'][0]['normative_generation_loss']
    assert row['signed_heat_sent_once_to_M2_not_added_to_M3']
    assert row['annual']['M3_coil_heat_added_again_kwh']==0.
    assert row['heat_only_recipient_room_ids']==(['Z3']if loc=='COND'else [])


def test_unchosen_generation_loss_preserves_the_complete_before24_hour_book():
    import importlib.util
    from pathlib import Path
    snapshot=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before24-core.py'
    module_spec=importlib.util.spec_from_file_location('backend._before24_detailed_core',snapshot)
    old=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(old)
    physical,p,s=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':22.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)
    assert 'normative_generation_loss'not in p.model_dump(mode='json')['devices'][0]


def test_heat_only_recipient_is_neither_a_humidity_actuator_nor_its_critical_room():
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');d=raw['ahu']['actual']['devices'][0]
    d.update(normative_generation_loss=spec(),humidity_control='source_selected_critical_room',critical_room_id='Z3')
    raw['ahu']['actual']['humidity_dispatch_order']=['U1']
    with pytest.raises(ValueError,match='Kritická'):type(active).model_validate(raw)


def test_conditioned_loss_cannot_send_M2_heat_to_a_native_unconditioned_buffer():
    from backend import penb_detailed_ahu_annual as annual
    physical,p,s=source();raw=p.model_dump(mode='json');raw['devices'][0]['normative_generation_loss']=spec()
    p=models.AnnualDetailedAHU.model_validate(raw)
    # An existing validated native object is copied only to test the origin
    # guard, without manufacturing a thermal result or new building job.
    physical=physical.model_copy(deep=True);physical.zones[2].unconditioned=True
    with pytest.raises(ValueError,match='nevytápěný'):annual.validate_origin(p,physical,s)


def test_current_HTTP_schema_exposes_the_same_source_operator_and_does_not_approve_it():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url="http://127.0.0.1:8765")as client:
        response=client.get('/api/penb/pipeline/schema')
        assert response.status_code==200
        defs=response.json()['request']['$defs']
        assert 'normative_generation_loss'in defs['Device']['properties']
        assert losses.METHOD in response.text
        assert 'W/(m2.K)'in response.text and 'kW/(m2.K)'in response.text


def test_PDF_shows_negative_M2_transfer_and_rejects_duplicate_or_unsigned_heat():
    from backend.penb_assessment_pdf import active_ahu_generation_loss_note
    row=dict(physical_device_id='U1',normative_generation_loss=dict(method=losses.METHOD,location='COND',recipient_thermal_zone_id='Z3',
        signed_heat_sent_once_to_M2_not_added_to_M3=True,annual=dict(generation_loss_kwh=-120.,recoverable_M2_heat_kwh=-120.,M3_coil_heat_added_again_kwh=0.)))
    text=active_ahu_generation_loss_note(row)
    assert '-0,120'in text and 'Z3'in text and 'ochlazuje'in text
    assert 'nepřičítá se podruhé'in text
    row['normative_generation_loss']['annual']['M3_coil_heat_added_again_kwh']=120.
    with pytest.raises(ValueError):active_ahu_generation_loss_note(row)
    assert active_ahu_generation_loss_note(dict(system_id='old-closed-unit'))is None


@pytest.mark.parametrize('engine',['direct','annex_d_previous_surface'])
def test_free_floating_recipient_uses_exact_implicit_heat_feedback_instead_of_divergent_outer_cycle(engine):
    cfg,compiled,active=context(isolated_passive=True)
    physical=compiled['actual'].model_copy(deep=True)
    if engine!='direct':physical.partition_coupling=engine
    for h in physical.zones[2].hours:h.heating_enabled=h.cooling_enabled=False
    compiled['actual']=physical;raw=active.model_dump(mode='json');p=raw['ahu']['actual']
    from backend.penb_active_composition import physical_sha
    p['physical_input_sha256']=physical_sha(physical)
    p['devices'][0]['normative_generation_loss']=spec(supply_casing_correction=1.,extract_casing_correction=1.)
    active=type(active).model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    # Other rooms20; actual extract is44room+4outdoor, so ETA=19+1/6.
    # Background conductance1.7 and unit AU1+6 W/K give this equilibrium.
    expected=(1.7*10+1*10+6*((44*20+4*10)/48))/(1.7+1+6)
    assert max(abs(h['zones']['Z3']['air_temperature_c']-expected)for h in r['thermal']['hourly'])<1e-6
    assert r['recoverable_loss_iterations']<6 # no 40-pass alternating Picard cycle
    port=r['physical_input'].zones[2].active_ahu_supply
    assert port.convective_heat_feedback.coefficient_w_k[0]==pytest.approx(7.)
    assert not any(port.eligible_flow_m3_h) # implicit heat is not fictitious airflow
    assert r['thermal']['maximum_whole_zone_balance_error_w']<1e-6
    assert acceptance.evaluate(cfg,compiled,r)['verified']


@pytest.mark.parametrize('mode',['simultaneous_research','annex_d_previous_surface'])
def test_None_native_feedback_preserves_before24_complete_hourly_thermal_results(mode):
    import ast
    from pathlib import Path
    from backend import epb_building as b,penb_surface_lag as lag
    from test_epb_building import analytic_case
    module=b if mode=='simultaneous_research'else lag
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01'/('before24-epb_building.py'if module is b else 'before24-penb_surface_lag.py')
    # Compile only original solver functions in an isolated copy of their
    # actual dependency namespace. Acceptance pins and engine hashes stay
    # untouched; this asserts numerical None-path preservation, not a norm.
    namespace=dict(module.__dict__)
    functions=[n for n in ast.parse(path.read_text()).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
    exec(compile(ast.Module(body=functions,type_ignores=[]),str(path),'exec'),namespace)
    physical=analytic_case();physical.partition_coupling=mode
    assert b.calculate(physical,include_hourly=True)==namespace['calculate'](physical,include_hourly=True)
