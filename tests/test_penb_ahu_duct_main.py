"""Native/source transport and analytic duct integration, not PENB E2E."""
from copy import deepcopy
import math
import pytest
from backend import penb_ahu_duct_main as ducts,penb_active_composition as comp
from backend import penb_active_systems as systems,epb_building
from backend.penb_active_ahu_models import digest
from test_penb_active_combinations import source
from test_penb_active_ahu_annual import basis
from test_penb_active_intake import context as intake_context


def network(active,inside=False):
    p=active.ahu['actual']
    section=dict(id='physical-branch-1',source_basis=basis('actual-duct-product'),
        conductance_w_k=1.204*100*.000279*1000*math.log(2),
        ambient_source='current_native_room_air' if inside else 'source_hourly_unconditioned_temperature',
        ambient_basis=basis('live-duct-surroundings'))
    if inside:section.update(destination_zone_id='Z1',room_convective_fraction=.4,room_heat_split_basis=basis('independent-40percent-convective'))
    else:section['ambient_temperature_c']=[10.]*8760
    return dict(method='source-owned-post-AHU-tight-supply-distribution-v1',system_id='supply-distribution',
        source_basis=basis('duct-inventory'),role='actual',physical_input_sha256=p.physical_input_sha256,
        services_sha256=p.services_sha256,period_id=p.period_id,calendar=p.calendar,
        control_boundary='source_AHU_unit_outlet_before_downstream_distribution',control_boundary_basis=basis('unit-outlet-controller'),
        paths=[dict(physical_path_id='branch-path',source_basis=basis('path'),supply_zone_id='Z1',sections_in_flow_order=[section])])


def prepared(inside=False):
    cfg,c,a=source(dhw=False,infiltration=0.)
    raw=a.model_dump(mode='json');raw['supply_ducts']={'actual':network(a,inside)}
    a=systems.ActiveSystems.model_validate(raw)
    native=c['actual'];engine,sha=epb_building.result_implementation(native)
    thermal=dict(input_sha256=comp.physical_sha(native),engine=engine,implementation_sha256=sha,
        hours_calculated=8760,warmup_hours=744,
        hourly=[dict(zones={'Z1':dict(air_temperature_c=30. if inside else 20.)}) for _ in range(8760)])
    return cfg,c,a,thermal


@pytest.fixture(scope='module')
def predictions():
    values={}
    for inside in (False,True):
        cfg,c,a,t=prepared(inside);before=deepcopy(t)
        result=comp.predict_ahu(a,cfg,c['services'],c['actual'],t,'actual')
        assert t==before
        values[inside]=(cfg,c,a,t,result)
    return values


def test_external_distribution_uses_unit_outlet_and_real_outdoor_duct_only(predictions):
    cfg,c,a,t,r=predictions[False];row=r['zones']['Z1']['hourly'][0]
    assert row['AHU_outlet_before_distribution_c']==pytest.approx(20.)
    assert row['supply_temperature_c']==pytest.approx(15.)
    assert r['bound_supply_by_zone']['Z1'].supply_temperature_c[0]==pytest.approx(15.)
    d=r['post_AHU_distribution'];q=d['paths'][0]['hourly'][0]
    assert q['signed_heat_to_external_kwh']==pytest.approx(1.204*100*.000279*5)
    assert d['room_heat_w']=={}
    assert q['native_minus_AHU_duct_heat_convention_kwh']==pytest.approx((.034-1.204*100*.000279)*5)
    assert not d['extra_generator_heat_or_fan_electricity_added']


