"""Section6 alternatives, changed-item completeness and exact area boundary.

Synthetic limits test comparison semantics only; no product/standard values
are inferred from these cases and no classification result is used as input.
"""
import copy
import hashlib
from types import SimpleNamespace
import pytest
from backend import penb_changed_equipment_rating as rating, penb_changed_requirement_binding as binding
from backend import penb_refrigerated_envelope as refrigerated
from backend import penb_reference_values as values, penb_requirements as r, store
from backend.penb_envelope import DesignConditions
from backend.penb_reference_calculation import reference_parameters

BASIS=dict(title='Synthetic source-backed requirement test contract',edition='2026 test',
    sha256='a'*64,locator='Explicit physical scope and illustrative criteria; no normative product claim')


def route(purpose='major_change',after=100,**extra):
    values=dict(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose=purpose,exemptions_claimed=False)
    if purpose in r.CHANGED_PURPOSES:
        values['change']=dict(source_basis=BASIS,original_energy_reference_area_m2=100,
            resulting_energy_reference_area_m2=after)
    return r.Route.model_validate({**values,**extra})


def indicators(primary=1,delivered=1,u=1):
    return {key:dict(actual=value,reference=1.) for key,value in zip(r.INDICATORS,[primary,delivered,u])}


def components(*,element_pass=True,system_pass=True):
    return dict(source_basis=BASIS,all_changed_items_included=True,
        changed_element_ids=['wall'],changed_system_ids=['heater'],
        elements=[dict(id='wall',actual_u_w_m2k=.2 if element_pass else .4,
            reference_u_w_m2k=.3,actual_basis=BASIS,reference_basis=BASIS)],
        systems=[dict(id='heater',all_applicable_criteria_included=True,criteria=[
            dict(id='generation',indicator='declared_efficiency_test',unit='1',
            actual=.9 if system_pass else .7,reference_minimum=.8,
            actual_basis=BASIS,reference_basis=BASIS)])])


@pytest.mark.parametrize('purpose',['major_change','other_change'])
@pytest.mark.parametrize('primary,delivered,expected',[(1,2,'primary_and_mean_u'),(2,1,'delivered_and_mean_u')])
def test_either_whole_building_pair_passes_without_invented_component_limits(purpose,primary,delivered,expected):
    result=r.calculate(route(purpose),indicators(primary,delivered))
    assert result['all_applicable_requirements_satisfied'] is True
    assert result['successful_alternatives']==[expected]
    assert result['branches'][2]['satisfied'] is None
    assert result['reference_contract']['requirement_regime']=='existing_or_changed'
    assert not result['underlying_energy_methods_validated'] and not result['can_issue']


def test_envelope_is_required_in_both_whole_building_alternatives():
    result=r.calculate(route(),indicators(u=2))
    assert result['branches'][0]['satisfied'] is False
    assert result['branches'][1]['satisfied'] is False
    assert result['all_applicable_requirements_satisfied'] is None
    assert result['branches'][2]['missing_inputs']


@pytest.mark.parametrize('element_pass,system_pass,expected',[(True,True,True),(False,True,False),(True,False,False),(False,False,False)])
def test_components_are_one_conjunction_of_every_changed_item(element_pass,system_pass,expected):
    data=components(element_pass=element_pass,system_pass=system_pass)
    result=r.calculate(route(changed_requirements=data),indicators(primary=2,delivered=2,u=2))
    assert result['all_applicable_requirements_satisfied'] is expected
    branch=result['branches'][2]
    assert branch['complete'] and len(branch['checks'])==2
    assert branch['checks'][0]['maximum']==.3
    assert branch['checks'][1]['minimum']==.8
    assert branch['checks'][0]['actual_basis']==BASIS


def test_components_only_are_sufficient_when_no_whole_building_metrics_supplied():
    result=r.calculate(route(changed_requirements=components()),{})
    assert result['all_applicable_requirements_satisfied'] is True
    assert set(result['missing_indicators'])==set(r.INDICATORS)


@pytest.mark.parametrize('category',['elements','systems'])
def test_one_explicitly_empty_category_does_not_hide_the_other_changed_category(category):
    data=components()
    data[category]=[]
    data['changed_element_ids' if category=='elements' else 'changed_system_ids']=[]
    result=r.calculate(route(changed_requirements=data),indicators(2,2,2))
    assert result['all_applicable_requirements_satisfied'] is True
    assert len(result['branches'][2]['checks'])==1


def test_all_empty_categories_cannot_vacuously_pass():
    data=components();data.update(changed_element_ids=[],changed_system_ids=[],elements=[],systems=[])
    with pytest.raises(ValueError,match='Prázdný inventář'):
        route(changed_requirements=data)


@pytest.mark.parametrize('mutation',[
    lambda d:d['changed_element_ids'].append('missing-wall'),
    lambda d:d['changed_system_ids'].append('missing-pump'),
    lambda d:d['elements'].clear(),
    lambda d:d['systems'].clear(),
    lambda d:d['changed_element_ids'].append('wall'),
    lambda d:d['systems'].append(copy.deepcopy(d['systems'][0])),
    lambda d:d.update(all_changed_items_included=False),
    lambda d:d['elements'][0].pop('reference_basis'),
    lambda d:d['systems'][0]['criteria'][0].pop('reference_minimum'),
    lambda d:d['systems'][0].update(criteria=[]),
    lambda d:d['systems'][0].update(all_applicable_criteria_included=False),
])
def test_partial_duplicate_unsourced_or_unknown_criteria_are_rejected(mutation):
    data=components();mutation(data)
    with pytest.raises(ValueError):route(changed_requirements=data)


@pytest.mark.parametrize('after,new_regime',[(249.999999,False),(250,True),(250.000001,True)])
def test_area_expansion_boundary_has_no_rounding_tolerance(after,new_regime):
    contract=r.reference_contract(route(after=after))
    assert contract['extension_requires_new_building'] is new_regime
    assert contract['requirement_regime']==('nzeb_2022' if new_regime else 'existing_or_changed')
    params=reference_parameters(purpose='requirement',requirement_regime=contract['requirement_regime'])
    assert contract['envelope_reduction_factor']==params['envelope_reduction_factor']
    assert contract['thermal_bridge_delta_u_w_m2k']==pytest.approx(params['thermal_bridge_delta_u_w_m2k'])
    assert contract['classification_regime']=='nzeb_2022'


