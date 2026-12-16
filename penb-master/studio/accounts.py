"""Accounts for the hosted edition. The local studio does not expose these routes."""
from collections import defaultdict, deque
from hashlib import scrypt, sha256
import hmac
import os
from pathlib import Path
from typing import Literal
import re
import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import admin_activity, approval_mail
from .mail_sender import mailbox
from .engine import store

router = APIRouter()
COOKIE = "__Host-penb"
DEMO_COOKIE = "__Host-penb-demo"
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
    from . import feedback

    with store.connect() as db:
        db.executescript("""
          CREATE TABLE IF NOT EXISTS accounts(
            id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL, verifier TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','active','rejected')),
            admin INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, decided TEXT, reviewer INTEGER);
          CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY, uid INTEGER NOT NULL, expires INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS welcome_seen(uid INTEGER PRIMARY KEY, seen TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS welcome_each_login(uid INTEGER PRIMARY KEY REFERENCES accounts(id));
          CREATE TABLE IF NOT EXISTS welcome_pending(token TEXT PRIMARY KEY);
          CREATE TRIGGER IF NOT EXISTS welcome_session_end AFTER DELETE ON sessions
          BEGIN
            DELETE FROM welcome_pending WHERE token=OLD.token;
          END;
          CREATE TABLE IF NOT EXISTS demo_sessions(
            token TEXT PRIMARY KEY, expires INTEGER NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE IF NOT EXISTS approval_mail(
            uid INTEGER PRIMARY KEY, delivery_id TEXT UNIQUE NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0, next_try INTEGER NOT NULL DEFAULT 0, sent_at TEXT);
          CREATE TABLE IF NOT EXISTS owners(pid TEXT PRIMARY KEY, uid INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS owners_uid ON owners(uid);
          CREATE TABLE IF NOT EXISTS registration_contacts(
            uid INTEGER PRIMARY KEY, organization TEXT NOT NULL, phone TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS privacy_decisions(
            id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, version TEXT NOT NULL,
            recorded TEXT NOT NULL, development INTEGER NOT NULL, thesis INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS privacy_account ON privacy_decisions(uid,id);
        """)
        feedback.init(db)
        db.execute("BEGIN IMMEDIATE")
        # Older successful deliveries have a known state, but no recorded send time.
        if "sent_at" not in {r["name"] for r in db.execute("PRAGMA table_info(approval_mail)")}:
            db.execute("ALTER TABLE approval_mail ADD COLUMN sent_at TEXT")
        admin_activity.init(db)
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
        db.execute("DELETE FROM demo_sessions WHERE expires<=?", (time.time(),))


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


def window_cookie(request, base):
    # The window ID only selects a cookie. The secret stays in an HttpOnly cookie.
    slot = request.state.window_slot
    return f"{base}-{slot}" if slot else base


