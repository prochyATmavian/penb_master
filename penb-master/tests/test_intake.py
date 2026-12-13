import io
import json

from fastapi.testclient import TestClient
from PIL import Image

from studio import contract, intake, portal, records, review, server
from studio.engine import store
from test_portal import ROOT, BASE, auth, client


def test_private_customer_link_atomic_submission_and_expiry(client):
    c = client
    auth(c)
    pid = c.post(ROOT, json={"name": "Testovací dům"}).json()["id"]
    path = ROOT + "/" + pid
    public = TestClient(portal.app, base_url=BASE, headers={"Origin": BASE})

    def invite():
        resp = c.post(path + "/intake/link", json={})
        resp.raise_for_status()
        return {"X-Penb-Intake": resp.json()["token"]}

    first = invite()
    token = invite()
    assert public.post("/intake/open", headers=first, json={}).status_code == 404
    assert public.post("/intake/open", headers=token, json={}).json()["fields"] == intake.FIELDS
    assert public.get(path, headers=token).status_code == 401
    assert c.get(path).json()["doc"]["intake_invited"]
    with store.connect() as db:
        db.execute("UPDATE intake_invites SET expires=0 WHERE pid=?", (pid,))
    assert public.post("/intake/open", headers=token, json={}).status_code == 404
    assert c.post(path + "/intake/revoke", json={}).is_success
    token = invite()
    values = dict.fromkeys(intake.FIELDS)
    values["heat"] = "Kotel na plyn."
    body = {"answers": json.dumps(values)}
    bad = public.post(
        "/intake/submit", headers=token, data=body, files={"files": ("x.png", b"bad", "image/png")}
    )
    assert not bad.is_success and not store.get(pid).evidence
    img = io.BytesIO()
    Image.new("RGB", (12, 12)).save(img, "PNG")
    resp = public.post(
        "/intake/submit", headers=token, data=body, files={"files": ("foto.png", img.getvalue(), "image/png")}
    )
    assert resp.is_success, resp.text
    assert public.post("/intake/open", headers=token, json={}).status_code == 409
    assert not c.post(path + "/intake/link", json={}).is_success
    assets = c.get(path).json()["doc"]["evidence"]
    assert len(assets) == 2 and assets[0]["studio_intake"] and assets[1]["studio_role"] == "photo"
    source = c.get(path.replace("/studio/", "/api/") + "/assets/" + assets[0]["id"]).text
    assert "Kotel na plyn." in source and "Odpověď není známa." in source
    assert (
        "Kotel na plyn."
        in server.agent.extract.blocks(
            store.get(pid), dict(asset_id=assets[0]["id"], filename=assets[0]["filename"], page=1)
        )[1][0][0]
    )


def test_owner_intake_and_gate_undo(client):
    c = client
    auth(c)
    pid = c.post(ROOT, json={"name": "Test B"}).json()["id"]
    path = ROOT + "/" + pid
    assert c.get(path + "/intake").is_success
    survey = dict.fromkeys(intake.FIELDS, None)
    resp = c.post(path + "/intake", files={"answers": (None, json.dumps(survey))})
    assert resp.is_success, resp.text
    doc = store.get(pid)
    records.write(
        records.directory(pid) / "extraction.json",
        dict(source_sha=records.source_hash(doc), contract=contract.VERSION, facts={}, pages=[]),
    )
    job = store.new_job(pid, server.ANALYSIS, doc.revision)
    job["status"] = "complete"
    store.put_job(job)

    def save(values):
        token = c.get(path).json()["form"]["token"]
        r = c.post(path + "/answers", json=dict(revision=doc.revision, token=token, values=values))
        r.raise_for_status()
        return r.json()["form"]

    yes = save({"cooling.present": "yes"})
    assert any(q["key"] == "cooling.details" for q in yes["questions"])
    save({"cooling.details": "Klimatizace v posledním podlaží."})
    no = save({"cooling.present": "no"})
    assert "cooling.details" not in {q["key"] for q in no["questions"] + no["known"]}
    undo = c.post(path + "/undo-answer", json=dict(revision=doc.revision, token=no["token"]))
    assert undo.is_success
    assert {q["key"]: q["value"] for q in undo.json()["form"]["known"]}["cooling.details"].startswith(
        "Klimatizace"
    )
    assert not c.post(path + "/undo-answer", json=dict(revision=doc.revision, token=no["token"])).is_success


def test_asymmetric_plan_registration_and_ambiguous_shape():
    from shapely import affinity
    from shapely.geometry import Polygon

    shape = [(0, 0), (30, 0), (30, 5), (12, 5), (12, 17), (0, 17)]
    mapped = affinity.rotate(Polygon(shape), -37)
    assert review.registration(shape, list(mapped.exterior.coords))["angle"] == 37
    square = [(0, 0), (10, 0), (10, 10), (0, 10)]
    assert review.registration(square, square) is None


