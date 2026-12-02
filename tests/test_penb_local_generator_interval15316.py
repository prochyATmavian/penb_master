"""Independent conservation and polynomial witnesses for nonzero auxiliaries.

The literal-print diagnostics are tested as diagnostics; they are not the
oracle for the physically conserved main energy ports. No annual solver.
"""
from copy import deepcopy
from decimal import Decimal as D
import hashlib,json
from pathlib import Path
import pytest
from pydantic import ValidationError
from backend import penb_local_generation15316 as local

BASIS=dict(title='Synthetic independent local-generator energy/time witness',edition='2026-10-29',
    locator='LHV fuelkW, auxiliary electrickW and independently solved heat-balance polynomial',sha256='e'*64)


def loss(**changes):
    value=dict(method=local.LOSS_METHOD,source_basis=BASIS,product_basis=BASIS,operating_basis=BASIS,
        equipment_kind='air_heater',fuel_energy_basis='net_calorific_value',nominal_fuel_input_kw=10.,
        chimney_loss_on_percent=20.,chimney_loss_basis='sensible_only_excluding_condensation',
        actual_air_temperature_c=20.,test_air_temperature_c=20.,air_temperature_definition='air_heater_inlet_air',
        temperature_correction_percent_points_per_k=0.,chimney_load_exponent=0.,load_fraction=1.,
        envelope_loss_percent=0.,envelope_location_factor=0.,pilot_loss_percent=1.,combustion_efficiency_lhv=.9,
        ventilation=dict(source_basis=BASIS,mode='flue_connected_none',specific_flow_m3_h_per_kw=0.,
            exhaust_temperature_c=20.,outdoor_temperature_c=0.,allocation='generator_only_not_duplicated_in_M2'))
    value.update(changes);return value


def profile(**changes):
    value=dict(method=local.PROFILE_METHOD,system_id='local-air01',source_basis=BASIS,fuel_carrier='gas',
        control='on_off',loss_factors=loss(),burner_auxiliary_kw=.1,blower_auxiliary_kw=.2,standby_auxiliary_kw=.01,
        useful_auxiliary_heat_fraction=.8,useful_auxiliary_boundary_basis=BASIS,minimum=None,
        formula_policy=dict(source_basis=BASIS,energy_balance='fuel_plus_utilized_auxiliary',
            modulation_losses='total_corrected_ON_endpoints',include_literal_diagnostics=True))
    value.update(changes);return value


def minimum(**changes):
    value=dict(source_basis=BASIS,fuel_input_kw=4.,chimney_loss_on_percent=10.,combustion_efficiency_lhv=.9,
        burner_auxiliary_kw=.04,blower_auxiliary_kw=.08)
    value.update(changes);return value


def interval(**changes):
    value=dict(profile=profile(),operating_basis=BASIS,zone_id='Z1',role='actual',hour_of_year=17,
        demand_port_sha256='a'*64,required_useful_heat_kwh=4.,interval_hours=1.,available_operation_hours=1.,
        actual_air_temperature_c=20.,outdoor_temperature_c=0.,exhaust_temperature_c=20.)
    value.update(changes);return value


def assert_conserved(out):
    p=out['ports']
    independent=p['fuel_input_kwh']+p['auxiliary_electricity_kwh']-p['useful_heat_delivered_kwh']-p['excess_heat_kwh']-p['thermal_loss_kwh']-p['unrecovered_auxiliary_energy_kwh']
    assert abs(independent)<1e-9
    assert abs(p['energy_balance_residual_kwh'])<1e-9
    assert p['additional_zone_gain_kwh']==p['excess_heat_kwh']
    assert p['recoverable_heat_kwh']==0.
    assert out['useful_auxiliary_heat_already_in_delivered_output']
    assert out['physical_energy_balance_closed']
    assert not out['formal_standard_interpretation_verified']
    assert not out['can_issue']


