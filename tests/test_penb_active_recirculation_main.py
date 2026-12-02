"""Real central9504-step source transport with independent water/heat witnesses."""
import ast,hashlib,json,math
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import pytest
from backend import epb_building as b,penb_active_ahu_annual as a,penb_active_recirculation_main as r
from backend import penb_recirculation_design as design
from test_penb_active_central_ahu import source as central_source
from test_penb_active_ahu_annual import basis
from test_penb_active_intake import context as intake_context


def source(kind='heating'):
    case,p,s=central_source(kind);raw=p.model_dump(mode='json')
    for z in raw['zones']:
        z['flow_scope']=design.BRANCH
        if z['heating_coil']:z['heating_coil']['available_useful_capacity_kw']=[10.]*8760
    g=raw['central_groups'][0]
    g.update(method=design.METHOD,flow_boundary='balanced_supply_return_post_recovery_recirculation_tight_ducts',
        recirculation=dict(source_basis=basis('RCA-source-control'),recirculation_control='VARIABLE',
            supply_temperature_control='controlled',heat_recovery_control='NO_CTRL',
            controlled_temperature_interpretation='printed_Eq36b',interpretation_basis=basis('printed-method'),
            recovery_control_applicability='no_frost_no_ground_preheater_tight_balanced_product_domain',
            recovery_control_basis=basis('frost-free-product-domain'),minimum_frost_free_outdoor_temperature_c=0.,
            recovery_controller='modulate_effectiveness_to_requested_temperature_with_physical_bypass_bound',
            bypass_moisture_control='joint_bypass_of_temperature_and_moisture_recovery',
            nominal_supply_flow_m3_h=160.,actual_supply_flow_by_zone={'Z1':[40.]*8760,'Z2':[120.]*8760},
            design_required_outdoor_flow_by_zone={'Z1':10.,'Z2':30.},
            fan_flow_boundary='Eq25_26_tight_factors_1_both_AHU_fans_at_total_return_supply_flow',fan_count=2,
            per_fan_specific_power_ws_m3=800.,fan_product_basis=basis('one-physical-fan-product')))
    return case,a.AnnualAHU.model_validate(raw),s


def upstream_curve():
    return dict(method='documented_dry_40_43_curve_on_actual_core_flows',product_basis=basis('tested dry core'),
        nominal_temperature_effectiveness=.2,nominal_air_velocity_m_s=2.,
        design_maximum_air_velocity_m_s=2.,nominal_recovery_supply_flow_m3_h=400.,
        velocity_factor_C1_s_m=.05,velocity_factor_C2=1.,minimum_supply_flow_m3_h=100.,
        maximum_supply_flow_m3_h=450.,minimum_extract_to_supply_ratio=.2,maximum_extract_to_supply_ratio=1.)


def with_frost(profile, control='VARIABLE', method='INDIRECT_PREHEAT'):
    from test_penb_ahu_frost_preheat import spec

    raw=profile.model_dump(mode='json')
    settings=raw['central_groups'][0]['recirculation']
    settings.pop('minimum_frost_free_outdoor_temperature_c')
    if method.startswith('UPSTREAM_'):
        settings.update(recirculation_control=control,
            recovery_control_applicability='owned_upstream_frost_return_dry_balanced_central_device',
            upstream_frost_return=dict(
                topology='extract_takeoff_before_recovery_to_supply_before_recovery',
                source_basis=basis('measured diversion'),effectiveness_basis=basis('unequal flow rating'),
                diverted_return_fraction=.75,supply_temperature_effectiveness_at_actual_flows=.15,
                minimum_exhaust_leaving_temperature_c=0.,
                fan_heat_boundary='supply_fan_after_treatment_extract_fan_before_takeoff_no_extract_air_heat'))
        if method=='UPSTREAM_CURVE':
            upstream=settings['upstream_frost_return']
            upstream.pop('supply_temperature_effectiveness_at_actual_flows')
            upstream['dry_core_curve']=upstream_curve()
        if method=='UPSTREAM_MOISTURE':
            settings['recovery_control_applicability']='owned_upstream_frost_return_moisture_balanced_central_device'
            settings['upstream_frost_return']['moisture_recovery']=dict(
                method='documented_moisture_effectiveness_on_actual_upstream_core_flows',
                source_basis=basis('actual wet core'),running_supply_moisture_effectiveness=.1,
                auxiliary_electricity_kwh=[.01]*8760,auxiliary_basis=basis('wet core motor metering'),
                auxiliary_heat_boundary='outside_both_air_streams')
        if method in ('UPSTREAM_ROTOR','UPSTREAM_OTHER','UPSTREAM_OTHER_CONTROLLED','UPSTREAM_ROTOR_SPEED'):
            from test_penb_rotary_heat_recovery import spec as rotor_spec
            from test_penb_other_heat_recovery import spec as other_spec
            settings['recovery_control_applicability']='owned_upstream_frost_return_moisture_balanced_central_device'
            upstream=settings['upstream_frost_return']
            upstream.pop('supply_temperature_effectiveness_at_actual_flows')
            product=rotor_spec if method.startswith('UPSTREAM_ROTOR') else other_spec
            upstream['core_product']=product(nominal_temperature_effectiveness=.2,nominal_moisture_effectiveness=.1,
                nominal_recovery_supply_flow_m3_h=400.)
            upstream['core_product_upstream_application_basis']=basis('same product tested on mixed inlet at unequal flows')
            if method=='UPSTREAM_OTHER_CONTROLLED':
                from test_penb_other_control_curve import source as grid
                upstream['core_product'].update(heat_recovery_control='controlled_bypass',
                    controlled_moisture_function=grid(),moisture_function=None,
                    controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required')
                upstream['other_upstream_A7_basis']=basis('test selection for documented upstream product grid')
            if method=='UPSTREAM_ROTOR_SPEED':
                upstream['core_product'].update(heat_recovery_control='SPEED_from_defining_D1',
                    speed_solution='D1_defining_relation_real_root_source_review_required',
                    speed_solution_basis=basis('D1 defining relation'))
                upstream['rotary_upstream_D2_basis']=basis('outdoor ODApreh before actual physical frost mixture')
        if method in ('UPSTREAM_LOOP','UPSTREAM_LOOP_CONTROLLED'):
            from test_penb_liquid_loop_recovery import spec as loop_spec
            upstream=settings['upstream_frost_return']
            upstream.pop('supply_temperature_effectiveness_at_actual_flows')
            upstream['core_product']=loop_spec(nominal_temperature_effectiveness=.2,
                nominal_recovery_supply_flow_m3_h=400.,
                heat_recovery_control='controlled_liquid_loop' if method.endswith('CONTROLLED') else 'NO_CTRL')
            upstream['core_product_upstream_application_basis']=basis('tested liquid loop at unequal flows')
            upstream['liquid_loop_88b_actual_core_basis']=basis('whole core flow and actual transferred heat for pump')
        return a.AnnualAHU.model_validate(raw)
    settings.update(recirculation_control=control,
        recovery_control_applicability='owned_fixed_dry_core_frost_on_balanced_post_recovery_recirculation',
        frost_protection=dict(method='INDIRECT_PREHEAT',source_basis=basis('real frost source'),
            minimum_exhaust_leaving_temperature_c=4.,preheater=spec()))
    if method=='DIRECT':
        settings['frost_protection']=dict(method='DIRECT',source_basis=basis('direct defrost test'),
            minimum_exhaust_leaving_temperature_c=-10.,direct_lower_outdoor_limit_c=-12.,
            direct_upper_outdoor_limit_c=-3.,direct_effectiveness_at_minus15=.2,direct_effectiveness_at_minus7=.4)
    elif method=='INDIRECT_BYPASS':
        settings.update(heat_recovery_control='controlled',
            recovery_control_applicability='owned_controlled_dry_core_39_48_on_balanced_post_recovery_recirculation',
            frost_protection=dict(method=method,source_basis=basis('bounded frost bypass'),
                minimum_exhaust_leaving_temperature_c=18.,indirect_limit_interpretation='printed48c'))
    return a.AnnualAHU.model_validate(raw)


def test_upstream_return_mixes_water_but_inlet_warming_does_not_prove_frost_margin():
    from backend import penb_active_central_ahu as central
    from backend import penb_active_moisture_network as water
    from backend import penb_humidity_path as moisture

    case,profile,services=source()
    for z in case.zones:z.hours[744].temperature_c=-10.
    raw=with_frost(profile,method='UPSTREAM_RETURN').model_dump(mode='json')
    upstream=raw['central_groups'][0]['recirculation']['upstream_frost_return']
    upstream['minimum_exhaust_leaving_temperature_c']=19.
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    for diversion in (.25,.75):
        upstream['diverted_return_fraction']=diversion
        p=a.AnnualAHU.model_validate(raw)
        state=r.common_state(p,p.central_groups[0],native={z.id:z for z in case.zones},
            thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in p.zones},
            previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0])
        book=state['recirculation']['upstream_frost_return']
        outdoor_x=moisture.humidity_ratio(-10.,p.outdoor_relative_humidity_percent[0],101325.)
        assert book['core_supply_m3_h']==160.
        assert book['core_extract_m3_h']==160.*(1.-diversion)
        assert book['core_inlet_temperature_c']==-10.+33.*diversion
        assert state['before_x']==pytest.approx((1.-diversion)*outdoor_x+diversion*.0035)
        assert book['attained_exhaust_temperature_c']==pytest.approx(18.05)
        assert abs(book['core_sensible_balance_residual_kwh'])<1e-12
        assert book['frost_limit_unmet']
        assert 'RCA_upstream_attained_exhaust_frost_limit_unmet' in state['recirculation']['requirements']
    views,fractions=central.views(p,services)
    records,_,_=central.hour(p,p.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,extra={z.zone_id:z.unrecovered_flow_m3_h for z in p.zones},
        previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0],
        branch_views=views,fractions=fractions)
    assert 'RCA_upstream_attained_exhaust_frost_limit_unmet' in records['Z1']['actual_zone']['unresolved_requirements']
    assert sum(h['auxiliary_ventilation_electricity_kwh'] for h in records.values())==p.zones[0].auxiliary_electricity_kwh[0]
    upstream['supply_temperature_effectiveness_at_actual_flows']=.3
    bad=a.AnnualAHU.model_validate(raw)
    with pytest.raises(ValueError,match='kapacitu odvodního'):
        r.common_state(bad,bad.central_groups[0],native={z.id:z for z in case.zones},
            thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in bad.zones},
            previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0])


