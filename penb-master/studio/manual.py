"""Specialist input. Drafts are separate from AI evidence and never require a model call."""

from datetime import date
import hashlib
import json
import math
from copy import deepcopy

from . import comparison as cp, contract, facades, manual_evidence, mapping, records, parts, tzb
from .engine import penb, penb_pipeline, store

KIND = "studio-manual"

CARRIERS = tzb.SOURCES
FIXED = {
    "purpose.state": "existing_actual",
    "purpose.scope": "whole_building",
    "dhw.kind": "central",
    "humidity.present": "no",
    "renewables.other": "no",
}
TECH = dict(
    design_outdoor_c=-15,
    fan_sfp_each=600,
    pv_tilt_deg=30,
    pv_azimuth_deg=180,
    pv_performance_ratio=0.82,
    pv_kwp=0,
    recovery=0,
)
DEFAULTS = {
    **cp.ASSUMPTIONS,
    **TECH,
    **tzb.DEFAULTS,
    "purpose.reason": "voluntary",
    "purpose.project": "no",
    "zones.uses": "Bytový dům",
    "illuminance_basis": "lit_area_target",
    "loss_mode": "efficiency",
    "bridge_mode": "total",
    "dhw_carrier": "same",
    "dhw_auxiliary_w": 0.0,
    "pipe_loss_operation": "continuous",
    **{k: spec[0] for k, spec in parts.ZONE.items()},
}
LOSS_KEYS = (
    "storage_l",
    "storage_loss_wh_l_day",
    "pipe_length_m",
    "pipe_loss_wh_m_day",
)
SUPPLEMENT = (
    "net_floor_area_m2",
    "air_volume_m3",
    "illuminance_basis",
    "daylight_percent",
)
# Free text copied from an interview can contain efficiencies, fuel names and
# proposal sizes. Never print it as current when its parameters have changed.
DESCRIPTIONS = {
    "heating.equipment": (
        "carrier",
        "heating_generation_pct",
        "source_mode",
        "heating_cop",
        "backup_carrier",
        "backup_cop",
        "backup_pct",
        "primary_kw",
        "backup_kw",
        "heating_distribution_pct",
        "heating_emission_pct",
        "heating_auxiliary_w",
    ),
    "heating.network": ("carrier",),
    "dhw.details": (
        "carrier",
        "water_m3_year",
        "dhw_carrier",
        "pipe_loss_operation",
        "dhw_auxiliary_w",
        "hot_water_c",
        "cold_water_c",
        "dhw_generation_pct",
        "dhw_cop",
        "loss_mode",
        "dhw_distribution_pct",
        *LOSS_KEYS,
    ),
    "alternatives.options": (
        "carrier",
        "pv_kwp",
        "recovery",
        "vent_mode",
        "pv_mode",
        "cooling_mode",
        "source_mode",
    ),
    "alternatives.measures": (
        *TECH,
        "vent_mode",
        "pv_mode",
        "cooling_mode",
        "source_mode",
        "carrier",
        "installed_pv_kwp",
    ),
}


def field(
    key,
    label,
    unit="",
    *,
    kind="number",
    low=0,
    high=1e8,
    optional=False,
    choices=None,
    when=None,
):
    if key in contract.INDEX:
        f = contract.INDEX[key]
        kind, choices = f["kind"], choices or f["choices"]
        unit, low, high = f["unit"] or unit, f["min"], f["max"]
    return dict(
        key=key,
        label=label,
        unit=unit,
        kind="choice" if choices else kind,
        choices=choices,
        min=low,
        max=high,
        optional=optional,
        when=when,
    )


def ratio(key, label, **kw):
    return field(key, label, high=1, **kw)


def pct(key, label, **kw):
    return field(key, label, "%", low=0.001, high=100, **kw)


def section(key, title, *items, hint=""):
    return dict(key=key, title=title, fields=list(items), hint=hint)