def test_extension_at_two_and_half_uses_all_three_for_the_whole_building():
    changed=route(after=250,changed_requirements=components())
    failed=r.calculate(changed,indicators(primary=1,delivered=2,u=1))
    assert failed['all_applicable_requirements_satisfied'] is False
    assert len(failed['branches'])==1 and failed['branches'][0]['id']=='new_building_all_three'
    assert r.calculate(changed,indicators())['all_applicable_requirements_satisfied'] is True


def test_regime_override_cannot_weaken_new_building_or_misclassify_change():
    for data,wrong in [(route(),'nzeb_2022'),(route(after=250),'existing_or_changed'),
        (route('new_building_from_2022'),'existing_or_changed')]:
        with pytest.raises(ValueError,match='referenční režim odporuje'):
            r.reference_contract(data,requested_regime=wrong)
    assert r.reference_contract(route(),requested_regime='existing_or_changed')['envelope_reduction_factor']==1
    sale=r.reference_contract(route('existing_sale_or_rent'))
    assert sale['requirement_regime'] is None and not sale['requirement_applicable']


@pytest.mark.parametrize('purpose',['major_change','other_change'])
def test_change_requires_physical_areas_and_provenance(purpose):
    raw=route(purpose).model_dump();raw['change']=None
    with pytest.raises(ValueError,match='původní a výslednou'):r.Route.model_validate(raw)
    raw=route(purpose).model_dump();raw['change']['original_energy_reference_area_m2']=0
    with pytest.raises(ValueError):r.Route.model_validate(raw)
    raw=route(purpose).model_dump();raw['change'].pop('source_basis')
    with pytest.raises(ValueError):r.Route.model_validate(raw)


@pytest.mark.parametrize('value',[float('nan'),float('inf'),True,'1'])
def test_whole_building_metrics_must_be_actual_finite_numbers(value):
    values=indicators();values['delivered']['actual']=value
    with pytest.raises(ValueError,match='konečná čísla'):
        r.calculate(route('new_building_from_2022'),values)


def test_missing_metrics_never_pass_new_building_and_mutated_inventory_is_rechecked():
    result=r.calculate(route('new_building_from_2022'),{})
    assert result['all_applicable_requirements_satisfied'] is None
    data=route(changed_requirements=components())
    data.changed_requirements.systems=[]
    with pytest.raises(ValueError,match='přesně pokrýt'):
        r.calculate(data,indicators(2,2,2))


def test_every_applicable_criterion_of_one_changed_system_must_pass():
    data=components()
    second=copy.deepcopy(data['systems'][0]['criteria'][0])
    second.update(id='distribution',actual=.6)
    data['systems'][0]['criteria'].append(second)
    result=r.calculate(route(changed_requirements=data),indicators(2,2,2))
    assert result['all_applicable_requirements_satisfied'] is False
    assert len(result['branches'][2]['checks'])==3


def test_native_binding_requires_model_u_statutory_limits_and_original_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    raw=b'Synthetic product rating and change inventory.'
    source=dict(BASIS,sha256=hashlib.sha256(raw).hexdigest())
    project=SimpleNamespace(id='project',evidence=[
        dict(id='asset',filename='spec.txt',kind='document',sha256=source['sha256'])])
    path=tmp_path/'evidence'/'project'/'asset'/'spec.txt'
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)

    changed=components()
    changed['source_basis']=source
    changed['elements'][0]['actual_basis']=source
    changed['systems'][0]['criteria'][0].update(indicator='heat_pump_cop',unit='W/W',
        actual=3.2,reference_minimum=3.,actual_basis=source,
        equipment_rating=dict(method='EN14511-2:2022-liquid-load-catalogue-point',
            product_model='Test HP',mode='heating',application='low',application_basis=source,
            source_medium='outdoor_air',catalogue_point='A7/W35',factor_w_per_w=3.2))
    config=SimpleNamespace(requirement_route=route(changed_requirements=changed),
        constructions={'roof':SimpleNamespace(u_w_m2k=.2)},
        envelope_design=SimpleNamespace(zone_temperatures_c={'zone':20.}))
    compiled=dict(actual=SimpleNamespace(partitions=[],zones=[
        SimpleNamespace(id='zone',unconditioned=False,heating_capacity_w=1.,cooling_capacity_w=0.)]),
        envelope=[dict(id='wall',zone_id='zone',construction='roof')])
    reference=dict(audit=dict(parameters=dict(requirement_regime='existing_or_changed'),
        reference_value_audit={'wall':dict(recommended_u_w_m2k=.3)}))
    assert binding.reasons(config,compiled,reference,project)==[]

    checked=config.requirement_route.changed_requirements
    application=checked.systems[0].criteria[0].equipment_rating
    application.application_basis=r.Basis.model_validate(BASIS)
    assert len(binding.reasons(config,compiled,reference,project))==1
    application.application_basis=r.Basis.model_validate(source)
    checked.elements[0].actual_u_w_m2k=.15
    checked.elements[0].reference_u_w_m2k=.4
    checked.systems[0].criteria[0].reference_minimum=2.5
    path.write_bytes(b'Changed source')
    errors=binding.reasons(config,compiled,reference,project)
    assert len(errors)==4
    assert any('skutečné U' in error for error in errors)
    assert any('doporučenou hodnotou' in error for error in errors)
    assert any('tabulkou 3' in error for error in errors)
    assert any('původní projektový podklad' in error for error in errors)

    reference['audit']['parameters']['requirement_regime']='nzeb_2022'
    assert binding.reasons(config,compiled,reference,project)==[]


