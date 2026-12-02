"""Independent analytical/source-contract witnesses; no annual PDE or vendors."""
from copy import deepcopy
from decimal import Decimal as D
import pytest
from pydantic import ValidationError
from backend import penb_emission15316 as emission

BASIS=dict(title='Synthetic source-labelled component witness, not a real product',
    edition='2026-10-29',locator='Independent decimal equation witness',sha256='a'*64)


def corrections(**changes):
    data=dict(source_basis=BASIS,stratification_k=.5,control_accuracy_k=.7,
        control_source='certified_product_CA',radiation_k=0.,hydraulic_imbalance_k=.2,
        room_automation_k=-.1,embedded_k=.4,intermittent_emitter_k=0.,intermittent_control_k=0.)
    data.update(changes)
    return data


def request(**changes):
    data=dict(method='CSN-EN15316-2:2018-hourly-heating-Eq16-29',source_basis=BASIS,
        zone_id='Z1',role='actual',period_id='test-two-hours',base_m2_input_sha256='1'*64,
        hours=[1,2],original_heating_setpoint_c=[20.,20.],corrections=corrections(),
        nominal_useful_output_kw=2.,convective_fraction=.4,convective_fraction_basis=BASIS)
    data.update(changes)
    return data


def ports(r):
    p=emission.prepare_hourly_setpoint(r)
    common=dict(source_basis=BASIS,zone_id='Z1',role='actual',period_id='test-two-hours',hours=[1,2])
    return [dict(**common,physical_input_sha256='1'*64,applied_adjustment_sha256=None,heating_output_kwh=[1.,2.]),
        dict(**common,physical_input_sha256='2'*64,applied_adjustment_sha256=p['request_sha256'],heating_output_kwh=[1.2,2.4])]


def test_hourly_temperature_uses_only_eq17_terms():
    r=request(corrections=corrections(embedded_k=10.,intermittent_emitter_k=20.,intermittent_control_k=5.))
    p=emission.prepare_hourly_setpoint(r)
    assert p['heating_setpoint_c']==pytest.approx([21.3,21.3])
    assert p['convective_fraction']==.4
    assert p['requires_new_M2_calculation']


def test_complete_hourly_independent_embedded_heat_and_capacity_witness():
    r=request();a,b=ports(r)
    out=emission.complete_hourly(r,a,b,outdoor_temperature_c=[0.,5.])
    # Decimal physics, independently reduced from two source response vectors.
    expected=[D('1.2')+D('1.2')*D('.4')/D('21.3'),D(2)+D(2)*D('.4')/D('16.3')]
    assert [h['required_emission_input_kwh'] for h in out['hourly']]==pytest.approx(list(map(float,expected)))
    assert out['totals']['capacity_shortfall_kwh']==pytest.approx(.4)
    assert out['totals']['emission_loss_kwh']==pytest.approx(float(sum(expected)-D(3)))
    assert out['totals']['required_emission_input_kwh']==pytest.approx(float(sum(expected)))
    assert not out['can_issue']


@pytest.mark.parametrize('port,field,value',[(0,'zone_id','foreign'),(1,'role','classification'),
    (1,'period_id','foreign'),(1,'hours',[2,3]),(0,'physical_input_sha256','3'*64),
    (1,'applied_adjustment_sha256','4'*64),(1,'physical_input_sha256','1'*64)])
def test_foreign_source_or_clock_cannot_substitute_for_second_M2(port,field,value):
    r=request();a,b=ports(r);v=[a,b];v[port][field]=value
    with pytest.raises(ValueError):emission.complete_hourly(r,*v,outdoor_temperature_c=[0.,5.])


def test_hourly_foreign_outdoor_and_embedded_denominator_fail_closed():
    r=request();a,b=ports(r)
    with pytest.raises(ValueError):emission.complete_hourly(r,a,b,outdoor_temperature_c=[0.])
    with pytest.raises(ValueError):emission.complete_hourly(r,a,b,outdoor_temperature_c=[21.3,25.])


def test_period_heating_is_distinct_monthly_equation_not_second_M2_proxy():
    c=corrections(stratification_k=1.,control_accuracy_k=1.,radiation_k=0.,
        hydraulic_imbalance_k=0.,room_automation_k=0.,embedded_k=.5)
    r=dict(method='CSN-EN15316-2:2018-monthly-or-annual-heating-Eq1-15',source_basis=BASIS,
        corrections=c,initial_indoor_temperature_c=20.,mean_outdoor_temperature_c=5.,
        useful_heat_out_kwh=1000.,interval_hours=744.,auxiliaries=[])
    out=emission.calculate_period(r)
    assert out['emission_loss_kwh']==pytest.approx(float(D(1000)*D('2.5')/D('17.5')))
    assert out['equivalent_efficiency']==pytest.approx(.875)
    assert not out['hourly_method_used']


def test_source_selected_B2_rows_and_certification_are_not_guessed():
    values=emission.radiator_B2_values(room_height_m=2.7,controller='PI',certified_product=True,
        mean_water_minus_reference_air_k=30.,location='outside_opaque_wall',selection_basis=BASIS)
    assert values['stratification_k']==pytest.approx(.8)
    assert values['selected_control_accuracy_k']==.7
    assert not values['national_table_choice_verified']
    with pytest.raises(ValueError):emission.radiator_B2_values(room_height_m=4.1,controller='PI',certified_product=True,
        mean_water_minus_reference_air_k=30.,location='outside_opaque_wall',selection_basis=BASIS)


def test_high_room_equations_and_negative_radiant_delta_are_preserved():
    assert emission.stratification_high_room(8.,.4)==pytest.approx(.725)
    assert emission.radiant_high_room(10.,.55,70.)==pytest.approx(-.66)
    with pytest.raises(ValueError):emission.stratification_high_room(3.,.4)


def test_auxiliary_devices_are_owned_and_runtime_is_not_duplicated():
    a=dict(id='fan',source_basis=BASIS,power_w=20.,count=2,operation_hours=.5,owner='emission_fan')
    assert emission.auxiliary_energy([a],interval_hours=1.)==.02
    with pytest.raises(ValueError):emission.auxiliary_energy([a,a],interval_hours=1.)
    with pytest.raises(ValueError):emission.auxiliary_energy([a],interval_hours=.25)


@pytest.mark.parametrize('field,value',[('hours',[1.,2]),('original_heating_setpoint_c',['20',20.]),
    ('nominal_useful_output_kw',True),('convective_fraction',float('nan'))])
def test_no_coerced_physical_or_clock_operands(field,value):
    with pytest.raises(ValidationError):emission.HourlySetpointRequest.model_validate(request(**{field:value}))
