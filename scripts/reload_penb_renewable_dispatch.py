"""One idle loopback reload, verified immutable user projects/revisions/jobs."""
import argparse,hashlib,json,os,signal,sqlite3,subprocess,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-renewable-parity-2026-11-12'

def db_state(c):
    result={}
    for t in ('projects','revisions','jobs'):
        rows=c.execute('select * from '+t+' order by rowid').fetchall()
        result[t]=dict(count=len(rows),sha256=hashlib.sha256(repr(rows).encode()).hexdigest())
    return result

def http(path,body=None):
    data=None if body is None else json.dumps(body).encode()
    request=urllib.request.Request('http://127.0.0.1:8765'+path,data=data,
        headers={'Content-Type':'application/json'}if data else {})
    with urllib.request.urlopen(request,timeout=15)as r:return json.load(r)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--expected-pid',type=int,required=True)
    parser.add_argument('--evidence-directory',type=Path,default=OUT)
    args=parser.parse_args();pid=args.expected_pid
    evidence=args.evidence_directory;evidence.mkdir(parents=True,exist_ok=True)
    listeners=subprocess.check_output(['lsof','-t','-nP','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
    assert listeners==[str(pid)],'Unexpected listener; do not stop it.'
    command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True)
    assert '-m uvicorn backend.app:app --host 127.0.0.1 --port 8765'in command
    cwd=subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True)
    assert '\nn'+str(ROOT)+'\n'in cwd,'Different workspace; do not stop it.'
    c=sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True)
    assert not any(json.loads(d).get('status')in ('queued','running','pending')for d, in c.execute('select document from jobs'))
    before=db_state(c);stamp=time.strftime('%Y%m%d-%H%M%S')
    backup=evidence/f'before-reload-{stamp}.sqlite3'
    destination=sqlite3.connect(backup);c.backup(destination);destination.close();c.close()
    os.kill(pid,signal.SIGTERM)
    for _ in range(50):
        if not subprocess.run(['lsof','-t','-nP','-iTCP:8765','-sTCP:LISTEN'],capture_output=True,text=True).stdout.strip():break
        time.sleep(.2)
    else:raise RuntimeError('Server still listening; no forced kill or duplicate launch.')
    log=ROOT/'data/logs/renewable-dispatch-api.log'
    with log.open('ab')as stream:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],
            cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=stream,start_new_session=True)
    receipt=dict(status='started_checks_pending',previous_pid=pid,pid=child.pid,backup=str(backup),before=before)
    output=evidence/'live-api.json';output.write_text(json.dumps(receipt,indent=2)+'\n')
    for _ in range(100):
        try:contract=http('/api/penb/accounting/renewable-dispatch/contract');break
        except Exception:
            if child.poll()is not None:raise RuntimeError('New server exited; inspect '+str(log))
            time.sleep(.2)
    else:raise RuntimeError('API not ready; new PID and backup retained.')
    assert contract['project_field']=='renewable_hub'
    assert 'native_CHP_producer_id'in contract['project_schema']['properties']
    assert 'heat_service_priority'in contract['component_schema']['$defs']['Producer']['properties']
    basis=dict(title='Synthetic live one-hour energy conservation',edition='2026-11-12',locator='198 = 70 + 30 + 98 kWh',sha256='a'*64)
    body=dict(source_basis=basis,producers=[dict(id='PV',kind='pv',source_basis=basis,electricity_kwh=[198.],
        electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,available_heat_kwh=[0.],
        electricity_resource_factor=0.,heat_resource_factor=0.)],electricity_priority=['PV'],heat_priority=['PV'],
        electrical_loads_kwh={'lighting':[70.]},non_epb_load_kwh=[30.])
    result=http('/api/penb/accounting/renewable-dispatch',body)
    assert result['grid_export_kwh']==98.
    c=sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True);after=db_state(c);c.close()
    assert before==after,'User records changed; preserve both evidence states.'
    receipt.update(status='verified',after=after,user_project_revision_job_contents_unchanged=True,
        one_hour_live_export_kwh=98.,current_schema_verified=True,whole_PENB_accepted=False)
    output.write_text(json.dumps(receipt,indent=2)+'\n')
    (ROOT/'artifacts/penb-functional-execution-2026-11-01/live-server.pid').write_text(str(child.pid)+'\n')
    print(json.dumps(receipt,indent=2))
if __name__=='__main__':main()