def sections():
    losses = ["loss_mode", "physical"]
    return [
        section(
            "identity",
            "Budova",
            field("identity.address", "Adresa budovy"),
            field("identity.parcel", "Katastrální území a parcely"),
            field("identity.period", "Rok výstavby a rekonstrukce"),
            field("identity.heritage", "Památková ochrana"),
            field(
                "purpose.reason",
                "Účel průkazu",
                choices={k: contract.PURPOSE[k] for k in ("voluntary", "sale", "rent")},
            ),
            field("purpose.date", "Datum posouzení"),
            field("purpose.project", "Součást projektové dokumentace"),
            field("purpose.designers", "Projektanti", when=["purpose.project", "yes"]),
            hint="Dokončený obytný dům jako celek · jedna zóna Obyt1. Stávající zařízení zadejte v oddílech TZB, plánované změny v Opatřeních.",
        ),
        section(
            "zone",
            "Zóna a geometrie",
            field("zones.uses", "Typ a využití budovy"),
            field("zones.flats", "Počet bytů"),
            field("reference_area.area", "Energeticky vztažná plocha"),
            field("geometry.volume", "Vnější vytápěný objem"),
            field(
                "net_floor_area_m2",
                "Čistá podlahová plocha",
                "m²",
                optional=True,
                low=0.01,
            ),
            field("clear_height_m", "Světlá výška", "m", low=0.01, high=20),
            field(
                "air_volume_m3", "Vnitřní objem vzduchu", "m³", optional=True, low=0.01
            ),
            field("infiltration_ach", "Infiltrace za provozu", "h⁻¹", high=10),
            field("perimeter_m", "Exponovaný obvod desky", "m", low=0.001),
            field(
                "design_outdoor_c", "Návrhová venkovní teplota", "°C", low=-60, high=19
            ),
            hint="Pokud čistou plochu nezadáte, použije se osvětlená plocha. Objem vzduchu se standardně určí z plochy a světlé výšky.",
        ),
        section(
            "envelope",
            "Obálka budovy",
            field(
                "envelope_area", "Doložená plocha obálky", "m²", optional=True, low=0.01
            ),
            hint="Stěny zadávejte bez otvorů. Spojujte jen prvky se stejnými vlastnostmi, orientací a stíněním. Bez doložené plochy se použije součet řádků.",
        ),
        *[
            dict(
                section("part_" + kind, title), part=kind, properties=parts.fields(kind)
            )
            for kind, title in parts.TITLES.items()
        ],
        section(
            "bridges",
            "Tepelné vazby",
            field(
                "bridge_mode",
                "Metoda",
                choices={
                    "total": "Souhrnná přirážka",
                    "items": "Jednotlivé lineární a bodové vazby",
                },
            ),
            ratio(
                "bridge_delta_u",
                "Přirážka na tepelné vazby",
                unit="W/(m²·K)",
                when=["bridge_mode", "total"],
            ),
        ),
        section(
            "windows",
            "Výchozí zasklení",
            ratio("glazing_g", "Solární propustnost skla g"),
            ratio("glazed_fraction", "Podíl skla v otvoru"),
            ratio("incidence_factor", "Výchozí optická korekce skla"),
            ratio("fixed_shading", "Faktor pevného stínění"),
            ratio("albedo", "Odrazivost terénu"),
            hint="Platí pro okna bez vlastní hodnoty. Optická korekce je faktor 0 až 1, nikoli úhel ve stupních. Směr slunce se počítá pro každou hodinu.",
        ),
        section(
            "heating",
            "Vytápění",
            field("carrier", "Zdroj vytápění", choices=CARRIERS),
            pct(
                "heating_generation_pct",
                "Účinnost výroby",
                when=["carrier", "!heat_pump"],
            ),
            field(
                "heating_cop",
                "Topný faktor COP",
                low=1,
                high=15,
                when=["carrier", "heat_pump"],
            ),
            *tzb.source_fields(field, pct),
            pct("heating_distribution_pct", "Účinnost rozvodů"),
            pct("heating_emission_pct", "Účinnost sdílení"),
            field("heating_auxiliary_w", "Příkon oběhového čerpadla", "W", high=1e5),
            field("heating.equipment", "Popis zdroje a soustavy", optional=True),
            field(
                "heating.network",
                "Doplňující údaje o soustavě tepla",
                optional=True,
                when=["carrier", "district_*"],
            ),
        ),
        section(
            "dhw",
            "Teplá voda",
            field(
                "dhw_carrier",
                "Zdroj teplé vody",
                choices={"same": "Stejný typ jako první zdroj vytápění", **CARRIERS},
            ),
            field(
                "dhw_auxiliary_w", "Příkon pomocných zařízení při ohřevu", "W", high=1e5
            ),
            field(
                "pipe_loss_operation",
                "Provoz rozvodu",
                choices={
                    "continuous": "Nepřetržitý",
                    "draw_hours": "Pouze v hodinách odběru",
                },
                when=losses,
            ),
            field("water_m3_year", "Roční potřeba teplé vody", "m³/rok", low=0.001),
            pct(
                "dhw_generation_pct",
                "Účinnost přípravy",
                when=["dhw_carrier", "!heat_pump"],
            ),
            field(
                "dhw_cop",
                "COP pro ohřev vody",
                low=1,
                high=15,
                when=["dhw_carrier", "heat_pump"],
            ),
            field("hot_water_c", "Teplá voda", "°C", low=10, high=90),
            field("cold_water_c", "Studená voda", "°C", high=30),
            field(
                "loss_mode",
                "Ztráty teplé vody",
                choices={
                    "efficiency": "Souhrnná účinnost",
                    "physical": "Zásobník a potrubí",
                },
            ),
            pct(
                "dhw_distribution_pct",
                "Účinnost distribuce",
                when=["loss_mode", "efficiency"],
            ),
            field("storage_l", "Objem zásobníku", "l", optional=True, high=100000),
            field("pipe_length_m", "Délka potrubí", "m", optional=True, high=10000),
            field(
                "storage_loss_wh_l_day",
                "Měrná ztráta zásobníku",
                "Wh/(l·den)",
                optional=True,
                when=losses,
                high=50,
            ),
            field(
                "pipe_loss_wh_m_day",
                "Měrná ztráta potrubí",
                "Wh/(m·den)",
                optional=True,
                when=losses,
                high=2000,
            ),
            field("dhw.details", "Popis přípravy vody", optional=True),
            hint="Při zadání ztrát vyplňte oba rozměry a měrnou ztrátu každého přítomného prvku. Chybějící prvek má rozměr 0. Při souhrnné účinnosti se rozměry použijí jen pro referenci.",
        ),
        *tzb.sections(section, field, ratio),
        section(
            "lighting",
            "Osvětlení",
            field("lit_area", "Osvětlená plocha", "m²", low=0.01),
            field("illuminance_lx", "Osvětlenost", "lx", low=0.01, high=2000),
            field(
                "illuminance_basis",
                "Vztažení osvětlenosti",
                choices={
                    "lit_area_target": "Osvětlené místo",
                    "zone_average": "Průměr celé zóny",
                },
            ),
            field("lighting_w_m2_lx", "Měrný příkon", "W/(m²·lx)", low=0.00001),
            field("light_type_factor", "Činitel typu osvětlení", low=0.001, high=10),
            ratio("light_control_factor", "Řízení osvětlení", low=0.001),
            ratio("light_maintenance_factor", "Údržba osvětlení", low=0.001),
            ratio("light_daylight_factor", "Závislost na denním světle", low=0.001),
            field(
                "daylight_percent",
                "Činitel denní osvětlenosti D",
                "%",
                high=100,
                optional=True,
            ),
            ratio(
                "windowed_floor_fraction",
                "Podíl plochy místností s okny",
                optional=True,
            ),
            ratio("lighting_gain_fraction", "Podíl tepla z osvětlení"),
            hint="Činitel D má přednost před podílem místností s okny.",
        ),
        section(
            "physics",
            "Materiály a zemina",
            field("wall_thickness_m", "Tloušťka stěny u desky", "m", low=0.001),
            field("soil_lambda", "Vodivost zeminy", "W/(m·K)", low=0.001),
            field("soil_capacity", "Objemová kapacita zeminy", "J/(m³·K)", low=1),
            *[
                field(key + "_capacity_j_m2k", title, "J/(m²·K)", low=1)
                for key, title in (
                    ("wall", "Tepelná kapacita stěny"),
                    ("roof", "Tepelná kapacita střechy"),
                    ("floor", "Tepelná kapacita podlahy"),
                    ("air_furniture", "Vzduch a vybavení"),
                )
            ],
            ratio("wall_solar_absorptance", "Pohltivost stěny"),
            ratio("roof_solar_absorptance", "Pohltivost střechy"),
        ),
        section(
            "balance",
            "Tepelná bilance",
            *[
                field(key, label, unit, low=low, high=high)
                for key, (_, label, unit, low, high) in parts.ZONE.items()
            ],
            hint="Parametry hodinové bilance. Vnitřní sálavý přestup musí mít v celé zóně stejnou hodnotu.",
        ),
        section(
            "measures",
            "Opatření",
            field("pv_kwp", "Navržený výkon FVE", "kWp"),
            field("pv_tilt_deg", "Sklon panelů", "°", high=90),
            field("pv_azimuth_deg", "Azimut od severu", "°", high=360),
            ratio("pv_performance_ratio", "Výkonnostní poměr FVE", low=0.001),
            ratio("recovery", "Účinnost navržené rekuperace"),
            field("fan_sfp_each", "Měrný příkon ventilátoru", "W·s/m³"),
            field("alternatives.options", "Posouzení alternativ", optional=True),
            field("alternatives.measures", "Doporučená opatření", optional=True),
            hint="Pouze návrh. Nenulový výkon FVE nebo účinnost rekuperace nahradí příslušnou soustavu ve variantě. Navržená FVE je bez baterie. Nula zachová stávající stav.",
        ),
    ]


