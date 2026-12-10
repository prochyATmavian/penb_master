"""Illustrative source documents for the AI-mode scenes (made for the video, labelled as such on screen).

Writes brand/docs/<name>.pdf (the "uploaded" files, their SHA-256 is real), a page image <name>.png,
and brand/docs/docs.json with the page boxes (fractions) of every value the AI "reads".
The quantities come from the app's anonymized example (tools/house.py), the drawing itself is a schematic. See facts.md.
"""
import hashlib
import json

import house as H
from playwright.sync_api import sync_playwright

from common import BRAND

OUT = BRAND / "docs"
OUT.mkdir(parents=True, exist_ok=True)

BASE = """<!doctype html><html lang="cs"><head><meta charset="utf-8"><style>
@font-face { font-family: Inter; src: url('../fonts/inter.woff2') format('woff2'); font-weight: 100 900; }
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: Inter, Arial, sans-serif; color: #111; background: #fff; }
.sheet { position: relative; overflow: hidden; background: #fff; }
.note { position: absolute; font-size: 11px; color: #9a9a9a; }
"""

PLAN = BASE + """
.sheet { width: 1587px; height: 1123px; border: 0; }
.frame { position: absolute; inset: 28px; border: 2px solid #111; }
svg { position: absolute; left: 60px; top: 70px; }
.t { position: absolute; font-size: 15px; }
.h { font-weight: 700; font-size: 20px; letter-spacing: .02em; }
table { border-collapse: collapse; font-size: 16px; }
td { border: 1.5px solid #111; padding: 7px 12px; }
td.n { text-align: right; font-variant-numeric: tabular-nums; }
.env { font-size: 14px; }
.env td { padding: 4px 14px; }
.stamp { position: absolute; right: 28px; bottom: 28px; width: 560px; border-left: 2px solid #111; border-top: 2px solid #111; font-size: 14px; }
.stamp div { border-bottom: 1.5px solid #111; padding: 7px 12px; display: flex; gap: 12px; }
.stamp div:last-child { border-bottom: 0; }
.stamp b { width: 120px; font-weight: 600; color: #444; }
</style></head><body><div class="sheet">
<div class="frame"></div>
<div class="t h" style="left:60px;top:46px">PŮDORYS 2. NP</div>
<svg width="790" height="640" viewBox="0 0 720 583" fill="none" stroke="#111">
  <!-- schematic: two wings along a corridor -->
  <path d="M60 120H500L663 485L535 542L409 260H60Z" stroke-width="9" stroke-linejoin="miter"/>
  <path d="M60 182H400M60 202H392M116 120V182M116 202V260M172 120V182M172 202V260M228 120V182M228 202V260M284 120V182M284 202V260M340 120V182M340 202V260M396 120V182M396 202V260" stroke-width="3.5"/>
  <g transform="translate(500 120) rotate(65.9)"><path d="M186 0h24M186 140h24M244 0h24M244 140h24M302 0h24M302 140h24M360 0h24M360 140h24" stroke="#fff" stroke-width="11"/><path d="M186 0h24M186 140h24M244 0h24M244 140h24M302 0h24M302 140h24M360 0h24M360 140h24" stroke-width="1.6"/><path d="M112 60H400M112 80H400M168 0V60M168 80V140M226 0V60M226 80V140M284 0V60M284 80V140M342 0V60M342 80V140" stroke-width="3.5"/></g>
  <path d="M400 120V182M396 202V260" stroke-width="3.5"/>
  <g stroke-width="1.6"><rect x="412" y="126" width="72" height="44"/><path d="M421 126v44M430 126v44M439 126v44M448 126v44M457 126v44M466 126v44M475 126v44M412 148h72"/></g>
  <g stroke="#fff" stroke-width="11"><path d="M78 120h22M134 120h22M190 120h22M246 120h22M302 120h22M358 120h22M78 260h22M134 260h22M190 260h22M246 260h22M302 260h22M358 260h22"/></g>
  <g stroke-width="1.6"><path d="M78 120h22M134 120h22M190 120h22M246 120h22M302 120h22M358 120h22M78 260h22M134 260h22M190 260h22M246 260h22M302 260h22M358 260h22"/></g>
  <path d="M60 84H500M60 76v16M500 76v16M24 120V260M16 120h16M16 260h16" stroke-width="1.4"/>
  <g font-size="16" fill="#111" stroke="none"><text x="255" y="76">31 500</text><text x="-212" y="18" transform="rotate(-90)">10 000</text></g>
  <g font-size="12.5" fill="#111" stroke="none">
    <text x="68" y="158">BYT</text><text x="124" y="158">BYT</text><text x="180" y="158">BYT</text><text x="236" y="158">BYT</text><text x="292" y="158">BYT</text><text x="348" y="158">BYT</text>
    <text x="68" y="238">BYT</text><text x="124" y="238">BYT</text><text x="180" y="238">BYT</text><text x="236" y="238">BYT</text><text x="292" y="238">BYT</text><text x="348" y="238">BYT</text>
    <text x="180" y="196" font-size="11">CHODBA</text><text x="412" y="188" font-size="11">SCHODIŠTĚ</text></g>
  <g transform="translate(60 330)" font-size="14" fill="#111" stroke="none"><text y="20">Křídlo A, křídlo B</text><text y="44">36 bytů ve třech podlažích</text><text y="68">Okna schodiště na severozápadě</text></g>
  <path d="M110 500v-60M110 440l-9 18M110 440l9 18" stroke-width="2"/><text x="104" y="432" font-size="16" font-weight="700" fill="#111" stroke="none">S</text>
</svg>
<div class="t h" style="left:880px;top:46px">ŘEZ A–A</div>
<svg width="600" height="430" viewBox="0 0 600 430" fill="none" stroke="#111" style="left:880px;top:80px">
  <path d="M30 372h540" stroke-width="3"/>
  <rect x="80" y="74" width="440" height="298" stroke-width="9"/>
  <path d="M80 174h440M80 273h440" stroke-width="7"/><path d="M66 70h468" stroke-width="12"/>
  <path d="M220 78v92M220 178v91M220 277v91M380 78v92M380 178v91M380 277v91" stroke-width="3.5"/>
  <path d="M238 368l26-22h18l26-22M238 269l26-22h18l26-22" stroke-width="2"/>
  <path d="M548 80v88M540 80h16M540 168h16M548 180v88M540 180h16M540 268h16M548 279v88M540 279h16M540 367h16" stroke-width="1.4"/>
  <g font-size="15" fill="#111" stroke="none">
    <text x="130" y="330">1. NP</text><text x="130" y="230">2. NP</text><text x="130" y="130">3. NP</text>
    <text x="-146" y="576" transform="rotate(-90)">2 620</text><text x="-246" y="576" transform="rotate(-90)">2 620</text><text x="-346" y="576" transform="rotate(-90)">2 620</text>
    <text x="440" y="396">±0,000</text></g>
</svg>
<div class="t h" style="left:880px;top:560px">TABULKA PLOCH</div>
<table class="t" style="left:880px;top:596px">
  <tr><td>Údaj</td><td class="n">Hodnota</td></tr>
  <tr><td>Vytápěná podlaží</td><td class="n">1. až 3. NP</td></tr>
  <tr><td>Čistá podlahová plocha</td><td class="n">@NET@ m²</td></tr>
  <tr data-mark="area"><td><b>Celkem vytápěná plocha</b></td><td class="n"><b>@AREA@ m²</b></td></tr>
  <tr data-mark="volume"><td>Obestavěný prostor vytápěné části</td><td class="n">@VOLUME@ m³</td></tr>
  <tr data-mark="perimeter"><td>Exponovaný obvod podlahy na zemině</td><td class="n">@PERIMETER@ m</td></tr>
</table>
<div class="t h" style="left:60px;top:716px">VÝKAZ FASÁD</div>
<table class="t env" style="left:60px;top:750px" data-mark="envelope">
  <tr><td>Směr</td><td>Stěna 1 [m²]</td><td>Stěna 2 [m²]</td><td>Okna [m²]</td><td>U oken</td><td>Dveře [m²]</td></tr>
@FACADES@
  <tr><td colspan="6">U stěny 1: @U1@ · stěny 2: @U2@ · dveří: 1,50 · střecha @ROOF@ m², U 0,218 · podlaha @ROOF@ m², U 0,449</td></tr>
</table>
<div class="stamp">
  <div><b>Stavba</b>Bytový dům s 36 byty</div>
  <div data-mark="address"><b>Místo</b>Bytový dům A · anonymizovaná ukázka</div>
  <div data-mark="parcel"><b>Pozemek</b>v ukázce skryto</div>
  <div><b>Výkres</b>Půdorys 2. NP, řez, tabulka ploch, výkaz fasád</div>
</div>
<div class="note" style="left:44px;bottom:36px">Ilustrační podklad vytvořený pro video PENB master</div>
</div></body></html>"""


