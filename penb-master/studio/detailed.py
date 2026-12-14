"""Direct entry to the native PENB pipeline. No interview or agent is involved."""

from copy import deepcopy
from datetime import date
import math
from functools import lru_cache
import json

from .engine import penb, penb_pipeline, source_data
from . import mapping, records, manual, tzb
from backend import penb_assessment_models as am, penb_workflow as workflow, penb_legal_scope
from backend import penb_profiles, penb_climate, penb_active_systems
from backend.models import Room

GROUPS = workflow.GROUP_FIELDS
REQUEST = set(penb_pipeline.Request.model_fields) - {"configuration", "revision"}
BASIS = ("source_basis", "state_basis", "geometry_basis", "use_basis", "exemption_review_basis")


@lru_cache(maxsize=1)
def schema():
    request = penb_pipeline.Request.model_json_schema()
    room = Room.model_json_schema()
    defs = request["$defs"]
    for k, v in room.pop("$defs", {}).items():
        if k in defs and defs[k] != v:
            raise ValueError("Kolize datového typu " + k)
        defs[k] = v
    for key in ("source_ids", "origin"):
        room["properties"].pop(key)
    props = defs["Assessment"]["properties"]
    return dict(
        definitions=defs,
        review=dict(
            from_=penb_legal_scope.LAW_REVIEW_FROM.strftime("%d. %m. %Y"),
            through=penb_legal_scope.LAW_REVIEW_THROUGH.strftime("%d. %m. %Y"),
        ),
        room=room,
        groups={
            k: dict(type="object", properties={f: props[f] for f in fields}) for k, fields in GROUPS.items()
        },
        pipeline=dict(
            type="object", properties={k: v for k, v in request["properties"].items() if k in REQUEST}
        ),
        labels={row[0]: row[1] for row in penb.INPUTS},
        profiles={p["id"]: p["label"] for p in penb_profiles.catalogue()},
        zone=zone(),
        hot_water=am.HotWater().model_dump(mode="json", exclude_none=True),
    )


def zone():
    return am.ZoneUse(profile_id="Obyt1", residential=True).model_dump(mode="json", exclude_none=True)


