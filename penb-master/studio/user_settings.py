"""Profile and specialist files, scoped to the logged-in account and separate from projects."""
from io import BytesIO
from pathlib import Path
import re
import secrets
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from . import accounts
from .engine import store

router = APIRouter()
MAX_SIZE = 5 * 1024**2
Kind = Literal["license", "signature", "stamp"]


def init():
    with store.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS specialist_files(
            uid INTEGER NOT NULL, kind TEXT NOT NULL, version TEXT NOT NULL, name TEXT NOT NULL,
            updated TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY(uid,kind))""")


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=90)
    organization: str = Field(max_length=160)
    phone: str = Field(max_length=40)


@router.get("/auth/profile")
def profile(request: Request):
    user = request.state.account
    with store.connect() as db:
        row = db.execute("SELECT organization,phone FROM registration_contacts WHERE uid=?", (user["id"],)).fetchone()
    return dict(name=user["name"], organization=row["organization"] if row else "", phone=row["phone"] if row else "")


@router.post("/auth/profile")
def update_profile(request: Request, body: Profile):
    name = " ".join(body.name.split())
    organization = " ".join(body.organization.split())
    phone = body.phone.strip()
    if len(name) < 2:
        raise HTTPException(422, "Doplňte jméno.")
    if phone and (not re.fullmatch(r"[+0-9 ()-]+", phone) or not 6 <= sum(c.isdigit() for c in phone) <= 16):
        raise HTTPException(422, "Zkontrolujte telefonní číslo nebo nechte pole prázdné.")
    uid = request.state.account["id"]
    with store.connect() as db:
        db.execute("UPDATE accounts SET name=? WHERE id=?", (name, uid))
        db.execute("""INSERT INTO registration_contacts(uid,organization,phone) VALUES (?,?,?)
                    ON CONFLICT(uid) DO UPDATE SET organization=excluded.organization,phone=excluded.phone""",
                   (uid, organization, phone))
    return dict(name=name, organization=organization, phone=phone)


def list_files(db, uid):
    rows = db.execute("SELECT kind,version,name,updated,length(data) AS bytes FROM specialist_files WHERE uid=?", (uid,))
    return {row["kind"]: dict(row) for row in rows}


@router.get("/auth/documents")
def documents(request: Request):
    with store.connect() as db:
        return list_files(db, request.state.account["id"])


@router.get("/auth/documents/{kind}")
def download(request: Request, kind: Kind, version: str):
    with store.connect() as db:
        row = db.execute("SELECT name,data FROM specialist_files WHERE uid=? AND kind=? AND version=?",
                         (request.state.account["id"], kind, version)).fetchone()
    if not row:
        raise HTTPException(404, "Dokument už není dostupný.")
    return Response(content=row["data"], media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(row["name"], safe=""),
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


def validate_file(name, data):
    if not data or len(data) > MAX_SIZE:
        raise HTTPException(413, "Vyberte neprázdný soubor do 5 MB.")
    if len(name.encode()) > 240 or re.search(r"[/\\\x00-\x1f\x7f]", name):
        raise HTTPException(422, "Zkraťte název souboru a vynechte speciální znaky.")
    ext = Path(name).suffix.lower()
    if ext == ".pdf" and data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]:
        return
    if ext in (".png", ".jpg", ".jpeg"):
        try:
            with Image.open(BytesIO(data), formats=["PNG" if ext == ".png" else "JPEG"]) as image:
                if image.width * image.height > 24_000_000:
                    raise HTTPException(413, "Zmenšete obrázek na nejvýše 24 megapixelů.")
                image.verify()
                return
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            pass
    raise HTTPException(422, "Vyberte platný soubor PDF, PNG nebo JPEG.")


@router.post("/auth/documents")
def upload(request: Request, kind: Kind = Form(...), version: str = Form(""), file: UploadFile = File(...)):
    accounts.limit(request, "specialist-files", 30, 300)
    name = file.filename or ""
    data = file.file.read(MAX_SIZE + 1)
    validate_file(name, data)
    uid = request.state.account["id"]
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT version FROM specialist_files WHERE uid=? AND kind=?", (uid, kind)).fetchone()
        if (row["version"] if row else "") != version:
            raise HTTPException(409, "Dokument se mezitím změnil. Načtěte seznam znovu.")
        db.execute("""INSERT OR REPLACE INTO specialist_files(uid,kind,version,name,updated,data)
                   VALUES(?,?,?,?,?,?)""", (uid, kind, secrets.token_hex(16), name, store.now(), data))
        return list_files(db, uid)


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    version: str = Field(pattern=r"^[a-f0-9]{32}$")


@router.post("/auth/documents/remove")
def remove(request: Request, body: Removal):
    uid = request.state.account["id"]
    with store.connect() as db:
        changed = db.execute("DELETE FROM specialist_files WHERE uid=? AND kind=? AND version=?",
                             (uid, body.kind, body.version)).rowcount
        if not changed:
            raise HTTPException(409, "Dokument se mezitím změnil. Načtěte seznam znovu.")
        return list_files(db, uid)
