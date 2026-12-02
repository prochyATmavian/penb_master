#!/usr/bin/env python3
"""Make a non-destructive frozen source checkout for concurrent PENB tests.

Copies code, keeps the existing source hash guard, and reuses explicitly linked
hash-checked data. Does not stop/restart another chat or alter its worktree.
"""
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'artifacts/penb-independent-closures-2026-10-29'


def hashes(folder):
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob('*.py'))}


def create(name):
    if Path(name).name != name:
        raise ValueError('A new simple snapshot name is required.')
    dest = OUT/name
    before = hashes(ROOT/'backend')
    dest.mkdir(parents=True, exist_ok=False)
    for name in ('backend','tests','scripts'):
        shutil.copytree(ROOT/name,dest/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.pytest_cache'))
    for name in ('data','validation','artifacts','web','.venv'):
        if (ROOT/name).exists():
            (dest/name).symlink_to(ROOT/name,target_is_directory=True)
    for name in ('pytest.ini','pyproject.toml','requirements.txt'):
        if (ROOT/name).is_file():
            shutil.copy2(ROOT/name,dest/name)
    copied, after = hashes(dest/'backend'), hashes(ROOT/'backend')
    if copied != before or after != before:
        raise RuntimeError('Source changed while copying; this snapshot must not be used.')
    for folder in ('backend','tests','scripts'):
        for file in (dest/folder).rglob('*'):
            if file.is_file():
                file.chmod(0o444)
    receipt = dict(version='independent-PENB-source-freeze-v1',backend_sources=copied,
        original_sources_unchanged_during_copy=True,backend_source_guard_preserved=True,
        numeric_or_method_changes=False,snapshot_root=str(dest),
        read_only_source_directories=['backend','tests','scripts'],
        linked_external_inputs={name:str((dest/name).resolve()) for name in ('data','validation','artifacts','web','.venv') if (dest/name).exists()},
        external_input_policy='Climate/profile/norm fixtures retain their own explicit SHA checks; linked artifacts are outputs/evidence, never runtime method approval.',
        full_PENB_verified=False,can_issue=False)
    (dest/'source-manifest.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(snapshot=str(dest),backend_files=len(copied),source_guard_preserved=True)))


if __name__ == '__main__':
    create(sys.argv[1])
