"""MCP OAuth grants backed by existing PENBMaster accounts."""

import json
import re
import secrets
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from mcp.server.auth.middleware.client_auth import AuthenticationError, ClientAuthenticator
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from . import accounts
from .engine import ROOT, store

ORIGIN = "https://penb.sunio.cz"
RESOURCE = ORIGIN + "/mcp"
SCOPE = "penb:process"
SCOPES = [SCOPE, "offline_access"]
ACCESS_TTL = 3600
REFRESH_TTL = 90 * 86400
OPAQUE = re.compile(r"[A-Za-z0-9_-]{43}")
router = APIRouter()


def init():
    with store.connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS codex_oauth_clients (
                id TEXT PRIMARY KEY, metadata TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS codex_oauth_credentials (
                hash TEXT PRIMARY KEY, kind TEXT NOT NULL, expires INTEGER NOT NULL,
                uid INTEGER, grant_id TEXT, payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS codex_oauth_grants ON codex_oauth_credentials(grant_id);
            CREATE INDEX IF NOT EXISTS codex_oauth_expiry ON codex_oauth_credentials(expires);
        """)
        db.execute("DELETE FROM codex_oauth_credentials WHERE expires<=?", (time.time(),))


def add(db, token, kind, seconds, payload, uid=None, grant_id=None):
    db.execute("INSERT INTO codex_oauth_credentials VALUES (?,?,?,?,?,?)",
               (accounts.digest(token), kind, int(time.time()) + seconds, uid, grant_id, json.dumps(payload)))


def find(db, token, kind):
    if not OPAQUE.fullmatch(token):
        return None
    return db.execute("""
        SELECT c.* FROM codex_oauth_credentials c
        LEFT JOIN accounts a ON c.uid=a.id
        WHERE c.hash=? AND c.kind=? AND c.expires>? AND (c.uid IS NULL OR a.status='active')
    """, (accounts.digest(token), kind, time.time())).fetchone()


def allowed_redirect(uri):
    if uri.username or uri.password or uri.query or uri.fragment:
        return False
    if uri.scheme == "http" and uri.host in {"127.0.0.1", "localhost", "[::1]"}:
        return bool(uri.path and re.fullmatch(r"/callback(?:/[A-Za-z0-9_-]+)?", uri.path))
    if uri.scheme == "https" and uri.host == "chatgpt.com" and uri.port == 443:
        return bool(uri.path and re.fullmatch(r"/(?:connector_platform_oauth_redirect|connector/oauth/[A-Za-z0-9_-]+)", uri.path))
    return False


def callback(uri, **params):
    parts = urlsplit(str(uri))
    query = parse_qsl(parts.query, keep_blank_values=True)
    query.extend((key, value) for key, value in params.items() if value is not None)
    return urlunsplit(parts._replace(query=urlencode(query)))


class Client(OAuthClientInformationFull):
    def validate_redirect_uri(self, redirect_uri):
        if redirect_uri and redirect_uri.scheme == "http" and allowed_redirect(redirect_uri):
            for registered in self.redirect_uris or []:
                # RFC 8252 allows a native client to choose a new loopback port on each login.
                if (registered.scheme, registered.host, registered.path) == (
                    redirect_uri.scheme, redirect_uri.host, redirect_uri.path,
                ):
                    return redirect_uri
        return super().validate_redirect_uri(redirect_uri)


def client_record(client_id):
    with store.connect() as db:
        row = db.execute("SELECT metadata FROM codex_oauth_clients WHERE id=?", (client_id,)).fetchone()
    return Client.model_validate_json(row["metadata"]) if row else None


def register(client):
    if not client.redirect_uris or len(client.redirect_uris) > 4 or not all(map(allowed_redirect, client.redirect_uris)):
        raise RegistrationError("invalid_redirect_uri", "Use an OpenAI or Codex loopback OAuth callback.")
    if client.token_endpoint_auth_method not in {"none", "client_secret_post", "client_secret_basic"}:
        raise RegistrationError("invalid_client_metadata", "Unsupported token authentication method.")
    with store.connect() as db:
        db.execute("INSERT INTO codex_oauth_clients VALUES (?,?)", (client.client_id, client.model_dump_json()))


def start_consent(client, params):
    if params.resource not in (None, RESOURCE):
        raise AuthorizeError("invalid_request", "Invalid resource.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", params.code_challenge):
        raise AuthorizeError("invalid_request", "Invalid S256 code challenge.")
    scopes = params.scopes or [SCOPE]
    if SCOPE not in scopes or not set(scopes).issubset(SCOPES):
        raise AuthorizeError("invalid_scope", "Use penb:process.")
    request_id = secrets.token_urlsafe(32)
    with store.connect() as db:
        db.execute("DELETE FROM codex_oauth_credentials WHERE expires<=?", (time.time(),))
        add(db, request_id, "consent", 600,
            dict(client_id=client.client_id, **params.model_dump(mode="json", exclude={"scopes"}), scopes=scopes))
    return ORIGIN + "/codex/confirm?id=" + request_id


@router.get("/codex/confirm")
def consent_page():
    return FileResponse(ROOT / "frontend" / "codex-consent.html", headers={"Cache-Control": "no-store"})


class Consent(BaseModel):
    id: str
    allow: bool


@router.post("/auth/codex-consent")
def confirm(body: Consent, request: Request):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = find(db, body.id, "consent")
        if not row:
            raise HTTPException(400, "Platnost žádosti vypršela. Otevřete propojení znovu v Codexu.")
        data = json.loads(row["payload"])
        db.execute("DELETE FROM codex_oauth_credentials WHERE hash=?", (row["hash"],))
        redirect_args = dict(state=data.pop("state"))
        if body.allow:
            code = secrets.token_urlsafe(32)
            add(db, code, "code", 90, data, request.state.account["id"])
            redirect_args["code"] = code
        else:
            redirect_args["error"] = "access_denied"
    return {"redirect": callback(data["redirect_uri"], **redirect_args)}


def load(token, kind, model, client_id=None):
    with store.connect() as db:
        row = find(db, token, kind)
    if not row:
        return None
    data = json.loads(row["payload"])
    if client_id is not None and data["client_id"] != client_id:
        return None
    value = {"code" if kind == "code" else "token": token}
    return model(**value, **data, expires_at=row["expires"], subject=str(row["uid"]))


def exchange(token, kind, client_id, scopes):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = find(db, token, kind)
        if not row or json.loads(row["payload"])["client_id"] != client_id:
            raise TokenError("invalid_grant", "This credential has expired or was already used.")
        db.execute("DELETE FROM codex_oauth_credentials WHERE hash=? OR grant_id=?", (row["hash"], row["grant_id"]))
        uid = row["uid"]
        grant_id = row["grant_id"] or secrets.token_urlsafe(24)
        data = dict(client_id=client_id, resource=RESOURCE, scopes=scopes)
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        add(db, access, "access", ACCESS_TTL, data, uid, grant_id)
        add(db, refresh, "refresh", REFRESH_TTL, data, uid, grant_id)
    return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_TTL,
                      refresh_token=refresh, scope=" ".join(scopes))


def revoke(token, client_id):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = find(db, token, "access") or find(db, token, "refresh")
        if row and json.loads(row["payload"])["client_id"] == client_id:
            db.execute("DELETE FROM codex_oauth_credentials WHERE grant_id=?", (row["grant_id"],))


class Provider:
    async def get_client(self, client_id: str):
        return await run_in_threadpool(client_record, client_id)

    async def register_client(self, client_info: OAuthClientInformationFull):
        await run_in_threadpool(register, client_info)

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams):
        return await run_in_threadpool(start_consent, client, params)

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str):
        return await run_in_threadpool(load, authorization_code, "code", AuthorizationCode, client.client_id)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode):
        return await run_in_threadpool(exchange, authorization_code.code, "code", client.client_id, authorization_code.scopes)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str):
        return await run_in_threadpool(load, refresh_token, "refresh", RefreshToken, client.client_id)

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]):
        return await run_in_threadpool(exchange, refresh_token.token, "refresh", client.client_id, scopes)

    async def load_access_token(self, token: str):
        return await run_in_threadpool(load, token, "access", AccessToken)

    async def revoke_token(self, token: AccessToken | RefreshToken):
        await run_in_threadpool(revoke, token.token, token.client_id)


async def revoke_request(scope, receive, send):
    request = Request(scope, receive)
    try:
        client = await ClientAuthenticator(Provider()).authenticate_request(request)
    except AuthenticationError:
        response = JSONResponse({"error": "invalid_client"}, status_code=401)
    else:
        token = (await request.form()).get("token")
        if not isinstance(token, str):
            response = JSONResponse({"error": "invalid_request"}, status_code=400)
        else:
            await run_in_threadpool(revoke, token, client.client_id)
            response = Response(headers={"Pragma": "no-cache"})
    await response(scope, receive, send)
