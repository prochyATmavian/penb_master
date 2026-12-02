import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from .models import Document

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'


def now():
    return datetime.now(timezone.utc).isoformat()


def connect():
    DATA.mkdir(exist_ok=True)
    c = sqlite3.connect(DATA / 'projects.sqlite3', timeout=15)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    return c


def init():
    with connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, document TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS revisions(project_id TEXT, revision INTEGER, document TEXT, actor TEXT, description TEXT, created TEXT, PRIMARY KEY(project_id, revision));
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, project_id TEXT, document TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS investigations(project_id TEXT PRIMARY KEY, version INTEGER NOT NULL, document TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS local_connections(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, document TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS telemetry(connection_id TEXT, entity TEXT, time REAL, value REAL, PRIMARY KEY(connection_id,entity,time));
        ''')
        for row in c.execute('SELECT id, document FROM jobs').fetchall():
            job = json.loads(row['document'])
            if job['status'] in ('queued', 'running'):
                job.update(status='interrupted', error='Server byl restartován. Spusťte úlohu znovu; uložené podklady zůstaly zachovány.')
                c.execute('UPDATE jobs SET document=? WHERE id=?', (json.dumps(job), row['id']))


def list_projects():
    with connect() as c:
        return [json.loads(r['document']) for r in c.execute('SELECT document FROM projects')]


def get(project_id):
    with connect() as c:
        row = c.execute('SELECT document FROM projects WHERE id=?', (project_id,)).fetchone()
    if not row:
        raise KeyError('Projekt neexistuje.')
    return Document.model_validate_json(row['document'])


def save(doc, expected=None, actor='web', description='Úprava modelu'):
    from .weather_selection import sync
    sync(doc)
    if doc.thermal_roof:
        from .roof_geometry import attach,current
        if current(doc):attach(doc)
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT document FROM projects WHERE id=?', (doc.id,)).fetchone()
        if row:
            current = Document.model_validate_json(row['document'])
            if expected != current.revision:
                raise ValueError('Konflikt revizí: načtěte aktuální model a opakujte úpravu.')
            from .data_collection import preserve
            preserve(current,doc,actor)
            from .intake_flow import preserve as preserve_intake
            preserve_intake(current,doc,actor)
            from .photo_evidence import preserve as preserve_photos
            preserve_photos(current,doc,actor)
            # Retain source-link review evidence across model rebuilds/restores.
            previous_links=(current.reconstruction or {}).get('drawing_links')
            if previous_links:
                incoming_links=(doc.reconstruction or {}).get('drawing_links')
                if incoming_links is None:
                    doc.reconstruction=dict(doc.reconstruction or {},drawing_links=previous_links)
                else:
                    old={r['id']:r for r in previous_links.get('reviews',[])}
                    new={r['id']:r for r in incoming_links.get('reviews',[])}
                    if any(id_ in new and new[id_]!=r for id_,r in old.items()):
                        raise ValueError('Historii kontrol vazeb nelze přepsat; uložte novou kontrolu.')
                    old.update(new);incoming_links['reviews']=list(old.values())
            # Preserve manual drawing edits/property evidence on model rebuilds
            # and old-client saves, just like source-link review history.
            previous_workspace=(current.reconstruction or {}).get('drawing_workspace')
            if previous_workspace:
                incoming_workspace=(doc.reconstruction or {}).get('drawing_workspace')
                if incoming_workspace is None:
                    doc.reconstruction=dict(doc.reconstruction or {},drawing_workspace=previous_workspace)
                else:
                    old_events={e['id']:e for e in previous_workspace.get('events',[])}
                    new_events={e['id']:e for e in incoming_workspace.get('events',[])}
                    if any(id_ in new_events and new_events[id_]!=event for id_,event in old_events.items()):raise ValueError('Historii výkresového přepisu nelze přepsat.')
                    old_events.update(new_events);incoming_workspace['events']=list(old_events.values())
            # Answers and input-review receipts are append-only evidence.
            previous_presets=current.building_presets
            old_review_ids={r['id'] for r in (current.model_review or {}).get('receipts',[])}
            new_reviews=[r for r in (doc.model_review or {}).get('receipts',[]) if r['id'] not in old_review_ids]
            if new_reviews:
                from .model_review import signature
                if actor!='human-ui' or len(new_reviews)!=1 or new_reviews[0]['geometry_sha256']!=signature(doc) or new_reviews[0]['reviewed_revision']!=current.revision:
                    raise ValueError('Novou uživatelskou kontrolu lze uložit pouze přes vyhrazený krok aktuálního modelu.')
            if current.model_review:
                from .model_review import Ledger
                old={r['id']:r for r in current.model_review['receipts']}
                incoming=(doc.model_review or {}).get('receipts',[])
                if any(r['id'] in old and r!=old[r['id']] for r in incoming):raise ValueError('Historii uživatelské kontroly modelu nelze přepsat.')
                old.update({r['id']:r for r in incoming})
                doc.model_review=Ledger.model_validate(dict(version=1,receipts=list(old.values()))).model_dump(mode='json')
            if previous_presets:
                if doc.building_presets is None:
                    doc.building_presets=previous_presets
                else:
                    previous_events={e['id']:e for e in previous_presets.get('events',[])}
                    incoming_events={e['id']:e for e in doc.building_presets.get('events',[])}
                    if any(k in incoming_events and incoming_events[k]!=v for k,v in previous_events.items()):
                        raise ValueError('Historii předvoleb nelze přepsat.')
                    previous_events.update(incoming_events)
                    doc.building_presets['events']=list(previous_events.values())
                    for category in ('types','assignments'):
                        preserved=dict(previous_presets.get(category,{}));preserved.update(doc.building_presets.get(category,{}))
                        doc.building_presets[category]=preserved
            # Old clients/restores may omit the ledger, never erase or rewrite
            # a recorded event. A later event expresses a revised answer.
            from .penb_questions import Ledger as QuestionLedger
            previous=(current.penb or {}).get('question_ledger')
            incoming_ledger=(doc.penb or {}).get('question_ledger')
            if previous is not None or incoming_ledger is not None:
                previous=QuestionLedger.model_validate(previous or {}).model_dump(mode='json')
                incoming_ledger=QuestionLedger.model_validate(incoming_ledger or {}).model_dump(mode='json')
                for category in ['events','acceptances']:
                    supplied={item['id']:item for item in incoming_ledger[category]}
                    for item in previous[category]:
                        if item['id'] in supplied and supplied[item['id']]!=item:
                            raise ValueError('Uloženou historii dotazů a přijetí PENB nelze přepsat; zapište novou událost.')
                    preserved={item['id']:item for item in previous[category]}
                    preserved.update(supplied)
                    incoming_ledger[category]=list(preserved.values())
                old_ids={item['id'] for item in previous['acceptances']}
                added=[item for item in incoming_ledger['acceptances'] if item['id'] not in old_ids]
                if added:
                    if len(added)!=1:
                        raise ValueError('Jedna revize smí přijmout právě jeden úplný náhled vstupů PENB.')
                    # Generic project PUT has no shortcut around the dedicated
                    # review tool: require exactly the same fresh preview and
                    # complete operand list before accepting a new receipt.
                    from .penb_questions import acceptance_preview
                    review_base=doc.model_copy(deep=True)
                    review_base.revision=current.revision
                    review_base.penb=dict(review_base.penb or {},question_ledger={
                        **incoming_ledger,'acceptances':previous['acceptances']})
                    preview=acceptance_preview(review_base)
                    receipt=added[0]
                    if (not preview['ready'] or receipt['accepted_input_revision']!=current.revision
                        or receipt['receipt_revision']!=current.revision+1
                        or receipt['snapshot_sha256']!=preview['snapshot_sha256']
                        or receipt['preview_sha256']!=preview['preview_sha256']
                        or receipt['critical_operand_paths']!=preview['critical_operand_paths']):
                        raise ValueError('Přijetí vstupů PENB neodpovídá aktuálnímu úplnému náhledu a přeneseným operandům.')
                doc.penb=dict(doc.penb or {},question_ledger=QuestionLedger.model_validate(incoming_ledger).model_dump(mode='json'))
            # A compiler, old client or restore must never silently erase
            # already extracted source facts. Explicit exclusion/conflict is
            # a retained decision; forgetting entries is not deletion.
            if current.source_data:
                incoming=doc.source_data or {}
                facts={f['id']:f for f in current.source_data['facts']}
                pages={(p['asset_id'],p['page']):p for p in current.source_data['pages']}
                facts.update({f['id']:f for f in incoming.get('facts',[])})
                pages.update({(p['asset_id'],p['page']):p for p in incoming.get('pages',[])})
                doc.source_data=dict(version=1,facts=list(facts.values()),pages=list(pages.values()))
                context=incoming.get('model_context') or current.source_data.get('model_context')
                if context:doc.source_data['model_context']=context
                from .source_data import Ledger
                Ledger.model_validate(doc.source_data)
            doc.revision = current.revision + 1
        else:
            if (doc.penb or {}).get('question_ledger'):
                from .penb_questions import Ledger as QuestionLedger
                ledger=QuestionLedger.model_validate(doc.penb['question_ledger'])
                if ledger.acceptances:
                    raise ValueError('Přijetí vstupů PENB vyžaduje již uloženou a zkontrolovanou revizi projektu.')
            doc.revision = 1
        doc.approved_revision = None
        text = doc.model_dump_json()
        c.execute('INSERT OR REPLACE INTO projects VALUES (?,?)', (doc.id, text))
        c.execute('INSERT INTO revisions VALUES (?,?,?,?,?,?)', (doc.id, doc.revision, text, actor, description, now()))
    return doc


def approve(project_id, revision):
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT document FROM projects WHERE id=?', (project_id,)).fetchone()
        if not row:
            raise KeyError('Projekt neexistuje.')
        doc = Document.model_validate_json(row['document'])
        if revision != doc.revision:
            raise ValueError('Nelze schválit starou revizi modelu.')
        doc.approved_revision = doc.revision
        c.execute('UPDATE projects SET document=? WHERE id=?', (doc.model_dump_json(), project_id))
    return doc


def history(project_id):
    with connect() as c:
        return [dict(r) for r in c.execute('SELECT revision,actor,description,created FROM revisions WHERE project_id=? ORDER BY revision DESC', (project_id,))]


def old_revision(project_id, revision):
    with connect() as c:
        row = c.execute('SELECT document FROM revisions WHERE project_id=? AND revision=?', (project_id, revision)).fetchone()
    if not row:
        raise KeyError('Revize neexistuje.')
    return Document.model_validate_json(row['document'])


def new_job(project_id, kind, revision):
    job = dict(id=str(uuid4()), project_id=project_id, kind=kind, revision=revision, status='queued', created=now(), progress='Čeká na zpracování', result=None, error=None)
    put_job(job)
    return job


def put_job(job):
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        previous=c.execute('SELECT document FROM jobs WHERE id=?',(job['id'],)).fetchone()
        if previous and json.loads(previous['document']).get('cancel_requested'):
            job['cancel_requested']=True
            if json.loads(previous['document'])['status']=='cancelled' and job['status'] in ('queued','running'):job.update(status='cancelled',progress='Výpočet zrušen')
        c.execute('INSERT OR REPLACE INTO jobs VALUES (?,?,?)', (job['id'], job['project_id'], json.dumps(job, ensure_ascii=False, allow_nan=False)))


def jobs(project_id, *, omit_penb_results=False):
    # The common model view needs PENB progress, not the complete annual
    # source/removal books. Remove these fields before decoding/HTTP encoding;
    # the saved job and its dedicated result/export endpoints stay unchanged.
    value = ("CASE WHEN json_extract(document,'$.kind')='penb-pipeline' AND json_extract(document,'$.intake_wizard') "
             "THEN json_set(json_remove(document,'$.result'),'$.verified_penb_pdf',"
             "CASE WHEN json_extract(document,'$.status')='complete' "
             "AND json_extract(document,'$.result.pipeline_readiness.can_generate_complete_unsigned_penb') "
             "AND json_extract(document,'$.result.pipeline_readiness.rendered_current_template_verified') "
             "THEN json_extract(document,'$.result.files.\"penb.pdf\"') END) "
             "WHEN json_extract(document,'$.kind') IN ('penb-assessment','penb-pipeline') "
             "THEN json_remove(document,'$.result') ELSE document END"
             if omit_penb_results else 'document')
    with connect() as c:
        rows = [json.loads(r['value']) for r in c.execute(
            'SELECT '+value+' AS value FROM jobs WHERE project_id=? ORDER BY rowid DESC', (project_id,))]
    if omit_penb_results:
        for row in rows:
            if row.get('kind') in ('penb-assessment','penb-pipeline'):
                row['result_omitted'] = True
    return rows


def get_job(job_id):
    with connect() as c:
        row = c.execute('SELECT document FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise KeyError('Úloha neexistuje.')
    return json.loads(row['document'])


def claim_penb_export_recovery(expected, recovery):
    """Only one caller may write exports from this exact failed job."""
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT document FROM jobs WHERE id=?', (expected['id'],)).fetchone()
        if row is None:
            raise KeyError('Úloha neexistuje.')
        current = json.loads(row['document'])
        if current != expected or current['kind'] != 'penb-pipeline' or current['status'] != 'failed':
            raise ValueError('Stav úlohy se změnil během ověření obnovy exportu.')
        current.update(status='running', progress='PENB · obnova exportu', error=None,
                       finished=None, export_recovery=recovery)
        c.execute('UPDATE jobs SET document=? WHERE id=?',
                  (json.dumps(current, ensure_ascii=False, allow_nan=False), current['id']))
        return current


def request_job_cancel(job_id):
    with connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT document FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not row:raise KeyError('Výpočet neexistuje.')
        job=json.loads(row['document'])
        if job['kind'] not in ('simulation','energy-export-check','energy-solver-preparation','energyplus-runtime-build'):raise ValueError('Tato úloha nepodporuje zrušení solveru.')
        if job['status'] in ('queued','running'):
            job['cancel_requested']=True
            if job['status']=='queued':job.update(status='cancelled',progress='Čekající výpočet zrušen')
            c.execute('UPDATE jobs SET document=? WHERE id=?',(json.dumps(job,ensure_ascii=False),job_id))
        return job
