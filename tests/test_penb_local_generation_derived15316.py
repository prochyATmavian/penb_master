"""Independent balances for supplied repaired EN15316-4-8 pages23/31.

No vendor-fit oracle, annual M2, network, GUI or existing source defaults.
"""
from decimal import Decimal as D
from copy import deepcopy
import pytest
from pydantic import ValidationError
from backend import penb_local_generation15316 as local

BASIS=dict(title='Independent synthetic repaired-source heater witness',edition='2026-10-29',
    locator='Explicit LHV input, percentage-point coefficients and analytic energy/time balance',sha256='d'*64)


def losses(**changes):
    value=dict(method=local.LOSS_METHOD,source_basis=BASIS,product_basis=BASIS,operating_basis=BASIS,
        equipment_kind='air_heater',fuel_energy_basis='net_calorific_value',nominal_fuel_input_kw=10.,
        chimney_loss_on_percent=20.,chimney_loss_basis='sensible_only_excluding_condensation',
        actual_air_temperature_c=22.,test_air_temperature_c=20.,air_temperature_definition='air_heater_inlet_air',
        temperature_correction_percent_points_per_k=0.,chimney_load_exponent=0.,load_fraction=1.,
        envelope_loss_percent=0.,envelope_location_factor=0.,pilot_loss_percent=0.,combustion_efficiency_lhv=.9,
        ventilation=dict(source_basis=BASIS,mode='flue_connected_none',specific_flow_m3_h_per_kw=0.,
            exhaust_temperature_c=30.,outdoor_temperature_c=10.,allocation='generator_only_not_duplicated_in_M2'))
    value.update(changes);return value


def budget(**changes):
    value=dict(system_id='source-air-heater',fuel_carrier='gas',source_basis=BASIS,operating_budget_basis=BASIS,
        required_useful_heat_kwh=8.,interval_hours=2.,available_operation_hours=2.,
        burner_auxiliary_kw=.1,blower_auxiliary_kw=.2,standby_auxiliary_kw=.01,
        useful_auxiliary_heat_fraction=0.,useful_auxiliary_boundary_basis=BASIS)
    value.update(changes);return value


def derived(**changes):
    value=dict(**budget(),method=local.DERIVED_ONOFF_METHOD,loss_factors=losses())
    value.update(changes);return value


def modulation(**changes):
    value=dict(method=local.MOD_CORRECTION_METHOD,source_basis=BASIS,minimum_product_basis=BASIS,
        maximum=losses(),minimum_fuel_input_kw=4.,minimum_chimney_loss_on_percent=10.,
        minimum_combustion_efficiency_lhv=.9,minimum_cycling_load_fraction=1.,
        minimum_burner_auxiliary_kw=.04,minimum_blower_auxiliary_kw=.08,
        useful_auxiliary_heat_fraction=0.,auxiliary_utilization_basis=BASIS,available_operation_hours=2.)
    value.update(changes);return value


def mod_generator(**changes):
    value=dict(**budget(required_useful_heat_kwh=12.),method=local.MOD_GENERATOR_METHOD,
        corrections=modulation(),eq69_interpolation='total_ON_losses_contextual_interpretation',
        eq69_interpretation_basis=BASIS,eq61_iteration='Eq37_contextual_interpretation',eq61_interpretation_basis=BASIS)
    value.update(changes);return value


def test_new_photos_bind_additional_derivation_and_preserve_legacy_source():
    out=local.derive_loss_factors(losses())
    p=out['source_provenance']
    assert p['original_norm_sha256']=='e0d5f70ad8668f14d0d49b836f5393b74ffb55cb797b806556895d07ec585ac2'
    assert p['replacement_photo_sha256']=={'printed23':'5bcd2b7750639aeb724da13699b4a9abf4257a25ae520442ba271e599bb4b4e9',
        'printed31':'47ed132b4e21575eddced1b795812ac26c2d1e1aba62b6246c6c4428f780d5c2'}
    assert isinstance(p['repaired_norm_sha256'],str) and len(p['repaired_norm_sha256'])==64
    assert not out['can_issue']


