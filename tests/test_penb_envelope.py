"""Hand-calculated boundary accounting, ground minimum and unheated interfaces."""
import pytest
from backend import penb_envelope as env,penb_assessment_calc as calc
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from penb_examples import candidate

BASIS=dict(title='Synthetic design conditions',edition='2026 hand calculation',sha256='c'*64,locator='Declared indoor20 / unheated10 / outdoor-10 temperatures')


def test_temperature_reduction_is_explicit_and_may_exclude_a_hotter_adjacent_space():
    assert env.reduction(20,10,-10)==pytest.approx(1/3)
    assert env.reduction(20,20,-10)==0
    assert env.reduction(20,25,-10)==0
    with pytest.raises(ValueError):env.reduction(0,0,0)
    with pytest.raises(ValueError):env.reduction(20,float('nan'),-10)


def test_independent_hand_sum_counts_only_heat_exchanging_area_and_ground_minimum():
    elements=[
        dict(id='wall',area_m2=20,u_assessed_w_m2k=.3,reduction_b=1),
        dict(id='slab',area_m2=10,u_assessed_w_m2k=.05,reduction_b=1,minimum_reference_ground_h_w_k=1.575),
        dict(id='unheated',area_m2=10,u_assessed_w_m2k=1,reduction_b=1/3),
        dict(id='same_temperature_neighbour',area_m2=100,u_assessed_w_m2k=2,reduction_b=0)]
    r=env.aggregate(elements,.014)
    # 6 wall + max(0.5,1.575) ground + 10/3 interface + 0.56 bridges.
    assert r['area_m2']==40
    assert r['htr_w_k']==pytest.approx(11.468333333333334)
    assert r['mean_u_w_m2k']==pytest.approx(.28670833333333334)
    assert not r['elements'][-1]['included_in_area'] and not r['can_issue']


def test_explicit_design_path_includes_heated_unheated_partition_once_and_excludes_its_outer_shell():
    from test_penb_ground_allocation import apply_test_assembly
    from test_penb_workflow import supplied
    from backend.penb_envelope import DesignConditions
    from backend import penb_workflow
    doc=apply_test_assembly(supplied(demo_document('envelope-unheated')))
    cfg=penb_workflow.configuration(doc)
    # Component fixture: the whole-project evidence gate correctly refuses a
    # changed thermal role without new evidence, so take the explicit research
    # configuration before varying that role for this boundary-accounting test.
    doc.rooms[1].thermal_role='unconditioned'
    cfg.envelope_design=DesignConditions(source_basis=BASIS,outdoor_temperature_c=-10,
        zone_temperatures_c={r.id:10 if r.thermal_role=='unconditioned' else 20 for r in doc.rooms})
    compiled=compile_project(doc,cfg)
    actual=calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    unheated_id=doc.rooms[1].id
    interfaces=[e for e in actual['elements'] if e['boundary']=='UnheatedZone']
    assert interfaces and len({e['id'] for e in interfaces})==len(interfaces)
    assert all(e['adjacent_zone_id']==unheated_id and e['reduction_b']==pytest.approx(1/3) for e in interfaces)
    assert all(e['zone_id']!=unheated_id for e in actual['elements'])
    assert actual['thermal_bridges_w_k']==pytest.approx(cfg.thermal_bridge_delta_u*actual['area_m2'])
    assert any(e['boundary']=='Ground' and e['reduction_b']==1 for e in actual['elements'])
    # Different reference floor resistances in one physical slab must remain
    # unsupported rather than be hidden by averaging the unheated room away.
    with pytest.raises(ValueError,match='rozporné společné'):calc.reference(compiled,cfg)


