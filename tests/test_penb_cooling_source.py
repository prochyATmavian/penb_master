"""Source binding and cooling ledgers for the three independent building roles.

Regenerate the reference fixture from its retained inputs if the thermal
solver revision changed. Expected electrical conversion is computed separately.
"""
from copy import deepcopy
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path

import pytest

from backend import penb,source_data,store,epb_building
from backend import penb_cooling_source as intake
from backend.models import Document,Room
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from backend.penb_requirements import Route
from test_penb_cooling_acceptance import average_evidence,basis

LEGACY_FROZEN=Path(__file__).resolve().parents[1]/'artifacts/penb-remaining-methods-2026-10-28/cooling'
FROZEN=LEGACY_FROZEN/'intake/current-compiler'
LEGACY_SHA={
 'configuration.json':'ca6745d5c9bd107d52c9b1e0f117979d44c7ed079c56ad449394115cf6a0f371',
 'actual-case.json.gz':'e0479b27f327ca2027ce273c8afbc726392672919d9ea4a100fc49518fc71e01',
 'actual-thermal.json.gz':'6e5fcce9ecacf9fbc9d282dd032963b6f47ddf9a6a23f7cc3f532ccca110e28f',
 'actual-systems.json.gz':'cb4b329657b79b35a43e85a70f432873a1d0077758a877f7389a8d149fa1f8cd',
 'actual-services.json.gz':'88f9c1060efb7350cc0d0ba6a340309e04250b528f3aedba32b5ebf6662561ea',
 'reference-case.json.gz':'63fd977a744c7146513c7153b846e43a97aa61442f561e4645e47dca63212b8f',
 'reference-thermal.json.gz':'9ad2c0c50284c2ee477afc8efcd739576d437c9aea68818596c2069a0189692f',
 'reference-systems.json.gz':'726670cb63a3c60e281973354212eaf563ec3c8e2531f67b11c53cd6fce59e4d',
 'reference-services.json.gz':'88f9c1060efb7350cc0d0ba6a340309e04250b528f3aedba32b5ebf6662561ea',
 'reference_requirement-case.json.gz':'6124b44235823df17442ada193a0a920657a421015c9daf85565f43cc5773528',
 'reference_requirement-thermal.json.gz':'bb18738099eef91e78e75dd7e5cc9fb0e84c209789a531d69bb00a3fd9d69c8a',
 'reference_requirement-systems.json.gz':'e1c0148122d7a326816c7ee5176033dd746e302b9e5d4446c86cc61d5167ac9f',
 'reference_requirement-services.json.gz':'88f9c1060efb7350cc0d0ba6a340309e04250b528f3aedba32b5ebf6662561ea',
}
LOCATOR='Synthetic reviewed technical record, page1: equipment, common mean-power period and all auxiliary categories'


def load_legacy(name):
    raw=(LEGACY_FROZEN/name).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==LEGACY_SHA[name]
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def load_frozen(name):
    manifest=json.loads((FROZEN/'manifest.json').read_text())
    raw=(FROZEN/name).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==manifest['file_sha256'][name]
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


@pytest.fixture(scope='session')
def frozen_cases():
    from backend import penb_systems

    names = ('actual', 'reference', 'reference_requirement')
    if any(load_frozen(key+'-thermal.json.gz')['implementation_sha256'] != epb_building.IMPLEMENTATION_SHA256
           for key in names):
        # Never stamp archived results with a new solver hash. The original
        # archive remains immutable and all three roles are freshly compiled.
        doc = Document.model_validate(load_frozen('source-document.json'))
        cfg = Assessment.model_validate(load_frozen('configuration.json'))
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(store, 'DATA', FROZEN/'isolated-source-data')
            compiled = compile_project(doc, cfg)
        current, _ = intake._current_cases(cfg, compiled, ['actual', 'classification', 'requirement'])
        cases = {}
        for key, purpose in zip(names, (None, 'classification', 'requirement'), strict=True):
            physical = current[key]
            thermal = epb_building.calculate(physical, include_hourly=True)
            systems = penb_systems.calculate(thermal, compiled['services'], cfg,
                reference=purpose is not None, reference_purpose=purpose)
            cases[key] = dict(physical_input=physical, thermal=thermal, systems=systems,
                              services=compiled['services'])
        return cases
    cases={}
    for key in names:
        case=epb_building.Building.model_validate(load_frozen(key+'-case.json.gz'))
        thermal=load_frozen(key+'-thermal.json.gz')
        assert thermal['input_sha256']==hashlib.sha256(case.model_dump_json().encode()).hexdigest()
        assert thermal['implementation_sha256']==epb_building.IMPLEMENTATION_SHA256
        cases[key]=dict(physical_input=case,thermal=thermal,
            systems=load_frozen(key+'-systems.json.gz'),services=load_frozen(key+'-services.json.gz'))
    return cases


