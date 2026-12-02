"""Multiple independent DHW receivers, one rejection budget and M6 book."""
from copy import deepcopy
import math

import numpy as np
import pytest

from backend import penb_fitout_heat_water as water, penb_cooling_generation as generation
from backend.models import Document, Room
from backend.penb_active_ahu_models import digest
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems
from backend.penb_assessment_calc import classification
from backend.penb_future_fitout import FutureFitout
from penb_examples import candidate
from test_penb_cooling_heat_allocation import design, recipient
from test_penb_future_fitout import scope
from test_penb_pipeline_technologies import basis
from test_penb_shared_cooling_heat_reuse import _context


def future_service(proof, *, carrier, volume, pipe):
    auxiliary=dict(source_basis=proof,pump_rated_power_w=10.,pump_control_factor=1.,
        regulation_power_w=2.,other_power_w=0.,operating_fraction=.5,operation='when_service_demand')
    return dict(status='unspecified',source_basis=proof,dhw_design=dict(carrier=carrier,auxiliary=auxiliary,
        hot_c=55.,cold_c=10.,storage_l=volume,pipe_inside_m=pipe,pipe_outside_m=0.,
        pipe_operation='draw_hours',storage_recovery_fraction=0.,indoor_pipe_recovery_fraction=0.))


def install_future_headers(cfg,services):
    proof=basis('independent future DHW headers')
    for zid,carrier,volume,pipe,pattern in [
            ('Z2','electricity',20.,1.,(0.,.2,.1,.5,3.,.01,0.,.1)),
            ('Z3','gas',40.,2.,(.1,0.,3.,.01,.2,.3,.5,0.))]:
        service=future_service(proof,carrier=carrier,volume=volume,pipe=pipe)
        previous=cfg.zones[zid].future_fitout
        raw=previous.model_dump(mode='json') if previous is not None else scope(proof)
        raw['services']['dhw']=service
        cfg.zones[zid].future_fitout=FutureFitout.model_validate(raw)
        services['zones'][zid]['future_fitout']=cfg.zones[zid].future_fitout.model_dump(mode='json')
        services['zones'][zid]['dhw_l']=[pattern[k%8]*3600./(4.18*45.) for k in range(8760)]


def share_future_storage(cfg,services):
    proof=basis('one documented future DHW storage vessel')
    for zid,fraction in [('Z2',1./3.),('Z3',2./3.)]:
        raw=cfg.zones[zid].future_fitout.model_dump(mode='json')
        raw['services']['dhw']['dhw_design'].update(carrier='gas',storage_l=60.,
            shared_storage=dict(id='tank23',ambient_zone_id='Z3',standing_loss_share=fraction,source_basis=proof))
        cfg.zones[zid].future_fitout=FutureFitout.model_validate(raw)
        services['zones'][zid]['future_fitout']=cfg.zones[zid].future_fitout.model_dump(mode='json')


def header_context():
    doc=Document(id='future-headers',name='Future headers',rooms=[Room(id=zid,name=zid,height=2.5,
        polygon=[(x,0),(x+10,0),(x+10,4),(x,4)]) for zid,x in [('Z1',0),('Z2',12),('Z3',24)]])
    cfg=candidate(doc);cfg.hot_water.enabled=True;cfg.hot_water.storage_l=0.;cfg.hot_water.pipe_length_m=0.
    for use in cfg.zones.values():use.profile_id='Adm1';use.residential=False
    services={'zones':{zid:dict(dhw_l=[0.]*8760) for zid in cfg.zones}}
    install_future_headers(cfg,services)
    return cfg,services