def new_form(resolved, params=None, *, extraction=None):
    groups = sections()
    keys = {f["key"] for group in groups for f in group["fields"]}
    values = {
        **DEFAULTS,
        "purpose.date": date.today().isoformat(),
        **{k: v for k, v in resolved.items() if k in keys},
    }
    elements = [
        dict(kind=k, orientation=o, area="", u="")
        for k, o in (
            ("wall", "N"),
            ("window", "N"),
            ("roof", "horizontal"),
            ("ground", "horizontal"),
        )
    ]
    if params:
        schedule, opts = params["schedule"], params.get("options", {})
        elements = schedule["elements"]
        values.update({k: v for k, v in schedule.items() if k in keys})
        values.update(params["assumptions"])
        values["perimeter_m"] = params["perimeter_m"]
        values["illuminance_basis"] = cp.legacy_illuminance_basis(resolved)
        values.update({k: v for k, v in opts.items() if k in keys})
        values.update(
            {
                k: v
                for k, v in params.get("explicit_supplement", {}).items()
                if k in LOSS_KEYS
            }
        )
        if opts.get("actual_dhw_losses"):
            values.update(opts["actual_dhw_losses"], loss_mode="physical")
    elif resolved.get("heating.kind") in ("gas", "electric"):
        values["carrier"] = {"gas": "gas", "electric": "electricity"}[
            resolved["heating.kind"]
        ]
    seeded = {}
    partial_fields = set()
    if extraction is not None:
        seed, surfaces = manual_evidence.seed(extraction, resolved)
        seeded = {
            f["key"]: seed[f["key"]]
            for group in groups for f in group["fields"]
            if f["key"] in seed
            and (f["choices"] is not None or f["min"] <= seed[f["key"]] <= f["max"])
        }
        if "identity.address" not in resolved:
            address = manual_evidence.partial_address(extraction["facts"])
            if address:
                seeded["identity.address"] = address
                partial_fields.add("identity.address")
        values.update(seeded)
        values["illuminance_basis"] = cp.legacy_illuminance_basis(resolved)
        if cp.water_losses(seeded):
            values["loss_mode"] = "physical"
        if values.get("purpose.reason") not in {"sale", "rent", "voluntary"}:
            values.pop("purpose.reason")
        # A partial schedule can be edited directly, with absent operands left empty.
        if sum(map(len, surfaces.values())) + len(elements) - len(surfaces) <= 65:
            elements = [
                dict(row, orientation=row["orientation"] or
                     ("horizontal" if row["kind"] in {"roof", "ground"} else ""))
                for el in elements + [dict(kind="door")]
                for row in surfaces.get(el["kind"], [el] if el["kind"] != "door" else [])
            ]
    from . import branches
    values.update(branches.manual_values(resolved))
    notes = [
        field(k, contract.INDEX[k]["label"], optional=True)
        for k in resolved
        if k in contract.INDEX
        and k
        not in keys
        | FIXED.keys() | branches.TARGETS.keys()
        | {"heating.kind", "cooling.present", "ventilation.kind", "renewables.pv"}
    ]
    if notes:
        groups.append(
            section(
                "notes",
                "Zdrojové údaje",
                *notes,
                hint="Textové poznámky z dokumentace. Výpočet používá číselné hodnoty v jednotlivých oddílech.",
            )
        )
        values.update({f["key"]: resolved[f["key"]] for f in notes})
    # Distinguish technical defaults from quantities actually found in the records.
    assumed = (
        {k for k in tzb.DEFAULTS if not k.endswith("_mode")}
        | set(cp.ASSUMPTIONS)
        | set(parts.ZONE)
        | (set(TECH) - {"pv_kwp", "recovery"})
    )
    if params:
        assumed.difference_update(params.get("explicit_supplement", {}))
        if "clear_height_m" in params.get("options", {}).get("room_takeoff", {}):
            assumed.discard("clear_height_m")
        if values.get("recovery"):
            assumed.add("recovery")
    assumed.difference_update(seeded)
    for group in groups:
        for item in group["fields"]:
            item["assumed"] = item["key"] in assumed
            if extraction is not None:
                item["from_source"] = item["key"] in (seeded.keys() | resolved.keys())
                item["from_partial_source"] = item["key"] in partial_fields
    return groups, dict(values=values, elements=elements, bridges=[], lights=[])


