"""Download and verify an offline reconstruction bundle from the local MVP."""
import argparse,json,subprocess,sys,zipfile
from pathlib import Path
import httpx
import ifcopenshell,ifcopenshell.validate

p=argparse.ArgumentParser();p.add_argument('--project',required=True);args=p.parse_args();root=Path(__file__).resolve().parents[1]
with httpx.Client(timeout=120) as c:
    r=c.get(f'http://127.0.0.1:8765/api/projects/{args.project}/building/replay');r.raise_for_status()
    bundle=root/'artifacts/oct15-replay.zip';bundle.write_bytes(r.content)
extracted=root/'artifacts/oct15-replay-bundle';extracted.mkdir(exist_ok=True)
with zipfile.ZipFile(bundle) as z:
    if any(not (extracted/name).resolve().is_relative_to(extracted.resolve()) for name in z.namelist()):raise ValueError('Unsafe ZIP path')
    z.extractall(extracted)
output=root/'artifacts/oct15-reproduced';result=subprocess.run([sys.executable,str(extracted/'scripts/replay_building.py'),'--bundle',str(extracted),'--output',str(output)],capture_output=True,text=True)
if result.returncode:raise RuntimeError(result.stderr)
report=json.loads(result.stdout)
f=ifcopenshell.open(output/'building.ifc');logger=ifcopenshell.validate.json_logger();ifcopenshell.validate.validate(f,logger);assert not logger.statements,logger.statements
report['ifc_schema_errors']=0;report['bundle_bytes']=bundle.stat().st_size
(root/'artifacts/oct15-replay-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
