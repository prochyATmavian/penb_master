"""Independent printed Eq23/24 operands and actual annual-source dispatch."""
from copy import deepcopy
import math
import pytest
from backend import penb_ahu_flow_control as flow,penb_detailed_ahu_models as models
from backend import penb_active_composition as composition,penb_active_coupling as coupling
from backend import penb_active_acceptance as acceptance
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def control(mode='VARIABLE',**changes):
    value=dict(method=flow.METHOD,source_basis=BASIS,mode=mode,nominal_supply_flow_m3_h=200.,nominal_extract_flow_m3_h=160.,nominal_flow_basis=BASIS)
    if mode!='NO_CTRL':value.update(operation_fraction=[.25]*8760,operation_basis=BASIS)
    if mode=='VARIABLE':value.update(minimum_flow_fraction=.2,minimum_flow_basis=BASIS)
    if mode=='MULTI_STAGE':value.update(supply_stage_flows_m3_h=[10.,20.,30.],extract_stage_flows_m3_h=[10.,20.,30.],stage_basis=BASIS)
    value.update(changes)
    return flow.Control.model_validate(value)


@pytest.mark.parametrize('mode,expected',[('NO_CTRL',(200.,160.)),('ON/OFF_CTRL',(50.,40.)),('VARIABLE',(13.,8.)),('MULTI_STAGE',(7.5,5.))])
def test_printed_flow_domains_use_own_signal_and_exact_minimum_or_stage(mode,expected):
    r=flow.interval(control(mode),hour=0,requested_supply_m3_h=52.,requested_extract_m3_h=12.)
    assert (r['supply_m3_h'],r['extract_m3_h'])==expected
    assert r['distribution_boundary_only']


def test_printed_strict_stage_inequalities_are_not_silently_changed_at_equality():
    c=control('MULTI_STAGE',operation_fraction=[1.]*8760)
    below=flow.interval(c,hour=0,requested_supply_m3_h=math.nextafter(10.,0.),requested_extract_m3_h=math.nextafter(20.,0.))
    at=flow.interval(c,hour=0,requested_supply_m3_h=10.,requested_extract_m3_h=20.)
    assert (below['supply_m3_h'],below['extract_m3_h'])==(10.,20.)
    assert (at['supply_m3_h'],at['extract_m3_h'])==(20.,30.)
    assert (at['supply_stage_1based'],at['extract_stage_1based'])==(2,3)


def test_variable_printed_formula_is_not_clipped_at_nominal_or_given_an_implicit_schedule():
    c=control('VARIABLE',operation_fraction=[1.]*8760)
    assert flow.interval(c,hour=0,requested_supply_m3_h=250.,requested_extract_m3_h=190.)['supply_m3_h']==250.
    off=control('VARIABLE',operation_fraction=[0.]*8760)
    r=flow.interval(off,hour=0,requested_supply_m3_h=250.,requested_extract_m3_h=190.)
    assert r['supply_m3_h']==r['extract_m3_h']==0.


@pytest.mark.parametrize('mode,change',[('NO_CTRL',dict(operation_fraction=[1.]*8760,operation_basis=BASIS)),
    ('ON/OFF_CTRL',dict(operation_fraction=None)),('VARIABLE',dict(minimum_flow_basis=None)),
    ('MULTI_STAGE',dict(supply_stage_flows_m3_h=[20.,10.])),('MULTI_STAGE',dict(extract_stage_flows_m3_h=[10.])),
    ('VARIABLE',dict(operation_fraction=[True]*8760)),('VARIABLE',dict(minimum_flow_fraction='0.2'))])
def test_missing_contradictory_or_fictitious_source_operands_are_rejected(mode,change):
    with pytest.raises(ValueError):control(mode,**change)


def controlled_profile(p):
    raw=p.model_dump(mode='json');network=raw['devices'][0]['network']
    network.pop('actual_supply_duct_inlet_m3_h');network.pop('actual_extract_duct_outlet_m3_h')
    nominal=(raw['devices'][0].get('documentary_rating')or {}).get('nominal_supply_flow_m3_h',100.)
    network['operating_flow_control']=control('VARIABLE',operation_fraction=[1.]*8760,nominal_supply_flow_m3_h=nominal,nominal_extract_flow_m3_h=100.).model_dump(mode='json')
    return models.AnnualDetailedAHU.model_validate(raw)


