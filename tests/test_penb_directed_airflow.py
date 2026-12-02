"""Independent mass and enthalpy balances for a one-way two-room cascade."""
import pytest
from backend import epb_building as b,penb_airflow,penb_zone_coupling
from test_epb_building import analytic_case,BASIS


def network():
    return penb_airflow.DirectedNetwork(method='iso52016_one_way_airflow',source_basis=BASIS,
        air_capacity_wh_m3k=1/3,transfers=[dict(id='transfer',source_zone='Z1',target_zone='Z2',flow_m3_h=30)],
        outdoor_supply_m3_h=dict(Z1=30,Z2=0),outdoor_exhaust_m3_h=dict(Z1=0,Z2=30))


def case(heat_b=10000):
    c=analytic_case(heat_b=heat_b)
    c.partition_coupling='uncoupled_iso52016'
    c,_=penb_zone_coupling.prepare(c)
    c.partition_coupling='simultaneous_research'
    c.directed_airflow=network()
    return b.Building.model_validate(c.model_dump(mode='json'))


def test_directed_donor_current_temperature_and_whole_building_enthalpy():
    r=b.calculate(case(),include_hourly=True)
    # Each room has 10 W/K balanced background ventilation. A further
    # 10 W/K flows outside -> Z1 -> Z2 -> outside, so P1=20*20=400,
    # P2=10*16 + 10*(16-20)=120. Transfer enthalpy cancels internally.
    for h in r['hourly']:
        assert h['zones']['Z1']['power_w']==pytest.approx(400,abs=1e-7)
        assert h['zones']['Z2']['power_w']==pytest.approx(120,abs=1e-7)
    assert r['annual_heating_need_kwh']==pytest.approx(520*8.760,abs=1e-7)
    assert r['boundary_flow_audit']['annual']['ventilation_net_kwh']==pytest.approx(-520*8.760,abs=1e-7)
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    assert r['directed_airflow_audit']['zone_order']==['Z1','Z2']


def test_unheated_receiving_room_does_not_use_its_setpoint_as_donor_temperature():
    r=b.calculate(case(heat_b=0),include_hourly=True)
    assert all(h['zones']['Z2']['air_temperature_c']==pytest.approx(10,abs=1e-7) for h in r['hourly'])
    assert r['annual_heating_need_kwh']==pytest.approx(400*8.760,abs=1e-7)


def test_unbalanced_air_or_missing_makeup_is_never_invented():
    raw=network().model_dump(mode='json');raw['outdoor_supply_m3_h']['Z1']=0
    with pytest.raises(ValueError,match='bilance'):penb_airflow.DirectedNetwork.model_validate(raw)


def test_bidirectional_opening_must_resolve_thermal_zoning():
    raw=network().model_dump(mode='json');raw['transfers'].append(dict(id='return',source_zone='Z2',target_zone='Z1',flow_m3_h=30))
    with pytest.raises(ValueError,match='Cyklické'):penb_airflow.DirectedNetwork.model_validate(raw)


def test_uncoupled_or_simultaneous_door_mixing_rejects_directed_network():
    raw=case().model_dump(mode='json');raw['partition_coupling']='uncoupled_iso52016'
    with pytest.raises(ValueError,match='Nepropojená'):b.Building.model_validate(raw)
    raw['partition_coupling']='simultaneous_research'
    raw['air_links']=[dict(id='door',zone_a='Z1',zone_b='Z2',flow_m3_h=1,air_capacity_wh_m3k=.34,source_basis=BASIS)]
    with pytest.raises(ValueError,match='obousměrné'):b.Building.model_validate(raw)
