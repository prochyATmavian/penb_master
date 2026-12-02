"""Stored EN15316-2 project inputs and reference isolation, no annual solver.

The source facts are a synthetic integration witness, not manufacturer data.
The real-worker annual witness is scripts/validate_penb_emission_main.py.
"""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from backend import penb, penb_lighting, penb_workflow, store
from backend.app import app
from backend.models import Document, Room, Opening
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from backend.penb_reference_calculation import build_references
from test_penb_workflow import supplied
from test_penb_legal_scope import request as legal_request


METHOD = 'CSN-EN15316-2:2018-project-hourly-heating-v1'
POLICY = 'CZ264-2024-prescribed-emission-efficiency'
BASIS = dict(title='SYNTHETIC prepared heating emission integration source',
    edition='2026-10-29', sha256='9'*64,
    locator='Authored free-standing radiator scenario with explicit embedded increment0; source-controlled B.2 choice, not a real product or building attestation')


def emission_input():
    return dict(method=METHOD,source_basis=deepcopy(BASIS),zone_id='z',
        period_id='synthetic-MPO2001-hour-ending-standard-year',
        corrections=dict(source_basis=deepcopy(BASIS),stratification_k=.5,
            control_accuracy_k=.7,control_source='certified_product_CA',radiation_k=0.,
            hydraulic_imbalance_k=.2,room_automation_k=-.1,embedded_k=0.,
            intermittent_emitter_k=0.,intermittent_control_k=0.),
        nominal_useful_output_kw=20.,convective_fraction=.4,
        convective_fraction_basis=deepcopy(BASIS),auxiliary_absence_basis=deepcopy(BASIS),
        reference_policy=POLICY,reference_policy_basis=deepcopy(BASIS))


def test_explicit_air_correction_compiles_and_references_keep_the_same_profile_semantics(tmp_path,monkeypatch):
    from backend.penb_temperature_control import TemperatureControl
    client,doc,body=prepared_api_case(tmp_path,monkeypatch)
    cfg,_=selected(client,doc,body)
    cfg.zones['z'].temperature_control=TemperatureControl(kind='air',source_basis=BASIS)
    cfg.heating_emission.equivalent_temperature_control=TemperatureControl(kind='air',source_basis=BASIS)
    compiled=compile_project(doc,cfg)
    refs=build_references(compiled,cfg,requirement_regime='existing_or_changed')
    assert compiled['actual'].zones[0].temperature_control.kind=='air'
    for role in ['classification','requirement']:
        z=refs[role]['case'].zones[0]
        assert z.temperature_control==compiled['actual'].zones[0].temperature_control
        assert [h.heating_setpoint_c for h in z.hours]==[h.heating_setpoint_c for h in compiled['actual'].zones[0].hours]


def no_daylight():
    return penb_lighting.ProjectLighting(parameters=dict(source_basis=BASIS,
        specific_power_w_m2_lx=.02,light_source_factor=1.2,maintenance_factor=.8,
        constant_illuminance_factor=.9,occupancy_control_factor=.8,
        occupancy_dependency='forced_one',daylight_method='explicit_indoor_lux_shortfall',
        controls_standby_power_w=0.,emergency_charging_power_w=0.),
        daylight_basis=BASIS,unshaded_daylight_factor_percent=0.,shading_multiplier=1.,
        absence_method='constant',constant_absence_factor=0.)


def source_payload(doc, *, enabled=True):
    records=deepcopy(list(penb.input_map(doc).values()))
    groups={row['key']:row for row in records}
    groups['geometry']['value']['opening_inventory_method']='Synthetic exact inventory of one window and one external door.'
    zone=groups['zones']['value']['calculation']['zones']['z']
    zone.update(cooling_enabled=False,mechanical_ventilation=False,
        heating_convective_fraction=.4,hvac_gain_fraction_basis=deepcopy(BASIS),
        lighting_hourly=no_daylight().model_dump(mode='json'))
    heating=groups['heating']['value']['calculation']['heating']
    # Separate generation/distribution remain active and will have independent
    # service-book assertions. No pump or recoverable heat obscures this witness.
    heating.update(kind='boiler',carrier='gas',performance=.9,
        distribution_efficiency=.9,auxiliary_active_w=0.,recoverable_distribution_fraction=0.)
    if enabled:
        heating['emission_efficiency']=1.
        groups['heating']['value']['calculation']['heating_emission']=emission_input()
    else:
        groups['heating']['value']['calculation'].pop('heating_emission',None)
    return dict(revision=doc.revision,engine='custom',goal_enabled=True,inputs=records)


def prepared_api_case(tmp_path, monkeypatch, *, enabled=True):
    """Public reusable fixture; does not patch a solver or start a worker."""
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-emission')
    store.init()
    doc=Document(id='emission-main-pipeline',name='SYNTHETIC main emission integration',
        rooms=[Room(id='z',name='One source-bound heating zone',
            polygon=[(0,0),(10,0),(10,8),(0,8)],height=2.7,floor_boundary='outdoors',
            openings=[Opening(id='window-z',wall=0,offset=2,width=2,height=1.4,sill=1),
                Opening(id='door-z',kind='door',wall=2,offset=1,width=.9,height=2.1,sill=0)])])
    doc=store.save(doc)
    doc=store.save(supplied(doc,profile='Obyt2',residential=True),expected=doc.revision)
    client=TestClient(app,base_url='http://127.0.0.1')
    response=client.post('/api/projects/'+doc.id+'/penb/inputs',json=source_payload(doc,enabled=enabled))
    assert response.status_code==200,response.text[:1200]
    doc=Document.model_validate(response.json())
    legal=legal_request(purpose='new_building',area=90)
    legal['building_id']=doc.id
    return client,doc,dict(revision=doc.revision,legal_scope=legal)