def test_nonzero_burner_blower_standby_heat_matches_independent_linear_balance():
    # Q=10[.8b-.01(1-b)]+.8[.1b+.2+.01(1-b)]=8.172b+.068.
    beta=(D(4)-D('.068'))/D('8.172')
    out=local.calculate_interval(interval());p=out['ports']
    assert out['load_or_modulation_fraction']==pytest.approx(float(beta),abs=1e-11)
    assert p['fuel_input_kwh']==pytest.approx(float(10*beta),abs=1e-10)
    assert p['auxiliary_electricity_kwh']==pytest.approx(float(D('.09')*beta+D('.21')),abs=1e-11)
    assert p['useful_auxiliary_heat_kwh']==pytest.approx(p['auxiliary_electricity_kwh']*.8)
    assert p['useful_heat_delivered_kwh']==pytest.approx(4.,abs=1e-10)
    assert p['unmet_useful_heat_kwh']==0.
    assert out['source_equation_issues_applied']==[37]
    assert_conserved(out)


def test_literal_Eq37_nonzero_auxiliary_result_is_visible_but_does_not_drive_main_ports():
    out=local.calculate_interval(interval());diag=out['printed_formula_diagnostics']['Eq37']
    # Printed iteration: b(81+2b)=39.32+.08b.
    literal_beta=(-D('80.92')+(D('80.92')**2+4*D(2)*D('39.32')).sqrt())/D(4)
    assert diag['load_fraction']==pytest.approx(float(literal_beta),abs=1e-10)
    assert abs(diag['physical_balance_residual_kwh'])>1e-4
    assert out['ports']['fuel_input_kwh']!=pytest.approx(diag['fuel_input_kwh'],abs=1e-4)
    assert_conserved(out)


def test_nonlinear_chimney_with_utilized_auxiliary_heat_matches_independent_quadratic():
    # AlphaON=22b+2%; Q=9.972b-2.2b^2+.068.
    l=loss(chimney_loss_on_percent=22.,chimney_load_exponent=1.,envelope_loss_percent=4.,envelope_location_factor=.5)
    b=(D('9.972')-(D('9.972')**2-4*D('2.2')*D('3.932')).sqrt())/(2*D('2.2'))
    out=local.calculate_interval(interval(profile=profile(loss_factors=l)))
    assert out['load_or_modulation_fraction']==pytest.approx(float(b),abs=1e-10)
    assert out['ports']['fuel_input_kwh']==pytest.approx(float(10*b),abs=1e-9)
    assert_conserved(out)


def test_blower_and_standby_useful_heat_without_burner_heat_is_unambiguous_Eq37_case():
    out=local.calculate_interval(interval(profile=profile(burner_auxiliary_kw=0.)))
    expected=(D(4)-D('.068'))/D('8.092')
    assert out['load_or_modulation_fraction']==pytest.approx(float(expected),abs=1e-10)
    assert out['source_equation_issues_applied']==[]
    assert out['all_applied_formulas_unambiguous_in_supplied_source']
    assert abs(out['printed_formula_diagnostics']['Eq37']['physical_balance_residual_kwh'])<1e-9
    assert_conserved(out)


def test_auxiliary_heat_above_zero_load_is_reported_as_excess_not_discarded_or_credited_twice():
    out=local.calculate_interval(interval(required_useful_heat_kwh=0.,profile=profile(loss_factors=loss(pilot_loss_percent=0.))))
    p=out['ports']
    assert p['fuel_input_kwh']==0.
    assert p['auxiliary_electricity_kwh']==pytest.approx(.21)
    assert p['useful_auxiliary_heat_kwh']==pytest.approx(.168)
    assert p['excess_heat_kwh']==pytest.approx(.168)
    assert p['unrecovered_auxiliary_energy_kwh']==pytest.approx(.042)
    assert p['useful_heat_delivered_kwh']==0.
    assert out['printed_formula_diagnostics']['Eq37']['status']=='not_evaluated_zero_output_or_availability'
    assert_conserved(out)


@pytest.mark.parametrize('control',['on_off','modulating'])
def test_warm_hour_signed_ventilation_and_auxiliary_heat_are_conserved_without_summer_blocker(control):
    l=loss();l['ventilation'].update(mode='not_interlocked',specific_flow_m3_h_per_kw=10.)
    prof=profile(control=control,minimum=minimum() if control=='modulating' else None,loss_factors=l)
    out=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=0.,outdoor_temperature_c=30.,exhaust_temperature_c=20.))
    # 100m3/h*.34Wh/m3K*(-10K)=-340W, less the10kW*1%pilot loss =>240Whambientgain.
    expected=.24+.8*((.2 if control=='on_off' else .08)+.01)
    assert out['ports']['fuel_input_kwh']==0.
    assert out['ports']['thermal_loss_kwh']==pytest.approx(-.24)
    assert out['ports']['additional_zone_gain_kwh']==pytest.approx(expected)
    assert_conserved(out)


