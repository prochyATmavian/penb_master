"""Independent35/B.5, literal34/36b and attained38/controller budgets."""
from copy import deepcopy
import math
import pytest
from backend import penb_prescribed_recirculation as rca,penb_recovery_flow_correction as corr
from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_recovery_flow_correction import spec,apply


def control(kind='VARIABLE',zero=False,role='actual'):
    return dict(role=role,control=kind,source_basis=BASIS,nominal_supply_m3_h=100.,boundary=rca.BOUNDARY,
        branches=[dict(ventilation_zone_id=z,source_basis=BASIS,actual_supply_distribution_m3_h=q,
            required_outdoor_m3_h=0. if zero else required,design_required_outdoor_m3_h=0. if zero else design)
            for z,q,required,design in [('V1',10.,1.,10.),('V2',30.,3.,30.)]])


def correction(kind='VARIABLE',zero=False,controlled=False):
    return corr.Source.model_validate(spec(recirculation_boundary='intentional_recirculation_printed35a_b_standardized_M5_ports',
        recirculation=control(kind,zero),**(dict(controlled_temperature_interpretation=rca.CONTROL,controlled_temperature_basis=BASIS)if controlled else {})))


def profile(kind='VARIABLE',zero=False,controlled=False):
    physical,p,services=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    c=correction(kind,zero,controlled).model_dump(mode='json')
    # These are actual terminal IDs in the independent duct fixture.
    for b,t in zip(c['recirculation']['branches'],d['network']['terminals']):b['ventilation_zone_id']=t['ventilation_zone_id']
    d['recovery_flow_correction']=c
    if controlled:
        d['heat_recovery'].update(heat_recovery_control='controlled_bypass',
            controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required')
    for zid,q in [('Z1',0. if zero else 1.),('Z2',0. if zero else 3.)]:
        services['zones'][zid]['mechanical_flow_m3_h']=services['zones'][zid]['outdoor_flow_m3_h']=[q]*8760
    from backend.penb_active_ahu_models import digest
    raw['services_sha256']=digest(services)
    return physical,models.AnnualDetailedAHU.model_validate(raw),services


@pytest.mark.parametrize('kind,expected',[('FIX',.4),('VARIABLE',.1)])
def test_same35_operand_owns_B5_fans25_26_and_core41_43(kind,expected):
    s=correction(kind);r=corr.flows(s,k=0,supply_distribution_m3_h=47.,extract_distribution_m3_h=48.)
    assert r['minimum_outdoor_factor35c']==expected
    assert r['outdoor_factor_after_recovery']==1.02
    assert r['supply_fan25_m3_h']==pytest.approx(47.*(1.+expected*.02),abs=1e-13)
    assert r['extract_fan26_m3_h']==pytest.approx(48.*(1.+expected*.02),abs=1e-13)
    # No physical0..1 clipping of the published1.02 coefficient.
    assert r['minimum_outdoor_equation']==('35b'if kind=='FIX'else '35a')


@pytest.mark.parametrize('target,expected34,expectedmix,expected38',[(14.,5.,5.,1.),(20.,20.,16.,.4)])
def test_fixed34a_36b_request_and_actual38_do_not_invent_heat(target,expected34,expectedmix,expected38):
    s=correction('FIX',controlled=True)
    req=corr.required_HR34(s,k=0,before_recovery_c=0.,extract_HR_inlet_c=20.,
        full_temperature_effectiveness=.5,required_AHU_supply_c=target)
    assert req['equation']=='34a'and req['required_HR_supply_temperature_c']==pytest.approx(expected34)
    raw=corr.raw_core_request36b(s,k=0,post34_c=expected34,post34_derivative_by_return=req['required_HR_derivative_by_return'],extract_HR_inlet_c=20.)
    assert raw['raw_core39_temperature_request_c']==expected34
    core_t=min(10.,expected34)
    out=corr.attained_controlled36(s,k=0,core_supply_c=core_t,core_supply_x=.002,
        extract_HR_inlet_c=20.,extract_distribution_x=.006,actual_core_derivative_by_return=.5 if expected34>10. else req['required_HR_derivative_by_return'],
        required_post34_c=expected34,required_post34_derivative_by_return=req['required_HR_derivative_by_return'])
    assert out['formal_required_post36b_temperature_c']==expected34
    assert out['actual_normative_outdoor_factor38']==pytest.approx(expected38)
    assert out['selected_upstream_temperature_c']==pytest.approx(expectedmix)
    assert out['selected_upstream_humidity_ratio_kg_kg']==pytest.approx((1.-expected38)*.006+expected38*.002)
    assert out['actual_post36_temperature_residual_from_request_k']==pytest.approx(expectedmix-expected34)


@pytest.mark.parametrize('minimum,requested_c,slope,core_slope',[(.4,5.,-1.5,-1.5),(.4,20.,-1.5,.5),(.1,14.,.2,.5),(.1,-10.,0.,.5)])
def test_actual38_derivative_includes_changed_outdoor_fraction(minimum,requested_c,slope,core_slope):
    def value(t):return rca.attained(minimum=minimum,upper=1.02,core_c=10.+core_slope*(t-20.),
        return_c=t,request_c=requested_c+slope*(t-20.),core_derivative=core_slope,request_derivative=slope)
    out=value(20.);delta=1e-4
    fd=(value(20.+delta)['selected_upstream_temperature_c']-value(20.-delta)['selected_upstream_temperature_c'])/(2*delta)
    assert out['supply_temperature_derivative_by_distribution_return']==pytest.approx(fd,abs=1e-8)


@pytest.mark.parametrize('kind',['FIX','VARIABLE'])
@pytest.mark.parametrize('controlled',[False,True])
def test_same_main_hour_retains_water_heat_fans_and_attained_coil_need(kind,controlled):
    physical,p,_=profile(kind,controlled=controlled);prepared=core.Prepared(p,physical)
    out=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=out['units']['U1'];c=u['recovery_flow_correction'];f=.4 if kind=='FIX'else .1
    qs=47.*(1.+f*.02);qe=48.*(1.+f*.02);tr=(44.*20.+4.*10.)/48.
    eta=.3*(1.+(qe-qs)/(qs*f))**.4
    before=10.;actual_core=before+eta*(tr-before)
    # These20C requests exceed available recovery: the minimum mixture
    # is attained, and the one actual heater supplies the remainder.
    mixed=(1.-f)*tr+f*actual_core
    assert u['actual_unit_supply_m3_h']==pytest.approx(qs,abs=1e-12)
    assert u['heat_recovery']['flow_ratio_argument41']==pytest.approx(1.+(qe-qs)/(qs*f),abs=1e-12)
    assert c['selected_upstream_temperature_c']==pytest.approx(mixed,abs=1e-12)
    assert u['served_heating_kwh']==pytest.approx(1.204*qs*.000279*(20.-mixed),abs=1e-12)
    assert u['total_fan_electricity_kwh']==pytest.approx((qs+qe)*800./3600000,abs=1e-13)
    assert c['prescribed_energy79']['installed']
    assert c['prescribed_energy79']['signed_prescribed_energy_kwh']==pytest.approx(1.204*.000279*qe*(1.-c['actual_normative_outdoor_factor38'])*(tr-10.))
    assert abs(out['water']['global_balance_residual_kg'])<1e-12
    assert not u['requirements']


@pytest.mark.parametrize('kind',['FIX','VARIABLE'])
def test_zero_core_is_not_epsilon_flow_and_still_has_real_return_treatment(kind):
    physical,p,_=profile(kind,zero=True,controlled=True)
    out=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=out['units']['U1'];c=u['recovery_flow_correction'];tr=(44.*20.+4.*10.)/48.
    assert c['actual_normative_outdoor_factor38']==0.
    assert u['heat_recovery']['zero_fresh_core_bypassed_before_singular_equations']
    assert u['heat_recovery']['prescribed_energy77']['signed_recovered_total_heat77_kwh']==0.
    assert u['served_heating_kwh']==pytest.approx(1.204*47.*.000279*(20.-tr),abs=1e-12)
    assert abs(out['water']['global_balance_residual_kg'])<1e-12
    assert not u['requirements']


def test_stale_branch_distribution_and_source_copy_are_rejected():
    physical,p,_=profile();raw=p.model_dump(mode='json')
    raw['devices'][0]['recovery_flow_correction']['recirculation']['branches'][0]['actual_supply_distribution_m3_h']=9.
    with pytest.raises(ValueError,match='jmenovatel35a'):models.AnnualDetailedAHU.model_validate(raw)


@pytest.mark.parametrize('family',['rotor','loop','OTHER'])
@pytest.mark.parametrize('zero',[False,True])
def test_owned35_cut_keeps_each_existing_product_water_drive_and_frost_ports(family,zero):
    from backend import penb_detailed_ahu_services as reporting
    from test_penb_rotary_indirect_preheat47 import product as rotor
    from test_penb_liquid_loop_preheat45 import product as loop
    from test_penb_other_heat_recovery import spec as other
    physical,p,_=profile('VARIABLE',zero=zero,controlled=family!='OTHER');raw=p.model_dump(mode='json');d=raw['devices'][0]
    if family=='rotor':d['heat_recovery']=rotor(corrected=True,nominal_moisture_effectiveness=0.)
    elif family=='loop':
        d['heat_recovery']=loop(True,air_boundary='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
    else:d['heat_recovery']=other(nominal_moisture_effectiveness=.2)
    c=d['recovery_flow_correction'];c['recovery_type']={'rotor':'ROT_SORP','loop':'PUMP_CIRC','OTHER':'OTHER'}[family]
    if family=='OTHER':c['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
        supply_recovery_leakage_factor=1.,extract_recovery_leakage_factor=1.,outdoor_factor_after_recovery=1.,operating_domain_basis=BASIS)
    p=models.AnnualDetailedAHU.model_validate(raw)
    out=core.hour(core.Prepared(p,physical),k=0,temperatures=dict.fromkeys(('Z1','Z2','Z3'),20.),
        previous=dict.fromkeys(('Z1','Z2','Z3'),.003),weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=-10.)))
    u=out['units']['U1'];h=u['heat_recovery'];c=u['recovery_flow_correction']
    assert abs(out['water']['global_balance_residual_kg'])<1e-10
    assert c['intentional_recirculation35']['zero_core_bypassed']==zero
    if zero:
        assert h['prescribed_energy77']['signed_recovered_total_heat77_kwh']==0.
        assert u['auxiliary_ventilation_electricity_kwh']==0.
    if family=='rotor':
        assert u['auxiliary_ventilation_electricity_kwh']==pytest.approx(h['rotor_auxiliary_electricity88a_kwh']+h['frost_preheater_electricity90_kwh'])
        assert h['rotary_indirect_preheat_control']['same_actual47_in_speed_and_core']
    if family=='loop':
        assert u['auxiliary_ventilation_electricity_kwh']==pytest.approx(h['pump_auxiliary_electricity88b_kwh']+h['frost_preheater_electricity90_kwh'])
    # Reporting consumes the real hour product keys, including an entirely off
    # core; this is a component receipt, not an invented annual source book.
    u['air_distribution']=out['device_air_books']['U1']
    report=reporting.reporting_summary(p,dict(detailed_device_records={'U1':[u]},source_profile_sha256='a'*64,
        implementation_sha256='b'*64,moisture_network_audit={'maximum_global_balance_residual_kg':0.}))
    assert report['devices'][0]['recovery_flow_correction']['prescribed_energy79']['installed']


