"""Owned heating/source and solar/storage cuts; no vendor-result calibration."""
from copy import deepcopy
import math
import numpy as np
import pytest
from backend import penb_cooling_heat_allocation as allocation,penb_cooling_heat_store as recovery
from backend import penb_solar_shared_store as solar
from test_penb_cooling_heat_allocation import design,recipient
from test_penb_cooling_heat_store import design as store_design
from test_penb_solar_shared_store import system
from test_penb_stratified_store15316 import heater,basis
from test_penb_shared_cooling_heat_reuse import _source_rows


def selected_dispatch(recipients):
    return design('DHW_first_equal_useful_coverage',recipients=recipients,
        allocation_basis=basis())


@pytest.mark.parametrize('supply,expected',[(0.,(0.,0.,0.)),(6.,(1.,2.,0.)),(12.,(2.,4.,0.)),(15.,(2.,4.,3.))])
def test_unequal_losses_equal_useful_coverage_is_one_source_budget(supply,expected):
    # 2/.5+4/.5 would be12; here 2/.25+4/1=12 too, with different losses.
    rec=[recipient('dhw','a',.25),recipient('dhw','b',1.)]
    r=allocation.interval(selected_dispatch(rec),hour=0,rejected_kwh=supply,
        needs_by_recipient={'dhw:a':2.,'dhw:b':4.})
    assert (r['recipients']['dhw:a']['useful_heat_kwh'],r['recipients']['dhw:b']['useful_heat_kwh'],
        r['unused_rejected_heat_kwh'])==pytest.approx(expected)
    assert abs(r['physical_heat_balance_residual_kwh'])<1e-12
    reverse=selected_dispatch(rec[::-1])
    assert allocation.interval(reverse,hour=0,rejected_kwh=supply,
        needs_by_recipient={'dhw:a':2.,'dhw:b':4.})==r


def test_unequal_zero_eta_and_zero_needs_do_not_absorb_lower_priority_budget():
    rec=[recipient('dhw','zero',0.),recipient('dhw','empty',.8),recipient('heating','h',.5)]
    r=allocation.interval(selected_dispatch(rec),hour=0,rejected_kwh=4.,
        needs_by_recipient={'dhw:zero':9.,'dhw:empty':0.,'heating:h':3.})
    assert r['useful_heat_by_service_kwh']==dict(dhw=0.,heating=2.)
    assert r['recipients']['dhw:zero']['remaining_need_kwh']==9.
    assert r['transfer_loss_kwh']==2.
    raw=selected_dispatch(rec);raw.pop('allocation_basis')
    with pytest.raises(ValueError,match='doloženou'):allocation.Design.model_validate(raw)


def solar_input():
    s=system(8760).model_dump(mode='json');s['layout']='integrated_solar_declared_sources_DHW_MethodA';p=s['method_a_store']
    p['layout']['store']['physical_store_id']='one tank'
    waste=heater('recovered',1,2.,False,True)
    waste.update(on_c=60.,off_c=60.)
    p['layout']['heaters_in_priority_order'].insert(0,waste)
    p['heater_conversion']='declared_fixed_output_carrier_conversion'
    p['source_conversions']={sid:dict(source_basis=basis(),input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby',
        carrier=carrier,efficiency_to_store_ports=1.,external_active_auxiliary_w=0.)
        for sid,carrier in [('recovered','waste_heat_onsite'),('one physical resistance','electricity')]}
    p['available_fractions_hourly']['recovered']=[1.]*8760
    return s


def solar_design(**updates):
    d=store_design(method=recovery.SOLAR_METHOD,available_fraction=.4,available_supply_temperature_c=80.,
        solar_charging_priority=dict(source_basis=basis(),sequence='accepted_collector_then_declared_heaters',
            heater_ids_in_priority_order=['recovered','one physical resistance']))
    d.update(updates)
    return d


def test_solar_receiver_one_tank_preserves_original_and_owns_exact_budget():
    original=solar_input();before=deepcopy(original);ports=_source_rows()
    bound,ctx=recovery.prepare_solar(solar_design(),ports,original)
    assert original==before
    # 1.25 condenser*.4*.8=.4kWh to receiver; source stays single.
    assert ctx['available_to_store_kwh']==pytest.approx([.4]*8760)
    assert bound.method_a_store.available_fractions_hourly['recovered']==pytest.approx([.2]*8760)
    assert bound.method_a_store.available_fractions_hourly['one physical resistance']==[1.]*8760
    from backend.penb_solar_thermal_hourly import System
    assert bound.method_a_store.layout==System.model_validate(original).method_a_store.layout
    wrong=solar_design();wrong['solar_charging_priority']['heater_ids_in_priority_order'].reverse()
    with pytest.raises(ValueError,match='Priorita'):recovery.prepare_solar(wrong,ports,original)


