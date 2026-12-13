"""Accounts for the hosted edition. The local studio does not expose these routes."""
from collections import defaultdict, deque
from hashlib import scrypt, sha256
import hmac
import os
from pathlib import Path
import re
import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .engine import store

router = APIRouter()
COOKIE = "__Host-penb"
LIFETIME = 12 * 3600
limits = defaultdict(deque)
lock = threading.Lock()
hash_slots = threading.BoundedSemaphore(2)


def digest(value):
    return sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    with hash_slots:
        key = scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=2, maxmem=67108864)
    return salt + ":" + key.hex()


def admin_record():
    # Keep the existing verifier in systemd credentials, out of the application DB.
    source = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "penb-login"
    record = source.read_text().strip().split()
    if len(record) != 2 or record[0] != "penb" or not re.fullmatch(r"\$2[aby]\$\d\d\$[a-zA-Z0-9./]{53}", record[1]):
        raise RuntimeError("Chybná konfigurace správce.")
    return record[1]


def verify(password, verifier):
    if verifier == "system:penb":
        import crypt  # Ubuntu 24.04 libxcrypt, the existing Caddy bcrypt credential.
        stored = admin_record()
        if len(password.encode()) > 72 or "\x00" in password:
            return False
        with hash_slots:
            return hmac.compare_digest(crypt.crypt(password, stored) or "", stored)
    return hmac.compare_digest(password_hash(password, verifier.split(":")[0]), verifier)


def init():
    with store.connect() as db:
        db.executescript("""
          CREATE TABLE IF NOT EXISTS accounts(
            id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL, verifier TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','active','rejected')),
            admin INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, decided TEXT, reviewer INTEGER);
          CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY, uid INTEGER NOT NULL, expires INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS owners(pid TEXT PRIMARY KEY, uid INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS owners_uid ON owners(uid);
        """)
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM accounts WHERE admin=1 AND status='active'").fetchone():
            if os.environ.get("CREDENTIALS_DIRECTORY"):
                admin_record()
                verifier = "system:penb"
            else:
                verifier = Path(os.environ["PENB_ADMIN_HASH"]).read_text().strip()
                if not re.fullmatch("[0-9a-f]{32}:[0-9a-f]{128}", verifier):
                    raise RuntimeError("Neplatný ověřovací údaj správce.")
            uid = db.execute("""INSERT INTO accounts(login,name,verifier,status,admin,created)
                                VALUES ('penb','PENB',?,'active',1,?)""", (verifier, store.now())).lastrowid
            # One-time migration of the old single-user database only.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='projects'").fetchone():
                db.execute("INSERT INTO owners SELECT id,? FROM projects", (uid,))
        db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))


def limit(request, bucket, count, seconds):
    address = request.headers.get("x-penb-client", request.client.host if request.client else "local")
    with lock:
        now = time.monotonic()
        if len(limits) > 4000:
            for k in list(limits):
                if not limits[k] or limits[k][-1] <= now - 3600:
                    del limits[k]
            if len(limits) > 4000:
                raise HTTPException(429, "Zkuste to prosím později.")
        q = limits[bucket, address]
        while q and q[0] <= now - seconds:
            q.popleft()
        if len(q) >= count:
            raise HTTPException(429, "Příliš mnoho pokusů. Zkuste to později.")
        q.append(now)


def current(request):
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return None
    with store.connect() as db:
        row = db.execute("""SELECT a.id,a.login,a.name,a.admin,s.token,s.expires FROM accounts a
            JOIN sessions s ON s.uid=a.id WHERE s.token=? AND s.expires>? AND a.status='active'""",
                         (digest(token), time.time())).fetchone()
        return dict(row) if row else None


def info(user):
    if not user:
        return None
    return dict(name=user["name"], login=user["login"], admin=bool(user["admin"]))


def admin(request):
    user = request.state.account
    if not user or not user["admin"]:
        raise HTTPException(403, "Tato část je dostupná jen správci.")
    return user["id"]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=256)


class Registration(Credentials):
    name: str = Field(min_length=1, max_length=90)


@router.get("/auth/session")
def session(request: Request):
    from . import codex_mcp, owner_codex

    out = {"hosted": True, "user": info(request.state.account)}
    if owner_codex.enabled(request.state.account):
        out["owner_codex"] = True
    elif codex_mcp.enabled_for(request.state.account):
        out["codex_plugin"] = True
    return out


@router.post("/auth/register", status_code=202)
def register(body: Registration, request: Request):
    limit(request, "register", 8, 3600)
    email = body.login.strip().lower()
    name = " ".join(body.name.split())
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s.]+(?:\.[^@\s.]+)+", email) or len(name) < 2:
        raise HTTPException(422, "Doplňte jméno a platný e-mail.")
    if len(body.password.strip()) < 12:
        raise HTTPException(422, "Heslo musí mít alespoň 12 znaků.")
    verifier = password_hash(body.password)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT count(*) FROM accounts WHERE status='pending'").fetchone()[0] >= 500:
            raise HTTPException(429, "Kapacita žádostí je vyčerpaná.")
        # An existing account can never be replaced by a new registration.
        db.execute("""INSERT OR IGNORE INTO accounts(login,name,verifier,status,created)
                      VALUES (?,?,?,'pending',?)""", (email, name, verifier, store.now()))
    return dict(received=True)


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    limit(request, "login", 16, 300)
    with store.connect() as db:
        row = db.execute("SELECT * FROM accounts WHERE login=?", (body.login.strip().lower(),)).fetchone()
    verifier = row["verifier"] if row else "00"*16 + ":" + "00"*64
    valid = verify(body.password, verifier)
    if not valid or not row:
        raise HTTPException(401, "Zkontrolujte přihlašovací jméno a heslo.")
    if row["status"] != "active":
        raise HTTPException(403, "Registrace čeká na schválení správcem." if row["status"] == "pending"
                            else "Správce žádost o registraci zamítl.")
    token = secrets.token_urlsafe(32)
    with store.connect() as db:
        db.execute("DELETE FROM sessions WHERE expires<=? OR token=?",
                   (time.time(), digest(request.cookies.get(COOKIE, ""))))
        db.execute("INSERT INTO sessions VALUES (?,?,?)", (digest(token), row["id"], int(time.time()) + LIFETIME))
    response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite="lax", max_age=LIFETIME, path="/")
    return {"user": info(row)}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    from . import bridge
    sid = request.state.account["token"]
    with store.connect() as db:
        db.execute("DELETE FROM sessions WHERE token=?", (sid,))
    bridge.logout(sid)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax", path="/")
    return {"ok": True}


@router.get("/auth/notifications")
def notifications(request: Request):
    admin(request)
    with store.connect() as db:
        rows = db.execute("""SELECT id,name,login AS email,status,created,decided FROM accounts WHERE admin=0
                             ORDER BY status='pending' DESC,coalesce(decided,created) DESC LIMIT 520""")
        return [dict(row) for row in rows]


@router.post("/auth/notifications/{uid}/{action}")
def decide(request: Request, uid: int, action: str):
    reviewer = admin(request)
    states = {"approve": "active", "reject": "rejected"}
    if action not in states:
        raise HTTPException(404)
    with store.connect() as db:
        changed = db.execute("""UPDATE accounts SET status=?, decided=?, reviewer=?
                                WHERE id=? AND admin=0 AND status='pending'""",
                             (states[action], store.now(), reviewer, uid)).rowcount
        if changed != 1:
            raise HTTPException(409, "Tato žádost už není otevřená.")
    return {"ok": True}
