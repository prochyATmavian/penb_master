"""Independent node ratios and native annual module5 -> module6 handoff."""
import math

import pytest

from backend import penb_store_node_allocation as node, penb_stratified_dhw as dhw
from test_penb_stratified_store15316 import basis


def policy(fallback=.5):
    return node.ParallelNodeAllocation(method=node.METHOD, source_basis=basis(),
        no_draw_charge_heating_fraction=fallback)


@pytest.mark.parametrize('heating,water,circulation,direct,stored,expected', [
    (3.,1.,0.,0.,8.,(6.,2.)),
    (0.,1.,0.,0.,8.,(0.,8.)),
    (1.,0.,0.,0.,8.,(8.,0.)),
    (1.,0.,3.,0.,8.,(2.,6.)),
    (3.,2.,0.,1.,8.,(6.,2.)),
    (0.,0.,0.,0.,8.,(2.,6.)),
    (0.,1.,0.,1.,8.,(2.,6.)),
])
def test_node_ratio_and_direct_DHW_are_distinct_ports(heating,water,circulation,direct,stored,expected):
    port=dict(stored_input_heat_kwh=stored, simultaneous_dhw_heat_kwh=direct)
    physical=dict(heating_output_kwh=heating,dhw_output_kwh=water,
        circulation_output_kwh=circulation,heaters=[port])
    h,w,audit=node.allocate(physical,port,policy(.25))
    assert (h,w)==pytest.approx(expected)
    assert h+w==pytest.approx(stored)
    assert not audit['source_useful_coverage_inferred']
    assert audit['direct_dhw_correction_kwh']==direct


def specification():
    from test_penb_stratified_dhw import _combined_test_configuration
    raw=_combined_test_configuration('heating').model_dump(mode='json')
    for key in ('charge_control_basis','charge_service_by_source','parallel_charge_by_source'):
        raw.pop(key,None)
    raw['parallel_node_allocation']=policy(.25).model_dump(mode='json')
    return dhw.CombinedStoreInput.model_validate(raw)


def test_control_requires_explicit_fallback_and_rejects_double_allocation():
    raw=policy().model_dump(mode='json');raw.pop('no_draw_charge_heating_fraction')
    with pytest.raises(ValueError):node.ParallelNodeAllocation.model_validate(raw)
    raw=specification().model_dump(mode='json')
    raw['charge_control_basis']=basis()
    with pytest.raises(ValueError,match='zdvojit'):dhw.CombinedStoreInput.model_validate(raw)
    raw=specification().model_dump(mode='json')
    raw['parallel_node_allocation']['no_draw_charge_heating_fraction']=-.1
    with pytest.raises(ValueError):dhw.CombinedStoreInput.model_validate(raw)


def test_parallel_control_must_not_replace_a_service_switch():
    # Schema validation occurs before any physical calculation. No new COP
    # or source availability is invented by the parallel node adapter.
    raw=specification().model_dump(mode='json')
    raw['draw_circulation_splits']={1:dict(first_duration_fraction=.5,
        draw_first=True,first_available_heat_kwh={'gas':0.,'rod':0.},
        purpose='service_switch',source_basis=basis())}
    with pytest.raises(ValueError):dhw.CombinedStoreInput.model_validate(raw)


