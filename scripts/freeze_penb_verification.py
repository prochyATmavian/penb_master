"""Take a coherent private code snapshot before concurrent-workspace testing.

No live database is copied. Existing evidence directories are read-only test
references; validation files and executable source are actual private copies.
"""
import argparse,hashlib,json,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def freeze(destination):
    destination=destination.resolve()
    if not destination.is_relative_to(ROOT/'artifacts'):raise ValueError('Snapshot must stay inside private artifacts')
    selected=[p for folder in ['backend','scripts','tests','integrations'] for p in (ROOT/folder).rglob('*')
              if p.is_file() and '__pycache__' not in p.parts and p.suffix not in ('.pyc','.pyo')]
    selected.extend(p for p in [ROOT/'pytest.ini',*ROOT.glob('requirements*.txt')] if p.is_file())
    before={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in selected}
    destination.mkdir(parents=True,exist_ok=False)
    for p in selected:
        out=destination/p.relative_to(ROOT);out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,out)
    shutil.copytree(ROOT/'validation',destination/'validation',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    shutil.copytree(ROOT/'web',destination/'web')
    (destination/'.venv').symlink_to(ROOT/'.venv',target_is_directory=True)
    (destination/'data').mkdir()
    references=destination/'artifacts';references.mkdir()
    # Exclude the containing campaign to avoid a recursive reference chain.
    campaign=destination.relative_to(ROOT/'artifacts').parts[0]
    for p in (ROOT/'artifacts').iterdir():
        if p.name!=campaign:(references/p.name).symlink_to(p,target_is_directory=p.is_dir())
    after={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in selected}
    copied={name:hashlib.sha256((destination/name).read_bytes()).hexdigest() for name in before}
    if before!=after or before!=copied:raise RuntimeError('Source changed during copying; retain this failed snapshot and make a fresh one')
    validation={str(p.relative_to(destination)):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (destination/'validation').rglob('*') if p.is_file()}
    info=dict(code_files=before,validation_files=validation,live_database_copied=False,
        existing_artifacts_are_reference_links=True,code_and_validation_are_private_copies=True,
        native_vendors_controlled_by_this_snapshot=False,complete_penb_accepted=False)
    (destination/'snapshot.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(snapshot=str(destination),source_files=len(before),validation_files=len(validation))))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('destination',type=Path);freeze(p.parse_args().destination)