def test_capacity_includes_utilized_auxiliary_heat_and_actual_available_time():
    out=local.calculate_interval(interval(required_useful_heat_kwh=20.,available_operation_hours=.5))
    p=out['ports']
    assert out['burner_on_hours']==.5
    assert p['maximum_useful_heat_kwh']==pytest.approx(4.12)
    assert p['useful_heat_delivered_kwh']==pytest.approx(4.12)
    assert p['unmet_useful_heat_kwh']==pytest.approx(15.88)
    assert p['fuel_input_kwh']==5.
    assert_conserved(out)


def test_unavailable_hour_has_no_8760hour_fuel_auxiliary_or_phantom_corrections():
    out=local.calculate_interval(interval(available_operation_hours=0.,required_useful_heat_kwh=2.))
    p=out['ports']
    assert p['fuel_input_kwh']==p['auxiliary_electricity_kwh']==p['maximum_useful_heat_kwh']==0.
    assert p['unmet_useful_heat_kwh']==2.
    assert out['operating_mode']=='unavailable'
    assert_conserved(out)


def test_minimum_modulating_ONOFF_nonzero_auxiliary_matches_independent_linear_balance():
    # Pmin4, alphaON10%, alphaOFF2.5%: Q=3.724b-.028.
    req=interval(profile=profile(control='modulating',minimum=minimum()),required_useful_heat_kwh=2.)
    out=local.calculate_interval(req);b=(D(2)+D('.028'))/D('3.724')
    assert out['operating_mode']=='ONOFF_at_minimum_input'
    assert out['load_or_modulation_fraction']==pytest.approx(float(b),abs=1e-10)
    assert out['ports']['fuel_input_kwh']==pytest.approx(float(4*b),abs=1e-9)
    assert out['source_equation_issues_applied']==[61]
    diag=out['printed_formula_diagnostics']['Eq61']
    assert abs(diag['physical_balance_residual_kwh'])>1e-3
    assert_conserved(out)


def test_continuous_modulation_nonzero_auxiliary_matches_independent_quadratic():
    # Aux=.03P, utilized=.024P; Q=(29/30+.024)P-P^2/60.
    power=(D('59.44')-(D('59.44')**2-4*D(360)).sqrt())/2
    req=interval(profile=profile(control='modulating',minimum=minimum()),required_useful_heat_kwh=6.)
    out=local.calculate_interval(req);p=out['ports']
    assert out['operating_mode']=='continuous_modulation'
    assert p['fuel_input_kwh']==pytest.approx(float(power),abs=1e-9)
    assert p['auxiliary_electricity_kwh']==pytest.approx(float(D('.03')*power),abs=1e-10)
    assert out['source_equation_issues_applied']==[]
    assert abs(out['printed_formula_diagnostics']['Eq69_70']['physical_balance_residual_kwh'])<1e-9
    assert_conserved(out)


def test_modulation_envelope_losses_and_nonzero_auxiliary_close_with_separate_literal_residual():
    # Total alphaMIN15%,MAX22%; Q=(269/300+.024)P-7P^2/600.
    power=(D('552.4')-(D('552.4')**2-4*D(7)*D(3600)).sqrt())/(2*D(7))
    req=interval(profile=profile(control='modulating',minimum=minimum(),loss_factors=loss(envelope_loss_percent=2.,envelope_location_factor=1.)),required_useful_heat_kwh=6.)
    out=local.calculate_interval(req)
    assert out['ports']['fuel_input_kwh']==pytest.approx(float(power),abs=1e-9)
    assert out['source_equation_issues_applied']==[69]
    assert out['printed_formula_diagnostics']['Eq69_70']['physical_balance_residual_kwh']<-.1
    assert_conserved(out)


def test_minimum_and_maximum_modulation_boundaries_are_continuous_with_auxiliary_heat():
    prof=profile(control='modulating',minimum=minimum())
    minimum_heat=3.6+.8*(.04+.08)
    low=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=minimum_heat))
    high=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=minimum_heat+1e-6))
    cap=local.calculate_interval(interval(profile=prof,required_useful_heat_kwh=20.))
    assert low['operating_mode']=='ONOFF_at_minimum_input'
    assert high['operating_mode']=='continuous_modulation'
    assert high['ports']['fuel_input_kwh']-low['ports']['fuel_input_kwh']<2e-6
    assert cap['ports']['fuel_input_kwh']==10.
    assert cap['ports']['useful_heat_delivered_kwh']==pytest.approx(8.24)
    assert_conserved(low);assert_conserved(high);assert_conserved(cap)


