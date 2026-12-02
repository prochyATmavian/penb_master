"""Load the LT evidence additions only into the verified idle local backend."""
import argparse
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
OUT=ROOT/'artifacts/penb-energie-lt-live-2026-10-21'


def documents():
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        docs={key:hashlib.sha256(value.encode()).hexdigest() for key,value in c.execute('select id,document from projects')}
        jobs=[json.loads(row[0]) for row in c.execute('select document from jobs')]
    if any(j['status'] in ('queued','running') for j in jobs):raise RuntimeError('Active model job prevents restart')
    return docs


def restart(pid):
    before=documents()
    if subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()!=[str(pid)]:raise RuntimeError('Listener PID changed')
    command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    if not command.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'):raise RuntimeError('Unexpected service command')
    if '\nn'+str(ROOT)+'\n' not in subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True):raise RuntimeError('Different workspace')
    (OUT/'deployment-documents-before.json').write_text(json.dumps(before,indent=2)+'\n')
    os.kill(pid,signal.SIGTERM)
    for _ in range(50):
        try:os.kill(pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    else:raise RuntimeError('Server did not stop gracefully; no force kill')
    env=dict(os.environ)
    for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:env[key]='1'
    log=ROOT/'data/logs/energie-lt-api.log';log.parent.mkdir(exist_ok=True)
    with log.open('ab') as f:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=f,start_new_session=True)
    for _ in range(60):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/api/penb/energie-lt-live-evidence',timeout=3) as r:result=json.load(r)
            if result['completed_native_runs']!=1 or result['component_checks_matching']!=6 or result['can_issue']:raise RuntimeError('Unexpected live evidence')
            break
        except OSError:
            if child.poll() is not None:raise RuntimeError('New server exited; inspect log')
            time.sleep(.2)
    else:raise RuntimeError('Backend did not become ready')
    if documents()!=before:raise RuntimeError('Project documents changed during deployment; audit required')
    record=dict(previous_pid=pid,pid=child.pid,active_jobs=0,project_documents_unchanged=len(before),
        native_completed_runs=result['completed_native_runs'],component_checks_matching=result['component_checks_matching'],
        complete_vendor_cases_accepted=0,can_issue=False,live_report_url=result['report_url'])
    (OUT/'deployment.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--expected-pid',type=int,required=True)
    p.add_argument('--output-dir',type=Path,default=OUT)
    args=p.parse_args();OUT=args.output_dir.resolve();OUT.mkdir(parents=True,exist_ok=True)
    restart(args.expected_pid)