def test_VARIABLE35a_recomputes_hourly_maximum_and_reports_unserved_fresh_air():
    raw=control('VARIABLE');raw['branches'][1]['required_outdoor_m3_h']=[3.]*8760
    raw['branches'][1]['required_outdoor_m3_h'][7000]=15.
    c=rca.Control.model_validate(raw)
    assert rca.minimum(c,0,1.02)==.1
    assert rca.minimum(c,7000,1.02)==.5
    raw['branches'][1]['required_outdoor_m3_h'][7000]=40.
    c=rca.Control.model_validate(raw)
    assert rca.minimum(c,7000,1.02)==1.02
    assert rca.requirements(c,7000,1.02)==['prescribed_outdoor_flow_unmet:V2']


@pytest.mark.parametrize('capacity',[3.,.05])
def test_36b_actual38_controls_same_preheater_capacity90_with_independent_closed_solution(capacity):
    from backend import penb_detailed_heat_recovery as plate
    from test_penb_ahu_frost_preheat import product as heater_product
    from test_penb_owned_m5_energy44 import source44
    body=heater_product(nominal_temperature_effectiveness=.3,velocity_factor_C2=1.5**(-.4))
    body['frost_protection']['preheater']=source44(maximum_electric_input_kw=capacity)
    s=plate.Source.model_validate(body)
    def evaluate(tr):
        return rca.close_frost38(plate.hour,s,dict(k=0,outdoor_c=-10.,before_temperature_c=-10.,before_x=.001,
            return_temperature_c=tr,return_x=.003,supply_m3_h=100.,extract_m3_h=120.,
            extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=10.,
            _minimum_outdoor_factor35=.4),minimum=.4,upper=1.02,request_c=10.,request_derivative=0.)
    row=evaluate(20.);cs=100.*1.204*.000279
    if capacity==3.:
        preheat=10.-20.*(40./60.);core=preheat+.3*(20.-preheat)
        f=10./(20.-core);electric=cs*f*(preheat+10.)
    else:
        f=(10.+.7*capacity/cs)/21.;preheat=-10.+capacity/(cs*f)
        core=preheat+.3*(20.-preheat);electric=capacity
    receipt=row['same_actual38_frost_capacity_closure']
    assert receipt['actual38']==pytest.approx(f,abs=1e-12)
    assert row['selected_upstream_temperature_c']==pytest.approx(core,abs=1e-11)
    assert row['frost_preheater_electricity90_kwh']==pytest.approx(electric,abs=1e-12)
    assert row['frost_preheater']['actual38_used_for_same_actual_source_heat']==pytest.approx(f,abs=1e-12)
    assert receipt['fraction_residual']<2e-12
    assert (1.-f)*20.+f*core==pytest.approx(10.,abs=1e-11)
    delta=1e-4;derivative=(evaluate(20.+delta)['selected_upstream_temperature_c']-evaluate(20.-delta)['selected_upstream_temperature_c'])/(2*delta)
    assert row['attained36b_total_core_derivative_by_distribution_return']==pytest.approx(derivative,abs=1e-7)
    assert receipt['whole_building_recalculated']is False


