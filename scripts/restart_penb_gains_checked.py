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
OUT=ROOT/'artifacts/penb-iso-root-cause-2026-10-22'


def documents():
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        rows={i:hashlib.sha256(d.encode()).hexdigest() for i,d in c.execute('select id,document from projects')}
        jobs=[json.loads(d) for d, in c.execute('select document from jobs')]
    if any(j['status'] in ['queued','running'] for j in jobs):raise RuntimeError('Active job prevents restart')
    return rows


def run():
    snapshot=OUT/'frozen-integration'
    for source in (snapshot/'backend').rglob('*.py'):
        target=ROOT/source.relative_to(snapshot)
        if not target.exists() or source.read_bytes()!=target.read_bytes():
            raise RuntimeError('Verified snapshot no longer matches live source: '+str(target))
    verified=json.loads((snapshot/'artifacts/mcp-interior-gains/summary.json').read_text())
    if verified['passed']!=35 or verified['checks']!=35:
        raise RuntimeError('Latest installed-MCP verification is incomplete')
    before=documents()
    pids=subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
    if len(pids)!=1:raise RuntimeError('Expected a unique existing backend')
    (OUT/'deployment-integration-before.json').write_text(json.dumps(dict(project_document_hashes=before,pid=int(pids[0])),indent=2)+'\n')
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
    log=OUT/'live-api.log'
    with log.open('ab') as output:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=output,start_new_session=True)
    for _ in range(80):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/api/penb/assessment-schema',timeout=2) as response:schema=json.load(response)
            assert 'include_gain_attribution' in schema['configuration']['properties']
            assert schema['can_issue'] is False
            assert 'sky_view_input' in schema['configuration']['$defs']['Construction']['properties']
            assert 'reference_glazing_optics' in schema['configuration']['properties']
            assert 'heat_pump_profile' in schema['configuration']['$defs']['HeatingSource']['properties']
            break
        except Exception:
            if child.poll() is not None:raise RuntimeError('New backend stopped; inspect the log')
            time.sleep(.2)
    else:raise RuntimeError('Backend did not become ready')
    if documents()!=before:raise RuntimeError('Project documents changed during restart')
    report=dict(previous_pid=pid,pid=child.pid,log=str(log.relative_to(ROOT)),project_document_hashes=before,
        project_documents_unchanged=True,active_jobs=0,declared_sky_view_schema_verified=True,heat_pump_and_reference_optics_schema_verified=True,
        gain_counterfactual_schema_verified=True,implementation_sha256=verified['implementation_sha256'],
        source_identity_verified_before_restart=True,live_api_exposes_implementation_hash=False,can_issue=False)
    (OUT/'deployment-integration.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='project_document_hashes'}))


if __name__=='__main__':run()
