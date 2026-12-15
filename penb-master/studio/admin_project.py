"""Hosted administrator's read-only project view. Never return editing or sharing credentials."""
from pathlib import Path

from fastapi import HTTPException

from . import admin_activity, intake, mapping, records, server
from .engine import native, store


def _project(uid, pid):
    # Recheck the account and project together, even for an already open file or result.
    rows = admin_activity.projects(uid, pid)
    if not rows:
        raise HTTPException(404, "Projekt už není dostupný.")
    return rows[0]


def _jobs(pid):
    kinds = (*server.JOB_KINDS, server.manual.KIND)
    return [j for j in store.jobs(pid, omit_penb_results=True) if j["kind"] in kinds]


def _job(job):
    public = {key: job.get(key) for key in ("kind", "status", "created", "started", "finished")}
    analysis = job.get("analysis") or {}
    if analysis.get("total"):
        public.update(done=analysis.get("done", 0), total=analysis["total"])
    if job["status"] == "failed":
        # Engine exceptions can include filesystem paths, server responses or whole inputs.
        error = job.get("error")
        if error == "Kapacita pilotu pro tento měsíc je vyčerpaná.":
            public["reason"] = "monthly_limit"
        elif error == "Vypršel čas na zpracování podkladů.":
            public["reason"] = "timeout"
        else:
            public["reason"] = "failed"
    return public


def _row(field, value):
    choices = field.get("choices") or {}
    if isinstance(choices, dict):
        if isinstance(value, list):
            value = [choices.get(str(item), item) for item in value]
        else:
            value = choices.get(str(value), value)
    return dict(label=field["label"], value=value, unit=field.get("unit"))


def _inputs(doc):
    groups, warnings = [], []
    folder = records.directory(doc.id)
    with store.connect() as db:
        draft = intake.current_draft(db, doc.id)
    if draft["version"]:
        rows = []
        for key, answer in draft["answers"].items():
            parts = [g["label"] + " · " + answer["picks"][g["key"]]
                     for g in intake.PICKERS.get(key, []) if g["key"] in answer.get("picks", {})]
            if answer.get("text"):
                parts.append(answer["text"])
            if parts or answer.get("unknown"):
                rows.append(dict(label=intake.FIELDS[key],
                                 value="Nevím" if answer.get("unknown") else "\n".join(parts)))
        if draft["files"]:
            rows.append(dict(label="Přílohy konceptu", value=[f["name"] for f in draft["files"]]))
        groups.append(dict(title="Rozpracovaný vstupní dotazník", rows=rows))
    if (folder / "extraction.json").is_file():
        try:
            _, answers, form = mapping.project_form(doc)
            for title, entered in (("Odpovědi zpracovatele", True), ("Údaje z podkladů", False)):
                rows = [_row(f, f["value"]) for f in form["known"] if (f["key"] in answers) == entered]
                if rows:
                    groups.append(dict(title=title, rows=rows))
            if form["questions"]:
                groups.append(dict(title="Zbývá doplnit", rows=[
                    dict(label=f["label"], value=None) for f in form["questions"]]))
        except (OSError, KeyError, TypeError, ValueError):
            warnings.append("Uložený rozbor nelze ověřit vůči současným podkladům.")
    index = records.read(folder / "specialist-index.json")
    if index:
        try:
            ctx = server.manual_context(doc, index.get("own", False), index.get("detailed", False),
                                        index.get("from_extraction", False))
            saved = ctx["saved"]
            if saved.get("revision") != doc.revision:
                raise ValueError
            values = saved["draft"]["values"]
            for group in ctx["groups"]:
                rows = [_row(f, values[f["key"]]) for f in group["fields"]
                        if values.get(f["key"]) not in (None, "")]
                if rows:
                    groups.append(dict(title="Ručně · " + group["title"], rows=rows))
            for key, title in (("elements", "Konstrukce"), ("bridges", "Tepelné vazby"),
                               ("lights", "Osvětlení"), ("tree", "Podrobné zadání")):
                data = saved["draft"].get(key)
                if data:
                    items = data.items() if isinstance(data, dict) else enumerate(data, 1)
                    groups.append(dict(title="Ručně · " + title, rows=[
                        dict(label=str(k), value=v) for k, v in items]))
        except (OSError, KeyError, TypeError, ValueError, HTTPException, AttributeError):
            warnings.append("Ruční zadání se nepodařilo ověřit pro aktuální verzi projektu.")
    return groups, warnings


def _result_job(project, jobs):
    if not jobs or project["phase"] not in ("manual_result", "result"):
        return None
    job = jobs[0]
    if job["status"] != "complete":
        return None
    if job["kind"] == server.manual.KIND:
        return server.manual_result_job(job)
    if job["kind"] in (server.CALC, server.WORK_CALC, server.FACADE_CALC):
        return job


