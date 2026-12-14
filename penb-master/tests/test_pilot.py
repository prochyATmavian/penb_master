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
