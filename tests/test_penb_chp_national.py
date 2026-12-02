"""Current Czech factors, distinct delivered/physical books, and ISO4–7/E12–14."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib,json
from pathlib import Path

import pytest
from backend import penb_chp_annual as annual,penb_chp_national as national
from test_penb_chp_annual import native,operands,profile,vector
from test_penb_chp import BASIS

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28/chp'
TARGET_SHA='25fea95f846fd06b6214b6140db3af5f1669b47bae99b1e4dfbf2cc3220f16ab'


def policy(aw=0.,*,benefit=False,gross=False):
    return national.NationalPolicy(method=national.METHOD,source_basis=BASIS,assessment_role='actual',
        allocation_criterion='Authored explicit mathematical assessment criterion for the test; no automatic national default',
        allocation_basis=BASIS,a_W=aw,a_Q=1.-aw,factor_source_basis=BASIS,fuel_carrier='gas',fuel_carrier_basis=BASIS,
        source_ledger_boundary='excludes_this_CHP_fuel_before_any_local_electricity_allocation',
        national_delivered_rule='gross_EPB_electric_service_plus_CHP_fuel_minus_excluded_production_resources',
        fuel_export_exclusion='allocated_resources_for_grid_and_nonEPB_energy_outside_EPB_boundary_CZ4_9',
        non_epb_boundary_basis=BASIS,
        generator_auxiliary_boundary='gross_product_with_external_auxiliary_service_consumption' if gross else 'NET_production_internal_aux_already_counted_only_terminal_deficit_is_external',
        export_benefit_selection='claim_actual_grid_export_only' if benefit else 'waive_optional_grid_export_benefit',
        export_evidence=dict(source_basis=BASIS,grid_connection_basis=BASIS,production_location='on_assessed_building',
            producer_allocation='only_assessed_building',connection='surplus_to_public_grid',
            surplus_handling='all_unconsumed_net_CHP_production_exported_to_grid',non_epb_local_benefit='not_claimed') if benefit else None)


def source(native,*,load=1.3,other=0.,electric=1.2,net=True,return_profile=False):
    p=profile(native[0],native[2]);p.availability=[True]+[False]*8759
    raw=p.profile.model_dump(mode='json');raw['minimum_continuous_thermal_output_kw']=.1
    raw['standby'].update(standing_heat_loss_kw=0.,pilot_thermal_input_kw=0.,auxiliary_power_kw=0.)
    for key,mult in [('chp100_sup0',1),('chp100_sup100',2)]:
        raw[key].update(thermal_output_kw=5.*mult,electric_output_kw=electric*mult,
            thermal_efficiency=5./7.25,electric_efficiency=electric/7.25,auxiliary_power_kw=.1*mult,
            overall_net_efficiency=None)
        if net:
            raw[key].update(electric_output_kw=(electric-.1)*mult,electric_efficiency=(electric-.1)/7.25,auxiliary_power_kw=None)
    if net:raw['electrical_output_boundary']='net_product_output_active_aux_already_included'
    p.profile=annual.penb_chp.DemandProfile.model_validate(raw)
    args=operands(native);args['generator_heat_by_service']=dict(heating=vector(5.),dhw=vector())
    args['electrical_load_by_service']={u:vector(load if u=='lighting' else 0.) for u in annual.USES}
    args['non_epb_load_kwh']=vector(other)
    physical=annual.calculate_annual_chp(p,**args)
    before={k:{u:vector() for u in national.ORDER} for k in ('electricity','gas')}
    before['electricity'].update(deepcopy(args['electrical_load_by_service']))
    return (physical,before,p,args) if return_profile else (physical,before)


def test_national_targets_precede_calculator_and_use_current_gas_factor():
    p=OUT/'national-independent-targets-before-implementation001.json'
    assert hashlib.sha256(p.read_bytes()).hexdigest()==TARGET_SHA
    d=json.loads(p.read_text());assert d['created_before_calculator_implementation'] and not d['production_imported']
    assert d['current_CZ_factors']['gas']=='1'


def test_same_source_has_distinct_physical_and_CZ_delivered_index(native):
    physical,before=source(native);p=policy()
    r=national.calculate_national(p,chp_result=physical,other_carriers_before_CHP_PV=before)
    assert r['annual']['physical_boundary_import_kwh']==pytest.approx(7.45)
    assert r['annual_delivered_kwh']==pytest.approx(8.55)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(7.67)
    assert r['statutory_nonrenewable_carrier_factors']['gas']==1.
    assert r['carriers']['gas']==pytest.approx(7.25)
    assert r['carriers']['electricity']==pytest.approx(1.3)
    assert r['annual_physical_carrier_import_kwh']['electricity']==pytest.approx(.2)
    assert r['primary_carrier_end_uses_kwh']['gas']['heating']==pytest.approx(7.25)
    assert r['primary_carrier_end_uses_kwh']['electricity']['lighting']==pytest.approx(.42)
    assert r['source_resource_factors_step_A'][0]==0. # explicit aW0 criterion, not a PV default
    assert r['shared_electricity_mix_factors'][0]==pytest.approx(.42/1.3)
    assert not r['whole_PENB_verified'] and not r['can_issue']
    assert r['audit']['physical_import_is_not_national_delivered_index']
    assert r['audit']['constant_gas_factor_1_1_not_used']
    (OUT/'national-current-factor-witness-result001.json').write_text(json.dumps({k:r[k] for k in ['method','annual',
        'annual_delivered_kwh','annual_nonrenewable_primary_kwh','carrier_end_uses_kwh','primary_carrier_end_uses_kwh',
        'net_primary_carrier_end_uses_kwh','annual_physical_carrier_import_kwh','audit']},indent=2)+'\n')


def test_gross_auxiliary_is_a_service_index_but_not_an_extra_physical_resource(native):
    physical,before=source(native,net=False)
    with pytest.raises(ValueError,match='auxiliary index boundary'):
        national.calculate_national(policy(),chp_result=physical,other_carriers_before_CHP_PV=before)
    r=national.calculate_national(policy(gross=True),chp_result=physical,other_carriers_before_CHP_PV=before)
    assert r['annual_delivered_kwh']==pytest.approx(8.65)
    assert r['carrier_end_uses_kwh']['electricity']['heating']==pytest.approx(.1)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(7.67)
    assert r['annual']['physical_boundary_import_kwh']==pytest.approx(7.45)
    net,before=source(native)
    with pytest.raises(ValueError,match='auxiliary index boundary'):
        national.calculate_national(policy(gross=True),chp_result=net,other_carriers_before_CHP_PV=before)


def test_local_solar_heat_is_reported_without_fuel_import_or_primary_charge(native):
    physical, before = source(native)
    baseline = national.calculate_national(policy(), chp_result=physical, other_carriers_before_CHP_PV=before)
    before['onsite_solar_thermal'] = {use: vector(3. if use == 'dhw' else 0.) for use in national.ORDER}
    combined = national.calculate_national(policy(), chp_result=physical, other_carriers_before_CHP_PV=before)
    assert combined['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw'] == 3.
    assert combined['annual_physical_carrier_import_kwh'] == baseline['annual_physical_carrier_import_kwh']
    assert combined['annual_nonrenewable_primary_kwh'] == baseline['annual_nonrenewable_primary_kwh']
    config = policy().model_dump(mode='python')
    with pytest.raises(ValueError, match='actual declared current Czech fuel carrier'):
        national.NationalPolicy.model_validate(dict(config, fuel_carrier='onsite_solar_thermal'))


def test_increasing_product_electric_efficiency_changes_primary_not_gross_service_consumption(native):
    a,book=source(native,load=3.,electric=1.2);b,_=source(native,load=3.,electric=1.8)
    old=national.calculate_national(policy(),chp_result=a,other_carriers_before_CHP_PV=book)
    new=national.calculate_national(policy(),chp_result=b,other_carriers_before_CHP_PV=book)
    assert old['annual_delivered_kwh']==new['annual_delivered_kwh']==pytest.approx(10.25)
    assert old['end_uses']['lighting']==new['end_uses']['lighting']==3.
    assert old['annual_nonrenewable_primary_kwh']==pytest.approx(11.24)
    assert new['annual_nonrenewable_primary_kwh']==pytest.approx(9.98)


def test_stepA_is_source_aware_and_optional_B_may_exceed_A(native):
    physical,before=source(native,load=.5)
    a=national.calculate_national(policy(.4),chp_result=physical,other_carriers_before_CHP_PV=before)
    b=national.calculate_national(policy(.4,benefit=True),chp_result=physical,other_carriers_before_CHP_PV=before)
    expected=json.loads((OUT/'national-independent-targets-before-implementation001.json').read_text())['cases']['partial_export_aw_two_fifths']
    assert a['source_resource_factors_step_A'][0]==pytest.approx(float(F(expected['source_stepA_factor'])))
    assert a['annual']['excluded_CHP_fuel_lhv_kwh']==pytest.approx(float(F(expected['excluded_fuel'])))
    assert a['annual_delivered_kwh']==b['annual_delivered_kwh']==pytest.approx(float(F(expected['delivered'])))
    assert a['annual_nonrenewable_primary_kwh']==pytest.approx(float(F(expected['primary_stepA'])))
    assert b['annual_nonrenewable_primary_kwh']==pytest.approx(5.99)
    assert b['annual']['CHP_final_grid_export_credit_kwh']==pytest.approx(1.26)
    assert b['export_credit_kwh']<0 # StepB minus StepA; do not clamp an energy-intensive producer.
    assert b['annual_primary_before_export_kwh']-b['export_credit_kwh']==pytest.approx(b['annual_nonrenewable_primary_kwh'])
    assert a['annual_primary_before_export_kwh']==pytest.approx(sum(v for row in a['primary_carrier_end_uses_kwh'].values() for v in row.values()))
    ratio=b['annual_nonrenewable_primary_kwh']/b['annual_primary_step_A_kwh']
    for carrier,row in b['primary_carrier_end_uses_kwh'].items():
        for use,value in row.items():assert b['net_primary_carrier_end_uses_kwh'][carrier][use]==pytest.approx(value*ratio)


def test_nonEPB_resource_exclusion_is_not_optional_nonEPB_substitution(native):
    physical,before=source(native,load=.5,other=.3)
    r=national.calculate_national(policy(.4,benefit=True),chp_result=physical,other_carriers_before_CHP_PV=before)
    assert r['annual']['physical_boundary_import_kwh']==pytest.approx(7.25)
    assert r['annual']['CHP_non_EPB_resource_credit_kwh']==pytest.approx(float(F(87,110)))
    assert r['annual']['CHP_final_grid_export_credit_kwh']==pytest.approx(.63)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(float(F(1603,275)))
    assert r['audit']['non_EPB_optional_substitution_not_claimed']


def test_standby_requires_reference_weights_instead_of_inventing_divisor(native):
    p=profile(native[0],native[2]);p.availability=[True]+[False]*8759;args=operands(native)
    args['generator_heat_by_service']=dict(heating=vector(),dhw=vector())
    args['electrical_load_by_service']={u:vector() for u in annual.USES}
    physical=annual.calculate_annual_chp(p,**args)
    before={'electricity':{u:vector() for u in national.ORDER}}
    with pytest.raises(ValueError,match='reference heat weights'):
        national.calculate_national(policy(gross=True),chp_result=physical,other_carriers_before_CHP_PV=before)
    cfg=policy(gross=True);cfg.zero_output_reference_heat_weights={'heating':3.,'dhw':1.};cfg.zero_output_reference_heat_basis=annual.Basis.model_validate(BASIS)
    r=national.calculate_national(cfg,chp_result=physical,other_carriers_before_CHP_PV=before)
    assert r['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(.225)
    assert r['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx(.075)
    assert r['carrier_end_uses_kwh']['electricity']['heating']==pytest.approx(.015)
    assert r['carrier_end_uses_kwh']['electricity']['dhw']==pytest.approx(.005)
    assert r['annual_delivered_kwh']==pytest.approx(.32)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(.342)
    cfg.a_W=.4;cfg.a_Q=.6
    with pytest.raises(ValueError,match='zero CHP electrical output'):
        national.calculate_national(cfg,chp_result=physical,other_carriers_before_CHP_PV=before)


@pytest.mark.parametrize('change',['missing_aw','bad_sum','bool_share','nan_share','short_share','no_export_evidence',
    'wrong_aux_boundary','mismatched_weight_basis','PV_fuel'])
def test_policy_never_guesses_allocations_or_accepts_PV_alias(change):
    p=policy().model_dump(mode='json')
    if change=='missing_aw':p.pop('a_W')
    elif change=='bad_sum':p['a_W']=.5
    elif change=='bool_share':p['a_W']=False
    elif change=='nan_share':p['a_Q']=float('nan')
    elif change=='short_share':p['a_W']=[0.]*8759
    elif change=='no_export_evidence':p['export_benefit_selection']='claim_actual_grid_export_only'
    elif change=='wrong_aux_boundary':p['generator_auxiliary_boundary']='add_all_internal_aux_twice'
    elif change=='mismatched_weight_basis':p['zero_output_reference_heat_weights']={'heating':1.}
    else:p['fuel_carrier']='onsite_solar'
    with pytest.raises(ValueError):national.NationalPolicy.model_validate(p)


@pytest.mark.parametrize('change',['wrong_physical_role','old_physics','foreign_fuel','green_NG','partial_book','PV_already_allocated',
    'electrical_mismatch','unassigned_aux','physical_tamper','unknown_factor','source_port_digest','rehash_drift','double_LHV',
    'unknown_boundary','boundary_flip','unknown_gross_fabricated'])
def test_source_book_ownership_and_wrong_factor_guards(native,change):
    physical,before=source(native);cfg=policy()
    if change=='wrong_physical_role':physical['role']='classification'
    elif change=='old_physics':physical['implementation_sha256']='a'*64
    elif change=='foreign_fuel':cfg.fuel_carrier='fuel_oil'
    elif change=='green_NG':
        cfg.fuel_carrier='wood';physical['declared_fuel_carrier']='wood'
    elif change=='partial_book':before['electricity'].pop('lighting')
    elif change=='PV_already_allocated':before['onsite_solar']={u:vector(.1 if u=='lighting' else 0.) for u in national.ORDER}
    elif change=='electrical_mismatch':before['electricity']['lighting'][0]+=.01
    elif change=='unassigned_aux':before['electricity']['auxiliary'][0]=.01
    elif change=='physical_tamper':physical['series']['EPB_self_use_kwh'][0]+=.01
    elif change=='source_port_digest':physical['current_downstream_ports']['electrical_load_by_service']['lighting'][0]+=.01
    elif change=='rehash_drift':
        physical['current_downstream_ports']['electrical_load_by_service']['lighting'][0]+=.01
        physical['current_downstream_ports_sha256']=annual.digest(physical['current_downstream_ports'])
    elif change=='double_LHV':physical['fuel_conversion']['fuel_hhv_lhv_ratio']=1.1
    elif change=='unknown_boundary':physical['electrical_output_boundary']='unknown'
    elif change=='boundary_flip':physical['electrical_output_boundary']='gross_product_output_with_separate_auxiliary'
    elif change=='unknown_gross_fabricated':physical['gross_electric_output_kwh']=1.2
    else:before['magical_free_carrier']={u:vector() for u in national.ORDER}
    with pytest.raises(ValueError):national.calculate_national(cfg,chp_result=physical,other_carriers_before_CHP_PV=before)


def test_hypothetical_old_gas_factor_is_not_accepted_as_current_Czech_default(native,monkeypatch):
    physical,before=source(native);monkeypatch.setitem(national.CZ_NREN,'gas',1.1)
    with pytest.raises(ValueError,match='factor table changed'):
        national.calculate_national(policy(),chp_result=physical,other_carriers_before_CHP_PV=before)
