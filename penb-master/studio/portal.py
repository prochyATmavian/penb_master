"""Hosted entry point. Check identity and ownership before parsing project uploads."""
import asyncio
from contextlib import suppress
import re
from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from . import accounts, approval_mail, feedback, intake, bridge, codex_mcp, codex_oauth, private_server, server
from .engine import store
from . import admin_activity, user_settings

extra = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
extra.include_router(accounts.router)
extra.include_router(user_settings.router)
extra.include_router(feedback.router)
extra.include_router(bridge.router)
extra.include_router(codex_oauth.router)

UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
PROJECT = re.compile(rf"/(?:studio|api)/projects/({UUID})(?:/.*)?")
STATIC = re.compile(r"/(?:index\.html|ochrana-udaju|[a-z-]+\.js|[a-z-]+\.css|engine-ui/vue\.js|assets/voice/(?:worker\.js|cs-04\.tar\.gz|NOTICE\.txt)|assets/[a-z0-9.-]+\.(?:svg|woff2|png))?")
PUBLIC = {"/auth/session", "/auth/login", "/auth/register", "/auth/demo"}
DEMO_POST = {"/auth/welcome", "/auth/logout", "/auth/feedback"}
DEMO_READ = {"/auth/session"} | {"/studio/demo/" + name for name in
                                ("project.json", "practice.json", "vstupy.json", "vypocet.json", "penb.pdf")}
OAUTH_METADATA = "/.well-known/oauth-authorization-server"
MCP_READ = {"/mcp", "/authorize", OAUTH_METADATA, "/.well-known/oauth-protected-resource/mcp"}
MCP_POST = {"/mcp": "application/json", "/register": "application/json",
            "/token": "application/x-www-form-urlencoded", "/revoke": "application/x-www-form-urlencoded"}
CONSENT = "/codex/confirm"
DESKTOP = {"/desktop/" + key for key in ("pair", "next", "finish", "read", "close")}
READ = re.compile(rf"/studio/projects/{UUID}(?:/(?:intake|desktop|manual(?:/prepared)?|(?:manual/)?download/[a-z0-9_-]+\.(?:pdf|json|xml|zip)))?"
                  rf"|/api/projects/{UUID}/assets/{UUID}(?:/(?:thumbnail|page))?|/studio/(?:catalog|manual-schema|projects|demo/(?:(?:project|practice|vstupy|vypocet)\.json|penb\.pdf))")
WRITE = re.compile(rf"/studio/projects(?:/{UUID}/(?:intake(?:/link|/revoke|/file)?|manage|files(?:/change)?|note|analyze|prepare|working-prepare|facade-prepare|calculate|stop|review|verify-address|undo-answer|answers?|manual|desktop/(?:connect|disconnect)))?")


