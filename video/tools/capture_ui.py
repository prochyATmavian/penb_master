"""Capture the real PENB master UI (running at http://127.0.0.1:8788) for the film.

Writes brand/screens/<name>.png at device scale 2 and brand/screens/boxes.json with the page-space
(CSS px, 1440-wide) boxes of the elements the film points at.
Read-only: every write request to the app is aborted, except the inputs preview (?preview=true),
which the server answers without saving. Form changes for the "what-if" shots stay in the browser and match tools/variants.py exactly.
"""
import json
import sys
from pathlib import Path

import pymupdf
from playwright.sync_api import sync_playwright

from common import BRAND, REPO

APP = "http://127.0.0.1:8788/"
HERO = "4a2499ff-82c9-4cf6-8660-264e3f64e8b4"
RUN = "bcaf9412-75a7-4cc5-9d97-d96f39d3ecd7"
OUT = BRAND / "screens"
OUT.mkdir(parents=True, exist_ok=True)
boxes = {}


def say(s):
    sys.stdout.buffer.write((str(s) + "\n").encode("utf-8"))


def guard(route):
    req = route.request
    if req.method != "GET" and "preview=true" not in req.url:
        say(f"  blocked {req.method} {req.url}")
        return route.abort()
    return route.continue_()


def box(pg, loc, full=True):
    loc = loc.first
    try:
        loc.wait_for(state="visible", timeout=4000)
    except Exception:
        say(f"  ! not visible: {loc}")
        return None
    # full-page shots: page coordinates; viewport shots: what is on screen (no scroll offset)
    b = loc.evaluate("(e, full) => { const r = e.getBoundingClientRect(); return [r.left + (full ? scrollX : 0), r.top + (full ? scrollY : 0), r.width, r.height]; }", full)
    return [round(v, 1) for v in b]