def test_annual_parallel_store_conserves_each_source_and_module6(record_property):
    from backend import penb_pipeline_services
    from backend.penb_assessment_models import Generator, HotWater, Photovoltaic
    from test_penb_assessment import service_fixture

    cfg,services,thermal=service_fixture()
    neutral=Generator(kind='boiler',carrier='gas',performance=1,
        distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0)
    cfg.heating=neutral
    cfg.hot_water=HotWater(storage_l=200,hot_c=50,cold_c=10,pipe_length_m=0,generator=neutral)
    cfg.combined_stratified_store=specification()
    cfg.pv=Photovoltaic(capacity_kwp=0)
    water=[0. if i%4==0 else .6 for i in range(dhw.YEAR)]
    heat=[0. if i%4==0 else .2 for i in range(dhw.YEAR)]
    services['zones']['z']['dhw_l']=[v*3600/(4.18*40) for v in water]
    for row,q in zip(thermal['hourly'],heat,strict=True):row['zones']['z']['power_w']=q*1000
    result=penb_pipeline_services.calculate(thermal,services,cfg)
    book=result['combined_stratified_store']
    assert book['maximum_balance_residual_kwh']<1e-10
    assert result['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
    assert not book['combined_source_service_accounting']['useful_draw_source_share_inferred']
    ledger=result['carrier_end_uses_kwh']
    for sid,source in book['source_carrier_accounting'].items():
        index=next(i for i,h in enumerate(cfg.combined_stratified_store.layout.heaters_in_priority_order)
                   if h.physical_source_id==sid)
        actual=book['combined_source_service_accounting']['sources'][sid]['intervals']
        eta=cfg.combined_stratified_store.conversions[sid].efficiency_to_store_ports
        aux_w=cfg.combined_stratified_store.conversions[sid].external_active_auxiliary_w
        kw=cfg.combined_stratified_store.layout.heaters_in_priority_order[index].thermal_power_kw
        for physical,total,assigned in zip(book['hourly'],source['intervals'],actual,strict=True):
            port=physical['heaters'][index]
            direct=sum(p['simultaneous_dhw_heat_kwh'] for p in physical['heaters'])
            h=physical['heating_output_kwh']
            w=physical['dhw_output_kwh']-direct+physical['circulation_output_kwh']
            fraction=h/(h+w) if h+w>0 else .25
            # Independent scalar Eq28 after the physical storage solution.
            qh=port['stored_input_heat_kwh']*fraction
            qw=port['total_source_heat_kwh']-qh
            for use,q in [('heating',qh),('dhw',qw)]:
                a=assigned['by_service'][use]
                assert a['carrier_input_kwh']==pytest.approx(q/eta,abs=1e-10)
                assert a['auxiliary_electricity_kwh']==pytest.approx(q/kw*aux_w/1000,abs=1e-10)
            for key in ['carrier_input_kwh','auxiliary_electricity_kwh','active_runtime_h']:
                assert sum(a[key] for a in assigned['by_service'].values())==pytest.approx(total[key],abs=1e-10)
        carrier=source['carrier']
        inputs={use:math.fsum(a['by_service'][use]['carrier_input_kwh'] for a in actual)
                for use in ['heating','dhw']}
        for use,value in inputs.items():
            auxiliary=sum(a['by_service'][use]['auxiliary_electricity_kwh']
                          for s in book['combined_source_service_accounting']['sources'].values()
                          for a in s['intervals']) if carrier=='electricity' else 0.
            assert ledger[carrier][use]==pytest.approx(value+auxiliary)
    assert result['maximum_carrier_use_balance_error_kwh']<1e-9
    source_heat=sum(book['source_heat_totals_kwh'].values())
    assert source_heat==pytest.approx(sum(heat)+sum(water)+book['totals']['signed_loss_kwh']+
        book['closing_storage_kwh']-book['opening_storage_kwh'],abs=1e-7)
    record_property('source_heat_kwh',source_heat)
    record_property('gas_kwh',sum(ledger['gas'].values()))
    record_property('primary_kwh',result['annual_nonrenewable_primary_kwh'])
    from backend import penb_document_contract as contract, penb_equipment_metadata as equipment
    report_cfg=cfg.model_dump(mode='json')
    sources={row['source_id']:row for row in equipment.source_rows(report_cfg,{})
             if row['branch']=='combined_stratified_store'}
    restored=contract._combined_store_inputs(book,sources,report_cfg['combined_stratified_store'])
    for sid,rows in restored.items():
        assert sum(row['carrier_input_kwh'] for row in rows.values())==pytest.approx(
            book['source_carrier_accounting'][sid]['carrier_input_kwh'])
    original=book['combined_source_service_accounting']['sources']['gas']['intervals']
    changed=next(r for r in original if min(r['by_service'][s]['carrier_input_kwh'] for s in ['heating','dhw'])>.01)
    changed['by_service']['heating']['carrier_input_kwh']+=.01
    changed['by_service']['dhw']['carrier_input_kwh']-=.01
    with pytest.raises(ValueError,match='řízení'):
        contract._combined_store_inputs(book,sources,report_cfg['combined_stratified_store'])
    changed['by_service']['heating']['carrier_input_kwh']-=.01
    changed['by_service']['dhw']['carrier_input_kwh']+=.01
    for role in ['requirement','classification']:
        ref=penb_pipeline_services.calculate(thermal,services,cfg,reference=True,reference_purpose=role)
        assert 'combined_stratified_store' not in ref
        assert ref['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']>0


def test_parallel_store_handoff_with_active_ahu():
    from backend import penb_active_coupling, penb_active_systems
    from backend.penb_assessment_models import Generator, HotWater
    from test_penb_active_combinations import source

    cfg,compiled,active=source(dhw=False)
    neutral=Generator(performance=1,distribution_efficiency=1,
        emission_efficiency=1,auxiliary_active_w=0)
    cfg.heating=neutral
    cfg.hot_water=HotWater(storage_l=200,hot_c=50,cold_c=10,pipe_length_m=0,generator=neutral)
    cfg.combined_stratified_store=specification()
    services=compiled['services'];services['zones']['Z1']['dhw_l']=[10.]*dhw.YEAR
    active.ahu['actual'].services_sha256=penb_active_systems.digest(services)
    result=penb_active_coupling.coupled_systems(compiled['actual'],services,cfg,active_systems=active)
    systems=result['systems'];store=systems['combined_stratified_store']
    assert systems['active_systems_source_ports']['active_AHU']['all_requested_states_met']
    assert store['totals']['heating_output_kwh']>result['thermal']['annual_heating_need_kwh']
    assert store['totals']['dhw_output_kwh']==pytest.approx(10*4.18*40/3600*dhw.YEAR)
    totals=store['source_carrier_accounting']
    for sid in ['gas','rod']:
        assigned=store['combined_source_service_accounting']['sources'][sid]['intervals']
        assert sum(a['by_service'][s]['carrier_input_kwh'] for a in assigned for s in ['heating','dhw'])==pytest.approx(totals[sid]['carrier_input_kwh'])
    inputs=sum(s['carrier_input_kwh']+s['auxiliary_electricity_kwh'] for s in totals.values())
    assert systems['end_uses']['heating']+systems['end_uses']['dhw']==pytest.approx(inputs)
    assert systems['maximum_carrier_use_balance_error_kwh']<1e-9
    assert systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