def facade_rows():
    num = lambda v: "–" if v is None else H.cs(v, 1)
    out = []
    for code, short, _ in H.SIDES:
        missing = code == H.MISSING["orientation"]
        glass = H.area("window", code)
        u = "–" if missing or glass is None else H.cs(H.u_value("window", code), 2)
        cells = [num(H.area("wall", code, H.U1)), num(H.area("wall", code, H.U2)), num(glass), u, num(H.area("door", code))]
        mark = ' data-mark="missing"' if missing else ""
        out.append(f"  <tr{mark}><td>{short}</td>" + "".join(f'<td class="n">{c}</td>' for c in cells) + "</tr>")
    return "\n".join(out)


for key, value in {"@NET@": H.cs(round(H.NET, 1)), "@AREA@": H.cs(H.AREA), "@VOLUME@": H.cs(H.VOLUME), "@PERIMETER@": H.cs(H.PERIMETER),
                   "@FACADES@": facade_rows(), "@U1@": H.cs(H.U1), "@U2@": H.cs(H.U2), "@ROOF@": H.cs(H.area("roof", "horizontal"))}.items():
    PLAN = PLAN.replace(key, value)

REPORT = BASE + """
.sheet { width: 794px; height: 1123px; padding: 80px 84px; font-size: 15.5px; line-height: 1.6; }
h1 { font-size: 24px; margin-bottom: 4px; }
.sub { color: #444; margin-bottom: 30px; }
h2 { font-size: 16.5px; margin: 20px 0 4px; }
</style></head><body><div class="sheet">
<h1>Technická zpráva</h1>
<div class="sub">Bytový dům A · anonymizovaná ukázka</div>
<h2>1. Základní údaje</h2>
<p>Dům má <span data-mark="flats">36 bytů</span> ve třech vytápěných nadzemních podlažích. Nemá sklep. Byl dokončen po roce 2000.</p>
<h2>2. Obvodové stěny</h2>
<p><span data-mark="walls">Keramické zdivo s vnějším zateplením</span>, dvě skladby podle výkazu fasád. Povrchová úprava tenkovrstvou omítkou.</p>
<h2>3. Střecha a okna</h2>
<p>Plochá zateplená střecha. Plastová okna s izolačními dvojskly, také na schodišti.</p>
<h2>4. Vytápění a teplá voda</h2>
<p><span data-mark="heating">Dálkové teplo</span> pro vytápění i teplou vodu, teplovodní soustava s radiátory. Účinnost rozvodu 87 %, sdílení 88 %.</p>
<h2>5. Větrání</h2>
<p><span data-mark="ventilation">Přirozené větrání okny</span>, bez vzduchotechniky a bez chlazení.</p>
<h2>6. Obnovitelné zdroje</h2>
<p><span data-mark="pv">Fotovoltaika ani jiný vlastní zdroj nejsou instalovány.</span></p>
<div class="note" style="left:84px;bottom:48px">Ilustrační podklad vytvořený pro video PENB master</div>
</div></body></html>"""

