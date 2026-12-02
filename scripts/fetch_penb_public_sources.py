"""Retrieve the recorded public originals, retaining TLS and exact hashes.

Existing originals are never replaced; PDF archive members are read as data.
No executable or encrypted project is run, installed or decrypted.
"""
import hashlib,json,subprocess,zipfile
from pathlib import Path
from urllib.parse import urlsplit,quote

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'validation/penb/public-cases-2026-10-19'

def sha(data):return hashlib.sha256(data).hexdigest()

def retrieve(name,expected):
    path=DATA/name
    if path.exists():
        if sha(path.read_bytes())!=expected:raise ValueError('Existing original changed; will not overwrite '+name)
        return path
    metadata=path.with_suffix(path.suffix+'.source.json')
    if not metadata.exists():metadata=path.with_suffix('.source.json')
    source=json.loads(metadata.read_text())
    if 'archive' in source:
        archive_meta=json.loads((DATA/'vut-appendix.source.json').read_text())
        archive=retrieve(source['archive'],archive_meta['sha256'])
        with zipfile.ZipFile(archive) as z:data=z.read(source['member'])
        if sha(data)!=expected:raise ValueError('Archive member hash mismatch: '+name)
        path.write_bytes(data)
    else:
        url=source['url'];parts=urlsplit(url)
        if parts.scheme!='https' or parts.hostname not in ['www.vut.cz','mpo.gov.cz','deksoft.eu']:raise ValueError('Unexpected public source URL')
        partial=path.with_suffix(path.suffix+'.part')
        subprocess.run(['/usr/bin/curl','--fail','--silent','--show-error','--location','--max-time','300',
            '--max-filesize','100000000','--proto','=https','--proto-redir','=https','--output',str(partial),quote(url,safe=':/?=&%')],check=True)
        if sha(partial.read_bytes())!=expected:raise ValueError('Remote source changed; preserved separately: '+str(partial))
        partial.rename(path)
    return path

if __name__=='__main__':
    manifest=json.loads((DATA/'benchmark-inputs.json').read_text())
    for name,source in manifest['source_files'].items():
        retrieve(name,source['sha256']);print(name+': verified')
