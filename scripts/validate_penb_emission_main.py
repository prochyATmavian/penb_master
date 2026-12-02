#!/usr/bin/env python3
"""Real isolated prepared-source -> annual emission -> PENB document witness.

Run in a fresh immutable source snapshot. This source-selected free-standing
radiator scenario has embedded increment0; it does not accept embedded floor
heating or a nonzero embedded increment across an unrestricted warm year.
The complete API/worker and native thermal solves execute unchanged;
incomplete whole-PENB gates stay explicit.
"""
from __future__ import annotations

import csv
from decimal import Decimal, localcontext
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import time
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tests'))
OUT=ROOT/'artifacts/penb-emission-main-2026-10-29'


def close(actual,expected,*,absolute=1e-10):
    assert math.isfinite(actual) and math.isfinite(expected)
    assert abs(actual-expected)<=absolute,(actual,expected,actual-expected)


def independent_hour(qoriginal,qadjusted,tbase,tout):
    """Decimal equivalent-temperature/embedded witness; no component helper.

    Values .5+.7+.2-.1 and explicit0K embedded increment belong to the
    authored free-standing radiator scenario, not a manufacturer-result fit.
    """
    with localcontext() as context:
        context.prec=40
        d=lambda n:Decimal(str(n))
        useful=min(d(qadjusted),Decimal('20'))
        # With a source-selected zero embedded increment, no division by
        # indoor-minus-outdoor temperature is part of this energy witness.
        embedded=Decimal(0)
        required=useful+embedded
        return dict(original_M2_output_kwh=float(d(qoriginal)),adjusted_M2_output_kwh=float(d(qadjusted)),
            useful_adjusted_output_kwh=float(useful),embedded_loss_kwh=float(embedded),
            required_emission_input_kwh=float(required),emission_loss_kwh=float(required-d(qoriginal)),
            capacity_shortfall_kwh=float(d(qadjusted)-useful))


def _csv(archive,name):
    return list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(name)).decode('utf-8'))))


