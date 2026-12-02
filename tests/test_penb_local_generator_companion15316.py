"""Independent analytical witnesses for the selected primary TR AnnexB law.

The oracle uses fixed fuel-input witnesses and explicit component kW, or
solves a hand-reduced polynomial; it never interpolates the implementation's
total loss factors. Product data below are synthetic, not normative defaults.
"""
from copy import deepcopy
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
import pytest
from pydantic import ValidationError
from backend import penb_local_generation15316 as local

BASIS=dict(title='Synthetic independent primary-companion component-loss witness',edition='2026-10-29',
    locator='Declared LHV inputs, absolute envelope/flow losses and analytically reduced balance; not normative default data',sha256='f'*64)


def loss(**changes):
    value=dict(method=local.LOSS_METHOD,source_basis=BASIS,product_basis=BASIS,operating_basis=BASIS,
        equipment_kind='air_heater',fuel_energy_basis='net_calorific_value',nominal_fuel_input_kw=10.,
        chimney_loss_on_percent=20.,chimney_loss_basis='sensible_only_excluding_condensation',
        actual_air_temperature_c=20.,test_air_temperature_c=20.,air_temperature_definition='air_heater_inlet_air',
        temperature_correction_percent_points_per_k=0.,chimney_load_exponent=0.,load_fraction=1.,
        envelope_loss_percent=0.,envelope_location_factor=0.,pilot_loss_percent=1.,combustion_efficiency_lhv=.9,
        ventilation=dict(source_basis=BASIS,mode='flue_connected_none',specific_flow_m3_h_per_kw=0.,
            exhaust_temperature_c=20.,outdoor_temperature_c=0.,allocation='generator_only_not_duplicated_in_M2'))
    value.update(changes);return value


def minimum(**changes):
    value=dict(source_basis=BASIS,fuel_input_kw=4.,chimney_loss_on_percent=10.,combustion_efficiency_lhv=.9,
        burner_auxiliary_kw=.04,blower_auxiliary_kw=.08,minimum_ventilation_flow_fraction=1.)
    value.update(changes);return value


def profile(**changes):
    value=dict(method=local.PROFILE_METHOD_TR,system_id='local-primary-AnnexB01',source_basis=BASIS,fuel_carrier='gas',
        control='on_off',loss_factors=loss(),burner_auxiliary_kw=.1,blower_auxiliary_kw=.2,standby_auxiliary_kw=.01,
        useful_auxiliary_heat_fraction=.8,useful_auxiliary_boundary_basis=BASIS,minimum=None,
        formula_policy=dict(source_basis=BASIS,energy_balance='fuel_plus_utilized_auxiliary',
            modulation_losses='component_losses_at_current_input_TR_B3',include_literal_diagnostics=True))
    value.update(changes);return value


def interval(**changes):
    value=dict(profile=profile(),operating_basis=BASIS,zone_id='Z1',role='actual',hour_of_year=19,
        demand_port_sha256='c'*64,required_useful_heat_kwh=4.,interval_hours=1.,available_operation_hours=1.,
        actual_air_temperature_c=20.,outdoor_temperature_c=0.,exhaust_temperature_c=20.)
    value.update(changes);return value


def flow_profile(flow_fraction=.4,mode='interlocked',**changes):
    # 10kW*(50/6.8 m3/h/kW)*.34Wh/m3/K*20K=500W.
    l=loss(envelope_loss_percent=10.,envelope_location_factor=1.,pilot_loss_percent=0.)
    l['ventilation'].update(mode=mode,specific_flow_m3_h_per_kw=float(D(50)/D('6.8')))
    value=profile(control='modulating',loss_factors=l,minimum=minimum(fuel_input_kw=5.,
        chimney_loss_on_percent=25.,burner_auxiliary_kw=0.,blower_auxiliary_kw=0.,
        minimum_ventilation_flow_fraction=flow_fraction),burner_auxiliary_kw=0.,blower_auxiliary_kw=0.,
        standby_auxiliary_kw=0.,useful_auxiliary_heat_fraction=0.)
    value.update(changes);return value


