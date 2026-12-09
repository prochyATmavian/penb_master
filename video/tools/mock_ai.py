"""Example AI-mode state for the film, built with the app's own questionnaire code (studio.contract.form).

Run with the APP's Python (it imports penb-master/studio):
  ..\\..\\.venv\\Scripts\\python mock_ai.py
Writes video/data/ai-mock.json: evidence records for the illustrative documents (real SHA-256 of the files in
brand/docs) and the questionnaire the app would show if the AI had read these values from them.
The hero house was entered manually, so this AI state is ILLUSTRATIVE and is labelled so in the film.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VIDEO = HERE.parent
REPO = VIDEO.parent
os.environ.setdefault("PENB_DATA", tempfile.mkdtemp(prefix="penb-mock-"))  # never the app's runtime data
sys.path.insert(0, str(REPO / "penb-master"))
from studio import contract  # noqa: E402

docs = json.loads((VIDEO / "brand/docs/docs.json").read_text(encoding="utf-8"))
FILES = {
    "vykres-puvodni": dict(id="f-vykres", role="floorplan", note=""),
    "technicka-zprava": dict(id="f-zprava", role="document", note=""),
    "popis-majitele": dict(id="f-popis", role="description", note=""),
}
evidence = []
for key, meta in FILES.items():
    d = docs[key]
    evidence.append(dict(id=meta["id"], filename=d["file"], sha256=d["sha256"], bytes=d["bytes"],
                         kind="document", studio_role=meta["role"], created="2026-12-09T09:12:00+00:00",
                         pages=1, preview=key != "popis-majitele"))


def obs(value, doc, locator, quality="complete"):
    f = FILES[doc]
    return dict(value=value, quality=quality, filename=docs[doc]["file"], page=1, locator=locator, asset_id=f["id"])


extraction = {
    "identity.address": [obs("nám. Osvobození 213, 679 71 Lysice", "vykres-puvodni", "razítko · Místo"),
                         obs("nám. Osvobození 213, 679 71 Lysice", "popis-majitele", "1. odstavec")],
    "identity.parcel": [obs("k. ú. Lysice [689661], parc. č. st. 112", "vykres-puvodni", "razítko · Pozemek")],
    "identity.period": [obs("Nová střecha 2010, zateplená fasáda", "technicka-zprava", "3. Střecha a okna", quality="partial")],
    "reference_area.area": [obs(210.0, "vykres-puvodni", "Tabulka ploch · Celkem vytápěná plocha")],
    "geometry.volume": [obs(655.0, "vykres-puvodni", "Tabulka ploch · Obestavěný prostor")],
    "zones.uses": [obs("Rodinný dům se dvěma byty, vytápěné 1. NP a obytné podkroví", "technicka-zprava", "1. Základní údaje")],
    "zones.flats": [obs(2, "technicka-zprava", "1. Základní údaje"), obs(2, "popis-majitele", "1. odstavec")],
    "opaque.walls": [obs("Zdivo z cihel a tvárnic tl. 400 mm, kontaktní zateplovací systém z EPS 70F", "technicka-zprava", "2. Obvodové stěny")],
    "heating.kind": [obs("electric", "technicka-zprava", "4. Vytápění a teplá voda"), obs("electric", "popis-majitele", "1. odstavec")],
    "heating.equipment": [obs("Centrální elektrokotel, teplovodní otopná soustava s radiátory", "technicka-zprava", "4. Vytápění a teplá voda")],
    "ventilation.kind": [obs("natural", "technicka-zprava", "5. Větrání")],
    "cooling.present": [obs("no", "technicka-zprava", "5. Větrání")],
    "renewables.pv": [obs("no", "technicka-zprava", "6. Obnovitelné zdroje"), obs("no", "popis-majitele", "1. odstavec")],
}
form = contract.form(extraction, {})
form["token"] = "video-mock"
out = dict(evidence=evidence, form=form,
           extracted=[dict(key=k["key"], label=k["label"], value=k["value"], sources=k["sources"]) for k in form["known"]])
(VIDEO / "data").mkdir(exist_ok=True)
(VIDEO / "data/ai-mock.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"known {len(form['known'])}, questions {len(form['questions'])}, remaining {form['remaining']}")
for k in form["known"]:
    print("  known", k["key"], "=", k["value"])
