"""Capture a stable local engine for verification during concurrent edits.

Copies source code only. Large normative weather/profile datasets and UI are
read-only dependencies; supplied norm PDFs and the production DB are omitted.
"""
import argparse,hashlib,json,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def snapshot(output):
    output=output.resolve()
    if not output.is_relative_to(ROOT/'artifacts'):raise ValueError('Snapshot must stay inside task artifacts')
    def inventory():
        paths=[p for folder in ['backend','scripts'] for p in sorted((ROOT/folder).rglob('*.py')) if '__pycache__' not in p.parts]
        paths+=list((ROOT/'backend/schemas').glob('gbxml-7.03*'))
        return {str(p.relative_to(ROOT)):sha(p) for p in sorted(paths) if p.is_file()}
    before=inventory()
    if output.exists():raise FileExistsError(output)
    output.mkdir(parents=True)
    for relative in before:
        target=output/relative;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/relative,target)
    after=inventory()
    copied={k:sha(output/k) for k in before}
    if before!=after or copied!=before:
        raise RuntimeError('Concurrent code changed during capture; keep this rejected snapshot and retry into a new folder')
    for name in ['.venv','validation','web','integrations']:
        (output/name).symlink_to(ROOT/name,target_is_directory=True)
    (output/'artifacts').mkdir();(output/'data').mkdir()
    receipt=dict(schema='concurrent-PENB-engine-snapshot/v1',copied_source_files=before,
        original_database_included=False,norm_PDFs_included=False,
        shared_read_only_dependencies=['validation','web','integrations','.venv'],
        meaning='Source was unchanged before/during/after capture; later main-workspace edits do not alter this verification engine.')
    (output/'capture.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    (output/'source-manifest.json').write_text(json.dumps(dict(backend_sources_sha256={k:v for k,v in before.items() if k.startswith('backend/') and k.endswith('.py')}),indent=2)+'\n')
    return dict(snapshot=str(output),backend_python_files=sum(k.startswith('backend/') and k.endswith('.py') for k in before))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args();print(json.dumps(snapshot(a.output)))