def current(request):
    token = request.cookies.get(window_cookie(request, COOKIE), "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return None
    with store.connect() as db:
        row = db.execute("""SELECT a.id,a.login,a.name,a.admin,a.status,s.token,s.expires FROM accounts a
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


class PrivacyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["2026-12-14", "2026-12-14.3"]
    acknowledged: Literal[True]
    development: StrictBool = False
    thesis: StrictBool = False


def record_privacy(db, uid, decision):
    db.execute("""INSERT INTO privacy_decisions(uid,version,recorded,development,thesis)
                  VALUES (?,?,?,?,?)""", (uid, decision.version, store.now(), decision.development, decision.thesis))


@router.get("/auth/privacy")
def privacy_preferences(request: Request):
    with store.connect() as db:
        row = db.execute("""SELECT version,development,thesis FROM privacy_decisions
                            WHERE uid=? ORDER BY id DESC LIMIT 1""", (request.state.account["id"],)).fetchone()
    return dict(version=row["version"], development=bool(row["development"]), thesis=bool(row["thesis"])) if row else {}


@router.post("/auth/privacy")
def set_privacy(body: PrivacyDecision, request: Request):
    with store.connect() as db:
        record_privacy(db, request.state.account["id"], body)
    return {"ok": True}


@router.get("/auth/quota")
def account_quota(request: Request):
    from .ai_quota import status
    return status(request.state.account["id"])


class Registration(Credentials):
    privacy: PrivacyDecision
    organization: str = Field(default="", max_length=160)
    phone: str = Field(default="", max_length=40)
    name: str = Field(min_length=1, max_length=90)


@router.post("/auth/demo")
def enter_demo(request: Request, response: Response):
    if request.state.account and not request.state.account.get("demo"):
        raise HTTPException(409, "Nejdřív se odhlaste ze svého účtu.")
    limit(request, "demo", 25, 300)
    token = secrets.token_urlsafe(32)
    lifetime = 2 * 3600
    with store.connect() as db:
        db.execute("DELETE FROM demo_sessions WHERE expires<=? OR token=?",
                   (time.time(), digest(request.cookies.get(window_cookie(request, DEMO_COOKIE), ""))))
        db.execute("INSERT INTO demo_sessions(token,expires) VALUES (?,?)",
                   (digest(token), int(time.time()) + lifetime))
    response.set_cookie(window_cookie(request, DEMO_COOKIE), token, secure=True, httponly=True, samesite="lax", max_age=lifetime, path="/")
    return {"ok": True}


def demo_user(request):
    token = request.cookies.get(window_cookie(request, DEMO_COOKIE))
    if not token:
        return None
    with store.connect() as db:
        demo = db.execute("SELECT token,seen FROM demo_sessions WHERE token=? AND expires>?",
                          (digest(token), time.time())).fetchone()
    if demo:
        return dict(id=None, admin=False, name="DEMO", login="demo", demo=True,
                    token=demo["token"], seen=demo["seen"])


@router.post("/auth/welcome")
def dismiss_welcome(request: Request):
    user = request.state.account
    with store.connect() as db:
        if user.get("demo"):
            db.execute("UPDATE demo_sessions SET seen=1 WHERE token=?", (user["token"],))
        else:
            db.execute("INSERT OR IGNORE INTO welcome_seen VALUES (?,?)", (user["id"], store.now()))
            db.execute("DELETE FROM welcome_pending WHERE token=?", (user["token"],))
    return {"ok": True}


@router.get("/auth/session")
def session(request: Request):
    from . import codex_mcp, owner_codex

    out = {"hosted": True, "user": info(request.state.account)}
    user = request.state.account
    if not user:
        return out
    if user.get("demo"):
        return dict(out, demo=True, welcome=not user["seen"])
    with store.connect() as db:
        out["welcome"] = bool(db.execute("""
            SELECT NOT EXISTS(SELECT 1 FROM welcome_seen WHERE uid=?)
                OR EXISTS(SELECT 1 FROM welcome_pending WHERE token=?)
        """, (user["id"], user["token"])).fetchone()[0])
    if owner_codex.enabled(request.state.account):
        out["server_processing"] = True
        if request.state.account["admin"]:
            out["owner_codex"] = True  # Existing portal clients.
    elif codex_mcp.enabled_for(request.state.account):
        out["codex_plugin"] = True
    return out


@router.post("/auth/register", status_code=202)
def register(body: Registration, request: Request):
    limit(request, "register", 8, 3600)
    email = body.login.strip().lower()
    name = " ".join(body.name.split())
    try:
        mailbox(email)
    except ValueError as error:
        raise HTTPException(422, "Zadejte platnou e-mailovou adresu.") from error
    if len(name) < 2:
        raise HTTPException(422, "Doplňte jméno a platný e-mail.")
    if len(body.password.strip()) < 12:
        raise HTTPException(422, "Heslo musí mít alespoň 12 znaků.")
    phone = body.phone.strip()
    if phone and (not re.fullmatch(r"[+0-9 ()-]+", phone) or not 6 <= sum(c.isdigit() for c in phone) <= 16):
        raise HTTPException(422, "Zadejte platné telefonní číslo nebo pole ponechte prázdné.")
    verifier = password_hash(body.password)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT count(*) FROM accounts WHERE status='pending'").fetchone()[0] >= 500:
            raise HTTPException(429, "Kapacita žádostí je vyčerpaná.")
        # An existing account can never be replaced by a new registration.
        account = db.execute("""INSERT OR IGNORE INTO accounts(login,name,verifier,status,created)
                      VALUES (?,?,?,'pending',?)""", (email, name, verifier, store.now()))
        if account.rowcount:
            db.execute("INSERT INTO registration_contacts VALUES (?,?,?)",
                       (account.lastrowid, " ".join(body.organization.split()), phone))
            record_privacy(db, account.lastrowid, body.privacy)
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
    demo_cookie = window_cookie(request, DEMO_COOKIE)
    with store.connect() as db:
        if request.cookies.get(demo_cookie):
            db.execute("DELETE FROM demo_sessions WHERE token=?", (digest(request.cookies[demo_cookie]),))
        db.execute("DELETE FROM sessions WHERE expires<=? OR token=?",
                   (time.time(), digest(request.cookies.get(window_cookie(request, COOKIE), ""))))
        sid = digest(token)
        db.execute("INSERT INTO sessions VALUES (?,?,?)", (sid, row["id"], int(time.time()) + LIFETIME))
        # A repeat walkthrough belongs to this sign-in, never to other open windows.
        db.execute("INSERT INTO welcome_pending(token) SELECT ? FROM welcome_each_login WHERE uid=?",
                   (sid, row["id"]))
        admin_activity.signed_in(db, row["id"])
    response.set_cookie(window_cookie(request, COOKIE), token, secure=True, httponly=True, samesite="lax", max_age=LIFETIME, path="/")
    if request.cookies.get(demo_cookie):
        response.delete_cookie(demo_cookie, secure=True, httponly=True, samesite="lax", path="/")
    return {"user": info(row)}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    from . import bridge
    sid = request.state.account["token"]
    if request.state.account.get("demo"):
        with store.connect() as db:
            db.execute("DELETE FROM demo_sessions WHERE token=?", (sid,))
        response.delete_cookie(window_cookie(request, DEMO_COOKIE), secure=True, httponly=True, samesite="lax", path="/")
        return {"ok": True}
    with store.connect() as db:
        if db.execute("DELETE FROM sessions WHERE token=?", (sid,)).rowcount:
            admin_activity.record(db, request.state.account["id"], "logout")
    bridge.logout(sid)
    response.delete_cookie(window_cookie(request, COOKIE), secure=True, httponly=True, samesite="lax", path="/")
    return {"ok": True}


@router.get("/auth/admin/users")
def admin_users(request: Request):
    admin(request)
    return admin_activity.users()


@router.get("/auth/admin/users/{uid}/projects")
def admin_projects(uid: int, request: Request):
    admin(request)
    return admin_activity.projects(uid)


@router.get("/auth/admin/users/{uid}/projects/{pid}")
def admin_project_view(uid: int, pid: str, request: Request):
    admin(request)
    from . import admin_project
    return admin_project.inspect(uid, pid)


@router.get("/auth/admin/users/{uid}/projects/{pid}/view")
def admin_user_view(uid: int, pid: str, request: Request):
    admin(request)
    from . import admin_project
    return admin_project.workflow(uid, pid, request.query_params.get("variant"))


@router.get("/auth/admin/users/{uid}/projects/{pid}/view/manual")
def admin_manual_view(uid: int, pid: str, request: Request, own: bool = False,
                      detailed: bool = False, from_extraction: bool = False):
    admin(request)
    from . import admin_project
    return admin_project.manual_view(uid, pid, own, detailed, from_extraction)


@router.get("/auth/admin/users/{uid}/projects/{pid}/view/manual/prepared")
def admin_prepared_view(uid: int, pid: str, request: Request):
    admin(request)
    from . import admin_project
    return admin_project.prepared(uid, pid)


@router.get("/auth/admin/users/{uid}/projects/{pid}/files/{asset_id}")
def admin_project_page(uid: int, pid: str, asset_id: str, request: Request, page: int = 1, thumbnail: bool = False):
    admin(request)
    from . import admin_project
    return admin_project.page(uid, pid, asset_id, page, thumbnail=thumbnail)


@router.get("/auth/admin/users/{uid}/projects/{pid}/penb.pdf")
def admin_project_result(uid: int, pid: str, request: Request):
    admin(request)
    from . import admin_project
    return admin_project.pdf(uid, pid)


@router.get("/auth/admin/users/{uid}/activity")
def admin_history(uid: int, request: Request, before: int | None = None, logins: bool = False):
    admin(request)
    if before is not None and not 0 < before < 2**63:
        raise HTTPException(422, "Neplatná stránka historie.")
    return admin_activity.history(uid, before, logins)


@router.get("/auth/notifications")
def notifications(request: Request):
    admin(request)
    with store.connect() as db:
        rows = db.execute("""SELECT a.id,name,login AS email,status,created,decided,c.organization,c.phone,
                             m.state AS mail_state,m.sent_at AS mail_sent_at,m.attempts AS mail_attempts
                             FROM accounts a
                             LEFT JOIN registration_contacts c ON c.uid=a.id
                             LEFT JOIN approval_mail m ON m.uid=a.id WHERE admin=0
                             ORDER BY status='pending' DESC,coalesce(decided,created) DESC LIMIT 520""")
        return [dict(row) for row in rows]


@router.post("/auth/notifications/{uid}/{action}")
def decide(request: Request, uid: int, action: str):
    reviewer = admin(request)
    states = {"approve": "active", "reject": "rejected"}
    if action not in states and action != "retry":
        raise HTTPException(404)
    with store.connect() as db:
        if action == "retry":
            updated = db.execute("""UPDATE approval_mail SET state='queued', next_try=0, attempts=0
                                    WHERE uid=? AND state IN ('failed','unconfigured')""", (uid,))
            if not updated.rowcount:
                raise HTTPException(409, "Tuto zprávu už nelze znovu zařadit.")
            return {"ok": True}
        changed = db.execute("""UPDATE accounts SET status=?, decided=?, reviewer=?
                                WHERE id=? AND admin=0 AND status='pending'""",
                             (states[action], store.now(), reviewer, uid)).rowcount
        if changed != 1:
            raise HTTPException(409, "Tato žádost už není otevřená.")
        if action == "approve":
            approval_mail.enqueue(db, uid)
    return {"ok": True}
