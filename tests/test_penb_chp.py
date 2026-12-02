from copy import deepcopy
from fractions import Fraction as F

import pytest

from backend import penb_chp as chp


BASIS = dict(title='Synthetic independent rational CHP test points', edition='test-2026',
    sha256='3'*64, locator='Authored component witness; not an installed device or normative default')


def request(**changes):
    profile = dict(role='actual', device_id='chp-a', source_basis=BASIS, product_test_basis='EN50465',
        technology='CEG', fuel_code='NG', fuel_energy_basis='net_calorific_value',
        electrical_output_boundary='gross_before_separately_supplied_auxiliaries',
        package_scope='tested_mCHP_with_integrated_supplementary_heat_no_store', loss_scope='nonnegative_generation_loss',
        minimum_continuous_thermal_output_kw=1., location='INT', recoverable_zone_id='plant-room',
        standby=dict(source_basis=BASIS, thermal_output_kw=0., gross_electric_output_kw=0.,
            generation_loss_kw=.2, recoverable_standby_loss_kw=.1),
        chp100_sup0=dict(source_basis=BASIS, thermal_output_kw=4., gross_electric_output_kw=2., fuel_input_kw=8.,
            thermal_efficiency=.5, gross_electric_efficiency=.25, test_auxiliary_power_kw=.1, overall_net_efficiency=59/80),
        chp100_sup100=dict(source_basis=BASIS, thermal_output_kw=8., gross_electric_output_kw=2., fuel_input_kw=12.,
            thermal_efficiency=2/3, gross_electric_efficiency=1/6, test_auxiliary_power_kw=.2, overall_net_efficiency=49/60))
    rows=[dict(id=str(i), duration_hours=t, controller_thermal_output_kw=p,
        controller_source_basis=BASIS, auxiliary_electricity_kwh=aux, auxiliary_source_basis=BASIS,
        auxiliary_boundary='source_prescribed_separate_input_not_already_subtracted_from_gross_output')
        for i,(p,t,aux) in enumerate([(2.,1.,.05),(6.,2.,.2),(0.,1.,.01)])]
    d=dict(method=chp.METHOD, role='actual', profile=profile, intervals=rows)
    d.update(changes)
    return chp.Request.model_validate(d)


def test_fraction_witness_of_both_interpolation_segments_and_standby():
    r=chp.calculate(request())
    expected=[(F(2),F(1),F(11,10),F(41,10),F(1,20),F(19,20),F(1,10)),
              (F(12),F(4),F(4),F(20),F(1,5),F(19,5),F(1,5)),
              (F(0),F(0),F(1,5),F(1,5),F(1,100),F(-1,100),F(1,10))]
    keys=['useful_heat_output_kwh','gross_electric_output_kwh','generation_loss_kwh','fuel_input_kwh',
          'auxiliary_electricity_kwh','net_electric_terminal_kwh','recoverable_generation_loss_kwh']
    for row,values in zip(r['intervals'],expected):
        assert {key:row[key] for key in keys}==pytest.approx(dict(zip(keys,map(float,values))))
        assert abs(row['fuel_generation_balance_residual_kwh'])<1e-14
    totals=[F(14),F(5),F(53,10),F(243,10),F(13,50),F(237,50),F(2,5)]
    assert {key:r['total'][key] for key in keys}==pytest.approx(dict(zip(keys,map(float,totals))))
    assert r['PENB_carrier_service_allocation'] is None


def test_quality_equations_keep_gross_electricity_and_net_power_heat_ratio_distinct():
    rows=chp.calculate(request())['intervals']
    assert rows[0]['quality']['gross_electric_efficiency']==pytest.approx(float(F(10,41)))
    assert rows[0]['quality']['thermal_efficiency']==pytest.approx(float(F(20,41)))
    assert rows[0]['quality']['expenditure_factor']==pytest.approx(float(F(41,30)))
    assert rows[0]['quality']['net_power_heat_ratio']==pytest.approx(float(F(19,40)))
    assert rows[1]['quality']['equivalent_full_load_hours']==pytest.approx(1.5)
    assert rows[2]['quality']['net_power_heat_ratio'] is None
    assert rows[2]['quality']['expenditure_factor'] is None
    assert rows[2]['negative_net_terminal_input_kwh']==pytest.approx(.01)