@pytest.fixture
def changed_wall(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    project = SimpleNamespace(id='project', evidence=[])

    def source(asset, raw):
        path = tmp_path/'evidence'/project.id/asset/'spec.txt'
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        project.evidence.append(dict(id=asset, filename=path.name, kind='document', sha256=sha))
        return dict(BASIS, sha256=sha), path

    inventory, _ = source('inventory', b'Test wall inventory and measured U of 0.225 W/(m2 K).')
    construction = SimpleNamespace(u_w_m2k=.225)
    config = SimpleNamespace(constructions={'wall': construction},
        envelope_design=SimpleNamespace(zone_temperatures_c={'zone': 20.}))
    compiled = dict(actual=SimpleNamespace(partitions=[], zones=[SimpleNamespace(
        id='zone', unconditioned=False, heating_capacity_w=1., cooling_capacity_w=0.)]),
        envelope=[dict(id='wall', zone_id='zone', construction='wall')])

    def build(mass_class=None, *, surface_mass=None, maximum=.25, adjacent='outdoors', design_temperature=20.):
        wall = dict(id='wall', actual_u_w_m2k=construction.u_w_m2k,
            reference_u_w_m2k=maximum, actual_basis=inventory, reference_basis=BASIS)
        path = None
        if design_temperature != 20.:
            design_source, _ = source('design', f'Test design temperature: {design_temperature} deg C.'.encode())
            config.envelope_design.zone_temperatures_c = {'zone': design_temperature}
            config.envelope_design.source_basis = r.Basis.model_validate(design_source)
        if mass_class is not None or surface_mass is not None:
            wall_source, path = source('wall-class', f'Test wall class: {mass_class}; surface mass: {surface_mass}.'.encode())
            wall['wall_mass'] = dict(mass_class=mass_class, surface_mass_kg_m2=surface_mass, source_basis=wall_source)
        config.requirement_route = route(changed_requirements=dict(source_basis=inventory,
            all_changed_items_included=True, changed_element_ids=['wall'], changed_system_ids=[],
            elements=[wall], systems=[]))
        selection = values.select(values.Selection(element='wall', adjacent=adjacent, source_basis=BASIS))
        reference = dict(audit=dict(parameters=dict(requirement_regime='existing_or_changed'),
            reference_value_audit={'wall': selection}))
        model = compiled
        if adjacent == 'unheated_attic_uninsulated_roof':
            attic = SimpleNamespace(id='attic', unconditioned=True, heating_capacity_w=0., cooling_capacity_w=0.)
            partition = SimpleNamespace(id='wall', zone_a='zone', zone_b='attic')
            model = dict(actual=SimpleNamespace(partitions=[partition], zones=[*compiled['actual'].zones, attic]),
                envelope=[], partition_constructions={'wall': 'wall'})
        return config, model, reference, project, path

    return build


@pytest.mark.parametrize('adjacent', ['outdoors', 'unheated_attic_uninsulated_roof'])
@pytest.mark.parametrize('mass_class,maximum,passes', [('heavy', .25, True), ('light', .20, False)])
def test_changed_wall_mass_uses_recommended_limit_without_changing_reference_u(
        changed_wall, adjacent, mass_class, maximum, passes):
    config, compiled, reference, project, _ = changed_wall(mass_class, maximum=maximum, adjacent=adjacent)
    audit = reference['audit']['reference_value_audit']['wall']
    assert audit['required_un20_w_m2k'] == .30
    before = copy.deepcopy(audit)
    assert binding.reasons(config, compiled, reference, project) == []
    assert audit == before
    result = r.calculate(config.requirement_route, indicators(2, 2, 2))
    assert result['all_applicable_requirements_satisfied'] is passes
    check = result['branches'][2]['checks'][0]
    assert check['maximum'] == maximum
    assert check['wall_mass'] == config.requirement_route.changed_requirements.elements[0].wall_mass.model_dump(mode='json')


@pytest.mark.parametrize('surface_mass,maximum,mass_class', [(99.999999, .20, 'light'), (100., .25, 'heavy')])
def test_changed_wall_mass_is_classified_at_exact_normative_threshold(changed_wall, surface_mass, maximum, mass_class):
    config, compiled, reference, project, _ = changed_wall(surface_mass=surface_mass, maximum=maximum)
    assert binding.reasons(config, compiled, reference, project) == []
    wall_mass = config.requirement_route.changed_requirements.elements[0].wall_mass
    assert wall_mass.resolved_mass_class == mass_class


def test_changed_wall_rejects_declared_class_conflicting_with_surface_mass(changed_wall):
    with pytest.raises(ValueError, match='hmotnost neodpovídá'):
        changed_wall('light', surface_mass=100.)


@pytest.mark.parametrize('temperature,light_limit,heavy_limit', [
    (4., .35, .44),
    (17., .25, .31),
    (18., .20, .25),
    (22., .20, .25),
    (23., .20, .25),
])
@pytest.mark.parametrize('mass_class', ['light', 'heavy'])
def test_changed_wall_binds_temperature_adjusted_limit_without_changing_reference(
        changed_wall, mass_class, temperature, light_limit, heavy_limit):
    maximum = light_limit if mass_class == 'light' else heavy_limit
    config, compiled, reference, project, _ = changed_wall(
        mass_class, maximum=maximum, design_temperature=temperature)
    before = copy.deepcopy(reference)
    assert binding.reasons(config, compiled, reference, project) == []
    assert reference == before
    assert reference['audit']['reference_value_audit']['wall']['required_un20_w_m2k'] == .30


@pytest.mark.parametrize('temperature,wrong_limit', [(17., .25), (23., .21)])
def test_changed_wall_rejects_wrong_temperature_adjusted_limit(changed_wall, temperature, wrong_limit):
    config, compiled, reference, project, _ = changed_wall(
        'heavy', maximum=wrong_limit, design_temperature=temperature)
    assert any('doporučenou hodnotou' in problem for problem in binding.reasons(config, compiled, reference, project))


def test_changed_wall_rounds_half_up_at_lower_temperature_factor_cap(changed_wall):
    config, compiled, reference, project, _ = changed_wall(maximum=.23, adjacent='ground', design_temperature=-20.)
    assert binding.reasons(config, compiled, reference, project) == []
    config.requirement_route.changed_requirements.elements[0].reference_u_w_m2k = .22
    assert any('doporučenou hodnotou' in problem for problem in binding.reasons(config, compiled, reference, project))


@pytest.mark.parametrize('actual,assessed,passed', [(.254, .25, True), (.255, .26, False)])
def test_changed_element_compares_and_reports_rounded_assessed_u(changed_wall, actual, assessed, passed):
    config, compiled, reference, project, _ = changed_wall('heavy')
    row = config.requirement_route.changed_requirements.elements[0]
    row.actual_u_w_m2k = config.constructions['wall'].u_w_m2k = actual
    assert binding.reasons(config, compiled, reference, project) == []
    result = r.calculate(config.requirement_route, indicators(2, 2, 2))
    check = result['branches'][2]['checks'][0]
    assert (check['actual'], check['unrounded_actual'], check['satisfied']) == (assessed, actual, passed)
    assert result['all_applicable_requirements_satisfied'] is passed


def test_changed_wall_detects_declared_and_model_u_on_opposite_rounded_sides(changed_wall):
    config, compiled, reference, project, _ = changed_wall('heavy')
    config.requirement_route.changed_requirements.elements[0].actual_u_w_m2k = .255
    config.constructions['wall'].u_w_m2k = .254999999
    assert any('opačných stranách' in problem for problem in binding.reasons(config, compiled, reference, project))


def test_changed_wall_rejects_nonstandard_temperature_without_verified_design_source(changed_wall, tmp_path):
    config, compiled, reference, project, _ = changed_wall('heavy', maximum=.31, design_temperature=17.)
    design_file = tmp_path/'evidence'/project.id/'design'/'spec.txt'
    design_file.write_bytes(b'Outdated temperature source')
    sha = config.envelope_design.source_basis.sha256
    assert any(sha in problem for problem in binding.reasons(config, compiled, reference, project))


def test_changed_wall_rejects_absent_design_temperature(changed_wall):
    config, compiled, reference, project, _ = changed_wall('heavy')
    config.envelope_design.zone_temperatures_c.clear()
    assert binding.reasons(config, compiled, reference, project)


def test_changed_wall_uses_current_model_u_and_separate_original_mass_basis(changed_wall):
    config, compiled, reference, project, path = changed_wall('heavy')
    assert binding.reasons(config, compiled, reference, project) == []
    row = config.requirement_route.changed_requirements.elements[0]
    row.reference_u_w_m2k = .30
    row.actual_u_w_m2k = .19
    path.write_bytes(b'Stale class document')
    problems = binding.reasons(config, compiled, reference, project)
    assert any('doporučenou hodnotou' in problem for problem in problems)
    assert any('skutečné U' in problem for problem in problems)
    assert any(row.wall_mass.source_basis.sha256 in problem for problem in problems)


def test_changed_wall_cannot_select_recommended_limit_without_mass_class(changed_wall):
    config, compiled, reference, project, _ = changed_wall()
    assert any('doporučená mez' in problem for problem in binding.reasons(config, compiled, reference, project))


def test_changed_wall_rejects_mass_class_on_non_applicable_boundary(changed_wall):
    config, compiled, reference, project, _ = changed_wall('heavy', maximum=.30, adjacent='ground')
    assert binding.reasons(config, compiled, reference, project)


@pytest.fixture
def changed_cold_room(changed_wall, tmp_path):
    def build(*, mass_class=None, cold_zone='zone', cold_temperature=4., cooling=True):
        config, compiled, reference, project, _ = changed_wall(
            mass_class, maximum=.245, design_temperature=4.)
        compiled['envelope'][0].update(construction_kind='wall', boundary='Outdoors')
        compiled['actual'].zones[0].cooling_capacity_w = 1. if cooling else 0.
        compiled['actual'].zones[0].heating_capacity_w = 0.

        raw = b'Test cold-room report: documented zone and specialist base U 0.35 W/(m2 K).'
        source = dict(BASIS, sha256=hashlib.sha256(raw).hexdigest())
        path = tmp_path/'evidence'/project.id/'cold-room'/'report.txt'
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        project.evidence.append(dict(id='cold-room', filename=path.name, kind='document', sha256=source['sha256']))
        config.zones = {'zone': SimpleNamespace(declared_profile=SimpleNamespace(source_basis=r.Basis.model_validate(source)))}
        config.envelope_design = DesignConditions(outdoor_temperature_c=-12.,
            zone_temperatures_c={'zone': 4.}, source_basis=config.envelope_design.source_basis,
            refrigerated_zones={cold_zone: dict(design_indoor_c=cold_temperature, source_basis=source,
                normative_u_by_element={'wall': dict(required_u_w_m2k=.35, source_basis=source)})})
        return config, compiled, reference, project, path

    return build


def test_changed_cold_room_uses_exact_seventy_percent_of_specialist_base_without_e1(changed_cold_room):
    from backend import penb_requirement_context

    config, compiled, reference, project, _ = changed_cold_room()
    row = config.requirement_route.changed_requirements.elements[0]
    row.actual_u_w_m2k = config.constructions['wall'].u_w_m2k = .245
    compiled['refrigerated_envelope_audit'] = refrigerated.bind(config, compiled, project)
    assert 'wall' in compiled['refrigerated_envelope_audit']
    before = copy.deepcopy(reference)
    assert binding.reasons(config, compiled, reference, project) == []
    assert reference == before
    assert reference['audit']['reference_value_audit']['wall']['required_un20_w_m2k'] == .30
    check = penb_requirement_context.calculate(config, indicators(2, 2, 2))['branches'][2]['checks'][0]
    assert (check['actual'], check['maximum']) == (.245, .245)
    assert check['satisfied'] is True

    row.reference_u_w_m2k = .25
    assert binding.reasons(config, compiled, reference, project)
    row.reference_u_w_m2k = .245
    row.actual_u_w_m2k = .19
    assert any('skutečné U' in issue for issue in binding.reasons(config, compiled, reference, project))


def test_changed_cold_room_rejects_stale_specialist_source(changed_cold_room):
    config, compiled, _, project, path = changed_cold_room()
    path.write_bytes(b'Outdated cold-room specialist report')
    with pytest.raises(ValueError):
        refrigerated.bind(config, compiled, project)


@pytest.mark.parametrize('change', [dict(cold_zone='other-zone'), dict(cold_temperature=5.), dict(cooling=False)])
def test_changed_cold_room_requires_matching_actively_cooled_model_zone(changed_cold_room, change):
    config, compiled, _, project, _ = changed_cold_room(**change)
    with pytest.raises(ValueError):
        refrigerated.bind(config, compiled, project)


def test_changed_cold_room_rejects_ordinary_wall_class_limit(changed_cold_room):
    config, compiled, reference, project, _ = changed_cold_room(mass_class='heavy')
    compiled['refrigerated_envelope_audit'] = refrigerated.bind(config, compiled, project)
    assert binding.reasons(config, compiled, reference, project)


def test_cold_room_rejects_ground_pending_cold_ground_method(changed_cold_room):
    config, compiled, _, project, _ = changed_cold_room()
    compiled['envelope'][0]['boundary'] = 'Ground'
    with pytest.raises(ValueError, match='samostatné ověření zeminy'):
        refrigerated.bind(config, compiled, project)


@pytest.mark.parametrize('opening_kind', ['window', 'door'])
def test_changed_cold_room_opening_applies_table_2_to_its_opening_reference(changed_cold_room, opening_kind):
    from backend import penb_requirement_context

    config, compiled, reference, project, _ = changed_cold_room()
    compiled['envelope'][0]['construction_kind'] = opening_kind
    reference['audit']['reference_value_audit']['wall'] = values.select(values.Selection(
        element=opening_kind, adjacent='outdoors', source_basis=BASIS))
    compiled['refrigerated_envelope_audit'] = refrigerated.bind(config, compiled, project)
    opening = compiled['refrigerated_envelope_audit']['wall']
    assert opening['reference_u_w_m2k'] == .455
    assert opening['changed_limit_u_w_m2k'] == .3185
    row = config.requirement_route.changed_requirements.elements[0]
    row.actual_u_w_m2k = config.constructions['wall'].u_w_m2k = .3185
    row.reference_u_w_m2k = .3185
    assert binding.reasons(config, compiled, reference, project) == []
    check = penb_requirement_context.calculate(config, indicators(2, 2, 2))['branches'][2]['checks'][0]
    assert (check['actual'], check['maximum'], check['satisfied']) == (.3185, .3185, True)

    row.actual_u_w_m2k = config.constructions['wall'].u_w_m2k = .3186
    check = penb_requirement_context.calculate(config, indicators(2, 2, 2))['branches'][2]['checks'][0]
    assert check['satisfied'] is False
    row.reference_u_w_m2k = .455
    assert any('tabulky 2' in problem for problem in binding.reasons(config, compiled, reference, project))


def criterion_with_rating(indicator, unit, actual, reference_minimum, **test):
    return r.ChangedSystemCriterion(id='rating',indicator=indicator,unit=unit,
        actual=actual,reference_minimum=reference_minimum,actual_basis=BASIS,
        reference_basis=BASIS,equipment_rating=test or None)


def test_en14511_cooling_wet_bulb_exception_requires_no_condensate_evaporation():
    criterion=criterion_with_rating('compressor_cooling_eer','W/W',3.1,2.7,
        method='EN14511-2:2022-air-to-air-outdoor-recirculated',product_model='Test AC',
        mode='cooling',outdoor_dry_c=35.,indoor_dry_c=27.,indoor_wet_c=19.,
        evaporates_condensate=False,factor_w_per_w=3.1)
    assert rating.issue(criterion) is None
    criterion.equipment_rating.evaporates_condensate=True
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)
    criterion.equipment_rating.outdoor_wet_c=24.
    assert rating.issue(criterion) is None
    criterion.actual=3.3
    assert 'nesouhlasí' in rating.issue(criterion)