def number(raw, label):
    try:
        n = float(str(raw).replace(" ", "").replace(",", "."))
        if math.isfinite(n):
            return n
    except ValueError:
        pass
    raise ValueError(f"{label} – zadejte číslo.")


def normalize(groups, draft):
    raw = draft["values"]
    values = {}
    for g in groups:
        for f in g["fields"]:
            k = f["key"]
            if not tzb.visible(f["when"], raw):
                continue
            value = raw.get(k)
            label = g["title"] + " · " + f["label"]
            if value is None or str(value).strip() == "":
                if f["optional"]:
                    continue
                raise ValueError(f"{label} – doplňte hodnotu.")
            if f["choices"] and value not in f["choices"]:
                raise ValueError(f"{label} – vyberte hodnotu z nabídky.")
            if k in contract.INDEX:
                values[k] = contract.normalize(contract.INDEX[k], value)
            elif f["choices"]:
                values[k] = value
            else:
                n = number(value, label)
                if not f["min"] <= n <= f["max"]:
                    raise ValueError(
                        f"{label} – povolený rozsah {f['min']} až {f['max']}."
                    )
                values[k] = n
    return values


def compile_facades(doc, groups, draft, initial=None):
    # New optional controls retain legacy behavior when opening older drafts.
    values = {
        k: DEFAULTS[k]
        for k in (
            *tzb.DEFAULTS,
            *parts.ZONE,
            "bridge_mode",
            "dhw_carrier",
            "dhw_auxiliary_w",
            "pipe_loss_operation",
        )
    }
    values.update(draft["values"])
    data = normalize(groups, dict(draft, values=values))
    rows, properties = [], []
    counters = {}
    for el in draft["elements"]:
        kind = el.get("kind")
        counters[kind] = counters.get(kind, 0) + 1
        row, detail = parts.compile_surface(el, counters[kind], data)
        rows.append(row)
        properties.append(detail)
    if not 3 <= len(rows) <= 65:
        raise ValueError("Obálka budovy – zadejte 3 až 65 konstrukcí.")
    if (
        not any(row.kind == "wall" for row in rows)
        or not any(row.kind == "roof" for row in rows)
        or sum(row.kind == "ground" for row in rows) != 1
    ):
        raise ValueError(
            "Obálka budovy – zadejte alespoň jednu stěnu, střechu a právě jednu desku na zemině."
        )
    data.setdefault("envelope_area", math.fsum(e.area for e in rows))
    bridges = []
    if data["bridge_mode"] == "items":
        bridges, data["bridge_delta_u"] = parts.compile_bridges(
            draft.get("bridges", []), data["envelope_area"]
        )
    lights = parts.lighting(draft.get("lights", []))
    carrier = data["carrier"]
    heat = tzb.heating_kind(carrier)
    resolved = {
        **FIXED,
        **{k: v for k, v in data.items() if k in contract.INDEX},
        "heating.kind": heat,
    }
    resolved.update(
        {
            "cooling.present": data["cooling_mode"],
            "ventilation.kind": data["vent_mode"],
            "renewables.pv": data["pv_mode"],
        }
    )
    if data["pv_mode"] == "yes":
        resolved["renewables.pv_kwp"] = data["installed_pv_kwp"]
    if not facades.supported(resolved, manual=True):
        raise ValueError(
            "Zadejte alespoň jeden byt a datum posouzení od 1. 9. 2024 do dnešního dne."
        )
    if initial:
        original = initial["values"]
        for key, dependencies in DESCRIPTIONS.items():
            if (
                resolved.get(key)
                and resolved[key] == str(original.get(key, "")).strip()
                and any(
                    values.get(dep) != original.get(dep)
                    and data.get(dep) != original.get(dep)
                    for dep in dependencies
                )
            ):
                resolved.pop(key)
    for key in (
        "heating.equipment",
        "dhw.details",
        "alternatives.options",
        "alternatives.measures",
    ):
        resolved.setdefault(
            key,
            CARRIERS[carrier]
            if key == "heating.equipment"
            else "Centrální příprava teplé vody."
            if key == "dhw.details"
            else "",
        )
    if data["hot_water_c"] <= data["cold_water_c"]:
        raise ValueError("Teplá voda musí mít vyšší teplotu než studená voda.")
    supplied = {k: data[k] for k in (*SUPPLEMENT, *LOSS_KEYS) if k in data}
    physical = data["loss_mode"] == "physical"
    if physical and not cp.water_losses(supplied):
        raise ValueError(
            "Teplá voda – doplňte rozměry a měrné ztráty zásobníku a potrubí."
        )
    schedule = cp.ManualSchedule(
        **{
            k: data[k]
            for k in cp.Schedule.model_fields
            if k in data and k not in ("carrier", "dhw_distribution_pct")
        },
        carrier=tzb.fuel(carrier),
        dhw_distribution_pct=None if physical else data["dhw_distribution_pct"],
        elements=rows,
        issues=[],
    )
    a = {key: data[key] for key in cp.ASSUMPTIONS}
    opts = facades.calculation_options(schedule, a, supplied)
    if not physical:
        opts.pop("actual_dhw_losses", None)
    opts.update({k: data[k] for k in (*TECH, *parts.ZONE, "dhw_auxiliary_w")})
    opts.update(
        surface_inputs=properties,
        lighting_parts=lights,
        bridges=bridges,
        **tzb.options(groups, data),
        pipe_loss_operation=data.get("pipe_loss_operation", "continuous"),
    )
    if "windowed_floor_fraction" in data and "daylight_percent" not in data:
        opts["windowed_floor_fraction"] = data["windowed_floor_fraction"]
    cp.validate(
        resolved,
        schedule,
        heat_sources=cp.SIMPLE_HEAT,
        actual_dhw_losses=opts.get("actual_dhw_losses"),
        manual=True,
    )
    snap = dict(resolved=resolved, source_sha=records.source_hash(doc), manual=draft)
    params = dict(
        method=facades.METHOD,
        revision=doc.revision,
        snapshot_sha256=penb.digest(snap),
        schedule=schedule.model_dump(),
        perimeter_m=data["perimeter_m"],
        assumptions=a,
        options=opts,
        explicit_supplement=supplied,
        input_mode="manual",
        specialist_input=draft,
    )
    return snap, params


