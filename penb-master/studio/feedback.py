"""Tester submissions. Screenshots are normalized and returned only to an administrator."""
from io import BytesIO
import json
import re
import threading
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel

from . import accounts, admin_activity, approval_mail
from .engine import store

router = APIRouter()
MAX_IMAGE = 5 * 1024**2
image_slots = threading.BoundedSemaphore(2)


def init(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS feedback(
            id INTEGER PRIMARY KEY, uid INTEGER, created TEXT NOT NULL, kind TEXT NOT NULL,
            description TEXT NOT NULL, page TEXT NOT NULL, version TEXT NOT NULL,
            diagnostics TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new', image BLOB);
        CREATE TABLE IF NOT EXISTS feedback_reviews(
            feedback_id INTEGER PRIMARY KEY REFERENCES feedback(id) ON DELETE CASCADE,
            rating TEXT NOT NULL, workflow TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS feedback_status ON feedback(status, id);
        CREATE TABLE IF NOT EXISTS feedback_mail(
            feedback_id INTEGER PRIMARY KEY REFERENCES feedback(id) ON DELETE CASCADE,
            delivery_id TEXT UNIQUE NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0, next_try INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS feedback_mail_pending ON feedback_mail(next_try,feedback_id)
            WHERE state IN ('queued','sending','unconfigured');
    """)


def screenshot(upload):
    if upload is None:
        return None
    if not upload.size or upload.size > MAX_IMAGE:
        raise HTTPException(413, "Obrázek smí mít nejvýše 5 MB.")
    with image_slots:
        try:
            with Image.open(upload.file, formats=["PNG", "JPEG", "WEBP"]) as img:
                if img.width * img.height > 16_000_000 or max(img.size) > 8192:
                    raise HTTPException(413, "Snímek je příliš velký. Zmenšete jej na 16 megapixelů.")
                img.thumbnail((2400, 2400))
                rgba = ImageOps.exif_transpose(img).convert("RGBA")
                pixels = Image.new("RGB", rgba.size, "white")
                pixels.paste(rgba, mask=rgba.getchannel("A"))
                output = BytesIO()
                pixels.save(output, "JPEG", quality=88, subsampling=0)
                return output.getvalue()
        except (ValueError, SyntaxError, OSError, Image.DecompressionBombError) as error:
            raise HTTPException(422, "Vyberte čitelný obrázek PNG, JPG nebo WebP.") from error


@router.post("/auth/feedback", status_code=201)
def submit(request: Request, kind: Literal["bug", "idea", "review"] = Form(),
           description: str = Form(default="", max_length=4000),
           rating: Literal["yes", "partly", "no", "unsure"] | None = Form(default=None),
           workflow: str = Form(default="", max_length=2000),
           page: str = Form(max_length=80), version: str = Form(pattern=r"^[0-9.-]{1,24}$"),
           diagnostics: str = Form(default="[]", max_length=1000), image: UploadFile | None = File(default=None)):
    accounts.limit(request, "feedback", 10, 3600)
    user = request.state.account
    if kind == "review":
        if not rating or image:
            raise HTTPException(422, "Vyberte hodnocení průkazu bez přílohy.")
    elif rating or workflow or not description.strip():
        raise HTTPException(422, "Doplňte prosím popis chyby nebo podnětu.")
    if not page.strip():
        raise HTTPException(422, "Doplňte prosím popis.")
    try:
        errors = json.loads(diagnostics)
        if not isinstance(errors, list) or len(errors) > 5 or not all(
                isinstance(e, str) and re.fullmatch(r"[a-zA-Z0-9_.: -]{1,120}", e) for e in errors):
            raise ValueError()
    except ValueError as error:
        raise HTTPException(422, "Neplatné diagnostické údaje.") from error
    blob = screenshot(image)
    with store.connect() as db:
        created = store.now()
        row = db.execute("""INSERT INTO feedback(uid,created,kind,description,page,version,diagnostics,image)
                         VALUES(?,?,?,?,?,?,?,?)""",
                         (user["id"], created, kind, description.strip(), page, version, json.dumps(errors), blob))
        if not user.get("demo"):
            admin_activity.record(db, user["id"], kind, at=created)
        if kind == "review":
            db.execute("INSERT INTO feedback_reviews(feedback_id,rating,workflow) VALUES(?,?,?)",
                       (row.lastrowid, rating, workflow.strip()))
        else:
            approval_mail.enqueue_feedback(db, row.lastrowid)
        return {"id": row.lastrowid}


@router.get("/auth/feedback")
def overview(request: Request, before: int | None = None):
    accounts.admin(request)
    with store.connect() as db:
        rows = db.execute("""SELECT f.id,f.created,f.kind,f.description,f.page,f.version,f.diagnostics,
                          r.rating,r.workflow,f.status, f.image IS NOT NULL AS has_image, a.name, a.login
                          FROM feedback f LEFT JOIN accounts a ON a.id=f.uid
                          LEFT JOIN feedback_reviews r ON r.feedback_id=f.id
                          WHERE (? IS NULL OR f.id<?) ORDER BY f.id DESC LIMIT 100""", (before, before))
        return [dict(row, diagnostics=json.loads(row["diagnostics"])) for row in rows]


@router.get("/auth/feedback/{report_id}/image")
def attachment(request: Request, report_id: int):
    accounts.admin(request)
    with store.connect() as db:
        row = db.execute("SELECT image FROM feedback WHERE id=?", (report_id,)).fetchone()
    if not row or not row[0]:
        raise HTTPException(404)
    return Response(row[0], media_type="image/jpeg")


class Progress(BaseModel):
    status: Literal["new", "working", "done"]


@router.post("/auth/feedback/{report_id}")
def progress(request: Request, report_id: int, body: Progress):
    accounts.admin(request)
    with store.connect() as db:
        if not db.execute("UPDATE feedback SET status=? WHERE id=?", (body.status, report_id)).rowcount:
            raise HTTPException(404)
    return {"status": body.status}


@router.get("/auth/feedback/count")
def pending_count(request: Request):
    accounts.admin(request)
    with store.connect() as db:
        return {"new": db.execute("SELECT COUNT(*) FROM feedback WHERE status='new'").fetchone()[0]}
