#!/usr/bin/env python3
"""Read-only checks for the Mac end of the private SSH tunnel."""
from http.client import HTTPConnection
from pathlib import Path
import json
import sys

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
HOST = "127.0.0.1"
ORIGIN = f"http://{HOST}:{PORT}"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def check(path, expected, method="GET", headers=None, body=None):
    connection = HTTPConnection(HOST, PORT, timeout=30)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        if response.status != expected:
            raise RuntimeError(f"{method} {path} returned {response.status}, expected {expected}")
        if (response.getheader("X-Frame-Options") != "DENY"
                or response.getheader("X-Content-Type-Options") != "nosniff"
                or "frame-ancestors 'none'" not in response.getheader("Content-Security-Policy", "")
                or (path.startswith("/studio/") and response.getheader("Cache-Control") != "no-store")):
            raise RuntimeError(f"Missing security headers on {path}")
        return data
    finally:
        connection.close()


def main():
    for path in sorted(FRONTEND.rglob("*")):
        if path.suffix not in {".js", ".css", ".svg", ".woff2", ".html"} or path.is_symlink():
            continue
        if check("/" + path.relative_to(FRONTEND).as_posix(), 200) != path.read_bytes():
            raise RuntimeError(f"Deployed file differs from {path.name}")
    check("/engine-ui/vue.js", 200)
    if json.loads(check("/auth/session", 200)) != {"hosted": True, "user": None}:
        raise RuntimeError("Unexpected server capabilities")
    projects = "/studio/projects"
    for path in (projects, "/studio/catalog", "/studio/manual-schema", "/auth/notifications", "/auth/desktop"):
        check(path, 401)
    check(projects, 400, headers={"Host": "outside.invalid"})
    check(projects, 403, headers={"Sec-Fetch-Site": "cross-site"})
    # Invalid JSON cannot create a project even if the request filter regresses.
    for origin in (None, "null", "https://outside.invalid"):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        check(projects, 403, "POST", headers, b"{")
    check(projects, 415, "POST", {"Origin": ORIGIN, "Content-Type": "text/plain"}, b"{")
    check(projects + "/00000000-0000-0000-0000-000000000000/analyze", 401,
          "POST", {"Origin": ORIGIN, "Content-Type": "application/json"}, b"{")
    check("/ws", 404, headers={"Origin": ORIGIN, "Connection": "Upgrade", "Upgrade": "websocket",
                               "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="})
    print("OK: UI, portal, authentication, security headers, host, origin, content type and WebSocket restrictions")


if __name__ == "__main__":
    main()
