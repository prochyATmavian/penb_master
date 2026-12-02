"""One physical central plant with two real unequal-flow water rooms.

Independent common-return, capacity and water recurrence witnesses;
component/integration checks, not whole PENB or vendor acceptance.
"""
import ast,hashlib,json,math,textwrap
from copy import deepcopy
from pathlib import Path
import pytest
from backend import epb_building as b,penb_active_ahu_annual as a,penb_active_central_ahu as c
from backend import penb_active_moisture_network as water
from test_penb_active_ahu_D2 import prediction
from test_epb_building import analytic_case,BASIS
from test_penb_active_ahu_annual import coil


def source(kind='heating'):
    raw=analytic_case(outside=10.).model_dump(mode='json');raw['partition_coupling']='annex_d_previous_surface'
    for z,q,temp in zip(raw['zones'],[10.,30.],[20.,24.]):
        z['heating_convective_fraction']=1.;z['initial_temperature_c']=temp
        if kind=='cooling':z['cooling_capacity_w']=10000.
        for h in z['hours']:
            h['airflow_m3_h']=q;h['heating_setpoint_c']=temp
            if kind=='cooling':h.update(temperature_c=30.,cooling_enabled=True,cooling_setpoint_c=temp)
    case=b.Building.model_validate(raw);p,s=prediction(case);raw=p.model_dump(mode='json')
    for z,q in zip(raw['zones'],[10.,30.]):
        zid=z['zone_id'];z.update(flow_scope=c.BRANCH,initial_humidity_ratio_kg_kg=.004 if zid=='Z1'else .008,
            supply_target_temperature_c=[30.]*8760,auxiliary_electricity_kwh=[0.]*8760,sensible_recovery_efficiency=.5 if zid=='Z1'else 0.)
        z['heating_coil']['available_useful_capacity_kw']=[.1]*8760
        s['zones'][zid].update(mechanical_flow_m3_h=[q]*8760,outdoor_flow_m3_h=[q]*8760)
    follower=raw['zones'][1];follower['heating_coil']=None;follower['heating_coil_position']=None;follower['heating_coil_position_basis']=None
    raw['zones'][0].update(auxiliary_electricity_kwh=[.02]*8760,auxiliary_accounting='additional_ventilation_electricity')
    if kind=='cooling':
        for z in raw['zones']:z['supply_target_temperature_c']=[7.]*8760
        raw['zones'][0].update(sensible_recovery_efficiency=1.,cooling_coil=coil(available_useful_capacity_kw=[.03]*8760).model_dump(mode='json'))
    elif kind in {'steam','adiabatic'}:
        # Explicit critical room asks for water; one physical humidifier1g/h,
        # not1g/h multiplied by the number of downstream rooms.
        raw['zones'][0]['minimum_zone_rh_percent']=[45.]*8760
        if kind=='steam':
            raw['zones'][0]['humidifier']=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.001,energy_carrier='electricity')
            raw['zones'][0]['steam_generation']=dict(source_basis=BASIS,performance=dict(method='CSN730331-A82-electric-electrode-resistance',role='actual',technology='electric_electrode_or_resistance_steam',applicability_basis=BASIS),energy_method=dict(method='EN16798-Eq82-direct-delivered-steam-input'))
        else:
            raw['zones'][0]['humidifier']=dict(kind='adiabatic',source_basis=BASIS,maximum_water_kg_h=.001,
                design_water_kg_h=.001,design_airflow_m3_h=40.,specific_pump_energy_wh_m3=1.,pump_control='SPEED')
            raw['zones'][0].update(adiabatic_reheat_service='humidity',adiabatic_reheat_allocation_basis=BASIS)
    raw['services_sha256']=a.digest(s)
    raw['moisture_network']=dict(method=water.METHOD,source_basis=BASIS,
        adjacent_water_boundary='previous_hour_actual_donor_water_content',passive_zones=[])
    raw['central_groups']=[dict(method=c.METHOD,physical_device_id='ONE-real-plant',source_basis=BASIS,
        room_ids=['Z1','Z2'],equipment_owner_room_id='Z1',flow_boundary='balanced_all_outdoor_tight_ducts_zero_exchange',
        flow_boundary_basis=BASIS,return_mixing='current_air_temperature_previous_actual_water_flow_weighted',
        return_mixing_basis=BASIS,humidity_control='source_selected_critical_room',critical_room_id='Z1',
        humidity_control_basis=BASIS,auxiliary_allocation='actual_supply_flow_fraction_zero_flow_standby_to_equipment_owner',
        auxiliary_allocation_basis=BASIS)]
    return case,a.AnnualAHU.model_validate(raw),s


