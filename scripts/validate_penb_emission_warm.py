#!/usr/bin/env python3
"""Real annual prepared-input -> monthly embedded emission -> working PENB.

Monthly Eq1–15 is selected explicitly for the WHOLE emission stage.  The
Decimal oracle below derives monthly operands from the unadjusted native M2
and original climate, without calling any emission-completion helper.  Hourly
allocation is checked only as accounting through a fixed linear gas chain.
"""
from __future__ import annotations

import csv
from decimal import Decimal,localcontext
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
OUT = ROOT/'artifacts/penb-emission-warm-2026-10-29'
OLD_SINGULAR_SLOTS = (3636,3637,4142,4143,4144,4214,4259,5342,5411,5773,5774,6111,6112)


def close(a,b,*,absolute=1e-9):
    assert math.isfinite(a) and math.isfinite(b),(a,b)
    assert abs(a-b) <= absolute,(a,b,a-b)


def independent_monthly(hours,heat):
    """Independent complete-month Decimal Eq8; no denominator threshold/clip.

    The scenario independently declares .5+.7+.2-.1+.4=1.7K.  There is no
    heating-only weather sampling and no per-hour exterior denominator.
    """
    assert len(hours) == len(heat) == 8760
    periods=[];rows=[]
    with localcontext() as ctx:
        ctx.prec=45
        d=lambda n:Decimal(str(n))
        delta=Decimal('1.7');embedded_delta=Decimal('.4')
        for month in range(1,13):
            positions=[i for i,h in enumerate(hours) if h['month'] == month]
            assert len({hours[i]['heating_setpoint_c'] for i in positions}) == 1
            target=d(hours[positions[0]]['heating_setpoint_c'])
            outdoor=sum((d(hours[i]['temperature_c']) for i in positions),Decimal(0))/len(positions)
            denominator=target+delta-outdoor
            need=sum((d(heat[i]) for i in positions),Decimal(0))
            assert not need or denominator>0
            loss=need*delta/denominator if need else Decimal(0)
            factor=1+delta/denominator if need else Decimal(1)
            periods.append(dict(month=month,hours=len(positions),initial_indoor_temperature_c=float(target),
                mean_outdoor_temperature_c=float(outdoor),increment_k=float(delta),
                equivalent_indoor_temperature_c=float(target+delta),temperature_difference_k=float(denominator),
                original_M2_output_kwh=float(need),emission_loss_kwh=float(loss),
                required_emission_input_kwh=float(need+loss),demand_factor=float(factor)))
            for i in positions:
                q=d(heat[i]);required=q*factor
                rows.append(dict(hour_of_year=i+1,month=month,original_M2_output_kwh=float(q),
                    required_emission_input_kwh=float(required),emission_loss_kwh=float(required-q),
                    embedded_loss_kwh=float(q*embedded_delta/denominator) if q else 0.))
    return periods,rows


def _csv(archive,name):
    return list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(name)).decode())))


