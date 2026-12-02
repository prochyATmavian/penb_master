"""Acquire the exact public test originals, with TLS and pinned SHA256.

No building/user data are transmitted. EPB originals remain unmodified and are
for local noncommercial research under their CC BY-NC-ND terms, not plugin data.
"""
import hashlib
import sys
from pathlib import Path
import requests

ROOT=Path(__file__).resolve().parents[1]/'validation/penb'
FILES=[
 ('mpo-2014/reference.pdf','https://efekt.gov.cz/upload/7799f3fd595eeee1fa66875530f33e8a/ef13_3130_new_web_cvut_projekt-zprava_celek_v0.pdf','2459d1601d217b7af6ff3488fc09dfebabea16565089777b02b9fe61dc829070'),
 ('epb-2026/demo.zip','https://epb.center/wp-content/uploads/2025/06/Demo_XLS_on_ISO_52016-1_v3.00_2026-02-16.zip','53563bf1fe4b5dbf9cff59768532ff6edafd49598361d994f859e41a1d2edb8e'),
 ('epb-2026/multizone.zip','https://epb.center/wp-content/uploads/2025/06/Demo_XLS_on_ISO_52016-1_MultiZone_2026-02-16.zip','315134fb71634048484c17c3ff8f13d27660ed2a2d4255cee17c80ba02dc159b'),
 ('mpo-2022/ENB2023-klima_data-csv.csv','https://mpo.gov.cz/assets/cz/energetika/energeticka-ucinnost/2022/11/ENB2023-klima_data-csv.csv','557e1f8bbb835252aab4d791f18b3d594facc6af33aa4fe4d697231248a06837'),
 ('mpo-2022/ENB2023-kalendar_profily.xlsx','https://mpo.gov.cz/assets/cz/energetika/energeticka-ucinnost/2022/11/ENB2023-kalendar_profily.xlsx','2f33c0021ee0d106e9d37346175565f533db79bfd15ffba4b50a670bda45bb9f'),
 ('mpo-2022/ENB2023-profily.xlsx','https://mpo.gov.cz/assets/cz/energetika/energeticka-ucinnost/2022/11/ENB2023-profily.xlsx','d1332c132365fc3085835c0784f7587f750319f94acd296733036c187f21c3e7')]


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


if __name__=='__main__':
    for name,url,expected in FILES:
        p=ROOT/name
        if p.is_file():
            if digest(p)!=expected:raise ValueError('Existing original differs; not overwriting: '+name)
        else:
            p.parent.mkdir(parents=True,exist_ok=True);temp=p.with_suffix(p.suffix+'.part')
            try:
                with requests.get(url,stream=True,timeout=(15,60)) as r,temp.open('wb') as f:
                    r.raise_for_status();count=0
                    for b in r.iter_content(1024*1024):
                        count+=len(b)
                        if count>230*1024*1024:raise ValueError('Unexpected reference size')
                        f.write(b)
                if digest(temp)!=expected:raise ValueError('Remote original differs from pinned reference: '+name)
                temp.replace(p)
            finally:temp.unlink(missing_ok=True)
        print(name,'SHA256 verified',flush=True)
