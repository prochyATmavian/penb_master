import copy
import json

import pytest
from fastapi.testclient import TestClient

from backend import calculation_review as review, energy, ground, store, source_data
from backend import app as api
from backend.models import demo_document


def seasonal(doc):
    weather = None
    profiles = {}
    for v in [None, *doc.variants]:
        model, weather = energy.epjson(doc, v, apply_ground=False)
        profiles[v.id if v else 'baseline'] = dict(converged=True,
            input_model_sha256=ground.model_hash(model), floor_monthly_c=[15]*12)
    doc.settings.ground_mode = 'seasonal-foundation'
    doc.ground_model = dict(method=ground.SLAB_METHOD, soil=ground.soil(doc),
                           weather=dict(sha256=ground.file_hash(weather['path'])), profiles=profiles)
    return doc


def test_missing_variant_and_stale_soil_rejected_before_worker(monkeypatch, tmp_path):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    doc = seasonal(demo_document('check-soil'))
    del doc.ground_model['profiles'][doc.variants[0].id]
    r = review.report(doc)
    assert r['scenarios'][0]['ready'] and not r['ready']
    assert r['blockers'][0]['scenario_id'] == doc.variants[0].id
    assert doc.variants[0].name in r['blockers'][0]['message']
    monkeypatch.setattr(energy.subprocess, 'check_output', lambda *a,**kw: pytest.fail('Solver must not start'))
    job = dict(id='blocked-worker', project_id=doc.id, revision=doc.revision, status='queued')
    monkeypatch.setattr(store, 'put_job', lambda j: None)
    monkeypatch.setattr(energy, 'put_job', lambda j: None)
    energy.compare(job, doc)
    assert job['status'] == 'failed' and 'zemin' in job['error']
    assert not (tmp_path/'runs').exists()
    doc = seasonal(demo_document('stale-soil'))
    doc.settings.soil_conductivity += .1
    assert all(not s['ready'] for s in review.report(doc)['scenarios'])


def test_native_defaults_are_not_documented_and_unused_values_not_listed():
    doc = demo_document('native-values')
    before = doc.model_dump()
    r = review.report(doc)
    assert r['ready'] and not r['input_counts'].get('documented')
    assert any(v['parameter'] == 'Teplota chlazení' and v['value'] == 27 and v['basis'] == 'default' for v in r['inputs'])
    assert any(v['parameter'] == 'U základní konstrukce' and v['value'] == doc.settings.wall_u for v in r['inputs'])
    assert any(v['parameter'] == 'Vytápění a chlazení' and 'Ideal Loads' in v['value'] for v in r['inputs'])
    assert doc.model_dump() == before
    assert r['review_sha256'] == review.report(doc)['review_sha256']


def test_cached_review_rechecks_actual_source_bytes(monkeypatch, tmp_path):
    import hashlib
    monkeypatch.setattr(store, 'DATA', tmp_path)
    d = demo_document('cached-source')
    path = tmp_path/'evidence'/d.id/'plan'/'plan.txt'
    path.parent.mkdir(parents=True)
    path.write_text('Documented wall U=1.4')
    d.evidence = [dict(id='plan',filename='plan.txt',kind='document',sha256=hashlib.sha256(path.read_bytes()).hexdigest())]
    d = source_data.record(d, source_data.Record(revision=d.revision,
        facts=[dict(id='wall-u',subject='Wall assembly',property='wall_u',status='documented',value=1.4,
            unit='W/m2K',scope='whole_building',targets=['/settings/wall_u'],
            source_refs=[dict(asset_id='plan',page=1,locator='Wall U table',method='text')],note='Known value applies to the whole wall assembly.')],
        pages=[dict(asset_id='plan',page=1,status='extracted',method='text',fact_ids=['wall-u'],note='Reviewed the full source text and U value.')]))
    assert review.report(d)['ready']
    path.write_text('Different source contents must invalidate the cached review')
    after = review.report(d)
    assert not after['ready']
    assert any(b['code']=='source_page_unreviewed' for b in after['blockers'])


