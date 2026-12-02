"""Back up/restart the local PENB API once, or finish a pending proof.

This script does not create/edit project, revision or job content. A failed
post-start check leaves the server and its immediately recorded PID intact.
It never restores a database, force-kills an unrelated process or replaces
normative acceptance. Run only within the authorized local development task.
"""
import argparse,hashlib,json,os,re,signal,sqlite3,subprocess,sys,time,urllib.request
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
FOLDER=ROOT/'artifacts/penb-functional-continuation-2026-11-01'
PIDFILE=ROOT/'artifacts/penb-functional-execution-2026-11-01/live-server.pid'

def state(connection):
    out={}
    for table in ('projects','revisions','jobs'):
        h=hashlib.sha256();count=0
        for row in connection.execute('select * from '+table+' order by rowid'):h.update(repr(row).encode());count+=1
        out[table]=dict(count=count,content_sha256=h.hexdigest())
    return out

def read_database(path):return sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True)

def source_hashes():return {p.name:hashlib.sha256(p.read_bytes()).hexdigest()for p in sorted((ROOT/'backend').glob('*.py'))}

def verify_process(pid):
    command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True)
    if '-m uvicorn backend.app:app --host 127.0.0.1 --port 8765'not in command:raise ValueError('PID is not this local app server.')
    listeners=subprocess.check_output(['lsof','-t','-nP','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
    if listeners!=[str(pid)]:raise ValueError('The local listener does not match the authorized server PID.')

def get(path):
    with urllib.request.urlopen('http://127.0.0.1:8765'+path,timeout=15)as r:return json.load(r)

def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('label');parser.add_argument('--recover-pid',type=int);parser.add_argument('--existing-backup',type=Path);parser.add_argument('--require-schema-text',action='append',default=[])
    args=parser.parse_args()
    if not re.fullmatch('[a-z0-9-]{1,70}',args.label):raise ValueError('Use a bounded local checkpoint label.')
    if bool(args.recover_pid)!=(args.existing_backup is not None):raise ValueError('Recovery needs the already started PID and its existing SQLite backup.')
    os.chdir(ROOT);previous=int(PIDFILE.read_text());snapshot=source_hashes()
    checkpoint=FOLDER/f'runtime-{args.label}-checkpoint.json'
    current=read_database(ROOT/'data/projects.sqlite3')
    if any(json.loads(row[0]).get('status')in {'running','queued','pending'}for row in current.execute('select document from jobs')):raise ValueError('An actual job is running; do not restart or claim an idle proof.')
    before=state(current)
    if args.recover_pid:
        pid=args.recover_pid;verify_process(pid);backup=args.existing_backup.resolve()
        if not backup.is_file():raise ValueError('Missing pre-start backup; no proof can be fabricated.')
        saved=read_database(backup);stored=state(saved);saved.close()
        if before!=stored:raise ValueError('Live contents differ from the pre-start backup; investigate without overwriting either.')
        log=None
    else:
        verify_process(previous);stamp=datetime.now().strftime('%Y-%m-%d-%H%M%S')
        backup=ROOT/f'data/backups/before-{stamp}-{args.label}.sqlite3'
        if backup.exists():raise ValueError('Never overwrite an earlier backup.')
        destination=sqlite3.connect(backup);current.backup(destination);destination.close()
        os.kill(previous,signal.SIGTERM)
        for _ in range(50):
            listeners=subprocess.run(['lsof','-t','-nP','-iTCP:8765','-sTCP:LISTEN'],capture_output=True,text=True).stdout.split()
            if not listeners:break
            if listeners!=[str(previous)]:raise RuntimeError('A different listener appeared; do not launch or kill it.')
            time.sleep(.2)
        else:raise RuntimeError('Old server is still listening; no second listener is launched.')
        log=ROOT/f'data/logs/server-{stamp}-{args.label}.log'
        with log.open('ab')as stream:
            child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],stdout=stream,stderr=subprocess.STDOUT,start_new_session=True,cwd=ROOT)
        pid=child.pid
    current.close()
    receipt=dict(status='verification_pending',pid=pid,previous_pid=previous,local_address='127.0.0.1:8765',sqlite_backup=str(backup),log=str(log)if log else None,
        recovered_without_second_restart=bool(args.recover_pid),active_jobs_before=0,before_database=before,source_sha256=snapshot)
    # Save on spawn/recovery BEFORE post-start checks, so failures are resumable.
    PIDFILE.write_text(str(pid)+'\n');save(checkpoint,receipt)
    try:
        for _ in range(100):
            os.kill(pid,0)
            try:pipeline=get('/api/penb/pipeline/schema');break
            except Exception:time.sleep(.2)
        else:raise RuntimeError('API not ready; preserve PID/log/backup and investigate.')
        verify_process(pid);source=json.dumps(pipeline['request'])
        for feature in ['normative_generation_loss','fan_operating_control','EN16798-5-1-source-owned-fan-product-Eq72-75-v1',*args.require_schema_text]:
            if feature not in source:raise ValueError('Missing current SOURCE input schema: '+feature)
        if 'own-temperature conductance'not in pipeline['coverage']['detailed_leaky_AHU']:raise ValueError('Missing current native feedback capability.')
        inventory=get('/api/penb/functional-inventory');extended=get('/api/penb/extended-methods')
        if 'central_unit_treatment'not in extended['operations']:raise ValueError('Missing retained pure component interface.')
        sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
        from test_penb_unit_treatment import request
        payload=json.dumps(dict(operation='central_unit_treatment',payload=request())).encode()
        req=urllib.request.Request('http://127.0.0.1:8765/api/penb/extended-methods/calculate',data=payload,headers={'Content-Type':'application/json'},method='POST')
        with urllib.request.urlopen(req,timeout=15)as response:component=json.load(response)
        if abs(component['served_heating_kwh']-1.204*47*.000279*10)>1e-12 or abs(component['air_side_first_law_residual_kwh'])>1e-12:raise ValueError('Retained pure component live result changed.')
        current=read_database(ROOT/'data/projects.sqlite3');after=state(current);current.close()
        if before!=after or source_hashes()!=snapshot:raise ValueError('Data/source changed during proof; do not certify the checkpoint.')
        receipt.update(status='verified',after_database=after,user_project_revision_job_contents_unchanged=True,
            schema_features_verified=['normative_generation_loss','fan_operating_control','source-owned-product-functions72-75','implicit-own-temperature-M2-feedback',*args.require_schema_text],
            functional_inventory_complete=inventory['implementation_complete'],whole_PENB_accepted=False,independent_method_accepted=False,retained_pure_component_verified=True)
        save(FOLDER/f'{args.label}-live-unit-component.json',component)
    except Exception as error:
        receipt.update(status='verification_failed_server_retained',error_type=type(error).__name__,error=str(error));save(checkpoint,receipt);raise
    save(checkpoint,receipt);print(json.dumps({k:v for k,v in receipt.items()if k!='source_sha256'},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