def shot(pg, name, marks, full=True):
    pg.wait_for_timeout(500)
    pg.screenshot(path=OUT / f"{name}.png", full_page=full)
    size = pg.evaluate("[document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
    boxes[name] = dict(size=size if full else [1440, 810], marks={k: box(pg, v, full) for k, v in marks.items()})
    say(f"{name}: {boxes[name]['size']}  marks={list(marks)}")


def field(pg, label):
    """The input/select that follows a form label with this text."""
    return pg.locator("label").filter(has_text=label).first.locator("input, select, textarea").first


def by_value(pg, text, mark):
    """Inputs bound by Vue have no value attribute: tag the first input whose value contains text."""
    pg.evaluate("([t, m]) => { const e = [...document.querySelectorAll('input')].find(i => i.value.includes(t)); if (e) e.dataset.mark = m; }", [text, mark])
    return pg.locator(f"[data-mark={mark}]")


def nav(pg, *names):
    """Boxes of the editor's section links (left column) and of the Přepočítat button."""
    keys = {"Zóna a geometrie": "nav_zona", "Obálka budovy": "nav_obalka", "Stěny": "nav_steny", "Vytápění": "nav_heat",
            "Větrání": "nav_vent", "Fotovoltaika a baterie": "nav_pv", "Teplá voda": "nav_dhw"}
    out = {keys[n]: pg.locator(".section-list").get_by_text(n, exact=True) for n in names}
    out["recalc"] = pg.get_by_role("button", name="Přepočítat PENB")
    return out


def section(pg, name):
    pg.locator(".section-list button").filter(has_text=name).first.click()
    pg.wait_for_timeout(600)


with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 810}, device_scale_factor=2)
    ctx.route("**/*", guard)
    pg = ctx.new_page()

    # 1 · new building, AI mode (empty upload step)
    pg.goto(APP, wait_until="networkidle"); pg.wait_for_timeout(800)
    shot(pg, "new-ai", dict(drop=pg.locator(".picker"), stepper=pg.locator(".step-list"),
                            toggle=pg.locator(".mode-switch"), title=pg.locator("#project-title"), process=pg.get_by_role("button", name="Zpracovat podklady")), full=False)

    # 2 · hero result
    pg.goto(f"{APP}?projekt={HERO}", wait_until="networkidle"); pg.wait_for_timeout(1000)
    row = lambda t: pg.locator("tr").filter(has_text=t)
    shot(pg, "result", dict(grade=pg.locator(".grade-overview"), table=pg.locator("table"),
                            delivered=row("Celková dodaná energie"), primary=row("Neobnovitelná primární energie"),
                            area=row("Energeticky vztažná plocha"), toggle=pg.locator(".mode-switch"),
                            manual=pg.get_by_role("button", name="Ručně"), download=pg.get_by_role("button", name="Stáhnout návrh PENB").or_(pg.get_by_role("link", name="Stáhnout návrh PENB")),
                            edit=pg.get_by_role("button", name="Upravit vstupy"), title=pg.locator("#project-title")))
    pg.get_by_text("Výpočtové podklady").click(); pg.wait_for_timeout(500)
    shot(pg, "result-files", dict(calc=pg.get_by_text("Hodinová bilance, reference a energetické třídy"),
                                  inputs=pg.get_by_text("Uzavřené vstupy výpočtu"),
                                  download=pg.get_by_role("button", name="Stáhnout návrh PENB").or_(pg.get_by_role("link", name="Stáhnout návrh PENB"))))

    # 3 · manual editor sections
    pg.get_by_role("button", name="Upravit vstupy").click(); pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(1000)
    shot(pg, "ed-budova", dict(address=field(pg, "Adresa budovy"), parcel=field(pg, "Katastrální území"),
                               nav=pg.locator(".section-list"), toggle=pg.locator(".mode-switch"),
                               preview=pg.get_by_role("button", name="Vstupy do výpočtu"),
                               **nav(pg, "Zóna a geometrie", "Obálka budovy", "Stěny", "Vytápění")))
    section(pg, "Zóna a geometrie")
    shot(pg, "ed-zona", dict(area=field(pg, "Energeticky vztažná plocha"), volume=field(pg, "Vnější vytápěný objem"),
                             perimeter=field(pg, "Exponovaný obvod")))
    section(pg, "Stěny")
    shot(pg, "ed-steny", dict(u=field(pg, "U · W/(m²·K)"), layers=pg.get_by_text("Vrstvy od interiéru"),
                              catalog=pg.get_by_role("button", name="Katalog"), mode=field(pg, "Součinitel prostupu tepla"),
                              brick=by_value(pg, "Zdivo", "brick"), eps=by_value(pg, "EPS 70F", "eps")))
    pg.get_by_role("button", name="Katalog").first.click(); pg.wait_for_timeout(900)
    shot(pg, "katalog", dict(dialog=pg.locator("dialog[open]"),
                             row=pg.get_by_text("Plná pálená cihla 450 mm + EPS 70F 160 mm").first), full=False)
    # pick the catalogue composition: the editor replaces the layers and recomputes U in the browser (nothing saved)
    pg.get_by_text("Plná pálená cihla 450 mm + EPS 70F 160 mm").first.click(); pg.wait_for_timeout(1200)
    say(f"  dialogs open: {pg.locator('dialog[open]').count()}, U = {field(pg, 'U · W/(m²·K)').input_value()}")
    shot(pg, "ed-steny-kat", dict(u=field(pg, "U · W/(m²·K)"), layers=pg.get_by_text("Vrstvy od interiéru"),
                                  catalog=pg.get_by_role("button", name="Katalog"), brick=by_value(pg, "Plná pálená", "brick2"),
                                  eps=by_value(pg, "EPS 70F", "eps2"), **nav(pg)))
    section(pg, "Vytápění")
    shot(pg, "ed-heat", dict(source=field(pg, "Zdroj vytápění"), desc=field(pg, "Popis zdroje"), **nav(pg, "Vytápění")))
    field(pg, "Zdroj vytápění").select_option(label="Tepelné čerpadlo"); pg.wait_for_timeout(500)
    say(" / ".join(t.split("\n")[0] for t in pg.locator("label.m-field").all_inner_texts()))
    try:
        field(pg, "COP").fill("3,4")
    except Exception as e:
        say(f"  no COP field: {e}")
    shot(pg, "ed-heat-hp", dict(source=field(pg, "Zdroj vytápění"), cop=field(pg, "COP"), **nav(pg, "Fotovoltaika a baterie")))
    section(pg, "Teplá voda")
    field(pg, "COP pro ohřev vody").fill("2,6")
    shot(pg, "ed-dhw-hp", dict(cop=field(pg, "COP pro ohřev vody")))
    section(pg, "Větrání")
    field(pg, "Způsob větrání").select_option(label="Rovnotlaké větrání"); pg.wait_for_timeout(500)
    say(" / ".join(t.split("\n")[0] for t in pg.locator("label.m-field").all_inner_texts()))
    try:
        field(pg, "Rekuperace").fill("80")
    except Exception as e:
        say(f"  no recovery field: {e}")
    shot(pg, "ed-vent", dict(mode=field(pg, "Způsob větrání"), recovery=field(pg, "Účinnost rekuperace"), **nav(pg)))
    section(pg, "Fotovoltaika a baterie")
    field(pg, "Stávající FVE").select_option(label="Instalovaná fotovoltaika"); pg.wait_for_timeout(500)
    field(pg, "Výkon panelů").fill("5,4"); field(pg, "Výkon střídače").fill("5")
    field(pg, "Bateriové úložiště").select_option(label="S baterií"); pg.wait_for_timeout(500)
    labels = [t.split("\n")[0] for t in pg.locator("label.m-field").all_inner_texts()]
    say(" / ".join(labels))
    cap = next((l for l in labels if "kapacita" in l.lower() or "kWh" in l), None)
    if cap:
        field(pg, cap).fill("10")
    field(pg, "Nabíjecí a vybíjecí výkon").fill("5")
    shot(pg, "ed-pv", dict(mode=field(pg, "Stávající FVE"), kwp=field(pg, "Výkon panelů"), battery=field(pg, "Bateriové úložiště"),
                           **({"capacity": field(pg, cap)} if cap else {}), **nav(pg, "Větrání")))

    # 4 · inputs preview (reload so the what-if edits are gone)
    pg.goto(f"{APP}?projekt={HERO}", wait_until="networkidle"); pg.wait_for_timeout(800)
    pg.get_by_role("button", name="Upravit vstupy").click(); pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(800)
    pg.get_by_role("button", name="Vstupy do výpočtu").click(); pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(2500)
    shot(pg, "vstupy", dict(tabs=pg.get_by_text("Hodinová data", exact=True).locator(".."), source=pg.locator("tr, .row, div").filter(has_text="Zdroj vytápění").last,
                            json=pg.get_by_role("button", name="Stáhnout vstupy JSON")))
    pg.get_by_text("Hodinová data", exact=True).click(); pg.wait_for_timeout(1500)
    shot(pg, "vstupy-hour", dict(tabs=pg.get_by_text("Hodinová data", exact=True).locator("..")))
    b.close()

