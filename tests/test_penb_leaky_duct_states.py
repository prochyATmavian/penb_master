"""Actual flowing air/water budgets and a preserved printed Eq20 defect."""
from copy import deepcopy
import json
import pytest
from backend import penb_leaky_duct_states as state
from test_penb_duct_leakage_flow import request as flow,location,terminal
from test_penb_cooling_storage_state import BASIS


def request(**updates):
    v=dict(method=state.METHOD,source_basis=BASIS,flow=flow(),actual_supply_duct_inlet=dict(temperature_c=16.,humidity_ratio_kg_kg=.004),
        supply_state_basis=BASIS,actual_outside_air=dict(temperature_c=0.,humidity_ratio_kg_kg=.002),outside_state_basis=BASIS,
        no_conductive_heat_or_water_exchange_through_duct_wall_confirmed=True,wall_boundary_basis=BASIS,
        extract_water_interpretation='source_declared_normalized_mass_mixing',interpretation_basis=BASIS,
        rooms=[dict(zone_id=z,current_native_air_temperature_c=t,preceding_return_humidity_ratio_kg_kg=x,
            current_temperature_basis=BASIS,preceding_water_state_basis=BASIS)for z,t,x in [('Z1',20.,.006),('Z2',25.,.008),('Z3',18.,.005)]])
    v.update(updates);return v


def test_extract_source_states_are_real_room_donors_and_normalized_once():
    v=request();before=deepcopy(v);r=state.calculate(v)
    # 20*20 + (20+4)*25 + 4*0 => 1000 degree.m3/h / 48m3/h.
    assert r['actual_extract_outlet_temperature_c']==pytest.approx(1000./48.)
    # Actual second-room extract leakage is 4m3/h of Z2, not outside air.
    assert r['actual_normalized_extract_outlet_humidity_ratio_kg_kg']==pytest.approx((20*.006+24*.008+4*.002)/48.)
    leak=next(s for s in r['extract_streams']if s['stream_id']=='EL1')
    assert leak['source_zone_id']=='Z2'and leak['temperature_c']==25. and leak['humidity_ratio_kg_kg']==.008
    supply=next(s for s in r['supply_streams']if s['stream_id']=='SL1')
    assert supply['destination_zone_id']=='Z3'and supply['flow_m3_h']==pytest.approx(1.)
    assert supply['temperature_c']==16. and supply['humidity_ratio_kg_kg']==.004
    assert r['physical_state_usable']and not r['leaking_air_counted_as_wall_heat_gain']
    assert abs(r['extract_sensible_balance_error_kwh'])<1e-12
    assert abs(r['selected_extract_water_balance_error_kg_h'])<1e-12
    assert v==before and not r['can_issue']


def single_external_leak(interpretation):
    v=request(extract_water_interpretation=interpretation)
    v['flow']['terminals']=[terminal('one','Z1',0.,-100.,1.,1.2,[],[location('extract-outside',1.2)])]
    v['flow']['actual_supply_duct_inlet_m3_h']=0.;v['flow']['actual_extract_duct_outlet_m3_h']=120.
    return v


def test_printed_Eq20_cannot_export_water_that_is_absent_from_the_inlets():
    v=single_external_leak('printed_Eq20');r=state.calculate(v)
    physical=(100*.006+20*.002)/120.
    literal=.006+.2*.002
    assert r['selected_extract_outlet_humidity_ratio_kg_kg']==pytest.approx(literal)
    assert r['actual_normalized_extract_outlet_humidity_ratio_kg_kg']==pytest.approx(physical)
    error=1.204*(100*.006+20*.002-120*literal)
    assert r['selected_extract_water_balance_error_kg_h']==pytest.approx(error)
    assert not r['physical_state_usable']
    assert 'selected_extract_water_equation_does_not_close_actual_dry_air_water_balance'in r['requirements']
    assert r['printed_Eq20_diagnostics'][0]['printed_water_balance_residual_kg_h']==pytest.approx(-error)
    v['extract_water_interpretation']='source_declared_normalized_mass_mixing';r=state.calculate(v)
    assert r['physical_state_usable']and r['selected_extract_outlet_humidity_ratio_kg_kg']==pytest.approx(physical)
    assert r['printed_interpretation_is_not_official_corrigendum']


