import base64
import hashlib
import json
import time
from contextlib import closing
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
import fitz
import pytest
from studio import accounts, portal, bridge
from test_workflow import isolate

BASE = "http://127.0.0.1:8788"
ROOT = "/studio/projects"
CREDS = {"login": "penb", "password": "test-only-admin-846"}
USER = {"login": "tester@example.invalid", "password": "test-only-random-927"}


NOTICE = {"version": "2026-12-14", "acknowledged": True}


@pytest.fixture
def client(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(bridge, "DATA", tmp_path)
    monkeypatch.setattr(bridge, "links", {})
    monkeypatch.setattr(bridge, "tasks", {})
    tmp_path.mkdir(exist_ok=True)
    file = tmp_path / "admin"
    file.write_text(accounts.password_hash(CREDS["password"]))
    monkeypatch.setenv("PENB_ADMIN_HASH", str(file))
    monkeypatch.setenv("PENB_DESKTOP", "1")
    accounts.limits.clear()
    with TestClient(portal.app, base_url=BASE, headers={"Origin": BASE}) as c:
        yield c


def auth(c, credentials=CREDS):
    response = c.post("/auth/login", json=credentials)
    assert response.status_code == 200, response.text
    value = response.headers["set-cookie"]
    assert "Secure" in value and "HttpOnly" in value and "SameSite=lax" in value
    c.headers["cookie"] = value.split(";")[0]
    return response.json()["user"]


def test_registration_and_isolation(client):
    c = client
    assert c.get("/auth/session").json()["user"] is None
    assert c.get(ROOT).status_code == 401
    assert c.post("/auth/register", json=dict(USER, privacy=NOTICE, name="Eva Nová", admin=True)).status_code == 422
    assert c.post("/auth/register", json=dict(USER, privacy=NOTICE, name="Eva Nová")).status_code == 202
    assert c.post("/auth/login", json=USER).status_code == 403
    assert c.post("/auth/login", json=CREDS, headers={"Origin": "https://evil.invalid"}).status_code == 403
    assert auth(c)["admin"]
    notification = c.get("/auth/notifications").json()[0]
    assert notification["status"] == "pending" and "verifier" not in notification
    action = "/auth/notifications/" + str(notification["id"]) + "/approve"
    assert c.post(action, json={}).is_success
    assert c.post(action, json={}).status_code == 409
    p = ROOT + "/" + c.post(ROOT, json={"name": "Private A"}).json()["id"]
    assert c.get(p).is_success
    assert c.post(p + "/note", json={"revision": 1, "text": "Test"}).is_success
    assert c.post("/auth/logout", json={}).is_success
    assert c.get(p).status_code == 401
    assert not auth(c, USER)["admin"]
    assert c.get(ROOT).json() == []
    assert c.get("/auth/notifications").status_code == 403
    assert c.post(action, json={}).status_code == 403
    for path in (p, p + "/manual", p + "/download/penb.pdf", p + "/desktop",
                 p.replace("/studio/", "/api/") + "/assets/00000000-0000-0000-0000-000000000000"):
        assert c.get(path).status_code == 404
    for suffix in ("desktop/connect", "prepare", "manual", "note", "analyze"):
        assert c.post(p + "/" + suffix, json={}).status_code == 404
    own = c.post(ROOT, json={"name": "B"}).json()
    assert c.get(ROOT).json()[0]["id"] == own["id"]
    assert c.get(ROOT + "/" + own["id"] + "/manual").is_success
    assert c.get("/.env").status_code == 404


def test_rejection_and_pairing(client):
    c = client
    c.post("/auth/register", json=dict(USER, privacy=NOTICE, name="Test"))
    auth(c)
    uid = c.get("/auth/notifications").json()[0]["id"]
    assert c.post(f"/auth/notifications/{uid}/reject", json={}).is_success
    assert c.post("/auth/login", json=USER).status_code == 403
    p = ROOT + "/" + c.post(ROOT, json={"name":"Test"}).json()["id"]
    assert not c.get(p+"/desktop").json()["connected"]
    assert c.post(p+"/note", json={"text":"2 byty", "revision":1}).is_success
    assert c.post(p+"/analyze", json={"revision":2}).status_code == 409
    code = c.post(p+"/desktop/connect", json={}).json()["code"]
    d = TestClient(portal.app, base_url=BASE)
    d.headers["X-Penb-Desktop"] = d.post("/desktop/pair", json={"code":code}).json()["token"]
    assert d.post("/desktop/pair", json={"code":code}).status_code == 403
    assert d.get(ROOT).status_code == 401
    assert c.get(p+"/desktop").json()["connected"]
    assert c.post(p+"/analyze", json={"revision":2}).is_success
    for _ in range(80):
        task = d.post("/desktop/next", json={"available":True}).json().get("task")
        if task:
            break
        time.sleep(.1)
    assert task and "2 byty" in task["prompt"]
    assert d.post("/desktop/read", json={"id":task["id"]}).status_code == 403
    assert d.post("/desktop/read", json={"id":task["id"], "tool":"page_text","arguments":{"asset_id":"../../etc/passwd"}},
                  headers={"X-Penb-Desktop":task["reader"]}).status_code == 403
    result = {"observations":[],"legible":True,"technical_notes":"2 byty","room_schedules":[],
              "uniform_clear_height_m":None, "calculation_values":[], "calculation_surfaces":[], "heated_storeys":None}
    payload = {"id":task["id"],"answer":result}
    assert d.post("/desktop/finish", json=payload).is_success
    assert d.post("/desktop/finish", json=payload).status_code == 409
    for _ in range(80):
        state = c.get(p).json()
        if state["phase"] != "analyzing":
            break
        time.sleep(.1)
    assert state["phase"] == "questions",state.get("job")
    assert c.post("/auth/logout", json={}).is_success
    assert d.post("/desktop/next", json={}).status_code == 401


def connect_codex(browser, api):
    protected = api.get("/.well-known/oauth-protected-resource/mcp").json()
    discovery = api.get("/.well-known/oauth-authorization-server").json()
    assert protected["authorization_servers"][0].rstrip("/") == discovery["issuer"].rstrip("/")
    assert "none" in discovery["token_endpoint_auth_methods_supported"]
    resource = protected["resource"]
    register = urlsplit(discovery["registration_endpoint"]).path
    metadata = dict(token_endpoint_auth_method="none", grant_types=["authorization_code", "refresh_token"],
                    redirect_uris=["https://example.invalid/callback"])
    assert api.post(register, json=metadata).status_code == 400
    metadata["redirect_uris"] = ["http://127.0.0.1:8000/callback/test"]
    client_id = api.post(register, json=metadata).json()["client_id"]
    redirect_uri = "http://127.0.0.1:8001/callback/test"
    verifier = "test-verifier-value" * 3
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    authorize = api.get("/authorize", params=dict(
        response_type="code", client_id=client_id, redirect_uri=redirect_uri, resource=resource,
        code_challenge=challenge, code_challenge_method="S256", state="opaque-client-state",
    ), headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}, follow_redirects=False)
    assert authorize.status_code in {302, 307}, authorize.text
    consent_url = urlsplit(authorize.headers["location"])
    assert browser.get(consent_url.path + "?" + consent_url.query).status_code == 200
    consent_id = parse_qs(consent_url.query)["id"][0]
    decision = dict(id=consent_id, allow=True)
    assert api.post("/auth/codex-consent", json=decision).status_code == 403
    callback = urlsplit(browser.post("/auth/codex-consent", json=decision).json()["redirect"])
    params = parse_qs(callback.query)
    assert params["state"] == ["opaque-client-state"]
    assert callback.port == 8001
    assert browser.post("/auth/codex-consent", json=decision).status_code == 400
    exchange = dict(grant_type="authorization_code", client_id=client_id, code=params["code"][0],
                    redirect_uri=redirect_uri, code_verifier=verifier, resource=resource)
    assert api.post("/token", data=dict(exchange, code_verifier="x" * 50)).status_code == 400
    response = api.post("/token", data=exchange)
    assert response.status_code == 200, response.text
    assert api.post("/token", data=exchange).status_code == 400
    return client_id, response.json()


