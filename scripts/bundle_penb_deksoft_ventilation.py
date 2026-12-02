"""Freeze all source inputs and exactly replay the new and historical checks."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'artifacts/penb-deksoft-ventilation-2026-10-21'


def main():
    paths = list((ROOT/'backend').glob('*.py'))
    paths += [ROOT/'scripts'/name for name in ['validate_penb_deksoft_live.py',
        'validate_penb_deksoft_independent.py', 'validate_penb_deksoft_airflow.py',
        'validate_penb_deksoft_infiltration_controls.py', 'validate_penb_deksoft_ventilation.py',
        'bundle_penb_deksoft_ventilation.py']]
    for folder in ['deksoft-live-2026-10-21', 'deksoft-rd1-independent-2026-10-21',
            'deksoft-rd1-access-restored-2026-10-21', 'deksoft-infiltration-controls-2026-10-21',
            'deksoft-ventilation-2026-10-21']:
        paths += [p for p in (ROOT/'validation/penb'/folder).iterdir() if p.is_file()]
    paths += [OUT/name for name in ['verification.json', 'index.html', 'qa-summary.json',
        'mcp-receipts.json', 'reference-before-after.json', 'deksoft-zero-recovery.png']]
    for folder in ['penb-deksoft-independent-2026-10-21', 'penb-deksoft-infiltration-2026-10-21']:
        paths += [ROOT/'artifacts'/folder/name for name in ['verification.json', 'index.html']]
    paths += [ROOT/'artifacts/penb-deksoft-independent-2026-10-21/airflow-diagnostic.json',
        ROOT/'artifacts/penb-deksoft-independent-2026-10-21/airflow.html',
        ROOT/'tests/test_penb_deksoft_ventilation.py', ROOT/'requirements.txt']
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))}
    manifest = dict(version='deksoft-exact-input-ventilation-1', files=hashes,
        commands=['validate_penb_deksoft_independent.py', 'validate_penb_deksoft_infiltration_controls.py',
            'validate_penb_deksoft_ventilation.py'],
        expected=dict(exact_input_controls=dict(pass_count=600, checks_count=600),
            historical_controls=dict(pass_count=239, checks_count=240), independent_components_pass=77),
        scope='Six controlled RD1 variants; pressure, Hve, ventilation energy and reported average Ht/tau; not complete normative monthly heating or PENB',
        protected_full_standards_included=False, project_database_included=False, can_issue=False)
    target = OUT/'replay.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, digest in hashes.items():
            data = (ROOT/name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError('Source changed while freezing: '+name)
            z.writestr(name, data)
        z.writestr('replay-manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2)+'\n')
    historical_digest_changes = []
    with tempfile.TemporaryDirectory(prefix='deksoft-ventilation-replay-') as tmp:
        base = Path(tmp)
        with zipfile.ZipFile(target) as z:
            z.extractall(base)
        for name, digest in hashes.items():
            if hashlib.sha256((base/name).read_bytes()).hexdigest() != digest:
                raise RuntimeError('Archived source changed: '+name)
        for command in manifest['commands']:
            subprocess.run([sys.executable, 'scripts/'+command], cwd=base, check=True, capture_output=True, text=True)
        for folder in ['penb-deksoft-independent-2026-10-21', 'penb-deksoft-infiltration-2026-10-21',
                'penb-deksoft-ventilation-2026-10-21']:
            relative = Path('artifacts')/folder/'verification.json'
            actual = json.loads((base/relative).read_text())
            expected = json.loads((ROOT/relative).read_text())
            if folder == 'penb-deksoft-infiltration-2026-10-21':
                # The original archive retains the original engine bytes.
                # A current-engine replay may have a different implementation
                # digest. Audit this exact metadata field, while requiring
                # every input, target, number, check and status to be identical.
                for name in expected['cases']:
                    for mode in ['heating', 'cooling']:
                        a = actual['cases'][name]['prediction'][mode]
                        b = expected['cases'][name]['prediction'][mode]
                        if a['implementation_sha256'] != b['implementation_sha256']:
                            historical_digest_changes.append(dict(case=name, mode=mode,
                                archived_engine=b['implementation_sha256'], replay_engine=a['implementation_sha256']))
                            a['implementation_sha256'] = b['implementation_sha256']
            if actual != expected:
                raise RuntimeError('Isolated replay mismatch: '+str(relative))
    receipt = dict(bundle=target.name, sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
        bytes=target.stat().st_size, files=len(hashes), isolated_hashes_verified=True,
        new_and_77_component_replays_exactly_reproduced=True,
        historical_all_inputs_targets_and_numerical_results_identical=True,
        historical_engine_digest_changes=historical_digest_changes,
        previous_archives_replaced=False,
        protected_full_standards_included=False, project_database_included=False, can_issue=False)
    (OUT/'replay-receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
