#!/usr/bin/env python3
"""Actual API+worker annual two-zone floor/DHW/PV/water-store composition.

No thermal stubs, vendor fitting, approval waiver or production project writes.
Source inputs are explicitly authored test facts, separate from Vranov.
"""
import csv,gzip,hashlib,io,json,math,sys,tempfile,time,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
OUT=ROOT/'artifacts/penb-full-chain-2026-10-29'


def close(a,b,tolerance=1e-8):
    assert math.isfinite(a) and math.isfinite(b) and abs(a-b)<=tolerance,(a,b,a-b)


def run(name):
    import pytest
    from pypdf import PdfReader
    from backend import penb_pipeline
    from test_penb_floor_store_pipeline import prepared_api_case
    output=OUT/name;output.mkdir(parents=True,exist_ok=False)
    patch=pytest.MonkeyPatch();journal=[];started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='floor-store-native-') as tmp:
        try:
            client,doc,body=prepared_api_case(Path(tmp),patch)
            implementation=penb_pipeline.implementation()
            def call(method,path,value=None,binary=False):
                r=client.request(method,path,json=value)
                journal.append(dict(method=method,path=path,status=r.status_code,
                    request_sha256=penb_pipeline.digest(value) if value is not None else None,
                    response_sha256=hashlib.sha256(r.content).hexdigest()))
                assert r.status_code==200,(path,r.text[:4000])
                return r.content if binary else r.json()
            preview=call('POST',f'/api/projects/{doc.id}/penb/pipeline/preview',body)
            (output/'preview.json').write_text(json.dumps(preview,ensure_ascii=False))
            assert preview['ready_to_calculate'],preview.get('blockers')
            (output/'source-project.json').write_text(doc.model_dump_json())
            (output/'source-configuration.json').write_text(json.dumps(preview['configuration'],ensure_ascii=False))
            (output/'source-facts-before-run.json').write_text(json.dumps(dict(
                explicitly_synthetic=True,no_Vranov_or_product_authentication=True,
                source_project_sha256=hashlib.sha256(doc.model_dump_json().encode()).hexdigest(),
                source_configuration_sha256=penb_pipeline.digest(preview['configuration']),
                native_implementation=implementation,zone_count=2,zone_ids=['z','z2'],
                floor_area_by_zone_m2={'z':80.,'z2':48.},external_reference_area_m2=140.,
                selected_actual_efficiency=.83,reference_efficiency=.88,
                store_volume_l=160.,store_heat_loss_w_k=1.,max_modulated_heater_ac_kw=2.,max_store_c=80.,
                actual_PV_kwp=3.8,storage_is_not_legacy_proxy=True),ensure_ascii=False,indent=2))
            job=call('POST',f'/api/projects/{doc.id}/penb/pipeline/run',
                {**body,'preview_sha256':preview['preview_sha256']})
            last=None
            while job['status'] in ('queued','running'):
                if last!=job.get('progress'):
                    last=job.get('progress');print(json.dumps(dict(stage=last,elapsed=round(time.monotonic()-started,1))),flush=True)
                if time.monotonic()-started>1800:raise TimeoutError('Actual two-zone annual witness exceeded1800s.')
                time.sleep(2);job=call('GET','/api/jobs/'+job['id'])
            (output/'job.json').write_text(json.dumps(job,ensure_ascii=False))
            assert job['status']=='complete',job.get('error')
            result=job['result']
            data={name:call('GET',result['files'][name],binary=True) for name in
                ['result.json','pipeline-readiness.json','protocol-data.json','penb.pdf','replay.zip']}
            for name,value in data.items():(output/name).write_bytes(value)
            factor=result['verification_scope']['heating_emission_factor_acceptance']
            assert factor['source_bound_hourly_factor_verified'],factor.get('reasons')
            assert factor['native_room_boundary']['zone_ids']==['z','z2']
            store=factor['thermal_store_review']
            assert store['results_checked'] and store['room_feedback_verified'],store
            scope_store=result['verification_scope']['photovoltaic_accounting_acceptance']
            assert scope_store['status']=='verified_component_for_declared_scope',scope_store
            summaries=[];checked=0
            with zipfile.ZipFile(io.BytesIO(data['replay.zip'])) as archive:
                def rows(name):return list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(name)).decode())))
                for role,eta,dis,gen in [('actual',.83,.9,.9),('reference',.88,.9,.92),('reference_requirement',.88,.9,.92)]:
                    zones=rows(role+'-zones.csv.gz');systems=rows(role+'-systems.csv.gz')
                    assert len(zones)==17520 and len(systems)==8760
                    by_hour=[{} for _ in range(8760)]
                    for row in zones:by_hour[int(row['hour_of_year'])-1][row['zone_id']]=max(float(row['power_w']),0)/1000.
                    expected=[];need=0.;zone_total={'z':0.,'z2':0.}
                    for n,(q,row) in enumerate(zip(by_hour,systems)):
                        assert set(q)=={'z','z2'}
                        total=math.fsum(q.values());gas=total/eta/dis/gen
                        close(float(row['heating_kwh']),gas);expected.append(gas);need+=total;checked+=1
                        for zid,value in q.items():zone_total[zid]+=value/eta/dis/gen
                        if role!='actual':
                            assert float(row['pv_kwh'])==float(row['immersion_kwh'])==float(row['preheat_delivered_kwh'])==0.
                    annual=math.fsum(expected);s=result['cases'][role]['systems']
                    close(s['carrier_end_uses_kwh']['gas']['heating'],annual,1e-6)
                    close(result['cases'][role]['thermal']['annual_heating_need_kwh'],need,1e-6)
                    for zid,gas in zone_total.items():close(s['zones'][zid]['heating_generator_input_kwh'],gas,1e-6)
                    summaries.append(dict(role=role,native_heating_need_kwh=need,heating_gas_input_kwh=annual,
                        gas_by_zone_kwh=zone_total,efficiency=eta,hours=8760,zone_hours=17520,
                        recoverable_iterations=result['cases'][role]['recoverable_loss_iterations']))
            assert penb_pipeline.implementation()==implementation
            readiness=json.loads(data['pipeline-readiness.json'])
            pdf=PdfReader(io.BytesIO(data['penb.pdf']))
            receipt=dict(status='passed',actual_API_and_worker=True,thermal_solver_stubbed=False,
                prepared_source_facts_before_run=True,source_implementation_sha256=implementation['sha256'],
                source_bound_floor_store_composition_verified=True,current_signed_room_feedback_verified=True,
                separate_PV_and_thermal_store_components_verified=True,actual_and_both_reference_roles=True,
                independent_hourly_gas_transfers_checked=checked,case_hours=26280,zone_hours=52560,
                cases=summaries,pdf_pages=len(pdf.pages),pipeline_status=readiness['status'],
                complete_unsigned_PENB=readiness['can_generate_complete_unsigned_penb'],
                blockers=readiness['blockers'],can_issue=False,universal_normative_acceptance=False,
                native_vendor_comparison_performed=False,elapsed_seconds=round(time.monotonic()-started,2),
                files={name:hashlib.sha256(value).hexdigest() for name,value in data.items()})
            (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
            print(json.dumps(receipt,ensure_ascii=False))
            return receipt
        finally:
            (output/'http-journal.json').write_text(json.dumps(journal,indent=2)+'\n');patch.undo()


if __name__=='__main__':
    if len(sys.argv)!=2 or Path(sys.argv[1]).name!=sys.argv[1]:raise ValueError('Use one new simple output name.')
    run(sys.argv[1])
