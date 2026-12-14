from io import BytesIO

from PIL import Image
import pytest

from studio import approval_mail, mail_sender
from studio.engine import store
from test_portal import auth, client, NOTICE, ROOT, USER


def demo(c):
    response = c.post("/auth/demo", json={})
    assert response.is_success
    c.headers["cookie"] = response.headers["set-cookie"].split(";")[0]


def report(c, image=None, kind="bug"):
    data = {"kind":kind, "page":"Podklady", "description":"Problém s formulářem",
            "diagnostics":'["TypeError main.js:121"]', "version":"2026.12.14"}
    files = {k:(None,v) for k,v in data.items()}
    if image is not None:
        files["image"] = ("sample.png",image,"image/png")
    return c.post("/auth/feedback", files=files)


def test_demo_is_separate_from_project_access(client):
    c = client
    assert c.get("/studio/demo/project.json").status_code == 401
    demo(c)
    session = c.get("/auth/session").json()
    assert session["demo"] and session["welcome"] and not session["user"]["admin"]
    assert "server_processing" not in session
    for name in ("project.json","penb.pdf","vstupy.json","vypocet.json"):
        assert c.get("/studio/demo/"+name).is_success
    assert c.post("/auth/welcome", json={}).is_success
    assert not c.get("/auth/session").json()["welcome"]
    for path in (ROOT,"/auth/privacy","/auth/notifications","/auth/feedback","/auth/quota","/auth/desktop"):
        assert c.get(path).status_code == 401
    assert c.post(ROOT,json={"name":"Demo"}).status_code == 401
    assert report(c,kind="idea").is_success
    assert c.post("/auth/logout",json={}).is_success
    assert c.get("/studio/demo/project.json").status_code == 401
    auth(c)
    assert c.get("/auth/session").json()["welcome"]
    assert c.post("/auth/welcome",json={}).is_success
    assert c.post("/auth/demo",json={}).status_code==409
    assert c.post("/auth/logout",json={}).is_success
    auth(c)
    assert not c.get("/auth/session").json()["welcome"]
    assert c.get("/auth/feedback").json()[0]["login"] is None


def test_repeat_welcome_is_limited_to_selected_account_and_new_login(client):
    from studio import accounts

    c = client
    regular = dict(USER, login="regular@example.invalid")
    verifier = accounts.password_hash(USER["password"])
    with store.connect() as db:
        for account in (USER, regular):
            db.execute("INSERT INTO accounts(login,name,verifier,status,created) VALUES (?,?,?,'active',?)",
                       (account["login"], "Tester", verifier, store.now()))

    def welcome():
        return c.get("/auth/session").json()["welcome"]

    for account in (USER, regular):
        auth(c, account)
        assert welcome()
        c.post("/auth/welcome", json={}).raise_for_status()
        assert not welcome()
        c.post("/auth/logout", json={}).raise_for_status()

    with store.connect() as db:
        db.execute("INSERT INTO welcome_each_login(uid) SELECT id FROM accounts WHERE login=?", (USER["login"],))
    accounts.init()
    auth(c, regular)
    assert not welcome()
    auth(c, USER)
    assert welcome()
    c.post("/auth/welcome", json={}).raise_for_status()
    assert not welcome()
    first = c.headers.pop("cookie")
    auth(c, USER)
    assert welcome()
    assert not c.get("/auth/session", headers={"cookie": first}).json()["welcome"]
    c.post("/auth/logout", json={}).raise_for_status()
    with store.connect() as db:
        assert not db.execute("SELECT 1 FROM welcome_pending").fetchone()
    auth(c, USER)
    assert welcome()
    c.post("/auth/welcome", json={}).raise_for_status()
    assert not welcome()