def native_form(doc, snap, prepared):
    values = snap["resolved"]
    groups = []
    for key, title in contract.LABELS.items():
        fields = [
            field(k, contract.INDEX[k]["label"])
            for k in values
            if contract.INDEX[k]["group"] == key
        ]
        if fields:
            groups.append(section(key, title, *fields))
    # Removing derived fields in the editor must never mutate the stored calculation model.
    inputs = {k: deepcopy(v["value"]) for k, v in penb.input_map(doc).items()}
    # These are regenerated by compile_mapping from the primary typed fields or catalogue.
    inputs["purpose"].pop("pipeline_request", None)
    for k in ("profile_ids", "assignments", "standard", "edition"):
        inputs["profiles"].pop(k, None)
    for k in ("dataset_id", "sha256", "edition", "normative_basis"):
        inputs["climate"].pop(k, None)
    tree = dict(
        rooms=[r.model_dump(mode="json") for r in doc.rooms],
        inputs=inputs,
        pipeline=prepared["params"],
    )
    # For absent systems offer native additions independent of the interview.
    # An existing detailed system retains its original zone-by-zone operands.
    values = dict(values)
    candidates = {
        "ventilation": ("ventilation.kind", "natural"),
        "cooling": ("cooling.present", "no"),
        "pv": ("renewables.pv", "no"),
    }
    by_key = {g["key"]: g for g in groups}
    for model in tzb.sections(section, field, ratio):
        key = model["key"]
        decision, default = candidates[key]
        if values.get(decision) != default or (
            key == "pv" and values.get("renewables.other") != "no"
        ):
            continue
        target = by_key["renewables" if key == "pv" else key]
        skip = {
            "vent_flow_mode",
            "vent_flow",
            "cooling_capacity_kw",
            "cooling_setpoint_c",
            "cooling_convective_fraction",
        }
        fields = [f for f in model["fields"] if f["key"] not in skip]
        for f in fields:
            if f["key"] in tzb.DEFAULTS:
                values[f["key"]] = tzb.DEFAULTS[f["key"]]
                f["assumed"] = not f["key"].endswith("_mode")
        target.update(
            addition=key,
            fields=fields + [f for f in target["fields"] if f["key"] != decision],
            hint=model["hint"]
            if key == "pv"
            else "Změna platí pro všechny upravované zóny. Provoz se řídí jejich hodinovými profily.",
        )
        values.pop(decision)
    return groups, dict(values=values, tree=tree)


