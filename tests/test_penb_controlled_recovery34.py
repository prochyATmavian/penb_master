"""Explicit34/post36 inverse, actual selected-branch partials; no main claim."""
from copy import deepcopy
import pytest
from backend import penb_recovery_flow_correction as correction,penb_detailed_heat_recovery as plate
from test_penb_recovery_flow_correction import spec as correction_spec
from test_penb_detailed_heat_recovery import spec as plate_spec,single as plate_hour
from test_penb_detailed_ahu_core import BASIS


def source():
    return correction.Source.model_validate(correction_spec(controlled_temperature_interpretation=
        'printed34_full_capability_post36b_to39_inverse35c_actual_attainment_source_review_required',controlled_temperature_basis=BASIS))


@pytest.mark.parametrize('before,returned,ahu_target,expected,eq',[(0.,20.,None,13.88,'34b'),(0.,20.,12.,12.,'34c'),
    (0.,20.,20.,13.88,'34c'),(30.,20.,25.,25.,'34d'),(30.,20.,18.,23.06,'34d'),(15.,20.,10.,15.,'34e')])
def test_literal34_and_inverse_are_one_real_request_not_raw_AHU_copy(before,returned,ahu_target,expected,eq):
    s=source();r=correction.required_HR34(s,k=0,before_recovery_c=before,extract_HR_inlet_c=returned,
        full_temperature_effectiveness=.7,required_AHU_supply_c=ahu_target)
    assert r['equation']==eq and r['required_HR_supply_temperature_c']==pytest.approx(expected,abs=1e-12)
    raw=correction.raw_core_request36b(s,k=0,post34_c=r['required_HR_supply_temperature_c'],
        post34_derivative_by_return=r['required_HR_derivative_by_return'],extract_HR_inlet_c=returned)
    assert (1-1.02)*returned+1.02*raw['raw_core39_temperature_request_c']==pytest.approx(expected,abs=1e-12)
    delta=1e-4
    def get(t):return correction.required_HR34(s,k=0,before_recovery_c=before,extract_HR_inlet_c=t,full_temperature_effectiveness=.7,required_AHU_supply_c=ahu_target)['required_HR_supply_temperature_c']
    assert r['required_HR_derivative_by_return']==pytest.approx((get(returned+delta)-get(returned-delta))/(2*delta),abs=1e-9)
    assert r['external_AHU_temperature_request_present']==(ahu_target is not None)


@pytest.mark.parametrize('before,returned,ahu_target',[(0.,20.,12.),(0.,20.,20.),(30.,20.,25.),(30.,20.,18.),(15.,20.,10.)])
def test_actual39_inverse_control_and_exact_chain_attain36_without_free_heat(before,returned,ahu_target):
    s=source();p=plate_spec(nominal_temperature_effectiveness=.7,heat_recovery_control='controlled_bypass')
    def evaluate(tr):
        req=correction.required_HR34(s,k=0,before_recovery_c=before,extract_HR_inlet_c=tr,full_temperature_effectiveness=.7,required_AHU_supply_c=ahu_target)
        raw=correction.raw_core_request36b(s,k=0,post34_c=req['required_HR_supply_temperature_c'],post34_derivative_by_return=req['required_HR_derivative_by_return'],extract_HR_inlet_c=tr)
        h=plate_hour(p,outdoor_c=before,before_temperature_c=before,return_temperature_c=tr,required_upstream_c=raw['raw_core39_temperature_request_c'],_include_temperature_partials=True)
        d=h['temperature_partials'];prime=d['return_at_fixed_core_request']+d['core_request_at_fixed_return']*raw['raw_core39_request_derivative_by_return']
        return correction.attained_controlled36(s,k=0,core_supply_c=h['selected_upstream_temperature_c'],core_supply_x=h['selected_upstream_humidity_ratio_kg_kg'],
            extract_HR_inlet_c=tr,extract_distribution_x=.003,actual_core_derivative_by_return=prime,
            required_post34_c=req['required_HR_supply_temperature_c'],required_post34_derivative_by_return=req['required_HR_derivative_by_return'])
    r=evaluate(returned);delta=1e-4
    assert abs(r['actual_post36_temperature_residual_from_request_k'])<1e-12
    assert r['supply_temperature_derivative_by_distribution_return']==pytest.approx((evaluate(returned+delta)['selected_upstream_temperature_c']-evaluate(returned-delta)['selected_upstream_temperature_c'])/(2*delta),abs=1e-9)