def test_control_is_a_real_source_producer_of_the_existing_8760_network_operating_flows():
    physical,p,s=source();q=controlled_profile(p);network=q.devices[0].network
    assert network.actual_supply_duct_inlet_m3_h==[47.]*8760
    assert network.actual_extract_duct_outlet_m3_h==[48.]*8760
    assert q.model_dump(mode='json')['devices'][0]['network']['operating_flow_control']['method']==flow.METHOD
    before=p.model_dump(mode='json');assert 'operating_flow_control'not in before['devices'][0]['network']
    changed=q.model_dump(mode='json');changed['devices'][0]['network']['actual_supply_duct_inlet_m3_h'][0]=46.
    with pytest.raises(ValueError,match='odporují'):models.AnnualDetailedAHU.model_validate(changed)


def test_control_nominal_cannot_contradict_a_rating_or_use_an_ambiguous_system_nameplate():
    cfg,compiled,active=context();raw=controlled_profile(active.ahu['actual']).model_dump(mode='json')
    raw['devices'][0]['documentary_rating']['nominal_supply_flow_m3_h']=91.
    with pytest.raises(ValueError,match='Jmenovitý průtok řízení'):models.AnnualDetailedAHU.model_validate(raw)
    design=active.model_dump(mode='json');design['ahu_nameplates']={'actual':dict(system_id=active.ahu['actual'].system_id,nominal_supply_flow_m3_h=90.,source_basis=BASIS)}
    with pytest.raises(ValueError,match='documentary_rating'):type(active).model_validate(design)


def test_extra_pressure_makeup_does_not_silently_erase_unmet_mechanical_terminal_requests():
    from test_penb_detailed_ahu_core import evaluated
    physical,p,s=source();raw=p.model_dump(mode='json');net=raw['devices'][0]['network']
    net['actual_supply_duct_inlet_m3_h']=[23.5]*8760;net['actual_extract_duct_outlet_m3_h']=[66.]*8760
    _,prepared,r=evaluated(raw,physical)
    assert r['rooms']['Z1']['physical_fresh_air_equivalent_M5_m3_h']>10.
    assert r['rooms']['Z2']['physical_fresh_air_equivalent_M5_m3_h']>30.
    assert {'terminal_requested_airflow_not_met:T1','terminal_requested_airflow_not_met:T2'}<=set(r['units']['U1']['requirements'])


@pytest.mark.parametrize('mode',['VARIABLE','ON/OFF_CTRL'])
def test_actually_derived_source_flows_reach_native_source_carriers_and_fresh_integrity(mode):
    cfg,compiled,active=context(isolated_passive=True)
    raw=active.model_dump(mode='json');raw['ahu']['actual']=controlled_profile(active.ahu['actual']).model_dump(mode='json')
    if mode=='ON/OFF_CTRL':
        d=raw['ahu']['actual']['devices'][0]
        d['documentary_rating']['nominal_supply_flow_m3_h']=94.
        d['network']['operating_flow_control']=control(mode,nominal_supply_flow_m3_h=94.,nominal_extract_flow_m3_h=96.,operation_fraction=[.5]*8760).model_dump(mode='json')
    active=type(active).model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    source_heat=1.204*47*.000279*10*8760;room_heat=(10*1.204*.279*10+5*.34*10)*8.760
    assert result['systems']['end_uses']['heating']==pytest.approx((source_heat+room_heat)/.95,abs=2e-6)
    assert result['systems']['end_uses']['ventilation']==pytest.approx((47+48)*800/3600000*8760,abs=1e-7)
    row=result['current_ahu_result']['detailed_device_records']['U1'][0]['operating_distribution_flow_control']
    assert (row['supply_m3_h'],row['extract_m3_h'])==(47.,48.)
    from backend.penb_detailed_ahu_services import formal_fan_rows
    fans=formal_fan_rows(result['systems'])
    assert [f['runtime_percent']for f in fans]==([50.,50.]if mode=='ON/OFF_CTRL'else [100.,100.])
    assert [f['operating_mean_flow_m3_h']for f in fans]==([94.,96.]if mode=='ON/OFF_CTRL'else [47.,48.])
    assert 'Z3'not in result['current_ahu_result']['bound_supply_by_zone']
    proof=acceptance.evaluate(cfg,compiled,result)
    assert proof['verified'],proof
    assert not proof['can_issue']and not proof['source_methods_accepted']
