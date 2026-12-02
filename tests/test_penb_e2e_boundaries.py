"""A local test deployment must load its own modules without cross-origin access."""
import pytest
from fastapi.testclient import TestClient
from backend.app import app


@pytest.mark.parametrize('port',[8765,8766,49477])
@pytest.mark.parametrize('origin_host',['127.0.0.1','localhost'])
def test_local_browser_can_load_its_own_module_origin(port,origin_host):
    client=TestClient(app,base_url=f'http://127.0.0.1:{port}')
    response=client.get('/app.js',headers={'Origin':f'http://{origin_host}:{port}'})
    assert response.status_code==200
    assert 'javascript' in response.headers['content-type']


@pytest.mark.parametrize('origin',['http://evil.example','null','http://127.0.0.1:8765.evil.example','http://127.0.0.1:9999'])
def test_foreign_origin_and_other_local_port_remain_blocked(origin):
    client=TestClient(app,base_url='http://127.0.0.1:8766')
    assert client.get('/app.js',headers={'Origin':origin}).status_code==403
