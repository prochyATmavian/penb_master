"""Graphic and A–K protocol for the single-zone facade assessment."""

from pathlib import Path
from xml.sax.saxutils import escape

from . import contract  # initializes the configured kernel path

from backend.penb_assessment_pdf import (
    CLASS_COLORS,
    ENERGY,
    USES,
    ClientMonthlyChart,
    ClientPiePair,
)
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .comparison_report import number as n

from .facades import UN
from . import tzb

DIRECTIONS = dict(
    N="S", NE="SV", E="V", SE="JV", S="J", SW="JZ", W="Z", NW="SZ", horizontal="—"
)
KINDS = dict(
    wall="Obvodová stěna",
    roof="Plochá střecha",
    ground="Podlaha na zemině",
    window="Okna",
    door="Dveře",
)
SERVICES = ("heating", "dhw", "lighting", "cooling", "ventilation", "humidity")


class Graphic(Flowable):
    """Single graphic sheet, using the same unrounded indicators as the protocol."""

    def __init__(self, result, metadata, photo):
        super().__init__()
        self.width = 490
        self.height = 726
        self.result = result
        self.metadata = metadata
        self.photo = photo

    def draw(self):
        c = self.canv
        r = self.result

        def text(x, y, value, size=9, bold=False):
            c.setFillColor(colors.HexColor("#183147"))
            c.setFont("RebuildBold" if bold else "Rebuild", size)
            c.drawString(x, y, value)

        def block(x, y, value, width, size=9):
            para = Paragraph(
                escape(str(value)),
                ParagraphStyle(
                    "graph", fontName="Rebuild", fontSize=size, leading=size + 3
                ),
            )
            _, height = para.wrap(width, 130)
            para.drawOn(c, x, y - height)
            return height

        text(0, 707, "PRŮKAZ ENERGETICKÉ NÁROČNOSTI BUDOVY", 17, True)
        text(
            0,
            686,
            "Nepodepsaný návrh  ·  vyhláška č. 264/2020 Sb. ve znění č. 222/2024 Sb.",
            9,
        )
        m = self.metadata
        offset = block(0, 664, m["street"], 323, 11)
        block(0, 655 - offset, m["parcel"], 324)
        text(0, 601, "Bytový dům   ·   " + n(r["area"], 1) + " m²", 10, True)
        if self.photo:
            c.drawImage(
                str(self.photo), 335, 590, 154, 83, preserveAspectRatio=True, anchor="c"
            )
        c.setStrokeColor(colors.HexColor("#cddbe7"))
        c.line(0, 577, 490, 577)
        text(0, 554, "Primární energie", 14, True)
        text(0, 538, "z neobnovitelných zdrojů", 12)
        text(0, 520, "Horní hranice tříd v kWh/(m²·rok)", 8)
        labels = [
            "Mimořádně úsporná",
            "Velmi úsporná",
            "Úsporná",
            "Méně úsporná",
            "Nehospodárná",
            "Velmi nehospodárná",
            "Mimořádně nehospodárná",
        ]
        for i, (letter, color, label) in enumerate(
            zip("ABCDEFG", CLASS_COLORS, labels, strict=True)
        ):
            y = 477 - i * 40
            w = 136 + i * 5
            path = c.beginPath()
            path.moveTo(0, y)
            path.lineTo(w - 10, y)
            path.lineTo(w, y + 16)
            path.lineTo(w - 10, y + 32)
            path.lineTo(0, y + 32)
            path.close()
            c.setFillColor(colors.HexColor(color))
            c.drawPath(path, stroke=0, fill=1)
            text(6, y + 11, letter, 15, True)
            text(26, y + 19, label, 7, True)
            if i < 6:
                text(26, y + 6, "do " + n(r["primary_limits"][i], 1), 8)
            if letter == r["energy_class"]:
                c.setLineWidth(1.0)
                c.setStrokeColor(colors.HexColor("#16334e"))
                c.roundRect(174, y, 53, 32, 4, stroke=1, fill=0)
                text(181, y + 18, letter, 12, True)
                text(181, y + 6, n(r["primary_per_m2"], 2), 8)
        c.setStrokeColor(colors.HexColor("#cddbe7"))
        c.line(238, 151, 238, 558)
        text(250, 554, "Rozdělení dodané energie", 12, True)
        total = r["annual_delivered_kwh"]
        y = 531
        compact = sum(v > 0 for v in r["carriers_kwh"].values()) > 2
        for key, v in r["carriers_kwh"].items():
            if v > 0:
                amount = n(v / 1000, 2) + " MWh/rok  ·  " + n(v / total * 100, 1) + " %"
                if compact:
                    text(250, y, ENERGY.get(key, key)[:32], 7)
                    text(385, y, amount, 7)
                    y -= 15
                else:
                    text(250, y, ENERGY.get(key, key), 9)
                    text(250, y - 13, amount, 8)
                    y -= 35
        text(250, 442, "Ukazatele energetické náročnosti", 11, True)
        metrics = [
            ("mean_u", "Průměrný součinitel prostupu tepla"),
            ("heating_need", "Potřeba tepla na vytápění"),
            ("delivered", "Celková dodaná energie"),
        ] + [
            (k, USES[k])
            for k in (
                "heating",
                "cooling",
                "ventilation",
                "humidity",
                "dhw",
                "lighting",
            )
        ]
        text(250, 426, "Energie v kWh/(m²·rok), součinitel U ve W/(m²·K)", 7.5)
        for i, (key, label) in enumerate(metrics):
            row = r["classifications"].get(
                key,
                {
                    "actual": r["annual_heating_need_kwh"] / r["area"],
                    "energy_class": None,
                },
            )
            y = 406 - 27 * i
            text(250, y, label, 8.5)
            val = row["actual"]
            text(419, y, n(val, 2) if val else "—", 9)
            if row["energy_class"]:
                grade = row["energy_class"]
                c.setFillColor(colors.HexColor(CLASS_COLORS["ABCDEFG".index(grade)]))
                c.roundRect(468, y - 4, 19, 17, 3, stroke=0, fill=1)
                text(473, y, grade, 10, True)
        text(
            0,
            214,
            f"Výsledná třída {r['energy_class']}  ·  {n(r['primary_per_m2'], 2)} kWh/(m²·rok)",
            10,
            True,
        )
        text(0, 197, "Požadavek vyhlášky na energetickou náročnost", 8)
        text(0, 178, "Není stanoven", 12, True)
        c.setStrokeColor(colors.HexColor("#cddbe7"))
        c.line(0, 143, 490, 143)
        text(0, 123, "Údaje pro vydání průkazu", 11, True)
        for j, label in enumerate(
            [
                "Energetický specialista a číslo oprávnění",
                "Evidenční číslo ENEX a kontakt",
                "Datum vyhotovení a platnost",
                "Podpis specialisty",
            ]
        ):
            y = 100 - j * 23
            text(0, y, label, 9)
            c.line(207, y, 489, y)


