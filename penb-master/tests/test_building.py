"""Both arms use identical page observations. No private drawings or external calls."""
from types import SimpleNamespace
import jsonschema
import pytest
from fastapi.testclient import TestClient

from studio import building as b, contract, interviews, model_extract as mx, records, server
from studio.engine import store
from test_workflow import isolate

INV = "openings.inventory"
TYPES = "openings.types"


def example():
    row = dict(tag="p1", label="Dvojice oken", kind="window", state="proposed", direction="SW",
               boundary="outside", count=2, width_mm=1400, height_mm=1200, rectangle=True,
               area_m2=None, u=1.1, spec="Dvojsklo", refs=[1])
    pages = [dict(asset_id="test", page=i+1, notes="Datum " + d, legible=True,
                  room_schedules=[]) for i, d in enumerate(("02/95", "5.2014"))]
    facts = {INV: [dict(asset_id="test", page=i+1, locator="Tabulka otvorů", quality="partial",
                       value="2 okna 1 400 × 1 200 mm, U = 1,1") for i in range(2)]}
    ex = dict(facts=facts, raw_facts=facts, pages=pages, source_sha="abc", contract=contract.VERSION)
    reply = dict(elements=[row], equipment=[], coverage=[dict(group="openings", state="proposed",
                 exhaustive=True, note="Celá fasáda", refs=[1])])
    return ex, reply


def cached(ex, reply):
    return mx.extract(ex, {}, lambda *args: reply)


def test_deduplicate_views_temporal_scope_and_provenance():
    ex, reply = example()
    row = reply["elements"][0]
    reply["elements"].extend([row.copy(), dict(row, count=1, refs=[0]), dict(row, state="existing_actual")])
    data = cached(ex, reply)
    _, _, form = b.apply(ex, data, "proposed", {})
    model = form["building"]
    assert len(model["elements"]) == 3
    assert [r["years"] for r in model["elements"] if r["earlier"]] == [[1995]]
    assert model["coverage"]["openings"]["total"] == 1
    assert not model["coverage"]["openings"]["complete"]
    assert INV not in form["resolved"]
    assert b.manual_rows(model)["window"][0]["area"] == 3.36
    assert not b.manual_rows(b.compile_model(ex, data, "as_built", {}))
    assert b.compare(ex, data, "existing_actual")["elements"] == 1
    assert ex["facts"][INV][0]["quality"] == "partial"


def test_measured_geometry_never_closes_missing_thermal_data():
    ex, reply = example()
    data = cached(ex, reply)
    result = b.compare(ex, data, "proposed")
    assert result["resolved"] == [INV] and result["derived"] == 1
    assert result["v1"] == result["v2"] + 1 + len(result["automatic"]) and not result["deferred"]
    effective, _, form = b.apply(ex, data, "proposed", {})
    assert "3.36 m²" in form["resolved"][INV]
    assert effective["facts"][INV][0]["page"] == 2
    q = next(q for q in form["questions"] if q["key"] == TYPES)
    gap, = q["takeoff"]["gaps"]
    assert gap["missing"] == ["propustnost skla", "podíl rámu"]
    edits = {}
    interviews.edit(form, edits, {gap["id"]: {"g": "0,54", "frame": .2}}, {})
    _, answers, updated = b.apply(ex, data, "proposed", edits)
    assert "g = 0.54" in updated["resolved"][TYPES] == answers[TYPES]
    item = SimpleNamespace(kind="window", orientation="SW", area=3.36)
    schedule = SimpleNamespace(elements=[item])
    b.check_schedule(updated["building"], schedule)
    item.orientation = "SE"
    with pytest.raises(ValueError):
        b.check_schedule(updated["building"], schedule)


def test_unknown_evidence_and_conflicting_rows():
    ex, reply = example()
    row = reply["elements"][0]
    row.update(width_mm=2123, u=8.5)
    reply["elements"].append(dict(row, count=3))
    model = b.compile_model(ex, cached(ex, reply), "proposed", {})
    assert len(model["conflicts"]) == 2 and b.manual_rows(model) == {}
    assert model["elements"][0]["unverified"] == ["width_mm", "u"]
    assert model["elements"][0]["area"] is None
    row.update(refs=[2])
    with pytest.raises(jsonschema.ValidationError):
        cached(ex, reply)
    for patch in ({"count": 1.2}, {"include": "yes"}, {"tag": "x"}, {"u": "nan"}, {"area_m2": -1}):
        with pytest.raises(ValueError):
            b.normalize_edit(patch)


def test_scope_and_explicit_estimation():
    ex, reply = example()
    reply["coverage"][0]["exhaustive"] = False
    data = cached(ex, reply)
    _, answers, form = b.apply(ex, data, "proposed", {contract.ESTIMATES: [INV]})
    assert INV in form["estimate_keys"] and INV not in answers
    _, answers, form = b.apply(ex, data, "proposed", {INV: "Další okno na severu 1 m²"})
    assert "3.36 m²" in answers[INV] and "na severu" in answers[INV]
    assert next(q for q in form["known"] if q["key"] == INV)["answer"] == "Další okno na severu 1 m²"
    _, answers, form = b.apply(ex, data, "proposed", {b.SCOPE: ["openings"]})
    assert "3.36 m²" in answers[INV] and TYPES not in answers


