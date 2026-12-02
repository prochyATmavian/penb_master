import pytest
from backend import zone_conditions as z,source_data as sd
from backend.models import Document,Room

def test_real_native_schedule_consumes_explicit_zone_temperature_and_retains_global_fallback(monkeypatch):
    from backend.energy import epjson
    d=Document(id='temperature',name='Temperature provenance test',rooms=[Room(id='a',name='Corridor',polygon=[(0,0),(4,0),(4,4),(0,4)])])
    q=z.Request(revision=d.revision,conditions={'a':dict(heating_setpoint_c=18,basis='estimated',note='Explicit scenario retaining conflicting source18/20C; no measured schedule.')})
    monkeypatch.setattr(sd,'inventory',lambda d:[])
    new=z.apply(d,q);p,_=epjson(new,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    name=p['ZoneControl:Thermostat']['a']['control_1_name'];schedule=p['ThermostatSetpoint:DualSetpoint'][name]['heating_setpoint_temperature_schedule_name']
    assert p['Schedule:Constant'][schedule]['hourly_value']==18
    assert d.zoning is None and new.rooms==d.rooms
    new.rooms[0].id='b';assert z.issues(new)

def test_source_temperature_conflict_only_released_by_actual_estimated_scenario(monkeypatch):
    from backend import construction_inputs as ci
    d=Document(id='temperature',name='Temperature provenance test',rooms=[Room(id='a',name='Corridor',polygon=[(0,0),(4,0),(4,4),(0,4)])])
    d.zoning={'thermal_conditions':{'a':dict(heating_setpoint_c=20,basis='estimated',note='Selected study source, actual measurement is missing.')}}
    d.source_data=dict(version=1,pages=[],facts=[dict(id='conflict',subject='Source corridor temperatures',property='temperature',status='conflict',value={'ep':18,'study':20},unit='structured',state='existing',source_refs=[],source_hashes={},targets=[],element_ids=[],scope='unassigned',disposition='use',note='Both differing source values remain visible.',operational_resolution=dict(method='explicit-zone-temperature-scenario',zone_ids=['a'],selected_temperature_c=20))])
    monkeypatch.setattr(sd,'inventory',lambda d:[])
    assert sd.assess(d)['facts'][0]['transfer_status']=='conflict_operationally_resolved'
    d.zoning['thermal_conditions']['a']['heating_setpoint_c']=21
    assert any(i['code']=='source_data_conflict' for i in sd.assess(d)['issues'])


def test_declared_clear_air_volume_is_consumed_without_changing_gross_geometry(monkeypatch):
    from backend.energy import epjson
    d=Document(id='airvolume',name='Clear volume test',rooms=[Room(id='a',name='Room',height=4,polygon=[(0,0),(4,0),(4,4),(0,4)])])
    monkeypatch.setattr(sd,'inventory',lambda d:[dict(asset_id='plan',page=1,visual_required=True)])
    q=z.Request(revision=d.revision,conditions={'a':dict(heating_setpoint_c=22,basis='estimated',note='Gross geometry and clear volume are different quantities.',air_volume_components=[dict(source_room='101',floor_area_m2=12,clear_height_m=2.7,basis='documented',source_refs=[dict(asset_id='plan',page=1,locator='Room schedule, net area and clear height',method='visual')],note='Actual source room schedule used for clear air volume.')])})
    new=z.apply(d,q);assert z.air_volume(new,new.rooms[0])==pytest.approx(32.4) and new.rooms[0].height==4
    monkeypatch.setattr(sd,'require_ready',lambda d:None)
    monkeypatch.setattr(sd,'inventory',lambda d:[])
    native,_=epjson(new,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    assert native['Zone']['a']['volume']==pytest.approx(32.4)
    monkeypatch.setattr(sd,'inventory',lambda d:[dict(asset_id='plan',page=1,visual_required=True)])
    bad=q.model_copy(deep=True);bad.conditions['a'].air_volume_components*=2
    with pytest.raises(ValueError,match='vícekrát'):z.apply(d,bad)


def test_annual_ventilation_preserves_system_flow_and_feeds_native_ach(monkeypatch):
    from backend.energy import epjson
    d=Document(id='ventilation',name='Ventilation test',rooms=[Room(id='a',name='A',height=3,polygon=[(0,0),(4,0),(4,4),(0,4)]),Room(id='b',name='B',height=3,polygon=[(5,0),(9,0),(9,4),(5,4)])])
    monkeypatch.setattr(sd,'inventory',lambda d:[dict(asset_id='penb',page=10,visual_required=True)])
    ref=dict(asset_id='penb',page=10,locator='Ventilation system table',method='visual')
    vent=dict(system_id='VT1',design_flow_m3h=5000,operating_flow_factor=.8,annual_operating_fraction=.2,recovery_percent=77,allocation_fraction=.5,basis='estimated',source_refs=[ref],note='Annual mean sensible ventilation proxy, not an hourly equipment model.')
    condition=dict(heating_setpoint_c=22,basis='estimated',source_refs=[ref],note='Explicit study scenario for both rooms.',infiltration_ach=.1,annual_ventilation=[vent])
    q=z.Request(revision=d.revision,conditions={'a':condition,'b':condition})
    new=z.apply(d,q)
    expected=.1+5000*.8*.2*.23*.5/48
    assert z.effective_air_changes(new,new.rooms[0])==pytest.approx(expected)
    monkeypatch.setattr(sd,'inventory',lambda d:[])
    monkeypatch.setattr(sd,'require_ready',lambda d:None)
    p,_=epjson(new,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    assert all(v['air_changes_per_hour']==pytest.approx(expected) for v in p['ZoneInfiltration:DesignFlowRate'].values())
    monkeypatch.setattr(sd,'inventory',lambda d:[dict(asset_id='penb',page=10,visual_required=True)])
    bad=q.model_copy(deep=True);bad.conditions['a'].annual_ventilation[0].allocation_fraction=.6
    with pytest.raises(ValueError,match='celý průtok'):z.apply(d,bad)
    bad=q.model_copy(deep=True);bad.conditions['a'].annual_ventilation[0].design_flow_m3h=4000
    with pytest.raises(ValueError,match='Rozporné parametry'):z.apply(d,bad)
