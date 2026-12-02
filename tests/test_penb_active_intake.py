"""Real typed preparation/compiler/API checks; no database or annual solver.

All plant facts are authored synthetic test operands. Preparation establishes
only next-save context hashes, never the correctness of an annual method.
"""
from copy import deepcopy
import hashlib

import pytest
from fastapi.testclient import TestClient

from backend import penb, penb_active_intake as intake, penb_active_systems as active
from backend import penb_workflow, penb_project_adapter, penb_reference_calculation
from backend import penb_pipeline, epb_building, penb_systems, store
from backend.models import demo_document
from backend.app import app
from backend.penb_assessment_calc import reference_plan
from test_penb_workflow import supplied
from test_penb_legal_scope import request as legal_request
from test_penb_chp_annual import profile as chp_profile
from test_penb_chp_national import policy
from test_penb_active_ahu_annual import profile as ahu_profile, basis
from test_penb_pipeline_technologies import controls


def _diff(a, b, path=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [p for k in a.keys() | b.keys() for p in
                ([path + '/' + k] if k not in a or k not in b else _diff(a[k], b[k], path + '/' + k))]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [path]
        return [p for i, (x, y) in enumerate(zip(a, b)) for p in _diff(x, y, path + '/' + str(i))]
    return [] if type(a) is type(b) and a == b else [path]


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path / 'source-only-data')
    doc = supplied(demo_document('source-only-active-preparation'), profile='Obyt1', residential=True)
    doc.revision = 12
    # No real product or building claim: the original is an explicit fictional
    # specification, registered and reviewed through the normal source ledger.
    original = b'SYNTHETIC source: independently authored mCHP curves and availability; no actual installation.\n'
    source_sha = hashlib.sha256(original).hexdigest()
    asset = dict(id='active-original', filename='active-source.txt', kind='document',
        sha256=source_sha, bytes=len(original), pages=1, preview=False)
    doc.evidence.append(asset)
    source = store.DATA / 'evidence' / doc.id / asset['id'] / asset['filename']
    source.parent.mkdir(parents=True)
    source.write_bytes(original)
    doc.source_data = dict(version=1, facts=[], pages=[dict(asset_id=asset['id'], page=1,
        status='extracted', method='text', note='Prepared fictional specialist data are explicitly recorded as PENB input; no annual result or approval.',
        fact_ids=[], sha256=source_sha)])
    cfg = penb_workflow.configuration(doc)
    compiled = penb_project_adapter.compile_project(doc, cfg)
    profiles = {}
    policies = {}
    for role in ('actual', 'classification'):
        p = chp_profile(compiled['actual'], compiled['services'], role=role)
        raw = p.model_dump(mode='json')
        raw['profile'].update(location='EXT', recoverable_zone_id=None)
        # Deliberately stale context, but all real typed equipment/schedules
        # remain supplied; the preparer must repair only these two operands.
        raw.update(physical_input_sha256='a' * 64, services_sha256='b' * 64)
        profiles[role] = raw
        national = policy(gross=True).model_dump(mode='json')
        national['assessment_role'] = role
        policies[role] = national
    heating = deepcopy(penb.input_map(doc)['heating'])
    heating['source_refs'] = [dict(asset_id=asset['id'], page=1)]
    heating['value']['pipeline_systems'] = dict(chp=profiles, chp_national=policies)
    legal = legal_request(area=90)
    legal['building_id'] = doc.id
    body = intake.Request.model_validate(dict(revision=doc.revision, inputs=[heating], legal_scope=legal))
    source_before = doc.model_dump_json()

    def forbidden(*args, **kwargs):
        pytest.fail('Read-only preparation must not access a database, create jobs, or execute any annual solver.')

    for name in ('connect', 'save', 'new_job', 'put_job', 'jobs'):
        monkeypatch.setattr(store, name, forbidden)
    monkeypatch.setattr(epb_building, 'calculate', forbidden)
    monkeypatch.setattr(penb_systems, 'calculate', forbidden)
    from backend import penb_pipeline_calculation, penb_active_ahu_annual, penb_chp_annual
    monkeypatch.setattr(penb_pipeline_calculation, 'calculate', forbidden)
    monkeypatch.setattr(penb_active_ahu_annual, 'calculate', forbidden)
    monkeypatch.setattr(penb_chp_annual, 'calculate_annual_chp', forbidden)
    # The API's genuine optimistic revision guard receives a typed immutable
    # project snapshot. No production database or FastAPI lifespan is started.
    def read(project_id):
        if project_id != doc.id:
            raise KeyError('Unknown synthetic project')
        return doc.model_copy(deep=True)
    monkeypatch.setattr(store, 'get', read)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    yield doc, body, source, client
    assert doc.model_dump_json() == source_before


