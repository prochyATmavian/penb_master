"""The two AI replies are controlled fixtures; all HTTP, storage and calculation run normally."""

import json
import time
import fitz
import pytest


def isolate(path, monkeypatch):
    from studio import agent, engine, evidence, extract, mapping, records, server

    for module in (engine, engine.store, server, records, agent, mapping, extract, evidence):
        monkeypatch.setattr(module, "DATA", path)


def wait(c, base, step):
    for _ in range(180):
        d = c.get(base).json()
        if d["phase"] not in ("analyzing", "preparing", "calculating"):
            break
        time.sleep(1)
    assert d["phase"] == step, d.get("job")
    return d


def wait_manual(c, url):
    from studio import server

    for _ in range(300):
        state = c.get(url).json()
        if state["job"]["status"] not in server.ACTIVE:
            break
        time.sleep(0.5)
    assert state["job"]["status"] == "complete", state["job"]
    return state


def payload(m):
    return dict(revision=m["revision"], token=m["token"], own=m["own"], **m["draft"])


@pytest.mark.parametrize("variant", ["v1", "existing_actual"])
def test_http_flow_produces_native_pdf(tmp_path, monkeypatch, variant):
    from studio import guidance
    monkeypatch.setattr(guidance,"today",lambda: "2026-12-16")
    from studio import server, contract, agent, extract, mapping, records
    from studio.engine import ENGINE, store, penb
    from fastapi.testclient import TestClient
    from backend.models import demo_document

    monkeypatch.syspath_prepend(str(ENGINE / "tests"))
    from test_penb_workflow import supplied
    from backend import penb_legal_scope
    from hashlib import sha256

    def basis(label):
        return dict(
            title="Synthetic " + label, edition="test-only2026", locator="Fixture " + label,
            sha256=sha256(label.encode()).hexdigest(),
        )

    isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(agent, "binary", lambda: "test-transform")
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        initial = c.post("/studio/projects", json={"name": "Test syntetické budovy"}).json()
        base = "/studio/projects/" + initial["id"]
        assert c.post(base + "/calculate", json={"revision": initial["revision"]}).status_code == 409
        r = c.post(
            base + "/note",
            json={
                "revision": initial["revision"],
                "text": "Zkušební předání dat jedné obytné zóny. Referenční plocha 90 m².",
            },
        )
        r.raise_for_status()
        doc = store.get(initial["id"])
        ref = doc.evidence[0]
        proto = demo_document(doc.id)
        proto.rooms = proto.rooms[:1]
        proto = supplied(proto, profile="Obyt1", residential=True)
        raw = {k: dict(v["value"]) for k, v in penb.input_map(proto).items()}
        room = proto.rooms[0].model_dump(mode="json")
        room["source_ids"] = [ref["id"]]
        lg = dict(
            method=penb_legal_scope.METHOD,
            source_basis=basis("scope"),
            purpose="sale",
            assessment_date="2026-10-28",
            building_id=doc.id,
            variant_id="actual1",
            building_state="existing_actual",
            state_basis=basis("current-state"),
            boundary_kind="whole_building",
            geometry_basis=basis("external-area"),
            energy_reference_area_m2=90,
            public_authority_use=False,
            intended_for_public_use=False,
            use_basis=basis("building-use"),
            exemption_review_basis=basis("exemption-inventory"),
            exemptions=[],
        )
        raw["identity"]["calculation"]["document_data"] = dict(
            source_basis=basis("synthetic identity"),
            municipality="Test",
            municipality_part="",
            street="Testovací",
            postal_code="12345",
            house_number="1",
            cadastral_territory="Test",
            parcel_numbers=["1"],
            predominant_use="Bydlení",
            construction_period="2000",
            building_heritage_protected=False,
            territory_heritage_protected=False,
            building_description="Fiktivní testovací budova",
            external_conditioned_volume_m3=250,
            zone_reference_areas_m2={room["id"]: 90.0},
            part_of_project_documentation=False,
        )
        answers = dict()
        specifics = {
            "identity.address": raw["identity"]["address"],
            "purpose.reason": "sale",
            "purpose.state": "existing_actual",
            "geometry.north": proto.settings.north,
            "geometry.volume": 250,
            "reference_area.area": 90,
            "zones.flats": 1,
            "heating.kind": "gas",
            "dhw.kind": "none",
            "ventilation.kind": "natural",
            "purpose.project": "no",
            "purpose.date": "2026-10-28",
        }
        for f in contract.FIELDS:
            choices = f["choices"] or {}
            answers[f["key"]] = specifics.get(
                f["key"],
                "no"
                if "no" in choices
                else next(iter(choices), "Podrobný syntetický údaj z výpočtové zkoušky."),
            )
        observations = [
            dict(field=k, value=str(answers[k]), quality="complete", locator="Syntetický vstup")
            for k in answers
            if k not in ("purpose.date","heating.efficiency")
        ]

        def substitute(job, prompt, schema, images, sources):
            if "coverage" in schema.get("properties", {}):
                assert variant == "existing_actual"
                return dict(elements=[], equipment=[], coverage=[])
            if schema == extract.SCHEMA:
                return dict(
                    observations=observations,
                    technical_notes="Řízené integrační předání syntetických hodnot.",
                    legible=True,
                )
            if "estimates" in schema.get("properties", {}):
                return {"estimates":[dict(key="heating.efficiency", value="91", reason="Zkušební předpoklad pro plynový kotel.")]}
            snap = records.read(records.directory(doc.id) / "submission.json")
            assert snap["system_defaults"] == {contract.EXEMPT:contract.NO_CLAIM}
            assert contract.EXEMPT not in snap["answers"]
            bindings = []
            for key in snap["resolved"]:
                if key in mapping.FIXED_PATHS:
                    continue
                group = contract.INDEX[key]["group"]
                target = next(k for k in raw[group] if k != "calculation" and raw[group][k] is not None)
                bindings.append(
                    dict(
                        field=key,
                        path="/group/" + group + "/" + target,
                        unit="text",
                        note="Řízený test přiřazení hodnoty do jádra.",
                    )
                )
            return dict(
                rooms_json=json.dumps([room]),
                inputs_json=json.dumps(raw),
                pipeline_json=json.dumps({"legal_scope": lg}),
                bindings_json=json.dumps(bindings),
                limitations=[],
            )

        monkeypatch.setattr(agent, "transform", substitute)
        r = c.post(base + "/analyze", json={"revision": doc.revision, "variant": variant})
        r.raise_for_status()
        s = wait(c, base, "questions")
        assert s["form"]["variant"] == variant
        assert all(q["key"]!=contract.EXEMPT for q in s["form"]["questions"]+s["form"]["known"])
        initial = 2 if variant=="v1" else 1
        assert s["remaining"] == initial
        early_url = base + "/manual?from_extraction=true"
        early = c.get(early_url).json()
        assert early["from_extraction"] and early["draft"]["values"]["reference_area.area"] == 90
        early_body = payload(early)
        early_body["values"]["identity.address"] = "Dřívější ruční verze, Brno"
        c.post(early_url, json=early_body).raise_for_status()
        token = s["form"]["token"]
        r = c.post(base + "/prepare", json={"revision": doc.revision, "token": token})
        assert r.status_code == 422, (r.status_code, r.text)
        bad = c.post(
            base + "/answers",
            json={
                "revision": doc.revision,
                "token": token,
                "values": {"purpose.date": "2026-10-28", "geometry.volume": -2},
            },
        )
        assert bad.status_code == 422
        assert c.get(base).json()["remaining"] == initial
        original = c.get(f"/api/projects/{doc.id}/assets/{ref['id']}")
        assert original.is_success and original.headers["content-disposition"].startswith("inline")
        # A specialist can reconsider an earlier answer, but never delegate a documented value.
        bad_estimate = c.post(base + "/answers", json={"revision":doc.revision, "token":token,
            "values":{}, "estimates":{"reference_area.area":True}})
        assert bad_estimate.status_code == 422
        entered = c.post(base + "/answers", json={"revision":doc.revision, "token":token,
            "values":{"heating.efficiency":87}})
        entered.raise_for_status()
        token = entered.json()["form"]["token"]
        assert entered.json()["remaining"] == initial-1
        r = c.post(
            base + "/answers",
            json={"revision": doc.revision, "token": token, "values": {"purpose.date": "2026-10-28"} if variant=="v1" else {}, "estimates":{"heating.efficiency":True}},
        )
        r.raise_for_status()
        s = r.json()
        assert s["remaining"] == 0
        assert s["form"]["estimate_keys"] == ["heating.efficiency"]
        day="2026-10-28" if variant=="v1" else guidance.today()
        assert any(k["key"] == "purpose.date" and k["value"] == day for k in s["form"]["known"])
        assert c.post(base + "/prepare", json={"revision": doc.revision, "token": token}).status_code == 409
        r = c.post(base + "/prepare", json={"revision": doc.revision, "token": s["form"]["token"]})
        r.raise_for_status()
        s = wait(c, base, "ready")
        assert s["estimates"]["heating.efficiency"]["value"] == 91
        sealed = records.read(records.directory(doc.id) / "sealed.json")
        assert "heating.efficiency" not in sealed["answers"]
        assert sealed["resolved"]["heating.efficiency"] == 91
        # A specialist can take over the detailed pipeline without another mapping call.
        editor = c.get(base + "/manual").json()
        assert not editor["from_extraction"]
        assert c.get(early_url).json()["draft"]["values"]["identity.address"] == "Dřívější ruční verze, Brno"
        assert editor["native"] and editor["draft"]["tree"]["rooms"]
        manual_body = payload(editor)
        manual_body["values"]["identity.address"] = "Specialista 12, Brno"
        monkeypatch.setattr(agent, "transform", lambda *args: (_ for _ in ()).throw(AssertionError("AI v ručním režimu")))
        original_inputs = c.get(base + "/manual/prepared")
        assert original_inputs.is_success, original_inputs.text[:500]
        assert original_inputs.json()["compiled"]["services"]
        assert original_inputs.json()["configuration"]["address"] != "Specialista 12, Brno"
        detail = c.get(base + "/manual?detailed=true").json()
        assert detail["from_native"] and detail["draft"]["tree"]["rooms"]
        changed = payload(detail)
        changed["tree"]["inputs"]["identity"]["address"] = "Podrobná 2, Brno"
        direct = c.post(base + "/manual?detailed=true&preview=true", json=changed)
        assert direct.is_success, direct.text[:1100]
        assert direct.json()["configuration"]["address"] == "Podrobná 2, Brno"
        assert not c.get(base + "/manual").json()["saved"]
        inspection = c.post(base + "/manual?preview=true", json=manual_body)
        assert inspection.is_success, inspection.text[:500]
        assert inspection.json()["configuration"]["address"] == "Specialista 12, Brno"
        assert inspection.json()["compiled"]["services"]
        manual_body["values"].update(vent_mode="mechanical",vent_sfp=550,vent_recovery=77,
            cooling_mode="yes",cooling_eer=3.4,pv_mode="yes",installed_pv_kwp=4,installed_pv_inverter=3.5)
        extra = c.post(base + "/manual?preview=true", json=manual_body)
        assert extra.is_success, extra.text[:1500]
        cfg=extra.json()["configuration"]
        zone=next(iter(cfg["zones"].values()))
        assert zone["mechanical_ventilation"] and zone["heat_recovery_efficiency"]==.77
        assert zone["cooling_enabled"] and cfg["cooling_eer"]==3.4
        assert cfg["pv"]["capacity_kwp"]==4
        manual_run = c.post(base + "/manual?calculate=true", json=manual_body)
        assert manual_run.is_success, manual_run.text[:1000]
        result = wait_manual(c, base + "/manual")
        assert "penb.pdf" in result["output"]["files"]
        assert c.get(base).json()["phase"] == "ready"
        r = c.post(
            base + "/answer",
            json={"revision": doc.revision, "token": token, "key": "purpose.date", "value": "2026-10-27"},
        )
        assert r.status_code == 409
        monkeypatch.setattr(guidance,"today",lambda: "2026-12-17")
        r = c.post(base + "/calculate", json={"revision": s["doc"]["revision"]})
        r.raise_for_status()
        s = wait(c, base, "result")
        pdf = c.get(base + "/download/penb.pdf")
        pdf.raise_for_status()
        d = fitz.open(stream=pdf.content, filetype="pdf")
        assert len(d) > 2
        assert c.get(base + "/download/reference.pdf").status_code == 404
        assert s["output"]["rows"][0]["value"] == 90
        assert (records.directory(doc.id) / "sealed.json").is_file()