def test_solar_collector_recovery_backup_use_one_stock_and_temperature_boundary():
    bound,ctx=recovery.prepare_solar(solar_design(),_source_rows(),solar_input())
    # A two-hour receiver exercises actual collector+MethodA, not a mocked port.
    short=bound.model_dump(mode='json');p=short['method_a_store']
    for key in p['available_fractions_hourly']:p['available_fractions_hourly'][key]=p['available_fractions_hourly'][key][:2]
    p['source_temperature_supplies']['recovered']['available_c']=[80.,80.]
    result=solar.calculate(short,[2.,2.],[200.,0.],[10.,10.],[10.,10.])
    a=result['annual']
    assert a['accepted_solar_kwh']>0.
    assert math.fsum(r['source_carrier_accounting']['recovered']['carrier_input_kwh'] for r in result['hourly'])>0.
    assert a['accepted_solar_kwh']+a['source_heat_kwh']==pytest.approx(
        a['dhw_kwh']+a['store_loss_kwh']+a['storage_change_kwh'],abs=1e-8)
    assert result['maximum_hourly_balance_error_kwh']<1e-8
    p['source_temperature_supplies']['recovered']['available_c']=[10.,10.]
    with pytest.raises(ValueError,match='teplota zdroje'):solar.calculate(short,[2.,2.],[0.,0.],[10.,10.],[10.,10.])


def detailed_emission(cfg,compiled):
    from test_penb_emission_main import configuration
    for zone in compiled['actual'].zones:
        if cfg.heating_emissions_by_zone is None:cfg.heating_emissions_by_zone={}
        item=configuration().heating_emission.model_copy(deep=True)
        item.zone_id=zone.id;item.nominal_useful_output_kw=zone.heating_capacity_w/1000
        item.convective_fraction=zone.heating_convective_fraction
        item.equivalent_temperature_control=zone.temperature_control
        item.corrections.stratification_k=.5;item.corrections.embedded_k=.2
        item.corrections.control_accuracy_k=0.;item.corrections.hydraulic_imbalance_k=0.;item.corrections.room_automation_k=0.
        cfg.zones[zone.id].heating_convective_fraction=zone.heating_convective_fraction
        cfg.heating_emissions_by_zone[zone.id]=item


def warm_receiver(cfg,compiled,base,zid='Z3'):
    from backend import epb_building
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_composition import physical_sha
    from backend.penb_active_ahu_models import digest
    raw=compiled['actual'].model_dump(mode='json')
    for z in raw['zones']:
        if z['id']==zid:
            for h in z['hours']:
                h.update(heating_enabled=True,heating_setpoint_c=20. if h['hour_ending']<=8 else (36. if zid=='Z1' else 32.),
                    cooling_setpoint_c=40.,cooling_enabled=False)
    compiled['actual']=epb_building.Building.model_validate(raw)
    raw=base.model_dump(mode='json')
    raw['ahu']['actual'].update(physical_input_sha256=physical_sha(compiled['actual']),services_sha256=digest(compiled['services']))
    return ActiveSystems.model_validate(raw)


