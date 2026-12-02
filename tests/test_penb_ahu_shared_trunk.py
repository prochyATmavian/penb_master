"""One physical common trunk, unequal real branches; no building acceptance."""
from copy import deepcopy
import hashlib
import math
import pytest
from backend import epb_building,penb_active_ahu_annual as annual,penb_ahu_duct_main as ducts
from test_penb_active_central_ahu import source
from test_penb_active_ahu_annual import basis


@pytest.fixture(scope='module')
def upstream():
    case,p,s=source()
    engine,sha=epb_building.result_implementation(case)
    thermal=dict(input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),engine=engine,implementation_sha256=sha,
        hours_calculated=8760,warmup_hours=744,
        hourly=[dict(zones={'Z1':dict(air_temperature_c=20.),'Z2':dict(air_temperature_c=24.)}) for _ in range(8760)])
    out=annual.calculate(p,case=case,thermal=thermal,services=s,role='actual')
    return case,p,s,thermal,out


def network(upstream,inside=True):
    case,p,s,t,out=upstream
    section=dict(id='one-common-physical-section',source_basis=basis('shared-trunk-product'),
        conductance_w_k=1.204*40*.000279*1000*math.log(2),ambient_basis=basis('common-surroundings'),
        ambient_source='current_native_room_air' if inside else 'source_hourly_unconditioned_temperature')
    if inside:section.update(destination_zone_id='Z1',room_convective_fraction=.4,room_heat_split_basis=basis('radiative-split'))
    else:section['ambient_temperature_c']=[10.]*8760
    return ducts.Network.model_validate(dict(method='source-owned-post-AHU-tight-supply-distribution-v1',system_id='shared-trunk-network',
        source_basis=basis('physical-inventory'),role='actual',physical_input_sha256=p.physical_input_sha256,
        services_sha256=p.services_sha256,period_id=p.period_id,calendar=p.calendar,
        control_boundary='source_AHU_unit_outlet_before_downstream_distribution',control_boundary_basis=basis('unit-outlet-control'),
        shared_trunks=[dict(physical_path_id='COMMON',physical_central_device_id=p.central_groups[0].physical_device_id,
            source_basis=basis('one-common-path'),served_supply_zone_ids=['Z1','Z2'],sections_in_flow_order=[section])],
        paths=[dict(physical_path_id='branch-'+z,supply_zone_id=z,source_basis=basis('actual-branch-'+z),
            shared_trunk_id='COMMON',sections_in_flow_order=[]) for z in ('Z1','Z2')]))


def run(upstream,n,*,out=None,groups=None):
    case,p,s,t,original=upstream
    return ducts.apply(original if out is None else out,n,physical=case,thermal=t,services=s,
        source_origin_sha256=annual.digest(n.model_dump(mode='json')),
        altitude_by_zone={z.zone_id:z.site_altitude_m for z in p.zones},
        central_groups=p.central_groups if groups is None else groups)


def test_common_flow_exchange_and_room_port_are_counted_once_not_per_branch(upstream):
    n=network(upstream);before=deepcopy(upstream[4]);r=run(upstream,n);d=r['post_AHU_distribution']
    inlet=upstream[4]['zones']['Z1']['hourly'][0]['supply_temperature_c']
    expected=20.+(inlet-20.)/2;q=1.204*40*.000279*(inlet-expected)
    common=d['shared_trunks'][0];row=common['hourly'][0]
    assert row['supply_flow_m3_h']==40.
    assert row['outlet_temperature_c']==pytest.approx(expected)
    assert row['signed_heat_to_surroundings_kwh']==pytest.approx(q)
    assert d['room_heat_w']['Z1']['convective_w'][0]==pytest.approx(1000*q*.4)
    assert d['room_heat_w']['Z1']['radiant_w'][0]==pytest.approx(1000*q*.6)
    assert len(d['room_heat_w'])==1
    for z,flow in [('Z1',10.),('Z2',30.)]:
        h=r['zones'][z]['hourly'][0]
        assert h['AHU_outlet_before_distribution_c']==pytest.approx(inlet)
        assert h['branch_inlet_after_shared_trunk_c']==pytest.approx(expected)
        assert h['supply_temperature_c']==pytest.approx(expected)
        assert r['bound_supply_by_zone'][z].eligible_flow_m3_h[0]==flow
        assert r['zones'][z]['annual']==upstream[4]['zones'][z]['annual']
        # A splitter with no own duct sections loses no further heat.
        path=next(p for p in d['paths'] if p['supply_zone_id']==z)
        assert path['hourly'][0]['signed_heat_to_surroundings_kwh']==0.
    assert r['central_device_audit']==before['central_device_audit']
    assert upstream[4]==before
    report=ducts.reporting_summary(d,n,physical_input_sha256=n.physical_input_sha256,services_sha256=n.services_sha256)
    assert len(report['shared_trunks'])==1
    assert report['shared_trunks'][0]['signed_heat_to_surroundings_kwh']==pytest.approx(q*8760)
    assert sum(v['convective_kwh']+v['radiant_kwh'] for v in report['recipient_rooms'])==pytest.approx(q*8760)