def test_room_distribution_binds_negative_air_and_radiant_source_without_fake_gain(predictions):
    cfg,c,a,t,r=predictions[True];d=r['post_AHU_distribution'];row=r['zones']['Z1']['hourly'][0]
    assert row['AHU_outlet_before_distribution_c']==pytest.approx(20.)
    assert row['supply_temperature_c']==pytest.approx(25.)
    q=-1.204*100*.000279*5*1000
    assert d['room_heat_w']['Z1']['convective_w'][0]==pytest.approx(q*.4)
    assert d['room_heat_w']['Z1']['radiant_w'][0]==pytest.approx(q*.6)
    current=comp.physical_with_ports(c['actual'],r,{'Z1':[0.]*8760},cfg)
    p=current.zones[0].signed_room_system_heat
    assert p.convective_w[0]==pytest.approx(q*.4) and p.radiant_w[0]==pytest.approx(q*.6)
    assert current.zones[0].hours[744].internal_gains_w==0.
    assert p.source_recipe_sha256==digest(a.supply_ducts['actual'].model_dump(mode='json'))
    assert comp.supply_difference(r,r)['direct_gain_w']==0.
    changed=deepcopy(r);changed['post_AHU_distribution']['room_heat_w']['Z1']['radiant_w'][0]+=1.
    assert comp.supply_difference(r,changed)['direct_gain_w']==1.


def test_source_owned_rebuild_and_counterfactual_strip_only_own_iterate(predictions):
    cfg,c,a,t,r=predictions[True]
    current=comp.physical_with_ports(c['actual'],r,{'Z1':[0.]*8760},cfg)
    raw=current.model_dump(mode='json')
    ducts.strip_own_room_ports(raw,a.supply_ducts['actual'])
    assert 'signed_room_system_heat' not in raw['zones'][0]
    prior=current.model_dump(mode='json');prior['zones'][0]['signed_room_system_heat']['source_recipe_sha256']='c'*64
    ducts.strip_own_room_ports(prior,a.supply_ducts['actual'])
    assert 'signed_room_system_heat' in prior['zones'][0]


def test_heat_port_does_not_recursively_hash_its_enclosing_native_context(predictions):
    _,c,_,_,r=predictions[True];a=deepcopy(r['post_AHU_distribution']);b=deepcopy(a)
    b['physical_input_sha256']='e'*64;b['effective_profile_sha256']='f'*64
    za=c['actual'].zones[0].model_dump(mode='json');zb=deepcopy(za)
    ducts.bind_room_port(za,a);ducts.bind_room_port(zb,b)
    assert za['signed_room_system_heat']==zb['signed_room_system_heat']
    b['room_heat_w']['Z1']['radiant_w'][0]+=1.
    zc=c['actual'].zones[0].model_dump(mode='json');ducts.bind_room_port(zc,b)
    assert zc['signed_room_system_heat']['source_result_sha256']!=za['signed_room_system_heat']['source_result_sha256']


def test_duct_family_has_source_owner_and_exact_role_context():
    cfg,c,a,t=prepared();payload=a.supply_ducts['actual'].model_dump(mode='json')
    systems.validate_sidecar('ventilation',dict(supply_ducts={'actual':payload}))
    with pytest.raises(ValueError):systems.validate_sidecar('heating',dict(supply_ducts={'actual':payload}))
    raw=a.model_dump(mode='json');raw['supply_ducts']['actual']['physical_input_sha256']='d'*64
    with pytest.raises(ValueError,match='stejnou'):systems.ActiveSystems.model_validate(raw)
    raw=a.model_dump(mode='json');raw['supply_ducts']['classification']=raw['supply_ducts'].pop('actual')
    with pytest.raises(ValueError):systems.ActiveSystems.model_validate(raw)


@pytest.mark.parametrize('mutation',['duplicate_path','duplicate_section','missing_room','fake_room_temperature'])
def test_paths_cannot_duplicate_or_replace_the_live_room_boundary(mutation):
    cfg,c,a,t=prepared(True);raw=a.model_dump(mode='json');n=raw['supply_ducts']['actual'];p=n['paths'][0];s=p['sections_in_flow_order'][0]
    if mutation=='duplicate_path':n['paths'].append(deepcopy(p))
    if mutation=='duplicate_section':p['sections_in_flow_order'].append(deepcopy(s))
    if mutation=='missing_room':s['destination_zone_id']='absent'
    if mutation=='fake_room_temperature':s['ambient_temperature_c']=[20.]*8760
    with pytest.raises(ValueError):
        selected=systems.ActiveSystems.model_validate(raw)
        comp.predict_ahu(selected,cfg,c['services'],c['actual'],t,'actual')


