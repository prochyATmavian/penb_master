import pytest
from fastapi.testclient import TestClient

from backend import document_building, intake_agent, intake_flow, penb_working_zones, store
from backend.app import app
from test_document_building import fixture


def test_working_zones_cover_gable_openings_without_accepting_estimated_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    store.init()
    doc, recipe = fixture()
    block = recipe.blocks[0]
    block.trace.points = [(.1, .9), (.6, .9), (.6, .4), (.1, .4)]
    block.height = 4
    block.roof_kind = 'gable'
    block.roof_attic_present = False
    block.roof_rise_m = 5
    block.ridge_axis = 'x'
    recipe.rooflights.append(document_building.Rooflight(id='sky', block_id=block.id, installation='roof_plane',
        trace=dict(sheet_id='ground', points=[(.43, .76), (.47, .76), (.47, .72), (.43, .72)]),
        reference=block.reference))
    for story, z, depth, length in [(2, 3, 4, 8.4), (3, 6, 4, 4)]:
        asset_id = f'plan-{story}'
        doc.evidence.append(dict(id=asset_id, kind='document', pages=1, sha256=str(story)*64, filename=f'{asset_id}.pdf'))
        ref = block.reference.model_copy(update={'asset_id': asset_id})
        recipe.sheets.append(recipe.sheets[0].model_copy(update={'id': asset_id, 'asset_id': asset_id, 'story': story}))
        recipe.visual_details.append(document_building.VisualDetail(
            id=f'slab-{story}', name=f'Floor {story}', block_id=block.id, kind='slab', center=(2.15, 5, z-.15),
            size=(depth-.3, length, .3), color='#d4c7ac', reference=ref))
    for name, story, offset, width, height, sill in [
        ('O2', 2, 1.4, .8, 1.4, 3.4), ('D22', 2, 4, 2, 2.2, 3), ('O3', 3, 4.7, .6, 1.4, 6.6),
    ]:
        block.openings.append(document_building.Aperture(id=name, wall=3, kind='door' if name=='D22' else 'window',
            offset=offset, width=width, height=height, sill=sill, reference=block.reference.model_copy(update={'asset_id': f'plan-{story}'})))
    doc = document_building.save(doc, recipe)
    doc.building = document_building.build(doc)
    doc = store.get(store.save(doc).id)
    assert penb_working_zones.status(doc)['status'] == 'available'

    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = f'/api/projects/{doc.id}/intake-flow/working-zones'
    assert client.post(url, json={'revision': doc.revision+1}).status_code == 409
    response = client.post(url, json={'revision': doc.revision})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['geometry_closed'] and report['aperture_count'] == 5
    assert {opening['id']: opening['story'] for opening in report['openings']} == {'O2': 2, 'D22': 2, 'O3': 3}
    assert {floor['story']: [mark['code'] for mark in floor['marks']] for floor in report['floors']} == {
        2: ['O2', 'D22'], 3: ['O3']}
    artifact = client.get(report['download_url']).json()
    assert artifact['apertures']['max_outside_parent_area_m2'] == pytest.approx(0)
    assert all('thermal_role' not in zone for zone in artifact['thermal_zones'])
    assert store.get(doc.id).model_dump() == doc.model_dump()
    assert 'O2' in intake_agent.penb_geometry_blocker(doc)
    changed = doc.model_copy(deep=True)
    changed.evidence[-1]['sha256'] = 'f'*64
    assert penb_working_zones.status(changed)['status'] == 'available'


def test_open_geometric_gate_does_not_stop_penb_input_preparation(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    store.init()
    doc, _ = fixture()
    doc = store.save(doc)
    job = store.new_job(doc.id, 'intake-agent', doc.revision)
    job.update(stage='penb')
    store.put_job(job)
    monkeypatch.setattr(intake_agent, 'penb_geometry_blocker', lambda _: 'Otevřené zóny pro O2.')
    attempts = []

    def run(active, folder, instructions, timeout):
        attempts.append(instructions)
        return 'Pracovní vstupy jsou připravené.', True

    monkeypatch.setattr(intake_agent, 'run_attempt', run)
    monkeypatch.setattr(intake_agent, 'finalize_job', lambda *_: None)
    intake_agent.worker(job)
    assert len(attempts) == 1 and 'Otevřené zóny pro O2.' in attempts[0]
    assert 'pokračuj v přípravě všech podkladů' in attempts[0]


def test_legacy_photo_approval_survives_analytical_construction_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    store.init()
    doc, _ = fixture()
    doc = store.save(doc)
    job = store.new_job(doc.id, 'intake-agent', doc.revision)
    job.update(stage='actual', status='complete')
    store.put_job(job)
    review = dict(job_id=job['id'], fact_ids=[])
    doc.photo_evidence = {'actual_review': review}
    doc = store.save(doc, expected=doc.revision, actor='photo-evidence')
    monkeypatch.setattr(intake_flow.actual_state, 'state', lambda d: dict(review=d.photo_evidence['actual_review'], photo_count=1))
    ledger = intake_flow.ledger(doc)
    ledger.actual_approvals.append(intake_flow.ActualApproval(id='original-approval', job_id=job['id'],
        content_sha256=intake_flow.actual_approval_sha(doc, review, legacy=True), created=store.now()))
    doc.intake_flow = ledger.model_dump(mode='json')
    doc = store.save(doc, expected=doc.revision, actor='human-ui', description='Schválení 3D modelu po zapracování fotografií')
    prepared = doc.model_copy(update={'construction_inputs': {'assemblies': {'wall-u': .25}}})
    assert intake_flow.actual_model_review(prepared, ledger)['approved']
    changed = prepared.model_copy(update={'site_context': {'registration': {'north_deg': 30}}})
    assert not intake_flow.actual_model_review(changed, ledger)['approved']
