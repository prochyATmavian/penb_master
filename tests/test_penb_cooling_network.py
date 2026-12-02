"""Selected source-first EN16798-9 hourly network witnesses, no annual solve."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import json
import math
from pathlib import Path
import sys

import pytest

from backend import penb_cooling_network as core


OUT = Path(__file__).resolve().parents[1]/'artifacts/penb-four-new-standards-2026-10-28/cooling/general'
WITNESS_SHA = '32406aa28dfc8531662a30369996fd96f55d9a84f4442f99b9a00dd789b3f5c6'
WITNESSES = json.loads((OUT/'fraction-witness001.json').read_text())


def basis(label):
    return dict(title='Authored synthetic '+label,edition='test-only2026',
        sha256=hashlib.sha256(label.encode()).hexdigest(),locator='Source-first witness '+label)


def request(case=None):
    w=case or WITNESSES['cases'][0]
    inputs=w['inputs']
    network=dict(kind=w['system'],source_basis=basis('equipment'),control_basis=basis('control'))
    if network['kind']=='water_constant':
        network.update(generator_control='CONST',distribution_control='CONST',
            generator_setpoint_c=float(F(inputs['generator_outlet_c'])),
            distribution_setpoint_c=float(F(inputs['distribution_flow_c'])),
            factor_basis=basis('declared-additive-factors'),auxiliary_water_heat_basis=basis('aux-water'),
            **{k:float(F(inputs[k])) for k in ('distribution_loss_factor',
                'distribution_auxiliary_factor','auxiliary_to_water_fraction')})
    elif network['kind']=='direct_expansion_room':
        network['room_cooling_setpoint_c']=float(F(inputs['room_setpoint_c']))
    else:
        network['ahu_supply_required_c']=float(F(inputs['ahu_supply_required_c']))
    rooms=[dict(zone_id=z,source_basis=basis('room-'+z),emission_basis=basis('emission-'+z),
        sensible_need_kwh=float(F(q)),emission_loss_kwh=float(F(inputs['room_emission_loss_kwh'][z])),
        emission_auxiliary_kwh=float(F(inputs['room_auxiliary_kwh'][z])))
        for z,q in inputs['room_need_kwh'].items()]
    ahus=[dict(ahu_id=z,source_basis=basis('AHU-'+z),required_thermal_kwh=float(F(q)),
        load_boundary='actual_AHU_cooling_exchange_from_M5_8_not_room_need')
        for z,q in inputs['ahu_required_kwh'].items()]
    return dict(method=core.METHOD,system_id='C1',source_basis=basis('system'),
        method_selection_basis=basis('method1-selected'),role='actual',
        physical_input_sha256='a'*64,services_sha256='b'*64,period_id='2001-test',
        clock_basis=basis('clock'),calendar='hourly_nonleap_local_standard_time_no_DST',
        hour_of_year=1,interval_seconds=3600,distribution_count=1,cooling_storage='absent',
        network=network,rooms=rooms,ahus=ahus)


def response(c,case=None):
    w=case or WITNESSES['cases'][0]
    prepared=core.prepare(c)
    return dict(**prepared['context'],source_basis=basis('external-generator-result'),
        generation_method='test-source-result-not-performance-proof',
        request_sha256=prepared['request_sha256'],
        generator_removed_heat_kwh=float(F(w['inputs']['generator_removed_heat_kwh'])),
        generator_electricity_kwh=float(F(w['inputs']['generator_electricity_kwh'])),
        external_generation_auxiliary_kwh=float(F(w['inputs']['generator_external_auxiliary_kwh'])),
        electricity_boundary='generation_only_excludes_emission_and_distribution_auxiliaries',
        generation_auxiliary_boundary='external_generation_auxiliary_is_not_in_generator_electricity')


def close(actual,wanted):
    expected=float(F(wanted))
    assert math.isfinite(actual)
    assert abs(actual-expected)<=256*sys.float_info.epsilon*max(1.,abs(expected)),(actual,wanted)


@pytest.fixture(autouse=True)
def no_building_or_service_run(monkeypatch):
    from backend import epb_building,penb_systems
    def forbidden(*a,**kw):pytest.fail('This isolated network must never run annual thermal or main service calculations.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(penb_systems,'calculate',forbidden)


def test_targets_precede_production_and_remain_immutable():
    assert hashlib.sha256((OUT/'fraction-witness001.json').read_bytes()).hexdigest()==WITNESS_SHA
    assert WITNESSES['created_before_implementation'] is True
    assert WITNESSES['production_imported'] is False
    assert WITNESSES['production_outputs_used_to_define_targets'] is False


@pytest.mark.parametrize('w',WITNESSES['cases'],ids=lambda row:row['id'])
def test_exact_independent_fraction_network(w):
    c=request(w);r=core.complete(c,response(c,w));target=w['expected_fraction']
    for key in ('base_heat_kwh','distribution_loss_kwh','distribution_auxiliary_kwh',
            'auxiliary_heat_to_water_kwh','generator_required_heat_kwh','allocation_ratio',
            'total_external_electricity_kwh'):
        close(r[key],target[key])
    for output,target_key in [('zone_extracted_kwh','zone_extracted_kwh'),('AHU_extracted_kwh','ahu_extracted_kwh')]:
        assert set(r[output])==set(target[target_key])
        for key,value in target[target_key].items():close(r[output][key],value)
    assert r['generation_request_result_bound'] is True
    assert r['full_hourly_thermal_service_accepted'] is False
    assert r['zone_temperature_or_AHU_outlet_prediction_verified'] is False
    assert r['can_issue'] is False


def test_water_factor_is_additive_not_an_inverse_distribution_efficiency():
    r=core.prepare(request())
    close(r['generator_required_heat_kwh'],'91/10')
    assert r['generator_required_heat_kwh']!=pytest.approx(8/.9)
    close(r['distribution_auxiliary_kwh'],'2/5')
    close(r['auxiliary_heat_to_water_kwh'],'3/10')


@pytest.mark.parametrize('index,expected',[(0,7.),(3,26.),(4,16.)])
def test_required_temperature_is_the_selected_boundary(index,expected):
    prepared=core.prepare(request(WITNESSES['cases'][index]))
    assert prepared['generator_required_outlet_c']==expected
    if index==0:assert prepared['distribution_required_flow_c']==8.
    else:assert prepared['distribution_required_flow_c'] is None


def test_generator_electricity_is_not_derived_or_multiplied_again():
    c=request();s=response(c);s['generator_electricity_kwh']=17.25
    r=core.complete(c,s)
    close(r['total_external_electricity_kwh'],'18')
    assert r['generation_performance_calculated'] is False


def test_zero_request_has_no_invented_removed_heat_but_keeps_declared_standby():
    c=request();c['ahus']=[];c['rooms']=c['rooms'][:1]
    for field in ('sensible_need_kwh','emission_loss_kwh','emission_auxiliary_kwh'):c['rooms'][0][field]=0.
    s=response(c);s.update(generator_removed_heat_kwh=0.,generator_electricity_kwh=.05,external_generation_auxiliary_kwh=.01)
    r=core.complete(c,s)
    assert r['zone_extracted_kwh']=={'Z1':0.}
    close(r['total_external_electricity_kwh'],'3/50')
    s['generator_removed_heat_kwh']=.001
    with pytest.raises(ValueError):core.complete(c,s)


@pytest.mark.parametrize('field,value',[
    ('request_sha256','c'*64),('role','classification'),('physical_input_sha256','d'*64),
    ('services_sha256','e'*64),('period_id','different-period'),('hour_of_year',2),('system_id','C2')])
def test_external_generator_cannot_cross_context(field,value):
    c=request();s=response(c);s[field]=value
    with pytest.raises(ValueError):core.complete(c,s)


def test_stale_response_rejected_after_any_current_factor_change():
    c=core.HourRequest.model_validate(request());s=response(c)
    c.network.distribution_loss_factor=.2
    with pytest.raises(ValueError,match='exact current'):core.complete(c,s)


def test_typed_object_mutation_is_revalidated():
    c=core.HourRequest.model_validate(request());c.network.distribution_loss_factor=-.1
    with pytest.raises(ValueError):core.prepare(c)


@pytest.mark.parametrize('bad',[True,False,'0.1',float('nan'),float('inf'),-1.])
def test_bad_thermal_or_factor_operands_fail(bad):
    c=request();c['rooms'][0]['sensible_need_kwh']=bad
    with pytest.raises(ValueError):core.prepare(c)
    c=request();c['network']['distribution_loss_factor']=bad
    with pytest.raises(ValueError):core.prepare(c)


@pytest.mark.parametrize('field,value',[
    ('distribution_count',2),('distribution_count',True),('cooling_storage','present'),
    ('interval_seconds',1800),('hour_of_year',0),('hour_of_year',8761),
    ('hour_of_year',True),('calendar','hourly_with_DST')])
def test_unsupported_network_or_clock_does_not_fall_back(field,value):
    c=request();c[field]=value
    with pytest.raises(ValueError):core.prepare(c)


@pytest.mark.parametrize('kind',['rooms','ahus'])
def test_duplicate_terminal_cannot_be_counted_twice(kind):
    c=request();c[kind].append(deepcopy(c[kind][0]))
    with pytest.raises(ValueError,match='Duplicate'):core.prepare(c)


def test_DX_cannot_silently_gain_a_water_network_or_mix_temperatures():
    c=request(WITNESSES['cases'][3]);c['network']['distribution_loss_factor']=.1
    with pytest.raises(ValueError):core.prepare(c)
    c=request(WITNESSES['cases'][3]);other=deepcopy(c['rooms'][0]);other['zone_id']='Z2';c['rooms'].append(other)
    with pytest.raises(ValueError):core.prepare(c)
    c=request(WITNESSES['cases'][4]);c['rooms']=request()['rooms']
    with pytest.raises(ValueError):core.prepare(c)


def test_excess_generator_output_needs_an_explicit_sink_not_a_silent_cap():
    c=request();s=response(c);s['generator_removed_heat_kwh']=10.
    with pytest.raises(ValueError,match='separate sink'):core.complete(c,s)


@pytest.mark.parametrize('part',['source_basis','clock_basis','method_selection_basis'])
def test_required_operand_provenance_cannot_be_omitted(part):
    c=request();del c[part]
    with pytest.raises(ValueError):core.prepare(c)


@pytest.mark.parametrize('field',['electricity_boundary','generation_auxiliary_boundary','source_basis'])
def test_generator_ownership_and_source_are_explicit(field):
    c=request();s=response(c);del s[field]
    with pytest.raises(ValueError):core.complete(c,s)


def test_public_approval_does_not_unlock_a_method():
    c=request();c['approved']=True
    with pytest.raises(ValueError):core.prepare(c)
    c=request();s=response(c);s['normative_method_accepted']=True
    with pytest.raises(ValueError):core.complete(c,s)


def test_preparation_does_not_accept_generation_or_final_PENB():
    r=core.prepare(request())
    assert r['phase']=='generator_request'
    assert r['declared_source_facts_authenticated'] is False
    assert r['full_hourly_thermal_service_accepted'] is False
    assert r['whole_PENB_accepted'] is False
    assert core.contract()['main_integrated'] is False
