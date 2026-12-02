"""Freeze and independently replay the controlled RD1 compatibility benchmark."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/penb-deksoft-infiltration-2026-10-21'
OLD = ROOT / 'artifacts/penb-deksoft-independent-2026-10-21'


def main():
    paths = list((ROOT / 'backend').glob('*.py'))
    paths += [ROOT / 'scripts' / name for name in [
        'validate_penb_deksoft_live.py', 'validate_penb_deksoft_independent.py',
        'validate_penb_deksoft_airflow.py', 'validate_penb_deksoft_infiltration_controls.py',
        'bundle_penb_deksoft_infiltration.py']]
    for name in ['deksoft-live-2026-10-21', 'deksoft-rd1-independent-2026-10-21',
            'deksoft-rd1-access-restored-2026-10-21', 'deksoft-infiltration-controls-2026-10-21']:
        paths += [p for p in (ROOT / 'validation/penb' / name).iterdir() if p.is_file()]
    paths += [OUT / name for name in ['verification.json', 'index.html', 'mcp-receipts.json',
        'reference-before-after.json', 'qa-summary.json', 'restored-deksoft.png']]
    paths += [OLD / name for name in ['verification.json', 'index.html', 'airflow.html', 'airflow-diagnostic.json']]
    paths += [ROOT / 'tests/test_penb_deksoft_infiltration_controls.py', ROOT / 'requirements.txt']
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))}
    manifest = dict(version='deksoft-rd1-infiltration-controls-1', files=hashes,
        expected=dict(original_rd1_pass=48, prospective_holdout_pass=48, all_controls_pass=239,
            all_controls_checks=240, strict_control_failures_retained=1, independent_components_pass=77),
        scope='RD1 pressure/flow vendor input translation and prior independent components; not complete PENB',
        protected_full_standards_included=False, project_database_included=False, can_issue=False)
    bundle = OUT / 'replay.zip'
    with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, digest in hashes.items():
            data = (ROOT / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError('Source changed during archive: ' + name)
            z.writestr(name, data)
        z.writestr('replay-manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    with tempfile.TemporaryDirectory(prefix='deksoft-infiltration-replay-') as tmp:
        base = Path(tmp)
        with zipfile.ZipFile(bundle) as z:
            z.extractall(base)
        for name, digest in hashes.items():
            if hashlib.sha256((base / name).read_bytes()).hexdigest() != digest:
                raise RuntimeError('Bundle hash mismatch: ' + name)
        for script in ['validate_penb_deksoft_independent.py', 'validate_penb_deksoft_infiltration_controls.py']:
            subprocess.run([sys.executable, 'scripts/' + script], cwd=base, check=True, capture_output=True, text=True)
        for folder in [OLD, OUT]:
            relative = folder.relative_to(ROOT) / 'verification.json'
            if json.loads((base / relative).read_text()) != json.loads((ROOT / relative).read_text()):
                raise RuntimeError('Isolated replay differs: ' + str(relative))
    receipt = dict(bundle=bundle.name, sha256=hashlib.sha256(bundle.read_bytes()).hexdigest(),
        bytes=bundle.stat().st_size, files=len(hashes), isolated_hashes_verified=True,
        both_replays_exactly_reproduced=True, previous_archive_replaced=False,
        protected_full_standards_included=False, project_database_included=False, can_issue=False)
    (OUT / 'replay-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