def test_one_shared_vessel_exports_only_one_owned_header():
    cfg,services=header_context();share_future_storage(cfg,services)
    needs=water.future_dhw_header_needs(cfg,services)
    ports=water.future_dhw_header_ports(cfg,services)
    assert set(ports)=={'shared_future_DHW:tank23'}
    port=ports['shared_future_DHW:tank23']
    assert set(port['need_by_zone'])=={'Z2','Z3'}
    assert port['need_kwh']==pytest.approx(needs['Z2']+needs['Z3'],abs=1e-14)
    draws=sum(np.asarray(services['zones'][zid]['dhw_l']) for zid in ('Z2','Z3'))*4.18*45./3600.
    pipes=sum(np.array([1. if v else 0. for v in services['zones'][zid]['dhw_l']])*length*150./24000.
        for zid,length in [('Z2',1.),('Z3',2.)])
    assert port['need_kwh']==pytest.approx(draws+pipes+60.*7./24000.,abs=1e-14)


@pytest.mark.parametrize('larger',[False,True])
def test_read_only_header_port_and_residual_generation_keep_water_and_auxiliary(larger):
    cfg,services=header_context()
    if larger:cfg.zones['Z3'].future_fitout.services['dhw'].dhw_design.storage_l=450.
    rate=5. if larger else 7.
    before=(cfg.model_dump_json(),deepcopy(services))
    needs=water.future_dhw_header_needs(cfg,services)
    assert (cfg.model_dump_json(),services)==before
    for zid in ('Z2','Z3'):
        spec=cfg.zones[zid].future_fitout.services['dhw'].dhw_design
        litres=services['zones'][zid]['dhw_l']
        expected=np.array([v*4.18*45./3600.+spec.storage_l*rate/24000.+(spec.pipe_inside_m*150/24000. if v else 0.) for v in litres])
        assert needs[zid]==pytest.approx(expected,abs=1e-12)
    zeros=lambda:np.zeros((3,8760))
    baseline=water.calculate(cfg,list(cfg.zones),zeros(),zeros(),services,reference=False)
    credits={zid:values.copy() for zid,values in needs.items()}
    served=water.calculate(cfg,list(cfg.zones),zeros(),zeros(),services,reference=False,dhw_header_credits=credits)
    assert served['auxiliary']['dhw']==pytest.approx(baseline['auxiliary']['dhw'],abs=1e-14)
    assert served['auxiliary']['dhw'].min()>0.
    for zid in credits:
        row=served['audit'][zid]['dhw']
        assert row['generator_input_kwh']==0.
        assert row['residual_generator_output_kwh']==0.
        assert row['reused_cooling_heat_kwh']==pytest.approx(needs[zid].sum())
        assert row['useful_need_kwh']==baseline['audit'][zid]['dhw']['useful_need_kwh']
        assert row['tank_loss_kwh']==baseline['audit'][zid]['dhw']['tank_loss_kwh']
    for carrier in served['carriers']['dhw']:assert not np.any(served['carriers']['dhw'][carrier])


@pytest.mark.parametrize('fault',['overdraw','boolean','short','unknown_header','reference'])
def test_invalid_header_credit_cannot_reduce_backup(fault):
    cfg,services=header_context();need=water.future_dhw_header_needs(cfg,services)
    credit={'Z2':need['Z2'].copy()};reference=False
    if fault=='overdraw':credit['Z2']+=1.
    elif fault=='boolean':credit['Z2']=[True]*8760
    elif fault=='short':credit['Z2']=[0.]
    elif fault=='unknown_header':credit={'Z1':[0.]*8760}
    elif fault=='reference':reference=True
    with pytest.raises(ValueError):water.calculate(cfg,list(cfg.zones),np.zeros((3,8760)),np.zeros((3,8760)),
        services,reference=reference,dhw_header_credits=credit)


