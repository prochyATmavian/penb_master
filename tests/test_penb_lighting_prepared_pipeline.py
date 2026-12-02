"""Independent prepared-input transport and scalar lighting energy witnesses.

These are synthetic, source-labelled inputs. They verify consumption of supplied
factors, not a daylight geometry generator or legal issuance of a whole PENB.
"""
from copy import deepcopy
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend import penb, penb_climate, penb_profiles, penb_workflow, store
from backend import penb_lighting as light, penb_lighting_acceptance as review
from backend import penb_reference_calculation
from backend.app import app
from backend.models import Document, Room, Opening
from backend.penb_normative import Basis
from backend.penb_project_adapter import compile_project
from backend.penb_assessment_models import Assessment
from test_penb_workflow import supplied
from test_penb_legal_scope import request


PREPARED_METHOD = 'EN15193-1+A1:2021-source-prepared-hourly-FDS-FDC'
BASIS = Basis(title='SYNTHETIC independently prepared lighting input witness',
    edition='2026-10-29', sha256='8'*64,
    locator='Finite arithmetic/transport test, external Annex F calculation not authenticated')


def prepared_input():
    """Separate day/night/off periods and actual/reference source operands."""
    profile = penb_profiles.expand('Obyt2')
    weather = penb_climate.hourly()
    common = dict(method='EN15193-1+A1:2021-supplied-hourly-FDS-FDC',
        input_definition='daylight_portion_supply_factor_FDS_before_FDC_and_tD',
        external_daylight_method=PREPARED_METHOD, external_method_source_basis=BASIS,
        control_point=dict(source_basis=BASIS, source_point_id='opaque-zone-control',
            point_role='artificial_light_control_reference_point_on_workplane',
            coordinate_frame='project_model_xy_m', x_m=5., y_m=4., height_m=.8),
        source_basis=BASIS, control_source_basis=BASIS, shading_source_basis=BASIS,
        time_basis='EN15193-Eq10-operating-times-before-FD-FO-FC', operating_time_source_basis=BASIS,
        source_zone_id='z', evaluated_area_m2=80., working_plane_height_m=.8,
        spatial_basis='single_uniform_control_zone', climate_sha256=penb_climate.EXPECTED_SHA256,
        profile_sha256=profile['source']['profile_sha256'], calendar_sha256=profile['source']['calendar_sha256'],
        clock='MPO-2001-hour-ending-UTC+1-no-DST')
    sources = []
    for role, fds in [('actual', .625), ('reference', .375)]:
        hours = []
        for h, w in zip(profile['hours'], weather):
            # Quarter-hour OFF is real OFF, including when exterior daylight is
            # zero. FD must not silently reclassify it as artificial-light time.
            day = w['illuminance_lx'] > 0
            hours.append(dict(month=int(w['month']), day=int(w['day']), hour_ending=int(w['hour_end']),
                daylight_supply_factor=fds if day else 0., daylight_control_factor=.8,
                daylight_time_fraction=.5 if day else 0., night_time_fraction=.25 if day else .75,
                required_illuminance_lx=float((h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0))))
        sources.append(light.SuppliedDaylightFactors(**common, purpose=role, hours=hours))
    return light.ProjectLighting(parameters=dict(source_basis=BASIS,
        specific_power_w_m2_lx=.02, light_source_factor=1.2, maintenance_factor=.64,
        constant_illuminance_factor=.9, occupancy_control_factor=.8,
        occupancy_dependency='forced_one', daylight_method='declared_factors',
        controls_standby_power_w=0., emergency_charging_power_w=0.),
        daylight_basis=BASIS, daylight_factors=sources[0], reference_daylight_factors=sources[1],
        absence_method='constant', constant_absence_factor=0.)


def independent_illumination(spec, *, reference=False):
    """Decimal expansion of the fixed witness; no production FO/FD helper."""
    source = spec.reference_daylight_factors if reference else spec.daylight_factors
    coefficient, factor, fc = ('0.032', '1.7', '1') if reference else ('0.02', '1.2', '0.9')
    rows = []
    for hour in source.hours:
        d = lambda n: Decimal(str(n))
        fd = d(hour.daylight_time_fraction)*(1-d(hour.daylight_supply_factor)*d(hour.daylight_control_factor))+d(hour.night_time_fraction)
        rows.append(float(Decimal('80')*Decimal(coefficient)*d(hour.required_illuminance_lx)*Decimal(factor)
            *(Decimal('.8')/Decimal('.64'))*Decimal(fc)*fd))
    return rows


def save_prepared(client, doc, spec):
    # Use the public prepared-input endpoint. No in-memory approval/configuration
    # flag is substituted for the evidence-bound record saved by the API.
    raw = deepcopy(list(penb.input_map(doc).values()))
    row = next(r for r in raw if r['key'] == 'zones')
    row['value']['calculation']['zones']['z']['lighting_hourly'] = spec.model_dump(mode='json')
    row['value']['calculation']['zones']['z']['lighting_heat_fraction'] = .7
    result = client.post(f'/api/projects/{doc.id}/penb/inputs',
        json=dict(revision=doc.revision, engine='custom', goal_enabled=True, inputs=raw))
    assert result.status_code == 200, result.text[:1000]
    return Document.model_validate(result.json())


