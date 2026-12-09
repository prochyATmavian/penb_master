"""A specialist must be able to start empty or take over prepared data without Codex."""

import json
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient
from test_workflow import isolate, payload, wait_manual
from studio import server, agent, extract, records, manual, facades, contract
from studio.engine import store, penb

CASE = Path(__file__).resolve().parents[1] / "overeni" / "trebonska-672"

requires_case = pytest.mark.skipif(
    not (CASE / "08-vstupy.json").is_file(),
    reason="Vyžaduje místní podklady k ověření Třeboňské.",
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(
        agent, "transform", lambda *args: pytest.fail("Ruční režim nesmí spouštět AI.")
    )
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        p = c.post("/studio/projects", json={"name": "Ruční výpočet"}).json()
        yield c, store.get(p["id"]), "/studio/projects/" + p["id"]


def test_empty_manual_draft_validation_and_pdf(project):
    c, doc, base = project
    url = base + "/manual"
    m = c.get(url).json()
    assert not m["saved"] and not m["imported"] and not doc.evidence
    body = payload(m)
    body["values"]["identity.address"] = "Dům 1, Brno"
    saved = c.post(url, json=body)
    saved.raise_for_status()
    assert c.get("/studio/projects").json()[0]["manual_status"] == "draft"
    assert c.post(url, json=body).status_code == 409
    body = payload(c.get(url).json())
    assert body["values"]["identity.address"] == "Dům 1, Brno"
    assert c.post(url + "?calculate=true", json=body).status_code == 422
    body["values"].update(
        {
            "identity.parcel": "Brno, 100",
            "identity.period": "2004",
            "identity.heritage": "none",
            "zones.flats": 2,
            "reference_area.area": "180,5",
            "geometry.volume": 530,
            "perimeter_m": 40,
            "bridge_delta_u": 0.04,
            "carrier": "gas",
            "heating_generation_pct": 90,
            "heating_distribution_pct": 94,
            "heating_emission_pct": 89,
            "water_m3_year": 36,
            "dhw_generation_pct": 91,
            "dhw_distribution_pct": 86,
            "lit_area": 160,
            "illuminance_lx": 50,
            "light_type_factor": 1.4,
            "light_control_factor": 1,
            "light_maintenance_factor": 1,
            "light_daylight_factor": 1,
        }
    )
    for el, area, u in zip(
        body["elements"], [180, 20, 100, 100], [0.26, 1.1, 0.2, 0.3], strict=True
    ):
        el.update(area=area, u=u)
    body["values"]["envelope_area"] = 450
    assert c.post(url + "?calculate=true", json=body).status_code == 422
    del body["values"]["envelope_area"]
    c.post(url + "?calculate=true", json=body).raise_for_status()
    m = wait_manual(c, url)
    assert c.get("/studio/projects").json()[0]["manual_status"] == "complete"
    assert m["output"]["energy_class"] in "ABCDEFG"
    link = url + "/download/penb.pdf?run=" + m["job"]["id"]
    pdf = c.get(link)
    pdf.raise_for_status()
    with fitz.open(stream=pdf.content, filetype="pdf") as handle:
        assert "Dům 1, Brno" in "".join(p.get_text() for p in handle)
    assert c.get(base).json()["phase"] == "upload"
    edited = payload(m)
    edited["values"]["geometry.volume"] = 550
    c.post(url, json=edited).raise_for_status()
    assert c.get(link).status_code == 409
    assert c.get(url).json()["output"] is None


def test_manual_calculation_from_document_analysis_without_finishing_interview(project, monkeypatch):
    from test_workflow import wait

    c, doc, base = project
    c.post(base + "/note", json={"revision": doc.revision, "text": "Umělý podklad pro zkoušku zadání."}).raise_for_status()
    doc = store.get(doc.id)
    facts = {
        "identity.address": "Dům 1, Brno",
        "identity.parcel": "Brno, 100",
        "identity.period": "2004",
        "identity.heritage": "none",
        "purpose.reason": "voluntary",
        "zones.flats": "2",
        "reference_area.area": "180.5",
        "geometry.volume": "530",
        "heating.kind": "gas",
    }
    values = {
        "perimeter_m": 40, "bridge_delta_u": 0.04, "heating_generation_pct": 90,
        "heating_distribution_pct": 94, "heating_emission_pct": 89, "dhw_generation_pct": 91,
        "dhw_distribution_pct": 86, "lit_area": 160, "illuminance_lx": 50,
        "light_type_factor": 1.4, "light_control_factor": 1,
        "light_maintenance_factor": 1, "light_daylight_factor": 1,
    }
    loc = dict(state="existing", locator="Tabulka nákladů a konstrukcí")
    response = {
        "observations": [dict(field=k, value=v, quality="complete", locator="Identifikace")
                         for k, v in facts.items()],
        "calculation_values": [dict(key=k, value=v, **loc) for k, v in values.items()] + [
            dict(key="heating_generation_pct", value=96, **(loc | {"state": "proposed"})),
            dict(key="glazing_g", value=0.4, **loc), dict(key="glazing_g", value=0.5, **loc),
        ],
        "calculation_surfaces": [
            dict(kind=kind, rows=[dict(name=kind, area=area, u=u, orientation=orient)], **loc)
            for kind, area, u, orient in [
                ("wall", 180, 0.26, "N"), ("window", 20, 1.1, "N"),
                ("roof", 100, 0.2, "horizontal"), ("ground", 100, 0.3, "horizontal"),
            ]
        ],
        "heated_storeys": dict(storeys=[1], **loc),
        "room_schedules": [dict(storey=1, rooms=[
            dict(label="101 Pokoj", area_m2=80, use="windowed"),
            dict(label="102 Chodba", area_m2=80, use="other"),
        ])],
        "uniform_clear_height_m": 2.62,
        "technical_notes": "Rozměry a provoz pro integrační test.",
        "legible": True,
    }

    def transform(job, prompt, schema, images, sources):
        assert schema == extract.SCHEMA
        import jsonschema
        jsonschema.validate(response, schema)
        return response

    monkeypatch.setattr(agent, "binary", lambda: "test-transform")
    monkeypatch.setattr(agent, "transform", transform)
    c.post(base + "/analyze", json={"revision": doc.revision}).raise_for_status()
    before = wait(c, base, "questions")
    monkeypatch.setattr(agent, "transform", lambda *args: pytest.fail("Ruční volba nesmí spouštět AI."))
    assert before["remaining"] > 0
    url = base + "/manual"
    model = c.get(url).json()
    assert model["from_extraction"] and not model["has_ai"]
    assert model["sources"][0]["notes"] == response["technical_notes"]
    draft = model["draft"]
    assert draft["values"]["reference_area.area"] == 180.5
    assert draft["values"]["carrier"] == "gas"
    assert draft["values"]["heating_generation_pct"] == 90
    assert draft["values"]["clear_height_m"] == 2.62
    assert draft["values"]["net_floor_area_m2"] == 160
    assert draft["values"]["windowed_floor_fraction"] == 0.5
    assert draft["values"]["glazing_g"] == manual.DEFAULTS["glazing_g"]
    assert draft["elements"][0]["area"] == 180
    assert not c.get(url + "?own=true").json()["imported"]
    assert c.get(url + "?detailed=true").json()["draft"]["tree"]["inputs"]["reference_area"]["energy_reference_area_m2"] == 180.5

    body = payload(model)
    assert c.post(url + "?calculate=true&from_extraction=true", json=body).status_code == 422
    body["values"]["water_m3_year"] = 36
    c.post(url + "?calculate=true&from_extraction=true", json=body).raise_for_status()
    done = wait_manual(c, url + "?from_extraction=true")
    assert done["output"]["energy_class"] in "ABCDEFG"
    c.get(url + "/download/penb.pdf", params={
        "from_extraction": True, "run": done["job"]["id"],
    }).raise_for_status()
    assert c.get("/studio/projects").json()[0]["manual_from_extraction"]
    after = c.get(base).json()
    assert after["phase"] == "questions" and after["form"] == before["form"]
    assert not (records.directory(doc.id) / "submission.json").exists()


def test_legacy_analysis_prefills_partial_address_and_exposes_documented_areas(project):
    c, doc, base = project
    c.post(base + "/note", json={"revision": doc.revision, "text": "Dva podklady z rozboru."}).raise_for_status()
    doc = store.get(doc.id)
    asset = doc.evidence[0]
    source = dict(filename=asset["filename"], page=1, asset_id=asset["id"])
    where = dict(**source, locator="Tabulka")
    extraction = dict(
        source_sha=records.source_hash(doc), contract=contract.VERSION,
        facts={
            "identity.address": [
                dict(**where, value="Borovany.", quality="partial"),
                dict(**where, value="Borovany, č. 672. Budova je označena štítkem.", quality="partial"),
            ],
            "zones.flats": [dict(**where, value=35, quality="complete")],
            "opaque.walls": [dict(**where, value="Zpráva 365 mm, výkres 375 mm.", quality="conflict")],
        },
        pages=[dict(**source, notes="Kóty dle výkresu.", uniform_clear_height_m=2.62,
                    room_schedules=[dict(storey=1, rooms=[
                        dict(label="101 Pokoj", area_m2=40, use="windowed"),
                        dict(label="102 Výtah", area_m2=2, use="shaft"),
                    ])])],
    )
    path = records.directory(doc.id) / "extraction.json"
    records.write(path, extraction)
    job = store.new_job(doc.id, server.ANALYSIS, doc.revision)
    job.update(status="complete")
    store.put_job(job)
    url = base + "/manual?from_extraction=true"
    editor = c.get(url).json()
    assert editor["draft"]["values"]["identity.address"] == "Borovany, č. 672"
    assert editor["draft"]["values"]["zones.flats"] == 35
    assert editor["draft"]["values"]["clear_height_m"] == 2.62
    address = next(f for g in editor["groups"] for f in g["fields"] if f["key"] == "identity.address")
    assert address["from_partial_source"]
    assert editor["floor_totals"] == [dict(storey=1, net_m2=40, sources=[source])]
    assert "net_floor_area_m2" not in editor["draft"]["values"]
    assert editor["draft"]["elements"][0]["u"] == ""
    walls = next(f for f in editor["source_facts"] if f["key"] == "opaque.walls")
    assert walls["observations"][0]["quality"] == "conflict"
    assert c.get(base).json()["remaining"] > 0

    extraction["facts"]["identity.address"].append(dict(**where, value="Borovany, č. 673", quality="partial"))
    records.write(path, extraction)
    assert "identity.address" not in c.get(url).json()["draft"]["values"]


@requires_case
def test_takeover_verified_schedule(project):
    c, doc, base = project
    url = base + "/manual"
    params = json.loads((CASE / "08-vstupy.json").read_text())
    folder = records.directory(doc.id)
    snap = dict(
        resolved=params.pop("resolved"),
        source_sha=records.source_hash(doc),
        contract=contract.VERSION,
    )
    params.update(revision=doc.revision, snapshot_sha256=penb.digest(snap))
    records.write(folder / "submission.json", snap)
    records.write(folder / "facades-prepared.json", params)
    job = store.new_job(doc.id, server.PREPARE, doc.revision)
    job.update(
        status="complete",
        result=dict(
            revision=doc.revision,
            method=facades.METHOD,
            inputs_sha256=penb.digest(params),
        ),
    )
    store.put_job(job)
    m = c.get(url).json()
    assert c.get(base).json()["phase"] == "ready" and m["has_ai"] and not m["own"]
    assert m["draft"]["elements"] == params["schedule"]["elements"]
    assert m["draft"]["values"]["net_floor_area_m2"] == 1447.22
    prepared = c.get(url + "/prepared")
    prepared.raise_for_status()
    original = prepared.json()
    assert original["original"] and original["zone"]["floor_area_m2"] == 1447.22
    assert set(original["references"]) == {"classification", "requirement"}
    assert len(original["references"]["classification"]["zone"]["hours"]) == 8760 + 744
    assert original["assessment"]["purpose.date"] == snap["resolved"]["purpose.date"]
    for link, surface in zip(
        original["surface_links"], original["schedule"]["elements"], strict=True
    ):
        source = [m["draft"]["elements"][i] for i in link["rows"]]
        assert all(
            row["kind"] == surface["kind"]
            and row["orientation"] == surface["orientation"]
            for row in source
        )
        assert sum(row["area"] for row in source) == pytest.approx(surface["area"])
    preview = c.post(url + "?preview=true", json=payload(m))
    preview.raise_for_status()
    before = preview.json()
    assert before["options"]["air_volume_m3"] == pytest.approx(1447.22 * 2.62)
    assert len(before["zone"]["hours"]) == 8760 + 744
    assert not c.get(url).json()["saved"]
    c.post(url + "?calculate=true", json=payload(m)).raise_for_status()
    m = wait_manual(c, url)
    assert m["output"]["energy_class"] == "D"
    assert m["output"]["rows"][2]["value"] == pytest.approx(123.76, abs=0.01)
    calculated = c.get(url + "/download/vypocet.json?run=" + m["job"]["id"]).json()
    assert calculated["scenario_sha256"] == before["signature"]
    body = payload(m)
    body["values"]["heating_distribution_pct"] = "70,5"
    c.post(url + "?calculate=true", json=body).raise_for_status()
    changed = wait_manual(c, url)
    assert changed["output"]["rows"][2]["value"] > m["output"]["rows"][2]["value"]
    exported = c.get(url + "/download/vstupy.json?run=" + changed["job"]["id"]).json()
    assert exported["schedule"]["heating_distribution_pct"] == 70.5
    assert c.get(url + "/prepared").json()["signature"] == original["signature"]
    assert "87 %" not in exported["resolved"]["heating.equipment"]
    assert "87 %" in exported["specialist_input"]["values"]["heating.equipment"]
    assert c.get(base).json()["phase"] == "ready"
    assert records.read(folder / "facades-prepared.json") == params
    assert (
        c.get(url + "?own=true").json()["draft"]["elements"] != m["draft"]["elements"]
    )


@requires_case
def test_loss_methods_and_sensitive_source_fields(project):
    from copy import deepcopy

    _, doc, _ = project
    params = json.loads((CASE / "08-vstupy.json").read_text())
    groups, initial = manual.new_form(params["resolved"], params)
    draft = deepcopy(initial)
    draft["values"].update(loss_mode="physical", pipe_length_m="8,4", storage_l=0)
    with pytest.raises(ValueError, match="měrné ztráty"):
        manual.compile_facades(doc, groups, draft, initial)
    draft["values"].update(pipe_loss_wh_m_day=100, carrier="electricity")
    snap, data = manual.compile_facades(doc, groups, draft, initial)
    assert snap["resolved"]["heating.kind"] == "electric"
    assert "heating.network" not in snap["resolved"]
    assert data["options"]["actual_dhw_losses"]["pipe_length_m"] == 8.4
    assert data["schedule"]["dhw_distribution_pct"] is None
    draft["values"].update(loss_mode="efficiency", carrier="gas")
    _, data = manual.compile_facades(doc, groups, draft, initial)
    assert "actual_dhw_losses" not in data["options"]
    assert data["schedule"]["dhw_distribution_pct"] == 92.6


@requires_case
def test_per_surface_data_and_direct_preview(project):
    from studio import parts

    c, doc, base = project
    url = base + "/manual"
    params = json.loads((CASE / "08-vstupy.json").read_text())
    _, source = manual.new_form(params["resolved"], params)
    m = c.get(url).json()
    body = payload(m)
    allowed = {f["key"] for g in m["groups"] for f in g["fields"]}
    body["values"].update({k: v for k, v in source["values"].items() if k in allowed})
    body["elements"] = source["elements"]
    rows = body["elements"]
    i = next(i for i, e in enumerate(rows) if e["kind"] == "window")
    rows[i]["area"] /= 2
    rows[i].update(
        name="Vlevo",
        azimuth_deg="133,5",
        fixed_shading=0.4,
        glazing_g=0.54,
        glazed_fraction=0.8,
        incidence_factor=1,
        blind_factor=0.2,
    )
    rows.append(dict(rows[i], name="Vpravo", fixed_shading=1, blind_factor=1))
    rows[0].update(
        layers=[dict(mm=200, **{"lambda": 0.08})],
        mass_class="D",
        capacity_j_m2k=180000,
        solar_absorptance=0.73,
    )
    body["values"].update(
        bridge_mode="items",
        dhw_carrier="gas",
        dhw_auxiliary_w=46,
        loss_mode="physical",
        pipe_loss_operation="draw_hours",
        pipe_length_m=20,
        pipe_loss_wh_m_day=100,
        storage_l=0,
    )
    body["bridges"] = [
        dict(kind="linear", quantity=12, factor=0.14),
        dict(kind="point", quantity=3, factor=0.3),
    ]
    body["lights"] = [{k: body["values"][k] for k, *_ in parts.LIGHT_FIELDS}]
    body["lights"][0].update(lit_area=20, illuminance_lx=200)
    response = c.post(url + "?preview=true", json=body)
    assert response.is_success, response.text[:700]
    data = response.json()
    z = data["zone"]
    assert z["thermal_bridges_w_k"] == pytest.approx(12 * 0.14 + 3 * 0.3)
    assert z["surfaces"][0]["mass_class"] == "D"
    assert z["surfaces"][0]["resistance_m2k_w"] == pytest.approx(2.5)
    assert z["surfaces"][0]["solar_absorptance"] == 0.73
    assert data["configuration"]["hot_water"]["generator"]["carrier"] == "gas"
    assert data["configuration"]["hot_water"]["pipe_loss_operation"] == "draw_hours"
    left, right = z["surfaces"][i], z["surfaces"][-1]
    assert left["window_solar_transmittance"] == pytest.approx(0.54 * 0.8 * 0.4)
    assert right["window_solar_transmittance"] == pytest.approx(0.54 * 0.8)
    assert left["solar_plane"] != right["solar_plane"]
    strong = next(
        h["irradiation_w_m2"]
        for h in z["hours"]
        if h["irradiation_w_m2"][right["solar_plane"]] > 300
    )
    assert strong[left["solar_plane"]] == pytest.approx(
        0.2 * strong[right["solar_plane"]]
    )
    assert len(data["services"]["zones"]["Z1"]["reference_lighting_kwh"]) == 8760
    assert not store.jobs(doc.id)
    c.post(url + "?calculate=true", json=body).raise_for_status()
    m = wait_manual(c, url)
    result = c.get(url + "/download/vypocet.json?run=" + m["job"]["id"]).json()
    assert result["scenario_sha256"] == data["signature"]
    assert result["operating_hours"] == 8760
    assert result["options"]["surface_inputs"][-1]["name"] == "Vpravo"
    assert result["options"]["dhw_carrier"] == "gas"
    assert m["draft"]["elements"][0]["layers"] == rows[0]["layers"]
    body = payload(m)
    body["elements"][i]["glazing_g"] = -0.01
    assert c.post(url + "?preview=true", json=body).status_code == 422


@requires_case
def test_installed_systems_and_proposals_are_separate(project):
    """Use the verified geometry, add synthetic plant, check the actual hourly accounts."""
    from copy import deepcopy

    client, doc, base = project
    model = client.get(base + "/manual?own=true").json()
    assert {"ventilation", "cooling", "pv"} <= {g["key"] for g in model["groups"]}
    params = json.loads((CASE / "08-vstupy.json").read_text())
    groups, initial = manual.new_form(params["resolved"], params)
    d = deepcopy(initial)
    v = d["values"]
    v.update(
        vent_mode="mechanical",
        vent_sfp=500,
        vent_recovery=80,
        vent_flow_mode="fixed",
        vent_flow=1000,
        cooling_mode="yes",
        cooling_capacity_kw=60,
        pv_mode="yes",
        installed_pv_kwp=35,
        installed_pv_inverter=30,
        battery_mode="yes",
        battery_kw=10,
        battery_kwh=22,
        carrier="heat_pump",
        heating_cop=3.5,
        dhw_cop=2.7,
        source_mode="parallel",
        primary_kw=160,
        backup_carrier="gas",
        backup_pct=95,
        backup_kw=40,
        pv_kwp=0,
        recovery=0,
    )
    snap, compiled = manual.compile_facades(doc, groups, d, initial)
    assert snap["resolved"]["ventilation.kind"] == "mechanical"
    assert snap["resolved"]["renewables.pv_kwp"] == 35
    assert snap["resolved"]["heating.equipment"] == "Tepelné čerpadlo"
    assert "CZT" not in snap["resolved"]["dhw.details"]
    info = manual.inspect_facades(snap, compiled)
    leak = info["options"]["air_volume_m3"] * v["infiltration_ach"]
    assert info["zone"].hours[744].airflow_m3_h == pytest.approx(leak + 200)
    assert info["configuration"].hot_water.generator.performance == 2.7
    for ref in info["references"].values():
        assert ref["zone"].hours[744].airflow_m3_h == pytest.approx(leak + 1000)
        assert not ref["configuration"].pv.capacity_kwp
        assert ref["services"]["zones"]["Z1"]["fan_count"] == 2
    # A standalone project has no extra inherited interview fields.
    body = payload(model)
    keys = {f["key"] for g in model["groups"] for f in g["fields"]}
    body.update(
        d,
        values={
            k: x for k, x in v.items() if k in keys and k not in manual.DESCRIPTIONS
        },
    )
    url = base + "/manual"
    result = client.post(url + "?calculate=true", json=body)
    assert result.is_success, result.text[:500]
    completed = wait_manual(client, url)
    assert completed["draft"]["values"]["vent_recovery"] == 80
    assert "Nucené větrání" in [row["label"] for row in completed["output"]["rows"]]
    run = completed["job"]["id"]
    r = client.get(url + "/download/vypocet.json?run=" + run).json()
    assert r["end_uses_kwh"]["ventilation"] == pytest.approx(8760 * 2 * 500 / 3600)
    assert r["end_uses_kwh"]["cooling"] > 0
    assert r["recommended"] is None
    assert r["energy_class"] in "ABCDEFG"
    first, second = r["heating_sources"]
    assert first["useful_output_kwh"] == pytest.approx(4 * second["useful_output_kwh"])
    e = r["electricity_balance_kwh"]
    assert e["pv_kwh"] > e["onsite_regulated_kwh"] > e["battery_discharge_kwh"] > 0
    assert e["pv_kwh"] == pytest.approx(
        e["onsite_regulated_kwh"] + e["export_kwh"] + e["battery_loss_kwh"]
    )
    assert sum(r["end_uses_kwh"].values()) == pytest.approx(r["annual_delivered_kwh"])
    with fitz.open(
        stream=client.get(url + "/download/penb.pdf?run=" + run).content, filetype="pdf"
    ) as handle:
        text = " ".join(" ".join(page.get_text().split()) for page in handle)
        assert (
            "Rovnotlaké větrání" in text
            and "Fotovoltaika" in text
            and "Baterie" in text
        )
        assert "aktivně nechladí" not in text and "nulovou dodávku" not in text


@requires_case
def test_hidden_plant_is_ignored_and_enabled_inputs_are_required(project):
    _, doc, _ = project
    params = json.loads((CASE / "08-vstupy.json").read_text())
    groups, d = manual.new_form(params["resolved"], params)
    v = d["values"]
    v.update(
        vent_mode="extract",
        vent_recovery=85,
        installed_pv_kwp=10,
        battery_mode="yes",
        cooling_capacity_kw=6,
    )
    snap, compiled = manual.compile_facades(doc, groups, d)
    assert (
        not {"vent_recovery", "installed_pv_kwp", "battery_mode", "cooling_capacity_kw"}
        & compiled["options"].keys()
    )
    case = manual.inspect_facades(snap, compiled)
    service = case["services"]["zones"]["Z1"]
    assert service["fan_count"] == 1 and max(service["mechanical_flow_m3_h"]) > 0
    assert (
        not case["configuration"].pv.capacity_kwp
        and not case["zone"].cooling_capacity_w
    )
    for key, value, matches in (
        ("pv_mode", "yes", "střídače"),
        ("vent_flow_mode", "fixed", "Stálý průtok"),
        ("carrier", "heat_pump", "Topný faktor"),
        ("vent_sfp", 0, "Měrný příkon"),
    ):
        old = v[key]
        v[key] = value
        with pytest.raises(ValueError, match=matches):
            manual.compile_facades(doc, groups, d)
        v[key] = old
