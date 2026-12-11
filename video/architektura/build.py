"""Architecture film -> architektura/film/index.html. One diagram of 3840 x 2160, the camera follows one building
from the source documents to the certificate draft. Numbers come from data/core.json (tools/make_core.py).

  python architektura/build.py          (then tools/render.py with FILM_PROJECT=architektura)
"""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
C = json.loads((HERE / "data/core.json").read_text(encoding="utf-8"))
DOC = {n: hashlib.sha256((ROOT / f"brand/docs/{n}.pdf").read_bytes()).hexdigest() for n in ("vykres-puvodni", "technicka-zprava")}
NB = " "


def cz(v, dec=0):
    return f"{v:,.{dec}f}".replace(",", NB).replace(".", ",").replace("-", "−")


def mv(offset):
    """Time of the first overview: the four parts of scene 1 turn into the diagram."""
    return f"1/voice{offset - .45:+.2f}"


def icon(name):
    return f'<svg class="icon"><use href="#i-{name}"/></svg>'


def ok(expr, cls=""):
    return f'<span class="ok {cls}" data-in="pop .4 @{expr}">{icon("check")}</span>'


def box(x, y, w, h, extra=""):
    return f"left:{x:g}px;top:{y:g}px;width:{w:g}px;height:{h:g}px;{extra}"


def station(n, scene, lane, x, y, w, h, title, visit, inner, ghost, tag=""):
    """A card on the way: a pale outline from the first overview, in full colour once the camera arrives."""
    num = f'<span class="n">{n}</span>' if n else ""
    tag = f'<span class="tag">{tag}</span>' if tag else ""
    return (f'<div class="st {lane}" data-at="scene-0{scene}" style="{box(x, y, w, h)}" data-in="pop .5 @{mv(ghost)}">'
            f'<div class="in" data-anim="k-visit .6 @{visit}"><h3>{num}{title}</h3>{tag}{inner}</div></div>\n')


def wire(d, tone, scene, expr, head, dur=.6):
    """An arrow: dashed in the overview, drawn when the data goes through. head = (x, y, direction)."""
    x, y, way = head
    turn = dict(d=0, u=180, r=-90, l=90)[way]
    tip = f'<path d="M-15 -22 L0 0 L15 -22" transform="translate({x} {y}) rotate({turn})" class="h'
    return (f'<g data-in="fade .5 @{mv(1.1)}" stroke="#c3cddb"><path d="{d}" class="h" stroke-dasharray="2 15"/></g>'
            f'<g data-at="scene-0{scene}"><path d="{d}" pathLength="1" class="w {tone}-s" data-in="draw {dur} @{expr} move"/>'
            f'{tip} {tone}-s" data-in="fade .2 @{expr}+{dur * .75:.2f}"/></g>')


def token(d, tone, scene, expr, text="", dur=.9):
    return (f'<div class="tok {tone}{"" if text else " dot"}" data-at="scene-0{scene}" style="offset-path:path(\'{d}\')" '
            f'data-in="k-along {dur} @{expr} move">{text}</div>\n')


FILM1 = (ROOT / "film/index.html").read_text(encoding="utf-8")  # the icons are shared with the product film
ICONS = FILM1[FILM1.index("<symbol id="):FILM1.index("</symbol>", FILM1.index('<symbol id="cursor"')) + 9]
MORE = '''
  <symbol id="i-db" viewBox="0 0 24 24"><ellipse cx="12" cy="5.5" rx="7.5" ry="3"/><path d="M4.5 5.5v13c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-13M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3"/></symbol>
  <symbol id="i-folder" viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></symbol>
  <symbol id="i-server" viewBox="0 0 24 24"><rect x="3.5" y="4" width="17" height="7" rx="2"/><rect x="3.5" y="13" width="17" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/></symbol>
  <symbol id="i-window" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 9h18M6.3 6.6h.01M9 6.6h.01"/></symbol>
  <symbol id="i-web" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.6 2.6 3.8 5.6 3.8 9s-1.2 6.4-3.8 9c-2.6-2.6-3.8-5.6-3.8-9S9.4 5.6 12 3z"/></symbol>
  <symbol id="i-calc" viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16.5h.01M12 16.5h.01M15.5 16.5h.01"/></symbol>
  <symbol id="i-drop" viewBox="0 0 24 24"><path d="M12 3.5c3.6 4.2 5.6 7.2 5.6 10a5.6 5.6 0 0 1-11.2 0c0-2.8 2-5.8 5.6-10z"/></symbol>
  <symbol id="i-bulb" viewBox="0 0 24 24"><path d="M9 17.5h6M10 21h4M8.6 14.5A6 6 0 1 1 15.4 14.5c-.6.5-.9 1.3-.9 3h-5c0-1.7-.3-2.5-.9-3z"/></symbol>
  <symbol id="photo" viewBox="0 0 200 150"><rect width="200" height="150" fill="#cfe0f2"/><rect y="118" width="200" height="32" fill="#9fb894"/><rect x="26" y="36" width="148" height="84" fill="#e9dcc7"/><rect x="20" y="30" width="160" height="8" fill="#8f8577"/><g fill="#6d87a6">''' + "".join(
    f'<rect x="{x}" y="{y}" width="15" height="15"/>' for y in (46, 70, 94) for x in (38, 64, 90, 116, 142) if (x, y) != (90, 94)) + '''</g><rect x="89" y="94" width="18" height="26" fill="#6b5843"/></symbol>
'''

DRAWING, REPORT = "../../brand/docs/vykres-puvodni.png", "../../brand/docs/technicka-zprava.png"
PHOTO = '<svg viewBox="0 0 200 150"><use href="#photo"/></svg>'
JSN = "{ }"
OFF = "--off: 0 @0 ~.1, 1 @4/w:končí ~.9, 0 @7/w:Umělá-.5 ~.6"  # the AI lane goes grey once its work is done

# ---------------------------------------------------------------- lanes and their headers
bands = f'''
<div class="band hu" style="{box(60, 70, 3720, 490)}" data-in="k-lane .8 @{mv(.55)} move"></div>
<div class="band sv" style="{box(60, 600, 3720, 590)}" data-in="k-lane .8 @{mv(.62)} move"></div>
<div class="off" data-track="{OFF}"><div class="band ai" style="{box(60, 1230, 2020, 640)}" data-in="k-lane .8 @{mv(.69)} move"></div></div>
<div class="band co" style="{box(2120, 1230, 1660, 640)}" data-in="right .7 @{mv(.75)}"></div>'''

