"""Independent current Eq14/15 duct examples; no whole-building acceptance."""
from copy import deepcopy
import math
import pytest
from backend import penb_ahu_duct16798 as duct
from test_penb_cooling_storage_state import BASIS


def section(id='s1',ambient=10.,inside=False):
    # At sea level1.204*100m³/h*.000279kWh/kgK=.0335916kW/K.
    # H=mcp*ln2 makes the section halve its inlet-to-ambient difference.
    r=dict(id=id,source_basis=BASIS,conductance_w_k=1.204*100*.000279*1000*math.log(2),
        surroundings='conditioned_room_air' if inside else 'unconditioned_source_temperature',
        ambient_temperature_c=ambient,ambient_basis=BASIS)
    if inside:r.update(destination_zone_id='Z2',room_convective_fraction=.4,room_heat_split_basis=BASIS)
    return r


def request(**changes):
    r=dict(method=duct.METHOD,source_basis=BASIS,physical_path_id='authored-supply-path',
        role='actual',hour_of_year=1,interval_hours=1,flow_basis=BASIS,supply_flow_m3_h=100.,
        site_altitude_m=0.,inlet_temperature_c=30.,inlet_humidity_ratio_kg_kg=.001,
        sections_in_flow_order=[section()])
    r.update(changes);return r


def test_half_temperature_current_exponential_and_known_dry_air_heat():
    c=request();before=deepcopy(c);r=duct.calculate(c)
    assert r['outlet_temperature_c']==pytest.approx(20.)
    assert r['signed_heat_to_surroundings_kwh']==pytest.approx(1.204*100*.000279*10)
    assert r['outlet_humidity_ratio_kg_kg']==.001
    assert r['first_law_residual_kwh']==pytest.approx(0.,abs=1e-15)
    assert r['room_heat_kwh']=={} and c==before


def test_two_ordered_sections_do_not_use_one_average_ambient():
    c=request(sections_in_flow_order=[section('s1',10.),section('s2',0.)])
    r=duct.calculate(c);assert r['outlet_temperature_c']==pytest.approx(10.)
    c['sections_in_flow_order'].reverse()
    rr=duct.calculate(c);assert rr['outlet_temperature_c']==pytest.approx(12.5)
    assert r['signed_heat_to_surroundings_kwh']!=rr['signed_heat_to_surroundings_kwh']


def test_signed_cooling_gain_is_the_same_room_sink_with_no_second_cooling_source():
    r=duct.calculate(request(inlet_temperature_c=10.,sections_in_flow_order=[section(ambient=30.,inside=True)]))
    q=1.204*100*.000279*(-10.)
    assert r['outlet_temperature_c']==pytest.approx(20.)
    assert r['room_heat_kwh']['Z2']['total_kwh']==pytest.approx(q)
    assert r['room_heat_kwh']['Z2']['convective_kwh']==pytest.approx(q*.4)
    assert r['room_heat_kwh']['Z2']['radiant_kwh']==pytest.approx(q*.6)
    assert r['signed_heat_to_external_kwh']==0.


def test_required_temperature_is_inverse_of_same_ordered_forward_equations():
    c=request(required_outlet_temperature_c=20.,target_basis=BASIS,
        sections_in_flow_order=[section('s1',10.),section('s2',0.)])
    r=duct.calculate(c);inv=r['required_outlet']
    # Backward:target20 through ambient0 needs40; then ambient10
    # requires10+2*(40-10)=70, not a twice-counted heat source.
    assert inv['required_inlet_temperature_c']==pytest.approx(70.)
    assert inv['forward_check_outlet_temperature_c']==pytest.approx(20.)
    assert abs(inv['target_residual_k'])<1e-12
    assert inv['generator_capacity_or_control_not_inferred']
    assert r['outlet_temperature_c']==pytest.approx(10.) # actual inlet stays30


def test_zero_flow_has_no_heat_or_controllable_air_target():
    c=request(supply_flow_m3_h=0.,required_outlet_temperature_c=20.,target_basis=BASIS,
        sections_in_flow_order=[section(inside=True)])
    r=duct.calculate(c)
    assert r['signed_heat_to_surroundings_kwh']==0.
    assert r['room_heat_kwh']['Z2']==dict(total_kwh=0.,convective_kwh=0.,radiant_kwh=0.)
    assert not r['required_outlet']['target_attainable_by_air_path']


def test_condensation_is_not_hidden_by_preserving_impossible_water_content():
    c=request(inlet_humidity_ratio_kg_kg=.02)
    with pytest.raises(ValueError,match='kondenzaci'):duct.calculate(c)


def test_infeasible_inverse_requires_real_source_change_not_infinite_temperature():
    c=request(required_outlet_temperature_c=120.,target_basis=BASIS)
    with pytest.raises(ValueError,match='rozsah'):duct.calculate(c)


@pytest.mark.parametrize('mutation',['duplicate','inside_missing_zone','unconditioned_fake_room','missing_basis','target_without_basis','negative_H'])
def test_sourced_path_and_receiver_guards(mutation):
    c=request();s=c['sections_in_flow_order'][0]
    if mutation=='duplicate':c['sections_in_flow_order'].append(deepcopy(s))
    if mutation=='inside_missing_zone':s['surroundings']='conditioned_room_air'
    if mutation=='unconditioned_fake_room':s['destination_zone_id']='Z2'
    if mutation=='missing_basis':s.pop('ambient_basis')
    if mutation=='target_without_basis':c['required_outlet_temperature_c']=20.
    if mutation=='negative_H':s['conductance_w_k']=-1.
    with pytest.raises(ValueError):duct.calculate(c)


def test_extended_API_operation_reuses_same_component_and_honest_scope():
    from backend import penb_extended_methods as ext
    c=request();r=ext.calculate(dict(operation='tight_supply_duct',payload=c))
    assert r==duct.calculate(c)
    assert 'tight_supply_duct' in ext.contract()['operations']
    assert not r['full_normative_network_accepted'] and not r['can_issue']


def test_temperatures_and_heat_are_invariant_to_the_temperature_origin():
    a=request();b=deepcopy(a);b['inlet_temperature_c']+=10.
    for s in b['sections_in_flow_order']:s['ambient_temperature_c']+=10.
    ar,br=duct.calculate(a),duct.calculate(b)
    assert br['outlet_temperature_c']-ar['outlet_temperature_c']==pytest.approx(10.)
    assert br['signed_heat_to_surroundings_kwh']==pytest.approx(ar['signed_heat_to_surroundings_kwh'])


def test_zero_conductance_keeps_air_state_and_all_port_values_finite():
    c=request();c['sections_in_flow_order'][0]['conductance_w_k']=0.
    r=duct.calculate(c);assert r['outlet_temperature_c']==30.
    assert r['signed_heat_to_surroundings_kwh']==0.
    c['interval_hours']=True
    with pytest.raises(ValueError):duct.calculate(c)


def test_unrepresentably_small_flow_cannot_return_nonfinite_JSON_parameters():
    c=request(supply_flow_m3_h=1e-320)
    with pytest.raises(ValueError,match='numerick'):duct.calculate(c)
