from studio import accounts, admin_activity, approval_mail, records
from studio.engine import store
from test_ai_quota import finish, login_tester
from test_pilot import demo, report
from test_portal import ROOT, USER, auth, client
from test_project_lifecycle import manage
from test_workflow import payload


USERS = "/auth/admin/users"
ADMIN_PATHS = (USERS, USERS+"/1/projects", USERS+"/1/activity")


def overview(c):
    response = c.get(USERS)
    response.raise_for_status()
    return {entry["login"]: entry for entry in response.json()["users"]}


def test_login_counts_only_successes_and_keeps_history(client):
    c = client
    for path in ADMIN_PATHS:
        assert c.get(path).status_code == 401
    demo(c)
    for path in ADMIN_PATHS:
        assert c.get(path).status_code in (401,403)
    c.post("/auth/logout", json={}).raise_for_status()
    login_tester(c)
    for path in ADMIN_PATHS:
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
    assert set(person)=={"id","name","login","admin","logins","last_login","prior","projects","archived","feedback",
                         "mail_state","mail_attempts","mail_sent_at"}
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
    assert c.get(USERS+"/999999/activity").status_code == 404
    path=f"{USERS}/{person['id']}/activity"
    events=c.get(path).json()["events"]
    assert [r["action"] for r in events] == ["bug","login","logout","guide","login"]
    assert [r["happened"] for r in c.get(path+"?logins=true").json()["events"]] == [
        person2["last_login"], person["last_login"]]
    assert c.get(path+"?before=0").status_code == 422
    assert c.post(path,json={}).status_code == 405


def test_approval_mail_status_and_manual_retry(client, monkeypatch):
    login_tester(client)
    auth(client)
    def person():
        return overview(client)[USER["login"]]

    assert overview(client)["penb"]["mail_state"] is None
    assert person()["mail_state"] == "queued" and person()["mail_sent_at"] is None
    monkeypatch.setattr(approval_mail, "deliver", lambda *args: "unconfigured")
    assert approval_mail.flush_one()
    assert person()["mail_state"] == "unconfigured" and person()["mail_attempts"] == 0
    monkeypatch.setattr(approval_mail, "deliver", lambda *args: "failed")
    for i in range(1,6):
        with store.connect() as db:
            db.execute("UPDATE approval_mail SET next_try=0")
        assert approval_mail.flush_one()
        row = person()
        assert row["mail_state"] == ("queued" if i < 5 else "failed")
        assert row["mail_attempts"] == i and row["mail_sent_at"] is None
    retry = f"/auth/notifications/{row['id']}/retry"
    client.post(retry, json={}).raise_for_status()
    monkeypatch.setattr(approval_mail, "deliver", lambda *args: "sent")
    before = store.now()
    assert approval_mail.flush_one()
    after = person()
    assert after["mail_state"] == "sent" and after["mail_attempts"] == 1
    assert before <= after["mail_sent_at"] <= store.now()
    assert client.get("/auth/notifications").json()[0]["mail_sent_at"] == after["mail_sent_at"]
    assert client.post(retry, json={}).status_code == 409
    assert not approval_mail.flush_one()


def test_historical_approval_mail_has_no_invented_timestamp(client):
    login_tester(client)
    auth(client)
    with store.connect() as db:
        db.execute("DROP TABLE approval_mail")
        db.execute("""CREATE TABLE approval_mail(uid INTEGER PRIMARY KEY,delivery_id TEXT,
                      state TEXT,attempts INTEGER,next_try INTEGER)""")
        db.execute("""INSERT INTO approval_mail SELECT id,'old','sent',1,1234567
                      FROM accounts WHERE admin=0""")
    accounts.init()
    accounts.init()
    previous = overview(client)[USER["login"]]
    assert previous["mail_state"] == "sent" and previous["mail_sent_at"] is None
    with store.connect() as db:
        db.execute("DELETE FROM approval_mail")
    assert overview(client)[USER["login"]]["mail_state"] is None