def assert_closed(out):
    p=out['ports']
    assert p['fuel_input_kwh']+p['auxiliary_electricity_kwh']==pytest.approx(
        p['useful_heat_delivered_kwh']+p['excess_heat_kwh']+p['thermal_loss_kwh']+p['unrecovered_auxiliary_energy_kwh'],abs=1e-9)
    assert abs(p['energy_balance_residual_kwh'])<1e-9
    assert p['additional_zone_gain_kwh']==p['excess_heat_kwh']
    assert p['recoverable_heat_kwh']==0.
    assert out['method']==local.INTERVAL_METHOD_TR
    assert out['selected_primary_AnnexB_balance_derivation_verified']
    assert out['selected_primary_AnnexB_component_loss_law_used']
    assert out['source_equation_issues_applied']==[]
    assert not out['official_EN_corrigendum_verified']
    assert not out['whole_standard_verified']
    assert not out['national_reference_verified']
    assert not out['whole_PENB_accepted']
    assert not out['can_issue']


def test_primary_B2_nonlinear_auxiliary_fraction_uses_independent_absolute_heat_identity():
    # Q=10[.8b-.01(1-b)]+.8[.1b+.2+.01(1-b)]=8.172b+.068.
    beta=(D(4)-D('.068'))/D('8.172')
    out=local.calculate_interval(interval())
    assert out['ports']['fuel_input_kwh']==pytest.approx(float(10*beta),abs=1e-9)
    assert out['load_or_modulation_fraction']==pytest.approx(float(beta),abs=1e-10)
    assert out['literal_print_discrepancies_reconciled_by_selected_companion']==[37]
    assert abs(out['printed_formula_diagnostics']['Eq37']['physical_balance_residual_kwh'])>1e-4
    assert_closed(out)


def test_primary_B3_minimum_cycling_matches_independent_balance_with_explicit_standby_extension():
    # Q=4[.9b-.025(1-b)]+.8[.04b+.08+.01(1-b)]=3.724b-.028.
    out=local.calculate_interval(interval(profile=profile(control='modulating',minimum=minimum()),required_useful_heat_kwh=2.))
    beta=(D(2)+D('.028'))/D('3.724')
    assert out['ports']['fuel_input_kwh']==pytest.approx(float(4*beta),abs=1e-9)
    assert out['literal_print_discrepancies_reconciled_by_selected_companion']==[61]
    assert out['operating_mode']=='ONOFF_at_minimum_input'
    assert_closed(out)


def test_constant_absolute_envelope_loss_differs_from_legacy_total_factor_interpolation():
    # Current-input chimney plus .2kW fixed envelope, aux=.03P with80%heat:
    # Q=(29/30+.024)P-P^2/60-.2, Q6 =>P^2-59.44P+372=0.
    power=(D('59.44')-(D('59.44')**2-4*D(372)).sqrt())/2
    l=loss(envelope_loss_percent=2.,envelope_location_factor=1.)
    req=interval(profile=profile(control='modulating',minimum=minimum(),loss_factors=l),required_useful_heat_kwh=6.)
    out=local.calculate_interval(req)
    assert out['ports']['fuel_input_kwh']==pytest.approx(float(power),abs=1e-9)
    assert out['loss_source_book']['current_input_component_losses']['constant_corrected_envelope_loss_kw']==pytest.approx(.2)
    legacy=deepcopy(req);legacy['profile']['method']=local.PROFILE_METHOD
    legacy['profile']['formula_policy']['modulation_losses']='total_corrected_ON_endpoints'
    del legacy['profile']['minimum']['minimum_ventilation_flow_fraction']
    old=local.calculate_interval(legacy)
    assert abs(old['ports']['fuel_input_kwh']-out['ports']['fuel_input_kwh'])>.01
    assert not old['selected_primary_AnnexB_balance_derivation_verified']
    assert_closed(out)


@pytest.mark.parametrize('fraction,heat,minheat',[(.4,4.4625,2.55),(1.,4.3125,2.25)])
def test_current_input_component_witness_has_constant_envelope_and_sourced_variable_flow(fraction,heat,minheat):
    # P7.5: chimney22.5%=>1.6875kW; envelope1kW;
    # vent500W*[fmin+(1-fmin)*.5]=>.35kW(fmin.4) or.5kW(fmin1).
    prof=flow_profile(fraction)
    out=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=heat))
    p=out['ports'];book=out['loss_source_book']['current_input_component_losses']
    assert p['fuel_input_kwh']==pytest.approx(7.5,abs=1e-9)
    assert p['auxiliary_electricity_kwh']==0.
    assert book['current_chimney_loss_percent']==pytest.approx(22.5)
    assert book['constant_corrected_envelope_loss_kw']==1.
    assert book['current_ventilation_flow_fraction']==pytest.approx((1+fraction)/2)
    assert book['current_induced_ventilation_loss_kw']==pytest.approx(.5*(1+fraction)/2)
    low=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=minheat))
    high=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=minheat+1e-6))
    cap=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=20.))
    assert low['operating_mode']=='ONOFF_at_minimum_input'
    assert low['ports']['fuel_input_kwh']==pytest.approx(5.,abs=1e-9)
    assert high['operating_mode']=='continuous_modulation'
    assert high['ports']['fuel_input_kwh']-low['ports']['fuel_input_kwh']<2e-6
    assert cap['ports']['fuel_input_kwh']==pytest.approx(10.)
    assert cap['ports']['maximum_useful_heat_kwh']==pytest.approx(6.5)
    assert cap['ports']['unmet_useful_heat_kwh']==pytest.approx(13.5)
    assert_closed(out);assert_closed(low);assert_closed(high);assert_closed(cap)


