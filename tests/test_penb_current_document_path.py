"""Source-bound intake to an unsigned WORKING PDF with new current methods.

The geometry is explicitly synthetic; this test is not an independent public
full-PENB acceptance case and never writes to the user's project database.
"""
import json,os
from pathlib import Path
from fastapi.testclient import TestClient
from backend import store,penb,penb_workflow as workflow,penb_assessment as assessment
from backend.penb_assessment_models import RunRequest,Construction
from backend.penb_document import DocumentData
from backend.models import demo_document
from backend.app import app
from test_penb_workflow import supplied
from test_penb_document_data import metadata
from test_penb_tapered import assembly as tapered_assembly
from test_penb_fastener_geometry import assembly as anchor_assembly
from scripts.package_penb_runtime import package


def test_new_methods_from_evidence_to_annual_document_and_frozen_engine(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-data');store.init()
    original=demo_document('current-methods-synthetic');original.name='SYNTETICKÁ ZKOUŠKA – spádová izolace a kotvy'
    base=store.save(original)
    doc=supplied(base,profile='Obyt1',residential=True)
    cfg=workflow.configuration(doc);cfg.include_sensitivity=False;cfg.zone_coupling='uncoupled_iso52016'
    cfg.document_data=DocumentData.model_validate(metadata(list(cfg.zones)))
    cfg.constructions['roof']=Construction(assembly=tapered_assembly(),capacity_j_m2k=110000)
    cfg.constructions['wall']=Construction(assembly=anchor_assembly('fasteners_recessed_f3_2',penetrated_length_m=.1),capacity_j_m2k=175000)
    raw=cfg.model_dump(mode='json');records=penb.input_map(doc)
    for group,fields in workflow.GROUP_FIELDS.items():
        target=records[group]['value'].setdefault('calculation',{})
        for key in fields:
            if key in raw:target[key]=raw[key]
    for field in ['constructions','reference_un20']:
        records['opaque']['value']['calculation'][field]={k:v for k,v in raw[field].items() if k not in ['window','door']}
        records['openings']['value']['calculation'][field]={k:raw[field][k] for k in ['window','door']}
    for row in records['opaque']['value']['constructions']:
        row['u_w_m2k']=raw['constructions'][row['id']]['u_w_m2k']
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    doc=store.save(doc,expected=base.revision);before=doc.model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post(f'/api/projects/{doc.id}/penb/assessment/preview',json={'revision':doc.revision})
        assert response.status_code==200,response.text
        preview=response.json()
        assert preview['evidence_workflow']['building_inputs']['complete']
        assert preview['construction_calculations']['roof']['tapered_layer_calculation']['films_counted_once']
        assert preview['construction_calculations']['wall']['correction_calculations'][1]['coefficient']<.8
        job=store.new_job(doc.id,'penb-assessment',doc.revision)
        assessment.worker(job,doc,RunRequest(revision=doc.revision,preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft'),preview)
        saved=store.get_job(job['id']);assert saved['status']=='complete',saved.get('error')
        result=saved['result'];assert not result['can_issue'] and not result['full_czech_penb_validated']
        assert all(v=='' for v in result['signature_block'].values())
        import fitz
        pdfdata=client.get(result['files']['report.pdf']).content
        with fitz.open(stream=pdfdata,filetype='pdf') as pdf:
            text=''.join(p.get_text() for p in pdf)
            assert 'Spádová vrstva' in text and 'E.1' in text and 'recessed_perpendicular' in text
            assert all(len(p.get_text().strip().splitlines())>2 for p in pdf)
        source=store.DATA/'penb-assessments'/doc.id/job['id']
        qa=Path(os.environ['REBUILD_PENB_QA_ROOT']) if os.environ.get('REBUILD_PENB_QA_ROOT') else tmp_path/'qa'
        destination=qa/'tapered-and-recessed';destination.mkdir(parents=True,exist_ok=True)
        for name in ['report.pdf','result.json','configuration.json','protocol-data.json','enex-handoff.json','replay.zip']:
            (destination/name).write_bytes((source/name).read_bytes())
        package(result,qa/'runtime')
    assert store.get(doc.id).model_dump_json()==before
