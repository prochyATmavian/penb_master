"""Direct entry must exercise the native calculation without an AI project."""

import pytest
from fastapi.testclient import TestClient
from studio import server, detailed, agent
from studio.engine import penb_pipeline, store
from test_workflow import isolate, payload, wait_manual


def test_schema_includes_all_user_operands():
    schema = detailed.schema()
    for group, fields in detailed.workflow.GROUP_FIELDS.items():
        assert set(fields) == set(schema["groups"][group]["properties"])
    assert set(schema["pipeline"]["properties"]) == set(penb_pipeline.Request.model_fields) - {
        "configuration",
        "revision",
    }
    assert len(schema["profiles"]) >= 46
    assert "ahu" in schema["definitions"]["ActiveSystems"]["properties"]


def populate(t):
    t["rooms"] = [
        dict(
            id="Z1",
            name="Zóna 1",
            polygon=[[0, 0], [6, 0], [6, 7], [0, 7]],
            height=2.7,
            elevation=0,
            openings=[dict(id="w1", kind="window", wall=0, offset=1, width=2.4, height=1.5, sill=0.9)],
            thermal_role="conditioned",
            floor_boundary="auto",
        )
    ]
    t["metadata"].update(
        verification="Kontrola výkresu",
        opening_inventory_verified=True,
        opening_inventory_method="Podle výkresu všech fasád",
    )
    a = t["inputs"]
    a["zones"]["zones"]["Z1"] = detailed.zone()
    a["reference_area"]["energy_reference_area_m2"] = 42
    a["identity"]["address"] = "Zkušební 1, Brno"
    a["identity"]["document_data"].update(
        municipality="Brno",
        street="Zkušební",
        postal_code="60200",
        house_number="1",
        cadastral_territory="Brno",
        parcel_numbers=["1"],
        construction_period="2000",
        building_description="Fiktivní testovací budova",
        external_conditioned_volume_m3=113.4,
        zone_reference_areas_m2={"Z1": 42},
    )
    t["pipeline"]["legal_scope"].update(assessment_date="2026-10-28", purpose="sale")


def test_detailed_model_to_worker(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(agent, "transform", lambda *a: pytest.fail("Unexpected AI call"))
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        pid = c.post("/studio/projects", json={"name": "Test specialisty"}).json()["id"]
        base = "/studio/projects/" + pid + "/manual"
        url = base + "?detailed=true&own=true"
        assert c.get("/studio/manual-schema").json()["room"]["properties"]["polygon"]
        form = c.get(url).json()
        assert form["detailed"] and form["native"] and not form["imported"]
        draft = payload(form)
        assert c.post(url + "&preview=true", json=draft).status_code == 422
        populate(draft["tree"])
        draft["tree"]["inputs"]["zones"]["zones"]["Z1"].update(
            mechanical_ventilation=True, heat_recovery_efficiency=0.73
        )
        reply = c.post(url, json=draft)
        reply.raise_for_status()
        assert c.post(url, json=draft).status_code == 409
        draft = payload(c.get(url).json())
        assert not c.get(base + "?own=true").json()["saved"]
        preview = c.post(url + "&preview=true", json=draft)
        assert preview.is_success, preview.text[:900]
        assert preview.json()["configuration"]["zones"]["Z1"]["heat_recovery_efficiency"] == 0.73
        started = c.post(url + "&calculate=true", json=draft)
        assert started.is_success, started.text[:900]
        done = wait_manual(c, url)
        for name in ("penb.pdf", "enex-draft.xml"):
            assert name in done["output"]["files"]
            response = c.get(
                base + "/download/" + name + "?detailed=true&own=true&run=" + done["job"]["id"]
            )
            assert response.is_success and len(response.content) > 100
        assert not store.get(pid).rooms


def test_two_zones_and_technical_systems(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    with TestClient(server.app, base_url="http://127.0.0.1:8788") as c:
        pid = c.post("/studio/projects", json={"name": "Dvě zóny"}).json()["id"]
        url = "/studio/projects/" + pid + "/manual?detailed=true"
        body = payload(c.get(url).json())
        t = body["tree"]
        populate(t)
        t["rooms"].append(
            dict(
                t["rooms"][0],
                id="Z2",
                name="Zóna 2",
                polygon=[[6, 0], [12, 0], [12, 7], [6, 7]],
                openings=[],
            )
        )
        values = t["inputs"]
        values["zones"]["zones"]["Z2"] = detailed.zone()
        values["reference_area"]["energy_reference_area_m2"] = 84
        values["identity"]["document_data"].update(
            external_conditioned_volume_m3=226.8, zone_reference_areas_m2={"Z1": 42, "Z2": 42}
        )
        values["zones"]["zones"]["Z1"]["cooling_enabled"] = True
        values["dhw"]["hot_water"] = dict(detailed.schema()["hot_water"], local_loss_zone_id="Z2")
        values["renewables"]["pv"] = detailed.am.Photovoltaic(capacity_kwp=4, inverter_kw=3.5).model_dump(
            mode="json", exclude_none=True
        )
        preview = c.post(url + "&preview=true", json=body)
        assert preview.is_success, preview.text[:900]
        cfg = preview.json()["configuration"]
        assert cfg["zones"]["Z1"]["cooling_enabled"] and not cfg["zones"]["Z2"]["cooling_enabled"]
        assert cfg["hot_water"]["local_loss_zone_id"] == "Z2"
        assert cfg["pv"]["capacity_kwp"] == 4
