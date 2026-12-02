"""Independent one-budget and full-year H/DHW residual-source witnesses."""
from copy import deepcopy

import pytest

from backend import epb_building, penb_cooling_heat_allocation as allocation
from backend import penb_cooling_generation as generation, penb_reference_hvac
from backend.penb_active_composition import physical_sha
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems, validate_sidecar
from backend.penb_assessment_calc import classification
from backend.penb_future_fitout import FutureFitout
from test_penb_shared_cooling_heat_reuse import _context, _source_rows
from test_penb_cooling_heat_reuse import design as old_design
from test_penb_pipeline_technologies import basis
from test_penb_future_fitout import scope


def recipient(service, ident, eta, fraction=None):
    out=dict(service=service,target_id=ident,utilization_efficiency=eta,source_basis=basis('recipient heat interface'))
    if fraction is not None:out['available_fraction']=fraction
    return out


def design(dispatch='fixed_fractions', **updates):
    rec=[recipient('dhw','building_DHW_header',.8,.6),recipient('heating','Z3',.7,.4)]
    if dispatch!='fixed_fractions':
        for r in rec:r.pop('available_fraction')
    raw=dict(method=allocation.METHOD,source_system_id='U1',source_basis=basis('reuse fixed shares or DHW-first'),
        applicability_basis=basis('documented heat exchanger operating temperature'),dispatch=dispatch,recipients=rec,
        boundary='same_hour_no_reuse_storage_or_compressor_operating_point_change',
        transfer_losses_boundary='outside_conditioned_zones',
        auxiliary_boundary='declared_service_electricity_excludes_compressor_and_existing_controls',
        auxiliary_basis=basis('separate reuse pumps by service'),auxiliary_electricity_kwh={})
    raw.update(updates)
    return raw


@pytest.mark.parametrize('need_d,need_h,expected',[
    (9.,9.,(4.8,2.8,0.)),(1.6,.7,(1.6,.7,7.)),
    (0.,9.,(0.,2.8,6.)),(9.,0.,(4.8,0.,4.)),(0.,0.,(0.,0.,10.)),
])
def test_fixed_shares_never_reassign_unused_fraction(need_d,need_h,expected):
    out=allocation.interval(design(),hour=0,rejected_kwh=10.,
        needs_by_recipient={'dhw:building_DHW_header':need_d,'heating:Z3':need_h})
    assert tuple([out['useful_heat_by_service_kwh'][s] for s in ('dhw','heating')]+[out['unused_rejected_heat_kwh']])==pytest.approx(expected)
    assert abs(out['physical_heat_balance_residual_kwh'])<1e-12


@pytest.mark.parametrize('need_d,need_h,expected',[
    (9.,9.,(8.,0.,0.)),(1.6,9.,(1.6,5.6,0.)),(1.6,.7,(1.6,.7,7.)),
    (0.,9.,(0.,7.,0.)),(0.,0.,(0.,0.,10.)),
])
def test_DHW_first_passes_only_unwithdrawn_source_heat_to_heating(need_d,need_h,expected):
    out=allocation.interval(design('DHW_first_need_proportional'),hour=0,rejected_kwh=10.,
        needs_by_recipient={'dhw:building_DHW_header':need_d,'heating:Z3':need_h})
    assert tuple([out['useful_heat_by_service_kwh'][s] for s in ('dhw','heating')]+[out['unused_rejected_heat_kwh']])==pytest.approx(expected)
    assert abs(out['physical_heat_balance_residual_kwh'])<1e-12


def test_multiple_recipients_split_by_own_needs_not_list_order():
    rec=[recipient('heating','H2',.5),recipient('dhw','W1',.8),
        recipient('heating','H1',.5),recipient('dhw','W2',.8)]
    raw=design('DHW_first_need_proportional',recipients=rec)
    needs={'dhw:W1':.8,'dhw:W2':2.4,'heating:H1':1.,'heating:H2':3.}
    out=allocation.interval(raw,hour=0,rejected_kwh=10.,needs_by_recipient=needs)
    assert {k:v['useful_heat_kwh'] for k,v in out['recipients'].items()}==pytest.approx(
        {'dhw:W1':.8,'dhw:W2':2.4,'heating:H1':.75,'heating:H2':2.25})
    raw['recipients'].reverse()
    reverse=allocation.interval(raw,hour=0,rejected_kwh=10.,needs_by_recipient=needs)
    assert reverse==out


def test_zero_efficiency_does_not_destroy_heat_needed_by_next_service():
    raw=design('DHW_first_need_proportional');raw['recipients'][0]['utilization_efficiency']=0.
    r=allocation.interval(raw,hour=0,rejected_kwh=10.,
        needs_by_recipient={'dhw:building_DHW_header':10.,'heating:Z3':10.})
    assert r['useful_heat_by_service_kwh']==dict(dhw=0.,heating=7.)
    assert r['recipients']['dhw:building_DHW_header']['withdrawn_from_condenser_kwh']==0.


