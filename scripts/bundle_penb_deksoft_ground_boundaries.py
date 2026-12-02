"""Freeze and independently replay the ground-boundary compatibility audit."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/penb-deksoft-ground-bridges-2026-10-22'
DATA = ROOT / 'validation/penb/deksoft-ground-bridges-2026-10-22'


def main():
    subprocess.run([sys.executable, 'scripts/validate_penb_deksoft_ground_boundaries.py'], cwd=ROOT, check=True)
    files = set((ROOT / 'backend').rglob('*.py'))
    for name in ['validate_penb_deksoft_live.py', 'validate_penb_deksoft_independent.py', 'validate_penb_deksoft_airflow.py',
            'validate_penb_deksoft_infiltration_controls.py', 'validate_penb_deksoft_ventilation.py',
            'validate_penb_deksoft_ground_boundaries.py', 'bundle_penb_deksoft_ground_boundaries.py']:
        files.add(ROOT / 'scripts' / name)
    for folder in ['deksoft-live-2026-10-21', 'deksoft-rd1-independent-2026-10-21',
            'deksoft-rd1-access-restored-2026-10-21', 'deksoft-infiltration-controls-2026-10-21',
            'deksoft-ventilation-2026-10-21', 'deksoft-ground-bridges-2026-10-22']:
        files.update(p for p in (ROOT / 'validation/penb' / folder).rglob('*') if p.is_file())
    files.update(p for p in OUT.iterdir() if p.is_file() and p.name not in ['replay.zip', 'replay-receipt.json'])
    files.update(ROOT / 'tests' / name for name in ['test_penb_deksoft_ground_boundaries.py',
        'test_penb_deksoft_ventilation.py', 'test_penb_reviewed_monthly.py'])
    files.add(ROOT / 'requirements.txt')
    manifest = {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}
    archive = OUT / 'replay.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for p in sorted(files):
            z.write(p, p.relative_to(ROOT))
        z.writestr('replay-file-sha256.json', json.dumps(manifest, ensure_ascii=False, indent=2)+'\n')
        z.writestr('README-replay.txt', 'Requires the Python dependencies in requirements.txt.\n'
            'Run python scripts/validate_penb_deksoft_ground_boundaries.py.\n'
            'This is a bounded vendor compatibility audit, not full PENB acceptance.\n'
            'No full standards, credentials, project database or legally issued certificate are included.\n')
    with tempfile.TemporaryDirectory(prefix='deksoft-ground-replay-') as tmp:
        base = Path(tmp)
        with zipfile.ZipFile(archive) as z:
            z.extractall(base)
        for name, digest in manifest.items():
            assert hashlib.sha256((base / name).read_bytes()).hexdigest() == digest, name
        subprocess.run([sys.executable, 'scripts/validate_penb_deksoft_ground_boundaries.py'], cwd=base, check=True)
        rel = 'artifacts/penb-deksoft-ground-bridges-2026-10-22/verification.json'
        assert (base / rel).read_bytes() == (ROOT / rel).read_bytes()
        previous = subprocess.run([sys.executable, '-c',
            'from scripts import validate_penb_deksoft_ventilation as v; '
            'from scripts import validate_penb_deksoft_independent as i; '
            'assert v.run()["summary"]==dict(pass_count=600,checks_count=600,fail_count=0); '
            'assert all(c["strict_status"]=="pass" for c in i.run()["checks"]); print("600 + 77 preserved")'],
            cwd=base, text=True, capture_output=True, check=True)
    receipt = dict(bundle='replay.zip', sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        files=len(files)+2, bytes=archive.stat().st_size, isolated_file_hashes_verified=True,
        isolated_verification_byte_identical=True, previous_600_and_77_preserved=True,
        protected_full_standards_included=False, credentials_included=False,
        project_database_included=False, previous_archives_replaced=False, can_issue=False)
    (OUT / 'replay-receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == '__main__':
    main()
