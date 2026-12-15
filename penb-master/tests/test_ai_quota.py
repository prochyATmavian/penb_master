from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import sqlite3

import pytest

from studio import ai_quota, owner_runner
from studio.engine import store
from test_portal import ROOT, USER, NOTICE, auth, client


def test_registration_privacy_and_self_service(client, monkeypatch):
    from studio import agent, owner_codex
    c = client
    monkeypatch.setenv("PENB_OWNER_CODEX_SOCKET", "/test/runner.sock")
    monkeypatch.setenv("PENB_CODEX_MODEL", "local-override")
    monkeypatch.setenv("PENB_SERVER_CODEX_ACCESS", "approved")
    dispatched = []
    monkeypatch.setattr(owner_codex, "attach", lambda pid, request: dispatched.append(pid))
    monkeypatch.setattr(agent, "worker", lambda job: None)
    details = dict(USER, name="Test", organization="Testovací spolek", phone="+420 111 222 333")
    assert c.get("/ochrana-udaju").is_success
    assert c.post("/auth/register", json=details).status_code == 422
    assert c.post("/auth/register", json=dict(details, privacy=dict(NOTICE, acknowledged=False))).status_code == 422
    c.post("/auth/register", json=dict(details, privacy=dict(NOTICE, thesis=True))).raise_for_status()
    assert c.post("/auth/login", json=USER).status_code == 403
    auth(c)
    private = ROOT + "/" + c.post(ROOT, json={"name":"Private"}).json()["id"]
    row = c.get("/auth/notifications").json()[0]
    assert (row["organization"],row["phone"]) == (details["organization"],details["phone"])
    c.post(f"/auth/notifications/{row['id']}/approve", json={}).raise_for_status()
    assert not auth(c, USER)["admin"]
    assert c.get("/auth/session").json()["server_processing"]
    assert "owner_codex" not in c.get("/auth/session").json()
    assert c.get(private).status_code == 404
    assert c.get("/auth/privacy").json() == dict(version=NOTICE["version"], thesis=True,development=False)
    c.post("/auth/privacy",json=NOTICE).raise_for_status()
    assert not c.get("/auth/privacy").json()["thesis"]
    pid = c.post(ROOT, json={"name":"Vlastní projekt"}).json()["id"]
    p = ROOT + "/" + pid
    c.post(p + "/note", json={"text":"Test syntetické budovy","revision":1}).raise_for_status()
    reply = c.post(p + "/analyze", json={"revision":2})
    assert reply.status_code == 202 and "codex_url" not in reply.json() and dispatched == [pid]
    job = store.get_job(reply.json()["id"])
    assert (job["model"],job["reasoning_effort"]) == ("gpt-6.3-astra","high")
    assert c.get("/auth/quota").json()["remaining"] == 3


def finish(job):
    job.update(status="complete", finished=store.now())
    store.put_job(job)


def login_tester(c):
    c.post("/auth/register", json=dict(USER, name="Tester", privacy=NOTICE)).raise_for_status()
    auth(c)
    uid = c.get("/auth/notifications").json()[0]["id"]
    c.post(f"/auth/notifications/{uid}/approve", json={}).raise_for_status()
    auth(c, USER)


def test_existing_admin_can_create_and_finish_more_than_three(client):
    auth(client)
    ids = [client.post(ROOT, json={"name":"Test"}).json()["id"] for _ in range(5)]
    for pid in ids:
        finish(store.new_job(pid, "studio-manual", 1))
    quota = client.get("/auth/quota").json()
    assert quota["completed"] == 5 and quota["open_limit"] is quota["limit"] is None
    assert client.post(ROOT, json={"name":"Další projekt"}).is_success


def test_open_and_monthly_limits_are_independent(client):
    c = client
    login_tester(c)
    def create():
        return c.post(ROOT,json={"name":"Budova"})
    ids = [create().json()["id"] for _ in range(3)]
    assert create().status_code == 409
    active = store.new_job(ids[0],"studio-facades-calc",1)
    active["status"] = "failed"
    store.put_job(active)
    assert c.get("/auth/quota").json()["remaining"] == 3
    for pid,kind in zip(ids, ai_quota.FINAL_KINDS):
        finish(store.new_job(pid,kind,1))
    assert c.get("/auth/quota").json()["open"] == 0
    assert c.get("/auth/quota").json()["remaining"] == 0
    fourth = create().json()["id"]
    with pytest.raises(sqlite3.IntegrityError,match=ai_quota.MONTHLY_ERROR):
        store.new_job(fourth,"studio-manual",1)
    finish(store.new_job(ids[1],"studio-manual",1))
    with store.connect() as db:
        db.execute("UPDATE project_completions SET month='2000-12'")
    finish(store.new_job(ids[1],"studio-manual",1))
    assert c.get("/auth/quota").json()["remaining"] == 3
    finish(store.new_job(fourth,"studio-manual",1))
    assert c.get("/auth/quota").json()["remaining"] == 2


def test_concurrent_reservations_release_on_failure(client):
    c = client
    login_tester(c)
    def create():
        return c.post(ROOT,json={"name":"Budova"}).json()["id"]
    for _ in range(2):
        finish(store.new_job(create(),"studio-manual",1))
    ids = [create() for _ in range(3)]
    barrier = Barrier(3)
    def reserve(pid):
        barrier.wait()
        try:
            return store.new_job(pid, "studio-manual", 1)
        except sqlite3.IntegrityError as e:
            assert str(e) == ai_quota.MONTHLY_ERROR
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [job for job in pool.map(reserve,ids) if job]
    assert len(jobs)==1
    jobs[0]["status"]="failed"
    store.put_job(jobs[0])
    finish(store.new_job(ids[0],"studio-manual",1))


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


def test_worker_counts_beyond_100_without_enforcing_a_shared_budget(tmp_path, monkeypatch):
    from pathlib import Path
    from threading import Event

    unit = Path(__file__).resolve().parents[1] / "deploy" / "penb-codex@.service"
    assert "PENB_OWNER_MONTHLY_CALLS=unlimited" in unit.read_text().replace("Environment=", "").split()
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("PENB_OWNER_MONTHLY_CALLS", "unlimited")
    monkeypatch.setattr(owner_runner.penb_codex, "run_task", lambda exe, task, cancelled, **kw: task)
    owner_runner.reserve_call(tmp_path, 100)
    with sqlite3.connect(tmp_path / "usage.sqlite3") as db:
        db.execute("UPDATE usage SET calls=100")
    assert owner_runner.execute("test", "page-57", Event()) == "page-57"
    assert owner_runner.execute("test", "page-58", Event()) == "page-58"
    with sqlite3.connect(tmp_path / "usage.sqlite3") as db:
        assert db.execute("SELECT sum(calls) FROM usage").fetchone()[0] == 102
    monkeypatch.setenv("PENB_OWNER_MONTHLY_CALLS", "0")
    with pytest.raises(owner_runner.penb_codex.MonthlyLimitReached):
        owner_runner.execute("test", "blocked", Event())