def test_native_year_common_detailed_emitter_header_uses_residual_boiler_once(tmp_path,monkeypatch,record_property):
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_coupling import coupled_systems
    from test_penb_shared_cooling_heat_reuse import _context
    from test_penb_vzt_emission_air import selection
    cfg,compiled,base,_,_,_=_context(tmp_path,monkeypatch)
    base=warm_receiver(cfg,compiled,base);detailed_emission(cfg,compiled)
    raw=base.model_dump(mode='json');raw['emission_air_boundary']=selection()
    base=ActiveSystems.model_validate(raw)
    before=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=base,compiled=compiled)
    raw['cooling_heat_allocation']=design()
    raw['cooling_heat_allocation']['recipients'][1]['heating_boundary']='common_emission_distribution_header'
    selected=ActiveSystems.model_validate(raw)
    out=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=selected,compiled=compiled)
    assert out['thermal']==before['thermal']
    assert out['heating_emission_pair']==before['heating_emission_pair']
    assert out['current_ahu_result']==before['current_ahu_result']
    gas_saved=0.;total=0.;wet=0
    for k,(now,prior) in enumerate(zip(out['systems']['hourly'],before['systems']['hourly'])):
        pair=before['heating_emission_pair']['emission']['by_zone']['Z3']['hourly'][k]
        header=pair['required_emission_input_kwh']/.8
        credit=now['cooling_heat_allocation']['recipients']['heating:Z3']
        assert credit['original_need_kwh']==pytest.approx(header,abs=1e-10)
        used=credit['useful_heat_kwh'];water=now['cooling_heat_allocation']['useful_heat_by_service_kwh']['dhw']
        expected=used/.95+water/.8
        assert prior['heating_kwh']-now['heating_kwh']==pytest.approx(used/.95-used,abs=1e-8)
        assert now['cooling_kwh']==prior['cooling_kwh']
        assert now['humidity_kwh']==pytest.approx(prior['humidity_kwh'],abs=1e-10)
        gas_saved+=expected;total+=used;wet+=used>0
    assert total>0 and wet>100
    assert before['systems']['carriers']['gas']-out['systems']['carriers']['gas']==pytest.approx(gas_saved,abs=1e-6)
    assert out['systems']['cooling_heat_allocation']['common_emission_header']['paired_emission_and_common_losses_unchanged']
    assert out['systems']['maximum_carrier_use_balance_error_kwh']<1e-8
    record_property('native_hours_checked',8760);record_property('common_header_heat_kwh',total)
    record_property('gas_saved_kwh',gas_saved)


def test_native_year_solar_cooling_humidity_one_store_to_module6_and_references(tmp_path,monkeypatch,record_property):
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_coupling import coupled_systems
    from backend.penb_solar_thermal_hourly import System
    from test_penb_shared_cooling_heat_reuse import _context
    cfg,compiled,base,_,_,refs=_context(tmp_path,monkeypatch,references=True)
    s=System.model_validate(solar_input())
    ctx=dict(system=s,irradiance=[0.,200.]*4380,outdoor=[10.]*8760,source=dict(authored_fixture=True))
    raw=base.model_dump(mode='json');raw['cooling_heat_storage']=solar_design()
    selected=ActiveSystems.model_validate(raw)
    before=(s.model_dump_json(),selected.model_dump_json(),cfg.model_dump_json())
    out=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=selected,compiled=compiled,solar_context=ctx)
    book=out['systems'];tank=book['solar_thermal'];reuse=book['cooling_heat_storage']
    assert out['current_ahu_result']['all_requested_states_met']
    total=backup=solar_heat=0.
    for k,(hour,received) in enumerate(zip(tank['hourly'],reuse['hourly'])):
        q=hour['source_carrier_accounting']['recovered']['carrier_input_kwh']
        assert q==pytest.approx(received['committed_receiver_heat_kwh'],abs=1e-9)
        assert q<=received['available_to_store_kwh']+1e-8
        assert received['required_supply_c']<=80.+1e-8
        assert hour['accepted_solar_kwh']+hour['source_heat_kwh']==pytest.approx(
            hour['dhw_kwh']+hour['store_loss_kwh']+hour['storage_change_kwh'],abs=1e-8)
        assert abs(received['physical_heat_balance_residual_kwh'])<1e-8
        total+=q;backup+=hour['source_carrier_accounting']['one physical resistance']['carrier_input_kwh']
        solar_heat+=hour['accepted_solar_kwh']
    assert min(total,backup,solar_heat)>0
    assert book['carrier_end_uses_kwh']['waste_heat_onsite']['dhw']==pytest.approx(total,abs=1e-6)
    assert book['maximum_carrier_use_balance_error_kwh']<1e-8
    assert (s.model_dump_json(),selected.model_dump_json(),cfg.model_dump_json())==before
    for role,reference in refs.items():
        r=coupled_systems(reference['case'],compiled['services'],cfg,active_systems=selected,compiled=compiled,
            is_reference=True,reference_purpose=role)
        assert 'cooling_heat_storage' not in r['systems']
        assert 'solar_thermal' not in r['systems']
        assert 'waste_heat_onsite' not in r['systems']['carriers']
        assert len(r['systems']['hourly'])==8760
    record_property('native_hours_checked',3*8760);record_property('recovered_store_heat_kwh',total)
    record_property('solar_heat_kwh',solar_heat);record_property('backup_electricity_kwh',backup)


