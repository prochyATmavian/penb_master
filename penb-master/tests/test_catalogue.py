from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from studio import server, manual, parts, contract

CASE = Path(__file__).parents[1] / "overeni/trebonska-672/08-vstupy.json"


def test_catalogue_scopes_and_valid_choices():
    data = server.catalog()["presets"]
    c = data["groups"]
    assert all(r["source"] in data["sources"] for group in c.values() for r in group)
    fields = {f["key"]: f for g in manual.sections() for f in g["fields"]}
    excluded = {
        "reference_area.area",
        "geometry.volume",
        "net_floor_area_m2",
        "air_volume_m3",
        "perimeter_m",
        "envelope_area",
        "water_m3_year",
        "pipe_length_m",
        "lit_area",
    }
    assert {k for k, f in fields.items() if f["kind"] == "number"} - set(c) - {
        "soil_lambda",
        "soil_capacity",
    } == excluded
    for kind in parts.TITLES:
        for field in parts.fields(kind):
            assert field["choices"] or field["key"] in c
        for entry in c["part_" + kind]:
            e, _ = parts.compile_surface(
                dict(
                    kind=kind,
                    orientation="horizontal" if kind in ("ground", "roof") else "S",
                    area=10,
                    **entry["values"],
                ),
                1,
                manual.DEFAULTS,
            )
            assert e.u > 0
    for kind in ("wall", "roof", "ground"):
        for simple, assembly in zip(c["part_" + kind], c["layers_" + kind], strict=True):
            element, _ = parts.compile_surface(
                dict(
                    kind=kind,
                    orientation="S" if kind == "wall" else "horizontal",
                    area=20,
                    **assembly["values"],
                ),
                1,
                manual.DEFAULTS,
            )
            assert simple["values"]["u"] == round(element.u, 4)
    for k, options in c.items():
        if "." in k:
            assert k in contract.INDEX
        for item in options:
            for field, value in item["values"].items():
                if field in fields and isinstance(value, (int, float)):
                    assert fields[field]["min"] <= value <= fields[field]["max"]
    assert all(
        r["when"] == {"carrier": "gas"}
        for r in c["heating_generation_pct"]
        if r["source"].startswith("energie-")
    )
    assert not any("unit_sfp_ws_m3" in row["values"] for row in c["fan_sfp_each"])


@pytest.mark.skipif(
    not CASE.is_file(),
    reason="Vyžaduje místní podklady k ověření Třeboňské.",
)
def test_preset_manual_override_and_prepared_case():
    c = server.catalog()["presets"]["groups"]
    source = json.loads(CASE.read_text())
    groups, initial = manual.new_form(source["resolved"], source)
    draft = deepcopy(initial)
    index = next(i for i, e in enumerate(draft["elements"]) if e["kind"] == "window")
    w = draft["elements"][index]
    w.update(c["part_window"][0]["values"])
    w.update(c["blind_factor"][1]["values"])
    w["u"] = "0,81"
    draft["values"].update(c["physics"][0]["values"])
    draft["values"].update(c["lighting"][1]["values"])
    draft["values"].update(c["heating_distribution_pct"][1]["values"])
    from unittest.mock import patch

    with patch("studio.manual.records.source_hash", return_value="test"):
        snapshot, params = manual.compile_facades(SimpleNamespace(revision=1), groups, draft, initial)
    assert params["schedule"]["elements"][index]["u"] == 0.81
    assert params["schedule"]["heating_distribution_pct"] == 87
    assert params["assumptions"]["soil_lambda"] == 1.5
    assert params["assumptions"]["soil_capacity"] == 3000000
    assert params["assumptions"]["lighting_w_m2_lx"] == 0.04
    assert params["options"]["surface_inputs"][index]["blind_factor"] == 0.094
    case = manual.inspect_facades(snapshot, params)
    window = case["zone"].surfaces[index]
    assert window.solar_plane.startswith("blind_")
    assert window.window_solar_transmittance == pytest.approx(
        0.5
        * draft["values"]["glazed_fraction"]
        * draft["values"]["incidence_factor"]
        * draft["values"]["fixed_shading"]
    )
    assert initial["elements"] == source["schedule"]["elements"]


def test_client_catalogue_behaviour():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Klientská kontrola vyžaduje Node.js.")
    groups, draft = manual.new_form({})
    data = dict(
        presets=server.catalog()["presets"], groups=groups, values=draft["values"], questions=contract.INDEX
    )
    subprocess.run(
        [node, "--experimental-default-type=module", str(Path(__file__).with_name("catalogue.mjs"))],
        input=json.dumps(data),
        text=True,
        check=True,
    )