def inspect(uid, pid):
    project = _project(uid, pid)
    try:
        doc = store.get(pid)
    except KeyError:
        raise HTTPException(404, "Projekt už není dostupný.")
    jobs = _jobs(pid)
    inputs, warnings = _inputs(doc)
    result = None
    try:
        job = _result_job(project, jobs)
        if job:
            output = server.results(doc, job)
            result = dict(rows=output["rows"], grade=output.get("energy_class"),
                          pdf="penb.pdf" in output["files"])
    except (OSError, KeyError, TypeError, ValueError):
        warnings.append("Výsledek výpočtu nelze ověřit pro aktuální verzi projektu.")
    files = []
    for asset in doc.evidence:
        ext = Path(asset["filename"]).suffix.lower()
        mode = "image" if asset.get("preview") else "text" if ext in (".txt", ".md", ".docx") else None
        files.append(dict(id=asset["id"], name=asset["filename"], pages=asset.get("pages"),
                          mode=mode, questionnaire=bool(asset.get("studio_intake"))))
    return dict(project, files=files, groups=inputs, warnings=warnings,
                jobs=[_job(job) for job in jobs], result=result)


def page(uid, pid, asset_id, page, *, thumbnail=False):
    _project(uid, pid)
    try:
        asset, path = native.evidence_path(pid, asset_id)
        if page < 1 or page > (asset.get("pages") or 1):
            raise KeyError
        if asset.get("preview"):
            with server.preview_slots:
                return native.preview_evidence(pid, asset_id, page=page, max_dimension=512 if thumbnail else 1800, region=None)
        if path.suffix.lower() in (".txt", ".md", ".docx"):
            # Never serve an original upload as active content in an administrator's session.
            with server.preview_slots:
                return dict(text=native.evidence_tools.describe(path)["text"])
    except (KeyError, OSError, ValueError, RuntimeError):
        pass
    raise HTTPException(404, "Náhled této strany není dostupný.")


def pdf(uid, pid):
    project = _project(uid, pid)
    try:
        job = _result_job(project, _jobs(pid))
        if job:
            return server.download_result(pid, "penb.pdf", job)
    except (OSError, KeyError, TypeError, ValueError):
        pass
    raise HTTPException(404, "Ověřený průkaz není dostupný.")


def _display_job(job):
    if not job:
        return None
    # Keep counters for the real progress panel. Never forward runner URLs, paths or exceptions.
    info = {k: job.get(k) for k in ("status", "created", "started", "finished")}
    if job.get("analysis"):
        data = job["analysis"]
        info["analysis"] = {k: data.get(k) for k in ("total", "done", "eta_at")}
        info["analysis"]["files"] = {
            asset: {k: counts.get(k, 0) for k in ("total", "done", "active", "failed")}
            for asset, counts in data.get("files", {}).items()
        }
    if job.get("status") in server.ACTIVE:
        info["progress"] = "Čeká na zpracování." if job["status"] == "queued" else "Probíhá zpracování."
    if job.get("status") == "failed":
        error = job.get("error")
        info["error"] = error if error in ("Kapacita pilotu pro tento měsíc je vyčerpaná.",
                                             "Vypršel čas na zpracování podkladů.") else (
            "Zpracování se nepodařilo dokončit.")
    return info


def _display_output(output, current):
    if output:
        # Only the existing verified report has a read-only admin download route.
        output["files"] = ["penb.pdf"] if current and "penb.pdf" in output["files"] else []
        output["reference_available"] = False


def workflow(uid, pid):
    """Project screens use the same persisted state as the owner's UI, without changing identity."""
    project = _project(uid, pid)
    folder = records.directory(pid)
    try:
        data = server.state(pid)
        if data["phase"] not in ("upload", "analysis_failed", "analyzing") and not data.get("form"):
            extraction = records.read(folder / "extraction.json")
            if extraction:
                try:
                    server.add_interview(data, store.get(pid), extraction)
                except (KeyError, ValueError):
                    # An older interview may no longer fit the current contract.
                    data.pop("form", None)
        if data.get("form"):
            data["form"].pop("token", None)
        data["job"] = _display_job(data.get("job"))
        _display_output(data.get("output"), project["phase"] == "result")
        data["archived"] = project["archived"]
        saved = records.read(folder / "specialist-index.json")
        if saved:
            data["manual"] = {key: bool(saved.get(key)) for key in ("own", "detailed", "from_extraction")}
            data["manual"]["current"] = project["phase"].startswith("manual_")
        with store.connect() as db:
            data["intake"] = intake.form_data(intake.current_draft(db, pid), 0)
        return data
    except (OSError, KeyError, ValueError, TypeError):
        raise HTTPException(409, "Uloženou verzi projektu nelze zobrazit. Otevřete přehled zpracování.")


def manual_view(uid, pid, own, detailed, from_extraction):
    project = _project(uid, pid)
    try:
        data = server.read_manual(pid, own, detailed, from_extraction)
        data.pop("token", None)
        if data.get("output"):
            saved = records.read(records.directory(pid) / "specialist-index.json", {})
            current = project["phase"] == "manual_result" and saved.get("job") == data["job"]["id"]
            _display_output(data["output"], current)
        data["job"] = _display_job(data.get("job"))
        return data
    except (OSError, KeyError, ValueError, TypeError):
        raise HTTPException(409, "Tato varianta zadání není v aktuálním projektu dostupná.")


def prepared(uid, pid):
    _project(uid, pid)
    try:
        return server.read_prepared(pid)
    except (OSError, KeyError, ValueError, TypeError):
        raise HTTPException(409, "Pro tento projekt není k dispozici ověřené zadání výpočtu.")
