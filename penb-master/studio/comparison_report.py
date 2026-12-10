"""Render the explicitly limited, source-linked comparison separately from a legal PENB."""

from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak


def number(value, digits=1):
    return f"{value:,.{digits}f}".replace(",", "\u00a0").replace(".", ",")


def _font_path(bold=False):
    candidates = (
        [
            Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
            Path("C:/Windows/Fonts/arialbd.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ]
        if bold
        else [
            Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ]
    )
    return next((str(p) for p in candidates if p.is_file()), str(candidates[0]))


def create(path, values, result):
    for key, bold in [("PENB-Regular", False), ("PENB-Bold", True)]:
        if key not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(key, _font_path(bold)))
    blue = colors.HexColor("#184dbe")
    dark = colors.HexColor("#142943")
    line = colors.HexColor("#dce4ef")
    styles = {
        name: ParagraphStyle(
            name, fontName=font, fontSize=size, leading=leading, textColor=color, spaceAfter=after
        )
        for name, font, size, leading, color, after in [
            ("h1", "PENB-Bold", 22, 28, dark, 13),
            ("h2", "PENB-Bold", 13, 17, dark, 6),
            ("body", "PENB-Regular", 10, 15, dark, 8),
            ("small", "PENB-Regular", 8.5, 12, dark, 5),
        ]
    }

    def p(value, style="body"):
        return Paragraph(escape(str(value)), styles[style])

    def table(headers, rows, widths):
        allrows = [[p(c, "small") for c in r] for r in [headers, *rows]]
        t = Table(allrows, colWidths=[w * mm for w in widths], repeatRows=1, hAlign="LEFT")
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef4ff")),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.3, line),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        return t

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFillColor(blue)
        canvas.setFont("PENB-Bold", 10)
        canvas.drawString(20 * mm, 282 * mm, "PENB master")
        canvas.setFillColor(dark)
        canvas.setFont("PENB-Regular", 8)
        canvas.drawString(
            20 * mm, 12 * mm, "Pracovní energetické hodnocení • hodinový výpočet hodnocené budovy"
        )
        canvas.drawRightString(190 * mm, 12 * mm, str(document.page))
        canvas.restoreState()

    area = result["area"]
    uses = result["end_uses_kwh"]
    schedule = result["elements"]
    ass = result["assumptions"]
    items = [
        p("Pracovní energetické hodnocení", "h1"),
        p(values["identity.address"], "h2"),
        p(
            "Srovnávací výpočet stávající budovy. Plochy konstrukcí a parametry soustav pocházejí z vyplněného dotazníku. Nedoložené fyzikální vlastnosti nahrazují předpoklady uvedené na třetí straně. Dokument slouží k technickému porovnání. Úplný průkaz pro vydání vyžaduje samostatnou kontrolu jádra."
        ),
        p("Výsledek hodnocené budovy", "h2"),
        table(
            ["Ukazatel", "MWh/rok", "kWh/(m²·rok)"],
            [
                [l, number(v / 1000, 2), number(v / area, 2)]
                for l, v in [
                    ("Potřeba tepla na vytápění", result["annual_heating_need_kwh"]),
                    ("Celková dodaná energie", result["annual_delivered_kwh"]),
                    ("Neobnovitelná primární energie", result["annual_primary_kwh"]),
                ]
            ],
            [91, 35, 42],
        ),
        Spacer(1, 7 * mm),
        p("Dodaná energie podle využití", "h2"),
        table(
            ["Užití", "MWh/rok", "kWh/(m²·rok)"],
            [
                [l, number(uses[k] / 1000, 2), number(uses[k] / area, 2)]
                for k, l in [
                    ("heating", "Vytápění"),
                    ("dhw", "Příprava teplé vody"),
                    ("lighting", "Osvětlení"),
                ]
            ],
            [91, 35, 42],
        ),
        Spacer(1, 7 * mm),
        p("Rozsah hodnocení", "h2"),
        p(
            f"Jedna obytná zóna. Vztažná plocha {number(area)} m², vnější objem vytápěné budovy {number(values['geometry.volume'])} m³, počet bytů {values['zones.flats']}. Celoroční profil MPO Obyt1 a hodinová klimadata MPO ENB2023. Výsledek zahrnuje 8 760 hodin po 744 hodinách rozběhu modelu."
        ),
        p(
            "Klasifikační třídu srovnávací režim neurčuje. Vyžadovala by samostatný výpočet referenční budovy."
        ),
        PageBreak(),
        p("Obálka budovy", "h1"),
        p(
            "Zadané teplosměnné konstrukce. Plochy stěn jsou bez otvorů. Směry odpovídají skupinám v odpovědích."
        ),
    ]
    types = {
        "wall": "Vnější stěna",
        "roof": "Střecha",
        "ground": "Podlaha k zemině",
        "window": "Okno",
        "door": "Dveře",
    }
    az = dict(N="S", NE="SV", E="V", SE="JV", S="J", SW="JZ", W="Z", NW="SZ", horizontal="vodorovně")
    items.extend(
        [
            table(
                ["Konstrukce", "Orientace", "Plocha [m²]", "U [W/(m²·K)]"],
                [
                    [types[e["kind"]], az[e["orientation"]], number(e["area"]), number(e["u"], 3)]
                    for e in schedule["elements"]
                ],
                [51, 38, 38, 41],
            ),
            Spacer(1, 5 * mm),
            p(
                f"Celková uvedená plocha obálky {number(schedule['envelope_area'])} m². Přirážka na tepelné vazby {number(schedule['bridge_delta_u'], 3)} W/(m²·K).",
                "small",
            ),
            PageBreak(),
            p("Technické soustavy a předpoklady", "h1"),
            p("Vytápění a příprava teplé vody", "h2"),
            p(
                f"Centrální zásobování teplem. Účinnost předání zdroje, distribuce a sdílení tepla pro vytápění {number(schedule['heating_generation_pct'])} %, {number(schedule['heating_distribution_pct'])} % a {number(schedule['heating_emission_pct'])} %. Potřeba teplé vody {number(schedule['water_m3_year'], 2)} m³/rok, účinnosti zdroje a distribuce {number(schedule['dhw_generation_pct'])} % a {number(schedule['dhw_distribution_pct'])} %. Model používá obě sezónní účinnosti a rozvrh odběru MPO."
            ),
            p("Výslovné předpoklady tohoto scénáře", "h2"),
            p(
                f"Pro čistou podlahovou plochu používáme jako přiblížení osvětlenou plochu {number(schedule['lit_area'], 2)} m², světlou výšku {number(ass['clear_height_m'])} m a samostatnou infiltraci {number(ass['infiltration_ach'], 2)} h⁻¹ navíc k výměně vzduchu dle profilu. Plošné kapacity stěny, střechy a podlahy jsou {number(ass['wall_capacity_j_m2k'] / 1000, 0)}, {number(ass['roof_capacity_j_m2k'] / 1000, 0)} a {number(ass['floor_capacity_j_m2k'] / 1000, 0)} kJ/(m²·K). Vnitřní stropy a příčky nemají vlastní uzly."
            ),
            p(
                f"Solární propustnost zasklení {number(ass['glazing_g'], 2)}, prosklený podíl {number(ass['glazed_fraction'], 2)}, korekce úhlu dopadu {number(ass['incidence_factor'], 2)} a stínění {number(ass['fixed_shading'], 2)}. Orientace skupin jsou zaokrouhlené na osm světových stran. Izotropní okolí má odrazivost {number(ass['albedo'], 2)}."
            ),
            p(
                f"Model zemní desky používá obvod {number(result['perimeter_m'])} m, tloušťku vnější stěny {number(ass['wall_thickness_m'], 3)} m, vodivost zeminy {number(ass['soil_lambda'])} W/(m·K) a objemovou kapacitu {number(ass['soil_capacity'] / 1e6)} MJ/(m³·K). Okrajová izolace se samostatně nevyčísluje."
            ),
            p(
                f"Příprava vody z {number(ass['cold_water_c'], 0)} na {number(ass['hot_water_c'], 0)} °C. Samostatné čerpadlo vytápění {number(ass['heating_auxiliary_w'], 0)} W po dobu požadavku. Osvětlení vychází z {number(schedule['illuminance_lx'], 0)} lx, příkonu {number(ass['lighting_w_m2_lx'], 3)} W/(m²·lx) a hodinového profilu užívání."
            ),
            p("Opakovatelnost", "h2"),
            p(
                "Soubor hodinovy-vypocet.json obsahuje přesné parametry, otisky modelu a klimatu, energie podle účelů a měsíční výsledky.",
                "small",
            ),
        ]
    )
    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=24 * mm,
        bottomMargin=21 * mm,
        title="Pracovní energetické hodnocení – " + values["identity.address"],
    ).build(items, onFirstPage=footer, onLaterPages=footer)
