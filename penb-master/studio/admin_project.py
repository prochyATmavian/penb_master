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


def page(uid, pid, asset_id, page):
    _project(uid, pid)
    try:
        asset, path = native.evidence_path(pid, asset_id)
        if page < 1 or page > (asset.get("pages") or 1):
            raise KeyError
        if asset.get("preview"):
            with server.preview_slots:
                return native.preview_evidence(pid, asset_id, page=page, max_dimension=1800, region=None)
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
