"""One place per distinct finished project, with reservations for concurrent calculations."""
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from starlette.responses import JSONResponse

from .engine import store

MONTHLY_PROJECTS = 3
OPEN_PROJECTS = 3
FINAL_KINDS = ("studio-manual", "studio-facades-calc", "penb-pipeline")
MONTHLY_ERROR = "penb_monthly_completion_limit"
# The application lifespan takes an exclusive process lock on this data directory.
creation_lock = threading.Lock()


def init(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='owners'").fetchone():
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    db.execute("DROP TRIGGER IF EXISTS admit_ai_project")
    db.execute("""CREATE TABLE IF NOT EXISTS project_completions(
        pid TEXT PRIMARY KEY, uid INTEGER NOT NULL, month TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS completed_account_month ON project_completions(uid,month)")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='record_penb_completion'").fetchone():
        db.execute(f"""INSERT OR IGNORE INTO project_completions
            SELECT j.project_id, o.uid, substr(min(coalesce(json_extract(j.document,'$.finished'),
                json_extract(j.document,'$.created'))),1,7)
            FROM jobs j JOIN owners o ON o.pid=j.project_id
            WHERE json_extract(j.document,'$.kind') IN {FINAL_KINDS!r}
            AND json_extract(j.document,'$.status')='complete' GROUP BY j.project_id,o.uid""")
    # store.put_job writes both initial jobs and transitions with INSERT OR REPLACE.
    # A running job crossing midnight still reserves space in the new month.
    # Replace the previous trigger on upgrade, including on installations with existing jobs.
    db.execute("DROP TRIGGER IF EXISTS reserve_penb_completion")
    db.execute(f"""CREATE TRIGGER reserve_penb_completion BEFORE INSERT ON jobs
        WHEN json_extract(NEW.document,'$.kind') IN {FINAL_KINDS!r}
        AND json_extract(NEW.document,'$.status')='queued'
        AND NOT EXISTS (SELECT 1 FROM jobs WHERE id=NEW.id)
        AND EXISTS (SELECT 1 FROM owners o JOIN accounts a ON a.id=o.uid
                    WHERE o.pid=NEW.project_id AND a.admin=0)
        AND NOT EXISTS (SELECT 1 FROM project_completions WHERE pid=NEW.project_id)
        BEGIN
          SELECT RAISE(ABORT,'{MONTHLY_ERROR}') FROM owners owner WHERE owner.pid=NEW.project_id AND
            ((SELECT count(*) FROM project_completions WHERE uid=owner.uid AND month=strftime('%Y-%m','now'))
             + (SELECT count(DISTINCT j.project_id) FROM jobs j JOIN owners o ON o.pid=j.project_id
                WHERE o.uid=owner.uid AND j.project_id<>NEW.project_id
                AND json_extract(j.document,'$.kind') IN {FINAL_KINDS!r}
                AND json_extract(j.document,'$.status') IN ('queued','running')
                AND NOT EXISTS (SELECT 1 FROM project_completions c WHERE c.pid=j.project_id))) >= {MONTHLY_PROJECTS};
        END""")
    db.execute(f"""CREATE TRIGGER IF NOT EXISTS record_penb_completion AFTER INSERT ON jobs
        WHEN json_extract(NEW.document,'$.kind') IN {FINAL_KINDS!r}
        AND json_extract(NEW.document,'$.status')='complete'
        BEGIN INSERT INTO project_completions SELECT pid,uid,strftime('%Y-%m','now')
            FROM owners WHERE pid=NEW.project_id ON CONFLICT(pid) DO NOTHING;
        END""")


def status(uid, pid=None):
    now = datetime.now(timezone.utc)
    reset = (now.replace(day=28, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=4)).replace(day=1)
    with store.connect() as db:
        used, drafts, included, admin = db.execute("""SELECT
            (SELECT count(*) FROM project_completions WHERE uid=? AND month=?),
            (SELECT count(*) FROM owners o WHERE o.uid=? AND NOT EXISTS(
                SELECT 1 FROM project_completions c WHERE c.pid=o.pid)),
            EXISTS(SELECT 1 FROM project_completions WHERE uid=? AND pid=?),
            (SELECT admin FROM accounts WHERE id=?)""",
            (uid, now.strftime("%Y-%m"), uid, uid, pid, uid)).fetchone()
    return dict(limit=None if admin else MONTHLY_PROJECTS,
                remaining=None if admin else max(0, MONTHLY_PROJECTS-used), completed=used,
                open=drafts, open_limit=None if admin else OPEN_PROJECTS, included=bool(included), resets_at=reset.isoformat())


def check_open(uid):
    quota = status(uid)
    if quota["open_limit"] is not None and quota["open"] >= quota["open_limit"]:
        raise HTTPException(409, "Máte již tři rozpracované projekty. Další můžete založit po dokončení nebo odstranění jednoho z nich.")


def check_processing(uid, pid):
    quota = status(uid, pid)
    if quota["remaining"] == 0 and not quota["included"]:
        raise HTTPException(429, "Tento měsíc už jste dokončili tři projekty. V dalším můžete pokračovat příští měsíc.")


async def database_error(request, exc: sqlite3.IntegrityError):
    if str(exc) != MONTHLY_ERROR:
        raise exc
    return JSONResponse({"detail": "Pro tento měsíc jsou všechna tři místa pro dokončení PENB využitá nebo rezervovaná probíhajícím výpočtem."}, status_code=429)
