"""Launch only the configured local RE:BUILD runtime; never emit logs on MCP stdout."""
import argparse,json,os,subprocess,sys,time,urllib.request,urllib.error
from pathlib import Path
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parents[1]


def configuration():
    raw=json.loads((ROOT/'runtime.json').read_text())
    workspace=Path(os.environ.get('REBUILD_WORKSPACE') or raw['workspace']).expanduser().resolve()
    # Keep the venv executable path: resolving its symlink would bypass the
    # virtual environment and lose the installed MCP dependencies.
    python=Path(os.environ.get('REBUILD_PYTHON') or str(workspace/'.venv/bin/python')).expanduser().absolute()
    api=(os.environ.get('REBUILD_API') or raw.get('api','http://127.0.0.1:8765')).rstrip('/')
    u=urlparse(api)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost','::1') or u.username or u.password or u.path or u.query or u.fragment:raise ValueError('RE:BUILD plugin používá pouze lokální HTTP API bez přihlašovacích údajů v URL.')
    if not python.is_file() or not (workspace/'backend/app.py').is_file():raise ValueError('Nenalezený RE:BUILD workspace/runtime. Nastavte runtime.json nebo REBUILD_WORKSPACE a spusťte setup.sh aplikace.')
    check=subprocess.run([str(python),'-c','import mcp,httpx'],capture_output=True,timeout=10)
    if check.returncode:raise ValueError('Python runtime nemá knihovny mcp/httpx; použijte .venv aplikace RE:BUILD.')
    return workspace,python,api,raw


def status(api):
    try:
        with urllib.request.urlopen(api+'/api/status',timeout=12) as r:body=json.load(r)
    except urllib.error.URLError:return None
    if body.get('mode')!='local-no-sunio-database':raise ValueError('Na zvoleném portu neodpovídá očekávaná lokální aplikace RE:BUILD.')
    with urllib.request.urlopen(api+'/openapi.json',timeout=12) as r:schema=json.load(r)
    required={'/api/projects/{project_id}/building-fusion','/api/projects/{project_id}/building-fusion/schema','/api/projects/{project_id}/building-fusion/preview','/api/projects/{project_id}/building-fusion/apply','/api/projects/{project_id}/scan-stairs/schema','/api/projects/{project_id}/scan-stairs/preview','/api/projects/{project_id}/scan-stairs/apply','/api/projects/{project_id}/scan-thermal/schema','/api/projects/{project_id}/scan-thermal/preview','/api/projects/{project_id}/scan-thermal/apply','/api/projects/{project_id}/scan-assembly/opening-fit','/api/projects/{project_id}/scan-assembly/openings','/api/projects/{project_id}/scan-assembly/layout-candidates','/api/projects/{project_id}/scan-assembly','/api/projects/{project_id}/scan-assembly/preview','/api/projects/{project_id}/scan-assembly/apply','/api/projects/{project_id}/energy-export/prepare-runtime','/api/projects/{project_id}/energy-export/solver-options','/api/jobs/{job_id}/solver-diagnostics','/api/jobs/{job_id}/cancel','/api/projects/{project_id}/workflow','/api/projects/{project_id}/description','/api/projects/{project_id}/weather-selection','/api/projects/{project_id}/plan-repair','/api/projects/{project_id}/simulate-model-test',
              '/api/projects/{project_id}/energy-export/preview','/api/projects/{project_id}/energy-export/prepare','/api/projects/{project_id}/energy-export/check','/api/reconstruction/schema','/api/projects/{project_id}/reconstruction-report','/api/projects/{project_id}/building/document-recipe/apply'}
    required.update({'/api/projects/{project_id}/model-feedback','/api/projects/{project_id}/model-feedback/{feedback_id}/review','/api/projects/{project_id}/model-feedback/{feedback_id}/run'})
    required.update({'/api/penb/requirements','/api/penb/schema','/api/projects/{project_id}/penb','/api/projects/{project_id}/penb/inputs','/api/projects/{project_id}/penb/prepare','/api/projects/{project_id}/penb/artifacts','/api/projects/{project_id}/penb/calculation'})
    required.update({'/api/penb/workflow-schema','/api/projects/{project_id}/penb/workflow','/api/projects/{project_id}/penb/assessment/preview'})
    required.update({'/api/penb/alternative','/api/penb/ground/slab','/api/penb/ground/basement','/api/penb/ground/slab-allocation','/api/penb/solar/perez','/api/penb/systems/heating-circuit','/api/penb/systems/boiler','/api/penb/heat-pump/continuous'})
    required.update({'/api/projects/{project_id}/building/quality-gate','/api/projects/{project_id}/building/drawing-audit','/api/projects/{project_id}/building/plan-comparison/{sheet_id}'})
    required.update({'/api/projects/{project_id}/source-data','/api/projects/{project_id}/source-data/preview','/api/projects/{project_id}/source-data/apply'})
    required.update({'/api/projects/{project_id}/building/opening-repair','/api/projects/{project_id}/building/opening-repair/preview','/api/projects/{project_id}/building/opening-repair/apply'})
    required.add('/api/projects/{project_id}/building/material-audit')
    required.update({'/api/penb/alternative-studies/schema','/api/projects/{project_id}/penb/alternative-studies','/api/projects/{project_id}/penb/alternative-studies/preview'})
    required.update({'/api/penb/alternative-studies/calculation-schema','/api/projects/{project_id}/penb/alternative-studies/calculation-preview','/api/projects/{project_id}/penb/alternative-studies/run','/api/projects/{project_id}/penb/alternative-studies/runs','/api/projects/{project_id}/penb/alternative-studies/files/{job_id}/{filename}'})
    required.update({'/api/penb/h-document/schema','/api/projects/{project_id}/penb/h-document/source-inputs','/api/projects/{project_id}/penb/h-document/recommendation-preview'})
    required.update({'/api/drawing-workspace/schema','/api/projects/{project_id}/drawing-workspace','/api/projects/{project_id}/drawing-workspace/opening-preview','/api/projects/{project_id}/drawing-workspace/opening-apply'})
    required.update({'/api/projects/{project_id}/construction-inputs','/api/projects/{project_id}/construction-inputs/preview','/api/projects/{project_id}/construction-inputs/apply','/api/projects/{project_id}/construction-inputs/check'})
    if not required<=schema.get('paths',{}).keys():raise ValueError('Běžící API je starší. Restartujte RE:BUILD z aktuálního workspace; plugin nebude měnit cizí proces.')
    with urllib.request.urlopen(api+'/api/reconstruction/schema',timeout=12) as r:contract=json.load(r).get('quality_contract',{})
    if not supports_quality_contract(contract):
        raise ValueError('API nemá povinnou přejímku fyzické sestavy. Kontrolu nelze přeskočit; načtěte aktuální backend.')
    return body