def test_cooling_only_office_remains_on_the_building_boundary_in_every_role():
    from backend.models import Document, Room
    from backend import epb_building, penb_pipeline_services, penb_reference_calculation

    doc=Document(id='cooling-only-office',name='Synthetic cooling-only office',rooms=[
        Room(id='office',name='Office',height=3.,floor_boundary='outdoors',
            polygon=[(0,0),(8,0),(8,5),(0,5)]),
        Room(id='buffer',name='Unconditioned neighbour',height=3.,floor_boundary='outdoors',
            thermal_role='unconditioned',polygon=[(8,0),(12,0),(12,5),(8,5)])])
    cfg=candidate(doc)
    cfg.hot_water.enabled=False
    for zid,use in cfg.zones.items():
        use.profile_id='Adm1'
        use.residential=use.heating_enabled=False
        use.cooling_enabled=zid=='office'
    cfg.envelope_design=env.DesignConditions(source_basis=BASIS,outdoor_temperature_c=-12.,
        zone_temperatures_c={'office':24.,'buffer':12.})
    cfg.reference_selection_policy='source_checked_geometry'
    compiled=compile_project(doc,cfg)
    partition,=compiled['actual'].partitions
    cfg.reference_boundary_contexts={partition.id:penb_reference_calculation.UnheatedBoundaryContext(
        adjacent='unheated_internal',source_basis=BASIS)}
    refs=penb_reference_calculation.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    by_role={'actual':(compiled['actual'],None),**{role:(ref['case'],ref['limits']) for role,ref in refs.items()}}
    external_area=sum(row['area_m2'] for row in compiled['envelope'] if row['zone_id']=='office')
    for role,(case,limits) in by_role.items():
        is_ref=role!='actual'
        result=calc.envelope_indicator(compiled,case,configuration=cfg,reference_u=limits,
            reference_purpose=role if is_ref else None)
        partition,=[row for row in result['elements'] if row['boundary']=='UnheatedZone']
        assert partition['adjacent_zone_id']=='buffer' and partition['area_m2']==pytest.approx(15.)
        assert partition['htr_w_k']==pytest.approx(15.*partition['u_assessed_w_m2k']/3.)
        assert result['area_m2']==pytest.approx(external_area+15.)
        assert {row['zone_id'] for row in result['elements']}=={'office'}
        thermal=epb_building.calculate(case,include_hourly=True)
        energy=penb_pipeline_services.calculate(thermal,compiled['services'],cfg,case=case,
            reference=is_ref,reference_purpose=role if is_ref else None)
        assert thermal['annual_heating_need_kwh']==energy['end_uses']['heating']==0.
        assert thermal['annual_cooling_need_kwh']>0. and energy['end_uses']['cooling']>0.


def test_single_whole_slab_reference_applies_public_ground_minimum():
    from test_penb_ground import apply_test_slab
    from test_penb_workflow import supplied
    from backend import penb_workflow
    doc=demo_document('envelope-ground-minimum');doc.rooms=doc.rooms[:1]
    doc=apply_test_slab(supplied(doc))
    cfg=penb_workflow.configuration(doc)
    cfg.envelope_design=env.DesignConditions(source_basis=BASIS,outdoor_temperature_c=-15,zone_temperatures_c={'living':20})
    compiled=compile_project(doc,cfg);reference,limits=calc.reference(compiled,cfg)
    ref=calc.envelope_indicator(compiled,reference,reference_u=limits,configuration=cfg)
    ground=next(e for e in ref['elements'] if e['boundary']=='Ground')
    assert ground['minimum_reference_ground_h_w_k']==pytest.approx(ground['area_m2']*limits[ground['id']]*15/35)
    assert ground['htr_w_k']>=ground['minimum_reference_ground_h_w_k']
    assert ref['thermal_bridge_delta_u']==pytest.approx(.014)


def test_explicit_design_refuses_a_harmonic_ground_substitute():
    doc=demo_document('ground-needs-model');cfg=candidate(doc)
    cfg.envelope_design=env.DesignConditions(source_basis=BASIS,outdoor_temperature_c=-10,
        zone_temperatures_c={r.id:20 for r in doc.rooms})
    compiled=compile_project(doc,cfg)
    with pytest.raises(ValueError,match='model ISO13370'):calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)


