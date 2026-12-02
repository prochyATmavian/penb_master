"""Hand-authored Eq4a–9 cases, real recipients and explicit unbalance."""
from copy import deepcopy
import json
import math
import pytest
from backend import penb_duct_leakage_flow as flow
from test_penb_cooling_storage_state import BASIS


def location(name,factor,zone=None):
    return dict(leakage_path_id=name,source_basis=BASIS,leakage_factor_part=factor,
        destination='outside_thermal_model' if zone is None else 'conditioned_thermal_zone',thermal_zone_id=zone)


def terminal(name,zone,supply,extract,sf=1.,ef=1.,sl=(),el=()):
    return dict(physical_terminal_id=name,ventilation_zone_id='vent-'+name,served_thermal_zone_id=zone,
        source_basis=BASIS,requested_supply_flow_m3_h=supply,requested_extract_M5_signed_m3_h=extract,
        supply_leakage_factor=sf,extract_leakage_factor=ef,supply_leak_locations=list(sl),extract_leak_locations=list(el))


def request(**updates):
    v=dict(method=flow.METHOD,source_basis=BASIS,physical_network_id='authored-leaky-duct',role='actual',hour_of_year=1,
        source_flow_boundary='M5_Table27_common_reference_volume_and_density',flow_basis=BASIS,site_altitude_m=0.,
        actual_supply_duct_inlet_m3_h=47.,actual_extract_duct_outlet_m3_h=48.,actual_AHU_operating_flow_basis=BASIS,
        physical_thermal_zone_ids=['Z1','Z2','Z3'],terminals=[
            terminal('T1','Z1',10.,-20.,1.1,1.2,[location('SL1',1.1,'Z3')],[location('EL1',1.2,'Z2')]),
            terminal('T2','Z2',30.,-20.,1.2,1.2,[location('SL2',1.2)],[location('EL2',1.2)])])
    v.update(updates);return v


def test_hand_calculated_actual_flows_and_mass_closure():
    v=request();before=deepcopy(v);r=flow.calculate(v)
    assert r['requested_supply_duct_inlet_m3_h']==pytest.approx(47.) #11+36
    assert r['requested_extract_duct_outlet_m3_h']==pytest.approx(48.) #24+24
    assert [t['actual_supply_m3_h']for t in r['terminals']]==pytest.approx([10.,30.])
    assert [t['actual_extract_M5_signed_m3_h']for t in r['terminals']]==pytest.approx([-20.,-20.])
    assert [t['actual_flow_m3_h']for t in r['leakage_paths']]==pytest.approx([1.,4.,6.,4.])
    assert [r['rooms'][z]['net_mechanical_air_into_room_m3_h']for z in ['Z1','Z2','Z3']]==pytest.approx([-10.,6.,1.])
    assert r['outside_supply_duct_leak_m3_h']==pytest.approx(6.)
    assert r['outside_extract_duct_intake_m3_h']==pytest.approx(4.)
    assert sum(t['net_mechanical_air_into_room_m3_h']for t in r['rooms'].values())==pytest.approx(-3.)
    # Sum of room net -3 and external net +2 is actual AHU net -1.
    assert abs(r['network_volume_balance_error_m3_h'])<1e-12
    assert abs(r['network_mass_balance_error_kg_h'])<1e-12
    assert not r['pressure_balance_or_infiltration_inferred']
    assert not r['thermal_or_water_or_fan_energy_inferred'] and not r['can_issue']
    assert v==before


def test_actual_operating_flow_scales_every_terminal_and_its_own_leak():
    r=flow.calculate(request(actual_supply_duct_inlet_m3_h=23.5,actual_extract_duct_outlet_m3_h=24.))
    assert [t['actual_supply_m3_h']for t in r['terminals']]==pytest.approx([5.,15.])
    assert [t['actual_extract_m3_h']for t in r['terminals']]==pytest.approx([10.,10.])
    assert [t['actual_flow_m3_h']for t in r['leakage_paths']]==pytest.approx([.5,2.,3.,2.])
    assert r['terminals'][0]['unmet_requested_supply_m3_h']==pytest.approx(5.)
    assert len(r['requirements'])==2


