"""Local, reproducible real-data benchmark. No synthetic building geometry."""
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from . import store, evidence
from .models import Document, Exterior

FIXTURE = store.ROOT/'data/benchmarks/graham-hall/fixture'


def catalog():
    return {'id':'graham-hall','title':'Graham Hall · interiér + fotografie fasád',
            'available':(FIXTURE/'manifest.json').exists(),
            'engine_available':importlib.util.find_spec('pycolmap') is not None,
            'source':'https://colmap.github.io/datasets.html'}


def add_file(doc, path, kind, role, generated=False):
    eid=str(uuid4());directory=store.DATA/'evidence'/doc.id/eid;directory.mkdir(parents=True)
    target=directory/path.name;shutil.copyfile(path,target)
    record=dict(id=eid,filename=path.name,kind=kind,benchmark_role=role,generated=generated,
                sha256=hashlib.sha256(target.read_bytes()).hexdigest(),bytes=target.stat().st_size,
                created=store.now(),source='COLMAP · Graham Hall')
    if target.suffix.lower() in evidence.IMAGE_SUFFIXES:
        info=evidence.describe(target);(directory/'inspection.json').write_text(json.dumps(info))
        record.update(preview=True,pages=1)
    doc.evidence.append(record)
    return record


def create():
    if not catalog()['available']:
        raise ValueError('Skutečný dataset ještě není připravený. Spusťte scripts/prepare_graham.py.')
    manifest=json.loads((FIXTURE/'manifest.json').read_text())
    doc=Document(id=str(uuid4()),name='Graham Hall · interiér + fasády')
    model=add_file(doc,FIXTURE/'interior.ply','mesh','interior')
    calibration=add_file(doc,FIXTURE/'manifest.json','document','calibration')
    photo_ids=[];checks=[]
    for item in manifest['inputs']:
        # Paths are from our local preparation script, never from an upload.
        source=store.ROOT/item['path']
        photo=add_file(doc,source,'photo' if item['role']=='exterior' else 'document',item['role'])
        (photo_ids if item['role']=='exterior' else checks).append(photo['id'])
    doc.exterior=Exterior(asset_id=model['id'])
    doc.reconstruction=dict(method='graham-hall-benchmark',units='arbitrary',status='inputs-ready',
        source=manifest['source'],research=manifest['research'],interior_asset_id=model['id'],
        calibration_asset_id=calibration['id'],photo_ids=photo_ids,check_photo_ids=checks,
        source_ids=[model['id'],*photo_ids],indoor_points=manifest['indoor_points'],
        warnings=['Skutečné fotografie a interiér stejné budovy. Interiér je řídké mračno bodů z publikované SfM rekonstrukce, nikoli IFC/RoomPlan.',
                  'Kalibrovaný test: polohy kamer a společné souřadnice dodal dataset. Automatické zarovnání neznámých skenů tím není ověřeno.',
                  'Měřítko není doložené v metrech. Mračno nemá uzavřené konstrukce ani tepelné zóny pro EnergyPlus.'])
    return store.save(doc,actor='benchmark',description='Skutečný párový dataset Graham Hall · interiér a venkovní snímky')


def worker(job, doc):
    directory=store.DATA/'benchmark-runs'/job['id'];directory.mkdir(parents=True,exist_ok=True)
    snapshot=directory/'input.json';snapshot.write_text(doc.model_dump_json())
    try:
        job.update(status='running',error=None,progress='COLMAP · hledání bodů a shod ve venkovních fotografiích');store.put_job(job)
        with (directory/'colmap.log').open('w') as log:
            result=subprocess.run([sys.executable,'-m','backend.benchmark_worker',str(snapshot),str(directory)],
                                  cwd=store.ROOT,stdout=log,stderr=log,timeout=1200)
        if result.returncode:
            raise ValueError('COLMAP selhal: '+(directory/'colmap.log').read_text()[-2000:])
        stats=json.loads((directory/'result.json').read_text())
        current=store.get(doc.id)
        if current.revision!=job['revision']:
            raise ValueError('Během rekonstrukce se změnila revize. Výstup zůstává v benchmark-runs; spusťte test nad aktuální revizí.')
        if len(current.evidence)+2>200:
            raise ValueError('Projekt dosáhl limitu 200 podkladů; vytvořte nový test.')
        outside=add_file(current,directory/'exterior-reconstructed.ply','mesh','reconstructed-exterior',True)
        combined=add_file(current,directory/'combined.ply','mesh','combined',True)
        current.exterior=Exterior(asset_id=combined['id'])
        current.reconstruction.update(status='reconstructed',exterior_asset_id=outside['id'],combined_asset_id=combined['id'],result=stats)
        current=store.save(current,expected=current.revision,actor='benchmark',description='Nová triangulace exteriéru z fotografií a spojení s interiérem')
        job.update(status='complete',error=None,progress='Interiér a nově rekonstruovaný exteriér ve společném náhledu',result={**stats,'revision':current.revision})
    except Exception as exc:
        job.update(status='failed',error=str(exc),progress='Rekonstrukce se nezdařila')
    store.put_job(job)