def template(values):
    def number(key, fallback=None):
        try:
            v = float(str(values[key]).replace(",", "."))
            return v if math.isfinite(v) else fallback
        except (ValueError, KeyError):
            return fallback

    inputs = {k: {} for k in GROUPS}
    for group, keys in GROUPS.items():
        for key in keys:
            f = am.Assessment.model_fields[key]
            if not f.is_required() and f.default_factory is None and f.default is not None:
                inputs[group][key] = deepcopy(f.default)
    inputs["identity"].update(
        address=values.get("identity.address", ""),
        document_data=dict(
            municipality="",
            municipality_part="",
            street="",
            postal_code="",
            house_number="",
            cadastral_territory="",
            parcel_numbers=[""],
            predominant_use=values.get("zones.uses") or "Bydlení",
            construction_period=values.get("identity.period") or "",
            building_heritage_protected=values.get("identity.heritage") in ("building", "both"),
            territory_heritage_protected=values.get("identity.heritage") in ("area", "both"),
            building_description="",
            external_conditioned_volume_m3=number("geometry.volume"),
            zone_reference_areas_m2={},
            part_of_project_documentation=values.get("purpose.project") == "yes",
        ),
    )
    inputs["reference_area"]["energy_reference_area_m2"] = number("reference_area.area")
    inputs["zones"].update(zones={}, residential_units=int(number("zones.flats", 1)))
    inputs["opaque"].update(
        constructions={},
        reference_un20={},
        reference_values_basis="Výchozí volby specialisty, ověřit pro konkrétní záměr.",
    )
    inputs["openings"].update(constructions={}, reference_un20={}, opening_constructions={})
    for key, u, capacity, ref in [
        ("wall", 0.8, 180000, 0.3),
        ("floor", 0.5, 160000, 0.45),
        ("roof", 0.3, 35000, 0.24),
        ("internal", 1.3, 90000, 1.3),
        ("attic-ceiling", 0.5, 80000, 0.6),
        ("window", 1.1, 0, 1.5),
        ("door", 1.4, 20000, 1.7),
    ]:
        target = inputs["openings" if key in {"window", "door"} else "opaque"]
        target["constructions"][key] = dict(
            u_w_m2k=u, capacity_j_m2k=capacity, mass_class="D", absorptance=0.6
        )
        target["reference_un20"][key] = ref
    inputs["heating"]["heating"] = am.Generator().model_dump(mode="json", exclude_none=True)
    inputs["alternatives"].update(
        include_sensitivity=False, energy_prices_czk_kwh={}, alternative_assessments=[]
    )
    for group, field, key in [
        ("boundaries", "soil_conductivity_w_mk", "soil_lambda"),
        ("boundaries", "soil_volumetric_capacity_j_m3k", "soil_capacity"),
        ("cooling", "cooling_eer", "cooling_eer"),
        ("cooling", "cooling_distribution", "cooling_distribution"),
        ("cooling", "cooling_emission", "cooling_emission"),
    ]:
        if number(key) is not None:
            inputs[group][field] = number(key)
    # Transfer only values whose physical meaning is identical in both methods.
    # A facade total cannot define the dimensions or placement of an opening.
    source = values.get("carrier")
    if source in tzb.SOURCES:
        g = inputs["heating"]["heating"]
        g.update(
            kind=tzb.generator(source),
            carrier=tzb.fuel(source),
            performance=number("heating_cop")
            if source == "heat_pump"
            else number("heating_generation_pct", 90) / 100,
            distribution_efficiency=number("heating_distribution_pct", 90) / 100,
            emission_efficiency=number("heating_emission_pct", 88) / 100,
            auxiliary_active_w=number("heating_auxiliary_w", 30),
        )
        water = values.get("dhw_carrier", "same")
        if water == "same":
            water = source
        if water in tzb.SOURCES and number("dhw_generation_pct") is not None:
            generator = am.Generator().model_dump(mode="json", exclude_none=True)
            generator.update(kind=tzb.generator(water), carrier=tzb.fuel(water))
            physical = values.get("loss_mode") == "physical"
            generator.update(
                performance=number("dhw_cop")
                if water == "heat_pump"
                else number("dhw_generation_pct")
                / 100
                * (1 if physical else number("dhw_distribution_pct", 100) / 100),
                distribution_efficiency=1,
                emission_efficiency=1,
                auxiliary_active_w=number("dhw_auxiliary_w", 0),
            )
            hot = am.HotWater().model_dump(mode="json", exclude_none=True)
            hot.update(
                enabled=True,
                hot_c=number("hot_water_c", 55),
                cold_c=number("cold_water_c", 10),
                generator=generator,
            )
            for field in ("storage_l", "storage_loss_wh_l_day", "pipe_length_m", "pipe_loss_wh_m_day"):
                hot[field] = number(field, 0) if physical else 0
            hot["local_loss_zone_id"] = ""
            inputs["dhw"]["hot_water"] = hot
    if values.get("pv_mode") == "yes":
        try:
            inputs["renewables"]["pv"] = tzb.photovoltaic(
                {k: number(k, v) for k, v in values.items()}
            ).model_dump(mode="json", exclude_none=True)
        except (ValueError, TypeError, KeyError):
            # Incomplete summaries remain editable in their own draft.
            inputs["renewables"]["pv"] = {"capacity_kwp": number("installed_pv_kwp")}
    if number("fixed_shading") is not None and 0 <= number("fixed_shading") <= 0.75:
        inputs["shading"]["fixed_shading_factor"] = number("fixed_shading")
    legal = dict(
        method=penb_legal_scope.METHOD,
        purpose=values.get("purpose.reason") or "sale",
        assessment_date=values.get("purpose.date") or date.today().isoformat(),
        variant_id="actual1",
        building_state=values.get("purpose.state", "existing_actual"),
        boundary_kind="self_contained_part" if values.get("purpose.scope") == "part" else "whole_building",
        public_authority_use=values.get("purpose.public_authority") == "yes",
        intended_for_public_use=values.get("purpose.public_access") == "yes",
        exemptions=[],
    )
    if "purpose.decision_event" in values:
        legal["decision_event"] = values["purpose.decision_event"]
    if "purpose.decision_date" in values:
        legal["decision_date"] = values["purpose.decision_date"]
    change = {target: number(key) for key, target in mapping.CHANGE_OPERANDS.items() if key in values}
    if change:
        legal["change"] = dict(change, resulting_energy_reference_area_m2=number("reference_area.area"))
    if values.get("heating.kind") == "none":
        inputs["heating"]["heating"]["kind"] = "none"
    if values.get("dhw.kind") == "none":
        inputs["dhw"].pop("hot_water", None)
    return dict(
        inputs=inputs,
        rooms=[],
        pipeline=dict(legal_scope=legal),
        metadata=dict(
            north_deg=number("geometry.north", 0),
            dimension_basis="external",
            verification="",
            opening_inventory_verified=False,
            opening_inventory_method="",
            contacts=["outdoors", "ground"],
            humidity=values.get("humidity.present") == "yes",
            bridge_basis="Plošná přirážka k součiniteli prostupu tepla",
            boundary_basis="Vnější prostředí a zemina podle zadané geometrie",
            shading_basis="Pevný činitel stínění podle zadání",
            lighting_basis="Měrný příkon a využití podle profilu zóny",
        ),
    )


