import json
import os
import time
import zipfile
from pathlib import Path
from uuid import uuid4
import httpx
from . import store, evidence
from .models import Exterior

URL=os.environ.get('NODEODM_URL','http://127.0.0.1:3007').rstrip('/')


def status():
    try:
        with httpx.Client(timeout=2) as client:
            r=client.get(URL+'/info'); r.raise_for_status(); data=r.json()
            if not isinstance(data,dict) or 'version' not in data:
                raise ValueError('Služba neodpovídá protokolu NodeODM.')
        return dict(available=True,url=URL,version=data['version'])
    except Exception:
        return dict(available=False,url=URL,message='NodeODM není dostupný. Spusťte docker compose -f compose.photogrammetry.yml up -d.')


def reconstruct(job,doc):
    handles=[]
    try:
        job.update(status='running',progress='Odesílání fotografií do lokálního NodeODM'); store.put_job(job)
        photos=[e for e in doc.evidence if e['kind']=='photo']
        if len(photos)<8:
            raise ValueError('Nahrajte alespoň 8 překrývajících se fotografií celé budovy. Pro reálný objekt bývá potřeba více.')
        if not status()['available']:
            raise ValueError(status()['message'])
        with httpx.Client(timeout=120) as client:
            files=[];image_inputs=[]
            for photo in photos:
                source=store.DATA/'evidence'/doc.id/photo['id']/photo['filename']
                prepared,mime=evidence.processing_image(source)
                handle=prepared.open('rb');handles.append(handle)
                # Unique names also distinguish HEIC/JPEG pairs with the same stem.
                filename=photo['id']+prepared.suffix.lower()
                files.append(('images',(filename,handle,mime)))
                image_inputs.append(dict(asset_id=photo['id'],filename=filename,mime_type=mime,
                                         original_sha256=photo.get('sha256'),sha256=__import__('hashlib').sha256(prepared.read_bytes()).hexdigest()))
            job['image_inputs']=image_inputs;store.put_job(job)
            response=client.post(URL+'/task/new',files=files,data={'options':json.dumps([{'name':'dsm','value':False},{'name':'orthophoto-resolution','value':5},{'name':'mesh-octree-depth','value':9}])})
            response.raise_for_status(); task=response.json()
            if not task.get('uuid'):
                raise ValueError(f'NodeODM odmítl úlohu: {task}')
            task_id=task['uuid']; job['nodeodm_task_id']=task_id; store.put_job(job)
            for _ in range(720):
                info=client.get(f'{URL}/task/{task_id}/info').json(); code=info.get('status',{}).get('code')
                job['progress']=f"Fotogrammetrie · {info.get('progress',0):.0f} %"; store.put_job(job)
                if code==40:
                    break
                if code in (30,50):
                    raise ValueError(f'NodeODM: {info.get("status")}')
                time.sleep(5)
            else:
                raise ValueError('Fotogrammetrie překročila limit jedné hodiny; NodeODM task ID je uložené u úlohy.')
            asset_id=str(uuid4()); directory=store.DATA/'evidence'/doc.id/asset_id; directory.mkdir(parents=True)
            archive=directory/'reconstruction.zip'
            with client.stream('GET',f'{URL}/task/{task_id}/download/all.zip') as stream:
                stream.raise_for_status(); size=0
                with archive.open('wb') as output:
                    for chunk in stream.iter_bytes():
                        size+=len(chunk)
                        if size>500*1024*1024:
                            raise ValueError('Výstup fotogrammetrie překročil limit 500 MB.')
                        output.write(chunk)
            with zipfile.ZipFile(archive) as z:
                names=[n for n in z.namelist() if n.endswith('odm_textured_model_geo.obj') or n.endswith('odm_textured_model.obj')]
                if not names:
                    raise ValueError('NodeODM neposkytl očekávaný 3D model OBJ.')
                entry=z.getinfo(names[0])
                if entry.file_size>150*1024*1024:
                    raise ValueError('3D model překročil limit 150 MB.')
                filename='exterior.obj'; (directory/filename).write_bytes(z.read(entry))
            current=store.get(doc.id)
            current.evidence.append(dict(id=asset_id,filename=filename,kind='mesh',source='NodeODM',sha256=__import__('hashlib').sha256((directory/filename).read_bytes()).hexdigest(),coordinates='ODM local XYZ; ověřte souřadnice kontrolními body'))
            if current.exterior is None:
                current.exterior=Exterior(asset_id=asset_id)
            current=store.save(current,expected=current.revision,actor='worker',description='Fotogrammetrie dokončena; nový exteriérový podklad')
            job.update(status='complete',progress='Model exteriéru připraven k zarovnání',result=dict(asset_id=asset_id,revision=current.revision)); store.put_job(job)
    except Exception as exc:
        job.update(status='failed',error=str(exc),progress='Fotogrammetrie se nezdařila'); store.put_job(job)
    finally:
        for handle in handles:
            handle.close()
