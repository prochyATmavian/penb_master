import pytest
from studio import bridge, records
from studio.engine import store
from test_portal import ROOT, auth, client
from test_ai_quota import finish, login_tester


def create(c):
    return c.post(ROOT, json={"name":"Testovací dům"}).json()["id"]


def item(c, pid):
    return next(row for row in c.get(ROOT).json() if row["id"] == pid)


def manage(c, pid, action, version=None):
    version = version or item(c, pid)["version"]
    return c.post(f"{ROOT}/{pid}/manage", json={"action":action, "version":version})


@pytest.mark.parametrize("kind", ["studio-manual", "studio-facades-calc", "penb-pipeline"])
def test_archive_keeps_result_and_monthly_usage(client, kind):
    c = client
    login_tester(c)
    pid = create(c)
    assert manage(c, pid, "archive").status_code == 409
    job = store.new_job(pid, kind, 1)
    assert item(c,pid)["in_progress"]
    assert manage(c,pid,"discard").status_code == 409
    finish(job)
    assert item(c, pid)["completed"]
    assert manage(c, pid, "discard").status_code == 409
    assert manage(c, pid, "archive").is_success
    assert item(c, pid)["archived_at"]
    assert c.post(f"{ROOT}/{pid}/note", json={"text":"x","revision":1}).status_code == 409
    assert c.get("/auth/quota").json()["completed"] == 1
    assert c.get("/auth/quota").json()["open"] == 0
    assert manage(c, pid, "discard").status_code == 409
    assert manage(c, pid, "restore").is_success
    assert not item(c, pid)["archived_at"]
    assert store.get_job(job["id"])["status"] == "complete"
    assert c.get("/auth/quota").json()["completed"] == 1


def test_discard_revokes_invite_removes_draft_and_releases_slot(client):
    c = client
    login_tester(c)
    pid, other, third = [create(c) for _ in range(3)]
    p = ROOT + "/" + pid
    assert c.post(ROOT, json={"name":"Čtvrtý"}).status_code == 409
    token = c.post(p + "/intake/link", json={}).json()["token"]
    version = item(c, pid)["version"]
    with store.connect() as db:
        db.execute("INSERT INTO intake_drafts VALUES (?,1,?, '{}','[]')", (pid, store.now()))
        db.execute("INSERT INTO intake_files VALUES (?, 'test', ?)", (pid, b'data'))
    assert manage(c,pid,"discard",version).status_code == 409
    c.post(p + "/note", json={"text":"Příloha","revision":1}).raise_for_status()
    records.write(records.directory(pid) / "data.json", {})
    records.write(records.directory(other) / "data.json", {})
    assert (store.DATA / "evidence" / pid).exists()
    bridge.links[pid] = {}
    assert manage(c, pid, "discard").is_success
    assert pid not in bridge.links
    assert not records.directory(pid).exists() and records.directory(other).exists()
    assert not (store.DATA / "evidence" / pid).exists()
    assert c.post("/intake/open", headers={"x-penb-intake":token}, json={}).status_code == 404
    assert c.get(p).status_code == 404
    assert {row["id"] for row in c.get(ROOT).json()} == {other,third}
    with store.connect() as db:
        for table in ("owners","intake_drafts","intake_files","intake_invites","pending_removals"):
            assert not db.execute(f"SELECT 1 FROM {table} WHERE pid=?", (pid,)).fetchone()
        assert not db.execute("SELECT 1 FROM revisions WHERE project_id=?", (pid,)).fetchone()
    assert c.get("/auth/quota").json()["open"] == 2
    assert create(c)


def test_lifecycle_enforces_ownership_even_with_current_token(client):
    c = client
    auth(c)
    pid = create(c)
    version = item(c, pid)["version"]
    login_tester(c)
    for action in ("archive","restore","discard"):
        assert manage(c,pid,action,version).status_code == 404
    auth(c)
    assert c.get(ROOT + "/" + pid).is_success