def test_Eq13_14_15_temperature_power_and_off_ventilation_from_independent_numbers():
    v=losses()['ventilation'];v.update(mode='not_interlocked',specific_flow_m3_h_per_kw=10.)
    # (20 + (22-20)*.5)*sqrt(.25)=10.5%; flow100m3/h*.34*20=680W=6.8%of10kW.
    r=losses(temperature_correction_percent_points_per_k=.5,chimney_load_exponent=.5,load_fraction=.25,
        envelope_loss_percent=4.,envelope_location_factor=.5,pilot_loss_percent=1.,combustion_efficiency_lhv=1.04,ventilation=v)
    out=local.derive_loss_factors(r)
    assert out['corrected_chimney_on_loss_percent']==pytest.approx(10.5)
    assert out['corrected_envelope_loss_percent']==2.
    assert out['recovered_condensation_percent']==pytest.approx(4.)
    assert out['corrected_on_loss_percent']==pytest.approx(15.3)
    assert out['corrected_off_loss_percent']==pytest.approx(7.8)
    assert out['ventilation']['heat_loss_w']==680.


def test_interlocked_ventilation_keeps_pilot_but_removes_off_fan_loss():
    v=losses()['ventilation'];v.update(mode='interlocked',specific_flow_m3_h_per_kw=10.)
    out=local.derive_loss_factors(losses(ventilation=v,pilot_loss_percent=1.))
    assert out['corrected_off_loss_percent']==1.
    assert out['corrected_on_loss_percent']==pytest.approx(26.8)


def test_absent_forced_ventilation_does_not_apply_an_unused_summer_temperature_condition():
    v=losses()['ventilation'];v.update(exhaust_temperature_c=20.,outdoor_temperature_c=30.)
    out=local.derive_loss_factors(losses(ventilation=v))
    assert out['ventilation']['heat_loss_w']==0.
    assert out['corrected_on_loss_percent']==20.


def test_derived_ONOFF_nonlinear_chimney_matches_independent_quadratic():
    r=derived(loss_factors=losses(temperature_correction_percent_points_per_k=1.,chimney_load_exponent=1.,
        envelope_loss_percent=4.,envelope_location_factor=.5,pilot_loss_percent=1.))
    # .4 = beta*(.98-.22beta) - .01*(1-beta), no implementation-derived oracle.
    beta=(D('.99')-(D('.99')**2-D(4)*D('.22')*D('.41')).sqrt())/(D(2)*D('.22'))
    out=local.calculate_derived_onoff(r)
    assert out['load_fraction']==pytest.approx(float(beta),abs=1e-11)
    assert out['fuel_input_kwh']==pytest.approx(float(D(20)*beta),abs=1e-10)
    assert abs(out['energy_balance_residual_kwh'])<1e-9
    assert out['cycle_source_book']['iterations']>2
    assert out['corrected_loss_derivation_in_this_module']


def test_derived_capacity_is_at_full_load_and_discloses_unmet_demand():
    r=derived(required_useful_heat_kwh=20.,loss_factors=losses(chimney_load_exponent=.1))
    out=local.calculate_derived_onoff(r)
    assert out['maximum_useful_heat_kwh']==16.
    assert out['useful_heat_delivered_kwh']==16.
    assert out['unmet_useful_heat_kwh']==4.
    assert out['fuel_input_kwh']==pytest.approx(20.,abs=1e-9)


def test_unavailable_generator_and_zero_demand_are_not_8760hour_fuel():
    out=local.calculate_derived_onoff(derived(available_operation_hours=0.))
    assert out['fuel_input_kwh']==out['auxiliary_electricity_kwh']==out['useful_heat_delivered_kwh']==0.
    assert out['unmet_useful_heat_kwh']==8.
    zero=local.calculate_derived_onoff(derived(required_useful_heat_kwh=0.))
    assert zero['fuel_input_kwh']==0.
    # Standby and always-available blower use the actual2h budget, independently of fuel firing.
    assert zero['auxiliary_electricity_kwh']==pytest.approx(.42)


