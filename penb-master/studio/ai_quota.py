"""One newly started AI project per hosted account and UTC calendar month."""
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from .engine import store

AI_KINDS = ("studio-analysis", "studio-prepare", "studio-working-map")
LIMIT_ERROR = "penb_monthly_ai_project_limit"


def init(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='owners'").fetchone():
        return
    db.execute("""CREATE TABLE IF NOT EXISTS ai_project_starts(
        pid TEXT PRIMARY KEY, uid INTEGER NOT NULL, month TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS ai_starts_account_month ON ai_project_starts(uid,month)")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='admit_ai_project'").fetchone():
        return
    # Retain entitlements for projects already in progress, including across month boundaries.
    db.execute("""INSERT OR IGNORE INTO ai_project_starts
        SELECT j.project_id, o.uid, NULL
        FROM jobs j JOIN owners o ON o.pid=j.project_id
        WHERE json_extract(j.document,'$.kind') IN (?,?,?) GROUP BY j.project_id, o.uid""", AI_KINDS)
    # store.new_job and later status updates use INSERT OR REPLACE. The first job
    # and its reservation must commit together, even across independent connections.
    db.execute(f"""CREATE TRIGGER admit_ai_project AFTER INSERT ON jobs
        WHEN json_extract(NEW.document,'$.kind') IN {AI_KINDS!r}
        AND EXISTS (SELECT 1 FROM owners WHERE pid=NEW.project_id)
        AND NOT EXISTS (SELECT 1 FROM ai_project_starts WHERE pid=NEW.project_id)
        BEGIN
          SELECT RAISE(ABORT,'{LIMIT_ERROR}') WHERE EXISTS (
            SELECT 1 FROM ai_project_starts a JOIN owners o ON a.uid=o.uid
            WHERE o.pid=NEW.project_id AND a.month=strftime('%Y-%m','now'));
          INSERT INTO ai_project_starts SELECT pid, uid, strftime('%Y-%m','now')
            FROM owners WHERE pid=NEW.project_id;
        END""")


def status(uid, pid):
    now = datetime.now(timezone.utc)
    reset = (now.replace(day=28, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=4)).replace(day=1)
    with store.connect() as db:
        used, included = db.execute("""SELECT
            EXISTS(SELECT 1 FROM ai_project_starts WHERE uid=? AND month=?),
            EXISTS(SELECT 1 FROM ai_project_starts WHERE uid=? AND pid=?)""",
            (uid, now.strftime("%Y-%m"), uid, pid)).fetchone()
    return dict(limit=1, remaining=int(not used), included=bool(included), resets_at=reset.isoformat())


def check(uid, pid):
    quota = status(uid, pid)
    if not quota["included"] and not quota["remaining"]:
        reset = datetime.fromisoformat(quota["resets_at"])
        seconds = max(1, int((reset - datetime.now(timezone.utc)).total_seconds()) + 1)
        raise HTTPException(429, "Tento měsíc už jste zahájili jeden AI projekt. V něm můžete pokračovat.",
                            headers={"Retry-After": str(seconds)})


def new_job(doc, kind, uid):
    try:
        return store.new_job(doc.id, kind, doc.revision)
    except sqlite3.IntegrityError as exc:
        if str(exc) != LIMIT_ERROR:
            raise
        check(uid, doc.id)
        # Another request crossed the month boundary between insertion and lookup.
        return store.new_job(doc.id, kind, doc.revision)
