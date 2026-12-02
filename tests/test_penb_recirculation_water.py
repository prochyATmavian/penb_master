"""Actual return water is transported once, never reported as produced steam."""
import ast
from copy import deepcopy
from pathlib import Path
import pytest
from backend import penb_humidity_path as w
from test_penb_humidity_path import zone,BASIS,x_at_zero


def request(fresh=25.,recirc=75.,supply=None):
    h=zone(air_temperature_c=20.,previous_humidity_ratio_kg_kg=.006,mechanical_flow_m3_h=fresh,
        infiltration_and_other_outdoor_flow_m3_h=0.,minimum_relative_humidity_percent=0.,maximum_relative_humidity_percent=100.)
    xe=x_at_zero(40);supply=(fresh*xe+recirc*.006)/(fresh+recirc) if supply is None else supply
    return w.ActualZoneHour(boundary=h,treatment='central',actual_device_source=BASIS,
        actual_mechanical_supply_humidity_ratio_kg_kg=supply,
        actual_recirculated_return=dict(method='source-owned-previous-return-water-recirculation-v1',source_basis=BASIS,
            physical_recipient_zone_id='a',physical_device_id='one-common-AHU',flow_m3_h=recirc,
            previous_return_humidity_ratio_kg_kg=.006,
            return_state_boundary='source_owned_previous_actual_return_water_not_current_room_or_outdoor',source_result_sha256='a'*64))


def test_fresh_only_ISO_need_and_actual_total_supply_use_separate_water_boundaries():
    c=request();before=c.model_dump(mode='json');r=w.zone_actual(c);need=w.zone_need(c.boundary)
    for key,value in need.items():assert r[key]==value
    xe=x_at_zero(40);expected=(100*.006+25*xe+75*.006)/200
    assert r['actual_humidity_ratio_kg_kg']==pytest.approx(expected,abs=1e-15)
    assert abs(r['actual_system_added_water_kg_h'])<1e-15
    assert abs(r['actual_system_removed_water_kg_h'])<1e-15
    port=r['recirculation_water']
    assert port['actual_total_supply_flow_m3_h']==100. and port['actual_fresh_flow_m3_h']==25.
    external=1.204*25*(xe-expected);lag=1.204*75*(.006-expected)
    assert port['previous_return_boundary_water_kg_h']==pytest.approx(lag,abs=1e-15)
    assert r['storage_change_water_kg']==pytest.approx(external+lag,abs=1e-15)
    assert abs(r['water_balance_residual_kg'])<1e-15
    assert not port['room_water_storage_capacity_increased']
    assert port['lag_is_not_an_inferred_physical_duct_volume']
    assert c.model_dump(mode='json')==before


def test_all_recirculated_air_without_fresh_air_is_not_a_fictitious_humidifier():
    c=request(fresh=0.,recirc=100.);r=w.zone_actual(c)
    assert r['actual_humidity_ratio_kg_kg']==pytest.approx(.006,abs=1e-15)
    assert r['required_mechanical_supply_minimum_x'] is None
    assert abs(r['actual_system_latent_effect_kwh'])<1e-15
    assert abs(r['recirculation_water']['previous_return_boundary_water_kg_h'])<1e-15


def test_only_actual_water_added_above_raw_return_and_fresh_mixture_is_production():
    c=request();base=c.actual_mechanical_supply_humidity_ratio_kg_kg
    c.actual_mechanical_supply_humidity_ratio_kg_kg=base+.001
    r=w.zone_actual(c)
    assert r['actual_system_added_water_kg_h']==pytest.approx(1.204*100*.001,abs=1e-15)
    assert r['actual_system_removed_water_kg_h']==0.
    assert r['actual_system_latent_effect_kwh']==pytest.approx(1.204*100*.001*2466000/3600000,abs=1e-15)


def test_unselected_return_port_serialization_and_old_actual_equations_are_unchanged():
    c=w.ActualZoneHour(boundary=zone(),treatment='unconditioned')
    assert 'actual_recirculated_return' not in c.model_dump(mode='json')
    baseline=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/humidity-before-recirculation-water.py'
    old=ast.parse(baseline.read_text());new=ast.parse(Path(w.__file__).read_text())
    def function(tree,name):return deepcopy(next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name))
    for name in ('zone_need','zone_actual','air_treatment'):
        a=function(old,name);b=function(new,name)
        if name=='zone_actual':
            hook=b.body[2]
            assert ast.unparse(hook.test)=='c.actual_recirculated_return is not None'
            b.body.pop(2)
        assert ast.dump(a,include_attributes=False)==ast.dump(b,include_attributes=False)


@pytest.mark.parametrize('mutation',['wrong_room','local','unconditioned','boolean'])
def test_return_water_cannot_be_added_to_another_room_or_device_route(mutation):
    raw=request().model_dump(mode='json')
    if mutation=='wrong_room':raw['actual_recirculated_return']['physical_recipient_zone_id']='elsewhere'
    elif mutation=='boolean':raw['actual_recirculated_return']['flow_m3_h']=True
    else:raw['treatment']=mutation
    with pytest.raises(ValueError):w.ActualZoneHour.model_validate(raw)


def test_old_steam_adapter_cannot_silently_use_only_fresh_flow_for_new_return_stream():
    from backend import penb_steam_humidity as steam
    from test_penb_steam_humidity import case
    old=case();raw=old.model_dump(mode='json')
    actual=request().model_dump(mode='json');actual['boundary']['zone_id']=old.actual_moisture.boundary.zone_id
    actual['actual_recirculated_return']['physical_recipient_zone_id']=old.actual_moisture.boundary.zone_id
    raw['actual_moisture']=actual
    with pytest.raises(ValueError,match='Recirculated steam'):steam.ElectricSteamHour.model_validate(raw)