NOTE = """Dobrý den,
posílám podklady k bytovému domu A.
Máme 36 bytů ve třech patrech a topíme dálkovým teplem.
Fotovoltaiku ani klimatizaci nemáme.
Děkuji, správce domu
"""

NOTE_HTML = BASE + """
.sheet { width: 794px; height: 560px; padding: 64px 72px; font: 19px/1.7 Consolas, 'Courier New', monospace; white-space: pre-wrap; }
</style></head><body><div class="sheet">""" + NOTE.replace("36 bytů", '<span data-mark="flats">36 bytů</span>').replace(
    "dálkovým teplem", '<span data-mark="heating">dálkovým teplem</span>') + """
<div class="note" style="left:72px;bottom:40px;font-family:Inter">Ilustrační podklad vytvořený pro video PENB master</div></div></body></html>"""


def render(pg, name, html, size, pdf=True):
    path = OUT / f"{name}.html"
    path.write_text(html, encoding="utf-8")
    pg.set_viewport_size({"width": size[0], "height": size[1]})
    pg.goto(path.as_uri())
    pg.evaluate("document.fonts.ready")
    pg.wait_for_timeout(300)
    pg.locator(".sheet").screenshot(path=OUT / f"{name}.png")
    marks = pg.evaluate("""() => { const s = document.querySelector('.sheet').getBoundingClientRect(); const o = {};
        document.querySelectorAll('[data-mark]').forEach(e => { const r = e.getBoundingClientRect();
          o[e.dataset.mark] = [(r.left - s.left) / s.width, (r.top - s.top) / s.height, r.width / s.width, r.height / s.height].map(v => +v.toFixed(4)); });
        return o; }""")
    if pdf:
        pg.pdf(path=OUT / f"{name}.pdf", width=f"{size[0]}px", height=f"{size[1]}px", print_background=True)
    return marks


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(device_scale_factor=2)
    docs = {
        "vykres-puvodni": dict(file="vykres-puvodni.pdf", size=[1587, 1123], marks=render(pg, "vykres-puvodni", PLAN, (1587, 1123))),
        "technicka-zprava": dict(file="technicka-zprava.pdf", size=[794, 1123], marks=render(pg, "technicka-zprava", REPORT, (794, 1123))),
        "popis-spravce": dict(file="popis-spravce.txt", size=[794, 560], marks=render(pg, "popis-spravce", NOTE_HTML, (794, 560), pdf=False)),
    }
    b.close()
(OUT / "popis-spravce.txt").write_text(NOTE, encoding="utf-8")
for d in docs.values():
    data = (OUT / d["file"]).read_bytes()
    d["sha256"] = hashlib.sha256(data).hexdigest()
    d["bytes"] = len(data)
(OUT / "docs.json").write_text(json.dumps(docs, ensure_ascii=False, indent=1), encoding="utf-8")
for k, d in docs.items():
    print(k, d["bytes"], d["sha256"][:16], list(d["marks"]))