heads = f'''
<div class="head hu" style="{box(60, 70, 300, 490)}" data-in="fade .25 @{mv(.6)}">{icon("window")}<b>Prohlížeč</b><small>tady pracuje člověk</small><small>Vue</small></div>
<div class="head sv" style="{box(60, 600, 300, 590)}" data-in="fade .25 @{mv(.66)}">{icon("server")}<b>Server</b><small>řídí každý krok</small><small>Python · FastAPI</small></div>'''
head_ai = f'''<div class="head ai" style="{box(60, 1230, 300, 640)}" data-in="fade .25 @{mv(.72)}">{icon("spark")}<b>Umělá inteli&shy;gence</b><small>jen čte a vrací data</small><small>OpenAI Codex</small></div>'''
head_co = f'''<div class="abs" style="left:2164px;top:1256px;display:flex;align-items:center;gap:22px;color:var(--co);white-space:nowrap" data-in="fade .4 @{mv(.9)}">
  <span style="font-size:60px;display:flex">{icon("calc")}</span><b style="font-size:50px;font-weight:720;letter-spacing:-.035em;line-height:1.1">Výpočetní jádro</b>
  <span style="font-size:28px;font-weight:580">Python · NumPy · SciPy · bez umělé inteligence</span></div>'''

title = f'''<div class="abs" style="left:2170px;top:96px;width:820px" data-in="fade .5 @{mv(.9)}"><div style="opacity:var(--t, 1)" data-track="--t: 1 @0 ~.1, 0 @4/-.8 ~.5, 1 @5/w:Z ~.5">
  <div class="wordmark" style="font-size:104px;line-height:1.05">PENB <b>master</b></div>
  <div style="font-size:42px;font-weight:620;color:var(--text);letter-spacing:-.02em;margin-top:6px">Jak aplikace funguje uvnitř</div>
  <div style="display:flex;flex-direction:column;gap:15px;margin-top:34px;font-size:32px;font-weight:620">''' + "".join(
    f'<div class="row" style="gap:18px"><i style="width:38px;height:38px;border-radius:11px;background:var(--{c})"></i>{t}</div>'
    for c, t in (("ai", "umělá inteligence čte"), ("hu", "člověk potvrzuje"), ("sv", "náš kód řídí a počítá"))) + '</div></div></div>'

# ---------------------------------------------------------------- stations
p1 = station(1, 2, "hu", 400, 110, 630, 410, "Podklady", "-.2", f'''
  <div class="paper" style="left:28px;top:92px;width:310px" data-in="down .6 @w:výkresy-.25"><img src="{DRAWING}"></div>
  <div class="cap" style="left:30px;top:324px" data-in="fade .3 @w:výkresy">výkresy</div>
  <div class="paper" style="left:366px;top:92px;width:104px;height:147px" data-in="down .6 @w:zprávy-.25"><img src="{REPORT}"></div>
  <div class="cap" style="left:366px;top:252px" data-in="fade .3 @w:zprávy">zprávy</div>
  <div class="paper" style="left:496px;top:92px;width:108px" data-in="down .6 @w:fotografie-.25">{PHOTO}</div>
  <div class="cap" style="left:494px;top:186px" data-in="fade .3 @w:fotografie">fotografie</div>
  <div class="cap" style="left:30px;top:362px;color:var(--muted);font-weight:560" data-in="fade .4 @w:podklady-.5">PDF · DOCX · JPG · IFC · SKP</div>''', 1.0, "ilustrační podklady")

files = [("výkres.pdf", DOC["vykres-puvodni"]), ("zpráva.pdf", DOC["technicka-zprava"])]
p2 = station(2, 2, "sv", 400, 640, 630, 410, "Příjem", "w:Server-.5", "".join(f'''
  <div class="rowc" style="{box(26, 86 + i * 62, 578, 52)}" data-in="rise .45 @w:Server+{.1 + i * .18:.2f}">{icon("file")}<span style="width:150px">{n}</span>
    <span class="mono" data-in="wipe .7 @w:otisky-{.3 - i * .15:.2f}">SHA-256 {h[:8]}…{h[-6:]}</span></div>''' for i, (n, h) in enumerate(files)) + f'''
  <div class="paper" style="left:26px;top:236px;width:196px" data-in="pop .4 @w:stránek-.2"><img src="{DRAWING}"></div>
  <div class="rowc" style="{box(296, 226, 308, 70, "border-color:var(--sv-line)")}" data-in="left .45 @w:text-.15"><b style="color:var(--sv)">text</b><span class="note" style="font-size:20px;line-height:1.2">Celkem vytápěná<br>plocha 1{NB}783,7 m²</span></div>
  <div class="rowc" style="{box(296, 310, 308, 70, "border-color:var(--sv-line)")}" data-in="left .45 @w:obrázky-.15"><b style="color:var(--sv)">obraz</b><span class="paper" style="position:relative;width:70px;height:50px;flex:none"><img src="{DRAWING}"></span><span class="note" style="font-size:20px">stránka</span></div>
  <svg class="wires" width="630" height="410"><path d="M232 306 C262 306 258 261 290 261 M232 306 C262 306 258 345 290 345" pathLength="1" class="w sv-s" style="stroke-width:5" data-in="draw .5 @w:vytáhne"/></svg>''', 1.06)

store = f'''<div data-at="scene-02">
<div class="abs" style="left:400px;top:1122px;width:3360px;height:8px;border-radius:4px;background:var(--sv-line);transform-origin:0 50%" data-in="grow .8 @{mv(1.0)}"></div>
<div class="store" style="{box(400, 1086, 288, 80)}" data-in="pop .4 @{mv(1.15)}"><i class="glow" data-in="k-flash 1.5 @w:originály-.3 lin"></i>{icon("folder")}<span>Soubory<br><small>originály</small></span></div>
<div class="store" style="{box(762, 1086, 340, 80, "padding:0 14px;gap:12px;")}" data-in="pop .4 @{mv(1.2)}"><i class="glow" data-in="k-flash 1.7 @w:databáze-.4 lin"></i>{icon("db")}<span>Databáze<br><small>SQLite: projekty, revize</small></span></div>
<div class="store" style="{box(3060, 1086, 310, 80)}" data-at="scene-07" data-in="pop .4 @{mv(1.3)}"><i class="glow" data-in="k-flash 1.7 @w:soubory-.2 lin"></i>{icon("folder")}<span>Soubory<br><small>vstupy a výsledky</small></span></div></div>'''