def test_printed_single_ambient_equation_is_not_silently_generalized_to_other_rooms():
    r=state.calculate(request(extract_water_interpretation='printed_Eq20'))
    assert not r['physical_state_usable'] and r['selected_extract_outlet_humidity_ratio_kg_kg']is None
    assert r['selected_extract_water_balance_error_kg_h']is None
    assert any('does_not_cover_actual_leak_paths'in s for s in r['requirements'])


def test_tight_limit_of_printed_and_normalized_branches_is_identical():
    v=single_external_leak('printed_Eq20')
    t=v['flow']['terminals'][0];t['extract_leakage_factor']=1.;t['extract_leak_locations']=[]
    v['flow']['actual_extract_duct_outlet_m3_h']=100.
    a=state.calculate(v);v['extract_water_interpretation']='source_declared_normalized_mass_mixing';b=state.calculate(v)
    assert a['physical_state_usable']and b['physical_state_usable']
    assert a['selected_extract_outlet_humidity_ratio_kg_kg']==b['selected_extract_outlet_humidity_ratio_kg_kg']==.006
    assert a['actual_extract_outlet_temperature_c']==pytest.approx(20.)


def test_zero_flow_has_no_outlet_state_or_energy_and_remains_finite():
    v=request();v['flow']['actual_supply_duct_inlet_m3_h']=v['flow']['actual_extract_duct_outlet_m3_h']=0.
    r=state.calculate(v)
    assert r['actual_extract_outlet_temperature_c']is None and r['selected_extract_outlet_humidity_ratio_kg_kg']is None
    assert r['selected_extract_water_balance_error_kg_h']==0.
    assert r['supply_sensible_balance_error_kwh']==r['extract_sensible_balance_error_kwh']==0.
    assert r['physical_state_usable'] # Unmet ventilation remains separately in duct_flow.requirements.
    assert len(r['duct_flow']['requirements'])==2
    json.dumps(r,allow_nan=False)


def test_sensible_temperature_origin_does_not_change_actual_mixing_or_water():
    v=request();a=state.calculate(v)
    for s in ['actual_supply_duct_inlet','actual_outside_air']:v[s]['temperature_c']+=4.
    for s in v['rooms']:s['current_native_air_temperature_c']+=4.
    b=state.calculate(v)
    assert b['actual_extract_outlet_temperature_c']==pytest.approx(a['actual_extract_outlet_temperature_c']+4.)
    assert b['actual_normalized_extract_outlet_humidity_ratio_kg_kg']==a['actual_normalized_extract_outlet_humidity_ratio_kg_kg']


def test_phase_incompatible_streams_do_not_disappear_in_an_averaged_outlet():
    v=request();v['rooms'][0]['preceding_return_humidity_ratio_kg_kg']=.05
    r=state.calculate(v);assert not r['physical_state_usable']
    assert 'actual_duct_stream_needs_explicit_phase_treatment:T1'in r['requirements']


@pytest.mark.parametrize('fault',['missing_room','duplicate_room','missing_water_basis','missing_interpretation','nonadiabatic','boolean_state'])
def test_actual_source_and_conditional_domain_guards(fault):
    v=request()
    if fault=='missing_room':v['rooms'].pop()
    elif fault=='duplicate_room':v['rooms'][-1]=deepcopy(v['rooms'][0])
    elif fault=='missing_water_basis':v['rooms'][0].pop('preceding_water_state_basis')
    elif fault=='missing_interpretation':v.pop('interpretation_basis')
    elif fault=='nonadiabatic':v['no_conductive_heat_or_water_exchange_through_duct_wall_confirmed']=False
    elif fault=='boolean_state':v['actual_supply_duct_inlet']['temperature_c']=True
    with pytest.raises(ValueError):state.calculate(v)


def test_extended_state_operation_preserves_its_literal_diagnostics():
    from backend import penb_extended_methods as ext
    v=single_external_leak('printed_Eq20')
    assert ext.calculate(dict(operation='adiabatic_leaky_duct_state',payload=v))==state.calculate(v)
    assert not ext.contract()['adiabatic_leaky_duct_state']['main_integration_complete']
