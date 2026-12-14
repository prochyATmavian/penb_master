"""Aggregate sign-ins and read-only project summaries for the hosted administrator."""
import time

from fastapi import HTTPException

from . import records
from .engine import store


def init(db):
    # Called inside the account startup transaction before expired sessions are pruned.
    db.execute("""CREATE TABLE IF NOT EXISTS login_tracking(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), started_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS login_totals(
        uid INTEGER PRIMARY KEY REFERENCES accounts(id), successes INTEGER NOT NULL DEFAULT 0,
        last_login TEXT, prior TEXT CHECK(prior IN ('confirmed','unknown')))""")
    if db.execute("INSERT OR IGNORE INTO login_tracking VALUES (1,?)", (store.now(),)).rowcount:
        # A session or a signed-in action proves prior use, but not how many sign-ins occurred.
        db.execute("""INSERT INTO login_totals(uid,prior)
            SELECT a.id, CASE WHEN a.id IN (SELECT uid FROM sessions)
                OR a.id IN (SELECT uid FROM welcome_seen)
                OR a.id IN (SELECT uid FROM feedback WHERE uid IS NOT NULL)
                OR (a.admin=0 AND a.id IN (SELECT uid FROM owners))
                THEN 'confirmed' ELSE 'unknown' END
            FROM accounts a WHERE a.status='active'""")


def signed_in(db, uid):
    db.execute("""INSERT INTO login_totals(uid,successes,last_login) VALUES (?,1,?)
        ON CONFLICT(uid) DO UPDATE SET successes=successes+1, last_login=excluded.last_login""",
               (uid, store.now()))


def users():
    with store.connect() as db:
        since = db.execute("SELECT started_at FROM login_tracking WHERE singleton=1").fetchone()[0]
        rows = db.execute("""
            SELECT a.id,a.login,a.name,a.admin,l.last_login,l.prior,coalesce(l.successes,0) AS logins,
                   coalesce(p.total,0) AS projects,coalesce(p.archived,0) AS archived,
                   coalesce(f.total,0) AS feedback
            FROM accounts a LEFT JOIN login_totals l ON l.uid=a.id
            LEFT JOIN (
                SELECT o.uid,count(*) AS total,count(r.pid) AS archived
                FROM owners o JOIN projects p ON p.id=o.pid
                LEFT JOIN project_archives r ON r.pid=p.id GROUP BY o.uid
            ) p ON p.uid=a.id
            LEFT JOIN (SELECT uid,count(*) AS total FROM feedback GROUP BY uid) f ON f.uid=a.id
            WHERE a.status='active'
            ORDER BY l.last_login DESC, coalesce(l.prior='confirmed',0) DESC, a.name COLLATE NOCASE,a.id
        """)
        return dict(since=since, users=[dict(row, admin=bool(row["admin"])) for row in rows])


def _stage(row):
    from . import server

    # The manual editor may have a newer saved draft than the most recent calculation.
    saved = records.read(records.directory(row["id"]) / "specialist-index.json")
    manual = row["kind"] == server.manual.KIND
    active = row["status"] in server.ACTIVE
    if saved and not active and saved["saved_at"] >= (row["activity"] or ""):
        if not saved.get("job") or saved["job"] != row["job"]:
            return "manual_draft"
    if manual:
        return {"complete": "manual_result", "running": "manual_calculating",
                "queued": "manual_queued", "cancelled": "manual_cancelled"}.get(row["status"], "manual_failed")
    if row["kind"]:
        return server.phase(row)
    if row["submitted"]:
        return "intake_submitted"
    if row["draft"]:
        return "intake_draft"
    if row["invited"]:
        return "intake_link"
    return "upload" if row["files"] else "created"


def projects(uid):
    from . import server

    kinds = (*server.JOB_KINDS, server.manual.KIND)
    with store.connect() as db:
        if not db.execute("SELECT 1 FROM accounts WHERE id=? AND status='active'", (uid,)).fetchone():
            raise HTTPException(404, "Účet nebyl nalezen.")
        rows = db.execute(f"""
            SELECT p.id, json_extract(p.document,'$.name') AS name, ar.archived_at,
                   json_array_length(p.document,'$.evidence') AS files,
                   EXISTS(SELECT 1 FROM json_each(p.document,'$.evidence') e
                          WHERE json_extract(e.value,'$.studio_intake')) AS submitted,
                   d.pid IS NOT NULL AS draft, i.expires>? AS invited,
                   j.id AS job, json_extract(j.document,'$.kind') AS kind,
                   json_extract(j.document,'$.status') AS status,
                   json_extract(j.document,'$.review_only') AS review_only,
                   coalesce(json_extract(j.document,'$.finished'),json_extract(j.document,'$.created')) AS activity
            FROM owners o JOIN projects p ON p.id=o.pid
            LEFT JOIN project_archives ar ON ar.pid=p.id
            LEFT JOIN intake_drafts d ON d.pid=p.id
            LEFT JOIN intake_invites i ON i.pid=p.id
            LEFT JOIN jobs j ON j.rowid=(
                SELECT max(rowid) FROM jobs WHERE project_id=p.id
                AND json_extract(document,'$.kind') IN ({','.join('?' for _ in kinds)}))
            WHERE o.uid=? ORDER BY ar.archived_at IS NOT NULL, p.rowid DESC
        """, (time.time(), *kinds, uid))
        # No document, form content, project identifiers or edit tokens leave this endpoint.
        return [dict(name=row["name"], phase=_stage(row), archived=bool(row["archived_at"]),
                     cancelled=row["status"]=="cancelled") for row in rows]
