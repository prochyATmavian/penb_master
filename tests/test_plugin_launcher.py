import importlib.util,json
from pathlib import Path
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('plugin_launcher',ROOT/'integrations/plugins/rebuild-assistant/scripts/launch_mcp.py');launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)


def test_launcher_requires_spatial_sealing_contract():
    contract=dict(version=3,backend_blocks_physical_failures=True,backend_blocks_source_data_loss=True,backend_checks_spatial_sealing=True)
    assert launcher.supports_quality_contract(contract)
    assert not launcher.supports_quality_contract({**contract,'version':2})
    for flag in ['backend_blocks_physical_failures','backend_blocks_source_data_loss','backend_checks_spatial_sealing']:
        assert not launcher.supports_quality_contract({**contract,flag:False})


def test_launcher_preserves_venv_executable_symlink(tmp_path,monkeypatch):
    (tmp_path/'runtime.json').write_text(json.dumps({'workspace':str(ROOT),'api':'http://127.0.0.1:8765'}))
    monkeypatch.setattr(launcher,'ROOT',tmp_path)
    for name in ['REBUILD_WORKSPACE','REBUILD_PYTHON','REBUILD_API']:monkeypatch.delenv(name,raising=False)
    calls=[]
    def run(args,**kwargs):calls.append(args);return SimpleNamespace(returncode=0)
    monkeypatch.setattr(launcher.subprocess,'run',run)
    workspace,python,api,cfg=launcher.configuration()
    assert str(python)==str(ROOT/'.venv/bin/python')
    assert calls[0][0]==str(ROOT/'.venv/bin/python')


def test_launcher_rejects_external_api_before_starting_runtime(tmp_path,monkeypatch):
    (tmp_path/'runtime.json').write_text(json.dumps({'workspace':str(ROOT),'api':'https://example.com'}));monkeypatch.setattr(launcher,'ROOT',tmp_path)
    for name in ['REBUILD_WORKSPACE','REBUILD_PYTHON','REBUILD_API']:monkeypatch.delenv(name,raising=False)
    with pytest.raises(ValueError,match='lokální'):launcher.configuration()


@pytest.mark.parametrize('missing',[None,'/api/penb/alternative-studies/schema',
    '/api/projects/{project_id}/penb/alternative-studies',
    '/api/projects/{project_id}/penb/alternative-studies/preview',
    '/api/penb/alternative-studies/calculation-schema',
    '/api/projects/{project_id}/penb/alternative-studies/calculation-preview',
    '/api/projects/{project_id}/penb/alternative-studies/run',
    '/api/projects/{project_id}/penb/alternative-studies/runs',
    '/api/projects/{project_id}/penb/alternative-studies/files/{job_id}/{filename}'])
def test_launcher_requires_real_H1_routes_before_advertising_new_tools(monkeypatch,missing):
    from backend.app import app
    actual=app.openapi();paths=dict(actual['paths'])
    if missing is not None:paths.pop(missing)
    class Response:
        def __init__(self,body):self.body=json.dumps(body).encode()
        def read(self):return self.body
        def __enter__(self):return self
        def __exit__(self,*args):pass
    def urlopen(url,**kwargs):
        if url.endswith('/api/status'):return Response(dict(mode='local-no-sunio-database'))
        if url.endswith('/openapi.json'):return Response(dict(paths=paths))
        if url.endswith('/api/reconstruction/schema'):
            return Response(dict(quality_contract=dict(version=3,backend_blocks_physical_failures=True,
                backend_blocks_source_data_loss=True,backend_checks_spatial_sealing=True)))
        pytest.fail('Unexpected launcher request '+url)
    monkeypatch.setattr(launcher.urllib.request,'urlopen',urlopen)
    if missing is None:assert launcher.status('http://127.0.0.1:8765')['mode']=='local-no-sunio-database'
    else:
        with pytest.raises(ValueError,match='starší'):launcher.status('http://127.0.0.1:8765')