def test_actual_heterogeneous_u_with_unknown_mass_and_domain_only(monkeypatch):
    from test_construction_inputs import applied
    from test_document_building import fixture
    from backend import document_building,building_completion,thermal_zoning
    d, req = fixture()
    d = document_building.save(d, req)
    d.building = building_completion.build(d)
    monkeypatch.setattr(source_data, 'inventory', lambda d: [dict(asset_id='plan', page=1, sha256='abc', visual_required=True, read_error=None, filename='plan.txt')])
    d = thermal_zoning.preview(d, infer_doorways=False)['preview_document']
    from backend.models import Document
    d = applied(Document.model_validate(d))
    for c in d.construction_inputs['types'].values():
        for l in c['layers']:
            l['rho_kg_m3'] = l['c_j_kgk'] = None
    # This test isolates native catalog provenance from source-page triage.
    monkeypatch.setattr(source_data, 'assess', lambda d: dict(applicable=False,ready=True,issues=[],pages=[],facts=[dict(id='declared',subject='Boiler data',property='efficiency',value=1.03,unit='1',status='documented',state='existing',transfer_status='documented_registered',transfer_label='Pouze zadání PENB',source_refs=[],actual_targets=[dict(path='/penb/inputs/systems',matches=True)],note='Not an operational Ideal Loads efficiency.')],counts=dict(documented_registered=1),page_counts=dict(total=1,reviewed=1),model_state='existing'))
    monkeypatch.setattr(source_data, 'require_ready', lambda d: None)
    r = review.report(d)
    assert any(v['subject'] == 'source-wall' and v['value'] == .822 and v['basis'] == 'documented' for v in r['inputs']), r['blockers']
    assert not any(v['subject'] == 'source-wall' and v['parameter']=='U základní konstrukce' and v['value'] == d.settings.wall_u for v in r['inputs'])
    assert any(v['subject'] == 'source-wall' and v['parameter'] == 'Hustota' and v['value'] == d.settings.wall_density and v['basis'] == 'default' for v in r['inputs'])
    assert 'unused' in r['unused_catalog_types']
    assert r['source_facts'][0]['transfer_status'] == 'documented_registered'
    assert not any(v['value'] == 1.03 for v in r['inputs'] if isinstance(v['value'], (int,float)))


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    store.init()
    return TestClient(api.app, base_url='http://127.0.0.1:8765')


def test_api_blocks_missing_variant_without_creating_job(client):
    d = seasonal(demo_document('api-block'))
    d.approved_revision = d.revision
    d.ground_model['profiles'].pop(d.variants[0].id)
    store.save(d)
    d = store.get(d.id)
    store.approve(d.id,d.revision)
    response = client.post(f'/api/projects/{d.id}/simulate',json=dict(revision=d.revision,accept_assumptions=True))
    assert response.status_code == 422 and d.variants[0].name in response.json()['detail']
    assert store.jobs(d.id) == []


def test_api_requires_current_review_and_saves_exact_snapshot(client, monkeypatch):
    d = store.save(demo_document('api-review'))
    store.approve(d.id,d.revision)
    url = f'/api/projects/{d.id}'
    r = client.get(url+'/calculation-review')
    assert r.status_code == 200
    report = r.json()
    for token in [None, 'stale']:
        body = dict(revision=d.revision,accept_assumptions=True,calculation_review_sha256=token)
        response = client.post(url+'/simulate',json=body)
        assert response.status_code == 422 and 'přehled' in response.json()['detail']
        assert not store.jobs(d.id)
    queued = []
    monkeypatch.setattr(api.POOL, 'submit', lambda *args: queued.append(args))
    response = client.post(url+'/simulate',json=dict(revision=d.revision,accept_assumptions=True,calculation_review_sha256=report['review_sha256']))
    assert response.status_code == 200, response.text
    job = response.json()
    assert len(queued) == 1
    saved = client.get('/api/jobs/'+job['id']+'/calculation-review')
    assert saved.status_code == 200 and saved.json() == report
    assert store.get(d.id).revision == d.revision
    changed = copy.deepcopy(d)
    changed.settings.gains_w_m2 += 1
    with pytest.raises(ValueError,match='přehled'):
        review.require_ready(changed,report['review_sha256'])