def test_upstream_curve_uses_actual_core_flow_and_rejects_extrapolation():
    from backend import penb_active_moisture_network as water

    case,profile,services=source()
    profile=with_frost(profile,method='UPSTREAM_CURVE')
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    arguments=dict(native={z.id:z for z in case.zones},thermal=thermal,services=services,
        background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0])
    group=profile.central_groups[0]
    state=r.common_state(profile,group,**arguments)
    book=state['recirculation']['upstream_frost_return']
    assert book['corrections40_43']['actual_face_velocity43_m_s']==.8
    expected=.2*.25**.4*.94
    assert book['running_temperature_effectiveness']==pytest.approx(expected)
    assert book['attained_exhaust_temperature_c']==pytest.approx(23.-13.*expected)
    group.recirculation.upstream_frost_return.dry_core_curve.minimum_supply_flow_m3_h=161.
    with pytest.raises(ValueError,match='mimo doloženou oblast'):
        r.common_state(profile,group,**arguments)


@pytest.mark.parametrize('altitude',[0.,800.])
def test_upstream_moisture_transfer_withdraws_water_from_real_extract(altitude):
    from backend import penb_active_moisture_network as water
    from backend import penb_humidity_path as moisture
    case,profile,services=source()
    profile=with_frost(profile,method='UPSTREAM_MOISTURE')
    for zone in profile.zones:
        zone.site_altitude_m=altitude
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    state=r.common_state(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.006,'Z2':.008},k=0,n=744,incoming=water.graph(case)[0])
    xe=moisture.humidity_ratio(10.,profile.outdoor_relative_humidity_percent[0],101325.)
    xr=.0075
    inlet=.25*xe+.75*xr
    expected=inlet+.1*(xr-inlet)
    book=state['recirculation']['upstream_frost_return']['moisture_recovery']
    assert state['before_x']==pytest.approx(expected)
    water_density=1.204*(1.-.00651*altitude/288.)**4.255
    assert book['water_density_kg_m3']==pytest.approx(water_density)
    assert book['signed_water_transfer_kg']==pytest.approx(water_density*160.*(expected-inlet))
    assert book['attained_exhaust_humidity_ratio_kg_kg']==pytest.approx(xr-.1*(xr-xe))
    assert abs(book['water_balance_residual_kg'])<1e-12
    device=profile.central_groups[0].recirculation.upstream_frost_return
    device.moisture_recovery.running_supply_moisture_effectiveness=.3
    with pytest.raises(ValueError,match='Vlhkostní účinnost překračuje'):
        r.common_state(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
            thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
            previous={'Z1':.006,'Z2':.008},k=0,n=744,incoming=water.graph(case)[0])


@pytest.mark.parametrize('kind',['ROT_NH','ROT_HYG','ROT_SORP'])
def test_upstream_rotor_D5_uses_outdoor_temperature_and_44_uses_mixed_inlet(kind):
    from backend import penb_active_moisture_network as water
    from backend import penb_humidity_path as moisture
    from test_penb_rotary_heat_recovery import spec as rotor_spec

    case,profile,services=source()
    raw=with_frost(profile,method='UPSTREAM_ROTOR').model_dump(mode='json')
    raw['central_groups'][0]['recirculation']['upstream_frost_return']['core_product']=rotor_spec(
        kind,nominal_temperature_effectiveness=.2,nominal_moisture_effectiveness=.1,
        nominal_recovery_supply_flow_m3_h=400.)
    profile=a.AnnualAHU.model_validate(raw)
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    state=r.common_state(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.006,'Z2':.008},k=0,n=744,incoming=water.graph(case)[0])
    book=state['recirculation']['upstream_frost_return']
    transfer=book['core_product']
    xs=moisture.humidity_ratio(10.,100.,101325.)
    c6,c7={'ROT_NH':(248.,-.240),'ROT_HYG':(23.8,.357),'ROT_SORP':(16.4,.918)}[kind]
    expected_D5=max(0.,c6*(.0075-xs)+c7)
    assert transfer['condensation_potential_correction_D5']==pytest.approx(expected_D5)
    inlet_x=book['core_inlet_humidity_ratio_kg_kg']
    assert state['before_x']==pytest.approx(inlet_x+transfer['actual_moisture_effectiveness']*(.0075-inlet_x))