def test_activity_tracks_successes_without_contents_or_customer_actions(client):
    c=client
    login_tester(c)
    pid=c.post(ROOT,json={"name":"Dům A"}).json()["id"]
    project=f"{ROOT}/{pid}"
    for _ in range(3):
        c.get(project).raise_for_status()
    c.get(project+"?opened=1").raise_for_status()
    token=c.post(project+"/intake/link",json={}).json()["token"]
    fields={"answers":(None,'{"heat":"tajný popis"}'),"action":(None,"save")}
    c.post("/intake/submit",headers={"X-Penb-Intake":token},files=fields).raise_for_status()
    c.post(project+"/intake",files=dict(fields,version=(None,"1"))).raise_for_status()
    c.post(project+"/note",json={"revision":1,"text":"tajný text"}).raise_for_status()
    assert not c.post(project+"/note",json={"revision":1,"text":"chyba"}).is_success
    assert manage(c,pid,"archive").status_code == 409
    manual=project+"/manual"
    c.post(manual,json=payload(c.get(manual).json())).raise_for_status()
    report(c,kind="idea").raise_for_status()
    auth(c)
    uid=overview(c)[USER["login"]]["id"]
    path=f"{USERS}/{uid}/activity"
    response=c.get(path)
    assert all(v not in response.text for v in ("tajný",token,pid,USER["login"],"Problém s formulářem"))
    events=response.json()["events"]
    assert [e["action"] for e in events] == [
        "idea","manual_save","description","intake_save","invite","open","create","login"]
    assert all(e["project"] == "Dům A" for e in events[1:-1])
    assert c.get(project+"?opened=1").status_code == 404
    auth(c,USER)
    manage(c,pid,"discard").raise_for_status()
    auth(c)
    result=c.get(path)
    assert "Dům A" not in result.text
    assert result.json()["events"][0]["action"] == "discard"


def test_history_import_and_cursor_do_not_invent_or_duplicate_logins(client):
    c=client
    login_tester(c)
    report(c).raise_for_status()
    auth(c)
    user=overview(c)[USER["login"]]
    uid=user["id"]
    with store.connect() as db:
        db.execute("DELETE FROM activity_tracking")
        db.execute("DELETE FROM account_events")
        db.execute("UPDATE login_totals SET successes=7 WHERE uid=?", (uid,))
    accounts.init()
    accounts.init()
    path=f"{USERS}/{uid}/activity"
    previous=c.get(path).json()
    assert [r["action"] for r in previous["events"]] == ["bug","login"]
    assert previous["events"][-1]["happened"] == user["last_login"]
    with store.connect() as db:
        for _ in range(12):
            admin_activity.signed_in(db,uid)
    first=c.get(path+"?logins=true").json()
    assert len(first["events"]) == 10
    with store.connect() as db:
        admin_activity.signed_in(db,uid)
    last=c.get(path+"?logins=true&before="+str(first["before"])).json()
    assert last["before"] is None and len(last["events"]) == 3
    assert len({e["id"] for e in first["events"]+last["events"]}) == 13
    assert last["events"][-1] == previous["events"][-1]
    assert overview(c)[USER["login"]]["logins"] == 20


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
        dict(id=first, name="První", archived=False, cancelled=False, phase="intake_link"),
        dict(id=second, name="Druhý", archived=True, cancelled=False, phase="manual_result"),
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


