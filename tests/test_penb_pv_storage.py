"""Independent exact small-cycle witnesses and physical edge conditions."""
from copy import deepcopy
from fractions import Fraction

import pytest
from pydantic import ValidationError

from backend import penb_pv_storage as storage, penb_pv_accounting as legacy

BASIS = dict(title='Authored physical storage component operands',edition='2026-10-28',
    sha256='d'*64,locator='Synthetic intervals and explicit policy; no norm or device approval')


def battery(**changes):
    raw=dict(source_basis=BASIS,capacity_basis=BASIS,power_basis=BASIS,
        efficiencies_basis=BASIS,standing_loss_basis=BASIS,auxiliary_boundary_basis=BASIS,
        rated_capacity_kwh=1.,usable_capacity_kwh=1.,charge_power_kw=2.,discharge_power_kw=2.,
        power_limit_definition='source_declared_ac_limits',charge_efficiency=.8,discharge_efficiency=.5,
        self_discharge_fraction_per_hour=0.,conversion_boundary='ac_bus_to_stored_energy_and_back_to_ac_bus',
        external_auxiliary_ownership='already_embedded_in_served_end_use_loads')
    raw.update(changes)
    return storage.Battery.model_validate(raw)


def preheater(n,**changes):
    raw=dict(source_basis=BASIS,thermal_capacity_basis=BASIS,heater_power_basis=BASIS,
        efficiency_basis=BASIS,standing_loss_basis=BASIS,control_basis=BASIS,
        usable_capacity_kwh=1.,heater_ac_power_kw=2.,
        electricity_to_stored_or_delivered_heat_efficiency=.8,
        standing_loss_fraction_per_hour=0.,charging_permission=[True]*n,
        output_boundary='useful_DHW_heat_only_excluding_central_tank_and_pipe_losses',
        hourly_sequence='standing_loss_then_stored_draw_then_current_PV_useful_draw_then_store',
        external_auxiliary_ownership='already_embedded_in_served_end_use_loads',
        loss_destination='outside_conditioned_system_no_recoverable_room_heat')
    raw.update(changes)
    return storage.Preheater.model_validate(raw)


def request(pv,loads,other=None,dhw=None,**changes):
    n=len(pv)
    raw=dict(method=storage.METHOD,source_basis=BASIS,dispatch_control_basis=BASIS,
        interval_definition='one_hour_interval_energy_kwh',
        dispatch_order='direct_EPB_then_nonEPB_battery_remaining_EPB_then_nonEPB_PV_surplus_battery_then_DHW',
        pv_net_production_kwh=pv,epb_electricity_kwh=loads if isinstance(loads,dict) else {'heating':loads},
        non_epb_electricity_kwh=other if other is not None else [0.]*n,
        dhw_useful_demand_kwh=dhw if dhw is not None else [0.]*n,
        state_boundary='periodic_lowest_fixed_point')
    raw.update(changes)
    return storage.Request.model_validate(raw)


def diagnostic(**changes):
    raw=dict(state_boundary='prescribed_initial_diagnostic',initial_battery_soc_kwh=0.,
        initial_preheat_soc_kwh=0.,initial_state_source_basis=BASIS,
        prescribed_opening_stock_origin='unknown_diagnostic')
    raw.update(changes)
    return raw


def test_zero_storage_is_exact_existing_accounting_even_with_other_carriers():
    c=request([2.,0.],{'heating':[1.,1.],'dhw':[1.,1.]},[1.,1.],
        other_carriers_kwh={'gas':{'heating':[3.,4.]}})
    old=legacy.calculate(legacy.Request(method=legacy.METHOD,source_basis=c.source_basis,
        epb_electricity_kwh=c.epb_electricity_kwh,non_epb_electricity_kwh=c.non_epb_electricity_kwh,
        pv_net_production_kwh=c.pv_net_production_kwh,other_carriers_kwh=c.other_carriers_kwh))
    assert storage.calculate(c)==old
    c.battery=battery(rated_capacity_kwh=5.,usable_capacity_kwh=0.)
    assert storage.calculate(c)==old