@pytest.mark.parametrize('source_kind',['controlled','preheat','frost_limit','NO_CTRL'])
def test_plate_new_partial_is_actual_selected_source_not_recomputed_generic_zero(source_kind):
    from test_penb_ahu_frost_preheat import product
    p=plate_spec(nominal_temperature_effectiveness=.7,heat_recovery_control='controlled_bypass')
    args=dict(outdoor_c=0.,before_temperature_c=0.,return_temperature_c=20.,required_upstream_c=12.)
    if source_kind=='preheat':p=product(nominal_temperature_effectiveness=.3);args['required_upstream_c']=22.
    elif source_kind=='frost_limit':
        p['frost_protection']=dict(method='INDIRECT_BYPASS',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=12.,indirect_limit_interpretation='source_declared_conserved_exhaust_capacity_normative_review_required');args['required_upstream_c']=18.
    elif source_kind=='NO_CTRL':p=plate_spec(nominal_temperature_effectiveness=.7)
    r=plate_hour(p,**args,_include_temperature_partials=True);d=r['temperature_partials'];delta=1e-4
    def value(**change):return plate_hour(p,**dict(args,**change))['selected_upstream_temperature_c']
    expected_req=(value(required_upstream_c=args['required_upstream_c']+delta)-value(required_upstream_c=args['required_upstream_c']-delta))/(2*delta)
    expected_return=(value(return_temperature_c=20.+delta)-value(return_temperature_c=20.-delta))/(2*delta)
    assert d['core_request_at_fixed_return']==pytest.approx(expected_req,abs=1e-8)
    assert d['return_at_fixed_core_request']==pytest.approx(expected_return,abs=1e-8)


def test_adiabatic50_preserves_actual_free_stage_and_residual_for_real_cooling():
    s=source();r=correction.attained_adiabatic50(s,k=0,core_supply_c=26.,core_supply_x=.008,
        extract_HR_inlet_c=20.,extract_distribution_x=.006,actual_core_derivative_by_return=.4,required_AHU_supply_c=22.)
    assert r['formal_post50_limit_temperature_c']==22. and r['selected_upstream_temperature_c']==26.
    assert r['unserved_free_cooling50_temperature_k']==4. and r['residual50_must_be_served_by_real_downstream_coil_not_free_cold']
    assert r['supply_temperature_derivative_by_distribution_return']==.4


@pytest.mark.parametrize('target',[9.,11.,19.])
def test_rotor_defining_D1_actual_stopped_modulating_and_max_partials(target):
    from test_penb_rotary_heat_recovery import spec as rotor_spec,single as rotor_hour
    p=rotor_spec(heat_recovery_control='SPEED_from_defining_D1',speed_solution='D1_defining_relation_real_root_source_review_required',speed_solution_basis=BASIS)
    r=rotor_hour(p,required_upstream_c=target,_include_temperature_partials=True);d=r['temperature_partials'];delta=1e-4
    expected_req=(rotor_hour(p,required_upstream_c=target+delta)['selected_upstream_temperature_c']-rotor_hour(p,required_upstream_c=target-delta)['selected_upstream_temperature_c'])/(2*delta)
    expected_ret=(rotor_hour(p,required_upstream_c=target,return_temperature_c=20.+delta)['selected_upstream_temperature_c']-rotor_hour(p,required_upstream_c=target,return_temperature_c=20.-delta)['selected_upstream_temperature_c'])/(2*delta)
    assert d['core_request_at_fixed_return']==pytest.approx(expected_req,abs=1e-8)
    assert d['return_at_fixed_core_request']==pytest.approx(expected_ret,abs=1e-8)
    assert d['rotor_actual_stopped_modulating_or_maximum_branch_checked']


