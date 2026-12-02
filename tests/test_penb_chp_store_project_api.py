from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend import penb_active_systems, penb_project_adapter, penb_solar_thermal_main, penb_workflow
from backend.app import app
from backend import app as app_module
from test_penb_chp_store_main import _design, source


def test_project_api_binds_current_operands_before_running(source, monkeypatch):
    calls = []
    project = SimpleNamespace(revision=4)
    monkeypatch.setattr(app_module.store, 'get', lambda _: project)
    monkeypatch.setattr(app_module.source_data, 'require_ready', lambda doc: None)
    monkeypatch.setattr(penb_active_systems, 'recorded', lambda doc: (None, {}))
    monkeypatch.setattr(penb_solar_thermal_main, 'registered_system', lambda doc: None)
    monkeypatch.setattr(penb_workflow, 'configuration', lambda doc: source['configuration'])
    monkeypatch.setattr(penb_project_adapter, 'compile_project',
                        lambda doc, cfg: dict(actual=source['case'], services=source['services']))

    def calculate(case, *, include_hourly):
        assert case is source['case'] and include_hourly
        calls.append(case)
        return source['thermal']

    monkeypatch.setattr(app_module.epb_building, 'calculate', calculate)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    path = '/api/projects/building/penb/thermal-storage/chp-solar-diagnostic'
    prepared = client.get(path, params={'revision': 4})
    assert prepared.status_code == 200, prepared.text
    hashes = {key: value for key, value in prepared.json().items() if key.endswith('_sha256')}
    design = app_module.penb_chp_store_main.Design.model_validate(_design(source)).model_dump(mode='json')
    assert {key: design[key] for key in hashes} == hashes
    invalid = design | {'services_sha256': '0' * 64}
    assert client.post(path, json={'revision': 4, 'design': invalid}).status_code >= 400
    assert not calls

    def references(current_design, compiled, configuration):
        assert current_design.physical_input_sha256 == hashes['physical_input_sha256']
        assert compiled['actual'] is source['case'] and configuration is source['configuration']
        return {'can_issue': False, 'cases': {}}

    monkeypatch.setattr(app_module.penb_chp_store_main, 'calculate_reference_cases', references)
    result = client.post(path, json={'revision': 4, 'design': design, 'include_reference_cases': True})
    assert result.status_code == 200, result.text[:1000]
    book = result.json()
    assert len(calls) == 1 and not book['can_issue']
    assert len(book['physical_result']['hourly']) == 8760
    assert book['working_reference_cases'] == {'can_issue': False, 'cases': {}}
    assert {key: book['source_binding'][key] for key in hashes} == hashes
