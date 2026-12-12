"""Third film -> stav/film/index.html: what runs, the limit of the AI part, the dropped 3D model and how it was checked.

Scene 1 and 2 start on the last frame of the architecture film (data/diagram.webp, 2 px per diagram px) and mark what
runs. Scenes 3 to 5 are boards further down the same canvas. The family house of scenes 3 and 4 is calculated by the
app itself (tools/family_house.py, tools/make_core.py -> data/house.json, data/core.json, data/pdf-p1.png).
The 3D model and its breakup in scene 3 are an illustration of the authors' description, marked in the frame.

  python stav/build.py          (then tools/render.py with FILM_PROJECT=stav)
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HOUSE = json.loads((HERE / "data/house.json").read_text(encoding="utf-8"))
CORE = json.loads((HERE / "data/core.json").read_text(encoding="utf-8"))
NB = " "

runs = HOUSE["runs"]
assert len(runs) == 2 and runs[0]["files"]["vypocet.json"] == runs[1]["files"]["vypocet.json"] and runs[0]["input_hash"] == runs[1]["input_hash"]
assert CORE["hours"] == 8760 and CORE["balance_error_w"] < 2.5e-10 and CORE["equations"] == 41
RESULT_SHA = runs[0]["files"]["vypocet.json"]


def cz(v, dec=0):
    return f"{v:,.{dec}f}".replace(",", NB).replace(".", ",")


def icon(name):
    return f'<svg class="icon"><use href="#i-{name}"/></svg>'


def box(x, y, w, h, extra=""):
    return f"left:{x:g}px;top:{y:g}px;width:{w:g}px;height:{h:g}px;{extra}"


FILM1 = (ROOT / "film/index.html").read_text(encoding="utf-8")  # icons shared with the other films
ICONS = FILM1[FILM1.index("<symbol id="):FILM1.index("</symbol>", FILM1.index('<symbol id="cursor"')) + 9]
MORE = '''
  <symbol id="i-cube" viewBox="0 0 24 24"><path d="M12 2.8 20.5 7.5v9L12 21.2 3.5 16.5v-9z"/><path d="M3.5 7.5 12 12.2l8.5-4.7M12 12.2v9"/></symbol>
  <symbol id="i-plug" viewBox="0 0 24 24"><path d="M9 3v5M15 3v5M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0zM12 17v4"/></symbol>
  <symbol id="i-card" viewBox="0 0 24 24"><rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="M3 10h18M7 15h4"/></symbol>
  <symbol id="i-calc" viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16.5h.01M12 16.5h.01M15.5 16.5h.01"/></symbol>
  <symbol id="i-photo" viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2.5"/><circle cx="12" cy="12" r="3.5"/><path d="M8 5l1.5-2h5L16 5"/></symbol>
  <symbol id="i-scan" viewBox="0 0 24 24"><path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16M7 12h10"/></symbol>
'''

# ---------------------------------------------------------------- small pictures (illustrations, drawn here)
PHOTO = '''<svg viewBox="0 0 400 240" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#bcd7f0"/><stop offset="1" stop-color="#eaf2fa"/></linearGradient></defs>
  <rect width="400" height="240" fill="url(#sky)"/><rect y="196" width="400" height="44" fill="#9fbd86"/><rect y="196" width="400" height="5" fill="#8aa874"/>
  <rect x="40" y="128" width="10" height="70" fill="#6f5a43"/><circle cx="45" cy="118" r="34" fill="#6f9a5a"/><circle cx="62" cy="134" r="22" fill="#5f8a4c"/>
  <rect x="246" y="52" width="18" height="44" fill="#7a4a3a"/>
  <rect x="112" y="104" width="196" height="94" fill="#efe6d6" stroke="#cbbfa9" stroke-width="2"/>
  <path d="M98 108 L210 36 L322 108 Z" fill="#8c4b3a" stroke="#5e2f24" stroke-width="3" stroke-linejoin="round"/>
  <g fill="#7f9cbd" stroke="#fff" stroke-width="4"><rect x="132" y="118" width="34" height="28"/><rect x="254" y="118" width="34" height="28"/><rect x="132" y="158" width="34" height="30"/><rect x="254" y="158" width="34" height="30"/><rect x="196" y="72" width="28" height="22"/></g>
  <rect x="193" y="150" width="34" height="48" fill="#6b5843" stroke="#4f3f30" stroke-width="3"/></svg>'''

SKETCH = '''<svg viewBox="0 0 400 240" preserveAspectRatio="xMidYMid slice" fill="none" stroke="#3d4a5c" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round">
  <rect width="400" height="240" fill="#fffdf4" stroke="none"/>
  <g stroke="#e8ecf2" stroke-width="1.5">''' + "".join(f'<path d="M0 {y}H400"/>' for y in range(20, 240, 24)) + '''</g>
  <path d="M78 58 L322 61 L320 206 L76 203 Z"/><path d="M200 60 L198 140 M77 140 L262 142 M262 142 L263 205"/>
  <path d="M198 168 a28 28 0 0 1 28 -28" stroke-width="2.4"/><path d="M120 203 a26 26 0 0 0 26 -26" stroke-width="2.4"/>
  <path d="M78 36 H322 M78 30 v12 M322 30 v12" stroke-width="2.4"/><path d="M346 58 V206 M340 58 h12 M340 206 h12" stroke-width="2.4"/>
  <text x="200" y="26" text-anchor="middle" font-size="22" font-style="italic" font-family="Segoe Print, Comic Sans MS, cursive" fill="#3d4a5c" stroke="none">10,5 m</text>
  <text x="372" y="138" font-size="20" font-style="italic" font-family="Segoe Print, Comic Sans MS, cursive" fill="#3d4a5c" stroke="none" transform="rotate(90 372 138)">9 m</text>
  <text x="138" y="104" font-size="17" font-family="Segoe Print, Comic Sans MS, cursive" fill="#57697d" stroke="none">obývák</text>
  <text x="222" y="104" font-size="17" font-family="Segoe Print, Comic Sans MS, cursive" fill="#57697d" stroke="none">kuchyň</text></svg>'''

SCAN = '''<svg viewBox="0 0 400 240" preserveAspectRatio="xMidYMid slice" fill="none" stroke-linecap="round">
  <rect width="400" height="240" fill="#0f1b2b"/>
  <path d="M70 52 H214 V138 H70 Z" fill="#1d3653"/><path d="M220 54 H330 V136 H220 Z" fill="#1d3653"/><path d="M72 146 H262 V206 H72 Z" fill="#1d3653"/><path d="M268 144 H332 V208 H268 Z" fill="#1d3653"/>
  <g stroke="#f4f7fb" stroke-width="7"><path d="M70 52 H160 M180 52 H214 V138 H70 Z"/><path d="M220 54 H330 V136 H244 M228 136 H220 Z"/><path d="M72 146 H140 M162 146 H262 V206 H72 Z"/><path d="M268 144 H332 V208 H268 Z"/></g>
  <g fill="#9fb6d4" font-size="13" font-weight="600" font-family="Inter, sans-serif" letter-spacing="1"><text x="88" y="98">OBÝVACÍ POKOJ</text><text x="238" y="98">KUCHYNĚ</text><text x="92" y="182">LOŽNICE</text><text x="276" y="182">KOUPELNA</text></g><text x="388" y="232" text-anchor="end" fill="#c9d6e8" font-size="15" font-weight="600" font-family="Inter, sans-serif">Apple RoomPlan · iPhone</text></svg>'''

PLAN = '''<svg viewBox="0 0 400 240" fill="none" stroke="#1f3d73" stroke-width="2.6"><rect width="400" height="240" fill="#fff" stroke="none"/>
  <path d="M60 40 H300 V200 H60 Z" stroke-width="6"/><path d="M180 40 V130 H60 M180 130 H240 V200 M240 130 H300" stroke-width="3.5"/>
  <path d="M60 24 H300 M60 18 v12 M300 18 v12 M316 40 V200 M310 40 h12 M310 200 h12" stroke-width="1.6"/>
  <rect x="318" y="176" width="72" height="54" stroke-width="1.6"/><path d="M318 194 H390 M318 212 H390" stroke-width="1.2"/></svg>'''

REPORT = '''<svg viewBox="0 0 400 240"><rect width="400" height="240" fill="#fff"/><rect x="40" y="26" width="200" height="16" rx="3" fill="#1f3d73"/>''' + "".join(
    f'<rect x="40" y="{y}" width="{w}" height="8" rx="3" fill="#c4cedc"/>' for y, w in ((62, 320), (80, 300), (98, 316), (116, 250), (146, 320), (164, 290), (182, 310), (200, 220))) + '</svg>'

V = HOUSE["values"]
FORM = '<div class="pic" style="background:#fff;padding:22px 26px;display:flex;flex-direction:column;gap:14px">' + "".join(
    f'<div style="display:flex;justify-content:space-between;gap:14px;font-size:24px;font-weight:600;color:var(--muted);border-bottom:2px solid #edf1f6;padding-bottom:8px"><span>{a}</span><b style="color:var(--ink)">{b}</b></div>'
    for a, b in (("Vztažná plocha", f"{cz(V['reference_area.area'], 1)} m²"), ("Vytápění", "Zemní plyn"), ("Typ budovy", V["zones.uses"]))) + "</div>"

# ---------------------------------------------------------------- scene 1 and 2: the diagram of the second film
# station boxes of architektura/build.py (diagram px)
P = dict(manual=(1790, 250, 270, 270), p1=(400, 110, 630, 410), p2=(400, 640, 630, 410), p4=(1090, 640, 500, 410),
         p5=(1090, 110, 650, 410), p7=(1660, 640, 400, 410), p8=(2160, 640, 800, 410), p9=(3060, 640, 700, 410),
         p10=(3060, 110, 700, 410), core=(2120, 1230, 1660, 640), hu=(60, 70, 300, 490), sv=(60, 600, 300, 590),
         stores=(400, 1086, 702, 80), store9=(3060, 1086, 310, 80), ai=(60, 1230, 2020, 640))


def cut(name, when, pad=10):
    x, y, w, h = P[name]
    x, y, w, h = x - pad, y - pad, w + 2 * pad, h + 2 * pad
    return f'<div class="cut" style="{box(x, y, w, h)}background-position:{-x}px {-y}px" data-in="fade .5 @{when}"></div>'


def badge(name, when, text="běží", tone="g", ic="check", dx=-26, dy=8):
    x, y, w, h = P[name]
    return (f'<div class="anchor" style="left:{x + w + dx}px;top:{y - dy}px"><div class="badge {tone}" data-in="pop .45 @{when}">'
            f'{icon(ic)}{text}</div></div>')


GROUPS = [("w:ruční-.15", ["hu", "sv", "manual", "p1", "p2", "stores"], ["manual", "p1", "p2"]),
          ("w:kontroly-.15", ["p4", "p5", "p7"], ["p4", "p5", "p7"]),
          ("w:výpočet-.15", ["p8", "core"], ["p8", "core"]),
          ("w:návrh-.15", ["p9", "p10", "store9"], ["p9", "p10"])]
lights = ""
for when, cuts, badges in GROUPS:
    lights += "".join(cut(n, when) for n in cuts)
    lights += "".join(badge(n, f"{when}+{.12 + i * .1:.2f}") for i, n in enumerate(badges))

panel = f'''<div class="panel" style="{box(2104, 92, 900, 452)}" data-in="pop .5 @w:co-.1">
  <div class="kick abs" style="left:56px;top:48px">PENB master · stav</div>
  <div class="abs" style="left:54px;top:96px;font-size:92px;font-weight:750;letter-spacing:-.05em;line-height:1.08;white-space:nowrap">Co dnes běží</div>
  <div class="legend abs" style="left:58px;top:262px" data-in="fade .4 @w:ruční"><i style="background:var(--hu)"></i>běží naplno</div>
  <div class="legend abs" style="left:58px;top:346px" data-in="fade .4 @w:naplno+.35"><i style="background:var(--ai)"></i>běží s omezením</div></div>'''

x, y, w, h = P["ai"]
ai_mark = (f'<div class="ring2 ai" style="{box(x - 14, y - 14, w + 28, h + 28)}" data-in="fade .5 @w:naplno+.3"></div>'
           + badge("ai", "w:naplno+.45", "s omezením", "o", "lock", dx=-40, dy=22))

veil = '<div data-at="scene-01" style="opacity:.74"><div class="veil" data-in="fade .7 @w:co-.15"></div></div>'
scene1 = f'''<div data-at="scene-01">{lights}{ai_mark}{panel}</div>'''

ai_open = f'<div data-at="scene-02">{cut("ai", "w:umělá-.2", 6)}</div>'
callout = f'''<div data-at="scene-02">
<div class="callout" style="{box(560, 1400, 1270, 330)}" data-in="pop .55 @w:placeným-.25">
  <div class="coin" style="left:56px;top:88px">{icon("lock")}</div>
  <div class="abs" style="left:250px;top:62px;font-size:34px;font-weight:650;color:var(--ai)">rozbor podkladů umělou inteligencí</div>
  <div class="abs" style="left:250px;top:110px;font-size:58px;font-weight:750;letter-spacing:-.035em;white-space:nowrap">Vyžaduje předplatné OpenAI Codex</div>
  <div class="abs row" style="left:250px;top:206px;gap:16px;font-size:40px;font-weight:620;color:var(--text);white-space:nowrap" data-in="fade .4 @w:uživatel-.3"><span style="font-size:46px;display:flex;color:var(--ai)">{icon("user")}</span>každý uživatel musí mít vlastní</div></div>
<div class="warn" style="left:1386px;top:1356px" data-in="pop .45 @w:omezení-.25">dnes výrazné omezení</div>
<svg class="wires" width="3840" height="2160"><path d="M1195 1738 V1800 H860 V1906 M1195 1800 H1600 V1906" pathLength="1" class="w ai-s" style="stroke-width:9" stroke-dasharray="1" data-in="draw .7 @w:budoucna-.2"/></svg>
<div class="plan" style="{box(520, 1922, 680, 168)}" data-in="rise .5 @w:předplatná-.3">{icon("card")}další předplatná<span class="plantag">plán</span></div>
<div class="plan" style="{box(1240, 1922, 800, 168)}" data-in="rise .5 @w:napojení-.3">{icon("plug")}přímé napojení přes API<span class="plantag">plán</span></div></div>'''

# ---------------------------------------------------------------- scene 3: the first version and its 3D model
BX, BY = 770, 2450  # board origins on the canvas
CX, CY = 770, 4050
DX, DY = 770, 5650


def inp(x, y, w, h, ic, title, inner, when, small=""):
    small = f"<small>{small}</small>" if small else ""
    return f'<div class="inp" style="{box(x, y, w, h)}" data-in="left .55 @{when}"><header>{icon(ic)}{title}{small}</header>{inner}</div>'


W3, D3, H3, R3 = 430, 330, 270, 150  # house: width, depth, wall height, roof rise (px)
SLOPE = math.hypot(D3 / 2, R3)
ANGLE = math.degrees(math.atan2(R3, D3 / 2))


def windows(width, front):
    out = ""
    cols = [width * .2, width * .8] if not front else [width * .18, width * .82]
    for row in (40, 150):
        for c in cols:
            out += f'<div class="win" style="{box(c - 32, row, 64, 62)}"></div>'
    if front:
        out += f'<div class="door" style="{box(width / 2 - 34, 168, 68, H3 - 168)}"></div>'
    return out


def face(w, h, transform, cls, inner="", when=None, extra=""):
    anim = f' data-in="k-wall .55 @{when}"' if when else ""
    return (f'<div class="f3" style="{box(-w / 2, -h, w, h)}transform:{transform}"><div class="face {cls}"{anim}{extra}>{inner}</div></div>')


def house3d(t0):
    """Walls rise one by one from t0, the roof drops on, then a wall slips and another one is missing."""
    k = lambda i: f"w:skládali{t0 + i * .16:+.2f}"
    parts = [
        f'<div class="floor3" style="{box(-W3 / 2, -D3 / 2, W3, D3)}transform:rotateX(90deg)" data-in="fade .4 @w:skládali-.3"></div>',
        face(W3, H3, f"translateZ({D3 / 2}px)", "wallf", windows(W3, True), k(0),
             ' data-out="out-to .9 @w:nenavazovaly-.35" style="--tx:-58px;--ty:-38px;--tr:-5deg;--to-op:1"'),
        face(D3, H3, f"rotateY(90deg) translateZ({W3 / 2}px)", "wallf side", windows(D3, False), k(1),
             ' data-out="out-fade .6 @w:chyběly-.45"'),
        face(W3, H3, f"rotateY(180deg) translateZ({D3 / 2}px)", "wallf", windows(W3, False), k(2)),
        face(D3, H3, f"rotateY(-90deg) translateZ({W3 / 2}px)", "wallf side", windows(D3, False), k(3)),
        f'<div class="f3" style="{box(-D3 / 2, -H3, D3, H3)}transform:rotateY(90deg) translateZ({W3 / 2}px)"><div class="ghostf" data-in="fade .4 @w:chyběly-.1"></div></div>',
        f'<div class="f3" style="{box(-W3 / 2, -H3 - R3, W3, R3)}transform:translateZ({D3 / 2}px)"><div class="face gable" data-in="k-drop .6 @w:model-.3"></div></div>',
        f'<div class="f3" style="{box(-W3 / 2, -H3 - R3, W3, R3)}transform:rotateY(180deg) translateZ({D3 / 2}px)"><div class="face gable" data-in="k-drop .6 @w:model-.3"></div></div>',
        f'<div class="f3" style="{box(-W3 / 2 - 24, -H3 - SLOPE - 18, W3 + 48, SLOPE + 18)}transform:translateY(0) translateZ({D3 / 2 + 12}px) rotateX({ANGLE:.2f}deg)"><div class="face roof" data-in="k-drop .6 @w:model-.15" data-out="out-to .9 @w:nenavazovaly-.2" style="--ty:-30px;--tr:-4deg;--to-op:1"></div></div>',
        f'<div class="f3" style="{box(-W3 / 2 - 24, -H3 - SLOPE - 18, W3 + 48, SLOPE + 18)}transform:rotateY(180deg) translateZ({D3 / 2 + 12}px) rotateX({ANGLE:.2f}deg)"><div class="face roof dark" data-in="k-drop .6 @w:model-.05"></div></div>',
    ]
    return (f'<div class="h3d" style="{box(0, 0, 900, 860)}"><div class="rig" style="left:450px;top:680px;transform:rotateX(-20deg) rotateY(-36deg)">'
            + "".join(parts) + "</div></div>")


ARROWS = "M560 350 C640 350 660 560 720 560 M560 620 C640 620 660 580 720 580 M560 890 C640 890 660 600 720 600"
board3 = f'''<div class="board" style="{box(BX, BY, 2300, 1250)}" data-at="scene-03">
  <div class="pill" style="left:70px;top:58px" data-in="fade .4 @-.3">{icon("cube")}první verze</div>
  <h2 style="left:70px;top:124px" data-in="fade .5 @-.2">3D model budovy z mnoha vstupů</h2>
  <div class="illus" style="right:70px;top:62px" data-in="fade .4 @-.2">ilustrace</div>
  {inp(70, 250, 490, 240, "pen", "náčrt", SKETCH, "w:náčrtů-.2")}
  <div class="abs" style="left:110px;top:520px" data-in="fade .3 @w:moc-.2"><div class="inp" style="{box(0, 0, 490, 240, "transform:rotate(-4deg);opacity:.7")}"></div></div>
  <div class="abs" style="left:96px;top:512px" data-in="fade .3 @w:moc-.05"><div class="inp" style="{box(0, 0, 490, 240, "transform:rotate(3deg);opacity:.85")}"></div></div>
  {inp(70, 520, 490, 240, "photo", "fotky", f'<div class="pic">{PHOTO}</div>', "w:fotek-.2")}
  {inp(70, 790, 490, 240, "scan", "sken místností", SCAN, "w:skenů-.2")}
  <div class="pill" style="left:340px;top:466px;background:var(--ink);color:#fff" data-in="pop .4 @w:moc">+ další fotky</div>
  <div class="dim" style="left:250px;top:296px" data-in="pop .4 @w:odporovaly-.4">10,5 m</div>
  <div class="dim" style="left:250px;top:856px" data-in="pop .4 @w:odporovaly-.2">9,9 m</div>
  <svg class="wires" width="2300" height="1250"><path d="M410 380 C620 420 620 820 410 870" stroke="#c53b39" stroke-width="6" stroke-dasharray="14 12" fill="none" data-in="fade .4 @w:odporovaly"/>
    <path d="{ARROWS}" pathLength="1" class="w" stroke="#8fa3bd" data-in="draw .7 @w:skládali-.35"/></svg>
  <div class="neq" style="left:545px;top:585px" data-in="pop .4 @w:odporovaly+.1">≠</div>
  <div class="abs" style="{box(700, 170, 900, 860)}" data-anim="k-gray .8 @w:vyřadili-.2">{house3d(-.2)}</div>
  <div class="flag" style="left:1240px;top:400px" data-in="pop .45 @w:nenavazovaly-.1">stěny nenavazují</div>
  <div class="flag" style="left:760px;top:900px" data-in="pop .45 @w:chyběly">chybí stěna</div>
  <div class="stamp" style="left:880px;top:600px" data-in="pop .5 @w:vyřadili-.1">vyřazeno z této verze</div>
  <svg class="wires" width="2300" height="1250"><path d="M1600 560 H1700" pathLength="1" class="w hu-s" style="stroke-width:9" data-in="draw .5 @w:soustředili-.2"/><path d="M1682 540 L1704 560 L1682 580" class="h hu-s" style="stroke-width:9" data-in="fade .2 @w:soustředili+.2"/></svg>
  <div class="lbl" style="left:1760px;top:250px" data-in="fade .4 @w:soustředili">místo toho</div>
  <div class="paper" style="{box(1760, 300, 400, 566, "border-radius:8px")}" data-in="right .6 @w:hlavní-.3"><img src="../data/pdf-p1.png"></div>
  <div class="chip2" style="left:1760px;top:892px" data-in="rise .45 @w:správný-.15"><span class="okb">{icon("check")}</span>správný výpočet</div>
  <div class="chip2" style="left:1760px;top:978px" data-in="rise .45 @w:dokument-.15"><span class="okb">{icon("check")}</span>dokument pro specialistu</div>
</div>'''

# ---------------------------------------------------------------- scene 4: checked on inputs, not on people
def stack(x, y, w, h, ic, title, inner, when):
    return (f'<div class="stack" style="{box(x, y, w, h)}" data-in="rise .5 @{when}">'
            f'<div class="sheet2" style="transform:translate(22px,-18px) rotate(2.5deg)"></div><div class="sheet2" style="transform:translate(11px,-9px) rotate(1.2deg)"></div>'
            f'<div class="inp" style="{box(0, 0, w, h)}"><header>{icon(ic)}{title}</header>{inner}</div></div>')


def short(h):
    return f"{h[:8]}…{h[-6:]}"


board4 = f'''<div class="board" style="{box(CX, CY, 2300, 1250)}" data-at="scene-04">
  <div class="pill" style="left:70px;top:58px" data-in="fade .4 @-.3">{icon("check")}ověření</div>
  <div class="card2" style="{box(70, 140, 1060, 150)}" data-in="rise .5 @w:uživateli-.4">
    <div class="person" style="left:30px;top:20px">{icon("user")}</div>
    <div class="abs" style="left:166px;top:30px;font-size:42px;font-weight:720;white-space:nowrap">Test s reálnými uživateli</div>
    <div class="abs" style="left:166px;top:86px;font-size:32px;font-weight:600;color:var(--muted);white-space:nowrap">s touto verzí aplikace</div>
    <div class="abs" style="right:34px;top:44px;padding:10px 26px;border-radius:99px;background:#eef1f5;color:var(--text);font-size:34px;font-weight:720;white-space:nowrap" data-in="pop .4 @w:netestovali-.2">zatím neproběhl</div></div>
  <h2 style="left:70px;top:340px" data-in="fade .5 @w:ověřovali-.2">Ověřeno na vstupech</h2>
  {stack(70, 470, 500, 280, "file", "výkresy", PLAN, "w:výkresů-.25")}
  {stack(630, 470, 500, 280, "file", "zprávy", REPORT, "w:zpráv-.25")}
  {stack(70, 800, 500, 280, "photo", "fotografie", f'<div class="pic">{PHOTO}</div>', "w:fotografií-.25")}
  {stack(630, 800, 500, 280, "pen", "ruční zadání", FORM, "w:ručně-.25")}
  <div class="lbl" style="left:1230px;top:150px" data-in="fade .4 @w:jádro-.3">{HOUSE["name"]} · skutečný výpočet aplikace</div>
  <div class="card2" style="{box(1230, 210, 1000, 420)}" data-in="rise .5 @w:jádro-.2">
    <h3>{icon("calc")}Energetická bilance každé hodiny</h3>
    <div class="abs num" style="left:40px;top:110px;font-size:30px;font-weight:620;color:var(--muted)">hodina roku</div>
    <div class="abs num" style="left:40px;top:150px;font-size:100px;font-weight:760;letter-spacing:-.05em;line-height:1;color:var(--co)"><span data-count="0 {CORE["hours"]} 0 @w:každé-.1 ~2.6">0</span></div>
    <div class="row2" style="left:40px;top:290px">největší odchylka za rok <b class="num" style="color:var(--ink)">0,000{NB}000{NB}000{NB}2 W</b></div>
    <div class="row2" style="left:40px;top:344px">povolená mez <b class="num" style="color:var(--ink)">0,000{NB}1 W</b></div>
    <div class="okb" style="position:absolute;right:40px;top:140px;width:96px;height:96px;font-size:60px" data-in="pop .45 @w:bilanci">{icon("check")}</div></div>
  <div class="card2" style="{box(1230, 670, 1000, 400)}" data-in="rise .5 @w:stejných-.35">
    <h3>{icon("lock")}Stejné vstupy, stejný výsledek</h3>
    <div class="row2" style="left:40px;top:122px" data-in="wipe .6 @w:stejných">1. výpočet <span class="note" style="font-size:30px">vypocet.json</span><span class="hash">{short(RESULT_SHA)}</span></div>
    <div class="row2" style="left:40px;top:198px" data-in="wipe .6 @w:spočítá">2. výpočet <span class="note" style="font-size:30px">vypocet.json</span><span class="hash">{short(runs[1]["files"]["vypocet.json"])}</span></div>
    <div class="abs row" style="left:40px;top:290px;gap:18px;font-size:38px;font-weight:720;color:var(--hu);white-space:nowrap" data-in="pop .45 @w:výsledek-.2"><span class="okb">{icon("check")}</span>otisk SHA-256 je shodný</div></div>
</div>'''

# ---------------------------------------------------------------- scene 5: a tool for the specialist
def item(text, when, tone):
    return (f'<div class="row2" style="position:relative;font-size:44px;font-weight:680;color:var(--ink);gap:22px" data-in="rise .45 @{when}">'
            f'<span class="okb" style="background:var(--{tone})">{icon("check")}</span>{text}</div>')


board5 = f'''<div class="board" style="{box(DX, DY, 2300, 1250)}" data-at="scene-05">
  <div class="abs" style="left:0;right:0;top:110px;text-align:center" data-in="fade .5 @-.2"><span class="wordmark" style="font-size:150px;line-height:1.05">PENB <b style="color:var(--sv)">master</b></span></div>
  <div class="abs" style="left:0;right:0;top:300px;text-align:center;font-size:60px;font-weight:660;letter-spacing:-.03em;color:var(--text)" data-in="fade .5 @w:nástroj-.2">nástroj pro energetické specialisty</div>
  <div class="card2" style="{box(250, 470, 860, 470, "border-color:var(--sv-line);background:var(--sv-bg)")}" data-in="rise .5 @w:podklady-.35">
    <h3 style="color:var(--sv)">{icon("cpu")}připraví aplikace</h3>
    <div class="abs col" style="left:44px;top:150px;gap:40px">{item("podklady", "w:podklady", "sv")}{item("hodinový výpočet", "w:výpočet", "sv")}{item("nepodepsaný návrh průkazu", "w:připraví", "sv")}</div></div>
  <div class="card2" style="{box(1190, 470, 860, 470, "border-color:var(--hu-line);background:var(--hu-bg)")}" data-in="rise .5 @w:kontrola-.35">
    <h3 style="color:var(--hu)">{icon("user")}zůstává na specialistovi</h3>
    <div class="abs col" style="left:44px;top:150px;gap:40px">{item("kontrola", "w:kontrola", "hu")}{item("podpis průkazu", "w:podpis", "hu")}{item("odpovědnost", "w:zůstávají", "hu")}</div></div>
</div>'''

CAM = ("1920 1060 .5 @1/0; 1180 1630 .78 @2/-.3 ~1.5; "
       f"{BX + 1150} {BY + 625} .8 @3/-.6 ~1.7; {BX + 1000} {BY + 625} .9 @3/w:stěny-.6 ~1.3; {BX + 1150} {BY + 625} .8 @3/w:proto-.4 ~1.2; "
       f"{CX + 1150} {CY + 625} .8 @4/-.6 ~1.7; {DX + 1150} {DY + 625} .8 @5/-.6 ~1.7; {DX + 1150} {DY + 625} .76 @5/w:podpis ~3")

world = f'''<div class="viewport full"><div class="world" data-at="scene-01" data-free data-cam="{CAM}">
<div class="dots"></div><div class="diagram"></div>
{veil}{ai_open}{scene1}{callout}
{board3}{board4}{board5}
</div></div>'''

page = f'''<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="utf-8">
<title>PENB master · stav a ověření</title>
<link rel="stylesheet" href="../../film/film.css">
<link rel="stylesheet" href="../../architektura/film/arch.css">
<link rel="stylesheet" href="stav.css">
<script>window.BOXES = {{}}; window.AUDIO = "../../out/stav/voiceover.wav";</script>
<script src="timing.js"></script>
<script src="../../film/engine.js"></script>
</head>
<body>
<!-- Generated by stav/build.py, do not edit by hand. Scenario: ../SCENAR.md. The diagram is the last frame of the
     architecture film. Rodinný dům B is a made-up house calculated by the app itself (data/house.json, data/core.json);
     the 3D model, the sketch, the photo and the scan of scene 3 are illustrations, marked "ilustrace". -->
<svg width="0" height="0" style="position:absolute">
  {ICONS}{MORE}</svg>
<div id="stage">
{world}
<div id="subs"><span></span></div>
</div>
<div id="hud"></div>
</body>
</html>
'''
(HERE / "film/index.html").write_text(page, encoding="utf-8", newline="\n")
print(f"film/index.html {len(page) // 1024} kB")