def run(output):
    import pytest
    from pypdf import PdfReader
    from test_penb_emission_warm_pipeline import prepared_api_case,emission_input,METHOD,POLICY
    from backend import penb_pipeline

    output.mkdir(parents=True,exist_ok=False)
    (output/'README.txt').write_text('Explicit calendar-month EN15316-2 Eq1–15 emission method.\n'
        'Whole emission-stage corrections1.7K include a positive0.4K embedded contribution.\n'
        'One actual native M2 pass, two independently prescribed references.\n'
        'Hourly heat disaggregation is accounting only; no Eq20 fallback, clamp, absent heat or weather fitting.\n'
        'This finite linear gas witness is not complete general PENB approval or issuance.\n')
    journal=[];patch=pytest.MonkeyPatch();started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='penb-emission-monthly-') as temporary:
        try:
            client,doc,body=prepared_api_case(Path(temporary),patch)
            implementation=penb_pipeline.implementation()
            def call(method,path,value=None,*,binary=False):
                r=client.request(method,path,json=value)
                journal.append(dict(method=method,path=path,status=r.status_code,
                    request_sha256=hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest() if value is not None else None,
                    response_sha256=hashlib.sha256(r.content).hexdigest()))
                assert r.status_code == 200,(path,r.text[:2000])
                return r.content if binary else r.json()
            schema=call('GET','/api/penb/pipeline/schema')
            assert METHOD in json.dumps(schema)
            preview=call('POST',f'/api/projects/{doc.id}/penb/pipeline/preview',body)
            assert preview['ready_to_calculate'] and not preview['can_issue'],preview.get('blockers')
            assert preview['configuration']['heating_emission'] == emission_input()
            (output/'preview.json').write_text(json.dumps(preview,ensure_ascii=False))
            (output/'source-project.json').write_text(doc.model_dump_json())
            job=call('POST',f'/api/projects/{doc.id}/penb/pipeline/run',
                {**body,'preview_sha256':preview['preview_sha256']})
            last=None
            while job['status'] in ('queued','running'):
                if last != job.get('progress'):
                    last=job.get('progress')
                    print(json.dumps(dict(stage=last,elapsed_seconds=round(time.monotonic()-started,1))),flush=True)
                if time.monotonic()-started>1200:
                    raise TimeoutError('Monthly annual source-to-document witness exceeded1200s.')
                time.sleep(2);job=call('GET','/api/jobs/'+job['id'])
            (output/'job.json').write_text(json.dumps(job,ensure_ascii=False))
            assert job['status'] == 'complete',job.get('error')
            result=job['result']
            files={name:call('GET',result['files'][name],binary=True) for name in
                ('result.json','pipeline-readiness.json','protocol-data.json','penb.pdf','replay.zip')}
            for name,content in files.items():(output/name).write_bytes(content)
            protocol=json.loads(files['protocol-data.json']);readiness=json.loads(files['pipeline-readiness.json'])
            assert not result['can_issue'] and not readiness['can_issue']
            audit=result['cases']['actual']['systems']['heating_emission_audit']
            case_rows=[];retained_slots=[];warm_heat=[]
            with zipfile.ZipFile(io.BytesIO(files['replay.zip'])) as archive:
                assert 'actual-emission-M2-pair.json.gz' not in archive.namelist()
                book=json.loads(gzip.decompress(archive.read('actual-emission-period-book.json.gz')))
                assert book['source_receipt']['native_M2_calls'] == 1
                assert set(book['thermal_results']) == set(book['physical_inputs']) == {'original'}
                assert book['emission']['calculation_interval'] == 'calendar_month'
                assert book['emission']['hourly_embedded_loss_prediction'] is False
                assert result['cases']['actual']['recoverable_loss_iterations'] == 1
                original=json.loads(gzip.decompress(archive.read('actual-physical-input.json.gz')))
                assert original == book['physical_inputs']['original']
                native=original['zones'][0];hours=native['hours'][744:]
                assert native['id'] == 'z' and native['heating_capacity_w'] == 20000
                heat=[max(row['zones']['z']['power_w'],0)/1000 for row in book['thermal_results']['original']['hourly']]
                expected_periods,expected_rows=independent_monthly(hours,heat)
                assert len(book['emission']['periods']) == 12
                for observed,expected in zip(book['emission']['periods'],expected_periods):
                    for key,value in expected.items():close(observed[key],value)
                actual=_csv(archive,'actual-systems.csv.gz');zones=_csv(archive,'actual-zones.csv.gz')
                assert len(actual) == len(zones) == len(book['emission']['hourly']) == 8760
                required_columns={'heating_emission_input_kwh','heating_emission_loss_kwh',
                    'heating_original_M2_output_kwh','heating_embedded_loss_kwh'}
                assert required_columns <= set(actual[0])
                assert 'heating_adjusted_M2_output_kwh' not in actual[0]
                for i,(row,zone,source,expected) in enumerate(zip(actual,zones,hours,expected_rows)):
                    close(heat[i],max(float(zone['power_w']),0)/1000,absolute=1e-11)
                    for field,port in [('heating_original_M2_output_kwh','original_M2_output_kwh'),
                            ('heating_emission_input_kwh','required_emission_input_kwh'),
                            ('heating_emission_loss_kwh','emission_loss_kwh'),
                            ('heating_embedded_loss_kwh','embedded_loss_kwh')]:
                        close(float(row[field]),expected[port])
                    for field,value in expected.items():close(book['emission']['hourly'][i][field],value)
                    close(float(row['heating_kwh']),expected['required_emission_input_kwh']/.9/.9)
                    if i+1 in OLD_SINGULAR_SLOTS:
                        retained_slots.append(dict(hour=i+1,original_heating_need_kwh=heat[i],
                            required_emission_input_kwh=expected['required_emission_input_kwh'],
                            outdoor_c=source['temperature_c'],original_target_c=source['heating_setpoint_c']))
                    if heat[i]>0 and source['temperature_c']>=source['heating_setpoint_c']:
                        warm_heat.append(dict(hour=i+1,need_kwh=heat[i],outdoor_c=source['temperature_c']))
                assert len(retained_slots) == 13 and warm_heat
                totals={key:math.fsum(row[key] for row in expected_rows) for key in expected_rows[0] if key.endswith('_kwh')}
                assert totals['embedded_loss_kwh']>0 and totals['emission_loss_kwh']>totals['embedded_loss_kwh']
                for key,value in totals.items():
                    close(audit['totals'][key],value,absolute=1e-7)
                    close(book['emission']['totals'][key],value,absolute=1e-7)
                actual_systems=result['cases']['actual']['systems']
                annual=totals['required_emission_input_kwh']/.9/.9
                close(actual_systems['carrier_end_uses_kwh']['gas']['heating'],annual,absolute=1e-7)
                close(math.fsum(m['carrier_end_uses_kwh']['gas']['heating'] for m in actual_systems['monthly']),annual,absolute=1e-7)
                close(protocol['annual_delivered_by_carrier_and_use_kwh']['gas']['heating'],annual,absolute=1e-7)
                from backend.penb_protocol_acceptance import systems_table
                shown=next(row for row in systems_table(result)['services'] if row['service']=='heating')
                close(shown['emission_efficiency'],totals['original_M2_output_kwh']/totals['required_emission_input_kwh'])
                assert shown['emission_method'] == METHOD
                assert shown['neutral_aggregate_emission_efficiency_not_reported']
                case_rows.append(dict(case='actual',hours=8760,original_heating_need_kwh=totals['original_M2_output_kwh'],
                    required_emission_input_kwh=totals['required_emission_input_kwh'],
                    emission_loss_kwh=totals['emission_loss_kwh'],embedded_loss_diagnostic_kwh=totals['embedded_loss_kwh'],
                    delivered_gas_heating_kwh=annual))
                for name in ('reference','reference_requirement'):
                    rows=_csv(archive,name+'-systems.csv.gz');zrows=_csv(archive,name+'-zones.csv.gz')
                    physical=json.loads(gzip.decompress(archive.read(name+'-physical-input.json.gz')))
                    rhours=physical['zones'][0]['hours'][744:]
                    assert len(rows)==len(zrows)==len(rhours)==8760
                    assert [h['heating_setpoint_c'] for h in rhours]==[h['heating_setpoint_c'] for h in hours]
                    gas=[]
                    for row,zone in zip(rows,zrows):
                        expected=max(float(zone['power_w']),0)/1000/.88/.9/.92
                        close(float(row['heating_kwh']),expected);gas.append(expected)
                    s=result['cases'][name]['systems'];policy=s['heating_emission_reference_policy']
                    assert policy['method']==POLICY and policy['prescribed_emission_efficiency']==.88
                    assert policy['actual_corrections_applied'] is False and policy['actual_component_not_inherited'] is True
                    close(s['carrier_end_uses_kwh']['gas']['heating'],math.fsum(gas),absolute=1e-7)
                    case_rows.append(dict(case=name,hours=8760,reference_policy=POLICY,
                        emission_efficiency=.88,actual_temperature_corrections_inherited=False,
                        delivered_gas_heating_kwh=math.fsum(gas)))
            assert penb_pipeline.implementation()==implementation
            pdf=PdfReader(io.BytesIO(files['penb.pdf']))
            assert len(pdf.pages)>0 and files['penb.pdf'].startswith(b'%PDF-')
            receipt=dict(status='passed',actual_public_api_and_worker=True,isolated_store=True,
                solver_stubs=False,vendor_results_used=False,source_implementation_sha256=implementation['sha256'],
                source_heating_emission=emission_input(),method=METHOD,cases=case_rows,hours=26280,
                actual_native_M2_calls=1,reference_native_M2_calls=2,
                complete_calendar_months=expected_periods,retained_old_singular_hour_slots=retained_slots,
                positive_original_heating_at_or_above_original_target=warm_heat,
                monthly_whole_emission_stage_selected_explicitly=True,hourly_Eq20_modified_or_fallback_used=False,
                hourly_allocation_is_accounting_only=True,source_positive_embedded_increment_k=.4,
                original_M2_need_separated_from_emission_input=True,actual_eta_em_not_applied_twice=True,
                independent_Decimal_monthly_and_hourly_accounting_verified=True,
                reference_actual_corrections_not_inherited=True,protocol_G_efficiency_verified=True,pdf_pages=len(pdf.pages),
                unsigned_document_status=readiness['status'],complete_PENB_accepted=readiness['can_generate_complete_unsigned_penb'],
                full_general_PENB_verified=False,can_issue=False,elapsed_seconds=round(time.monotonic()-started,2),
                files={name:hashlib.sha256(data).hexdigest() for name,data in files.items()})
            (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
            return receipt
        finally:
            (output/'http-journal.json').write_text(json.dumps(journal,indent=2)+'\n')
            patch.undo()


if __name__=='__main__':
    name=sys.argv[1]
    if Path(name).name!=name:raise ValueError('Use a new simple artifact directory name.')
    print(json.dumps(run(OUT/name),ensure_ascii=False))
