"""Deploy only the frozen software-tested iteration to the idle local MVP."""
import argparse,hashlib,json,os,signal,sqlite3,subprocess,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-delivery-2026-10-25'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def documents():
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as connection:
        docs={key:hashlib.sha256(text.encode()).hexdigest() for key,text in connection.execute('select id,document from projects')}
        jobs=[json.loads(text) for text, in connection.execute('select document from jobs')]
    if any(j['status'] in ['queued','running'] for j in jobs):raise RuntimeError('Active user job prevents restart')
    return docs


def deploy(stage=None):
    evidence=OUT/stage if stage else OUT
    tested=json.loads((evidence/'regression-final/selection.json').read_text())['source_sha256']
    execution=json.loads((evidence/'regression-final/execution.json').read_text())
    e2e=json.loads((evidence/'plugin-e2e-final/verification.json').read_text())
    if execution['exit_code'] or not execution['source_unchanged'] or not e2e['passed']:
        raise RuntimeError('Final software verification did not pass')
    if e2e['source_sha256']!={Path(n).name:h for n,h in tested.items()}:
        raise RuntimeError('E2E and regression did not test the same backend')
    if any(sha(ROOT/n)!=h for n,h in tested.items()):raise RuntimeError('Source changed after tests')
    before=documents()
    listeners=subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
    if len(listeners)!=1:raise RuntimeError('Expected exactly one loopback MVP')
    pid=int(listeners[0]);command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    if not command.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'):
        raise RuntimeError('Unknown process; no signal sent')
    cwd=subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True)
    if '\nn'+str(ROOT)+'\n' not in cwd:raise RuntimeError('MVP belongs to another workspace')
    (evidence/'deployment-before.json').write_text(json.dumps(dict(pid=pid,project_hashes=before),indent=2)+'\n')
    if documents()!=before:raise RuntimeError('User project changed before graceful restart')
    os.kill(pid,signal.SIGTERM)
    for _ in range(100):
        try:os.kill(pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    else:raise RuntimeError('Old backend did not stop gracefully; no force kill used')
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1')
    with (evidence/'live-api.log').open('ab') as log:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app',
            '--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,
            stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    for _ in range(150):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/openapi.json',timeout=2) as response:schema=json.load(response)
            paths=schema['paths'];assert '/api/penb/questions-schema' in paths
            assert '/api/projects/{project_id}/penb/input-review/accept' in paths
            assert '/api/projects/{project_id}/penb/input-review/preview' in paths
            if e2e.get('zone_coupling')=='annex_d_previous_surface':
                coupling_schemas=[item for item in schema['components']['schemas'].values() if 'zone_coupling' in item.get('properties',{})]
                assert len(coupling_schemas)==1
                assert 'annex_d_previous_surface' in coupling_schemas[0]['properties']['zone_coupling']['enum']
            break
        except Exception:
            if child.poll() is not None:raise RuntimeError('New backend stopped; inspect log')
            time.sleep(.2)
    else:raise RuntimeError('New backend did not become ready')
    if documents()!=before:raise RuntimeError('User project documents changed during restart')
    report=dict(previous_pid=pid,pid=child.pid,project_documents_unchanged=True,active_jobs=0,
        source_identity_verified=True,installed_plugin_version=e2e['version'],new_http_routes_live=True,
        evidence_stage=stage,complete_unsigned_penb=False,can_issue=False)
    (evidence/'deployment.json').write_text(json.dumps(report,indent=2)+'\n')
    if stage:(OUT/'deployment.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--stage',choices=['d2-release'])
    args=parser.parse_args();deploy(args.stage)