@pytest.mark.parametrize('dispatch',['fixed_fractions','DHW_first_need_proportional'])
def test_three_DHW_headers_share_one_annual_rejection_without_duplicate_draws(tmp_path,monkeypatch,record_property,dispatch,shared=False):
    cfg,compiled,base,_,ordinary_needs,_=_context(tmp_path,monkeypatch)
    install_future_headers(cfg,compiled['services'])
    if shared:share_future_storage(cfg,compiled['services'])
    raw=base.model_dump(mode='json');raw['ahu']['actual']['services_sha256']=digest(compiled['services'])
    base=ActiveSystems.model_validate(raw)
    baseline=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=base,compiled=compiled)
    targets=(['building_DHW_header','shared_future_DHW:tank23'] if shared
        else ['building_DHW_header','future_DHW:Z2','future_DHW:Z3'])
    shares=[.2,.8] if shared else [.2,.3,.5]
    rec=[recipient('dhw',key,.8,share if dispatch=='fixed_fractions' else None) for key,share in zip(targets,shares,strict=True)]
    raw['cooling_heat_allocation']=design(dispatch,recipients=rec,auxiliary_electricity_kwh={'dhw':[.001]*8760})
    selected=ActiveSystems.model_validate(raw)
    calls=fitout_calls=0;original=generation.calculate;old_fitout=water.calculate
    def count_source(*args,**kwargs):
        nonlocal calls
        calls+=1;return original(*args,**kwargs)
    def count_fitout(*args,**kwargs):
        nonlocal fitout_calls
        fitout_calls+=1;return old_fitout(*args,**kwargs)
    monkeypatch.setattr(generation,'calculate',count_source);monkeypatch.setattr(water,'calculate',count_fitout)
    inputs=(selected.model_dump_json(),cfg.model_dump_json(),deepcopy(compiled['services']))
    result=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=selected,compiled=compiled)
    assert calls==8760*result['recoverable_loss_iterations']
    assert fitout_calls==result['recoverable_loss_iterations']
    assert result['thermal']==baseline['thermal']
    assert result['current_ahu_result']==baseline['current_ahu_result']
    assert result['current_ahu_result']['all_requested_states_met']
    book=result['systems'];total_used=np.zeros(3);gas_saved=electric_saved=primary=delivered=0.
    gross_totals=np.zeros(3);observed=set()
    for k,row in enumerate(book['hourly']):
        rooms=baseline['thermal']['hourly'][k]['zones']
        unit=baseline['current_ahu_result']['detailed_device_records']['U1'][k]
        removed=sum(unit['coil_cooling_by_service_kwh'].values())/.85
        removed+=max(0.,-rooms['Z1']['power_w'])/1000./.85+max(0.,-rooms['Z2']['power_w'])/1000./(.85*.85)
        outdoor=10. if k%24<8 else 30.
        rejected=removed*(1.+(max(20.,outdoor)-7.)/(4.*28.))
        gross=[ordinary_needs[k]]
        for zid,volume,pipe in [('Z2',20.,1.),('Z3',40.,2.)]:
            litres=compiled['services']['zones'][zid]['dhw_l'][k]
            gross.append(litres*4.18*45./3600.+volume*7./24000.+(pipe*150./24000. if litres else 0.))
        header_gross=[gross[0],sum(gross[1:])] if shared else gross
        if dispatch=='fixed_fractions':header_used=[min(need,rejected*f*.8) for need,f in zip(header_gross,shares,strict=True)]
        else:
            useful=min(sum(gross),rejected*.8)
            header_used=[useful*need/sum(gross) for need in header_gross]
        used=([header_used[0],*(header_used[1]*need/sum(gross[1:]) for need in gross[1:])]
            if shared else header_used)
        receipt=row['cooling_heat_allocation']
        assert receipt['rejected_heat_kwh']==pytest.approx(rejected,abs=1e-8)
        for target,need,heat in zip(targets,header_gross,header_used,strict=True):
            actual=receipt['recipients']['dhw:'+target]
            assert actual['original_need_kwh']==pytest.approx(need,abs=1e-10)
            assert actual['useful_heat_kwh']==pytest.approx(heat,abs=1e-8)
            assert actual['remaining_need_kwh']==pytest.approx(need-heat,abs=1e-8)
            if heat>0.:observed.add('demand_limited' if heat==pytest.approx(need) else 'source_limited')
        assert abs(receipt['physical_heat_balance_residual_kwh'])<1e-9
        gas_delta=used[0]/.8+(used[2]+(used[1] if shared else 0.))/.88
        electric_delta=0. if shared else used[1]/.88
        prior=baseline['systems']['hourly'][k]
        expected_delivered=prior['delivered_kwh']-gas_delta-electric_delta+sum(used)+.001
        expected_primary=prior['nonrenewable_primary_kwh']-gas_delta-2.1*electric_delta+2.1*.001
        assert row['dhw_kwh']==pytest.approx(prior['dhw_kwh']-gas_delta-electric_delta+sum(used)+.001,abs=1e-8)
        assert row['delivered_kwh']==pytest.approx(expected_delivered,abs=1e-8)
        assert row['nonrenewable_primary_kwh']==pytest.approx(expected_primary,abs=1e-8)
        for key in ['heating_kwh','cooling_kwh','humidity_kwh','ventilation_kwh']:assert row[key]==prior[key]
        total_used+=used;gross_totals+=gross;gas_saved+=gas_delta;electric_saved+=electric_delta
        primary+=expected_primary;delivered+=expected_delivered
    assert observed=={'demand_limited','source_limited'} and np.all(total_used>0.)
    ledger=book['carrier_end_uses_kwh'];old=baseline['systems']['carrier_end_uses_kwh']
    assert ledger['gas']['dhw']==pytest.approx(old['gas']['dhw']-gas_saved)
    assert ledger['electricity']['dhw']==pytest.approx(old['electricity']['dhw']-electric_saved+8.76)
    assert ledger['waste_heat_onsite']['dhw']==pytest.approx(total_used.sum())
    assert book['annual_delivered_kwh']==pytest.approx(delivered)
    assert book['annual_nonrenewable_primary_kwh']==pytest.approx(primary)
    assert sum(m['delivered_kwh'] for m in book['monthly'])==pytest.approx(delivered)
    for j,zid in enumerate(['Z2','Z3'],1):
        audit=book['fitout_heat_water_by_zone'][zid]['dhw']
        assert audit['generator_output_before_reuse_kwh']==pytest.approx(gross_totals[j])
        assert audit['generator_input_kwh']==pytest.approx((gross_totals[j]-total_used[j])/.88)
        assert audit['auxiliary_electricity_kwh']==baseline['systems']['fitout_heat_water_by_zone'][zid]['dhw']['auxiliary_electricity_kwh']
        assert book['zones'][zid]['reused_cooling_heat_DHW_kwh']==pytest.approx(total_used[j])
    assert (selected.model_dump_json(),cfg.model_dump_json(),compiled['services'])==inputs
    indicators=classification(book,dict(annual_delivered_kwh=10000.,end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}),120.,reference_primary=14000.,mean_u_actual=.4,mean_u_reference=.3)
    assert indicators['dhw']['actual']==pytest.approx(book['end_uses']['dhw']/120.)
    assert indicators['nonrenewable_primary']['actual']==pytest.approx(primary/120.)
    for key,value in dict(common_heat_kwh=total_used[0],future_Z2_heat_kwh=total_used[1],future_Z3_heat_kwh=total_used[2],
            gas_saved_kwh=gas_saved,electricity_saved_kwh=electric_saved,source_calls=calls,fitout_calls=fitout_calls,
            coupling_passes=result['recoverable_loss_iterations'],delivered_kwh=delivered,primary_kwh=primary).items():record_property(key,value)


def test_shared_future_DHW_vessel_is_one_recipient_through_module6(tmp_path,monkeypatch,record_property):
    test_three_DHW_headers_share_one_annual_rejection_without_duplicate_draws(
        tmp_path,monkeypatch,record_property,'DHW_first_need_proportional',shared=True)
