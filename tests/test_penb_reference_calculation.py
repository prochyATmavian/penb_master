"""Reference-purpose arithmetic, geometry safeguards and a labeled DEKSOFT control."""
import copy
import calendar
import hashlib
import pytest
from backend import penb_reference_calculation as reference
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from backend.penb_envelope import DesignConditions
from penb_examples import candidate


BASIS = dict(title='Explicit synthetic reference input contract', edition='2026 controlled test',
    sha256='a'*64, locator='Hand-declared geometry and design temperatures; no vendor operands')


@pytest.fixture(scope='module')
def fixture():
    doc=demo_document('purpose-specific-reference')
    cfg=candidate(doc)
    compiled=compile_project(doc,cfg)
    cfg.envelope_design=DesignConditions(source_basis=BASIS,outdoor_temperature_c=-15,
        zone_temperatures_c={z.id:20 for z in compiled['actual'].zones})
    return cfg,compiled


@pytest.mark.parametrize('purpose,regime,expected',[
    ('classification','existing_or_changed',.7),
    ('requirement','existing_or_changed',1.),
    ('classification','nzeb_2022',.7),
    ('requirement','nzeb_2022',.7),
])
def test_public_purpose_selection_precedes_thermal_calculation(purpose,regime,expected):
    row=reference.reference_parameters(purpose=purpose,requirement_regime=regime)
    assert row['envelope_reduction_factor']==expected
    assert row['thermal_bridge_delta_u_w_m2k']==pytest.approx(expected*.02)
    assert not row['national_capacity_convention_accepted']


def test_unknown_purpose_or_regime_has_no_generic_fallback():
    for purpose,regime in [('sale','nzeb_2022'),('classification','unknown')]:
        with pytest.raises(ValueError,match='Neznámý účel'):
            reference.reference_parameters(purpose=purpose,requirement_regime=regime)


def test_detailed_recovery_reference_prepares_own_airflow_without_second_scalar():
    from backend import penb_reference_ventilation as ventilation
    doc=demo_document('Syntetická mechanicky větraná budova')
    cfg=candidate(doc)
    for use in cfg.zones.values():
        use.mechanical_ventilation=True
    cfg.reference_ventilation_convention=ventilation.CurrentHeatingReferenceConvention.model_validate(dict(
        method=ventilation.CURRENT_METHOD,references={role:{zid:dict(purpose=role,zone_id=zid,
            residential=use.residential,source_basis=BASIS,detailed_hourly_air_treatment_basis=BASIS)
            for zid,use in cfg.zones.items()} for role in ('classification','requirement')}))
    compiled=compile_project(doc,cfg)
    for role,entry in reference.build_references(compiled,cfg,requirement_regime='existing_or_changed').items():
        for zone in entry['case'].zones:
            detail=entry['audit']['reference_ventilation_recovery_audit'][zone.id]
            assert detail['mode']=='detailed_hourly_air_treatment'
            assert detail['source_basis']==BASIS
            assert detail['annual_heating_recovery_efficiency']==(0. if cfg.zones[zone.id].residential else .30)
            assert zone.reference_ventilation_recovery is None
            assert not any(hour.reference_ventilation_airflow_m3_h for hour in zone.hours)
            assert any(hour.airflow_m3_h for hour in zone.hours)
    with pytest.raises(ValueError,match='nepoužité referenční roli'):
        reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',requirement_applicable=False)


def test_legacy_classification_preserves_existing_construction_inputs(fixture):
    cfg,compiled=fixture
    row=reference.build_reference(compiled,cfg)
    for element in compiled['envelope']:
        assert row['limits'][element['id']]==pytest.approx(.7*cfg.reference_un20[element['construction']])
    assert row['case'].name==compiled['actual'].name+' · pracovní česká reference'
    assert row['audit']['selection_policy']=='declared_legacy'
    assert not row['audit']['reference_value_audit']
    assert not row['full_czech_penb_validated'] and not row['can_issue']


def test_two_complete_thermal_inputs_are_pure_and_independent(fixture):
    cfg,compiled=fixture
    actual_before=reference._digest(compiled['actual'].model_dump(mode='json'))
    config_before=reference._digest(cfg.model_dump(mode='json'))
    slots_before=set(compiled)
    result=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed')
    a,b=result['classification'],result['requirement']
    for ident,classification_u in a['limits'].items():
        assert b['limits'][ident]==pytest.approx(classification_u/.7)
    for az,bz in zip(a['case'].zones,b['case'].zones):
        assert bz.thermal_bridges_w_k==pytest.approx(az.thermal_bridges_w_k/.7)
        assert len(az.hours)==len(bz.hours)==9504
        assert az.hours[0] is not bz.hours[0]
    b['case'].zones[0].hours[0].heating_setpoint_c=21
    assert a['case'].zones[0].hours[0].heating_setpoint_c!=21
    assert reference._digest(compiled['actual'].model_dump(mode='json'))==actual_before
    assert reference._digest(cfg.model_dump(mode='json'))==config_before
    assert set(compiled)==slots_before
    assert a['thermal_input_sha256']!=b['thermal_input_sha256']


def test_nzeb_inputs_are_equal_numerically_but_never_aliased(fixture):
    cfg,compiled=fixture
    result=reference.build_references(compiled,cfg,requirement_regime='nzeb_2022')
    a,b=result['classification'],result['requirement']
    assert a['limits']==b['limits']
    assert a['case'] is not b['case'] and a['audit'] is not b['audit']
    assert a['audit']['parameters']['purpose']=='classification'
    assert b['audit']['parameters']['purpose']=='requirement'
    assert reference.build_references(compiled,cfg,requirement_regime='nzeb_2022',
        requirement_applicable=False)['requirement'] is None


def test_geometry_selects_current_rows_and_internal_recommended_u(fixture):
    cfg,compiled=fixture
    cfg=cfg.model_copy(deep=True)
    # Deliberately inconsistent legacy declarations may not override the
    # explicit source-checked selection path.
    cfg.reference_un20={key:.8 for key in cfg.reference_un20}
    row=reference.build_reference(compiled,cfg,selection_policy='source_checked_geometry')
    assert len(row['audit']['reference_value_audit'])==len(compiled['reference_elements'])
    for element in compiled['envelope']:
        expected=dict(wall=.30,roof=.24,floor=.45,window=1.5,door=1.7)[element['construction_kind']]
        assert row['limits'][element['id']]==pytest.approx(.7*expected)
    for partition in row['case'].partitions:
        assert partition.resistance_m2k_w==pytest.approx(1/1.8-2/7.63)
    assert not cfg.reference_selections


def test_generic_internal_selection_needs_explicit_design_temperatures(fixture):
    cfg,compiled=fixture
    cfg=cfg.model_copy(update={'envelope_design':None})
    with pytest.raises(ValueError,match='návrhové teploty'):
        reference.geometry_selections(compiled,cfg)


def test_refrigerated_envelope_uses_source_u_in_both_roles_and_includes_cooling_only_zone(tmp_path,monkeypatch):
    from backend import penb_assessment_calc, store
    from backend.models import Document, Opening, Room
    from backend.penb_declared_profiles import Profile

    monkeypatch.setattr(store, 'DATA', tmp_path)
    source = b'{"title": "Synthetic specialist report", "design_indoor_c": -20, "wall_normative_u": 0.11}'
    basis = {**BASIS, 'sha256': hashlib.sha256(source).hexdigest()}
    doc = Document(id='refrigerated-shell', name='Synthetic refrigerated shell', rooms=[Room(
        id='cold', name='Freezer', height=3, floor_boundary='outdoors',
        polygon=[(0,0),(8,0),(8,5),(0,5)], openings=[Opening(id='w1',wall=0,offset=1,width=1,height=1)])],
        evidence=[dict(id='cold-report', filename='report.json', kind='document', sha256=basis['sha256'])])
    path = tmp_path/'evidence'/doc.id/'cold-report'/'report.json'
    path.parent.mkdir(parents=True)
    path.write_bytes(source)
    cfg = candidate(doc)
    use = cfg.zones['cold']
    use.residential = use.heating_enabled = False
    use.cooling_enabled = True
    use.profile_id = 'DECLARED:cold'
    use.declared_profile = Profile(id=use.profile_id, label='Synthetic cold schedule',
        purpose='building_specific_use', source_basis=basis, hours=[dict(month=m, day=d, hour_ending=h, cooling_c=-20, air_changes_h=.3)
            for m in range(1,13) for d in range(1,calendar.monthrange(2001,m)[1]+1) for h in range(1,25)])
    preliminary = compile_project(doc,cfg)
    rows = preliminary['envelope']
    cfg.envelope_design = DesignConditions(source_basis=basis,outdoor_temperature_c=-12,zone_temperatures_c={'cold':-20},
        refrigerated_zones={'cold':dict(design_indoor_c=-20, source_basis=basis, normative_u_by_element={
            row['id']:dict(required_u_w_m2k=.11 if row['construction_kind'] in ('wall','window') else .16,source_basis=basis)
            for row in rows})})
    cfg.reference_selection_policy = 'source_checked_geometry'
    compiled = compile_project(doc,cfg)
    assert compiled['actual'].zones[0].heating_capacity_w == 0
    before = compiled['actual'].model_dump_json()
    actual = penb_assessment_calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    assert actual['area_m2'] == pytest.approx(sum(row['area_m2'] for row in rows))
    assert all(row['reduction_b'] == 1. for row in actual['elements'])
    refs = reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy=cfg.reference_selection_policy)
    for role in ('classification','requirement'):
        ref = refs[role]
        assert ref['audit']['refrigerated_envelope'] == compiled['refrigerated_envelope_audit']
        hour = ref['case'].zones[0].hours[744]
        assert hour.airflow_m3_h == pytest.approx(36.)
        assert hour.reference_ventilation_airflow_m3_h == 0
        for row in rows:
            expected = {'wall': .11, 'window': .143}.get(row['construction_kind'], .16)
            assert ref['limits'][row['id']] == expected
        aggregate = penb_assessment_calc.envelope_indicator(compiled,ref['case'],reference_u=ref['limits'],configuration=cfg)
        assert aggregate['htr_constructions_w_k'] == pytest.approx(sum(row['area_m2']*ref['limits'][row['id']] for row in rows))
    assert compiled['actual'].model_dump_json() == before


def _freezer_project(tmp_path, monkeypatch, *, stacked=False):
    from backend import store
    from backend.models import Document, Room
    from backend.penb_declared_profiles import Profile

    monkeypatch.setattr(store, 'DATA', tmp_path)
    source = b'{"design":"Synthetic -20 C freezer and unheated adjoining rooms"}'
    basis = {**BASIS, 'sha256': hashlib.sha256(source).hexdigest()}
    rooms = [
        Room(id=zid, name=zid, height=3., floor_boundary='outdoors', thermal_role=thermal_role,
            polygon=[(x, 0), (x+8, 0), (x+8, 5), (x, 5)])
        for zid, x, thermal_role in [('cold', 0, 'conditioned'), ('store', 8, 'unconditioned')]
    ]
    if stacked:
        rooms.extend(Room(id=zid, name=zid, height=3., elevation=elevation, floor_boundary='outdoors',
            thermal_role='unconditioned', polygon=rooms[0].polygon)
            for zid, elevation in [('upper', 3.), ('cellar', -3.)])
    doc = Document(id='freezer-warehouse', name='Freezer and unheated warehouse', rooms=rooms,
        evidence=[dict(id='design', filename='design.json', kind='document', sha256=basis['sha256'])])
    path = tmp_path/'evidence'/doc.id/'design'/'design.json'
    path.parent.mkdir(parents=True)
    path.write_bytes(source)
    cfg = candidate(doc)
    use = cfg.zones['cold']
    use.residential = use.heating_enabled = False
    use.cooling_enabled = True
    use.profile_id = 'DECLARED:freezer'
    use.declared_profile = Profile(id=use.profile_id, label='Synthetic freezer schedule',
        purpose='building_specific_use', source_basis=basis,
        hours=[dict(month=m, day=d, hour_ending=h, cooling_c=-20, air_changes_h=.3)
            for m in range(1, 13) for d in range(1, calendar.monthrange(2001, m)[1]+1) for h in range(1, 25)])
    return doc, cfg, basis, path


