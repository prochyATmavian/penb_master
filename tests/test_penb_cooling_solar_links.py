"""Two source-owned solar-store service interfaces with independent hourly books."""
from copy import deepcopy
from types import SimpleNamespace
import math
import numpy as np
import pytest
from backend import penb_solar_service_handoff as handoff
from backend.penb_solar_thermal_hourly import System
from backend.penb_active_systems import ActiveSystems
from backend.penb_active_coupling import coupled_systems
from test_penb_cooling_humidity_completion import solar_input,solar_design,detailed_emission,warm_receiver
from test_penb_shared_cooling_heat_reuse import _context
from test_penb_stratified_store15316 import basis
from test_penb_vzt_emission_air import selection


def header():
    return dict(source_basis=basis(),temperature_basis=basis(),required_supply_c=45.,zone_ids=['Z1','Z2','Z3'],
        boundary='store_output_before_same_distribution_and_paired_emitters')


def following():
    return dict(source_basis=basis(),system_id='authored-annual-CHP',
        sequence='solar_store_then_CHP_then_installed_backup',
        boundary='downstream_residual_headers_no_CHP_charging_of_this_store')


def solar(*,paired=False,chp=False):
    s=solar_input();s.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA',substeps_per_hour=1)
    p=s['method_a_store']
    s['heating_minimum_c']=45.;p['layout']['heating_minimum_c']=45.
    for h in p['layout']['heaters_in_priority_order']:h['serves_heating']=True
    # Real residual demands must exercise CHP/boiler, not just thermostat
    # charging. Both source availability and service modes are authored.
    p['available_fractions_hourly']['one physical resistance']=[.05]*8760
    p['alternate_source_control']=dict(basis=basis(),
        service_by_source_hourly={sid:['heating' if k%24<16 else 'dhw' for k in range(8760)]
            for sid in p['available_fractions_hourly']},
        collector_service_hourly=['heating' if k%24<16 else 'dhw' for k in range(8760)])
    s['service_handoff']=dict(method=handoff.METHOD,physical_store_id='one tank',
        **(dict(paired_emission_header=header()) if paired else {}),
        **(dict(following_chp=following()) if chp else {}))
    return s


@pytest.mark.parametrize('fault',['store_alias','missing_pair','foreign_zone','wrong_header','empty_choice','charging_same_CHP','supply_temperature'])
def test_invalid_or_unowned_store_service_handoff_cannot_remove_a_guard(fault):
    raw=solar(paired=True)
    if fault=='store_alias':raw['service_handoff']['physical_store_id']='other tank'
    elif fault=='missing_pair':
        s=System.model_validate(raw)
        with pytest.raises(ValueError,match='párovému'):handoff.validate(s,SimpleNamespace(heating_emissions_by_zone=None,heating_emission=None))
        return
    elif fault=='foreign_zone':raw['service_handoff']['paired_emission_header']['zone_ids']=['other']
    elif fault=='wrong_header':raw['service_handoff']['paired_emission_header']['boundary']='after_source_efficiency'
    elif fault=='empty_choice':raw['service_handoff'].pop('paired_emission_header')
    elif fault=='supply_temperature':raw['service_handoff']['paired_emission_header']['required_supply_c']=55.
    elif fault=='charging_same_CHP':
        raw=solar(chp=True);raw['service_handoff']['following_chp']['system_id']='recovered'
    with pytest.raises(ValueError):
        s=System.model_validate(raw)
        handoff.validate(s,SimpleNamespace(heating_emissions_by_zone={z:None for z in ['Z1','Z2','Z3']},heating_emission=None))


@pytest.mark.parametrize('actual',['missing','other'])
def test_CHP_order_is_bound_to_one_actual_source(actual):
    s=System.model_validate(solar(chp=True))
    sources={} if actual=='missing' else dict(actual=SimpleNamespace(system_id='other'))
    with pytest.raises(ValueError,match='kogeneraci'):handoff.require_chp(s,SimpleNamespace(),SimpleNamespace(chp=sources))


def test_residual_header_receipt_has_no_efficiency_or_second_stock():
    s=System.model_validate(solar(paired=True))
    q=np.tile([[2.],[1.],[0.]],(1,8760));w=np.zeros_like(q)
    after=q*.25
    r=handoff.receipt(s,['Z1','Z2','Z3'],q,w,after,w)
    assert r['hourly'][0]==dict(hour_of_year=1,heating_before_store_kwh=3.,dhw_before_store_kwh=0.,
        heating_from_store_kwh=2.25,dhw_from_store_kwh=0.,residual_heating_kwh=.75,residual_dhw_kwh=0.)
    assert r['store_output_not_an_additional_room_gain']
    with pytest.raises(ArithmeticError):handoff.receipt(s,['Z1','Z2','Z3'],q,w,q+1.,w)