@pytest.mark.parametrize('second_room',[False,True])
def test_calculated_buffer_design_temperature_enters_role_specific_uem(second_room):
    from backend import penb_reference_calculation as reference
    from backend.models import Room
    from test_penb_partial_contacts import document

    doc=document()
    if second_room:
        doc.rooms.append(Room(id='c',name='C',polygon=[(8,0),(12,0),(12,4),(8,4)],elevation=.8,height=2.5))
    for room in doc.rooms:
        room.floor_boundary='outdoors'
        if room.id!='a':room.thermal_role='unconditioned'
    cfg=candidate(doc)
    cfg.reference_selection_policy='source_checked_geometry'
    inputs={'b':dict(outdoor_ventilation_w_k=6.,outdoor_bridges_w_k=2.,direct_gains_w=120.)}
    if second_room:
        inputs['c']=dict(outdoor_ventilation_w_k=1.,outdoor_bridges_w_k=1.,direct_gains_w=20.)
    balances={role:dict(source_basis=BASIS,rooms=inputs,
        links=[dict(zone_a='a',zone_b='b',ventilation_w_k=3.,bridges_w_k=1.)])
        for role in ('actual','classification','requirement')}
    cfg.envelope_design=env.DesignConditions(source_basis=BASIS,outdoor_temperature_c=-10,
        zone_temperatures_c={'a':20.},unconditioned_balance_by_role=balances)
    compiled=compile_project(doc,cfg)
    contexts={e['id']:dict(adjacent='unheated_external',source_basis=BASIS)
              for e in compiled['reference_elements'] if e['boundary']=='Internal' and 'a' in (e['zone_a'],e['zone_b'])}
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=contexts)
    results={}
    for role,model in [('actual',dict(case=compiled['actual'],limits=None)),*refs.items()]:
        result=calc.envelope_indicator(compiled,model['case'],configuration=cfg,
            reference_u=model['limits'],reference_purpose=role)
        envelope=result['unconditioned_design_balance']
        h_b=sum(e['area_m2']*e['u_w_m2k'] for e in compiled['envelope'] if e['zone_id']=='b')+8.
        interfaces=[e for e in result['elements'] if e['boundary']=='UnheatedZone']
        assert interfaces and {e['adjacent_zone_id'] for e in interfaces}=={'b'}
        h_ab=4.+sum(p.area_m2*(model['limits'][p.id] if model['limits'] is not None else
            cfg.constructions[compiled['partition_constructions'][p.id]].u_w_m2k)
            for p in model['case'].partitions if {p.zone_a,p.zone_b}=={'a','b'})
        rhs_b=20*h_ab-10*h_b+120.
        if second_room:
            h_c=sum(e['area_m2']*e['u_w_m2k'] for e in compiled['envelope'] if e['zone_id']=='c')+2.
            h_bc=sum(p.area_m2*cfg.constructions[compiled['partition_constructions'][p.id]].u_w_m2k
                     for p in model['case'].partitions if {p.zone_a,p.zone_b}=={'b','c'})
            rhs_c=-10*h_c+20.
            denominator=(h_b+h_ab+h_bc)*(h_c+h_bc)-h_bc**2
            t_b=(rhs_b*(h_c+h_bc)+rhs_c*h_bc)/denominator
            t_c=(rhs_c+h_bc*t_b)/(h_c+h_bc)
            assert envelope['temperatures_c']['c']==pytest.approx(t_c)
        else:
            t_b=rhs_b/(h_b+h_ab)
        assert envelope['temperatures_c']['b']==pytest.approx(t_b)
        assert envelope['max_residual_w']<1e-9
        assert all(e['reduction_b']==pytest.approx((20-t_b)/30) for e in interfaces)
        assert all(e['htr_w_k']==pytest.approx(e['area_m2']*e['u_assessed_w_m2k']*(20-t_b)/30) for e in interfaces)
        results[role]=t_b
    assert len(set(results.values()))==3
    assert cfg.envelope_design.zone_temperatures_c=={'a':20.}
    with pytest.raises(ValueError,match='výpočtovou roli'):
        calc.envelope_indicator(compiled,refs['classification']['case'],configuration=cfg,
            reference_u=refs['classification']['limits'])

    case=compiled['actual']
    unheated=next(z for z in case.zones if z.id=='b')
    changed_surface=unheated.surfaces[0].model_copy(update={'boundary':'ground'})
    changed_zone=unheated.model_copy(update={'surfaces':[changed_surface,*unheated.surfaces[1:]]})
    changed_case=case.model_copy(update={'zones':[changed_zone if z.id=='b' else z for z in case.zones]})
    with pytest.raises(ValueError,match='zemina.*vlastní metodu'):
        calc.envelope_indicator(compiled,changed_case,configuration=cfg)


