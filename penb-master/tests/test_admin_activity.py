from studio import accounts, records
from studio.engine import store
from test_ai_quota import finish, login_tester
from test_pilot import demo, report
from test_portal import ROOT, USER, auth, client


USERS = "/auth/admin/users"


def overview(c):
    response = c.get(USERS)
    response.raise_for_status()
    return {entry["login"]: entry for entry in response.json()["users"]}


def test_login_counts_only_successes_and_keeps_history(client):
    c = client
    for path in (USERS, USERS+"/1/projects"):
        assert c.get(path).status_code == 401
    demo(c)
    for path in (USERS, USERS+"/1/projects"):
        assert c.get(path).status_code in (401,403)
    c.post("/auth/logout", json={}).raise_for_status()
    login_tester(c)
    for path in (USERS, USERS+"/1/projects"):
        assert c.get(path).status_code == 403
    for _ in range(3):
        assert c.get("/auth/session").is_success
    c.post("/auth/welcome", json={}).raise_for_status()
    c.post("/auth/logout", json={}).raise_for_status()
    assert c.post("/auth/login", json=dict(USER, password="invalid")).status_code == 401
    auth(c)
    person = overview(c)[USER["login"]]
    assert person["logins"] == 1 and person["last_login"] and person["prior"] is None
    assert person["projects"] == 0 and not person["admin"]
    assert set(person)=={"id","name","login","admin","logins","last_login","prior","projects","archived","feedback"}
    since = c.get(USERS).json()["since"]
    accounts.init()
    auth(c, USER)
    assert report(c).is_success
    auth(c)
    assert c.get(USERS).json()["since"] == since
    person2 = overview(c)[USER["login"]]
    assert person2["logins"] == 2 and person2["last_login"] >= person["last_login"]
    assert person2["feedback"] == 1
    assert c.get(USERS+"/999999/projects").status_code == 404


def test_historical_evidence_does_not_invent_counts(client):
    with store.connect() as db:
        db.execute("DELETE FROM login_tracking")
        for i, status in enumerate(("active","active","active","pending","rejected"), 1):
            uid = db.execute("INSERT INTO accounts(login,name,verifier,status,created) VALUES (?,?,?,?,?)",
                             (f"old{i}", "Tester", "-", status, store.now())).lastrowid
            if i == 1:
                db.execute("INSERT INTO welcome_seen VALUES (?,?)", (uid, store.now()))
            if i == 2:
                db.execute("INSERT INTO sessions VALUES ('expired',?,1)", (uid,))
    accounts.init()
    accounts.init()
    auth(client)
    rows = overview(client)
    assert set(rows) == {"old1","old2","old3","penb"}
    assert rows["old1"]["prior"] == rows["old2"]["prior"] == "confirmed"
    assert rows["old3"]["prior"] == "unknown"
    assert all(r["logins"] == 0 and r["last_login"] is None for r in rows.values() if not r["admin"])


def test_project_drilldown_is_scoped_read_only_and_honours_removals(client):
    c = client
    login_tester(c)
    ids = [c.post(ROOT, json={"name":name}).json()["id"] for name in ("První","Druhý","Smazaný")]
    first, second, discard = ids
    version=next(p["version"] for p in c.get(ROOT).json() if p["id"]==discard)
    c.post(f"{ROOT}/{discard}/manage", json={"action":"discard","version":version}).raise_for_status()
    c.post(f"{ROOT}/{first}/intake/link", json={}).raise_for_status()
    finish(store.new_job(second,"studio-manual",1))
    version=next(p["version"] for p in c.get(ROOT).json() if p["id"]==second)
    c.post(f"{ROOT}/{second}/manage", json={"action":"archive","version":version}).raise_for_status()
    auth(c)
    c.post(ROOT, json={"name":"Jiný vlastník"}).raise_for_status()
    person = overview(c)[USER["login"]]
    assert person["projects"] == 2 and person["archived"] == 1
    path = f"{USERS}/{person['id']}/projects"
    assert c.get(path).json() == [
        dict(name="První", archived=False, cancelled=False, phase="intake_link"),
        dict(name="Druhý", archived=True, cancelled=False, phase="manual_result"),
    ]
    assert c.get(f"{ROOT}/{first}").status_code == 404
    assert c.post(path,json={}).status_code == 405
    job = store.new_job(first, "studio-analysis", 1)
    assert c.get(path).json()[0]["phase"] == "analyzing"
    finish(job)
    assert c.get(path).json()[0]["phase"] == "questions"
    records.write(records.directory(first)/"specialist-index.json", dict(saved_at=store.now(),job=None))
    assert c.get(path).json()[0]["phase"] == "manual_draft"
    finish(store.new_job(first,"studio-prepare",1))
    assert c.get(path).json()[0]["phase"] == "ready"
    job = store.new_job(first, "penb-pipeline", 1)
    assert c.get(path).json()[0]["phase"] == "calculating"
    finish(job)
    assert c.get(path).json()[0]["phase"] == "result"
