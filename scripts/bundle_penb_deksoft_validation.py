"""Freeze the two partial RD1 replays; never include project DB or standards."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-deksoft-independent-2026-10-21'


def main():
    paths=list((ROOT/'backend').glob('*.py'))
    paths+=[ROOT/'scripts'/name for name in ['validate_penb_deksoft_live.py',
        'validate_penb_deksoft_independent.py','validate_penb_deksoft_airflow.py']]
    for d in ['validation/penb/deksoft-live-2026-10-21','validation/penb/deksoft-rd1-independent-2026-10-21']:
        paths += [p for p in (ROOT/d).iterdir() if p.is_file()]
    paths += [OUT/name for name in ['verification.json','airflow-diagnostic.json','index.html','airflow.html','qa-summary.json',
        'pressure-altitude-request.json','pressure-altitude-mcp.json','steady-ground-mcp-current.json','airflow-reference-before-after.json']]
    paths += [ROOT/'requirements.txt']
    hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))}
    manifest=dict(version='deksoft-rd1-partial-replay-1',files=hashes,
        commands=['python scripts/validate_penb_deksoft_independent.py','python scripts/validate_penb_deksoft_airflow.py'],
        expected=dict(independent_components=dict(pass_count=77),pressure_diagnostic=dict(pass_count=3,fail_count=45)),
        scope='Partial source-input chains and an explicitly unaccepted pressure diagnostic; no complete actual/reference PENB',
        protected_full_standards_included=False,project_database_included=False,can_issue=False)
    bundle=OUT/'replay.zip'
    with zipfile.ZipFile(bundle,'w',zipfile.ZIP_DEFLATED) as z:
        for name,digest in hashes.items():
            data=(ROOT/name).read_bytes()
            if hashlib.sha256(data).hexdigest()!=digest:raise RuntimeError('Source changed while freezing: '+name)
            z.writestr(name,data)
        z.writestr('replay-manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    with tempfile.TemporaryDirectory(prefix='deksoft-rd1-replay-') as tmp:
        base=Path(tmp)
        with zipfile.ZipFile(bundle) as z:z.extractall(base)
        for name,digest in hashes.items():
            if hashlib.sha256((base/name).read_bytes()).hexdigest()!=digest:raise RuntimeError('Bundle hash mismatch: '+name)
        for command in manifest['commands']:
            subprocess.run([sys.executable,*command.split()[1:]],cwd=base,check=True,capture_output=True,text=True)
        for name in ['verification.json','airflow-diagnostic.json']:
            actual=json.loads((base/'artifacts/penb-deksoft-independent-2026-10-21'/name).read_text())
            expected=json.loads((OUT/name).read_text())
            if actual!=expected:raise RuntimeError('Replay changed recorded data: '+name)
    receipt=dict(bundle=bundle.name,sha256=hashlib.sha256(bundle.read_bytes()).hexdigest(),bytes=bundle.stat().st_size,
        files=len(hashes),isolated_unpack_hashes_verified=True,both_replays_exactly_reproduced=True,
        protected_full_standards_included=False,project_database_included=False,can_issue=False)
    (OUT/'replay-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt))


if __name__=='__main__':main()