@pytest.mark.parametrize('power,electric,loss,fuel', [(4.,2.,2.,8.),(8.,2.,2.,12.)])
def test_exact_test_points_keep_declared_operands(power,electric,loss,fuel):
    c=request();row=c.intervals[0];row.controller_thermal_output_kw=power
    c.intervals=[row]
    r=chp.calculate(c)['intervals'][0]
    assert r['gross_electric_output_kwh']==pytest.approx(electric)
    assert r['generation_loss_kwh']==pytest.approx(loss)
    assert r['fuel_input_kwh']==pytest.approx(fuel)


@pytest.mark.parametrize('location',['UNH','CGN','EXT'])
def test_only_INT_has_recoverable_standby_loss(location):
    c=request();c.profile.location=location;c.profile.recoverable_zone_id=None
    r=chp.calculate(c)
    assert r['total']['recoverable_generation_loss_kwh']==0.
    assert r['total']['fuel_input_kwh']==pytest.approx(24.3)


def test_no_auxiliary_interpolation_or_subtraction_from_fuel_is_invented():
    c=request();before=chp.calculate(c)
    c.intervals[0].auxiliary_electricity_kwh=.8
    after=chp.calculate(c)
    for key in ['fuel_input_kwh','gross_electric_output_kwh','generation_loss_kwh','useful_heat_output_kwh']:
        assert after['total'][key]==before['total'][key]
    assert after['total']['net_electric_terminal_kwh']==pytest.approx(before['total']['net_electric_terminal_kwh']-.75)


def test_annex_B2_CEG_sup100_inconsistent_overall_sample_is_rejected_not_normalized():
    raw=request().profile.chp100_sup100.model_dump(mode='json')
    raw.update(thermal_output_kw=9.,gross_electric_output_kw=4.2,fuel_input_kw=20.,
        thermal_efficiency=.45,gross_electric_efficiency=.21,test_auxiliary_power_kw=0.,overall_net_efficiency=.73)
    with pytest.raises(ValueError,match='overall NET efficiency'):
        chp.TestPoint.model_validate(raw)
    assert raw['overall_net_efficiency']==.73


@pytest.mark.parametrize('field,value', [
    ('thermal_efficiency',.51),('gross_electric_efficiency',.26),('fuel_input_kw',9.),('overall_net_efficiency',.9)])
def test_inconsistent_test_point_fields_never_get_repaired(field,value):
    c=request();setattr(c.profile.chp100_sup0,field,value)
    with pytest.raises(ValueError,match='Inconsistent source'):
        chp.calculate(c)


@pytest.mark.parametrize('power',[.5,9.])
def test_unsupported_minimum_and_capacity_requests_are_not_clamped(power):
    c=request();c.intervals[0].controller_thermal_output_kw=power
    with pytest.raises(ValueError,match='no capacity clamp'):
        chp.calculate(c)


@pytest.mark.parametrize('role',['classification_reference','requirement_reference'])
def test_reference_uses_explicit_own_profile_without_selecting_legal_CHP_route(role):
    c=request();c.role=role;c.profile.role=role
    r=chp.calculate(c)
    assert r['role']==role
    assert r['total']['fuel_input_kwh']==pytest.approx(24.3)
    assert 'national reference source selection' in r['unimplemented']
    c.profile.role='actual'
    with pytest.raises(ValueError,match='own source-bound'):
        chp.calculate(c)


def test_missing_external_ports_or_wrong_auxiliary_boundary_fail_instead_of_assuming_zero():
    d=request().model_dump(mode='json');del d['intervals'][0]['auxiliary_electricity_kwh']
    with pytest.raises(ValueError):chp.Request.model_validate(d)
    d=request().model_dump(mode='json');del d['profile']['chp100_sup0']['fuel_input_kw']
    with pytest.raises(ValueError):chp.Request.model_validate(d)
    d=request().model_dump(mode='json');d['intervals'][0]['auxiliary_boundary']='already_net_electricity'
    with pytest.raises(ValueError):chp.Request.model_validate(d)


def test_interval_and_recoverable_zone_identity_are_required():
    c=request();c.intervals[1].id=c.intervals[0].id
    with pytest.raises(ValueError,match='clock identities'):chp.calculate(c)
    c=request();c.profile.recoverable_zone_id=None
    with pytest.raises(ValueError,match='receiving'):chp.calculate(c)


def test_zero_fuel_standby_has_defined_energy_and_undefined_efficiency():
    c=request();c.profile.location='EXT';c.profile.recoverable_zone_id=None
    c.profile.standby.generation_loss_kw=0.;c.profile.standby.recoverable_standby_loss_kw=0.
    c.intervals=[c.intervals[-1]]
    r=chp.calculate(c)['intervals'][0]
    assert r['fuel_input_kwh']==r['gross_electric_output_kwh']==0.
    assert r['quality']['gross_electric_efficiency'] is None
    assert r['quality']['thermal_efficiency'] is None
    assert r['auxiliary_electricity_kwh']==.01