def test_unselected_active_design_serialization_is_preserved():
    _,_,active=source(dhw=False)
    assert 'supply_ducts' not in active.model_dump(mode='json')


def test_consumed_duct_book_reaches_actual_G_without_claiming_heat_is_saved_fuel(predictions):
    from backend import penb_active_reporting as reporting
    from test_penb_active_reporting import closed
    cfg,c,active,_,ahu=predictions[True]
    result=dict(cases={'actual':dict(systems=dict(active_systems_design=active.model_dump(mode='json'),
        active_systems_source_ports=dict(role='actual',design_sha256=digest(active.model_dump(mode='json')),
            physical_input_sha256=comp.physical_sha(c['actual']),services_sha256=digest(c['services']),active_AHU=ahu)))})
    before=deepcopy(result)
    out=reporting.systems_table(result,closed())
    d=out['active_AHU'][0]['post_AHU_distribution']
    expected=-1.204*100*.000279*5*8760
    assert d['paths'][0]['signed_heat_to_surroundings_kwh']==pytest.approx(expected)
    assert d['recipient_rooms'][0]['convective_kwh']==pytest.approx(.4*expected)
    assert d['recipient_rooms'][0]['radiant_kwh']==pytest.approx(.6*expected)
    assert d['heat_is_signed_not_automatically_useful_or_saved_fuel']
    assert not d['full_normative_network_accepted'] and not out['can_issue']
    assert result==before


@pytest.mark.parametrize('change',['role','profile','path','year','opposite','split','boundary'])
def test_duct_reporting_rejects_foreign_or_unclosed_heat_book(predictions,change):
    _,c,active,_,ahu=predictions[True];b=deepcopy(ahu['post_AHU_distribution'])
    if change=='role':b['role']='classification'
    elif change=='profile':b['source_profile_sha256']='e'*64
    elif change=='path':b['paths'][0]['physical_path_id']='foreign'
    elif change=='year':b['paths'][0]['hourly'].pop()
    elif change=='opposite':b['room_heat_w']['Z1']['radiant_w'][0]+=1.
    elif change=='split':b['paths'][0]['hourly'][0]['room_heat_kwh']['Z1']['radiant_kwh']+=1.
    elif change=='boundary':b['paths'][0]['hourly'][0]['signed_heat_to_external_kwh']+=1.
    with pytest.raises(ValueError):ducts.reporting_summary(b,active.supply_ducts['actual'],
        physical_input_sha256=comp.physical_sha(c['actual']),services_sha256=digest(c['services']))