@pytest.fixture
def pipeline_case(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path/'isolated-lighting')
    store.init()
    doc = Document(id='prepared-lighting-pipeline', name='SYNTHETIC finite lighting pipeline',
        rooms=[Room(id='z', name='One source-bound lighting control zone',
            polygon=[(0,0),(10,0),(10,8),(0,8)], height=2.7, floor_boundary='outdoors',
            openings=[Opening(id='window-z',wall=0,offset=2,width=2,height=1.4,sill=1),
                Opening(id='door-z',kind='door',wall=2,offset=1,width=.9,height=2.1,sill=0)])])
    doc = store.save(doc)
    doc = store.save(supplied(doc, profile='Obyt2', residential=True), expected=doc.revision)
    client = TestClient(app, base_url='http://127.0.0.1')
    spec = prepared_input()
    doc = save_prepared(client, doc, spec)
    scope = request(purpose='new_building', area=90)
    scope['building_id'] = doc.id
    return client, doc, spec, dict(revision=doc.revision, legal_scope=scope)


@pytest.fixture(autouse=True)
def no_annual_solver(monkeypatch):
    from backend import epb_building, penb_hourly, penb_pipeline_calculation
    def forbidden(*args, **kwargs):
        pytest.fail('Prepared-input schema/preview/compilation must not execute an annual solver.')
    for module in (epb_building, penb_hourly, penb_pipeline_calculation):
        monkeypatch.setattr(module, 'calculate', forbidden)


def test_prepared_operands_roundtrip_schema_preview_main_compiler_and_both_references(pipeline_case):
    client, doc, spec, body = pipeline_case
    schema = client.get('/api/penb/pipeline/schema')
    assert schema.status_code == 200 and PREPARED_METHOD in schema.text
    saved = client.get('/api/projects/'+doc.id)
    assert saved.status_code == 200
    current = Document.model_validate(saved.json())
    cfg = penb_workflow.configuration(current)
    assert cfg.zones['z'].lighting_hourly == spec
    pre = client.post('/api/projects/'+doc.id+'/penb/pipeline/preview', json=body)
    assert pre.status_code == 200, pre.text[:1000]
    assert pre.json()['ready_to_calculate'], pre.json().get('blockers')
    # An HTTP preview never grants complete-PENB or real-building acceptance.
    assert not pre.json()['can_issue']
    selected = Assessment.model_validate(pre.json()['configuration'])
    expected = cfg.model_dump(mode='json')
    expected['requirement_route'] = selected.requirement_route.model_dump(mode='json')
    assert selected.model_dump(mode='json') == expected
    cfg = selected
    compiled = compile_project(current, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='nzeb_2022')
    service = compiled['services']['zones']['z']
    for reference, key in [(False, 'lighting_kwh'), (True, 'reference_lighting_kwh')]:
        expected_wh = independent_illumination(spec, reference=reference)
        assert service[key] == pytest.approx([v/1000 for v in expected_wh], rel=2e-14, abs=1e-14)
    accepted = review.evaluate(cfg, compiled, refs)
    assert accepted['selected_lighting_component_verified'], accepted['reasons']
    assert accepted['actual_and_both_reference_gain_transfer_verified']
    assert not accepted['generated_daylight_geometry_verified']
    assert not accepted['actual_optical_boundary_physical_accuracy_verified']
    assert not accepted['can_issue']


def test_invalid_clock_is_rejected_without_touching_saved_input(pipeline_case):
    client, doc, spec, body = pipeline_case
    before = client.get('/api/projects/'+doc.id).json()
    bad = spec.model_dump(mode='json')
    bad['daylight_factors']['hours'][1] = deepcopy(bad['daylight_factors']['hours'][0])
    raw = deepcopy(list(penb.input_map(doc).values()))
    row = next(r for r in raw if r['key'] == 'zones')
    row['value']['calculation']['zones']['z']['lighting_hourly'] = bad
    response = client.post('/api/projects/'+doc.id+'/penb/inputs',
        json=dict(revision=doc.revision, engine='custom', goal_enabled=True, inputs=raw))
    assert response.status_code in (400, 422)
    assert client.get('/api/projects/'+doc.id).json() == before


def test_source_factors_from_another_zone_cannot_be_accepted(pipeline_case):
    client, doc, spec, body = pipeline_case
    for factors in (spec.daylight_factors, spec.reference_daylight_factors):
        factors.source_zone_id = 'different-building-zone'
    changed = save_prepared(client, doc, spec)
    pre = client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',
        json={**body, 'revision': changed.revision})
    assert pre.status_code == 200
    cfg = Assessment.model_validate(pre.json()['configuration'])
    compiled = compile_project(changed, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='nzeb_2022')
    result = review.evaluate(cfg, compiled, refs)
    assert not result['selected_lighting_component_verified']
    zone_reasons = [reason for zone in result['zones'] for reason in zone['reasons']]
    assert any('source_zone' in r for r in zone_reasons), zone_reasons
    assert not result['can_issue']
