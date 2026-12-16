"""Local HTTP interface and deterministic PENB project lifecycle."""

import asyncio
import fcntl
import hashlib
import io
import json
import threading
import sqlite3
import os
from contextlib import asynccontextmanager
from fastapi import Request, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pydantic_core import to_json
from starlette.middleware.trustedhost import TrustedHostMiddleware
from . import building, interviews, model_extract
from . import ai_quota, owner_codex, intake, agent, comparison, contract, evidence, facades, manual, manual_evidence, mapping, records, room_areas, parts
from . import guidance, plan_rooms
from .engine import DATA, ENGINE, ROOT, native, penb, penb_pipeline, source_data, store
from .catalogue import catalogue
from . import addressing, admin_activity, detailed as expert, penb_codex, project_lifecycle, review, variants

ACTIVE = {"running", "queued"}
ANALYSIS = "studio-analysis"
PREPARE = "studio-prepare"
CALC = "penb-pipeline"
WORK_MAP = "studio-working-map"
WORK_CALC = "studio-working-calc"
FACADE_CALC = "studio-facades-calc"
JOB_KINDS = (ANALYSIS, PREPARE, CALC, WORK_MAP, WORK_CALC, FACADE_CALC)
preview_slots = threading.BoundedSemaphore(2)
UI = ROOT / "frontend"
WEB = ENGINE / "web"


@asynccontextmanager
async def lifespan(app):
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "server.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        store.init()
        with store.connect() as db:
            intake.init(db)
            ai_quota.init(db)
            project_lifecycle.init(db)
            db.execute("CREATE TABLE IF NOT EXISTS studio_samples(project_id TEXT PRIMARY KEY)")
        project_lifecycle.cleanup()
        if os.environ.get("PENB_CODEX_PLUGIN_ID"):
            from . import codex_mcp

            codex_mcp.recover()
        app.state.locks = {}
        yield
        for doc in store.list_projects():
            job = latest(doc["id"])
            if job and job["status"] in ACTIVE and job["kind"] in (ANALYSIS, PREPARE, WORK_MAP):
                agent.stop(job["id"])


