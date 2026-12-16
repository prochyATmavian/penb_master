"""Atomic intake of original files, including a view of SketchUp attachments."""

import hashlib
import json
import shutil
import zipfile
from contextlib import ExitStack
from pathlib import Path
from uuid import UUID, uuid4
from .engine import DATA, ROOT, native, store

SAMPLE = ROOT / "testovací vzorek" / "BD - Třeboňská 672"
REFERENCE = (
    ROOT
    / "testovací vzorek"
    / "PENB pro výsledné srovnání pro BD - Třeboňská 672"
    / "PENB - BD - Třeboňská 672.pdf"
)
SKETCH = {".skb", ".skp"}
FORMATS = native.evidence_tools.IMAGE_SUFFIXES | native.evidence_tools.DOCUMENT_SUFFIXES | SKETCH | {".ifc"}
MAX_DOCUMENTS = 60
ROLES = {"document", "floorplan", "section", "construction", "systems", "photo", "description"}


def document_count(doc):
    return sum(1 for a in doc.evidence if not any(a.get(k) for k in
               ("sketch_original_id", "studio_answers", "studio_intake")))


def can_change(asset):
    return not any(asset.get(key) for key in ("studio_intake", "studio_from_intake", "studio_intake_topics",
                                             "studio_answers", "sketch_original_id"))


def ingest(project_id, items, *, sample=False, intake=False, intake_topics=None, intake_picks=None, replace_id=None):
    doc = store.get(project_id)
    retired = []
    if replace_id:
        original = next((a for a in doc.evidence if a["id"] == replace_id), None)
        if not original or not can_change(original):
            raise ValueError("Tento podklad nelze upravit. Můžete přidat nový soubor.")
        retired = [a for a in doc.evidence if a["id"] == replace_id or a.get("sketch_original_id") == replace_id]
        if any(str(UUID(a["id"])) != a["id"] for a in retired):
            raise ValueError("Podklad nemá platný identifikátor.")
        doc.evidence = [a for a in doc.evidence if a not in retired]
    existing = {(a["filename"], a["sha256"]): a for a in doc.evidence}

    def label(asset, topic):
        if topic and topic not in asset.setdefault("studio_intake_topics", []):
            asset["studio_intake_topics"].append(topic)

    reserved = 0
    if not intake:
        with store.connect() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='intake_files'").fetchone():
                reserved = db.execute("SELECT count(*) FROM intake_files WHERE pid=?", (project_id,)).fetchone()[0]
    created = []
    try:

        def add(name, stream, role, *, origin=None, intake_note=False, topic=None):
            name = Path(name).name
            ext = Path(name).suffix.lower()
            if role not in ROLES or ext not in FORMATS or len(name.encode()) > 240:
                raise ValueError(f"Nepodporovaný typ nebo název souboru: {name[:150]}")
            folder = DATA / "evidence" / doc.id / str(uuid4())
            folder.mkdir(parents=True)
            created.append(folder)
            path = folder / name
            size = 0
            digest = hashlib.sha256()
            with path.open("xb") as target:
                while chunk := stream.read(1024 * 1024):
                    size += len(chunk)
                    if size > 100 * 1024**2:
                        raise ValueError(f"{name} přesahuje 100 MB.")
                    target.write(chunk)
                    digest.update(chunk)
            if not size:
                raise ValueError(f"Soubor {name} je prázdný.")
            key = (name, digest.hexdigest())
            if key in existing and not intake_note:
                if replace_id and not origin:
                    raise ValueError("Tento soubor už v projektu je. Původní podklad zůstal zachován.")
                label(existing[key], topic)
                shutil.rmtree(folder)
                return
            if not origin and not intake_note and document_count(doc) + reserved >= MAX_DOCUMENTS:
                raise ValueError(f"Projekt pojme nejvýše {MAX_DOCUMENTS} dokumentů včetně příloh dotazníku.")
            if len(doc.evidence) >= 200:
                raise ValueError("Jeden projekt pojme nejvýše 200 podkladů včetně náhledů.")
            kind = "document"
            if ext in native.evidence_tools.IMAGE_SUFFIXES:
                kind = "photo" if role == "photo" else "floorplan" if role == "floorplan" else "document"
            if ext == ".ifc":
                kind = "ifc"
            asset = dict(
                id=folder.name,
                filename=name,
                sha256=key[1],
                bytes=size,
                kind=kind,
                studio_role=role,
                created=store.now(),
                pages=1,
                preview=False,
            )
            if intake:
                asset["studio_from_intake"] = True
            if intake_note:
                asset["studio_intake"] = True
                if intake_picks:
                    asset["studio_intake_picks"] = intake_picks
            if origin:
                asset["sketch_original_id"] = origin
            doc.evidence.append(asset)
            label(asset, topic)
            existing[key] = asset
            if ext in SKETCH:
                asset["kind"] = "sketchup"
                asset["note"] = "Archiv modelu. Pro měřitelné rozměry slouží výkres nebo export IFC."
                if zipfile.is_zipfile(path):
                    with zipfile.ZipFile(path) as archive:
                        if "doc_thumbnail.png" in archive.namelist():
                            info = archive.getinfo("doc_thumbnail.png")
                            if info.file_size <= 12 * 1024**2:
                                with archive.open(info) as preview:
                                    add(name + " – náhled.png", preview, "document", origin=asset["id"])
                return
            if ext != ".ifc":
                try:
                    inspection = native.evidence_tools.describe(path)
                except Exception as exc:
                    raise ValueError(f"Nelze přečíst {name}: {str(exc)[:240]}") from exc
                (folder / "inspection.json").write_text(json.dumps(inspection, ensure_ascii=False))
                asset.update(
                    pages=inspection["pages"],
                    preview=ext == ".pdf" or ext in native.evidence_tools.IMAGE_SUFFIXES,
                )

        for i, (name, stream, role) in enumerate(items):
            add(name, stream, role, intake_note=intake and i == 0, topic=(intake_topics or {}).get(i))
        if sample:
            doc.name = "BD Třeboňská 672"
        if doc.evidence == store.get(project_id).evidence and not sample:
            return doc
        description = "Nahrání dokumentace budovy"
        if replace_id:
            description = "Nahrazení podkladu" if created else "Odstranění podkladu"
        saved = store.save(doc, expected=doc.revision, description=description)
    except BaseException:
        for folder in created:
            shutil.rmtree(folder, ignore_errors=True)
        raise
    # Keep originals until the replacement passes every check and the revision commits.
    for asset in retired:
        shutil.rmtree(DATA / "evidence" / doc.id / asset["id"], ignore_errors=True)
    return saved


def import_sample(doc):
    if doc.evidence:
        raise ValueError("Vzorek načtěte do prázdného projektu.")
    files = sorted(
        p for p in SAMPLE.rglob("*") if p.is_file() and p.suffix.lower() in FORMATS and not p.is_symlink()
    )
    if not files:
        raise ValueError("Složka s dokumentací testovací budovy není dostupná.")
    with ExitStack() as stack:
        result = ingest(
            doc.id,
            [
                (p.name, stack.enter_context(p.open("rb")), "photo" if p.parent == SAMPLE else "floorplan")
                for p in files
            ],
            sample=True,
        )
    return result