def add_native_systems(ctx, data, tree, cached):
    raw = tree["inputs"]
    values = {k: v for k, v in data.items() if k in contract.INDEX}
    bindings = json.loads(cached["bindings_json"])
    for group in ctx["groups"]:
        key = group.get("addition")
        if not key:
            continue
        decision, code, detail, default = {
            "ventilation": (
                "ventilation.kind",
                "vent_mode",
                "ventilation.details",
                "natural",
            ),
            "cooling": ("cooling.present", "cooling_mode", "cooling.details", "no"),
            "pv": ("renewables.pv", "pv_mode", "renewables.pv_details", "no"),
        }[key]
        values[decision] = data.get(code, default)
        if values[decision] == default:
            continue
        target = raw[group["key"]]
        zones = raw["zones"]["calculation"]["zones"]
        active = [z for z in raw["zones"]["assignments"] if z.get("conditioned", True)]
        if not active:
            raise ValueError("Chybí upravovaná zóna pro technický systém.")
        if key == "ventilation":
            mode = data["vent_mode"]
            count = 2 if mode == "mechanical" else 1
            eta = data.get("vent_recovery", 0)
            target["mode"] = mode
            for z in active:
                zones[z["zone_id"]].update(
                    mechanical_ventilation=True,
                    fan_count=count,
                    fan_sfp_ws_m3=data["vent_sfp"],
                    heat_recovery_efficiency=eta / 100,
                )
            desc = f"{tzb.VENT[mode]}, počet ventilátorů v zóně {count}, SFP {data['vent_sfp']} W·s/m³, rekuperace {eta} %."
        elif key == "cooling":
            for z in active:
                zones[z["zone_id"]]["cooling_enabled"] = True
            target.setdefault("calculation", {}).update(
                {
                    k: data[k]
                    for k in ("cooling_eer", "cooling_distribution", "cooling_emission")
                }
            )
            desc = f"Elektrické chlazení zón, EER {data['cooling_eer']}, účinnosti {data['cooling_distribution']} a {data['cooling_emission']}."
        else:
            pv = tzb.photovoltaic(data)
            target["produces_electricity"] = True
            target.setdefault("calculation", {})["pv"] = pv.model_dump(
                mode="json", exclude_none=True
            )
            values["renewables.pv_kwp"] = pv.capacity_kwp
            desc = f"FVE {pv.capacity_kwp} kWp, střídač {pv.inverter_kw} kW, baterie {pv.battery_kwh} kWh."
        target["details"] = values[detail] = desc
        bindings.append(
            dict(
                field=detail,
                path=f"/group/{group['key']}/details",
                unit="text",
                note="Parametry zařízení doplněné specialistou do výpočtu.",
            )
        )
    cached["bindings_json"] = json.dumps(bindings)
    return values


def compile_native(doc, ctx, draft, *, inspect=False):
    original = ctx["snap"]
    snap = deepcopy(original)
    tree = deepcopy(draft["tree"])
    cached = records.read(
        records.directory(doc.id) / ("mapping-" + penb.digest(original) + ".json")
    )
    if not cached:
        raise ValueError("Chybí původní přiřazení údajů k výpočtovým skupinám.")
    raw = {
        **{k: v for k, v in ctx["initial"]["values"].items() if k in tzb.DEFAULTS},
        **draft["values"],
    }
    data = normalize(ctx["groups"], dict(values=raw))
    values = add_native_systems(ctx, data, tree, cached)
    form = contract.form({}, values, legacy_editor=True)
    if form["remaining"] or set(values) != set(form["resolved"]):
        raise ValueError(
            "Změna rozsahu vyžaduje jiné vstupy. Zkontrolujte účel a technické systémy v dotazníku."
        )
    snap["resolved"] = values
    # Keep a traceable replacement source for both corrected answers and direct operand edits.
    changes = {k: v for k, v in values.items() if v != original["resolved"].get(k)}
    changed_groups = {
        k
        for k, group in tree["inputs"].items()
        if group != ctx["initial"]["tree"]["inputs"][k]
    }
    if tree["rooms"] != ctx["initial"]["tree"]["rooms"]:
        changed_groups.add("geometry")
    if tree["pipeline"] != ctx["initial"]["tree"]["pipeline"]:
        changed_groups.add("purpose")
    snap["answers"].update(changes)
    for key in changes:
        snap.get("estimates", {}).pop(key, None)
        snap.get("answer_sources", {}).pop(key, None)
    if changed_groups:
        snap["answers"].update(
            {k: v for k, v in values.items() if k.split(".")[0] in changed_groups}
        )
        snap["answers"]["manual_operands"] = {
            k: tree["inputs"][k] for k in changed_groups
        }
        if "geometry" in changed_groups:
            snap["answers"]["manual_rooms"] = tree["rooms"]
        if "purpose" in changed_groups:
            snap["answers"]["manual_request"] = tree["pipeline"]
    aid = mapping.answer_asset(doc, snap)["id"]
    for room in tree["rooms"]:
        room["source_ids"] = [
            aid if x.startswith("answers-") else x for x in room["source_ids"]
        ]
        if "geometry" in changed_groups and aid not in room["source_ids"]:
            room["source_ids"].append(aid)
    compiled, params = mapping.compile_mapping(
        doc,
        snap,
        dict(
            cached,
            rooms_json=json.dumps(tree["rooms"]),
            inputs_json=json.dumps(tree["inputs"]),
            pipeline_json=json.dumps(tree["pipeline"]),
        ),
    )
    return prepare_native(compiled, params, inspect=inspect)