pages = [f'<img src="{DRAWING}">', f'<img src="{REPORT}" style="margin-top:-34px">', PHOTO]
p3 = station(3, 3, "ai", 400, 1270, 790, 560, "Čte stránky", "-.1", "".join(f'''
  <div class="paper" style="{box(28 + i * 250, 84, 234, 166)}" data-in="up .6 @w:Stránky+{i * .14:.2f}">{img}
    <div class="scan" style="--scan:0" data-track="--scan: -.2 @0 ~.1, 1.2 @w:čte+{i * .12:.2f} ~1.6, -.2 @w:tři+{i * .12:.2f} ~1.5"></div></div>''' for i, img in enumerate(pages)) + f'''
  <div class="json" style="{box(28, 276, 470, 254, "font-size:21px;line-height:35px;")}" data-in="rise .6 @w:Odpověď-.2"><div data-in="fade .3 @w:Odpověď+.1">{{</div><div data-in="wipe .5 @w:předepsaný-.2">  <i>"key"</i>: <u>"heating_distribution_pct"</u>,</div><div data-in="wipe .4 @w:tvar">  <i>"value"</i>: <b>87</b>,</div><div data-in="wipe .4 @w:tvar+.3">  <i>"state"</i>: <u>"existing"</u>,</div><div data-in="wipe .7 @w:místo-.2">  <i>"locator"</i>: <u>"Tech. zpráva, kap. 4"</u></div><div data-in="fade .3 @w:pochází">}}</div></div>
  <div class="abs" style="{box(38, 434, 450, 38, "border:3px solid #ffcf8a;border-radius:9px;")}" data-in="ring .5 @w:odkud"></div>
  <div class="lim" style="left:522px;top:280px" data-in="fade .4 @w:předepsaný-.1"><span class="i">{icon("json")}</span>pevný tvar dat</div>
  <div class="lim" style="left:522px;top:344px" data-in="fade .4 @w:místo-.1"><span class="i">{icon("file")}</span>místo ve zdroji</div>
  <div class="lim" style="left:522px;top:408px" data-in="fade .4 @w:webu-.2"><span class="i" data-track="--x: 0 @0 ~.1, 1 @w:nemůže-.2 ~.35">{icon("web")}</span>bez webu</div>
  <div class="lim" style="left:522px;top:472px" data-in="fade .4 @w:projektu-.2"><span class="i" data-track="--x: 0 @0 ~.1, 1 @w:nic-.1 ~.35">{icon("pen")}</span>nic nezapisuje</div>''', 1.12, "místní verze")

checks = [("Jednotky", "%, m², kWh", "jednotky"), ("Rozsahy", "0 až 100 %", "rozsahy"), ("Povinné údaje", "nic nechybí", "povinné")]
p4 = station(4, 4, "sv", 1090, 640, 500, 410, "Kontrola údajů", "-.3", "".join(f'''
  <div class="rowc" style="{box(26, 86 + i * 64, 448, 54)}" data-in="rise .4 @{.05 + i * .12:.2f}">{ok(f"w:{w}+.15")}<span>{a}</span><span class="note" style="margin-left:auto">{b}</span></div>''' for i, (a, b, w) in enumerate(checks)) + f'''
  <div class="abs" style="{box(26, 290, 448, 96)}" data-in="rise .45 @w:Když-.1">
    <div class="rowc" style="{box(0, 0, 448, 96, "border-color:#e7b3b2;background:#fdf1f1;")}"><span class="ok r" style="font-weight:800">≠</span><span style="line-height:1.25">Účinnost rozvodu<br><span class="num" style="font-weight:720;color:var(--bad)">87 % &nbsp;×&nbsp; 90 %</span></span></div>
    <div class="rowc" style="{box(0, 0, 448, 96, "border-color:var(--hu-line);background:var(--hu-bg);")}" data-in="fade .3 @w:člověk+.95"><span class="ok g">{icon("check")}</span><span style="line-height:1.25">Účinnost rozvodu<br><span class="num" style="font-weight:720;color:var(--hu)">87 % potvrzeno</span></span></div></div>''', 1.18)

p5 = station(5, 4, "hu", 1090, 110, 650, 410, "Člověk rozhodne", "w:liší-.2", f'''
  <div class="cap" style="left:28px;top:88px;font-size:26px;color:var(--ink);font-weight:640" data-in="fade .3 @w:liší">Která účinnost rozvodu platí?</div>
  <div class="rowc" style="{box(28, 138, 594, 96, "background:#fff;")}" data-in="rise .4 @w:liší+.1"><b style="font-size:38px;width:104px">87 %</b><span class="note">Technická zpráva, kap. 4</span></div>
  <div class="rowc" style="{box(28, 138, 594, 96, "background:var(--hu-bg);border:4px solid var(--hu);")}" data-in="show @w:člověk+.35"><b style="font-size:38px;width:104px">87 %</b><span class="note">Technická zpráva, kap. 4</span><span class="ok g" style="margin-left:auto">{icon("check")}</span></div>
  <div class="rowc" style="{box(28, 250, 594, 96, "background:#fff;")}" data-in="rise .4 @w:liší+.25"><b style="font-size:38px;width:104px">90 %</b><span class="note">Starší průkaz, str. 2</span></div>
  <div class="cap" style="left:28px;top:362px;color:var(--muted);font-weight:560" data-in="fade .4 @w:liší+.4">Rozpor nerozhoduje model ani server.</div>''', 1.24)

KIND = dict(wall="stěna", window="okno", roof="střecha", ground="podlaha", door="dveře")
SIDE = dict(N="S", S="J", E="V", W="Z", NE="SV", NW="SZ", SE="JV", SW="JZ", horizontal="–")
GRID = "position:absolute;display:grid;grid-template-columns:136px 70px 110px 1fr;align-items:center;padding:0 14px;"
pick = [C["elements"][i] for i in (1, 2, 4, 9, 14, 16, 21, 22)]
rows = "".join(f'''<div style="{box(0, 44 + i * 41, 436, 41, GRID + "border-top:1.5px solid #f0dcc0;font-size:24px;font-weight:600;")}" data-in="wipe .3 @w:přepíše+{.25 + i * .13:.2f}"><span>{KIND[e["kind"]]}</span><span>{SIDE[e["orientation"]]}</span><span class="num" style="text-align:right">{cz(e["area"], 1)}</span><span class="num" style="text-align:right">{cz(e["u"], 3)}</span></div>''' for i, e in enumerate(pick))
answers = ["Obvodové stěny", "Okna a dveře", "Střecha a podlaha", "Vytápění", "Teplá voda", "Osvětlení"]
p6 = station(6, 4, "ai", 1260, 1270, 780, 560, "Přepíše do výkazu", "w:Potvrzené-.3", "".join(f'''
  <div class="rowc" style="{box(28, 96 + i * 66, 244, 54, "border-color:var(--hu-line);background:var(--hu-bg);font-size:23px;")}" data-in="left .4 @w:Potvrzené+{i * .1:.2f}">{a}</div>''' for i, a in enumerate(answers)) + f'''
  <div class="abs" style="left:273px;top:262px;font-size:42px;color:var(--ai);display:flex" data-in="left .4 @w:přepíše-.1">{icon("arrow")}</div>
  <div class="abs" style="{box(316, 96, 440, 376, "border:2px solid var(--ai-line);border-radius:14px;overflow:hidden;background:#fffaf2;")}" data-in="pop .4 @w:umělá-.2">
    <div style="{box(0, 0, 436, 44, GRID + "font-size:20px;font-weight:680;color:var(--ai);background:var(--ai-bg);")}"><span>konstrukce</span><span>směr</span><span style="text-align:right">m²</span><span style="text-align:right">U</span></div>{rows}</div>
  <div class="cap" style="left:318px;top:490px;color:var(--muted)" data-in="fade .4 @w:výkazu">{len(C["elements"])} konstrukcí ukázkového domu</div>''', 1.3)

