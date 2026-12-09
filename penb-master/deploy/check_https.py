"""Check the real HTTPS gateway without modifying the project database."""
from http.cookies import SimpleCookie
import http.client
import json
from pathlib import Path
import socket
import ssl
import sys

HOST = "penb.sunio.cz"
ORIGIN = "https://" + HOST
ACCOUNT = Path.home() / ".config/penb-master/penb.sunio.cz.txt"


def verify(test_certificate=None):
    if ACCOUNT.is_symlink() or ACCOUNT.stat().st_mode & 0o077:
        raise PermissionError("Expected private account file with mode 0600")
    url, user, password = ACCOUNT.read_text().splitlines()
    if url != ORIGIN + "/" or user != "Uživatel: penb" or not password.startswith("Heslo: "):
        raise ValueError("Unexpected account file")
    session_cookie = ""
    context = ssl.create_default_context(cafile=test_certificate)
    if not test_certificate and not context.cert_store_stats()["x509_ca"] and sys.platform == "darwin":
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")

    def check(path, expected, auth=True, method="GET", headers=None, body=None):
        nonlocal session_cookie
        h = dict(headers or {})
        if auth:
            h["Cookie"] = session_cookie
        conn = http.client.HTTPSConnection(HOST, context=context, timeout=30)
        try:
            if test_certificate:
                raw = socket.create_connection(("127.0.0.1", 18443), timeout=15)
                conn.sock = context.wrap_socket(raw, server_hostname=HOST)
            conn.request(method, path, body=body, headers=h)
            response = conn.getresponse()
            content = response.read()
            if response.status != expected:
                raise RuntimeError(f"{method} {path} returned {response.status}, expected {expected}")
            if path == "/auth/login" and expected == 200:
                cookies = SimpleCookie(response.getheader("Set-Cookie", ""))
                cookie = cookies["__Host-penb"]
                if not (cookie["secure"] and cookie["httponly"] and cookie["path"] == "/"
                        and not cookie["domain"] and cookie["samesite"].lower() in ("lax", "strict")):
                    raise RuntimeError("Missing session protection")
                session_cookie = cookie.key + "=" + cookie.value
            if expected == 401 and not response.getheader("Strict-Transport-Security"):
                raise RuntimeError("Missing HSTS on sign-in challenge")
            if expected == 200 and (not response.getheader("Strict-Transport-Security")
                                    or "no-store" not in response.getheader("Cache-Control", "")
                                    or "frame-ancestors 'none'" not in response.getheader("Content-Security-Policy", "")):
                raise RuntimeError("Missing security headers")
            print(method, path, response.status)
            return content
        finally:
            conn.close()

    projects = "/studio/projects"
    for path in (projects, "/studio/manual-schema", "/auth/notifications", "/auth/desktop",
                 "/studio/demo/project.json", "/studio/demo/penb.pdf"):
        check(path, 401, auth=False)
    if json.loads(check("/auth/session", 200, auth=False)) != {"hosted": True, "user": None}:
        raise RuntimeError("Unexpected anonymous session")
    headers = {"Content-Type": "application/json", "Origin": ORIGIN}
    signin = json.dumps({"login": "penb", "password": password.removeprefix("Heslo: ")}).encode()
    user = json.loads(check("/auth/login", 200, False, "POST", headers, signin))["user"]
    try:
        if not user["admin"] or json.loads(check("/auth/session", 200))["user"] != user:
            raise RuntimeError("Expected signed-in administrator")
        check("/auth/notifications", 200)
        verify_access(check, projects)
    finally:
        check("/auth/logout", 200, method="POST", headers=headers, body=b"{}")
    check(projects, 401)  # Deliberately replay the invalidated cookie.
    print("OK: TLS, sign-in, notifications, browser origin, write checks and sign-out")


def verify_access(check, projects):
    check(projects, 401, auth=False, headers={"Authorization": "Basic cGVuYjppbnZhbGlk"})
    if b"PENB master" not in check("/", 200):
        raise RuntimeError("Wrong HTML")
    navigation = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    check("/", 200, headers=navigation)
    check(projects, 403, headers=navigation)
    check("/main.js", 200)
    if not isinstance(json.loads(check(projects, 200)), list):
        raise RuntimeError("Invalid project list")
    check("/studio/catalog", 200)
    for name in ("project.json", "vstupy.json", "vypocet.json", "penb.pdf"):
        if check("/studio/demo/" + name, 200) != (Path(__file__).resolve().parents[1] / "studio/demo_data" / name).read_bytes():
            raise RuntimeError(f"Different demo artifact {name}")
    for origin in ("", "null", "https://outside.invalid", "http://127.0.0.1:8788", ORIGIN):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        # Invalid JSON cannot create a project, even with valid authentication.
        check(projects, 422 if origin == ORIGIN else 403, method="POST", headers=headers, body=b"{")
    check("/ws", 403, headers={"Origin": ORIGIN, "Connection": "Upgrade", "Upgrade": "websocket",
                              "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="})
    check("/.env", 404)
    check("/studio/projects/00000000-0000-0000-0000-000000000000/analyze", 404, method="POST",
          headers={"Origin": ORIGIN, "Content-Type": "application/json"}, body=b"{}")



if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else None)
