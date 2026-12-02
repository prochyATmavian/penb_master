"""Reload this idle loopback app, preserving every project/revision/job row."""
import argparse, hashlib, json, os, signal, sqlite3, subprocess, time, urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def state(connection):
    result={}
    for table in ('projects','revisions','jobs'):
        digest=hashlib.sha256();count=0
        for row in connection.execute('select * from '+table+' order by rowid'):
            count+=1
            for value in row:
                encoded=(str(type(value).__name__)+':'+str(value)).encode()
                digest.update(str(len(encoded)).encode()+b':');digest.update(encoded)
        result[table]=dict(count=count,sha256=digest.hexdigest())
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--expected-pid',type=int,required=True)
    parser.add_argument('--evidence-directory',type=Path,required=True)
    parser.add_argument('--reuse-verified-backup',type=Path)
    args=parser.parse_args();pid=args.expected_pid;out=args.evidence_directory;out.mkdir(parents=True,exist_ok=True)
    assert subprocess.check_output(['lsof','-t','-nP','-iTCP:8765','-sTCP:LISTEN'],text=True).split()==[str(pid)],'Unexpected listener.'
    command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True)
    assert '-m uvicorn backend.app:app --host 127.0.0.1 --port 8765' in command,'Different server.'
    cwd=subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True)
    assert '\nn'+str(ROOT)+'\n' in cwd,'Different workspace.'
    c=sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True)
    assert not c.execute("select 1 from jobs where json_extract(document,'$.status') in ('queued','running','pending') limit 1").fetchone(),'Active job; do not restart.'
    before=state(c)
    if args.reuse_verified_backup:
        previous=json.loads(args.reuse_verified_backup.read_text())
        assert previous['status']=='verified' and previous['after']==before,'Previous verified data snapshot is no longer current.'
        backup=Path(previous['backup']);b=sqlite3.connect('file:'+str(backup)+'?mode=ro',uri=True)
        assert state(b)==before,'Backup does not contain the current rows.'
        b.close()
    else:
        backup=out/('before-reload-'+time.strftime('%Y%m%d-%H%M%S')+'.sqlite3')
        dest=sqlite3.connect(backup);c.backup(dest);dest.close()
    c.close()
    receipt=dict(status='backup_created',previous_pid=pid,backup=str(backup),before=before)
    report=out/'deployment.json';report.write_text(json.dumps(receipt,indent=2))
    os.kill(pid,signal.SIGTERM)
    for _ in range(50):
        if not subprocess.run(['lsof','-t','-nP','-iTCP:8765','-sTCP:LISTEN'],capture_output=True,text=True).stdout.strip():break
        time.sleep(.2)
    else:raise RuntimeError('Server did not stop; no forced kill or duplicate launch.')
    env=dict(os.environ);env.pop('_',None)
    log=ROOT/'data/logs/penb-intake-api.log';log.parent.mkdir(exist_ok=True,parents=True)
    with log.open('ab') as stream:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],
            cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=stream,start_new_session=True)
    receipt.update(status='started_checks_pending',pid=child.pid);report.write_text(json.dumps(receipt,indent=2))
    ready_by=time.monotonic()+180
    while time.monotonic()<ready_by:
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/openapi.json',timeout=5) as response:paths=json.load(response)['paths']
            break
        except Exception:
            if child.poll() is not None:raise RuntimeError('Reload failed; inspect '+str(log))
            time.sleep(.2)
    else:raise RuntimeError('API did not become ready; backup and process ID retained.')
    expected=['/api/projects/{project_id}/intake-flow/audit','/api/projects/{project_id}/intake-flow/audit/finish',
              '/api/projects/{project_id}/intake-flow/questions','/api/projects/{project_id}/intake-flow/answers',
              '/api/projects/{project_id}/intake-flow/audit/export','/api/projects/{project_id}/intake-flow/contract',
              '/api/projects/{project_id}/assets/{asset_id}/text-chunk']
    assert all(path in paths for path in expected),'New intake routes not loaded.'
    c=sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True);after=state(c);c.close()
    assert before==after,'Project/revision/job rows changed; preserve backup and receipt.'
    receipt.update(status='verified',after=after,user_data_unchanged=True,verified_routes=expected)
    report.write_text(json.dumps(receipt,indent=2))
    print(json.dumps({k:receipt[k] for k in ['status','pid','user_data_unchanged','verified_routes']},indent=2))


if __name__=='__main__':main()