def test_upstream_controlled_liquid_loop_limits_attained_heat_before_pump_book():
    from backend import penb_active_moisture_network as water
    case,profile,services=source()
    profile=with_frost(profile,method='UPSTREAM_LOOP_CONTROLLED')
    profile.zones[0].supply_target_temperature_c[0]=20.
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    state=r.common_state(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0])
    book=state['recirculation']['upstream_frost_return']
    assert book['core_inlet_temperature_c']==19.75
    assert state['before_t']==20.
    assert book['actual_core_sensible_heat_kwh']==pytest.approx(1.204*.000279*160.*.25)
    assert book['attained_exhaust_temperature_c']==22.
    assert book['core_product']['actual_temperature_effectiveness']==pytest.approx(.25/3.25)
    assert book['liquid_loop']['pump_auxiliary_electricity_kwh']==pytest.approx(.00003*160.*.5**2.5)
    assert 'moisture_recovery' not in book

    raw=profile.model_dump(mode='json')
    loop=raw['central_groups'][0]['recirculation']['upstream_frost_return']['core_product']
    loop['maximum_recovery_output_kw']=.02
    actual=a.AnnualAHU.model_validate(raw)
    kwargs=dict(native={z.id:z for z in case.zones},thermal=thermal,services=services,
        background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0])
    source_book=r.common_state(actual,actual.central_groups[0],**kwargs)['recirculation']['upstream_frost_return']
    part=1.204*.000279*160.*.25/.02
    assert source_book['liquid_loop']['actual_pump_part_load88b']==pytest.approx(part)
    assert source_book['liquid_loop']['pump_auxiliary_electricity_kwh']==pytest.approx(.00003*160.*part**2.5)
    loop['pump_enabled']=False
    actual=a.AnnualAHU.model_validate(raw)
    stopped=r.common_state(actual,actual.central_groups[0],**kwargs)['recirculation']['upstream_frost_return']
    assert stopped['liquid_loop']['pump_auxiliary_electricity_kwh']==stopped['actual_core_sensible_heat_kwh']==0.
    loop['pump_enabled']=1
    with pytest.raises(ValueError,match='valid boolean'):
        a.AnnualAHU.model_validate(raw)


def test_upstream_rotor_speed_D2_controls_separate_actual_mixed_core_state():
    from backend import penb_active_moisture_network as water
    case,profile,services=source()
    profile=with_frost(profile,method='UPSTREAM_ROTOR_SPEED')
    profile.zones[0].supply_target_temperature_c[0]=11.
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    kwargs=dict(native={z.id:z for z in case.zones},thermal=thermal,services=services,
        background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0])
    group=profile.central_groups[0]
    state=r.common_state(profile,group,**kwargs)
    book=state['recirculation']['upstream_frost_return'];control=book['rotor_control']
    assert control['D2_prefrost_inlet_temperature_c']==10.
    assert control['actual_mixed_inlet_temperature_c']==19.75
    assert book['core_product']['actual_temperature_effectiveness']==pytest.approx(1./13.)
    assert state['before_t']==pytest.approx(20.)
    speed=control['actual_rotor_speed_rpm']
    assert 0.<speed<20.
    assert book['moisture_recovery']['auxiliary_electricity_kwh']==pytest.approx(.12*speed/20.)
    for row in thermal['hourly'][0]['zones'].values():row['air_temperature_c']=10.
    stopped=r.common_state(profile,group,**kwargs)['recirculation']['upstream_frost_return']
    assert stopped['rotor_control']['actual_rotor_speed_rpm']==0.
    assert stopped['moisture_recovery']['auxiliary_electricity_kwh']==0.
    group.recirculation.supply_temperature_control='NO_CTRL'
    for row in thermal['hourly'][0]['zones'].values():row['air_temperature_c']=23.
    fixed=r.common_state(profile,group,**kwargs)['recirculation']['upstream_frost_return']['rotor_control']
    assert fixed['required34']['equation']=='34b'
    assert not fixed['required34']['external_AHU_temperature_request_present']
    assert fixed['actual_rotor_speed_rpm']==20.


@pytest.mark.parametrize('control',['FIX','VARIABLE'])
def test_balanced_rca_preheat_treats_only_real_core_air_and_keeps_whole_extract_for_79(control):
    from backend import penb_active_moisture_network as water

    case,profile,services=source()
    for z in case.zones:
        z.hours[744].temperature_c=-10.
    profile=with_frost(profile,control)
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    state=r.common_state(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.002},k=0,n=744,incoming=water.graph(case)[0])
    book=state['recirculation']['frost']
    assert book['printed_frost_ratio47_48']==1.
    assert book['whole_extract_before_diversion_m3_h']==160.
    assert book['actual_core_supply_and_extract_m3_h']==40.
    assert book['actual_recirculated_flow_m3_h']==120.
    request=(30.-.75*23.)/.25 if control=='FIX' else .875*23.+.125*(-10.)
    inlet=request-(23.-4.)
    assert book['actual_frost_inlet_temperature_c']==pytest.approx(inlet)
    assert book['actual_electricity90_kwh']==pytest.approx(1.204*.000279*40*(inlet+10.))
    assert book['recirculated_sensible79_kwh']==pytest.approx(1.204*.000279*120*33.)
    assert sum(state['fresh_by_zone'].values())==40.


@pytest.mark.parametrize('operation,expected_temperature',[(0.,-10.),(1.,3.2)])
def test_rca_direct_defrost_does_not_recover_heat_when_core_is_off(operation,expected_temperature):
    from backend import penb_active_moisture_network as water

    case,profile,services=source()
    for z in case.zones:
        z.hours[744].temperature_c=-10.
    profile=with_frost(profile,method='DIRECT')
    profile.zones[0].recovery_operation_fraction[0]=operation
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    state=r.common_state(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.002},k=0,n=744,incoming=water.graph(case)[0])
    assert state['recirculation']['actual_recovery_temperature_c']==pytest.approx(expected_temperature)
    assert state['recirculation']['frost']['actual_electricity90_kwh']==0.


def test_rca_controlled_frost_bypass_solves_38_from_attained_core():
    from backend import penb_active_moisture_network as water

    case,profile,services=source()
    for z in case.zones:
        z.hours[744].temperature_c=-10.
    profile=with_frost(profile,method='INDIRECT_BYPASS')
    profile.zones[0].supply_target_temperature_c[0]=15.
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    state=r.common_state(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.002},k=0,n=744,incoming=water.graph(case)[0])
    summary=state['recirculation']
    assert summary['minimum_outdoor_fraction']==.25
    assert summary['actual_outdoor_fraction']==pytest.approx(8./28.)
    assert summary['actual_recovery_temperature_c']==-5.
    assert state['before_t']==pytest.approx(15.)
    assert summary['frost']['actual_core_supply_and_extract_m3_h']==pytest.approx(160.*8./28.)
    assert summary['frost']['actual_electricity90_kwh']==0.