again = [("čísla jsou v odpovědích", .0), ("součet sedí na obálku", .3), ("střecha, podlaha, stěny", .6)]
p7 = station(7, 4, "sv", 1660, 640, 400, 410, "Ověří výkaz", "w:server#2-.4", "".join(f'''
  <div class="rowc" style="{box(22, 86 + i * 62, 356, 52, "font-size:23px;gap:11px;padding:0 12px;")}" data-in="rise .4 @w:server#2+{d:.2f}">{ok(f"w:server#2+{d + .35:.2f}")}<span>{t}</span></div>''' for i, (t, d) in enumerate(again)) + f'''
  <div class="abs" style="{box(22, 284, 356, 100, "border-radius:16px;background:var(--sv);color:#fff;display:flex;align-items:center;gap:18px;padding:0 22px;")}" data-in="pop .45 @w:ověří+.1"><span style="font-size:48px;display:flex">{icon("lock")}</span><span style="font-size:26px;font-weight:700;line-height:1.25">uzavřené vstupy<br><span class="mono" style="font-size:21px;font-weight:500">otisk {C["scenario"][:6]}…{C["scenario"][-4:]}</span></span></div>''', 1.36)

manual = station("", 4, "hu", 1790, 250, 270, 270, "Ruční zadání", "w:Tím", '''
  <div class="note" style="position:absolute;left:26px;top:78px;right:14px;font-size:25px;color:var(--text)">Specialista zadá výkaz sám. Umělá inteligence se nevolá, jádro je stejné.</div>''', 1.36)

steps = [("Hodnocená budova z výměr fasád", "5/w:osvětlení"), ("Klasifikační reference a třídy A–G", "6/w:normy"),
         ("Dokončená budova a úsporná varianta", "6/w:Poměr"), ("Kontrola tepelných zisků a ztrát", "6/w:určí")]
job = station(8, 5, "sv", 2160, 640, 800, 410, "Úloha výpočtu", "0", "".join(f'''
  <div class="rowc" style="{box(26, 92 + i * 72, 748, 60)}">{ok(e + "+.2")}<span>{t}</span></div>''' for i, (t, e) in enumerate(steps)), 1.42, "běží na pozadí")

H = C["files"]
out = [("penb.pdf", "návrh průkazu A–K", "file", "návrh"), ("vstupy.json", "uzavřené vstupy", "json", "vstupy"),
       ("vypocet.json", "výsledky a otisky metody", "json", "výpočtem")]


def outfile(i, name, text, ic, note, digest, tone=""):
    c = f"color:{tone};" if tone else ""
    frame = f"border:3px solid {tone};background:#fdf1f1;" if tone else ""
    return (f'<div class="rowc" style="{box(0, 0, 652, 90, frame)}"><span style="font-size:40px;display:flex;{c or "color:var(--sv)"}">{icon(ic)}</span>'
            f'<span style="line-height:1.25;font-weight:690">{name}<br><span class="note" style="font-size:21px;{c}">{text}</span></span>'
            f'<span style="margin-left:auto;text-align:right;line-height:1.5"><span class="note" style="font-size:19px;{c}">{note}</span><br><span class="hash" style="{c}">{digest}</span></span></div>')


p9 = station(9, 7, "sv", 3060, 640, 700, 410, "Výstup", "-.2", "".join(
    f'<div class="abs" style="{box(24, 88 + i * 102, 652, 90)}" data-in="rise .45 @w:{w}-.2">' + outfile(i, n, d, ic, "SHA-256", f"{H[n][:6]}…{H[n][-6:]}") + "</div>"
    for i, (n, d, ic, w) in enumerate(out)) +
    f'<div class="abs" style="{box(24, 292, 652, 90)}" data-in="show @w:změní" data-out="out-fade .4 @w:Umělá-.75">' +
    outfile(2, "vypocet.json", "změněno po výpočtu", "json", "otisk nesouhlasí", "c81f04…9be37d", "var(--bad)") + "</div>", 1.48, "nepodepsaný návrh")

# the real result screen, cropped to the energy class and the table of results
k = 652 / 2470
p10 = station(10, 7, "hu", 3060, 110, 700, 410, "Výsledek", "w:soubory", f'''
  <div class="abs" style="{box(24, 82, 648, 304, "border:2px solid #cfd9e8;border-radius:14px;overflow:hidden;background:#fff;")}">
    <div style="height:34px;background:#e8edf5;display:flex;align-items:center;gap:8px;padding:0 14px">{'<i style="width:11px;height:11px;border-radius:50%;background:#c6d0df"></i>' * 3}</div>
    <div style="position:relative;height:268px;overflow:hidden"><img src="../../brand/screens/result.png" style="position:absolute;width:{2880 * k:.1f}px;left:{-205 * k:.1f}px;top:{-600 * k:.1f}px" data-in="fade .5 @w:soubory+.2">
      <div class="abs" style="inset:0;background:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px" data-in="fade .25 @w:aplikace+.1" data-out="out-fade .4 @w:Umělá-.75">
        <span class="ok r" style="width:64px;height:64px;font-size:40px;font-weight:800">!</span>
        <span style="font-size:30px;font-weight:700">Otisk nebo revize průkazu nesouhlasí.</span>
        <span class="note">Výsledek se nezobrazí.</span></div></div></div>''', 1.54)

# ---------------------------------------------------------------- the core
cold = C["coldest"]


def heat(t):
    """Node colour by temperature: cold blue to warm red."""
    f = max(0.0, min(1.0, (t + 9) / 30)) * 2
    a, b, c = (47, 111, 224), (190, 175, 190), (217, 83, 44)
    p, q, f = (a, b, f) if f < 1 else (b, c, f - 1)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * f) for x, y in zip(p, q))


Y = 190


