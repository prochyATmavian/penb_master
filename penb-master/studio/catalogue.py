"""Optional shortcuts for the editor. No choice or model call is made on load."""

from functools import lru_cache

from . import manual, parts
from backend import building_preset_catalogue as systems, intake_choices as openings

SOURCES = {
    "description": ("Popis prvku", ""),
    "window": (
        "ALUSOLID · Streamline, distanční rámeček TGI",
        "https://www.alusolid.eu/files/certifikaty/alusolid-2020-003-streamline-cpr-okna.pdf#page=2",
    ),
    "sap": ("SAP 10.2 · tabulky 6b, 6c a 6e", openings.SAP_TABLES),
    "shade": (
        "Climax · odstín střední, zasklení C, g = 0,59",
        "https://www.stinimesvet.cz/wp-content/uploads/2025/12/1621342399_redukcni_soucinitel_nova_tabulka.pdf",
    ),
    "door": (
        "VEKRA · IV78 s výplní PUR 34",
        "https://www.vekra.cz/wp-content/uploads/2015/10/IV78-VD_CE%C5%A1t%C3%ADtek.pdf",
    ),
    "solid": (
        "VUT · tabulka 6, údaje o materiálech",
        "https://www.vut.cz/www_base/zav_prace_soubor_verejne.php?file_id=191702#page=18",
    ),
    "eps": (
        "Isover · tepelné izolace",
        "https://www.isover.cz/download-documents/katalogy-prospekty/isover-izolace-podlah.pdf#page=23",
    ),
    "soil": (
        "ISO 13370 · typové vlastnosti zeminy",
        "https://cdn.standards.iteh.ai/samples/40965/c4b43cc46f1240ee95264990c9a3df14/ISO-13370-2007.pdf#page=11",
    ),
    "engine": ("Výchozí hodnota jádra", ""),
    "grey": (
        "Isover · EPS GreyWall Plus, deklarovaná λ",
        "https://www.isover.cz/dokumenty/technicke-listy/tl-isover-eps-greywall-plus-cz.pdf#page=2",
    ),
    "wool": (
        "Isover · Orsik, deklarovaná λ",
        "https://www.isover.cz/dokumenty/technicke-listy/tl-6.11.2024-isover-orsik-cz.pdf#page=2",
    ),
    "tank": (
        "Dražice · OKC, tabulka 4, statická ztráta × 24 h / objem",
        "https://www.dzd.cz/component/phocadownload/category/63-archiv-navodu-ohrivace-vody?download=4056%3Aokc-100-250-ntr-okc-200-250-ntrr-okc-100-160-ntr-hv-15-3-2023#page=9",
    ),
    "example": ("Příklad nastavení", ""),
    "assembly": ("Modelová skladba · pouze U, bez omítek a dalších vrstev", ""),
    "quick": ("Rychlá volba hodnoty", ""),
}