def test_rca_controlled_preheat_solves_capped_inlet_and_fresh_flow_together():
    from backend import penb_active_central_ahu as central
    from backend import penb_active_moisture_network as water

    case,profile,services=source()
    raw=with_frost(profile).model_dump(mode='json')
    ctl=raw['central_groups'][0]['recirculation']
    ctl.update(heat_recovery_control='controlled',
        recovery_control_applicability='owned_controlled_dry_core_39_48_on_balanced_post_recovery_recirculation')
    ctl['frost_protection']['minimum_exhaust_leaving_temperature_c']=14.
    ctl['frost_protection']['preheater']['maximum_electric_input_kw']=.02
    raw['zones'][0]['supply_target_temperature_c'][0]=18.
    profile=a.AnnualAHU.model_validate(raw)
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=20.)})])
    views,fractions=central.views(profile,services)
    records,_,audit=central.hour(profile,profile.central_groups[0],native={z.id:z for z in case.zones},
        thermal=thermal,services=services,extra={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.002},k=0,n=744,incoming=water.graph(case)[0],
        branch_views=views,fractions=fractions)
    state=audit['common']
    summary=state['recirculation'];book=summary['frost']
    c=1.204*.000279*160.
    expected=.4+.02/(10.*c)
    assert summary['actual_outdoor_fraction']==pytest.approx(expected,abs=1e-12)
    assert book['actual_frost_inlet_temperature_c']==pytest.approx(10.+.02/(c*expected))
    assert book['solved_coupled_preheat_38'] and book['actual_electricity90_kwh']==.02
    assert 'actual_frost_preheater_capacity_or_runtime_target_unmet' in summary['requirements']
    assert 'actual_frost_preheater_capacity_or_runtime_target_unmet' in records['Z1']['actual_zone']['unresolved_requirements']
    existing=profile.zones[0].auxiliary_electricity_kwh[0]
    assert sum(row['auxiliary_ventilation_electricity_kwh'] for row in records.values())==existing+.02
    assert state['before_t']==pytest.approx(18.)


@pytest.fixture(scope='module')
def executed():
    case,p,s=source();engine,sha=b.result_implementation(case)
    thermal=dict(input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),engine=engine,implementation_sha256=sha,
        hours_calculated=8760,warmup_hours=744,
        hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})for _ in range(8760)])
    fans=r.fan_book(p,{'Z1':[0.]*8760,'Z2':[0.]*8760},s,reference=False)
    before=case.model_dump_json(),p.model_dump_json(),deepcopy(s)
    out=a.calculate(p,case=case,thermal=thermal,services=s,role='actual',fan_electricity_by_zone_kwh=fans)
    assert before==(case.model_dump_json(),p.model_dump_json(),s)
    return case,p,s,thermal,fans,out


