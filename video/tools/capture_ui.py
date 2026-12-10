"""Capture the real UI of the CURRENT app for the film (start tools/app_copy.py first).

Writes brand/screens/<name>.png (1440x810 viewport, device scale 2) and the boxes of the elements the film
points at to brand/screens/boxes.json and film/boxes.js (viewport CSS px).
The app runs on its own data folder (http://127.0.0.1:8789), so nothing here can touch the user's projects.
1) demo:   empty -> three documents -> finished analysis -> the form prefilled from them -> catalogue pick
2) result: the same house calculated by the app, its PDF, and the what-if form changes (tools/house.py)
"""
import json
import sys

import pymupdf
from playwright.sync_api import sync_playwright

import house as H
from common import BRAND, DATA

ids = json.loads((DATA / "app-copy.json").read_text(encoding="utf-8"))
APP = ids["url"]
OUT = BRAND / "screens"
boxes = {}
bad = []


def codex(route):
    """This PC has no Codex CLI, so the app greys the analysis out. Show it as on a PC where Codex is signed in."""
    data = route.fetch().json()
    route.fulfill(json=dict(data, codex=True))


def shot(pg, name, marks=None):
    pg.mouse.move(1439, 809)
    pg.evaluate("document.activeElement && document.activeElement.blur()")
    pg.wait_for_timeout(500)
    pg.screenshot(path=OUT / f"{name}.png")
    out = {}
    for key, loc in (marks or {}).items():
        try:
            loc.first.wait_for(state="visible", timeout=3000)
            r = loc.first.evaluate("e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")
            out[key] = [round(v, 1) for v in r]
            if r[1] < 0 or r[1] + r[3] > 811:
                bad.append(f"{name}.{key} outside the view: {out[key]}")
        except Exception:
            bad.append(f"{name}.{key} not visible")
    boxes[name] = dict(size=[1440, 810], marks=out)
    print(name, out)


def scroll(pg, loc, top):
    loc.first.evaluate("(e, t) => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - t)", top)
    pg.wait_for_timeout(300)


def section(pg, name):
    pg.locator(".section-list button").filter(has_text=name).first.click()
    pg.wait_for_timeout(500)


def nav(pg, name):
    return pg.locator(".section-list button").filter(has_text=name)


def button(pg, name):
    return pg.get_by_role("button", name=name).or_(pg.get_by_role("link", name=name))


def by_label(pg, text):
    """Control bound to a <label for> (summary form) or wrapped by its label (surface editor)."""
    handle = pg.evaluate_handle("""t => { const all = [...document.querySelectorAll('label')].filter(l => l.offsetParent); const l = all.find(l => l.textContent.trim().startsWith(t)) || all.find(l => l.textContent.includes(t));
        return l && (l.htmlFor ? document.getElementById(l.htmlFor) : l.querySelector('input,select,textarea')); }""", text)
    el = handle.as_element()
    if not el:
        raise SystemExit(f"no field {text!r}; labels: " + " / ".join(x.split("\n")[0] for x in pg.locator("label").all_inner_texts()))
    key = "m" + str(abs(hash(text)) % 10**8)
    el.evaluate("(e, k) => e.dataset.mark = k", key)
    return pg.locator(f"[data-mark={key}]")


