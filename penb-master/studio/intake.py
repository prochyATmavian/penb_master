"""Shared, versioned intake drafts and a single handoff to project evidence."""

import hashlib
import io
import json
import re
import secrets
import time
import zipfile
from pathlib import Path

from fastapi import HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import evidence
from .engine import store

FIELDS = {
    "address": "Kde budova stojí? Napište ulici, číslo domu a obec.",
    "scope": "Posuzuje se celý dům, nebo jen jeho část? Kdy byl postaven nebo upraven?",
    "use": "Kdo budovu používá, kolik lidí v ní obvykle bývá a kdy?",
    "purpose": "Proč průkaz potřebujete a jaký stav má zachycovat?",
    "heat": "Jak se topí a připravuje teplá voda? Kde je zařízení umístěné?",
    "air": "Jak se větrá? Je někde chlazení nebo úprava vlhkosti?",
    "other": "Má budova fotovoltaiku, solární ohřev, venkovní stínění nebo jiné vybavení?",
}
# Keys identify attachment slots as well as picker groups. Values use the exact Czech
# labels shown to the respondent so the handoff is legible without the catalogue.
def picker(key, label, *choices, equipment=False):
    return dict(key=key, label=label, choices=choices, equipment=equipment)


PICKERS = {
    "scope": [picker("extent", "Rozsah posouzení", "Celá budova", "Část budovy")],
    "use": [picker("usage", "Využití budovy", "Rodinný dům", "Bytový dům", "Kanceláře", "Škola",
                   "Obchod nebo služby", "Smíšené využití"),
            picker("schedule", "Kdy se budova používá", "Celoročně", "V pracovní dny", "Sezónně", "Příležitostně")],
    "purpose": [picker("reason", "Účel průkazu", "Prodej", "Pronájem", "Novostavba", "Rekonstrukce", "Dotace"),
                picker("state", "Posuzovaný stav", "Současný stav", "Navrhovaný stav", "Skutečné provedení"),
                picker("project", "Bude průkaz součástí projektové dokumentace?", "Ano", "Ne"),
                picker("authority", "Užívá budovu orgán veřejné moci?", "Ano", "Ne"),
                picker("access", "Je budova určená pro návštěvy veřejnosti?", "Ano", "Ne")],
    "heat": [picker("heating", "Vytápění", "Plynový kotel", "Tepelné čerpadlo", "Dálkové vytápění",
                    "Elektrický kotel", "Elektrické přímotopy", "Kotel na tuhá paliva", "Kamna nebo krb",
                    "Více zdrojů", equipment=True),
             picker("dhw", "Ohřev vody", "Společně s vytápěním", "Elektrický bojler", "Průtokový ohřívač",
                    "Tepelné čerpadlo", "Centrální dodávka teplé vody", "Bez ohřevu vody", equipment=True)],
    "air": [picker("ventilation", "Větrání", "Otevíráním oken", "Odtahové ventilátory",
                   "Nucené větrání s rekuperací", "Nucené větrání bez rekuperace", equipment=True),
            picker("cooling", "Chlazení", "Bez chlazení", "Klimatizace v části budovy",
                   "Chlazení celé budovy", equipment=True),
            picker("humidity", "Je instalované zařízení pro úpravu vlhkosti?", "Ano", "Ne")],
    "other": [picker("pv", "Fotovoltaika", "Je instalovaná", "Není instalovaná", equipment=True),
              picker("solar", "Solární ohřev vody", "Je instalovaný", "Není instalovaný", equipment=True),
              picker("other_source", "Je kromě fotovoltaiky další obnovitelný zdroj?", "Ano", "Ne"),
              picker("shading", "Venkovní stínění", "Venkovní žaluzie", "Rolety", "Markýzy",
                     "Pevné stínění", "Více druhů stínění", "Bez venkovního stínění")],
}
SLOTS = {g["key"]: g["label"] for groups in PICKERS.values() for g in groups if g["equipment"]}
NAME = "Vstupní dotazník k budově.txt"
FORMATS = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".docx", ".txt"}
DOCUMENT_TYPES = {
    "auto": "Bez upřesnění", "floorplan": "Půdorys", "section": "Řez nebo pohled",
    "construction": "Skladba konstrukce", "systems": "Technická zařízení",
    "document": "Technická zpráva nebo jiný dokument", "photo": "Fotodokumentace",
}
MIB = 1024**2
MAX_FILES = evidence.MAX_DOCUMENTS
MAX_FILE = 100 * MIB
MAX_PACKAGE = 200 * MIB
MAX_BODY = MAX_PACKAGE + MIB  # Multipart headers, file names and questionnaire answers.

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS intake_invites (
        pid TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE, expires INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS intake_drafts (
        pid TEXT PRIMARY KEY, version INTEGER NOT NULL, saved_at TEXT NOT NULL,
        answers TEXT NOT NULL, files TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS intake_files (
        pid TEXT NOT NULL, id TEXT NOT NULL, body BLOB NOT NULL, PRIMARY KEY(pid,id))""")


def status(doc):
    return next((a for a in doc.evidence if a.get("studio_intake")), None)


def issue(pid, revoke=False):
    from .server import require_phase

    require_phase(pid, "upload", "analysis_failed")
    if status(store.get(pid)):
        raise HTTPException(409, "Dotazník už byl odevzdán.")
    with store.connect() as db:
        if revoke:
            db.execute("DELETE FROM intake_invites WHERE pid=?", (pid,))
            return {"revoked": True}
        token = secrets.token_urlsafe(32)
        expires = int(time.time()) + 14 * 86400
        db.execute(
            "INSERT OR REPLACE INTO intake_invites VALUES (?,?,?)",
            (pid, hashlib.sha256(token.encode()).hexdigest(), expires),
        )
    return {"token": token, "expires": expires}


def recipient(request):
    token = request.headers.get("x-penb-intake", "")
    if TOKEN.fullmatch(token):
        with store.connect() as db:
            row = db.execute(
                "SELECT pid FROM intake_invites WHERE digest=? AND expires>?",
                (hashlib.sha256(token.encode()).hexdigest(), time.time()),
            ).fetchone()
            if row:
                return row[0]
    raise HTTPException(404, "Odkaz už není platný. Požádejte specialistu o nový.")


def require_open(pid):
    from .server import require_phase

    if status(store.get(pid)):
        raise HTTPException(409, "Dotazník už byl odevzdán.")
    require_phase(pid, "upload", "analysis_failed")


def current_draft(db, pid):
    row = db.execute("SELECT * FROM intake_drafts WHERE pid=?", (pid,)).fetchone()
    if not row:
        return dict(version=0, saved_at=None, answers={}, files=[])
    return dict(version=row["version"], saved_at=row["saved_at"],
                answers=json.loads(row["answers"]), files=json.loads(row["files"]))


def form_data(draft, used_files):
    return dict(fields=FIELDS, pickers=PICKERS, draft=draft,
                documents=dict(types=DOCUMENT_TYPES, formats=sorted(evidence.FORMATS),
                               max_files=max(0, MAX_FILES-used_files), max_file=MAX_FILE, max_bytes=MAX_PACKAGE))


def open_form(pid):
    require_open(pid)
    with store.connect() as db:
        return form_data(current_draft(db, pid), evidence.document_count(store.get(pid)))


def attachment(pid, file_id):
    require_open(pid)
    with store.connect() as db:
        row = db.execute("SELECT body FROM intake_files WHERE pid=? AND id=?", (pid, file_id)).fetchone()
    if not row:
        raise HTTPException(404, "Příloha už není v dotazníku.")
    return Response(content=row["body"], media_type="application/octet-stream",
                    headers={"Content-Disposition": "attachment", "Cache-Control": "no-store"})


def answers_from(raw):
    values = json.loads(raw)
    if not isinstance(values, dict) or values.keys() - FIELDS.keys():
        raise ValueError("Neplatné otázky dotazníku.")
    answers = {}
    for key, value in values.items():
        # Accept the previous form's plain string and its explicit unknown (null).
        if value is None or isinstance(value, str):
            value = dict(text=value or "", unknown=value is None)
        if not isinstance(value, dict) or value.keys() - {"text", "unknown", "picks"}:
            raise ValueError("Neplatná odpověď.")
        text, unknown, picks = value.get("text", ""), value.get("unknown", False), value.get("picks", {})
        if not isinstance(text, str) or len(text) > 3000 or not isinstance(unknown, bool):
            raise ValueError("Zkontrolujte odpověď na otázku: " + FIELDS[key])
        groups = {g["key"]: g["choices"] for g in PICKERS.get(key, [])}
        if not isinstance(picks, dict) or any(k not in groups or v not in groups[k] for k, v in picks.items()):
            raise ValueError("Neplatná volba odpovědi.")
        answers[key] = dict(text=text.strip(), unknown=unknown, picks=picks)
    return answers


def receipt(answers, files):
    lines = ["Vstupní dotazník k budově"]
    for key, label in FIELDS.items():
        value = answers.get(key, {})
        parts = []
        if value.get("unknown"):
            parts.append("Odpověď není známa.")
        else:
            for g in PICKERS.get(key, []):
                selection = value.get("picks", {}).get(g["key"])
                if selection:
                    parts.append(f"{g['label']}: {selection}")
            if value.get("text"):
                parts.append(value["text"])
        for g in PICKERS.get(key, []):
            parts.extend(f"Příloha – {g['label']}: {f['name']}" for f in files if f["slot"] == g["key"])
        if not parts:
            raise ValueError("Doplňte odpověď nebo zvolte „Nevím“. " + label)
        lines.extend(["", label, *parts])
    documents = [f for f in files if f["slot"] == "general"]
    if documents:
        lines.extend(["", "Dokumentace k budově"])
        for f in documents:
            kind = f.get("role", "auto")
            lines.append(f["name"] if kind == "auto" else f"{DOCUMENT_TYPES[kind]}: {f['name']}")

    return "\n".join(lines)


def file_info(upload, slot):
    name = upload.filename or ""
    ext = Path(name).suffix.lower()
    formats = evidence.FORMATS if slot == "general" else FORMATS
    if (ext not in formats or name != Path(name).name or "\\" in name or name == NAME
            or not name.isprintable() or len(name.encode()) > 240):
        raise ValueError(f"Nepodporovaný typ nebo název přílohy: {name[:150]}.")
    if not upload.size or upload.size > MAX_FILE:
        raise ValueError(f"Soubor {name} musí obsahovat data a mít nejvýše {MAX_FILE // MIB} MB.")
    if ext == ".docx":
        try:
            with zipfile.ZipFile(upload.file) as archive:
                entries = archive.infolist()
                if len(entries) > 2000 or sum(i.file_size for i in entries) > 40 * MIB:
                    raise ValueError("Dokument po rozbalení přesahuje povolený rozsah.")
        except zipfile.BadZipFile as exc:
            raise ValueError("Dokument DOCX nelze přečíst.") from exc
        finally:
            upload.file.seek(0)
    return dict(id=secrets.token_hex(16), name=name, size=upload.size, slot=slot)


def submission_items(db, pid, files, streams, content):
    yield NAME, io.BytesIO(content.encode()), "description"
    for f in files:
        role = f.get("role", "auto")
        if role == "auto":
            image = Path(f["name"]).suffix.lower() in evidence.native.evidence_tools.IMAGE_SUFFIXES
            role = "photo" if image else "document"
        if f["id"] in streams:
            yield f["name"], streams[f["id"]], role
        else:
            # Release each saved blob as soon as ingest has copied it to the evidence store.
            row = db.execute("SELECT body FROM intake_files WHERE pid=? AND id=?", (pid, f["id"])).fetchone()
            if row is None:
                raise ValueError(f"Soubor {f['name']} se nepodařilo načíst z konceptu.")
            with io.BytesIO(row[0]) as source:
                del row
                yield f["name"], source, role


def update(pid, form):
    controls = {"action", "version", "answers", "keep"}
    uploads = []
    for key, value in form.multi_items():
        if isinstance(value, UploadFile):
            slot = "general"
            role = "auto"
            if key.startswith("building.") and key[9:] in DOCUMENT_TYPES:
                role = key[9:]
            elif key.startswith("file.") and key[5:] in SLOTS:
                slot = key[5:]
            elif key != "files":
                raise ValueError("Neznámé přiřazení přílohy.")
            info = file_info(value, slot)
            if role != "auto":
                info["role"] = role
            uploads.append((info, value.file))
        elif key not in controls or len(form.getlist(key)) != 1:
            raise ValueError("Neplatný obsah dotazníku.")
    action = form.get("action", "submit")
    version = form.get("version", "0")
    if action not in ("save", "submit") or not re.fullmatch(r"[0-9]{1,12}", version):
        raise ValueError("Neplatná operace nebo verze dotazníku.")
    answers = answers_from(form.get("answers", "{}"))
    keep = json.loads(form.get("keep", "[]"))
    if not isinstance(keep, list) or len(keep) > MAX_FILES:
        raise ValueError("Neplatný seznam příloh.")
    keep_ids = []
    roles = {}
    for entry in keep:
        if isinstance(entry, str):  # Old clients keep the existing classification.
            keep_ids.append(entry)
        elif (isinstance(entry, dict) and set(entry) == {"id", "role"}
              and isinstance(entry["id"], str) and isinstance(entry["role"], str) and entry["role"] in DOCUMENT_TYPES):
            keep_ids.append(entry["id"])
            roles[entry["id"]] = entry["role"]
        else:
            raise ValueError("Neplatné zařazení podkladu.")
    if len(set(keep_ids)) != len(keep_ids):
        raise ValueError("Duplicitní příloha v dotazníku.")
    with store.connect() as db:
        draft = current_draft(db, pid)
        if int(version) != draft["version"]:
            raise HTTPException(409, "Mezitím někdo uložil novější verzi dotazníku.")
        previous = {f["id"]: f for f in draft["files"]}
        if set(keep_ids) - previous.keys():
            raise ValueError("Vybraná příloha už není dostupná.")
        files = [previous[k] for k in keep_ids] + [info for info, stream in uploads]
        for fid, role in roles.items():
            if previous[fid]["slot"] != "general":
                raise ValueError("Štítek zařízení patří ke své otázce.")
            previous[fid]["role"] = role
        if action == "save" and evidence.document_count(store.get(pid)) + len(files) > MAX_FILES:
            raise ValueError(f"Projekt pojme nejvýše {MAX_FILES} dokumentů včetně příloh dotazníku.")
        if len(files) > MAX_FILES or sum(f["size"] for f in files) > MAX_PACKAGE:
            raise ValueError(f"Celý balíček může mít nejvýše {MAX_FILES} souborů a {MAX_PACKAGE // MIB} MB.")
        if action == "save":
            saved = dict(version=int(version) + 1, saved_at=store.now(), answers=answers, files=files)
            db.execute("INSERT OR REPLACE INTO intake_drafts VALUES (?,?,?,?,?)",
                       (pid, saved["version"], saved["saved_at"], json.dumps(answers), json.dumps(files)))
            db.executemany("DELETE FROM intake_files WHERE pid=? AND id=?",
                           [(pid, k) for k in previous.keys() - set(keep_ids)])
            for f, stream in uploads:
                db.execute("INSERT INTO intake_files VALUES (?,?,?)", (pid, f["id"], stream.read()))
            return {"draft": saved}

        content = receipt(answers, files)
        streams = {info["id"]: stream for info, stream in uploads}
        topics = {}
        for index, f in enumerate(files, start=1):
            if f["slot"] != "general":
                topics[index] = SLOTS[f["slot"]]
            elif f.get("role", "auto") != "auto":
                topics[index] = DOCUMENT_TYPES[f["role"]]
        evidence.ingest(pid, submission_items(db, pid, files, streams, content), intake=True, intake_topics=topics,
                        intake_picks={k:v for a in answers.values() if not a["unknown"] for k,v in a["picks"].items()})
        db.execute("DELETE FROM intake_drafts WHERE pid=?", (pid,))
        db.execute("DELETE FROM intake_files WHERE pid=?", (pid,))
    return {"submitted": True}


async def receive(request: Request, pid):
    require_open(pid)
    async with request.form(max_fields=4, max_files=MAX_FILES) as form:
        return await run_in_threadpool(update, pid, form)
