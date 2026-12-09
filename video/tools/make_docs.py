"""Illustrative source documents for the AI-mode scenes (made for the video, labelled as such on screen).

Writes brand/docs/<name>.pdf (the "uploaded" files, their SHA-256 is real), a page image <name>.png,
and brand/docs/docs.json with the page boxes (fractions) of every value the AI "reads".
Values match the hero house record (manual-own.json of project 4a2499ff), see facts.md.
"""
import hashlib
import json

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
.stamp { position: absolute; right: 28px; bottom: 28px; width: 560px; border-left: 2px solid #111; border-top: 2px solid #111; font-size: 14px; }
.stamp div { border-bottom: 1.5px solid #111; padding: 7px 12px; display: flex; gap: 12px; }
.stamp div:last-child { border-bottom: 0; }
.stamp b { width: 120px; font-weight: 600; color: #444; }
</style></head><body><div class="sheet">
<div class="frame"></div>
<div class="t h" style="left:60px;top:46px">PŮDORYS 1. NP</div>
<svg width="760" height="640" viewBox="0 0 760 640" fill="none" stroke="#111">
  <!-- outer walls 11 200 x 9 400 (scale 1:100 -> 56 px/m) -->
  <rect x="80" y="70" width="627" height="526" stroke-width="12"/>
  <path d="M80 330h300M380 70v260M520 330v266M380 330h140M520 450h187" stroke-width="5"/>
  <path d="M200 70v-0M240 64h70M470 64h90M640 64h40M74 180v80M713 160v90M713 420v80M250 602h90M560 602h70" stroke="#fff" stroke-width="14"/>
  <path d="M240 64h70M470 64h90M640 64h40M74 180v80M713 160v90M713 420v80M250 602h90M560 602h70" stroke-width="2"/>
  <!-- dimensions -->
  <path d="M80 30h627M80 22v16M707 22v16" stroke-width="1.5"/>
  <path d="M30 70v526M22 70h16M22 596h16" stroke-width="1.5"/>
  <text x="365" y="22" font-size="17" fill="#111" stroke="none">11 200</text>
  <text x="10" y="470" font-size="17" fill="#111" stroke="none" transform="rotate(-90 22 470)">9 400</text>
  <g font-size="15" fill="#111" stroke="none">
    <text x="170" y="200">OBÝVACÍ POKOJ</text><text x="190" y="222">32,4 m²</text>
    <text x="410" y="200">KUCHYŇ</text><text x="410" y="222">18,6 m²</text>
    <text x="580" y="200">POKOJ</text><text x="580" y="222">14,2 m²</text>
    <text x="150" y="470">LOŽNICE</text><text x="150" y="492">16,8 m²</text>
    <text x="400" y="470">CHODBA</text><text x="400" y="492">9,1 m²</text>
    <text x="560" y="400">KOUPELNA</text><text x="560" y="422">6,3 m²</text>
    <text x="560" y="530">TECHNICKÁ M.</text><text x="560" y="552">4,9 m²</text>
  </g>
  <path d="M60 330h-30M727 330h30" stroke-width="1.5" stroke-dasharray="10 6"/>
  <text x="2" y="322" font-size="18" fill="#111" stroke="none" font-weight="700">A</text>
  <text x="742" y="322" font-size="18" fill="#111" stroke="none" font-weight="700">A</text>
  <g transform="translate(700 640)"><circle r="0"/></g>
</svg>
<div class="t h" style="left:880px;top:46px">ŘEZ A–A</div>
<svg width="600" height="430" viewBox="0 0 600 430" fill="none" stroke="#111" style="left:880px;top:80px">
  <path d="M40 380h520" stroke-width="3"/>
  <rect x="70" y="230" width="460" height="150" stroke-width="10"/>
  <path d="M65 230L300 40L535 230" stroke-width="10"/>
  <path d="M70 232h460" stroke-width="6"/>
  <path d="M20 380v-150M12 380h16M12 230h16M20 230v-190M12 40h16" stroke-width="1.5"/>
  <g font-size="15" fill="#111" stroke="none">
    <text x="250" y="320">1. NP</text><text x="245" y="170">PODKROVÍ</text>
    <text x="30" y="312" transform="rotate(-90 30 312)">2 900</text>
    <text x="30" y="150" transform="rotate(-90 30 150)">4 250</text>
    <text x="440" y="405">±0,000</text>
  </g>
</svg>
<div class="t h" style="left:880px;top:560px">TABULKA PLOCH</div>
<table class="t" style="left:880px;top:596px">
  <tr><td>Podlaží</td><td>Plocha po vnějším obvodu</td></tr>
  <tr><td>1. NP</td><td class="n">105,0 m²</td></tr>
  <tr><td>Podkroví (obytné)</td><td class="n">105,0 m²</td></tr>
  <tr data-mark="area"><td><b>Celkem vytápěná plocha</b></td><td class="n"><b>210,0 m²</b></td></tr>
  <tr data-mark="volume"><td>Obestavěný prostor vytápěné části</td><td class="n">655 m³</td></tr>
</table>
<div class="stamp">
  <div><b>Stavba</b>Rodinný dům se dvěma byty – stavební úpravy</div>
  <div data-mark="address"><b>Místo</b>nám. Osvobození 213, 679 71 Lysice</div>
  <div data-mark="parcel"><b>Pozemek</b>k. ú. Lysice [689661], parc. č. st. 112</div>
  <div><b>Výkres</b>Půdorys 1. NP, řez A–A, tabulka ploch · M 1:100</div>
</div>
<div class="note" style="left:44px;bottom:36px">Ilustrační podklad vytvořený pro video PENB master</div>
</div></body></html>"""

REPORT = BASE + """
.sheet { width: 794px; height: 1123px; padding: 80px 84px; font-size: 15.5px; line-height: 1.6; }
h1 { font-size: 24px; margin-bottom: 4px; }
.sub { color: #444; margin-bottom: 30px; }
h2 { font-size: 16.5px; margin: 20px 0 4px; }
</style></head><body><div class="sheet">
<h1>Technická zpráva</h1>
<div class="sub">Stavební úpravy rodinného domu · nám. Osvobození 213, Lysice</div>
<h2>1. Základní údaje</h2>
<p>Dům má <span data-mark="flats">dvě bytové jednotky</span>, vytápěné 1. NP a obytné podkroví. Navazuje na sousední dům č. p. 149.</p>
<h2>2. Obvodové stěny</h2>
<p><span data-mark="walls">Zdivo z cihel a tvárnic tl. 400 mm, kontaktní zateplovací systém z EPS 70F</span>. Povrchová úprava tenkovrstvou omítkou.</p>
<h2>3. Střecha a okna</h2>
<p>Nová střecha z roku 2010. Okna plastová s izolačním dvojsklem.</p>
<h2>4. Vytápění a teplá voda</h2>
<p><span data-mark="heating">Centrální elektrokotel</span>, teplovodní otopná soustava s radiátory. Teplou vodu ohřívá elektrický zásobník.</p>
<h2>5. Větrání</h2>
<p><span data-mark="ventilation">Přirozené větrání okny</span>, bez vzduchotechniky a bez chlazení.</p>
<h2>6. Obnovitelné zdroje</h2>
<p><span data-mark="pv">Fotovoltaika ani jiný vlastní zdroj nejsou instalovány.</span></p>
<div class="note" style="left:84px;bottom:48px">Ilustrační podklad vytvořený pro video PENB master</div>
</div></body></html>"""

NOTE = """Dobrý den,
posílám podklady k našemu domu na nám. Osvobození 213 v Lysicích.
Máme dva byty, topíme elektrokotlem a fasáda je zateplená.
Fotovoltaiku ani klimatizaci nemáme.
Děkuji.
"""

NOTE_HTML = BASE + """
.sheet { width: 794px; height: 560px; padding: 64px 72px; font: 19px/1.7 Consolas, 'Courier New', monospace; white-space: pre-wrap; }
</style></head><body><div class="sheet">Dobrý den,
posílám podklady k našemu domu na <span data-mark="address">nám. Osvobození 213</span> v Lysicích.
Máme <span data-mark="flats">dva byty</span>, topíme <span data-mark="heating">elektrokotlem</span> a fasáda je zateplená.
Fotovoltaiku ani klimatizaci nemáme.
Děkuji.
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
        "popis-majitele": dict(file="popis-majitele.txt", size=[794, 560], marks=render(pg, "popis-majitele", NOTE_HTML, (794, 560), pdf=False)),
    }
    b.close()
(OUT / "popis-majitele.txt").write_text(NOTE, encoding="utf-8")
for d in docs.values():
    data = (OUT / d["file"]).read_bytes()
    d["sha256"] = hashlib.sha256(data).hexdigest()
    d["bytes"] = len(data)
(OUT / "docs.json").write_text(json.dumps(docs, ensure_ascii=False, indent=1), encoding="utf-8")
for k, d in docs.items():
    print(k, d["bytes"], d["sha256"][:16], list(d["marks"]))
