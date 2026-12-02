#!/usr/bin/env python3
"""Real hourly A24 wet-floor factor + photovoltaic prepared-input witness.

The exact national factor is source-selected explicitly.  The independent
Decimal oracle below checks the existing hourly service route, positive warm
room loads, PV production/priority and both separate statutory references.
Neither Eq20 nor a monthly disaggregation enters this calculation.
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

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
OUT=ROOT/'artifacts/penb-emission-warm-2026-10-29'


def close(a,b,*,absolute=1e-9):
    assert math.isfinite(a) and math.isfinite(b),(a,b)
    assert abs(a-b)<=absolute,(a,b,a-b)


def independent_hour(q,irradiance,lighting,other):
    with localcontext() as ctx:
        ctx.prec=45;d=lambda n:Decimal(str(n))
        gas=d(q)/Decimal('.83')/Decimal('.9')/Decimal('.9')
        pv=d(irradiance)*Decimal('3.8')/1000
        onsite=min(pv,d(lighting));remaining=pv-onsite
        onsite_other=min(remaining,d(other));export=remaining-onsite_other
        grid=d(lighting)-onsite;gridother=d(other)-onsite_other
        return {key:float(value) for key,value in dict(gas_heating_kwh=gas,
            pv_kwh=pv,onsite_regulated_kwh=onsite,grid_regulated_kwh=grid,
            export_kwh=export,grid_all_kwh=grid+gridother).items()}


def _csv(archive,name):
    return list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(name)).decode())))


def run(output):
    import pytest
    from pypdf import PdfReader
    from test_penb_floor_factor_pipeline import prepared_api_case,factor_input,METHOD
    from backend import penb_pipeline

    output.mkdir(parents=True,exist_ok=False)
    (output/'README.txt').write_text('Explicit CzechA24wet-hydronic-floor/reference-room factor0.83.\n'
        'Authored synthetic building and controller facts, not a Vranovbuilding claim.\n'
        'Actual original8760M2roomneed is transferred once through factor.83/distribution.9/generation.9.\n'
        'Explicit3.8kWp method6PV and noexportbenefit accounting retain actualhourlygeneration.\n'
        'No embeddedEq20, no monthlyallocation, no battery/preheater, no whole-PENBapproval or issuance.\n')
    patch=pytest.MonkeyPatch();journal=[];started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='penb-floor-factor-') as temporary:
        try:
            client,doc,body=prepared_api_case(Path(temporary),patch)
            implementation=penb_pipeline.implementation()
            def call(method,path,value=None,*,binary=False):
                r=client.request(method,path,json=value)
                journal.append(dict(method=method,path=path,status=r.status_code,
                    request_sha256=hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest() if value is not None else None,
                    response_sha256=hashlib.sha256(r.content).hexdigest()))
                assert r.status_code==200,(path,r.text[:2200])
                return r.content if binary else r.json()
            schema=call('GET','/api/penb/pipeline/schema');assert METHOD in json.dumps(schema)
            preview=call('POST',f'/api/projects/{doc.id}/penb/pipeline/preview',body)
            assert preview['ready_to_calculate'] and not preview['can_issue'],preview.get('blockers')
            assert preview['configuration']['heating_emission_factor']==factor_input()
            assert 'heating_emission' not in preview['configuration']
            assert preview['configuration']['heating']['emission_efficiency']==.83
            (output/'preview.json').write_text(json.dumps(preview,ensure_ascii=False))
            (output/'source-project.json').write_text(doc.model_dump_json())
            job=call('POST',f'/api/projects/{doc.id}/penb/pipeline/run',{**body,'preview_sha256':preview['preview_sha256']})
            last=None
            while job['status'] in ('queued','running'):
                if last!=job.get('progress'):
                    last=job.get('progress');print(json.dumps(dict(stage=last,elapsed_seconds=round(time.monotonic()-started,1))),flush=True)
                if time.monotonic()-started>1200:raise TimeoutError('Annual floor-factorPV witness exceeded1200s.')
                time.sleep(2);job=call('GET','/api/jobs/'+job['id'])
            (output/'job.json').write_text(json.dumps(job,ensure_ascii=False))
            assert job['status']=='complete',job.get('error')
            result=job['result'];files={name:call('GET',result['files'][name],binary=True) for name in
                ('result.json','pipeline-readiness.json','protocol-data.json','penb.pdf','replay.zip')}
            for name,data in files.items():(output/name).write_bytes(data)
            protocol=json.loads(files['protocol-data.json']);readiness=json.loads(files['pipeline-readiness.json'])
            assert not result['can_issue'] and not readiness['can_issue']
            cases=[];warm=[]
            with zipfile.ZipFile(io.BytesIO(files['replay.zip'])) as archive:
                assert not any('emission-M2-pair' in name or 'emission-period-book' in name for name in archive.namelist())
                original=json.loads(gzip.decompress(archive.read('actual-physical-input.json.gz')))
                services=json.loads(gzip.decompress(archive.read('services-input.json.gz')))
                hours=original['zones'][0]['hours'][744:]
                rows=_csv(archive,'actual-systems.csv.gz');zones=_csv(archive,'actual-zones.csv.gz')
                assert len(hours)==len(rows)==len(zones)==8760
                plane=services['pv_irradiation_w_m2'];lights=services['zones']['z']['lighting_kwh'];other=services['other_electricity_kwh']
                assert len(plane)==len(lights)==len(other)==8760
                assert 'heating_adjusted_M2_output_kwh' not in rows[0]
                assert 'heating_monthly_allocated_input_kwh' not in rows[0]
                expected=[];needs=[]
                for i,(row,zone,h) in enumerate(zip(rows,zones,hours)):
                    q=max(float(zone['power_w']),0)/1000;needs.append(q)
                    v=independent_hour(q,plane[i],lights[i],other[i]);expected.append(v)
                    close(float(row['heating_kwh']),v['gas_heating_kwh'])
                    close(float(row['lighting_kwh']),lights[i])
                    for key in ('pv_kwh','onsite_regulated_kwh','grid_regulated_kwh','export_kwh','grid_all_kwh'):
                        close(float(row[key]),v[key])
                    if q>0 and h['temperature_c']>=h['heating_setpoint_c']:
                        warm.append(dict(hour=i+1,original_need_kwh=q,gas_heating_kwh=v['gas_heating_kwh'],
                            outdoor_c=h['temperature_c'],target_c=h['heating_setpoint_c']))
                assert warm
                totals={key:math.fsum(v[key] for v in expected) for key in expected[0]}
                actual=result['cases']['actual'];systems=actual['systems']
                need=math.fsum(needs)
                close(actual['thermal']['annual_heating_need_kwh'],need,absolute=1e-7)
                close(systems['carrier_end_uses_kwh']['gas']['heating'],totals['gas_heating_kwh'],absolute=1e-7)
                close(math.fsum(m['carrier_end_uses_kwh']['gas']['heating'] for m in systems['monthly']),totals['gas_heating_kwh'],absolute=1e-7)
                close(systems['carrier_end_uses_kwh']['electricity']['lighting'],totals['grid_regulated_kwh'],absolute=1e-7)
                close(systems['carrier_end_uses_kwh']['onsite_solar']['lighting'],totals['onsite_regulated_kwh'],absolute=1e-7)
                close(systems['storage']['totals']['pv_kwh'],totals['pv_kwh'],absolute=1e-7)
                close(protocol['annual_delivered_by_carrier_and_use_kwh']['gas']['heating'],totals['gas_heating_kwh'],absolute=1e-7)
                from backend.penb_protocol_acceptance import systems_table
                shown=next(r for r in systems_table(result)['services'] if r['service']=='heating')
                close(shown['emission_efficiency'],.83)
                assert shown['emission_method']==METHOD
                assert shown['emission_efficiency_origin']=='CSN730331-1:2020_A24_typical_wet_floor_reference_room'
                factor_review=result['verification_scope']['heating_emission_factor_acceptance']
                assert factor_review['source_bound_hourly_factor_verified'] is True,factor_review
                pv_review=result['verification_scope']['photovoltaic_accounting_acceptance']
                assert pv_review['status']=='verified_component_for_declared_scope',pv_review.get('reasons')
                assert pv_review['PV_plane_verified'] and pv_review['production_verified'] and pv_review['results_checked']
                cases.append(dict(case='actual',hours=8760,original_heating_need_kwh=need,
                    factor=.83,delivered_gas_heating_kwh=totals['gas_heating_kwh'],PV_generation_kwh=totals['pv_kwh'],
                    PV_EPB_self_consumption_kwh=totals['onsite_regulated_kwh'],PV_grid_export_kwh=totals['export_kwh']))
                for name in ('reference','reference_requirement'):
                    refrows=_csv(archive,name+'-systems.csv.gz');refzones=_csv(archive,name+'-zones.csv.gz')
                    physical=json.loads(gzip.decompress(archive.read(name+'-physical-input.json.gz')))
                    rhours=physical['zones'][0]['hours'][744:]
                    assert len(refrows)==len(refzones)==len(rhours)==8760
                    assert [h['heating_setpoint_c'] for h in rhours]==[h['heating_setpoint_c'] for h in hours]
                    gas=[]
                    for row,zone in zip(refrows,refzones):
                        q=max(float(zone['power_w']),0)/1000/.88/.9/.92
                        close(float(row['heating_kwh']),q);gas.append(q)
                        assert float(row['pv_kwh'])==float(row['onsite_regulated_kwh'])==0
                    s=result['cases'][name]['systems']
                    close(s['carrier_end_uses_kwh']['gas']['heating'],math.fsum(gas),absolute=1e-7)
                    assert s['storage']['totals']['pv_kwh']==0
                    cases.append(dict(case=name,hours=8760,factor=.88,actual_PV_inherited=False,
                        delivered_gas_heating_kwh=math.fsum(gas)))
            assert penb_pipeline.implementation()==implementation
            pdf=PdfReader(io.BytesIO(files['penb.pdf']));assert len(pdf.pages)>0
            receipt=dict(status='passed',actual_public_API_and_worker=True,isolated_store=True,
                source_implementation_sha256=implementation['sha256'],factor_source=factor_input(),cases=cases,
                hours=26280,positive_original_warm_heating_hours=warm,
                actual_factor_applied_once=.83,reference_factor_independently_prescribed=.88,
                source_bound_hourly_factor_independent_review_verified=True,
                hourlyPV_generation_and_priority_verified=True,separate_PV_component_verified=True,
                hourly_Eq20_used=False,monthly_allocation_used=False,extra_M2_pair_export_absent=True,
                protocol_G_factor_verified=True,solver_stubs=False,vendor_fitting=False,
                pdf_pages=len(pdf.pages),unsigned_document_status=readiness['status'],
                full_general_PENB_verified=False,can_issue=False,elapsed_seconds=round(time.monotonic()-started,2),
                files={name:hashlib.sha256(data).hexdigest() for name,data in files.items()})
            (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
            return receipt
        finally:
            (output/'http-journal.json').write_text(json.dumps(journal,indent=2)+'\n');patch.undo()


if __name__=='__main__':
    name=sys.argv[1]
    if Path(name).name!=name:raise ValueError('Use a new simple artifact directory name.')
    print(json.dumps(run(OUT/name),ensure_ascii=False))
