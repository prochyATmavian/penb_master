"""Current Czech p19 Eq5/7/8: independent signed and hourly interface witnesses.

These tests do not resolve contradictory printed PCM equations or attest a
whole PENB. The annual witness uses authored service loads, not a new M2 run.
"""
from copy import deepcopy
from fractions import Fraction as F

import pytest

from backend import epb_building, penb_cooling_storage_state as state
from backend import penb_cooling_storage_dispatch as dispatch, penb_local_cold_main as main, penb_systems
from test_penb_cooling_storage_state import BASIS, product
from test_penb_cooling_storage_dispatch import case
from test_penb_local_cold_main import context, cold_design, active


@pytest.mark.parametrize('ambient,expected', [(30., (.12,.18,.138)), (-10.,(-.12,-.06,-.102))])
def test_current_signed_Eq7_8_9_use_supply_and_exact_interval(ambient,expected):
    # Three independently authored powers, 3h, W->kWh. No return operand.
    result=state.calculate_interval_losses(dict(source_basis=BASIS,
        product=product(heat_loss_w_k=2.),interval_hours=3.,
        ambient_temperature_c=ambient,tank_temperature_c=10.,generation_supply_temperature_c=0.,
        distribution_supply_temperature_c=7.,generation_loop_heat_loss_w_k=2.,distribution_loop_heat_loss_w_k=2.))
    assert [result[key] for key in ('source_Eq9_tank_kwh','source_signed_Eq7_generation_loop_kwh',
        'source_Eq8_distribution_loop_kwh')]==pytest.approx(expected)
    assert result['total_heat_gain_kwh']==pytest.approx(sum(expected))
    assert result['source_review']['reviewed_pdf_pages_1based']['19']==14


def test_return_only_loss_payload_is_rejected_instead_of_relabelled_supply():
    raw=dict(source_basis=BASIS,product=product(),interval_hours=1.,ambient_temperature_c=30.,
        tank_temperature_c=10.,generation_supply_temperature_c=0.,distribution_return_temperature_c=25.,
        generation_loop_heat_loss_w_k=2.,distribution_loop_heat_loss_w_k=1.)
    with pytest.raises(ValueError):state.calculate_interval_losses(raw)


def test_Eq5_factor_multiplies_required_delivery_not_whole_stock():
    r=case(needs=(.4,),available=(0.,),control='LOAD_PRED')
    r['hourly'][0]['load_prediction_factor']=.25
    row=dispatch.calculate(r)['hourly'][0]
    # Available1kWh; min(1, .25*.4)=.1kWh, NOT min(.25*1,.4)=.25.
    assert row['storage_supplied_cooling_kwh']==pytest.approx(float(F(1,10)))
    assert row['unmet_cooling_kwh']==pytest.approx(float(F(3,10)))


def test_documented_supply_and_return_remain_distinct_in_controller():
    r=case(needs=(.2,),available=(.2,),dispatch_priority='direct_source_first')
    r['product']['heat_loss_w_k']=1.
    r.update(generation_loop_heat_loss_w_k=2.,distribution_loop_heat_loss_w_k=1.)
    r['hourly'][0].update(distribution_supply_temperature_c=7.,distribution_return_temperature_c=25.)
    original=deepcopy(r)
    row=dispatch.calculate(r)['hourly'][0]
    # The storage initially has10C, cannot supply7C; the 0C generator can.
    assert row['storage_supplied_cooling_kwh']==0.
    assert row['direct_generator_supplied_cooling_kwh']==pytest.approx(.2)
    assert row['distribution_loop_environment_heat_gain_kwh']==pytest.approx(.023)
    assert row['net_storage_heat_kwh']==pytest.approx(.02+.06+.023)
    assert row['distribution_supply_temperature_c']==7.
    assert row['distribution_return_temperature_c']==25.
    r['hourly'][0]['distribution_return_temperature_c']=27.
    changed=dispatch.calculate(r)['hourly'][0]
    assert changed['environmental_heat_gain_kwh']==row['environmental_heat_gain_kwh']
    assert original['hourly'][0]['distribution_supply_temperature_c']==7.


def test_supply_temperature_controls_availability_and_rejects_unattainable_promise():
    r=case(needs=(.2,),available=(.2,))
    r['hourly'][0].update(distribution_supply_temperature_c=7.,generator_supply_temperature_c=9.)
    row=dispatch.calculate(r)['hourly'][0]
    assert row['delivered_cooling_kwh']==0.
    assert row['limit_flags']['generator_temperature_for_direct']
    r['hourly'][0]['distribution_supply_temperature_c']=21.
    with pytest.raises(ValueError,match='supply'):dispatch.calculate(r)


def test_normative_supply_port_reaches_8760_source_and_M6_books_once(monkeypatch,record_property):
    building,services,thermal,cfg=context(cooling=True)
    raw=cold_design(building,services)
    raw.update(generation_loop_heat_loss_w_k=2.,distribution_loop_heat_loss_w_k=1.)
    for h in raw['hourly']:
        h.update(distribution_supply_temperature_c=20.,distribution_return_temperature_c=25.)
    selected=active(cold_storage={'actual':raw})
    def forbidden(*a,**k):pytest.fail('A storage source-interface witness must not reopen M2.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    result=penb_systems.calculate(thermal,services,cfg,
        local_cold_context=main.RuntimeContext(selected,building,building,'actual'))
    book=result['local_cold_source_ports']['cold_storage'];physical=book['calculation']
    # Environment30C; source supply7C and distribution supply20C.
    # Qgen=.1+(2*(30-7)+1*(30-20))/1000=.156kWh per cyclic hour.
    qgen=F(156,1000);qdist=F(1,10)
    electricity=qgen/F(4)+qgen/F(50)*F(1,5)+qdist/F(50)*F(1,10)
    assert physical['cyclic_state_closed'] and physical['storage_state_domain_satisfied']
    assert len(physical['hourly'])==8760
    for h in physical['hourly']:
        assert h['required_generator_extraction_kwh']==pytest.approx(float(qgen),abs=1e-9)
        assert h['generation_loop_environment_heat_gain_kwh']==pytest.approx(.046)
        assert h['distribution_loop_environment_heat_gain_kwh']==pytest.approx(.01)
        assert h['first_law_residual_kwh']==pytest.approx(0.,abs=1e-12)
        assert h['raw_source_Eq7_generation_loop_kwh']==pytest.approx(.046)
    total=8760*float(electricity)
    assert result['annual_delivered_kwh']==pytest.approx(total,abs=1e-7)
    assert result['carrier_end_uses_kwh']['electricity']['cooling']==pytest.approx(total,abs=1e-7)
    factor=result['carrier_factors']['electricity']
    assert factor==2.1
    assert result['annual_nonrenewable_primary_kwh']==pytest.approx(total*factor,abs=1e-7)
    assert sum(h['delivered_kwh'] for h in result['hourly'])==pytest.approx(total,abs=1e-7)
    assert physical['distribution_temperature_audit']['documented_return_is_used_for_Eq8'] is False
    assert not book['can_issue']
    record_property('native_hours_checked',8760)
    record_property('annual_generator_extraction_kwh',8760*float(qgen))
    record_property('annual_delivered_kwh',total)
    record_property('annual_nonrenewable_primary_kwh',total*factor)
