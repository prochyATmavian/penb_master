"""Manage a finished project or remove an unfinished draft under the project write lock."""
from hashlib import sha256
import logging
import re
import shutil
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import admin_activity, ai_quota, records
from .engine import store


class Change(BaseModel):
    action: Literal["archive", "restore", "discard"]
    version: str = Field(pattern=r"^[a-f0-9]{64}$")


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS project_archives(pid TEXT PRIMARY KEY, archived_at TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS pending_removals(pid TEXT, job TEXT, PRIMARY KEY(pid,job))")
    db.execute("CREATE INDEX IF NOT EXISTS jobs_by_project ON jobs(project_id)")


def cleanup(pid=None):
    # A committed removal can be retried on restart if interrupted during file cleanup.
    with store.connect() as db:
        rows = db.execute("SELECT pid,job FROM pending_removals WHERE ? IS NULL OR pid=?", (pid, pid)).fetchall()
        for project, job in rows:
            if not re.fullmatch(r"[a-f0-9-]{36}", job or project):
                continue
            roots = ("codex",) if job else ("studio", "evidence", "penb", "penb-pipeline",
                                             "penb-H-checkpoints", "penb-checkpoints")
            try:
                for root in roots:
                    folder = store.DATA / root / (job or project)
                    if folder.parent.is_symlink():
                        raise OSError("Invalid project directory")
                    if folder.exists():
                        shutil.rmtree(folder)
            except OSError:
                logging.exception("Pending project cleanup")
                continue
            db.execute("DELETE FROM pending_removals WHERE pid=? AND job=?", (project, job))


def metadata(db, pid, info):
    # A form can be saved by the customer between list display and confirmation.
    state = db.execute("""SELECT json_extract(p.document,'$.revision'), d.version, i.digest, a.archived_at
        FROM projects p LEFT JOIN intake_drafts d ON d.pid=p.id LEFT JOIN intake_invites i ON i.pid=p.id
        LEFT JOIN project_archives a ON a.pid=p.id WHERE p.id=?""", (pid,)).fetchone()
    if not state:
        raise HTTPException(404, "Projekt už neexistuje.")
    latest, busy, complete = db.execute(f"""SELECT max(rowid),
        max(json_extract(document,'$.status') IN ('queued','running')),
        max(json_extract(document,'$.status')='complete' AND json_extract(document,'$.kind') IN {ai_quota.FINAL_KINDS!r})
        FROM jobs WHERE project_id=?""", (pid,)).fetchone()
    version = sha256(repr((*state, latest, busy, complete, (info or {}).get("saved_at"))).encode()).hexdigest()
    return dict(archived_at=state[3], completed=bool(complete), in_progress=bool(busy), version=version)


def change(pid, body, account):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if account and not db.execute("SELECT 1 FROM owners WHERE pid=? AND uid=?", (pid, account["id"])).fetchone():
            raise HTTPException(404, "Projekt nebyl nalezen.")
        info = records.read(records.directory(pid) / "specialist-index.json")
        current = metadata(db, pid, info)
        if current["in_progress"]:
            raise HTTPException(409, "Počkejte na dokončení zpracování projektu.")
        if current["version"] != body.version:
            raise HTTPException(409, "Projekt se mezitím změnil. Obnovte seznam a zkontrolujte podklady.")
        if account:
            # Same transaction as the change. Any later rejection rolls this entry back as well.
            admin_activity.record(db, account["id"], body.action, pid)
        if body.action == "restore":
            if not current["archived_at"]:
                raise HTTPException(409, "Projekt není v archivu.")
            db.execute("DELETE FROM project_archives WHERE pid=?", (pid,))
            return {"archived": False}
        if current["archived_at"]:
            raise HTTPException(409, "Projekt je už v archivu.")
        if body.action == "archive":
            if not current["completed"]:
                raise HTTPException(409, "Archivovat lze pouze projekt s dokončeným PENB.")
            db.execute("INSERT INTO project_archives VALUES (?,?)", (pid, store.now()))
        else:
            if current["completed"] or (account and db.execute(
                    "SELECT 1 FROM project_completions WHERE pid=?", (pid,)).fetchone()):
                raise HTTPException(409, "Hotový PENB lze pouze archivovat.")
            db.execute("INSERT INTO pending_removals VALUES (?, '')", (pid,))
            db.execute("INSERT INTO pending_removals SELECT project_id,id FROM jobs WHERE project_id=?", (pid,))
            db.execute("DELETE FROM telemetry WHERE connection_id IN (SELECT id FROM local_connections WHERE project_id=?)", (pid,))
            for table in ("local_connections", "investigations", "studio_samples", "jobs", "revisions"):
                db.execute(f"DELETE FROM {table} WHERE project_id=?", (pid,))
            db.execute("DELETE FROM intake_files WHERE pid=?", (pid,))
            db.execute("DELETE FROM intake_drafts WHERE pid=?", (pid,))
            if account:
                db.execute("DELETE FROM owners WHERE pid=?", (pid,))
            db.execute("DELETE FROM projects WHERE id=?", (pid,))
        db.execute("DELETE FROM intake_invites WHERE pid=?", (pid,))
    if account:
        from . import bridge
        with bridge.cv:
            bridge.links.pop(pid, None)
            bridge.cv.notify_all()
    if body.action == "discard":
        cleanup(pid)
        return {"removed": True}
    return {"archived": True}
