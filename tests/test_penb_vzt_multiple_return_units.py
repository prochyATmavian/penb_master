"""Several genuine return-air units share rooms, not an equipment counter."""
from copy import deepcopy
import math
import pytest
from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from test_penb_vzt_fresh_branch import selected


def two_units():
    physical,p,services=selected('DOWN_HR',True)
    raw=p.model_dump(mode='json');d=deepcopy(raw['devices'][0])
    d.update(physical_device_id='U2',documentary_rating=None)
    d['network']['physical_network_id']='NET-U2'
    for terminal in d['network']['terminals']:
        terminal['physical_terminal_id']+='-U2'
        terminal['ventilation_zone_id']+='-U2'
        for path in terminal['supply_leak_locations']+terminal['extract_leak_locations']:
            path['leakage_path_id']+='-U2'
    d['recirculation']['return_reference_flow_m3_h']=[6.]*8760
    raw['devices'].append(d)
    # This dry fixture has no humidifier dispatch; each return circuit owns
    # its actual extract state even when both serve the same physical room.
    return physical,models.AnnualDetailedAHU.model_validate(raw),services


def test_two_recirculation_circuits_close_shared_rooms_and_keep_two_fan_books():
    physical,p,_=two_units();prepared=core.Prepared(p,physical)
    out=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    units=out['units'];assert set(units)=={'U1','U2'}
    assert units['U1']['ducted_recirculation']['recirculated_m3_h']==12.
    assert units['U2']['ducted_recirculation']['recirculated_m3_h']==6.
    for ident,row in units.items():
        assert row['actual_unit_supply_m3_h']==47.
        assert row['total_fan_electricity_kwh']==pytest.approx(95.*800./3600000)
        assert abs(row['air_side_first_law_residual_kwh'])<1e-12
    assert abs(out['water']['global_balance_residual_kg'])<1e-12
    for zid,row in out['rooms'].items():
        supplied=sum(prepared.room_unit_supply(ident,0,zid)for ident in units)
        returned=sum(prepared.room_unit_supply(ident,0,zid)*
            units[ident]['ducted_recirculation']['recirculated_m3_h']/47. for ident in units)
        assert row['actual_total_supply_flow_m3_h']==pytest.approx(supplied)
        assert row['actual_recirculated_flow_m3_h']==pytest.approx(returned)
        assert row['actual_fresh_flow_m3_h']==pytest.approx(supplied-returned)


def test_native_two_return_units_share_one_boiler_and_reach_module6(record_property):
    from test_penb_detailed_ahu_main import context
    from backend.penb_active_systems import ActiveSystems
    from backend import penb_active_coupling as coupled,penb_active_composition as composition
    from backend.penb_active_ahu_models import digest
    cfg,compiled,active=context();_,p,_=two_units()
    raw=active.model_dump(mode='json');profile=p.model_dump(mode='json')
    profile.update(physical_input_sha256=composition.physical_sha(compiled['actual']),
        services_sha256=digest(compiled['services']))
    raw['ahu']['actual']=profile;active=ActiveSystems.model_validate(raw)
    out=coupled.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    ahu=out['current_ahu_result'];book=out['systems']
    assert ahu['all_requested_states_met'],ahu['requirements']
    rows=ahu['detailed_device_records'];gas=0.
    for k in range(8760):
        room=math.fsum(max(z['power_w'],0.)/1000 for z in out['thermal']['hourly'][k]['zones'].values())
        demand=math.fsum(math.fsum(rows[d.physical_device_id][k]['coil_useful_heat_by_service_kwh'].values())/
            d.source.heating_distribution_efficiency for d in active.ahu['actual'].devices)
        gas+=(room+demand)/.95
        for records in rows.values():
            assert abs(records[k]['air_side_first_law_residual_kwh'])<1e-10
    fans=2.*95.*800./3600000*8760
    assert book['carriers']['gas']==pytest.approx(gas,abs=1e-6)
    assert book['carriers']['electricity']==pytest.approx(fans,abs=1e-6)
    assert book['annual_delivered_kwh']==pytest.approx(gas+fans,abs=1e-6)
    record_property('hours_checked',8760);record_property('actual_return_units',2)
    record_property('gas_kwh',gas);record_property('fan_electricity_kwh',fans)