def test_real_next_save_API_keeps_duct_products_and_schedules_and_rebinds_only_context(intake_context):
    from backend import penb,penb_workflow,penb_project_adapter,penb_active_intake as intake
    from test_penb_active_ahu_annual import profile
    from test_penb_active_intake import _diff
    doc,body,_,client=intake_context;records=penb.input_map(doc);zid=doc.rooms[0].id
    zones=deepcopy(records['zones']);zones['value']['calculation']['zones'][zid].update(mechanical_ventilation=True,heat_recovery_efficiency=0.,fan_count=2)
    vent=deepcopy(records['ventilation']);vent['value'].update(mode='mechanical',details='Authored source-only duct and AHU preparation witness.')
    draft=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[zones,vent]))
    cfg=penb_workflow.configuration(draft);compiled=penb_project_adapter.compile_project(draft,cfg)
    a=profile(compiled['actual'],compiled['services']).model_dump(mode='json')
    a['zones'][0].update(zone_id=zid,air_volume_m3=compiled['services']['zones'][zid]['volume_m3'],
        unrecovered_flow_m3_h=[cfg.zones[zid].infiltration_air_changes*compiled['services']['zones'][zid]['volume_m3']]*8760)
    a.update(physical_input_sha256='a'*64,services_sha256='b'*64)
    _,_,old=source(dhw=False);coil=old.coil_supplies['actual'][0].model_dump(mode='json');coil['zone_id']=zid
    synthetic=type('SourceProfile',(),{'ahu':{'actual':type('Profile',(),{k:a[k] for k in ('physical_input_sha256','services_sha256','period_id','calendar')})()}})()
    n=network(synthetic);n['paths'][0]['supply_zone_id']=zid
    vent['source_refs']=[dict(asset_id='active-original',page=1)]
    vent['value']['pipeline_systems']=dict(ahu={'actual':a},coil_supplies={'actual':[coil]},supply_ducts={'actual':n})
    raw=body.model_dump(mode='json');raw['inputs'].extend([penb.Input.model_validate(zones).model_dump(mode='json'),penb.Input.model_validate(vent).model_dump(mode='json')])
    before=intake.Request.model_validate(raw).model_dump(mode='json')
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs',json=before)
    assert response.status_code==200,response.text[:1500]
    after={r['key']:r for r in response.json()['configuration']['inputs']}
    for row in before['inputs']:
        changes=set(_diff(row,after[row['key']]))
        if row['key']=='ventilation':
            expected={f'/value/pipeline_systems/{family}/actual/{field}' for family in ('ahu','supply_ducts')
                for field in ('physical_input_sha256','services_sha256')}
            assert changes==expected
    assert response.json()['numeric_equipment_schedules_and_source_operands_unchanged']