def test_en14511_distinguishes_standard_heating_from_application_point():
    criterion=criterion_with_rating('heat_pump_cop','W/W',3.1,3.,
        method='EN14511-2:2022-air-to-air-outdoor-recirculated',product_model='Test HP',
        mode='heating',outdoor_dry_c=7.,outdoor_wet_c=6.,indoor_dry_c=20.,
        indoor_wet_c=14.,factor_w_per_w=3.1)
    assert rating.issue(criterion) is None
    criterion.equipment_rating.outdoor_dry_c=2.
    criterion.equipment_rating.outdoor_wet_c=1.
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)


@pytest.mark.parametrize('mode,application,source_medium,source,indoor,multisplit',[
    ('heating','source_water','water',(10.,7.),(20.,15.),False),
    ('heating','source_brine','brine',(0.,-3.),(20.,14.),True),
    ('heating','water_loop','water',(20.,17.),(20.,15.),False),
    ('cooling','cooling_tower_or_water_loop','water',(30.,35.),(27.,19.),False),
    ('cooling','ground_coupled','brine',(10.,15.),(27.,19.),False),
    ('cooling','control_cabinet','water',(15.,20.),(35.,24.),False),
    ('cooling','close_control','water',(30.,35.),(24.,17.),False),
    ('cooling','multisplit_cooling','water',(30.,35.),(27.,19.),True),
])
def test_en14511_water_to_air_rating_checks_application_and_combination(
        mode,application,source_medium,source,indoor,multisplit):
    heating=mode=='heating'
    criterion=criterion_with_rating('heat_pump_cop' if heating else 'compressor_cooling_eer','W/W',3.5,
        3. if heating else 2.7,
        method='EN14511-2:2022-water-cooled-multisplit' if multisplit else 'EN14511-2:2022-water-to-air',
        product_model='Synthetic outdoor unit',mode=mode,application=application,application_basis=BASIS,
        source_medium=source_medium,source_brine_designation='Test brine' if source_medium=='brine' else None,
        source_inlet_c=source[0],source_outlet_c=source[1],indoor_dry_c=indoor[0],indoor_wet_c=indoor[1],
        factor_w_per_w=3.5,tested_indoor_combination='two indoor units model X' if multisplit else None)
    assert rating.issue(r.ChangedSystemCriterion.model_validate_json(criterion.model_dump_json())) is None
    criterion.equipment_rating.source_outlet_c+=1.
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)
    if multisplit:
        criterion.equipment_rating.source_outlet_c=source[1]
        criterion.equipment_rating.tested_indoor_combination=None
        assert 'zkoušenou kombinaci' in rating.issue(criterion)


