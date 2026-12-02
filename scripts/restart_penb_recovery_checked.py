"""Deploy the verified recovery kernel only to this idle local MVP instance."""
import hashlib,json,os,signal,sqlite3,subprocess,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def documents():
 with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
  docs={i:hashlib.sha256(d.encode()).hexdigest() for i,d in c.execute('select id,document from projects')}
  jobs=[json.loads(d) for d, in c.execute('select document from jobs')]
 if any(j['status'] in ['queued','running'] for j in jobs):raise RuntimeError('Active job prevents restart')
 return docs

def run():
 source=json.loads((OUT/'regression-current/selection.json').read_text())['source_sha256']
 if any(sha(ROOT/n)!=h for n,h in source.items()):raise RuntimeError('Source changed since complete software regression')
 regression=json.loads((OUT/'regression-current/execution.json').read_text())
 if regression['exit_code'] or not regression['source_unchanged']:raise RuntimeError('Incomplete regression')
 e2e=json.loads((OUT/'http-mcp-e2e-current-2/verification.json').read_text())
 if len(e2e['checks'])!=64 or not all(c['passed'] for c in e2e['checks']):raise RuntimeError('Incomplete HTTP/MCP E2E')
 frozen=OUT/'http-mcp-e2e-current-2/frozen-engine'
 if any((frozen/n).read_bytes()!=(ROOT/n).read_bytes() for n in source):raise RuntimeError('E2E was on another backend')
 before=documents()
 pids=subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
 if len(pids)!=1:raise RuntimeError('Expected exactly one server')
 pid=int(pids[0]);command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
 if not command.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'):raise RuntimeError('Unexpected server command')
 cwd=subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True)
 if '\nn'+str(ROOT)+'\n' not in cwd:raise RuntimeError('Server belongs to another workspace')
 (OUT/'deployment-before.json').write_text(json.dumps(dict(pid=pid,project_document_hashes=before),indent=2)+'\n')
 # Recheck immediately before the graceful signal; no force kill or job cancellation.
 if documents()!=before:raise RuntimeError('Project state changed before restart')
 os.kill(pid,signal.SIGTERM)
 for _ in range(80):
  try:os.kill(pid,0)
  except ProcessLookupError:break
  time.sleep(.1)
 else:raise RuntimeError('Old backend did not stop gracefully')
 env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1')
 with (OUT/'live-api.log').open('ab') as log:
  child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
 for _ in range(100):
  try:
   with urllib.request.urlopen('http://127.0.0.1:8765/openapi.json',timeout=2) as r:s=json.load(r)['components']['schemas']
   assert 'HeatRecovery' in s and 'mechanical_airflow_m3_h' in s['BuildingHour']['properties']
   # Several modules legitimately export a Zone model; OpenAPI qualifies
   # duplicate names rather than reserving an unqualified "Zone" for ours.
   assert any('ventilation_heat_recovery' in v.get('properties',{}) for v in s.values())
   break
  except Exception:
   if child.poll() is not None:raise RuntimeError('New backend stopped')
   time.sleep(.2)
 else:raise RuntimeError('New backend did not become ready')
 if documents()!=before:raise RuntimeError('Project documents changed')
 report=dict(previous_pid=pid,pid=child.pid,project_documents_unchanged=True,active_jobs=0,
  regression_source_identity_verified=True,http_mcp_frozen_engine_identity_verified=True,
  explicit_recovery_schema_live=True,can_issue=False)
 (OUT/'deployment.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
if __name__=='__main__':run()
