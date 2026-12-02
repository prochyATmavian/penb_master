"""One existing chiller book supplies AHU, room terminals and DHW recovery."""
from copy import deepcopy

import pytest

from backend import penb_cooling_generation as generation
from backend import penb_cooling_heat_reuse as reuse
from backend import penb_reference_hvac
from backend.penb_active_ahu_models import digest
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems,validate_sidecar
from backend.penb_assessment_calc import classification
from backend.penb_assessment_models import Generator,HotWater
from test_penb_cooling_heat_reuse import design
from test_penb_multizone_ahu_cooling_humidity import _case,_references,_with_actual_recirculation


def _source_rows(*, group=False):
    rows=[]
    for k in range(8760):
        row=dict(method=generation.METHOD,context=dict(role='actual',hour_of_year=k+1,system_id='compressor-A'),
            removed_heat_kwh=1.,compressor_electricity_kwh=.25,rejected_heat_kwh=1.25,total_electricity_kwh=.30)
        if group:
            other=deepcopy(row);other['context']['system_id']='compressor-B'
            row=dict(method='declared-priority-two-compressors',removed_heat_kwh=2.,total_electricity_kwh=.6,
                source_records={'A':row,'B':other})
        rows.append(row)
    return {'detailed_device_source_records':{'U1':rows}}


@pytest.mark.parametrize('group',[False,True])
def test_existing_source_book_is_consumed_without_another_generator_call(monkeypatch,group):
    def forbidden(*args,**kwargs):raise AssertionError('Reuse must not run a compressor again')
    monkeypatch.setattr(generation,'calculate',forbidden)
    ports=_source_rows(group=group)
    result=reuse.active_year(design(source_system_id='U1'),ports,[10.]*8760)
    expected=1. if group else .5
    assert result['annual']['useful_DHW_heat_kwh']==pytest.approx(expected*8760.)
    assert result['existing_physical_source_book_sha256']==digest(ports['detailed_device_source_records']['U1'])
    assert result['source_generation_calculated_again'] is False
    assert result['maximum_heat_balance_error_kwh'] < 1e-12


@pytest.mark.parametrize('change',['duplicate','wrong_hour','reference','bad_heat','bad_group'])
def test_foreign_or_duplicated_compressor_ports_cannot_supply_heat(change):
    ports=_source_rows(group=change in ('duplicate','bad_group'))
    row=ports['detailed_device_source_records']['U1'][0]
    if change=='duplicate':row['source_records']['B']['context']['system_id']='compressor-A'
    elif change=='bad_group':row['removed_heat_kwh']=99.
    elif change=='wrong_hour':row['context']['hour_of_year']=2
    elif change=='reference':row['context']['role']='classification'
    elif change=='bad_heat':row['rejected_heat_kwh']=2.
    with pytest.raises(ValueError):reuse.active_year(design(source_system_id='U1'),ports,[10.]*8760)


def test_reuse_evidence_has_one_source_owner():
    payload={'cooling_heat_reuse':design(source_system_id='U1')}
    validate_sidecar('ventilation',payload)
    with pytest.raises(ValueError,match='owner'):
        validate_sidecar('heating',payload)
    invalid=deepcopy(payload);invalid['cooling_heat_reuse'].pop('applicability_basis')
    with pytest.raises(ValueError):validate_sidecar('ventilation',invalid)


def _context(tmp_path,monkeypatch,*,references=False):
    units={'classification':'U-class','requirement':'U-req'} if references else None
    cfg,compiled,active,_=_case(tmp_path,monkeypatch,reference_units=units)
    cfg.hot_water=HotWater(enabled=True,hot_c=55.,cold_c=10.,storage_l=0.,pipe_length_m=0.,
        generator=Generator(kind='boiler',carrier='gas',performance=.8,
            distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.))
    needs=[(0.,.01,3.,.05,1.,1.,1.,1.)[k%8] for k in range(8760)]
    for zid,row in compiled['services']['zones'].items():
        row['dhw_l']=[amount*3600./(4.18*45.) if zid=='Z1' else 0. for amount in needs]
    raw=active.model_dump(mode='json')
    raw['ahu']['actual']['services_sha256']=digest(compiled['services'])
    active=ActiveSystems.model_validate(raw)
    if references:
        refs,active=_references(cfg,compiled,active,units)
    else:
        refs={}
    active=_with_actual_recirculation(compiled,active,plate=True)
    raw=active.model_dump(mode='json')
    raw['cooling_heat_reuse']=design(source_system_id='U1',
        available_fraction=[0. if k%11==0 else .5 for k in range(8760)],
        auxiliary_electricity_kwh=[.002 if k%24>=8 else 0. for k in range(8760)])
    selected=ActiveSystems.model_validate(raw)
    compiled['configuration_sha256']=digest(cfg.model_dump(mode='json'))
    return cfg,compiled,active,selected,needs,refs


