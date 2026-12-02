#!/usr/bin/env python3
"""Replay a source-pinned, pre-extension lighting numeric baseline.

The fixture was frozen before this extension.  It is never a production input,
method authority, vendor target or permission to issue a PENB.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_climate, penb_lighting, penb_profiles

OUT = ROOT / 'artifacts/penb-independent-closures-2026-10-29'
BASELINE_SHA = 'ecf07cd7b47b927bcd78d89e45764873e56d1deabbed4c70567db81cecfda210'


def numeric_preservation():
    frozen = OUT / 'legacy-numeric-baseline001.json.gz'
    assert hashlib.sha256(frozen.read_bytes()).hexdigest() == BASELINE_SHA
    cases = json.loads(gzip.decompress(frozen.read_bytes()))
    profile = penb_profiles.expand('Obyt2')
    weather = penb_climate.hourly()
    receipts = []
    for case in cases:
        result = penb_lighting.project(
            penb_lighting.ProjectLighting.model_validate(case['spec']),
            profile, weather, 80., .7,
            reference=case['reference'], residential=True)
        assert len(result['hourly']) == len(case['hourly']) == 8760
        fields = 0
        for i, (old, new) in enumerate(zip(case['hourly'], result['hourly'])):
            for key, value in old.items():
                # Preserve actual IEEE754 values, not only rounded annual sums.
                assert type(new[key]) is type(value), (case['mode'], i, key)
                assert new[key].hex() == value.hex(), (case['mode'], i, key, value, new[key])
                fields += 1
        assert result['total_kwh'].hex() == case['total_kwh'].hex()
        receipts.append(dict(mode=case['mode'], daylight=case['daylight'],
            reference=case['reference'], hours=8760, unchanged_numeric_fields=fields,
            annual_kwh=result['total_kwh'], bitwise_unchanged=True))
    return dict(status='passed', baseline_sha256=BASELINE_SHA,
        baseline_fixed_before_extension=True, cases=receipts,
        hours=sum(r['hours'] for r in receipts),
        numeric_fields=sum(r['unchanged_numeric_fields'] for r in receipts),
        scope='Preservation of eight legacy lighting paths; not a normative method certificate.',
        can_issue=False)


def annual_api_roundtrip(output):
    """Execute the real worker in an isolated store, with no solver stubs.

    This witness tests the selected lighting input -> annual service book ->
    protocol/PDF transport. Other method/document gates remain authoritative.
    A successful worker is not mislabelled a complete or issued PENB.
    """
    import csv
    import io
    import math
    import tempfile
    import zipfile
    import pytest
    from pypdf import PdfReader
    sys.path.insert(0, str(ROOT/'tests'))
    from test_penb_lighting_prepared_pipeline import pipeline_case, independent_illumination

    output.mkdir(parents=True, exist_ok=False)
    monkeypatch = pytest.MonkeyPatch()
    journal = []
    with tempfile.TemporaryDirectory(prefix='penb-lighting-independent-') as temporary:
        try:
            client, doc, spec, body = pipeline_case.__wrapped__(Path(temporary), monkeypatch)
            def call(method, path, value=None, binary=False):
                response = client.request(method, path, json=value)
                journal.append(dict(method=method, path=path, status=response.status_code,
                    response_sha256=hashlib.sha256(response.content).hexdigest()))
                assert response.status_code == 200, (path, response.text[:1000])
                return response.content if binary else response.json()
            preview = call('POST', f'/api/projects/{doc.id}/penb/pipeline/preview', body)
            assert preview['ready_to_calculate'] and not preview['can_issue']
            (output/'preview.json').write_text(json.dumps(preview, ensure_ascii=False))
            job = call('POST', f'/api/projects/{doc.id}/penb/pipeline/run',
                {**body, 'preview_sha256': preview['preview_sha256']})
            started, last = time.monotonic(), None
            while job['status'] in ('queued', 'running'):
                if job.get('progress') != last:
                    last = job.get('progress')
                    print(json.dumps(dict(stage=last, elapsed_seconds=round(time.monotonic()-started, 1))), flush=True)
                if time.monotonic()-started > 900:
                    raise TimeoutError('Isolated annual lighting worker exceeded900s.')
                time.sleep(2)
                job = call('GET', '/api/jobs/'+job['id'])
            (output/'job.json').write_text(json.dumps(job,ensure_ascii=False))
            assert job['status'] == 'complete', job.get('error')
            result = job['result']
            downloaded = {name:call('GET', result['files'][name], binary=True)
                for name in ('result.json','pipeline-readiness.json','protocol-data.json','penb.pdf','replay.zip')}
            for name, content in downloaded.items():
                (output/name).write_bytes(content)
            protocol = json.loads(downloaded['protocol-data.json'])
            readiness = json.loads(downloaded['pipeline-readiness.json'])
            summaries = []
            with zipfile.ZipFile(io.BytesIO(downloaded['replay.zip'])) as archive:
                for case, reference in [('actual',False),('reference',True),('reference_requirement',True)]:
                    expected = [v/1000 for v in independent_illumination(spec, reference=reference)]
                    text = gzip.decompress(archive.read(case+'-systems.csv.gz')).decode('utf-8')
                    rows = list(csv.DictReader(io.StringIO(text)))
                    assert len(rows) == len(expected) == 8760
                    differences = [abs(float(row['lighting_kwh'])-value) for row, value in zip(rows, expected)]
                    assert max(differences) < 1e-13
                    energy = math.fsum(expected)
                    systems = result['cases'][case]['systems']
                    assert abs(systems['end_uses']['lighting']-energy) < 1e-9
                    assert abs(math.fsum(m['end_uses']['lighting'] for m in systems['monthly'])-energy) < 1e-9
                    assert abs(systems['carrier_end_uses_kwh']['electricity']['lighting']-energy) < 1e-9
                    summaries.append(dict(case=case,hours=8760,lighting_kwh=energy,
                        maximum_hourly_difference_kwh=max(differences)))
            assert abs(protocol['annual_delivered_by_carrier_and_use_kwh']['electricity']['lighting']-summaries[0]['lighting_kwh']) < 1e-9
            pdf = PdfReader(io.BytesIO(downloaded['penb.pdf']))
            assert len(pdf.pages) > 0 and downloaded['penb.pdf'].startswith(b'%PDF-')
            assert result['can_issue'] is False and readiness['can_issue'] is False
            receipt = dict(status='passed', actual_public_api_and_worker=True,
                isolated_store=True, solver_stubs=False, vendor_results_used=False,
                cases=summaries, hours=sum(s['hours'] for s in summaries),
                document_protocol_lighting_verified=True, pdf_pages=len(pdf.pages),
                unsigned_document_status=readiness['status'],
                complete_PENB_accepted=readiness['can_generate_complete_unsigned_penb'],
                full_general_PENB_verified=False, can_issue=False,
                elapsed_seconds=round(time.monotonic()-started, 2),
                files={name:hashlib.sha256(content).hexdigest() for name,content in downloaded.items()})
            (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
            return receipt
        finally:
            (output/'http-journal.json').write_text(json.dumps(journal,indent=2)+'\n')
            monkeypatch.undo()


if __name__ == '__main__':
    receipt = numeric_preservation()
    target = OUT / 'legacy-numeric-preservation001.json'
    target.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps({k: receipt[k] for k in ['status', 'hours', 'numeric_fields', 'can_issue']}))
    if '--annual' in sys.argv:
        name = sys.argv[sys.argv.index('--annual')+1]
        if Path(name).name != name:
            raise ValueError('Use a new simple artifact directory name.')
        annual = annual_api_roundtrip(OUT/name)
        print(json.dumps(annual, ensure_ascii=False))
