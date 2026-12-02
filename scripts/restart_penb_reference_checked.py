"""Deploy the isolated-tested reference-capacity change to the idle local MVP.

The previous full regression is reused ONLY for byte-identical modules. The
sole changed calculation module is covered by new targeted tests and a fresh
HTTP/MCP/PDF/frozen-replay campaign; this is not normative PENB acceptance.
"""
import hashlib, json, os, signal, subprocess, time, urllib.request
from pathlib import Path
import xml.etree.ElementTree as ET
from restart_penb_recovery_checked import documents

ROOT=Path(__file__).resolve().parents[1]
OLD=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23'
OUT=ROOT/'artifacts/penb-sky-cause-2026-10-23'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def run():
    old=json.loads((OLD/'regression-current/selection.json').read_text())['source_sha256']
    changed=[n for n,h in old.items() if sha(ROOT/n)!=h]
    if changed!=['backend/penb_assessment_calc.py']:raise RuntimeError('Unexpected changed calculation modules: '+repr(changed))
    regression=json.loads((OLD/'regression-current/execution.json').read_text())
    if regression['exit_code'] or not regression['source_unchanged']:raise RuntimeError('Previous baseline failed')
    targeted=ET.parse(OUT/'current-targeted/regression.xml').getroot()
    selection=json.loads((OUT/'current-targeted/selection.json').read_text())
    if selection['historical_targets_executed'] or len(selection['excluded'])!=2:raise RuntimeError('Wrong current test scope')
    if len(targeted.findall('.//testcase'))!=49 or targeted.findall('.//failure') or targeted.findall('.//error'):raise RuntimeError('Targeted verification failed')
    e2e=json.loads((OUT/'http-mcp-e2e/verification.json').read_text())
    if len(e2e['checks'])!=64 or not all(c['passed'] for c in e2e['checks']):raise RuntimeError('Fresh E2E incomplete')
    frozen=OUT/'http-mcp-e2e/frozen-engine'
    for name in old:
        if (frozen/name).read_bytes()!=(ROOT/name).read_bytes():raise RuntimeError('E2E was on different source: '+name)
    before=documents()
    pids=subprocess.check_output(['lsof','-nP','-t','-iTCP:8765','-sTCP:LISTEN'],text=True).split()
    if len(pids)!=1:raise RuntimeError('Expected one local MVP listener')
    pid=int(pids[0]);command=subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    if not command.endswith('-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'):raise RuntimeError('Unexpected listener')
    cwd=subprocess.check_output(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],text=True)
    if '\nn'+str(ROOT)+'\n' not in cwd:raise RuntimeError('Different workspace')
    if documents()!=before:raise RuntimeError('Project changed before graceful restart')
    os.kill(pid,signal.SIGTERM)
    for _ in range(80):
        try:os.kill(pid,0)
        except ProcessLookupError:break
        time.sleep(.1)
    else:raise RuntimeError('MVP did not stop gracefully')
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1')
    with (OUT/'live-api.log').open('ab') as log:
        child=subprocess.Popen([str(ROOT/'.venv/bin/python'),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8765','--no-access-log'],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    for _ in range(100):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8765/api/status',timeout=2) as response:
                if response.status==200:break
        except Exception:
            if child.poll() is not None:raise RuntimeError('New MVP stopped')
            time.sleep(.2)
    else:raise RuntimeError('MVP not ready')
    if documents()!=before:raise RuntimeError('Project documents changed')
    result=dict(previous_pid=pid,pid=child.pid,changed_calculation_modules=changed,
        project_documents_unchanged=True,active_jobs=0,incremental_targeted_tests=49,fresh_http_mcp_checks=64,
        previous_regression_only_reused_for_unchanged_modules=True,
        current_source_sha256={n:sha(ROOT/n) for n in old},can_issue=False)
    (OUT/'deployment.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='current_source_sha256'}))

if __name__=='__main__':run()