def test_feedback_access_and_status(client):
    c=client
    assert report(c).status_code==401
    c.post("/auth/register",json=dict(USER,privacy=NOTICE,name="Tester")).raise_for_status()
    auth(c)
    uid=c.get("/auth/notifications").json()[0]["id"]
    c.post(f"/auth/notifications/{uid}/approve",json={}).raise_for_status()
    auth(c,USER)
    assert c.get("/auth/session").json()["welcome"]
    assert report(c,b"not an image").status_code==422
    stream = BytesIO()
    Image.new("RGB",(80,60)).save(stream,"PNG")
    result=report(c,stream.getvalue())
    assert result.status_code==201
    url="/auth/feedback/"+str(result.json()["id"])
    assert c.get("/auth/feedback").status_code==403
    assert c.get(url+"/image").status_code==403
    assert c.post(url,json={"status":"done"}).status_code==403
    auth(c)
    row=c.get("/auth/feedback").json()[0]
    assert row["login"]==USER["login"] and row["diagnostics"]==["TypeError main.js:121"]
    assert c.get("/auth/feedback/count").json()=={"new":1}
    image=c.get(url+"/image")
    assert image.headers["content-type"]=="image/jpeg"
    assert Image.open(BytesIO(image.content)).size==(80,60)
    assert c.post(url,json={"status":"invalid"}).status_code==422
    for state in ("working","done","new"):
        assert c.post(url,json={"status":state}).is_success
        assert c.get("/auth/feedback").json()[0]["status"]==state


def test_approval_outbox_survives_failure_and_never_queues_on_rejection(client,monkeypatch):
    c=client
    sent=[]
    def mock_deliver(to,key):
        sent.append((to,key))
        return "sent" if len(sent)>1 else "failed"
    monkeypatch.setattr(approval_mail,"deliver",mock_deliver)
    for email in (USER["login"],"second@example.invalid"):
        c.post("/auth/register",json=dict(USER,login=email,name="Tester",privacy=NOTICE)).raise_for_status()
    auth(c)
    for row in c.get("/auth/notifications").json():
        action="approve" if row["email"]==USER["login"] else "reject"
        path=f"/auth/notifications/{row['id']}/{action}"
        assert c.post(path,json={}).is_success
        assert c.post(path,json={}).status_code==409
    assert approval_mail.flush_one()
    assert not approval_mail.flush_one()
    with store.connect() as db:
        db.execute("UPDATE approval_mail SET next_try=0")
    assert approval_mail.flush_one()
    assert not approval_mail.flush_one()
    assert len(sent)==2 and sent[0]==sent[1] and sent[0][0]==USER["login"]
    active=next(r for r in c.get("/auth/notifications").json() if r["status"]=="active")
    assert active["mail_state"]=="sent"
    assert c.post(f"/auth/notifications/{active['id']}/retry",json={}).status_code==409
    mail=mail_sender.message("pilot@example.invalid", *sent[0])
    assert "beta" in mail.get_content() and "zpětné vazbě" in mail.get_content()
    assert "https://penb.sunio.cz/" in mail.get_content()
    with pytest.raises(ValueError):
        mail_sender.message("test@example.invalid", "a@example.invalid,b@example.invalid", sent[0][1])


def test_distinct_windows_in_one_browser(client):
    from test_portal import CREDS
    c = client
    first, second, guest = ({"X-Penb-Window": char * 32} for char in "abc")
    c.post("/auth/register", json=dict(USER, privacy=NOTICE, name="Tester")).raise_for_status()
    cookies = []

    def login(window, data):
        result = c.post("/auth/login" if data else "/auth/demo", headers=window, json=data)
        result.raise_for_status()
        value = result.headers["set-cookie"]
        assert "HttpOnly" in value and "Secure" in value
        assert value.split("=")[0].endswith("-" + window["X-Penb-Window"])
        cookies.append(value.split(";")[0])
        c.headers["cookie"] = "; ".join(cookies)

    login(first, CREDS)
    uid = c.get("/auth/notifications", headers=first).json()[0]["id"]
    c.post(f"/auth/notifications/{uid}/approve", headers=first, json={}).raise_for_status()
    pid = c.post(ROOT, json={"name":"První okno"}, headers=first).json()["id"]
    login(second, USER)
    login(guest, {})
    assert c.get("/auth/session", headers=first).json()["user"]["admin"]
    assert c.get("/auth/session", headers=second).json()["user"]["login"] == USER["login"]
    assert c.get("/auth/session", headers=guest).json()["demo"]
    assert c.get("/auth/session").json()["user"] is None
    assert c.get(ROOT + "/" + pid, headers=first).is_success
    assert c.get(ROOT + "/" + pid, headers=second).status_code == 404
    assert c.get(ROOT + "/" + pid + "/intake", headers=first).is_success
    assert c.get(ROOT + "/" + pid + "/intake", headers=second).status_code == 404
    assert c.get(ROOT + "/" + pid + "?penb_slot=" + "b"*32).status_code == 404
    assert c.post(ROOT + "/" + pid + "/note", headers=second,
                  json={"revision":1, "text":"Test"}).status_code == 404
    assert c.get(ROOT, headers=guest).status_code == 401
    assert c.get("/auth/notifications", headers=second).status_code == 403
    assert c.get(ROOT, headers={"X-Penb-Window":"d"*32}).status_code == 401
    assert c.get("/auth/session", headers={"X-Penb-Window":"bad"}).status_code == 400
    pdf = "/studio/demo/penb.pdf?penb_slot=" + guest["X-Penb-Window"]
    assert c.get(pdf).is_success
    assert c.get(pdf, headers={"cookie":cookies[0]}).status_code == 401
    assert c.get(ROOT, headers={**first, "cookie":cookies[1]}).status_code == 401
    assert c.get(pdf, headers=first).status_code == 400
    assert c.post("/auth/logout?penb_slot=" + "a"*32, json={}).status_code == 400
    c.post("/auth/logout", headers=guest, json={}).raise_for_status()
    assert c.get(pdf).status_code == 401
    c.post("/auth/logout", headers=second, json={}).raise_for_status()
    assert c.get(ROOT, headers=second).status_code == 401
    assert c.get(ROOT + "/" + pid, headers=first).is_success