def node(x, t, when):
    return (f'<g data-in="fade .3 @{when}"><circle cx="{x}" cy="{Y}" r="15" fill="{heat(t)}" stroke="#fff" stroke-width="4"/>'
            f'<text x="{x}" y="{Y - 29}" text-anchor="middle" font-size="24" font-weight="650" fill="#162231" stroke="none">{cz(t, 1)}</text></g>')


wall, window = cold["nodes"]["outdoors"], cold["nodes"]["window"]
net = f'''<svg class="abs" style="left:34px;top:92px;overflow:visible" width="700" height="330" font-family="Inter" fill="none">
  <g data-in="fade .5 @w:ukázkového-.2"><rect x="64" y="84" width="34" height="212" fill="#d9dee6"/><rect x="98" y="84" width="84" height="212" fill="#f4e6b8"/><rect x="182" y="84" width="144" height="212" fill="#e3c3ad"/>
    <rect x="560" y="84" width="10" height="212" fill="#b9d7ee"/><rect x="570" y="84" width="50" height="212" fill="#edf6fc"/><rect x="620" y="84" width="10" height="212" fill="#b9d7ee"/>
    <text x="195" y="328" text-anchor="middle" font-size="25" font-weight="620" fill="#354456">stěna: 5 uzlů</text><text x="595" y="328" text-anchor="middle" font-size="25" font-weight="620" fill="#354456">okno: 2 uzly</text></g>
  <path d="M8 {Y} H326 H406 M480 {Y} H560 H682" pathLength="1" stroke="#162231" stroke-width="5" stroke-dasharray="1" data-in="draw .9 @w:domu-.2"/>
  {"".join(node(x, t, f"w:domu+{i * .12:.2f}") for i, (x, t) in enumerate(zip([64, 124, 190, 262, 326], wall)))}
  <g data-in="fade .4 @w:domu+.5"><circle cx="443" cy="{Y}" r="46" fill="{heat(cold["air"])}" stroke="#fff" stroke-width="5"/><text x="443" y="{Y + 9}" text-anchor="middle" font-size="27" font-weight="720" fill="#fff">{cz(cold["air"], 1)}</text>
    <text x="443" y="{Y + 84}" text-anchor="middle" font-size="25" font-weight="620" fill="#354456">vzduch</text></g>
  {"".join(node(x, t, f"w:domu+{.7 + i * .12:.2f}") for i, (x, t) in enumerate(zip([560, 630], window[::-1])))}
</svg>'''

axis, day = "", 0
for m, n in zip("I II III IV V VI VII VIII IX X XI XII".split(), [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]):
    axis += f'<span style="position:absolute;left:{(day + n / 2) / 365 * 100:.2f}%;transform:translateX(-50%)">{m}</span>'
    day += n

assert C["surfaces"] == 24 and C["windows"] == 8 and C["equations"] == 16 * 5 + 8 * 2 + 1 and C["balance_error_w"] < 2.5e-9
ZW, ZH = 830, 440
zone_a = f'''<div class="zone" style="{box(2160, 1396, ZW, ZH)}" data-at="scene-05" data-in="pop .5 @{mv(1.36)}"><div class="sub" data-anim="k-visit .6 @0" style="width:{ZW * 2}px;height:{ZH * 2}px">
  <h4 style="left:34px;top:24px" data-in="fade .4 @w:ukázkového-.2">Dům jako síť teplot</h4><div class="t" style="left:34px;top:66px;font-size:24px" data-in="fade .4 @w:domu+.6">teploty v nejchladnější hodině, venku {cz(cold["outdoor"], 1)} °C</div>
  {net}
  <div class="t num" style="left:34px;top:438px;font-size:28px;font-weight:640;color:var(--ink)" data-in="fade .5 @w:sestaví">16 ploch × 5 + 8 výplní × 2 + vzduch = <b style="color:var(--co)">{C["equations"]}</b></div>
  <div class="abs" style="{box(804, 28, 378, 378)}"><img src="../data/matrix.png" style="width:378px;height:378px;display:block" data-in="wipe 1.5 @w:devadesát-.35">
    <svg class="abs" style="left:-16px;top:-8px;overflow:visible" width="410" height="394" fill="none" stroke="#103f98" stroke-width="5"><path d="M14 0 H0 V394 H14 M396 0 H410 V394 H396" data-in="fade .4 @w:sestaví"/></svg></div>
  <div class="t num" style="left:804px;top:434px;width:378px;text-align:center;font-size:31px;font-weight:700;color:var(--co)" data-in="fade .3 @w:sestaví"><span data-count="0 {C["equations"]} 0 @w:devadesát-.35 ~1.5">0</span> rovnic</div>
  <div class="abs" style="left:1234px;top:24px;width:394px">
    <div class="note" style="font-size:26px" data-in="fade .3 @w:vyřeší-.1">hodina roku</div>
    <div class="num" style="font-size:84px;font-weight:740;letter-spacing:-.045em;line-height:1;color:var(--co);margin-top:4px" data-in="fade .3 @w:vyřeší-.1"><span data-count="0 {C["hours"]} 0 @w:vyřeší ~3.7">0</span></div>
    <div style="margin-top:24px;border:3px solid var(--sv-line);border-radius:18px;padding:16px 20px 14px;background:#f6f9ff" data-in="rise .5 @w:každé-.1">
      <div style="font-size:27px;font-weight:700;display:flex;align-items:center;gap:12px;white-space:nowrap">{ok("w:bilanci+.1")}bilance hodiny sedí</div>
      <div class="note num" style="margin-top:8px;font-size:24px;white-space:nowrap">největší odchylka za rok</div><div class="num" style="font-size:30px;font-weight:720;white-space:nowrap">0,000{NB}000{NB}002 W</div><div class="note num" style="font-size:24px;white-space:nowrap">povolená mez 0,000{NB}1 W</div></div>
    <div style="position:relative;margin-top:16px;height:66px" data-in="pop .4 @w:nesedí-.2"><div style="position:absolute;inset:0;border:3px solid var(--bad);border-radius:18px;padding:0 18px;background:#fff;color:var(--bad);font-size:25px;font-weight:700;display:flex;align-items:center;gap:13px;white-space:nowrap"><span style="width:26px;height:26px;background:var(--bad);border-radius:5px;flex:none" data-anim="k-beat .6 @w:zastaví-.1 soft"></span>jinak se výpočet zastaví</div><div style="position:absolute;inset:0;border:3px solid var(--bad);border-radius:18px;padding:0 18px;background:var(--bad);color:#fff;font-size:25px;font-weight:700;display:flex;align-items:center;gap:13px;white-space:nowrap" data-out="out-fade .5 @w:zastaví+.7"><span style="width:26px;height:26px;background:#fff;border-radius:5px;flex:none" data-anim="k-beat .6 @w:zastaví-.1 soft"></span>jinak se výpočet zastaví</div></div></div>
  <div class="t" style="left:34px;top:512px;font-weight:660;color:var(--ink);font-size:28px" data-in="fade .4 @w:vyřeší-.1">Výkon vytápění v každé hodině roku</div>
  <div class="t" style="right:34px;top:514px;display:flex;align-items:center;gap:14px" data-in="fade .4 @w:vyřeší-.1">0 <i style="width:190px;height:20px;border-radius:5px;background:linear-gradient(90deg,#e8eef8,#a0beee,#3a74d6,#102d78)"></i> {cz(C["peak_kw"], 1)} kW</div>
  <div class="t num" style="left:34px;top:562px;width:54px;height:246px;font-size:20px;display:flex;flex-direction:column;justify-content:space-between;line-height:1"><span>0 h</span><span>12 h</span><span>24 h</span></div>
  <div class="abs" style="{box(94, 562, 1532, 246, "border-radius:8px;overflow:hidden;background:#f1f3f7;")}"><img src="../data/year.png" style="width:1532px;height:246px;display:block;image-rendering:pixelated;clip-path:inset(0 calc(100% - var(--p) * 1%) 0 0)" data-track="--p: 0 @0 ~.1, 100 @w:vyřeší ~3.7"></div>
  <div class="t" style="left:94px;top:818px;width:1532px;height:40px">{axis}</div>
</div></div>'''