@pytest.mark.parametrize('dispatch',['fixed_fractions','DHW_first_need_proportional'])
def test_zero_production_keeps_all_demands_without_fictitious_stock(dispatch):
    raw=design(dispatch)
    needs={'dhw:building_DHW_header':5.,'heating:Z3':8.}
    first=allocation.interval(raw,hour=0,rejected_kwh=100.,needs_by_recipient=needs)
    assert sum(first['useful_heat_by_service_kwh'].values())>0.
    following=allocation.interval(raw,hour=1,rejected_kwh=0.,needs_by_recipient=needs)
    assert following['useful_heat_by_service_kwh']==dict(dhw=0.,heating=0.)
    assert {k:r['remaining_need_kwh'] for k,r in following['recipients'].items()}==needs
    assert following['unused_rejected_heat_kwh']==following['transfer_loss_kwh']==0.


@pytest.mark.parametrize('fault',['overshare','hourly_overshare','duplicate','missing_share','optimized_share','unequal_optimized_eta','wrong_aux'])
def test_ambiguous_or_overallocated_design_is_not_a_credit(fault):
    raw=design()
    if fault=='overshare':raw['recipients'][0]['available_fraction']=.61
    elif fault=='hourly_overshare':raw['recipients'][1]['available_fraction']=[.4]*8759+[.41]
    elif fault=='duplicate':raw['recipients'].append(deepcopy(raw['recipients'][0]))
    elif fault=='missing_share':raw['recipients'][0].pop('available_fraction')
    elif fault=='optimized_share':raw['dispatch']='DHW_first_need_proportional'
    elif fault=='unequal_optimized_eta':
        raw=design('DHW_first_need_proportional');raw['recipients'].append(recipient('heating','H2',.6))
    elif fault=='wrong_aux':raw['recipients']=raw['recipients'][:1];raw['auxiliary_electricity_kwh']={'heating':[0.]*8760}
    with pytest.raises(ValueError):allocation.Design.model_validate(raw)


@pytest.mark.parametrize('value',[True,-1.,float('nan'),float('inf')])
def test_invalid_heat_or_need_is_never_coerced_to_a_credit(value):
    for heat,need in [(value,1.),(1.,value)]:
        with pytest.raises(ValueError):allocation.interval(design(),hour=0,rejected_kwh=heat,
            needs_by_recipient={'dhw:building_DHW_header':need,'heating:Z3':0.})


def test_named_source_owner_and_mutual_exclusion(tmp_path,monkeypatch):
    _,_,base,_,_,_=_context(tmp_path,monkeypatch)
    validate_sidecar('ventilation',{'cooling_heat_allocation':design()})
    with pytest.raises(ValueError):validate_sidecar('heating',{'cooling_heat_allocation':design()})
    raw=base.model_dump(mode='json');raw['cooling_heat_allocation']=design()
    selected=ActiveSystems.model_validate(raw)
    assert selected.cooling_heat_allocation.source_system_id=='U1'
    assert 'cooling_heat_allocation' not in base.model_dump(mode='json')
    raw['cooling_heat_reuse']=old_design(source_system_id='U1')
    with pytest.raises(ValueError,match='dva nezávislé'):ActiveSystems.model_validate(raw)
    raw.pop('cooling_heat_reuse');raw['cooling_heat_allocation']['source_system_id']='other'
    with pytest.raises(ValueError,match='vlastní hodnocenou'):ActiveSystems.model_validate(raw)


def test_annual_rejection_port_preserves_group_and_hour_and_never_carries_stock():
    raw=design('DHW_first_need_proportional')
    ports=_source_rows(group=True)
    needs={'dhw:building_DHW_header':[1.]*8760,'heating:Z3':[9.]*8760}
    before=deepcopy(ports)
    r=allocation.active_year(raw,ports,needs)
    assert r['maximum_heat_balance_error_kwh']<1e-12
    assert r['source_generation_calculated_again'] is False
    assert r['no_heat_carried_to_following_hour'] is True
    assert ports==before


