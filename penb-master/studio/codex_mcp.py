"""Serve only transformations requested from an owned project in the portal."""

import base64
import json
import os
import re
import secrets
import threading
import time
from functools import wraps
from urllib.parse import quote

from fastapi import HTTPException
import jsonschema
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.routes import build_metadata
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ImageContent, ToolAnnotations
from pydantic import AnyHttpUrl
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import bridge, codex_oauth
from .engine import store

WAIT_SECONDS = 1200
PART_SIZE = 12000
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
AUTH = AuthSettings(
    issuer_url=AnyHttpUrl(codex_oauth.ORIGIN),
    resource_server_url=AnyHttpUrl(codex_oauth.RESOURCE),
    required_scopes=[codex_oauth.SCOPE],
    validate_token_resource=True,
    client_registration_options=ClientRegistrationOptions(
        enabled=True, valid_scopes=codex_oauth.SCOPES, default_scopes=codex_oauth.SCOPES,
    ),
    revocation_options=RevocationOptions(enabled=True),
)
condition = threading.Condition()
tasks = {}


async def authorization_metadata(scope, receive, send):
    metadata = build_metadata(AUTH.issuer_url, None, AUTH.client_registration_options, AUTH.revocation_options)
    metadata.token_endpoint_auth_methods_supported = ["none", "client_secret_post", "client_secret_basic"]
    response = JSONResponse(metadata.model_dump(mode="json", exclude_none=True))
    await response(scope, receive, send)


def threaded(tool):
    @wraps(tool)
    async def run(*args, **kwargs):
        return await run_in_threadpool(tool, *args, **kwargs)
    return run


def plugin_id():
    value = os.getenv("PENB_CODEX_PLUGIN_ID", "")
    return value if re.fullmatch(r"[A-Za-z0-9._@-]{1,160}", value) else None


def enabled_for(account):
    logins = os.getenv("PENB_CODEX_PLUGIN_LOGINS", "").split()
    return bool(account and plugin_id() and (not logins or account["login"] in logins))


def launch_url(job_id):
    prompt = (f"[@PENBMaster](plugin://{plugin_id()}) Zpracuj úlohu PENBMaster {job_id}. "
              "Pokračuj podle instrukcí pluginu až do uložení výsledku v projektu.")
    return "codex://new?prompt=" + quote(prompt, safe="")


def recover():
    with store.connect() as db:
        db.execute("""
            UPDATE jobs SET document=json_set(document,'$.status','failed','$.error',?,'$.finished',?)
            WHERE json_extract(document,'$.runner')='codex'
              AND json_extract(document,'$.status') IN ('queued','running')
        """, ("Server se restartoval. Spusťte zpracování znovu.", store.now()))


def transform(job, prompt, schema, images, sources):
    identifier = secrets.token_hex(16)
    task = dict(prompt=prompt, schema=schema, images=images, sources=sources)
    deadline = time.monotonic() + WAIT_SECONDS
    with condition:
        tasks.setdefault(job["id"], {})[identifier] = task
        condition.notify_all()
    try:
        while True:
            if store.get_job(job["id"]).get("cancel_requested"):
                raise ValueError("Zpracování bylo zastaveno.")
            with condition:
                if "result" in task:
                    return task["result"]
                if time.monotonic() >= deadline:
                    raise ValueError("Codex nedodal výsledek včas. Zpracování můžete spustit znovu.")
                condition.wait(1)
    finally:
        with condition:
            group = tasks[job["id"]]
            del group[identifier]
            if not group:
                del tasks[job["id"]]
            condition.notify_all()


def owned_job(job_id):
    token = get_access_token()
    if token is None or token.resource != codex_oauth.RESOURCE:
        raise ToolError("Propojte účet PENBMaster.")
    with store.connect() as db:
        row = db.execute("""
            SELECT j.document FROM jobs j JOIN owners o ON o.pid=j.project_id
            WHERE j.id=? AND o.uid=? AND json_extract(j.document,'$.runner')='codex'
        """, (job_id, token.subject)).fetchone()
    if row is None:
        raise ToolError("Úloha v tomto účtu nebyla nalezena.")
    return json.loads(row["document"])