def demo(pg):
    def go(key):
        pg.goto(f"{APP}?projekt={ids[key]}&rezim=ai", wait_until="networkidle")
        pg.wait_for_timeout(900)

    go("empty")
    shot(pg, "ai-empty", dict(drop=pg.locator(".picker"), stepper=pg.locator(".step-list"), toggle=pg.locator(".mode-switch")))
    go("files")
    shot(pg, "ai-files", dict(process=button(pg, "Zpracovat podklady"), files=pg.locator(".tiles, .files-list"), stepper=pg.locator(".step-list")))
    go("done")
    shot(pg, "ai-done", dict(manual=button(pg, "Doplnit ručně"), known=pg.locator("details.known > summary"), stepper=pg.locator(".step-list"),
                             next=pg.get_by_text("Další otázka", exact=False)))
    # "Doplnit ručně": the manual form comes up prefilled from the documents
    button(pg, "Doplnit ručně").click(); pg.wait_for_timeout(1500)
    section(pg, "Zóna a geometrie")
    src = pg.locator("details.known").filter(has_text="Doložené údaje k tomuto oddílu").last
    zone = lambda: dict(area=by_label(pg, "Energeticky vztažná plocha"), volume=by_label(pg, "Vnější vytápěný objem"), flats=by_label(pg, "Počet bytů"),
                        perimeter=by_label(pg, "Exponovaný obvod"), sources=src.locator("summary").first, nav_steny=nav(pg, "Stěny"), nav_okna=nav(pg, "Okna a stínění"))
    scroll(pg, src, 222)
    shot(pg, "form-zona", zone())
    src.locator("summary").first.click(); pg.wait_for_timeout(300)
    inner = src.locator("details").filter(has_text="celková plocha")
    inner.locator("summary").first.click(); pg.wait_for_timeout(300)
    scroll(pg, src, 222)
    shot(pg, "form-zdroj", dict(sources=src.locator("summary").first, item=inner, link=inner.locator("a")))
    pg.evaluate("window.scrollTo(0, 0)")
    section(pg, "Okna a stínění")
    pick = pg.locator("select").filter(has_text=H.MISSING["name"]).first
    pick.select_option(index=[i for i, t in enumerate(pick.locator("option").all_inner_texts()) if H.MISSING["name"] in t][0])
    pg.wait_for_timeout(400)
    title = pg.locator("h2, h3").filter(has_text="Okna a stínění").last
    scroll(pg, title, 150)
    window = lambda: dict(u=by_label(pg, "U celého okna"), area=by_label(pg, "Čistá plocha"), row=pg.locator("select").filter(has_text=H.MISSING["name"]),
                          catalog=title.locator("xpath=following::button[normalize-space(.)='Katalog'][1]"))
    shot(pg, "form-okna", window())
    window()["catalog"].first.click(); pg.wait_for_timeout(900)
    item = pg.locator("dialog[open]").get_by_text(H.CATALOG["label"], exact=True).first
    shot(pg, "katalog", dict(dialog=pg.locator("dialog[open]"), row=item))
    item.click(); pg.wait_for_timeout(1200)
    print("  U =", by_label(pg, "U celého okna").input_value())
    scroll(pg, title, 150)
    shot(pg, "form-okna-kat", dict(window(), calc=button(pg, "Vypracovat PENB")))