def test_unanchored_design_balance_is_rejected_without_implicit_temperature():
    from types import SimpleNamespace

    balances={role:dict(source_basis=BASIS,rooms={'b':dict(
        outdoor_ventilation_w_k=0.,outdoor_bridges_w_k=0.,direct_gains_w=0.)})
        for role in ('actual','classification')}
    design=env.DesignConditions(source_basis=BASIS,outdoor_temperature_c=-10,
        zone_temperatures_c={'a':20.},unconditioned_balance_by_role=balances)
    case=SimpleNamespace(zones=[SimpleNamespace(id='a'),SimpleNamespace(id='b',surfaces=[])],
        partitions=[],air_links=[],thermal_links=[],operative_bridge_links=None,directed_airflow=None)
    with pytest.raises(ValueError,match='bez tepelné vazby'):
        env.resolve_design_temperatures(case,design,{'a'},'actual')


def test_czech_design_table_is_source_bound_and_only_enters_envelope_accounting():
    from backend import penb_reference_calculation as reference
    from test_penb_partial_contacts import document

    doc=document()
    for room in doc.rooms:
        room.floor_boundary='outdoors'
        if room.id=='b':room.thermal_role='unconditioned'
    cfg=candidate(doc)
    cfg.reference_selection_policy='source_checked_geometry'
    cfg.envelope_design=env.DesignConditions(source_basis=BASIS,outdoor_temperature_c=-18,
        zone_temperatures_c={'a':20},unconditioned_na4_by_zone={'b':dict(
            room_type='internal_staircase',staircase_storey=5,source_basis=BASIS)})
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    compiled=compile_project(doc,cfg)
    fixed=cfg.model_copy(update={'envelope_design':env.DesignConditions(source_basis=BASIS,
        outdoor_temperature_c=-18,zone_temperatures_c={'a':20,'b':3})})
    # The audit fingerprint covers the input configuration; physical operands must match.
    exclude={'partitions': {'__all__': {'source_basis'}}}
    assert compiled['actual'].model_dump(exclude=exclude)==compile_project(doc,fixed)['actual'].model_dump(exclude=exclude)
    contexts={e['id']:dict(adjacent='unheated_external',source_basis=BASIS)
              for e in compiled['reference_elements'] if e['boundary']=='Internal'}
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=contexts)
    for role,model in [('actual',dict(case=compiled['actual'],limits=None)),*refs.items()]:
        result=calc.envelope_indicator(compiled,model['case'],configuration=cfg,
            reference_u=model['limits'],reference_purpose=role)
        audit=result['unconditioned_design_tabular']
        assert audit['role']==role
        assert audit['rooms']['b']['source_basis']==BASIS
        assert audit['temperatures_c']=={'b':3}
        interfaces=[e for e in result['elements'] if e['boundary']=='UnheatedZone']
        assert interfaces and all(e['adjacent_zone_id']=='b' for e in interfaces)
        assert all(e['reduction_b']==pytest.approx(17/38) for e in interfaces)
        assert all(e['htr_w_k']==pytest.approx(e['area_m2']*e['u_assessed_w_m2k']*17/38)
                   for e in interfaces)
    assert cfg.envelope_design.zone_temperatures_c=={'a':20}


def test_na4_requires_exact_climate_column_and_justified_value_within_ranges():
    source=dict(source_basis=BASIS,room_type='basement_fully_below_grade')
    for invalid in (None,4.9,10.1):
        with pytest.raises(ValueError,match='normového intervalu'):
            env.UnconditionedNA4Room(**source,selected_temperature_c=invalid)
    cellar=env.UnconditionedNA4Room(**source,selected_temperature_c=8)
    assert cellar.temperature(-15)==8
    with pytest.raises(ValueError,match='zimní návrhovou teplotu'):
        cellar.temperature(-16)
    with pytest.raises(ValueError,match='tutéž zónu'):
        env.DesignConditions(source_basis=BASIS,outdoor_temperature_c=-15,
            zone_temperatures_c={'a':20},unconditioned_na4_by_zone={'a':cellar})