def test_fraction_oracle_two_hour_conversion_storage_loss_and_grid_need():
    r=storage.calculate(request([2.,0.],[0.,1.],battery=battery()))
    a,b=r['hourly']
    assert a['battery_charge_ac_kwh']==float(Fraction(1)/Fraction(4,5))
    assert a['battery_charge_loss_kwh']==pytest.approx(float(Fraction(1,4)))
    assert a['grid_export_kwh']==float(Fraction(3,4))
    assert b['battery_discharge_ac_kwh']==.5
    assert b['battery_discharge_loss_kwh']==.5
    assert b['grid_epb_kwh']==.5
    assert r['initial_battery_soc_kwh']==r['final_battery_soc_kwh']==0.
    assert not r['statutory_accounting_accepted']
    assert r['annual_physical_totals'] is None


def test_year_boundary_pv_stock_is_periodic_not_free_start_energy():
    r=storage.calculate(request([0.,2.],[1.,0.],battery=battery()))
    assert r['initial_battery_soc_kwh']==r['final_battery_soc_kwh']==1.
    assert r['hourly'][0]['battery_discharge_ac_kwh']==.5
    assert r['hourly'][1]['battery_charge_ac_kwh']==1.25
    assert r['battery_stock_change_kwh']==0.
    assert r['battery_charged_from_grid_kwh']==0.


def test_zero_pv_chooses_lowest_stock_and_cannot_supply_load_from_initial_guess():
    r=storage.calculate(request([0.,0.],[1.,1.],battery=battery()))
    assert r['initial_battery_soc_kwh']==0.
    assert r['period_totals']['battery_discharge_ac_kwh']==0.
    assert r['period_totals']['grid_epb_kwh']==2.


def test_lowest_fixed_point_for_unused_lossless_store_is_zero():
    r=storage.calculate(request([0.],[0.],battery=battery()))
    assert r['initial_battery_soc_kwh']==r['final_battery_soc_kwh']==0.


def test_small_charging_without_draw_is_not_arbitrarily_limited_to_twelve_cycles():
    r=storage.calculate(request([.000001],[0.],battery=battery(charge_efficiency=1.,discharge_efficiency=1.)))
    assert r['initial_battery_soc_kwh']==r['final_battery_soc_kwh']==1.
    assert r['hourly'][0]['battery_charge_ac_kwh']==0.
    assert r['hourly'][0]['grid_export_kwh']==.000001


def test_battery_standing_loss_is_from_pv_stock_not_new_grid_load():
    r=storage.calculate(request([1.,0.],[0.,1.],battery=battery(charge_efficiency=1.,
        discharge_efficiency=1.,self_discharge_fraction_per_hour=.25)))
    assert r['hourly'][1]['battery_self_discharge_loss_kwh']==.25
    assert r['hourly'][1]['battery_discharge_ac_kwh']==.75
    assert r['hourly'][1]['grid_epb_kwh']==.25
    assert r['battery_charged_from_grid_kwh']==0.


def test_charge_and_discharge_ac_power_limits_are_distinct():
    r=storage.calculate(request([2.,0.],[0.,2.],battery=battery(charge_power_kw=.5,
        discharge_power_kw=.1,charge_efficiency=1.,discharge_efficiency=1.)))
    assert all(row['battery_charge_ac_kwh']<=.5 and row['battery_discharge_ac_kwh']<=.1 for row in r['hourly'])
    assert r['period_totals']['battery_discharge_ac_kwh']==pytest.approx(.1)


def test_epb_priority_and_per_service_proportional_allocation():
    b=battery(rated_capacity_kwh=2.,usable_capacity_kwh=2.,charge_efficiency=1.,discharge_efficiency=1.)
    r=storage.calculate(request([2.,4.],{'heating':[1.,0.],'dhw':[3.,0.]},other=[2.,0.],battery=b))
    first=r['hourly'][0]
    assert first['pv_epb_direct_kwh']==2.
    assert first['battery_epb_delivered_kwh']==2.
    assert first['battery_non_epb_delivered_kwh']==0.
    assert first['grid_non_epb_kwh']==2.
    assert r['service_pv_direct_kwh']['heating'][0]==.5
    assert r['service_battery_delivered_kwh']['dhw'][0]==1.5
    assert r['service_grid_kwh']['dhw'][0]==0.