def authorized(request, pid):
    # No selector is the legacy client. Never fall back to its cookie on a bad selector.
    slots = request.headers.getlist("x-penb-window") + request.query_params.getlist("penb_slot")
    if len(slots) > 1 or (slots and not re.fullmatch(r"[a-f0-9]{32}", slots[0])):
        return 400
    if "penb_slot" in request.query_params and request.method not in ("GET", "HEAD"):
        return 400
    request.state.window_slot = slots[0] if slots else None
    account = accounts.current(request)
    if not account and request.url.path in (DEMO_POST if request.method == "POST" else DEMO_READ):
        account = accounts.demo_user(request)
    request.state.account = account
    if not account:
        return 401
    if pid:
        with store.connect() as db:
            if not db.execute("SELECT 1 FROM owners WHERE pid=? AND uid=?", (pid, account["id"])).fetchone():
                return 404
    return None


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        accounts.init()
        user_settings.init()
        codex_oauth.init()
        mcp = codex_mcp.build_server()
        extra.state.codex_transport = mcp.streamable_http_app()
        async with mcp.session_manager.run():
            worker = asyncio.create_task(approval_mail.run())
            try:
                return await server.app(scope, receive, send)
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker
    if scope["type"] != "http":
        await send({"type": "websocket.close", "code": 1008})
        return
    request = Request(scope)
    h = Headers(scope=scope)
    method, path = scope["method"], scope["path"]
    hosts = h.getlist("host")
    origins = h.getlist("origin")
    customer = path in {"/intake/open", "/intake/submit", "/intake/file"} and method == "POST"
    desktop = path in DESKTOP
    mcp = path in MCP_READ or path in MCP_POST
    oauth_navigation = path in {"/authorize", CONSENT} and method in ("GET", "HEAD")
    static = (STATIC.fullmatch(path) or path == CONSENT) and method in ("GET", "HEAD")
    extra_path = path.startswith("/auth/") or desktop or "/desktop" in path or path == CONSENT
    project = PROJECT.fullmatch(path)
    denied = None
    if len(hosts) != 1 or not private_server.HOST.fullmatch(hosts[0]):
        denied = 400
    elif (origins and origins != ["http://" + hosts[0]]) or (desktop and origins):
        denied = 403
    elif not static and not oauth_navigation and h.get("sec-fetch-site", "none") not in {"none", "same-origin"}:
        denied = 403
    elif method not in ("GET", "HEAD", "POST"):
        denied = 405
    elif mcp and path not in (MCP_POST if method == "POST" else MCP_READ):
        denied = 405
    elif not customer and not static and not desktop and not mcp and not path.startswith("/auth/") and not (
            WRITE if method == "POST" else READ).fullmatch(path):
        denied = 404
    elif method == "POST":
        uploading = path in ("/intake/submit", "/auth/feedback", "/auth/documents") or bool(project and path.endswith(("/files", "/files/change", "/intake")))
        maximum = (feedback.MAX_IMAGE + 64 * 1024 if path == "/auth/feedback" else
                   user_settings.MAX_SIZE + 64 * 1024 if path == "/auth/documents" else
                   intake.MAX_BODY if path.endswith(("/intake", "/intake/submit")) else 220 * 1024**2 if uploading else 8192
                   if path == "/intake/file" or path.startswith("/auth/") or (mcp and path != "/mcp") else 8 * 1024**2)
        lengths = h.getlist("content-length")
        if not (desktop or mcp or origins):
            denied = 403
        elif len(lengths) != 1 or "transfer-encoding" in h or not re.fullmatch(r"[0-9]{1,10}", lengths[0]):
            denied = 411
        elif int(lengths[0]) > maximum:
            denied = 413
        elif h.get("content-type", "").split(";")[0].strip().lower() != (
                "multipart/form-data" if uploading else MCP_POST.get(path, "application/json")):
            denied = 415
    if not denied and customer:
        try:
            await run_in_threadpool(accounts.limit, request, "intake", 60, 300)
            await run_in_threadpool(intake.recipient, request)
        except HTTPException as error:
            denied = error.status_code
    if not denied and not customer and not static and not desktop and not mcp:
        code = await run_in_threadpool(authorized, request, project[1] if project else None)
        if path not in PUBLIC or code == 400:
            denied = code
    if not denied and mcp and path in {"/authorize", "/register", "/token"}:
        try:
            await run_in_threadpool(accounts.limit, request, "codex:" + path, 60, 300)
        except HTTPException as error:
            denied = error.status_code
    if denied:
        msg = {401: "Přihlaste se znovu.", 413: "Nahrajte soubory v menších dávkách.", 404: "Nenalezeno."}
        target = JSONResponse({"detail": msg.get(denied, "Požadavek není povolen.")}, status_code=denied)
    else:
        scope.setdefault("state", {})["hosted"] = True
        if mcp:
            target = {
                OAUTH_METADATA: codex_mcp.authorization_metadata,
                "/revoke": codex_oauth.revoke_request,
            }.get(path, extra.state.codex_transport)
        else:
            target = extra if extra_path else server.app
    user = getattr(request.state, "account", None)
    if denied or not user or user.get("demo"):
        return await private_server.protected(target, scope, receive, send)

    async def logged_send(message):
        if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
            pid = project[1] if project else None
            action = admin_activity.action_for(request, pid)
            if action:
                await run_in_threadpool(admin_activity.after_success, user["id"], action, pid)
        await send(message)

    await private_server.protected(target, scope, receive, logged_send)