def test_section_e_accounts_for_common_duct_once_across_two_heated_branches(upstream):
    from backend import penb_section_e_heating_gains as section
    from test_penb_section_e_independent import source_services

    case,p,services,temperatures,_ = upstream
    design = p.model_dump(mode='json')
    for zone in design['zones']:
        zone.update(sensible_recovery_efficiency=0.,supply_target_temperature_c=[10.]*8760,
            heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None)
    p = annual.AnnualAHU.model_validate(design)
    before_duct = annual.calculate(p,case=case,thermal=temperatures,services=services,role='actual')
    inputs = (case,p,services,temperatures,before_duct)
    applied = run(inputs,network(inputs))
    raw = case.model_dump(mode='json')
    for zone in raw['zones']:
        zone['temperature_control'] = dict(kind='air',source_basis=basis('fixed-room-air'))
        zone['initial_temperature_c'] = 20.
        for hour in zone['hours']:
            hour['heating_setpoint_c'] = 20.
        zone['active_ahu_supply'] = applied['bound_supply_by_zone'][zone['id']].model_dump(mode='json')
        ducts.bind_room_port(zone,applied['post_AHU_distribution'])
    physical = epb_building.Building.model_validate(raw)
    actual = dict(physical_input=physical,thermal=epb_building.calculate(physical,include_hourly=True),
        applied_ahu_result=applied,applied_recoveries_kwh={z:[0.]*8760 for z in ('Z1','Z2')})
    source = source_services([0.]*8760)
    source['zones']['Z2'] = deepcopy(source['zones']['Z1'])
    report = section.calculate(actual,source)
    # The common trunk warms the single 40 m³/h stream from 10 to 15 °C
    # using room Z1. Both branches then receive their own share at 15 °C.
    common = 40.*1.204*.279*5.*8.76
    supply = 40.*.34*5.*8.76
    assert report['losses_kwh']['ventilation'] == pytest.approx(supply)
    audit = report['loss_audit']['room_system_exchange']
    assert list(audit['zones']) == ['Z1']
    assert audit['net_loss_kwh'] == pytest.approx(common)
    assert audit['zones']['Z1']['signed_ports'][0]['source'] == 'duct'
    assert report['without_gains_heating_need_kwh'] == pytest.approx(common+supply)


def test_shared_then_branch_order_has_distinct_real_flow_capacity(upstream):
    raw=network(upstream,inside=False).model_dump(mode='json')
    # Common40m³/h to10°C; one downstream branch10m³/h to20°C.
    item=deepcopy(raw['shared_trunks'][0]['sections_in_flow_order'][0]);item.update(id='only-Z1-branch',
        conductance_w_k=1.204*10*.000279*1000*math.log(2),ambient_temperature_c=[20.]*8760)
    raw['paths'][0]['sections_in_flow_order']=[item]
    r=run(upstream,ducts.Network.model_validate(raw));d=r['post_AHU_distribution']
    initial=upstream[4]['zones']['Z1']['hourly'][0]['supply_temperature_c']
    split=10+(initial-10)/2;one=20+(split-20)/2
    assert r['zones']['Z1']['hourly'][0]['supply_temperature_c']==pytest.approx(one)
    assert r['zones']['Z2']['hourly'][0]['supply_temperature_c']==pytest.approx(split)
    common=1.204*40*.000279*(initial-split);branch=1.204*10*.000279*(split-one)
    actual=sum(p['hourly'][0]['signed_heat_to_external_kwh'] for p in [*d['shared_trunks'],*d['paths']])
    assert actual==pytest.approx(common+branch)
    # Thermal air-property audit separates trunk and branch once.
    native=sum(upstream[0].zones[k].air_capacity_wh_m3k*flow*(initial-final)/1000 for k,flow,final in [(0,10.,one),(1,30.,split)])
    mismatch=sum(p['hourly'][0]['native_minus_AHU_duct_heat_convention_kwh'] for p in [*d['shared_trunks'],*d['paths']])
    assert native==pytest.approx(actual+mismatch)


def test_inactive_branch_neither_dilutes_stream_nor_creates_a_common_heat_copy(upstream):
    n=network(upstream);out=deepcopy(upstream[4]);out['bound_supply_by_zone']['Z2'].eligible_flow_m3_h=[0.]*8760
    for row in out['zones']['Z2']['hourly']:
        row.update(supply_temperature_c=-20.,supply_humidity_ratio_kg_kg=.001)
    out['bound_supply_by_zone']['Z2'].supply_temperature_c=[-20.]*8760
    r=run(upstream,n,out=out);row=r['post_AHU_distribution']['shared_trunks'][0]['hourly'][0]
    inlet=out['zones']['Z1']['hourly'][0]['supply_temperature_c']
    assert row['supply_flow_m3_h']==10.
    assert row['outlet_temperature_c']==pytest.approx(20.+(inlet-20.)/16.)