def test_native_year_reuse_before_local_source_converts_only_residual_need(tmp_path,monkeypatch,record_property):
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_coupling import coupled_systems
    from backend.penb_active_ahu_models import digest
    from backend.penb_future_fitout import FutureFitout
    from test_penb_shared_cooling_heat_reuse import _context
    from test_penb_future_fitout import scope
    cfg,compiled,base,_,_,_=_context(tmp_path,monkeypatch)
    aux=dict(source_basis=basis(),pump_rated_power_w=0.,pump_control_factor=1.,regulation_power_w=0.,
        other_power_w=0.,operating_fraction=1.,operation='when_service_demand')
    stove=dict(id='local-solid',source_basis=basis(),category='manual_no_storage',carrier='wood',
        nominal_room_output_kw=.5,available_fraction=1.,requested_fraction=.1,seasonal_efficiency_lhv=.8,auxiliary=aux)
    future=scope(basis(),heating=dict(status='distribution_only',shared_ahu_heating_basis=basis(),
        heating_design=dict(carrier='gas',auxiliary=aux,distribution_boundary='inside',indoor_distribution_recovery_fraction=0.),
        local_supplemental_heating=[stove]))
    future['intended_profile_id']=cfg.zones['Z1'].profile_id
    cfg.zones['Z1'].future_fitout=FutureFitout.model_validate(future)
    cfg.zones['Z1'].residential=True
    meta=compiled['services']['zones']['Z1'];meta['future_fitout']=cfg.zones['Z1'].future_fitout.model_dump(mode='json');meta['residential']=True
    base=warm_receiver(cfg,compiled,base,zid='Z1')
    raw=base.model_dump(mode='json');raw['ahu']['actual']['services_sha256']=digest(compiled['services'])
    raw['cooling_heat_allocation']=design(before_local_supplemental_basis=basis())
    raw['cooling_heat_allocation']['recipients'][1]['target_id']='Z1'
    active=ActiveSystems.model_validate(raw)
    out=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    local=0.;left=0.;used=0.
    for k,row in enumerate(out['systems']['hourly']):
        h=max(0.,out['thermal']['hourly'][k]['zones']['Z1']['power_w'])/1000
        credit=row['cooling_heat_allocation']['recipients']['heating:Z1']['useful_heat_kwh']
        local+=min((h-credit)*.1,.5);left+=h-credit;used+=credit
    component=out['systems']['fitout_local_supplemental_heating']['Z1']['local-solid']
    assert used>0 and local>0
    assert component['zone_terminal_need_kwh']==pytest.approx(left,abs=1e-6)
    assert component['useful_need_kwh']==pytest.approx(local,abs=1e-6)
    assert out['systems']['carriers']['wood']==pytest.approx(local/.8,abs=1e-6)
    assert out['systems']['maximum_carrier_use_balance_error_kwh']<1e-8
    record_property('native_hours_checked',8760);record_property('residual_room_heat_kwh',left)
    record_property('local_output_kwh',local);record_property('reused_heat_kwh',used)


@pytest.mark.parametrize('fault',['store_alias','heater_alias','wrong_carrier','free_initial_stock','missing_priority'])
def test_solar_heat_cannot_attach_to_unowned_or_free_stock(fault):
    raw=solar_input();d=solar_design()
    if fault=='store_alias':d['physical_store_id']='other tank'
    elif fault=='heater_alias':d['heater_id']='other source'
    elif fault=='wrong_carrier':raw['method_a_store']['source_conversions']['recovered']['carrier']='electricity'
    elif fault=='free_initial_stock':raw['method_a_store']['initialization']=dict(source_basis=basis(),heater_id_by_layer={i:'recovered' for i in range(1,5)})
    else:d.pop('solar_charging_priority')
    with pytest.raises(ValueError):recovery.prepare_solar(d,_source_rows(),raw)


def test_common_header_cannot_be_labeled_as_a_hot_water_tap():
    r=recipient('dhw','a',.8);r['heating_boundary']='common_emission_distribution_header'
    with pytest.raises(ValueError,match='rozdělovač'):allocation.Recipient.model_validate(r)
