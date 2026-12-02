#!/usr/bin/env python3
"""Explicit document-only migration from a sealed local/cold checkpoint.

Every numerical/intake backend and runtime must match the original exactly.
Only penb_assessment_pdf.py may differ. Source intake and method/document gates
are recomputed; the original calculation SHA is retained, never rewritten.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def run(original_runtime,old_job_id,output):
    from backend import store,penb_pipeline as pipeline,penb_pipeline_checkpoint as checkpoint,epb_building
    output.mkdir(parents=True,exist_ok=False)
    retained=output/'isolated-runtime';shutil.copytree(original_runtime,retained)
    store.DATA=retained
    old_job=store.get_job(old_job_id)
    directory=retained/'penb-checkpoints'/old_job['project_id']/old_job_id
    envelope=json.loads(gzip.decompress((directory/'calculated.json.gz').read_bytes()))
    original=envelope['implementation'];current=pipeline.implementation()
    changed=sorted(k for k in original['files'].keys()|current['files'].keys()
        if original['files'].get(k)!=current['files'].get(k))
    if original['runtime']!=current['runtime'] or changed!=['penb_assessment_pdf.py']:
        raise ValueError('Document recovery requires the exact numerical/intake source and runtime; only the PDF renderer may differ: '+str(changed))
    payload=checkpoint.load(directory,implementation=original)
    doc=payload['document'];cfg=payload['configuration'];compiled=payload['compiled']
    if store.get(doc.id).model_dump_json()!=doc.model_dump_json():
        raise ValueError('The retained current source project differs from the original calculation.')
    body=pipeline.RunRequest.model_validate_json(payload['request_native_json'])
    inspected=pipeline.preview(doc,body)
    if not inspected['ready_to_calculate'] or inspected['configuration']!=cfg.model_dump(mode='json'):
        raise ValueError('The exact original source/configuration did not pass a fresh document-only preview.')
    body=body.model_copy(update={'preview_sha256':inspected['preview_sha256']})
    def forbidden(*args,**kwargs):
        raise AssertionError('A document-only checkpoint recovery must never run native annual M2.')
    epb_building.calculate=forbidden
    job=store.new_job(doc.id,'penb-pipeline',doc.revision)
    provenance=dict(original_job_id=old_job_id,original_calculation_checkpoint=old_job['calculation_checkpoint'],
        original_render_ready_checkpoint=old_job.get('render_checkpoint'),
        original_calculation_implementation_sha256=original['sha256'],
        current_render_implementation_sha256=current['sha256'],
        changed_backend_files=changed,numerical_and_intake_backend_byte_identical=True,
        reused_annual_calculation=True,new_native_annual_calls=0,
        method_approval_reused=False,can_issue=False)
    job['export_recovery']=provenance;store.put_job(job)
    def progress(name,i=0):
        job.update(status='running',progress='PENB document-only recovery '+name);store.put_job(job)
        print(json.dumps(dict(stage=name,new_native_annual_calls=0)),flush=True)
    try:
        pipeline._finish_calculated(job,doc,body,cfg,compiled,payload['calculated'],inspected,
            payload['original_services'],payload['calculated'].get('_pipeline_before_runtime'),
            time.monotonic()-payload['calculation_elapsed_seconds'],progress)
    except Exception as error:
        job.update(status='failed',error=str(error),finished=store.now());store.put_job(job)
        (output/'failed-job.json').write_text(json.dumps(job,ensure_ascii=False))
        raise
    result=store.get_job(job['id'])['result']
    destination=retained/'penb-pipeline'/doc.id/job['id']
    (output/'output/pdf').mkdir(parents=True)
    shutil.copy2(destination/'penb.pdf',output/'output/pdf/penb.pdf')
    shutil.copy2(destination/'calculation-annex.pdf',output/'calculation-annex.pdf')
    for name in ['result.json','pipeline-readiness.json','protocol-data.json','replay.zip','manifest.json']:
        shutil.copy2(destination/name,output/name)
    provenance.update(new_job_id=job['id'],status='complete',
        files={name:hashlib.sha256((destination/name).read_bytes()).hexdigest()
            for name in ['penb.pdf','calculation-annex.pdf','result.json','replay.zip']})
    (output/'render-recovery-receipt.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2))
    print(json.dumps(provenance,ensure_ascii=False),flush=True)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--runtime',type=Path,required=True)
    parser.add_argument('--job-id',required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(args.runtime.resolve(),args.job_id,args.output.resolve())