def test_verified_postal_code_can_be_spaced(monkeypatch):
    from studio import map_worker

    hit = dict(address="Ukázková 12, 37312 Příkladov", score=100, attributes={"Type": "AdresniMisto"})

    def lookup(query):
        assert "373" not in query
        return {"candidates": [hit]}

    monkeypatch.setattr(map_worker.location_search, "search", lookup)
    assert map_worker.address_candidate("Ukázková 12, 373 12 Příkladov") == hit
    assert map_worker.address_candidate("Ukázková 12, 373 13 Příkladov") is None


def test_directed_facades_require_a_unique_rotation():
    edges = {"edges": [{"length_m": 32, "normal_deg": 180}, {"length_m": 26, "normal_deg": 293}]}
    map_edges = [dict(edge=1, length_m=32, azimuth_deg=156.6), dict(edge=2, length_m=26.1, azimuth_deg=269.7)]
    assert review.edge_registration(edges, map_edges)["angle"] == 337
    alternatives = [
        dict(e, edge=e["edge"] + 2, azimuth_deg=(e["azimuth_deg"] + 180) % 360) for e in map_edges
    ]
    assert review.edge_registration(edges, map_edges + alternatives) is None


def test_shared_draft_revisions_equipment_and_final_handoff(client):
    c = client
    auth(c)
    pid = c.post(ROOT, json={"name": "Sdílený dotazník"}).json()["id"]
    path = f"{ROOT}/{pid}/intake"
    public = TestClient(portal.app, base_url=BASE, headers={"Origin": BASE})

    def invite(owner_path):
        return {"X-Penb-Intake": c.post(owner_path + "/link", json={}).json()["token"]}

    def write(session, target, action, version, values, keep=(), uploads=(), headers=None):
        fields = {"action": action, "version": str(version), "answers": json.dumps(values), "keep": json.dumps(keep)}
        parts = [(k, (None, v)) for k, v in fields.items()] + list(uploads)
        return session.post(target, files=parts, headers=headers)

    token = invite(path)
    text = "Typový štítek: zkušební kotel".encode()
    answers = {"heat": {"picks": {"heating": "Plynový kotel"}}, "address": "Zkušební 1"}
    first = write(public, "/intake/submit", "save", 0, answers,
                  uploads=[("file.heating", ("stitek.txt", text)), ("files", ("poznamka.txt", b"test"))], headers=token)
    assert first.is_success, first.text
    draft = first.json()["draft"]
    assert c.get(path).json()["draft"] == draft
    assert c.get(path.rsplit("/", 1)[0]).json()["doc"]["intake_saved_at"] == draft["saved_at"]
    assert not store.get(pid).evidence
    label, extra = draft["files"]
    assert label["slot"] == "heating"
    assert c.post(path + "/file", json={"id": label["id"]}).content == text
    assert public.post("/intake/file", headers=token, json={"id": label["id"]}).content == text

    other = c.post(ROOT, json={"name": "Jiný dům"}).json()["id"]
    foreign = invite(f"{ROOT}/{other}/intake")
    assert public.post("/intake/file", headers=foreign, json={"id": label["id"]}).status_code == 404
    assert c.post(path + "/revoke", json={}).is_success
    assert public.post("/intake/file", headers=token, json={"id": label["id"]}).status_code == 404
    token = invite(path)
    assert public.post("/intake/open", headers=token, json={}).json()["draft"] == draft
    stale = write(c, path, "save", 0, {"use": "Celoročně"})
    assert stale.status_code == 409
    assert not write(c, path, "save", 1, {"heat": {"picks": {"invalid": "chyba"}}}).is_success
    assert not write(c, path, "save", 1, {}, ["c" * 32]).is_success
    assert not write(c, path, "submit", 1, answers, [label["id"]]).is_success
    assert c.get(path).json()["draft"] == draft
    answers["air"] = {"picks": {"cooling": "Bez chlazení", "ventilation": "Otevíráním oken"}}
    save = write(c, path, "save", 1, answers, [label["id"]])
    assert save.is_success
    assert public.post("/intake/file", headers=token, json={"id": extra["id"]}).status_code == 404
    latest = public.post("/intake/open", headers=token, json={}).json()["draft"]
    assert latest["version"] == 2 and latest["answers"]["air"]["picks"] == answers["air"]["picks"]
    final = dict.fromkeys(intake.FIELDS)
    final.update(answers)
    final["heat"] = {}  # Only the equipment plate is known.
    assert write(public, "/intake/submit", "submit", 1, final, [label["id"]], headers=token).status_code == 409
    response = write(public, "/intake/submit", "submit", 2, final, [label["id"]], headers=token)
    assert response.is_success, response.text
    doc = store.get(pid)
    note, asset = doc.evidence
    assert asset["studio_intake_topics"] == ["Vytápění"]
    def page_text(a):
        return server.agent.extract.blocks(doc, dict(asset_id=a["id"], filename=a["filename"], page=1))[1][0][0]
    assert "Chlazení: Bez chlazení" in page_text(note)
    assert "Příloha – Vytápění: stitek.txt" in page_text(note)
    assert "Vytápění" in page_text(asset) and "zkušební kotel" in page_text(asset)
    assert public.post("/intake/file", headers=token, json={"id": label["id"]}).status_code == 409
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM intake_files WHERE pid=?", (pid,)).fetchone()[0] == 0


