"""Isolated native room-source equations; not a whole-building E2E campaign."""
from copy import deepcopy
import math
import pytest
from backend import epb_building as native
from backend import penb_signed_room_heat as heat
from test_epb_building import analytic_case,BASIS


def port(z='Z1',convective=-40.,radiant=-60.):
    return dict(method='source-owned-signed-room-system-heat-v1',source_basis=BASIS,
        physical_recipient_zone_id=z,role='actual',source_recipe_sha256='a'*64,
        source_result_sha256='b'*64,calendar='hourly_nonleap_local_standard_time_no_DST',
        warmup='repeat_final_744_hours_of_same_year',convective_w=[convective]*8760,radiant_w=[radiant]*8760)


def case(mode='simultaneous_research'):
    raw=analytic_case().model_dump(mode='json');raw['partition_coupling']=mode
    if mode=='annex_d_previous_surface':
        raw['partitions'][0]['capacity_j_m2k']=100000.
    return raw


@pytest.mark.parametrize('mode',['simultaneous_research','annex_d_previous_surface'])
def test_negative_convective_and_radiant_transfer_does_not_need_fake_internal_gains(mode):
    raw=case(mode);raw['zones'][0]['signed_room_system_heat']=port()
    for z in raw['zones']:
        # Fixed air thermostat makes the total known load difference the
        # same100W lost into the physical duct, regardless of face sharing.
        z['temperature_control']=dict(kind='air',source_basis=BASIS)
        for h in z['hours']:h['heating_setpoint_c']=20.
    reference=deepcopy(raw);reference['zones'][0].pop('signed_room_system_heat')
    actual=native.Building.model_validate(raw);baseline=native.Building.model_validate(reference)
    a=native.calculate(actual);b=native.calculate(baseline)
    assert a['annual_heating_need_kwh']-b['annual_heating_need_kwh']==pytest.approx(100*8.760,abs=1e-6)
    assert a['signed_room_system_heat_audit']['Z1']['convective_kwh']==pytest.approx(-40*8.760)
    assert a['signed_room_system_heat_audit']['Z1']['radiant_kwh']==pytest.approx(-60*8.760)
    assert all(h.internal_gains_w==0 for z in actual.zones for h in z.hours)
    assert sum(a['boundary_flow_audit']['annual'].values())==pytest.approx(a['annual_balance']['external_boundary_net_kwh'],abs=1e-6)


def test_unselected_port_is_not_serialized_or_added_to_audit():
    c=analytic_case()
    assert all('signed_room_system_heat' not in z.model_dump(mode='json') for z in c.zones)
    assert heat.audit(c.zones)=={}
    assert heat.hour(c.zones[0],0)==(0.,0.)


def test_source_vectors_use_same_repeated_year_warmup_not_a_future_extra_stock():
    r=case();p=port();p['convective_w']=[float(i) for i in range(8760)]
    r['zones'][0]['signed_room_system_heat']=p;c=native.Building.model_validate(r)
    assert heat.hour(c.zones[0],0)==(8016.,-60.)
    assert heat.hour(c.zones[0],744)==(0.,-60.)


def test_wrong_recipient_or_nonfinite_source_cannot_bind_a_native_case():
    r=case();r['zones'][0]['signed_room_system_heat']=port('Z2')
    with pytest.raises(ValueError,match='skutečnou'):native.Building.model_validate(r)
    r['zones'][0]['signed_room_system_heat']=port();r['zones'][0]['signed_room_system_heat']['radiant_w'][0]=math.nan
    with pytest.raises(ValueError):native.Building.model_validate(r)


def test_section_e_uses_native_modes_and_excludes_other_signed_sources():
    from backend import penb_section_e_humidity as section_e
    from test_penb_active_ahu_annual import native as single_room

    raw=single_room()[0].model_dump(mode='json')
    zone=raw['zones'][0]
    zone.update(temperature_control=dict(kind='air',source_basis=BASIS),cooling_capacity_w=10000.,
        air_furniture_capacity_j_m2k=100.)
    for index,hour in enumerate(zone['hours']):
        mode=index%3
        hour.update(temperature_c=(5.,40.,20.)[mode],heating_enabled=mode==0,cooling_enabled=mode==1)
    humidity=port()
    humidity.update(convective_w=[100.,-50.,-10.]*2920,radiant_w=[-30.,20.,40.]*2920)
    other=dict(port(convective=11.,radiant=9.),source_recipe_sha256='c'*64,source_result_sha256='d'*64)
    zone['signed_room_system_heat']=[humidity,other]
    physical=native.Building.model_validate(raw)
    thermal=native.calculate(physical,include_hourly=True)
    selection=dict(recipe_sha256='a'*64,result_sha256='b'*64,convective_kwh=116.8,radiant_kwh=87.6)
    coupling=dict(role='actual',maximum_hourly_room_heat_difference_kwh=0.,applied_heat_ports={'Z1':selection})
    actual=dict(physical_input=raw,thermal=thermal,systems={'fitout_humidity_coupling':coupling})

    report=section_e.calculate(actual,include_load_effect=True)
    for mode,expected in [('heating',(292.,87.6,204.4)),('cooling',(58.4,146.,-87.6)),('free',(116.8,29.2,87.6))]:
        row=report['by_mode'][mode]
        assert row['zone_hours']==2920
        assert tuple(row[key] for key in ('added_kwh','removed_kwh','net_kwh'))==pytest.approx(expected)
    assert report['annual']['net_kwh']==pytest.approx(204.4)
    assert report['counts_as_utilizable_gain'] is False
    without=deepcopy(raw)
    without['zones'][0]['signed_room_system_heat']=other
    expected_baseline=native.calculate(native.Building.model_validate(without))
    effect=report['load_effect']
    assert effect['baseline_input_sha256']==expected_baseline['input_sha256']
    assert effect['annual']['heating_kwh']<0.
    assert effect['annual']['cooling_kwh']==pytest.approx(
        thermal['annual_cooling_need_kwh']-expected_baseline['annual_cooling_need_kwh'])
    assert effect['annual']['cooling_kwh']<0.
    january=thermal['monthly_zone_balance']['zones']['Z1'][0]['modes']['free']
    january['signed_room_system_heat_kwh']+=1.
    with pytest.raises(ValueError,match='neodpovídají měsíční'):
        section_e.calculate(actual)