@pytest.fixture(autouse=True)
def forbid_new_annual(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail('Cooling intake tests must not run a new thermal annual simulation.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)


def rebind_actual_source(raw,sha):
    """Fixture declarations use one real registered technical-report page."""
    bases=[raw['input_basis'],raw['contexts']['actual']['source_basis']]
    for part in ('actual','losses','average_factor_A25'):
        if raw.get(part):bases.extend(v for k,v in raw[part].items() if k.endswith('_basis'))
    if raw.get('auxiliary_boundary_A26'):
        bases.append(raw['auxiliary_boundary_A26']['source_basis'])
        for row in raw['auxiliary_boundary_A26']['categories']:
            bases.extend(v for k,v in row.items() if k.endswith('_basis'))
    for item in bases:
        item['sha256']=sha;item['locator']=LOCATOR


@pytest.fixture
def make(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    def build(*,mutate=None,source=True,record=True,extra_input=False,two_zones=False,route=None,configuration_seed=None):
        cfg=Assessment.model_validate(deepcopy(configuration_seed) if configuration_seed is not None else load_frozen('configuration.json'))
        if route:
            cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',
                source_basis=basis('declared-'+route),purpose=route,exemptions_claimed=False)
            cfg.requirement_reference_regime=None
        rooms=[Room(id='Z1',name='Synthetic current cooling room',height=2.7,
            polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors')]
        if two_zones:
            rooms.append(Room(id='Z2',name='Other source zone',height=2.7,
                polygon=[(20,0),(25,0),(25,4),(20,4)],floor_boundary='outdoors'))
            cfg.zones['Z2']=cfg.zones['Z1'].model_copy(deep=True)
        doc=Document(id='cooling-input-fixture',name='Synthetic public cooling input',rooms=rooms)
        path=tmp_path/'evidence'/doc.id/'technical'/'cooling.txt'
        path.parent.mkdir(parents=True,exist_ok=True)
        raw_source=(b'SYNTHETIC cooling technical record; equipment one-electric-compressor.\n'
            b'Mean useful generator output9.77kW and electrical input2.5kW, same typical conditions and1500h period.\n'
            b'Inside distribution0.90 and emission0.86. Internal condenser cooling200W for1000h included in generator input.\n'
            b'Other three A26 categories: external,0W and0h. Sensible only, no coils/free cooling/mixed sources.\n')
        path.write_bytes(raw_source)
        sha=hashlib.sha256(raw_source).hexdigest()
        doc.evidence=[dict(id='technical',filename='cooling.txt',kind='document',pages=1,sha256=sha)]
        facts=average_evidence().model_dump(mode='json')
        rebind_actual_source(facts,sha)
        if mutate:mutate(doc,cfg,facts)
        value=dict(installed=True,component_evidence=facts,calculation=dict(
            cooling_eer=cfg.cooling_eer,cooling_distribution=cfg.cooling_distribution,cooling_emission=cfg.cooling_emission))
        item=penb.Input(key='cooling',status='documented',basis='document',value=value,
            source_refs=[dict(asset_id='technical',page=1)],source_note='Synthetic reviewed current technical cooling source.',
            uncertainty='Synthetic test only; no authentic physical equipment claim.',
            next_action='Compare current mean-power and auxiliary boundaries with the component.',availability='available')
        inputs=[item]
        if extra_input:
            inputs.append(penb.Input(key='climate',status='unknown',value=None,
                source_note='Unrelated climate input deliberately remains unknown in this intake fixture.',
                uncertainty='Separate input for pointer-index test only.',next_action='Complete climate intake independently.'))
        doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=inputs,goal_enabled=True))
        index=next(i for i,r in enumerate(doc.penb['inputs']) if r['key']=='cooling')
        target=f'/penb/inputs/{index}/value/component_evidence'
        fact_id='cooling-component' if record else 'generic-intake-note'
        doc=source_data.record(doc,source_data.Record(revision=doc.revision,
                facts=[dict(id=fact_id,subject='Current single-zone cooling service and mean powers',
                    property=intake.PROPERTY if record else 'generic.intake_note',status='documented',value=facts,unit=intake.UNIT,
                    scope='elements',element_ids=['Z1'],targets=[target],disposition='use',
                    source_refs=[dict(asset_id='technical',page=1,locator=LOCATOR,method='text')],
                    note='Synthetic exact technical input record; only the named cooling property is a component fact.')],
                pages=[dict(asset_id='technical',page=1,status='extracted',method='text',fact_ids=[fact_id],
                    note='Synthetic mean output/input, common period and all four auxiliary categories reviewed.')]))
        compiled=compile_project(doc,cfg)
        if not source:path.unlink()
        return doc,cfg,compiled,path
    return build


def check(data,cases=None,*,document=True):
    doc,cfg,compiled,_=data
    return intake.evaluate(cfg,compiled,cases,doc if document else None)


def test_public_record_compiler_preview_binds_actual_bases_without_result_pass(make):
    data=make(extra_input=True)
    row=check(data)
    assert row['input_binding_verified'] and row['source_basis_binding_verified']
    assert row['configuration_factor_mapping_verified']
    assert row['public_input_target']=='/penb/inputs/1/value/component_evidence'
    assert len(row['actual_source_basis_bindings'])==27
    assert row['phase']=='inputs' and not row['results_checked']
    assert not row['normative_cooling_method_accepted'] and row['accepted_scope_sha256'] is None
    assert all(r['category']=='calculation_result' for r in row['requests'])
    assert not row['can_issue']
    entry=next(r for r in data[0].penb['inputs'] if r['key']=='cooling')
    assert entry['availability']=='available'
    assert data[0].penb['input_bindings']['cooling']==penb.binding(data[0],entry)


def test_three_main_roles_are_reaudited_from_physical_input_and_fallback_services(make,frozen_cases):
    data=make();cases={key:{k:v for k,v in row.items() if k!='services'} for key,row in frozen_cases.items()}
    row=check(data,cases)
    assert row['normative_cooling_method_accepted'] and row['results_checked']
    assert row['current_case_binding_verified']
    assert all(r['services_fallback_used'] for r in row['current_result_case_bindings'].values())
    assert row['status']=='verified_component_for_declared_scope'
    assert len(row['accepted_scope_sha256'])==64
    for role,key in [('actual','actual'),('classification','reference'),('requirement','reference_requirement')]:
        got=row['component_review']['actual'] if role=='actual' else row['component_review']['references'][role]
        q=sum((max(Fraction(0),-Fraction(str(h['zones']['Z1']['power_w']))/1000)
            for h in cases[key]['thermal']['hourly']),Fraction(0))
        divisor=(Fraction(86,100)*Fraction(90,100)*Fraction(3908,1000) if role=='actual'
            else Fraction(85,100)*Fraction(85,100)*Fraction(27,10))
        expected=Fraction(0) if role!='actual' and data[1].zones['Z1'].residential else q/divisor
        assert got['generator_electricity_kwh']==pytest.approx(float(expected),abs=1e-8)
    assert not row['heat_balance_of_room_verified'] and not row['whole_reference_verified']
    assert not row['whole_building_methods_accepted'] and not row['can_issue']


def test_normative_reference_and_calendar_bases_do_not_need_fictitious_assets(make):
    data=make();row=check(data)
    assert row['input_binding_verified']
    assert row['normative_calendar_and_reference_bases_not_authenticated_as_building_assets']
    assert {r['id'] for r in data[0].evidence}=={'technical'}
    assert not any('calendar' in b['path'] or 'classification' in b['path'] for b in row['actual_source_basis_bindings'])


@pytest.mark.parametrize('which',['missing_fact','missing_file','changed_bytes','wrong_property','wrong_target','wrong_public_binding','stale_document','stale_configuration'])
def test_current_source_context_cannot_be_replaced_by_cached_pass_flags(make,which):
    data=make(record=which!='missing_fact',source=which!='missing_file')
    doc,cfg,compiled,path=data
    compiled['cooling_acceptance']={'normative_cooling_method_accepted':True,'source_basis_binding_verified':True}
    if which=='changed_bytes':path.write_text('Different current source bytes.')
    elif which=='wrong_property':doc.source_data['facts'][0]['property']='wrong.cooling'
    elif which=='wrong_target':doc.source_data['facts'][0]['targets']=['/penb/inputs/0/value']
    elif which=='wrong_public_binding':doc.penb['input_bindings']['cooling']='a'*64
    elif which=='stale_document':doc.revision+=1
    elif which=='stale_configuration':cfg.cooling_eer+=.1
    row=check(data)
    assert not row['input_binding_verified']
    assert not row['normative_cooling_method_accepted'] and row['requests']


@pytest.mark.parametrize('path',[
    ('actual','factor_basis'),('average_factor_A25','average_electric_input_basis'),
    ('auxiliary_boundary_A26','categories',0,'power_basis')])
def test_actual_basis_requires_the_registered_hash_and_exact_page_locator(make,path):
    def mutate(doc,cfg,raw):
        value=raw
        for field in path:value=value[field]
        value['sha256']='a'*64
    row=check(make(mutate=mutate))
    assert not row['source_basis_binding_verified']
    assert any(r.startswith('actual_cooling_basis_not_bound_to_source:') for r in row['binding_reasons'])


def test_actual_basis_wrong_locator_is_not_authenticated_by_hash_alone(make):
    def mutate(doc,cfg,raw):raw['actual']['equipment_basis']['locator']='Different unsourced page locator'
    assert not check(make(mutate=mutate))['input_binding_verified']


def test_public_factor_conflict_is_not_hidden_by_a_separately_supplied_configuration(make,frozen_cases):
    doc,cfg,_,path=make()
    entry=next(r for r in doc.penb['inputs'] if r['key']=='cooling')
    entry['value']['calculation']['cooling_distribution']=.85
    # Current geometry/config identities alone do not resolve contradictory
    # public calculation operands versus the recorded component's .90 fact.
    compiled=compile_project(doc,cfg)
    row=check((doc,cfg,compiled,path),frozen_cases)
    assert not row['input_binding_verified'] and not row['normative_cooling_method_accepted']
    assert 'public_cooling_factor_configuration_conflict:cooling_distribution' in row['binding_reasons']


def test_public_explicit_absence_cannot_hide_an_active_source_and_physical_cooling_service(make,frozen_cases):
    doc,cfg,_,path=make()
    entry=next(r for r in doc.penb['inputs'] if r['key']=='cooling')
    entry['value']['installed']=False
    compiled=compile_project(doc,cfg)
    row=check((doc,cfg,compiled,path),frozen_cases)
    assert not row['input_binding_verified'] and not row['normative_cooling_method_accepted']
    assert 'public_cooling_explicitly_absent_conflicts_with_active_service' in row['binding_reasons']


def test_optional_installed_flag_is_not_required_when_complete_current_component_fact_exists(make,frozen_cases):
    doc,cfg,_,path=make()
    next(r for r in doc.penb['inputs'] if r['key']=='cooling')['value'].pop('installed')
    compiled=compile_project(doc,cfg)
    row=check((doc,cfg,compiled,path),frozen_cases)
    assert row['input_binding_verified'] and row['current_case_binding_verified']
    assert row['normative_cooling_method_accepted']


def test_missing_A25_A26_is_actionable_building_information(make):
    def mutate(doc,cfg,raw):
        raw.pop('average_factor_A25');raw.pop('auxiliary_boundary_A26')
    row=check(make(mutate=mutate))
    assert not row['input_binding_verified']
    assert {'cooling_mean_output_input_required','cooling_mean_period_required','cooling_auxiliary_ownership_required'}<={r['code'] for r in row['requests']}
    assert all(r['category']=='building_input' for r in row['requests'])
    assert row['selected_A25_A26_input'] is None
    assert 'actual_seasonal_EER_national_selection_pending' not in repr(row['reasons'])


@pytest.mark.parametrize('change',['external_aux','wrong_ratio','outside_distribution','nominal_SEER','approval_flag'])
def test_scope_and_mean_boundary_conflicts_are_not_silently_accepted(make,change):
    def mutate(doc,cfg,raw):
        if change=='external_aux':
            row=raw['auxiliary_boundary_A26']['categories'][0];row['average_power_w']=10.;row['operating_hours']=1000.
        elif change=='wrong_ratio':raw['average_factor_A25']['average_cooling_output_kw']=8.
        elif change=='outside_distribution':raw['losses']['distribution_boundary']='outside_system_boundary'
        elif change=='nominal_SEER':raw['average_factor_A25']['power_source_kind']='nominal_catalogue_point'
        else:raw['normative_cooling_method_accepted']=True
    row=check(make(mutate=mutate))
    assert not row['input_binding_verified'] and not row['normative_cooling_method_accepted']
    if change in ('external_aux','outside_distribution'):
        assert row['status']=='method_evidence_missing'
        assert any(r['category']=='method_scope' for r in row['requests'])


@pytest.mark.parametrize('field',['room_service','humidity_control','active_supply_air_cooling_coils','free_cooling','other_cooling_sources'])
def test_declared_broader_cooling_service_stays_outside_scope(make,field):
    def mutate(doc,cfg,raw):raw['actual'][field]='unsupported_present_service'
    row=check(make(mutate=mutate))
    assert row['status']=='method_evidence_missing'
    assert any(r['code']=='cooling_declared_service_outside_scope' for r in row['requests'])
    assert not row['normative_cooling_method_accepted']


def test_postPV_composition_is_an_explicit_method_scope_not_a_missing_mean_power(make):
    def mutate(doc,cfg,raw):cfg.pv.capacity_kwp=1.
    row=check(make(mutate=mutate))
    assert row['status']=='method_evidence_missing'
    assert any(r['code']=='cooling_postPV_composition_outside_scope' for r in row['requests'])
    assert not row['normative_cooling_method_accepted']


def test_cooling_electricity_is_bound_before_and_after_hourly_pv_export(make):
    import math
    from backend import penb_systems, penb_hourly
    from test_penb_pv_export_project import evidence
    from test_penb_pv15316_integration import selected_pv
    from test_penb_solar_acceptance import _context

    _, solar_cfg, _, _ = _context()

    def add_pv(doc, cfg, raw):
        cfg.pv = selected_pv()
        cfg.pv.azimuth_deg = solar_cfg.pv.azimuth_deg
        cfg.pv.tilt_deg = solar_cfg.pv.tilt_deg
        cfg.pv.grid_export_evidence = evidence()
        cfg.solar_perez = solar_cfg.solar_perez
        cfg.solar_transposition = solar_cfg.solar_transposition

    data = make(mutate=add_pv)
    _, cfg, compiled, _ = data
    cases = {}
    physical_cases, _ = intake._current_cases(cfg, compiled, ['actual', 'classification', 'requirement'])
    for key, physical in physical_cases.items():
        purpose = {'actual': None, 'reference': 'classification',
                   'reference_requirement': 'requirement'}[key]
        zone, = physical.zones
        powers = [-1000. if hour.cooling_enabled and 8 <= hour.hour_ending <= 19 else 0.
                  for hour in zone.hours[744:]]
        assert len(powers) == 8760 and any(powers)
        need = -math.fsum(powers) / 1000.
        start = 0
        monthly = []
        for month, count in enumerate(penb_hourly.MONTH_HOURS, 1):
            monthly.append(dict(month=month, cooling_need_kwh=-math.fsum(powers[start:start+count]) / 1000.))
            start += count
        # Prescribed thermal loads isolate the real systems/PV computation.
        thermal = dict(engine=epb_building.VERSION, implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
            input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
            hours_calculated=8760, warmup_hours=744,
            annual_cooling_need_kwh=need, zones=[dict(id=zone.id, annual_cooling_need_kwh=need)],
            monthly=monthly, hourly=[dict(zones={zone.id: dict(power_w=power)}) for power in powers])
        systems = penb_systems.calculate(thermal, compiled['services'], cfg,
            reference=purpose is not None, reference_purpose=purpose)
        cases[key] = dict(physical_input=physical, thermal=thermal, systems=systems, services=compiled['services'])
    row = check(data, cases)
    assert row['normative_cooling_method_accepted'], row['reasons']
    assert row['photovoltaic_handoff_sha256']
    systems = cases['actual']['systems']
    onsite = row['component_review']['actual']['cooling_electricity_from_onsite_pv_kwh']
    assert onsite > 0.
    assert onsite == pytest.approx(systems['carrier_end_uses_kwh']['onsite_solar']['cooling'])
    assert onsite + systems['carrier_end_uses_kwh']['electricity']['cooling'] == pytest.approx(
        systems['end_uses']['cooling'])
    # Preserve the annual total while shifting a single hour's pre-PV load.
    load = systems['photovoltaic_accounting']['input']['epb_electricity_kwh']['cooling']
    on = next(i for i, value in enumerate(load) if value > 1e-4)
    other = next(i for i, value in enumerate(load) if i != on and value > 1e-4)
    load[on] += 1e-4
    load[other] -= 1e-4
    changed = check(data, cases)
    assert not changed['normative_cooling_method_accepted']
    assert 'pre-PV cooling hour' in changed['component_review']['actual']['reason']


def test_multiple_zones_are_explicitly_outside_the_selected_component(make):
    row=check(make(two_zones=True))
    assert not row['input_binding_verified']
    assert any(r['category']=='method_scope' for r in row['requests'])


def test_no_actual_cooling_adds_no_unused_input_gate(make):
    data=make()
    doc,cfg,compiled,_=data
    cfg.zones['Z1'].cooling_enabled=False
    compiled=compile_project(doc,cfg)
    row=intake.evaluate(cfg,compiled,source_document=None)
    assert row['status']=='not_applicable' and row['requests']==[]


@pytest.mark.parametrize('role',['reference','reference_requirement'])
def test_missing_required_result_role_is_not_replaced_by_actual(make,frozen_cases,role):
    row=check(make(),{k:v for k,v in frozen_cases.items() if k!=role})
    assert row['input_binding_verified']
    assert not row['results_checked'] and not row['normative_cooling_method_accepted']
    assert any(r['category']=='calculation_result' for r in row['requests'])


def test_inactive_requirement_role_adds_no_unused_result_gate(make,frozen_cases):
    data=make(route='existing_sale_or_rent')
    row=check(data,{k:v for k,v in frozen_cases.items() if k!='reference_requirement'})
    assert row['required_roles']==['actual','classification']
    # This route change leaves actual and classification physical inputs
    # exactly identical, as confirmed by fresh compiler/reference binding.
    # The unused requirement is omitted without retargeting any thermal hash.
    assert row['normative_cooling_method_accepted']
    assert row['current_case_binding_verified']
    assert all(r['expected_input_sha256']==r['supplied_input_sha256']
        for r in row['current_result_case_bindings'].values())
    assert row['component_review']['references']['requirement']['status']=='not_applicable'
    assert not any(r.get('role')=='reference_requirement' for r in row['requests'])


@pytest.mark.parametrize('change',['bad_own_services','empty_own_services','partial_own_services','conflicting_case_alias','changed_hour','missing_thermal','wrong_native_hash'])
def test_bad_current_role_is_not_masked_by_fallback_or_saved_receipts(make,frozen_cases,change):
    cases=deepcopy(frozen_cases)
    item=cases['actual']
    if change=='bad_own_services':item['services']=None
    elif change=='empty_own_services':item['services']={}
    elif change=='partial_own_services':item['services']={'zones':{'Z1':{'residential':True}}}
    elif change=='conflicting_case_alias':
        item['case']=item['physical_input'].model_copy(deep=True);item['case'].name+=' different alias'
    elif change=='changed_hour':item['systems']['hourly'][0]['cooling_kwh']+=.1
    elif change=='missing_thermal':item.pop('thermal')
    else:item['thermal']['input_sha256']='f'*64
    item['cooling_acceptance']={'normative_cooling_method_accepted':True}
    row=check(make(),cases)
    assert not row['normative_cooling_method_accepted']


def test_old_manually_modified_36_33_30_degree_cases_are_not_current_source_results(make):
    cases={key:dict(physical_input=epb_building.Building.model_validate(load_legacy(key+'-case.json.gz')),
        thermal=load_legacy(key+'-thermal.json.gz'),systems=load_legacy(key+'-systems.json.gz'),
        services=load_legacy(key+'-services.json.gz')) for key in ('actual','reference','reference_requirement')}
    row=check(make(),cases)
    assert row['input_binding_verified'] and not row['current_case_binding_verified']
    assert not row['normative_cooling_method_accepted']
    assert all(not item['matches_current_input'] for item in row['current_result_case_bindings'].values())


@pytest.mark.parametrize('role',['actual','reference','reference_requirement'])
def test_current_geometry_and_each_reference_case_are_independent_authorities(make,frozen_cases,role):
    cases=deepcopy(frozen_cases)
    cases[role]['physical_input'].name+=' stale or substituted case'
    row=check(make(),cases)
    assert not row['current_case_binding_verified']
    assert not row['normative_cooling_method_accepted']
    assert not row['current_result_case_bindings'][role]['matches_current_input']


def test_current_document_geometry_cannot_use_a_previous_result_even_with_valid_device_fact(make,frozen_cases):
    def mutate(doc,cfg,raw):doc.rooms[0].height=3.2
    row=check(make(mutate=mutate),frozen_cases)
    assert row['input_binding_verified']
    assert not row['current_case_binding_verified'] and not row['normative_cooling_method_accepted']


def test_nonres_combined_H_C_reference_is_a_method_limit_not_missing_device_data(make):
    def mutate(doc,cfg,raw):cfg.zones['Z1'].residential=False
    row=check(make(mutate=mutate))
    assert row['status']=='method_evidence_missing'
    assert any(r['code']=='cooling_nonres_separate_reference_H_C_method_required' and r['category']=='method_scope'
        for r in row['requests'])
    assert not row['normative_cooling_method_accepted']


@pytest.mark.parametrize('change',['reported_recovery','physical_gain_change','missing_recovery_ledger'])
def test_unaccepted_coupling_correction_cannot_be_hidden_under_current_input(make,frozen_cases,change):
    cases=deepcopy(frozen_cases)
    if change=='reported_recovery':cases['actual']['systems']['recoverable_zone_kwh']['Z1'][0]=.1
    elif change=='physical_gain_change':cases['actual']['physical_input'].zones[0].hours[744].internal_gains_w+=1.
    else:cases['actual']['systems'].pop('recoverable_zone_kwh')
    row=check(make(),cases)
    assert not row['current_case_binding_verified'] and not row['normative_cooling_method_accepted']


def test_returned_source_metadata_cannot_mutate_the_current_input_or_method(make,frozen_cases):
    data=make();before=data[0].model_dump_json()
    row=check(data,frozen_cases)
    row['source_fact']['source_refs'][0]['sha256']='a'*64
    row['component_review']['actual']['source_review'][0]['source']='Changed returned label'
    assert data[0].model_dump_json()==before
    assert intake.cooling.SOURCE_REVIEW[0]['source']!='Changed returned label'


def test_contract_has_no_public_approval_and_describes_real_source_targets():
    schema=intake.contract()
    assert schema['input_key']=='cooling' and not schema['public_approval_override']
    assert schema['source_fact']['property']=='penb.cooling_component'
    assert 'component_evidence' in schema['metadata_path']
    assert not schema['annual_solve'] and not schema['can_issue']