@pytest.fixture
def context(tmp_path,monkeypatch):
    return prepared_api_case(tmp_path,monkeypatch)


@pytest.fixture(autouse=True)
def no_annual_solver(monkeypatch):
    from backend import epb_building,penb_hourly,penb_pipeline_calculation
    def forbidden(*args,**kwargs):
        pytest.fail('Stored source/schema/preflight tests must not run annual physics.')
    for module in (epb_building,penb_hourly,penb_pipeline_calculation):
        monkeypatch.setattr(module,'calculate',forbidden)


def selected(client,doc,body):
    response=client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',json=body)
    assert response.status_code==200,response.text[:1600]
    preview=response.json()
    assert preview['ready_to_calculate'],preview.get('blockers')
    assert not preview['can_issue']
    return Assessment.model_validate(preview['configuration']),preview


def test_saved_schema_and_preflight_use_the_same_emission_source(context):
    client,doc,body=context
    schema=client.get('/api/penb/pipeline/schema')
    assert schema.status_code==200 and METHOD in schema.text
    saved=client.get('/api/projects/'+doc.id)
    current=Document.model_validate(saved.json())
    stored=penb_workflow.configuration(current)
    cfg,preview=selected(client,current,body)
    assert stored.heating_emission.model_dump(mode='json')==emission_input()
    expected=stored.model_dump(mode='json')
    expected['requirement_route']=cfg.requirement_route.model_dump(mode='json')
    assert cfg.model_dump(mode='json')==expected
    assert cfg.heating.emission_efficiency==1.
    assert preview['operand_source_binding_verified']


def test_source_nominal_capacity_and_original_targets_are_retained_for_both_references(context):
    client,doc,body=context
    cfg,_=selected(client,doc,body)
    compiled=compile_project(doc,cfg)
    actual=compiled['actual'].zones[0]
    assert actual.heating_capacity_w==20000.
    assert actual.heating_convective_fraction==.4
    refs=build_references(compiled,cfg,requirement_regime='nzeb_2022')
    for purpose in ('classification','requirement'):
        zone=refs[purpose]['case'].zones[0]
        assert [h.heating_setpoint_c for h in zone.hours]==[h.heating_setpoint_c for h in actual.hours]
    # Preparing the project must not raise either thermal target already;
    # the paired actual solver alone owns the additional temperature request.
    from backend import penb_profiles
    source=penb_profiles.expand('Obyt2')['hours']
    assert [h.heating_setpoint_c for h in actual.hours[744:]]==[
        h['heating_c'] if h['heating_c'] is not None else -50 for h in source]


@pytest.mark.parametrize('mutation',['duplicate_eta','foreign_zone','missing_basis','fake_reference_policy',
    'boolean_nominal','claimed_approval','unsupported_cooling','unreviewed_embedded_warm_year'])
def test_malformed_or_conflicting_emission_never_becomes_calculation_ready(context,mutation):
    client,doc,body=context
    payload=source_payload(doc)
    rows={row['key']:row for row in payload['inputs']}
    heating=rows['heating']['value']['calculation']
    spec=heating['heating_emission']
    if mutation=='duplicate_eta':heating['heating']['emission_efficiency']=.88
    elif mutation=='foreign_zone':spec['zone_id']='foreign-zone'
    elif mutation=='missing_basis':spec.pop('auxiliary_absence_basis')
    elif mutation=='fake_reference_policy':spec['reference_policy']='inherit_actual_temperature_corrections'
    elif mutation=='boolean_nominal':spec['nominal_useful_output_kw']=True
    elif mutation=='claimed_approval':spec['accepted']=True
    elif mutation=='unsupported_cooling':rows['zones']['value']['calculation']['zones']['z']['cooling_enabled']=True
    else:
        # Conservative scope guard for this project adapter: the MPO year
        # contains warm hours outside the reviewed nonzero-embedded domain.
        # This is not a claim that the norm universally prohibits that input.
        spec['corrections']['embedded_k']=.4
    response=client.post('/api/projects/'+doc.id+'/penb/inputs',json=payload)
    if response.status_code==200:
        # The evidence register may retain an incomplete draft. It must never
        # turn such draft data into a ready executable configuration.
        changed=Document.model_validate(response.json())
        response=client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',
            json={**body,'revision':changed.revision})
        assert response.status_code in (200,400,422)
        if response.status_code==200:
            assert response.json()['ready_to_calculate'] is False,response.json().get('blockers')
            assert response.json()['can_issue'] is False
    else:
        assert response.status_code in (400,422),response.text[:1200]


def test_omitted_emission_keeps_the_legacy_serialized_configuration(tmp_path,monkeypatch):
    client,doc,body=prepared_api_case(tmp_path,monkeypatch,enabled=False)
    cfg,_=selected(client,doc,body)
    assert cfg.heating_emission is None
    before=cfg.model_dump_json()
    assert 'heating_emission' not in cfg.model_dump(mode='json')
    assert cfg.model_copy(update={'heating_emission':None}).model_dump_json()==before
    assert cfg.heating.emission_efficiency==.88