def initial_inputs(base):
    """Build the detailed draft without opening a project or a saved variant."""
    origin = base["saved"].get("draft", base["initial"])
    values = {} if base["native"] else {**base["extraction_resolved"], **origin["values"]}
    tree = template(values)
    zone_template = zone()
    if not base["native"]:
        zone_template.update(
            cooling_enabled=values.get("cooling_mode") == "yes",
            mechanical_ventilation=values.get("vent_mode", "natural") != "natural",
            fan_count=1 if values.get("vent_mode") == "exhaust" else 2,
        )
        for key, source in [
            ("infiltration_air_changes", "infiltration_ach"),
            ("fan_sfp_ws_m3", "vent_sfp"),
            ("heat_recovery_efficiency", "vent_recovery"),
            ("lighting_w_m2_lx", "lighting_w_m2_lx"),
        ]:
            try:
                v = float(str(values[source]).replace(",", "."))
                if math.isfinite(v):
                    zone_template[key] = v / 100 if source == "vent_recovery" else v
            except (KeyError, ValueError):
                continue
        for kind, native in [
            ("wall", "wall"),
            ("roof", "roof"),
            ("ground", "floor"),
            ("window", "window"),
            ("door", "door"),
        ]:
            target = tree["inputs"]["openings" if kind in {"window", "door"} else "opaque"]
            us = set()
            for item in origin.get("elements", []):
                if item.get("kind") == kind and item.get("u"):
                    try:
                        u = float(str(item["u"]).replace(",", "."))
                    except ValueError:
                        continue
                    if 0 < u <= 10:
                        us.add(u)
            if len(us) == 1:
                target["constructions"][native]["u_w_m2k"] = us.pop()
    if base["native"]:
        source = deepcopy(origin["tree"])
        raw = source["inputs"]
        if base["saved"].get("draft"):
            values = {**base["initial"]["values"], **origin["values"]}
            try:
                normalized = manual.normalize(base["groups"], dict(values=values))
                manual.add_native_systems(base, normalized, source, {"bindings_json": "[]"})
                values.update(normalized)
            except (TypeError, KeyError, ValueError):
                # Do not discard incomplete edits in the original variant.
                pass
            raw["identity"]["calculation"]["address"] = values["identity.address"]
            raw["reference_area"]["calculation"]["energy_reference_area_m2"] = values["reference_area.area"]
            raw["geometry"]["north_deg"] = values["geometry.north"]
            raw["identity"]["calculation"]["document_data"]["external_conditioned_volume_m3"] = values[
                "geometry.volume"
            ]
            source["pipeline"]["legal_scope"].update(
                assessment_date=values["purpose.date"],
                purpose=values["purpose.reason"],
                building_state=values["purpose.state"],
            )
        tree["rooms"] = source["rooms"]
        tree["inputs"] = {k: deepcopy(raw[k].get("calculation", {})) for k in GROUPS}
        tree["pipeline"] = {k: v for k, v in source["pipeline"].items() if k in REQUEST and v is not None}
        for key in tree["metadata"]:
            if key in raw["geometry"]:
                tree["metadata"][key] = raw["geometry"][key]
        tree["metadata"].update(
            contacts=raw["boundaries"].get("contacts", []), humidity=raw["humidity"].get("installed", False)
        )
    if tree["inputs"]["dhw"].get("hot_water", None):
        tree["inputs"]["dhw"]["hot_water"].setdefault("local_loss_zone_id", "")
    return dict(values={}, tree=tree), zone_template


