"""Independent ISO previous-donor water recurrence and retained AHU core.

Complete9504-step source clock; actual native thermal years feed the water
predictor. No whole-PENB/document/vendor acceptance is inferred.
"""
import ast
from copy import deepcopy
import hashlib,math,textwrap
from pathlib import Path
import pytest
from backend import epb_building as b,penb_active_ahu_annual as a,penb_active_moisture_network as network
from test_penb_active_ahu_D2 import prediction
from test_epb_building import analytic_case,BASIS


def source(kind='bidirectional',passive=False):
    raw=analytic_case(outside=10).model_dump(mode='json')
    if kind=='directed_D2':raw['partition_coupling']='annex_d_previous_surface'
    for z in raw['zones']:
        z['initial_temperature_c']=20.
        for h in z['hours']:
            h['heating_setpoint_c']=20.;h['airflow_m3_h']=0. if passive and z['id']=='Z2'else 10.
    if kind=='bidirectional':raw['air_links']=[dict(id='real-transfer',zone_a='Z1',zone_b='Z2',flow_m3_h=10.,air_capacity_wh_m3k=.34,source_basis=BASIS)]
    else:
        raw['directed_airflow']=dict(method='iso52016_one_way_airflow',source_basis=BASIS,
            air_capacity_wh_m3k=.34,transfers=[dict(id='A-B',source_zone='Z1',target_zone='Z2',flow_m3_h=10.)],
            outdoor_supply_m3_h={'Z1':10.,'Z2':0.},outdoor_exhaust_m3_h={'Z1':0.,'Z2':10.})
    case=b.Building.model_validate(raw);p,s=prediction(case);raw=p.model_dump(mode='json')
    for z in raw['zones']:
        zid=z['zone_id'];z['sensible_recovery_efficiency']=0.;z['supply_target_temperature_c']=[20.]*8760
        z['initial_humidity_ratio_kg_kg']=.004 if zid=='Z1'else.008
        z['internal_water_kg_h']=[.1204 if n%2==0 else 0. for n in range(8760)]if zid=='Z1'else[0.]*8760
        s['zones'][zid]['mechanical_flow_m3_h']=[0. if passive and zid=='Z2'else 10.]*8760
        s['zones'][zid]['outdoor_flow_m3_h']=list(s['zones'][zid]['mechanical_flow_m3_h'])
    passive_sources=[]
    if passive:
        z=raw['zones'].pop();s['zones']['Z2']['mechanical_ventilation']=False
        keys=['zone_id','source_basis','air_volume_m3','site_altitude_m','initial_humidity_ratio_kg_kg',
            'initialization_basis','minimum_zone_rh_percent','maximum_zone_rh_percent','internal_water_kg_h',
            'internal_water_basis','unrecovered_flow_m3_h','unrecovered_flow_basis']
        passive_sources=[{k:z[k]for k in keys}]
    raw['services_sha256']=a.digest(s)
    raw['moisture_network']=dict(method=network.METHOD,source_basis=BASIS,
        adjacent_water_boundary='previous_hour_actual_donor_water_content',passive_zones=passive_sources)
    return case,a.AnnualAHU.model_validate(raw),s


@pytest.fixture(scope='module',params=[('bidirectional',False),('bidirectional',True),('directed',True),('directed_D2',True)])
def executed(request):
    kind,passive=request.param;case,p,s=source(kind,passive)
    thermal=b.calculate(case,include_hourly=True)
    out=a.calculate(p,case=case,thermal=thermal,services=s,role='actual')
    return kind,passive,case,p,s,thermal,out