def test_9504_step_water_recurrence_uses_true_return_without_fake_steam(executed):
    case,p,s,t,fans,out=executed
    partial=611.2*math.exp(17.62*10/(243.12+10))*.5;xe=.622*partial/(101325-partial)
    xa,xb=.004,.008
    for n in range(9504):
        return_x=(xa+3*xb)/4;supply=.25*xe+.75*return_x
        xa=(100*xa+40*supply)/140;xb=(100*xb+120*supply)/220
        if n<744:continue
        k=n-744
        for z,x in [('Z1',xa),('Z2',xb)]:
            row=out['zones'][z]['hourly'][k];actual=row['actual_zone']
            assert row['supply_humidity_ratio_kg_kg']==pytest.approx(supply,abs=1e-14)
            assert actual['actual_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-14)
            assert abs(actual['actual_system_added_water_kg_h'])<1e-13
            assert abs(actual['actual_system_removed_water_kg_h'])<1e-13
            assert not actual['recirculation_water']['room_water_storage_capacity_increased']
    assert out['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-12
    assert 'previous_return_recirculation_boundary_water_kg' in out['moisture_network_audit']['hourly'][0]
    assert out['all_requested_states_met'] and not out['can_issue']


def test_one_total_flow_coil_and_fan_book_with_distinct_native_fresh_return_ports(executed):
    case,p,s,t,fans,out=executed
    expected=1.204*160*.000279*(30-21.375)
    actual=sum(out['zones'][z]['annual']['served_heating_kwh']for z in ('Z1','Z2'))
    assert actual==pytest.approx(expected*8760,abs=1e-6)
    for z,fresh,recirc in [('Z1',10.,30.),('Z2',30.,90.)]:
        port=out['bound_supply_by_zone'][z]
        assert port.eligible_flow_m3_h==[fresh]*8760
        assert port.recirculated_flow_m3_h==[recirc]*8760
        assert out['zones'][z]['hourly'][0]['before_coils_temperature_c']==21.375
        assert out['zones'][z]['hourly'][0]['supply_temperature_c']==pytest.approx(30.)
    assert sum(fans[z][0]for z in fans)==pytest.approx(2*160*800/3600000)
    assert fans['Z1'][0]/fans['Z2'][0]==pytest.approx(1/3)
    assert out['central_device_audit']['one_shared_physical_budget_per_device']


@pytest.mark.parametrize('control_mode', ['FIX', 'VARIABLE'])
def test_central_recirculation_and_two_emitters_share_one_boiler_through_module6(control_mode):
    from backend import penb_active_acceptance, penb_active_coupling, penb_active_systems
    from backend import penb_pipeline_calculation, penb_reference_calculation
    from backend.penb_document import DocumentData
    from backend.penb_project_adapter import compile_project
    from backend.penb_temperature_control import TemperatureControl
    from test_penb_detailed_ahu_core import coil_source
    from test_penb_emission_network import source_configuration

    doc, cfg = source_configuration()
    doc.rooms[1].polygon = [(x+2., y) for x, y in doc.rooms[1].polygon]
    cfg.zone_coupling = 'uncoupled_iso52016'
    cfg.heating.auxiliary_active_w = 15.
    cfg.requirement_reference_regime = 'nzeb_2022'
    cfg.energy_reference_area_m2 = 40.
    ids = ('Z1', 'Z2')
    proof_basis = basis('two-zone return and one boiler')
    cfg.document_data = DocumentData(source_basis=proof_basis, municipality='Test', municipality_part='', street='',
        house_number='1', cadastral_territory='Test', parcel_numbers=['1'], predominant_use='Residential',
        construction_period='Test', building_heritage_protected=False, territory_heritage_protected=False,
        building_description='Two rooms and one central heater with balanced recirculation',
        external_conditioned_volume_m3=108., zone_reference_areas_m2={zid:20. for zid in ids},
        part_of_project_documentation=False)
    _, profile, _ = source()
    control = TemperatureControl(kind='air', source_basis=proof_basis)
    for zid, use in cfg.zones.items():
        use.infiltration_air_changes = 0.
        use.mechanical_ventilation = True
        use.temperature_control = control
        emission = cfg.heating_emissions_by_zone[zid]
        emission.period_id = profile.period_id
        emission.corrections.embedded_k = 0.
        emission.equivalent_temperature_control = control
    compiled = compile_project(doc, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='nzeb_2022')
    raw = compiled['actual'].model_dump(mode='json')
    services = compiled['services']
    targets = dict(Z1=20., Z2=22.)
    fresh = dict(Z1=10., Z2=30.)
    total = dict(Z1=40., Z2=120.)
    required_flow = {zid: [fresh[zid]*(1.5 if control_mode == 'VARIABLE' and i % 24 >= 12 else 1.)
        for i in range(8760)] for zid in ids}
    area = {}
    for zone in raw['zones']:
        zid = zone['id']
        area[zid] = math.fsum(s['area_m2'] for s in zone['surfaces'])
        zone.update(air_capacity_wh_m3k=.34, thermal_bridges_w_k=0., sky_temperature_difference_k=0.)
        for s in zone['surfaces']:
            s.update(resistance_m2k_w=1., capacity_j_m2k=0., mass_class='D', hci_w_m2k=2.5,
                hce_w_m2k=20., hre_w_m2k=0., sky_view=0., solar_absorptance=0.)
        for i, h in enumerate(zone['hours']):
            h.update(temperature_c=8. if h['hour_ending'] <= 12 else 10.,
                heating_enabled=True, heating_setpoint_c=targets[zid], internal_gains_w=0.,
                airflow_m3_h=required_flow[zid][(i-744)%8760], mechanical_airflow_m3_h=0.)
        service = services['zones'][zid]
        service.update(mechanical_flow_m3_h=required_flow[zid], outdoor_flow_m3_h=required_flow[zid],
            lighting_kwh=[0.]*8760, base_internal_gains_w=[0.]*8760,
            hourly_gain_sources_w={name:[0.]*8760 for name in service['hourly_gain_sources_w']})
    compiled['actual'] = b.Building.model_validate(raw)
    ahu = profile.model_dump(mode='json')
    ahu.update(physical_input_sha256=hashlib.sha256(compiled['actual'].model_dump_json().encode()).hexdigest(),
        services_sha256=a.digest(services))
    ahu['central_groups'][0]['recirculation']['recirculation_control'] = control_mode
    for zone in ahu['zones']:
        zone.update(air_volume_m3=services['zones'][zone['zone_id']]['volume_m3'],
            supply_target_temperature_c=[24.]*8760, auxiliary_electricity_kwh=[0.]*8760)
    active = penb_active_systems.ActiveSystems.model_validate(dict(method=penb_active_systems.METHOD,
        ahu={'actual':ahu},
        coil_supplies={'actual':[dict(coil_source(zid), heating_distribution_efficiency=.9) for zid in ids]}))
    contradictory = active.model_copy(deep=True)
    contradictory.coil_supplies['actual'][1].heating_distribution_efficiency = .8
    with pytest.raises(ValueError, match='Jeden recirkulační registr'):
        penb_active_coupling.validate_emission_configuration(cfg, contradictory)

    result = penb_pipeline_calculation.calculate(compiled, cfg, active_systems=active, prepared_references=refs)
    case = result['cases']['actual']
    book = case['systems']
    applied = case['current_ahu_result']
    device, = applied['central_device_audit']['groups'].values()
    adjusted = case['heating_emission_pair']['thermal_results']['adjusted']['hourly']
    assert len(book['hourly']) == len(device) == len(adjusted) == 8760
    fan = 2. * 160. * 800. / 3600000.
    fuel_total = 0.
    for i, row in enumerate(book['hourly']):
        outside = 8. if i % 24 < 12 else 10.
        return_c = (40.*20. + 120.*22.) / 160.
        outdoor_fraction = .375 if control_mode == 'VARIABLE' and i % 24 >= 12 else .25
        mix_c = outdoor_fraction * (outside + .5*(return_c-outside)) + (1.-outdoor_fraction)*return_c
        coil = 160. * 1.204 * .000279 * (24.-mix_c)
        room = emitter = 0.
        for zid, correction in (('Z1', 1.), ('Z2', 2.)):
            u = area[zid] / (1./2.5 + 1. + 1./20.)
            q = u*(targets[zid]-outside) + total[zid]*.34*(targets[zid]-24.)
            q_adjusted = q + correction * (u + total[zid]*.34)
            supply = applied['bound_supply_by_zone'][zid]
            assert supply.eligible_flow_m3_h[i] == required_flow[zid][i]
            assert supply.recirculated_flow_m3_h[i] == total[zid]-required_flow[zid][i]
            assert supply.supply_temperature_c[i] == pytest.approx(24.)
            assert case['thermal']['hourly'][i]['zones'][zid]['power_w'] == pytest.approx(q, abs=1e-6)
            assert adjusted[i]['zones'][zid]['power_w'] == pytest.approx(q_adjusted, abs=1e-6)
            room += q/1000.
            emitter += q_adjusted/1000.
        output = coil/.9 + emitter/.8
        fuel = output/.9
        fuel_total += fuel
        assert device[i]['common']['before_t'] == pytest.approx(mix_c)
        assert device[i]['served_heating_kwh'] == pytest.approx(coil)
        assert row['heating_ahu_coil_output_kwh'] == pytest.approx(coil)
        assert row['heating_room_need_kwh'] == pytest.approx(room, abs=1e-9)
        assert row['heating_shared_generator_output_kwh'] == pytest.approx(output, abs=1e-9)
        assert row['heating_shared_generator_input_kwh'] == pytest.approx(fuel, abs=1e-9)
        assert row['heating_kwh'] == pytest.approx(fuel + .015, abs=1e-9)
        assert row['ventilation_kwh'] == pytest.approx(fan)
    assert book['carriers']['gas'] == pytest.approx(fuel_total)
    electricity = 8760. * (.015 + fan)
    indicators = result['indicators']['actual']
    assert indicators['delivered']['actual'] == pytest.approx((fuel_total + electricity) / 40.)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx((fuel_total + 2.1*electricity) / 40.)
    for key, indicator in (('reference', indicators), ('reference_requirement', result['requirement_indicators'])):
        ref = result['cases'][key]['systems']
        assert 'heating_emission_audit' not in ref
        assert indicator['delivered']['reference'] == pytest.approx(ref['annual_delivered_kwh'] / 40.)
    proof = penb_active_acceptance.evaluate(cfg, compiled, case)
    assert proof['verified'], proof


def test_reporting_keeps_outdoor_shortfall_visible_when_fan_flow_is_unchanged():
    _, profile, services = source()
    streams = {
        z: {'hourly': [dict(actual_fresh_flow_m3_h=fresh,
                            actual_recirculated_flow_m3_h=returned) for _ in range(8760)]}
        for z, fresh, returned in [('Z1', 10., 30.), ('Z2', 30., 90.)]}
    streams['Z1']['hourly'][17].update(actual_fresh_flow_m3_h=7., actual_recirculated_flow_m3_h=33.)
    result = dict(zones=streams, source_profile_sha256='test',
        recirculation_implementation_sha256='test')
    row, = r.reporting_summary(profile, result, services)['devices']
    assert row['annual_total_supply_air_m3'] == 8760*160.
    assert row['outdoor_air_shortfall_by_zone'] == {
        'Z1': dict(hours=1, first_hour=18, annual_missing_outdoor_air_m3=3.)}


def test_recirculated_branch_preserves_the_existing_coil_humidity_and_allocation_arithmetic():
    root=Path(__file__).resolve().parents[1];proof=json.loads((root/'artifacts/penb-functional-continuation-2026-11-01/recirculation-branch-projection.json').read_text())
    old=(root/'artifacts/penb-functional-continuation-2026-11-01/penb_active_central_ahu-before-recirculation-annual.py').read_text()
    assert hashlib.sha256(old.encode()).hexdigest()==proof['baseline_sha256']
    def function(source):return next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef)and n.name=='predict_branch')
    current=(root/'backend/penb_active_recirculation_main.py').read_text();fn=function(current)
    text=ast.get_source_segment(current,fn)
    text=text.replace(',residual_control=None','').replace(',residual_control=residual_control','')
    text=text.replace("(residual_control.material if residual_control else moisture.MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.))",
        "moisture.MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.)")
    for change in reversed(proof['exact_reviewed_replacements']):
        assert text.count(change['after'])==1;text=text.replace(change['after'],change['before'],1)
    assert ast.dump(function(text),include_attributes=False)==ast.dump(function(old),include_attributes=False)