def context(doc, base):
    initial, zone_template = initial_inputs(base)
    path = records.directory(doc.id) / ("manual-detail-" + base["source"] + ".json")
    saved = records.read(path, {})
    token = penb.digest([base["token"], "detailed", saved.get("version")])
    return dict(
        base,
        groups=[],
        initial=initial,
        detailed=True,
        native=True,
        path=path,
        saved=saved,
        token=token,
        imported=base["imported"],
        from_native=base["native"],
        zone_template=zone_template,
        has_own=base["has_own"] or (records.directory(doc.id) / "manual-detail-own.json").exists(),
    )


def prepare(doc, draft, inspect=False):
    data = deepcopy(draft["tree"])
    inputs = data["inputs"]
    pipeline = data["pipeline"]
    meta = data["metadata"]
    if set(inputs) != set(GROUPS) or set(pipeline) - REQUEST:
        raise ValueError("Neznámé skupiny výpočtu nebo parametry požadavku.")
    for key, fields in GROUPS.items():
        extra = set(inputs[key]) - set(fields)
        if extra:
            raise ValueError(f"{key} – neznámé vstupy {', '.join(sorted(extra))}")
    if not data["rooms"]:
        raise ValueError("V geometrii přidejte alespoň jednu zónu a zadejte její rozměry.")
    if not meta["opening_inventory_verified"]:
        raise ValueError("V geometrii potvrďte kontrolu všech oken a dveří.")
    t = doc.model_copy(deep=True)
    asset = mapping.answer_asset(t, dict(answers=data))
    aid = asset["id"]
    t.evidence = [asset]
    t.source_data = t.penb = t.approved_revision = t.thermal_zones = None
    t.rooms = [Room.model_validate(dict(r, origin="manual", source_ids=[aid])) for r in data["rooms"]]
    t.settings.north = meta["north_deg"]
    zones = inputs["zones"]["zones"]
    ids = [r.id for r in t.rooms]
    hot_water = inputs["dhw"].get("hot_water")
    if hot_water and hot_water.get("enabled") and not hot_water.get("local_loss_zone_id"):
        raise ValueError("V oddílu Teplá voda určete zónu pro ztráty teplé vody.")
    if len(set(ids)) != len(ids) or set(ids) != set(zones):
        raise ValueError("Každá zóna potřebuje jedinečné ID, geometrii a profil užívání.")
    assignments = [
        dict(
            zone_id=r.id,
            profile_id=zones[r.id]["profile_id"],
            residential=zones[r.id]["residential"],
            conditioned=r.thermal_role == "conditioned",
        )
        for r in t.rooms
    ]
    profiles = sorted({a["profile_id"] for a in assignments})
    area = inputs["reference_area"]["energy_reference_area_m2"]
    legal = pipeline["legal_scope"]
    legal.update(building_id=doc.id, energy_reference_area_m2=area)

    def basis(key):
        return dict(
            title="Ruční zadání specialisty", edition="PENB master", sha256=asset["sha256"], locator=key
        )

    for k in BASIS:
        if not legal.get(k):
            legal[k] = basis("legal_scope." + k)
    identity = inputs["identity"]
    if not identity["document_data"].get("source_basis"):
        identity["document_data"]["source_basis"] = basis("identity.document_data")
    raw = {k: dict(calculation=v) for k, v in inputs.items()}
    raw["identity"].update(
        address=identity["address"], building_identifier=t.id, scope=legal["boundary_kind"]
    )
    state = "proposed" if legal["building_state"] == "proposed" else "existing"
    category = {
        "sale": "sale_rent",
        "rent": "sale_rent",
        "new_building": "new_building",
        "major_change": "renovation",
        "other_change": "renovation",
        "extension": "renovation",
        "public_authority": "mandatory",
    }.get(legal["purpose"], "other")
    raw["purpose"].update(purpose=category, assessed_state=state, pipeline_request=pipeline)
    raw["reference_area"].update(value_m2=area, method="Vnější rozměry ověřené specialistou.")
    raw["geometry"].update(
        {
            k: meta[k]
            for k in (
                "north_deg",
                "dimension_basis",
                "verification",
                "opening_inventory_verified",
                "opening_inventory_method",
            )
        }
    )
    raw["zones"].update(assignments=assignments)
    raw["profiles"].update(
        standard="MPO ENB2023", edition="2022", profile_ids=profiles, assignments=assignments
    )
    climate = penb_climate.catalogue()
    if climate["status"] != "verified":
        raise ValueError("Klimadata MPO nejsou ověřena.")
    raw["climate"].update(
        dataset_id=climate["dataset_id"],
        sha256=climate["sha256"],
        edition="MPO ENB2023",
        normative_basis=climate["source_url"],
    )
    # Resolve U from assemblies and glazing with the same validators the solver uses.
    for category in ("opaque", "openings"):
        for material in inputs[category].get("constructions", {}).values():
            if (
                material.get("assembly")
                or material.get("glazing_u_input")
                or material.get("glazing_optics")
            ):
                derived = am.Construction.model_validate(material)
                material["u_w_m2k"] = derived.u_w_m2k
                if derived.effective_solar_transmittance is not None:
                    material["effective_solar_transmittance"] = derived.effective_solar_transmittance
    raw["opaque"]["constructions"] = [
        dict(
            id=k,
            kind=v.get("kind") or k,
            zone_ids=ids,
            method="Ruční zadání konstrukce",
            u_w_m2k=v.get("u_w_m2k"),
        )
        for k, v in inputs["opaque"]["constructions"].items()
        if k in {"wall", "floor", "roof", "internal", "ceiling"}
    ]
    op = inputs["openings"]
    groups = {}
    for room in t.rooms:
        for opening in room.openings:
            key = op.get("opening_constructions", {}).get(opening.id, opening.kind)
            if key not in op["constructions"]:
                raise ValueError("Chybí konstrukce výplně " + key)
            item = op["constructions"][key]
            row = groups.setdefault(
                key,
                dict(
                    id=key,
                    kind=opening.kind,
                    u_w_m2k=item.get("u_w_m2k"),
                    g_value=item.get("effective_solar_transmittance")
                    or op.get("whole_window_transmittance"),
                    method="Ruční zadání výplně",
                    opening_ids=[],
                ),
            )
            row["opening_ids"].append(opening.id)
    raw["openings"].update(types=list(groups.values()))
    raw["boundaries"].update(
        contacts=meta["contacts"],
        assumptions=meta["boundary_basis"],
        method="Vazby podle geometrie a okrajových podmínek",
    )
    raw["bridges"].update(
        method="Zadání tepelných vazeb",
        justification=meta["bridge_basis"],
        parameters=dict(delta_u=inputs["bridges"].get("thermal_bridge_delta_u")),
    )
    raw["shading"].update(
        method="Parametry stínění výplní", sources=["Ruční zadání"], assumptions=meta["shading_basis"]
    )
    raw["lighting"].update(method="Parametry osvětlení jednotlivých zón", details=meta["lighting_basis"])
    raw["alternatives"].update(
        alternatives=[], measures=[], technical_economic_environmental_assessment="Zadání specialisty"
    )
    raw["ventilation"].update(
        mode="mechanical" if any(z["mechanical_ventilation"] for z in zones.values()) else "natural",
        details="Profily podle zón",
    )
    raw["heating"].update(installed=any(z["heating_enabled"] for z in zones.values()))
    raw["cooling"].update(installed=any(z["cooling_enabled"] for z in zones.values()))
    raw["humidity"].update(installed=meta["humidity"])
    raw["dhw"].update(
        installed=bool(
            (inputs["dhw"].get("hot_water") or {}).get("enabled")
            or any(v for k, v in inputs["dhw"].items() if k != "hot_water")
        )
    )
    pv = inputs["renewables"].get("pv") or {}
    power = bool(
        any(pv.get(key) for key in ("capacity_kwp", "battery_kwh", "immersion_kw", "array_planes"))
        or inputs["renewables"].get("renewable_hub")
    )
    raw["renewables"].update(
        installed=power or bool(pipeline.get("solar_thermal")), produces_electricity=power
    )
    if pipeline.get("solar_thermal"):
        raw["renewables"]["solar_thermal"] = pipeline["solar_thermal"]
    for k, v in (pipeline.get("active_systems") or {}).items():
        if k in penb_active_systems.OWNERS and v:
            raw[penb_active_systems.OWNERS[k]].setdefault("pipeline_systems", {})[k] = v
    return bind(t, raw, asset, state, pipeline, data, inspect)