@lru_cache(maxsize=1)
def catalogue():
    groups = {}
    sources = dict(SOURCES)

    def add(group, title, source="example", *, condition=None, **values):
        entry = dict(label=title, values=values, source=source)
        if condition:
            entry["when"] = condition
        groups.setdefault(group, []).append(entry)

    # Uw includes the frame. g is for glass alone. Area, optical correction and shading are independent.
    add("part_window", "Trojsklo · izolační", "window", u=0.93, glazing_g=0.50)
    add("part_window", "Dvojsklo · izolační", "window", u=1.30, glazing_g=0.63)
    glass = {
        r["id"]: r["reference_estimate"].get("value")
        for r in openings.DATASETS["glazing_type"]
    }
    for kind, title in [
        ("double", "Dvojsklo bez povlaku"),
        ("triple", "Trojsklo bez povlaku"),
        ("single", "Jednoduché sklo"),
    ]:
        add(
            "part_window",
            title + " · dřevo nebo PVC",
            "sap",
            u=openings.VERTICAL_WINDOW_U[kind][0],
            glazing_g=glass[kind],
        )
    for row in groups["part_window"]:
        add(
            "glazing_g",
            row["label"],
            row["source"],
            glazing_g=row["values"]["glazing_g"],
        )
    for row in openings.DATASETS["frame_material"]:
        fraction = row["reference_estimate"].get("value")
        if fraction:
            add("glazed_fraction", row["label"], "sap", glazed_fraction=fraction)
    add("part_door", "Dřevěné dveře s izolací", "door", u=1.2)
    add("part_door", "Plné dřevěné dveře", "sap", u=3.0)
    add("blind_factor", "Bez pohyblivé clony", blind_factor=1)
    for label, value in [
        ("Venkovní žaluzie · zavřené", 0.094),
        ("Venkovní žaluzie · lamely 45°", 0.176),
        ("Předokenní roleta · zavřená", 0.076),
        ("Vnitřní látková roleta", 0.76),
        ("Vnitřní zatemňovací roleta", 0.69),
    ]:
        add("blind_factor", label, "shade", blind_factor=value)
    for p in (0, 10, 15, 25, 40, 50, 75, 100):
        add(
            "fixed_shading",
            f"Pevné zastínění sníží záření o {p} %" if p else "Bez pevného zastínění",
            fixed_shading=(100 - p) / 100,
        )
    for p in (0, 10, 20, 30, 40, 50):
        add(
            "glazed_fraction",
            f"Rám zabírá {p} % otvoru" if p else "Celá plocha je prosklená",
            glazed_fraction=(100 - p) / 100,
        )
    for title, v in [
        ("Kolmý dopad · korekce jádra", 0.9),
        ("Hodnota g již zohledňuje úhel", 1),
    ]:
        add("incidence_factor", title, incidence_factor=v)

    materials = {
        "brick": ("Plná pálená cihla", 0.84, "solid"),
        "concrete": ("Železobeton", 1.58, "solid"),
        "eps": ("EPS 70F", 0.039, "eps"),
        "floor": ("EPS 100", 0.037, "eps"),
        "grey": ("Šedý polystyren EPS GreyWall Plus", 0.031, "grey"),
        "wool": ("Minerální vlna Orsik", 0.037, "wool"),
    }
    for label, lam, source in materials.values():
        add("material", label, source, **{"name": label, "lambda": lam})
    # Compute each suggested U with the same surface resistances as the manual compiler.
    for kind, base, depth, ins, thicknesses in [
        ("wall", "brick", 450, "eps", [0, 100, 160, 200]),
        ("wall", "concrete", 200, "eps", [0, 120, 180]),
        ("roof", "concrete", 200, "floor", [0, 100, 200, 300]),
        ("ground", "concrete", 150, "floor", [0, 60, 120, 180]),
    ]:
        for mm in thicknesses:
            pieces = [(base, depth)] + ([(ins, mm)] if mm else [])
            layers = [
                {"name": materials[k][0], "mm": d, "lambda": materials[k][1]}
                for k, d in pieces
            ]
            row = dict(
                kind=kind,
                area=1,
                orientation="N" if kind == "wall" else "horizontal",
                layers=layers,
            )
            element, _ = parts.compile_surface(row, 1, manual.DEFAULTS)
            name = " + ".join(f"{r['name']} {r['mm']} mm" for r in layers)
            add("part_" + kind, name, "assembly", u=round(element.u, 4))
            add("layers_" + kind, name, "assembly", layers=layers)
    for label, lam, cap in [
        ("Jíl nebo prach", 1.5, 3000000),
        ("Písek nebo štěrk", 2, 2000000),
        ("Souvislá hornina", 3.5, 2000000),
    ]:
        add("physics", label, "soil", soil_lambda=lam, soil_capacity=cap)
    for value, label in [
        (0.3, "Světlý povrch"),
        (0.6, "Středně tmavý povrch"),
        (0.9, "Tmavý povrch"),
    ]:
        for key in [
            "solar_absorptance",
            "wall_solar_absorptance",
            "roof_solar_absorptance",
        ]:
            add(key, label, **{key: value})
    for label, value in [
        ("Svislý povrch bez překážek", 0.5),
        ("Vodorovný povrch bez překážek", 1),
        ("Bez výhledu na oblohu", 0),
    ]:
        add("sky_view", label, sky_view=value)

    for row in systems.DATA["entries"]:
        props = row["values"]
        condition = None
        if "emission_efficiency" in props:
            key, value = (
                "heating_emission_pct",
                round(100 * props["emission_efficiency"], 5),
            )
        elif "distribution_efficiency" in props:
            key, value = (
                "heating_distribution_pct",
                round(100 * props["distribution_efficiency"], 5),
            )
        elif (
            "performance" in props
            and row["label"].startswith("plynový kotel")
            and props["performance"] <= 1
        ):
            key, value = "heating_generation_pct", round(100 * props["performance"], 5)
            condition = {"carrier": "gas"}
        elif "cooling_distribution" in props:
            key, value = "cooling_distribution", props["cooling_distribution"]
        elif "cooling_emission" in props:
            key, value = "cooling_emission", props["cooling_emission"]
        elif "unit_sfp_ws_m3" in props:
            # SFP for the whole ventilation unit is not a per-fan input.
            key, value = "unit_sfp_ws_m3", props["unit_sfp_ws_m3"]
        else:
            continue
        ref = row["sources"][0]
        sources[row["id"]] = (
            ref["title"] + " · " + row["conditions"].strip(": "),
            ref["url"],
        )
        add(key, row["label"], row["id"], condition=condition, **{key: value})
    for model, volume, loss in [
        ("100 NTR", 87, 42),
        ("125 NTR", 113, 54),
        ("160 NTR", 148, 75),
        ("200 NTR", 208, 82),
        ("200 NTRR", 200, 82),
    ]:
        add(
            "dhw",
            "Zásobník Dražice OKC " + model,
            "tank",
            loss_mode="physical",
            storage_l=volume,
            storage_loss_wh_l_day=round(loss * 24 / volume, 6),
        )
    for key in ["heating_generation_pct", "dhw_generation_pct"]:
        add(
            key,
            "Přímá elektřina bez ztrát",
            condition={
                "carrier" if key.startswith("heating") else "dhw_carrier": "electricity"
            },
            **{key: 100},
        )
    for key in ("heating_distribution_pct", "dhw_distribution_pct"):
        add(key, "Bez ztrát rozvodů", **{key: 100})
    add("heating_emission_pct", "Bez ztrát sdílení", heating_emission_pct=100)
    add(
        "dhw",
        "Bez zásobníku a rozvodných ztrát",
        loss_mode="efficiency",
        dhw_distribution_pct=100,
        storage_l=0,
        pipe_length_m=0,
    )
    add(
        "dhw",
        "Teplá voda 55 °C, vstup 10 °C",
        "engine",
        hot_water_c=55,
        cold_water_c=10,
    )
    add(
        "lighting",
        "Obytná zóna · referenční měrný příkon a typ zdroje",
        "engine",
        lighting_w_m2_lx=0.032,
        light_type_factor=1.7,
    )
    for lm in [50, 80, 100, 125, 150]:
        add(
            "lighting",
            f"Svítidlo {lm} lm/W · využití toku 50 %",
            lighting_w_m2_lx=round(1 / (lm * 0.5), 6),
            light_type_factor=1,
        )
    for angle, name in enumerate(
        [
            "Sever",
            "Severovýchod",
            "Východ",
            "Jihovýchod",
            "Jih",
            "Jihozápad",
            "Západ",
            "Severozápad",
        ]
    ):
        add("pv_azimuth_deg", name, pv_azimuth_deg=angle * 45)
        add("installed_pv_azimuth", name, installed_pv_azimuth=angle * 45)
    for az, name in [(180, "Jih"), (90, "Východ"), (270, "Západ")]:
        add(
            "measures",
            "Panely · " + name,
            pv_tilt_deg=30,
            pv_azimuth_deg=az,
            pv_performance_ratio=0.82,
        )
        add(
            "pv",
            "Panely · " + name,
            pv_mode="yes",
            installed_pv_tilt=30,
            installed_pv_azimuth=az,
            installed_pv_ratio=0.82,
        )
    add(
        "ventilation",
        "Nucený odtah",
        vent_mode="extract",
        vent_sfp=400,
        vent_flow_mode="profile",
    )
    for recovery in (0, 75, 85):
        add(
            "ventilation",
            f"Rovnotlaké větrání · rekuperace {recovery} %"
            if recovery
            else "Rovnotlaké bez rekuperace",
            vent_mode="mechanical",
            vent_sfp=600,
            vent_recovery=recovery,
            vent_flow_mode="profile",
        )
    for power in (2.5, 3.5, 5, 7):
        add(
            "cooling",
            f"Split {power:g} kW".replace(".", ","),
            cooling_mode="yes",
            cooling_capacity_kw=power,
            cooling_eer=3,
            cooling_emission=1,
            cooling_distribution=1,
        )
    add(
        "cooling",
        "Chlazení s vodním rozvodem",
        cooling_mode="yes",
        cooling_eer=2.7,
        cooling_distribution=0.85,
        cooling_emission=0.85,
    )
    add(
        "measures",
        "Rekuperace · příklad jádra",
        "engine",
        recovery=0.75,
        fan_sfp_each=600,
    )
    for key, values in {
        "heating_generation_pct": [80, 85, 90, 95, 98, 100],
        "dhw_generation_pct": [80, 85, 90, 95, 98, 100],
        "dhw_distribution_pct": [60, 70, 80, 85, 90, 95],
        "heating_auxiliary_w": [0, 15, 25, 50, 75, 100, 150, 250, 500],
        "dhw_auxiliary_w": [0, 15, 25, 50, 75, 100, 150, 250],
        "hot_water_c": [45, 50, 55, 60, 65],
        "cold_water_c": [5, 10, 12, 15],
        "storage_l": [
            0,
            50,
            80,
            100,
            120,
            160,
            200,
            250,
            300,
            500,
            750,
            1000,
            1500,
            2000,
        ],
        "storage_loss_wh_l_day": [3, 5, 7.5, 10, 15, 20],
        "pipe_loss_wh_m_day": [50, 100, 150, 200, 300, 400],
        "bridge_delta_u": [0, 0.02, 0.03, 0.05, 0.1, 0.15, 0.2],
        "linear": [-0.05, 0, 0.01, 0.03, 0.05, 0.1, 0.2, 0.3, 0.5],
        "point": [0, 0.01, 0.02, 0.05, 0.1, 0.2],
        "illuminance_lx": [30, 50, 75, 100, 150, 200, 300, 500, 750, 1000],
        "lighting_w_m2_lx": [0.01, 0.015, 0.02, 0.025, 0.032, 0.04, 0.05],
        "light_type_factor": [0.5, 0.7, 1, 1.1, 1.4, 1.7, 2],
        "daylight_percent": [0.5, 1, 1.5, 2, 3, 5],
        "design_outdoor_c": [-12, -15, -18, -21],
        "clear_height_m": [2.4, 2.5, 2.6, 2.7, 2.8, 3, 3.2, 3.5],
        "infiltration_ach": [0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5],
        "wall_thickness_m": [0.15, 0.2, 0.25, 0.3, 0.375, 0.4, 0.45, 0.5, 0.6],
        "air_capacity_wh_m3k": [0.33, 0.34, 0.35],
        "battery_kwh": [2.5, 5, 7.5, 10, 12.5, 15, 20, 25, 30, 40, 50, 100],
        "power_kw": [
            1,
            2,
            3,
            4,
            5,
            6,
            8,
            10,
            12,
            15,
            20,
            24,
            25,
            30,
            35,
            40,
            50,
            75,
            100,
        ],
        "vent_recovery": [0, 50, 60, 70, 75, 80, 85, 90, 95],
        "cooling_setpoint_c": [22, 23, 24, 25, 26, 27, 28],
        "backup_pct": [80, 85, 90, 95, 98, 100],
        "cooling_eer": [2, 2.5, 3, 3.5, 4, 4.5, 5, 6],
        "cop": [1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 6],
        "airflow_m3_h": [
            15,
            25,
            30,
            50,
            75,
            100,
            150,
            200,
            250,
            300,
            400,
            500,
            750,
            1000,
            1500,
            2000,
            3000,
        ],
        "efficiency": [0.7, 0.75, 0.8, 0.85, 0.9, 0.92, 0.95, 0.97, 0.98, 1],
        "pv_kwp": [0, 2, 3, 4, 5, 6, 8, 10, 15, 20, 30, 50],
        "pv_tilt_deg": [0, 10, 15, 20, 25, 30, 35, 40, 45, 60, 90],
        "recovery": [0, 0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9],
        "fan_sfp_each": [200, 300, 400, 500, 600, 750, 1000, 1250],
        "pv_performance_ratio": [0.7, 0.75, 0.8, 0.82, 0.85, 0.9],
        "initial_temperature_c": [15, 18, 20, 21, 22, 24],
        "sky_temperature_difference_k": [0, 5, 10, 11, 15, 20],
        "hci_w_m2k": [0.7, 2.5, 5],
        "hri_w_m2k": [4, 5, 5.13, 6],
        "hce_w_m2k": [10, 15, 20, 25],
        "hre_w_m2k": [4, 4.14, 5, 6],
        "mm": [
            10,
            15,
            20,
            30,
            40,
            50,
            60,
            80,
            100,
            120,
            140,
            150,
            160,
            180,
            200,
            220,
            240,
            250,
            300,
            375,
            450,
            500,
        ],
        "air_furniture_capacity_j_m2k": [10000, 50000, 100000, 165000],
        **{
            k: [40000, 80000, 110000, 160000, 200000, 260000, 370000]
            for k in (
                "capacity_j_m2k",
                "wall_capacity_j_m2k",
                "roof_capacity_j_m2k",
                "floor_capacity_j_m2k",
            )
        },
        **{
            k: [0.5, 0.6, 0.7, 0.8, 0.9, 1]
            for k in (
                "light_daylight_factor",
                "light_maintenance_factor",
                "light_control_factor",
            )
        },
        **{
            k: [0, 0.1, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1]
            for k in (
                "albedo",
                "internal_convective_fraction",
                "heating_convective_fraction",
                "solar_convective_fraction",
                "lighting_gain_fraction",
                "windowed_floor_fraction",
            )
        },
    }.items():
        for v in values:
            if not any(
                r["values"].get(key) == v and not r.get("when")
                for r in groups.get(key, [])
            ):
                add(key, "", "quick", **{key: v})
    for key, other in {
        "heating_cop": "cop",
        "backup_cop": "cop",
        "dhw_cop": "cop",
        "backup_auxiliary_w": "heating_auxiliary_w",
        "vent_flow": "airflow_m3_h",
        "vent_sfp": "fan_sfp_each",
        "cooling_convective_fraction": "heating_convective_fraction",
        "installed_pv_tilt": "pv_tilt_deg",
        "installed_pv_ratio": "pv_performance_ratio",
        "installed_pv_kwp": "pv_kwp",
        **{
            k: "power_kw"
            for k in (
                "cooling_capacity_kw",
                "primary_kw",
                "backup_kw",
                "installed_pv_inverter",
                "battery_kw",
            )
        },
        **{
            k: "efficiency"
            for k in (
                "battery_charge",
                "battery_discharge",
                "cooling_distribution",
                "cooling_emission",
            )
        },
    }.items():
        for row in groups[other]:
            value = row["values"].get(other)
            if value is not None and (
                value > 0
                or key
                in (
                    "backup_auxiliary_w",
                    "installed_pv_tilt",
                    "cooling_convective_fraction",
                )
            ):
                add(key, row["label"], row["source"], **{key: value})
    for key, fields in {
        "zone": ["clear_height_m", "design_outdoor_c", "infiltration_ach"],
        "balance": list(parts.ZONE),
        "windows": [
            "glazing_g",
            "glazed_fraction",
            "incidence_factor",
            "fixed_shading",
            "albedo",
        ],
    }.items():
        add(
            key,
            "Výchozí nastavení jádra",
            "engine",
            **{k: manual.DEFAULTS[k] for k in fields},
        )
    for key, dataset in {
        "cooling.details": "cooling_connection",
        "ventilation.details": "operating_trigger",
        "humidity.details": "humidity_method",
        "dhw.details": "storage_location",
        "lighting.details": "lighting_control",
        "profiles.operation": "occupancy",
        "renewables.pv_details": "mounting",
        "renewables.other_details": "renewable_type",
    }.items():
        for item in openings.DATASETS[dataset]:
            if item["id"] != "none":
                add(key, item["label"], "description")
    for key, choices in {
        "zones.uses": [
            "Bytový dům",
            "Rodinný dům",
            "Administrativa",
            "Obchodní prostory",
            "Škola",
        ],
        "boundaries.contacts": [
            "Venkovní vzduch",
            "Zemina",
            "Nevytápěný sklep",
            "Nevytápěná půda",
            "Sousední vytápěná budova",
        ],
        "shading.details": [
            "Bez zastínění",
            "Balkon nad oknem",
            "Přesah střechy",
            "Okolní budova",
            "Vnitřní žaluzie",
        ],
        "heating.equipment": [
            "Radiátory s termostatickými hlavicemi",
            "Teplovodní podlahové vytápění",
            "Přímotopné panely",
        ],
        "ventilation.details": [
            "Nucený odtah",
            "Rovnotlaké větrání s rekuperací",
            "Rovnotlaké větrání bez rekuperace",
        ],
        "lighting.details": ["LED svítidla", "Zářivky", "Žárovky"],
        "dhw.details": [
            "Zásobníkový ohřev",
            "Průtokový ohřev",
            "Rozvod s cirkulací",
            "Rozvod bez cirkulace",
        ],
    }.items():
        for label in choices:
            add(key, label, "description")
    return dict(groups=groups, sources=sources)