def test_condensation_signed_loss_and_auxiliary_heat_do_not_duplicate_latent_gain():
    req=interval(profile=profile(loss_factors=loss(chimney_loss_on_percent=3.,combustion_efficiency_lhv=1.05,pilot_loss_percent=0.)),required_useful_heat_kwh=8.)
    out=local.calculate_interval(req)
    assert out['ports']['thermal_loss_kwh']<0.
    assert out['ports']['fuel_energy_basis']=='net_calorific_value'
    assert_conserved(out)


def test_clock_zone_role_and_physical_weather_operands_are_bound_to_current_input_hash():
    req=interval();before=deepcopy(req)
    first=local.calculate_interval(req)
    second=local.calculate_interval({**req,'hour_of_year':18,'role':'classification','demand_port_sha256':'b'*64})
    assert first['profile_sha256']==second['profile_sha256']
    assert first['input_sha256']!=second['input_sha256']
    assert second['hour_of_year']==18 and second['role']=='classification' and second['zone_id']=='Z1'
    assert second['demand_port_sha256']=='b'*64
    assert req==before
    temp=local.calculate_interval(interval(profile=profile(loss_factors=loss(temperature_correction_percent_points_per_k=.5)),actual_air_temperature_c=24.))
    assert temp['loss_source_book']['nominal']['corrected_chimney_on_loss_percent']==22.


def test_provenance_research_hash_matches_the_frozen_primary_record_and_no_normative_unlock():
    p=Path('artifacts/penb-local-cold-closure-2026-10-29/local001/primary-research001.json')
    source=local.calculate_interval(interval())['source_provenance']
    assert source['interpretation_research_sha256']==hashlib.sha256(p.read_bytes()).hexdigest()
    assert source['repaired_norm_sha256']==local.REPAIRED_SOURCE_SHA256
    assert not json.loads(p.read_text())['primary_foreign_full_equations_61_and_69_read']
    assert local.contract()['physical_nonzero_auxiliary_coupling_implemented']
    assert not local.contract()['formal_normative_interpretation_verified']


@pytest.mark.parametrize('change',[{'interval_hours':2.},{'interval_hours':True},{'available_operation_hours':1.1},
    {'hour_of_year':1.},{'hour_of_year':0},{'required_useful_heat_kwh':True},{'outdoor_temperature_c':'0'},
    {'demand_port_sha256':'not-a-hash'},{'operating_basis':None}])
def test_invalid_interval_units_clock_and_source_fail_closed(change):
    with pytest.raises((ValueError,ValidationError)):local.calculate_interval(interval(**change))


def test_no_unsourced_profile_regimes_or_silent_equation_policy_defaults():
    with pytest.raises(ValueError):local.LocalGeneratorProfile.model_validate(profile(control='modulating'))
    with pytest.raises(ValueError):local.LocalGeneratorProfile.model_validate(profile(minimum=minimum()))
    with pytest.raises(ValueError):local.LocalGeneratorProfile.model_validate(profile(control='modulating',minimum=minimum(fuel_input_kw=10.)))
    with pytest.raises(ValueError):local.LocalGeneratorProfile.model_validate(profile(useful_auxiliary_heat_fraction=80.))
    bad=profile();bad['formula_policy'].pop('modulation_losses')
    with pytest.raises(ValueError):local.LocalGeneratorProfile.model_validate(bad)
    with pytest.raises(ValueError):local.calculate_interval(interval(profile=profile(loss_factors=loss(chimney_loss_on_percent=90.,chimney_load_exponent=1.),burner_auxiliary_kw=0.,blower_auxiliary_kw=0.,standby_auxiliary_kw=0.)))


def test_literal_diagnostics_can_be_disabled_without_changing_conserved_physics():
    req=interval();off=deepcopy(req);off['profile']['formula_policy']['include_literal_diagnostics']=False
    first=local.calculate_interval(req);second=local.calculate_interval(off)
    assert first['ports']==second['ports']
    assert second['printed_formula_diagnostics']=={}