def test_new_total_flow_steam_generator_has_same_explicit_energy_boundaries_as_old_source():
    from backend import penb_steam_humidity as steam
    from test_penb_steam_humidity import case
    c=case(energy_method=dict(method='EN16798-Eq82-direct-delivered-steam-input'));old=steam.calculate(c);h=c.actual_moisture.boundary
    z=SimpleNamespace(site_altitude_m=h.site_altitude_m,steam_generation=SimpleNamespace(performance=c.performance,energy_method=c.energy_method))
    actual,receipt=r.steam_generation(z,'actual',supply_x=c.actual_moisture.actual_mechanical_supply_humidity_ratio_kg_kg,
        before_x=c.moisture_recovery.before_steam_humidity_ratio_kg_kg,total_flow=h.mechanical_flow_m3_h)
    assert actual==pytest.approx(old['generator_electricity_kwh'],abs=1e-14)
    assert receipt['generated_water_kg']==pytest.approx(old['water_ledger']['en16798_generated_steam_kg'],abs=1e-14)


@pytest.mark.parametrize('method',['legacy','INDIRECT_PREHEAT','DIRECT','INDIRECT_BYPASS','CONTROLLED_PREHEAT',
    'UPSTREAM_RETURN','UPSTREAM_CURVE','UPSTREAM_MOISTURE','UPSTREAM_ROTOR','UPSTREAM_OTHER','UPSTREAM_OTHER_CONTROLLED',
    'UPSTREAM_OTHER_MODULATED','UPSTREAM_LOOP','UPSTREAM_LOOP_CONTROLLED','UPSTREAM_ROTOR_SPEED'])
