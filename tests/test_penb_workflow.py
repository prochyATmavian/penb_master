"""Independent buildings, explicit data, unsupported methods and stale evidence."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import penb, penb_workflow as w, store, penb_climate
from backend.app import app
from backend.models import demo_document
from backend.penb_assessment_models import PreviewRequest
from backend import penb_assessment as a
from backend.penb_assessment_calc import verification_gaps
from penb_examples import candidate as synthetic_configuration
from test_penb import complete, declaration



def assert_engine_gaps_with_only_deferred_enex(rows):
    enex = [r for r in rows if r['id'] == 'enex']
    assert len(enex) == 1
    row = enex[0]
    assert {key: row[key] for key in ['scope', 'status', 'development_blocking', 'verification_status', 'responsibility']} == dict(
        scope='integration', status='deferred', development_blocking=False,
        verification_status='TODO_deferred_by_user', responsibility='integration_contract_and_validation')
    assert all('XSD' in row[key] for key in ['proposed_resolution', 'acceptance_criteria', 'dependency'])
    assert 'building_input_review' not in row['responsibility']
    assert all(r['scope'] == 'engine' for r in rows if r['id'] != 'enex')


def assert_shared_slab_fixture_missing_delineation_gap(rows,document):
    """Preserve the one real missing-source gap of this three-room fixture.

    A solved shared-ground operator does not document how its rooms should
    be delineated into thermal zones. Only the exact original fixture and
    its absent structured zoning fact are admitted here; every other gap
    still passes through the unchanged strict engine/ENEX assertion.
    """
    records=penb.input_map(document)
    zones=records['zones']['value']
    expected={'living','bedroom','study'}
    assert {r.id for r in document.rooms}==expected
    assert 'delineation' not in zones
    assert len(zones['assignments'])==3
    assert {r['zone_id'] for r in zones['assignments']}==expected
    assert set(zones['calculation']['zones'])==expected
    boundary=records['boundaries']['value']['calculation']
    assert not boundary['ground_slabs']
    assert set(boundary['ground_assemblies'])=={'whole'}
    assembly=boundary['ground_assemblies']['whole']
    assert assembly['method']=='ISO-13370:2017-slab-annex-E'
    assert set(assembly['rooms'])==expected
    building=[r for r in rows if r['scope']=='building_input']
    assert len(building)==1
    missing=building[0]
    assert missing['id']=='multizone_delineation'
    assert missing['status']=='unverified'
    assert missing['reason']==('Doložte konkrétní vstupy zónování: Doplňte úplná strukturovaná '
        'data místností a schodišť do zones.value.delineation.')
    assert_engine_gaps_with_only_deferred_enex([r for r in rows if r is not missing])
    return missing


@pytest.fixture(scope='module')
def shared_slab_gap_fixture():
    from backend import epb_building,penb_hourly,penb_assessment_calc
    from backend.penb_resolution import enrich
    from test_penb_ground_allocation import apply_test_assembly
    def forbidden(*args,**kwargs):
        raise AssertionError('Only source facts are needed for the assembly gap contract.')
    with pytest.MonkeyPatch.context() as patch:
        for module in [epb_building,penb_hourly,penb_assessment_calc]:
            patch.setattr(module,'calculate',forbidden)
        doc=apply_test_assembly(supplied(demo_document('assembly-gap-source-only')))
    rows=[enrich(dict(id='enex',scope='integration',status='deferred',development_blocking=False,
        verification_status='TODO_deferred_by_user',reason='Existing deferred integration TODO')),
        enrich(dict(id='systems',scope='engine',status='unverified',reason='An independently pending engine method')),
        enrich(dict(id='multizone_delineation',scope='building_input',status='unverified',
            reason='Doložte konkrétní vstupy zónování: Doplňte úplná strukturovaná data místností a schodišť do zones.value.delineation.'))]
    return doc,rows


def test_shared_slab_gap_contract_preserves_source_absence_and_existing_pending_items(shared_slab_gap_fixture):
    doc,rows=shared_slab_gap_fixture;before=doc.model_dump_json();original=copy.deepcopy(rows)
    observed=assert_shared_slab_fixture_missing_delineation_gap(rows,doc)
    assert observed is rows[-1]
    assert doc.model_dump_json()==before and rows==original
    with pytest.raises(AssertionError):assert_engine_gaps_with_only_deferred_enex(rows)


@pytest.mark.parametrize('mutation',[
    'different_id','different_scope','accepted_status','different_path','another_building_gap',
    'duplicate_gap','missing_gap','delineation_is_present','missing_room_assignment',
    'different_shared_slab','another_integration_gap','changed_ENEX_status',
])
def test_shared_slab_gap_contract_rejects_arbitrary_gaps_or_changed_source_facts(shared_slab_gap_fixture,mutation):
    source,original=shared_slab_gap_fixture;doc=source.model_copy(deep=True);rows=copy.deepcopy(original)
    missing=rows[-1]
    if mutation=='different_id':missing['id']='another_missing_building_fact'
    elif mutation=='different_scope':missing['scope']='engine'
    elif mutation=='accepted_status':missing['status']='verified'
    elif mutation=='different_path':missing['reason']=missing['reason'].replace('zones.value.delineation','opaque.value.layers')
    elif mutation=='another_building_gap':rows.append(dict(id='missing_wall',scope='building_input',status='unverified'))
    elif mutation=='duplicate_gap':rows.append(copy.deepcopy(missing))
    elif mutation=='missing_gap':rows.pop()
    elif mutation=='delineation_is_present':
        next(r for r in doc.penb['inputs'] if r['key']=='zones')['value']['delineation']={}
    elif mutation=='missing_room_assignment':
        next(r for r in doc.penb['inputs'] if r['key']=='zones')['value']['assignments'].pop()
    elif mutation=='different_shared_slab':
        value=next(r for r in doc.penb['inputs'] if r['key']=='boundaries')['value']['calculation']
        value['ground_assemblies']['other']=value['ground_assemblies'].pop('whole')
    elif mutation=='another_integration_gap':rows.append(dict(id='other_integration',scope='integration',status='unverified'))
    else:rows[0]['status']='verified'
    with pytest.raises(AssertionError):assert_shared_slab_fixture_missing_delineation_gap(rows,doc)


def test_deferred_enex_resolution_preserves_status_and_does_not_request_building_inputs():
    from backend.penb_resolution import enrich
    gap = dict(id='enex', scope='integration', status='deferred', development_blocking=False,
               verification_status='TODO_deferred_by_user', reason='Existing deferred integration TODO')
    before = copy.deepcopy(gap)
    actual = enrich(gap)
    assert gap == before
    assert {key: actual[key] for key in before} == before
    assert_engine_gaps_with_only_deferred_enex([actual])
    engine = enrich(dict(id='systems', scope='engine', status='unverified', reason='Used system method'))
    assert engine['scope'] == 'engine' and engine['status'] == 'unverified'
    assert engine['responsibility'] == 'module_implementation_and_validation'
    building = enrich(dict(id='parameters.opaque', scope='building_input', status='unverified', reason='Missing U'))
    assert building['responsibility'] == 'building_input_review'

def supplied(doc, *, address='SYNTHETIC Prague office', profile='Adm1', residential=False):
    cfg=synthetic_configuration(doc)
    cfg.address=address;cfg.energy_reference_area_m2=90
    for use in cfg.zones.values(): use.profile_id=profile;use.residential=residential
    cfg.hot_water.enabled=False
    raw=cfg.model_dump(mode='json')
    draft=complete(doc)
    records=penb.input_map(draft)
    records['identity']['value']['address']=address
    records['geometry']['value']['north_deg']=doc.settings.north
    records['zones']['value']['assignments']=[dict(zone_id=r.id,profile_id=profile,residential=residential,conditioned=r.thermal_role=='conditioned') for r in doc.rooms]
    records['climate']['value']['sha256']=penb_climate.EXPECTED_SHA256
    records['profiles']['value']['profile_ids']=[profile]
    records['dhw']['value']=dict(installed=False)
    for item in records['opaque']['value']['constructions']+records['openings']['value']['types']:
        item['u_w_m2k']=raw['constructions'][item['id']]['u_w_m2k']
    # Independent test literals above determine the input; field ownership is
    # the public transport contract, not an expected physical result.
    for group, fields in w.GROUP_FIELDS.items():
        records[group]['value']['calculation']={k:copy.deepcopy(raw[k]) for k in fields if k in raw}
    for field in ['constructions','reference_un20']:
        records['opaque']['value']['calculation'][field]={k:v for k,v in raw[field].items() if k not in ['window','door']}
        records['openings']['value']['calculation'][field]={k:raw[field][k] for k in ['window','door']}
    records['dhw']['value']['calculation']={}
    records['renewables']['value']['calculation']={}
    return penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))


def replace(doc,key,mutate):
    row=copy.deepcopy(penb.input_map(doc)[key]);mutate(row)
    return penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[row]))


@pytest.fixture
def no_optional_workflow_solver(monkeypatch):
    """Intake/schema/preflight checks must not turn into annual calculations."""
    from backend import epb_building,penb_hourly,penb_assessment_calc
    def forbidden(*args,**kwargs):
        pytest.fail('Optional workflow transport must not execute a thermal solver')
    for module in [epb_building,penb_hourly,penb_assessment_calc]:
        monkeypatch.setattr(module,'calculate',forbidden)


def optional_workflow_input(field,*,document=None):
    """Independent evidence-backed opt-ins using existing component fixtures."""
    doc=document or demo_document('optional-workflow-'+field);doc.rooms=doc.rooms[:1]
    doc=supplied(doc,profile='Obyt1',residential=True)
    if field=='air_properties':
        from test_penb_air_properties import declared
        return doc,declared(300.).model_dump(mode='json')
    if field=='include_gain_attribution':return doc,True
    if field=='reference_ventilation_convention':
        from test_penb_air_properties import BASIS
        return doc,dict(method='czech_annual_heating_current_coefficient_v1',
            references={'classification':{r.id:dict(purpose='classification',zone_id=r.id,
                residential=True,source_basis=BASIS) for r in doc.rooms}})
    def mechanical(row):
        for use in row['value']['calculation']['zones'].values():
            use.update(mechanical_ventilation=True,heat_recovery_efficiency=0.)
    doc=replace(doc,'zones',mechanical)
    doc=replace(doc,'ventilation',lambda row:row['value'].update(mode='mechanical',details='SYNTHETIC documented balanced ventilation'))
    from backend.penb_project_adapter import compile_project
    compiled=compile_project(doc,w.configuration(doc))
    zone=compiled['actual'].zones[0];service=compiled['services']['zones'][zone.id]
    if field=='reference_ventilation_supply_profiles':
        from test_penb_supply_air import profile
        value=profile(zone.hours[744:],service['outdoor_flow_m3_h'],zid=zone.id,
            role='classification_reference',eta=0.,unrecovered=service['infiltration_flow_m3_h'])
    else:
        from test_penb_passive_heat_recovery import reference_settings
        assert field=='reference_passive_balanced_heat_recovery'
        flow=service['outdoor_flow_m3_h']
        assert len(set(flow))==1 and flow[0]>0
        value=reference_settings(residential=True,flow=flow[0])
    return doc,{'classification':{zone.id:value.model_dump(mode='json')}}


def test_workflow_top_level_fields_have_an_owner_or_an_explicit_intentional_exclusion():
    from backend.penb_assessment_models import Assessment
    excluded={'method','controlled_bridge_input_basis','adiabatic_surface_boundaries','source_notes'}
    assert set(w.EXCLUDED_CONFIGURATION_FIELDS)==excluded
    assert not set(w.OWNERS)&excluded
    # A newly added source-bound optional field must get an owner or an
    # explicitly reviewed exclusion; this does not make every field required.
    assert set(Assessment.model_fields)==set(w.OWNERS)|excluded
    contract=w.contract()['configuration_field_policy']
    assert set(contract['allowed_fields'])==set(w.OWNERS)
    assert contract['excluded_fields']==w.EXCLUDED_CONFIGURATION_FIELDS
    assert all(row['reason'] for row in contract['excluded_fields'].values())
    assert not contract['optional_fields_are_required']
    assert w.OWNERS['air_properties']=='geometry'
    assert w.OWNERS['include_gain_attribution']=='alternatives'
    assert all(w.OWNERS[f]=='ventilation' for f in [
        'reference_ventilation_supply_profiles','reference_passive_balanced_heat_recovery',
        'reference_ventilation_convention'])
    limits=contract['large_payload']
    assert limits['untyped_metadata_json_characters']==50_000
    assert limits['maximum_input_value_utf8_json_bytes']==32*1024*1024


def test_optional_workflow_methods_remain_optional_and_do_not_request_more_inputs(no_optional_workflow_solver):
    doc=supplied(demo_document('optional-workflow-absent'))
    fields=['air_properties','reference_ventilation_supply_profiles',
        'reference_passive_balanced_heat_recovery','reference_ventilation_convention','include_gain_attribution']
    for group in set(w.OWNERS[f] for f in fields):
        doc=replace(doc,group,lambda row:[row['value']['calculation'].pop(f,None) for f in fields])
    report=w.report(doc)
    assert report['calculation']['ready_for_working_preview'],report['building_inputs']
    assert not report['building_inputs']['missing_parameters'] and not report['questions']
    cfg=w.configuration(doc)
    assert cfg.air_properties is None and cfg.reference_ventilation_supply_profiles is None
    assert cfg.reference_passive_balanced_heat_recovery is None and not cfg.include_gain_attribution
    assert cfg.reference_ventilation_convention is None


@pytest.mark.parametrize('field',['air_properties','reference_ventilation_supply_profiles',
    'reference_passive_balanced_heat_recovery','reference_ventilation_convention','include_gain_attribution'])
def test_optional_workflow_methods_are_transferred_with_their_owners_and_evidence(field,no_optional_workflow_solver,tmp_path,monkeypatch):
    base=None
    if field=='reference_ventilation_supply_profiles':
        monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
        base=demo_document('optional-workflow-supply-roundtrip');base.rooms=base.rooms[:1]
        base=store.save(base)  # Persist/sync before creating source bindings.
    doc,value=optional_workflow_input(field,document=base);group=w.OWNERS[field]
    doc=replace(doc,group,lambda row:row['value']['calculation'].update({field:value}))
    before=doc.model_dump(mode='json')
    report=w.report(doc)
    assert report['calculation']['ready_for_working_preview'],report['building_inputs']
    assert report['calculation']['configuration'][field]==value
    assert report['calculation']['field_sources'][field]==group
    assert report['evidence'][group]['source_note'].startswith('SYNTHETIC')
    assert not report['questions'] and doc.model_dump(mode='json')==before
    assert not report['can_issue'] and not report['can_generate_unsigned_penb']
    if field=='reference_ventilation_supply_profiles':
        saved=store.save(doc,expected=base.revision);restored=store.get(saved.id)
        assert penb.input_map(restored)[group]['value']['calculation'][field]==value
        stored_before=restored.model_dump(mode='json')
        preview=a.preview(restored,PreviewRequest(revision=restored.revision))
        assert preview['configuration_origin']=='current_building_evidence'
        assert preview['configuration'][field]==value
        assert store.get(restored.id).model_dump(mode='json')==stored_before
        assert not preview['can_issue']


@pytest.mark.parametrize('field',['air_properties','reference_ventilation_supply_profiles',
    'reference_passive_balanced_heat_recovery','reference_ventilation_convention','include_gain_attribution'])
def test_optional_workflow_method_under_a_different_owner_is_not_silently_accepted(field,no_optional_workflow_solver):
    doc,value=optional_workflow_input(field)
    wrong='climate' if field=='air_properties' else 'geometry'
    if field=='reference_ventilation_supply_profiles':
        with pytest.raises(ValueError,match='nepatří skupině'):
            replace(doc,wrong,lambda row:row['value']['calculation'].update({field:value}))
        return
    doc=replace(doc,wrong,lambda row:row['value']['calculation'].update({field:value}))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert any(c['group']==wrong and c['path']==field for c in report['building_inputs']['conflicts'])
    assert report['calculation']['draft'].get(field)!=value


@pytest.mark.parametrize('field,value',[
    ('air_properties',{}),('reference_ventilation_supply_profiles',{'classification':[]}),
    ('reference_passive_balanced_heat_recovery',{'classification':{'living':{}}}),
    ('reference_ventilation_convention',{'method':'unsupported'}),
    ('include_gain_attribution','not-a-boolean')])
def test_owned_optional_workflow_methods_still_pass_through_the_configuration_schema(field,value,no_optional_workflow_solver):
    doc=supplied(demo_document('optional-workflow-invalid-'+field))
    doc=replace(doc,w.OWNERS[field],lambda row:row['value']['calculation'].update({field:value}))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert any(c['path']=='configuration' and field in c['reason'] for c in report['building_inputs']['conflicts'])
    assert not any(c['path']==field for c in report['building_inputs']['missing_parameters'])


@pytest.mark.parametrize('field,group,value',[
    ('method','geometry','cz-penb-working-assessment-1'),
    ('controlled_bridge_input_basis','bridges',{'title':'SYNTHETIC validation exception'}),
    ('source_notes','identity',['SYNTHETIC unstructured comment'])])
def test_general_workflow_keeps_policy_validation_exceptions_and_free_notes_excluded(field,group,value,no_optional_workflow_solver):
    doc=replace(supplied(demo_document('optional-workflow-excluded-'+field)),group,
        lambda row:row['value']['calculation'].update({field:value}))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert any(c['group']==group and c['path']==field for c in report['building_inputs']['conflicts'])
    assert field not in report['calculation']['draft']


@pytest.mark.parametrize('field',['reference_ventilation_supply_profiles','reference_passive_balanced_heat_recovery'])
def test_optional_workflow_ownership_does_not_bypass_compiled_source_binding(field,no_optional_workflow_solver):
    doc,value=optional_workflow_input(field)
    row=next(iter(value['classification'].values()))
    if field=='reference_ventilation_supply_profiles':row['climate_sha256']='0'*64
    else:row['component']['design_flow_m3_h']+=1.
    doc=replace(doc,'ventilation',lambda r:r['value']['calculation'].update({field:value}))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert any(c['path']=='reference_inputs' for c in report['building_inputs']['conflicts'])
    assert not any(c['path']==field for c in report['building_inputs']['missing_parameters'])


@pytest.mark.parametrize('change',['short','boolean','nan'])
def test_large_owned_hourly_input_preserves_length_finite_and_strict_numeric_constraints(change,no_optional_workflow_solver):
    field='reference_ventilation_supply_profiles';doc,value=optional_workflow_input(field)
    profile=next(iter(value['classification'].values()))
    if change=='short':profile['supply_temperature_c'].pop()
    elif change=='boolean':profile['supply_temperature_c'][0]=True
    else:profile['supply_temperature_c'][0]=float('nan')
    with pytest.raises(ValueError):
        replace(doc,'ventilation',lambda row:row['value']['calculation'].update({field:value}))


def test_large_typed_input_does_not_drop_top_level_field_metadata_constraints():
    value=dict(constructions=[],calculation=dict(surface_constructions={str(n):'wall' for n in range(10_001)}))
    assert len(json.dumps(value))>50_000
    with pytest.raises(ValueError,match='10000'):
        penb.Input.model_validate(declaration('opaque',value))


def test_large_typed_validation_does_not_replace_or_round_source_values(no_optional_workflow_solver):
    field='reference_ventilation_supply_profiles';doc,value=optional_workflow_input(field)
    next(iter(value['classification'].values()))['supply_temperature_c'][0]=0
    original=copy.deepcopy(value)
    doc=replace(doc,'ventilation',lambda row:row['value']['calculation'].update({field:value}))
    retained=penb.input_map(doc)['ventilation']['value']['calculation'][field]
    assert retained==original
    # Strict float validation accepts an integer as a real number. Its parsed
    # model may use0.0, but the stored source operand must remain integer0.
    assert type(next(iter(retained['classification'].values()))['supply_temperature_c'][0]) is int


@pytest.mark.parametrize('field,value',[('unrecognized',True),('controlled_bridge_input_basis',{}),
    ('method','cz-penb-working-assessment-1'),('source_notes',['SYNTHETIC comment'])])
def test_large_owned_input_cannot_smuggle_unknown_or_excluded_fields(field,value,no_optional_workflow_solver):
    doc,profile=optional_workflow_input('reference_ventilation_supply_profiles')
    with pytest.raises(ValueError,match='nepatří skupině'):
        replace(doc,'ventilation',lambda row:row['value']['calculation'].update(
            reference_ventilation_supply_profiles=profile,**{field:value}))


def test_large_typed_input_keeps_the_original_untyped_metadata_limit(no_optional_workflow_solver):
    doc,value=optional_workflow_input('reference_ventilation_supply_profiles')
    def update(row):
        row['value']['calculation']['reference_ventilation_supply_profiles']=value
        row['value']['details']='x'*50_001
    with pytest.raises(ValueError,match='metadata.*50000'):
        replace(doc,'ventilation',update)
    with pytest.raises(ValueError,match='příliš rozsáhlý'):
        penb.Input.model_validate(declaration('ventilation',dict(mode='natural',details='x'*50_001)))


def test_typed_input_total_json_limit_is_fixed_and_measured_as_utf8_bytes():
    assert penb.TYPED_INPUT_MAX_JSON_BYTES==32*1024*1024
    # A multibyte string distinguishes byte count from the preserved legacy
    # metadata character count. Rejection precedes field parsing/allocation.
    value=dict(calculation=dict(air_properties={'padding':'ě'*(16*1024*1024)}))
    assert len(json.dumps(value,ensure_ascii=False))<penb.TYPED_INPUT_MAX_JSON_BYTES
    with pytest.raises(ValueError,match='32MiB UTF-8'):
        penb.Input.model_validate(declaration('geometry',value))


@pytest.mark.parametrize('explicit_none',[False,True])
def test_optional_seasonal_gas_absence_is_not_a_required_physical_operand(explicit_none):
    doc=supplied(demo_document('optional-gas-legacy'))
    def update(row):
        heating=row['value']['calculation']['heating']
        if explicit_none:heating['seasonal_gas_heating']=None
        else:heating.pop('seasonal_gas_heating',None)
    doc=replace(doc,'heating',update)
    report=w.report(doc)
    assert report['building_inputs']['complete'],report['building_inputs']
    assert report['calculation']['ready_for_working_preview']
    assert report['calculation']['configuration']['heating'].get('seasonal_gas_heating') is None
    assert not report['questions']
    assert not report['can_generate_unsigned_penb'] and not report['can_issue']


def test_supplied_invalid_optional_gas_profile_still_fails_the_configuration_schema():
    doc=replace(supplied(demo_document('invalid-opt-in-gas')),'heating',
        lambda row:row['value']['calculation']['heating'].update(seasonal_gas_heating={}))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert not any(r['path']=='heating.seasonal_gas_heating'
        for r in report['building_inputs']['missing_parameters'])
    assert any(r['path']=='configuration' and 'seasonal_gas_heating' in r['reason']
        for r in report['building_inputs']['conflicts'])


def test_optional_method_fix_does_not_allow_a_missing_physical_generator_efficiency():
    doc=replace(supplied(demo_document('explicit-generator-efficiency')),'heating',
        lambda row:row['value']['calculation']['heating'].pop('performance'))
    report=w.report(doc)
    assert {r['path'] for r in report['building_inputs']['missing_parameters']}=={'heating.performance'}
    assert not report['calculation']['ready_for_working_preview']


def test_reference_heating_evidence_is_owned_and_transferred_by_the_heating_group():
    from test_penb_reference_heating_acceptance import evidence,BASIS
    reference={'classification':evidence('classification').model_dump(mode='json')}
    def update(row):
        calculation=row['value']['calculation']
        calculation['reference_heating_evidence']=copy.deepcopy(reference)
        calculation['heating'].update(auxiliary_active_w=0,auxiliary_input=dict(
            source_basis=BASIS,pump_rated_power_w=10.,pump_power_basis='control_adjusted_average',
            pump_control_factor=.83,regulation_power_w=2.,other_power_w=3.,
            operating_fraction=1.,operation='continuous'))
    doc=replace(supplied(demo_document('reference-heating-workflow')),'heating',update)
    report=w.report(doc)
    assert w.OWNERS['reference_heating_evidence']=='heating'
    assert report['building_inputs']['complete'],report['building_inputs']
    assert report['calculation']['ready_for_working_preview']
    assert report['calculation']['configuration']['reference_heating_evidence']==reference
    assert report['calculation']['field_sources']['reference_heating_evidence']=='heating'
    assert not report['can_generate_unsigned_penb'] and not report['can_issue']


@pytest.mark.parametrize('address,profile,residential',[
    ('SYNTHETIC Praha office','Adm1',False),('SYNTHETIC Ostrava apartments','Obyt1',True),
    ('SYNTHETIC Plzen school','Vzd1',False)])
def test_any_location_and_use_are_driven_by_evidence(address,profile,residential):
    doc=supplied(demo_document('generic-'+profile),address=address,profile=profile,residential=residential)
    report=w.report(doc);assert report['building_inputs']['complete'],report['building_inputs']
    assert report['calculation']['ready_for_working_preview'],report
    cfg=report['calculation']['configuration']
    assert cfg['address']==address and {z['profile_id'] for z in cfg['zones'].values()}=={profile}
    assert all(z['residential'] is residential for z in cfg['zones'].values())
    assert cfg['pv']['capacity_kwp']==0 and cfg['pv']['battery_kwh']==0 and not cfg['hot_water']['enabled']
    assert not report['questions'] and not report['can_generate_unsigned_penb'] and not report['can_issue']
    assert report['engine']['limitations'] and not report['engine']['complete_czech_penb']
    # No inference from names, city, setpoint, PV wording or operational U.
    before=cfg
    # Keep operational metadata within its declared schema while proving it
    # cannot replace the separate normative operand ledger.
    doc.settings.location_label='OTHER CITY';doc.settings.wall_u=2;doc.settings.setpoint=26
    doc.brief={'facts':{'pv_description':'3,8 kWp 10 kW 11 kWh', 'address':'another address'}}
    for room in doc.rooms:room.name='Garáž'
    # Actual model changes invalidate declarations, never silently renew them.
    stale=w.report(doc);assert not stale['calculation']['ready_for_working_preview']
    assert all(r['status']=='stale' for r in penb.state(doc)['inputs'])
    # Reaffirm the same evidence for changed operational metadata: identical calculation.
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(penb.input_map(doc).values())))
    assert w.report(doc)['calculation']['configuration']==before


def test_missing_parameter_requests_the_right_group_without_blaming_engine_or_other_house():
    doc=supplied(demo_document('missing'))
    doc=replace(doc,'opaque',lambda r:r['value']['calculation']['constructions']['wall'].pop('capacity_j_m2k'))
    report=w.report(doc)
    assert {r['path'] for r in report['building_inputs']['missing_parameters']}=={'constructions.wall.capacity_j_m2k'}
    assert [q['id'] for q in report['questions']]==['opaque']
    assert not report['calculation']['ready_for_working_preview']
    assert all(r.get('scope')=='engine' for r in report['engine']['limitations'])
    assert not report['building_inputs']['conflicts']


def test_defaults_never_enable_automatic_preview_and_explicit_research_is_separate():
    doc=demo_document('empty')
    assert not w.report(doc)['calculation']['ready_for_working_preview']
    with pytest.raises(ValueError,match='Obecné zadání'):a.preview(doc,PreviewRequest(revision=doc.revision))
    p=a.preview(doc,PreviewRequest(revision=doc.revision,configuration=synthetic_configuration(doc)))
    assert p['configuration_origin']=='explicit_research_configuration'
    assert not p['evidence_workflow']['building_inputs']['complete'] and not p['can_issue']


def test_absent_features_are_not_reported_as_missing_and_supplied_data_clear_project_gaps():
    doc=supplied(demo_document('gaps'))
    report=w.report(doc);cfg=w.configuration(doc)
    rows=verification_gaps(cfg,dict(input_review=report,envelope=[dict(boundary='Outdoors',construction='wall')]))
    assert_engine_gaps_with_only_deferred_enex(rows)
    assert not {'identity','geometry','zoning','humidity','pv','storage','ground','uem','reference_shading'} & {r['id'] for r in rows}
    assert any(r['id']=='systems' for r in rows)
    assert all('neznáme parametry' not in r['reason'] and 'chybí místní' not in r['reason'] for r in rows)


@pytest.mark.parametrize('group,mutate,path',[
    ('zones',lambda r:r['value']['calculation']['zones']['living'].update(cooling_enabled=True),'zones.living'),
    ('reference_area',lambda r:r['value']['calculation'].update(energy_reference_area_m2=500),'energy_reference_area_m2'),
    ('opaque',lambda r:r['value']['calculation'].update(pv={'capacity_kwp':3.8}),'pv'),
    ('openings',lambda r:r['value']['calculation']['constructions'].update(wall={'u_w_m2k':2}),'constructions.wall'),
])
def test_conflicts_block_instead_of_last_write_wins(group,mutate,path):
    doc=replace(supplied(demo_document('conflict')),group,mutate)
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert path in {r['path'] for r in report['building_inputs']['conflicts']}


def test_unsupported_climate_is_an_engine_gap_not_a_request_for_more_building_files():
    doc=replace(supplied(demo_document('foreign-climate')),'climate',lambda r:r['value'].update(sha256='a'*64))
    report=w.report(doc)
    assert report['building_inputs']['complete'] and not report['questions']
    assert report['engine']['unsupported_inputs'][0]['group']=='climate'
    assert not report['calculation']['ready_for_working_preview']


def test_invalid_or_unavailable_groups_do_not_disappear_from_the_plan():
    with pytest.raises(ValueError,match='value_m2'):
        replace(supplied(demo_document('invalid')),'reference_area',lambda r:r['value'].update(value_m2=-2))
    doc=replace(supplied(demo_document('invalid')),'reference_area',lambda r:r.update(status='conflict'))
    row=next(r for r in penb.state(doc)['inputs'] if r['key']=='reference_area')
    assert not row['declared_complete'] and row['status']=='conflict'
    assert 'reference_area' in {q['id'] for q in w.report(doc)['questions']}
    doc=replace(supplied(demo_document('unavailable')),'opaque',lambda r:r.update(status='unknown',value=None,basis='unknown',availability='unavailable'))
    assert 'opaque' not in {q['id'] for q in w.report(doc)['questions']}
    assert not w.report(doc)['building_inputs']['complete']


def test_generic_api_and_registered_mcp_do_not_mutate_projects(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    base=store.save(demo_document('generic-api'))
    doc=store.save(supplied(base),expected=base.revision);before=doc.model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        schema=client.get('/api/penb/workflow-schema');assert schema.status_code==200
        assert schema.json()['storage']=='record_penb_inputs.inputs[].value.calculation'
        report=client.get(f'/api/projects/{doc.id}/penb/workflow');assert report.status_code==200
        assert report.json()['building_inputs']['complete']
        response=client.post(f'/api/projects/{doc.id}/penb/assessment/preview',json={'revision':doc.revision})
        assert response.status_code==200,response.text
        assert response.json()['configuration_origin']=='current_building_evidence'
        assert response.json()['configuration']['zones']['living']['profile_id']=='Adm1'
        spec=importlib.util.spec_from_file_location('workflow_bridge',Path(__file__).resolve().parents[1]/'integrations/mcp_server.py')
        bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
        class Context:
            def __enter__(self):return client
            def __exit__(self,*args):pass
        monkeypatch.setattr(bridge.httpx,'Client',lambda **kw:Context())
        assert bridge.get_penb_workflow(doc.id)['building_inputs']['complete']
        assert bridge.get_penb_workflow_schema()['version']==w.VERSION
    assert store.get(doc.id).model_dump_json()==before


def test_present_humidity_is_unsupported_implementation_even_when_inputs_are_complete():
    doc=replace(supplied(demo_document('humidity')),'humidity',lambda r:r.update(value=dict(installed=True,details={'type':'SYNTHETIC humidifier','power_w':100})))
    report=w.report(doc)
    assert report['building_inputs']['complete'] and not report['questions']
    assert any(x['group']=='humidity' for x in report['engine']['unsupported_inputs'])
    assert not report['calculation']['ready_for_working_preview']


def test_arbitrary_pv_size_is_extracted_numerically_without_first_house_values():
    doc=supplied(demo_document('pv'))
    from backend.penb_assessment_models import Photovoltaic
    pv=Photovoltaic(capacity_kwp=7.25,inverter_kw=6,battery_kwh=0,immersion_kw=0,tilt_deg=22,azimuth_deg=130).model_dump(mode='json')
    doc=replace(doc,'renewables',lambda r:r.update(value=dict(installed=True,produces_electricity=True,details='Synthetic array with explicit data',calculation=dict(pv=pv))))
    cfg=w.configuration(doc)
    assert cfg.pv.capacity_kwp==7.25 and cfg.pv.inverter_kw==6 and cfg.pv.battery_kwh==0 and cfg.pv.immersion_kw==0
    assert w.report(doc)['evidence']['renewables']['source_note'].startswith('SYNTHETIC')


@pytest.mark.parametrize('field,value',[('zones',[]),('heating','bad'),('heating_supply','bad'),('heating_supply',{'sources':['bad']}),('pv',{'capacity_kwp':'bad'})])
def test_malformed_calculation_diagnosed_without_server_error(field,value):
    group=w.OWNERS[field]
    doc=replace(supplied(demo_document('malformed')),group,lambda r:r['value']['calculation'].update({field:value}))
    if field=='pv':
        doc=replace(doc,'renewables',lambda r:r['value'].update(installed=True,produces_electricity=True,details='SYNTHETIC input'))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']


def test_input_contact_mismatch_does_not_fall_back_to_default_soil():
    doc=replace(supplied(demo_document('ground')),'boundaries',lambda r:r['value'].update(contacts=['outdoors']))
    report=w.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert any(x['path']=='boundaries.contacts' for x in report['building_inputs']['conflicts'])


def test_source_u_cannot_be_replaced_by_calculation_u():
    doc=replace(supplied(demo_document('u-conflict')),'opaque',lambda r:r['value']['calculation']['constructions']['wall'].update(u_w_m2k=1.25))
    report=w.report(doc)
    assert any(x['path']=='constructions.wall' for x in report['building_inputs']['conflicts'])
    assert not report['calculation']['ready_for_working_preview']


@pytest.mark.parametrize('profile,residential,network,ground_slab,boiler,assembly,distribution,selected_reference',[
    ('Adm1',False,False,False,False,False,False,False),('Obyt1',True,False,False,False,False,False,False),('Adm1',False,True,False,False,False,False,False),('Adm1',False,False,True,False,False,False,False),('Adm1',False,False,False,True,False,False,False),('Adm1',False,False,False,False,True,False,False),('Adm1',False,False,False,False,False,True,False),('Adm1',False,False,False,True,False,True,False),('Adm1',False,False,False,False,False,False,True)])
def test_generic_evidence_to_annual_calculation_pdf_and_archived_runtime(tmp_path,monkeypatch,profile,residential,network,ground_slab,boiler,assembly,distribution,selected_reference):
    from backend.penb_assessment_models import RunRequest
    from scripts.package_penb_runtime import package
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    doc=demo_document('generic-full-'+profile);doc.name='SYNTHETIC independent '+profile
    if not assembly:doc.rooms=doc.rooms[:1]
    base=store.save(doc);doc=supplied(base,profile=profile,residential=residential)
    if ground_slab:
        from test_penb_ground import apply_test_slab
        doc=apply_test_slab(doc)
    if boiler:
        from test_penb_boiler import apply_test_boiler
        doc=apply_test_boiler(doc)
    if assembly:
        from test_penb_ground_allocation import apply_test_assembly
        doc=apply_test_assembly(doc)
    if distribution:
        from test_penb_distribution import apply_test_distribution
        doc=apply_test_distribution(doc)
    if network:
        from test_penb_hydronics import supply
        explicit=supply().model_dump(mode='json');explicit['sources'][1]['available_power_kw']=100
        def add_sources(row):
            row['value']['generators']=[dict(id='hp'),dict(id='gas')]
            row['value']['calculation']['heating_supply']=explicit
        doc=replace(doc,'heating',add_sources)
    if selected_reference:
        from backend.penb_project_adapter import compile_project
        from backend.penb_reference_values import Selection
        from test_penb_ground import apply_test_slab
        doc=apply_test_slab(doc)
        compiled=compile_project(doc,w.configuration(doc));rules={}
        basis=dict(title='Synthetic reference boundary classification',edition='2026 source-checked test',sha256='b'*64,locator='Synthetic geometry; ordinary construction selection')
        for e in compiled['reference_elements']:
            data=dict(element=e['element_kind'],adjacent=dict(Outdoors='outdoors',Ground='ground',Adiabatic='other_building')[e['boundary']],source_basis=basis)
            if data['element']=='roof':data['tilt_deg']=e['exact_source_tilts_deg'][0]
            rules[e['id']]=Selection(**data).model_dump(mode='json')
        def add_reference(row):row['value']['calculation']['reference_selections']=rules
        doc=replace(doc,'opaque',add_reference)
        def add_design(row):
            row['value']['calculation']['envelope_design']=dict(source_basis=basis,outdoor_temperature_c=-15,zone_temperatures_c={r.id:20 for r in doc.rooms})
        doc=replace(doc,'boundaries',add_design)
        def add_alternatives(row):
            row['value']['calculation']['alternative_assessments']=[dict(id=system,system=system,technically_feasible=False,technical_basis=dict(basis,locator='Synthetic technical exclusion for '+system)) for system in ['renewables','cogeneration','district_heat','heat_pump']]
        doc=replace(doc,'alternatives',add_alternatives)
    doc=store.save(doc,expected=base.revision)
    before=doc.model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post(f'/api/projects/{doc.id}/penb/assessment/preview',json={'revision':doc.revision})
        assert response.status_code==200,response.text
        preview=response.json();assert preview['evidence_workflow']['building_inputs']['complete']
        body=RunRequest(revision=doc.revision,configuration=None,preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft')
        job=store.new_job(doc.id,'penb-assessment',doc.revision);a.worker(job,doc,body,preview)
        completed=store.get_job(job['id']);assert completed['status']=='complete',completed.get('error')
        result=completed['result']
        assert result['configuration_origin']=='current_building_evidence'
        assert result['evidence_workflow']['building_inputs']['complete']
        if assembly:
            assert_shared_slab_fixture_missing_delineation_gap(result['verification'],doc)
        else:
            assert_engine_gaps_with_only_deferred_enex(result['verification'])
        assert not {'identity','geometry','zoning','humidity','pv','storage'} & {g['id'] for g in result['verification']}
        assert result['cases']['actual']['thermal']['annual_heating_need_kwh']>0
        assert len(result['cases']['actual']['systems']['monthly'])==12
        assert not result['can_issue'] and not result['full_czech_penb_validated'] and not result['energyplus_used']
        assert all(v=='' for v in result['signature_block'].values())
        pdf=client.get(result['files']['report.pdf']);assert pdf.status_code==200
        import fitz
        pages=fitz.open(stream=pdf.content,filetype='pdf');text=''.join(p.get_text() for p in pages)
        assert all(len(page.get_text().strip().splitlines())>2 for page in pages), 'Footer-only blank PDF page'
        assert 'Podklady konkrétní budovy' in text
        if assembly:
            building_section=text.split('Podklady konkrétní budovy',1)[1].split('Implementace a validace',1)[0]
            assert 'zones.value.delineation' in building_section
            assert 'Žádné otevřené položky' not in building_section
        else:
            assert 'Žádné otevřené položky' in text
        assert 'Implementace a validace' in text and 'SYNTHETIC' in text
        assert all(g.get('proposed_resolution') and g.get('acceptance_criteria') for g in result['verification'])
        assert 'Řešení:' in text and 'Ověření dokončení:' in text
        if selected_reference:
            assert set(result['reference_value_audit'])==set(rules)
            assert 'Volba referenčních konstrukcí' in text
            assert 'Doložená posouzení alternativních systémů' in text
            assert result['alternative_review']['complete_inputs']
            assert all(r['status']=='technically_infeasible' for r in result['alternative_review']['assessments'])
        assert result['configuration']['reference_blind_control']=='iso52016_manual'
        if network:
            assert 'Samostatné zdroje podle tabulky' in text
            dispatched=result['cases']['actual']['systems']['heating_source_dispatch']
            assert [s['id'] for s in dispatched['sources']]==['hp','gas']
            assert all(s['useful_output_kwh']>0 for s in dispatched['sources'])
            assert dispatched['maximum_unmet_kwh']==0
            assert all(result['cases'][key]['systems']['heating_source_dispatch'] is None for key in ['reference','retrofit','heat_pump'])
        if ground_slab:
            assert 'Deska na zemině - výpočtová vazba' in text
            g=result['cases']['actual']['thermal']['grounds']['living']
            assert g['nodal_floor_resistance_m2k_w']==pytest.approx(2-1/5.83-.04)
            assert result['cases']['reference']['thermal']['grounds']['living']['u_ground_w_m2k']!=g['u_ground_w_m2k']
            for key,row in result['cases'].items():
                assert row['thermal']['maximum_whole_zone_balance_error_w']<1e-4
        if boiler:
            assert 'metoda zkušebních bodů EN 15316-4-1' in text
            s=result['cases']['actual']['systems'];detail=s['heating_source_dispatch']['sources'][0]['equipment_calculation']
            assert detail['maximum_balance_error_kwh']<1e-12
            assert detail['annual_flows_kwh']['recoverable_to_room_kwh']>0
            assert detail['maximum_load_fraction']<=1
            assert s['heating_unallocated_standby_input_kwh']>0
            assert result['cases']['actual']['recoverable_loss_iterations']>=2
            assert result['cases']['actual']['maximum_recoverable_iteration_difference_kwh']<1e-6
            assert all(result['cases'][key]['systems']['heating_source_dispatch'] is None for key in ['reference','retrofit','heat_pump'])
            assert result['cases']['heat_pump']['thermal']['annual_heating_need_kwh']>result['cases']['actual']['thermal']['annual_heating_need_kwh']
        if distribution:
            assert 'Otopné rozvody - potrubí a čerpadla' in text
            circ=result['cases']['actual']['systems']['heating_circuits'][0]
            assert circ['maximum_balance_error_kwh']<1e-10
            assert circ['annual_flows_kwh']['pipe_loss_kwh']>0
            assert circ['annual_flows_kwh']['auxiliary_to_water_kwh']>0
            assert result['cases']['actual']['recoverable_loss_iterations']>=2
            assert result['cases']['reference']['systems']['auxiliary_by_end_use_kwh']['heating']>0
            assert all(result['cases'][key]['maximum_recoverable_iteration_difference_kwh']<1e-6 for key in result['cases'])
        if assembly:
            assert 'Společná deska - rozdělení mezi místnosti' in text
            grounds=result['cases']['actual']['thermal']['grounds']
            assert set(grounds)=={'living','bedroom','study'}
            assert all(g['characteristic_dimension_m']==pytest.approx(140/34) for g in grounds.values())
            assert all(row['thermal']['maximum_whole_zone_balance_error_w']<1e-4 for row in result['cases'].values())
            assert all(row['thermal']['maximum_partition_balance_error_w']<1e-4 for row in result['cases'].values())
        destination=store.DATA/'penb-assessments'/doc.id/job['id']
        runtime=package(result,tmp_path/'runtime');assert Path(runtime['path']).is_file()
        # Persistent QA artifacts are synthetic and contain no user building data.
        # Default to this test's temporary directory; archival release evidence
        # is never overwritten just by running pytest.
        qa_root=Path(os.environ['REBUILD_PENB_QA_ROOT']) if os.environ.get('REBUILD_PENB_QA_ROOT') else tmp_path/'annual-qa'
        out=qa_root/(profile+('-network' if network else '-slab' if ground_slab else '-boiler' if boiler else '-assembly' if assembly else '-selected-reference' if selected_reference else '')+('-distribution' if distribution else ''))
        out.mkdir(parents=True,exist_ok=True)
        (out/'report.pdf').write_bytes(pdf.content)
        for name in ['result.json','replay.zip','configuration.json','geometry-audit.json']:
            (out/name).write_bytes((destination/name).read_bytes())
        package(result,out.parent/'runtime')
        for old in out.glob('page-*.png'):old.unlink()
        for i,page in enumerate(pages,1):page.get_pixmap(matrix=fitz.Matrix(.9,.9)).save(out/f'page-{i}.png')
        (out/'summary.json').write_text(json.dumps(dict(project_id=doc.id,synthetic=True,building_inputs_complete=True,
            can_issue=False,energyplus_used=False,verification=result['verification'],pages=len(pages),
            annual_heating_need_kwh=result['cases']['actual']['thermal']['annual_heating_need_kwh']),ensure_ascii=False,indent=2))
    assert store.get(doc.id).model_dump_json()==before


def test_only_actual_building_constructions_are_required_not_the_first_house_template():
    doc=demo_document('no-attic-or-door');doc.rooms=doc.rooms[:1]
    doc=supplied(doc)
    for group in ['opaque','openings']:
        def remove_unused(row):
            for field in ['constructions','reference_un20']:
                for key in ['attic-ceiling','internal','door']:row['value']['calculation'][field].pop(key,None)
        doc=replace(doc,group,remove_unused)
    report=w.report(doc)
    assert report['calculation']['ready_for_working_preview'],report['building_inputs']
    cfg=w.configuration(doc)
    assert not {'attic-ceiling','internal','door'} & set(cfg.constructions)
    preview=a.preview(doc,PreviewRequest(revision=doc.revision))
    assert preview['geometry']['space_count']==1