def test_current_surplus_can_serve_current_useful_draw_without_thermal_capacity():
    p=preheater(1,usable_capacity_kwh=0.)
    r=storage.calculate(request([2.],[0.],dhw=[1.],preheater=p))
    row=r['hourly'][0]
    assert row['preheat_from_current_PV_kwh']==1.
    assert row['immersion_ac_kwh']==1.25
    assert row['immersion_conversion_loss_kwh']==.25
    assert row['remaining_dhw_useful_kwh']==0.
    assert row['grid_export_kwh']==.75
    assert not r['central_DHW_loss_or_fuel_recalculated']


def test_thermal_store_standing_loss_precedes_draw_and_is_not_room_gain():
    p=preheater(2,electricity_to_stored_or_delivered_heat_efficiency=1.,standing_loss_fraction_per_hour=.25)
    r=storage.calculate(request([2.,0.],[0.,0.],dhw=[0.,1.],preheater=p))
    assert r['hourly'][0]['preheat_stored_charge_kwh']==1.
    assert r['hourly'][1]['preheat_standing_loss_kwh']==.25
    assert r['hourly'][1]['preheat_delivered_kwh']==.75
    assert r['hourly'][1]['remaining_dhw_useful_kwh']==.25
    assert r['initial_preheat_soc_kwh']==r['final_preheat_soc_kwh']==0.


def test_declared_charging_calendar_is_not_inferred_from_any_annual_water_need():
    p=preheater(2,charging_permission=[False,True])
    r=storage.calculate(request([2.,0.],[0.,0.],dhw=[0.,1.],preheater=p))
    assert r['period_totals']['immersion_ac_kwh']==0.
    assert r['period_totals']['preheat_delivered_kwh']==0.
    assert r['period_totals']['grid_export_kwh']==2.


def test_battery_priority_before_thermal_charge_uses_declared_diagnostic_clock():
    b=battery(charge_efficiency=1.,discharge_efficiency=1.)
    p=preheater(1,electricity_to_stored_or_delivered_heat_efficiency=1.)
    r=storage.calculate(request([1.],[0.],dhw=[1.],battery=b,preheater=p,**diagnostic()))
    assert r['hourly'][0]['battery_charge_ac_kwh']==1.
    assert r['hourly'][0]['immersion_ac_kwh']==0.
    assert r['hourly'][0]['remaining_dhw_useful_kwh']==1.
    assert r['battery_stock_change_kwh']==1.
    assert not r['periodic_state'] and not r['normative_state_boundary_accepted']


def test_unknown_prescribed_initial_stock_is_traced_not_called_new_pv_credit():
    b=battery(rated_capacity_kwh=3.,usable_capacity_kwh=3.,charge_efficiency=.95,discharge_efficiency=.95,
        charge_power_kw=None,discharge_power_kw=None,power_limit_definition='not_constrained_by_selected_hourly_method')
    r=storage.calculate(request([0.],[1.],battery=b,**diagnostic(initial_battery_soc_kwh=.3)))
    row=r['hourly'][0]
    assert row['battery_unknown_opening_stock_epb_delivered_kwh']==pytest.approx(.285)
    assert row['battery_unknown_opening_stock_loss_kwh']==pytest.approx(.015)
    assert row['grid_epb_kwh']==pytest.approx(.715)
    assert r['battery_stock_change_kwh']==-.3
    assert not r['statutory_accounting_accepted']


def test_unknown_initial_thermal_heat_does_not_become_solar_generation():
    r=storage.calculate(request([0.],[0.],dhw=[1.],preheater=preheater(1),
        **diagnostic(initial_preheat_soc_kwh=.4)))
    row=r['hourly'][0]
    assert row['preheat_unknown_opening_stock_delivered_kwh']==.4
    assert row['preheat_from_current_PV_kwh']==0.
    assert row['remaining_dhw_useful_kwh']==.6