def bind(t, raw, asset, state, pipeline, data, inspect):
    ref = dict(asset_id=asset["id"], page=1)
    rows = []
    for group, value in raw.items():
        norm = group in ("climate", "profiles")
        rows.append(
            dict(
                key=group,
                status="not_applicable"
                if group == "openings" and not value["types"]
                else "normative"
                if norm
                else "derived",
                basis="norm" if norm else "calculation",
                value=value,
                source_refs=[ref],
                source_note="Normová data MPO ENB2023."
                if norm
                else "Přímé ruční zadání specialisty do výpočtového modelu.",
                uncertainty="Přesnost odpovídá údajům zadaným specialistou.",
                next_action="Kontrola výstupu specialistou.",
                availability="available",
            )
        )
    config = penb.Configuration(revision=t.revision, inputs=rows, engine="custom")
    t = penb.save_inputs(t, config)
    facts = []
    for i, row in enumerate(t.penb["inputs"]):
        k = row["key"]
        target = next(key for key in row["value"] if key != "calculation")
        facts.append(
            dict(
                id="manual-" + k,
                property="manual." + k,
                subject=penb.INDEX[k][1],
                value=row["value"][target],
                unit="hodnota",
                state=state,
                scope="whole_building",
                targets=[f"/penb/inputs/{i}/value/{target}"],
                status="documented",
                source_refs=[dict(ref, method="text", locator=k)],
                note="Parametry odvozené z uloženého ručního zadání.",
            )
        )
    count = len(json.dumps(data, ensure_ascii=False, indent=2)) + 1
    page = dict(
        ref,
        status="extracted",
        method="text",
        note="Samostatné zadání specialisty.",
        fact_ids=[f["id"] for f in facts],
        text_ranges=[(0, count)] if count > 12000 else [],
    )
    ledger = source_data.Record(
        revision=t.revision,
        facts=facts,
        pages=[page],
        model_context=dict(
            state=state,
            note="Stav odpovídá rozsahu posouzení v ručním zadání.",
            source_refs=[dict(ref, method="text", locator="legal_scope.building_state")],
        ),
    )
    t = source_data.record(t, ledger)
    t = penb.save_inputs(t, config)
    source_data.require_ready(t)
    return manual.prepare_native(t, pipeline, inspect=inspect)
