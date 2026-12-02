"""Temperature-controlled recirculation with incidental, unrequested drying."""
import math

import pytest

from backend import penb_cooling_generation as generation
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems
from backend.penb_assessment_calc import classification
from test_penb_multizone_ahu_cooling_humidity import _case,_return_flow,_with_actual_recirculation


def _water(temperature,relative):
    pressure=relative*611.2*math.exp(17.62*temperature/(243.12+temperature))
    return .622*pressure/(101325.-pressure)


def test_temperature_only_mode_keeps_the_return_phase_diagnostic(tmp_path,monkeypatch):
    from backend import penb_detailed_ahu_core as core

    _,compiled,base,_=_case(tmp_path,monkeypatch)
    raw=base.model_dump(mode='json');profile=raw['ahu']['actual']
    profile['humidity_dispatch_order']=[]
    profile['devices'][0].update(humidity_control='no_room_humidity_control',critical_room_id=None,
        humidifier=None,steam_generation=None,dehumidification_reheat_service=None,dehumidification_reheat_allocation_basis=None)
    active=_with_actual_recirculation(compiled,ActiveSystems.model_validate(raw))
    profile=active.ahu['actual'];prepared=core.Prepared(profile,compiled['actual'])
    row=core.hour(prepared,k=1,temperatures=dict.fromkeys(('Z1','Z2','Z3'),20.),
        previous=dict.fromkeys(('Z1','Z2','Z3'),.016),weather=compiled['actual'].zones[0].hours[745])
    assert row['units']['U1']['ducted_recirculation']['recirculated_m3_h']==12.
    assert 'extract_donor_condensation_method_required' in row['units']['U1']['requirements']