def test_isolated_recirculated_room_closes_native_coil_gas_and_true_fan_ledger(method):
    from backend import penb_active_systems as systems,penb_active_composition as comp,penb_active_coupling as coupling,penb_active_acceptance as binding
    from test_penb_active_combinations import source as original
    cfg,compiled,active=original(dhw=False,infiltration=0.)
    _,template,_=source();raw=active.model_dump(mode='json');p=raw['ahu']['actual']
    modulated=method=='UPSTREAM_OTHER_MODULATED'
    if modulated:
        # At 400 m³/h the documented supply-fan heat raises the air by
        # 0.47 K. It puts a 20 °C supply target inside the core's capability
        # on 18 °C hours and above it on 10 °C hours.
        for index,hour in enumerate(compiled['actual'].zones[0].hours):
            hour.temperature_c=18. if index%2==0 else 10.
        p['physical_input_sha256']=comp.physical_sha(compiled['actual'])
        p['zones'][0].update(fan_heat_method='existing_fan_book_sensible_fraction',
            fan_heat_fraction_to_supply=.47*1.204*400*.000279/(2*400*800/3600000),
            fan_heat_fraction_basis=basis('Synthetic measured supply-fan fraction'),
            supply_fan_temperature_rise_k=[.47]*8760)
        method='UPSTREAM_OTHER_CONTROLLED'
    if method!='legacy':
        template=with_frost(template,method='INDIRECT_PREHEAT' if method=='CONTROLLED_PREHEAT' else method)
    p['zones'][0]['flow_scope']=design.BRANCH
    if method in ('UPSTREAM_MOISTURE','UPSTREAM_ROTOR','UPSTREAM_OTHER','UPSTREAM_OTHER_CONTROLLED','UPSTREAM_ROTOR_SPEED'):
        p['zones'][0]['internal_water_kg_h']=[.01]*8760
    group=template.central_groups[0].model_dump(mode='json')
    group.update(room_ids=['Z1'],equipment_owner_room_id='Z1',humidity_control='intersection_of_served_room_supply_limits',critical_room_id=None)
    ctl=group['recirculation'];ctl.update(nominal_supply_flow_m3_h=400.,actual_supply_flow_by_zone={'Z1':[400.]*8760},design_required_outdoor_flow_by_zone={'Z1':100.})
    if method in ('INDIRECT_PREHEAT','CONTROLLED_PREHEAT'):
        ctl['frost_protection']['minimum_exhaust_leaving_temperature_c']=14.
    elif method=='DIRECT':
        ctl['frost_protection']['direct_upper_outdoor_limit_c']=13.
    elif method=='INDIRECT_BYPASS':
        ctl['frost_protection']['minimum_exhaust_leaving_temperature_c']=17.
        ctl['controlled_temperature_interpretation']='EPB_Center_2022_comment10_proposal'
    if method=='CONTROLLED_PREHEAT':
        ctl.update(heat_recovery_control='controlled',
            recovery_control_applicability='owned_controlled_dry_core_39_48_on_balanced_post_recovery_recirculation',
            controlled_temperature_interpretation='EPB_Center_2022_comment10_proposal')
    p.update(central_groups=[group],moisture_network=dict(method='ISO52016-6.5.14-previous-hour-donor-water-network-v1',
        source_basis=basis('one-room-explicit-return-water'),adjacent_water_boundary='previous_hour_actual_donor_water_content',passive_zones=[]))
    active=systems.ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    bad=deepcopy(raw);bad['ahu_nameplates']={'actual':dict(system_id=p['system_id'],nominal_supply_flow_m3_h=125.,source_basis=basis('contradictory-nameplate'))}
    with pytest.raises(ValueError,match='contradicts'):systems.ActiveSystems.model_validate(bad)
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    assert result['thermal']['annual_heating_need_kwh']==pytest.approx(0.,abs=1e-6)
    # Recirculated stream changes plant/air bookkeeping, not the actual
    #50% recovery of100m³/h outdoor air between10 and20°C.
    inlet=12.75 if method in ('INDIRECT_PREHEAT','CONTROLLED_PREHEAT') else 10.
    eta={'DIRECT':.4,'INDIRECT_BYPASS':.3,'UPSTREAM_RETURN':.15,'UPSTREAM_CURVE':.2*.25**.4,'UPSTREAM_MOISTURE':.15}.get(method,.5)
    if method in ('UPSTREAM_ROTOR','UPSTREAM_OTHER','UPSTREAM_OTHER_CONTROLLED','UPSTREAM_ROTOR_SPEED'):
        eta=.2*.25**.4
        if method.startswith('UPSTREAM_ROTOR'):eta*=1.0182-.0352*1.276**-2.7
    if method.startswith('UPSTREAM_LOOP'):
        eta=.2*.25**.4
    gas=1.204*100*.000279*(20-inlet)*(1.-eta)*8760/.95
    if modulated:
        # Warm hours need no post-recovery coil heat. Cold hours run
        # full recovery before the fan, with one 400 m³/h coil.
        gas=1.204*400*.000279*(19.53-(17.5+eta*2.5))*4380/.95
    assert result['systems']['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(gas,abs=1e-5)
    assert p['zones'][0]['auxiliary_electricity_kwh']==[0.]*8760
    fan=(2*400*800/3600000)*8760
    purchased=1.204*100*.000279*(inlet-10.)*8760
    auxiliary={'UPSTREAM_MOISTURE':.01,'UPSTREAM_ROTOR':.12,'UPSTREAM_ROTOR_SPEED':.12}.get(method,0.)*8760
    if method.startswith('UPSTREAM_LOOP'):
        auxiliary=.00003*400.*.5**2.5*8760
    assert result['systems']['carrier_end_uses_kwh']['electricity']['ventilation']==pytest.approx(fan+purchased+auxiliary,abs=1e-5)
    assert result['physical_input'].zones[0].active_ahu_supply.recirculated_flow_m3_h==pytest.approx([300.]*8760,abs=1e-10)
    proof=binding.evaluate(cfg,compiled,result)
    assert proof['verified'],proof
    from backend import penb_active_reporting as reporting,penb_active_variants
    from test_penb_active_reporting import closed
    table=reporting.systems_table(dict(cases={'actual':{'systems':result['systems']}}),closed())
    device=table['active_AHU'][0]['recirculation']['devices'][0]
    assert device['nominal_supply_flow_m3_h']==400.
    assert device['annual_fan_electricity_kwh']==pytest.approx(fan,abs=1e-5)
    assert device['annual_actual_fresh_air_m3']==pytest.approx(100*8760,abs=1e-5)
    if method.startswith('UPSTREAM_'):
        from backend.penb_assessment_pdf import active_ahu_recirculation_frost_note
        assert device['upstream_frost_return']['annual_supply_through_core_m3']==400.*8760
        assert device['upstream_frost_return']['annual_extract_through_core_m3']==100.*8760
        assert device['upstream_frost_return']['hours_with_unmet_frost_limit']==0
        assert 'před výměníkem' in active_ahu_recirculation_frost_note(table['active_AHU'][0])
        if method=='UPSTREAM_CURVE':
            assert device['upstream_frost_return']['effectiveness_source']=='documented_dry_40_43_curve_on_actual_core_flows'
        if method=='UPSTREAM_MOISTURE':
            wet=device['upstream_frost_return']['moisture_recovery']
            assert wet['auxiliary_electricity_kwh']==pytest.approx(auxiliary)
            assert wet['signed_water_transfer_kg']==pytest.approx(.01*.1/(1.-.1)*8760,abs=1e-7)
            assert result['systems']['end_uses']['humidity']==0.
        if method=='UPSTREAM_OTHER_CONTROLLED':
            control=device['upstream_frost_return']['other_control']
            assert control['evaluated_hours']==8760
            assert control['maximum_recovery_air_path_fraction']==1.
            if modulated:
                expected_path=(19.53-19.5)/(eta*.5)
                assert control['minimum_recovery_air_path_fraction']==pytest.approx(expected_path,abs=1e-9)
                assert f'{expected_path:.1%} až 100.0%' in active_ahu_recirculation_frost_note(table['active_AHU'][0])
                hourly=result['current_ahu_result']['zones']['Z1']['hourly']
                for i,row in enumerate(hourly):
                    upstream=row['upstream_frost_return']
                    expected=1. if i%2 else expected_path
                    assert upstream['other_control']['actual_recovery_air_path_fraction']==pytest.approx(expected,abs=1e-9)
                    mixed=17.5 if i%2 else 19.5
                    assert upstream['other_control']['full_available_supply_temperature_c']==pytest.approx(
                        mixed+eta*(20.-mixed),abs=1e-9)
                    assert upstream['other_control']['attained_supply_temperature_c']==pytest.approx(
                        mixed+expected*eta*(20.-mixed),abs=1e-9)
                    assert upstream['attained_exhaust_temperature_c']==pytest.approx(
                        20.-(10.*eta if i%2 else .12),abs=1e-9)
                    moisture_factor=.8 if i%2 else .2+2.*(expected_path-.5)*(.8-.2)
                    assert upstream['core_product']['actual_moisture_effectiveness']==pytest.approx(
                        .1*moisture_factor,abs=1e-9)
                    assert abs(upstream['moisture_recovery']['water_balance_residual_kg'])<1e-12
                    assert upstream['moisture_recovery']['auxiliary_electricity_kwh']==0.
            else:
                assert control['minimum_recovery_air_path_fraction']==1.
        if method=='UPSTREAM_ROTOR_SPEED':
            control=device['upstream_frost_return']['rotor_speed']
            assert control['hours_at_maximum']==control['evaluated_hours']==8760
            assert control['maximum_attained_rpm']==20.
            assert 'Požadavek D.2' in active_ahu_recirculation_frost_note(table['active_AHU'][0])
        if method in ('UPSTREAM_ROTOR','UPSTREAM_OTHER','UPSTREAM_OTHER_CONTROLLED','UPSTREAM_ROTOR_SPEED'):
            wet=device['upstream_frost_return']['moisture_recovery']
            assert wet['auxiliary_electricity_kwh']==pytest.approx(auxiliary)
            assert wet['signed_water_transfer_kg']>0.
            assert result['systems']['end_uses']['humidity']==0.
        if method.startswith('UPSTREAM_LOOP'):
            assert device['upstream_frost_return']['liquid_loop']['pump_auxiliary_electricity_kwh']==pytest.approx(auxiliary)
            assert 'Kapalinový okruh' in active_ahu_recirculation_frost_note(table['active_AHU'][0])
    elif method!='legacy':
        assert device['frost_protection']['actual_electricity90_kwh']==pytest.approx(purchased)
        assert device['frost_protection']['annual_core_air_m3']==pytest.approx(100*8760)
        from backend.penb_assessment_pdf import active_ahu_recirculation_frost_note
        label={'INDIRECT_PREHEAT':'elektrický předehřev','CONTROLLED_PREHEAT':'elektrický předehřev','DIRECT':'přímé odmrazování',
            'INDIRECT_BYPASS':'nepřímý obtok'}[method]
        assert label in active_ahu_recirculation_frost_note(table['active_AHU'][0])
    counter=penb_active_variants.thermal_counterfactual(result['physical_input'],active,cfg,compiled['services'])
    assert counter['annual_heating_need_kwh']==pytest.approx(result['thermal']['annual_heating_need_kwh'],abs=1e-6)


@pytest.mark.parametrize('kind',['steam','adiabatic','cooling'])
def test_shared_recirculated_treatment_has_one_real_humidifier_or_cold_capacity(kind):
    from backend import penb_active_central_ahu as central,penb_active_moisture_network as water
    case,p,s=source(kind);g=p.central_groups[0]
    if kind=='adiabatic':
        raw=p.model_dump(mode='json');raw['zones'][0]['humidifier']['design_airflow_m3_h']=160.;p=a.AnnualAHU.model_validate(raw);g=p.central_groups[0]
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})for _ in range(8760)])
    native={z.id:z for z in case.zones};previous={'Z1':.004,'Z2':.008};extra={z.zone_id:z.unrecovered_flow_m3_h for z in p.zones}
    views,fractions=central.views(p,s)
    records,actuals,receipt=central.hour(p,g,native=native,thermal=thermal,services=s,extra=extra,previous=previous,
        k=0,n=744,incoming=water.graph(case)[0],branch_views=views,fractions=fractions)
    assert receipt['one_physical_capacity_budget']
    assert records['Z1']['supply_temperature_c']==pytest.approx(records['Z2']['supply_temperature_c'],abs=1e-10)
    assert records['Z1']['supply_humidity_ratio_kg_kg']==pytest.approx(records['Z2']['supply_humidity_ratio_kg_kg'],abs=1e-12)
    if kind=='cooling':
        assert receipt['served_cooling_kwh']==pytest.approx(.03,abs=1e-10)
    else:
        assert receipt['generated_humidifier_water_kg']==pytest.approx(.001,abs=1e-12)
        if kind=='steam':assert sum(r['steam_electricity_kwh']for r in records.values())==pytest.approx(.001*.680,abs=1e-12)
    for z,actual in actuals.items():
        assert abs(actual['water_balance_residual_kg'])<1e-12
        assert actual['recirculation_water']['actual_total_supply_flow_m3_h']==g.recirculation.actual_supply_flow_by_zone[z][0]


