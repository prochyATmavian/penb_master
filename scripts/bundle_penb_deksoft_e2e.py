"""Freeze the whole-chain audit; an expected negative verdict must replay too."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'artifacts/penb-deksoft-e2e-2026-10-22'
DATA = ROOT/'validation/penb/deksoft-e2e-2026-10-22'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    original_archives = {
        'artifacts/penb-deksoft-ground-bridges-2026-10-22/replay.zip':
            '5be9bb672b2ecac464d94e4dd0196c54ea52d09db32fb8e84159721db5bc9b5c',
        'artifacts/penb-deksoft-ventilation-2026-10-21/replay.zip':
            'fd0d88919f840fdc5c1e2cbc8e484cbf8b5026508499b51241b9a29565b854d8'}
    for name, expected in original_archives.items():
        assert digest((ROOT/name).read_bytes()) == expected, name
    code = 'scripts/validate_penb_deksoft_e2e.py'
    first = subprocess.run([sys.executable, code], cwd=ROOT, capture_output=True, text=True)
    assert first.returncode == 2, first.stderr
    payload = {}
    # Use the engine actually exercised by the API/worker/PDF/replay test.
    engine = OUT/'current-product-e2e/engine.zip'
    assert digest(engine.read_bytes()) == 'c67b5ab96a75d95f721fabe5034fe97f40e4915d624a5ceed008ce6d6b528309'
    with zipfile.ZipFile(engine) as z:
        payload.update((n,z.read(n)) for n in z.namelist() if n.startswith('backend/'))
    changed = [n for n,b in payload.items() if (ROOT/n).read_bytes() != b]
    assert set(changed) <= {'backend/app.py','backend/roof_geometry.py'}, changed
    scripts = ['validate_penb_deksoft_live.py','validate_penb_deksoft_independent.py',
        'validate_penb_deksoft_airflow.py','validate_penb_deksoft_infiltration_controls.py',
        'validate_penb_deksoft_ventilation.py','validate_penb_deksoft_ground_boundaries.py',
        'validate_penb_deksoft_e2e.py','bundle_penb_deksoft_e2e.py','validate_penb_public_benchmarks.py']
    files = {ROOT/'scripts'/name for name in scripts}
    for folder in ['deksoft-live-2026-10-21','deksoft-rd1-independent-2026-10-21',
            'deksoft-rd1-access-restored-2026-10-21','deksoft-infiltration-controls-2026-10-21',
            'deksoft-ventilation-2026-10-21','deksoft-ground-bridges-2026-10-22','deksoft-e2e-2026-10-22']:
        files.update(p for p in (ROOT/'validation/penb'/folder).rglob('*') if p.is_file())
    files.update(p for p in OUT.rglob('*') if p.is_file() and p.name not in
        ['replay-receipt.json'] and p != OUT/'replay.zip')
    files.update(ROOT/'tests'/n for n in ['test_penb_deksoft_e2e.py','test_penb_public_benchmarks.py',
        'test_penb_standards_review.py'])
    files.update([ROOT/'requirements.txt', ROOT/'docs/penb-implementation-plan.md'])
    for p in files:
        payload[str(p.relative_to(ROOT))] = p.read_bytes()
    for name, data in payload.items():
        if name.startswith('validation/penb/deksoft-') and name.endswith(('.json','.txt','.html')):
            assert not re.search(rb'(?:access_key|authorization|password)\s*[=:]\s*[A-Za-z0-9+/]{16}',data,re.I), name
    manifest = {n:digest(b) for n,b in sorted(payload.items())}
    archive = OUT/'replay.zip'
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,data in sorted(payload.items()):
            z.writestr(name,data)
        z.writestr('replay-file-sha256.json',json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
        z.writestr('README-replay.txt',
            'Install requirements.txt in an isolated Python environment.\n'
            'Run python scripts/validate_penb_deksoft_e2e.py. EXPECT EXIT CODE 2.\n'
            'Exit 2 preserves the unsupported complete monthly product path, not a broken report.\n'
            'Run python -m pytest -q tests/test_penb_deksoft_e2e.py (seven guards).\n'
            'The 641-test suite logs are records; this bundle is not a full checkout with every fixture.\n'
            'backend/ is exactly the current-product-e2e/engine.zip snapshot actually exercised by the product test.\n'
            'No credentials, full protected standards or original project database are included. can_issue=false.\n')
    with tempfile.TemporaryDirectory(prefix='penb-whole-chain-replay-') as tmp:
        base=Path(tmp)
        with zipfile.ZipFile(archive) as z:
            z.extractall(base)
        for name,expected in manifest.items():
            assert digest((base/name).read_bytes()) == expected,name
        replay=subprocess.run([sys.executable,code],cwd=base,capture_output=True,text=True)
        assert replay.returncode == 2,replay.stderr
        rel='artifacts/penb-deksoft-e2e-2026-10-22/verification.json'
        assert (base/rel).read_bytes()==(ROOT/rel).read_bytes(),'Nonidentical audit replay'
        guards=subprocess.run([sys.executable,'-m','pytest','-q','tests/test_penb_deksoft_e2e.py'],
            cwd=base,capture_output=True,text=True)
        assert guards.returncode == 0,guards.stdout+guards.stderr
        previous=subprocess.run([sys.executable,'-c',
            'from scripts import validate_penb_deksoft_ventilation as v; '
            'from scripts import validate_penb_deksoft_independent as i; '
            'from scripts import validate_penb_deksoft_ground_boundaries as g; '
            'assert v.run()["summary"]==dict(pass_count=600,checks_count=600,fail_count=0); '
            'assert all(c["strict_status"]=="pass" for c in i.run()["checks"]); '
            'r=g.run(); assert r["summary"]["pass_count"]==576; print("Preserved components")'],
            cwd=base,capture_output=True,text=True)
        assert previous.returncode == 0,previous.stdout+previous.stderr
    for name,expected in original_archives.items():
        assert digest((ROOT/name).read_bytes()) == expected,name
    receipt=dict(bundle='replay.zip',sha256=digest(archive.read_bytes()),bytes=archive.stat().st_size,
        files=len(payload)+2,isolated_file_hashes_verified=True,isolated_verification_byte_identical=True,
        expected_and_actual_audit_exit_code=2,isolated_guard_tests_passed=7,
        previous_600_77_and_576_preserved=True,backend_from_tested_product_engine=True,
        later_workspace_differences_excluded=changed,previous_archives_unchanged=original_archives,
        protected_full_standards_included=False,credentials_included=False,original_project_database_included=False,
        full_czech_penb_validated=False,can_issue=False)
    (OUT/'replay-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(receipt,ensure_ascii=False))


if __name__=='__main__':
    main()
