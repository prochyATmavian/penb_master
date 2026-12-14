from io import BytesIO

from PIL import Image

from studio import accounts, evidence
from studio.engine import store
from test_portal import ROOT, USER, auth, client  # noqa: F401


def second_user():
    with store.connect() as db:
        db.execute("""INSERT INTO accounts(login,name,verifier,status,admin,created)
                    VALUES(?,?,?,'active',0,?)""",
                   (USER["login"], "Tester", accounts.password_hash(USER["password"]), store.now()))


def test_private_profile(client):
    c = client
    assert c.get("/auth/profile").status_code == 401
    auth(c)
    before = c.get("/auth/profile").json()
    assert c.post("/auth/profile", json=dict(before, admin=False)).status_code == 422
    assert c.post("/auth/profile", json=dict(before, phone="chyba")).status_code == 422
    p = dict(name="Test účtu", organization="Kancelář", phone="+420 123 456 789")
    c.post("/auth/profile", json=p).raise_for_status()
    assert c.get("/auth/profile").json() == p
    assert c.get("/auth/session").json()["user"]["name"] == p["name"]
    second_user()
    auth(c, USER)
    assert c.get("/auth/profile").json() == dict(name="Tester", organization="", phone="")


def test_specialist_files_are_private_and_versioned(client):
    c = client
    url = "/auth/documents"
    assert c.get(url).status_code == 401
    auth(c)
    image = BytesIO()
    Image.new("RGB", (36, 20), color="blue").save(image, format="PNG")
    content = image.getvalue()

    def upload(data=content, version="", kind="signature"):
        return c.post(url, data=dict(kind=kind, version=version), files={"file": ("Můj podpis.png", data, "image/png")})

    assert upload(b"broken").status_code == 422
    assert upload(kind="other").status_code == 422
    assert upload(b"x" * (5*1024**2+1)).status_code == 413
    state = upload().json()
    assert set(state)=={"signature"}
    assert "data" not in state["signature"]
    version = state["signature"]["version"]
    link = url+"/signature?version="+version
    r = c.get(link)
    assert r.content == content
    assert r.headers["content-disposition"].startswith("attachment;")
    assert upload().status_code == 409
    assert upload(b"broken",version).status_code == 422
    assert c.get(link).content == content
    second_user()
    auth(c, USER)
    assert c.get(url).json() == {}
    assert c.get(link).status_code == 404
    removal = dict(kind="signature", version=version)
    assert c.post(url+"/remove",json=removal).status_code == 409
    auth(c)
    new = upload(version=version).json()["signature"]["version"]
    assert c.get(link).status_code == 404
    assert c.post(url+"/remove",json=removal).status_code == 409
    assert c.post(url+"/remove",json=dict(removal,version=new)).json() == {}
    assert c.get(url).json() == {}


def test_project_files_replace_remove_and_preserve_sources(client):
    c = client
    auth(c)
    doc = c.post(ROOT, json={"name":"Test"}).json()
    pid = doc["id"]
    url = ROOT+"/"+pid+"/files"
    doc = c.post(url,data={"revision":doc["revision"]},files={"files":("popis.txt",b"old")}).json()
    first = doc["evidence"][0]["id"]
    old_path = store.DATA/"evidence"/pid/first/"popis.txt"
    assert old_path.read_bytes()==b"old"

    def change(asset, revision, file=None):
        data = dict(action="replace" if file else "remove", revision=revision, asset=asset)
        # httpx omits multipart for an empty file list, as opposed to browser FormData.
        return c.post(url+"/change", files={**{k:(None,str(v)) for k,v in data.items()},
                                            **({"file":file} if file else {})})

    assert change(first,doc["revision"],("invalid.exe",b"new")).is_error
    assert old_path.read_bytes()==b"old"
    assert change(first,doc["revision"]-1).is_error
    assert change("",doc["revision"]).is_error
    response = change(first,doc["revision"],("novy.txt",b"new"))
    response.raise_for_status()
    updated = response.json()
    assert not old_path.exists()
    assert len(updated["evidence"])==1
    second = updated["evidence"][0]["id"]
    assert c.get(f"/api/projects/{pid}/assets/{second}").content==b"new"
    second_user()
    auth(c,USER)
    assert change(second,updated["revision"]).status_code==404
    auth(c)
    removed = change(second,updated["revision"])
    removed.raise_for_status()
    assert not removed.json()["evidence"]
    intake = evidence.ingest(pid,[("dotaznik.txt",BytesIO(b"survey"),"document"),
                                  ("priloha.txt",BytesIO(b"from owner"),"document")],intake=True)
    for asset in intake.evidence:
        assert change(asset["id"], intake.revision).status_code == 409
    assert store.get(pid).revision == intake.revision
