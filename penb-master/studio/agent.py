"""Bounded transformations. Codex returns data, the server owns writes and transitions."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
import jsonschema
from . import contract, extract, mapping, penb_codex, records
from .engine import DATA, ENGINE, ROOT, store

_processes = {}
_lock = threading.Lock()


def binary():
    return shutil.which("codex") or next(
        (
            str(p)
            for p in (
                Path(
                    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
                ),
            )
            if p.is_file()
        ),
        None,
    )


def stop(job_id):
    with _lock:
        for proc in _processes.get(job_id, ()):
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass


def progress(job, message):
    if store.get_job(job["id"]).get("cancel_requested"):
        raise ValueError("Zpracování bylo zastaveno.")
    job.update(status="running", progress=message)
    store.put_job(job)


def transform(job, prompt, schema, images, sources):
    if job.get("runner") == "codex":
        from .codex_mcp import transform as codex_transform

        return codex_transform(job, prompt, schema, images, sources)
    if job.get("desktop"):
        from .bridge import transform as desktop_transform
        return desktop_transform(job, prompt, schema, images, sources)
    exe = binary()
    if not exe:
        raise ValueError("Codex CLI není k dispozici. Zkontrolujte instalaci a codex login status.")
    folder = DATA / "codex" / job["id"]
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        work = Path(temp)
        records.write(work / "schema.json", schema)
        records.write(work / "sources.json", sources)
        prefix = "mcp_servers.penb_reader."
        options = {
            "model_reasoning_effort": job.get("reasoning_effort") or penb_codex.REASONING_EFFORT,
            "approval_policy": "never",
            "web_search": "disabled",
            "features.shell_tool": False,
            "features.multi_agent_v2": False,
            prefix + "command": sys.executable,
            prefix + "args": [str(ROOT / "studio/reader.py")],
            prefix + "env": {
                "REBUILD_ROOT": str(ENGINE),
                "PENB_DATA": str(DATA),
                "PENB_READ_MANIFEST": str(work / "sources.json"),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            prefix + "required": True,
            prefix + "startup_timeout_sec": 60,
            prefix + "enabled_tools": ["schema", "catalogue", "page_image", "page_text"],
        }
        # This private child process can only read the selected pages and schemas.
        for name in options[prefix + "enabled_tools"]:
            options[prefix + "tools." + name + ".approval_mode"] = "approve"
        cmd = [
            exe,
            "exec",
            "--model",
            job.get("model") or penb_codex.MODEL,
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "-C",
            str(work),
            "--output-schema",
            str(work / "schema.json"),
            "--output-last-message",
            str(work / "answer.json"),
        ]
        for k, v in options.items():
            # Config overrides take TOML values. Environment tables use TOML inline-table syntax.
            encoded = (
                "{" + ", ".join(a + "=" + json.dumps(b, ensure_ascii=False) for a, b in v.items()) + "}"
                if isinstance(v, dict)
                else json.dumps(v, ensure_ascii=False)
            )
            cmd.extend(["-c", k + "=" + encoded])
        for index, data in enumerate(images):
            f = work / f"page-{index}.jpg"
            f.write_bytes(data)
            cmd.extend(["-i", str(f)])
        cmd.extend(["--json", "-"])
        with (folder / "diagnostics.log").open("ab") as log:
            with _lock:
                if store.get_job(job["id"]).get("cancel_requested"):
                    raise ValueError("Zpracování bylo zastaveno.")
                proc = subprocess.Popen(
                    cmd, cwd=work, stdin=subprocess.PIPE, stdout=log, stderr=log, start_new_session=True
                )
                _processes.setdefault(job["id"], set()).add(proc)
            try:
                proc.communicate(prompt.encode(), timeout=1200)
            except subprocess.TimeoutExpired as exc:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                raise ValueError("Vypršel čas pro jeden převod. Dokončené extrakce jsou uložené.") from exc
            finally:
                with _lock:
                    active = _processes[job["id"]]
                    active.discard(proc)
                    if not active:
                        del _processes[job["id"]]
        if proc.returncode or not (work / "answer.json").is_file():
            raise ValueError(
                "Codex nedodal výsledek. Zkontrolujte codex login status a runtime/codex/"
                + job["id"]
                + "/diagnostics.log."
            )
        value = records.read(work / "answer.json")
        jsonschema.validate(value, schema)
        return value


def worker(job):
    job["started"] = store.now()
    try:
        doc = store.get(job["project_id"])
        folder = records.directory(doc.id)
        if job["kind"] == "studio-analysis":
            from . import interviews, model_extract
            variant=interviews.check(job.get("variant","v1"))
            if job.get("review_only") and variant!="v1":
                ex=records.read(folder/"extraction.json")
                if not ex or ex["source_sha"]!=records.source_hash(doc):
                    raise ValueError("Rozbor už neodpovídá podkladům.")
                result=dict(pages=len(ex["pages"]),fields=len(ex["facts"]))
            else:
                result = extract.run(doc, job, transform, progress)
                ex=records.read(folder/"extraction.json")
            if variant!="v1":
                # V1 is already valid. Keep it usable even when the optional step fails.
                job["review_only"]=True
                job["model_step"]=True
                progress(job,"Sestavuji model V2 a kontroluji prvky mezi výkresy.")
                model_extract.ensure(folder,ex,job,transform)
                progress(job,"Ověřuji soupis a chybějící údaje.")
                interviews.read(folder,ex,variant)
            interviews.select(folder,variant,ex)
        else:
            snap = records.read(folder / "submission.json")
            if (
                not snap
                or snap["source_sha"] != records.source_hash(doc)
                or snap["contract"] not in contract.COMPATIBLE
            ):
                raise ValueError("Uzavřené vstupy nejsou aktuální.")
            from . import facades

            if job["kind"] == "studio-prepare" and snap.get("estimate_keys") and not snap.get("estimates"):
                from . import estimates
                progress(job, "Dopočítávám označené údaje z podkladů a kontroluji navazující otázky.")
                snap = estimates.complete(doc, snap, job, transform)
            if job["kind"] == "studio-prepare" and (snap.get("estimate_keys") or snap.get("building")):
                from . import guidance
                guidance.finalize(snap)
                records.write(folder / "submission.json", snap)
            if job["kind"] == "studio-facades-calc":
                result = facades.run_job(doc, snap, job, progress)
            elif job["kind"] == "studio-prepare" and facades.supported(snap["resolved"]) and not (
                snap.get("building",{}).get("automatic") and
                not facades.guidance.ordinary_assessment(snap["resolved"].get("purpose.exemptions",""))
            ):
                progress(job, "Převádím souhrnné výměry fasád a parametry soustav.")
                try:
                    params = facades.prepare(snap, job, transform, doc.revision)
                except ValueError as exc:
                    progress(job, "Souhrnný výkaz nestačí. Připravuji podrobné zadání.")
                    result = mapping.prepare(doc, snap, job, transform, progress)
                    result["facade_route_reason"] = str(exc)
                    records.write(folder / "sealed.json", snap)
                else:
                    records.write(folder / "facades-prepared.json", params)
                    result = dict(
                        method=facades.METHOD,
                        revision=doc.revision,
                        inputs_sha256=facades.penb.digest(params),
                    )
            elif job["kind"] in ("studio-working-map", "studio-working-calc"):
                from . import comparison

                result = comparison.run_job(doc, snap, job, transform, progress)
            else:
                result = mapping.prepare(doc, snap, job, transform, progress)
                records.write(folder / "sealed.json", snap)
        progress(job, "Zpracování dokončeno.")
        job.update(status="complete", result=result)
    except Exception as exc:
        job.update(status="failed", error=str(exc)[:2400])
        job.setdefault("issues", [])
    if store.get_job(job["id"]).get("cancel_requested"):
        job.update(status="cancelled", error=None)
    job["finished"] = store.now()
    store.put_job(job)
