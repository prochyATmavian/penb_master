#!/usr/bin/env python3
"""One isolated real source API -> annual local/cold -> PDF/replay witness.

The inputs are an authored controlled example, not a real installation. Run
only in a fresh frozen source snapshot after component tests have passed.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import time
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))


def sha(raw):return hashlib.sha256(raw).hexdigest()


def close(a,b,label):
    assert math.isfinite(a) and math.isfinite(b),label
    assert abs(a-b)<=1e-7*max(1.,abs(a),abs(b)),(label,a,b)


def run(destination):
    import pytest
    from pypdf import PdfReader
    from test_penb_local_cold_main import prepared_source_case
    from backend import penb_pipeline
    destination.mkdir(parents=True,exist_ok=False)
    journal=[];started=time.monotonic();patch=pytest.MonkeyPatch()
    with tempfile.TemporaryDirectory(prefix='penb-local-cold-source-e2e-') as temporary:
        try:
            client,doc,body,prepared=prepared_source_case(Path(temporary),patch)
            (destination/'prepared-source-binding.json').write_text(json.dumps(prepared,ensure_ascii=False))
            (destination/'source-project.json').write_text(doc.model_dump_json())
            implementation=penb_pipeline.implementation()
            def call(method,path,value=None,binary=False):
                response=client.request(method,path,json=value)
                journal.append(dict(method=method,path=path,status=response.status_code,response_sha256=sha(response.content)))
                assert response.status_code==200,(path,response.text[:2000])
                return response.content if binary else response.json()
            schema=call('GET','/api/penb/pipeline/schema')
            assert 'source-owned-annual-cold-storage-main-v1' in json.dumps(schema)
            preview=call('POST',f'/api/projects/{doc.id}/penb/pipeline/preview',body)
            (destination/'preview.json').write_text(json.dumps(preview,ensure_ascii=False))
            assert preview['ready_to_calculate'],preview['blockers']
            job=call('POST',f'/api/projects/{doc.id}/penb/pipeline/run',
                {**body,'preview_sha256':preview['preview_sha256']})
            last=None
            while job['status'] in ('queued','running'):
                if job.get('progress')!=last:
                    last=job.get('progress')
                    print(json.dumps(dict(stage=last,elapsed_seconds=round(time.monotonic()-started,1))),flush=True)
                if time.monotonic()-started>1800:raise TimeoutError('Local/cold annual worker exceeded1800s.')
                time.sleep(2)
                job=call('GET','/api/jobs/'+job['id'])
            (destination/'job.json').write_text(json.dumps(job,ensure_ascii=False))
            assert job['status']=='complete',job.get('error')
            result=job['result'];files={}
            for name in ('result.json','pipeline-readiness.json','protocol-data.json','penb.pdf','replay.zip'):
                files[name]=call('GET',result['files'][name],binary=True)
                output=destination/'output'/'pdf'/name if name.endswith('.pdf') else destination/name
                output.parent.mkdir(parents=True,exist_ok=True);output.write_bytes(files[name])
            source=result['cases']['actual']['systems']['local_cold_source_ports']
            local=source['local_generation'];cold=source['cold_storage'];storage=cold['calculation']
            assert local['annual']['useful_heat_delivered_kwh']>0
            assert storage['totals']['cooling_need_kwh']>0
            assert storage['totals']['required_generator_extraction_kwh']>0
            assert sum(h['storage_supplied_cooling_kwh'] for h in storage['hourly'])>0
            assert storage['cyclic_state_closed'] and storage['storage_state_domain_satisfied']
            assert storage['absolute_storage_domain_unhandled_heat_kwh']==0.
            max_local=max_cold=0.
            for row in local['hourly']:
                balance=row['fuel_input_kwh']+row['auxiliary_electricity_kwh']-row['useful_heat_delivered_kwh']-row['excess_heat_kwh']-row['thermal_loss_kwh']-row['unrecovered_auxiliary_energy_kwh']
                close(balance,0.,'independent local first law');max_local=max(max_local,abs(balance))
            for row,point in zip(storage['hourly'],cold['compressor_operating_points']):
                balance=row['environmental_heat_gain_kwh']+row['delivered_cooling_kwh']-row['required_generator_extraction_kwh']-row['net_storage_heat_kwh']
                close(balance,0.,'independent cold stock first law');max_cold=max(max_cold,abs(balance))
                close(row['generator_electricity_kwh'],row['required_generator_extraction_kwh']/point['eer'],'independent compressor port')
                assert row['required_generator_extraction_kwh']<=point['available_extraction_kwh']+1e-8
            for key,role in [('reference','classification'),('reference_requirement','requirement')]:
                ref=result['cases'][key]['systems']
                assert 'local_cold_source_ports' not in ref
                assert ref['end_uses']['cooling']==0.
                assert ref['local_cold_reference_policy']['role']==role
                assert ref['auxiliary_by_end_use_kwh']['heating']>0.
            from backend import penb_protocol_acceptance
            g=penb_protocol_acceptance.systems_table(result)
            assert g['local_cold_source_ports_projected']
            assert g['local_generation'] and g['cold_storage']
            assert not any(r['branch']=='heating' for r in g['equipment_sources'])
            with zipfile.ZipFile(io.BytesIO(files['replay.zip'])) as archive:
                manifest=json.loads(archive.read('manifest.json'))
                assert set(archive.namelist())==set(manifest['files'])|{'manifest.json'}
                for name,expected in manifest['files'].items():assert sha(archive.read(name))==expected,name
                for name in ('actual-local-cold-source-book.json.gz',
                        'reference-local-cold-source-book.json.gz','reference_requirement-local-cold-source-book.json.gz'):
                    assert name in manifest['files'],name
                    json.loads(gzip.decompress(archive.read(name)))
            pdf=PdfReader(io.BytesIO(files['penb.pdf']))
            texts=[page.extract_text() or '' for page in pdf.pages]
            assert texts and all(t.strip() for t in texts)
            receipt=dict(schema='source-owned-local-cold-main-source-to-PDF/v1',
                source_inputs='Explicit authored controlled specification, not a real installation or manufacturer attestation.',
                real_native_annual_worker=True,roles=['actual','classification','requirement'],
                local_interval_hours=len(local['hourly']),cold_interval_hours=len(storage['hourly']),
                maximum_independent_local_first_law_error_kwh=max_local,
                maximum_independent_cold_first_law_error_kwh=max_cold,
                cyclic_state_closed=True,actual_source_not_copied_to_references=True,
                reference_auxiliary='Independent declared mean controls/fan power and own service clock; no actual fan-to-pump conversion.',
                report_G_consumed_sources_verified=True,pdf_pages=len(pdf.pages),
                replay_manifest_and_source_books_verified=True,replay_recalculation_performed=False,
                backend_source_sha256=implementation['files'],elapsed_seconds=time.monotonic()-started,
                pipeline_status=result['pipeline_readiness']['status'],
                remaining_blockers=result['pipeline_readiness']['blockers'],
                whole_PENB_accepted=False,can_issue=False,production_database_or_UI_used=False,
                files={name:sha(raw) for name,raw in files.items()})
            (destination/'e2e-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
            print(json.dumps({k:v for k,v in receipt.items() if k not in ('backend_source_sha256','remaining_blockers')},ensure_ascii=False),flush=True)
            return receipt
        finally:
            from backend import store
            retained=destination/'isolated-runtime'
            if Path(store.DATA).is_dir():
                shutil.copytree(store.DATA,retained)
                (destination/'runtime-retention.json').write_text(json.dumps(dict(
                    isolated_test_runtime=str(retained),production_database=False,
                    calculation_and_render_checkpoints_retained=True,
                    exact_source_export_recovery='Use the same frozen backend with store.DATA pointing to this retained directory, then penb_pipeline.resume_exports(job_id); no annual solver runs.'),ensure_ascii=False,indent=2))
            (destination/'api-journal.json').write_text(json.dumps(journal,ensure_ascii=False,indent=2))
            patch.undo()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args().output.resolve())