@pytest.mark.parametrize('mode,design_indoor_c', [
    pytest.param('deksoft_20_c', -20., id='vendor-comparison'),
    pytest.param(None, -20., id='colder-than-outdoors'),
    pytest.param(None, -18., id='equal-to-outdoors'),
    pytest.param('deksoft_design_c', -20., id='vendor-colder-than-outdoors'),
    pytest.param('deksoft_design_c', -18., id='vendor-equal-to-outdoors'),
])
def test_freezer_uem_on_deksoft_two_wall_network(tmp_path, monkeypatch, mode, design_indoor_c):
    from backend import epb_building, penb_assessment_calc, penb_assessment_pdf

    doc,cfg,basis,_=_freezer_project(tmp_path,monkeypatch)
    cfg.constructions['wall'].u_w_m2k=2.
    initial=compile_project(doc,cfg)
    wall,=initial['actual'].partitions
    outer_wall,=(row for row in initial['envelope'] if row['zone_id']=='store'
        and row['construction_kind']=='wall' and row['area_m2']==15.)
    norm_values={row['id']:dict(required_u_w_m2k=.11, source_basis=basis)
        for row in initial['envelope'] if row['zone_id']=='cold'}
    if mode:
        # Match the reported vendor U in this synthetic comparison. The
        # separate native case uses its independently sourced table value.
        comparison_u = .12 if mode=='deksoft_20_c' else .21
        norm_values[wall.id] = dict(required_u_w_m2k=comparison_u, source_basis=basis)
    roles=('actual','classification','requirement')
    cfg.reference_selection_policy='source_checked_geometry'
    cfg.reference_boundary_contexts={wall.id:reference.UnheatedBoundaryContext(adjacent='unheated_internal',source_basis=basis)}
    cfg.envelope_design=DesignConditions(source_basis=basis,outdoor_temperature_c=-18.,
        zone_temperatures_c={'cold':design_indoor_c},
        unconditioned_balance_by_role={role:dict(source_basis=basis,rooms={'store':dict(
            outdoor_ventilation_w_k=0.,outdoor_bridges_w_k=0.,direct_gains_w=0.)},
            links=[dict(zone_a='cold',zone_b='store',ventilation_w_k=0.,bridges_w_k=0.)] if role=='actual' else [])
            for role in roles},
        refrigerated_zones={'cold':dict(design_indoor_c=design_indoor_c, source_basis=basis,
            uem_temperature_convention=mode, normative_u_by_element=norm_values,
            unheated_wall_table_1=None if mode else {wall.id:basis})})
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    # Extract the two observed links from a closed model; this only tests the
    # isolated Uem network, not a building simulation on incomplete geometry.
    network=dict(compiled,envelope=[])
    # Source: artifacts/penb-freezer-deksoft-2026-11-09/deksoft-balance-outdoor.txt.
    observed={'actual':(1.,.50,15.,15.), 'classification':(-15.61,.94,1.69,1.88),
        'requirement':(-15.51,.93,1.68,1.96)}
    if mode=='deksoft_design_c':
        # Source: deksoft-uem-raw-minus20.txt and deksoft-uem-raw-equal.txt.
        observed = ({role:(-18.,0.,0.,0.) for role in roles} if design_indoor_c==-18.
            else {'actual':(-19.,.50,15.,15.), 'classification':(-18.20,.90,2.83,3.02),
                  'requirement':(-18.21,.90,2.83,3.09)})
    for role in roles:
        entry=refs.get(role,{'case':compiled['actual'],'limits':None})
        case=entry['case']
        case=case.model_copy(update={'zones':[z.model_copy(update={'surfaces':[
            s for s in z.surfaces if s.id==outer_wall['id']]}) for z in case.zones]})
        delta=refs[role]['audit']['parameters']['thermal_bridge_delta_u_w_m2k'] if role in refs else 0.
        envelope=penb_assessment_calc.envelope_indicator(network,case,configuration=cfg,
            reference_u=entry['limits'],reference_purpose=role,reference_bridge_delta_u=delta)
        part,=envelope['elements']
        assert envelope['area_m2']==15.
        assert envelope['unconditioned_design_balance']['outdoor_conductance_w_k']['store']==pytest.approx(30.)
        if not mode:
            # ISO 13789 Eq. (5) is a conductance. The design power may be
            # zero at equal temperatures while the conductance stays positive.
            u = 2. if role=='actual' else 1/8.2
            b = 30. / (30. + 15.*u)
            difference = design_indoor_c + 18.
            expected_flow = 15.*u*b*difference
            assert part['u_assessed_w_m2k']==pytest.approx(u)
            assert part['reduction_b']==pytest.approx(b)
            assert part['htr_w_k']==pytest.approx(15.*u*b)
            assert envelope['unconditioned_design_balance']['temperatures_c']['store']==pytest.approx(
                design_indoor_c-b*difference)
            audit=part['cold_envelope_response']
            assert audit['design_indoor_minus_outdoor_k']==difference
            assert audit['signed_design_construction_flow_w']==pytest.approx(expected_flow)
            assert audit['method']=='ISO13789-7.5-passive-outdoor-conductance-response'
            assert {hour.cooling_setpoint_c for zone in case.zones if zone.id=='cold' for hour in zone.hours}=={-20.}
            if role=='actual':
                note,=penb_assessment_pdf._refrigerated_uem_notes({'envelope_actual':envelope})
                assert 'měrný prostup 15,00 W/K' in note
                assert ('-30,00 W' if difference else '0,00 W') in note
            continue
        neighbour_c,b,h_wall,h_total = observed[role]
        assert envelope['unconditioned_design_balance']['temperatures_c']['store']==pytest.approx(neighbour_c,abs=.005)
        assert part['reduction_b']==pytest.approx(b,abs=.005)
        assert part['htr_w_k']==pytest.approx(h_wall,abs=.005)
        assert envelope['htr_w_k']==pytest.approx(h_total,abs=.005)
        if mode=='deksoft_20_c':
            reported_uem = {'actual':1.000,'classification':.126,'requirement':.131}
            assert round(envelope['mean_u_w_m2k'],3)==reported_uem[role]
        if mode=='deksoft_design_c':
            assert part['included_in_area']
            assert part.get('deksoft_keep_zero_conductance_area',False) == (design_indoor_c==-18.)
            assert {hour.cooling_setpoint_c for zone in case.zones if zone.id=='cold' for hour in zone.hours}=={-20.}
        if role=='actual':
            design=cfg.envelope_design
            balances=design.unconditioned_balance_by_role
            undeclared=cfg.model_copy(update={'envelope_design':design.model_copy(update={
                'unconditioned_balance_by_role':{**balances,'actual':balances['actual'].model_copy(update={'links':[]})}})})
            air_link=epb_building.AirLink(id='hourly-air',zone_a='cold',zone_b='store',
                flow_m3_h=10.,air_capacity_wh_m3k=.33,source_basis=basis)
            with pytest.raises(ValueError,match='vlastní návrhovou hodnotu přenosu'):
                penb_assessment_calc.envelope_indicator(network,case.model_copy(update={'air_links':[air_link]}),
                    configuration=undeclared,reference_purpose=role)


@pytest.mark.parametrize('balance_neighbour,mode', [
    (False,'deksoft_20_c'), (True,'deksoft_20_c'), (True,'deksoft_design_c'),
])
def test_deksoft_freezer_uem_design_temperature_is_separate_from_normative_u_and_hourly_cooling(
        tmp_path, monkeypatch, balance_neighbour, mode):
    from backend import penb_assessment, penb_assessment_calc, penb_completion, penb_document
    from backend import penb_pipeline_calculation
    from backend.penb_assessment_models import PreviewRequest

    doc, cfg, basis, _ = _freezer_project(tmp_path, monkeypatch)
    initial = compile_project(doc, cfg)
    wall, = initial['actual'].partitions
    roles = ('actual', 'classification', 'requirement')
    design = {'cold': -20.}
    balances = None
    if balance_neighbour:
        balances = {role: dict(source_basis=basis, rooms={'store': dict(
            outdoor_ventilation_w_k=6., outdoor_bridges_w_k=2., direct_gains_w=0.)}) for role in roles}
    else:
        design['store'] = 8.
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.requirement_reference_regime = 'existing_or_changed'
    baseline = cfg.model_dump(mode='json')
    baseline['reference_boundary_contexts'] = {wall.id: dict(adjacent='unheated_internal', source_basis=basis)}
    baseline['envelope_design'] = dict(source_basis=basis, outdoor_temperature_c=-20.,
        zone_temperatures_c=design, unconditioned_balance_by_role=balances, refrigerated_zones={'cold': dict(
            design_indoor_c=-20., source_basis=basis, unheated_wall_table_1={wall.id: basis},
            normative_u_by_element={row['id']: dict(required_u_w_m2k=.11, source_basis=basis)
                for row in initial['envelope'] if row['zone_id']=='cold'})})
    ordinary = PreviewRequest(revision=doc.revision, configuration=baseline)
    before = compile_project(doc, ordinary.configuration)
    before_refs = reference.build_references(before, ordinary.configuration, requirement_regime='existing_or_changed',
        selection_policy=ordinary.configuration.reference_selection_policy,
        boundary_contexts=ordinary.configuration.reference_boundary_contexts)
    if not balance_neighbour:
        with pytest.raises(ValueError, match='doloženou návrhovou bilanci nebo dva návrhové stavy'):
            penb_assessment_calc.envelope_indicator(before, before['actual'], configuration=ordinary.configuration)

    baseline['envelope_design']['refrigerated_zones']['cold']['uem_temperature_convention'] = mode
    request = PreviewRequest(revision=doc.revision, configuration=baseline)
    preview, compiled, refs = penb_assessment.prepare_preview(doc, request)
    selected = preview['refrigerated_uem_comparison']['cold']
    uem_c = 20. if mode=='deksoft_20_c' else -20.
    assert (selected['design_indoor_c'], selected['uem_indoor_c'], selected['comparison_only']) == (-20., uem_c, True)
    # Provenance hashes bind the full configuration, including this Uem setting.
    physical_fields = dict(exclude={key: {'__all__': {'source_basis'}}
        for key in ('partitions', 'internal_masses', 'air_links')})
    assert compiled['actual'].model_dump(**physical_fields) == before['actual'].model_dump(**physical_fields)
    assert compiled['refrigerated_envelope_audit'] == before['refrigerated_envelope_audit']
    assert compiled['refrigerated_envelope_audit'][wall.id]['temperature_band'] == 'D'
    for role, item in refs.items():
        assert item['case'].model_dump(**physical_fields) == before_refs[role]['case'].model_dump(**physical_fields)
        assert item['limits'][wall.id] == pytest.approx(1 / 8.2)

    model_roles = {'actual': (compiled['actual'], None)}
    model_roles.update({role: (item['case'], item['limits']) for role, item in refs.items()})
    for role, (case, limits) in model_roles.items():
        delta_u = refs[role]['audit']['parameters']['thermal_bridge_delta_u_w_m2k'] if limits is not None else request.configuration.thermal_bridge_delta_u
        envelope = penb_assessment_calc.envelope_indicator(compiled, case, configuration=request.configuration,
            reference_u=limits, reference_purpose=role, reference_bridge_delta_u=delta_u)
        part = next(row for row in envelope['elements'] if row['id']==wall.id)
        assert part['included_in_area'] and part['area_m2'] == 15.
        assert envelope['design_conditions']['zone_temperatures_c']['cold'] == -20.
        assert envelope['refrigerated_uem_comparison']['cold'] == selected
        if mode=='deksoft_design_c':
            expected_b = 0.
            assert envelope['unconditioned_design_balance']['temperatures_c']['store'] == pytest.approx(-20.)
            assert part['bridge_htr_w_k'] == 0.
        elif balance_neighbour:
            store_h = sum(row['area_m2'] * row['u_w_m2k'] for row in compiled['envelope']
                if row['zone_id']=='store') + 8.
            wall_h = wall.area_m2 * (part['u_assessed_w_m2k'] + delta_u)
            expected_b = store_h / (store_h + wall_h)
            expected_store = (20.*wall_h - 20.*store_h) / (wall_h + store_h)
            assert envelope['unconditioned_design_balance']['temperatures_c']['store'] == pytest.approx(expected_store)
            assert part['bridge_htr_w_k'] == pytest.approx(wall.area_m2*delta_u*expected_b)
        else:
            expected_b = .30  # (20 - 8) / (20 - (-20))
        assert part['reduction_b'] == pytest.approx(expected_b)
        assert part['htr_w_k'] == pytest.approx(15. * part['u_assessed_w_m2k'] * expected_b)
        assert {hour.cooling_setpoint_c for zone in case.zones if zone.id=='cold' for hour in zone.hours} == {-20.}

    if not balance_neighbour or mode=='deksoft_design_c':
        from backend import penb_assessment_pdf
        from pypdf import PdfReader

        result = penb_pipeline_calculation.calculate(compiled, request.configuration,
            source_document=doc, prepared_references=refs)
        assert set(result['cases']) == {'actual', 'reference', 'reference_requirement'}
        assert all(row['thermal']['hours_calculated'] == 8760 and row['thermal']['annual_cooling_need_kwh'] > 0
            for row in result['cases'].values())
        assert result['envelope_actual']['refrigerated_uem_comparison']['cold'] == selected
        protocol = penb_document.prepare(result, request.configuration)
        review = penb_completion.evaluate(request.configuration, compiled, result, protocol, source_document=doc)
        assert not review['can_generate_complete_unsigned_penb']
        assert 'refrigerated_uem_deksoft_comparison' in {row['id'] for row in review['blockers']}
        geometry = dict(closed_shell=preview['geometry']['schema_valid'], node_count=compiled['node_count'],
            partitions=len(compiled['actual'].partitions), air_links=len(compiled['actual'].air_links))
        report = dict(penb_assessment.compact(result), project_name=doc.name, revision=doc.revision,
            created='2026-11-06', configuration=request.configuration.model_dump(mode='json'),
            geometry=geometry, zones=compiled['quantities'], sources=penb_assessment.SOURCES,
            protocol=protocol, case_readiness=review,
            **{key: preview[key] for key in ('model_sha256', 'configuration_sha256', 'implementation_sha256')})
        annex = tmp_path / 'calculation-annex.pdf'
        draft = tmp_path / 'penb.pdf'
        penb_assessment_pdf.create_development_annex(annex, report)
        penb_assessment_pdf.create_client_pdf(draft, dict(report, cases=result['cases']),
            configuration=request.configuration, preview=True)
        for pdf in (annex, draft):
            pdf_text = ' '.join(' '.join(page.extract_text().split()) for page in PdfReader(pdf).pages)
            assert 'Srovnávací konvence DEKSOFT pro zónu cold' in pdf_text
            assert f'{uem_c:+g} °C pouze pro Uem' in pdf_text
            assert 'Vystavení PENB zatím nepodporujeme.' in pdf_text
            if mode=='deksoft_design_c':
                assert 'vykazuje tento režim b = 0' in pdf_text