@pytest.mark.parametrize('dispatch',['fixed_fractions','DHW_first_need_proportional'])
def test_annual_shared_chiller_to_room_and_DHW_before_backup_module6(tmp_path,monkeypatch,record_property,dispatch,future_heat=False):
    cfg,compiled,base,_,needs,_=_context(tmp_path,monkeypatch)
    native=compiled['actual'].model_dump(mode='json')
    heat_zone='Z1' if future_heat else 'Z3'
    # A warm-use room requires heating while the other two rooms cool.
    for z in native['zones']:
        if z['id']==heat_zone:
            for h in z['hours']:
                h.update(heating_enabled=True,heating_setpoint_c=20. if h['hour_ending']<=8 else (36. if future_heat else 32.),
                    cooling_setpoint_c=40.,cooling_enabled=False)
    compiled['actual']=epb_building.Building.model_validate(native)
    if future_heat:
        proof=basis('future residual heat source connected to common AHU boiler')
        aux=dict(source_basis=proof,pump_rated_power_w=0.,pump_control_factor=1.,regulation_power_w=0.,
            other_power_w=0.,operating_fraction=1.,operation='when_service_demand')
        heat_scope=scope(proof,heating=dict(status='distribution_only',
            shared_ahu_heating_basis=proof,heating_design=dict(carrier='gas',auxiliary=aux,
                distribution_boundary='inside',indoor_distribution_recovery_fraction=0.)))
        previous_scope=cfg.zones[heat_zone].future_fitout.model_dump(mode='json')
        previous_scope['services']['heating']=heat_scope['services']['heating']
        future=FutureFitout.model_validate(previous_scope)
        cfg.zones[heat_zone].future_fitout=future
        compiled['services']['zones'][heat_zone]['future_fitout']=future.model_dump(mode='json')
    raw=base.model_dump(mode='json');raw['ahu']['actual']['physical_input_sha256']=physical_sha(compiled['actual'])
    from backend.penb_active_ahu_models import digest
    raw['ahu']['actual']['services_sha256']=digest(compiled['services'])
    base=ActiveSystems.model_validate(raw)
    baseline=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=base,compiled=compiled)
    raw['cooling_heat_allocation']=design(dispatch,auxiliary_electricity_kwh={
        'heating':[.001 if k%24>=8 else 0. for k in range(8760)],
        'dhw':[.002 if k%24>=8 else 0. for k in range(8760)]})
    raw['cooling_heat_allocation']['recipients'][1]['target_id']=heat_zone
    selected=ActiveSystems.model_validate(raw)
    calls=0;original=generation.calculate
    def counted(*args,**kwargs):
        nonlocal calls
        calls+=1
        return original(*args,**kwargs)
    monkeypatch.setattr(generation,'calculate',counted)
    before=(selected.model_dump_json(),cfg.model_dump_json(),deepcopy(compiled['services']))
    result=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=selected,compiled=compiled)
    book=result['systems']
    assert calls==8760*result['recoverable_loss_iterations']
    assert result['thermal']==baseline['thermal']
    assert result['current_ahu_result']==baseline['current_ahu_result']
    assert result['current_ahu_result']['all_requested_states_met']
    totals=dict(heating=0.,dhw=0.,aux_H=0.,aux_W=0.,primary=0.,delivered=0.)
    simultaneous=0
    for k,row in enumerate(book['hourly']):
        room=baseline['thermal']['hourly'][k]['zones']
        u=baseline['current_ahu_result']['detailed_device_records']['U1'][k]
        coil=sum(u['coil_cooling_by_service_kwh'].values())/.85
        terminals=max(0.,-room['Z1']['power_w'])/1000./.85+max(0.,-room['Z2']['power_w'])/1000./(.85*.85)
        extraction=coil+terminals
        outdoor=10. if k%24<8 else 30.
        rejected=extraction*(1.+(max(20.,outdoor)-7.)/(4.*(35.-7.)))
        H=max(0.,room[heat_zone]['power_w'])/1000.
        if dispatch=='fixed_fractions':
            Wused=min(needs[k],rejected*.6*.8)
            Hused=min(H,rejected*.4*.7)
        else:
            Wused=min(needs[k],rejected*.8)
            Hused=min(H,(rejected-Wused/.8)*.7)
        auxH=.001 if k%24>=8 else 0.;auxW=2*auxH
        heat_conversion=(.88*.9*.95) if future_heat else (.8*.95)
        gasHsaved=Hused/heat_conversion;gasWsaved=Wused/.8
        receipt=row['cooling_heat_allocation']
        assert receipt['rejected_heat_kwh']==pytest.approx(rejected,abs=1e-8)
        assert receipt['useful_heat_by_service_kwh']==pytest.approx(dict(heating=Hused,dhw=Wused),abs=1e-8)
        assert receipt['recipients']['heating:'+heat_zone]['remaining_need_kwh']==pytest.approx(H-Hused,abs=1e-8)
        assert abs(receipt['physical_heat_balance_residual_kwh'])<1e-9
        prior=baseline['systems']['hourly'][k]
        assert row['heating_kwh']==pytest.approx(prior['heating_kwh']-gasHsaved+Hused+auxH,abs=1e-8)
        assert row['dhw_kwh']==pytest.approx(prior['dhw_kwh']-gasWsaved+Wused+auxW,abs=1e-8)
        assert row['cooling_kwh']==prior['cooling_kwh']
        assert row['humidity_kwh']==pytest.approx(prior['humidity_kwh'],abs=1e-10)
        primary=prior['nonrenewable_primary_kwh']-gasHsaved-gasWsaved+2.1*(auxH+auxW)
        delivered=prior['delivered_kwh']-gasHsaved-gasWsaved+Hused+Wused+auxH+auxW
        assert row['nonrenewable_primary_kwh']==pytest.approx(primary,abs=1e-8)
        assert row['delivered_kwh']==pytest.approx(delivered,abs=1e-8)
        for key,value in dict(heating=Hused,dhw=Wused,aux_H=auxH,aux_W=auxW,primary=primary,delivered=delivered).items():totals[key]+=value
        simultaneous+=int(Hused>0. and Wused>0.)
    assert simultaneous>0 and totals['heating']>0. and totals['dhw']>0.
    ledger=book['carrier_end_uses_kwh'];old=baseline['systems']['carrier_end_uses_kwh']
    assert ledger['gas']['heating']==pytest.approx(old['gas']['heating']-totals['heating']/heat_conversion)
    assert ledger['gas']['humidity']==pytest.approx(old['gas']['humidity'],abs=1e-8)
    assert ledger['gas']['dhw']==pytest.approx(old['gas']['dhw']-totals['dhw']/.8)
    for service in ('heating','dhw'):
        assert ledger['waste_heat_onsite'][service]==pytest.approx(totals[service])
        assert book['primary_carrier_end_uses_kwh']['waste_heat_onsite'][service]==0.
    assert book['annual_delivered_kwh']==pytest.approx(totals['delivered'])
    assert book['annual_nonrenewable_primary_kwh']==pytest.approx(totals['primary'])
    assert sum(m['delivered_kwh'] for m in book['monthly'])==pytest.approx(totals['delivered'])
    assert book['zones'][heat_zone]['reused_cooling_heat_kwh']==pytest.approx(totals['heating'])
    if future_heat:
        terminal=book['fitout_shared_ahu_heating_plant']['terminals_by_zone'][heat_zone]
        native_need=sum(max(0.,h['zones'][heat_zone]['power_w'])/1000. for h in result['thermal']['hourly'])
        assert terminal['useful_need_kwh']==pytest.approx(native_need-totals['heating'])
        assert terminal['generator_output_need_kwh']==pytest.approx((native_need-totals['heating'])/(.88*.9))
    assert (selected.model_dump_json(),cfg.model_dump_json(),compiled['services'])==before
    indicators=classification(book,dict(annual_delivered_kwh=10000.,end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}),120.,reference_primary=14000.,mean_u_actual=.4,mean_u_reference=.3)
    assert indicators['heating']['actual']==pytest.approx(book['end_uses']['heating']/120.)
    assert indicators['nonrenewable_primary']['actual']==pytest.approx(totals['primary']/120.)
    for k,v in dict(**totals,simultaneous_hours=simultaneous,source_calls=calls,coupling_passes=result['recoverable_loss_iterations']).items():record_property(k,v)