def test_modulation_Eq50_51_rescales_constant_ventilation_and_envelope_to_minimum_input():
    v=losses()['ventilation'];v.update(mode='not_interlocked',specific_flow_m3_h_per_kw=10.)
    m=losses(temperature_correction_percent_points_per_k=.5,chimney_load_exponent=.5,
        envelope_loss_percent=4.,envelope_location_factor=.5,pilot_loss_percent=1.,combustion_efficiency_lhv=1.04,ventilation=v)
    out=local.derive_modulation_corrections(modulation(maximum=m,minimum_cycling_load_fraction=.25,
        minimum_combustion_efficiency_lhv=1.08,minimum_burner_auxiliary_kw=.02,minimum_blower_auxiliary_kw=.04,
        useful_auxiliary_heat_fraction=.8))
    assert out['modulation_ratio']==.4
    assert out['minimum_corrected_chimney_on_loss_percent']==pytest.approx(5.5)
    assert out['minimum_recovered_condensation_percent']==pytest.approx(8.)
    assert out['minimum_corrected_on_loss_percent']==pytest.approx(19.5)
    assert out['minimum_corrected_off_loss_percent']==pytest.approx(19.5)
    assert out['minimum_burner_auxiliary_electricity_kwh']==pytest.approx(.01)
    assert out['minimum_useful_burner_auxiliary_heat_kwh']==pytest.approx(.008)
    assert out['minimum_blower_auxiliary_electricity_kwh']==pytest.approx(.08)
    assert out['minimum_useful_blower_auxiliary_heat_kwh']==pytest.approx(.064)


def test_minimum_ONOFF_regime_fuel_and_auxiliary_budget_matches_independent_circuit():
    out=local.calculate_modulating(mod_generator(required_useful_heat_kwh=4.))
    fuel=D(4)/D('.9');on=fuel/D(4);off=D(2)-on
    assert out['operating_mode']=='ONOFF_at_minimum_input'
    assert out['fuel_input_kwh']==pytest.approx(float(fuel))
    assert out['auxiliary_electricity_kwh']==pytest.approx(float(D('.04')*on+D('.08')*2+D('.01')*off))
    assert abs(out['energy_balance_residual_kwh'])<1e-9


def test_Eq61_literal_print_is_reproduced_only_as_explicit_unclosed_source_variant():
    # Zero useful-auxiliary heat: printed100+(1+0)-10 =>91 instead of90.
    out=local.calculate_modulating(mod_generator(required_useful_heat_kwh=4.,eq61_iteration='literal_100_plus_1'))
    assert out['fuel_input_kwh']==pytest.approx(float(D(4)/D('.91')))
    assert out['energy_balance_reconstructed_useful_heat_kwh']==pytest.approx(float(D(4)*D('.9')/D('.91')))
    assert out['energy_balance_residual_kwh']==pytest.approx(float(D(4)*D('.9')/D('.91')-D(4)))
    assert not out['energy_balance_closed']
    assert not out['eq61_source_interpretation']['formal_erratum_or_Czech_national_resolution_verified']
    assert not out['can_issue']


def test_continuous_modulation_matches_independent_quadratic_and_auxiliary_interpolation():
    # alpha(P)=10+10*(P-4)/6; 6=P*(1-alpha(P)/100) =>P^2-58P+360=0.
    power=(D(58)-D(1924).sqrt())/D(2);mod=(power-D(4))/D(6)
    out=local.calculate_modulating(mod_generator())
    assert out['operating_mode']=='continuous_modulation'
    assert out['fuel_input_kwh']==pytest.approx(float(power*2),abs=1e-10)
    assert out['modulation_factor']==pytest.approx(float(mod),abs=1e-11)
    aux=(D('.04')+D('.06')*mod+D('.08')+D('.12')*mod)*2
    assert out['auxiliary_electricity_kwh']==pytest.approx(float(aux),abs=1e-11)
    assert out['burner_off_hours']==0
    assert abs(out['energy_balance_residual_kwh'])<1e-9