def test_inspection_is_scoped_read_only_and_shows_failed_analysis(client):
    import io
    import fitz
    from studio import evidence

    c = client
    login_tester(c)
    pid = c.post(ROOT, json={"name":"Testovací dům"}).json()["id"]
    project = f"{ROOT}/{pid}"
    token = c.post(project + "/intake/link", json={}).json()["token"]
    c.post(project + "/intake", files={"answers":(None,'{"heat":"Plynový kotel"}'),
                                       "action":(None,"save")}).raise_for_status()
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.new_page()
        doc = evidence.ingest(pid, [("Půdorysy.pdf", io.BytesIO(pdf.tobytes()), "document"),
                                    ("Zadání.txt", io.BytesIO(b"<b>test</b>"), "document")])
    job = store.new_job(pid, "studio-analysis", doc.revision)
    job.update(status="failed", finished=store.now(), error="Kapacita pilotu pro tento měsíc je vyčerpaná.",
               analysis=dict(done=56, total=59, files={}), token="internal-secret", progress="/var/private")
    store.put_job(job)
    with store.connect() as db:
        uid = db.execute("SELECT uid FROM owners WHERE pid=?", (pid,)).fetchone()[0]
    path = f"{USERS}/{uid}/projects/{pid}"
    image = path + "/files/" + doc.evidence[0]["id"]
    text = path + "/files/" + doc.evidence[1]["id"]
    asset = f"/api/projects/{pid}/assets/"
    drawing = asset + doc.evidence[0]["id"] + "/page"
    note = asset + doc.evidence[1]["id"] + "/page"
    assert c.get(drawing+"?page=2").headers["content-type"] == "image/jpeg"
    assert c.get(drawing+"?page=3").status_code == 404
    assert c.get(note).json() == {"text":"<b>test</b>"}
    assert c.get(note+"?page=2").status_code == 404
    routes = (path, image, text, path + "/penb.pdf", path + "/view", path + "/view/manual",
              path + "/view/manual/prepared", image + "?thumbnail=true")
    for route in routes:
        assert c.get(route).status_code == 403
    c.post("/auth/logout", json={}).raise_for_status()
    assert c.get(drawing).status_code == 401
    for route in routes:
        assert c.get(route).status_code == 401
    auth(c)
    assert c.get(drawing).status_code == c.get(note).status_code == 404
    with store.connect() as db:
        admin_uid = db.execute("SELECT id FROM accounts WHERE admin=1").fetchone()[0]
    for route in routes:
        assert c.get(route.replace(f"/{uid}/projects/", f"/{admin_uid}/projects/")).status_code == 404
        assert c.post(route, json={}).status_code == 405
    res = c.get(path)
    res.raise_for_status()
    assert res.headers["cache-control"] == "no-store"
    assert all(value not in res.text for value in (token, "internal-secret", "/var/private"))
    data = res.json()
    assert data["phase"] == "analysis_failed"
    assert data["groups"][0]["rows"][0]["value"] == "Plynový kotel"
    assert data["jobs"][0]["reason"] == "monthly_limit"
    assert (data["jobs"][0]["done"], data["jobs"][0]["total"]) == (56, 59)
    view = c.get(path + "/view")
    view.raise_for_status()
    assert view.headers["cache-control"] == "no-store"
    assert all(value not in view.text for value in (token, "internal-secret", "/var/private", "codex_url"))
    assert view.json()["job"]["analysis"]["done"] == 56
    assert view.json()["job"]["error"] == job["error"]
    assert view.json()["intake"]["draft"]["answers"]["heat"]["text"] == "Plynový kotel"
    assert c.get(path + "/view/manual/prepared").status_code == 409
    page = c.get(image + "?page=2")
    assert page.headers["content-type"] == "image/jpeg" and page.headers["cache-control"] == "no-store"
    assert c.get(image + "?page=3").status_code == 404
    assert c.get(path + "/files/missing").status_code == 404
    assert c.get(text).json() == {"text":"<b>test</b>"}
    assert c.get(path + "/penb.pdf").status_code == 404
    assert c.get(project).status_code == 404
    assert c.post(project + "/analyze", json={"revision":doc.revision}).status_code == 404
    assert store.get(pid).revision == doc.revision and len(store.jobs(pid)) == 1
    auth(c, USER)
    manage(c, pid, "discard").raise_for_status()
    auth(c)
    for route in routes:
        assert c.get(route).status_code == 404


def test_inspection_shows_saved_manual_values_without_edit_token(client):
    c = client
    login_tester(c)
    pid = c.post(ROOT, json={"name":"Ručně"}).json()["id"]
    manual = f"{ROOT}/{pid}/manual"
    body = payload(c.get(manual).json())
    body["values"]["identity.address"] = "Dlouhá 10"
    saved = c.post(manual, json=body).json()
    auth(c)
    uid = overview(c)[USER["login"]]["id"]
    response = c.get(f"{USERS}/{uid}/projects/{pid}")
    response.raise_for_status()
    view = f"{USERS}/{uid}/projects/{pid}/view"
    assert c.get(view).json()["manual"]["current"]
    manual_view = c.get(view + "/manual?own=true")
    assert manual_view.json()["draft"] == saved["draft"] and "token" not in manual_view.json()
    assert c.post(view + "/manual?calculate=true", json=body).status_code == 405
    assert not store.jobs(pid)
    assert saved["token"] not in response.text and '"token"' not in response.text
    data = response.json()
    assert data["phase"] == "manual_draft" and not data["warnings"]
    assert any(r["value"] == "Dlouhá 10" for g in data["groups"] for r in g["rows"])


