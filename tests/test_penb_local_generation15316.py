"""Independent energy/time/source-boundary witnesses for local heaters."""
from decimal import Decimal as D
import pytest
from pydantic import ValidationError
from backend import penb_local_generation15316 as local

BASIS=dict(title='Synthetic manufacturer test-point source, no real product acceptance',
    edition='2026-10-29',locator='Independent energy-balance decimal fixture',sha256='b'*64)


def onoff(**changes):
    data=dict(method=local.METHOD,system_id='air-heater-test',source_basis=BASIS,
        corrected_coefficients_basis=BASIS,operating_budget_basis=BASIS,equipment_kind='air_heater',
        fuel_carrier='gas',fuel_energy_basis='net_calorific_value',nominal_fuel_input_kw=10.,
        corrected_on_loss_percent=20.,corrected_off_loss_percent=1.,required_useful_heat_kwh=8.,
        interval_hours=2.,available_operation_hours=2.,burner_auxiliary_kw=.03,
        blower_auxiliary_kw=.05,standby_auxiliary_kw=.01,useful_auxiliary_heat_fraction=0.,
        useful_auxiliary_boundary_basis=BASIS)
    data.update(changes);return data


def stove(**changes):
    data=dict(method=local.STOVE_METHOD,system_id='stove-test',source_basis=BASIS,
        product_rating_basis=BASIS,operating_budget_basis=BASIS,fuel_carrier='wood',
        fuel_energy_basis='net_calorific_value',nominal_room_output_kw=8.,nominal_water_output_kw=0.,
        combustion_efficiency=.8,room_heat_required_kwh=4.,interval_hours=1.,available_operation_hours=1.,
        burner_auxiliary_kw=0.,blower_auxiliary_kw=0.,standby_auxiliary_kw=0.,
        useful_auxiliary_heat_fraction=0.,useful_auxiliary_boundary_basis=BASIS,
        additional_forced_ventilation='absent_flue_connected_appliance',
        water_output_control='room_led_proportional_no_independent_water_dispatch_no_auto_feed_limit')
    data.update(changes);return data


def test_onoff_from_independent_heat_time_balance_with_off_loss_and_auxiliaries():
    r=local.calculate_onoff(onoff())
    # Delivered=8kW*ton - .1kW*(2-ton), hence ton=8.2/8.1h.
    ton=D('8.2')/D('8.1');off=D(2)-ton;fuel=ton*D(10)
    assert r['burner_on_hours']==pytest.approx(float(ton))
    assert r['fuel_input_kwh']==pytest.approx(float(fuel))
    assert r['auxiliary_electricity_kwh']==pytest.approx(float(D('.03')*ton+D('.1')+D('.01')*off))
    assert abs(r['energy_balance_residual_kwh'])<1e-12
    assert not r['corrected_loss_derivation_in_this_module']


def test_capacity_shortfall_is_explicit_not_fictitious_fuel():
    r=local.calculate_onoff(onoff(required_useful_heat_kwh=20.))
    assert r['useful_heat_delivered_kwh']==16.
    assert r['unmet_useful_heat_kwh']==4.
    assert r['fuel_input_kwh']==20.
    assert r['load_fraction']==1.


def test_no_operating_availability_and_condensing_LHV_scalar():
    zero=local.calculate_onoff(onoff(available_operation_hours=0.))
    assert zero['fuel_input_kwh']==zero['auxiliary_electricity_kwh']==0
    assert zero['unmet_useful_heat_kwh']==8.
    r=local.calculate_onoff(onoff(required_useful_heat_kwh=10.5,corrected_on_loss_percent=-5.,corrected_off_loss_percent=0.))
    assert r['fuel_input_kwh']==pytest.approx(10.)
    assert r['corrected_on_loss_kwh']==pytest.approx(-.5)
    assert local.condensation_recovery_percent(1.05)==pytest.approx(5.)


def test_noncondensing_stove_rating_is_ratio_not_percent():
    r=local.calculate_stove(stove())
    assert r['nominal_fuel_input_kw']==10.
    assert r['room_heat_delivered_kwh']==4.
    assert r['fuel_input_kwh']==5.
    assert r['combustion_loss_kwh']==1.
    with pytest.raises(ValidationError):local.LocalStove.model_validate(stove(combustion_efficiency=80.))


def test_room_led_water_heat_does_not_duplicate_fuel_or_claim_water_dispatch():
    r=local.calculate_stove(stove(nominal_room_output_kw=4.,nominal_water_output_kw=6.,room_heat_required_kwh=2.))
    assert r['nominal_fuel_input_kw']==12.5
    assert r['fuel_input_kwh']==pytest.approx(6.25,rel=1e-14)
    assert r['available_water_heat_kwh']==pytest.approx(3.,rel=1e-14)
    assert r['combustion_loss_kwh']==pytest.approx(1.25,rel=1e-14)
    assert r['water_recipient_and_surplus_treatment_require_separate_system_balance']
    assert abs(r['energy_balance_residual_kwh'])<1e-12


def test_room_capacity_also_limits_proportional_water_production():
    r=local.calculate_stove(stove(nominal_room_output_kw=4.,nominal_water_output_kw=6.,room_heat_required_kwh=2.,available_operation_hours=.25))
    assert r['room_heat_delivered_kwh']==pytest.approx(1.,rel=1e-14)
    assert r['room_heat_unmet_kwh']==pytest.approx(1.,rel=1e-14)
    assert r['available_water_heat_kwh']==pytest.approx(1.5,rel=1e-14)
    assert r['fuel_input_kwh']==pytest.approx(3.125,rel=1e-14)


def test_additional_heater_ventilation_uses_W_kW_conversion_and_interlock():
    r=local.forced_ventilation(10.,10.,30.,10.,'interlocked')
    assert r['heat_loss_w']==pytest.approx(680.)
    assert r['on_loss_percent']==pytest.approx(6.8)
    assert r['off_loss_percent']==0.
    continuous=local.forced_ventilation(10.,10.,30.,10.,'not_interlocked')
    assert continuous['off_loss_percent']==pytest.approx(6.8)
    assert local.forced_ventilation(10.,10.,30.,10.,'flue_connected_none')['heat_loss_w']==0.
    assert local.exhaust_temperature(20.,2.,8.,.4)==pytest.approx(21.2)


@pytest.mark.parametrize('field,value',[('nominal_fuel_input_kw',True),('corrected_on_loss_percent','20'),
    ('available_operation_hours',3.),('useful_auxiliary_heat_fraction',False),
    ('useful_auxiliary_heat_fraction',1.),('nominal_fuel_input_kw',float('inf'))])
def test_unproved_or_malformed_equipment_inputs_fail_closed(field,value):
    with pytest.raises(ValueError):local.CorrectedOnOff.model_validate(onoff(**{field:value}))