def supports_quality_contract(contract):
    return contract.get('version')==3 and all(contract.get(k) for k in (
        'backend_blocks_physical_failures','backend_blocks_source_data_loss','backend_checks_spatial_sealing'))


def main(check_only=False):
    workspace,python,api,cfg=configuration();state=status(api)
    if not state and not check_only:
        if not cfg.get('auto_start_api',False):raise ValueError('Spusťte lokální RE:BUILD pomocí start.sh.')
        # Fixed application command, loopback only. No arbitrary command from a file.
        u=urlparse(api);port=u.port or 8765;logdir=workspace/'data/logs';logdir.mkdir(parents=True,exist_ok=True)
        with (logdir/'plugin-api.log').open('ab') as log:
            numerical_env=dict(os.environ)
            for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:numerical_env.setdefault(key,'1')
            child=subprocess.Popen([str(python),'-m','uvicorn','backend.app:app','--host','127.0.0.1','--port',str(port),'--no-access-log'],cwd=workspace,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True,env=numerical_env)
        for _ in range(40):
            state=status(api)
            if state:break
            if child.poll() is not None:raise ValueError('RE:BUILD se nespustil; diagnostika je v data/logs/plugin-api.log.')
            time.sleep(.25)
        if not state:raise ValueError('RE:BUILD API se neohlásilo včas; zkontrolujte lokální log.')
    if check_only:
        print(json.dumps(dict(runtime_ok=True,api_available=bool(state),workspace=str(workspace),api=api),ensure_ascii=False));return
    env=dict(os.environ,REBUILD_API=api)
    os.execve(str(python),[str(python),str(ROOT/'server/mcp_server.py')],env)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');args=p.parse_args()
    try:main(args.check)
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        print('RE:BUILD plugin: '+str(e),file=sys.stderr);sys.exit(1)