def test_legacy_equations_preserved_and_repaired_source_transition_explicit():
    r=chp.calculate(request())
    assert r['source']['implemented_equations']==['2-4','11-19','25-29']
    assert r['unresolved_source_requests']==[]
    assert r['legacy_source_ports_retained']
    assert r['source_revision']['original_sha256']==chp.SOURCE_SHA256
    assert r['source_revision']['current_predictor']=='calculate_demand'
    assert r['fuel_carrier_conversion'].startswith('not performed')
    assert 'PV/battery/export/carrier-book composition' in r['unimplemented']


def test_underflowed_fuel_operand_cannot_pass_an_infinite_consistency_ratio():
    c=request();c.profile.chp100_sup0.fuel_input_kw=5e-324
    with pytest.raises(ValueError,match='Non-finite source'):
        chp.calculate(c)


def demand_request(*,net=False,role='actual'):
    old=request().profile
    points={}
    for key in ['chp100_sup0','chp100_sup100']:
        src=getattr(old,key)
        electric=src.gross_electric_output_kw-(src.test_auxiliary_power_kw if net else 0.)
        points[key]=dict(source_basis=BASIS,thermal_output_kw=src.thermal_output_kw,
            electric_output_kw=electric,thermal_efficiency=src.thermal_efficiency,
            electric_efficiency=electric/src.fuel_input_kw,
            auxiliary_power_kw=None if net else src.test_auxiliary_power_kw,
            overall_net_efficiency=src.overall_net_efficiency)
    profile=dict(role=role,device_id='demand-chp',source_basis=BASIS,product_test_basis='EN50465',
        technology='CEG',fuel_code='NG',fuel_energy_basis='net_calorific_value',
        electrical_output_boundary='net_product_output_active_aux_already_included' if net else 'gross_product_output_with_separate_auxiliary',
        package_scope='tested_mCHP_with_integrated_supplementary_heat_no_store',
        minimum_continuous_thermal_output_kw=1.,operating_domain_basis=BASIS,location='INT',recoverable_zone_id='plant-room',
        standby=dict(source_basis=BASIS,thermal_output_kw=0.,electric_output_kw=0.,standing_heat_loss_kw=.2,
            pilot_thermal_input_kw=.1,auxiliary_power_kw=.02),**points)
    rows=[dict(id=str(i),duration_hours=t,requested_heat_kwh=q,demand_basis=BASIS,available=True,
        availability_basis=BASIS,standby_hours=sb,standby_time_basis=BASIS)
        for i,(q,t,sb) in enumerate([(2.,1.,.25),(12.,2.,0.),(0.,1.,1.),(12.,1.,0.)])]
    return chp.DemandRequest(method=chp.DEMAND_METHOD,role=role,profile=profile,intervals=rows)


def test_new_source_targets_were_written_before_implementation_and_are_immutable():
    from pathlib import Path
    import json,hashlib
    p=Path(__file__).resolve().parents[1]/'artifacts/penb-pipeline-2026-10-28/chp-district/contract-and-independent-targets-before-implementation001.json'
    assert hashlib.sha256(p.read_bytes()).hexdigest()=='4d547ff3696bc1bf44aef8604c9c97848ddd00786920786d1009d14827d4289a'
    c=json.loads(p.read_text())
    assert c['created_before_implementation'] and c['targets_not_from_production'] and not c['production_imported']


def test_clean_Eq1_5_10_predictor_matches_independent_fraction_targets():
    r=chp.calculate_demand(demand_request())
    expected=[(F(2),F(1),F(23,20),F(83,20),F(3,50),F(0)),
              (F(12),F(4),F(4),F(20),F(3,10),F(0)),
              (F(0),F(0),F(3,10),F(3,10),F(1,50),F(0)),
              (F(8),F(2),F(2),F(12),F(1,5),F(4))]
    keys=['useful_heat_output_kwh','electric_output_kwh','generation_loss_kwh','fuel_input_kwh',
          'auxiliary_electricity_kwh','unmet_requested_heat_kwh']
    for row,want in zip(r['intervals'],expected):
        assert {k:row[k] for k in keys}==pytest.approx(dict(zip(keys,map(float,want))))
        assert row['gross_electric_output_kwh']==row['electric_output_kwh']
        assert row['net_product_electric_output_kwh'] is None
        assert abs(row['fuel_generation_balance_residual_kwh'])<1e-13
    assert r['test_fuel_input_kw']==pytest.approx(dict(chp100_sup0=8.,chp100_sup100=12.))
    assert r['total']['recoverable_generation_loss_kwh']==pytest.approx(1.)
    assert r['source']['clean_pages18_20_read'] and r['unresolved_source_requests']==[]
    assert r['PENB_carrier_service_allocation'] is None and not r['can_issue']