def test_document_package_from_customer_to_analysis(client, monkeypatch):
    import fitz

    auth(client)
    pid = client.post(ROOT, json={"name": "Dokumentace před prohlídkou"}).json()["id"]
    path = f"{ROOT}/{pid}/intake"
    public = TestClient(portal.app, base_url=BASE, headers={"Origin": BASE})
    token = {"X-Penb-Intake": client.post(path + "/link", json={}).json()["token"]}
    schema = public.post("/intake/open", headers=token, json={}).json()["documents"]
    assert {".pdf", ".docx", ".ifc", ".skp", ".skb", ".md"} <= set(schema["formats"])
    with fitz.open() as pdf:
        pdf.new_page().insert_text((20, 40), "Vykres 1.NP")
        plan = pdf.tobytes()
    parts = [("action", (None, "save")), ("building.auto", ("1.NP.pdf", plan)),
             ("building.systems", ("Vytapeni.md", b"Technicka zprava")),
             *(("building.auto", (f"podklad-{i}.txt", str(i).encode())) for i in range(10))]
    draft = public.post("/intake/submit", files=parts, headers=token)
    assert draft.is_success, draft.text
    saved = client.get(path).json()["draft"]
    assert len(saved["files"]) == 12 and not store.get(pid).evidence
    plan_id = saved["files"][0]["id"]
    assert client.post(path + "/file", json={"id": plan_id}).content == plan
    keep = [f["id"] for f in saved["files"]]
    keep[0] = {"id": plan_id, "role": "floorplan"}
    submit = [("answers", (None, json.dumps(dict.fromkeys(intake.FIELDS)))), ("version", (None, "1")),
              ("keep", (None, json.dumps(keep))), ("building.construction", ("Skladby.txt", b"Stena 380 mm"))]
    with monkeypatch.context() as m:
        m.setattr(intake, "MAX_PACKAGE", 10)
        assert not public.post("/intake/submit", files=submit, headers=token).is_success
        assert client.get(path).json()["draft"] == saved and not store.get(pid).evidence
    r = public.post("/intake/submit", files=submit, headers=token)
    assert r.is_success, r.text
    doc = store.get(pid)
    assert len(doc.evidence) == 14
    roles = {a["filename"]: a["studio_role"] for a in doc.evidence}
    assert (roles["1.NP.pdf"], roles["Vytapeni.md"], roles["Skladby.txt"]) == ("floorplan", "systems", "construction")
    inventory = server.agent.extract.inventory(doc)
    assert {page["filename"] for page in inventory} == set(roles)
    assert not any(page.get("read_error") for page in inventory)
    note = next(page for page in inventory if page["filename"] == intake.NAME)
    content = server.agent.extract.blocks(doc, note)[1][0][0]
    assert "Dokumentace k budově" in content and "Půdorys: 1.NP.pdf" in content

def test_sixty_documents_across_project_and_saved_customer_uploads(client):
    from studio import intake
    c = client
    auth(c)
    pid = c.post(ROOT, json={"name":"Limit příloh"}).json()["id"]
    path = ROOT + "/" + pid
    invite = {"X-Penb-Intake": c.post(path+"/intake/link",json={}).json()["token"]}
    public = TestClient(portal.app, base_url=BASE, headers={"Origin":BASE})
    def direct(n, revision, start=0):
        return c.post(path+"/files",data={"revision":str(revision)},
                      files=[("files",(f"d{i}.txt",b"podklad")) for i in range(start,start+n)])
    def survey(action, version, files, keep=()):
        fields = {"action":action,"version":str(version),"keep":json.dumps(keep),"answers":json.dumps(dict.fromkeys(intake.FIELDS, None))}
        return public.post("/intake/submit",headers=invite,
                           files=[(key,(None,val)) for key,val in fields.items()] + files)
    direct(59,1).raise_for_status()
    draft = survey("save",0,[("files",("stitek.txt",b"zakaznik"))]).json()["draft"]
    assert direct(1,2,70).status_code == 422
    assert survey("save",1,[("files",("extra.txt",b"druhy"))],[draft["files"][0]["id"]]).status_code == 422
    survey("submit",1,[],[draft["files"][0]["id"]]).raise_for_status()
    from studio.evidence import document_count
    assert document_count(store.get(pid)) == 60
    assert direct(1,3,80).status_code == 422