def test_real_typed_api_prepares_one_next_save_and_changes_only_context_hashes(context):
    doc, body, _, client = context
    before = body.model_dump(mode='json')
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs', json=before)
    assert response.status_code == 200, response.text[:1000]
    receipt = response.json()
    prepared = penb.Configuration.model_validate(receipt['configuration'])
    assert prepared.revision == doc.revision
    assert receipt['expected_revision'] == doc.revision
    assert receipt['expected_stored_revision'] == doc.revision + 1
    assert not receipt['project_saved'] and not receipt['annual_calculation_performed']
    assert not receipt['calculation_methods_accepted'] and not receipt['can_issue']
    assert body.model_dump(mode='json') == before
    after = prepared.inputs[0].model_dump(mode='json')
    changed = set(_diff(before['inputs'][0], after))
    expected = {'/value/pipeline_systems/chp/' + role + '/' + field
                for role in ('actual', 'classification')
                for field in ('physical_input_sha256', 'services_sha256')}
    assert changed == expected
    assert len(receipt['source_design_changes']) == 2
    # Repeat the ordinary source intake and compiler over the optimistic
    # draft; do not trust the preparer's receipt booleans or hash claims.
    draft = penb.save_inputs(doc, prepared)
    draft.revision = doc.revision + 1
    workflow, selected = active.workflow(draft, penb_workflow.report(draft))
    cfg, bound = penb_pipeline._configuration(
        penb_pipeline.Request(revision=draft.revision, legal_scope=body.legal_scope), workflow)
    assert bound
    compiled = penb_project_adapter.compile_project(draft, cfg)
    plan = reference_plan(compiled, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'], selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    targets = {'actual':compiled['actual'], **{r:v['case'] for r,v in refs.items() if v is not None}}
    for role, profile in selected.chp.items():
        assert profile.physical_input_sha256 == hashlib.sha256(targets[role].model_dump_json().encode()).hexdigest()
        assert profile.services_sha256 == active.digest(compiled['services'])
    assert len({p.physical_input_sha256 for p in selected.chp.values()}) >= 2


def test_prepare_does_not_silently_accept_intervening_revision(context):
    doc, body, _, client = context
    bad = body.model_dump(mode='json'); bad['revision'] -= 1
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs', json=bad)
    assert response.status_code == 409, response.text[:1000]
    with pytest.raises(ValueError, match='project changed'):
        intake.prepare(doc, intake.Request.model_validate(bad))


def test_typed_AHU_and_CHP_keep_every_schedule_source_and_control_operand(context):
    doc, body, _, client = context
    records = penb.input_map(doc)
    zones = deepcopy(records['zones'])
    zid = doc.rooms[0].id
    zones['value']['calculation']['zones'][zid].update(
        mechanical_ventilation=True, heat_recovery_efficiency=0., fan_count=2)
    # First compile the supplied mechanical-use change as a normal draft.
    ventilation = deepcopy(records['ventilation'])
    ventilation['value'].update(mode='mechanical', details='Fictional explicit balanced outdoor-air treatment.')
    draft = penb.save_inputs(doc, penb.Configuration(revision=doc.revision, inputs=[zones, ventilation]))
    cfg = penb_workflow.configuration(draft)
    compiled = penb_project_adapter.compile_project(draft, cfg)
    a = ahu_profile(compiled['actual'], compiled['services']).model_dump(mode='json')
    z = a['zones'][0]
    z.update(zone_id=zid, air_volume_m3=compiled['services']['zones'][zid]['volume_m3'],
        unrecovered_flow_m3_h=[cfg.zones[zid].infiltration_air_changes * compiled['services']['zones'][zid]['volume_m3']] * 8760)
    a.update(physical_input_sha256='a' * 64, services_sha256='b' * 64)
    ahus = {'actual':deepcopy(a)}
    reference = deepcopy(a)
    reference['role'] = 'classification'
    reference['zones'][0].update(sensible_recovery_efficiency=0., moisture_recovery_efficiency=.20,
        reference_annual_heating_recovery_efficiency=0., reference_annual_moisture_recovery_efficiency=.20,
        reference_recovery_parameter_basis=basis('independent-residential-reference'),
        reference_hourly_recovery_method_basis=basis('independent-hourly-recovery-method'))
    ahus['classification'] = reference
    coil = dict(zone_id=zid, source_basis=basis('coil-source'), heating_distribution_efficiency=1.,
        heating_distribution_basis=basis('heater-boundary'), heating_source='building_heating_plant',
        cooling_method='absent_no_cooling_or_dehumidification', cooling_source=None,
        cooling_control='enabled_interval_request_following_f_op_1_no_heat_reuse',
        cooling_control_basis=basis('coil-control'), cooling_distribution_efficiency=1.,
        cooling_emission_efficiency=1., cooling_network_basis=basis('coil-not-room'),
        external_cooling_controls=dict(controls(False), control_powers_kw=[0.]), reference_seasonal_eer=None)
    ventilation['source_refs'] = [dict(asset_id='active-original', page=1)]
    ventilation['value']['pipeline_systems'] = dict(ahu=ahus,
        coil_supplies={r:[deepcopy(coil)] for r in ahus})
    raw = body.model_dump(mode='json')
    raw['inputs'].extend([penb.Input.model_validate(zones).model_dump(mode='json'),
                          penb.Input.model_validate(ventilation).model_dump(mode='json')])
    typed = intake.Request.model_validate(raw)
    before = typed.model_dump(mode='json')
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs', json=before)
    assert response.status_code == 200, response.text[:1000]
    prepared = response.json()['configuration']
    after = {r['key']:r for r in prepared['inputs']}
    for row in before['inputs']:
        changed = set(_diff(row, after[row['key']]))
        family = 'chp' if row['key'] == 'heating' else 'ahu' if row['key'] == 'ventilation' else None
        expected = {'/value/pipeline_systems/' + family + '/' + role + '/' + field
                    for role in ('actual', 'classification')
                    for field in ('physical_input_sha256', 'services_sha256')} if family else set()
        assert changed == expected
    assert response.json()['numeric_equipment_schedules_and_source_operands_unchanged']


@pytest.mark.parametrize('change', ['missing', 'changed'])
def test_missing_or_changed_registered_original_blocks_preparation(context, change):
    doc, body, source, client = context
    if change == 'missing':
        source.unlink()
    else:
        source.write_bytes(b'Changed original; the registered hash is now stale.')
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs', json=body.model_dump(mode='json'))
    assert response.status_code == 422, response.text[:1000]


@pytest.mark.parametrize('field,value', [('building_id','another-building'), ('energy_reference_area_m2',91.)])
def test_prepared_context_cannot_be_bound_to_another_legal_building_or_area(context, field, value):
    doc, body, _, client = context
    raw = body.model_dump(mode='json'); raw['legal_scope'][field] = value
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs', json=raw)
    assert response.status_code == 422, response.text[:1000]


def test_preparation_rejects_duplicate_input_records_and_caller_approval(context):
    doc, body, _, client = context
    raw = body.model_dump(mode='json')
    raw['inputs'].append(deepcopy(raw['inputs'][0]))
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs', json=raw)
    assert response.status_code == 422, response.text[:1000]
    raw = body.model_dump(mode='json'); raw['calculation_methods_accepted'] = True
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs', json=raw)
    assert response.status_code == 422, response.text[:1000]
