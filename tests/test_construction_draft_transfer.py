"""Source assignments must survive an unavailable analytical model without passing it."""
import pytest
from fastapi.testclient import TestClient
from backend import construction_inputs as ci, document_building as db, building_completion as bc, source_data as sd
from backend.app import app
from test_document_building import fixture


def draft(monkeypatch):
    d, r = fixture()
    d = db.save(d, r)
    d.building = bc.build(d)
    # The catalog must remain readable even if the analytical compiler fails.
    # A smaller drawing rooftop is supported, so do not use that valid shape
    # as the failure fixture. Exercise the unavailable-compiler contract here.
    def unavailable(_):
        raise ValueError('Analytický kompilátor: testovaná nedostupná geometrie.')
    monkeypatch.setattr('backend.geometry.horizontal_faces', unavailable)
    monkeypatch.setattr(sd, 'inventory', lambda _: [dict(asset_id='plan', page=1, sha256='abc', visual_required=True, read_error=None, filename='plan.txt')])
    return d


def test_catalog_read_exposes_schema_and_specific_geometry_failure(monkeypatch):
    d = draft(monkeypatch)
    monkeypatch.setattr('backend.app.store.get', lambda _: d)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        response = client.get('/api/projects/drawing-test/construction-inputs')
    assert response.status_code == 200
    data = response.json()
    assert data['request_schema'] and data['available_surfaces'] == []
    assert data['analytical_geometry_available'] is False
    assert 'testovaná nedostupná geometrie' in data['analytical_geometry_issue']


def test_physical_source_assignment_is_saved_without_false_consumption(monkeypatch):
    d = draft(monkeypatch)
    before = ci.geometry_signature(d)
    q = ci.Request(revision=d.revision, types={'roof': dict(name='Source roof', kind='roof', u_w_m2k=.28,
        layers=[dict(name='Documented insulation', thickness_m=.05)],
        source_refs=[dict(asset_id='plan', page=1, locator='Actual roof source table', method='visual')],
        note='Source construction; spatial assignment remains inferred.')},
        assignments={'ground-roof': dict(construction_id='roof', basis='inferred', note='Known physical roof part, analytical pairing unresolved.')})
    preview = ci.preview(d, q)
    saved = ci.apply(d, ci.Apply(**q.model_dump(), preview_sha256=preview['preview_sha256']))
    report = ci.assess(saved)
    assert ci.geometry_signature(saved) == before
    assert saved.construction_inputs['assignments']['ground-roof']['construction_id'] == 'roof'
    assert report['consumption']['used_types'] == []
    assert report['catalog_types_not_consumed'] == ['roof']
    assert any(i['code'] == 'construction_analytical_geometry_unavailable' for i in report['issues'])
    with pytest.raises(ValueError, match='Neuzavřené'):
        ci.apply_operational_model(saved, {})