def test_recirculated_temperature_only_cooling_closes_water_and_one_source_book(tmp_path,monkeypatch):
    cfg,compiled,base,_=_case(tmp_path,monkeypatch)
    raw=base.model_dump(mode='json')
    profile=raw['ahu']['actual'];profile['humidity_dispatch_order']=[]
    for room in profile['zones']:
        room.update(minimum_zone_rh_percent=[0.]*8760,maximum_zone_rh_percent=[100.]*8760)
    unit=profile['devices'][0]
    unit.update(humidity_control='no_room_humidity_control',critical_room_id=None,
        humidifier=None,steam_generation=None,
        supply_target_temperature_c=([17.]*8+[20.]*16)*365,
        dehumidification_reheat_service=None,dehumidification_reheat_allocation_basis=None)
    # The20 C summer outlet keeps the following winter return in the vapour
    # domain. A warmer uncontrolled wet outlet in the original fixture needs
    # condensation in the suddenly colder donor, which is correctly flagged.
    active=_with_actual_recirculation(compiled,ActiveSystems.model_validate(raw))
    calls=0;source_hours={};original=generation.calculate
    def observed(*args,**kwargs):
        nonlocal calls
        calls+=1
        row=original(*args,**kwargs)
        source_hours[row['context']['hour_of_year']]=dict(extracted=row['removed_heat_kwh'],electric=row['total_electricity_kwh'])
        return row
    monkeypatch.setattr(generation,'calculate',observed)
    result=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    assert calls==8760*result['recoverable_loss_iterations']
    air,book=result['current_ahu_result'],result['systems']
    assert air['all_requested_states_met'],air['requirements']
    assert air['moisture_network_audit']['maximum_global_balance_residual_kg'] < 1e-11
    previous={'Z1':.006,'Z2':.008,'Z3':.005}
    total_delivered=total_primary=0.
    observed_modes=set()
    for n in range(-744,8760):
        k=n%8760;mode=k%24//8
        temperatures={zid:r['air_temperature_c'] for zid,r in result['thermal']['hourly'][k]['zones'].items()}
        outside=(10.,30.,30.)[mode];target=17. if mode==0 else 20.
        xe=_water(outside,(.15,.30,.65)[mode])
        returned=_return_flow(k);fresh=47.-returned;exhaust=48.-returned
        return_c=(20.*temperatures['Z1']+24.*temperatures['Z2']+4.*outside)/48.
        return_x=(20.*previous['Z1']+24.*previous['Z2']+4.*xe)/48.
        inlet_c=(fresh*outside+returned*return_c)/47.
        inlet_x=(fresh*xe+returned*return_x)/47.
        dry_surface=(min(inlet_c,target)-.1*inlet_c)/.9
        dx=max(0.,inlet_x-math.exp(11.9083-4110.34/(dry_surface+235.)))*.9
        supply_x=inlet_x-dx
        mass=47.*1.204
        cooling=mass*(.000279*max(inlet_c-target,0.)+.680*dx)
        heater=mass*.000279*max(target-inlet_c,0.)
        previous={'Z1':(100.*previous['Z1']+10.*xe+10.*supply_x)/120.,
            'Z2':(100.*previous['Z2']+30.*supply_x)/130.,
            'Z3':(100.*previous['Z3']+5.*xe+supply_x)/106.}
        if n<0:continue
        unit=air['detailed_device_records']['U1'][k]
        assert unit['ducted_recirculation']['outdoor_intake_m3_h']==pytest.approx(fresh)
        assert unit['ducted_recirculation']['exhaust_m3_h']==pytest.approx(exhaust)
        assert unit['ducted_recirculation']['mixed_temperature_c']==pytest.approx(inlet_c,abs=1e-8)
        assert unit['ducted_recirculation']['mixed_humidity_ratio_kg_kg']==pytest.approx(inlet_x,abs=1e-10)
        assert unit['actual_supply_humidity_ratio_kg_kg']==pytest.approx(supply_x,abs=1e-10)
        assert unit['coil_cooling_by_service_kwh']==pytest.approx(dict(cooling=cooling,humidity=0.),abs=1e-8)
        assert unit['coil_useful_heat_by_service_kwh']==pytest.approx(dict(heating=heater,humidity=0.),abs=1e-8)
        assert unit['generated_humidifier_water_kg']==0.
        for zid,value in previous.items():
            assert air['zones'][zid]['hourly'][k]['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(value,abs=1e-10)
        room=result['thermal']['hourly'][k]['zones']
        heat=sum(max(0.,r['power_w']) for r in room.values())/1000.
        cold1=max(0.,-room['Z1']['power_w'])/1000.
        cold2=max(0.,-room['Z2']['power_w'])/1000.
        extraction=cooling/.85+cold1/.85+cold2/(.85*.85)
        eer=4.*(35.-7.)/(max(20.,outside)-7.)
        electricity=extraction/eer+.006
        gas=(heat/.8+heater/.9)/.95
        fan=(47.+48.)*800./3600000.
        assert source_hours[k+1]==pytest.approx(dict(extracted=extraction,electric=electricity),abs=1e-8)
        row=book['hourly'][k]
        assert row['humidity_kwh']==0.
        assert row['heating_kwh']==pytest.approx(gas,abs=1e-8)
        assert row['cooling_kwh']==pytest.approx(electricity,abs=1e-8)
        assert row['ventilation_kwh']==pytest.approx(fan,abs=1e-9)
        total_delivered+=gas+electricity+fan
        total_primary+=gas+2.1*(electricity+fan)
        assert row['delivered_kwh']==pytest.approx(gas+electricity+fan,abs=1e-8)
        assert row['nonrenewable_primary_kwh']==pytest.approx(gas+2.1*(electricity+fan),abs=1e-8)
        if heater>0.:observed_modes.add('heating')
        if cooling>0.:observed_modes.add('cooling')
        if dx>0.:observed_modes.add('incidental_drying')
    assert observed_modes=={'heating','cooling','incidental_drying'}
    assert book['annual_delivered_kwh']==pytest.approx(total_delivered)
    assert book['annual_nonrenewable_primary_kwh']==pytest.approx(total_primary)
    indicators=classification(book,dict(annual_delivered_kwh=10000.,end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}),120.,reference_primary=14000.,mean_u_actual=.4,mean_u_reference=.3)
    assert indicators['cooling']['actual']==pytest.approx(book['end_uses']['cooling']/120.)
    assert indicators['nonrenewable_primary']['actual']==pytest.approx(total_primary/120.)