def test_en14511_air_cooled_multisplit_requires_the_rated_indoor_combination():
    criterion=criterion_with_rating('compressor_cooling_eer','W/W',3.1,2.7,
        method='EN14511-2:2022-air-cooled-multisplit',product_model='Test multisplit',
        mode='cooling',outdoor_dry_c=35.,outdoor_wet_c=24.,indoor_dry_c=27.,indoor_wet_c=19.,
        factor_w_per_w=3.1,tested_indoor_combination='one size 20 plus one size 35')
    assert rating.issue(criterion) is None
    criterion.equipment_rating.tested_indoor_combination=None
    assert 'zkoušenou kombinaci' in rating.issue(criterion)


def test_en14511_single_duct_calorimeter_requires_pressure_within_limit():
    criterion=criterion_with_rating('compressor_cooling_eer','W/W',3.1,2.7,
        method='EN14511-2:2022-air-to-air-specific-configuration',product_model='Test single-duct unit',
        mode='cooling',air_configuration='single_duct',outdoor_dry_c=35.,outdoor_wet_c=24.,
        indoor_dry_c=35.,indoor_wet_c=24.,factor_w_per_w=3.1,
        test_setup='calorimeter_with_balancing_air_at_rating_conditions',calorimeter_pressure_difference_pa=1.25)
    assert rating.issue(criterion) is None
    criterion.equipment_rating.calorimeter_pressure_difference_pa=1.26
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)
    criterion.equipment_rating.test_setup='air_enthalpy'
    criterion.equipment_rating.calorimeter_pressure_difference_pa=None
    assert rating.issue(criterion) is None


def test_en14511_exhaust_and_outdoor_air_have_distinct_heating_conditions():
    criterion=criterion_with_rating('heat_pump_cop','W/W',3.1,3.,
        method='EN14511-2:2022-air-to-air-specific-configuration',product_model='Test exhaust-air unit',
        mode='heating',air_configuration='exhaust_outdoor',outdoor_dry_c=20.,outdoor_wet_c=12.,
        indoor_dry_c=7.,indoor_wet_c=6.,factor_w_per_w=3.1)
    assert rating.issue(criterion) is None
    criterion.equipment_rating.air_configuration='exhaust_recirculated'
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)