@pytest.mark.parametrize('outdoor_design_c', [-12., -20.])
@pytest.mark.parametrize('linked_buffer', [False, True])
def test_freezer_uem_uses_passive_outdoor_conductance_when_colder_or_equal(tmp_path, monkeypatch,
        outdoor_design_c, linked_buffer):
    from backend import penb_assessment_calc, penb_completion, penb_document, penb_pipeline_calculation
    from backend.models import Room

    doc, cfg, basis, _ = _freezer_project(tmp_path, monkeypatch)
    if linked_buffer:
        doc.rooms.append(Room(id='outer', name='Second passive room', height=3., floor_boundary='outdoors',
            thermal_role='unconditioned', polygon=[(16, 0), (24, 0), (24, 5), (16, 5)]))
        cfg.zones['outer'] = cfg.zones['store'].model_copy(deep=True)
    initial = compile_project(doc, cfg)
    wall = next(p for p in initial['actual'].partitions if 'cold' in {p.zone_a, p.zone_b})
    roles = ('actual', 'classification', 'requirement')
    design_rooms = {'store': dict(outdoor_ventilation_w_k=6., outdoor_bridges_w_k=2., direct_gains_w=0.)}
    if linked_buffer:
        design_rooms['outer'] = dict(outdoor_ventilation_w_k=3., outdoor_bridges_w_k=1., direct_gains_w=0.)
    cfg.envelope_design = DesignConditions(source_basis=basis, outdoor_temperature_c=outdoor_design_c,
        zone_temperatures_c={'cold': -20.}, unconditioned_balance_by_role={role: dict(source_basis=basis,
            rooms=design_rooms, links=[dict(zone_a='cold', zone_b='store', ventilation_w_k=2., bridges_w_k=1.)])
            for role in roles}, refrigerated_zones={'cold': dict(design_indoor_c=-20., source_basis=basis,
            unheated_wall_table_1={wall.id: basis}, normative_u_by_element={row['id']:
                dict(required_u_w_m2k=.11, source_basis=basis) for row in initial['envelope'] if row['zone_id']=='cold'})})
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.reference_boundary_contexts = {wall.id:reference.UnheatedBoundaryContext(
        adjacent='unheated_internal', source_basis=basis)}
    compiled = compile_project(doc, cfg)
    references = reference.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',
        boundary_contexts=cfg.reference_boundary_contexts)
    for role, model in [('actual', dict(case=compiled['actual'], limits=None)), *references.items()]:
        result = penb_assessment_calc.envelope_indicator(compiled, model['case'], configuration=cfg,
            reference_u=model['limits'], reference_purpose=role)
        design = result['unconditioned_design_balance']
        part = next(row for row in result['elements'] if row['id'] == wall.id)
        u = (model['limits'][wall.id] if model['limits'] is not None else
            cfg.constructions[compiled['partition_constructions'][wall.id]].u_w_m2k)
        exterior = sum(row['area_m2']*row['u_w_m2k'] for row in compiled['envelope'] if row['zone_id']=='store') + 8.
        if linked_buffer:
            outer_h = sum(row['area_m2']*row['u_w_m2k'] for row in compiled['envelope'] if row['zone_id']=='outer') + 4.
            outer_wall = next(p for p in initial['actual'].partitions if 'outer' in {p.zone_a, p.zone_b})
            connection = outer_wall.area_m2 * cfg.constructions[compiled['partition_constructions'][outer_wall.id]].u_w_m2k
            exterior += connection*outer_h / (connection + outer_h)
        design_b = exterior / (exterior + wall.area_m2*u + 3.)
        expected_b = exterior / (exterior + wall.area_m2*u + 1.)
        assert part['included_in_area'] and part['reduction_b'] == pytest.approx(expected_b), (
            role, u, exterior, design['connections'], design['outdoor_conductance_w_k'])
        assert part['htr_w_k'] == pytest.approx(wall.area_m2*u*expected_b)
        assert design['temperatures_c']['store'] == pytest.approx(-20. + design_b*(outdoor_design_c + 20.))
        assert part['cold_envelope_response']['design_outdoor_response_b'] == pytest.approx(design_b)
        assert part['cold_envelope_response']['signed_outdoor_part_w'] == pytest.approx(
            wall.area_m2*u*design_b*(-20.-outdoor_design_c))
        assert design['cold_buffer_reductions']['store']['characterization_excluded_ventilation_w_k'] == 2.
        assert design['cold_buffer_reductions']['store']['uniform_conditioned_zone_ids'] == ['cold']
        assert design['cold_buffer_reductions']['store']['buffer_zone_ids'] == (
            ['outer', 'store'] if linked_buffer else ['store'])
    if outdoor_design_c == -20. and not linked_buffer:
        annual = penb_pipeline_calculation.calculate(compiled, cfg, source_document=doc,
            prepared_references=references)
        assert set(annual['cases']) == {'actual','reference','reference_requirement'}
        assert all(row['thermal']['hours_calculated'] == 8760 and row['thermal']['annual_cooling_need_kwh'] > 0.
            for row in annual['cases'].values())
        protocol = penb_document.prepare(annual, cfg)
        review = penb_completion.evaluate(cfg, compiled, annual, protocol, source_document=doc)
        issue, = [row for row in review['blockers'] if row['id']=='refrigerated_uem_reference_reduction']
        assert '„cold“ sousedí s nevytápěnou zónou „store“' in issue['reason']
        assert 'stejnou nebo nižší než venku' in issue['reason']
        assert 'K dispozici je pracovní výpočet.' in issue['reason']
        assert not review['can_generate_complete_unsigned_penb']

    # A constant gain changes the real state but never becomes conductance.
    before=penb_assessment_calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    cfg.envelope_design.unconditioned_balance_by_role['actual'].rooms['store'].direct_gains_w = .1
    with_gain=penb_assessment_calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    assert before['mean_u_w_m2k']==pytest.approx(with_gain['mean_u_w_m2k'])
    assert with_gain['unconditioned_design_balance']['temperatures_c']['store']>before['unconditioned_design_balance']['temperatures_c']['store']
    row=next(row for row in with_gain['elements'] if row['id']==wall.id)
    assert row['cold_envelope_response']['signed_direct_gain_part_w']<0.
    cfg.envelope_design = cfg.envelope_design.model_copy(update=dict(unconditioned_balance_by_role=None,
        zone_temperatures_c={room.id: -20. if room.id == 'cold' else 8. for room in doc.rooms}))
    with pytest.raises(ValueError, match='doloženou návrhovou bilanci nebo dva návrhové stavy') as error:
        penb_assessment_calc.envelope_indicator(compiled, compiled['actual'], configuration=cfg)
    assert 'Vystavení PENB u této kombinace zatím nepodporujeme.' in str(error.value)
    probe=outdoor_design_c+5.
    raw=cfg.envelope_design.model_dump(mode='json')
    raw['cold_uem_fixed_responses_by_role']={role:{'store':dict(method='sourced-steady-outdoor-temperature-response',
        source_basis=basis,probe_outdoor_temperature_c=probe,probe_zone_temperature_c=9.5)} for role in roles}
    cfg.envelope_design=DesignConditions.model_validate(raw)
    compiled=compile_project(doc,cfg)
    fixed=penb_assessment_calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    row=next(row for row in fixed['elements'] if row['id']==wall.id)
    assert row['reduction_b']==pytest.approx(.3)
    assert row['cold_envelope_response']['signed_design_construction_flow_w']==pytest.approx(-28*row['area_m2']*row['u_assessed_w_m2k'])
    raw['cold_uem_fixed_responses_by_role']['actual']['store']['probe_outdoor_temperature_c']=outdoor_design_c
    with pytest.raises(ValueError,match='odlišnou venkovní teplotu'):
        DesignConditions.model_validate(raw)


@pytest.mark.parametrize('prescribed_neighbour',[False,True])
def test_freezer_uem_mixed_heated_anchors_and_internal_gains_are_separate(tmp_path,monkeypatch,prescribed_neighbour):
    from backend import penb_assessment_calc
    from backend.models import Room

    doc,cfg,basis,_=_freezer_project(tmp_path,monkeypatch)
    doc.rooms.append(Room(id='warm',name='Heated zone',height=3.,floor_boundary='outdoors',
        polygon=[(16,0),(24,0),(24,5),(16,5)]))
    cfg.zones['warm']=cfg.zones['store'].model_copy(update={'heating_enabled':True})
    temperatures={'cold':-20.,'warm':20.}
    roles=('actual','classification','requirement')
    fixed_responses=None
    if prescribed_neighbour:
        doc.rooms.append(Room(id='fixed',name='Independently evaluated unheated zone',height=3.,floor_boundary='outdoors',
            thermal_role='unconditioned',polygon=[(8,5),(16,5),(16,10),(8,10)]))
        cfg.zones['fixed']=cfg.zones['store'].model_copy(deep=True)
        temperatures['fixed']=12.
        fixed_responses={role:{'fixed':dict(method='sourced-steady-outdoor-temperature-response',source_basis=basis,
            probe_outdoor_temperature_c=-10.,probe_zone_temperature_c=12.+10*factor)}
            for role,factor in zip(roles,(.2,.4,.6),strict=True)}
    initial=compile_project(doc,cfg)
    partitions={next(z for z in (p.zone_a,p.zone_b) if z!='store'):p for p in initial['actual'].partitions}
    cfg.envelope_design=DesignConditions(source_basis=basis,outdoor_temperature_c=-20.,zone_temperatures_c=temperatures,
        refrigerated_zones={'cold':dict(design_indoor_c=-20.,source_basis=basis,unheated_wall_table_1={partitions['cold'].id:basis},
            normative_u_by_element={e['id']:dict(required_u_w_m2k=.11,source_basis=basis) for e in initial['envelope'] if e['zone_id']=='cold'})},
        unconditioned_balance_by_role={role:dict(source_basis=basis,rooms={'store':dict(outdoor_ventilation_w_k=5.,
            outdoor_bridges_w_k=3.,direct_gains_w=120.)}) for role in roles},cold_uem_fixed_responses_by_role=fixed_responses)
    cfg.reference_selection_policy='source_checked_geometry'
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',selection_policy='source_checked_geometry',
        boundary_contexts={partitions[zid].id:dict(adjacent='unheated_internal' if zid=='cold' else 'unheated_external',source_basis=basis)
            for zid in ('cold','warm')})
    exterior=sum(row['area_m2']*row['u_w_m2k'] for row in initial['envelope'] if row['zone_id']=='store')+8.
    for role,model in [('actual',dict(case=compiled['actual'],limits=None)),*refs.items()]:
        h={zid:p.area_m2*(model['limits'][p.id] if model['limits'] is not None and zid!='fixed' else
                cfg.constructions[compiled['partition_constructions'][p.id]].u_w_m2k) for zid,p in partitions.items()}
        result=penb_assessment_calc.envelope_indicator(compiled,model['case'],configuration=cfg,reference_u=model['limits'],reference_purpose=role)
        audit=result['unconditioned_design_balance']; total=exterior+sum(h.values())
        alpha=(.2,.4,.6)[roles.index(role)] if prescribed_neighbour else 0.
        expected_b=(exterior+h.get('fixed',0.)*alpha)/total
        tstore=(-20*exterior+sum(temperatures[zid]*value for zid,value in h.items())+120.)/total
        assert audit['temperatures_c']['store']==pytest.approx(tstore)
        response=audit['cold_buffer_reductions']['store']
        assert response['conditioned_zone_ids']==['cold','warm']
        assert response['outdoor_response_through_fixed_neighbours']==pytest.approx(h.get('fixed',0.)*alpha/total)
        assert response['direct_gain_temperature_shift_k']==pytest.approx(120./total)
        for zid in ('cold','warm'):
            row=next(e for e in result['elements'] if e['id']==partitions[zid].id)
            receipt=row['cold_envelope_response']
            assert row['reduction_b']==pytest.approx(expected_b)
            assert row['htr_w_k']==pytest.approx(h[zid]*expected_b)
            assert receipt['signed_design_construction_flow_w']==pytest.approx(h[zid]*(temperatures[zid]-tstore))
            assert receipt['signed_outdoor_part_w']==pytest.approx(h[zid]*expected_b*(temperatures[zid]+20.))
            assert receipt['signed_direct_gain_part_w']==pytest.approx(-h[zid]*120./total)
    if prescribed_neighbour:
        cfg.envelope_design.cold_uem_fixed_responses_by_role['actual']['fixed'].source_basis.sha256 = '1' * 64
        with pytest.raises(ValueError,match='Odezva nevytápěného souseda mrazírny nemá ověřitelný původní podklad'):
            compile_project(doc,cfg)