def test_all_hours_match_independent_previous_donor_recurrence(executed):
    kind,passive,case,p,s,thermal,out=executed
    pv=611.2*math.exp(17.62*10/(243.12+10))*.5
    xe=.622*pv/(101325-pv);xa=.004;xb=.008
    A=out['zones']['Z1']['hourly'];B=(out['passive_moisture_zones']if passive else out['zones'])['Z2']['hourly']
    for n in range(9504):
        k=(n-744)%8760;g=.1 if k%2==0 else 0.
        if kind=='bidirectional':
            anew=(100*xa+10*xe+10*xb+g)/120
            bnew=(100*xb+(0. if passive else 10*xe)+10*xa)/(110 if passive else 120)
        else:
            anew=(100*xa+20*xe+g)/120
            bnew=(100*xb+10*xa)/110
        xa,xb=anew,bnew
        if n>=744:
            assert A[k]['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(xa,abs=1e-12)
            assert B[k]['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(xb,abs=1e-12)
    audit=out['moisture_network_audit']
    assert audit['maximum_global_balance_residual_kg']<1e-12
    assert audit['all_previous_states_frozen']and audit['delayed_donor_reservoir_included']
    assert any(abs(h['lagged_donor_boundary_water_kg'])>1e-5 for h in audit['hourly'])
    assert out['all_requested_states_met']and not out['requirements']
    assert not out['can_issue']and not audit['whole_PENB_accepted']


def test_actual_bound_supply_keeps_native_air_topology_and_no_second_outdoor_stream(executed):
    _,passive,case,p,s,_,out=executed
    raw=case.model_dump(mode='json')
    for z in raw['zones']:
        if z['id']in out['bound_supply_by_zone']:
            bound=out['bound_supply_by_zone'][z['id']]
            assert bound.moisture_network_sha256==network.topology_sha(case)
            assert bound.unrecovered_flow_m3_h==[0.]*8760
            z['active_ahu_supply']=bound.model_dump(mode='json')
    got=b.Building.model_validate(raw)
    assert network.topology_sha(got)==network.topology_sha(case)
    if passive:assert got.zones[1].active_ahu_supply is None
    if got.air_links:
        bad=deepcopy(raw);bad['air_links'][0]['flow_m3_h']=11.
        with pytest.raises(ValueError,match='moisture network'):b.Building.model_validate(bad)


def test_frozen_previous_water_state_is_independent_of_room_iteration_order(executed):
    _,passive,case,p,s,thermal,out=executed
    if passive:return
    raw=p.model_dump(mode='json');raw['zones'].reverse()
    changed=a.calculate(a.AnnualAHU.model_validate(raw),case=case,thermal=thermal,services=s,role='actual')
    for z in out['zones']:
        assert changed['zones'][z]==out['zones'][z]
    assert changed['moisture_network_audit']['hourly']==out['moisture_network_audit']['hourly']


@pytest.mark.parametrize('change',['missing_network','missing_room','duplicate_room','volume','density','passive_flow'])
def test_incomplete_or_inconsistent_moisture_sources_do_not_create_an_imaginary_device(change):
    case,p,s=source(passive=True);raw=p.model_dump(mode='json')
    if change=='missing_network':raw.pop('moisture_network')
    elif change=='missing_room':raw['moisture_network']['passive_zones']=[]
    elif change=='duplicate_room':raw['moisture_network']['passive_zones'][0]['zone_id']='Z1'
    elif change=='volume':raw['moisture_network']['passive_zones'][0]['air_volume_m3']=101.
    elif change=='density':raw['moisture_network']['passive_zones'][0]['site_altitude_m']=100.
    else:raw['moisture_network']['passive_zones'][0]['unrecovered_flow_m3_h'][3]=1.
    with pytest.raises(ValueError):
        changed=a.AnnualAHU.model_validate(raw);network.validate(changed,case,s)


@pytest.mark.parametrize('recirculated',[False,True])
@pytest.mark.parametrize('room_first', [False, True])
def test_local_residual_enters_common_water_and_following_return(recirculated, room_first):
    from backend.penb_fitout_active_humidity import Hour
    from backend.penb_humidity_path import MaterialAbsorption, humidity_ratio
    from test_penb_active_central_ahu import source as central
    from test_penb_active_recirculation_main import source as recirculation

    case,p,s=(recirculation if recirculated else central)()
    material=MaterialAbsorption(method='externally_calculated_material_exchange',water_kg_h=.0003,source_basis=BASIS)
    control=Hour(45.,65.,material,(.02, .025) if room_first else None)
    thermal=b.calculate(case,include_hourly=True)
    out=a.calculate(p,case=case,thermal=thermal,services=s,role='actual',local_humidity={'Z1':[control]*8760})
    rows=out['zones']['Z1']['hourly'];ledger=out['moisture_network_audit']
    assert ledger['maximum_global_balance_residual_kg']<1e-9
    assert all(row['material_adsorption_kg']==.0003 for row in ledger['hourly'])
    previous=out['zones']['Z1']['post_warmup_humidity_ratio']
    xe=humidity_ratio(10.,50.,101325.)
    for k,(row,native) in enumerate(zip(rows,thermal['hourly'],strict=True)):
        q=40. if recirculated else 10.
        t=native['zones']['Z1']['air_temperature_c'];supply=row['supply_humidity_ratio_kg_kg']
        # The fixture has no additional outdoor or neighboring room flow.
        baseline = row['before_coils_humidity_ratio_kg_kg'] if room_first else supply
        den = 1.204 * (100. + q)
        before=(1.204*(100.*previous+q*baseline)-.0003)/den
        target=max(humidity_ratio(t,45.,101325.),min(humidity_ratio(t,65.,101325.),before))
        local_water = den * (target - before)
        if room_first:
            local_water = min(.02, max(-.025, local_water))
        after = (1.204 * (100. * previous + q * supply) - .0003 + local_water) / den
        local=row['actual_zone']['local_residual_humidity']
        assert local['before_local_humidity_ratio_kg_kg']==pytest.approx(before,abs=1e-11)
        assert local['added_water_kg'] - local['removed_water_kg'] == pytest.approx(local_water, abs=1e-11)
        assert row['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(after,abs=1e-11)
        if recirculated:
            assert row['actual_zone']['recirculation_water']['actual_fresh_flow_m3_h']==10.
        assert abs(row['actual_zone']['water_balance_residual_kg'])<1e-9
        previous=after
    assert sum(row['actual_zone']['local_residual_humidity']['added_water_kg'] for row in rows)>0.


def test_extracted_original_hourly_and_result_equations_have_no_unreviewed_drift():
    root=Path(__file__).resolve().parents[1]
    original=(root/'artifacts/penb-functional-continuation-2026-11-01/active-ahu-before-moisture-network.py').read_text()
    now=ast.parse(Path(a.__file__).read_text())
    first=original.index('            boundary=moisture.ZoneHour(',original.index('def calculate('))
    last=original.index("            prev=actual['actual_humidity_ratio_kg_kg']",first)
    expected=ast.parse(textwrap.dedent(original[first:last]).replace('adjacent_air=[]','adjacent_air=adjacent_air or []')).body
    helper=next(n for n in now.body if isinstance(n,ast.FunctionDef)and n.name=='_predict_hour')
    assert isinstance(helper.body[-1],ast.Return)
    # Compare the ordinary AHU branch with the residual terminal absent.
    opt_in = [node for node in helper.body if isinstance(node, ast.If)
              and ast.unparse(node.test) == 'q[k] and residual_control is not None and residual_control.acts_before_supply']
    assert len(opt_in) == 1
    helper.body.remove(opt_in[0])
    for node in ast.walk(helper):
        if isinstance(node,ast.keyword) and node.arg=='material_absorption' and isinstance(node.value,ast.IfExp):
            assert ast.unparse(node.value.test)=='residual_control'
            node.value=node.value.orelse
        if isinstance(node,ast.Call) and ast.unparse(node.func)=='moisture.zone_actual':
            node.keywords=[k for k in node.keywords if k.arg!='residual_control']
    assert ast.dump(ast.Module(body=expected,type_ignores=[]),include_attributes=False)==ast.dump(ast.Module(body=helper.body[:-1],type_ignores=[]),include_attributes=False)
    first=original.index("        fields=['requested_heating_kwh'",last);last=original.index('    return dict(method=METHOD',first)
    expected=ast.parse(textwrap.dedent(original[first:last]))
    helper=next(n for n in now.body if isinstance(n,ast.FunctionDef)and n.name=='_finish_zone')
    assert ast.dump(expected,include_attributes=False)==ast.dump(ast.Module(body=helper.body,type_ignores=[]),include_attributes=False)


def test_actual_D2_air_water_and_coil_generation_fixed_point_on_one_two_room_network():
    from backend import penb_active_coupling as coupling,penb_active_systems as designs,penb_active_acceptance as binding
    from backend.penb_assessment_models import Generator
    from test_penb_assessment import service_fixture
    from test_penb_active_combinations import source as old_source
    case,p,s=source('directed_D2',passive=True);cfg,_,_=service_fixture()
    template=next(iter(cfg.zones.values())).model_copy(deep=True)
    cfg.zones={z:template.model_copy(deep=True)for z in s['zones']}
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.95,
        distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.)
    for zid,use in cfg.zones.items():
        use.infiltration_air_changes=0.;use.mechanical_ventilation=zid=='Z1';use.residential=False
        s['zones'][zid].update(lighting_kwh=[0.]*8760,reference_lighting_kwh=[0.]*8760,dhw_l=[0.]*8760)
    s.update(other_electricity_kwh=[0.]*8760,pv_irradiation_w_m2=[0.]*8760)
    raw=p.model_dump(mode='json');raw['services_sha256']=a.digest(s)
    _,_,old=old_source(dhw=False,infiltration=0.)
    coil=old.coil_supplies['actual'][0].model_dump(mode='json')
    active=designs.ActiveSystems(method=designs.METHOD,ahu={'actual':raw},coil_supplies={'actual':[coil]})
    compiled=dict(actual=case,services=s,pipeline_active_original_services=deepcopy(s),
        pipeline_active_systems=active.model_dump(mode='json'),configuration_sha256=binding.digest(cfg.model_dump(mode='json')))
    out=coupling.coupled_systems(case,s,cfg,active_systems=active,compiled=compiled)
    assert len(out['physical_input'].zones)==2 and len(out['physical_input'].partitions)==1
    assert out['recoverable_loss_iterations']==2
    assert out['thermal']['annual_heating_need_kwh']==pytest.approx(.034*8760,abs=1e-6)
    assert out['systems']['carriers']['gas']==pytest.approx((.034+.0335916)*8760/.95,abs=1e-6)
    audit=out['current_ahu_result']['moisture_network_audit']
    assert audit['maximum_global_balance_residual_kg']<1e-12
    proof=binding.evaluate(cfg,compiled,out)
    assert proof['verified'],proof
    assert proof['source_book_recomputed']and proof['current_AHU_freshly_predicted']
    assert not proof['whole_PENB_accepted']and not proof['source_methods_accepted']