def cooling_rating(method, **data):
    return criterion_with_rating('compressor_cooling_eer','W/W',3.4,2.7,
        method=method, product_model='Synthetic chiller', application_basis=BASIS,
        factor_w_per_w=3.4, efficiency_boundary='cooling_output_over_corresponding_electric_input', **data)


@pytest.mark.parametrize('application,inlet,outlet',[('comfort',12.,7.),('mild',23.,18.)])
def test_en14511_remote_condenser_binds_refrigerant_standard_point(application,inlet,outlet):
    criterion=cooling_rating('EN14511-2:2022-chiller-remote-condenser',application=application,
        load_medium='water',load_inlet_c=inlet,load_outlet_c=outlet,
        refrigerant_bubble_point_c=45.,refrigerant_liquid_temperature_c=40.)
    assert rating.issue(r.ChangedSystemCriterion.model_validate_json(criterion.model_dump_json())) is None
    criterion.indicator='heat_pump_cop'
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)
    criterion.indicator='compressor_cooling_eer'
    criterion.equipment_rating.refrigerant_bubble_point_c=35.
    criterion.equipment_rating.refrigerant_liquid_temperature_c=30.
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)


@pytest.mark.parametrize('condenser,inlet',[
    ('unducted_air',35.),('ducted_air',35.),('water',30.),
])
def test_en14511_heat_recovery_chiller_compares_both_required_flows(condenser,inlet):
    minimum=dict(tested=600.,required=600.,unit='m3/h') if condenser!='unducted_air' else None
    criterion=cooling_rating('EN14511-2:2022-chiller-heat-recovery-condenser',
        application='mild',condenser=condenser,condenser_inlet_c=inlet,
        condenser_manufacturer_minimum_flow=minimum,evaporator_outlet_c=18.,
        evaporator_flow_at_standard_cooling_point=dict(tested=2.,required=2.,unit='l/s'),
        recovery_water_inlet_c=40.,recovery_water_outlet_c=45.)
    assert rating.issue(criterion) is None
    criterion.equipment_rating.evaporator_flow_at_standard_cooling_point.tested=1.8
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)
    if minimum is not None:
        criterion.equipment_rating.evaporator_flow_at_standard_cooling_point.tested=2.
        criterion.equipment_rating.condenser_manufacturer_minimum_flow=None
        assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)


@pytest.mark.parametrize('application,inlet,outlet,condenser,source',[
    ('high',12.,7.,'outdoor_air',(35.,None)),
    ('medium',-2.,-8.,'water',(30.,35.)),
    ('low',-19.,-25.,'brine',(30.,35.)),
])
def test_en14511_process_chiller_minimum_flow_exception_preserves_outlet(application,inlet,outlet,condenser,source):
    criterion=cooling_rating('EN14511-2:2022-process-chiller',
        service='building_cooling',application=application,condenser_medium=condenser,
        condenser_inlet_c=source[0],condenser_outlet_c=source[1],
        condenser_brine_designation='Condenser brine' if condenser=='brine' else None,
        load_medium='water' if application=='high' else 'brine',
        load_brine_designation=None if application=='high' else 'Declared brine',
        load_inlet_c=inlet,load_outlet_c=outlet)
    assert rating.issue(criterion) is None
    altered=criterion.model_dump(mode='json')
    altered['equipment_rating']['service']='production_only'
    with pytest.raises(ValueError,match='building_cooling'):
        r.ChangedSystemCriterion.model_validate(altered)
    altered['equipment_rating'].update(service='building_cooling',load_inlet_c=inlet-1,
        manufacturer_minimum_load_flow_when_6k_unavailable=dict(tested=1.2,required=1.2,unit='kg/s'))
    checked=r.ChangedSystemCriterion.model_validate(altered)
    assert (rating.issue(checked) is None)==(application!='high')
    checked.equipment_rating.load_outlet_c=outlet+1
    assert 'neodpovídají jmenovitému bodu' in rating.issue(checked)


@pytest.mark.parametrize('mode,application,source_medium,source,load',[
    ('heating','low','outdoor_air',(7.,6.,None),(30.,35.)),
    ('heating','intermediate','exhaust_air',(20.,12.,None),(40.,45.)),
    ('heating','medium','water',(10.,None,7.),(47.,55.)),
    ('heating','high','brine',(0.,None,-3.),(55.,65.)),
    ('cooling','comfort','outdoor_air',(35.,None,None),(12.,7.)),
    ('cooling','mild','water',(30.,None,35.),(23.,18.)),
    ('cooling','comfort','brine',(30.,None,35.),(12.,7.)),
])
def test_en14511_hydronic_standard_rating_binds_media_mode_and_application(
        mode,application,source_medium,source,load):
    indicator='heat_pump_cop' if mode=='heating' else 'compressor_cooling_eer'
    criterion=criterion_with_rating(indicator,'W/W',3.4,3. if mode=='heating' else 2.7,
        method='EN14511-2:2022-liquid-load',product_model='Synthetic hydronic unit',
        mode=mode,application=application,application_basis=BASIS,source_medium=source_medium,
        source_inlet_c=source[0],source_wet_bulb_c=source[1],source_outlet_c=source[2],
        source_brine_designation='Declared test brine' if source_medium=='brine' else None,
        load_medium='water',load_inlet_c=load[0],load_outlet_c=load[1],factor_w_per_w=3.4)
    criterion=r.ChangedSystemCriterion.model_validate_json(criterion.model_dump_json())
    assert rating.issue(criterion) is None
    criterion.equipment_rating.load_inlet_c+=1.
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)
    criterion.equipment_rating.load_inlet_c=load[0]
    criterion.equipment_rating.mode='cooling' if mode=='heating' else 'heating'
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)


def test_en14511_rejects_mislabeled_brine_and_optional_application_point():
    criterion=criterion_with_rating('heat_pump_cop','W/W',3.4,3.,
        method='EN14511-2:2022-liquid-load',product_model='Synthetic ground source unit',
        mode='heating',application='low',application_basis=BASIS,source_medium='brine',
        source_inlet_c=0.,source_outlet_c=-3.,load_medium='water',
        load_inlet_c=30.,load_outlet_c=35.,factor_w_per_w=3.4)
    assert rating.issue(criterion)
    criterion.equipment_rating.source_brine_designation='Declared test brine'
    assert rating.issue(criterion) is None
    criterion.equipment_rating.source_inlet_c=5.
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)