def test_zero_actual_flow_retains_unmet_demand_without_any_transport():
    r=flow.calculate(request(actual_supply_duct_inlet_m3_h=0.,actual_extract_duct_outlet_m3_h=0.))
    assert all(t['actual_flow_m3_h']==0 for t in r['leakage_paths'])
    assert all(t['net_mechanical_air_into_room_m3_h']==0 for t in r['rooms'].values())
    assert len(r['requirements'])==2
    json.dumps(r,allow_nan=False)


def test_zero_requests_and_flows_do_not_divide_by_zero():
    v=request(actual_supply_duct_inlet_m3_h=0.,actual_extract_duct_outlet_m3_h=0.)
    for t in v['terminals']:t['requested_supply_flow_m3_h']=0.;t['requested_extract_M5_signed_m3_h']=0.
    r=flow.calculate(v);assert r['requirements']==[]
    assert r['network_volume_balance_error_m3_h']==0.


@pytest.mark.parametrize('side',['supply','extract'])
def test_actual_flow_without_required_distribution_cannot_invent_a_bypass(side):
    v=request()
    for t in v['terminals']:t['requested_supply_flow_m3_h' if side=='supply'else 'requested_extract_M5_signed_m3_h']=0.
    with pytest.raises(ValueError,match='bypass'):flow.calculate(v)


def test_terminal_and_thermal_zone_are_distinct_and_leak_locations_partition_one_factor():
    v=request();t=v['terminals'][0]
    t['supply_leakage_factor']=1.3
    t['supply_leak_locations']=[location('SL1a',1.1,'Z1'),location('SL1b',1.2,'Z3')]
    v['actual_supply_duct_inlet_m3_h']=49.
    # A real separate terminal can serve the same room; never merge physical IDs.
    v['terminals'][1]['served_thermal_zone_id']='Z1'
    r=flow.calculate(v)
    assert r['rooms']['Z1']['terminal_supply_m3_h']==40.
    assert r['rooms']['Z1']['supply_leak_into_room_m3_h']==pytest.approx(1.)
    assert r['rooms']['Z3']['supply_leak_into_room_m3_h']==pytest.approx(2.)


@pytest.mark.parametrize('fault',['positive_extract','boolean','nan','missing_basis','missing_recipient',
    'outside_with_room','duplicate_path','duplicate_terminal','duplicate_room','unknown_room','bad_partition','factor_below_one'])
def test_physical_operands_and_ownership_cannot_be_silently_repaired(fault):
    v=request();t=v['terminals'][0];p=t['supply_leak_locations'][0]
    if fault=='positive_extract':t['requested_extract_M5_signed_m3_h']=20.
    elif fault=='boolean':v['actual_supply_duct_inlet_m3_h']=True
    elif fault=='nan':v['actual_extract_duct_outlet_m3_h']=math.nan
    elif fault=='missing_basis':p.pop('source_basis')
    elif fault=='missing_recipient':p['thermal_zone_id']=None
    elif fault=='outside_with_room':p['destination']='outside_thermal_model'
    elif fault=='duplicate_path':v['terminals'][1]['supply_leak_locations'][0]['leakage_path_id']=p['leakage_path_id']
    elif fault=='duplicate_terminal':v['terminals'][1]['physical_terminal_id']=t['physical_terminal_id']
    elif fault=='duplicate_room':v['physical_thermal_zone_ids'].append('Z1')
    elif fault=='unknown_room':p['thermal_zone_id']='fictional-room'
    elif fault=='bad_partition':p['leakage_factor_part']=1.15
    elif fault=='factor_below_one':t['supply_leakage_factor']=.9
    with pytest.raises(ValueError):flow.calculate(v)


def test_source_bound_extended_dispatch_never_claims_main_pressure_integration():
    from backend import penb_extended_methods as ext
    out=ext.calculate(dict(operation='detailed_duct_leakage_flow',payload=request()))
    assert out==flow.calculate(request())
    assert not ext.contract()['detailed_duct_leakage_flow']['main_integration_complete']