@pytest.mark.parametrize('mixed', [False, True])
def test_grounded_freezer_buffer_counts_whole_basement_once_in_all_roles(tmp_path,monkeypatch,mixed):
    from copy import deepcopy
    from math import log1p, pi
    from lxml import etree
    from backend import epb_building, penb_assessment_calc, penb_completion, penb_exchange
    from backend.models import Room
    from test_penb_ground import basement

    doc,cfg,basis,_=_freezer_project(tmp_path,monkeypatch)
    cold,store=doc.rooms
    store.floor_boundary='ground'
    if mixed:
        doc.rooms.append(Room(id='warm',name='Heated beside the same basement',height=3.,
            floor_boundary='outdoors',polygon=[(16,0),(24,0),(24,5),(16,5)]))
        cfg.zones['warm']=cfg.zones['store'].model_copy(update={'heating_enabled':True})
    else:
        store.polygon=cold.polygon
        store.elevation=-3.
    # Declare buried faces through the geometry exchange, as a surveyed
    # underground wall assignment. The geometry and all solvers remain real.
    exchange=penb_exchange.geometry_exchange(doc)
    root=etree.fromstring(exchange['xml'].encode())
    ns={'g':penb_exchange.NS}
    nodes={node.find('g:Name',ns).text:node for node in root.findall('g:Campus/g:Surface',ns)}
    for face in exchange['audit']['surfaces']:
        if face['space_ids']==['store'] and face['construction']=='wall':
            face['boundary']='Ground'
            nodes[face['source_surface']].set('surfaceType','UndergroundWall')
            nodes[face['source_surface']].set('exposedToSun','false')
    exchange['xml']=etree.tostring(root,encoding='unicode')
    exchange['audit']['xml_sha256']=hashlib.sha256(exchange['xml'].encode()).hexdigest()
    monkeypatch.setattr(penb_exchange,'geometry_exchange',lambda _doc:deepcopy(exchange))
    perimeter=16. if mixed else 26.
    g=basement(area_m2=40.,exposed_perimeter_m=perimeter,basement_depth_m=3.,ground_conductivity_w_mk=1.5,
        perimeter_bridge_w_mk=0.,source_basis=basis,thickness_internal_resistance_m2k_w=None,periodic_penetration_depth_m=None,
        interior_surface_resistance_m2k_w=1/5.83,wall_interior_surface_resistance_m2k_w=1/7.63,
        floor_resistance_m2k_w=2.-1/5.83-.04,wall_resistance_m2k_w=1/.8-1/7.63-.04)
    cfg.ground_basements={'store':g}
    initial=compile_project(doc,cfg)
    partitions={next(z for z in (p.zone_a,p.zone_b) if z!='store'):p for p in initial['actual'].partitions
        if 'store' in (p.zone_a,p.zone_b)}
    roles=('actual','classification','requirement')
    ground_h=(25.,28.,31.)
    ground_t=(8.,9.,10.)
    temperatures={'cold':-20.,**({'warm':20.} if mixed else {})}
    outdoor=-20. if mixed else -22.
    cfg.envelope_design=DesignConditions(source_basis=basis,outdoor_temperature_c=outdoor,zone_temperatures_c=temperatures,
        refrigerated_zones={'cold':dict(design_indoor_c=-20.,source_basis=basis,
            normative_u_by_element={key:dict(required_u_w_m2k=.15,source_basis=basis)
                for key in [partitions['cold'].id,*[e['id'] for e in initial['envelope'] if e['zone_id']=='cold']]})},
        unconditioned_balance_by_role={role:dict(source_basis=basis,rooms={'store':dict(
            outdoor_ventilation_w_k=8.,characterization_outdoor_ventilation_w_k=4.,outdoor_bridges_w_k=0.,
            direct_gains_w=65. if mixed else 0.,ground=dict(source_basis=basis,
                conductance_w_k=h,equivalent_boundary_temperature_c=t))},
            links=[dict(zone_a='cold',zone_b='store',ventilation_w_k=2.5,bridges_w_k=0.)])
            for role,h,t in zip(roles,ground_h,ground_t,strict=True)})
    cfg.reference_selection_policy='source_checked_geometry'
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',
        boundary_contexts={p.id:dict(adjacent='unheated_internal' if zid=='cold' else 'unheated_external',source_basis=basis)
            for zid,p in partitions.items()})

    # Independent ISO 13370 (13)–(16), (19) at standardized lambda = 2.
    characteristic=2*40/perimeter
    df=g.wall_thickness_m+2*(g.interior_surface_resistance_m2k_w+g.floor_resistance_m2k_w+.04)
    dw=2*(g.wall_interior_surface_resistance_m2k_w+g.wall_resistance_m2k_w+.04)
    hg=40*2/(.457*characteristic+df+1.5) + 3*perimeter*4/(pi*3)*(1+.5*min(df,dw)/(min(df,dw)+3))*log1p(3/dw)
    shell=sum(e['area_m2']*e['u_w_m2k'] for e in initial['envelope']
        if e['zone_id']=='store' and e['boundary']=='Outdoors')
    hs=hg+shell+4.
    for i,(role,model) in enumerate([('actual',dict(case=compiled['actual'],limits=None)),*refs.items()]):
        case=model['case']
        ground_zone=next(z for z in case.zones if z.id=='store')
        before=ground_zone.model_dump_json()
        assert ground_zone.ground.ground_conductivity_w_mk==1.5
        result=penb_assessment_calc.envelope_indicator(compiled,case,configuration=cfg,
            reference_u=model['limits'],reference_purpose=role)
        assert ground_zone.model_dump_json()==before
        rows={row['zone_id']:row for row in result['elements'] if row['boundary']=='UnheatedZone'}
        assert set(rows)==set(temperatures)
        assert not any(e['zone_id']=='store' or e['boundary']=='Ground' for e in result['elements'])
        h={zid:p.area_m2*(model['limits'][p.id] if model['limits'] is not None else
            cfg.constructions[compiled['partition_constructions'][p.id]].u_w_m2k) for zid,p in partitions.items()}
        h_design=dict(h);h_design['cold']+=2.5
        gain=65. if mixed else 0.
        outside_h=shell+8.
        denominator=sum(h_design.values())+outside_h+ground_h[i]
        t_store=(sum(h_design[zid]*temperatures[zid] for zid in h)+outside_h*outdoor+ground_h[i]*ground_t[i]+gain)/denominator
        audit=result['unconditioned_design_balance']
        assert audit['temperatures_c']['store']==pytest.approx(t_store)
        receipt=audit['ground_boundaries']['store']['characterization']
        assert receipt['conductance_w_k']==pytest.approx(hg)
        assert set(receipt['faces'])=={s.id for s in ground_zone.surfaces if s.boundary=='ground'}
        assert audit['characterization_outdoor_conductance_w_k']['store']==pytest.approx(shell+4.)
        assert sum(row['htr_w_k'] for row in rows.values())==pytest.approx(1/(1/sum(h.values())+1/hs))
        for zid,row in rows.items():
            flux=row['cold_envelope_response']
            assert flux['signed_design_construction_flow_w']==pytest.approx(h[zid]*(temperatures[zid]-t_store))
            assert flux['signed_ground_part_w']==pytest.approx(h[zid]*ground_h[i]/denominator*(temperatures[zid]-ground_t[i]))
            assert flux['signed_direct_gain_part_w']==pytest.approx(-h[zid]*gain/denominator)
            assert flux['signed_other_boundary_part_w']==pytest.approx(
                h[zid]/denominator*sum(value*(temperatures[zid]-temperatures[other]) for other,value in h_design.items()))
            assert flux['ground_htr_via_buffer_w_k']==pytest.approx(row['htr_w_k'])
            assert flux['soil_only_htr_via_buffer_w_k']==pytest.approx(h[zid]*hg/(sum(h.values())+hs))
            assert flux['other_htr_via_buffer_w_k']==pytest.approx(0.,abs=1e-12)
        if role=='actual' and not mixed:
            assert penb_completion._envelope_matches(cfg,compiled,case,result)
            tampered=deepcopy(result)
            row=next(e for e in tampered['elements'] if e['boundary']=='UnheatedZone')
            row['cold_envelope_response']['ground_htr_via_buffer_w_k']*=2.
            assert not penb_completion._envelope_matches(cfg,compiled,case,tampered)
        if mixed:
            annual=epb_building.calculate(case,include_hourly=False)
            assert annual['hours_calculated']==8760 and annual['annual_cooling_need_kwh']>0
            assert annual['maximum_whole_zone_balance_error_w']<1e-6
    if not mixed:
        bad=cfg.model_copy(deep=True)
        bad.envelope_design.unconditioned_balance_by_role['actual'].rooms['store'].ground=None
        with pytest.raises(ValueError,match='stejné zemní hranice'):
            DesignConditions.model_validate(bad.envelope_design.model_dump(mode='json'))
        bad.envelope_design.unconditioned_balance_by_role['actual'].rooms['store'].ground=(
            cfg.envelope_design.unconditioned_balance_by_role['actual'].rooms['store'].ground.model_copy(deep=True))
        bad.envelope_design.unconditioned_balance_by_role['actual'].rooms['store'].ground.source_basis.sha256='1'*64
        with pytest.raises(ValueError,match='Zemní návrhový okraj mrazírny nemá ověřitelný původní podklad'):
            compile_project(doc,bad)