@pytest.mark.parametrize('mode,denominator,offset',[('interlocked','2.65','.1'),('not_interlocked','2.85','.3')])
def test_minimum_cycle_fan_setting_and_burner_interlock_are_distinct_explicit_operands(mode,denominator,offset):
    prof=flow_profile(.4,mode=mode);prof['loss_factors']['pilot_loss_percent']=1.
    # MinON:3.75-1-.2=2.55kW; OFF:.1kWpilot+[.2kWfan if notinterlocked].
    beta=(D(1)+D(offset))/D(denominator)
    out=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=1.))
    assert out['ports']['fuel_input_kwh']==pytest.approx(float(5*beta),abs=1e-9)
    book=out['loss_source_book']['minimum']
    assert book['minimum_ventilation_flow_fraction']==.4
    assert book['minimum_corrected_on_loss_percent']==pytest.approx(49.)
    assert book['minimum_corrected_off_loss_percent']==pytest.approx(float(D(offset)/D(5)*100))
    assert_closed(out)


def test_current_input_condensation_fraction_has_its_own_endpoints_and_is_not_fixed_absolute():
    prof=flow_profile();prof['loss_factors']['combustion_efficiency_lhv']=1.10
    prof['minimum']['combustion_efficiency_lhv']=1.05
    # CurrentP7.5 recovered condensation7.5%=.5625kW;4.4625+.5625=5.025.
    out=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=5.025))
    assert out['ports']['fuel_input_kwh']==pytest.approx(7.5,abs=1e-9)
    assert out['loss_source_book']['current_input_component_losses']['current_condensation_recovery_percent']==pytest.approx(7.5)
    assert_closed(out)


def test_specific_normative_EN67_68_absolute_auxiliary_interpolation_is_retained():
    prof=flow_profile();prof.update(burner_auxiliary_kw=.3,blower_auxiliary_kw=.4,useful_auxiliary_heat_fraction=.8)
    prof['minimum'].update(burner_auxiliary_kw=.1,blower_auxiliary_kw=.1)
    # P7.5 uses B.2L.25=>.45kW,80%utilized=>.36kW, output4.8225.
    out=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=4.8225))
    assert out['ports']['fuel_input_kwh']==pytest.approx(7.5,abs=1e-9)
    assert out['ports']['auxiliary_electricity_kwh']==pytest.approx(.45)
    assert out['ports']['useful_auxiliary_heat_kwh']==pytest.approx(.36)
    assert out['ports']['unrecovered_auxiliary_energy_kwh']==pytest.approx(.09)
    assert 'Eq67/68/72' in out['loss_source_book']['auxiliary_interpolation_source']
    assert_closed(out)


def test_warm_signed_induced_flow_is_scaled_at_minimum_without_discarding_ambient_gain():
    prof=flow_profile(.4,mode='not_interlocked');prof['loss_factors'].update(envelope_loss_percent=0.,pilot_loss_percent=0.)
    # AtT_ex20,T_out30 nominal ventilation=-.25kW, minflow.4 gives-.1kW evenOFF.
    out=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=0.,outdoor_temperature_c=30.))
    assert out['ports']['fuel_input_kwh']==0.
    assert out['ports']['thermal_loss_kwh']==pytest.approx(-.1)
    assert out['ports']['additional_zone_gain_kwh']==pytest.approx(.1)
    assert_closed(out)


def test_selected_source_bundle_and_review_hashes_bind_only_the_explicit_v3_result():
    out=local.calculate_interval(interval())
    proof=out['source_provenance']['selected_primary_companion']
    for key,path in [('selected_photo_bundle_sha256','data/penb-standards/505310/photo-source-2026-10-29/bundle001.json'),
        ('selected_source_review_sha256','artifacts/penb-local-cold-closure-2026-10-29/local002/source-review001.json')]:
        assert proof[key]==hashlib.sha256(Path(path).read_bytes()).hexdigest()
    assert proof==out['selected_primary_AnnexB_proof']
    assert len(proof['locators'])==5
    assert not out['formal_standard_interpretation_verified']
    assert local.contract()['selected_primary_AnnexB_balance_derivation_verified']