uses = [("Vytápění", "heating", "thermo", "zdroje", "#1552bd"), ("Teplá voda", "dhw", "drop", "teplou", "#5b8ee6"), ("Osvětlení", "lighting", "bulb", "osvětlení", "#a3c0f2")]
peak = max(C["end_uses"].values())
assert abs(sum(C["end_uses"].values()) / C["area"] - C["delivered"]) < .01
zone_b = f'''<div class="zone" style="{box(3020, 1350, 300, 486)}" data-at="scene-05" data-in="pop .5 @{mv(1.42)}"><div class="sub" data-anim="k-visit .6 @w:Z#2-.2" style="width:600px;height:972px">
  <h4 style="left:34px;top:26px;font-size:40px">Energie domu</h4>
  <div class="abs" style="{box(34, 98, 532, 116, "border-radius:16px;background:var(--co-bg);display:flex;flex-direction:column;justify-content:center;padding:0 24px;")}" data-in="rise .45 @w:potřeby-.1"><span class="note" style="font-size:26px">potřeba tepla z jádra</span><b class="num" style="font-size:40px;letter-spacing:-.03em;line-height:1.15">{cz(C["heating_need_kwh"])} kWh/rok</b></div>
  <div class="abs" style="left:278px;top:222px;font-size:44px;color:var(--co);transform:rotate(90deg);display:flex"><span style="display:flex" data-in="fade .3 @w:pak">{icon("arrow")}</span></div>''' + "".join(f'''
  <div class="abs" style="left:34px;top:{286 + i * 164}px;width:532px" data-in="rise .45 @w:{w}-.2"><div style="display:flex;align-items:center;gap:14px;font-size:30px;font-weight:660"><span style="color:var(--co);font-size:38px;display:flex">{icon(ic)}</span>{n}</div>
    <div class="bar" style="position:relative;margin-top:12px;width:{532 * C["end_uses"][u] / peak:.0f}px;background:{col}" data-in="grow .7 @w:{w}-.05"></div><div class="num" style="font-size:28px;font-weight:680;margin-top:6px">{cz(C["end_uses"][u])} kWh/rok</div></div>''' for i, (n, u, ic, w, col) in enumerate(uses)) + f'''
  <div class="abs" style="left:34px;top:794px;width:532px;border-top:3px solid var(--co-line);padding-top:16px" data-in="fade .5 @w:osvětlení+.5"><span class="note" style="font-size:26px">dodaná energie</span><br><b class="num" style="font-size:40px;letter-spacing:-.03em">{cz(C["delivered"], 2)}</b> <span class="note" style="font-size:26px">kWh/(m²·rok)</span></div>
</div></div>'''

ratio = C["primary"] / C["reference"]
bounds = [.8, 1.2, 1.6, 2.3, 3.0, 3.7]
assert all(abs(limit / C["reference"] - b) < 1e-6 for limit, b in zip(C["limits"], bounds)) and 1.6 < ratio <= 2.3 and C["energy_class"] == "D"
CELL = 772 / 7
mark = 34 + (3 + (ratio - 1.6) / .7) * CELL
scale = "".join(f'<div style="{box(34 + i * CELL, 752, CELL - 6, 76, f"background:var(--{g});position:absolute;border-radius:10px;display:grid;place-items:center;font-size:38px;font-weight:760;")}color:{"#fff" if g in "ABFG" else "var(--ink)"}" data-in="growy .35 @w:výsledků+{i * .06:.2f}">{g}</div>' for i, g in enumerate("ABCDEFG"))
scale += "".join(f'<div class="t num" style="left:{34 + (i + 1) * CELL - 43:.0f}px;top:842px;width:80px;text-align:center;font-size:24px" data-in="fade .3 @w:určí">{cz(b, 1)}</div>' for i, b in enumerate(bounds))
HOUSE = '<path d="M22 60 H338 V232 H22 Z M8 60 H352"/><path d="' + " ".join(f"M{x} {y}h42v34h-42z" for y in (88, 152) for x in (52, 116, 202, 266)) + '"/>'


def mid(x, top, text, when, size=28, weight=660, color="var(--ink)", w=360):
    return f'<div class="t" style="left:{x}px;top:{top}px;width:{w}px;text-align:center;font-size:{size}px;font-weight:{weight};color:{color}" data-in="fade .3 @{when}">{text}</div>'


def count(x, value, when, color):
    return (f'<div class="big num" style="left:{x}px;top:424px;width:360px;text-align:center;font-size:84px;color:{color}" data-in="fade .3 @{when}">'
            f'<span data-count="0 {value:.4f} 2 @{when} ~1.2">0</span></div>')


