"""Restricted entry point for the owner's SSH tunnel. Never expose on the public network."""
import base64
import hashlib
import re

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .server import UI, app as studio

# Vue compiles its own templates. Authorize only the bundled inline import map.
_imports = (UI / "index.html").read_bytes().split(b'<script type="importmap">', 1)[1].split(b"</script>", 1)[0]
IMPORT_HASH = base64.b64encode(hashlib.sha256(_imports).digest()).decode("ascii")

MAX_BODY = 8 * 1024 * 1024
PROJECT = r"/studio/projects/[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
READ = re.compile(
    r"/(?:index\.html|[a-z-]+\.js|(?:style|survey|pilot)\.css|engine-ui/vue\.js|assets/voice/(?:worker\.js|cs-04\.tar\.gz|NOTICE\.txt)|assets/[a-z0-9.-]+\.(?:svg|woff2|png))?"
    r"|/studio/(?:catalog|manual-schema|projects|demo/(?:(?:project|practice|vstupy|vypocet)\.json|penb\.pdf))"
    rf"|{PROJECT}(?:/manual(?:/download/[a-zA-Z0-9_-]+\.(?:pdf|xml|json|zip))?)?"
)
WRITE = re.compile(rf"/studio/projects|{PROJECT}/(?:manual|manage)")
HOST = re.compile(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?")


def check(scope):
    headers = Headers(scope=scope)
    hosts = headers.getlist("host")
    if len(hosts) != 1 or not HOST.fullmatch(hosts[0]):
        return 400
    origins = headers.getlist("origin")
    if origins and origins != ["http://" + hosts[0]]:
        return 403
    if headers.get("sec-fetch-site", "none") not in {"same-origin", "none"}:
        return 403
    method, path = scope["method"], scope["path"]
    if method in {"GET", "HEAD"}:
        return None if READ.fullmatch(path) else 404
    if method != "POST" or not WRITE.fullmatch(path):
        return 404
    if not origins:
        return 403
    if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return 415
    lengths = headers.getlist("content-length")
    if "transfer-encoding" in headers or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
        return 411
    if int(lengths[0]) > MAX_BODY:
        return 413
    return None


async def app(scope, receive, send):
    if scope["type"] == "websocket":
        await send({"type": "websocket.close", "code": 1008})
        return
    if scope["type"] != "http":
        return await studio(scope, receive, send)

    code = check(scope)
    target = JSONResponse({"detail": "Požadavek není povolen."}, status_code=code) if code else studio
    return await protected(target, scope, receive, send)


async def protected(target, scope, receive, send):
    async def secured(message):
        if message["type"] == "http.response.start":
            h = MutableHeaders(scope=message)
            h["X-Content-Type-Options"] = "nosniff"
            h["X-Frame-Options"] = "DENY"
            h["Referrer-Policy"] = "no-referrer"
            h["Cross-Origin-Resource-Policy"] = "same-origin"
            h["Content-Security-Policy"] = (
                "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; "
                "form-action 'self'; connect-src 'self'; img-src 'self' data:; "
                f"script-src 'self' 'unsafe-eval' 'sha256-{IMPORT_HASH}'; style-src 'self' 'unsafe-inline'"
            )
            path = scope["path"]
            if path.startswith(("/intake/", "/studio/", "/auth/", "/api/", "/desktop/", "/codex/", "/.well-known/oauth-")) or path in {
                "/mcp", "/authorize", "/register", "/token", "/revoke",
            }:
                h["Cache-Control"] = "no-store"
        await send(message)

    return await target(scope, receive, secured)
