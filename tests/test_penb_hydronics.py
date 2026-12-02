"""Control-law physics, source discrepancies and separate heating generators."""
import copy
import math
import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend.penb_hydronics import Circuit,circuit,allocate
from backend.penb_assessment_models import HeatingSupply,HeatingSource,Generator
from backend.penb_systems import calculate
from test_penb_assessment import service_fixture

BASIS=dict(title='Explicit synthetic hydronic test',edition='independent balance',sha256='c'*64,locator='Rated 8kW, 15K air, 5K water; 4kWh in one hour')


def case(**changes):
    values=dict(method='EN-15316-1:2017-operating-conditions',source_basis=BASIS,
        control='constant_flow',energy_input_kwh=4,available_hours=1,internal_c=20,
        nominal_power_kw=8,nominal_emitter_air_delta_k=15,nominal_water_delta_k=5,
        emitter_exponent=1.1,water_capacity_kwh_m3k=1.16,mixing_valve=False,mixing_delta_k=2)
    return Circuit.model_validate({**values,**changes})


def test_constant_flow_at_half_load_and_real_return_sign():
    c=case();r=circuit(c)
    assert r['nominal_flow_m3_h']==pytest.approx(8/5/1.16)
    assert r['distribution_supply_c']-r['distribution_return_c']==pytest.approx(2.5)
    assert (r['distribution_supply_c']+r['distribution_return_c'])/2==pytest.approx(20+15*.5**(1/1.1))
    assert r['maximum_energy_balance_error_kwh']<1e-12
    assert r['source_conflicts'] and not r['can_issue']


@pytest.mark.parametrize('control,params',[
    ('constant_flow',{}),
    ('variable_flow',dict(target_return_c=20,maximum_supply_c=50,maximum_water_delta_k=10)),
    ('on_off',dict(target_duty_fraction=.8)),
    ('bypass',dict(target_duty_fraction=.8,minimum_supply_c=30,set_supply_c=35)),
])
@pytest.mark.parametrize('mixing',[True,False])
def test_all_controls_primary_and_emitter_energy_close_at_available_temperature(control,params,mixing):
    raw=case().model_dump();raw.update(control=control,mixing_valve=mixing,**params)
    c=Circuit.model_validate(raw);pre=circuit(c)
    c.node_supply_c=pre['required_node_supply_c']+5
    r=circuit(c)
    assert r['circuit_flow_m3_h']*1.16*(r['node_supply_c']-r['circuit_return_c'])==pytest.approx(4)
    assert r['maximum_energy_balance_error_kwh']<1e-12
    assert r['distribution_return_c']>=20
    if control=='on_off':
        assert r['runtime_hours']*r['power_when_on_kw']==pytest.approx(4)
        assert 0<r['duty_fraction']<=1
        assert r['circuit_flow_m3_h']<r['emitter_flow_when_on_m3_h']


def test_zero_heat_has_no_circulation_or_invented_on_time():
    raw=case().model_dump();raw.update(energy_input_kwh=0,available_hours=0)
    r=circuit(Circuit.model_validate(raw))
    assert r['runtime_hours']==r['circuit_flow_m3_h']==r['duty_fraction']==r['average_power_kw']==0
    assert r['maximum_energy_balance_error_kwh']==0


def test_control_limits_fail_instead_of_returning_negative_flow_or_fake_heat():
    with pytest.raises(ValueError,match='teplota uzlu'):circuit(case(node_supply_c=21))
    raw=case().model_dump();raw.update(control='variable_flow',target_return_c=20,maximum_supply_c=30,maximum_water_delta_k=10,energy_input_kwh=100)
    with pytest.raises(ValueError,match='záporný průtok'):circuit(Circuit.model_validate(raw))
    with pytest.raises(ValueError,match='parametry regulace'):case(control='on_off')
    raw=case().model_dump();raw['available_hours']=0
    with pytest.raises(ValueError,match='dostupnou provozní dobu'):Circuit.model_validate(raw)


@pytest.mark.parametrize('mode,required,capacity,expected,unmet',[
    ('priority',10,[3,5,9],[3,5,2],0),('parallel',10,[3,5,12],[1.5,2.5,6],0),
    ('priority',12,[3,5],[3,5],4),('parallel',12,[3,5],[3,5],4),
    ('parallel',0,[0,0],[0,0],0),('priority',0,[3,5],[0,0],0)])