def test_absent_partials_preserve_complete_old_plate_result():
    import importlib.util
    from pathlib import Path
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before42-penb_detailed_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before42_plate',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=plate_spec();args=dict(k=0,outdoor_c=0.,before_temperature_c=0.,before_x=.002,return_temperature_c=20.,return_x=.003,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    assert plate.hour(plate.Source.model_validate(raw),**args)==old.hour(old.Source.model_validate(raw),**args)


def apply_controlled(raw,kind='PLATE'):
    from test_penb_recovery_flow_correction import apply
    apply(raw);d=raw['devices'][0];d['supply_target_temperature_c']=[11.]*8760
    c=d['recovery_flow_correction'];c.update(controlled_temperature_interpretation=
        'printed34_full_capability_post36b_to39_inverse35c_actual_attainment_source_review_required',controlled_temperature_basis=BASIS)
    if kind=='PLATE':
        d['heat_recovery'].update(heat_recovery_control='controlled_bypass',controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required')
    else:
        from test_penb_rotary_heat_recovery import spec
        d['heat_recovery']=spec(heat_recovery_control='SPEED_from_defining_D1',speed_solution='D1_defining_relation_real_root_source_review_required',speed_solution_basis=BASIS,
            air_boundary='normative_M5_ports_no_dry_air_cross_leakage_carryover_or_purge_exterior_exhaust_phase_not_claimed')
        c['recovery_type']='ROT_SORP'
    return raw


@pytest.mark.parametrize('kind',['PLATE','ROT_SORP'])
def test_actual_main_34_control_uses_inverse39_request_and_post_state_versus_core(kind):
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source as fixture
    physical,p,_=fixture();raw=apply_controlled(p.model_dump(mode='json'),kind);p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];c=u['recovery_flow_correction']
    assert c['required34']['required_HR_supply_temperature_c']==11.
    assert u['actual_supply_temperature_c']==pytest.approx(11.,abs=1e-10)
    assert c['full_thermal_capability_probe_only_no_moisture_or_energy_port_used']
    assert abs(c['actual_post36_temperature_residual_from_request_k'])<1e-10
    assert abs(c['supply_temperature_derivative_by_distribution_return'])<1e-12
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    if kind=='ROT_SORP':
        actual=u['heat_recovery']['rotor_auxiliary_electricity88a_kwh']
        assert 0<actual<.12 and u['auxiliary_ventilation_electricity_kwh']==actual


def apply_adiabatic(raw):
    from test_penb_recovery_flow_correction import apply
    from test_penb_extract_adiabatic import spec
    apply(raw);d=raw['devices'][0]
    d['extract_adiabatic_cooling']=spec(required_supply_distribution_inlet_temperature_c=26.)
    d['auxiliary_ventilation_electricity_kwh']=[.002]*8760
    d['recovery_flow_correction'].update(adiabatic50_interpretation='printed50_limit_separate_from_actual51_52_attainment_no_free_cold',adiabatic50_basis=BASIS)
    d['supply_target_temperature_c']=[26.]*8760
    return raw


