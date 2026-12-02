"""Source-first interval witnesses for the selected EN16798-13 branch."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import json
import math
from pathlib import Path
import sys

import pytest

from backend import penb_cooling_generation as core
from backend import penb_cooling_network as network


OUT = Path(__file__).resolve().parents[1]/'artifacts/penb-four-new-standards-2026-10-28/cooling/generation'
WITNESS_SHA = '8f1ab6e1ea395b024181d4ee7642a7326829d30b5111a5aa6473ba84b47aa879'
WITNESSES = json.loads((OUT/'fraction-witness001.json').read_text())


def basis(label):
    return dict(title='Synthetic source '+label,edition='test-only2026',
        locator='Authored witness '+label,sha256=hashlib.sha256(label.encode()).hexdigest())


def interval(w=None):
    x=(w or WITNESSES['cases'][0])['inputs']
    return dict(method=core.METHOD,method_selection_basis=basis('selection'),system_id='C1',
        role='actual',physical_input_sha256='a'*64,services_sha256='b'*64,
        period_id='2001-test',calendar='hourly_nonleap_local_standard_time_no_DST',
        hour_of_year=1,interval_seconds=3600,network_request_sha256='c'*64,
        compressor=dict(source_basis=basis('product'),performance_basis=basis('EN14511'),
            validity_basis=basis('product-validity'),performance_route='EN14511_nominal_EER_Eq20c',
            heat_rejection='AIR_C_COND',rated_eer=x['rated_eer'],rated_capacity_kw=x['rated_capacity_kw'],
            rated_evaporator_outlet_c=x['rated_outlet_c'],rated_condenser_inlet_c=x['rated_condenser_c'],
            capacity_correction_k=x['capacity_correction_k'],capacity_correction_basis=basis('capacity-correction'),
            minimum_ambient_c=10,maximum_ambient_c=50,minimum_outlet_c=x['lower_outlet_c'],maximum_outlet_c=20,
            minimum_condenser_inlet_c=x['lower_condenser_c'],
            electricity_boundary='product_input_includes_integrated_condenser_fans_and_controls'),
        operating=dict(source_basis=basis('weather'),dispatch_basis=basis('prescribed-assignment'),
            operation_basis=basis('operation-calendar'),ambient_dry_bulb_c=x['ambient_c'],
            required_generator_outlet_c=x['required_outlet_c'],
            assigned_before_operation_kwh=float(F(x['assigned_before_operation_kwh'])),
            assignment_boundary='generator_extraction_before_single_f_op_multiplier_not_delivered_room_energy',
            operation_fraction=float(F(x['operation_fraction'])),free_cooling='absent',heat_reuse='absent',source_count=1),
        auxiliary=dict(source_basis=basis('controls'),ownership_basis=basis('external-ownership'),
            control_powers_kw=[float(F(x['external_control_kw']))],
            controls_operation_fraction=float(F(x['controls_operation_fraction'])),
            boundary='only_external_controls_not_already_in_product_EER',
            external_rejection_device='absent_internal_condenser_fans_in_product_EER',
            external_heat_rejection_distribution='absent'))


def close(actual,target):
    expected=float(F(target))
    assert math.isfinite(actual)
    assert abs(actual-expected) <= 256*sys.float_info.epsilon*max(1.,abs(expected)),(actual,target)


@pytest.fixture(autouse=True)
def no_annual_calculation(monkeypatch):
    from backend import epb_building,penb_systems
    def forbidden(*a,**kw):pytest.fail('An isolated interval must not run or accept the annual thermal/PENB worker.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(penb_systems,'calculate',forbidden)


def test_source_targets_precede_implementation():
    assert hashlib.sha256((OUT/'fraction-witness001.json').read_bytes()).hexdigest()==WITNESS_SHA
    assert WITNESSES['created_before_implementation'] is True
    assert WITNESSES['production_imported'] is False
    assert WITNESSES['production_outputs_used_to_define_targets'] is False


@pytest.mark.parametrize('w',WITNESSES['cases'],ids=lambda w:w['id'])
def test_exact_fraction_targets(w):
    result=core.calculate(interval(w))
    for key,target in w['expected_fraction'].items():close(result[key],target)
    assert abs(result['energy_residual_kwh'])<1e-14
    assert result['credited_recovered_heat_kwh']==0
    assert result['full_generation_controller_accepted'] is False
    assert result['declared_source_facts_authenticated'] is False
    assert result['whole_PENB_accepted'] is False
    assert result['can_issue'] is False


def test_capacity_correction_is_not_inserted_into_nominal_EER_formula():
    c=interval();c['operating']['ambient_dry_bulb_c']=45
    c['operating']['assigned_before_operation_kwh']=6
    before=core.calculate(c)
    c['compressor']['capacity_correction_k']=20
    after=core.calculate(c)
    assert before['maximum_before_operation_kwh']!=after['maximum_before_operation_kwh']
    assert before['eer']==after['eer']


def test_no_hidden_assignment_clipping_or_capacity_controller():
    c=interval();c['operating']['assigned_before_operation_kwh']=10.01
    with pytest.raises(ValueError,match='exceeds Eq9a capacity'):core.calculate(c)


def test_no_double_operation_fraction_or_hour_multiplier():
    r=core.calculate(interval())
    close(r['removed_heat_kwh'],6)
    close(r['compressor_electricity_kwh'],2)
    close(r['external_controls_kwh'],F(1,50))


def test_controls_can_run_while_compressor_is_scheduled_off():
    c=interval();c['operating']['operation_fraction']=0
    r=core.calculate(c)
    assert r['removed_heat_kwh']==r['compressor_electricity_kwh']==0
    close(r['external_controls_kwh'],F(1,50))


def test_explicit_inactive_winter_hour_has_no_fabricated_operating_EER_or_capacity():
    c=interval();c['operating'].update(assigned_before_operation_kwh=0,
        operation_fraction=0,ambient_dry_bulb_c=-15,required_generator_outlet_c=100)
    r=core.calculate(c)
    assert r['phase']=='inactive_external_controls_only'
    assert r['active_performance_evaluated'] is False
    assert r['eer'] is r['maximum_before_operation_kwh'] is r['actual_outlet_c'] is None
    assert r['removed_heat_kwh']==r['compressor_electricity_kwh']==r['rejected_heat_kwh']==0
    close(r['total_electricity_kwh'],F(1,50))


@pytest.mark.parametrize('assigned,operation',[(0,1),(1,0)])
def test_inactive_shortcut_requires_both_explicit_zero_operands(assigned,operation):
    c=interval();c['operating'].update(assigned_before_operation_kwh=assigned,
        operation_fraction=operation,ambient_dry_bulb_c=-15)
    with pytest.raises(ValueError,match='product validity'):core.calculate(c)


@pytest.mark.parametrize('parent,key,value',[
    ('compressor','rated_eer',True),('compressor','rated_eer','3'),
    ('compressor','rated_eer',0),('compressor','rated_capacity_kw',0),
    ('compressor','rated_eer',float('nan')),('compressor','capacity_correction_k',-1),
    ('compressor','rated_evaporator_outlet_c',-273.15),
    ('operating','operation_fraction',1.01),('operating','operation_fraction',False),
    ('operating','assigned_before_operation_kwh',-1),
    ('operating','free_cooling','YES'),('operating','heat_reuse','credited'),
    ('operating','source_count',2),('operating','source_count',True),('compressor','heat_rejection','WET'),
    ('compressor','performance_route','EN14825_part_load_polynomial'),
    ('auxiliary','boundary','controls_already_in_EER'),
    ('auxiliary','external_rejection_device','fan_already_in_product_EER_add_again'),
    ('auxiliary','controls_operation_fraction',-1),
])
def test_rejects_ambiguous_units_invalid_values_and_unimplemented_methods(parent,key,value):
    c=interval();c[parent][key]=value
    with pytest.raises(ValueError):core.calculate(c)


@pytest.mark.parametrize('key,value',[('interval_seconds',1800),('hour_of_year',True),
    ('hour_of_year',0),('role','reference_actual'),('network_request_sha256','not-sha'),
    ('calendar','hourly_DST')])
def test_exact_context_schema(key,value):
    c=interval();c[key]=value
    with pytest.raises(ValueError):core.calculate(c)


@pytest.mark.parametrize('changes',[
    {'ambient_dry_bulb_c':9}, {'ambient_dry_bulb_c':51},
    {'required_generator_outlet_c':21},
])
def test_product_domain_is_source_declared(changes):
    c=interval();c['operating'].update(changes)
    with pytest.raises(ValueError):core.calculate(c)


def request():
    return dict(method=network.METHOD,system_id='C1',source_basis=basis('system'),
        method_selection_basis=basis('network-method'),role='actual',physical_input_sha256='a'*64,
        services_sha256='b'*64,period_id='2001-test',clock_basis=basis('clock'),
        calendar='hourly_nonleap_local_standard_time_no_DST',hour_of_year=1,interval_seconds=3600,
        distribution_count=1,cooling_storage='absent',
        network=dict(kind='water_constant',source_basis=basis('water'),control_basis=basis('CONST'),
            factor_basis=basis('additive-network-factors'),auxiliary_water_heat_basis=basis('heat-to-water'),
            generator_control='CONST',distribution_control='CONST',generator_setpoint_c=7,
            distribution_setpoint_c=7,distribution_loss_factor=.1,distribution_auxiliary_factor=.05,
            auxiliary_to_water_fraction=.4),
        rooms=[dict(zone_id='z1',source_basis=basis('room-thermal'),emission_basis=basis('emission'),
            sensible_need_kwh=6,emission_loss_kwh=.5,emission_auxiliary_kwh=.1)],
        ahus=[dict(ahu_id='V1',source_basis=basis('coil'),required_thermal_kwh=2,
            load_boundary='actual_AHU_cooling_exchange_from_M5_8_not_room_need')])


def bridge_inputs():
    req=request();p=network.prepare(req);c=interval()
    c['network_request_sha256']=p['request_sha256']
    c['operating']['assigned_before_operation_kwh']=p['generator_required_heat_kwh']
    return req,c


@pytest.mark.parametrize('role',['actual','classification','requirement'])
def test_same_interval_network_generation_bridge_with_distinct_roles(role):
    req,c=bridge_inputs();req['role']=c['role']=role
    c['network_request_sha256']=network.prepare(req)['request_sha256']
    r=core.network_response(req,c)
    close(r['generation']['removed_heat_kwh'],F(357,50))
    close(r['generation']['compressor_electricity_kwh'],F(119,50))
    close(r['network']['zone_extracted_kwh']['z1'],F(9,2))
    close(r['network']['AHU_extracted_kwh']['V1'],F(3,2))
    close(r['network']['total_external_electricity_kwh'],F(117,40))
    assert r['exact_interval_composed'] is True
    assert r['annual_PENB_integrated'] is False
    assert r['whole_PENB_accepted'] is False


@pytest.mark.parametrize('key,value',[('role','classification'),('hour_of_year',2),
    ('physical_input_sha256','d'*64),('services_sha256','e'*64),('period_id','other-year'),
    ('network_request_sha256','f'*64)])
def test_bridge_never_retargets_old_results(key,value):
    req,c=bridge_inputs();c[key]=value
    with pytest.raises(ValueError):core.network_response(req,c)


def test_bridge_cannot_accept_a_changed_network_after_prepare():
    req,c=bridge_inputs();req['rooms'][0]['sensible_need_kwh']+=.1
    with pytest.raises(ValueError,match='exact cooling-network request'):core.network_response(req,c)


def test_bridge_no_spare_sink_or_changed_setpoint():
    req,c=bridge_inputs();c['operating']['assigned_before_operation_kwh']=9.8
    with pytest.raises(ValueError,match='exceeds the exact network request'):core.network_response(req,c)
    req,c=bridge_inputs();c['operating']['required_generator_outlet_c']=8
    with pytest.raises(ValueError,match='network request temperature'):core.network_response(req,c)


def test_bridge_refuses_unattainable_temperature_instead_of_accepting_energy_ratio():
    req,c=bridge_inputs();req['network']['generator_setpoint_c']=4
    c['network_request_sha256']=network.prepare(req)['request_sha256']
    c['operating']['required_generator_outlet_c']=4
    with pytest.raises(ValueError,match='warmer than the requested'):core.network_response(req,c)


def test_inactive_zero_request_bridge_preserves_external_controls_only():
    req,c=bridge_inputs()
    for room in req['rooms']:
        room.update(sensible_need_kwh=0,emission_loss_kwh=0,emission_auxiliary_kwh=0)
    req['ahus'][0]['required_thermal_kwh']=0
    c['network_request_sha256']=network.prepare(req)['request_sha256']
    c['operating'].update(assigned_before_operation_kwh=0,operation_fraction=0,ambient_dry_bulb_c=-15)
    r=core.network_response(req,c)
    close(r['network']['total_external_electricity_kwh'],F(1,50))
    assert r['network']['zone_extracted_kwh']['z1']==0
    assert r['generation']['eer'] is None


def test_no_mutation_of_inputs_or_old_method():
    req,c=bridge_inputs();before=deepcopy((req,c));core.network_response(req,c)
    assert (req,c)==before