def test_equations_22_25_keep_capacity_and_supply_shortfall_separate(mode,required,capacity,expected,unmet):
    q,u=allocate(required,capacity,mode)
    assert q==pytest.approx(expected) and u==pytest.approx(unmet)
    assert math.fsum(q)+u==pytest.approx(required)
    assert all(0<=v<=cap for v,cap in zip(q,capacity))


def source(id,kind,carrier,performance,kw):
    return HeatingSource(id=id,source_basis=BASIS,dedicated_to_heating=True,kind=kind,carrier=carrier,
        performance=performance,performance_basis='cop' if kind=='heat_pump' else 'net_calorific_value' if kind=='boiler' else 'delivered_heat_ratio',available_power_kw=kw,auxiliary_active_w=0,
        auxiliary_operation='continuous_modulation_when_supplying')


def supply(mode='priority'):
    return HeatingSupply(dispatch=mode,source_basis=BASIS,common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[
        source('hp','heat_pump','electricity',4,.6),source('gas','boiler','gas',.8,1)])


def test_multiple_sources_allocate_each_fuel_and_ambient_without_averaging_efficiency():
    cfg,services,thermal=service_fixture()
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.9,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0)
    cfg.heating_supply=supply()
    r=calculate(thermal,services,cfg)
    # Each hour: HP supplies .6 from .15 electric + .45 ambient; boiler
    # supplies .4 from .5 gas, so total delivered .15+.45+.5 = 1.1.
    assert r['carriers']['gas']==pytest.approx(.5*8760)
    assert r['carriers']['electricity']==pytest.approx(.15*8760)
    assert r['carriers']['ambient']==pytest.approx(.45*8760)
    assert r['end_uses']['heating']==pytest.approx(1.1*8760)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx((.5+.15*2.1)*8760)
    assert r['heating_source_dispatch']['maximum_unmet_kwh']==0
    assert sum(v['useful_output_kwh'] for v in r['heating_source_dispatch']['sources'])==pytest.approx(8760)
    assert sum(z['heating_kwh'] for z in r['zones'].values())==pytest.approx(r['end_uses']['heating'])
    for month in r['monthly']:
        assert sum(month['carriers'].values())==pytest.approx(month['delivered_kwh'])
    # Reference building follows the prescribed reference plant independently.
    ref=calculate(thermal,services,cfg,reference=True)
    assert ref['heating_source_dispatch'] is None and ref['carriers']['ambient']==0


def test_hourly_capacity_auxiliary_and_pv_use_actual_source_electricity_once():
    cfg,services,thermal=service_fixture();cfg.heating_supply=supply()
    cfg.heating.distribution_efficiency=cfg.heating.emission_efficiency=1;cfg.heating.auxiliary_active_w=0
    cfg.heating_supply.sources[0].available_power_kw=[.6 if n%2==0 else 0 for n in range(8760)]
    cfg.heating_supply.sources[0].auxiliary_active_w=100
    r=calculate(thermal,services,cfg)
    assert r['auxiliary_by_end_use_kwh']['heating']==pytest.approx(438)
    assert r['heating_source_dispatch']['sources'][0]['active_hours']==4380
    assert r['heating_source_dispatch']['sources'][1]['active_hours']==8760
    assert r['annual_delivered_kwh']==pytest.approx(sum(r['end_uses'].values()))
    from backend.penb_assessment_models import Photovoltaic
    cfg.pv=Photovoltaic(capacity_kwp=.2,performance_ratio=1)
    services['pv_irradiation_w_m2']=[1000]*8760
    solar=calculate(thermal,services,cfg)
    assert solar['carriers']['electricity']==pytest.approx(.05*4380)
    assert solar['carriers']['onsite_solar']==pytest.approx(.2*4380)
    assert solar['carriers']['gas']==pytest.approx(r['carriers']['gas'])
    assert solar['end_uses']==pytest.approx(r['end_uses'])


def test_insufficient_source_capacity_blocks_the_building_result_and_schema_rejects_sharing():
    cfg,services,thermal=service_fixture();cfg.heating_supply=supply()
    cfg.heating_supply.sources[0].available_power_kw=0;cfg.heating_supply.sources[1].available_power_kw=.1
    with pytest.raises(ValueError,match='nepokryjí potřebu v hodině 1'):calculate(thermal,services,cfg)
    raw=supply().model_dump();raw['sources'][0]['dedicated_to_heating']=False
    with pytest.raises(ValueError):HeatingSupply.model_validate(raw)
    raw=supply().model_dump();raw['sources'][0]['available_power_kw']=[1,2]
    with pytest.raises(ValueError,match='8760'):HeatingSupply.model_validate(raw)
    raw=supply().model_dump();raw['sources'][1]['id']='hp'
    with pytest.raises(ValueError,match='jedinečné'):HeatingSupply.model_validate(raw)