def test_sample_has_no_heldout_report(tmp_path, monkeypatch):
    from studio import server, evidence, extract
    from studio.engine import store
    from fastapi.testclient import TestClient
    from hashlib import sha256
    import pytest

    if not evidence.SAMPLE.is_dir() or not evidence.REFERENCE.is_file():
        pytest.skip("Vyžaduje originály vzorku a oddělený referenční průkaz.")
    isolate(tmp_path, monkeypatch)
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        p = c.post("/studio/projects", json={}).json()
        result = c.post("/studio/projects/" + p["id"] + "/sample", json={"revision": p["revision"]})
        result.raise_for_status()
        doc = store.get(p["id"])
        assert len([a for a in doc.evidence if not a.get("sketch_original_id")]) == 21
        assert sha256(evidence.REFERENCE.read_bytes()).hexdigest() not in {a["sha256"] for a in doc.evidence}
        pages = extract.inventory(doc)
        assert len(pages) == 34
        for page in pages:
            path, blocks = extract.blocks(doc, page)
            assert path.is_file() and all(text or images for text, images in blocks)


def test_analysis_reports_finished_files_before_a_slower_page_and_reuses_them(tmp_path, monkeypatch):
    from threading import Event
    from fastapi.testclient import TestClient
    from studio import agent, extract, records, server
    from studio.engine import store

    isolate(tmp_path, monkeypatch)
    release = Event()
    monkeypatch.setattr(agent, "binary", lambda: "test-transform")
    calls = []

    def transform(job, prompt, schema, images, sources):
        page_key = next(iter(sources))
        calls.append(page_key)
        if page_key == slow_key and not release.is_set():
            assert release.wait(10)
            raise ValueError("Chyba první strany")
        return dict(observations=[], technical_notes="", legible=True)

    monkeypatch.setattr(agent, "transform", transform)
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        pid = c.post("/studio/projects", json={}).json()["id"]
        base = f"/studio/projects/{pid}"
        with fitz.open() as pdf:
            for label in ("First", "Second"):
                pdf.new_page().insert_text((20, 50), label)
            files = [("files", ("plans.pdf", pdf.tobytes())), ("files", ("note.txt", b"Notes")),
                     ("files", ("last.txt", b"More notes"))]
        upload = c.post(base + "/files", files=files, data={"revision": store.get(pid).revision})
        upload.raise_for_status()
        doc = store.get(pid)
        plan, note, last = [asset["id"] for asset in doc.evidence]
        slow_key = f"{plan}:1"
        revision = {"revision": doc.revision}
        c.post(base + "/analyze", json=revision).raise_for_status()
        try:
            until = time.monotonic() + 8
            while time.monotonic() < until:
                job = c.get(base).json()["job"]
                if (job.get("analysis") or {}).get("done") == 2:
                    break
                time.sleep(.05)
            counts = job["analysis"]["files"]
            assert job["started"] and job["analysis"]["eta_at"] > time.time()
            assert counts[plan] == dict(total=2, done=1, active=1, failed=0)
            assert counts[note] == dict(total=1, done=1, active=0, failed=0)
            assert counts[last] == dict(total=1, done=0, active=0, failed=0)
        finally:
            release.set()
        stopped = wait(c, base, "analysis_failed")["job"]
        assert stopped["finished"] and stopped["analysis"]["files"][plan]["failed"] == 1
        assert stopped["analysis"]["files"][note]["done"] == 1
        c.post(base + "/analyze", json=revision).raise_for_status()
        finished = wait(c, base, "questions")
        assert finished["analyzed_pages"] == {plan: 2, note: 1, last: 1}
        assert calls.count(slow_key) == 2 and calls.count(f"{note}:1") == 1
        ledger = records.read(records.directory(pid) / "extraction.json")
        assert [(p["asset_id"], p["page"]) for p in ledger["pages"]] == [
            (r["asset_id"], r["page"]) for r in extract.inventory(doc)
        ]