def test_nested_common_sections_follow_physical_order_even_when_entered_child_first(upstream):
    raw=network(upstream,inside=False).model_dump(mode='json');child=deepcopy(raw['shared_trunks'][0])
    child.update(physical_path_id='CHILD',upstream_shared_trunk_id='COMMON')
    child['sections_in_flow_order'][0].update(id='second-common-section',ambient_temperature_c=[20.]*8760)
    raw['shared_trunks'].insert(0,child)
    for p in raw['paths']:p['shared_trunk_id']='CHILD'
    n=ducts.Network.model_validate(raw);r=run(upstream,n);d=r['post_AHU_distribution']
    initial=upstream[4]['zones']['Z1']['hourly'][0]['supply_temperature_c'];first=10+(initial-10)/2;second=20+(first-20)/2
    assert [p['physical_path_id'] for p in d['shared_trunks']]==['COMMON','CHILD']
    assert r['zones']['Z2']['hourly'][0]['supply_temperature_c']==pytest.approx(second)
    total=sum(p['hourly'][0]['signed_heat_to_external_kwh'] for p in d['shared_trunks'])
    assert total==pytest.approx(1.204*40*.000279*(initial-second))
    report=ducts.reporting_summary(d,n,physical_input_sha256=n.physical_input_sha256,services_sha256=n.services_sha256)
    assert len(report['shared_trunks'])==2
    broken=deepcopy(raw);broken['shared_trunks'][1]['upstream_shared_trunk_id']='CHILD'
    with pytest.raises(ValueError,match='kruhovou'):ducts.Network.model_validate(broken)
    broken=deepcopy(raw);broken['paths'][0]['shared_trunk_id']='COMMON'
    with pytest.raises(ValueError,match='Inventář'):ducts.Network.model_validate(broken)


@pytest.mark.parametrize('mutation',['device','different_live_outlet','duplicated_section','missing_branch','unknown_trunk','no_path','duplicate_common'])
def test_shared_path_cannot_invent_device_merge_streams_or_repeat_physical_exchange(upstream,mutation):
    raw=network(upstream).model_dump(mode='json');out=deepcopy(upstream[4])
    if mutation=='device':raw['shared_trunks'][0]['physical_central_device_id']='unknown'
    elif mutation=='different_live_outlet':out['bound_supply_by_zone']['Z2'].supply_temperature_c[0]+=1.
    elif mutation=='duplicated_section':raw['paths'][0]['sections_in_flow_order']=deepcopy(raw['shared_trunks'][0]['sections_in_flow_order'])
    elif mutation=='missing_branch':raw['paths'].pop()
    elif mutation=='unknown_trunk':raw['paths'][0]['shared_trunk_id']='unknown'
    elif mutation=='no_path':raw['paths'][0].pop('shared_trunk_id')
    elif mutation=='duplicate_common':raw['shared_trunks'].append(deepcopy(raw['shared_trunks'][0]))
    with pytest.raises(ValueError):run(upstream,ducts.Network.model_validate(raw),out=out)


def test_actual_composition_predicts_one_shared_trunk_from_its_declared_central_device(upstream):
    from backend import penb_active_composition as comp,penb_active_systems as systems
    from test_penb_active_combinations import source as configuration_source
    cfg,_,template=configuration_source(dhw=False,infiltration=0.)
    raw=cfg.model_dump(mode='json');raw['zones']['Z2']=deepcopy(raw['zones']['Z1']);cfg=type(cfg).model_validate(raw)
    case,p,s,t,_=upstream
    supplies=[deepcopy(template.coil_supplies['actual'][0].model_dump(mode='json')) for _ in range(2)]
    for v,z in zip(supplies,['Z1','Z2']):v['zone_id']=z
    payload=dict(method='source-owned-active-systems-composition-v1',ahu={'actual':p.model_dump(mode='json')},
        coil_supplies={'actual':supplies},supply_ducts={'actual':network(upstream).model_dump(mode='json')})
    active=systems.ActiveSystems.model_validate(payload)
    out=comp.predict_ahu(active,cfg,s,case,t,'actual')
    d=out['post_AHU_distribution'];assert len(d['shared_trunks'])==1
    assert d['shared_trunks'][0]['physical_central_device_id']=='ONE-real-plant'
    assert d['paths'][0]['shared_trunk_id']==d['paths'][1]['shared_trunk_id']=='COMMON'
    bad=deepcopy(payload);bad['supply_ducts']['actual']['shared_trunks'][0]['physical_central_device_id']='foreign'
    with pytest.raises(ValueError,match='centrální'):systems.ActiveSystems.model_validate(bad)