def test_cache_no_repeat_and_invalidation(tmp_path):
    ex, reply = example()
    data = mx.ensure(tmp_path, ex, {}, lambda *args: reply)
    assert mx.ensure(tmp_path, ex, {}, None) == data
    assert not mx.load(tmp_path, dict(ex, source_sha="other"))
    ex["facts"][INV][0]["value"] = "Změna rozboru"
    assert not mx.load(tmp_path, ex)


def test_http_variants_undo_and_stale_tabs(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        pid = c.post("/studio/projects", json={"name":"Syntetický dům"}).json()["id"]
        url = "/studio/projects/" + pid
        doc = store.get(pid)
        folder = records.directory(pid)
        ex, reply = example()
        ex["source_sha"] = records.source_hash(doc)
        records.write(folder/"extraction.json", ex)
        records.write(folder/"answers.json", {"geometry.volume": 360})
        records.write(mx.path(folder, ex), cached(ex, reply))
        job = store.new_job(pid, "studio-analysis", doc.revision)
        job.update(status="complete", finished=store.now())
        store.put_job(job)

        def post(form, code=200, **kw):
            r = c.post(url + "/answers", json=dict(revision=doc.revision, token=form["token"], values={}, **kw))
            assert r.status_code == code, r.text[:200]
            if code == 200:
                return r.json()["form"]

        v1 = c.get(url).json()["form"]
        assert v1["variant"] == "v1"
        v2 = post(v1, variant="proposed")
        assert v2["comparison"]["resolved"] == [INV]
        assert "geometry.volume" in [q["key"] for q in v2["questions"]]
        post(v1, 409, variant="v1")
        key = v2["building"]["elements"][0]["id"]
        post(v2, 422, elements={key: {"count": 1.5}})
        post(v2, 422, elements={"untrusted":{"count":5}})
        new = post(v2, elements={key:{"count":3}})
        assert new["building"]["elements"][0]["area"] == 5.04
        old = post(new, variant="v1")
        assert v1 == old
        again = post(old, variant="proposed")
        assert again["token"] == new["token"] and again["can_undo"]
        undo = c.post(url + "/undo-answer", json=dict(revision=doc.revision, token=again["token"]))
        assert undo.json()["form"]["token"] == v2["token"]
        assert records.read(folder/"answers.json") == {"geometry.volume":360}
        assert records.read(folder/"extraction.json") == ex


def test_benchmark_is_blind_to_specialist_answers_and_reports_deferrals(tmp_path):
    from studio import benchmark
    ex, reply = example()
    ex["facts"]["renewables.pv"] = [dict(asset_id="test", page=2, locator="Panel",
                                              value="yes", quality="complete")]
    reply["equipment"] = [dict(group="renewables", state="existing_actual", label="FVE",
                               spec="V původní části", refs=[2])]
    path = tmp_path / "extraction.json"
    records.write(path, ex)
    mx.ensure(tmp_path, ex, {}, lambda *args: reply)
    original = benchmark.report(path)
    records.write(tmp_path/"answers.json", {"identity.address":"Soukromá poznámka"})
    assert benchmark.report(path) == original and "Soukromá" not in str(original)
    proposed = original["results"][1]
    assert "renewables.pv" in proposed["added"]
    assert "renewables.pv_kwp" in proposed["deferred"]
    assert proposed["resolved"] == [INV]


def test_failed_optional_stage_keeps_original_and_retry_reuses_extraction(tmp_path, monkeypatch):
    from studio import agent
    isolate(tmp_path, monkeypatch)
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        pid = c.post("/studio/projects", json={"name":"Test opakování"}).json()["id"]
        url = "/studio/projects/" + pid
        doc = store.get(pid)
        folder = records.directory(pid)
        ex, reply = example()
        ex["source_sha"] = records.source_hash(doc)
        records.write(folder/"extraction.json", ex)
        records.write(folder/"answers.json", {"geometry.volume": 360})

        def run(call):
            job = store.new_job(pid, "studio-analysis", doc.revision)
            job.update(variant="proposed", review_only=True)
            monkeypatch.setattr(agent, "transform", call)
            agent.worker(job)
            return c.get(url).json()

        failed = run(lambda *args: {})
        assert failed["phase"] == "questions" and failed["job"]["status"] == "failed"
        assert failed["form"]["variant"] == "v1"
        success = run(lambda *args: reply)
        assert success["form"]["variant"] == "proposed"
        assert success["form"]["comparison"]["labels"][INV] == contract.INDEX[INV]["label"]
        assert records.read(folder/"answers.json") == {"geometry.volume": 360}
        assert records.read(folder/"extraction.json") == ex
