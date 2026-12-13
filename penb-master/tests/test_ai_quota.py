from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException

from studio import ai_quota, owner_runner
from studio.engine import store
from test_portal import ROOT, USER, auth, client


def test_portal_enforces_allowance(client, monkeypatch):
    from studio import agent
    monkeypatch.setenv("PENB_CODEX_PLUGIN_ID", "penb@test")
    monkeypatch.setattr(agent, "worker", lambda job: None)
    c = client
    auth(c)
    one, two = [ROOT + "/" + c.post(ROOT, json={"name": name}).json()["id"] for name in ("One", "Two")]
    assert c.post(one + "/analyze", json={"revision": 1}).status_code == 422
    assert c.get(two).json()["ai_quota"]["remaining"] == 1
    for p in (one, two):
        c.post(p + "/note", json={"text": "Test syntetické budovy", "revision": 1}).raise_for_status()
    c.post(one + "/analyze", json={"revision": 2}).raise_for_status()
    assert c.get(one).json()["ai_quota"]["included"]
    blocked = c.post(two + "/analyze", json={"revision": 2})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    assert not c.get(two).json()["ai_quota"]["remaining"]
    assert c.get(two + "/manual").is_success
    assert not store.jobs(two.rsplit("/", 1)[1])

    c.post("/auth/register", json=dict(USER, name="Test")).raise_for_status()
    uid = c.get("/auth/notifications").json()[0]["id"]
    c.post(f"/auth/notifications/{uid}/approve", json={}).raise_for_status()
    auth(c, USER)
    other = ROOT + "/" + c.post(ROOT, json={"name": "Other"}).json()["id"]
    assert c.get(one).status_code == 404
    assert c.get(other).json()["ai_quota"]["remaining"] == 1
    monkeypatch.setenv("PENB_OWNER_CODEX_SOCKET", "/unavailable-test-owner-socket")
    assert not c.get("/auth/session").json().get("owner_codex")
    auth(c)
    assert c.get("/auth/session").json()["owner_codex"]


def test_concurrent_starts_retry_and_month_rollover(client):
    c = client
    auth(c)
    ids = [c.post(ROOT, json={"name": name}).json()["id"] for name in ("One", "Two")]
    with store.connect() as db:
        uid = db.execute("SELECT uid FROM owners WHERE pid=?", (ids[0],)).fetchone()[0]
    barrier = Barrier(2)

    def start(pid):
        barrier.wait()
        try:
            ai_quota.new_job(store.get(pid), "studio-analysis", uid)
            return True
        except HTTPException as error:
            assert error.status_code == 429
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcome = list(pool.map(start, ids))
    assert sorted(outcome) == [False, True]
    first = ids[outcome.index(True)]
    second = ids[outcome.index(False)]
    for kind in ai_quota.AI_KINDS:
        ai_quota.new_job(store.get(first), kind, uid)
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM ai_project_starts").fetchone()[0] == 1
        db.execute("UPDATE ai_project_starts SET month='2000-12'")
    assert ai_quota.status(uid, second)["remaining"] == 1
    ai_quota.new_job(store.get(first), "studio-prepare", uid)
    ai_quota.new_job(store.get(second), "studio-analysis", uid)
    assert ai_quota.status(uid, second)["remaining"] == 0


def test_worker_budget_is_atomic_and_persistent(tmp_path):
    def attempt(_):
        try:
            owner_runner.reserve_call(tmp_path, 3)
            return True
        except RuntimeError:
            return False
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(attempt, range(9))) == 3
    with pytest.raises(RuntimeError):
        owner_runner.reserve_call(tmp_path, 3)
    with pytest.raises(RuntimeError):
        owner_runner.reserve_call(tmp_path, 0)


def test_existing_projects_continue_without_debit_on_upgrade(client):
    auth(client)
    project = client.post(ROOT, json={"name": "Legacy"}).json()["id"]
    with store.connect() as db:
        db.execute("DROP TRIGGER admit_ai_project")
        uid = db.execute("SELECT uid FROM owners WHERE pid=?", (project,)).fetchone()[0]
    store.new_job(project, "studio-analysis", 1)
    with store.connect() as db:
        ai_quota.init(db)
        ai_quota.init(db)
    quota = ai_quota.status(uid, project)
    assert quota["remaining"] == 1 and quota["included"]