def test_frozen_v2_replays_retain_exact_numeric_ports_and_existing_method():
    replay=json.loads(Path('artifacts/penb-local-cold-closure-2026-10-29/local001/component-replay001.json').read_text())
    for case in replay['cases']:
        out=local.calculate_interval(case['request'])
        assert out['method']==local.INTERVAL_METHOD
        assert out['ports']==case['result']['ports']
        assert not out['selected_primary_AnnexB_balance_derivation_verified']


@pytest.mark.parametrize('change',['v3_with_old_policy','v2_with_new_policy','missing_minimum_flow','v2_ignores_new_flow',
    'flow_above_one','flow_negative','flow_bool','flow_string'])
def test_method_policy_and_minimum_flow_are_explicit_fail_closed_source_choices(change):
    req=interval(profile=flow_profile());p=req['profile']
    if change=='v3_with_old_policy':p['formula_policy']['modulation_losses']='total_corrected_ON_endpoints'
    elif change=='v2_with_new_policy':p['method']=local.PROFILE_METHOD
    elif change=='missing_minimum_flow':del p['minimum']['minimum_ventilation_flow_fraction']
    elif change=='v2_ignores_new_flow':
        p['method']=local.PROFILE_METHOD;p['formula_policy']['modulation_losses']='total_corrected_ON_endpoints'
    else:p['minimum']['minimum_ventilation_flow_fraction']={'flow_above_one':1.1,'flow_negative':-.1,'flow_bool':True,'flow_string':'.4'}[change]
    with pytest.raises(ValidationError):local.calculate_interval(req)


def replay_cases():
    """v3 positive requests for root's real MCP transport replay, not oldv2."""
    cases=[('B2-ONOFF-nonzero-aux',interval(),{'beta':float((D(4)-D('.068'))/D('8.172'))}),
        ('B3-minimum-ONOFF-nonzero-aux',interval(profile=profile(control='modulating',minimum=minimum()),required_useful_heat_kwh=2.),
            {'fuel_kwh':float(4*(D(2)+D('.028'))/D('3.724'))})]
    for fraction,heat,minheat in [(.4,4.4625,2.55),(1.,4.3125,2.25)]:
        for tag,q,expected in [('mid',heat,{'fuel_kwh':7.5}),('minimum',minheat,{'fuel_kwh':5.}),
            ('capacity',20.,{'fuel_kwh':10.,'maximum_heat_kwh':6.5})]:
            cases.append((f'B3-flow-{fraction}-{tag}',interval(profile=flow_profile(fraction),required_useful_heat_kwh=q),expected))
    prof=flow_profile();prof.update(burner_auxiliary_kw=.3,blower_auxiliary_kw=.4,useful_auxiliary_heat_fraction=.8)
    prof['minimum'].update(burner_auxiliary_kw=.1,blower_auxiliary_kw=.1)
    cases.append(('B3-EN67-68-nonproportional-aux',interval(profile=prof,required_useful_heat_kwh=4.8225),
        {'fuel_kwh':7.5,'auxiliary_kwh':.45,'utilized_auxiliary_kwh':.36}))
    l=loss(envelope_loss_percent=2.,envelope_location_factor=1.)
    power=(D('59.44')-(D('59.44')**2-4*D(372)).sqrt())/2
    cases.append(('B3-constant-envelope-polynomial',interval(profile=profile(control='modulating',minimum=minimum(),loss_factors=l),required_useful_heat_kwh=6.),
        {'fuel_kwh':float(power),'constant_envelope_kw':.2}))
    prof=flow_profile();prof['loss_factors']['combustion_efficiency_lhv']=1.10;prof['minimum']['combustion_efficiency_lhv']=1.05
    cases.append(('B3-current-input-condensation',interval(profile=prof,required_useful_heat_kwh=5.025),{'fuel_kwh':7.5}))
    for mode,den,offset in [('interlocked','2.65','.1'),('not_interlocked','2.85','.3')]:
        prof=flow_profile(.4,mode=mode);prof['loss_factors']['pilot_loss_percent']=1.
        cases.append((f'B3-minimum-fan-{mode}',interval(profile=prof,required_useful_heat_kwh=1.),
            {'fuel_kwh':float(5*(D(1)+D(offset))/D(den))}))
    return [dict(id=i,request=req,independent_expected=expected) for i,req,expected in cases]
