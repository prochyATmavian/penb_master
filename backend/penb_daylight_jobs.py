"""Read-only local daylight source preparation, with bounded background jobs."""
import hashlib,json,time
from pathlib import Path
from pydantic import Field
from .models import Model
from . import store,penb_daylight_project as project,penb_daylight_geometry as geometry

KIND='penb-daylight-preparation'
FILES=('input.json','geometry-context.json','preparation.json','configuration.json','manifest.json')


class ContextRequest(Model):
    revision:int=Field(strict=True,ge=0)


def implementation():
    names=['penb_daylight_project','penb_daylight_geometry','penb_daylight_radiance','penb_daylight_receipt','penb_lighting_regions','penb_assessment_models',
        'penb_lighting','penb_climate','penb_profiles','penb_declared_profiles','penb_exchange',
        'energy_surfaces','energy_roof_cells','geometry','roof_geometry','energy','thermal_mesh']
    files={name:hashlib.sha256((Path(__file__).parent/(name+'.py')).read_bytes()).hexdigest() for name in names}
    return dict(files=files,sha256=project.r.digest(files))


def worker(job,doc,request):
    start=time.monotonic();dest=store.DATA/'penb-daylight'/doc.id/job['id']
    try:
        frozen=implementation()
        if job.get('source_implementation')!=frozen:raise ValueError('Daylight implementation changed before source preparation began.')
        dest.mkdir(parents=True,exist_ok=False)
        def write(name,value):
            (dest/name).write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
        write('input.json',request.model_dump(mode='json'));write('geometry-context.json',geometry.context(doc))
        last=-100
        def progress(n,total):
            nonlocal last
            if n-last>=48 or n==0:
                job.update(status='running',progress=f'Denní osvětlení · {n}/{total} hodin');store.put_job(job);last=n
        result=project.prepare(doc,request,progress=progress)
        if implementation()!=frozen:raise ValueError('Daylight implementation changed during the source calculation; generated inputs are not published.')
        if store.get(doc.id).model_dump_json()!=doc.model_dump_json():raise ValueError('Project source changed during daylight preparation; prepare against its current revision.')
        write('preparation.json',result);write('configuration.json',result['configuration'])
        records={name:dict(sha256=hashlib.sha256((dest/name).read_bytes()).hexdigest(),bytes=(dest/name).stat().st_size)
            for name in FILES if name!='manifest.json'}
        manifest=dict(method=project.METHOD,project_id=doc.id,source_revision=doc.revision,job_id=job['id'],
            implementation=frozen,files=records,read_only=True,project_mutated=False,can_issue=False)
        write('manifest.json',manifest)
        job.update(status='complete',progress='Geometrické denní osvětlení připraveno; konfigurace čeká na použití',
            result=dict(method=project.METHOD,geometry_source_sha256=result['geometry_context_sha256'],
                request_sha256=result['request_sha256'],prepared_zone_ids=list(result['prepared_zones']),
                native_hours=result['native_calculation']['traced_daylight_hours'],files=list(FILES),
                manifest_sha256=hashlib.sha256((dest/'manifest.json').read_bytes()).hexdigest(),
                elapsed_seconds=time.monotonic()-start,read_only=True,project_mutated=False,can_issue=False))
        store.put_job(job)
    except Exception as exc:
        job.update(status='failed',progress='Příprava denního osvětlení nedokončena; žádná náhradní řada nebyla použita.',
            error=str(exc),elapsed_seconds=time.monotonic()-start);store.put_job(job)


def download(project_id,job_id,filename):
    store.get(project_id);job=store.get_job(job_id)
    if job['project_id']!=project_id or job['kind']!=KIND or job['status']!='complete' or filename not in FILES:
        raise KeyError('Completed project daylight preparation file not found.')
    dest=store.DATA/'penb-daylight'/project_id/job_id
    manifest_path=dest/'manifest.json'
    if hashlib.sha256(manifest_path.read_bytes()).hexdigest()!=job['result']['manifest_sha256']:
        raise ValueError('Daylight manifest checksum mismatch.')
    manifest=json.loads(manifest_path.read_text());path=dest/filename
    if filename!='manifest.json' and hashlib.sha256(path.read_bytes()).hexdigest()!=manifest['files'][filename]['sha256']:
        raise ValueError('Daylight file checksum mismatch.')
    return path