def run(output):
    import pytest
    from pypdf import PdfReader
    from test_penb_emission_main_pipeline import prepared_api_case,emission_input,POLICY
    from backend import penb_pipeline

    output.mkdir(parents=True,exist_ok=False)
    (output/'README.txt').write_text('Selected free-standing radiator integration witness.\n'
        'The source explicitly selects embedded increment0; Eq17 increment remains1.3K.\n'
        'This is not an embedded-floor heating or unrestricted nonzero-embedded annual acceptance.\n'
        'The earlier .4K full-MPO-year assumption and its13 warm-hour denominator diagnostic remain retained.\n'
        'Whole-PENB acceptance and issuance are separate; this script never grants either.\n')
    journal=[]
    patch=pytest.MonkeyPatch()
    started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='penb-emission-main-') as temporary:
        try:
            client,doc,body=prepared_api_case(Path(temporary),patch)
            original_implementation=penb_pipeline.implementation()
            def call(method,path,value=None,*,binary=False):
                response=client.request(method,path,json=value)
                journal.append(dict(method=method,path=path,status=response.status_code,
                    request_sha256=hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest() if value is not None else None,
                    response_sha256=hashlib.sha256(response.content).hexdigest()))
                assert response.status_code==200,(path,response.text[:1200])
                return response.content if binary else response.json()
            schema=call('GET','/api/penb/pipeline/schema')
            assert emission_input()['method'] in json.dumps(schema)
            preview=call('POST',f'/api/projects/{doc.id}/penb/pipeline/preview',body)
            assert preview['ready_to_calculate'] and not preview['can_issue']
            assert preview['configuration']['heating_emission']==emission_input()
            (output/'preview.json').write_text(json.dumps(preview,ensure_ascii=False))
            (output/'source-project.json').write_text(doc.model_dump_json())
            job=call('POST',f'/api/projects/{doc.id}/penb/pipeline/run',
                {**body,'preview_sha256':preview['preview_sha256']})
            last=None
            while job['status'] in ('queued','running'):
                if last!=job.get('progress'):
                    last=job.get('progress')
                    print(json.dumps(dict(stage=last,elapsed_seconds=round(time.monotonic()-started,1))),flush=True)
                if time.monotonic()-started>1200:
                    raise TimeoutError('Annual emission source-to-document witness exceeded1200s.')
                time.sleep(2)
                job=call('GET','/api/jobs/'+job['id'])
            (output/'job.json').write_text(json.dumps(job,ensure_ascii=False))
            assert job['status']=='complete',job.get('error')
            result=job['result']
            files={name:call('GET',result['files'][name],binary=True) for name in
                ('result.json','pipeline-readiness.json','protocol-data.json','penb.pdf','replay.zip')}
            for name,content in files.items():(output/name).write_bytes(content)
            protocol=json.loads(files['protocol-data.json'])
            readiness=json.loads(files['pipeline-readiness.json'])
            assert result['can_issue'] is False and readiness['can_issue'] is False
            audit=result['cases']['actual']['systems']['heating_emission_audit']
            expected_rows=[]
            case_rows=[]
            with zipfile.ZipFile(io.BytesIO(files['replay.zip'])) as archive:
                pair=json.loads(gzip.decompress(archive.read('actual-emission-M2-pair.json.gz')))
                assert pair['source_receipt']['native_M2_calls']==2
                assert result['cases']['actual']['recoverable_loss_iterations']==1
                a=deepcopy_json(pair['physical_inputs']['original'])
                b=deepcopy_json(pair['physical_inputs']['adjusted'])
                for zone_a,zone_b in zip(a['zones'],b['zones']):
                    for hour_a,hour_b in zip(zone_a['hours'],zone_b['hours']):
                        close(hour_b['heating_setpoint_c'],hour_a['heating_setpoint_c']+1.3)
                        hour_a.pop('heating_setpoint_c');hour_b.pop('heating_setpoint_c')
                assert a==b,'Non-setpoint operands, including gains, must be identical between paired passes.'
                original_input=json.loads(gzip.decompress(archive.read('actual-physical-input.json.gz')))
                native=original_input['zones'][0]
                assert native['id']=='z' and native['heating_capacity_w']==20000.
                hours=native['hours'][744:]
                assert len(hours)==8760
                required_columns={'heating_emission_input_kwh','heating_emission_loss_kwh',
                    'heating_adjusted_M2_output_kwh','heating_original_M2_output_kwh'}
                actual=_csv(archive,'actual-systems.csv.gz')
                actual_zones=_csv(archive,'actual-zones.csv.gz')
                assert len(actual)==len(actual_zones)==8760
                assert required_columns<=set(actual[0]),set(actual[0])
                for index,(row,zone,source) in enumerate(zip(actual,actual_zones,hours)):
                    original=float(row['heating_original_M2_output_kwh'])
                    adjusted=float(row['heating_adjusted_M2_output_kwh'])
                    close(original,max(float(zone['power_w']),0)/1000,absolute=1e-11)
                    close(original,max(pair['thermal_results']['original']['hourly'][index]['zones']['z']['power_w'],0)/1000,absolute=1e-11)
                    close(adjusted,max(pair['thermal_results']['adjusted']['hourly'][index]['zones']['z']['power_w'],0)/1000,absolute=1e-11)
                    expected=independent_hour(original,adjusted,source['heating_setpoint_c'],source['temperature_c'])
                    close(float(row['heating_emission_input_kwh']),expected['required_emission_input_kwh'])
                    close(float(row['heating_emission_loss_kwh']),expected['emission_loss_kwh'])
                    # Actual legacy eta_em=1: only distribution and generation
                    # (.9 each) remain, exactly once, with no auxiliary load.
                    close(float(row['heating_kwh']),expected['required_emission_input_kwh']/.9/.9)
                    expected_rows.append(expected)
                expected_total={key:math.fsum(row[key] for row in expected_rows) for key in expected_rows[0]}
                assert expected_total['adjusted_M2_output_kwh']>expected_total['original_M2_output_kwh']
                assert expected_total['embedded_loss_kwh']==0.
                assert expected_total['emission_loss_kwh']>0
                for key,value in expected_total.items():
                    close(audit['totals'][key],value,absolute=1e-7)
                annual_expected=expected_total['required_emission_input_kwh']/.9/.9
                actual_systems=result['cases']['actual']['systems']
                close(actual_systems['carrier_end_uses_kwh']['gas']['heating'],annual_expected,absolute=1e-7)
                close(math.fsum(month['carrier_end_uses_kwh']['gas']['heating'] for month in actual_systems['monthly']),annual_expected,absolute=1e-7)
                close(protocol['annual_delivered_by_carrier_and_use_kwh']['gas']['heating'],annual_expected,absolute=1e-7)
                from backend.penb_protocol_acceptance import systems_table
                table=systems_table(result)
                displayed=next(row for row in table['services'] if row['service']=='heating')
                close(displayed['emission_efficiency'],expected_total['original_M2_output_kwh']/expected_total['required_emission_input_kwh'])
                assert displayed['emission_method']==emission_input()['method']
                assert displayed['neutral_aggregate_emission_efficiency_not_reported']
                assert displayed['emission_efficiency_origin']=='EN15316-2_Eq26_inverse_annual_demand_factor'
                case_rows.append(dict(case='actual',hours=8760,original_heating_need_kwh=expected_total['original_M2_output_kwh'],
                    required_emission_input_kwh=expected_total['required_emission_input_kwh'],
                    emission_loss_kwh=expected_total['emission_loss_kwh'],delivered_gas_heating_kwh=annual_expected))
                for name in ('reference','reference_requirement'):
                    rows=_csv(archive,name+'-systems.csv.gz')
                    zones=_csv(archive,name+'-zones.csv.gz')
                    physical=json.loads(gzip.decompress(archive.read(name+'-physical-input.json.gz')))
                    refhours=physical['zones'][0]['hours'][744:]
                    assert len(rows)==len(zones)==len(refhours)==8760
                    assert [h['heating_setpoint_c'] for h in refhours]==[h['heating_setpoint_c'] for h in hours]
                    delivered=[]
                    for row,zone in zip(rows,zones):
                        expected=max(float(zone['power_w']),0)/1000/.88/.9/.92
                        close(float(row['heating_kwh']),expected)
                        delivered.append(expected)
                    system=result['cases'][name]['systems']
                    policy=system['heating_emission_reference_policy']
                    assert policy['method']==POLICY
                    assert policy['prescribed_emission_efficiency']==.88
                    assert policy['actual_corrections_applied'] is False
                    assert policy['actual_component_not_inherited'] is True
                    close(system['carrier_end_uses_kwh']['gas']['heating'],math.fsum(delivered),absolute=1e-7)
                    case_rows.append(dict(case=name,hours=8760,reference_policy=POLICY,
                        actual_temperature_corrections_inherited=False,emission_efficiency=.88,
                        delivered_gas_heating_kwh=math.fsum(delivered)))
            assert penb_pipeline.implementation()==original_implementation
            pdf=PdfReader(io.BytesIO(files['penb.pdf']))
            assert len(pdf.pages)>0 and files['penb.pdf'].startswith(b'%PDF-')
            receipt=dict(status='passed',actual_public_api_and_worker=True,isolated_store=True,
                solver_stubs=False,vendor_results_used=False,source_implementation_sha256=original_implementation['sha256'],
                source_heating_emission=emission_input(),cases=case_rows,hours=26280,
                selected_scope='source-controlled free-standing radiator; explicit zero embedded increment',
                embedded_floor_heating_or_general_nonzero_embedded_accepted=False,
                original_M2_need_separated_from_emission_input=True,actual_eta_em_not_applied_twice=True,
                actual_original_and_adjusted_native_books_retained=True,same_source_gains_used_in_both_passes=True,
                reference_actual_corrections_not_inherited=True,independent_Decimal_hourly_identity_verified=True,
                document_protocol_heating_verified=True,protocol_G_seasonal_emission_efficiency_verified=True,pdf_pages=len(pdf.pages),
                unsigned_document_status=readiness['status'],complete_PENB_accepted=readiness['can_generate_complete_unsigned_penb'],
                full_general_PENB_verified=False,can_issue=False,
                elapsed_seconds=round(time.monotonic()-started,2),
                files={name:hashlib.sha256(content).hexdigest() for name,content in files.items()})
            (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
            return receipt
        finally:
            (output/'http-journal.json').write_text(json.dumps(journal,indent=2)+'\n')
            patch.undo()


def deepcopy_json(value):
    return json.loads(json.dumps(value,allow_nan=False))


if __name__=='__main__':
    name=sys.argv[1]
    if Path(name).name!=name:raise ValueError('Use a new simple artifact directory name.')
    print(json.dumps(run(OUT/name),ensure_ascii=False))
