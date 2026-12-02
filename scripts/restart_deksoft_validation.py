"""Reload only the verified idle RE:BUILD loopback service; preserve projects."""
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
OUT=ROOT/'artifacts/penb-deksoft-independent-2026-10-21'


def documents():
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        values={key:hashlib.sha256(value.encode()).hexdigest() for key,value in c.execute('select id,document from projects')}
        jobs=[json.loads(row[0]) for row in c.execute('select document from jobs')]
    if any(j['status'] in ('queued','running') for j in jobs):raise RuntimeError('Active job prevents restart')
    return values


def restart(pid):
    before=documents()
    files=['backend/penb_pressure_airflow.py','backend/penb_monthly_balance.py','backend/epb_ground.py','backend/app.py']
    fingerprint=lambda:{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files}
    code=fingerprint()
    if subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()!=[str(pid)]:raise RuntimeError('Listener PID changed')
    command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    if not command.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'):raise RuntimeError('Unexpected service command')
    if '\nn'+str(ROOT)+'\n' not in subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True):raise RuntimeError('Different workspace')
    (OUT/'deployment-documents-before.json').write_text(json.dumps(before,indent=2)+'\n')
    if documents()!=before or fingerprint()!=code:raise RuntimeError('Workspace changed before restart')
    os.kill(pid,signal.SIGTERM)
    for _ in range(50):
        try:os.kill(pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    else:raise RuntimeError('Service did not stop gracefully; no force kill')
    env=dict(os.environ)
    for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:env[k]='1'
    log=ROOT/'data/logs/deksoft-validation-api.log';log.parent.mkdir(exist_ok=True)
    with log.open('ab') as f:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],
            cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=f,start_new_session=True)
    request=json.loads((OUT/'pressure-altitude-request.json').read_text())
    for _ in range(60):
        try:
            req=urllib.request.Request('http://127.0.0.1:8765/api/penb/ventilation/pressure',
                data=json.dumps(request).encode(),headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(req,timeout=2) as r:result=json.load(r)
            if result['density_convention']!='table_11_altitude_20c' or result['can_issue']:raise RuntimeError('Unexpected pressure result')
            break
        except OSError:
            if child.poll() is not None:raise RuntimeError('New service exited; inspect log')
            time.sleep(.2)
    else:raise RuntimeError('New backend did not become ready')
    if documents()!=before or fingerprint()!=code:raise RuntimeError('Concurrent project/code change; audit required')
    receipt=dict(previous_pid=pid,pid=child.pid,active_jobs=0,project_documents_unchanged=len(before),
        pressure_altitude_schema_verified=True,implementation_sha256=result['implementation_sha256'],code_sha256=code,
        only_loopback_listener=True,can_issue=False)
    (OUT/'deployment.json').write_text(json.dumps(receipt,indent=2)+'\n')
    (OUT/'pressure-altitude-api.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(receipt))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--expected-pid',type=int,required=True)
    restart(parser.parse_args().expected_pid)
