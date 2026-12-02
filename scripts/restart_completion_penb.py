"""Deploy current changes only to the recorded loopback backend."""
import hashlib,json,os,signal,sqlite3,subprocess,time,urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-completion-3-9'


def documents():
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        rows={i:hashlib.sha256(d.encode()).hexdigest() for i,d in c.execute('select id,document from projects')}
        jobs=[json.loads(d) for d, in c.execute('select document from jobs')]
    assert not any(j['status'] in ['queued','running'] for j in jobs),'An active job prevents restart'
    assert rows==json.loads((OUT/'baseline.json').read_text())['project_documents']
    return rows


def restart():
    before=documents();record=OUT/'deployment.json'
    if not record.exists():record=ROOT/'artifacts/penb-foreign-methods/deployment.json'
    old=json.loads(record.read_text());pid=old['pid']
    assert subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()==[str(pid)]
    command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    assert command.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log')
    assert '\nn'+str(ROOT)+'\n' in subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True)
    os.kill(pid,signal.SIGTERM)
    for _ in range(50):
        try:os.kill(pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    else:raise RuntimeError('Server did not stop gracefully; no force kill performed')
    env=dict(os.environ)
    for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:env[k]='1'
    log=ROOT/'data/logs/penb-current-api.log';log.parent.mkdir(exist_ok=True)
    with log.open('ab') as output:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=output,start_new_session=True)
    for _ in range(80):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/api/penb/assessment-schema',timeout=2) as r:body=json.load(r)
            assert 'ground_basements' in body['configuration']['properties']
            assert 'annex_d_iterated' in body['configuration']['properties']['zone_coupling']['enum']
            assert 'boiler' in body['configuration']['$defs']['Source']['properties']
            break
        except Exception:
            if child.poll() is not None:raise RuntimeError('Updated server stopped; inspect '+str(log))
            time.sleep(.2)
    else:raise RuntimeError('Updated server did not become ready')
    assert documents()==before
    result=dict(previous_pid=pid,pid=child.pid,log=str(log.relative_to(ROOT)),blas_threads=1,
        project_documents_unchanged=True,active_jobs=0,new_completion_methods_schema_verified=True,live_reference_verification_pending=True)
    (OUT/'deployment.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':restart()