@pytest.mark.parametrize('method,mixed,multiple_faces',[
    ('simultaneous_research',False,False),('annex_d_previous_surface',False,False),
    ('simultaneous_research',True,False),('annex_d_previous_surface',True,False),
    ('annex_d_previous_surface',True,True),
])
def test_coupled_ground_domain_passes_steady_and_hourly_paths_to_all_roles(tmp_path,monkeypatch,method,mixed,multiple_faces):
    from math import fsum
    from backend import epb_building, penb_assessment_calc, penb_ground_numerical_domain as numerical
    from backend.models import Room
    from backend.penb_assessment_models import Assessment
    from test_penb_ground_numerical_domain import domain, packages

    doc,cfg,basis,_=_freezer_project(tmp_path,monkeypatch)
    doc.rooms[1].floor_boundary='ground'
    doc.rooms.extend(Room(id=zid,name=zid,height=3.,floor_boundary=floor,thermal_role=kind,
        polygon=[(x,0),(x+8,0),(x+8,5),(x,5)]) for zid,x,floor,kind in (
            ('outer',16,'ground','unconditioned'),('warm',24,'ground' if mixed else 'outdoors','conditioned')))
    if multiple_faces:
        doc.rooms[-1].holes=[[(26,1),(26,2),(27,2),(27,1)]]
    cfg.zones['outer']=cfg.zones['store'].model_copy(deep=True)
    cfg.zones['warm']=cfg.zones['store'].model_copy(update={'heating_enabled':True})
    if multiple_faces:
        from backend.geometry import horizontal_faces
        split_floor=next(f for f in horizontal_faces(doc) if f['room']=='warm' and f['boundary']=='Ground')
        cfg.constructions['floor_variant']=cfg.constructions['floor'].model_copy(update={'kind':'floor','u_w_m2k':.4})
        cfg.reference_un20['floor_variant']=cfg.reference_un20['floor']
        cfg.surface_constructions[split_floor['id']]='floor_variant'
    cfg.zone_coupling=method
    cfg.heating.recoverable_distribution_fraction=cfg.hot_water.recoverable_loss_fraction=0.
    cfg.reference_selection_policy='source_checked_geometry'
    cfg.requirement_reference_regime='existing_or_changed'
    initial=compile_project(doc,cfg)
    partitions={frozenset((p.zone_a,p.zone_b)):p for p in initial['actual'].partitions}
    cold_wall=partitions[frozenset(('cold','store'))]
    warm_wall=partitions[frozenset(('outer','warm'))]
    contexts={p.id:dict(adjacent=kind,source_basis=basis) for p,kind in
        ((cold_wall,'unheated_internal'),(warm_wall,'unheated_external'))}
    cfg.reference_boundary_contexts={key:reference.UnheatedBoundaryContext.model_validate(value)
        for key,value in contexts.items()}
    roles=('actual','classification','requirement')
    room_ids=('store','outer')
    members=(*room_ids,'warm') if mixed else room_ids
    soil_id='one-whole-domain'
    boundaries=dict.fromkeys(members,'indoor_operative') | {'soil':'outdoor_air'}
    std_warm_exterior=(10.8,1.6,10.8)
    std_warm_links=((3.,7.),(.3,.7),(3.,7.))
    warm_faces={e['id']:e['area_m2'] for e in initial['envelope'] if e['zone_id']=='warm' and e['boundary']=='Ground'}
    if multiple_faces:
        assert len(warm_faces)>1
        first,*middle,last=warm_faces

    def steady(first,second,between,*,warm=None):
        links={('store','soil'):first,('outer','soil'):second,('store','outer'):between}
        if warm is not None:
            ext,to_store,to_outer=warm
            links.update({('warm','soil'):ext,('warm','store'):to_store,('warm','outer'):to_outer})

        def run(name,temperatures):
            flows=dict.fromkeys(boundaries,0.)
            for (a,b),h in links.items():
                q=h*(temperatures[a]-temperatures[b])
                flows[a]+=q
                flows[b]-=q
            return dict(id=name,source_basis=basis,boundary_temperature_c=temperatures,heat_flow_into_detail=flows)

        return dict(source_basis=basis,numerical_model_validation_basis=basis,geometry_and_boundary_basis=basis,
            dimension_system='internal',flow_unit='W',boundaries=boundaries,source_balance_tolerance=1e-7,
            tolerance_source_basis=basis,accounted_paths=[],accounted_paths_basis=basis,
            runs=[run(zid+' unit',dict.fromkeys(boundaries,0.) | {zid:1.}) for zid in members],
            check_runs=[run('different design state',{zid:t for zid,t in zip(boundaries,(-12.,18.,4.,7.),strict=False)})])

    states={};std_face_links={}
    for i,role in enumerate(roles):
        states[role]=dict(exterior_boundary_id='soil',design_exterior_temperature_c=7.+i,
            standardized_ground_conductivity_w_mk=2.,design=steady(11.+i,13.+i,7.+i,warm=(20.,5.,10.) if mixed else None),
            characterization=steady(10.8,10.8,16.+i,warm=(std_warm_exterior[i],*std_warm_links[i]) if mixed else None),
            hourly_source_basis=basis,hourly_ground_net_without_edge_w=[38.+i+(50. if mixed else 0.)]*8760,
            hourly_balance_tolerance_w=1e-7)
        a,b=std_warm_links[i]
        std_face_links[role]={face:{'store':a,'outer':b} for face in warm_faces}
        if multiple_faces:
            std_face_links[role]={first:{'store':a},last:{'outer':b}} | {face:{} for face in middle}
            states[role]['conditioned_face_to_buffer_w_k']=std_face_links[role]
    cfg.envelope_design=DesignConditions(source_basis=basis,outdoor_temperature_c=-20.,
        zone_temperatures_c={'cold':-20.,'warm':20.},
        refrigerated_zones={'cold':dict(design_indoor_c=-20.,source_basis=basis,unheated_wall_table_1={cold_wall.id:basis},
            normative_u_by_element={e['id']:dict(required_u_w_m2k=.15,source_basis=basis)
                for e in initial['envelope'] if e['zone_id']=='cold'})},
        unconditioned_balance_by_role={role:dict(source_basis=basis,rooms={zid:dict(outdoor_ventilation_w_k=5.,
            outdoor_bridges_w_k=0.,direct_gains_w=gain) for zid,gain in zip(room_ids,(18.,0.),strict=True)},
            coupled_ground_domains={soil_id:states[role]}) for role in roles})
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=contexts)
    cases={'actual':(compiled['actual'],{e['id']:e['u_w_m2k'] for e in compiled['envelope']})}
    cases.update({role:(model['case'],model['limits']) for role,model in refs.items()})
    domains={role:domain(case.model_copy(update={'zones':[z for z in case.zones if z.id in members]}),
        role,limits) for role,(case,limits) in cases.items()}
    if mixed:
        for role,exterior_h in zip(roles,std_warm_exterior,strict=True):
            for component in domains[role]['warm'].standardized_components:
                component.u_ground_w_m2k=exterior_h/fsum(warm_faces.values())
    prepared=numerical.prepare_contexts(doc,cfg,domains,include_complete_physical_input=True)
    package_rows=packages(prepared)
    source_flows={};face_flows={}
    for i,role in enumerate(roles):
        transfers=[(-8. if hour%24<12 else 9.) for hour in range(8760)]
        source_flows[role]={'store':[26.+i+q for q in transfers],'outer':[12.-q for q in transfers]}
        if mixed:
            source_flows[role]['warm']=[50.+q for q in transfers]
            source_flows[role]['store']=[q-x for q,x in zip(source_flows[role]['store'],transfers,strict=True)]
        face_flows[role]={}
        for zid,temperature in zip(members,(10.,15.,20.),strict=False):
            zone_packages=package_rows[role][zid]
            area=fsum(package.area_m2 for package in zone_packages)
            for j,package in enumerate(zone_packages):
                face,=package.member_face_ids
                share=package.area_m2/area
                face_flows[role][face]=[q*share for q in source_flows[role][zid]]
                zone_packages[j]=type(package).model_validate(dict(package.model_dump(mode='json'),
                    numerical_hourly=dict(domain_id=soil_id,source_basis=basis,internal_temperatures_c=[temperature]*8760,
                        ground_heat_flow_without_edge_w=face_flows[role][face])))
    cfg=Assessment.model_validate(dict(cfg.model_dump(mode='json'),
        numerical_ground_domains_by_role=domains,ground_property_packages_by_role=package_rows))
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=contexts)
    ground_envelopes=penb_assessment_calc.prepare_shared_ground_envelopes(compiled,cfg,refs)
    assert set(ground_envelopes)==set(roles)
    for i,(role,model) in enumerate([('actual',dict(case=compiled['actual'],limits=None)),*refs.items()]):
        case=model['case']
        result=ground_envelopes[role]
        shell={zid:fsum(e['area_m2']*e['u_w_m2k'] for e in compiled['envelope']
            if e['zone_id']==zid and e['boundary']=='Outdoors')+5. for zid in room_ids}
        values={e['zone_id']:e for e in result['elements'] if e['boundary']=='UnheatedZone'}
        hc,hw=[values[zid]['area_m2']*values[zid]['u_assessed_w_m2k'] for zid in ('cold','warm')]
        h_partition=15.*cfg.constructions['internal'].u_w_m2k

        def independent(exterior_ground, link, warm_links, rhs):
            left=hc+shell['store']+exterior_ground[0]+link+warm_links[0]
            right=hw+shell['outer']+exterior_ground[1]+link+warm_links[1]
            denominator=left*right-link**2
            return ((rhs[0]*right+rhs[1]*link)/denominator,(rhs[1]*left+rhs[0]*link)/denominator)

        g=(11.+i,13.+i);link=h_partition+7.+i
        warm_links=(5.,10.) if mixed else (0.,0.)
        expected_temp=independent(g,link,warm_links,(-20*(hc+shell['store'])+g[0]*(7+i)+18+20*warm_links[0],
            20*(hw+warm_links[1])-20*shell['outer']+g[1]*(7+i)))
        standard_links=std_warm_links[i] if mixed else (0.,0.)
        expected_b=independent((10.8,10.8),h_partition+16.+i,standard_links,
            (shell['store']+10.8,shell['outer']+10.8))
        expected_bg=independent((10.8,10.8),h_partition+16.+i,standard_links,(10.8,10.8))
        audit=result['unconditioned_design_balance']
        assert tuple(audit['temperatures_c'][z] for z in room_ids)==pytest.approx(expected_temp)
        assert [values[z]['reduction_b'] for z in ('cold','warm')]==pytest.approx(expected_b)
        assert [values[z]['cold_envelope_response']['ground_htr_via_buffer_w_k']
            for z in ('cold','warm')]==pytest.approx((hc*expected_bg[0],hw*expected_bg[1]))
        assert audit['coupled_ground_domains'][soil_id]['maximum_hourly_domain_balance_error_w']<=1e-7
        ground_rows=[e for e in result['elements'] if e['boundary']=='Ground']
        if mixed:
            assert {row['id']:row['area_m2'] for row in ground_rows}==warm_faces
            for ground_row in ground_rows:
                face=ground_row['id'];area=warm_faces[face]
                direct=std_warm_exterior[i]*area/fsum(warm_faces.values())
                transfer=fsum(std_face_links[role][face].get(zid,0.)*b for zid,b in zip(room_ids,expected_b,strict=True))
                uncapped=direct+transfer
                minimum=area*model['limits'][face]*(20.-5.)/(20.-(-20.)) if role!='actual' else 0.
                if not multiple_faces and role=='classification':
                    assert minimum>uncapped
                elif not multiple_faces and role=='requirement':
                    assert uncapped>minimum>0
                assert ground_row['htr_w_k']==pytest.approx(max(uncapped,minimum))
                face_audit=ground_row['ground_characterization_audit']['coupled_ground_face']
                assert face_audit['direct_htr_w_k']==pytest.approx(direct)
                assert face_audit['htr_via_buffers_w_k']==pytest.approx(transfer)
                assert face_audit['combined_htr_before_reference_minimum_w_k']==pytest.approx(uncapped)
        else:
            assert not ground_rows
        assert not case.thermal_links and not case.operative_bridge_links
        ground_ids=[s.id for z in case.zones for s in z.surfaces if s.boundary=='ground']
        annual=epb_building.calculate(case,boundary_conduction_surface_ids=ground_ids,trace_boundary_temperatures=True)
        assert annual['hours_calculated']==8760 and annual['maximum_whole_zone_balance_error_w']<1e-6
        for zid,t in zip(members,(10.,15.,20.),strict=False):
            z=next(z for z in case.zones if z.id==zid)
            for package in z.ground_source_packages:
                face,=package.member_face_ids
                expected=[t-q/(package.area_m2*package.u_ground_w_m2k) for q in face_flows[role][face]]
                assert annual['boundary_temperature_hourly_c'][face]==pytest.approx(expected)
    damaged=cfg.model_copy(deep=True)
    proof=damaged.envelope_design.unconditioned_balance_by_role['actual'].coupled_ground_domains[soil_id]
    proof.hourly_ground_net_without_edge_w[11]+=5.
    with pytest.raises(ValueError,match='součet hodinových toků ploch'):
        penb_assessment_calc.prepare_shared_ground_envelopes(compiled,damaged,refs)
    if multiple_faces:
        from backend import penb_assessment,penb_pipeline_calculation
        from backend.penb_assessment_models import PreviewRequest

        preview=penb_assessment.preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg))
        handoff=preview['module_3_ground_handoff']
        assert set(handoff)==set(roles)
        assert handoff['classification']['domains'][soil_id]['characterization_conditioned_face_to_buffer_w_k']==std_face_links['classification']
        assert set(handoff['requirement']['conditioned_faces'])==set(warm_faces)
        monkeypatch.setattr(penb_pipeline_calculation,'coupled_systems',
            lambda *args,**kwargs: pytest.fail('Annual solver started before verifying the shared ground inputs.'))
        with pytest.raises(ValueError,match='součet hodinových toků ploch'):
            penb_pipeline_calculation.calculate(compiled,damaged,prepared_references=refs)
        proof.hourly_ground_net_without_edge_w[11]-=5.
        proof.conditioned_face_to_buffer_w_k=None
        with pytest.raises(ValueError,match='doložené rozdělení vazeb po plochách'):
            penb_assessment_calc.envelope_indicator(compiled,compiled['actual'],configuration=damaged)
        proof.conditioned_face_to_buffer_w_k={**std_face_links['actual'],first:{'store':4.}}
        with pytest.raises(ValueError,match='součet vazby celé dvojice'):
            penb_assessment_calc.envelope_indicator(compiled,compiled['actual'],configuration=damaged)