def test_practice_reuses_forms_without_project(client):
    from studio import contract, intake
    c = client
    path = "/studio/demo/practice.json"
    assert c.get(path).status_code == 401
    demo(c)
    data = c.get(path).json()
    assert data["intake"]["fields"] == intake.FIELDS
    assert data["intake"]["pickers"]["heat"][0]["equipment"]
    assert data["intake"]["documents"]["max_files"] == intake.MAX_FILES
    assert data["intake"]["draft"]["files"] == []
    assert data["question"]["label"] == contract.INDEX["heating.equipment"]["label"]
    assert any("Radiátory" in row["label"] for row in data["presets"]["groups"][data["question"]["key"]])
    from studio import manual
    inputs = c.get("/studio/demo/vstupy.json").json()
    form = data["manual"]
    expected, _ = manual.new_form(inputs["resolved"], inputs)
    assert [g["key"] for g in form["groups"]] == [g["key"] for g in expected]
    assert [f["key"] for g in form["groups"] for f in g["fields"]] == [
        f["key"] for g in expected for f in g["fields"]
    ]
    assert form["initial"]["elements"] == inputs["schedule"]["elements"]
    assert form["initial"]["values"]["zones.flats"] == 36
    assert "identity.parcel" not in form["initial"]["values"]
    assert data["presets"]["groups"]["part_window"]
    detail = c.get(path + "?detailed=true").json()
    assert detail["schema"]["room"]["properties"]["polygon"]
    assert detail["initial"]["tree"]["inputs"]["zones"]["residential_units"] == 36
    assert detail["initial"]["tree"]["rooms"] == []
    assert not ({"revision", "token", "job", "sources"} & form.keys())
    assert c.get("/studio/manual-schema").status_code == 401
    assert c.post(path + "?detailed=true", json={}).status_code == 404
    assert c.post(path, json={}).status_code == 404
    auth(c)
    assert c.get(ROOT).json() == []


def test_result_feedback_optional_notes_and_access(client):
    c = client

    def send(**notes):
        fields = dict(kind="review", page="Výsledek PENB", version="2026.12.14", **notes)
        return c.post("/auth/feedback", files={k:(None,v) for k,v in fields.items()})

    assert send(rating="yes").status_code == 401
    demo(c)
    assert send().status_code == 422
    assert send(rating="invalid").status_code == 422
    assert send(rating="yes").status_code == 201
    assert c.get("/auth/feedback").status_code == 401
    c.post("/auth/logout",json={}).raise_for_status()
    c.post("/auth/register",json=dict(USER,privacy=NOTICE,name="Tester")).raise_for_status()
    auth(c)
    uid = c.get("/auth/notifications").json()[0]["id"]
    c.post(f"/auth/notifications/{uid}/approve",json={}).raise_for_status()
    auth(c,USER)
    assert send(rating="partly", description="Plochy", workflow="Méně klikání").status_code == 201
    assert c.get("/auth/feedback").status_code == 403
    auth(c)
    real, sample = c.get("/auth/feedback").json()
    assert (real["kind"],real["rating"],real["description"],real["workflow"]) == (
        "review", "partly", "Plochy", "Méně klikání")
    assert sample["rating"] == "yes" and sample["login"] is None
    assert c.get("/auth/feedback/count").json() == {"new": 2}