def mcp_request(api, method, params=None, token=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = "Bearer " + token
    return api.post("/mcp", headers=headers, json=dict(jsonrpc="2.0", id=1, method=method, params=params or {}))


def call_tool(api, token, name, **args):
    response = mcp_request(api, "tools/call", dict(name=name, arguments=args), token)
    assert response.status_code == 200, response.text
    return response.json()["result"]


def test_codex_from_project_returns_result_and_isolates_accounts(client, monkeypatch):
    c = client
    monkeypatch.setenv("PENB_CODEX_PLUGIN_ID", "penbmaster@test")
    monkeypatch.setenv("PENB_CODEX_PLUGIN_LOGINS", "penb")
    auth(c)
    assert c.get("/auth/session").json()["codex_plugin"]
    project = c.post(ROOT, json={"name": "Projekt pro Codex"}).json()["id"]
    path = ROOT + "/" + project
    with fitz.open() as pdf:
        pdf.new_page().insert_text((80, 90), "Testovy dokument: dva byty")
        upload = c.post(path + "/files", data={"revision": 1},
                        files={"files": ("podklad.pdf", pdf.tobytes(), "application/pdf")})
    assert upload.is_success, upload.text
    response = c.post(path + "/analyze", json={"revision": 2})
    assert response.status_code == 202, response.text
    job = response.json()
    prompt = parse_qs(urlsplit(job["codex_url"]).query)["prompt"][0]
    assert "plugin://penbmaster@test" in prompt and job["id"] in prompt
    assert c.get(path).json()["job"]["codex_url"] == job["codex_url"]
    with closing(TestClient(portal.app, base_url=BASE)) as unrelated:
        denied = mcp_request(unrelated, "tools/list")
        assert denied.status_code == 401 and "oauth-protected-resource/mcp" in denied.headers["www-authenticate"]
        client_id, grant = connect_codex(c, unrelated)
        token = grant["access_token"]
        assert {t["name"] for t in mcp_request(unrelated, "tools/list", token=token).json()["result"]["tools"]} == {
            "next_task", "task_prompt", "task_schema", "task_image", "task_reference", "submit_task",
        }
        assert c.post(path + "/analyze", json={"revision": 2}).status_code == 409
        job_id = job["id"]
        response = call_tool(unrelated, token, "next_task", job_id=job_id)
        assert not response["isError"], response
        task = json.loads(response["content"][0]["text"])
        assert task["status"] == "task"
        ids = dict(job_id=job_id, task_id=task["task_id"])
        message = "".join(call_tool(unrelated, token, "task_prompt", **ids, part=part)["content"][0]["text"]
                          for part in range(1, task["prompt_parts"] + 1))
        assert "Testovy dokument" in message
        assert call_tool(unrelated, token, "task_image", **ids, index=1)["content"][0]["mimeType"] == "image/jpeg"
        assert call_tool(unrelated, token, "task_reference", **ids, tool="page_text",
                         arguments={"asset_id": "../../etc/passwd"})["isError"]
        assert call_tool(unrelated, token, "submit_task", **ids, result={})["isError"]
        result = dict(observations=[], legible=True, technical_notes="Dva byty", room_schedules=[],
                      uniform_clear_height_m=None, calculation_values=[], calculation_surfaces=[], heated_storeys=None)
        assert not call_tool(unrelated, token, "submit_task", **ids, result=result)["isError"]
        finished = json.loads(call_tool(unrelated, token, "next_task", job_id=job_id)["content"][0]["text"])
        assert finished["status"] == "complete", finished
        assert finished["project_url"].endswith("?projekt=" + project)
        state = c.get(path).json()
        assert state["phase"] == "questions" and state["counts"]["pages"] == 1
        c.post("/auth/register", json=dict(USER, privacy=NOTICE, name="Další uživatel"))
        user = c.get("/auth/notifications").json()[0]["id"]
        assert c.post(f"/auth/notifications/{user}/approve", json={}).is_success
        assert c.post("/auth/logout", json={}).is_success
        auth(c, USER)
        assert "codex_plugin" not in c.get("/auth/session").json()
        _, foreign_grant = connect_codex(c, unrelated)
        assert call_tool(unrelated, foreign_grant["access_token"], "next_task", job_id=job_id)["isError"]
        assert c.get(path).status_code == 404
        refresh = dict(grant_type="refresh_token", client_id=client_id, refresh_token=grant["refresh_token"])
        rotated = unrelated.post("/token", data=refresh)
        assert rotated.status_code == 200, rotated.text
        assert unrelated.post("/token", data=refresh).status_code == 400
        assert mcp_request(unrelated, "tools/list", token=token).status_code == 401
        new_token = rotated.json()["access_token"]
        assert unrelated.post("/revoke", data={"token": new_token, "client_id": client_id}).status_code == 200
        assert mcp_request(unrelated, "tools/list", token=new_token).status_code == 401


def test_demo_is_read_only_and_separate_from_projects(client, monkeypatch):
    from studio import agent
    import fitz
    import unicodedata
    import re
    from studio.engine import store

    monkeypatch.setattr(agent, "worker", lambda *args: pytest.fail("No agent in demo"))
    c = client
    paths = ["/studio/demo/" + f for f in ("project.json", "vstupy.json", "vypocet.json", "penb.pdf")]
    for path in paths:
        assert c.get(path).status_code == 401
    assert c.post("/auth/register", json=dict(USER, privacy=NOTICE, name="Testovací čtenář")).status_code == 202
    auth(c)
    uid = c.get("/auth/notifications").json()[0]["id"]
    real = c.post(ROOT, json={"name":"Soukromá budova"}).json()["id"]
    assert c.post(f"/auth/notifications/{uid}/approve", json={}).is_success
    assert c.post("/auth/logout", json={}).is_success
    assert not auth(c, USER)["admin"]
    assert c.get(ROOT).json() == []
    with store.connect() as db:
        before = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    replies = [c.get(path) for path in paths]
    assert all(r.is_success and r.headers["cache-control"]=="no-store" for r in replies)
    data, inputs, output = [r.json() for r in replies[:3]]
    assert len(data["questions"]) == len(inputs["resolved"]) == 41
    assert len(data["schedule"]["elements"]) == 24
    assert sum(f["rooms"] for f in data["floors"]) == 164
    assert data["grade"] == output["energy_class"] == "D"
    assert output["operating_hours"] == 8760 and not output["issued"]
    assert round(output["primary_per_m2"], 2) == 123.76
    assert round(output["delivered_per_m2"], 2) == 89.64
    with fitz.open(stream=replies[-1].content, filetype="pdf") as pdf:
        assert len(pdf)==12 and not pdf.embfile_names()
        assert not any(page.get_images() for page in pdf)
        report = " ".join(page.get_text() for page in pdf) + str(pdf.metadata)
        assert "anonymizovaná ukázka" in report and "123,76" in report
    text = report + "".join(r.text for r in replies[:3])
    assert "asset_id" not in text and "sketch_original" not in text
    text += "".join(c.get(path).text for path in ("/", "/demo.js", "/main.js", "/results.js"))
    text = "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))
    for forbidden in ("trebon", "borovan", "607746", "1303/1", "p_202", "foto_budovy",
                      "projektova_dokumentace", "untitled.", "/users/", real):
        assert forbidden not in text
    assert not re.search(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", text)
    for path in paths + ["/studio/demo/analyze","/studio/demo/calculate","/studio/demo/desktop/connect"]:
        assert c.post(path, json={}).status_code == 404
    for file in ("reference.pdf", "answers.json", "extraction.json", "original.jpg"):
        assert c.get("/studio/demo/"+file).status_code == 404
    assert c.get(ROOT + "/" + real).status_code == 404
    assert c.get(ROOT).json() == []
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == before