def test_year_rows_close_physical_balances_with_both_stores():
    n=8760
    b=battery(rated_capacity_kwh=3.,usable_capacity_kwh=2.,charge_efficiency=.9,
        discharge_efficiency=.8,self_discharge_fraction_per_hour=.001)
    p=preheater(n,usable_capacity_kwh=2.,standing_loss_fraction_per_hour=.002)
    r=storage.calculate(request(([0.]*8+[1.5]*8+[0.]*8)*365,[.2]*n,other=[.1]*n,
        dhw=([.1]+[0.]*11+[.2]+[0.]*11)*365,battery=b,preheater=p))
    assert len(r['hourly'])==8760
    assert r['annual_physical_totals']==r['period_totals']
    assert len(r['monthly'])==12
    assert sum(row['battery_charge_ac_kwh'] for row in r['monthly'])==pytest.approx(r['period_totals']['battery_charge_ac_kwh'])
    assert abs(r['battery_stock_change_kwh'])<1e-10
    assert abs(r['preheat_stock_change_kwh'])<1e-10
    assert r['maximum_electric_balance_error_kwh']<1e-12
    assert r['maximum_thermal_balance_error_kwh']<1e-12
    assert all(not(row['battery_charge_ac_kwh'] and row['battery_discharge_ac_kwh']) for row in r['hourly'])
    assert r['period_totals']['preheat_delivered_kwh']<=sum(([.1]+[0.]*11+[.2]+[0.]*11)*365)


@pytest.mark.parametrize('bad',[True,False,'1',float('nan'),float('inf'),-1.])
def test_invalid_energy_types_and_values_cannot_enter_storage(bad):
    with pytest.raises((ValueError,ValidationError)):
        request([bad],[0.],battery=battery())


def test_nominal_and_usable_capacity_cannot_be_confused():
    with pytest.raises(ValidationError):
        battery(rated_capacity_kwh=1.,usable_capacity_kwh=2.)


@pytest.mark.parametrize('key',['charge_efficiency','discharge_efficiency'])
@pytest.mark.parametrize('bad',[0.,1.01,True,float('nan')])
def test_storage_efficiency_is_explicit_and_physical(key,bad):
    with pytest.raises(ValidationError):
        battery(**{key:bad})


def test_mixed_unlimited_and_rated_power_is_not_silently_accepted():
    with pytest.raises(ValidationError):
        battery(charge_power_kw=None)


def test_separate_auxiliary_end_use_cannot_count_same_device_twice():
    with pytest.raises(ValidationError,match='Pomocná'):
        request([1.],{'heating':[1.],'auxiliary':[.1]},battery=battery())


def test_calendar_and_demand_time_axes_must_match_exactly():
    with pytest.raises(ValidationError):
        request([1.,0.],[0.,1.],preheater=preheater(1))


def test_charging_permission_does_not_coerce_integer_to_boolean():
    with pytest.raises(ValidationError):
        preheater(1,charging_permission=[1])


def test_periodic_state_rejects_a_hidden_prescribed_start():
    with pytest.raises(ValidationError):
        request([0.],[0.],battery=battery(),initial_battery_soc_kwh=.5)


def test_diagnostic_initial_state_requires_its_explicit_provenance():
    with pytest.raises(ValidationError):
        request([0.],[0.],battery=battery(),state_boundary='prescribed_initial_diagnostic',
            initial_battery_soc_kwh=.5,initial_preheat_soc_kwh=0.)


def test_mutated_typed_configuration_is_revalidated_before_calculation():
    c=request([1.],[1.],battery=battery())
    c.battery.charge_efficiency=0.
    with pytest.raises(ValidationError):
        storage.calculate(c)


def test_no_export_benefit_or_client_approval_switch_is_supported():
    raw=request([1.],[1.],battery=battery()).model_dump(mode='json')
    for key in ['approved','storage_method_accepted','export_credit']:
        bad=deepcopy(raw);bad[key]=True
        with pytest.raises(ValidationError):
            storage.Request.model_validate(bad)


def test_finite_inputs_cannot_silently_overflow_an_aggregate():
    c=request([0.],{'heating':[1e308],'dhw':[1e308]},battery=battery())
    with pytest.raises(ValueError,match='konečný'):
        storage.calculate(c)