@pytest.mark.parametrize('table', [1, 4])
def test_freezer_wall_to_unheated_warehouse_is_bound_to_both_thermal_references(tmp_path, monkeypatch, table):
    from backend import epb_building

    doc, cfg, basis, path = _freezer_project(tmp_path, monkeypatch)
    initial = compile_project(doc, cfg)
    wall, = initial['actual'].partitions
    expected_outdoor_u = {
        row['id']: {'wall': .17, 'roof': .16}[row['construction_kind']]
        for row in initial['envelope']
        if table == 4 and row['zone_id'] == 'cold' and row['construction_kind'] in {'wall', 'roof'}
    }
    method = dict(unheated_wall_table_1={wall.id: basis})
    if table == 4:
        assert set(expected_outdoor_u.values()) == {.17, .16}
        method = dict(panel_table_4={
            wall.id: dict(source_basis=basis, adjacent_relative_humidity_percent=60),
            **{element_id: dict(source_basis=basis) for element_id in expected_outdoor_u},
        })
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.envelope_design = DesignConditions(source_basis=basis, outdoor_temperature_c=-12,
        zone_temperatures_c={'cold': -20, 'store': 8}, refrigerated_zones={'cold': dict(
            design_indoor_c=-20, source_basis=basis, **method,
            normative_u_by_element={row['id']: dict(required_u_w_m2k=.11, source_basis=basis)
                for row in initial['envelope'] if row['zone_id'] == 'cold' and row['id'] not in expected_outdoor_u})})
    context = {wall.id: dict(adjacent='unheated_internal', source_basis=basis)}
    compiled = compile_project(doc, cfg)
    original = compiled['actual'].partitions[0]
    assert original.resistance_m2k_w == wall.resistance_m2k_w
    expected_u = 1. / (7.95 + 1/8 + 1/8) if table == 1 else .20
    refs = reference.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry', boundary_contexts=context)
    for role, row in refs.items():
        part, = row['case'].partitions
        assert (part.id, part.zone_a, part.zone_b, part.area_m2) == (wall.id, wall.zone_a, wall.zone_b, 15.)
        assert row['limits'][wall.id] == pytest.approx(expected_u)
        assert part.resistance_m2k_w == pytest.approx(1/expected_u-2/7.63)
        proof = row['audit']['unheated_envelope_partitions'][wall.id]
        assert (proof['conditioned_zone_id'], proof['adjacent_zone_id'], proof['temperature_band']) == ('cold', 'store', 'D')
        if table == 4:
            assert proof['design_temperature_difference_k'] == 40
            assert proof['summer_warm_side_design_c'] == 20
            for element_id, value in expected_outdoor_u.items():
                assert row['limits'][element_id] == pytest.approx(value)
                assert row['audit']['reference_value_audit'][element_id]['required_normative_u_w_m2k'] == pytest.approx(value)
        assert row['audit']['reference_value_audit'][wall.id]['required_normative_u_w_m2k'] == pytest.approx(expected_u)
        result = epb_building.calculate(row['case'])
        assert result['hours_calculated'] == 8760 and result['annual_cooling_need_kwh'] > 0
        assert result['maximum_partition_balance_error_w'] < 1e-6
    assert compiled['refrigerated_envelope_audit'][wall.id]['changed_limit_u_w_m2k'] == pytest.approx(.7*expected_u)
    explicit = cfg.model_copy(deep=True)
    spec = explicit.envelope_design.refrigerated_zones['cold']
    spec.normative_u_by_element[wall.id] = next(iter(spec.normative_u_by_element.values())).model_copy(
        update={'required_u_w_m2k': .14})
    with pytest.raises(ValueError, match='právě jeden postup'):
        compile_project(doc, explicit)
    if table == 4:
        del spec.panel_table_4[wall.id]
    else:
        spec.unheated_wall_table_1 = None
    documented = compile_project(doc, explicit)
    assert documented['refrigerated_envelope_audit'][wall.id]['normative_lookup'] == 'documented_input'
    refs = reference.build_references(documented, explicit, requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry', boundary_contexts=context)
    assert all(row['limits'][wall.id] == .14 for row in refs.values())
    path.write_bytes(b'Modified design evidence')
    with pytest.raises(ValueError, match='ověřitelný původní podklad'):
        compile_project(doc, cfg)


def test_cladding_reference_selects_exposure_and_horizontal_boundary_from_geometry(tmp_path, monkeypatch):
    from backend import epb_building
    from backend.penb_refrigerated_envelope import PanelTable4

    doc, cfg, basis, _ = _freezer_project(tmp_path, monkeypatch, stacked=True)
    initial = compile_project(doc, cfg)
    partitions = {next(iter({p.zone_a, p.zone_b} - {'cold'})): p.id
        for p in initial['actual'].partitions if 'cold' in {p.zone_a, p.zone_b}}
    assert set(partitions) == {'store', 'cellar', 'upper'}
    outside = [row['id'] for row in initial['envelope'] if row['zone_id'] == 'cold']
    assert outside
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.envelope_design = DesignConditions(source_basis=basis, outdoor_temperature_c=-12,
        zone_temperatures_c={'cold': -20, 'store': 8, 'cellar': 10, 'upper': 12},
        refrigerated_zones={'cold': dict(design_indoor_c=-20, source_basis=basis, normative_u_by_element={},
            unheated_wall_table_1={partitions['store']: basis},
            cladding_table_1={partitions['upper']: dict(source_basis=basis),
                partitions['cellar']: dict(source_basis=basis, cellar_design_c=10.),
                **{ident: dict(source_basis=basis, exterior_exposure='dense_development') for ident in outside}})})
    context = {ident: dict(adjacent='unheated_internal', source_basis=basis) for ident in partitions.values()}
    compiled = compile_project(doc, cfg)
    expected = {partitions['store']: 1 / (7.95 + 1/8 + 1/8),
        partitions['upper']: 1 / (7.55 + 1/6 + 1/8), partitions['cellar']: 1 / (6.05 + 1/6 + 1/8),
        **{ident: 1 / (8.90 + 1/8 + 1/23) for ident in outside}}
    refs = reference.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry', boundary_contexts=context)
    for role in refs.values():
        assert {ident: role['limits'][ident] for ident in expected} == pytest.approx(expected)
        annual = epb_building.calculate(role['case'])
        assert annual['hours_calculated'] == 8760 and annual['maximum_partition_balance_error_w'] < 1e-6
    assert compiled['refrigerated_envelope_audit'][partitions['upper']]['table_1_column'] == 'internal_ceiling'
    assert compiled['refrigerated_envelope_audit'][partitions['cellar']]['table_1_column'] == 'floor_above_cellar'
    assert compiled['refrigerated_envelope_audit'][partitions['cellar']]['changed_limit_u_w_m2k'] == pytest.approx(
        .7 * expected[partitions['cellar']])
    spec = cfg.envelope_design.refrigerated_zones['cold']
    spec.cladding_table_1[partitions['cellar']].cellar_design_c = 10.1
    compiled = compile_project(doc, cfg)
    warmer_cellar = compiled['refrigerated_envelope_audit'][partitions['cellar']]
    assert warmer_cellar['table_1_column'] == 'internal_wall'
    assert warmer_cellar['reference_u_w_m2k'] == pytest.approx(1 / (7.95 + 1/6 + 1/8))
    del spec.cladding_table_1[partitions['upper']]
    panel = PanelTable4(source_basis=basis, adjacent_relative_humidity_percent=60)
    spec.panel_table_4 = {partitions['upper']: panel}
    compiled = compile_project(doc, cfg)
    refs = reference.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry', boundary_contexts=context)
    assert all(role['limits'][partitions['upper']] == .20 for role in refs.values())
    del spec.cladding_table_1[partitions['cellar']]
    spec.panel_table_4[partitions['cellar']] = panel
    with pytest.raises(ValueError, match='stropní panel'):
        compile_project(doc, cfg)


def test_cold_panel_table_selects_inclusive_upper_difference_without_extrapolation():
    from backend import penb_refrigerated_envelope as cold

    wall = dict(element_kind='wall', exact_source_tilts_deg=[90.])
    panel = cold.PanelTable4(source_basis=BASIS)
    assert float(cold.panel_reference('wall', wall, panel, 15., internal=False)[0]) == .925
    assert float(cold.panel_reference('wall', wall, panel, 14.9, internal=False)[0]) == .625
    roof = dict(element_kind='roof', exact_source_tilts_deg=[0.])
    with pytest.raises(ValueError, match='nemají hodnotu'):
        cold.panel_reference('roof', roof, panel, -40., internal=False)
    with pytest.raises(ValueError, match='nejvýše 60'):
        cold.panel_reference('wall', wall, panel.model_copy(update={'adjacent_relative_humidity_percent': 61}),
            -20., internal=True)
    with pytest.raises(ValueError, match='vodorovnou střechu'):
        cold.panel_reference('roof', dict(roof, exact_source_tilts_deg=[20.]), panel, -20., internal=False)
    u, audit = cold.cladding_reference('roof', dict(roof, boundary='Outdoors'),
        cold.CladdingTable1(source_basis=BASIS, exterior_exposure='sparse_development'), -20.)
    assert float(u) == pytest.approx(1 / (10.40 + 1/8 + 1/30))
    assert audit['table_1_column'] == 'external_ceiling'


def test_unheated_space_context_is_explicit_and_source_backed(fixture):
    cfg,compiled=fixture
    cfg=cfg.model_copy(deep=True)
    local=dict(compiled)
    actual=compiled['actual'].model_copy(deep=True)
    local['actual']=actual
    target=actual.zones[0]
    target.unconditioned=True;target.heating_capacity_w=target.cooling_capacity_w=0
    ids=[e['id'] for e in local['reference_elements'] if e['boundary']=='Internal'
        and target.id in (e['zone_a'],e['zone_b'])]
    assert ids
    with pytest.raises(ValueError,match='charakter sousedního'):
        reference.geometry_selections(local,cfg)
    contexts={ident:dict(adjacent='unheated_internal',source_basis=BASIS) for ident in ids}
    selected=reference.geometry_selections(local,cfg,boundary_contexts=contexts)
    assert all(selected[ident].adjacent=='unheated_internal' for ident in ids)
    assert all(reference.penb_reference_values.select(selected[ident])['required_un20_w_m2k']==.95 for ident in ids)
    with pytest.raises(ValueError):
        reference.geometry_selections(local,cfg,boundary_contexts={ident:'unheated_internal' for ident in ids})


def test_door_to_unheated_zone_uses_envelope_cap_and_appears_once_in_section_f():
    from backend import penb_assessment_calc as calc, penb_protocol_acceptance
    from test_penb_partial_contacts import document

    doc=document()
    for room in doc.rooms:
        room.floor_boundary='outdoors'
    door=doc.rooms[0].openings[0]
    door.kind='door'
    door.height=2.
    doc.rooms[1].thermal_role='unconditioned'
    cfg=candidate(doc)
    cfg.envelope_design=DesignConditions(source_basis=BASIS,outdoor_temperature_c=-12,
        zone_temperatures_c={'a':16.,'b':8.})
    compiled=compile_project(doc,cfg)
    internal=[e for e in compiled['reference_elements'] if e['boundary']=='Internal']
    ident,=[e['id'] for e in internal if e['element_kind']=='door']
    contexts={e['id']:dict(adjacent='unheated_internal',source_basis=BASIS) for e in internal}
    actual=calc.envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    actual_door,=[row for row in actual['elements'] if row['id']==ident]
    assert actual_door['area_m2']==pytest.approx(2.)
    assert actual_door['construction_kind']=='door' and actual_door['source_ids']
    assert actual_door['u_assessed_w_m2k']==pytest.approx(1.4)
    assert actual_door['htr_w_k']==pytest.approx(2*1.4*8/28)

    references=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=contexts)
    for purpose,fr in (('classification',.7),('requirement',1.)):
        row=references[purpose]
        assert row['audit']['facade_area_ratio']['glazing_to_facade_ratio']==pytest.approx(3/54)
        expected=fr*(16/12)*(1.50+.4-3/54)
        assert row['audit']['reference_value_audit'][ident]['required_un20_w_m2k']==3.
        assert row['limits'][ident]==pytest.approx(expected)
        audit=row['audit']['unheated_envelope_partitions'][ident]
        assert (audit['conditioned_zone_id'],audit['adjacent_zone_id'])==('a','b')
        assert audit['uncapped_u_w_m2k']==pytest.approx(fr*4.)
        assert audit['reference_u_w_m2k']==audit['cap_w_m2k']==pytest.approx(expected)
        part=next(part for part in row['case'].partitions if part.id==ident)
        assert part.resistance_m2k_w==pytest.approx(1/expected-.17)
        envelope=calc.envelope_indicator(compiled,row['case'],configuration=cfg,reference_u=row['limits'],
            reference_bridge_delta_u=fr*.02,reference_purpose=purpose)
        physical,=[e for e in envelope['elements'] if e['id']==ident]
        assert physical['u_assessed_w_m2k']==pytest.approx(expected)
        assert physical['htr_w_k']==pytest.approx(2*expected*8/28)
        with pytest.raises(ValueError,match='nesouhlasí s odporem'):
            calc.envelope_indicator(compiled,row['case'],configuration=cfg,
                reference_u={**row['limits'],ident:expected+.1})
        if purpose=='classification':
            section=penb_protocol_acceptance.envelope_table(dict(configuration=cfg.model_dump(mode='json'),
                envelope_actual=actual,envelope_reference=envelope,reference_value_audit=row['audit']['reference_value_audit']))
            item,=[e for e in section['rows'] if e['id']==ident]
            assert item['kind']=='door' and item['source_ids']==actual_door['source_ids']
            assert item['construction_u_w_m2k']==pytest.approx(1.4)
            assert item['reference_construction_u_w_m2k']==pytest.approx(expected)
            assert item['required_un20_w_m2k']==3. and not item['missing_fields']


