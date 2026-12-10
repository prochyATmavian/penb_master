"""Run the CURRENT app on its own EMPTY data folder, with the film's projects (Bytový dům A, see tools/house.py).

Run with the APP's Python from video/ (keep it running while the capture scripts work):
  ../.venv/Scripts/python tools/app_copy.py [folder for the data]
- http://127.0.0.1:8789, the user's app and database are never opened (PENB_DATA points at the new folder).
- empty:  a project without documents
- files:  the three illustrative documents (make_docs.py) uploaded through the app's own code
- done:   the same with a finished analysis. The analysis RESULT is example data written the way studio.extract
          stores it; from there on the questionnaire, the prefilled form and the source links are the app's own work.
- result: the same project with the form completed (the missing window picked from the catalogue, the remaining values
          from the app's anonymized example) and calculated by the app's own "Vypracovat PENB" endpoint.
- Writes data/app-copy.json with the project ids, the run id, its input hash and its duration.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import house as H

VIDEO, REPO = H.VIDEO, H.REPO
PORT = 8789
URL = f"http://127.0.0.1:{PORT}/"

copy = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="penb-video-app-"))
data = copy / "data"
shutil.rmtree(data, ignore_errors=True)
data.mkdir(parents=True)
os.environ.update(PENB_DATA=str(data), REBUILD_ROOT=str(REPO), PYTHONDONTWRITEBYTECODE="1")
arial = Path("C:/Windows/Fonts/arial.ttf")
if "PENB_FONT_DIR" not in os.environ and arial.is_file():   # studio/pdf_fonts.py knows only macOS and Linux paths
    fonts = copy / "fonts"
    fonts.mkdir(exist_ok=True)
    shutil.copy(arial, fonts / "Regular.ttf")
    shutil.copy(arial.with_name("arialbd.ttf"), fonts / "Bold.ttf")
    os.environ["PENB_FONT_DIR"] = str(fonts)
sys.path[:0] = [str(REPO), str(REPO / "penb-master")]

import uvicorn  # noqa: E402
from studio import contract, evidence, records, server  # noqa: E402
from studio.engine import DATA, native, store  # noqa: E402

assert Path(DATA).resolve() == data.resolve(), DATA

DOCS = json.loads((VIDEO / "brand/docs/docs.json").read_text(encoding="utf-8"))
ROLES = {"vykres-puvodni": "floorplan", "technicka-zprava": "document", "popis-spravce": "description"}


def project(with_files):
    doc = native.create(native.Create(name=H.NAME))
    if with_files:
        items = [(DOCS[k]["file"], io.BytesIO((VIDEO / "brand/docs" / DOCS[k]["file"]).read_bytes()), r) for k, r in ROLES.items()]
        for item in items:
            doc = evidence.ingest(doc.id, [item])
    return doc


def analysis(doc):
    ids = {a["filename"]: a["id"] for a in doc.evidence}

    def obs(value, key, locator, quality="complete"):
        return dict(value=value, quality=quality, filename=DOCS[key]["file"], page=1, locator=locator, asset_id=ids[DOCS[key]["file"]])

    V, Z, M = "vykres-puvodni", "technicka-zprava", "popis-spravce"
    facts = {
        "identity.address": [obs(H.R["identity.address"], V, "razítko · Místo")],
        "identity.period": [obs(H.R["identity.period"], Z, "1. Základní údaje")],
        "reference_area.area": [obs(H.AREA, V, "Tabulka ploch · Celkem vytápěná plocha")],
        "geometry.volume": [obs(H.VOLUME, V, "Tabulka ploch · Obestavěný prostor")],
        "zones.uses": [obs(H.USES, Z, "1. Základní údaje")],
        "zones.flats": [obs(H.FLATS, Z, "1. Základní údaje"), obs(H.FLATS, M, "2. řádek")],
        "opaque.walls": [obs("Keramické zdivo s vnějším zateplením, dvě skladby", Z, "2. Obvodové stěny")],
        "heating.kind": [obs("district", Z, "4. Vytápění a teplá voda"), obs("district", M, "2. řádek")],
        "heating.equipment": [obs(H.EQUIPMENT, Z, "4. Vytápění a teplá voda")],
        "ventilation.kind": [obs("natural", Z, "5. Větrání")],
        "cooling.present": [obs("no", Z, "5. Větrání")],
        "renewables.pv": [obs("no", Z, "6. Obnovitelné zdroje"), obs("no", M, "3. řádek")],
    }
    page = lambda key, **kw: dict(dict(calculation_values=[], calculation_surfaces=[], heated_storeys=[], room_schedules=[],
                                       uniform_clear_height_m=None, asset_id=ids[DOCS[key]["file"]], page=1, filename=DOCS[key]["file"],
                                       notes="", legible=True, fields=[], method="visual", characters=0), **kw)
    value = lambda key, v, locator: dict(key=key, value=v, state="existing", locator=locator)
    pages = [page(V, calculation_values=[value("perimeter_m", H.PERIMETER, "Tabulka ploch · Exponovaný obvod"), value("clear_height_m", H.A["clear_height_m"], "Řez A–A")],
                  calculation_surfaces=H.surfaces("Výkaz fasád"), notes="Půdorys 2. NP, řez A–A, tabulka ploch a výkaz fasád."),
             page(Z, calculation_values=[value(k, H.S[k], "4. Vytápění a teplá voda") for k in ("heating_distribution_pct", "heating_emission_pct")],
                  notes="Konstrukce, vytápění, větrání a obnovitelné zdroje."),
             page(M, notes="Popis domu od správce.", method="text")]
    result = dict(source_sha=records.source_hash(doc), contract=contract.VERSION, facts=facts, pages=pages)
    records.write(records.directory(doc.id) / "extraction.json", result)
    job = store.new_job(doc.id, server.ANALYSIS, doc.revision)
    store.put_job(dict(job, status="complete", progress="Rozbor dokončen", started=job["created"], finished=store.now(),
                       result=dict(pages=len(pages), fields=len(facts))))


def call(path, body=None):
    req = urllib.request.Request(URL + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Origin": URL.rstrip("/")})
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def calculate(doc):
    """Complete the prefilled form the way the film does it and run "Vypracovat PENB"."""
    path = f"studio/projects/{doc.id}/manual?from_extraction=true"
    view = call(path)
    draft = view["draft"]
    draft["values"].update(H.draft_values({f["key"] for g in view["groups"] for f in g["fields"]}))
    for e in draft["elements"]:
        if e.get("name") == H.MISSING["name"]:
            assert e["u"] is None, e
            e.update({k: H.CATALOG[k] for k in ("u", "glazing_g")})
    view = call(path + "&calculate=true", dict(revision=view["revision"], token=view["token"], own=False, values=draft["values"],
                                               elements=draft["elements"], bridges=draft.get("bridges", []), lights=draft.get("lights", [])))
    while view["job"]["status"] not in ("complete", "failed"):
        time.sleep(0.5)
        view = call(path)
    if view["job"]["status"] == "failed":
        raise SystemExit(view["job"]["error"])
    job = store.get_job(view["job"]["id"])
    took = (datetime.fromisoformat(job["finished"]) - datetime.fromisoformat(job["started"])).total_seconds()
    return dict(run=job["id"], input_hash=job["input_hash"], seconds=round(took, 1))


def prepare():
    while not app.started:
        time.sleep(0.2)
    empty, files, done, result = project(False), project(True), project(True), project(True)
    analysis(done)
    analysis(result)
    info = calculate(result)
    (VIDEO / "data/app-copy.json").write_text(json.dumps(dict(url=URL, data=data.as_posix(), fonts=os.environ.get("PENB_FONT_DIR", ""), empty=empty.id, files=files.id,
                                                              done=done.id, result=result.id, **info), indent=1), encoding="utf-8")
    print("ready", info, flush=True)


app = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, access_log=False, log_level="warning"))
threading.Thread(target=prepare, daemon=True).start()
app.run()