def test_controlled_recovery_bypass_and_printed_proposal_are_not_silently_interchanged(executed):
    from backend import penb_active_moisture_network as water
    case,p,s,t,_,_=executed;raw=p.model_dump(mode='json');raw['zones'][0]['supply_target_temperature_c']=[14.]*8760
    ctl=raw['central_groups'][0]['recirculation'];ctl.update(recirculation_control='FIX',heat_recovery_control='controlled')
    p=a.AnnualAHU.model_validate(raw)
    kwargs=dict(native={z.id:z for z in case.zones},thermal=t,services=s,background={z.zone_id:z.unrecovered_flow_m3_h for z in p.zones},
        previous={'Z1':.004,'Z2':.008},k=0,n=744,incoming=water.graph(case)[0])
    with pytest.raises(ValueError,match='Unusable source recirculation'):r.common_state(p,p.central_groups[0],**kwargs)
    raw['central_groups'][0]['recirculation']['controlled_temperature_interpretation']='EPB_Center_2022_comment10_proposal'
    p=a.AnnualAHU.model_validate(raw);state=r.common_state(p,p.central_groups[0],**kwargs)
    assert state['before_t']==pytest.approx(14.,abs=1e-12)
    assert state['recirculation']['actual_recovery_temperature_c']==10.
    assert state['recirculation']['EPB_proposal_is_not_official_corrigendum']
    assert sum(state['fresh_by_zone'].values())>40.


def test_real_next_save_API_preserves_RCA_control_and_source_flow_vectors(intake_context):
    from backend import penb,penb_workflow,penb_project_adapter,penb_active_intake as intake
    from test_penb_active_ahu_annual import profile
    from test_penb_active_intake import _diff
    from test_penb_active_combinations import source as original
    doc,body,_,client=intake_context;records=penb.input_map(doc);zid=doc.rooms[0].id
    zones=deepcopy(records['zones']);zones['value']['calculation']['zones'][zid].update(mechanical_ventilation=True,heat_recovery_efficiency=0.,fan_count=2)
    vent=deepcopy(records['ventilation']);vent['value'].update(mode='mechanical',details='Authored recirculated source preparation witness.')
    draft=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[zones,vent]));cfg=penb_workflow.configuration(draft)
    compiled=penb_project_adapter.compile_project(draft,cfg);s=compiled['services'];q=s['zones'][zid]['mechanical_flow_m3_h'];assert max(q)>0
    a0=profile(compiled['actual'],s).model_dump(mode='json');a0['zones'][0].update(zone_id=zid,flow_scope=design.BRANCH,
        air_volume_m3=s['zones'][zid]['volume_m3'],unrecovered_flow_m3_h=[cfg.zones[zid].infiltration_air_changes*s['zones'][zid]['volume_m3']]*8760)
    _,template,_=source();g=template.central_groups[0].model_dump(mode='json')
    g.update(room_ids=[zid],equipment_owner_room_id=zid,humidity_control='intersection_of_served_room_supply_limits',critical_room_id=None)
    g['recirculation'].update(nominal_supply_flow_m3_h=4*max(q),actual_supply_flow_by_zone={zid:[4*v for v in q]},design_required_outdoor_flow_by_zone={zid:max(q)})
    a0.update(central_groups=[g],moisture_network=dict(method='ISO52016-6.5.14-previous-hour-donor-water-network-v1',source_basis=basis('next-save-water'),
        adjacent_water_boundary='previous_hour_actual_donor_water_content',passive_zones=[]),physical_input_sha256='a'*64,services_sha256='b'*64)
    _,_,old=original(dhw=False);coil=old.coil_supplies['actual'][0].model_dump(mode='json');coil['zone_id']=zid
    vent['source_refs']=[dict(asset_id='active-original',page=1)];vent['value']['pipeline_systems']=dict(ahu={'actual':a0},coil_supplies={'actual':[coil]})
    raw=body.model_dump(mode='json');raw['inputs'].extend([penb.Input.model_validate(zones).model_dump(mode='json'),penb.Input.model_validate(vent).model_dump(mode='json')])
    before=intake.Request.model_validate(raw).model_dump(mode='json');reply=client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs',json=before)
    assert reply.status_code==200,reply.text[:1200]
    after={r['key']:r for r in reply.json()['configuration']['inputs']}
    changes={p for row in before['inputs'] for p in _diff(row,after[row['key']])}
    assert changes=={'/value/pipeline_systems/ahu/actual/physical_input_sha256','/value/pipeline_systems/ahu/actual/services_sha256',
        '/value/pipeline_systems/chp/actual/physical_input_sha256','/value/pipeline_systems/chp/actual/services_sha256',
        '/value/pipeline_systems/chp/classification/physical_input_sha256','/value/pipeline_systems/chp/classification/services_sha256'}
    assert reply.json()['numeric_equipment_schedules_and_source_operands_unchanged']


def test_upstream_other_uses_actual_partial_bypass_and_mixed_inlet():
    from backend import penb_active_moisture_network as water
    case,profile,services=source()
    profile=with_frost(profile,method='UPSTREAM_OTHER_CONTROLLED')
    profile.zones[0].supply_target_temperature_c[0]=20.
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)})])
    kwargs=dict(native={z.id:z for z in case.zones},thermal=thermal,services=services,
        background={z.zone_id:z.unrecovered_flow_m3_h for z in profile.zones},
        previous={'Z1':.002,'Z2':.004},k=0,n=744,incoming=water.graph(case)[0])
    group=profile.central_groups[0]
    device=group.recirculation.upstream_frost_return
    domain=device.core_product.controlled_moisture_function.state_domain
    domain.minimum_before_supply_temperature_c=19.
    state=r.common_state(profile,group,**kwargs)
    book=state['recirculation']['upstream_frost_return']
    path=.25/(.2*.25**.4*3.25)
    assert book['other_control']['actual_recovery_air_path_fraction']==pytest.approx(path)
    assert book['core_inlet_temperature_c']==19.75
    assert book['attained_exhaust_temperature_c']==22.
    assert state['before_t']==20.
    assert state['recirculation']['full_available_recovery_temperature_c']==pytest.approx(
        19.75+.2*.25**.4*3.25)
    assert book['core_product']['actual_moisture_effectiveness']==pytest.approx(.1*(.23+(path-.5)*2*(.92-.23)))
    assert abs(book['moisture_recovery']['water_balance_residual_kg'])<1e-12
    assert book['moisture_recovery']['auxiliary_electricity_kwh']==0.
    device.minimum_exhaust_leaving_temperature_c=22.1
    frost=r.common_state(profile,group,**kwargs)['recirculation']
    assert frost['upstream_frost_return']['frost_limit_unmet']
    assert 'RCA_upstream_attained_exhaust_frost_limit_unmet' in frost['requirements']
    assert frost['upstream_frost_return']['other_control']==book['other_control']
    device.minimum_exhaust_leaving_temperature_c=0.
    invalid=device.model_dump(mode='json')
    invalid.pop('other_upstream_A7_basis')
    with pytest.raises(ValueError,match='A.7'):
        design.UpstreamFrostReturn.model_validate(invalid)
    domain.minimum_before_supply_temperature_c=20.
    with pytest.raises(ValueError):
        r.common_state(profile,group,**kwargs)
    # Informative B.7 is a separate source choice and can still use the
    # thermal bypass. It must not carry the manufacturer's moisture map.
    product=invalid['core_product']
    product.update(moisture_method='informative_B7_zero_OTHER_moisture_recovery',
        nominal_moisture_effectiveness=0.,controlled_moisture_function=None)
    group.recirculation.upstream_frost_return=design.UpstreamFrostReturn.model_validate(invalid)
    dry=r.common_state(profile,group,**kwargs)['recirculation']['upstream_frost_return']
    assert dry['other_control']['actual_recovery_air_path_fraction']==pytest.approx(path)
    assert dry['moisture_recovery']['signed_water_transfer_kg']==0.
