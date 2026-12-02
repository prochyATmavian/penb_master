"""Restart only this workspace's idle loopback service; preserve all projects."""
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-hourly-audit-2026-10-22'


def documents():
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        rows={i:hashlib.sha256(d.encode()).hexdigest() for i,d in c.execute('select id,document from projects')}
        jobs=[json.loads(d) for d, in c.execute('select document from jobs')]
    if any(j['status'] in ['queued','running'] for j in jobs):raise RuntimeError('Active job prevents restart')
    return rows


def run():
    before=documents()
    pids=subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
    if len(pids)!=1:raise RuntimeError('Expected a unique existing backend')
    pid=int(pids[0]);command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    if not command.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'):
        raise RuntimeError('Unexpected process; no signal sent')
    if '\nn'+str(ROOT)+'\n' not in subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True):
        raise RuntimeError('Foreign process workspace; no signal sent')
    os.kill(pid,signal.SIGTERM)
    for _ in range(50):
        try:os.kill(pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    else:raise RuntimeError('No graceful termination; no force kill performed')
    env=dict(os.environ)
    for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:env[key]='1'
    log=ROOT/'data/logs/energie-lt-api.log'
    with log.open('ab') as output:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=output,start_new_session=True)
    for _ in range(80):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/api/penb/assessment-schema',timeout=2) as response:schema=json.load(response)
            assert 'sky_view_input' in schema['configuration']['$defs']['Construction']['properties']
            assert 'reference_glazing_optics' in schema['configuration']['properties']
            assert 'heat_pump_profile' in schema['configuration']['$defs']['HeatingSource']['properties']
            break
        except Exception:
            if child.poll() is not None:raise RuntimeError('New backend stopped; inspect the log')
            time.sleep(.2)
    else:raise RuntimeError('Backend did not become ready')
    if documents()!=before:raise RuntimeError('Project documents changed during restart')
    with urllib.request.urlopen('http://127.0.0.1:8765/api/penb/energie-lt-live-evidence',timeout=60) as response:evidence=json.load(response)
    assert evidence['sky_input_correction']['status']=='input_mapping_corrected'
    assert evidence['source_thermal_recalculation']['status']=='diagnostic_not_accepted'
    report=dict(previous_pid=pid,pid=child.pid,log=str(log.relative_to(ROOT)),project_document_hashes=before,
        project_documents_unchanged=True,active_jobs=0,declared_sky_view_schema_verified=True,heat_pump_and_reference_optics_schema_verified=True,
        live_corrected_thermal_evidence_verified=True,can_issue=False)
    (OUT/'deployment.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='project_document_hashes'}))


if __name__=='__main__':run()