def test_NET_product_values_never_become_gross_or_get_active_aux_added_twice():
    c=demand_request(net=True);r=chp.calculate_demand(c)
    assert r['intervals'][0]['electric_output_kwh']==pytest.approx(float(F(19,20)))
    assert r['intervals'][0]['auxiliary_electricity_kwh']==pytest.approx(float(F(1,200)))
    assert r['intervals'][1]['electric_output_kwh']==pytest.approx(float(F(37,10)))
    assert r['intervals'][1]['auxiliary_electricity_kwh']==0
    assert r['intervals'][2]['auxiliary_electricity_kwh']==pytest.approx(float(F(1,50)))
    for row in r['intervals']:
        assert row['gross_electric_output_kwh'] is None
        assert row['net_product_electric_output_kwh']==row['electric_output_kwh']
        assert row['auxiliary_equation'].startswith('Eq7a')
    assert r['total']['gross_electric_output_kwh'] is None


def test_controller_capacity_limit_is_literal_Eq1_and_keeps_unmet_heat():
    c=demand_request();c.intervals=[c.intervals[-1]]
    r=chp.calculate_demand(c)['intervals'][0]
    assert r['actual_thermal_output_kw']==8 and r['useful_heat_output_kwh']==8
    assert r['unmet_requested_heat_kwh']==4
    assert r['quality']['equivalent_full_load_hours']==1


def test_deenergized_source_does_not_invent_standby_or_full_load_hours():
    c=demand_request();c.intervals=[c.intervals[1]];c.intervals[0].available=False
    r=chp.calculate_demand(c)['intervals'][0]
    assert r['fuel_input_kwh']==r['electric_output_kwh']==r['auxiliary_electricity_kwh']==r['recoverable_generation_loss_kwh']==0
    assert r['unmet_requested_heat_kwh']==12
    assert r['quality']['equivalent_full_load_hours']==0


@pytest.mark.parametrize('role',['classification_reference','requirement_reference'])
def test_new_demand_roles_do_not_inherit_actual_profile(role):
    c=demand_request(role=role);r=chp.calculate_demand(c)
    assert r['role']==role
    c.profile.role='actual'
    with pytest.raises(ValueError,match='own product profile'):chp.calculate_demand(c)


@pytest.mark.parametrize('change',['gross_missing_aux','net_extra_aux','point_inconsistent','below_minimum',
    'standby_over_time','zero_load_not_full_standby','off_with_standby','bool_demand','bad_role','duplicate_clock'])
def test_new_demand_domain_and_source_boundaries(change):
    c=demand_request(net=change=='net_extra_aux').model_dump(mode='python')
    if change=='gross_missing_aux':c['profile']['chp100_sup0']['auxiliary_power_kw']=None
    elif change=='net_extra_aux':c['profile']['chp100_sup0']['auxiliary_power_kw']=0.
    elif change=='point_inconsistent':c['profile']['chp100_sup0']['electric_efficiency']=.26
    elif change=='below_minimum':c['intervals'][0]['requested_heat_kwh']=.5
    elif change=='standby_over_time':c['intervals'][0]['standby_hours']=2.
    elif change=='zero_load_not_full_standby':c['intervals'][2]['standby_hours']=.5
    elif change=='off_with_standby':c['intervals'][0]['available']=False
    elif change=='bool_demand':c['intervals'][0]['requested_heat_kwh']=True
    elif change=='bad_role':c['profile']['role']='classification_reference'
    elif change=='duplicate_clock':c['intervals'][1]['id']=c['intervals'][0]['id']
    with pytest.raises(ValueError):chp.calculate_demand(c)


def test_new_demand_revalidates_mutated_source_factors_and_never_changes_legacy_targets():
    before=chp.calculate(request())['total']
    c=demand_request();c.profile.chp100_sup0.thermal_efficiency=5e-324
    with pytest.raises(ValueError):chp.calculate_demand(c)
    assert chp.calculate(request())['total']==before


@pytest.mark.parametrize('value',[False,True,'0'])
def test_new_product_standby_does_not_interpret_boolean_or_text_as_zero(value):
    c=demand_request().model_dump(mode='python');c['profile']['standby']['thermal_output_kw']=value
    with pytest.raises(ValueError):chp.calculate_demand(c)