def create(path, values, r, *, photo=None, sources=()):
    for name, file in (("Rebuild", "Arial.ttf"), ("RebuildBold", "Arial Bold.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont(name, str(Path("/System/Library/Fonts/Supplemental") / file))
            )
    styles = {
        key: ParagraphStyle(
            key,
            fontName=font,
            fontSize=size,
            leading=leading,
            textColor=colors.HexColor("#142d42"),
            spaceAfter=after,
        )
        for key, font, size, leading, after in [
            ("heading", "RebuildBold", 18, 22, 12),
            ("sub", "RebuildBold", 12, 16, 6),
            ("body", "Rebuild", 10, 14, 7),
            ("cell", "Rebuild", 8.5, 11, 0),
        ]
    }

    def p(value, style="body"):
        return Paragraph(escape(str(value)), styles[style])

    story = []

    def section(title):
        story.extend([PageBreak(), p(title, "heading")])

    def sub(title):
        story.append(p(title, "sub"))

    def body(value):
        story.append(p(value))

    def table(headers, rows, widths):
        t = Table(
            [[p(x, "cell") for x in row] for row in [headers, *rows]],
            colWidths=widths,
            repeatRows=1,
            hAlign="LEFT",
        )
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf1fa")),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.35, colors.HexColor("#dce4ef")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.extend([t, Spacer(1, 10)])

    area = r["area"]
    schedule = r["elements"]
    a = r["assumptions"]
    opt = r["options"]
    details = opt.get("surface_inputs", [])
    cls = r["classifications"]
    ref = r["classification_reference"]
    ex = r["existing_reference"]
    carriers = [k for k, v in r["carriers_kwh"].items() if v > 0]
    vent = opt.get("vent_mode", "natural")
    cold = opt.get("cooling_mode") == "yes"
    pv = opt.get("pv_mode") == "yes"
    uses = (
        list(SERVICES[:3])
        + (["cooling"] if cold else [])
        + (["ventilation"] if vent != "natural" else [])
    )
    heat_source = tzb.SOURCES[opt.get("heating_source", schedule["carrier"])]
    hot_source = tzb.SOURCES[
        opt.get("dhw_source", opt.get("dhw_carrier", schedule["carrier"]))
    ]
    power = r.get("electricity_balance_kwh", {})
    primary = cls["nonrenewable_primary"]
    story.append(
        Graphic(
            r,
            dict(street=values["identity.address"], parcel=values["identity.parcel"]),
            photo,
        )
    )
    section("A  Identifikační údaje")
    sub(values["identity.address"])
    body(values["identity.period"])
    table(
        ["Údaj", "Hodnota"],
        [
            ["Katastr a pozemek", values["identity.parcel"]],
            [
                "Účel a datum posouzení",
                contract.PURPOSE[values["purpose.reason"]]
                + " · "
                + values["purpose.date"],
            ],
            [
                "Památková ochrana",
                contract.INDEX["identity.heritage"]["choices"].get(
                    values["identity.heritage"], values["identity.heritage"]
                ),
            ],
            ["Typ budovy a užívání", values["zones.uses"]],
            ["Počet bytů", values["zones.flats"]],
            ["Energeticky vztažná plocha", n(area) + " m²"],
            ["Vnější objem", n(values["geometry.volume"]) + " m³"],
            ["Plocha obálky", n(schedule["envelope_area"]) + " m²"],
            [
                "Objemový faktor tvaru A/V",
                n(schedule["envelope_area"] / values["geometry.volume"], 2) + " m⁻¹",
            ],
            ["Profil užívání", "MPO ENB2023 · Obyt1 · jedna obytná zóna · 20 °C"],
        ],
        [166, 326],
    )
    sub("Budova a technické systémy")
    body(
        "Plochá střecha a podlaha na zemině. Čisté plochy obvodových stěn, oken a dveří podle světových stran jsou uvedeny v části F."
    )
    body(values["heating.equipment"])
    body(
        tzb.VENT[vent]
        + ". Centrální příprava teplé vody. "
        + ("Elektrické chlazení." if cold else "Bez technického chlazení.")
        + (" Instalovaná fotovoltaika." if pv else "")
        + " Bez úpravy vlhkosti."
    )
    sub("Plochy svislých fasád")
    frows = [
        [DIRECTIONS[f["direction"]]]
        + [n(f[k], 1) for k in ("wall", "window", "door", "gross")]
        for f in r["facades"]
    ]
    totals = [
        n(sum(f[k] for f in r["facades"]), 1)
        for k in ("wall", "window", "door", "gross")
    ]
    table(
        ["Fasáda", "Stěny bez otvorů", "Okna", "Dveře", "Celkem v m²"],
        frows + [["Součet"] + totals],
        [82, 122, 87, 87, 114],
    )
    for key, title, book in [
        ("B", "Celková dodaná energie", r["carrier_uses"]),
        ("C", "Primární energie z neobnovitelných zdrojů", r["primary_carrier_uses"]),
    ]:
        section(f"{key}  {title}")
        sub(
            f"{n(r['delivered_per_m2'] if key == 'B' else r['primary_per_m2'], 2)} kWh/(m²·rok)"
        )
        rows = []
        for c in carriers:
            line = [ENERGY.get(c, c)]
            if key == "C":
                line.append(n(r["carrier_factors"][c], 1))
            rows.append(
                line
                + [n(book[c][k] / 1000, 2) for k in uses]
                + [n(sum(book[c].values()) / 1000, 2)]
            )
        table(
            ["Energonositel"]
            + (["Faktor"] if key == "C" else [])
            + [USES[k] for k in uses]
            + ["Celkem"],
            rows,
            [124]
            + ([42] if key == "C" else [])
            + [(326 if key == "C" else 368) / (len(uses) + 1)] * (len(uses) + 1),
        )
        body(
            "Hodnoty jsou v MWh/rok. Pomocná elektřina je zahrnuta u příslušného účelu spotřeby."
        )
        use_mwh = {k: sum(book[c][k] for c in carriers) / 1000 for k in uses}
        story.append(
            ClientPiePair(
                {c: sum(book[c].values()) / 1000 for c in carriers},
                use_mwh,
                490,
                ["Podíl podle energonositele", "Podíl podle účelu užití"],
            )
        )
        table(
            ["Účel", "MWh/rok", "kWh/(m²·rok)", "Podíl"],
            [
                [
                    USES[k],
                    n(x, 2),
                    n(x * 1000 / area, 2),
                    n(100 * x / sum(use_mwh.values()), 1) + " %"
                    if sum(use_mwh.values())
                    else "—",
                ]
                for k, x in use_mwh.items()
            ]
            + [
                [
                    "Celkem",
                    n(sum(use_mwh.values()), 2),
                    n(sum(use_mwh.values()) * 1000 / area, 2),
                    "100 %",
                ]
            ],
            [165, 107, 115, 105],
        )
        if key == "C":
            body(
                f"Klasifikační reference vychází na {n(primary['reference'], 2)} kWh/(m²·rok). Její výpočet používá faktory podle účelu spotřeby a snížení o {n(ref['primary']['reduction_percent'], 2)} %. Poměr hodnocené a referenční hodnoty je {n(primary['ratio'], 3)}. Výsledná třída je {r['energy_class']}."
            )
        elif pv:
            body(
                f"FVE vyrobí {n(power['pv_kwh'] / 1000, 2)} MWh/rok. Technické systémy využijí {n(power['onsite_regulated_kwh'] / 1000, 2)} MWh/rok. Přetoky bez kreditu činí {n(power['export_kwh'] / 1000, 2)} MWh/rok."
            )
        else:
            body("V hodnoceném stavu není instalovaná fotovoltaika.")
    section("D  Roční průběh dodané energie")
    months = [
        dict(
            month=x["month"],
            carriers={k: x["carriers"][k] / 1000 for k in carriers},
            end_uses={k: x["end_uses"][k] / 1000 for k in uses},
        )
        for x in r["monthly"]
    ]
    story.extend(
        [
            ClientMonthlyChart(
                months, "carriers", 485, "Dodaná energie podle energonositelů"
            ),
            ClientMonthlyChart(months, "end_uses", 485, "Dodaná energie podle účelů"),
        ]
    )
    compact = {
        "electricity": "Síť",
        "ambient": "Okolí",
        "onsite_solar": "FVE",
        "district_efficient_other": "SZTE",
        "district_other": "Teplo",
        "district_renewable_over_80": "SZTE OZE",
        "gas": "Plyn",
        "fuel_oil": "Olej",
        "coal": "Uhlí",
        "lpg": "LPG",
    }
    labels = {
        "dhw": "TV",
        "lighting": "Světla",
        "ventilation": "VZT",
        "cooling": "Chlad",
        "heating": "Teplo ÚT",
    }
    table(
        ["Měsíc"]
        + [compact.get(k, ENERGY.get(k, k)) for k in carriers]
        + [labels[k] for k in uses]
        + ["Celkem"],
        [
            [m["month"]]
            + [n(x, 2) for x in m["carriers"].values()]
            + [n(x, 2) for x in m["end_uses"].values()]
            + [n(sum(m["carriers"].values()), 2)]
            for m in months
        ],
        [40]
        + [452 / (len(carriers) + len(uses) + 1)] * (len(carriers) + len(uses) + 1),
    )
    body(
        "Měsíční údaje jsou v MWh. První sloupce ukazují energonositele, další účely spotřeby. Roční součty vycházejí z nezaokrouhlených hodinových hodnot."
    )
    section("E  Bilance tepelných toků")
    b = r["heating_balance"]
    table(
        ["Režim vytápění", "MWh/rok"],
        [
            [s, n(b[k] / 1000, 2)]
            for s, k in [
                ("Ztráty obálkou včetně akumulace", "envelope_kwh"),
                ("Ztráty větráním", "ventilation_kwh"),
                ("Ztráty netěsnostmi", "infiltration_kwh"),
                ("Využitelné zisky ze slunce", "solar_useful_kwh"),
                ("Využitelné zisky od lidí", "people_useful_kwh"),
                ("Využitelné zisky z osvětlení a spotřebičů", "technology_useful_kwh"),
                ("Roční potřeba tepla na vytápění", "heating_kwh"),
            ]
        ],
        [355, 137],
    )
    body(b["method"])
    body(
        f"Měrná potřeba tepla na vytápění činí {n(b['heating_kwh'] / area, 2)} kWh/(m²·rok)."
        + (
            f" Měrná potřeba chladu činí {n(r['annual_cooling_need_kwh'] / area, 2)} kWh/(m²·rok)."
            if cold
            else " V hodnoceném objektu se aktivně nechladí."
        )
    )
    section("F  Obálka budovy")
    body(
        "Souhrnné plochy výplní podle směru a typu. Dveře jsou samostatnou položkou. U stěn jsou v tabulce čisté plochy po odečtení otvorů."
    )
    table(
        [
            "Konstrukce",
            "Směr",
            "Plocha v m²",
            "Skutečné U",
            "Základní Uₙ",
            "Klasifikační Uᵣ",
        ],
        [
            [
                (KINDS[e["kind"]] + " · " + details[i]["name"])
                if details
                else KINDS[e["kind"]],
                DIRECTIONS[e["orientation"]],
                n(e["area"]),
                n(e["u"], 3),
                n(UN[e["kind"]], 2),
                n(ur, 3),
            ]
            for i, (e, ur) in enumerate(
                zip(schedule["elements"], ref["u"], strict=True)
            )
        ],
        [102, 44, 76, 86, 87, 97],
    )
    body(
        f"Jednotka U je W/(m²·K). Přirážka na tepelné vazby {n(schedule['bridge_delta_u'], 3)} W/(m²·K). Průměrné U obálky {n(r['mean_u'], 3)} W/(m²·K). Zemní deska používá obvod {n(r['perimeter_m'], 2)} m."
    )
    windows = [p for p in details if "glazing_g" in p]
    if windows:
        sub("Vlastnosti jednotlivých oken")
        table(
            ["Označení", "Azimut", "g", "Podíl skla", "Korekce", "Stínění", "Clona"],
            [
                [
                    p["name"],
                    n(p["azimuth_deg"], 2) + "°",
                    *[
                        n(p[k], 3)
                        for k in (
                            "glazing_g",
                            "glazed_fraction",
                            "incidence_factor",
                            "fixed_shading",
                            "blind_factor",
                        )
                    ],
                ]
                for p in windows
            ],
            [115, 62, 54, 70, 65, 66, 60],
        )
        body(
            "Azimut se měří od severu po směru hodinových ručiček. Korekce propustnosti skla je bezrozměrná. Stínění vyjadřuje účinek okolí, clona udává propustnost při zatažení. Hodnota 1 značí průchod bez omezení."
        )
    if opt.get("bridges"):
        sub("Tepelné vazby")
        table(
            ["Vazba", "Délka / počet", "Ψ nebo χ", "H [W/K]"],
            [
                [
                    b["name"],
                    n(b["quantity"], 2) + (" m" if b["kind"] == "linear" else " ks"),
                    n(b["factor"], 4),
                    n(b["conductance"], 3),
                ]
                for b in opt["bridges"]
            ],
            [185, 110, 100, 97],
        )
    section("G  Technické systémy budovy")
    table(
        ["Systém", "Parametr", "Hodnota"],
        [
            ["Vytápění", "První zdroj", heat_source],
            [
                "Vytápění",
                "Výroba / rozvod / sdílení",
                (
                    "COP " + n(opt["heating_cop"], 2)
                    if "heating_cop" in opt
                    else n(schedule["heating_generation_pct"], 1) + " %"
                )
                + " / "
                + n(schedule["heating_distribution_pct"], 1)
                + " % / "
                + n(schedule["heating_emission_pct"], 1)
                + " %",
            ],
            ["Teplá voda", "Zdroj", hot_source],
            [
                "Teplá voda",
                "Výroba / distribuce",
                (
                    "COP " + n(opt["dhw_cop"], 2)
                    if "dhw_cop" in opt
                    else n(schedule["dhw_generation_pct"], 1) + " %"
                )
                + " / "
                + (
                    "podle ztrát potrubí a zásobníku"
                    if opt.get("actual_dhw_losses")
                    else n(schedule["dhw_distribution_pct"], 1) + " %"
                ),
            ],
            ["Teplá voda", "Objem za rok", n(schedule["water_m3_year"], 2) + " m³"],
            [
                "Teplá voda",
                "Energonositel",
                ENERGY.get(
                    opt.get("dhw_carrier", schedule["carrier"]),
                    opt.get("dhw_carrier", schedule["carrier"]),
                ),
            ],
            [
                "Osvětlení",
                ("První část · " if opt.get("lighting_parts") else "")
                + "Osvětlená plocha / osvětlenost",
                n(schedule["lit_area"], 2)
                + " m² / "
                + n(schedule["illuminance_lx"], 0)
                + " lx",
            ],
            [
                "Osvětlení",
                "Činitel zdroje, řízení, údržby a denního světla",
                " / ".join(
                    n(schedule["light_" + k + "_factor"], 2)
                    for k in ["type", "control", "maintenance", "daylight"]
                ),
            ],
            ["Větrání", "Provoz", tzb.VENT[vent]],
            *(
                [
                    [
                        "Větrání",
                        "Průtok / SFP na ventilátor",
                        (
                            n(opt["vent_flow"]) + " m³/h"
                            if "vent_flow" in opt
                            else "Profil Obyt1"
                        )
                        + " / "
                        + n(opt["vent_sfp"], 0)
                        + " W·s/m³",
                    ],
                    [
                        "Větrání",
                        "Rekuperace / elektřina",
                        n(opt.get("vent_recovery", 0))
                        + " % / "
                        + n(r["end_uses_kwh"]["ventilation"] / 1000, 2)
                        + " MWh/rok",
                    ],
                ]
                if vent != "natural"
                else []
            ),
            [
                "Chlazení",
                "Výkon / teplota / EER",
                (
                    n(opt["cooling_capacity_kw"])
                    + " kW / "
                    + n(opt["cooling_setpoint_c"])
                    + " °C / "
                    + n(opt["cooling_eer"], 2)
                )
                if cold
                else "Bez chlazení",
            ],
            *(
                [
                    [
                        "Chlazení",
                        "Rozvod / sdílení / elektřina",
                        n(opt["cooling_distribution"], 2)
                        + " / "
                        + n(opt["cooling_emission"], 2)
                        + " / "
                        + n(r["end_uses_kwh"]["cooling"] / 1000, 2)
                        + " MWh/rok",
                    ]
                ]
                if cold
                else []
            ),
            *(
                [
                    [
                        "Fotovoltaika",
                        "Panely / střídač / poměr PR",
                        n(opt["installed_pv_kwp"])
                        + " kWp / "
                        + n(opt["installed_pv_inverter"])
                        + " kW / "
                        + n(opt["installed_pv_ratio"], 2),
                    ],
                    [
                        "Fotovoltaika",
                        "Sklon / azimut",
                        n(opt["installed_pv_tilt"])
                        + "° / "
                        + n(opt["installed_pv_azimuth"])
                        + "°",
                    ],
                ]
                if pv
                else []
            ),
            *(
                [
                    [
                        "Baterie",
                        "Kapacita / výkon / ztráty",
                        n(opt["battery_kwh"])
                        + " kWh / "
                        + n(opt["battery_kw"])
                        + " kW / "
                        + n(power["battery_loss_kwh"])
                        + " kWh/rok",
                    ]
                ]
                if opt.get("battery_mode") == "yes"
                else []
            ),
        ],
        [106, 175, 211],
    )
    if r.get("heating_sources"):
        sub(
            "Zdroje vytápění · "
            + (
                "přednost prvního zdroje"
                if opt["source_mode"] == "priority"
                else "souběžný provoz"
            )
        )
        table(
            ["Zdroj", "Výkon", "Účinnost / COP", "Dodané teplo za rok"],
            [
                [
                    tzb.SOURCES[opt[key]],
                    n(opt[kw]) + " kW",
                    (
                        "COP " + n(row["performance"], 2)
                        if row["kind"] == "heat_pump"
                        else n(100 * row["performance"]) + " %"
                    ),
                    n(row["useful_output_kwh"] / 1000, 2) + " MWh",
                ]
                for row, (key, kw) in zip(
                    r["heating_sources"],
                    [("heating_source", "primary_kw"), ("backup_carrier", "backup_kw")],
                    strict=True,
                )
            ],
            [155, 85, 110, 142],
        )
    if opt.get("lighting_parts"):
        sub("Další osvětlované části")
        table(
            ["Část", "Plocha [m²]", "Osvětlenost [lx]", "Příkon [W/(m²·lx)]"],
            [
                [
                    p["name"],
                    n(p["lit_area"], 2),
                    n(p["illuminance_lx"], 1),
                    n(p["lighting_w_m2_lx"], 4),
                ]
                for p in opt["lighting_parts"]
            ],
            [155, 97, 105, 135],
        )
    if "service_input_kwh" in r:
        sub("Roční bilance zařízení")
        table(
            ["Veličina", "MWh/rok"],
            [
                [
                    "Potřeba tepla na vytápění",
                    n(r["annual_heating_need_kwh"] / 1000, 2),
                ],
                [
                    "Vstupní energie zdroje pro vytápění",
                    n(r["service_input_kwh"]["heating"] / 1000, 2),
                ],
                [
                    "Užitečné teplo na přípravu teplé vody",
                    n(r["useful_dhw_kwh"] / 1000, 2),
                ],
                [
                    "Vstupní energie zdroje pro teplou vodu",
                    n(r["service_input_kwh"]["dhw"] / 1000, 2),
                ],
                [
                    "Pomocná elektřina soustav",
                    n(r["service_input_kwh"]["auxiliary"] / 1000, 2),
                ],
            ],
            [360, 132],
        )
    if values.get("heating.network"):
        body(values["heating.network"])
    body(values["dhw.details"])
    section("H  Doporučená opatření a alternativní systémy")
    bridge_note = r.get("automatic", {}).get("bridges.details", {})
    if bridge_note.get("kind") == "estimate":
        body("Tepelné vazby – " + bridge_note["reason"])
    body(values["alternatives.options"])
    body(values["alternatives.measures"])
    variant = r["recommended"]
    if variant:
        sub("Vyčíslená varianta")
        if variant.get("envelope_targets"):
            labels={"wall":"stěny","ground":"podlaha","roof":"střecha","window":"okna","door":"dveře"}
            targets=", ".join(f"{labels[k]} {n(u,2)}" for k,u in variant["envelope_targets"].items())
            body("Modelový přepočet obálky pro U ve W/(m²·K) – " + targets +
                 ". Mění se pouze horší konstrukce. Geometrie a prostup sluneční energie zůstávají stejné.")
        if variant.get("model_recovery"):
            body(f"Součástí modelu je také vyvážené větrání s rekuperací {n(100*variant['model_recovery'],0)} % a dvěma ventilátory po {n(opt['fan_sfp_each'],0)} W·s/m³. Instalaci a prostor pro rozvody je nutné ověřit.")
        if variant.get("model_recovery") or variant.get("envelope_targets"):
            body("Výpočet zachycuje jen uvedenou variantu. Další návrhy nejsou v úspoře zahrnuty.")
        if opt["recovery"]:
            body(
                f"Vyvážené větrání se zpětným získáváním tepla. Modelová účinnost {n(100 * opt['recovery'], 0)} %, dva ventilátory po {n(opt['fan_sfp_each'], 0)} W·s/m³. Netěsnostmi nadále proudí venkovní vzduch."
            )
        if opt["pv_kwp"]:
            body(
                f"Fotovoltaika {n(opt['pv_kwp'])} kWp, azimut {n(opt['pv_azimuth_deg'], 0)}°, sklon {n(opt['pv_tilt_deg'], 0)}°, výkonový poměr {n(opt['pv_performance_ratio'], 2)}. Výroba {n(variant['pv_generation_kwh'] / 1000, 2)} MWh/rok. Započtena hodinová spotřeba zařízení budovy, bez baterie a kreditu za přetoky."
            )
        dhw_need = (
            schedule["water_m3_year"]
            * (a["hot_water_c"] - a["cold_water_c"])
            * 4180
            / 3600
        )
        lines = []
        for key, label in (
            ("annual_heating_need_kwh", "Potřeba vytápění, chlazení a TV"),
            ("annual_delivered_kwh", "Celková dodaná energie"),
            ("annual_primary_kwh", "Neobnovitelná primární energie"),
        ):
            extra = dhw_need if key == "annual_heating_need_kwh" else 0
            x, y = r[key] + extra, variant[key] + extra
            if key == "annual_heating_need_kwh":
                x += r.get("annual_cooling_need_kwh", 0)
                y += variant.get("annual_cooling_need_kwh", 0)
            lines.append(
                [
                    label,
                    n(x / area, 2),
                    n(y / area, 2),
                    n((x - y) / area, 2),
                    n((x - y) / 1000, 2),
                ]
            )
        table(
            ["Ukazatel", "Dnes", "Po opatření", "Úspora", "MWh úspory"],
            lines,
            [172, 75, 84, 76, 85],
        )
        body(
            f"Měrné hodnoty jsou v kWh/(m²·rok). Třída dnes {r['energy_class']}, po modelovaných opatřeních {variant['energy_class']}."
        )
    elif r.get("automatic", {}).get("alternatives.measures"):
        if not (r["energy_class"]=="A" and r["classifications"]["delivered"]["energy_class"]=="A"):
            body("Pro další přepočet chybí parametry navrhovaných technologií. Roční úsporu neuvádíme.")
    else:
        body("Kvantifikovatelná varianta nebyla rozpoznána. Návrh opatření musí v tomto případě ověřit specialista.")
    section("I  Přehled plnění závazných požadavků")
    body(
        "Dokončená budova je posuzována ve stávajícím stavu. Závazný požadavek na stavební změnu se pro tento účel nestanoví."
    )
    table(
        [
            "Ukazatel",
            "Hodnocená budova",
            "Reference dokončené budovy",
            "Klasifikační reference",
        ],
        [
            [
                "Průměrné U [W/(m²·K)]",
                n(r["mean_u"], 3),
                n(ex["mean_u"], 3),
                n(ref["mean_u"], 3),
            ],
            [
                "Dodaná energie",
                n(r["delivered_per_m2"], 2),
                n(ex["annual_delivered_kwh"] / area, 2),
                n(ref["annual_delivered_kwh"] / area, 2),
            ],
            [
                "Primární energie",
                n(r["primary_per_m2"], 2),
                n(ex["primary"]["nonrenewable_primary_reference_kwh"] / area, 2),
                n(primary["reference"], 2),
            ],
        ],
        [151, 107, 119, 115],
    )
    body(
        "Energetické ukazatele jsou v kWh/(m²·rok). Pro stupnici A–G je samostatně vypočtena referenční budova podle § 9 odst. 6 vyhlášky 264/2020 Sb."
    )
    sub("Výsledky klasifikace")
    table(
        ["Ukazatel", "Hodnocená", "Klasifikační reference", "Třída"],
        [
            [
                label,
                n(cls[k]["actual"], 3 if k == "mean_u" else 2),
                n(cls[k]["reference"], 3 if k == "mean_u" else 2),
                cls[k]["energy_class"] or "—",
            ]
            for k, label in [
                ("nonrenewable_primary", "Neobnovitelná primární energie"),
                ("delivered", "Celková dodaná energie"),
                ("mean_u", "Průměrné U obálky"),
            ]
            + [(k, USES[k]) for k in SERVICES]
        ],
        [180, 96, 132, 84],
    )
    section("J  Ostatní údaje")
    sub("Výpočetní metoda")
    body(
        f"{r['method']}. Hodinový výpočet jedné zóny podle postupu EPB Center, podlaha na zemině dle ISO 13370. Počítáno 8 760 hodin po rozběhu 744 hodin. Klima MPO ENB2023, model oslunění Perez. Referenční konstrukce dle {ref['standard']}, klasifikace podle vyhlášky č. 264/2020 Sb. ve znění č. 222/2024 Sb."
    )
    sub("Předpoklady použité při výpočtu")
    table(
        ["Veličina", "Použitá hodnota"],
        [
            [
                "Zasklení a stínění",
                "Jednotlivá okna a použité faktory jsou uvedeny v části F."
                if windows
                else f"g = {n(a['glazing_g'], 2)}, podíl skla {n(a['glazed_fraction'] * 100, 0)} %, optická korekce {n(a['incidence_factor'], 2)}, pevné stínění {n(a['fixed_shading'], 2)}",
            ],
            [
                "Větrání a objem vzduchu",
                f"Infiltrace {n(a['infiltration_ach'], 2)} h⁻¹. Objem vzduchu {n(opt['air_volume_m3'])} m³ "
                + (
                    "podle zadání."
                    if opt["air_volume_basis"] == "documented"
                    else f"z výšky {n(a['clear_height_m'], 2)} m a "
                    + (
                        "čisté"
                        if opt["floor_area_basis"] == "documented"
                        else "osvětlené"
                    )
                    + " plochy."
                ),
            ],
            [
                "Zemina a návrhová teplota",
                f"Vodivost {n(a['soil_lambda'])} W/(m·K), návrhová venkovní teplota {n(opt['design_outdoor_c'], 0)} °C.",
            ],
            [
                "Vytápění a TV",
                f"Čerpadlo {n(a['heating_auxiliary_w'], 0)} W. Voda {n(a['hot_water_c'], 0)}/{n(a['cold_water_c'], 0)} °C. "
                + (
                    "Ztráty TV podle zadaných rozměrů a měrných ztrát."
                    if opt.get("actual_dhw_losses")
                    else "Ztráty TV podle souhrnné účinnosti."
                ),
            ],
            [
                "Rozvod TV v referenci",
                opt["reference_dhw_basis"]
                + f" Délka {n(opt['reference_pipe_length_m'])} m, objem zásobníku {n(opt['reference_storage_l'], 0)} l.",
            ],
            [
                "Osvětlení",
                (
                    "Průměr zóny"
                    if opt["illuminance_basis"] == "zone_average"
                    else "Osvětlené místo"
                )
                + f" {n(schedule['illuminance_lx'])} lx, hodinový profil Obyt1. "
                + (
                    f"D = {n(opt['daylight_percent'])} % podle zadání."
                    if opt.get("daylight_percent") is not None
                    else f"Běžná okna na {n(opt['windowed_floor_fraction'] * 100, 1)} % plochy. Pracovní mez venku 5 000 lx (TNI 73 0327 dle DEKSOFT)."
                    if opt.get("windowed_floor_fraction") is not None
                    else "D neznámé. Použit uvedený korekční činitel bez odpočtu hodin pokrytých denním světlem."
                ),
            ],
        ],
        [156, 336],
    )
    if values.get("purpose.project") == "yes":
        body("Součást projektové dokumentace. " + values.get("purpose.designers", ""))
    else:
        body("Posouzení je samostatné, mimo projektovou dokumentaci stavebního záměru.")
    if sources:
        body("Podklady – " + ", ".join(sources) + ".")
    body(
        "Úplný soupis výměr, výpočtových předpokladů, faktorů neobnovitelné primární energie a měsíčních bilancí je přiložen ve strojově čitelném výpočtu. Poradenství pro vlastníka budovy poskytují střediska EKIS."
    )
    section("K  Energetický specialista")
    body(
        "Nepodepsaný návrh určený k odborné kontrole. Specialista při převzetí ověří vstupní předpoklady, úplnost protokolu a údaje pro vydání."
    )
    table(
        ["Údaj k vyplnění při převzetí", ""],
        [
            [k, "____________________________"]
            for k in [
                "Energetický specialista / obchodní firma",
                "Číslo oprávnění",
                "Určená osoba a číslo oprávnění",
                "Telefon a e-mail",
                "Evidenční číslo ENEX",
                "Datum vyhotovení",
                "Platnost do",
                "Podpis",
            ]
        ],
        [244, 248],
    )

    def footer(canvas, document):
        canvas.setFillColor(colors.HexColor("#2452a2"))
        canvas.setFont("RebuildBold", 9)
        canvas.drawString(45, 24, "PENB master")
        canvas.setFont("Rebuild", 8)
        canvas.drawRightString(550, 24, f"Nepodepsaný návrh  ·  {document.page}")

    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=42,
        rightMargin=42,
        topMargin=35,
        bottomMargin=37,
        title="PENB master – nepodepsaný průkaz",
        author="PENB master",
    )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
