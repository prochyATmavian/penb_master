"""Short-lived desktop pairing. No reverse shell, incoming socket or arbitrary file interface."""
import base64
from pathlib import Path
import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
import jsonschema

from .accounts import digest, limit
from .engine import DATA, native, store

router = APIRouter()
cv = threading.Condition()
links = {}
tasks = {}
TTL = 4 * 3600


def purge():
    for pid, link in list(links.items()):
        if link["until"] < time.time():
            del links[pid]
    cv.notify_all()


def logout(sid):
    with cv:
        for pid in list(links):
            if links[pid]["sid"] == sid:
                del links[pid]
        cv.notify_all()


def online(pid):
    with cv:
        link = links.get(pid)
        return bool(link and link["until"] > time.time() and link.get("seen", 0) > time.time() - 35)


@router.get("/auth/desktop")
def download():
    return FileResponse(Path(__file__).with_name("penb_codex.py"), filename="penb_codex.py",
                        media_type="application/octet-stream")


@router.get("/studio/projects/{pid}/desktop")
def status(pid: str):
    return {"connected": online(pid)}


@router.post("/studio/projects/{pid}/desktop/{action}")
def manage(pid: str, action: str, request: Request):
    user = request.state.account
    with cv:
        purge()
        if action == "disconnect":
            links.pop(pid, None)
            cv.notify_all()
            return {"connected": False}
        if action != "connect":
            raise HTTPException(404)
        if online(pid):
            raise HTTPException(409, "Codex už je připojený.")
        return pairing(pid, user)


def pairing(pid, user, *, owner_runner=False):
    with cv:
        code = secrets.token_hex(7).upper()
        links[pid] = dict(code=digest(code), sid=user["token"], until=time.time()+300,
                          expires=user["expires"], owner_runner=owner_runner)
        cv.notify_all()
        return dict(code=code[:7]+"-"+code[7:], expires=300)


@router.post("/desktop/pair")
def pair(request: Request, body: dict):
    limit(request, "pair", 20, 300)
    code = digest(str(body.get("code", "")).replace("-", "").strip().upper())
    with cv:
        purge()
        for pid, link in links.items():
            if link.get("code") == code:
                token = secrets.token_urlsafe(32)
                del link["code"]
                link.update(token=digest(token), seen=time.time(), until=min(time.time()+TTL, link["expires"]))
                return dict(token=token, project=store.get(pid).name, pid=pid)
    raise HTTPException(403, "Tento kód je neplatný nebo již vypršel.")


def bearer(request):
    value = request.headers.get("x-penb-desktop", "")
    if len(value) != 43:
        raise HTTPException(401)
    return digest(value)


def lookup(request):
    token = bearer(request)
    for pid, link in links.items():
        if link.get("token") == token and link["until"] > time.time():
            link["seen"] = time.time()
            return pid, link
    raise HTTPException(401, "Spojení již není platné.")


@router.post("/desktop/next")
def reserve(request: Request, body: dict):
    with cv:
        pid, link = lookup(request)
        active = [k for k, t in tasks.items() if t["link"] is link and t.get("taken") and not t["done"]]
        answer = {"active": active}
        if body.get("available") is True:
            for key, task in tasks.items():
                if task["link"] is link and not task.get("taken") and not task["done"]:
                    task["taken"] = True
                    answer["task"] = dict(id=key, **task["data"])
                    break
        return answer


@router.post("/desktop/finish")
def finish(request: Request, body: dict):
    with cv:
        _, link = lookup(request)
        task = tasks.get(str(body.get("id")))
        if not task or not task.get("taken") or task["link"] is not link or task["done"]:
            raise HTTPException(409, "Úloha již není aktivní.")
        task.update(done=True, answer=body.get("answer"), error=bool(body.get("failed")),
                    monthly_limit=body.get("reason") == "monthly_limit")
        cv.notify_all()
        return {"ok": True}


@router.post("/desktop/close")
def close(request: Request):
    with cv:
        pid, _ = lookup(request)
        del links[pid]
        cv.notify_all()
    return {"ok": True}


@router.post("/desktop/read")
def read(request: Request, body: dict):
    token = bearer(request)
    with cv:
        task = tasks.get(str(body.get("id")))
        if (not task or not task.get("taken") or task["done"] or task["reader"] != token or
                links.get(task["pid"]) is not task["link"] or task["link"]["until"] < time.time()):
            raise HTTPException(403)
    return read_source(task["pid"], task["sources"], body.get("tool"), body.get("arguments"))


def read_source(pid, sources, name, args):
    if not isinstance(args, dict):
        raise HTTPException(400)
    if name in ("schema", "catalogue"):
        from . import reader
        if name == "catalogue":
            return {"text": reader.catalogue()}
        try:
            return {"text": reader.schema(**args)}
        except (KeyError, TypeError):
            raise HTTPException(400, "Neznámé schéma.")
    page = args.get("page", 1)
    if type(page) is not int or page < 1:
        raise HTTPException(400)
    raw = sources.get(str(args.get("asset_id")) + ":" + str(page))
    if not raw or not Path(raw).resolve().is_relative_to((DATA / "evidence" / pid).resolve()):
        raise HTTPException(403)
    if name == "page_text":
        start = args.get("start", 0)
        if type(start) is not int or start < 0:
            raise HTTPException(400)
        return {"text": native.evidence_tools.full_text(Path(raw), page)[start:start + 16000]}
    if name == "page_image":
        region = args.get("region")
        if region is not None and not (isinstance(region, list) and len(region) == 4 and
                all(type(n) in (float, int) and 0 <= n <= 1 for n in region)
                and region[0] < region[2] and region[1] < region[3]):
            raise HTTPException(400)
        data = native.evidence_tools.preview(Path(raw), page, max_dimension=2400, region=region)
        return {"image": base64.b64encode(data).decode()}
    raise HTTPException(404)


def transform(job, prompt, schema, images, sources):
    pid = job["project_id"]
    key = secrets.token_hex(16)
    reader = secrets.token_urlsafe(32)
    payload = dict(prompt=prompt, schema=schema, images=[base64.b64encode(i).decode() for i in images],
                   reader=reader, kind=job["kind"])
    with cv:
        if not online(pid):
            raise ValueError("Připojte Codex k projektu a akci zopakujte.")
        link = links[pid]
        task = tasks[key] = dict(data=payload, sources=sources, link=link, pid=pid, done=False, reader=digest(reader))
    deadline = time.monotonic() + 1250
    try:
        while True:
            with cv:
                if links.get(pid) is not link or not online(pid):
                    raise ValueError("Spojení s počítačem bylo přerušeno. Znovu připojte Codex.")
                if task["done"]:
                    break
                if time.monotonic() > deadline:
                    raise ValueError("Vypršel čas pro zpracování v Codexu.")
                cv.wait(2)
            if store.get_job(job["id"]).get("cancel_requested"):
                raise ValueError("Zpracování bylo zastaveno.")
        if task["error"] and task.get("monthly_limit"):
            raise ValueError("Serverový Codex dosáhl měsíčního limitu spuštění. Pokračovat můžete příští měsíc.")
        if task["error"]:
            raise ValueError("Codex nedokončil úlohu. Zkontrolujte hlášení v okně konektoru.")
        try:
            jsonschema.validate(task["answer"], schema)
        except jsonschema.ValidationError as exc:
            raise ValueError("Výsledek z počítače neodpovídá požadovanému schématu.") from exc
        return task["answer"]
    finally:
        with cv:
            tasks.pop(key, None)