def independent_tank(book):
    solar=book['solar_thermal'];reuse=book['cooling_heat_storage'];sources={}
    for k,(r,t) in enumerate(zip(reuse['hourly'],solar['hourly'],strict=True)):
        assert r['hour_of_year']==t['hour_of_year']==k+1
        recovered=t['source_carrier_accounting']['recovered']['carrier_input_kwh']
        assert r['committed_receiver_heat_kwh']==pytest.approx(recovered,abs=1e-9)
        assert t['accepted_solar_kwh']+t['source_heat_kwh']+t['ambient_heat_gain_kwh']==pytest.approx(
            t['heating_kwh']+t['dhw_kwh']+t['store_loss_kwh']+t['storage_change_kwh'],abs=1e-8)
        assert abs(r['physical_heat_balance_residual_kwh'])<1e-8
        for sid,source in t['source_carrier_accounting'].items():
            sources.setdefault(sid,0.);sources[sid]+=source['carrier_input_kwh']
    assert sources['recovered']>0 and sources['one physical resistance']>0
    assert solar['annual']['accepted_solar_kwh']>0
    assert book['carriers']['waste_heat_onsite']==pytest.approx(sources['recovered'],abs=1e-6)
    return sources


def test_native_solar_store_feeds_same_paired_emission_header_before_boiler(tmp_path,monkeypatch,record_property):
    cfg,compiled,base,_,_,_=_context(tmp_path,monkeypatch)
    base=warm_receiver(cfg,compiled,base);detailed_emission(cfg,compiled)
    raw=base.model_dump(mode='json');raw['emission_air_boundary']=selection()
    plain=ActiveSystems.model_validate(raw)
    baseline=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=plain,compiled=compiled)
    raw['cooling_heat_storage']=solar_design()
    selected=ActiveSystems.model_validate(raw)
    s=System.model_validate(solar(paired=True))
    ctx=dict(system=s,irradiance=[0.,200.]*4380,outdoor=[10.]*8760,source=dict(authored_test_only=True))
    saved=(cfg.model_dump_json(),s.model_dump_json(),selected.model_dump_json(),deepcopy(compiled['services']))
    result=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=selected,compiled=compiled,solar_context=ctx)
    assert result['thermal']==baseline['thermal']
    assert result['heating_emission_pair']==baseline['heating_emission_pair']
    assert result['current_ahu_result']==baseline['current_ahu_result']
    book=result['systems'];sources=independent_tank(book);fuel=output=0.
    for k,(tank,port,row) in enumerate(zip(book['solar_thermal']['hourly'],book['solar_service_handoff']['hourly'],book['hourly'],strict=True)):
        # EN15316-2 Eq22/23: same existing virtual target, same embedded
        # correction and actual emitter capacity; source split follows it.
        emission=0.
        for zone in compiled['actual'].zones:
            adjusted=max(0.,result['heating_emission_pair']['thermal_results']['adjusted']['hourly'][k]['zones'][zone.id]['power_w'])/1000
            target=zone.hours[k+744].heating_setpoint_c+.5
            emission+=adjusted*(1.+.2/(target-zone.hours[k+744].temperature_c)) if adjusted else 0.
        header_need=emission/.8
        assert port['heating_before_store_kwh']==pytest.approx(header_need,abs=1e-8)
        assert port['heating_from_store_kwh']==pytest.approx(tank['heating_kwh'],abs=1e-8)
        assert port['dhw_from_store_kwh']==pytest.approx(tank['dhw_kwh'],abs=1e-8)
        assert port['residual_heating_kwh']+tank['heating_kwh']==pytest.approx(header_need,abs=1e-8)
        unit=result['current_ahu_result']['detailed_device_records']['U1'][k]
        ahu=sum(unit['coil_useful_heat_by_service_kwh'].values())/.9
        expected=(header_need-tank['heating_kwh']+ahu)/.95+port['residual_dhw_kwh']/.8
        fuel+=expected;output+=tank['heating_kwh']
        assert row['heating_kwh']>=0 and row['humidity_kwh']>=0
    assert output>0
    assert book['carriers']['gas']==pytest.approx(fuel,abs=1e-6)
    assert book['maximum_carrier_use_balance_error_kwh']<1e-8
    assert (cfg.model_dump_json(),s.model_dump_json(),selected.model_dump_json(),compiled['services'])==saved
    record_property('native_hours_checked',8760);record_property('minimum_heating_header_c',s.method_a_store.layout.heating_minimum_c)
    record_property('store_heating_output_kwh',output)
    record_property('recovered_heat_kwh',sources['recovered']);record_property('boiler_fuel_kwh',fuel)


