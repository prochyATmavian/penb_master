"""Primary-D2 dependency evidence only; no combined-source/main claim yet."""
from pathlib import Path
import importlib.util
import pytest
from backend import penb_rotary_preheat_control as dependency,penb_detailed_heat_recovery as plate
from test_penb_ahu_frost_preheat import product as bare
from test_penb_ground_frost_preheat46 import product as ground
from test_penb_owned_m5_energy44 import source44


def literal_actual(required,extract):
    # Independent hand function: B=-10, E near20, limit0, ratio47=1,
    # all requested body heat served, source D1 in modulation gives etaD2.
    frost=max(-10.,required-extract)
    eta=(required+10.)/(extract+10.)
    return frost+eta*(extract-frost)


def test_literal_D2_uses_before_frost_ODApreh_and_actual_outlet_is_not_ideal_target():
    r=dependency.actual_partials(before_ODApreh_c=-10.,extract_HR_inlet_c=20.,required_HR_c=10.5,
        attained_frost_inlet_c=-9.5,frost_request_partial=1.,frost_return_partial=-1.,
        actual_temperature_effectiveness=20.5/30.,branch='modulating_literal_D2')
    assert r['actual_core_temperature_c']==pytest.approx(10.658333333333333,abs=1e-13)
    assert r['actual_core_temperature_c']!=10.5
    assert r['core_request_at_fixed_return']==pytest.approx(1.3,abs=1e-14)
    step=1e-4
    assert r['core_request_at_fixed_return']==pytest.approx((literal_actual(10.5+step,20.)-literal_actual(10.5-step,20.))/(2*step),abs=1e-9)
    assert r['return_at_fixed_core_request']==pytest.approx((literal_actual(10.5,20.+step)-literal_actual(10.5,20.-step))/(2*step),abs=1e-9)


@pytest.mark.parametrize('branch,eta,expected_r,expected_e',[
    ('stopped',0.,1.,-1.),('maximum',.3,.7,-.4),('fixed_NO_CTRL',.7,.3,.4)])
def test_stopped_max_and_fixed_branches_keep_actual_preheater_partials(branch,eta,expected_r,expected_e):
    r=dependency.actual_partials(before_ODApreh_c=-10.,extract_HR_inlet_c=20.,required_HR_c=20.,
        attained_frost_inlet_c=0.,frost_request_partial=1.,frost_return_partial=-1.,actual_temperature_effectiveness=eta,branch=branch)
    assert r['core_request_at_fixed_return']==pytest.approx(expected_r,abs=1e-14)
    assert r['return_at_fixed_core_request']==pytest.approx(expected_e,abs=1e-14)


def test_limited_body_does_not_gain_an_ideal_frost_temperature_derivative():
    r=dependency.actual_partials(before_ODApreh_c=-10.,extract_HR_inlet_c=20.,required_HR_c=20.,
        attained_frost_inlet_c=-8.,frost_request_partial=0.,frost_return_partial=0.,actual_temperature_effectiveness=.3,branch='maximum')
    assert r['core_request_at_fixed_return']==0.
    assert r['return_at_fixed_core_request']==.3
    assert r['actual_core_temperature_c']==pytest.approx(.4,abs=1e-14)


@pytest.mark.parametrize('fault',['substituted_eta','wrong_branch','fake_stopped_eta','zero_denominator','infinite_value'])
def test_no_silent_D2_replacement_or_invalid_actual_branch(fault):
    args=dict(before_ODApreh_c=-10.,extract_HR_inlet_c=20.,required_HR_c=10.5,attained_frost_inlet_c=-9.5,
        frost_request_partial=1.,frost_return_partial=-1.,actual_temperature_effectiveness=20.5/30.,branch='modulating_literal_D2')
    if fault=='substituted_eta':args['actual_temperature_effectiveness']=20./29.5
    elif fault=='wrong_branch':args['branch']='ideal_requested_temperature'
    elif fault=='fake_stopped_eta':args['branch']='stopped'
    elif fault=='zero_denominator':args['extract_HR_inlet_c']=-10.
    else:args['frost_return_partial']=float('inf')
    with pytest.raises(ValueError):dependency.actual_partials(**args)


@pytest.mark.parametrize('kind',['old_f1','owned35','ground'])
@pytest.mark.parametrize('upper',[False,True])
@pytest.mark.parametrize('capacity',[3.,.01])
def test_shared_actual_preheater_context_keeps_complete_before47_core_results(kind,upper,capacity):
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before47-penb_detailed_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before47_plate',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=ground()if kind=='ground'else bare()
    if kind=='owned35':raw['frost_protection']['preheater']=source44()
    raw['frost_protection']['preheater']['maximum_electric_input_kw']=capacity
    b=0. if kind=='ground'else -10.
    if upper:raw['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
    args=dict(k=0,outdoor_c=-10.,before_temperature_c=b+(.2 if upper else 0.),before_x=.002,return_temperature_c=20.,return_x=.003,
        supply_m3_h=100.,extract_m3_h=120.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    if upper:args['upstream_supply_fan_air_heat_kwh']=1.204*100*.000279*.2
    if kind!='old_f1':args['_minimum_outdoor_factor35']=.8
    if kind=='ground':args['_ground_preheater_before_fan_temperature_c']=b
    a=plate.Source.model_validate(raw);before=old.Source.model_validate(raw)
    assert a.model_dump(mode='json')==before.model_dump(mode='json')
    assert plate.hour(a,**args)==old.hour(before,**args)
