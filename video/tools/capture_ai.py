"""Capture the REAL PENB master UI in AI mode with example data (run after capture_ui.py).

The hero house has no AI run, so the AI-mode states are shown with the illustrative documents from
make_docs.py and the questionnaire from mock_ai.py. Only the browser sees the example data: the
project API answers for the id "demo-ai" are served by Playwright, nothing is sent to or saved by the app.
Every write request is aborted. Adds the shots to brand/screens/boxes.json and film/boxes.js.
"""
import io
import json
import time
from datetime import datetime, timedelta, timezone

from PIL import Image
from playwright.sync_api import sync_playwright

from common import BRAND, ROOT

APP = "http://127.0.0.1:8788/"
HERO = "4a2499ff-82c9-4cf6-8660-264e3f64e8b4"
DEMO = "demo-ai"
OUT = BRAND / "screens"
DOCS = BRAND / "docs"
mock = json.loads((ROOT / "data/ai-mock.json").read_text(encoding="utf-8"))
boxes = json.loads((OUT / "boxes.json").read_text(encoding="utf-8"))
FILE_PNG = {"f-vykres": "vykres-puvodni.png", "f-zprava": "technicka-zprava.png", "f-popis": "popis-majitele.png"}
state = {}


def thumb(fid):
    im = Image.open(DOCS / FILE_PNG[fid]).convert("RGB")
    im.thumbnail((640, 640))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def handler(route):
    req, url = route.request, route.request.url
    path = url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
    if req.method != "GET":
        print("  blocked", req.method, url)
        return route.abort()
    if path == "studio/projects":
        listing = json.loads(route.fetch().text())
        listing.insert(0, dict(id=DEMO, name=state["doc"]["name"], processed_at=None, phase=state["phase"], cancelled=False))
        return route.fulfill(json=listing)
    if path == f"studio/projects/{DEMO}":
        return route.fulfill(json=state)
    if path.startswith(f"api/projects/{DEMO}/assets/"):
        fid = path.split("/")[4]
        if path.endswith("/thumbnail"):
            return route.fulfill(body=thumb(fid), content_type="image/png")
        return route.fulfill(body=(DOCS / FILE_PNG[fid]).read_bytes(), content_type="image/png")
    return route.continue_()


def box(pg, loc):
    loc = loc.first
    try:
        loc.wait_for(state="visible", timeout=4000)
    except Exception:
        print(f"  ! not visible: {loc}")
        return None
    b = loc.evaluate("e => { const r = e.getBoundingClientRect(); return [r.left + scrollX, r.top + scrollY, r.width, r.height]; }")
    return [round(v, 1) for v in b]


def view_shot(pg, name, marks):
    """What is on screen at 1440x810 (sticky bars stay where the user sees them); boxes in viewport space."""
    pg.wait_for_timeout(500)
    pg.screenshot(path=OUT / f"{name}.png")
    def vbox(loc):
        try:
            loc.first.wait_for(state="visible", timeout=3000)
        except Exception:
            print(f"  ! not visible: {loc}"); return None
        return [round(v, 1) for v in loc.first.evaluate("e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }")]
    boxes[name] = dict(size=[1440, 810], marks={k: vbox(v) for k, v in marks.items()})
    print(f"{name}: view {[k for k, v in boxes[name]['marks'].items() if v]}")


