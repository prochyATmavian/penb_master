"""Current-source contradiction diagnostics, not heat-pump acceptance tests."""
import json
import pytest
from backend import penb_heat_pump as hp
from test_penb_heat_pump import profile,BASIS


def diagnostic(**updates):
    values=dict(scope='source_conflict_only_dedicated_heating_zero_aux',source_basis=BASIS,
        method_review_basis=BASIS,full_load_output_kw=6,full_load_cop=3,
        minimum_continuous_load_ratio=1,required_output_kwh=3,calculation_interval_h=1,
        included_auxiliary_kw=0,external_auxiliary_kw=0,
        equivalent_cycle_time_s=0,emission_time_constant_s=1920)
    return hp.cycling_source_diagnostic(hp.CyclingSourceDiagnostic(**{**values,**updates}))


@pytest.mark.parametrize('demand,expected_literal,expected_cop,ratio',[
    (1.5,1/8,12,1/4),(3,1/2,6,1/2),(4.5,9/8,4,3/4),
])
def test_zero_aux_zero_cycle_limit_proves_second_time_scaling(demand,expected_literal,expected_cop,ratio):
    r=diagnostic(required_output_kwh=demand)
    assert r['heating_allocation_h']==ratio
    assert r['load_ratio']==ratio
    assert r['literal_equation_combination']['electric_input_kwh']==pytest.approx(expected_literal)
    assert r['literal_equation_combination']['cop']==pytest.approx(expected_cop)
    assert r['witnesses']['double_time_scaling_without_cycle_loss']
    assert r['witnesses']['literal_to_constant_cop_input_ratio']==pytest.approx(ratio)
    alternative=r['unaccepted_interval_average_hypothesis']
    assert alternative['electric_input_kwh']==pytest.approx(demand/3)
    assert alternative['cop']==pytest.approx(3) and not alternative['accepted']
    assert not r['accepted_normative_method'] and not r['production_method_enabled']


@pytest.mark.parametrize('demand,expected_input,expected_cop',[(0,0,None),(6,2,3)])
def test_zero_and_full_load_limits_do_not_hide_partial_load_conflict(demand,expected_input,expected_cop):
    r=diagnostic(required_output_kwh=demand)
    assert r['literal_equation_combination']['electric_input_kwh']==expected_input
    assert r['literal_equation_combination']['cop']==expected_cop
    assert not r['witnesses']['double_time_scaling_without_cycle_loss']
    assert not r['full_czech_penb_validated'] and not r['can_issue']
    json.dumps(r,allow_nan=False)


def test_shorter_calculation_interval_uses_source_time_definition():
    r=diagnostic(required_output_kwh=1.5,calculation_interval_h=.5)
    assert r['heating_allocation_h']==.25 and r['load_ratio']==.5
    assert r['literal_equation_combination']['electric_input_kwh']==pytest.approx(.25)
    assert r['unaccepted_interval_average_hypothesis']['electric_input_kwh']==pytest.approx(.5)


def test_onoff_polynomial_has_zero_endpoints_but_time_definition_is_unresolved():
    partial=diagnostic(equivalent_cycle_time_s=120)
    # P100=2 kW; ratio tau=1/16; LR=.5: extra power-like term=1/32.
    assert partial['cycling_power_like_term']==pytest.approx(1/32)
    assert partial['literal_equation_combination']['electric_input_kwh']==pytest.approx(33/64)
    assert partial['unaccepted_interval_average_hypothesis']['electric_input_kwh']==pytest.approx(33/32)
    assert partial['power_dimension_used_only_for_diagnostic_arithmetic']
    for demand in [0,6]:
        assert diagnostic(required_output_kwh=demand,equivalent_cycle_time_s=120)['cycling_power_like_term']==0


def test_inverter_minimum_polynomial_conflict_is_preserved_separately():
    r=diagnostic(required_output_kwh=1.5,minimum_continuous_load_ratio=.25,equivalent_cycle_time_s=120)
    assert r['cycling_power_like_term']==pytest.approx(3/512)
    assert r['witnesses']['inverter_minimum_cycle_increment_nonzero']
    assert not r['accepted_normative_method']


@pytest.mark.parametrize('updates',[
    {'included_auxiliary_kw':.1},{'external_auxiliary_kw':.1},
    {'emission_time_constant_s':0},{'equivalent_cycle_time_s':-1},
    {'required_output_kwh':6.1},{'calculation_interval_h':0},
])
def test_diagnostic_requires_explicit_supported_control_limit(updates):
    with pytest.raises(ValueError):diagnostic(**updates)


def test_production_cycling_stays_disabled_and_old_modulation_is_unchanged():
    with pytest.raises(ValueError):profile(minimum_continuous_load_ratio=1,included_auxiliary_kw=0)
    with pytest.raises(ValueError,match='cyklování'):hp.evaluate(profile(),[.5])
    result=hp.evaluate(profile(),[3])
    assert result['electricity_input_kwh'][0]==pytest.approx(17/18)
    assert not result['part_load_cycling_implemented']