zone_c = f'''<div class="zone" style="{box(3340, 1350, 420, 486)}" data-at="scene-06" data-in="pop .5 @{mv(1.48)}"><div class="sub" data-anim="k-visit .6 @-.5" style="width:840px;height:972px">
  <h4 style="left:34px;top:26px;font-size:40px">Energetická třída</h4>
  <div class="t num" style="right:34px;top:39px;font-size:20px;letter-spacing:-.01em" data-in="fade .4 @w:vyhlášky-.1">vyhláška 264/2020 Sb. · ČSN 73 0540-2</div>
  <svg class="abs" style="left:34px;top:72px" width="360" height="250" fill="#e2ebff" stroke="#103f98" stroke-width="7" stroke-linejoin="round" data-in="pop .5 @w:Stejný-.2">{HOUSE}</svg>
  <svg class="abs" style="left:446px;top:72px;--fx:-412px" width="360" height="250" fill="#f7f9fc" stroke="#57697d" stroke-width="6" stroke-dasharray="15 11" stroke-linejoin="round" data-in="from .9 @w:ještě-.1 move">{HOUSE}</svg>
  {mid(34, 326, "ukázkový dům", "w:dům")}{mid(446, 326, "referenční dům", "w:referenčními-.1")}
  {mid(34, 366, "skutečné vlastnosti", "w:dům+.2", 24, 560, "var(--text)")}{mid(446, 366, "vlastnosti z předpisů", "w:vlastnostmi", 24, 560, "var(--text)")}
  {count(34, C["primary"], "w:dům+.2", "var(--co)")}{count(446, C["reference"], "w:vlastnostmi", "#57697d")}
  <div class="big" style="left:390px;top:428px;width:60px;text-align:center;font-size:72px" data-in="pop .4 @w:Poměr-.1">÷</div>
  {mid(34, 518, "neobnovitelná primární energie, kWh/(m²·rok)", "w:normy", 25, 560, "var(--text)", 772)}
  <div class="big num" style="left:34px;top:578px;width:772px;text-align:center;font-size:92px" data-in="rise .45 @w:výsledků-.3">= {cz(ratio, 2)}<span style="font-size:40px;letter-spacing:-.02em;font-weight:650"> násobek reference</span></div>
  {scale}
  <div class="abs" style="{box(34 + 3 * CELL - 9, 738, CELL + 12, 104, "border:7px solid var(--ink);border-radius:18px;")}" data-in="ring .45 @w:třídu-.15"></div>
  <div class="abs" style="left:{mark - 19:.0f}px;top:696px;border:19px solid transparent;border-top:30px solid var(--ink);border-bottom:0" data-in="down .5 @w:energetickou"></div>
  <div class="big" style="left:34px;top:894px;width:772px;text-align:center;font-size:48px" data-in="rise .4 @w:třídu">třída D</div>
</div></div>'''

core_title = f'<div class="abs" style="left:2166px;top:1346px;font-size:32px;font-weight:680;letter-spacing:-.02em;color:var(--co);white-space:nowrap" data-at="scene-05" data-in="fade .4 @w:každé">{C["equations"]} rovnic × {cz(C["hours"])} hodin roku</div>'

# ---------------------------------------------------------------- arrows and the data travelling on them
wires = '<svg class="wires" width="3840" height="2160">' + "\n".join([
    wire("M730 520 V632", "sv", 2, "w:Server-.35", (730, 632, "d")), wire("M730 1050 V1262", "sv", 3, "-.35", (730, 1262, "d")),
    wire("M1140 1270 V1058", "ai", 3, "w:nezapíše+.4", (1140, 1058, "u")), wire("M1330 640 V528", "sv", 4, "w:liší-.2", (1330, 528, "u")),
    wire("M1450 520 V632", "hu", 4, "w:člověk+.45", (1450, 632, "d")), wire("M1450 1050 V1262", "sv", 4, "w:Potvrzené-.55", (1450, 1262, "d")),
    wire("M1850 1270 V1058", "ai", 4, "w:výkazu+.35", (1850, 1058, "u")), wire("M1925 520 V632", "hu", 4, "w:Tím+.4", (1925, 632, "d")),
    wire("M2060 845 H2152", "sv", 4, "w:končí+.2", (2152, 845, "r")), wire("M2560 1050 V1222", "sv", 5, "w:Dál", (2560, 1222, "d")),
    wire("M3410 1230 V1058", "co", 7, "-.3", (3410, 1058, "u")), wire("M3410 640 V528", "sv", 7, "w:soubory-.1", (3410, 528, "u")),
]) + "</svg>"

tokens = "".join([
    token("M730 440 V700", "sv", 2, "w:Server-.4", f"{icon('file')} soubory", 1.0),
    token("M540 740 V1120", "sv", 2, "w:uloží", "originály", .9),
    token("M940 740 V1120", "sv", 2, "w:zapíše-.1", "otisky", 1.0),
    token("M730 980 V1380", "sv", 3, "-.35", "text + obraz", 1.1),
    token("M1140 1420 V900", "ai", 3, "w:nezapíše+.35", JSN + " data", 1.2),
    token("M1330 900 V320", "sv", 4, "w:liší-.2", "otázka", .9),
    token("M1450 320 V960", "hu", 4, "w:člověk+.4", "odpověď", .9),
    token("M1450 960 V1400", "hu", 4, "w:Potvrzené-.6", "potvrzené odpovědi", 1.1),
    token("M1850 1420 V860", "ai", 4, "w:výkazu+.3", "výkaz", .9),
    token("M1960 845 H2420", "sv", 4, "w:končí+.2", "uzavřené vstupy", 1.2),
    token("M2560 900 V1500", "sv", 5, "w:Dál-.1", "vstupy", 1.1),
    token("M3410 1500 V860", "co", 7, "-.4", "výsledek", 1.0),
    token("M3410 820 V330", "sv", 7, "w:soubory-.1", "výsledek", .9),
])

over = f'''<div data-at="scene-04"><div class="abs" style="left:2094px;top:1216px;width:0;height:668px;border-left:10px dashed var(--ai);transform-origin:50% 0" data-in="growy .6 @w:končí-.3" data-out="out-fade .4 @7/w:Umělá-.5"></div>
<div class="abs" style="left:830px;top:1496px" data-in="pop .45 @w:končí-.1" data-out="out-fade .4 @5/w:Z-.6"><div style="background:var(--ai);color:#fff;border-radius:24px;font-size:56px;font-weight:700;letter-spacing:-.03em;padding:24px 46px;white-space:nowrap;box-shadow:0 30px 60px -30px #162231aa">tady umělá inteligence končí</div></div></div>'''

ROUTE = "M730 315 V1550 H1140 V845 H1330 V315 H1450 V1550 H1850 V845 H2560 V1600 H3410 V315"
lit = f'''<div data-at="scene-07">
<div class="lit ai" style="{box(48, 1218, 2044, 664)}" data-in="fade .3 @w:Umělá" data-out="out-fade .4 @w:člověk+.1"></div>
<div class="lit hu" style="{box(48, 58, 3744, 514)}" data-in="fade .3 @w:člověk" data-out="out-fade .4 @w:jádro"></div>
<div class="lit co" style="{box(2108, 1218, 1684, 664)}" data-in="fade .3 @w:jádro" data-out="out-fade .6 @voice+.9"></div></div>'''
run = f'''<svg data-at="scene-07" class="wires" width="3840" height="2160"><g data-in="fade .2 @w:Umělá-.1" data-out="out-fade .3 @w:Umělá+5.8"><path d="{ROUTE}" pathLength="1" stroke="#ffc53d" stroke-width="30" stroke-dasharray=".09 2" data-in="k-run 6 @w:Umělá-.1 lin"/></g></svg>'''