def prepare_native(compiled, params, *, inspect=False):
    request = penb_pipeline.Request.model_validate(
        dict(params, revision=compiled.revision)
    )
    # Use the same preparation that the native worker runs, before it solves anything.
    preview, case, references = penb_pipeline._prepare_run(compiled, request)
    if not preview["ready_to_calculate"] or preview["document_questions"]:
        blockers = [
            row.get("reason") or row.get("question")
            for key in ("blockers", "questions", "document_questions")
            for row in preview[key]
        ]
        raise ValueError(
            " · ".join(filter(None, blockers))[:2500]
            or "Jádro nepřijalo upravené vstupy."
        )
    if inspect:
        return dict(
            configuration=preview["configuration"],
            request=request.model_dump(mode="json"),
            compiled=case,
            references=references,
            signature=preview["preview_sha256"],
        )
    return compiled, penb_pipeline.RunRequest(
        **request.model_dump(), preview_sha256=preview["preview_sha256"]
    )


def inspect_prepared(doc, ctx):
    """Recreate the original verified AI route, ignoring any saved manual variant."""
    if not ctx["snap"]:
        raise ValueError("Projekt zatím nemá připravený výpočet.")
    if ctx["native"]:
        prepared = ctx["prepared"]["result"]
        request = penb_pipeline.Request.model_validate(
            dict(prepared["params"], revision=doc.revision)
        )
        preview, case, references = penb_pipeline._prepare_run(doc, request)
        if (
            not preview["ready_to_calculate"]
            or preview["document_questions"]
            or preview["preview_sha256"] != prepared["preview_sha256"]
        ):
            raise ValueError("Původní zadání neodpovídá aktuálnímu náhledu jádra.")
        return dict(
            configuration=preview["configuration"],
            request=request.model_dump(mode="json"),
            compiled=case,
            references=references,
            signature=preview["preview_sha256"],
            original=True,
        )
    return inspect_facades(
        ctx["snap"],
        ctx["params"],
        original=True,
        working=ctx["prepared"]["kind"] == "studio-working-map",
    )