def test_common_ahu_terminal_chiller_supplies_DHW_with_one_hourly_source_book(tmp_path,monkeypatch):
    cfg,compiled,base,selected,needs,_=_context(tmp_path,monkeypatch)
    baseline=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=base,compiled=compiled)
    before=(selected.model_dump_json(),cfg.model_dump_json(),deepcopy(compiled['services']))
    calls=0;original=generation.calculate
    def counted(*args,**kwargs):
        nonlocal calls
        calls+=1
        return original(*args,**kwargs)
    monkeypatch.setattr(generation,'calculate',counted)
    result=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=selected,compiled=compiled)
    # Each existing coupling pass runs one source book; reuse adds zero calls.
    assert calls==8760*result['recoverable_loss_iterations']
    assert result['thermal']==baseline['thermal']
    air,book=result['current_ahu_result'],result['systems']
    assert air['all_requested_states_met'],air['requirements']
    assert air==baseline['current_ahu_result']
    totals=dict(useful=0.,gas=0.,electricity=0.,primary=0.,delivered=0.)
    observed=set()
    for k,row in enumerate(book['hourly']):
        source=row['ahu_cooling_humidity_by_unit']['U1']['shared_cooling_source']
        physical=air['detailed_device_records']['U1'][k]
        room=result['thermal']['hourly'][k]['zones']
        coil=sum(physical['coil_cooling_by_service_kwh'].values())/.85
        terminals=max(0.,-room['Z1']['power_w'])/1000./.85+max(0.,-room['Z2']['power_w'])/1000./(.85*.85)
        extraction=coil+terminals
        outside=10. if k%24<8 else 30.
        eer=4.*(35.-7.)/(max(20.,outside)-7.)
        compressor=extraction/eer
        rejected=extraction+compressor
        assert source['source_count']==1
        assert source['source_extraction_kwh']==pytest.approx(extraction,abs=1e-8)
        assert source['source_electricity_kwh']==pytest.approx(compressor+.006,abs=1e-8)
        fraction=0. if k%11==0 else .5
        available=rejected*fraction*.8
        useful=min(needs[k],available)
        gas=(needs[k]-useful)/.8
        extra=.002 if k%24>=8 else 0.
        receipt=row['cooling_heat_reuse']
        assert receipt['rejected_heat_kwh']==pytest.approx(rejected,abs=1e-8)
        assert receipt['useful_DHW_heat_kwh']==pytest.approx(useful,abs=1e-8)
        assert abs(receipt['physical_heat_balance_residual_kwh']) < 1e-9
        assert row['dhw_kwh']==pytest.approx(gas+useful+extra,abs=1e-8)
        assert row['cooling_kwh']==baseline['systems']['hourly'][k]['cooling_kwh']
        assert row['humidity_kwh']==baseline['systems']['hourly'][k]['humidity_kwh']
        expected_primary=baseline['systems']['hourly'][k]['nonrenewable_primary_kwh']-useful/.8+2.1*extra
        expected_delivered=baseline['systems']['hourly'][k]['delivered_kwh']-useful/.8+useful+extra
        assert row['nonrenewable_primary_kwh']==pytest.approx(expected_primary,abs=1e-8)
        assert row['delivered_kwh']==pytest.approx(expected_delivered,abs=1e-8)
        for key,value in dict(useful=useful,gas=gas,electricity=extra,primary=expected_primary,delivered=expected_delivered).items():
            totals[key]+=value
        if useful>0.:observed.add('demand_limited' if needs[k]<available else 'source_limited')
        if rejected==0. and needs[k]>0.:observed.add('backup_without_cooling')
        if needs[k]==0. and rejected>0.:observed.add('unused_rejection')
    assert observed=={'demand_limited','source_limited','backup_without_cooling','unused_rejection'}
    assert book['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx(totals['gas'])
    assert book['carrier_end_uses_kwh']['waste_heat_onsite']['dhw']==pytest.approx(totals['useful'])
    assert book['primary_carrier_end_uses_kwh']['waste_heat_onsite']['dhw']==0.
    assert book['carrier_end_uses_kwh']['electricity']['dhw']==pytest.approx(totals['electricity'])
    assert book['annual_delivered_kwh']==pytest.approx(totals['delivered'])
    assert book['annual_nonrenewable_primary_kwh']==pytest.approx(totals['primary'])
    assert sum(row['delivered_kwh'] for row in book['monthly'])==pytest.approx(totals['delivered'])
    assert book['cooling_heat_reuse']['source_generation_calculated_again'] is False
    indicators=classification(book,dict(annual_delivered_kwh=10000.,end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}),120.,reference_primary=14000.,mean_u_actual=.4,mean_u_reference=.3)
    assert indicators['dhw']['actual']==pytest.approx(book['end_uses']['dhw']/120.)
    assert indicators['nonrenewable_primary']['actual']==pytest.approx(totals['primary']/120.)
    assert (selected.model_dump_json(),cfg.model_dump_json(),compiled['services'])==before


@pytest.mark.parametrize('role',['classification','requirement'])
def test_both_references_keep_their_own_DHW_without_actual_heat_reuse(tmp_path,monkeypatch,role):
    cfg,compiled,_,selected,needs,refs=_context(tmp_path,monkeypatch,references=True)
    prepared=penb_reference_hvac.prepare(compiled,refs,active_systems=selected)[role]
    def forbidden(*args,**kwargs):raise AssertionError('Actual heat reuse must not run in a prescribed reference')
    monkeypatch.setattr(reuse,'active_year',forbidden)
    result=coupled_systems(prepared.case,compiled['services'],cfg,active_systems=selected,compiled=compiled,
        is_reference=True,reference_purpose=role)
    book=result['systems']
    assert book['active_systems_source_ports']['role']==role
    assert 'cooling_heat_reuse' not in book
    assert 'waste_heat_onsite' not in book['carriers']
    for k,row in enumerate(book['hourly']):
        assert row['dhw_kwh']==pytest.approx(needs[k]/.88,abs=1e-10)
    assert book['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx(sum(needs)/.88)