@pytest.mark.parametrize('inside',[False,True])
def test_analytic_duct_native_and_gas_source_fixed_point_has_one_heat_budget(inside):
    """One independent adiabatic-room circuit, not a building/vendor E2E."""
    from backend import penb_active_coupling as coupling,penb_active_acceptance as binding
    cfg,c,active=source(dhw=False,infiltration=0.)
    raw=c['actual'].model_dump(mode='json')
    # Isolate heat-port conservation using one identical declared thermal
    # coefficient. This does not replace either national default convention.
    for z in raw['zones']:
        z['air_capacity_wh_m3k']=1.204*.000279*1000
        z['temperature_control']=dict(kind='air',source_basis=basis('analytical-fixed-air-control'))
    physical=epb_building.Building.model_validate(raw);c['actual']=physical
    a=active.model_dump(mode='json');a['ahu']['actual']['physical_input_sha256']=comp.physical_sha(physical)
    if inside:
        z=a['ahu']['actual']['zones'][0]
        z['supply_target_temperature_c']=[10.]*8760;z['sensible_recovery_efficiency']=0.
    active=systems.ActiveSystems.model_validate(a)
    a=active.model_dump(mode='json');a['supply_ducts']={'actual':network(active,inside)}
    active=systems.ActiveSystems.model_validate(a)
    c['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(physical,c['services'],cfg,active_systems=active,compiled=c)
    expected=2*1.204*100*.000279*5*8760/.95
    assert result['systems']['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(expected,abs=1e-5)
    ports=result['current_ahu_result']['post_AHU_distribution']
    assert all(abs(r['native_minus_AHU_duct_heat_convention_kwh'])<1e-12 for r in ports['paths'][0]['hourly'])
    if inside:
        assert result['physical_input'].zones[0].signed_room_system_heat is not None
        assert result['current_ahu_result']['zones']['Z1']['hourly'][0]['supply_temperature_c']==pytest.approx(15.)
        from backend import penb_active_variants
        counterfactual=penb_active_variants.thermal_counterfactual(result['physical_input'],active,cfg,c['services'])
        assert counterfactual['annual_heating_need_kwh']==pytest.approx(result['thermal']['annual_heating_need_kwh'],abs=1e-5)
        assert counterfactual['signed_room_system_heat_audit']['Z1']['radiant_kwh']<0.
        from backend import penb_section_e_heating_gains as section_e
        from test_penb_section_e_independent import source_services
        annual_loss=section_e._loss_report(result['physical_input'],source_services([0.]*8760),counterfactual,
            counterfactual['annual_heating_need_kwh'],recomputed_active=True,actual_ahu=None)
        duct_loss=1.204*100*.000279*5*8760
        assert annual_loss['losses_kwh']['ventilation']==pytest.approx(duct_loss)
        effects=annual_loss['loss_audit']['room_system_exchange']
        assert effects['net_loss_kwh']==pytest.approx(duct_loss)
        assert effects['zones']['Z1']['signed_ports'][0]['source']=='duct'
    proof=binding.evaluate(cfg,c,result)
    assert proof['verified'],proof
    from backend import penb_active_reporting
    from test_penb_active_reporting import closed
    report=penb_active_reporting.systems_table(dict(cases={'actual':{'systems':result['systems']}}),closed())
    assert 'post_AHU_distribution' in result['systems']['active_systems_source_ports']['active_AHU']
    assert report['active_AHU'][0]['post_AHU_distribution']['paths'][0]['physical_path_id']=='branch-path'


def test_annual_duct_and_cold_solar_store_replay_separate_room_sources():
    from backend import penb_active_coupling as coupling, penb_active_acceptance as binding
    from backend import penb_solar_thermal_main as solar_main
    from test_penb_solar_shared_store import system

    cfg, compiled, active = source(dhw=True,infiltration=0.)
    physical = compiled['actual']
    services = compiled['services']
    cfg.hot_water.hot_c = 55.
    services['zones']['Z1']['dhw_l'] = [3600/(4.18*45)]*8760
    active_raw = active.model_dump(mode='json')
    ahu = active_raw['ahu']['actual']
    ahu['services_sha256'] = digest(services)
    ahu['zones'][0]['supply_target_temperature_c'] = [10.]*8760
    ahu['zones'][0]['sensible_recovery_efficiency'] = 0.
    active = systems.ActiveSystems.model_validate(active_raw)
    active_raw['supply_ducts'] = {'actual':network(active,True)}
    active = systems.ActiveSystems.model_validate(active_raw)
    selected = system(8760, indoor=True)
    selected.method_a_store.thermal_zone_id = 'Z1'
    selected.method_a_store.layout.heaters_in_priority_order[0].layer = 4
    losses = [8., .02, .02, .02]
    selected.store.layer_loss_w_k = losses
    for layer, loss in zip(selected.method_a_store.layout.store.layers_bottom_to_top, losses):
        layer.loss_w_k = loss
    selected.collector.incidence_modifier = 0.
    compiled.update(configuration_sha256=binding.digest(cfg.model_dump(mode='json')),
        pipeline_active_systems=active.model_dump(mode='json'),
        pipeline_active_original_services=deepcopy(services),
        pipeline_solar_thermal=selected.model_dump(mode='json'))
    result = coupling.coupled_systems(physical,services,cfg,active_systems=active,compiled=compiled,
        solar_context=solar_main.context(cfg,selected))
    audit = result['thermal']['signed_room_system_heat_audit']['Z1']
    entries = {row['source_recipe_sha256']:row for row in audit['sources']}
    assert set(entries) == {digest(active.supply_ducts['actual'].model_dump(mode='json')),
                            solar_main.digest(selected.model_dump(mode='json'))}
    assert all(row['convective_kwh'] < 0. for row in entries.values())
    assert sum(row['convective_kwh']+row['radiant_kwh'] for row in entries.values()) == pytest.approx(
        result['thermal']['boundary_flow_audit']['annual']['signed_room_system_heat_net_kwh'])
    proof = binding.evaluate(cfg,compiled,result)
    assert proof['verified'], proof