def shot(pg, name, marks):
    pg.wait_for_timeout(600)
    pg.screenshot(path=OUT / f"{name}.png", full_page=True)
    size = pg.evaluate("[document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
    boxes[name] = dict(size=size, marks={k: box(pg, v) for k, v in marks.items()})
    print(f"{name}: {size} {[k for k, v in boxes[name]['marks'].items() if v]}")


with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 810}, device_scale_factor=2)
    ctx.route("**/*", handler)
    pg = ctx.new_page()
    hero = json.loads(pg.request.get(f"{APP}studio/projects/{HERO}").text())
    doc = dict(hero["doc"], id=DEMO, evidence=[])
    now = datetime.now(timezone.utc)
    base = dict(doc=doc, phase="upload", sample=False, counts=hero.get("counts", {}), job=None)

    def load(**kw):
        state.clear()
        state.update(json.loads(json.dumps(base)), **kw)
        pg.goto(f"{APP}?projekt={DEMO}", wait_until="networkidle")
        pg.wait_for_timeout(900)

    # 1 · empty project, AI mode
    load()
    shot(pg, "ai-empty", dict(drop=pg.locator(".picker"), stepper=pg.locator(".step-list"), toggle=pg.locator(".mode-switch"),
                              process=pg.get_by_role("button", name="Zpracovat podklady"), title=pg.locator("#project-title")))
    # 2 · the three documents uploaded
    load(doc=dict(doc, evidence=mock["evidence"]))
    shot(pg, "ai-files", dict(files=pg.locator(".tiles, .files-list").first, process=pg.get_by_role("button", name="Zpracovat podklady"),
                              stepper=pg.locator(".step-list"), toggle=pg.locator(".mode-switch")))
    # 3 · analysis running: the drawing is read, the report is being read, the note waits
    started = (now - timedelta(seconds=41)).isoformat()
    job = dict(id="video-job", status="running", progress="Čtu technicka-zprava.pdf", created=started, started=started,
               analysis=dict(done=1, total=3, eta_at=time.time() + 25,
                             files={"f-vykres": dict(done=1, total=1), "f-zprava": dict(done=0, total=1, active=True),
                                    "f-popis": dict(done=0, total=1)}))
    load(doc=dict(doc, evidence=mock["evidence"]), phase="analyzing", job=job, analyzed_pages={"f-vykres": 1})
    shot(pg, "ai-analyzing", dict(files=pg.locator(".tiles, .files-list").first, stepper=pg.locator(".step-list")))
    # 4 · questionnaire: values taken over from the documents (with sources) + what is still missing
    finished = (now - timedelta(seconds=2)).isoformat()
    load(doc=dict(doc, evidence=mock["evidence"]), phase="questions", form=mock["form"], remaining=mock["form"]["remaining"],
         job=dict(job, status="complete", finished=finished, analysis=None), analyzed_pages={"f-vykres": 1, "f-zprava": 1, "f-popis": 1})
    pg.set_viewport_size({"width": 1440, "height": 810})
    pg.locator("details.known > summary").click()
    pg.wait_for_timeout(400)
    known = pg.locator("details.known article")
    area = known.filter(has_text="vytápěných podlaží").first
    view_shot(pg, "ai-q1", dict(summary=pg.locator("details.known > summary"), first=known.first, next=pg.get_by_text("Další otázka", exact=False),
                                stepper=pg.locator(".step-list"), toggle=pg.locator(".mode-switch"),
                                manual=pg.locator(".mode-switch").get_by_text("Ručně")))
    area.evaluate("e => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 250)")
    view_shot(pg, "ai-q2", dict(area=area, area_link=area.locator("a").first, area_value=area.locator("p").first,
                                volume=known.filter(has_text="vnější objem").first,
                                volume_link=known.filter(has_text="vnější objem").first.locator("a").first))
    group = pg.locator("details.qgroup").first
    group.evaluate("e => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 140)")
    view_shot(pg, "ai-q3", dict(group=group, summary=group.locator("summary"), field=group.locator("input, textarea, select").first,
                                verify=group.locator("details summary").filter(has_text="Údaje k ověření").first,
                                next=pg.get_by_text("Další otázka", exact=False)))
    b.close()

(OUT / "boxes.json").write_text(json.dumps(boxes, ensure_ascii=False, indent=1), encoding="utf-8")
(ROOT / "film/boxes.js").write_text("window.BOXES = " + json.dumps(boxes, ensure_ascii=False) + ";\n", encoding="utf-8")