@pytest.fixture(scope='module',params=['heating','cooling','adiabatic'])
def executed(request):
    case,p,s=source(request.param);thermal=b.calculate(case,include_hourly=True)
    before=case.model_dump_json(),p.model_dump_json(),deepcopy(s)
    out=a.calculate(p,case=case,thermal=thermal,services=s,role='actual')
    assert before==(case.model_dump_json(),p.model_dump_json(),s)
    return request.param,case,p,s,thermal,out


def test_common_supply_has_one_budget_and_real_room_storage(executed):
    kind,case,p,s,t,out=executed;A=out['zones']['Z1'];B=out['zones']['Z2']
    ledger=out['central_device_audit'];assert ledger['one_shared_physical_budget_per_device']
    assert not ledger['whole_PENB_accepted']and not out['can_issue']
    rho=1.204;cp=.000279;q=40.;xe=.622*(611.2*math.exp(17.62*10/(243.12+10))*.5)/(101325-(611.2*math.exp(17.62*10/(243.12+10))*.5))
    xa=.004;xb=.008
    for n in range(9504):
        k=(n-744)%8760;ta=t['hourly'][k]['zones']['Z1']['air_temperature_c'];tb=t['hourly'][k]['zones']['Z2']['air_temperature_c']
        if kind=='heating':
            before=10+.5*((ta+3*tb)/4-10)
            expected=before+.1/(rho*q*cp)
            supply_x=xe
        elif kind=='adiabatic':
            supply_x=xe+.001/(rho*q)
        # Independent real100m3 room water storage with10/30 flows.
        if kind!='cooling':xa=(100*xa+10*supply_x)/110;xb=(100*xb+30*supply_x)/130
        if n<744:continue
        aa,bb=A['hourly'][k],B['hourly'][k]
        assert aa['supply_temperature_c']==pytest.approx(bb['supply_temperature_c'],abs=1e-10)
        assert aa['supply_humidity_ratio_kg_kg']==pytest.approx(bb['supply_humidity_ratio_kg_kg'],abs=1e-12)
        if kind=='heating':assert aa['supply_temperature_c']==pytest.approx(expected,abs=1e-10)
        if kind!='cooling':
            assert aa['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(xa,abs=1e-12)
            assert bb['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(xb,abs=1e-12)
        heat=aa['served_heating_kwh']+bb['served_heating_kwh'];cold=aa['served_cooling_kwh']+bb['served_cooling_kwh']
        assert heat<=.1+1e-12
        if kind=='cooling':assert cold==pytest.approx(.03,abs=1e-10)
        else:assert heat==pytest.approx(.1,abs=1e-12)
        assert aa['served_heating_kwh']==pytest.approx(heat/4,abs=1e-12)
        assert bb['served_heating_kwh']==pytest.approx(heat*3/4,abs=1e-12)
        assert aa['auxiliary_ventilation_electricity_kwh']+bb['auxiliary_ventilation_electricity_kwh']==pytest.approx(.02)
    assert out['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-12
    for zid in ('Z1','Z2'):
        assert out['bound_supply_by_zone'][zid].eligible_flow_m3_h==s['zones'][zid]['mechanical_flow_m3_h']
        assert out['zones'][zid]['moisture_steps']==9504


def test_every_central_device_budget_has_single_owner_and_complete_branches():
    case,p,s=source();raw=p.model_dump(mode='json')
    changes=[]
    x=deepcopy(raw);x['central_groups'][0]['room_ids']=['Z1','unknown'];changes.append(x)
    x=deepcopy(raw);x['central_groups'].append(deepcopy(x['central_groups'][0]));changes.append(x)
    x=deepcopy(raw);x['zones'][1]['heating_coil']=deepcopy(x['zones'][0]['heating_coil']);x['zones'][1]['heating_coil_position']='after_humidifier';x['zones'][1]['heating_coil_position_basis']=BASIS;changes.append(x)
    x=deepcopy(raw);x['zones'][1]['site_altitude_m']=2000.;changes.append(x)
    x=deepcopy(raw);x['central_groups']=None;changes.append(x)
    x=deepcopy(raw);x['moisture_network']=None;changes.append(x)
    for item in changes:
        with pytest.raises(ValueError):c.validate(a.AnnualAHU.model_validate(item),case,s,None)


def test_finite_component_source_projection_is_exactly_original_equations():
    root=Path(__file__).resolve().parents[1]
    original=ast.parse((root/'artifacts/penb-functional-continuation-2026-11-01/active-ahu-before-central.py').read_text())
    expected=next(n for n in original.body if isinstance(n,ast.FunctionDef)and n.name=='_predict_hour')
    got=next(n for n in ast.parse(Path(c.__file__).read_text()).body if isinstance(n,ast.FunctionDef)and n.name=='predict_branch')
    text=ast.unparse(got)
    proof=json.loads((root/'artifacts/penb-functional-continuation-2026-11-01/central-component-projection.json').read_text())
    # AST-unparse both retained replacements before exact inverse; no fuzzy
    # regex, acceptance token or change to an old equation is permitted.
    for r in proof['reviewed_inverse']:
        before=textwrap.indent(ast.unparse(ast.parse(textwrap.dedent(r['before']))),'    ');after=textwrap.indent(ast.unparse(ast.parse(textwrap.dedent(r['after']))),'    ')
        assert text.count(before)==1;text=text.replace(before,after,1)
    projected=ast.parse(text).body[0];projected.name='_predict_hour'
    assert isinstance(projected.body[0],ast.ImportFrom)
    assert projected.body[0].module=='penb_active_ahu_annual'
    projected.body.pop(0);projected.args.kwonlyargs.pop();projected.args.kw_defaults.pop()
    assert ast.dump(projected,include_attributes=False)==ast.dump(expected,include_attributes=False)


def test_one_actual_steam_budget_and_pump_budget_not_duplicated_per_room():
    for kind in ('steam','adiabatic'):
        case,p,s=source(kind);thermal=b.calculate(case,include_hourly=True)
        native={z.id:z for z in case.zones};prev={'Z1':.004,'Z2':.008}
        extra={z.zone_id:z.unrecovered_flow_m3_h for z in p.zones};incoming=water.graph(case)[0]
        views,fractions=c.views(p,s)
        records,actuals,audit=c.hour(p,p.central_groups[0],native=native,thermal=thermal,services=s,
            extra=extra,previous=prev,k=0,n=744,incoming=incoming,branch_views=views,fractions=fractions)
        assert audit['generated_humidifier_water_kg']==pytest.approx(.001,abs=1e-12)
        assert records['Z1']['supply_humidity_ratio_kg_kg']==pytest.approx(records['Z2']['supply_humidity_ratio_kg_kg'],abs=1e-12)
        if kind=='steam':
            assert sum(r['steam_electricity_kwh']for r in records.values())==pytest.approx(.001*.68,abs=1e-12)
        else:
            assert sum(r['humidifier_pump_electricity_kwh']for r in records.values())==pytest.approx(.04,abs=1e-12)
        assert actuals['Z1']['air_water_storage_coefficient_kg']==pytest.approx(120.4)
        assert actuals['Z2']['air_water_storage_coefficient_kg']==pytest.approx(120.4)


def test_shared_fan_heat_uses_aggregate_actual_book_and_off_standby_has_one_owner():
    case,p,s=source();raw=p.model_dump(mode='json')
    owner=raw['zones'][0]
    owner.update(fan_heat_method='existing_fan_book_sensible_fraction',fan_heat_fraction_to_supply=.5,
        fan_heat_fraction_basis=BASIS,supply_fan_temperature_rise_k=[.04*.5/(1.204*40*.000279)]*8760)
    book={'Z1':[.01]*8760,'Z2':[.03]*8760};pp=a.AnnualAHU.model_validate(raw)
    c.validate(pp,case,s,book)
    wrong=deepcopy(book);wrong['Z2'][3]=.04
    with pytest.raises(ValueError,match='aggregate electricity'):c.validate(pp,case,s,wrong)
    # Native air fan gain rho*q*dT in the two branches adds exactly to half
    # the ONE physical40Wh fan book; the service book itself is not added twice.
    assert sum(1.204*q*.000279*owner['supply_fan_temperature_rise_k'][0]for q in (10,30))==pytest.approx(.02)
    for z in s['zones'].values():z['mechanical_flow_m3_h'][0]=z['outdoor_flow_m3_h'][0]=0.
    views,fractions=c.views(p,s)
    assert fractions['Z1'][0]==fractions['Z2'][0]==0.
    assert views['Z1'].auxiliary_electricity_kwh[0]==.02
    assert views['Z2'].auxiliary_electricity_kwh[0]==0.


def test_true_common_humidity_interval_is_not_eq78_and79_untreated_requests():
    case,p,s=source('adiabatic');thermal=b.calculate(case,include_hourly=True)
    native={z.id:z for z in case.zones};prev={'Z1':.004,'Z2':.008}
    extra={z.zone_id:z.unrecovered_flow_m3_h for z in p.zones};incoming=water.graph(case)[0]
    state=c.common_state(p,p.central_groups[0],native=native,thermal=thermal,services=s,
        background=extra,previous=prev,k=0,n=744,incoming=incoming)
    z=p.zones[0];ta=thermal['hourly'][0]['zones']['Z1']['air_temperature_c']
    req=c.moisture.zone_need(c._boundary(p,z,native['Z1'].hours[744],ta,10.,0.,.004,0,[]))
    assert req['required_mechanical_supply_minimum_x']>req['required_mechanical_supply_maximum_x']
    assert state['required_min']<state['required_max']
    # Independent inversion of storage+flow room-water equation, not the
    # implementation's clamped untreated need. Real room volume100/flow10.
    assert state['required_min']==pytest.approx((110*req['minimum_zone_humidity_ratio_kg_kg']-100*.004)/10)
    assert state['required_max']==pytest.approx((110*req['maximum_zone_humidity_ratio_kg_kg']-100*.004)/10)


def test_shared_device_reaches_the_existing_two_pass_native_and_generation_book():
    from backend import penb_active_coupling as coupling,penb_active_systems as designs,penb_active_acceptance as binding
    from backend.penb_assessment_models import Generator
    from test_penb_assessment import service_fixture
    from test_penb_active_combinations import source as old_source
    case,p,s=source();cfg,_,_=service_fixture();raw=p.model_dump(mode='json')
    raw['zones'][0]['heating_coil']['available_useful_capacity_kw']=[1.]*8760
    raw['zones'][0]['auxiliary_electricity_kwh']=[0.]*8760
    raw['zones'][0]['supply_target_temperature_c']=[20.]*8760
    template=next(iter(cfg.zones.values())).model_copy(deep=True)
    cfg.zones={z:template.model_copy(deep=True)for z in s['zones']}
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.95,
        distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.)
    for zid,use in cfg.zones.items():
        use.infiltration_air_changes=0.;use.mechanical_ventilation=True;use.residential=False
        s['zones'][zid].update(lighting_kwh=[0.]*8760,reference_lighting_kwh=[0.]*8760,dhw_l=[0.]*8760)
    s.update(other_electricity_kwh=[0.]*8760,pv_irradiation_w_m2=[0.]*8760)
    raw['services_sha256']=a.digest(s)
    _,_,old=old_source(dhw=False,infiltration=0.)
    coils=[]
    for zid in ('Z1','Z2'):
        item=old.coil_supplies['actual'][0].model_dump(mode='json');item['zone_id']=zid;coils.append(item)
    active=designs.ActiveSystems(method=designs.METHOD,ahu={'actual':raw},coil_supplies={'actual':coils})
    compiled=dict(actual=case,services=s,pipeline_active_original_services=deepcopy(s),
        pipeline_active_systems=active.model_dump(mode='json'),configuration_sha256=binding.digest(cfg.model_dump(mode='json')))
    result=coupling.coupled_systems(case,s,cfg,active_systems=active,compiled=compiled)
    assert len(result['physical_input'].zones)==2 and len(result['physical_input'].partitions)==1
    assert result['current_ahu_result']['all_requested_states_met']
    ahu=result['current_ahu_result'];need=result['thermal']['annual_heating_need_kwh']
    heat=sum(z['annual']['served_heating_kwh']for z in ahu['zones'].values())
    assert result['systems']['carriers']['gas']==pytest.approx((need+heat)/.95,abs=1e-6)
    proof=binding.evaluate(cfg,compiled,result)
    assert proof['verified'],proof
    assert proof['source_book_recomputed']and proof['current_AHU_freshly_predicted']
    assert not proof['whole_PENB_accepted']and not proof['source_methods_accepted']
    assert len(ahu['central_device_audit']['groups'])==1
    source_audit=result['systems']['active_systems_source_ports']['central_cooling_sources']['ONE-real-plant']
    assert source_audit['physical_source_count']==1 and source_audit['allocated_branch_source_count']==0
    assert source_audit['hours']==8760 and not source_audit['full_method_or_PENB_accepted']


def test_original_single_cooling_source_equations_are_extracted_without_drift():
    from backend import penb_active_composition as composition
    root=Path(__file__).resolve().parents[1]
    old=(root/'artifacts/penb-functional-continuation-2026-11-01/active-composition-before-central-cooling.py').read_text()
    start=old.index("            if p.cooling_method=='absent_no_cooling_or_dehumidification':",old.index('def coil_energy_ports('))
    end=old.index('            weights={u:needs[u]/total',start)
    expected=ast.parse(textwrap.dedent(old[start:end])).body
    current=next(n for n in ast.parse(Path(composition.__file__).read_text()).body if isinstance(n,ast.FunctionDef)and n.name=='_coil_cooling_source')
    assert isinstance(current.body[-1],ast.Return)
    assert ast.dump(ast.Module(body=current.body[:-1],type_ignores=[]),include_attributes=False)==ast.dump(ast.Module(body=expected,type_ignores=[]),include_attributes=False)


def test_common_cooling_capacity_and_standby_controls_are_dispatched_only_once():
    from backend import penb_active_systems as designs,penb_active_composition as composition
    from test_penb_active_combinations import source as old_source
    from test_penb_cooling_generation import interval
    case,p,s=source('cooling');thermal=b.calculate(case,include_hourly=True)
    out=a.calculate(p,case=case,thermal=thermal,services=s,role='actual')
    _,_,old=old_source(dhw=False,infiltration=0.)
    template=old.coil_supplies['actual'][0].model_dump(mode='json')
    owner=deepcopy(template);owner.update(zone_id='Z1',cooling_method='EN16798-13-demand-following-air-compressor',
        cooling_source=interval()['compressor'])
    # Authored source product supports the attained coil-fluid temperature
    # in this dry30C ambient witness; no extrapolation of the old20C limit.
    owner['cooling_source']['maximum_outlet_c']=30.
    owner['cooling_source']['validity_basis']=BASIS
    owner['external_cooling_controls']['control_powers_kw']=[.02]
    owner['external_cooling_controls']['controls_operation_fraction']=1.
    follower=deepcopy(template);follower['zone_id']='Z2'
    active=designs.ActiveSystems(method=designs.METHOD,ahu={'actual':p},coil_supplies={'actual':[owner,follower]})
    result=composition.coil_energy_ports(active,out,case,s,'actual')
    assert len(result['central_cooling_source_records'])==1
    for k,record in enumerate(result['central_cooling_source_records']['ONE-real-plant']):
        assert record['external_controls_kwh']==.02
        assert record['removed_heat_kwh']==pytest.approx(.03,abs=1e-10)
        # Eq20c independent Carnot ratio uses actual attained cold-water
        # outlet and outdoor30C; capacity correction is not an EER factor.
        cp=owner['cooling_source'];fluid=out['zones']['Z1']['hourly'][k]['cooling_request_details']['actual_fluid_inlet_c']
        cond=max(30.,cp['minimum_condenser_inlet_c']);outlet=max(fluid,cp['minimum_outlet_c'])
        eer=cp['rated_eer']*((273.15+outlet)/(cond-outlet))/((273.15+cp['rated_evaporator_outlet_c'])/(cp['rated_condenser_inlet_c']-cp['rated_evaporator_outlet_c']))
        expected=.03/eer+.02
        assert result['cooling_electricity'][:,k].sum()+result['humidity_electricity'][:,k].sum()==pytest.approx(expected,abs=1e-10)
        assert result['cooling_electricity'][0,k]==pytest.approx(expected/4,abs=1e-10)
        assert result['cooling_electricity'][1,k]==pytest.approx(expected*3/4,abs=1e-10)
        assert all(result['source_records'][z][k]['source_count']==0 for z in ('Z1','Z2'))
    # A second whole compressor in a branch is a source-inventory error,
    # rather than another valid full nameplate/standby allowance.
    wrong=active.model_copy(deep=True);wrong.coil_supplies['actual'][1]=wrong.coil_supplies['actual'][0].model_copy(update={'zone_id':'Z2'})
    with pytest.raises(ValueError,match='only at its equipment owner'):composition.coil_energy_ports(wrong,out,case,s,'actual')


@pytest.mark.parametrize('separate_reference_flow', [False, True])
def test_reference_central_fans_use_one_shared_rated_flow_and_one_carrier_budget(separate_reference_flow):
    from backend import penb_active_composition as composition
    from backend import penb_active_coupling as coupling
    from backend.penb_active_systems import ActiveSystems, METHOD
    from test_penb_active_combinations import source as configuration_source

    cfg, base, old = configuration_source(dhw=False, infiltration=0.)
    case, profile, services = source()
    zone = cfg.zones['Z1']
    cfg.zones = {z.id: zone.model_copy(deep=True) for z in case.zones}
    original_meta = base['services']['zones']['Z1']
    for zid, meta in services['zones'].items():
        services['zones'][zid] = dict(dict(original_meta, **meta), residential=False)
    services = dict(base['services'], **services)
    if separate_reference_flow:
        for meta in services['zones'].values():
            typical = meta['mechanical_flow_m3_h']
            elevated = [flow + 15. for flow in typical]
            meta.update(reference_outdoor_flow_m3_h=typical,
                        outdoor_flow_m3_h=elevated, mechanical_flow_m3_h=elevated)
    raw = profile.model_dump(mode='json')
    group = raw['central_groups'][0]
    group['reference_fan_design'] = dict(nominal_flow_m3_h=80., fan_count=2, source_basis=BASIS)
    with pytest.raises(ValueError, match='referenční roli'):
        a.AnnualAHU.model_validate(raw)
    raw.update(role='classification', services_sha256=a.digest(services))
    if separate_reference_flow:
        # The default fixture deliberately undersizes the coil to test
        # unmet demand. Replay acceptance needs an attainable supply state.
        raw['zones'][0]['heating_coil']['available_useful_capacity_kw']=[1.]*8760
    for item in raw['zones']:
        item.update(reference_annual_heating_recovery_efficiency=.3,
            reference_annual_moisture_recovery_efficiency=.2, reference_recovery_parameter_basis=BASIS,
            reference_hourly_recovery_method_basis=BASIS, auxiliary_electricity_kwh=[0.]*8760)
    coilmap=old.coil_supplies['actual'][0].model_dump(mode='json')
    active=ActiveSystems.model_validate(dict(method=METHOD,ahu={'classification':raw},
        coil_supplies={'classification':[dict(coilmap,zone_id=z.id) for z in case.zones]}))
    expected=2*40.*1500.*.5426875/3600000
    from backend.penb_project_adapter import reference_service_flows
    reference_services=reference_service_flows(services)
    book=composition.fan_book(cfg,reference_services,reference=True,purpose='classification')
    from backend.penb_active_recirculation_main import fan_book
    selected=fan_book(active.ahu['classification'],book,reference_services,reference=True)
    assert selected['Z1'][0]==pytest.approx(expected*.25)
    assert selected['Z2'][0]==pytest.approx(expected*.75)
    with pytest.raises(ValueError, match='jmenovitý průtok'):
        fan_book(active.ahu['classification'],book,dict(reference_services,zones={
            'Z1':dict(reference_services['zones']['Z1'],mechanical_flow_m3_h=[60.]*8760),
            'Z2':reference_services['zones']['Z2']}),reference=True)
    result=coupling.coupled_systems(case,services,cfg,active_systems=active,
        is_reference=True,reference_purpose='classification')
    ledger=result['systems']
    assert ledger['carrier_end_uses_kwh']['electricity']['ventilation']==pytest.approx(8760*expected)
    assert sum(x['annual_electricity_kwh'] for x in ledger['reference_ventilation_fan_audit'].values())==pytest.approx(8760*expected)
    if separate_reference_flow:
        from backend import penb_active_acceptance as acceptance
        compiled=dict(actual=case,services=services,pipeline_active_original_services=services,
                      pipeline_active_systems=active.model_dump(mode='json'),
                      configuration_sha256=acceptance.digest(cfg.model_dump(mode='json')))
        proof=acceptance.evaluate(cfg,compiled,result,reference=True,purpose='classification')
        assert proof['verified'],proof