def test_inspection_of_calculated_archive_checks_pdf_and_revision(client):
    from test_workflow import wait_manual

    c = client
    login_tester(c)
    pid = c.post(ROOT, json={"name":"Návrh průkazu"}).json()["id"]
    url = f"{ROOT}/{pid}/manual"
    body = payload(c.get(url).json())
    body["values"].update({
        "identity.address":"Dům 1, Brno", "identity.parcel":"Brno, 100", "identity.period":"2004",
        "identity.heritage":"none", "zones.flats":2, "reference_area.area":180.5, "geometry.volume":530,
        "perimeter_m":40, "bridge_delta_u":0.04, "carrier":"gas", "heating_generation_pct":90,
        "heating_distribution_pct":94, "heating_emission_pct":89, "water_m3_year":36,
        "dhw_generation_pct":91, "dhw_distribution_pct":86, "lit_area":160, "illuminance_lx":50,
        "light_type_factor":1.4, "light_control_factor":1, "light_maintenance_factor":1, "light_daylight_factor":1,
    })
    for el, area, u in zip(body["elements"], [180,20,100,100], [0.26,1.1,0.2,0.3], strict=True):
        el.update(area=area, u=u)
    c.post(url + "?calculate=true", json=body).raise_for_status()
    owner = wait_manual(c, url)
    original = c.get(url + "/download/penb.pdf?run=" + owner["job"]["id"])
    assert original.content.startswith(b"%PDF")
    manage(c, pid, "archive").raise_for_status()
    auth(c)
    uid = overview(c)[USER["login"]]["id"]
    path = f"{USERS}/{uid}/projects/{pid}"
    data = c.get(path).json()
    assert c.get(path + "/view").json()["archived"]
    result = c.get(path + "/view/manual?own=true").json()["output"]
    assert result["rows"] == owner["output"]["rows"] and result["files"] == ["penb.pdf"]
    assert data["archived"] and data["result"]["grade"] == owner["output"]["energy_class"]
    assert data["result"]["pdf"] and c.get(path + "/penb.pdf").content == original.content
    assert not data["warnings"]
    # A missing or replaced output must not become downloadable via the administrator route.
    (records.directory(pid)/"facades"/owner["job"]["id"]/"penb.pdf").write_bytes(b"changed")
    assert c.get(path + "/penb.pdf").status_code == 404
    assert c.get(path).json()["result"] is None


def test_walkthrough_reuses_owner_interview_after_advancing_without_logging_as_owner(client):
    from studio import contract

    c = client
    login_tester(c)
    pid = c.post(ROOT, json={"name":"Testovací projekt"}).json()["id"]
    folder = records.directory(pid)
    doc = store.get(pid)
    records.write(folder / "extraction.json", dict(
        source_sha=records.source_hash(doc), contract=contract.VERSION, facts={}, pages=[]))
    records.write(folder / "answers.json", {"identity.address":"Zahradní 17, Brno"})
    finish(store.new_job(pid, "studio-analysis", doc.revision))
    owner = c.get(f"{ROOT}/{pid}").json()
    assert owner["form"]["known"] and owner["form"]["questions"]
    question = next(q for q in owner["form"]["questions"] if q["key"]=="dhw.kind")
    assert list(question["choices"]) == ["central", "local", "mixed", "none"]
    assert all(q["choices"] for q in owner["form"]["questions"] if q["kind"]=="choice")
    auth(c)
    uid = overview(c)[USER["login"]]["id"]
    path = f"{USERS}/{uid}/projects/{pid}/view"
    before = admin_activity.history(uid)
    for phase in ("questions", "ready"):
        if phase == "ready":
            finish(store.new_job(pid, "studio-prepare", doc.revision))
        view = c.get(path)
        view.raise_for_status()
        assert owner["form"]["token"] not in view.text
        data = view.json()
        assert data["phase"] == phase
        for key in ("known", "questions"):
            assert data["form"][key] == owner["form"][key]
        for action in ("answers", "analyze", "prepare", "calculate", "intake/link", "manage"):
            assert c.post(path + "/" + action, json={}).status_code in (404,405)
    assert admin_activity.history(uid) == before
    assert store.get(pid).revision == doc.revision
    assert records.read(folder / "answers.json") == {"identity.address":"Zahradní 17, Brno"}