def test_native_store_then_CHP_then_backup_has_one_heat_and_electricity_book(tmp_path,monkeypatch,record_property):
    from backend import penb_chp_annual as chp,penb_cooling_generation as cooling
    from test_penb_chp_annual import profile
    from test_penb_chp_national import policy
    cfg,compiled,base,_,_,_=_context(tmp_path,monkeypatch)
    base=warm_receiver(cfg,compiled,base)
    product=profile(compiled['actual'],compiled['services'],net=True).model_dump(mode='json')
    product.update(availability=[k%5!=0 for k in range(8760)],heat_service_priority=['dhw','humidity','heating'])
    p=product['profile'];p.update(minimum_continuous_thermal_output_kw=.0001,location='EXT',recoverable_zone_id=None)
    p['standby'].update(standing_heat_loss_kw=0.,pilot_thermal_input_kw=0.,auxiliary_power_kw=0.)
    for key,power in [('chp100_sup0',.3),('chp100_sup100',.6)]:
        p[key].update(thermal_output_kw=power,electric_output_kw=.5*power,thermal_efficiency=.6,
            electric_efficiency=.3,auxiliary_power_kw=None,overall_net_efficiency=None)
    source=chp.AnnualCHP.model_validate(product)
    national=policy().model_dump(mode='json')
    national.update(zero_output_reference_heat_weights=dict(heating=1.,dhw=1.,humidity=1.),zero_output_reference_heat_basis=basis())
    raw=base.model_dump(mode='json');raw.update(chp={'actual':source.model_dump(mode='json')},chp_national={'actual':national},
        chp_backup={'actual':dict(heating='base_heating_source',humidity='base_heating_source',dhw='base_DHW_source',source_basis=basis())},
        cooling_heat_storage=solar_design())
    selected=ActiveSystems.model_validate(raw);s=System.model_validate(solar(chp=True))
    ctx=dict(system=s,irradiance=[0.,200.]*4380,outdoor=[10.]*8760,source=dict(authored_test_only=True))
    before=(cfg.model_dump_json(),selected.model_dump_json(),s.model_dump_json(),deepcopy(compiled['services']))
    requests=[];cool_calls=0;old_chp=chp.calculate_annual_chp;old_cool=cooling.calculate
    def observe(*args,**kwargs):
        requests.append(deepcopy(kwargs['generator_heat_by_service']))
        return old_chp(*args,**kwargs)
    def count(*args,**kwargs):
        nonlocal cool_calls
        cool_calls+=1;return old_cool(*args,**kwargs)
    monkeypatch.setattr(chp,'calculate_annual_chp',observe);monkeypatch.setattr(cooling,'calculate',count)
    out=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=selected,compiled=compiled,solar_context=ctx)
    book=out['systems'];sources=independent_tank(book);passes=out['recoverable_loss_iterations']
    assert len(requests)==2*passes and cool_calls==8760*passes
    assert all(a==b for a,b in zip(requests[::2],requests[1::2],strict=True))
    final=requests[-1];physical=book['CHP_annual_physical'];fuel=boiler=grid=delivered=primary=chp_heat=0.;zero=limited=0
    for k,(tank,port,row,cp) in enumerate(zip(book['solar_thermal']['hourly'],book['solar_service_handoff']['hourly'],
            book['hourly'],physical['hourly'],strict=True)):
        zone=out['thermal']['hourly'][k]['zones'];unit=out['current_ahu_result']['detailed_device_records']['U1'][k]
        room_need=sum(max(0.,r['power_w']) for r in zone.values())/1000/.8
        assert room_need==pytest.approx(port['heating_before_store_kwh'],abs=1e-8)
        heat=room_need-tank['heating_kwh']+unit['coil_useful_heat_by_service_kwh']['heating']/.9
        humidity=unit['coil_useful_heat_by_service_kwh']['humidity']/.9
        demands=dict(dhw=port['residual_dhw_kwh'],humidity=humidity,heating=heat)
        for use,q in demands.items():assert final[use][k]==pytest.approx(q,abs=1e-8)
        total=sum(demands.values());generated=min(total,.6) if k%5 and total>=.0001 else 0.
        remaining=generated;split={}
        for use,q in demands.items():split[use]=min(q,remaining);remaining-=split[use]
        backup={use:demands[use]-split[use] for use in demands}
        f=generated/.6;b=(backup['heating']+backup['humidity'])/.95+backup['dhw']/.8
        # Existing compressor EER20c, external controls, steam, fans, plus
        # actual tank/collector inputs and the separate reuse pump.
        extraction=sum(unit['coil_cooling_by_service_kwh'].values())/.85
        extraction+=sum(max(0.,-zone[z]['power_w'])/1000./(.85*(.85 if z=='Z2' else 1.)) for z in ('Z1','Z2'))
        compressor=extraction*((max(20.,10. if k%24<8 else 30.)-7.)/(4.*28.))
        grid_load=compressor+.006+unit['steam_electricity_kwh']+95.*800./3600000.
        grid_load+=tank['source_carrier_accounting']['one physical resistance']['carrier_input_kwh']
        grid_load+=tank['pump_kwh']+tank['controller_kwh']+.001
        local=generated*.5
        assert cp['useful_heat_output_kwh']==pytest.approx(generated,abs=1e-8)
        assert cp['fuel_input_source_basis_kwh']==pytest.approx(f,abs=1e-8)
        assert cp['usable_NET_electricity_kwh']==pytest.approx(local,abs=1e-8)
        assert physical['backup_heat_by_service_kwh']['dhw'][k]==pytest.approx(backup['dhw'],abs=1e-8)
        expected=b+f+grid_load+tank['accepted_solar_kwh']+tank['source_carrier_accounting']['recovered']['carrier_input_kwh']
        expected_primary=b+f+2.1*max(0.,grid_load-local)
        assert row['delivered_kwh']==pytest.approx(expected,abs=1e-8)
        assert row['nonrenewable_primary_kwh']==pytest.approx(expected_primary,abs=1e-8)
        fuel+=f;boiler+=b;grid+=max(0.,grid_load-local);chp_heat+=generated
        delivered+=expected;primary+=expected_primary;zero+=not generated;limited+=generated==.6
    assert fuel>0 and chp_heat>0 and limited>0 and zero>0
    assert book['annual_delivered_kwh']==pytest.approx(delivered,abs=1e-6)
    assert book['annual_nonrenewable_primary_kwh']==pytest.approx(primary,abs=1e-6)
    assert book['carriers']['gas']==pytest.approx(fuel+boiler,abs=1e-6)
    assert book['maximum_carrier_use_balance_error_kwh']<1e-8
    assert (cfg.model_dump_json(),selected.model_dump_json(),s.model_dump_json(),compiled['services'])==before
    record_property('native_hours_checked',8760);record_property('minimum_heating_header_c',s.method_a_store.layout.heating_minimum_c)
    record_property('CHP_heat_kwh',chp_heat)
    record_property('CHP_fuel_kwh',fuel);record_property('backup_fuel_kwh',boiler)
    record_property('recovered_heat_kwh',sources['recovered']);record_property('primary_kwh',primary)