def test_modulated_loop88b_uses_final38_and77_not_precontrol_minimum35():
    from test_penb_liquid_loop_recovery import spec as loop
    physical,p,_=profile('FIX',controlled=True);raw=p.model_dump(mode='json');d=raw['devices'][0]
    d['heat_recovery']=loop(heat_recovery_control='controlled_liquid_loop',maximum_recovery_output_kw=2.,
        air_boundary='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
    d['supply_target_temperature_c']=[14.]*8760
    d['recovery_flow_correction']['recovery_type']='PUMP_CIRC'
    p=models.AnnualDetailedAHU.model_validate(raw)
    out=core.hour(core.Prepared(p,physical),k=0,temperatures=dict.fromkeys(('Z1','Z2','Z3'),20.),
        previous=dict.fromkeys(('Z1','Z2','Z3'),.003),weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=0.)))
    h=out['units']['U1']['heat_recovery'];c=out['units']['U1']['recovery_flow_correction']
    f=c['actual_normative_outdoor_factor38'];heat=h['prescribed_energy77']['signed_recovered_total_heat77_kwh']
    assert f>.4
    spec=d['heat_recovery'];part=max(spec['minimum_pump_part_load'],heat/2.)
    specific=spec['specific_pump_energy']/(1000. if spec['specific_pump_energy_unit']=='Wh/m3'else 1.)
    assert h['actual38_used_in_pump88b']==f
    assert h['pump_auxiliary_electricity88b_kwh']==pytest.approx(47.*f*specific*part**2.5,abs=1e-13)
    assert h['prescribed_recovery77_used_in_pump88b_kwh']==heat


@pytest.mark.parametrize('fault',['role','nominal','second_return','zero_return_unavailable'])
def test_new35_does_not_accept_inherited_role_nominal_or_duplicate_return(fault):
    _,p,_=profile(zero=fault=='zero_return_unavailable');raw=p.model_dump(mode='json');d=raw['devices'][0]
    if fault=='role':d['recovery_flow_correction']['recirculation']['role']='classification'
    elif fault=='nominal':d['recovery_flow_correction']['recirculation']['nominal_supply_m3_h']=90.
    elif fault=='second_return':
        d['recirculation']=dict(source_basis=BASIS,position=models.RECIRCULATION_BOUNDARY,
            extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',return_reference_flow_m3_h=[10.]*8760)
    else:d['network']['actual_extract_duct_outlet_m3_h']=[40.]*8760
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)