def hero(pg):
    open_ = lambda: (pg.goto(f"{APP}?projekt={ids['result']}&rezim=podklady", wait_until="networkidle"), pg.wait_for_timeout(1000))
    open_()
    row = lambda t: pg.locator("tr").filter(has_text=t)
    shot(pg, "result", dict(grade=pg.locator(".grade-overview"), badge=pg.locator(".grade-scale .selected"), delivered=row("Celková dodaná energie"),
                            primary=row("Neobnovitelná primární energie"), area=row("Energeticky vztažná plocha"),
                            download=button(pg, "Stáhnout návrh PENB"), edit=button(pg, "Upravit vstupy")))
    button(pg, "Upravit vstupy").click(); pg.wait_for_timeout(1200)
    calc = lambda: dict(calc=button(pg, "Přepočítat PENB"))
    section(pg, "Vytápění")
    at = lambda: (pg.evaluate("window.scrollTo(0, 300)"), pg.wait_for_timeout(300))
    at()
    shot(pg, "ed-heat", dict(source=by_label(pg, "Zdroj vytápění"), **calc()))
    by_label(pg, "Zdroj vytápění").select_option(label="Tepelné čerpadlo"); pg.wait_for_timeout(500)
    by_label(pg, "COP").fill(H.cs(H.HEAT_PUMP["heating_cop"]))
    at()
    shot(pg, "ed-heat-hp", dict(source=by_label(pg, "Zdroj vytápění"), cop=by_label(pg, "COP"), nav_pv=nav(pg, "Fotovoltaika a baterie"), **calc()))
    section(pg, "Teplá voda")
    by_label(pg, "COP").fill(H.cs(H.HEAT_PUMP["dhw_cop"]))
    section(pg, "Fotovoltaika a baterie")
    V = {k: H.cs(v) if isinstance(v, (int, float)) else v for k, v in H.PV_BATTERY.items()}
    by_label(pg, "Stávající FVE").select_option(label="Instalovaná fotovoltaika"); pg.wait_for_timeout(400)
    by_label(pg, "Výkon panelů").fill(V["installed_pv_kwp"]); by_label(pg, "Výkon střídače").fill(V["installed_pv_inverter"])
    by_label(pg, "Bateriové úložiště").select_option(label="S baterií"); pg.wait_for_timeout(400)
    labels = [t.split("\n")[0] for t in pg.locator(".m-field label").all_inner_texts()]
    cap = next(x for x in labels if "kWh" in x or "kapacita" in x.lower()).split("·")[0].strip()
    by_label(pg, cap).fill(V["battery_kwh"]); by_label(pg, "Nabíjecí a vybíjecí výkon").fill(V["battery_kw"])
    at()
    shot(pg, "ed-pv", dict(mode=by_label(pg, "Stávající FVE"), kwp=by_label(pg, "Výkon panelů"), battery=by_label(pg, "Bateriové úložiště"),
                           capacity=by_label(pg, cap), **calc()))


with sync_playwright() as p:
    b = p.chromium.launch()
    for part in (demo, hero):
        ctx = b.new_context(viewport=dict(width=1440, height=810), device_scale_factor=2, locale="cs-CZ", timezone_id="Europe/Prague")
        ctx.route("**/studio/catalog", codex)
        page = ctx.new_page()
        page.add_init_script("window.addEventListener('beforeunload', e => e.stopImmediatePropagation(), true)")
        part(page)
        ctx.close()
    b.close()

# the real generated PDF of the hero run (marks as fractions of the page)
pdf = pymupdf.open(f"{ids['data']}/studio/{ids['result']}/facades/{ids['run']}/penb.pdf")
print("PDF pages:", len(pdf))
for i in (0, 2, 3):
    pdf[i].get_pixmap(dpi=220).save(OUT / f"pdf-p{i + 1}.png")
page = pdf[0]
pw, ph = page.rect.width, page.rect.height
frac = lambda r: [round(r.x0 / pw, 4), round(r.y0 / ph, 4), round(r.width / pw, 4), round(r.height / ph, 4)]
boxes["pdf-p1"] = dict(size=[1, 1], marks=dict(
    g_class=frac(page.search_for("Výsledná třída")[0]),
    # "Údaje pro vydání průkazu": the empty fields the specialist fills and signs
    sign_block=[0.075, 0.745, 0.835, 0.137], enex_row=[0.075, 0.803, 0.835, 0.024], sign_row=[0.075, 0.858, 0.835, 0.024]))

used = {f"{k}.png" for k in boxes} | {"pdf-p3.png", "pdf-p4.png"}
for f in OUT.glob("*.png"):
    if f.name not in used:
        f.unlink(); print("removed old", f.name)
(OUT / "boxes.json").write_text(json.dumps(boxes, ensure_ascii=False, indent=1), encoding="utf-8")
(OUT.parents[1] / "film/boxes.js").write_text("window.BOXES = " + json.dumps(boxes, ensure_ascii=False) + ";\n", encoding="utf-8")
if bad:
    sys.exit("PROBLEMS:\n  " + "\n  ".join(bad))
