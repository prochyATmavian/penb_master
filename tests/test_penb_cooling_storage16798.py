"""Independent Fraction cold-side balances; no inherited annual solver target."""
from copy import deepcopy
from fractions import Fraction as F

import pytest

from backend import penb_cooling_storage16798 as storage

BASIS=dict(title='Independent source-prescribed cyclic cold-store ports',edition='2026-test',
           sha256='b'*64,locator='Synthetic one-month boundary with directly declared temperatures and pumps')


def case(**changes):
    boundary='separate_storage_pump_not_already_in_generation_or_distribution'
    c=dict(method=storage.METHOD,id='cold-store',source_basis=BASIS,periodic_state_basis=BASIS,
        constant_phase_and_temperature_basis=BASIS,period='month',days=30,
        terminal_condition='same_temperature_phase_and_stored_energy_as_initial',
        thermal_delivery_boundary='positive_heat_removed_from_distribution_by_storage',
        delivered_cooling_kwh=1000.,stored_cooling_capacity_kwh=100.,initial_stored_cooling_kwh=50.,
        ambient_temperature_c=20.,
        tank=dict(id='tank',source_basis=BASIS,conductance_w_k=2.,cold_side_temperature_c=5.),
        generation_loop=dict(id='generation-pipe',source_basis=BASIS,conductance_w_k=1.,cold_side_temperature_c=8.),
        distribution_loop=dict(id='distribution-pipe',source_basis=BASIS,conductance_w_k=.5,cold_side_temperature_c=10.),
        generation_pump=dict(id='generation-pump',source_basis=BASIS,electricity_boundary=boundary,electric_power_kw=.1,operating_hours=100.),
        distribution_pump=dict(id='distribution-pump',source_basis=BASIS,electricity_boundary=boundary,electric_power_kw=.2,operating_hours=50.),
        location='outside_assessed_thermal_zones_no_recoverable_room_heat')
    c.update(changes)
    return c


def test_literal_cyclic_energy_and_pump_ports_match_hand_fraction_table():
    c=case();before=deepcopy(c);r=storage.calculate(c)
    losses=[F(2)*15*720/1000,F(1)*12*720/1000,F(1,2)*10*720/1000]
    assert [r['loss_ports'][x]['heat_gain_to_cold_side_kwh'] for x in ['tank','generation_loop','distribution_loop']]==pytest.approx([float(x) for x in losses])
    assert r['required_generator_extraction_kwh']==pytest.approx(float(F(1000)+sum(losses)))
    assert r['separate_pump_electricity_kwh']==float(F(1,10)*100+F(1,5)*50)
    assert r['energy_balance_error_kwh']==pytest.approx(0.,abs=1e-12)
    assert r['terminal_stored_cooling_kwh']==r['initial_stored_cooling_kwh']==50.
    assert c==before


def test_colder_ambient_signed_heat_exchange_is_not_zero_clipped():
    r=storage.calculate(case(ambient_temperature_c=0.))
    losses=(F(2)*(-5)+F(1)*(-8)+F(1,2)*(-10))*720/1000
    assert r['signed_environmental_heat_gain_kwh']==float(losses)
    assert r['required_generator_extraction_kwh']==pytest.approx(float(F(1000)+losses))
    assert r['room_heat_transfer_kwh']==0. and r['no_room_recovery_selected']


def test_generation_thermal_port_never_becomes_compressor_electricity():
    r=storage.calculate(case())
    assert r['required_generator_extraction_kwh']>1000.
    assert r['separate_pump_electricity_kwh']==20.
    assert not r['generation_electricity_calculated']
    assert not r['whole_storage_method_accepted'] and not r['native_vendor_parity'] and not r['can_issue']
    assert 'eer' not in r and 'generation_electricity_kwh' not in r


def test_identical_months_aggregate_to_one_cyclic_year_without_inventing_SOC():
    months=[31,28,31,30,31,30,31,31,30,31,30,31]
    totals=[]
    for days in months:
        c=case(days=days,delivered_cooling_kwh=float(F(12000)*days/365))
        c['generation_pump']['operating_hours']=float(F(1200)*days/365)
        c['distribution_pump']['operating_hours']=float(F(600)*days/365)
        totals.append(storage.calculate(c))
    y=case(period='year',days=365,delivered_cooling_kwh=12000.)
    y['generation_pump']['operating_hours']=1200.;y['distribution_pump']['operating_hours']=600.
    r=storage.calculate(y)
    for field in ['required_generator_extraction_kwh','signed_environmental_heat_gain_kwh','separate_pump_electricity_kwh']:
        assert sum(x[field] for x in totals)==pytest.approx(r[field],abs=1e-10)
    assert all(x['stored_cooling_energy_change_kwh']==0. for x in totals)


@pytest.mark.parametrize('scale',[.01,2.,1000.])
def test_extensive_energy_scaling_preserves_source_temperatures_and_balance(scale):
    c=case();a=storage.calculate(c)
    for key in ['delivered_cooling_kwh','stored_cooling_capacity_kwh','initial_stored_cooling_kwh']:c[key]*=scale
    for key in ['tank','generation_loop','distribution_loop']:c[key]['conductance_w_k']*=scale
    for key in ['generation_pump','distribution_pump']:c[key]['electric_power_kw']*=scale
    b=storage.calculate(c)
    for field in ['required_generator_extraction_kwh','signed_environmental_heat_gain_kwh','separate_pump_electricity_kwh']:
        assert b[field]==pytest.approx(a[field]*scale)
    assert b['energy_balance_error_kwh']==pytest.approx(0.,abs=1e-8)


@pytest.mark.parametrize('field,value',[('days',True),('days',1),('delivered_cooling_kwh',True),
    ('delivered_cooling_kwh','1000'),('delivered_cooling_kwh',float('inf')),('stored_cooling_capacity_kwh',0.),
    ('initial_stored_cooling_kwh',0.),('initial_stored_cooling_kwh',100.),('period','hour'),
    ('terminal_condition','auto_fit_periodic_SOC'),('location','inside_heated_zone')])
def test_wrong_units_states_or_unsupported_topologies_fail_closed(field,value):
    c=case();c[field]=value
    with pytest.raises(ValueError):storage.Case.model_validate(c)


def test_duplicate_physical_ports_and_impossible_pump_runtime_rejected():
    c=case();c['generation_pump']['id']='tank'
    with pytest.raises(ValueError,match='once'):storage.Case.model_validate(c)
    c=case();c['generation_pump']['operating_hours']=721.
    with pytest.raises(ValueError,match='runtime'):storage.Case.model_validate(c)
    c=case();c['generation_pump']['electricity_boundary']='already_in_compressor_EER'
    with pytest.raises(ValueError):storage.Case.model_validate(c)


def test_net_negative_generation_request_is_not_hidden_by_free_cooling_clamp():
    c=case(ambient_temperature_c=0.,delivered_cooling_kwh=0.)
    with pytest.raises(ValueError,match='not clipped'):storage.calculate(c)


def test_external_cyclic_storage_does_not_establish_hourly_charging_or_capacity():
    r=storage.calculate(case())
    assert r['stored_cooling_energy_change_kwh']==0.
    assert any('supplied constraint' in text for text in r['assumptions'])
    assert any('no hourly availability' in text for text in r['assumptions'])
    assert storage.contract()['scope'].startswith('Selected constant-condition cyclic')
