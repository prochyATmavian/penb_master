"""Portal side of the private operator connection. Only sends a project pairing code."""
import os
import socket

from fastapi import HTTPException


def enabled(account):
    if not os.getenv("PENB_OWNER_CODEX_SOCKET") or not account or account.get("status") != "active":
        return False
    if os.getenv("PENB_SERVER_CODEX_ACCESS") == "approved":
        return True
    return bool(account.get("admin") and account["login"] == "penb")


def attach(pid, request):
    from . import bridge

    if not enabled(request.state.account):
        raise HTTPException(403)
    with bridge.cv:
        if bridge.online(pid) and bridge.links[pid].get("owner_runner"):
            return
        code = bridge.pairing(pid, request.state.account, owner_runner=True)["code"]
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(35)
            sock.connect(os.environ["PENB_OWNER_CODEX_SOCKET"])
            sock.sendall(code.encode("ascii") + b"\n")
            with sock.makefile("rb") as stream:
                ready = stream.readline(16) == b"ready\n"
    except OSError:
        ready = False
    if not ready:
        raise HTTPException(503, "Zpracování je dočasně nedostupné. Zkuste to později.")