def test_reference_keeps_the_unconditioned_shell_outside_the_system_boundary():
    from backend import penb_assessment_calc as calc, penb_systems
    from backend.models import Opening
    from backend.penb_normative import Basis
    from test_penb_partial_contacts import document

    doc=document()
    for room in doc.rooms:
        room.floor_boundary='outdoors'
    doc.rooms[1].thermal_role='unconditioned'
    doc.rooms[1].openings=[Opening(id='garage-pane',wall=1,offset=1,width=1,height=1,sill=.8)]
    cfg=candidate(doc)
    cfg.constructions['window'].effective_solar_transmittance=.41
    cfg.zones['b'].infiltration_air_changes=.25
    cfg.zones['b'].lighting_convective_fraction=.6
    cfg.zones['b'].lighting_gain_fraction_basis=Basis.model_validate(BASIS)
    cfg.zones['b'].lighting_w_m2_lx=.015
    cfg.zones['b'].reference_lighting_convective_fraction=.3
    cfg.zones['b'].reference_lighting_gain_fraction_basis=Basis.model_validate(BASIS)
    cfg.envelope_design=DesignConditions(source_basis=BASIS,outdoor_temperature_c=-15.,
        zone_temperatures_c={'a':20.,'b':8.})
    compiled=compile_project(doc,cfg)
    interfaces={e['id']:dict(adjacent='unheated_external',source_basis=BASIS)
        for e in compiled['reference_elements'] if e['boundary']=='Internal'}
    actual_zone=next(z for z in compiled['actual'].zones if z.id=='b')
    snapshot=compiled['actual'].model_dump_json()
    assert any(s.window_solar_transmittance>0 for s in actual_zone.surfaces)
    assert actual_zone.thermal_bridges_w_k>0
    assert any(h.airflow_m3_h>0 for h in actual_zone.hours)
    assert any(h.internal_gains_w>0 for h in actual_zone.hours)
    services=compiled['services']
    room_service=services['zones']['b']
    assert sum(room_service['reference_lighting_kwh'])>sum(room_service['lighting_kwh'])>0
    thermal=dict(hourly=[dict(zones={z.id:dict(power_w=0.) for z in compiled['actual'].zones})]*8760)
    actual_delivery=penb_systems.calculate(thermal,services,cfg)['reference_primary_accounting_kwh']
    assert actual_delivery['lighting']==pytest.approx(sum(sum(s['lighting_kwh']) for s in services['zones'].values()))
    models=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=interfaces)
    for purpose,fr in (('classification',.7),('requirement',1.)):
        model=models[purpose]
        zone=next(z for z in model['case'].zones if z.id=='b')
        assert zone.surfaces==actual_zone.surfaces
        assert zone.thermal_bridges_w_k==actual_zone.thermal_bridges_w_k
        assert zone.reference_ventilation_recovery is None
        assert model['audit']['reference_ventilation_recovery_audit']['b']['mode']=='retained_unconditioned_neighbour'
        for i,(hour,actual_hour) in enumerate(zip(zone.hours,actual_zone.hours)):
            n=(i-744)%8760
            assert hour.airflow_m3_h==actual_hour.airflow_m3_h
            assert hour.irradiation_w_m2==actual_hour.irradiation_w_m2
            other_heat=actual_hour.internal_gains_w-room_service['lighting_kwh'][n]*800
            ref_light_heat=room_service['reference_lighting_kwh'][n]*800
            expected_heat=other_heat+ref_light_heat
            assert hour.internal_gains_w==pytest.approx(expected_heat)
            assert hour.internal_convective_fraction==pytest.approx(
                (.4*other_heat+.3*ref_light_heat)/expected_heat if expected_heat else 0)
        lighting=model['audit']['reference_internal_gain_fraction_audit']['b']
        assert lighting['unconditioned_building_room']
        assert lighting['annual_lighting_heat_kwh']==pytest.approx(.8*sum(room_service['reference_lighting_kwh']))
        ref_delivery=penb_systems.calculate(thermal,services,cfg,reference=True,reference_purpose=purpose)
        assert ref_delivery['reference_primary_accounting_kwh']['lighting']==pytest.approx(
            sum(sum(s['reference_lighting_kwh']) for s in services['zones'].values()))
        envelope=calc.envelope_indicator(compiled,model['case'],configuration=cfg,reference_u=model['limits'],
            reference_bridge_delta_u=fr*.02,reference_purpose=purpose)
        shell=model['audit']['retained_unconditioned_shell']
        assert set(shell)=={s.id for s in actual_zone.surfaces}
        assert not set(shell) & {row['id'] for row in envelope['elements']}
        for face_id,audit in shell.items():
            face=next(s for s in actual_zone.surfaces if s.id==face_id)
            assert audit['purpose']==purpose and audit['source_ids']
            assert audit['retained_surface_sha256']==reference._digest(face.model_dump(mode='json'))
            assert not model['audit']['reference_value_audit'][face_id]['applied_to_reference_surface']
        for ident in interfaces:
            row=next(e for e in envelope['elements'] if e['id']==ident)
            expected=fr*(1.7 if row['construction_kind']=='window' else .30)
            assert row['u_assessed_w_m2k']==pytest.approx(expected)
            assert row['htr_w_k']==pytest.approx(row['area_m2']*expected*12/35)
    assert compiled['actual'].model_dump_json()==snapshot
    cut=dict(compiled,actual=compiled['actual'].model_copy(update={'partition_coupling':'uncoupled_iso52016'}))
    with pytest.raises(ValueError,match='Adiabatický řez by přerušil tok'):
        reference.build_reference(cut,cfg,selection_policy='source_checked_geometry',boundary_contexts=interfaces)


@pytest.mark.parametrize('method',['annual_heating_coefficient','prescribed_supply_temperature','passive_component'])
def test_unconditioned_building_ventilation_uses_one_role_specific_flow(method):
    from datetime import datetime,timedelta

    from backend.penb_assessment_calc import coupled_systems
    from backend.penb_assessment_models import Assessment,HigherMechanicalAirflow
    from backend.penb_declared_profiles import Profile
    from backend.penb_reference_ventilation import CurrentHeatingReferenceConvention
    from test_penb_partial_contacts import document
    from test_penb_passive_heat_recovery import reference_settings
    from test_penb_reference_ventilation import current_convention
    from test_penb_supply_air import profile

    doc=document()
    for room in doc.rooms:
        room.floor_boundary='outdoors'
    doc.rooms[1].thermal_role='unconditioned'
    cfg=candidate(doc)
    cfg.envelope_design=DesignConditions(source_basis=BASIS,outdoor_temperature_c=-15.,
        zone_temperatures_c={'a':20.,'b':8.})
    use=cfg.zones['b']
    use.mechanical_ventilation=True
    use.infiltration_air_changes=.25
    use.heat_recovery_efficiency=.2
    use.profile_id='DECLARED:garage-flow'
    hours=[]
    for i in range(8760):
        day=datetime(2001,1,1)+timedelta(hours=i)
        hours.append(dict(month=day.month,day=day.day,hour_ending=day.hour+1,air_changes_h=1.))
    use.declared_profile=Profile(id=use.profile_id,label='Synthetic garage design flow',
        purpose='controlled_validation',source_basis=BASIS,hours=hours)
    base=compile_project(doc,cfg)
    meta=base['services']['zones']['b']
    q=meta['outdoor_flow_m3_h'][0]
    infiltration=meta['infiltration_flow_m3_h']
    assert q>0 and infiltration>0
    use.higher_mechanical_airflow=HigherMechanicalAirflow(source_basis=BASIS,
        outdoor_flow_m3_h=[q+20.]*8760)
    purposes=('classification','requirement')
    if method=='annual_heating_coefficient':
        use.residential=False
        use.higher_mechanical_airflow=None
        convention=current_convention(cfg)
        for purpose in purposes:
            convention['references'][purpose]['b']['fan_design']=dict(
                nominal_flow_m3_h=2*q,fan_count=2,source_basis=BASIS)
        cfg.reference_ventilation_convention=CurrentHeatingReferenceConvention.model_validate(convention)
    elif method=='prescribed_supply_temperature':
        weather=next(z for z in base['actual'].zones if z.id=='b').hours[744:]
        cfg.reference_ventilation_supply_profiles={purpose:{'b':profile(weather,[q]*8760,zid='b',
            role=purpose+'_reference',unrecovered=infiltration,eta=0.,
            supply_temperature_c=[h.temperature_c+1. for h in weather])} for purpose in purposes}
    else:
        cfg.reference_passive_balanced_heat_recovery={purpose:{'b':reference_settings(
            residential=True,eta=0.,flow=q)} for purpose in purposes}
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'))
    compiled=compile_project(doc,cfg)
    interfaces={e['id']:dict(adjacent='unheated_external',source_basis=BASIS)
        for e in compiled['reference_elements'] if e['boundary']=='Internal'}
    models=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=interfaces)
    actual=next(z for z in compiled['actual'].zones if z.id=='b')
    assert actual.hours[744].airflow_m3_h<compiled['services']['zones']['b']['mechanical_flow_m3_h'][0]+infiltration
    for purpose in purposes:
        model=models[purpose]
        zone=next(z for z in model['case'].zones if z.id=='b')
        assert zone.surfaces==actual.surfaces
        assert all(h.airflow_m3_h==pytest.approx(q+infiltration) for h in zone.hours)
        assert model['audit']['reference_ventilation_recovery_audit']['b']['reference_ventilation_method']==method
        if method=='annual_heating_coefficient':
            assert zone.reference_ventilation_recovery.sensible_efficiency==.3
            assert zone.reference_ventilation_recovery.extract_temperature_basis=='current_air'
            assert zone.hours[744].reference_ventilation_airflow_m3_h==q
        else:
            boundary=zone.ventilation_supply_profile or zone.passive_balanced_heat_recovery
            assert boundary.role==purpose+'_reference' and boundary.eligible_flow_m3_h==[q]*8760
            assert zone.reference_ventilation_recovery is None
        assert zone.ventilation_heat_recovery is None
        assert zone.heating_capacity_w==zone.cooling_capacity_w==0.
    case=models['classification']['case']
    result=coupled_systems(case,compiled['services'],cfg,is_reference=True,reference_purpose='classification')
    thermal,services=result['thermal'],result['systems']
    assert all(h['zones']['b']['power_w']==0. for h in thermal['hourly'])
    r=.5 if method=='annual_heating_coefficient' else 1.
    sfp=1500*min(1.,max(0.,1.0547-2.5576*r+3.6314*r*r-1.1285*r**3))
    fan_kwh=2*sfp*q/3600/1000*8760
    assert services['reference_ventilation_fan_audit']['b']['annual_electricity_kwh']==pytest.approx(fan_kwh)
    assert services['end_uses']['ventilation']==pytest.approx(fan_kwh)
    if method=='prescribed_supply_temperature':
        assert thermal['ventilation_supply_audit']['b']['signed_supply_forcing_kwh']==pytest.approx(
            q*zone.air_capacity_wh_m3k*8760/1000)
    if method=='passive_component':
        assert thermal['passive_heat_recovery_audit']['b']['fan_electricity_kwh']==pytest.approx(fan_kwh)


