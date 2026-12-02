"""Reload this verified idle localhost API; preserve all saved projects."""
import hashlib,json,os,signal,sqlite3,subprocess,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/brno-hala-oprava-2026-10-22'
def state():
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        docs={i:hashlib.sha256(d.encode()).hexdigest() for i,d in c.execute('select id,document from projects')}
        jobs=[json.loads(d) for d, in c.execute('select document from jobs')]
    if any(j['status'] in ('queued','running') for j in jobs):raise RuntimeError('Active job prevents restart')
    return docs
def run():
    before=state();pids=subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
    if len(pids)!=1:raise RuntimeError('A unique backend is required')
    pid=int(pids[0]);cmd=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    if not cmd.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'):raise RuntimeError('Foreign process; no signal sent')
    if '\nn'+str(ROOT)+'\n' not in subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True):raise RuntimeError('Foreign workspace; no signal sent')
    os.kill(pid,signal.SIGTERM)
    for _ in range(100):
        try:os.kill(pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    else:raise RuntimeError('Graceful stop failed; no force kill')
    env=dict(os.environ)
    for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:env[key]='1'
    with (ROOT/'data/logs/drawing-workflow-api.log').open('ab') as log:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    for _ in range(100):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/api/reconstruction/schema',timeout=2) as response:schema=json.load(response)
            assert 'stairs' in schema['recipe']['properties'] and 'floor_reviews' in schema['recipe']['properties']
            break
        except Exception:
            if child.poll() is not None:raise RuntimeError('New backend stopped; inspect log')
            time.sleep(.2)
    else:raise RuntimeError('Backend did not become ready')
    assert state()==before,'Project data changed during restart'
    result=dict(old_pid=pid,pid=child.pid,project_documents_unchanged=True,project_document_hashes=before,active_jobs=0)
    (OUT/'deployment.json').write_text(json.dumps(result,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='project_document_hashes'}))
if __name__=='__main__':run()
