"""Private source-byte handoff and isolated CLI replay, never a public upload.

Only registered local project assets are copied; standards kept outside the
project and account credentials have no route into this archive. All archive
members stay flat; original file paths are reconstructed under a temp root.
"""
from contextlib import contextmanager
import hashlib
import re
from pathlib import Path
import shutil
import tempfile
from . import store


def _name(value):
    if not isinstance(value,str) or value in {'','.','..'} or '/' in value or '\\' in value or '\x00' in value:
        raise ValueError('Neplatná součást názvu lokálního zdroje.')
    return value


def export(documents,destination):
    rows=[];derived=[];seen=set();total=0
    root=(store.DATA/'evidence').resolve()
    for doc in documents:
        for asset in doc.evidence:
            if asset.get('generated'):continue
            pid=_name(doc.id);aid=_name(asset['id']);filename=_name(asset['filename'])
            key=(pid,aid,filename)
            if key in seen:continue
            seen.add(key)
            source=root/pid/aid/filename
            if source.is_symlink() or not source.resolve().is_relative_to(root):raise ValueError('Zdrojový soubor opouští úložiště budovy.')
            raw=source.read_bytes();total+=len(raw)
            if total>250*1024*1024:raise ValueError('Zdrojové podklady přenosného balíčku přesahují250MiB; zachovejte samostatný lokální zdrojový archiv.')
            digest=hashlib.sha256(raw).hexdigest()
            if digest!=asset['sha256']:raise ValueError('Změněný originál zdroje '+filename)
            member=f'source-{len(rows):04d}.bin';(Path(destination)/member).write_bytes(raw)
            rows.append(dict(project_id=pid,asset_id=aid,filename=filename,archive_member=member,
                sha256=digest,bytes=len(raw)))
        transfer=next((item.get('value') or {} for item in (getattr(doc,'penb',None) or {}).get('inputs',[]) if item.get('key')=='boundaries'),{}).get('imported_gbxml_transfer')
        if not transfer:continue
        pid=_name(doc.id);digest=transfer['source_sha256']
        if not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Neplatný otisk geometrie.')
        if (pid,digest) in seen:continue
        seen.add((pid,digest))
        filename='thermal-zones-'+digest[:16]+'.gbxml'
        base=(store.DATA/'projects').resolve();source=base/pid/'assets'/filename
        if source.is_symlink() or not source.resolve().is_relative_to(base):raise ValueError('Neplatný zdroj odvozené geometrie.')
        raw=source.read_bytes();total+=len(raw)
        if total>250*1024*1024 or hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('Přenos zdrojové geometrie nelze ověřit.')
        member=f'gbxml-source-{len(derived):04d}.bin';(Path(destination)/member).write_bytes(raw)
        derived.append(dict(project_id=pid,sha256=digest,bytes=len(raw),archive_member=member))
    return dict(version='private-registered-building-sources-1',files=rows,derived_geometry_files=derived,bytes=total,
        contains_private_building_sources=True,credentials_included=False,external_norm_library_included=False)


@contextmanager
def restore(index,files):
    """Use only from the standalone replay CLI, never inside an API worker."""
    if index.get('version')!='private-registered-building-sources-1':raise ValueError('Nepodporovaný zdrojový archiv.')
    previous=store.DATA
    with tempfile.TemporaryDirectory(prefix='penb-private-source-replay-') as tmp:
        target=Path(tmp)/'data';target.mkdir()
        seen=set()
        for row in index['files']:
            pid=_name(row['project_id']);aid=_name(row['asset_id']);filename=_name(row['filename'])
            member=_name(row['archive_member']);key=(pid,aid,filename)
            if key in seen:raise ValueError('Duplicitní zdrojový soubor.')
            seen.add(key);raw=files[member]
            if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('Zdrojový originál neodpovídá manifestu.')
            path=target/'evidence'/pid/aid/filename;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        for row in index.get('derived_geometry_files',[]):
            pid=_name(row['project_id']);digest=row['sha256'];raw=files[_name(row['archive_member'])]
            if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=digest or (pid,digest) in seen:
                raise ValueError('Odvozená geometrie neodpovídá manifestu.')
            seen.add((pid,digest))
            path=target/'projects'/pid/'assets'/('thermal-zones-'+digest[:16]+'.gbxml')
            path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        try:
            store.DATA=target
            yield target
        finally:store.DATA=previous