def test_reference_preserves_contact_between_two_unconditioned_rooms():
    from backend import epb_building,penb_assessment_calc,penb_verification_scope
    from backend.models import Room
    from test_penb_partial_contacts import document

    doc=document()
    doc.rooms.append(Room(id='c',name='C',polygon=[(8,0),(12,0),(12,4),(8,4)],elevation=.8,height=2.5))
    for room in doc.rooms:
        room.floor_boundary='outdoors'
        if room.id!='a':room.thermal_role='unconditioned'
    cfg=candidate(doc)
    cfg.reference_selection_policy='source_checked_geometry'
    cfg.envelope_design=DesignConditions(source_basis=BASIS,outdoor_temperature_c=-15.,
        zone_temperatures_c={'a':20.,'b':8.,'c':5.})
    compiled=compile_project(doc,cfg)
    contacts=[row for row in compiled['reference_elements'] if row['boundary']=='Internal']
    between_unconditioned,=[e for e in contacts if {e['zone_a'],e['zone_b']}=={'b','c'}]
    retained_id=between_unconditioned['id']
    assert between_unconditioned['reference_selection_required'] is False
    contexts={e['id']:dict(adjacent='unheated_external',source_basis=BASIS)
              for e in contacts if 'a' in (e['zone_a'],e['zone_b'])}
    cfg.reference_boundary_contexts={key:reference.UnheatedBoundaryContext.model_validate(value)
                                     for key,value in contexts.items()}
    with pytest.raises(ValueError,match='mezi nevytápěnými prostory'):
        reference.geometry_selections(compiled,cfg,boundary_contexts=dict(contexts,
            **{retained_id:next(iter(contexts.values()))}))
    selections=reference.geometry_selections(compiled,cfg,boundary_contexts=contexts)
    assert set(selections)=={e['id'] for e in compiled['reference_elements']}-{retained_id}
    cfg.reference_selections=selections
    compiled=compile_project(doc,cfg)
    assert penb_verification_scope._reference_values(cfg,compiled)
    actual=next(p for p in compiled['actual'].partitions if p.id==retained_id)
    cases=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy='source_checked_geometry',boundary_contexts=contexts)
    for model in cases.values():
        case=model['case']
        partition=next(p for p in case.partitions if p.id==retained_id)
        assert partition==actual
        audit=model['audit']['retained_unconditioned_partitions'][retained_id]
        assert set(audit['zones'])=={'b','c'}
        assert audit['source_ids']==between_unconditioned['source_ids']
        assert audit['retained_partition_sha256']==reference._digest(actual.model_dump(mode='json'))
        assert retained_id not in model['limits'] and retained_id not in model['audit']['reference_value_audit']
        envelope=penb_assessment_calc.envelope_indicator(compiled,case,configuration=cfg,reference_u=model['limits'])
        assert set(contexts) <= {row['id'] for row in envelope['elements']}
        assert retained_id not in {row['id'] for row in envelope['elements']}

    # A change beyond the assessed envelope must still reach the heated room.
    case=cases['classification']['case']
    isolated=case.model_copy(update={'partitions':[p if p.id!=retained_id else
        p.model_copy(update={'resistance_m2k_w':p.resistance_m2k_w*20}) for p in case.partitions]})
    baseline=epb_building.calculate(case)
    alternative=epb_building.calculate(isolated)
    assert abs(baseline['annual_heating_need_kwh']-alternative['annual_heating_need_kwh'])>1.


def test_exact_roof_tilts_and_window_scope_cannot_be_hidden_in_bins(fixture):
    cfg,compiled=fixture
    local=dict(compiled);local['reference_elements']=copy.deepcopy(compiled['reference_elements'])
    roof=next(e for e in local['reference_elements'] if e['element_kind']=='roof')
    roof['exact_source_tilts_deg']=[60,60.001]
    with pytest.raises(ValueError,match='60 stupňů'):
        reference.geometry_selections(local,cfg)
    roof['exact_source_tilts_deg']=[0]
    window=next(e for e in local['reference_elements'] if e['element_kind']=='window')
    window['exact_source_tilts_deg']=[80]
    window_selection=reference.geometry_selections(local,cfg)[window['id']]
    assert window_selection.tilt_deg==80
    assert reference.penb_reference_values.select(window_selection)['required_un20_w_m2k']==1.50
    window['exact_source_tilts_deg']=[120.001]
    with pytest.raises(ValueError):
        reference.geometry_selections(local,cfg)


def test_reference_facade_uses_exact_source_areas_inside_a_shared_orientation_bin(fixture):
    cfg, compiled = fixture
    local = dict(compiled, reference_elements=copy.deepcopy(compiled['reference_elements']),
        envelope=copy.deepcopy(compiled['envelope']), geometry_audit=copy.deepcopy(compiled['geometry_audit']))
    base_facade = sum(e['area_m2'] for e in local['envelope']
        if e['boundary']=='Outdoors' and 60<=e['tilt_deg']<=120)
    base_glazing = sum(e['area_m2'] for e in local['envelope']
        if e['boundary']=='Outdoors' and e['construction_kind']=='window')
    excluded_areas = {}
    for kind, table, id_field, area_field, fractions in [
            ('window', 'openings', 'source_opening', 'area_m2', (.50, .30, .20)),
            ('wall', 'surfaces', 'source_surface', 'opaque_area_m2', (.25, .25, .50))]:
        element = next(e for e in local['reference_elements'] if e['element_kind']==kind
            and e['boundary']=='Outdoors' and len(e['source_ids'])==1)
        envelope = next(e for e in local['envelope'] if e['id']==element['id'])
        source_id, = element['source_ids']
        audit_rows = local['geometry_audit'][table]
        source = next(row for row in audit_rows if row[id_field]==source_id)
        source_ids = [f'{source_id}-piece-{i}' for i in range(len(fractions))]
        areas = [element['area_m2']*fraction for fraction in fractions]
        assert sum(areas)==pytest.approx(element['area_m2'])
        audit_rows.remove(source)
        audit_rows.extend({**source, id_field: ident, area_field: area} for ident, area in zip(source_ids, areas))
        element.update(source_ids=source_ids, exact_source_tilts_deg=[59., 60., 61.], tilt_deg=60.)
        envelope.update(source_ids=source_ids, tilt_deg=60.)
        excluded_areas[kind] = areas[0]

    before = compiled['actual'].model_dump_json()
    result = reference.build_reference(local, cfg, selection_policy='source_checked_geometry')
    facade = result['audit']['facade_area_ratio']
    expected_area = base_facade-sum(excluded_areas.values())
    expected_glazing = base_glazing-excluded_areas['window']
    assert facade['vertical_facade_area_m2']==pytest.approx(expected_area)
    assert facade['vertical_glazing_area_m2']==pytest.approx(expected_glazing)
    assert facade['glazing_to_facade_ratio']==pytest.approx(expected_glazing/expected_area)
    assert compiled['actual'].model_dump_json()==before


def test_reference_facade_excludes_unconditioned_outer_surfaces(fixture):
    _, compiled = fixture
    actual = compiled['actual'].model_copy(deep=True)
    zone = next(zone for zone in actual.zones if any(
        row['boundary']=='Outdoors' and row.get('zone_id')==zone.id and row['element_kind']=='window'
        for row in compiled['reference_elements']))
    zone.unconditioned = True
    zone.heating_capacity_w = zone.cooling_capacity_w = 0.
    facade = reference.source_facade_area_ratio(dict(compiled, actual=actual))
    expected = [row for row in compiled['envelope'] if row['zone_id']!=zone.id
                and row['boundary']=='Outdoors' and 60<=row['tilt_deg']<=120]
    assert facade['vertical_facade_area_m2'] == pytest.approx(sum(row['area_m2'] for row in expected))
    assert facade['vertical_glazing_area_m2'] == pytest.approx(sum(row['area_m2'] for row in expected
        if row['construction_kind']=='window'))


def test_stale_contexts_and_unsupported_policy_fail_closed(fixture):
    cfg,compiled=fixture
    with pytest.raises(ValueError,match='neznámý prvek'):
        reference.geometry_selections(compiled,cfg,boundary_contexts={
            'stale':dict(adjacent='unheated_internal',source_basis=BASIS)})
    with pytest.raises(ValueError,match='režim výběru'):
        reference.build_reference(compiled,cfg,selection_policy='guess')


def test_primary_reduction_uses_its_own_purpose_and_ledger(fixture):
    cfg,compiled=fixture
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed')
    zones=[dict(id='r',residential=True,reference_area_m2=100,reference_heating_need_kwh=3500),
        dict(id='n',residential=False,reference_area_m2=50,reference_heating_need_kwh=4500)]
    c=reference.primary_for_reference(refs['classification'],zones,dict(heating=1000,lighting=100))
    r=reference.primary_for_reference(refs['requirement'],zones,dict(heating=2000,lighting=200))
    assert c['reduction_percent']==30 and c['nonrenewable_primary_reference_kwh']==847
    assert r['reduction_percent']==3 and r['nonrenewable_primary_reference_kwh']==pytest.approx(2347.4)
    wrong=dict(refs['requirement'],purpose='classification')
    with pytest.raises(ValueError,match='Účel referenčního'):
        reference.primary_for_reference(wrong,zones,dict(heating=1000))


def test_reference_slab_recomputes_each_purpose_with_separate_film_contexts():
    from backend.models import Document,Room
    from test_penb_ground import slab
    doc=Document(id='reference-slab-film-contract',name='Synthetic 100m2 slab',rooms=[
        Room(id='zone',name='Zone',height=2,polygon=[(0,0),(10,0),(10,10),(0,10)])])
    cfg=candidate(doc)
    cfg.ground_slabs={'zone':slab(area_m2=100,exposed_perimeter_m=40,
        floor_resistance_m2k_w=2-.17,perimeter_bridge_w_mk=0,
        interior_surface_resistance_m2k_w=.17,
        floor_u_exterior_surface_resistance_m2k_w=0,
        hourly_interior_surface_resistance_m2k_w=1/5.83)}
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed')
    for purpose,fr in [('classification',.7),('requirement',1.)]:
        z=refs[purpose]['case'].zones[0];ground=z.ground
        surface=next(s for s in z.surfaces if s.boundary=='ground')
        assert ground.floor_resistance_m2k_w==pytest.approx(1/(fr*.45)-.17)
        assert surface.resistance_m2k_w==ground.floor_resistance_m2k_w
        assert ground.hourly_interior_surface_resistance_m2k_w==pytest.approx(1/5.83)
        assert 1/(surface.hci_w_m2k+surface.hri_w_m2k)==pytest.approx(1/5.83)
        assert ground.floor_u_exterior_surface_resistance_m2k_w==0
        assert ground.area_m2==100 and ground.exposed_perimeter_m==40
    assert compiled['actual'].zones[0].ground.floor_resistance_m2k_w==pytest.approx(2-.17)


def test_strict_reference_mass_policy_requests_each_roles_actual_missing_inventory():
    from backend.models import Document,Room
    from backend.penb_reference_mass_inventory import ZoneInventory
    from test_penb_reference_mass_inventory import case as inventory_case
    doc=Document(id='source-reference-mass',name='Source reference mass composition',rooms=[
        Room(id='Z1',name='Zone',height=2.7,floor_boundary='outdoors',polygon=[(0,0),(8,0),(8,5),(0,5)])],
        zoning=dict(internal_mass=[dict(zone_id='Z1',area_one_side_m2=20.)]))
    cfg=candidate(doc);cfg.zone_coupling='uncoupled_iso52016'
    cfg.constructions['internal'].capacity_j_m2k=310000.
    cfg.reference_internal_mass_policy='require_source_inventory'
    compiled=compile_project(doc,cfg);before=compiled['actual'].model_dump_json()
    with pytest.raises(ValueError,match='classification.*Z1'):
        reference.build_reference(compiled,cfg,purpose='classification')
    mass_id=compiled['actual'].internal_masses[0].id
    source=inventory_case();source['selected_reference_representation']='explicit_internal_inventory'
    source['parts'][0].update(storage_owner='separate_nodes',node_id=mass_id,access_resistance_m2k_w=.2)
    cfg.internal_mass_inventories_by_role={'classification':{'Z1':ZoneInventory.model_validate(source)}}
    r=reference.build_reference(compiled,cfg,purpose='classification')
    audit=r['audit']['reference_capacity_audit']
    assert audit['reference_internal_CR_operands_closed']
    assert audit['internal_mass_decomposition_required_zones']==[]
    assert audit['explicit_inventory_prescribed_CR_verified_zones']==['Z1']
    assert r['case'].zones[0].air_furniture_capacity_j_m2k==10000.
    assert r['case'].internal_masses[0].area_m2*r['case'].internal_masses[0].capacity_j_m2k==6200000.
    with pytest.raises(ValueError,match='requirement.*Z1'):
        reference.build_reference(compiled,cfg,purpose='requirement')
    assert compiled['actual'].model_dump_json()==before


def test_classification_without_requirement_uses_the_fixed_reference_regime(fixture):
    cfg, compiled = fixture
    result = reference.build_references(compiled,cfg,requirement_regime=None,requirement_applicable=False)
    expected = reference.build_reference(compiled,cfg,requirement_regime='nzeb_2022')
    classification = result['classification']
    assert result['requirement'] is None
    assert classification['thermal_input_sha256'] == expected['thermal_input_sha256']
    assert classification['requirement_regime'] == classification['audit']['parameters']['requirement_regime'] == 'nzeb_2022'
    assert classification['limits'] == expected['limits']
    with pytest.raises(ValueError,match='známý režim'):
        reference.build_references(compiled,cfg,requirement_regime=None,requirement_applicable=True)
    with pytest.raises(ValueError,match='Neznámý účel'):
        reference.build_reference(compiled,cfg,purpose='requirement',requirement_regime=None)