CAM = ("1920 1060 .5 @1/0; 715 352 1.42 @2/-.35 ~1.25; 735 905 1.42 @2/w:Server-.75 ~1.15; 742 1592 1.4 @3/-.45 ~1.15; "
       "1292 626 1.02 @4/-.75 ~1.25; 1650 1596 1.38 @4/w:Potvrzené-.75 ~1.2; 1800 900 1.42 @4/w:server#2-.5 ~1; 1260 1270 .76 @4/w:Tím-.3 ~1.2; "
       "2950 1500 .92 @5/-.1 ~1.5; 2575 1652 2.06 @5/w:Z-.35 ~1.35; 3302 1632 1.83 @5/w:Z#2-.45 ~1.2; "
       "3050 640 .98 @7/-.55 ~1.4; 1920 1060 .5 @7/w:Umělá-1 ~1.7")

cursor = '''<div data-at="scene-04" data-in="fade .3 @w:rozhodne-.5" data-out="out-fade .3 @w:člověk+.7"><div class="cursor" data-path="1500 560 @0; 1420 296 @w:rozhodne-.4 ~.75 click"><svg viewBox="0 0 24 24"><use href="#cursor"/></svg></div></div>'''

world = f'''<div class="viewport full"><div class="world" data-at="scene-01" data-free data-cam="{CAM}">
<div class="dots" data-in="fade .6 @{mv(.4)}"></div>{bands}{heads}{title}{store}{run}{wires}
{p1}{p2}{p4}{p5}{manual}{p7}{job}{p9}{p10}
<div class="off" data-track="{OFF}">{head_ai}{p3}{p6}</div>
{head_co}{core_title}{zone_a}{zone_b}{zone_c}{tokens}{over}{lit}{cursor}
</div></div>'''

# ---------------------------------------------------------------- scene 1: the four parts around the server
PART = [  # class, icon, name, tech, box on screen, word, the place of its header in the overview (screen px)
    ("hu", "window", "Prohlížeč", "Vue", (120, 360, 440, 240), "rozhraní", (30, 45, 150, 245)),
    ("sv", "server", "Server", "Python · FastAPI", (740, 360, 440, 240), "server", (30, 310, 150, 295)),
    ("ai", "spark", "Umělá inteligence", "OpenAI Codex", (1360, 205, 440, 240), "umělou", (30, 625, 150, 320)),
    ("co", "calc", "Výpočetní jádro", "Python · NumPy · SciPy", (1360, 515, 440, 240), "vlastní", (1060, 625, 360, 60)),
]
hub = ""
for i, (c, ic, n, tech, (x, y, w, h), word, (tx, ty, tw, th)) in enumerate(PART):
    dx, dy = tx + tw / 2 - x - w / 2, ty + th / 2 - y - h / 2
    hub += (f'<div class="ghost" style="{box(x, y, w, h)}" data-in="pop .45 @w:čtyři+{i * .09:.2f}" data-out="out-fade .2 @w:{word}+.2"></div>'
            f'<div class="abs" style="{box(x, y, w, h, f"--tx:{dx:.0f}px;--ty:{dy:.0f}px;--ts:{min(tw / w, .9):.3f};")}" data-out="k-morph .85 @{mv(i * .05)} move">'
            f'<div class="part {c}" style="inset:0" data-in="pop .5 @w:{word}-.05">{icon(ic)}<b>{n}</b><small>{tech}</small></div></div>\n')
LINK = ["M728 480 H572", "M1192 440 H1270 V325 H1348", "M1192 520 H1270 V635 H1348"]
FLY = ["M800 480 H480", "M1110 440 H1270 V325 H1430", "M1110 520 H1270 V635 H1430"]
links = f'<svg class="wires" width="1920" height="1080" data-out="out-fade .3 @{mv(0)}">' + "".join(
    f'<path d="{d}" pathLength="1" class="w" stroke="#8fa3bd" data-in="draw .6 @w:jádro+{.1 + i * .12:.2f}"/>' for i, d in enumerate(LINK)) + \
    '<path d="M960 600 V706" pathLength="1" class="w" stroke="#8fa3bd" data-in="draw .4 @w:server+.5"/></svg>'
pulses = "".join(f'<div class="tok sv" style="offset-path:path(\'{d}\')" data-in="k-along 1.1 @w:řídí+{i * .1:.2f} move">krok</div>' for i, d in enumerate(FLY))
pulses += "".join(f'<div class="tok ai" style="offset-path:path(\'M1440 325 H1270 V440 H1100\')" data-in="k-along 1.3 @w:{w} move">{JSN} data</div>' for w in ("inteligence", "vrací"))
hub_scene = f'''<section class="scene hub" data-scene="scene-01" style="background:none">
  <div class="abs" style="left:0;right:0;top:404px;display:flex;justify-content:center" data-anim="k-title .9 @w:má-.1 move" data-out="out-fade .3 @{mv(0)}"><div class="wordmark" style="font-size:170px;line-height:1.1">PENB <b>master</b></div></div>
  {links}
  <div class="store" style="{box(770, 706, 380, 96, "box-shadow:0 24px 50px -34px #162231aa;")}" data-in="rise .5 @w:server+.6" data-out="out-fade .3 @{mv(0)}">{icon("db")}<span>Databáze a soubory<br><small>SQLite · disk</small></span></div>
  {pulses}{hub}
</section>'''

page = f'''<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="utf-8">
<title>PENB master · architektura</title>
<link rel="stylesheet" href="../../film/film.css">
<link rel="stylesheet" href="arch.css">
<script>window.BOXES = {{}}; window.AUDIO = "../../out/architektura/voiceover.wav";</script>
<script src="timing.js"></script>
<script src="../../film/engine.js"></script>
</head>
<body>
<!-- Generated by architektura/build.py, do not edit by hand. Scenario: ../SCENAR.md. The matrix, the year of heating,
     the temperatures, energies, class and output hashes are from a real run of the app's core on Bytový dům A; the source
     documents, the values read from them and the changed file are illustrative. -->
<svg width="0" height="0" style="position:absolute">
  {ICONS}{MORE}</svg>
<div id="stage">
{world}
{hub_scene}
<div id="subs"><span></span></div>
</div>
<div id="hud"></div>
</body>
</html>
'''
(HERE / "film/index.html").write_text(page, encoding="utf-8", newline="\n")
print(f"film/index.html {len(page) // 1024} kB")