def test_actual50_leaves_unserved_free_stage_for_real_cooling_not_copied_ideal_state():
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source as fixture
    physical,p,_=fixture();raw=apply_adiabatic(p.model_dump(mode='json'));p=models.AnnualDetailedAHU.model_validate(raw)
    weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=35.))
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:26. for z in p.zones},previous={z.zone_id:.008 for z in p.zones},weather=weather)
    u=r['units']['U1'];c=u['recovery_flow_correction'];core_t=u['heat_recovery']['selected_upstream_temperature_c']
    assert c['formal_post50_limit_temperature_c']==26. and core_t>26.
    assert c['selected_upstream_temperature_c']==core_t and u['actual_supply_temperature_c']==core_t
    assert c['unserved_free_cooling50_sensible_kwh']>0 and u['served_cooling_kwh']==0.
    assert 'actual_unit_supply_temperature_target_unmet'in u['requirements']
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.mark.parametrize('fault',['controlled_without_basis','unused_controlled_basis','adiabatic_without50_basis'])
def test_new_source_interpretations_are_owned_and_not_inferred(fault):
    from backend import penb_detailed_ahu_models as models
    from test_penb_detailed_ahu_core import source as fixture
    _,p,_=fixture();raw=p.model_dump(mode='json')
    if fault=='adiabatic_without50_basis':
        apply_adiabatic(raw);raw['devices'][0]['recovery_flow_correction'].pop('adiabatic50_basis')
    else:
        apply_controlled(raw);d=raw['devices'][0]
        if fault=='controlled_without_basis':d['recovery_flow_correction'].pop('controlled_temperature_basis')
        else:d['heat_recovery']['heat_recovery_control']='NO_CTRL';d['heat_recovery'].pop('controlled39_temperature_symbols')
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.mark.parametrize('kind',['PLATE','ROT_SORP','adiabatic50'])
def test_actual_post_state_chain_is_same_generation85_own_temperature_feedback(kind):
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source as fixture
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,_=fixture();raw=p.model_dump(mode='json')
    if kind=='adiabatic50':apply_adiabatic(raw)
    else:apply_controlled(raw,kind)
    raw['devices'][0]['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    temperature=26. if kind=='adiabatic50'else 20.
    weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=35.))if kind=='adiabatic50'else physical.zones[0].hours[744]
    args=dict(k=0,temperatures={z.zone_id:temperature for z in p.zones},previous={z.zone_id:.008 if kind=='adiabatic50'else .005 for z in p.zones},weather=weather)
    a=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    delta=1e-4;args['temperatures']['Z1']+=delta;b=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    assert a['own_room_heat_feedback_coefficient_w_k']==pytest.approx(-(b['recipient_convective_heat_w']-a['recipient_convective_heat_w'])/delta,abs=2e-6)


