"""Read the official public Energie archive without executing any vendor code.

Optional isolated dependency: binary-refinery==0.11.2 (Python3.12).
This uses the archive reader directly, NOT its installer-script emulator.
No licence/password bypass; encrypted files cause a hard failure.
"""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path


def extract(archive:Path,out:Path):
    from refinery.lib.inno.archive import InnoArchive
    with zipfile.ZipFile(archive) as source:
        names=source.namelist()
        if names!=['Energie 2026.11 CZ.exe']:
            raise ValueError('Unexpected public archive version; review before extraction.')
        installer=bytearray(source.read(names[0]))
    content=InnoArchive(installer)
    out.mkdir(parents=True,exist_ok=True)
    rows=[]
    for entry in content.files:
        if not entry.path.startswith('{app}/Dat/DEMO') or entry.dupe:continue
        if entry.encrypted:raise ValueError('Encrypted sample requires authorised access; not extracted.')
        name=entry.path.rsplit('/',1)[-1]
        if name in ['.','..'] or '/' in name or '\\' in name:raise ValueError(name)
        data=bytes(content.read_file_and_check(entry));path=out/name
        if path.exists() and path.read_bytes()!=data:raise ValueError('Existing sample differs; original preserved: '+name)
        if not path.exists():path.write_bytes(data)
        rows.append(dict(member=entry.path,file=name,sha256=hashlib.sha256(data).hexdigest(),bytes=len(data),checksum_verified=True))
    report=dict(source_archive=str(archive),archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        extractor='binary-refinery0.11.2 direct InnoArchive; no emulator or vendor code executed',files=rows)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path);parser.add_argument('output_directory',type=Path)
    args=parser.parse_args();report=extract(args.archive,args.output_directory)
    print(json.dumps(report,ensure_ascii=False,indent=2))
