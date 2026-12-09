"""Assertions for the tunnel-only manual server deployment."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from studio import private_server, agent
from test_workflow import isolate, payload

ORIGIN = "http://127.0.0.1:8791"


@pytest.fixture
def client(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(agent, "binary", lambda: None)
    with TestClient(private_server.app, base_url=ORIGIN) as client:
        yield client


def test_private_access(client):
    assert client.get("/").headers["x-frame-options"] == "DENY"
    for path in ("/main.js", "/style.css", "/engine-ui/vue.js", "/assets/favicon.svg", "/studio/catalog"):
        assert client.get(path).status_code == 200
    url = "/studio/projects"
    assert client.get(url, headers={"Host": "outside.invalid"}).status_code == 400
    assert client.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    for origin in ("", "null", "https://outside.invalid", "http://127.0.0.1:8788"):
        headers = {"origin": origin} if origin else {}
        assert client.post(url, headers=headers, json={"name": "Blocked"}).status_code == 403
    headers = {"origin": ORIGIN}
    assert client.post(url, headers=headers, data={"name": "x"}).status_code == 415
    assert client.post(url, headers={**headers, "Content-Length": "99999999"}, json={}).status_code == 413
    assert client.get(url).json() == []
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws", headers=headers):
            pytest.fail("WebSocket upgrade was accepted")
    assert closed.value.code == 1008


def test_manual_only(client):
    client.headers["origin"] = ORIGIN
    project = client.post("/studio/projects", json={"name": "Test"}).json()
    base = "/studio/projects/" + project["id"]
    assert client.get(base).status_code == 200
    for action in ("analyze", "prepare", "files", "note", "answer", "calculate", "cancel", "sample"):
        assert client.post(base + "/" + action, json={}).status_code == 404
    assert client.get("/api/projects/" + project["id"] + "/assets/test").status_code == 404
    manual = base + "/manual"
    form = client.get(manual).json()
    assert client.post(manual, json=payload(form)).is_success
    assert client.get(manual).json()["saved"]
    assert client.get(manual).headers["cache-control"] == "no-store"