def test_absent42_and_correction_choices_keep_complete_old_core_result_and_source_serialization():
    import importlib.util
    from pathlib import Path
    from backend import penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source as fixture
    from test_penb_recovery_flow_correction import apply
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before42-penb_detailed_ahu_core.py')
    sp=importlib.util.spec_from_file_location('backend._before42_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,_=fixture();raw=p.model_dump(mode='json');p=type(p).model_validate(raw)
    assert 'recovery_flow_correction'not in p.devices[0].model_dump(mode='json')
    args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


@pytest.mark.parametrize('kind',['PLATE','ROT_SORP','adiabatic50'])
@pytest.mark.parametrize('qs,qe',[(0.,0.),(0.,48.),(47.,0.)])
def test_inactive34_50_never_invents_attained_two_sided_recovery(kind,qs,qe):
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source as fixture
    physical,p,_=fixture();raw=p.model_dump(mode='json')
    if kind=='adiabatic50':apply_adiabatic(raw)
    else:apply_controlled(raw,kind)
    n=raw['devices'][0]['network'];n['actual_supply_duct_inlet_m3_h']=[qs]*8760;n['actual_extract_duct_outlet_m3_h']=[qe]*8760
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    c=r['units']['U1']['recovery_flow_correction']
    assert c['no_two_sided_recovery_mixing_state_not_attained']and c['standardized_internal_water_cut_per_kg_dry_air']==0.
    assert 'required34'not in c and 'formal_post50_limit_temperature_c'not in c
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.mark.parametrize('kind',['plate34','rotor34','adiabatic50','adiabatic50_real_cooling'])
def test_current_document_rejects_missing_or_falsified34_50_source_summary(kind):
    import json
    from pathlib import Path
    from backend import penb_assessment_pdf as pdf
    row=json.loads(Path('artifacts/penb-functional-continuation-2026-11-01/ahu-controlled34-G-'+kind+'.json').read_text())['row']
    note=pdf.active_ahu_recovery_correction_note(row)
    if kind in('plate34','rotor34'):
        key='controlled34_36b';assert 'Řízená34/36b'in note and 'normové ověření'in note
        bad={'active_control_hours':8761,'maximum_actual_post36_residual_k':float('nan'),'full_thermal_probe_is_not_second_energy_input':False,'independent_normative_choice_accepted':True}
    else:
        key='adiabatic50';assert 'navazující chladič'in note
        bad={'active_cooling_hours':-1,'unserved_free_cooling50_sensible_kwh':-1.,'actual51_52_preserved_not_replaced_by_ideal50':False,'independent_normative_choice_accepted':True}
    for k,v in bad.items():
        changed=deepcopy(row);changed['recovery_flow_correction'][key][k]=v
        with pytest.raises(ValueError):pdf.active_ahu_recovery_correction_note(changed)
    changed=deepcopy(row);del changed['recovery_flow_correction'][key]
    with pytest.raises(ValueError):pdf.active_ahu_recovery_correction_note(changed)


@pytest.fixture(scope='module',params=['plate34','rotor34','adiabatic50','adiabatic50_real_cooling'])
def executed(request):
    from backend import penb_active_coupling as coupling,penb_active_composition as composition,epb_building
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');kind=request.param;p=raw['ahu']['actual']
    if kind in('plate34','rotor34'):apply_controlled(p,'PLATE'if kind=='plate34'else 'ROT_SORP')
    else:
        phys=compiled['actual'].model_dump(mode='json')
        for z in phys['zones']:
            for h in z['hours']:h['temperature_c']=35.
        physical=epb_building.Building.model_validate(phys);compiled['actual']=physical
        p['physical_input_sha256']=composition.physical_sha(physical);p['outdoor_relative_humidity_percent']=[20.]*8760
        apply_adiabatic(p);d=p['devices'][0]
        if kind=='adiabatic50':d['heat_recovery']['nominal_temperature_effectiveness']=.7
        else:
            from test_penb_m5_cooling_boundary import unit_request
            from test_penb_cooling_generation import interval
            d['cooling_coil']=unit_request()['cooling_coil'];d['documentary_rating']['nominal_cooling_output_kw']=10.
            compressor=interval()['compressor'];compressor['maximum_outlet_c']=30.;compressor['validity_basis']=BASIS
            d['source'].update(cooling_method='EN16798-13-demand-following-air-compressor',cooling_source=compressor)
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return kind,cfg,compiled,active,result


def test_actual_native_year_34_50_carriers_and_owned_source_acceptance(executed):
    from backend import penb_active_acceptance as acceptance
    kind,cfg,compiled,active,r=executed;rows=r['current_ahu_result']['detailed_device_records']['U1']
    assert len(rows)==8760 and r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    ventilation=sum(h['total_fan_electricity_kwh']+h['auxiliary_ventilation_electricity_kwh']for h in rows)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(ventilation,abs=1e-7)
    if kind in('plate34','rotor34'):
        assert all(h['actual_supply_temperature_c']==pytest.approx(11.,abs=1e-9)for h in rows)
        assert all(h['recovery_flow_correction']['full_thermal_capability_probe_only_no_moisture_or_energy_port_used']for h in rows)
        assert max(abs(h['recovery_flow_correction']['actual_post36_temperature_residual_from_request_k'])for h in rows)<1e-9
    else:
        gap=sum(h['recovery_flow_correction'].get('unserved_free_cooling50_sensible_kwh',0.)for h in rows)
        actual_cold=sum(h['served_cooling_kwh']for h in rows)
        assert all(h['actual_supply_temperature_c']==pytest.approx(26.,abs=1e-8)for h in rows)
        if kind=='adiabatic50_real_cooling':
            assert gap>0 and actual_cold==pytest.approx(gap,abs=1e-7)
            assert r['systems']['end_uses']['cooling']>0
        else:assert gap<1e-7 and actual_cold==0.
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_PDF_and_fresh_no_gain_use_actual34_50_not_discarded_probe(executed):
    import os,json
    from pathlib import Path
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    kind,cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    b=row['recovery_flow_correction'];assert pdf.active_ahu_recovery_correction_note(row)
    own=b['source']['coefficients'];f=b['minimum35_core_corrections'];assert f['same_owned35_factor_in41_43_and_rotary_D8']and f['not_implicitly_reset_to_one']
    assert f['factor_range']==b['normative_outdoor_factor38_range']
    if kind in('plate34','rotor34'):
        assert b['controlled34_36b']['active_control_hours']==8760
        assert b['controlled34_36b']['full_thermal_probe_is_not_second_energy_input']
    else:
        assert b['adiabatic50']['active_cooling_hours']==8760
        assert b['adiabatic50']['actual51_52_preserved_not_replaced_by_ideal50']
    if os.environ.get('REBUILD_CAPTURE_CONTROLLED34_G')=='1':
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-controlled34-G-'+kind+'.json').write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory((cfg,compiled,active,r))