# 5 · the real generated PDF (marks as fractions of the page)
pdf = pymupdf.open(REPO / f"penb-master/runtime/studio/{HERO}/facades/{RUN}/penb.pdf")
for i in (0, 2, 3):
    pdf[i].get_pixmap(dpi=220).save(OUT / f"pdf-p{i + 1}.png")
page = pdf[0]
pw, ph = page.rect.width, page.rect.height
frac = lambda r: [round(r.x0 / pw, 4), round(r.y0 / ph, 4), round(r.width / pw, 4), round(r.height / ph, 4)]
boxes["pdf-p1"] = dict(size=[1, 1], marks={"g_value": frac(page.search_for("257,81")[0]),
                                           "g_class": frac(page.search_for("Výsledná třída G")[0]),
                                           "address": frac(page.search_for("nám. Osvobození 213")[0]),
                                           # "Údaje pro vydání průkazu": the empty fields the specialist fills and signs
                                           "sign_block": [0.075, 0.745, 0.835, 0.137], "enex_row": [0.075, 0.803, 0.835, 0.024],
                                           "sign_row": [0.075, 0.858, 0.835, 0.024]})
say("pdf pages rendered")

(OUT / "boxes.json").write_text(json.dumps(boxes, ensure_ascii=False, indent=1), encoding="utf-8")
film = OUT.parents[1] / "film"
film.mkdir(exist_ok=True)
(film / "boxes.js").write_text("window.BOXES = " + json.dumps(boxes, ensure_ascii=False) + ";\n", encoding="utf-8")