def test_Eq69_symbol_issue_requires_explicit_choice_and_both_variants_remain_visible():
    corrections=modulation(maximum=losses(envelope_loss_percent=2.,envelope_location_factor=1.))
    req=mod_generator(corrections=corrections)
    contextual=local.calculate_modulating(req)
    literal=local.calculate_modulating({**req,'eq69_interpolation':'chimney_only_literal_symbols'})
    expected_context=(D(538)-D(188644).sqrt())/D(14)
    assert contextual['average_fuel_input_kw']==pytest.approx(float(expected_context),abs=1e-10)
    assert contextual['fuel_input_kwh']>literal['fuel_input_kwh']
    assert not contextual['eq69_source_interpretation']['formal_erratum_or_Czech_national_resolution_verified']
    assert abs(contextual['energy_balance_residual_kwh'])<1e-9
    assert abs(literal['selected_Eq69_balance_residual_kwh'])<1e-9
    assert literal['energy_balance_residual_kwh']<-.2
    assert not literal['energy_balance_closed']
    del req['eq69_interpolation']
    with pytest.raises(ValidationError):local.calculate_modulating(req)


def test_minimum_continuous_boundary_and_maximum_capacity_are_continuous():
    low=local.calculate_modulating(mod_generator(required_useful_heat_kwh=7.2))
    high=local.calculate_modulating(mod_generator(required_useful_heat_kwh=7.200001))
    cap=local.calculate_modulating(mod_generator(required_useful_heat_kwh=30.))
    assert low['operating_mode']=='ONOFF_at_minimum_input'
    assert high['operating_mode']=='continuous_modulation'
    assert high['fuel_input_kwh']-low['fuel_input_kwh']<2e-6
    assert cap['fuel_input_kwh']==pytest.approx(20.,abs=1e-9)
    assert cap['useful_heat_delivered_kwh']==16.
    assert cap['unmet_useful_heat_kwh']==14.


def test_fuel_measurement_has_quantity_and_LHV_units_not_useful_output_or_HHV():
    req=dict(source_basis=BASIS,quantity_unit='kg',measured_quantity_per_hour=2.5,
        net_calorific_value_kwh_per_quantity=4.,fuel_energy_basis='net_calorific_value')
    assert local.fuel_input_rating(req)['nominal_fuel_input_kw']==10.
    with pytest.raises(ValidationError):local.fuel_input_rating({**req,'fuel_energy_basis':'gross_calorific_value'})


@pytest.mark.parametrize('change',[{'nominal_fuel_input_kw':True},{'load_fraction':0.},
    {'chimney_loss_on_percent':'20'},{'chimney_load_exponent':-.1},{'combustion_efficiency_lhv':104.},
    {'chimney_loss_basis':'including_condensation'},{'air_temperature_definition':'radiant_room_air'},
    {'actual_air_temperature_c':float('nan')},{'source_basis':None}])
def test_wrong_units_coercions_source_and_temperature_definition_fail_closed(change):
    with pytest.raises((ValidationError,ValueError)):local.derive_loss_factors(losses(**change))


def test_impossible_temperature_correction_and_modulation_bounds_fail_closed():
    with pytest.raises(ValueError):local.derive_loss_factors(losses(actual_air_temperature_c=-20.,temperature_correction_percent_points_per_k=1.))
    with pytest.raises(ValueError):local.derive_modulation_corrections(modulation(minimum_fuel_input_kw=10.))
    with pytest.raises(ValueError):local.calculate_derived_onoff(derived(loss_factors=losses(load_fraction=.5)))
    with pytest.raises(ValueError):local.calculate_modulating(mod_generator(corrections=modulation(available_operation_hours=1.)))
    with pytest.raises(ValueError):local.calculate_modulating(mod_generator(corrections=modulation(useful_auxiliary_heat_fraction=.5)))
    with pytest.raises(ValueError):local.calculate_modulating(mod_generator(corrections=modulation(minimum_cycling_load_fraction=.5)))
    with pytest.raises(ValueError):local.calculate_derived_onoff(derived(available_operation_hours=3.))


def test_calculators_preserve_source_input_objects():
    request=mod_generator();before=deepcopy(request)
    local.calculate_modulating(request)
    assert request==before