def test_evidence_intake_preserves_source_identities_and_blocks_unmapped_generators():
    from test_penb_workflow import supplied,replace
    from backend.models import demo_document
    from backend import penb_workflow
    doc=supplied(demo_document('network-intake'))
    def add(row):
        row['value']['generators']=[dict(id='hp'),dict(id='gas')]
        row['value']['calculation']['heating_supply']=supply().model_dump(mode='json')
    doc=replace(doc,'heating',add)
    report=penb_workflow.report(doc)
    assert report['calculation']['ready_for_working_preview'],report['building_inputs']
    assert report['calculation']['configuration']['heating_supply']['sources'][0]['id']=='hp'
    doc=replace(doc,'heating',lambda row:row['value']['generators'][1].update(id='another-source'))
    report=penb_workflow.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert 'heating_supply.sources' in {r['path'] for r in report['building_inputs']['conflicts']}


@pytest.mark.parametrize('changes',[
    dict(performance=1.05,performance_basis='gross_calorific_value',fuel_hhv_lhv_ratio=1.11),dict(carrier='electricity'),dict(carrier='district_other'),
    dict(performance_basis='cop'),dict(kind='district',carrier='gas',performance_basis='delivered_heat_ratio'),
    dict(kind='district',carrier='district_other',performance=1.05,performance_basis='delivered_heat_ratio')])
def test_generator_type_carrier_and_gross_calorific_efficiency_are_consistent(changes):
    raw=source('gas','boiler','gas',.9,10).model_dump();raw.update(changes)
    with pytest.raises(ValueError):HeatingSource.model_validate(raw)


def test_api_has_explicit_schema_and_cannot_issue_a_certificate():
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    assert 'heating_circuit_component' in client.get('/api/penb/schema').json()
    result=client.post('/api/penb/systems/heating-circuit',json=case().model_dump(mode='json'))
    assert result.status_code==200,result.text
    assert not result.json()['full_czech_penb_validated']


def test_all_published_circuit_intervals_are_compared_and_remaining_disagreements_stay_visible():
    from backend.penb_validation import heating_circuit_suite
    r=heating_circuit_suite()
    assert r['compared_intervals']==2850 and r['positive_demand_intervals']==2422
    assert r['matching_intervals']==2837 and r['mismatching_intervals']==13
    assert r['maximum_temperature_error_k']==pytest.approx(.002418992024729505)
    assert len(r['differences'])==13
    assert r['explained_source_iteration_differences']==13 and r['unexplained_differences']==0
    assert r['source_iteration_replay']['matching_intervals']==2850
    assert r['source_iteration_replay']['maximum_temperature_error_k']<1e-9
    assert r['source_iteration_replay']['inputs_only_predicted_intervals']==[30,246,542,723,924,1142,1238,1253,1395,1636,1848,2310,2477]
    assert not r['full_case_validated'] and not r['threshold_is_normative_acceptance']


def test_reference_iteration_prediction_does_not_read_expected_temperatures_or_change_physics():
    from backend.penb_reference_iteration import cached_emitter_inputs
    rows=[dict(interval=i,energy_input_kwh=q) for i,q in enumerate([1.,1.0005,1.002,.0,.0004],1)]
    r=cached_emitter_inputs(rows,iteration_enabled=True,maximum_change=.001)
    assert [x['previous_interval_input_used'] for x in r]==[False,True,False,False,False]
    assert r[1]['energy_input_kwh']==1.
    assert not any(x['previous_interval_input_used'] for x in cached_emitter_inputs(rows,iteration_enabled=False,maximum_change=.001))
    assert not any(x['previous_interval_input_used'] for x in cached_emitter_inputs(rows,iteration_enabled=True,maximum_change=0))
    physical=case().model_copy(update={'energy_input_kwh':1.0005})
    assert circuit(physical)['average_power_kw']==1.0005/physical.available_hours
    with pytest.raises(ValueError):cached_emitter_inputs(rows,iteration_enabled=True,maximum_change=float('nan'))