@pytest.mark.parametrize('mode',['paired','chp'])
def test_both_reference_roles_keep_their_own_plant_without_actual_solar_handoff(tmp_path,monkeypatch,record_property,mode):
    from test_penb_chp_annual import profile
    from test_penb_chp_national import policy
    cfg,compiled,base,_,_,refs=_context(tmp_path,monkeypatch,references=True)
    if mode=='paired':detailed_emission(cfg,compiled)
    raw=base.model_dump(mode='json');raw['cooling_heat_storage']=solar_design()
    if mode=='paired':raw['emission_air_boundary']=selection()
    else:
        national=policy().model_dump(mode='json')
        raw.update(chp={'actual':profile(compiled['actual'],compiled['services'],net=True).model_dump(mode='json')},
            chp_national={'actual':national},chp_backup={'actual':dict(heating='base_heating_source',humidity='base_heating_source',dhw='base_DHW_source',source_basis=basis())})
    active=ActiveSystems.model_validate(raw)
    # The actual plant is fully typed; neither its tank design nor its
    # header/controller becomes a source or efficiency in a reference.
    s=System.model_validate(solar(paired=mode=='paired',chp=mode=='chp'))
    for role,ref in refs.items():
        result=coupled_systems(ref['case'],compiled['services'],cfg,active_systems=active,compiled=compiled,
            is_reference=True,reference_purpose=role)
        book=result['systems'];ahu=result['current_ahu_result']
        assert len(book['hourly'])==8760
        assert ahu['all_requested_states_met']
        assert not {'solar_service_handoff','cooling_heat_storage','solar_thermal','CHP_annual_physical'} & book.keys()
        assert book['carriers'].get('waste_heat_onsite',0.)==0.
        expected_gas=0.
        for k,r in enumerate(result['thermal']['hourly']):
            # Reference room emission/distribution and installed wet AHU
            # heating distribution are separate, existing inputs.
            useful=sum(max(0.,z['power_w']) for z in r['zones'].values())/1000
            u=ahu['detailed_device_records'][('U-class' if role=='classification' else 'U-req')][k]
            expected_gas+=(useful/(.9*.88)+sum(u['coil_useful_heat_by_service_kwh'].values())/.9)/.92
            # Native reference tank loss is prescribed on the common
            # ordinary TV input (here zero volume and no pipes).
            draw=sum(compiled['services']['zones'][z]['dhw_l'][k] for z in cfg.zones)
            expected_gas+=draw*4.18*45./3600/.88
        assert book['carriers']['gas']==pytest.approx(expected_gas,abs=1e-6)
        assert book['maximum_carrier_use_balance_error_kwh']<1e-8
    record_property('native_hours_checked',2*8760)