@pytest.mark.parametrize('model,source_medium,designation,application,value,passed',[
    # Vaillant aroTHERM plus VWL 55/6 A, 0020297935_10.
    ('VWL 55/6 A','outdoor_air','A7/W35','low',4.80,True),
    ('VWL 55/6 A','outdoor_air','A7/W55','medium',2.80,False),
    # Stiebel Eltron WPE-I 07.1 Plus HW 400, hpnext 2026 technical data.
    ('WPE-I 07.1 Plus HW 400','brine','B0/W35','low',4.62,True),
])
def test_en14511_catalogue_ratings_keep_the_selected_temperature_application(
        model,source_medium,designation,application,value,passed):
    criterion=criterion_with_rating('heat_pump_cop','W/W',value,3.,
        method='EN14511-2:2022-liquid-load-catalogue-point',product_model=model,
        mode='heating',application=application,application_basis=BASIS,
        source_medium=source_medium,catalogue_point=designation,factor_w_per_w=value)
    assert rating.issue(criterion) is None
    data=components()
    data['systems'][0]['criteria']=[criterion.model_dump(mode='json')]
    branch=r.calculate(route(changed_requirements=data),indicators(2,2,2))['branches'][2]
    assert branch['satisfied'] is passed
    criterion.equipment_rating.application='high'
    assert 'neodpovídají jmenovitému bodu' in rating.issue(criterion)


@pytest.mark.parametrize('unit, actual',[('1',.65),('%',65.)])
def test_en308_dry_component_rating_uses_half_nominal_airflow(unit,actual):
    criterion=criterion_with_rating('balanced_heat_recovery_dry_efficiency_at_half_flow',
        unit,actual,60. if unit=='%' else .60,method='EN308:2022-dry-component',
        product_model='Test exchanger',balanced_airflow=True,nominal_flow_m3_h=400.,
        tested_flow_m3_h=200.,efficiency=.65)
    assert rating.issue(criterion) is None
    criterion.equipment_rating.tested_flow_m3_h=400.
    assert '50 %' in rating.issue(criterion)
    criterion.equipment_rating=None
    assert 'samotného výměníku' in rating.issue(criterion)


def seasonal_criterion(actual, unit='1', **overrides):
    data=dict(method='CZ264:2024-replacement-seasonal-generation-balance',branch='heating',
        services='heating',carrier='gas',input_basis='gross_calorific_value',
        season_input_kwh=1000.,season_heat_output_kwh=760.,
        fuel_hhv_lhv_ratio=1.10,fuel_conversion_basis=BASIS)
    data.update(overrides)
    return criterion_with_rating('replacement_seasonal_heat_generation_efficiency',unit,actual,
        80. if unit=='%' else .80,**data)


@pytest.mark.parametrize('unit,actual',[('1',.836),('%',83.6)])
def test_seasonal_generator_efficiency_converts_hhv_input_to_lhv_once(unit,actual):
    criterion=seasonal_criterion(actual,unit)
    assert criterion.equipment_rating.efficiency()==pytest.approx(.836)
    assert rating.issue(criterion) is None
    criterion.actual=76. if unit=='%' else .76
    assert 'neodpovídá bilanci' in rating.issue(criterion)
    criterion.actual=91.96 if unit=='%' else .9196
    assert 'neodpovídá bilanci' in rating.issue(criterion)
    with pytest.raises(ValueError,match='Pouze převod'):
        seasonal_criterion(actual,unit,input_basis='net_calorific_value')


def test_seasonal_generator_requires_selected_model_source_and_service():
    criterion=seasonal_criterion(.836)
    witness=criterion.equipment_rating
    configuration=dict(zones={'room':{'heating_enabled':True,'cooling_enabled':False}},
        heating=dict(kind='boiler',carrier='gas',performance=.836,fuel_energy_basis='net_calorific_value'),
        hot_water=dict(enabled=False))
    assert rating.seasonal_generator_issue(witness,configuration) is None
    configuration['heating'].update(performance=.76,fuel_energy_basis='gross_calorific_value',fuel_hhv_lhv_ratio=1.10)
    assert rating.seasonal_generator_issue(witness,configuration) is None
    configuration['heating']['performance']=.78
    assert 'souhrnnou účinností' in rating.seasonal_generator_issue(witness,configuration)
    witness.services='heating_and_dhw'
    assert 'službám' in rating.seasonal_generator_issue(witness,configuration)


def test_seasonal_electric_resistance_is_kept_separate_from_heat_pump_or_fuel():
    criterion=seasonal_criterion(.97,carrier='electricity',input_basis='electricity',
        season_heat_output_kwh=970.,fuel_hhv_lhv_ratio=None,fuel_conversion_basis=None)
    configuration=dict(zones={'room':{'heating_enabled':True,'cooling_enabled':False}},
        heating=dict(kind='resistance',carrier='electricity',performance=.97),
        hot_water=dict(enabled=False))
    assert rating.issue(criterion) is None
    assert rating.seasonal_generator_issue(criterion.equipment_rating,configuration) is None
    configuration['heating']['kind']='heat_pump'
    assert 'neodpovídá zdroji' in rating.seasonal_generator_issue(criterion.equipment_rating,configuration)
    with pytest.raises(ValueError,match='Výstup tepla'):
        seasonal_criterion(1.01,carrier='electricity',input_basis='electricity',
            season_heat_output_kwh=1010.,fuel_hhv_lhv_ratio=None,fuel_conversion_basis=None)


def test_seasonal_heat_efficiency_at_exact_legal_limit_passes_without_rounding():
    criterion=seasonal_criterion(.8,input_basis='net_calorific_value',season_heat_output_kwh=800.,
        fuel_hhv_lhv_ratio=None,fuel_conversion_basis=None)
    assert rating.issue(criterion) is None
    criterion.equipment_rating.season_heat_output_kwh=799.99999999
    assert 'opačných stranách' in rating.issue(criterion)