def current_task(job_id, task_id):
    job = owned_job(job_id)
    with condition:
        task = tasks.get(job_id, {}).get(task_id)
    if task is None or job.get("cancel_requested") or job["status"] not in {"queued", "running"}:
        raise ToolError("Část už není aktivní. Zavolejte next_task.")
    return job, task


@threaded
def next_task(job_id: str) -> dict:
    """Wait briefly for the next part of this job. Process every part until the job ends."""
    deadline = time.monotonic() + 8
    while True:
        job = owned_job(job_id)
        if job.get("cancel_requested"):
            return {"status": "cancelled"}
        if job["status"] not in {"queued", "running"}:
            return {"status": job["status"], "message": job.get("error"),
                    "project_url": codex_oauth.ORIGIN + "/?projekt=" + job["project_id"]}
        with condition:
            for task_id, task in tasks.get(job_id, {}).items():
                if "result" not in task:
                    return dict(status="task", task_id=task_id, image_count=len(task["images"]),
                                prompt_parts=(len(task["prompt"]) + PART_SIZE - 1) // PART_SIZE)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {"status": "pending", "message": job.get("progress")}
            condition.wait(min(remaining, 1))


@threaded
def task_prompt(job_id: str, task_id: str, part: int) -> str:
    """Read one part of the task prompt. Fetch all parts in order, starting at 1."""
    _, task = current_task(job_id, task_id)
    start = (part - 1) * PART_SIZE
    if start < 0 or start >= len(task["prompt"]):
        raise ToolError("Neplatná část zadání.")
    return task["prompt"][start:start + PART_SIZE]


@threaded
def task_schema(job_id: str, task_id: str) -> dict:
    """Return the validation schema for the task result."""
    return current_task(job_id, task_id)[1]["schema"]


def image(encoded):
    return ImageContent(type="image", data=encoded, mimeType="image/jpeg")


@threaded
def task_image(job_id: str, task_id: str, index: int) -> ImageContent:
    """View an image attached to the task. Image indices start at 1."""
    _, task = current_task(job_id, task_id)
    if not 1 <= index <= len(task["images"]):
        raise ToolError("Neplatné číslo obrázku.")
    return image(base64.b64encode(task["images"][index - 1]).decode("ascii"))


@threaded
def task_reference(job_id: str, task_id: str, tool: str, arguments: dict) -> ImageContent | str:
    """Read a reference using page_image, page_text, schema or catalogue and their task arguments."""
    job, task = current_task(job_id, task_id)
    try:
        result = bridge.read_source(job["project_id"], task["sources"], tool, arguments)
    except HTTPException as error:
        raise ToolError("Podklad nebo schéma pro tento krok není dostupné.") from error
    except (OSError, ValueError):
        raise ToolError("Podklad se nepodařilo načíst.") from None
    if "image" in result:
        return image(result["image"])
    return json.dumps(result["text"], ensure_ascii=False)


@threaded
def submit_task(job_id: str, task_id: str, result: dict) -> dict:
    """Validate and submit a task result to the original PENBMaster job."""
    _, task = current_task(job_id, task_id)
    try:
        jsonschema.validate(result, task["schema"])
        json.dumps(result, allow_nan=False)
    except jsonschema.ValidationError as error:
        path = "/".join(str(key) for key in error.absolute_path) or "/"
        raise ToolError(f"Výsledek neprošel validací ({path}, {error.validator}). Opravte jej a odešlete znovu.") from None
    except ValueError:
        raise ToolError("Číselné hodnoty musí být konečné.") from None
    with condition:
        if task is not tasks.get(job_id, {}).get(task_id):
            raise ToolError("Část už není aktivní. Zavolejte next_task.")
        if "result" not in task:
            task["result"] = result
            condition.notify_all()
    return {"accepted": True}


def build_server():
    mcp = FastMCP(
        "PENBMaster",
        instructions="Process only an existing PENBMaster job provided by the user. Start with next_task.",
        auth_server_provider=codex_oauth.Provider(), auth=AUTH, stateless_http=True, json_response=True,
    )
    for tool in (next_task, task_prompt, task_schema):
        mcp.add_tool(tool, annotations=READ)
    for tool in (task_image, task_reference):
        mcp.add_tool(tool, annotations=READ, structured_output=False)
    mcp.add_tool(submit_task, annotations=WRITE)
    return mcp