def inspect_facades(snap, params, *, original=False, working=False):
    """Actual pre-solver objects, including weather, warmup and all hourly service inputs."""
    from backend import penb_solar_iso

    raw = (cp.Schedule if original else cp.ManualSchedule).model_validate(
        params["schedule"]
    )
    if working:
        a = params["assumptions"]
        zone, services, cfg, signature, schedule = cp.build_case(
            snap["resolved"], raw, params["perimeter_m"], assumptions=a
        )
        opts = dict(
            air_volume_m3=zone.floor_area_m2 * a["clear_height_m"],
            air_volume_basis="area_times_height",
        )
    else:
        a, opts, (zone, services, cfg, signature, schedule) = facades.prepare_case(
            snap["resolved"],
            raw,
            params["perimeter_m"],
            assumptions=params["assumptions"],
            options=params["options"],
            manual=not original,
        )
    references = {}
    if not working:
        for purpose in ("classification", "requirement"):
            ref, inputs, config, u, rules = facades.reference_case(
                zone, services, cfg, schedule, a, opts, purpose
            )
            references[purpose] = dict(
                zone=ref,
                services=inputs,
                configuration=config,
                u_w_m2k=u,
                parameters=rules,
            )
    # AI may merge identical surface types. Keep an explicit link to the original rows.
    links = []
    for i, e in enumerate(schedule.elements):
        indices = (
            [i]
            if not original or working
            else [
                j
                for j, s in enumerate(raw.elements)
                if (s.kind, s.orientation, s.u) == (e.kind, e.orientation, e.u)
            ]
        )
        if original:
            no = sum(t.kind == e.kind for t in raw.elements[: indices[0] + 1])
            _, info = parts.compile_surface(
                e.model_dump(), no, {**a, "hri_w_m2k": zone.surfaces[i].hri_w_m2k}
            )
        else:
            info = opts["surface_inputs"][i]
        links.append(dict(rows=indices, values=info))
    # Identical climate geometry to penb_solar.mpo_perez, used only to display incidence.
    sun = penb_solar_iso.sun_path(
        [i // 24 + 1 for i in range(8760)],
        [i % 24 + 1 for i in range(8760)],
        49.74,
        15.34,
        1,
    )
    return dict(
        zone=zone,
        services=services,
        configuration=cfg,
        references=references,
        assessment={
            k: snap["resolved"][k]
            for k in (
                "purpose.reason",
                "purpose.date",
                "purpose.scope",
                "purpose.state",
                "geometry.volume",
            )
            if k in snap["resolved"]
        },
        signature=signature,
        schedule=schedule,
        original=original,
        surface_links=links,
        assumptions=a,
        options=opts,
        sun=dict(
            altitude=sun["altitude_deg"].tolist(),
            azimuth=sun["azimuth_north_clockwise_deg"].tolist(),
        ),
    )


def context(doc, latest, *, own=False, from_extraction=False):
    """Only import a verified preparation, including reviewed quantities used in a later run."""
    folder = records.directory(doc.id)
    snap = None
    prepared = params = None
    source = "own"
    native = False
    extraction = None
    if (
        latest
        and latest["kind"]
        in {
            "studio-prepare",
            "studio-working-map",
            "studio-facades-calc",
            "studio-working-calc",
            "penb-pipeline",
        }
        and (
            latest["status"] == "complete"
            or latest["kind"].endswith(("-calc", "-pipeline"))
        )
    ):
        prepared = next(
            (
                j
                for j in store.jobs(doc.id, omit_penb_results=True)
                if j["kind"] in ("studio-prepare", "studio-working-map")
                and j["status"] == "complete"
                and j["result"].get("revision", j["revision"]) == doc.revision
            ),
            None,
        )
        if prepared and not own and not from_extraction:
            snap = records.read(folder / "submission.json")
            if not snap or snap["source_sha"] != records.source_hash(doc):
                raise ValueError(
                    "Připravené podklady neodpovídají aktuálnímu projektu."
                )
            result = prepared["result"]
            source = prepared["id"]
            native = "params" in result
            if native:
                if penb.digest(snap) != result["snapshot_sha256"]:
                    raise ValueError("Uzavřené údaje nesouhlasí s podrobným zadáním.")
            else:
                filename = (
                    "working-prepared.json"
                    if prepared["kind"] == "studio-working-map"
                    else "facades-prepared.json"
                )
                params = records.read(folder / filename)
                if (
                    not params
                    or penb.digest(params) != result["inputs_sha256"]
                    or params["snapshot_sha256"] != penb.digest(snap)
                ):
                    raise ValueError("Nelze ověřit původní soupis konstrukcí.")
                if (
                    latest["kind"] == "studio-facades-calc"
                    and latest["status"] == "complete"
                ):
                    path = folder / "facades" / latest["id"] / "vstupy.json"
                    if (
                        hashlib.sha256(path.read_bytes()).hexdigest()
                        != latest["result"]["hashes"]["vstupy.json"]
                    ):
                        raise ValueError("Soubor vstupů se změnil.")
                    params = records.read(path)
    has_extraction = (folder / "extraction.json").is_file() and latest and (
        latest["kind"] != "studio-analysis" or latest["status"] == "complete"
    )
    if not own and (from_extraction or (not prepared and has_extraction)):
        extraction, _, interview = mapping.project_form(doc)
        source = "extraction"
    if native:
        groups, initial = native_form(doc, snap, prepared["result"])
    else:
        resolved = interview["resolved"] if extraction is not None else snap["resolved"] if snap else {}
        groups, initial = new_form(resolved, params, extraction=extraction)
    draft_source = source
    if extraction is not None and interview.get("building"):
        draft_source = "v2-" + interview["variant"] + "-" + interview["building"]["fingerprint"][:16] + "-extraction"
    path = folder / ("manual-" + draft_source + ".json")
    saved = records.read(path, {})
    # The source version and draft revision are both covered, even while the draft is incomplete.
    token = penb.digest(
        [
            doc.id,
            doc.revision,
            source,
            saved.get("version"),
            penb.digest(initial) if snap or extraction is not None else None,
        ]
    )
    return dict(
        groups=groups,
        params=params,
        prepared=prepared,
        initial=initial,
        native=native,
        snap=snap,
        source=source,
        path=path,
        saved=saved,
        token=token,
        has_ai=bool(prepared),
        has_own=(folder / "manual-own.json").exists(),
        imported=bool(resolved) if not native else True,
        extraction=extraction,
        extraction_resolved=resolved if extraction is not None else {},
        requires_detailed=extraction is not None and manual_evidence.needs_detail(resolved),
    )


def saved_job(doc, ctx):
    saved = ctx["saved"]
    if not saved.get("job") or saved.get("revision") != doc.revision:
        return None
    job = store.get_job(saved["job"])
    if (
        job["project_id"] != doc.id
        or job["kind"] != KIND
        or job.get("input_hash") != penb.digest(saved["draft"])
    ):
        raise ValueError("Výsledek nepatří k uloženému zadání.")
    return job


def run(job, doc, inputs):
    def progress(job, msg):
        job.update(status="running", progress=msg)
        store.put_job(job)

    try:
        job["started"] = store.now()
        progress(job, "Kontroluji zadání specialisty.")
        if job["native"]:
            compiled, request = inputs
            penb_pipeline.worker(job, compiled, request)
            return
        snap, params = inputs
        result = facades.render_job(doc, snap, params, job, progress, manual=True)
        job.update(status="complete", result=result, progress="Výpočet dokončen.")
    except Exception as exc:
        job.update(status="failed", error=str(exc)[:2400])
    job["finished"] = store.now()
    store.put_job(job)