@pytest.mark.parametrize('unit,actual,minimum',[('1',1.03,1.03),('%',103.,103.)])
def test_added_gas_source_uses_checked_a4_row_and_model_nameplate(unit,actual,minimum):
    criterion=criterion_with_rating('added_seasonal_heat_generation_efficiency',unit,actual,minimum,
        method='CZ264:2024-added-gas-boiler-CSN730331-A4',branch='heating',services='heating',
        carrier='gas',input_basis='net_calorific_value',season_input_kwh=1000.,season_heat_output_kwh=1030.,
        installation_basis=BASIS,boiler=dict(source_basis=BASIS,fuel='natural_gas',
            kind='condensing_modulating',services='heating_only',nominal_output_kw=35.,
            efficiency_basis='net_calorific_value'))
    cfg=dict(zones={'room':{'heating_enabled':True,'cooling_enabled':False}},
        heating=dict(kind='boiler',carrier='gas',performance=1.03,fuel_energy_basis='net_calorific_value'),
        hot_water=dict(enabled=False),document_data=dict(equipment_metadata=dict(generators=[
            dict(branch='heating',source_id=None,nominal_output_kw=35.)])))
    witness=criterion.equipment_rating
    assert rating.issue(criterion) is None
    assert rating.seasonal_generator_issue(witness,cfg) is None
    assert binding.SYSTEM_LIMITS[criterion.indicator][0]==minimum/(100 if unit=='%' else 1)
    cfg['document_data']['equipment_metadata']['generators'][0]['nominal_output_kw']=36.
    assert 'Jmenovitý výkon' in rating.seasonal_generator_issue(witness,cfg)
    changed=criterion.model_dump(mode='json')
    changed['equipment_rating']['boiler']['nominal_output_kw']=35.01
    with pytest.raises(ValueError,match='35'):
        r.ChangedSystemCriterion.model_validate(changed)

    criterion.indicator='replacement_seasonal_heat_generation_efficiency'
    assert rating.issue(criterion)


def test_added_gas_reference_cannot_be_replaced_by_80_percent(monkeypatch):
    from test_penb_assessment import service_fixture
    cfg, _, _ = service_fixture()
    cfg.heating.performance=1.02
    cfg.heating.fuel_energy_basis='net_calorific_value'
    cfg.heating.kind='boiler'
    cfg.heating.carrier='gas'
    boiler=dict(source_basis=BASIS,fuel='natural_gas',kind='condensing_modulating',
        services='heating_only',nominal_output_kw=28.,efficiency_basis='net_calorific_value')
    installed=dict(method='CZ264:2024-added-gas-boiler-CSN730331-A4',branch='heating',
        services='heating',carrier='gas',input_basis='net_calorific_value',season_input_kwh=1000.,
        season_heat_output_kwh=1020.,installation_basis=BASIS,boiler=boiler)
    changed=components()
    changed.update(changed_element_ids=[],elements=[])
    changed['systems'][0]['criteria']=[criterion_with_rating(
        'added_seasonal_heat_generation_efficiency','1',1.02,1.03,**installed).model_dump(mode='json')]
    cfg.requirement_route=route(changed_requirements=changed)
    monkeypatch.setattr(rating,'_known_nameplate',lambda *_:{'value':28.})
    monkeypatch.setattr(binding,'_original_sources',lambda *_:[])
    compiled=dict(envelope=[],actual=SimpleNamespace(zones=[],partitions=[]))
    assert binding.reasons(cfg,compiled,{},object())==[]
    rows=r.calculate(cfg.requirement_route,indicators(2,2,2))['branches'][2]
    assert not rows['satisfied']
    cfg.requirement_route.changed_requirements.systems[0].criteria[0].reference_minimum=.80
    assert 'referenční mez' in binding.reasons(cfg,compiled,{},object())[0]


@pytest.mark.parametrize('branch,uses',[
    ('heating_supply',('heating',)),
    ('dedicated_dhw_supply',('dhw',)),
    ('shared_heating_dhw_supply',('heating','dhw')),
])
def test_seasonal_rating_reconciles_real_hourly_boiler_dispatch(branch,uses):
    from backend import penb_shared_supply, penb_systems
    from backend.penb_assessment_models import HeatingSupply
    from test_penb_assessment import service_fixture
    from test_penb_boiler import equipment, source as heating_boiler

    cfg, services, thermal = service_fixture()
    if branch=='heating_supply':
        cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
            common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',
            sources=[heating_boiler()])
    else:
        temperatures=dict(source_basis=BASIS,mean_water_c=60.,return_water_c=50.,ambient_c=20.)
        plant=penb_shared_supply.Supply(method='declared_performance_shared_time_budget',
            service_priority='dhw_first',source_basis=BASIS,sources=[dict(id='boiler',kind='boiler',
            carrier='gas',source_basis=BASIS,performance_basis='gross_calorific_value',heating_performance=1.,
            dhw_performance=1.,heating_available_kw=8. if 'heating' in uses else 0.,dhw_available_kw=4.,
            available_hours=1.,auxiliary_active_w=0.,auxiliary_standby_w=0.,
            standby_heating_fraction=.5 if 'heating' in uses else 0.,boiler=dict(
                equipment=equipment(),heating=temperatures,dhw=temperatures,standby=temperatures,
                recoverable_zone_id='z'))])
        setattr(cfg,branch,plant)
        cfg.hot_water.enabled=True
        cfg.hot_water.storage_l=0.
        cfg.hot_water.pipe_length_m=0.
        services['zones']['z']['dhw_l']=[3600/(4.18*(cfg.hot_water.hot_c-cfg.hot_water.cold_c))]*8760
    # Include hot standby hours and ensure the annual indicator includes
    # their fuel even though they have no useful output.
    for hour in thermal['hourly'][4380:]:
        hour['zones']['z']['power_w']=0.
    if 'dhw' in uses:
        services['zones']['z']['dhw_l'][4380:]=[0.]*4380
    systems=penb_systems.calculate(thermal,services,cfg)
    rows=[systems[use+'_source_dispatch']['sources'][0] for use in uses]
    gross=sum(row['equipment_calculation']['annual_flows_kwh']['fuel_input_hhv_kwh'] for row in rows)
    heat=sum(row['equipment_calculation']['annual_flows_kwh']['output_kwh'] for row in rows)
    assert sum(row['equipment_calculation']['standby_without_heating_kwh'] for row in rows)>0
    criterion=seasonal_criterion(heat*1.11/gross,branch=branch,source_id='boiler',
        services='heating_and_dhw' if len(uses)==2 else uses[0],season_input_kwh=gross,
        season_heat_output_kwh=heat,fuel_hhv_lhv_ratio=1.11)
    witness=criterion.equipment_rating
    assert rating.issue(criterion) is None
    assert rating.seasonal_generator_issue(witness,cfg,calculated_systems=systems) is None
    witness.season_heat_output_kwh*=.99
    assert 'liší od výstupu' in rating.seasonal_generator_issue(witness,cfg,calculated_systems=systems)
    witness.season_heat_output_kwh=heat
    rows[0]['fuel_basis_audit']['fuel_hhv_lhv_ratio']=1.12
    assert 'hodinová bilance' in rating.seasonal_generator_issue(witness,cfg,calculated_systems=systems)