app = FastAPI(title="PENB master", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.add_exception_handler(ValueError, native.invalid)
app.add_exception_handler(sqlite3.IntegrityError, ai_quota.database_error)
app.add_exception_handler(KeyError, native.missing)


def latest(pid):
    return next(
        (
            j
            for j in store.jobs(pid, omit_penb_results=True)
            if j["kind"] in JOB_KINDS
        ),
        None,
    )


def phase(j):
    if not j:
        return "upload"
    kind, status = j["kind"], j["status"]
    if status in ACTIVE:
        return {
            ANALYSIS: "analyzing",
            PREPARE: "preparing",
            CALC: "calculating",
            FACADE_CALC: "calculating",
            WORK_MAP: "preparing",
            WORK_CALC: "calculating",
        }[kind]
    if status != "complete" and "review_only" in j.keys() and j["review_only"]:
        return "questions"
    if status != "complete":
        return {
            ANALYSIS: "analysis_failed",
            PREPARE: "prepare_failed",
            CALC: "calculate_failed",
            FACADE_CALC: "calculate_failed",
            WORK_MAP: "prepare_failed",
            WORK_CALC: "working_calculate_failed",
        }[kind]
    return {
        ANALYSIS: "questions",
        PREPARE: "ready",
        CALC: "result",
        FACADE_CALC: "result",
        WORK_MAP: "working_ready",
        WORK_CALC: "result",
    }[kind]


def require_phase(pid, *allowed):
    job = latest(pid)
    if phase(job) not in allowed:
        raise HTTPException(409, "Tento krok již není aktuální. Obnovte stav projektu.")
    return job


@app.middleware("http")
async def local_writes(request, next_handler):
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        return JSONResponse({"detail": "Cizí původ požadavku."}, status_code=403)
    if request.headers.get("sec-fetch-site") == "cross-site" and request.method != "GET":
        return JSONResponse({"detail": "Cizí původ požadavku."}, status_code=403)
    size = request.headers.get("content-length", "0")
    if not size.isdigit() or int(size) > 500 * 1024**2:
        return JSONResponse({"detail": "Příliš velká dávka souborů."}, status_code=413)
    if request.url.path.endswith(("/intake", "/intake/submit")) and int(size) > intake.MAX_BODY:
        return JSONResponse({"detail": f"Balíček podkladů přesahuje {intake.MAX_PACKAGE // intake.MIB} MB."}, status_code=413)
    parts = request.url.path.strip("/").split("/")
    if (
        request.method == "POST"
        and len(parts) > 2
        and parts[:2] in (["api", "projects"], ["studio", "projects"])
    ):
        pid = parts[2]
        lock = app.state.locks.setdefault(pid, asyncio.Lock())
        async with lock:
            with store.connect() as db:
                if parts[3:] != ["manage"] and db.execute(
                        "SELECT 1 FROM project_archives WHERE pid=?", (pid,)).fetchone():
                    return JSONResponse({"detail": "Před úpravou vraťte projekt z archivu."}, status_code=409)
                running = db.execute(
                    "SELECT 1 FROM jobs WHERE project_id=? AND json_extract(document,'$.kind')=? "
                    "AND json_extract(document,'$.status') IN ('queued','running') LIMIT 1", (pid, manual.KIND)
                ).fetchone()
            if running:
                return JSONResponse({"detail": "Počkejte na dokončení ručního výpočtu."}, status_code=409)
            return await next_handler(request)
    return await next_handler(request)


class NewProject(BaseModel):
    name: str = Field(default="Nová budova", min_length=1, max_length=160)


class Revision(BaseModel):
    revision: int = Field(ge=0)


class Analyze(Revision):
    variant: str = "v1"


class Submit(Revision):
    token: str | None = None


class Calculate(Revision):
    drawings: room_areas.ReviewedDrawings | None = None


class Note(Revision):
    text: str = Field(min_length=1, max_length=100000)


def current(pid, revision):
    return native.completion_revision(pid, revision)


def is_sample(pid):
    with store.connect() as db:
        return bool(db.execute("SELECT 1 FROM studio_samples WHERE project_id=?", (pid,)).fetchone())


def project_view(doc):
    with store.connect() as db:
        saved = db.execute("SELECT saved_at FROM intake_drafts WHERE pid=?", (doc.id,)).fetchone()
        invite = db.execute("SELECT expires FROM intake_invites WHERE pid=? AND expires>CAST(strftime('%s','now') AS INTEGER)", (doc.id,)).fetchone()
    return dict(
        intake_saved_at=saved[0] if saved and not intake.status(doc) else None,
        intake_invited=bool(invite and not intake.status(doc)),
        id=doc.id,
        name=doc.name,
        revision=doc.revision,
        evidence=[
            {
                k: a.get(k)
                for k in (
                    "id",
                    "filename",
                    "pages",
                    "bytes",
                    "studio_role",
                    "kind",
                    "preview",
                    "note",
                    "sketch_original_id",
                    "studio_answers",
                    "studio_intake",
                    "studio_intake_topics",
                    "studio_from_intake",
                )
            }
            for a in doc.evidence
        ],
    )


def reference_available(pid):
    return (
        is_sample(pid)
        and evidence.REFERENCE.is_file()
        and hashlib.sha256(evidence.REFERENCE.read_bytes()).hexdigest()
        == "48fbdd40f85d57144e73c4f97475b0dbf35da60049bff44b0fcc4001bb1cafb5"
    )


# Sections A and I of the pinned sample. The latter prints indicators to two decimal places.
METRICS = (
    ("Energeticky vztažná plocha", "m²", 1783.7),
    ("Celková dodaná energie", "kWh/(m²·rok)", 102.27),
    ("Neobnovitelná primární energie", "kWh/(m²·rok)", 138.85),
)


def metric_rows(values, reference):
    rows = []
    for (label, unit, target), value in zip(METRICS, values, strict=True):
        row = dict(label=label, unit=unit, value=value)
        if reference:
            row["reference"] = target
        rows.append(row)
    return rows


def classified_rows(result, baseline):
    rows = metric_rows((result["area"], result["delivered_per_m2"], result["primary_per_m2"]), baseline)
    classes = result["classifications"]
    for row, key, target in zip(rows[1:], ("delivered", "nonrenewable_primary"), ("C", "D"), strict=True):
        row["grade"] = classes[key]["energy_class"]
        if baseline:
            row["specialist_grade"] = target
    additions = [
        (
            "Potřeba tepla na vytápění",
            "kWh/(m²·rok)",
            result["annual_heating_need_kwh"] / result["area"],
            None,
            52.0,
            None,
        ),
        ("Průměrný součinitel prostupu tepla", "W/(m²·K)", result["mean_u"], "mean_u", 0.40, "D"),
        ("Vytápění", "kWh/(m²·rok)", classes["heating"]["actual"], "heating", 69.5, "C"),
        ("Příprava teplé vody", "kWh/(m²·rok)", classes["dhw"]["actual"], "dhw", 25.6, "C"),
        ("Osvětlení", "kWh/(m²·rok)", classes["lighting"]["actual"], "lighting", 7.21, "C"),
    ]
    for label, unit, value, key, target, grade in additions:
        row = dict(label=label, unit=unit, value=value, grade=classes[key]["energy_class"] if key else None)
        if baseline:
            row.update(reference=target, specialist_grade=grade)
        rows.append(row)
    options=result.get("options",{})
    for key,label,enabled in (
        ("ventilation","Nucené větrání",options.get("vent_mode","natural")!="natural"),
        ("cooling","Chlazení",options.get("cooling_mode")=="yes"),
    ):
        if enabled:
            rows.append(dict(label=label,unit="kWh/(m²·rok)",value=classes[key]["actual"],grade=classes[key]["energy_class"]))
    if options.get("pv_mode")=="yes":
        for key,label in (("pv_kwh","Výroba FVE"),("onsite_regulated_kwh","Využití FVE v technických systémech"),
                          ("export_kwh","Přetoky FVE"),("battery_discharge_kwh","Energie dodaná z baterie")):
            if key!="battery_discharge_kwh" or options.get("battery_mode")=="yes":
                rows.append(dict(label=label,unit="kWh/rok",value=result["electricity_balance_kwh"][key]))
    return rows


def results(doc, job):
    if job["kind"] == FACADE_CALC:
        folder = records.directory(doc.id) / "facades" / job["id"]
        manifest = job["result"]["hashes"]
        if doc.revision != job["revision"] or any(
            hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest
            for name, digest in manifest.items()
        ):
            raise ValueError("Otisk nebo revize průkazu nesouhlasí.")
        result = records.read(folder / "vypocet.json")
        baseline = reference_available(doc.id)
        return dict(
            complete=False,
            classified_draft=True,
            protocol_sections=list("ABCDEFGHIJK"),
            signed=False,
            issued=False,
            energy_class=result["energy_class"],
            specialist_class="D" if baseline else None,
            rows=classified_rows(result, baseline),
            update_available=result["model_sha256"] != facades.IMPLEMENTATION_SHA,
            files=list(manifest),
            reference_available=baseline,
            blockers=[],
        )
    if job["kind"] == WORK_CALC:
        folder = records.directory(doc.id) / "working" / job["id"]
        manifest = job["result"]["hashes"]
        if doc.revision != job["revision"] or any(
            hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest
            for name, digest in manifest.items()
        ):
            raise ValueError("Otisk nebo revize pracovního výpočtu nesouhlasí.")
        ledger = records.read(folder / "hodinovy-vypocet.json")
        baseline = reference_available(doc.id)
        rows = metric_rows((ledger["area"], ledger["delivered_per_m2"], ledger["primary_per_m2"]), baseline)
        return dict(
            complete=False,
            working_comparison=True,
            rows=rows,
            files=list(manifest),
            reference_available=baseline,
            blockers=[
                dict(
                    reason="Srovnávací model používá uvedené předpoklady a počítá pouze hodnocenou budovu. Třída vyžaduje samostatný výpočet referenční budovy."
                )
            ],
        )
    folder = DATA / "penb-pipeline" / doc.id / job["id"]
    review = json.loads((folder / "pipeline-readiness.json").read_text())
    manifest = json.loads((folder / "manifest.json").read_text())
    digest = manifest["files"].get("penb.pdf")
    if (
        not digest
        or hashlib.sha256((folder / "penb.pdf").read_bytes()).hexdigest() != digest
        or doc.revision != job["revision"]
    ):
        raise ValueError("Výstup nemá platný otisk nebo nepatří aktuální revizi.")
    complete = bool(
        review["can_generate_complete_unsigned_penb"]
        and review["rendered_current_template_verified"]
        and review["status"] == "complete_unsigned_for_specialist_review"
        and review.get("current_template_pdf_sha256") == digest
    )
    protocol = json.loads((folder / "protocol-data.json").read_text())
    area = protocol["geometry"]["energy_reference_area_m2"]

    def per_area(book):
        return sum(sum(row.values()) for row in book.values()) / area if book is not None and area else None

    metrics = [
        area,
        per_area(protocol["annual_delivered_by_carrier_and_use_kwh"]),
        per_area(
            protocol.get(
                "annual_net_primary_by_carrier_and_use_kwh",
                protocol["annual_primary_by_carrier_and_use_kwh"],
            )
        ),
    ]
    baseline = reference_available(doc.id)
    rows = metric_rows(metrics, baseline)
    return dict(
        complete=complete,
        rows=rows,
        blockers=review["blockers"],
        reference_available=baseline,
        files=[
            n
            for n in ("penb.pdf", "calculation-annex.pdf", "pipeline-readiness.json", "replay.zip",
                      "enex-draft.xml", "enex-export-audit.json", "enex-local-package.zip")
            if (folder / n).is_file() and (not n.startswith("enex-") or
                hashlib.sha256((folder / n).read_bytes()).hexdigest() == manifest["files"].get(n))
        ],
    )


@app.get("/auth/session")
def local_session():
    return {"hosted": False, "user": {"name": "Místní účet", "admin": False}}


@app.get("/studio/catalog")
def catalog(request: Request = None):
    return dict(
        groups=[
            dict(
                key=r[0],
                label=r[1],
                expects=r[5],
                questions=[f["label"] for f in contract.FIELDS if f["group"] == r[0]],
            )
            for r in penb.INPUTS
        ],
        fields=len(contract.FIELDS),
        presets=catalogue(),
        contract_sha256=contract.VERSION,
        sample=evidence.SAMPLE.is_dir(),
        codex=bool(agent.binary()) and not getattr(getattr(request, "state", None), "hosted", False),
    )


@app.get("/ochrana-udaju")
def privacy_notice():
    return FileResponse(UI / "privacy.html", media_type="text/html")


@app.get("/studio/projects")
def projects(request: Request):
    # Projects can share a name. Read only the fields needed to identify each run.
    account = getattr(request.state, "account", None)
    owned = "WHERE p.id IN (SELECT pid FROM owners WHERE uid=?)" if account else ""
    placeholders = ",".join("?" for _ in JOB_KINDS)
    with store.connect() as db:
        rows = db.execute(
            f"""
            SELECT p.id, json_extract(p.document, '$.name') AS name,
                   json_extract(j.document, '$.kind') AS kind,
                   json_extract(j.document, '$.status') AS status,
                   coalesce(json_extract(j.document, '$.finished'),
                            json_extract(j.document, '$.created')) AS processed_at
            FROM projects p
            LEFT JOIN (
                SELECT project_id, max(rowid) AS last_job FROM jobs
                WHERE json_extract(document, '$.kind') IN ({placeholders})
                GROUP BY project_id
            ) chosen ON chosen.project_id = p.id
            LEFT JOIN jobs j ON j.rowid = chosen.last_job
            {owned}
            ORDER BY p.rowid DESC
            """,
            (*JOB_KINDS, account["id"]) if account else JOB_KINDS,
        )
        items = []
        for row in rows:
            pid = row["id"]
            item = dict(id=pid, name=row["name"], processed_at=row["processed_at"],
                        phase=phase(row if row["kind"] else None), cancelled=row["status"] == "cancelled")
            info = records.read(records.directory(pid) / "specialist-index.json")
            if info:
                status = db.execute(
                    "SELECT json_extract(document,'$.status') FROM jobs WHERE project_id=? AND id=?",
                    (pid, info["job"]),
                ).fetchone()
                item.update(manual_status=status[0] if status else "draft",
                            manual_saved_at=info["saved_at"], manual_own=info["own"],
                            manual_detailed=info.get("detailed", False),
                            manual_from_extraction=info.get("from_extraction", False))
            item.update(project_lifecycle.metadata(db, pid, info))
            items.append(item)
        return items


@app.post("/studio/projects/{pid}/manage")
def manage_project(pid: str, body: project_lifecycle.Change, request: Request):
    return project_lifecycle.change(pid, body, getattr(request.state, "account", None))


@app.post("/studio/projects")
def create(body: NewProject, request: Request):
    model = native.Create(name=body.name.strip() or "Nová budova")
    if getattr(request.state, "hosted", False):
        uid = request.state.account["id"]
        with ai_quota.creation_lock:
            ai_quota.check_open(uid)
            doc = native.create(model)
            with store.connect() as db:
                db.execute("INSERT INTO owners VALUES (?,?)", (doc.id, uid))
                admin_activity.record(db, uid, "create", doc.id)
    else:
        doc = native.create(model)
    return project_view(doc)


def add_interview(out, doc, extraction, variant=None):
    """Read the saved interview for the owner and for earlier steps of an admin preview."""
    stage = out["phase"]
    baseline=extraction
    extraction, saved_answers, form = mapping.project_form(doc,variant)
    if form.get("building"):
        cache=model_extract.load(records.directory(doc.id),baseline)
        metrics=building.compare(baseline,cache,form["variant"])
        metrics["labels"]={k:contract.INDEX[k]["label"] for group in ("resolved","automatic","deferred","added","focused")
                           for k in metrics[group]}
        form["comparison"]=metrics
    out["map"] = extraction.get("map", {})
    if out["map"].get("address"):
        current_query = review.find_address(doc, extraction.get("raw_facts", extraction["facts"]), saved_answers)
        if current_query.text != out["map"].get("query"):
            out["map"] = dict(message="Adresa se změnila. Ověřte novou adresu a okolí domu.", status="changed")
    for q in form["known"]:
        if q["original"] is None and not q.get("takeoff") and not q.get("automatic"):
            variants.add_choices(q, extraction)
    for q in form["questions"]:
        if q.get("takeoff") and not q["takeoff"]["conflict"]:
            q["observations"]=[]
            continue
        variants.add_choices(q, extraction)
        q["gap"] = extraction.get("gaps", {}).get(q["key"]) if q["kind"]=="text" else None
        q["basis"] = None if q.get("guidance") else extraction.get("supplements", {}).get(q["key"])
        if q["key"] == addressing.KEY:
            # Never prepend prose about a failed search to the actual address.
            q["gap"] = q["basis"] = None
            q["observations"] = extraction.get("raw_facts", extraction["facts"]).get(addressing.KEY, [])
    out["remaining"] = form["remaining"]
    out["working_available"] = (
        stage == "prepare_failed" and not form["remaining"] and not form["estimate_keys"] and comparison.supported(form["resolved"])
    )
    out["form"] = {k: form[k] for k in ("known", "questions", "version", "estimate_keys",
                   "variant","model_available","building","comparison") if k in form}


@app.get("/studio/projects/{pid}")
def state(pid: str, request: Request = None):
    doc = store.get(pid)
    job = latest(pid)
    stage = phase(job)
    extraction = records.read(records.directory(pid) / "extraction.json", {})
    counts = dict(pages=len(extraction.get("pages", [])), fields=len(extraction.get("facts", {})))
    out = dict(
        doc=project_view(doc),
        phase=stage,
        sample=is_sample(pid),
        counts=counts,
        job={
            k: job.get(k)
            for k in (
                "id",
                "progress",
                "status",
                "error",
                "issues",
                "created",
                "started",
                "finished",
                "analysis",
                "model_step",
            )
        }
        if job
        else None,
    )
    if request is not None and getattr(request.state, "hosted", False):
        out["ai_quota"] = ai_quota.status(request.state.account["id"], pid)
    if job and job.get("runner") == "codex" and job["status"] in ACTIVE:
        from . import codex_mcp

        if codex_mcp.plugin_id():
            out["job"]["codex_url"] = codex_mcp.launch_url(job["id"])
    if stage not in ("upload", "analyzing", "analysis_failed"):
        # Existing finished projects have the page ledger even if the job predates live tracking.
        owners = {a["id"]: a.get("sketch_original_id") or a["id"] for a in doc.evidence}
        out["analyzed_pages"] = {}
        for page in extraction.get("pages", []):
            owner = owners.get(page["asset_id"])
            if owner:
                out["analyzed_pages"][owner] = out["analyzed_pages"].get(owner, 0) + 1
    if stage in ("questions", "prepare_failed"):
        add_interview(out, doc, extraction)
        out["form"]["token"] = form_token(doc)
        undo = records.read(interviews.files(records.directory(pid))[1], {})
        out["form"]["can_undo"] = undo.get("after") == out["form"]["token"]
    if stage in ("ready", "working_ready", "calculate_failed", "working_calculate_failed", "result"):
        submission = records.read(records.directory(pid) / "submission.json", {})
        out["estimates"] = submission.get("estimates", {})
    if stage == "result":
        out["output"] = results(doc, job)
    if stage in ("ready", "working_ready", "calculate_failed", "working_calculate_failed", "result"):
        out["manual_saved"] = any(records.directory(pid).glob("manual-*.json"))
    return out


class ManualDraft(Revision):
    token: str
    own: bool = False
    values: dict[str, str | float | int | None]
    elements: list[dict[str, str | float | int | None | list[dict[str, str | float | int | None]]]] = Field(default_factory=list, max_length=65)
    bridges: list[dict[str, str | float | int | None]] = Field(default_factory=list, max_length=300)
    lights: list[dict[str, str | float | int | None]] = Field(default_factory=list, max_length=50)
    tree: dict | None = None


@app.get("/studio/manual-schema")
def manual_schema():
    return Response(to_json(expert.schema()), media_type="application/json")


def manual_context(doc, own, detailed=False, from_extraction=False):
    job = latest(doc.id)
    if job and job["status"] in ACTIVE:
        raise HTTPException(409, "Nejdřív dokončete probíhající zpracování.")
    base = manual.context(doc, job, own=own, from_extraction=from_extraction)
    return expert.context(doc, base) if detailed else base


def manual_result_job(job):
    return dict(job, kind=CALC if job["native"] else FACADE_CALC)


def manual_view(doc, ctx):
    saved = ctx["saved"]
    job = manual.saved_job(doc, ctx)
    output = results(doc, manual_result_job(job)) if job and job["status"] == "complete" else None
    draft = saved.get("draft", ctx["initial"])
    if saved and ctx["native"]:
        allowed={f["key"] for group in ctx["groups"] for f in group["fields"]}
        draft=dict(draft, values={**ctx["initial"]["values"],**{k:v for k,v in draft["values"].items() if k in allowed}})
    if saved and not ctx["native"]:
        # Older drafts predate the optional per-component controls.
        draft = dict(dict(bridges=[],lights=[]), **draft)
        draft["values"] = {**{k:manual.DEFAULTS[k] for k in (*manual.tzb.DEFAULTS,*parts.ZONE,"bridge_mode","dhw_carrier","dhw_auxiliary_w","pipe_loss_operation")}, **draft["values"]}
        if ctx["extraction"] is not None:
            allowed = {f["key"] for group in ctx["groups"] for f in group["fields"]}
            draft["values"] = {**ctx["initial"]["values"],
                               **{k: v for k, v in draft["values"].items() if k in allowed}}
    extraction = ctx["extraction"]
    source_pages = [
        {k: p[k] for k in ("asset_id", "filename", "page", "notes")}
        for p in (extraction or {}).get("pages", [])
        if p.get("notes", "").strip()
    ]
    return dict(revision=doc.revision, groups=ctx["groups"], draft=draft, light_fields=parts.LIGHT_FIELDS,
                descriptions={} if ctx["native"] else manual.DESCRIPTIONS,
                detailed=ctx.get("detailed", False), from_native=ctx.get("from_native", False),
                zone_template=ctx.get("zone_template"),
                initial=ctx["initial"], token=ctx["token"], native=ctx["native"], saved=bool(saved),
                own=ctx["source"] == "own", has_ai=ctx["has_ai"], has_own=ctx["has_own"],
                from_extraction=ctx["source"] == "extraction", sources=source_pages,
                source_facts=manual_evidence.source_facts(extraction) if extraction else [],
                floor_totals=manual_evidence.floor_totals(extraction["pages"]) if extraction else [],
                has_extraction_draft=any(records.directory(doc.id).glob("manual-*extraction.json")),
                requires_detailed=ctx["requires_detailed"],
                imported=ctx["imported"], output=output,
                job={k: job.get(k) for k in ("id", "status", "progress", "error")} if job else None)


@app.get("/studio/projects/{pid}/manual")
def read_manual(pid: str, own: bool = False, detailed: bool = False, from_extraction: bool = False):
    doc = store.get(pid)
    return manual_view(doc, manual_context(doc, own, detailed, from_extraction))


@app.get("/studio/projects/{pid}/manual/prepared")
def read_prepared(pid: str):
    doc = store.get(pid)
    data = manual.inspect_prepared(doc, manual_context(doc, False))
    return Response(to_json(data), media_type="application/json", headers={"Cache-Control":"no-store"})


@app.post("/studio/projects/{pid}/manual")
def save_manual(pid: str, body: ManualDraft, calculate: bool = False, preview: bool = False,
                detailed: bool = False, from_extraction: bool = False, request: Request = None):
    doc = current(pid, body.revision)
    ctx = manual_context(doc, body.own, detailed, from_extraction)
    if ctx["token"] != body.token:
        raise HTTPException(409, "Zadání bylo mezitím změněno. Obnovte projekt před další úpravou.")
    draft = dict(values=body.values)
    keys = {f["key"] for group in ctx["groups"] for f in group["fields"]}
    if set(body.values) - keys or ctx["native"] != (body.tree is not None):
        raise ValueError("Pole neodpovídají aktuálnímu zadání.")
    if ctx["native"]:
        draft["tree"] = body.tree
    else:
        draft.update(elements=body.elements, bridges=body.bridges, lights=body.lights)
    if calculate or preview:
        if ctx["requires_detailed"] and not detailed:
            raise ValueError("Doložený rozsah vyžaduje podrobné ruční zadání.")
        try:
            inputs = (expert.prepare(doc, draft, inspect=preview) if detailed else
                      manual.compile_native(doc, ctx, draft, inspect=preview) if ctx["native"] else
                      manual.compile_facades(doc, ctx["groups"], draft, ctx["initial"]))
            if preview:
                details = inputs if ctx["native"] else manual.inspect_facades(*inputs)
                return Response(to_json(details), media_type="application/json", headers={"Cache-Control":"no-store"})
        except (KeyError, TypeError, IndexError, AttributeError) as exc:
            raise ValueError("Neúplná struktura vstupů. Zkontrolujte položku " + str(exc)[:200]) from exc
    previous = ctx["saved"]
    saved = dict(draft=draft, revision=doc.revision, version=previous.get("version", 0) + 1)
    if previous.get("draft") == draft and previous.get("revision") == doc.revision:
        saved["job"] = previous.get("job")
    if calculate:
        job = store.new_job(pid, manual.KIND, doc.revision)
        job.update(input_hash=penb.digest(draft), native=ctx["native"])
        store.put_job(job)
        saved["job"] = job["id"]
    records.write(ctx["path"], saved)
    records.write(records.directory(pid) / "specialist-index.json",
                  dict(saved_at=store.now(), detailed=detailed, own=ctx["source"] == "own",
                       from_extraction=ctx["source"] == "extraction", job=saved.get("job")))
    if calculate:
        threading.Thread(target=manual.run, args=(job, doc, inputs), daemon=True).start()
    if request is not None:
        request.state.activity = "manual_calculate" if calculate else "manual_save"
    return read_manual(pid, body.own, detailed, from_extraction)


@app.post("/studio/projects/{pid}/intake/link")
def intake_link(pid: str):
    return intake.issue(pid)


@app.post("/studio/projects/{pid}/intake/revoke")
def intake_revoke(pid: str):
    return intake.issue(pid, revoke=True)


@app.get("/studio/projects/{pid}/intake")
def owner_intake(pid: str):
    return intake.open_form(pid)


class DraftFile(BaseModel):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


@app.post("/studio/projects/{pid}/intake/file")
def owner_intake_file(pid: str, body: DraftFile):
    return intake.attachment(pid, body.id)


@app.post("/intake/file")
def customer_intake_file(request: Request, body: DraftFile):
    return intake.attachment(intake.recipient(request), body.id)


@app.post("/studio/projects/{pid}/intake")
async def owner_submit(pid: str, request: Request):
    result = await intake.receive(request, pid)
    request.state.activity = "intake_submit" if result.get("submitted") else "intake_save"
    return result


@app.post("/intake/open")
async def customer_open(request: Request):
    return intake.open_form(intake.recipient(request))


@app.post("/intake/submit")
async def customer_submit(request: Request):
    pid = intake.recipient(request)
    async with app.state.locks.setdefault(pid, asyncio.Lock()):
        if intake.recipient(request) != pid:
            raise HTTPException(404, "Neplatný odkaz.")
        return await intake.receive(request, pid)


def require_editable_files(pid):
    require_phase(pid, "upload", "analysis_failed")
    with store.connect() as db:
        state = project_lifecycle.metadata(db, pid, None)
    if state["completed"] or state["in_progress"] or state["archived_at"]:
        raise HTTPException(409, "Podklady tohoto projektu jsou už jen ke čtení.")


@app.post("/studio/projects/{pid}/files/change")
def change_file(pid: str, request: Request, revision: int = Form(...), asset: str = Form(...),
                action: str = Form(...), file: UploadFile | None = File(None)):
    require_editable_files(pid)
    doc = current(pid, revision)
    if action not in ("replace", "remove") or (file is not None) != (action == "replace"):
        raise HTTPException(422, "Pro nahrazení vyberte právě jeden soubor.")
    original = next((a for a in doc.evidence if a["id"] == asset), None)
    if not original or not evidence.can_change(original):
        raise HTTPException(409, "Tento podklad nelze upravit. Můžete přidat nový soubor.")
    items = [(file.filename or "", file.file, original.get("studio_role") or "document")] if file else []
    request.state.activity = "replace_file" if file else "remove_file"
    return project_view(evidence.ingest(pid, items, replace_id=asset))


@app.post("/studio/projects/{pid}/files")
def upload(
    pid: str, files: list[UploadFile] = File(...), role: str = Form("document"), revision: int = Form(...)
):
    require_editable_files(pid)
    current(pid, revision)
    doc = evidence.ingest(pid, [(f.filename or "", f.file, role) for f in files])
    return project_view(doc)


@app.post("/studio/projects/{pid}/note")
def note(pid: str, body: Note):
    require_phase(pid, "upload", "analysis_failed")
    current(pid, body.revision)
    if not body.text.strip():
        raise ValueError("Popis budovy je prázdný.")
    return project_view(
        evidence.ingest(pid, [("Popis budovy.txt", io.BytesIO(body.text.strip().encode()), "description")])
    )


@app.post("/studio/projects/{pid}/sample")
def sample(pid: str, body: Revision):
    require_phase(pid, "upload")
    result = evidence.import_sample(current(pid, body.revision))
    with store.connect() as db:
        db.execute("INSERT OR IGNORE INTO studio_samples VALUES (?)", (pid,))
    return project_view(result)


@app.post("/studio/projects/{pid}/analyze", status_code=202)
def analyze(pid: str, body: Analyze, request: Request = None):
    require_phase(pid, "upload", "analysis_failed")
    doc = current(pid, body.revision)
    if not any(a["kind"] != "sketchup" for a in doc.evidence):
        raise ValueError("Nahrajte čitelný podklad nebo uložte popis budovy.")
    return start_agent(doc, ANALYSIS, request, variant=interviews.check(getattr(body,"variant","v1")))


@app.post("/studio/projects/{pid}/verify-address")
def verify_address(pid: str, body: Submit, request: Request):
    require_phase(pid, "questions", "prepare_failed")
    doc = current(pid, body.revision)
    if body.token != form_token(doc):
        raise HTTPException(409, "Dotazník se změnil. Obnovte projekt.")
    if getattr(request.state, "hosted", False):
        from . import accounts
        accounts.limit(request, "verify-address", 12, 300)
    _, answers, _ = mapping.project_form(doc)
    folder = records.directory(pid)
    if interviews.current(folder)!="v1":
        raise ValueError("Ověření společné mapy je dostupné ve V1.")
    ex = records.read(folder / "extraction.json")
    undo = records.read(folder / "answers-undo.json", {})
    review.recheck_address(doc, ex, answers)
    records.write(folder / "extraction.json", ex)
    if undo.get("after") == body.token:
        records.write(folder / "answers-undo.json", dict(undo, after=form_token(doc)))
    return state(pid, request)


@app.post("/studio/projects/{pid}/review", status_code=202)
def review_sources(pid: str, body: Submit, request: Request = None):
    require_phase(pid, "questions", "prepare_failed")
    doc = current(pid, body.revision)
    if body.token != form_token(doc):
        raise HTTPException(409, "Dotazník se změnil. Obnovte projekt.")
    if interviews.current(records.directory(pid))!="v1":
        raise ValueError("Nové čtení společných podkladů spusťte ve V1.")
    return start_agent(doc, ANALYSIS, request, review_only=True)


def start_agent(doc, kind, request=None, review_only=False, variant="v1"):
    codex = False
    owner = False
    hosted = request is not None and getattr(request.state, "hosted", False)
    if hosted:
        ai_quota.check_processing(request.state.account["id"], doc.id)
        from . import codex_mcp

        owner = owner_codex.enabled(request.state.account)
        codex = not owner and codex_mcp.enabled_for(request.state.account)
    desktop = owner or (not codex and os.environ.get("PENB_DESKTOP") == "1")
    if owner:
        owner_codex.attach(doc.id, request)
    elif desktop:
        from . import bridge
        if not bridge.online(doc.id):
            raise HTTPException(409, "Nejprve připojte Codex na svém počítači.")
    elif hosted and not codex:
        raise HTTPException(503, "Připojení ke Codexu není nastavené.")
    elif not codex and not agent.binary():
        raise ValueError("Codex CLI není k dispozici. Zkontrolujte jeho instalaci.")
    job = store.new_job(doc.id, kind, doc.revision)
    if review_only:
        job["review_only"] = True
    if kind==ANALYSIS:
        job["variant"]=variant
    job["desktop"] = desktop
    if codex:
        job["model"] = "codex-plugin"
        job["runner"] = "codex"
    else:
        job["model"] = penb_codex.MODEL if desktop else os.getenv("PENB_CODEX_MODEL") or penb_codex.MODEL
        job["reasoning_effort"] = penb_codex.REASONING_EFFORT
    store.put_job(job)
    threading.Thread(target=agent.worker, args=(job,), daemon=True).start()
    result = {"id": job["id"]}
    if codex:
        result["codex_url"] = codex_mcp.launch_url(job["id"])
    return result


@app.post("/studio/projects/{pid}/prepare", status_code=202)
def prepare(pid: str, body: Submit, request: Request = None):
    return prepare_input(pid, body, PREPARE, request)


@app.post("/studio/projects/{pid}/facade-prepare", status_code=202)
def prepare_previous(pid: str, body: Revision, request: Request = None):
    previous = require_phase(pid, "result", "working_ready", "working_calculate_failed")
    doc = current(pid, body.revision)
    snap = records.read(records.directory(pid) / "submission.json")
    if previous["kind"] not in (WORK_CALC, WORK_MAP) or not snap or not facades.supported(snap["resolved"]):
        raise ValueError("Tento projekt nemá uzavřený souhrnný výkaz k přepočtu.")
    return start_agent(doc, PREPARE, request)


@app.post("/studio/projects/{pid}/working-prepare", status_code=202)
def prepare_working(pid: str, body: Submit, request: Request = None):
    require_phase(pid, "prepare_failed")
    return prepare_input(pid, body, WORK_MAP, request)


def prepare_input(pid, body, kind, request=None):
    require_phase(pid, "questions", "prepare_failed")
    doc = current(pid, body.revision)
    if body.token != form_token(doc):
        raise HTTPException(409, "Odpovědi se mezitím změnily. Obnovte dotazník.")
    ex, answers, form = mapping.project_form(doc)
    if form.get("building",{}).get("conflicts"):
        raise ValueError("V soupisu zvolte jednu variantu téhož prvku nebo opravte nesoulad plochy s rozměry.")
    if form["remaining"]:
        raise ValueError(f"K odevzdání zbývá vyplnit {form['remaining']} odpovědí.")
    if kind == WORK_MAP and (form["estimate_keys"] or not comparison.supported(form["resolved"])):
        raise ValueError("Tento způsob srovnání vyžaduje obytný dům vytápěný ze SZTE.")
    active = set(form["resolved"])
    operands = {k:v for k,v in ex.items() if k != "raw_facts"}
    operands["map"] = {k:v for k,v in ex.get("map",{}).items() if k != "map_png"}
    snapshot = dict(
        **operands, resolved=form["resolved"], answers={k: v for k, v in answers.items() if k in active}
    )
    if contract.EXEMPT not in snapshot["answers"]:
        snapshot["system_defaults"] = {contract.EXEMPT: form["resolved"][contract.EXEMPT]}
    chosen = variants.selected_sources(ex, snapshot["answers"])
    if form.get("building"):
        snapshot["interview_variant"]=form["variant"]
        for key,row in form["building"]["automatic"].items():
            if row.get("refs"):
                chosen[key]=row["refs"]
        if form["building"]["plan"].get("pins"):
            chosen[plan_rooms.USE]=form["building"]["plan"]["refs"]
        for key in form["building"]["focus"]:
            if key in snapshot["answers"]:
                chosen[key]=building.source_refs(ex["facts"].get(key,[]))
    if chosen:
        snapshot["answer_sources"] = chosen
    if form["estimate_keys"]:
        snapshot["estimate_keys"] = form["estimate_keys"]
    records.write(records.directory(pid) / "submission.json", snapshot)
    return start_agent(doc, kind, request)


@app.post("/studio/projects/{pid}/calculate", status_code=202)
def calculate(pid: str, body: Calculate):
    previous = require_phase(
        pid, "ready", "calculate_failed", "working_ready", "working_calculate_failed", "result"
    )
    doc = current(pid, body.revision)
    reviewed = body.drawings.checked(doc.evidence) if body.drawings else previous.get("reviewed_drawings")
    if reviewed and previous["kind"] in (WORK_MAP, WORK_CALC):
        raise ValueError("Ověřený soupis místností vyžaduje souhrnný výpočet PENB.")
    if phase(previous) == "result":
        if previous["kind"] != FACADE_CALC:
            raise HTTPException(409, "Výpočet už byl dokončen.")
        if reviewed == previous.get("reviewed_drawings") and not results(doc, previous)["update_available"]:
            return {"id": previous["id"]}
    if previous["kind"] in (WORK_MAP, WORK_CALC):
        doc = current(pid, body.revision)
        prepared = next(
            j
            for j in store.jobs(pid, omit_penb_results=True)
            if j["kind"] == WORK_MAP and j["status"] == "complete"
        )
        if prepared["revision"] != doc.revision:
            raise ValueError("Revize pracovního zadání se změnila.")
        job = store.new_job(pid, WORK_CALC, doc.revision)
        job["inputs_sha256"] = prepared["result"]["inputs_sha256"]
        store.put_job(job)
        threading.Thread(target=agent.worker, args=(job,), daemon=True).start()
        return {"id": job["id"]}
    doc = current(pid, body.revision)
    prepared = next(
        j["result"]
        for j in store.jobs(pid, omit_penb_results=True)
        if j["kind"] == PREPARE and j["status"] == "complete"
    )
    if doc.revision != prepared["revision"]:
        raise ValueError("Podklady se změnily po přípravě. Výpočet vyžaduje novou kontrolu revize.")
    if prepared.get("method") == facades.METHOD:
        job = store.new_job(pid, FACADE_CALC, doc.revision)
        job["generation_day"] = guidance.today()
        job["inputs_sha256"] = prepared["inputs_sha256"]
        if reviewed:
            job["reviewed_drawings"] = reviewed
        store.put_job(job)
        threading.Thread(target=agent.worker, args=(job,), daemon=True).start()
        return {"id": job["id"]}
    if reviewed:
        raise ValueError("Ověřený soupis místností vyžaduje souhrnný výpočet PENB.")
    sealed = records.read(records.directory(pid) / "sealed.json")
    if (
        not sealed
        or penb.digest(sealed) != prepared["snapshot_sha256"]
        or sealed["source_sha"] != records.source_hash(doc)
    ):
        raise ValueError("Nelze ověřit uzavřený soupis vstupů a odpovědí.")
    source_data.require_ready(doc)
    params = penb_pipeline.Request.model_validate(dict(prepared["params"], revision=doc.revision))
    preview = penb_pipeline.preview(doc, params)
    if (
        not preview["ready_to_calculate"]
        or preview["document_questions"]
        or preview["preview_sha256"] != prepared["preview_sha256"]
    ):
        raise ValueError("Výpočtové jádro nepřijalo aktuální zadání. Zkontrolujte revizi a vstupy.")
    if guidance.DATE in sealed.get("building",{}).get("automatic",{}):
        day=guidance.today()
        if sealed["resolved"][guidance.DATE]!=day:
            data=params.model_dump()
            data["legal_scope"]["assessment_date"]=day
            params=penb_pipeline.Request.model_validate(data)
            preview=penb_pipeline.preview(doc, params)
            if not preview["ready_to_calculate"] or preview["document_questions"]:
                raise ValueError("K dnešnímu dni je nutné znovu připravit výpočet.")
    run = penb_pipeline.RunRequest(**params.model_dump(), preview_sha256=preview["preview_sha256"])
    return {"id": native.enqueue_penb_pipeline(doc, run, preview)["id"]}


@app.post("/studio/projects/{pid}/stop")
def stop(pid: str):
    job = require_phase(pid, "analyzing", "preparing")
    with store.connect() as db:
        db.execute(
            "UPDATE jobs SET document=json_set(document,'$.cancel_requested',json('true')) "
            "WHERE id=? AND json_extract(document,'$.status') IN ('queued','running')",
            (job["id"],),
        )
    agent.stop(job["id"])
    return {"stopping": True}


@app.get("/studio/projects/{pid}/download/{name}")
def download(pid: str, name: str):
    job = require_phase(pid, "result")
    return download_result(pid, name, job)


@app.get("/studio/projects/{pid}/manual/download/{name}")
def download_manual(pid: str, name: str, own: bool = False, run: str = "", detailed: bool = False,
                    from_extraction: bool = False):
    doc = store.get(pid)
    job = manual.saved_job(doc, manual_context(doc, own, detailed, from_extraction))
    if not job or job["status"] != "complete" or run != job["id"]:
        raise HTTPException(409, "Výsledek nepatří k aktuálnímu ručnímu zadání.")
    return download_result(pid, name, manual_result_job(job))


def download_result(pid, name, job):
    output = results(store.get(pid), job)
    if name == "reference.pdf" and output["reference_available"]:
        return FileResponse(
            evidence.REFERENCE, media_type="application/pdf", filename=evidence.REFERENCE.name
        )
    if name not in output["files"]:
        raise HTTPException(404, "Soubor není součástí tohoto výpočtu.")
    path = DATA / "penb-pipeline" / pid / job["id"] / name
    if job["kind"] == WORK_CALC:
        path = records.directory(pid) / "working" / job["id"] / name
    if job["kind"] == FACADE_CALC:
        path = records.directory(pid) / "facades" / job["id"] / name
    filename = (
        "PENB-nepodepsany.pdf"
        if output["complete"] or output.get("classified_draft")
        else "PENB-pracovni.pdf"
    )
    return FileResponse(path, filename=filename if name == "penb.pdf" else name)


def form_token(doc, answers=None):
    return interviews.token(doc,answers)


class Answer(Revision):
    key: str
    value: str | float | int
    token: str


class Answers(Revision):
    rooms: list[plan_rooms.Pin] | None = Field(default=None, max_length=250)
    values: dict[str, str | float | int]
    estimates: dict[str, bool] = Field(default_factory=dict)
    variant: str | None = None
    elements: dict[str,dict[str,str|int|float|bool|None]] = Field(default_factory=dict)
    confirmed: dict[str, bool] = Field(default_factory=dict)
    token: str


def save_answers(pid, revision, token, values, estimates=None, *,elements=None,confirmed=None,rooms=None):
    require_phase(pid, "questions", "prepare_failed")
    doc = current(pid, revision)
    if form_token(doc) != token:
        raise HTTPException(409, "Odpovědi se mezitím změnily. Obnovte dotazník.")
    _, _, form = mapping.project_form(doc)
    folder=records.directory(pid)
    answer_file,undo_file=interviews.files(folder)
    answers=records.read(answer_file,{})
    previous = answers.copy()
    if rooms is not None:
        if not form.get("building") or values or estimates or elements or confirmed:
            raise ValueError("Výběr místností uložte samostatně v modelu V2.")
        if rooms:
            answers[plan_rooms.KEY]=[p.model_dump() for p in rooms]
            answers.pop(plan_rooms.USE,None)
            estimates={plan_rooms.USE:False} if plan_rooms.USE in form["estimate_keys"] else {}
        else:
            answers.pop(plan_rooms.KEY,None)
    elif plan_rooms.USE in values or (estimates or {}).get(plan_rooms.USE):
        answers.pop(plan_rooms.KEY,None)
    if form.get("building") and (guidance.DATE in values or guidance.DATE in (estimates or {})):
        raise ValueError("Datum posouzení se doplní při vypracování průkazu.")
    if form.get("building") and any((estimates or {}).get(k) for k in (guidance.EXEMPT,guidance.BRIDGE,guidance.MEASURES,guidance.OPTIONS)):
        raise ValueError("Tento údaj zpracuje systém přímo podle podkladů. Při rozporu vyberte platný údaj.")
    if elements or confirmed:
        interviews.edit(form,answers,elements or {},confirmed or {})
    if form.get("building") and ("purpose.state" in values or "purpose.state" in (estimates or {})):
        raise ValueError("Stav budovy se ve V2 mění přepínačem u modelu.")
    active = {q["key"] for q in form["questions"] + form["known"]}
    estimates = estimates or {}
    pending = {q["key"] for q in form["questions"]}
    pending.update(q["key"] for q in form["known"] if q["original"] is None)
    if not estimates.keys() <= pending or estimates.keys() & values.keys():
        raise ValueError("Odhad lze vybrat jen u aktivní otázky bez jednoznačně doložené hodnoty.")
    if not values.keys() <= active:
        raise ValueError("Pole není součástí aktuální větve dotazníku.")
    # Evaluate gates in catalogue order. Disabled child answers cannot enter the submitted snapshot.
    for field in contract.FIELDS:
        key = field["key"]
        if key not in values:
            continue
        if values[key] == "":
            answers.pop(key, None)
        else:
            answers[key] = contract.normalize(field, values[key])
    requested = set(answers.get(contract.ESTIMATES, ())) - values.keys()
    for key, enabled in estimates.items():
        if enabled:
            answers.pop(key, None)
            requested.add(key)
        else:
            requested.discard(key)
    if requested:
        answers[contract.ESTIMATES] = sorted(requested)
    else:
        answers.pop(contract.ESTIMATES, None)
    if answers != previous:
        if form.get("building"):
            original=records.read(folder/"extraction.json")
            building.apply(original,model_extract.load(folder,original),form["variant"],answers)
        after = form_token(doc, answers)
        records.write(undo_file, {"after": after, "previous": previous})
        records.write(answer_file, answers)
    return state(pid)


@app.post("/studio/projects/{pid}/undo-answer")
def undo_answer(pid: str, body: Submit):
    require_phase(pid, "questions", "prepare_failed")
    doc = current(pid, body.revision)
    folder = records.directory(pid)
    answer_file,undo_file=interviews.files(folder)
    undo = records.read(undo_file, {})
    if not body.token or form_token(doc) != body.token or undo.get("after") != body.token:
        raise HTTPException(409, "Tuto změnu už nelze vrátit. Obnovte dotazník.")
    records.write(answer_file, undo["previous"])
    undo_file.unlink(missing_ok=True)
    return state(pid)


@app.post("/studio/projects/{pid}/answer")
def answer(pid: str, body: Answer):
    return save_answers(pid, body.revision, body.token, {body.key: body.value})


@app.post("/studio/projects/{pid}/answers")
def answers(pid: str, body: Answers, request: Request = None):
    if body.variant is not None:
        require_phase(pid,"questions","prepare_failed")
        doc=current(pid,body.revision)
        if body.token!=form_token(doc):
            raise HTTPException(409,"Mezitím se změnil dotazník. Obnovte projekt.")
        if body.values or body.estimates or body.elements or body.confirmed or body.rooms is not None:
            raise ValueError("Změnu verze proveďte samostatně.")
        variant=interviews.check(body.variant)
        folder=records.directory(pid)
        ex=records.read(folder/"extraction.json")
        if not ex or ex["source_sha"]!=records.source_hash(doc):
            raise ValueError("Podklady se změnily.")
        if variant!="v1" and not model_extract.load(folder,ex):
            return start_agent(doc,ANALYSIS,request,review_only=True,variant=variant)
        if variant!="v1":
            interviews.read(folder,ex,variant)
        interviews.select(folder,variant,ex)
        return state(pid,request)
    return save_answers(pid, body.revision, body.token, body.values, body.estimates,
                        elements=body.elements,confirmed=body.confirmed,rooms=body.rooms)


@app.get("/api/projects/{pid}/assets/{asset_id}")
def original(pid: str, asset_id: str):
    record, path = native.evidence_path(pid, asset_id)
    inline = path.suffix.lower() in {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".txt", ".md"}
    return FileResponse(
        path,
        filename=record["filename"],
        content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.get("/api/projects/{pid}/assets/{asset_id}/page")
def source_page(pid: str, asset_id: str, page: int = 1, *, thumbnail: bool = False):
    """Render a cited page only after the owner or read-only admin route has scoped the project."""
    try:
        asset, path = native.evidence_path(pid, asset_id)
        if page < 1 or page > (asset.get("pages") or 1):
            raise KeyError
        if asset.get("preview"):
            with preview_slots:
                return native.preview_evidence(pid, asset_id, page=page, max_dimension=512 if thumbnail else 1800, region=None)
        if path.suffix.lower() in (".txt", ".md", ".docx"):
            # Never serve an original upload as active content in an administrator's session.
            with preview_slots:
                return dict(text=native.evidence_tools.describe(path)["text"])
    except (KeyError, OSError, ValueError, RuntimeError):
        pass
    raise HTTPException(404, "Náhled této strany není dostupný.")

@app.get("/api/projects/{pid}/assets/{asset_id}/thumbnail")
def thumbnail(pid: str, asset_id: str):
    # Decoding several full-resolution scans simultaneously can exhaust memory.
    with preview_slots:
        return native.preview_evidence(pid, asset_id, page=1, max_dimension=512, region=None)


# Deliberately separate from projects. The sample never gets an owner, a job
# or an evidence directory. Only the four offline-built public artifacts exist.
DEMO_FILES = {name: ROOT / "studio" / "demo_data" / name
              for name in ("project.json", "vstupy.json", "vypocet.json", "penb.pdf")}


@app.get("/studio/demo/practice.json")
def demo_practice(detailed: bool = False):
    # Only use the anonymous, downloadable inputs. Never open a user's project.
    path = DEMO_FILES["vstupy.json"]
    if not path.is_file() or path.is_symlink():
        raise HTTPException(404, "Vstupy ukázky nejsou dostupné.")
    params = json.loads(path.read_bytes())
    resolved = params["resolved"]
    # The redaction notice in the published file is not a cadastral number.
    resolved.pop("identity.parcel", None)
    groups, initial = manual.new_form(resolved, params)
    if detailed:
        detail, zone = expert.initial_inputs(dict(
            saved={}, initial=initial, native=False, extraction_resolved=resolved,
        ))
        return Response(to_json(dict(initial=detail, zone_template=zone, schema=expert.schema())),
                        media_type="application/json")
    supplied = set(resolved) | set(params["schedule"]) | set(params["options"]) | {"perimeter_m", "clear_height_m"}
    for group in groups:
        for field in group["fields"]:
            field["from_source"] = field["key"] in supplied and not field["assumed"]
    question = contract.INDEX["heating.equipment"]
    draft = dict(version=0, saved_at=None, answers={}, files=[])
    return dict(intake=intake.form_data(draft, 0), question=question, presets=catalogue(),
                manual=dict(groups=groups, initial=initial, light_fields=parts.LIGHT_FIELDS,
                            descriptions=manual.DESCRIPTIONS))


@app.get("/studio/demo/{name}")
def demo_file(name: str):
    file = DEMO_FILES.get(name)
    if not file or not file.is_file() or file.is_symlink():
        raise HTTPException(404, "Ukázka není dostupná.")
    return FileResponse(file, filename=None if name == "project.json" else "ukazka-" + name,
                        media_type="application/pdf" if name.endswith(".pdf") else "application/json")


@app.get("/engine-ui/vue.js")
def vue():
    return FileResponse(WEB / "vendor/vue.js", media_type="text/javascript")


app.mount("/", StaticFiles(directory=UI, html=True), name="studio")