def test_future_shared_heating_consumes_only_the_residual_useful_need(tmp_path,monkeypatch,record_property):
    test_annual_shared_chiller_to_room_and_DHW_before_backup_module6(
        tmp_path,monkeypatch,record_property,'DHW_first_need_proportional',future_heat=True)


@pytest.mark.parametrize('role',['classification','requirement'])
def test_reference_never_inherits_actual_heat_allocation(tmp_path,monkeypatch,role):
    cfg,compiled,base,_,needs,refs=_context(tmp_path,monkeypatch,references=True)
    raw=base.model_dump(mode='json');raw['cooling_heat_allocation']=design('DHW_first_need_proportional')
    selected=ActiveSystems.model_validate(raw)
    prepared=penb_reference_hvac.prepare(compiled,refs,active_systems=selected)[role]
    def forbidden(*args,**kwargs):raise AssertionError('Actual heat allocation must not be copied to reference')
    monkeypatch.setattr(allocation,'active_year',forbidden)
    r=coupled_systems(prepared.case,compiled['services'],cfg,active_systems=selected,compiled=compiled,
        is_reference=True,reference_purpose=role)
    book=r['systems']
    assert 'cooling_heat_allocation' not in book and 'waste_heat_onsite' not in book['carriers']
    for k,row in enumerate(book['hourly']):assert row['dhw_kwh']==pytest.approx(needs[k]/.88,abs=1e-9)
