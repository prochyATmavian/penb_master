"""Synthetic evidence -> new branches -> PDF/protocol -> frozen runtime."""
import json,os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import store,penb,penb_workflow as w,penb_assessment as a
from backend.app import app
from backend.models import demo_document
from backend.penb_assessment_models import RunRequest
from backend.penb_document import DocumentData
from test_penb_workflow import supplied
from test_penb_document_data import metadata
from test_penb_shared_supply import configuration as shared_configuration
from test_epb_building import BASIS
from scripts.package_penb_runtime import package


@pytest.mark.parametrize('shared',[False,True])
def test_new_evidence_branches_to_annual_document_and_runtime(tmp_path,monkeypatch,shared):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    original=demo_document('synthetic-new-branches');original.name='SYNTHETIC capacity, zones and protocol'
    base=store.save(original);doc=supplied(base,profile='Obyt1',residential=True)
    cfg=w.configuration(doc);cfg.document_data=DocumentData.model_validate(metadata(list(cfg.zones)));cfg.include_sensitivity=False
    if shared:
        cfg.hot_water.enabled=True;cfg.hot_water.generator.performance=1;cfg.hot_water.generator.auxiliary_active_w=0
        cfg.heating.performance=1;cfg.heating.auxiliary_active_w=0
        cfg.shared_heating_dhw_supply=shared_configuration()
        cfg.shared_heating_dhw_supply.sources[0].heating_available_kw=100.
        cfg.shared_heating_dhw_supply.sources[0].dhw_available_kw=100.
    else:cfg.zone_coupling='uncoupled_iso52016'
    selection=dict(method='iso52016_b14',source_basis=BASIS,mass_class='D',capacity_class='heavy')
    raw=cfg.model_dump(mode='json')
    for name,c in raw['constructions'].items():
        if name not in ['window','door']:
            c['capacity_input']=selection;c['capacity_j_m2k']=175000
    records=penb.input_map(doc)
    if shared:
        records['dhw']['value'].update(installed=True,details='Synthetic shared heat-pump DHW plant with explicit input data.')
        records['heating']['value']['generators']=[dict(id='common')]
    for group,fields in w.GROUP_FIELDS.items():
        target=records[group]['value'].setdefault('calculation',{})
        for key in fields:
            if key in raw:target[key]=raw[key]
    for field in ['constructions','reference_un20']:
        records['opaque']['value']['calculation'][field]={k:v for k,v in raw[field].items() if k not in ['window','door']}
        records['openings']['value']['calculation'][field]={k:raw[field][k] for k in ['window','door']}
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    doc=store.save(doc,expected=base.revision);before=doc.model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post(f'/api/projects/{doc.id}/penb/assessment/preview',json={'revision':doc.revision})
        assert response.status_code==200,response.text
        preview=response.json();assert preview['evidence_workflow']['building_inputs']['complete']
        assert len(preview['construction_capacity_calculations'])==5
        job=store.new_job(doc.id,'penb-assessment',doc.revision)
        a.worker(job,doc,RunRequest(revision=doc.revision,preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft'),preview)
        saved=store.get_job(job['id']);assert saved['status']=='complete',saved.get('error')
        result=saved['result'];protocol=result['protocol']
        import fitz
        with fitz.open(stream=client.get(result['files']['report.pdf']).content,filetype='pdf') as pdf:
            assert all(len(page.get_text().strip().splitlines())>2 for page in pdf), 'Footer-only blank PDF page'
        assert {s['id'] for s in protocol['sections']}==set('ABCDEFGHIJK') and protocol['sections'][0]['data_available']
        specialist=next(s for s in protocol['sections'] if s['id']=='K')
        assert specialist['status']=='awaiting_specialist' and not specialist['required_for_complete_unsigned']
        assert not protocol['can_issue'] and not protocol['can_generate_complete_unsigned_penb']
        assert all(v=='' for v in protocol['signature_block'].values())
        assert result['reference_primary']['zones'][0]['reference_area_m2']==30
        assert not result['reference_capacity_audit']['automatic_scaling']
        if shared:
            assert result['cases']['actual']['systems']['shared_heating_dhw_dispatch']['shared_device_time_counted_once']
            assert all(result['cases'][key]['systems']['shared_heating_dhw_dispatch'] is None for key in ['reference','retrofit','heat_pump'])
            original_water=result['cases']['actual']['systems']['dhw_source_dispatch']['sources']
            for key in ['retrofit','heat_pump']:
                sources=result['cases'][key]['systems']['dhw_source_dispatch']['sources']
                assert sources[0]['carrier']=='electricity' and sources[0]['performance']==2
                assert sources[0]['carrier_input_kwh']==pytest.approx(original_water[0]['carrier_input_kwh'])
            with fitz.open(stream=client.get(result['files']['report.pdf']).content,filetype='pdf') as pdf:
                text=''.join(p.get_text() for p in pdf)
            assert 'přednost TV' in text and 'Tabulka uvádí podíl společných zdrojů' in text
            assert 'Zdroje jsou vyhrazené pro vytápění' not in text and 'řazení paralelní' not in text
        else:
            assert all(row['thermal']['coupling_audit']['method']=='uncoupled_iso52016' for row in result['cases'].values())
        for name in ['protocol-data.json','enex-handoff.json']:
            assert client.get(result['files'][name]).status_code==200
        location=store.DATA/'penb-assessments'/doc.id/job['id']
        qa=Path(os.environ['REBUILD_PENB_QA_ROOT']) if os.environ.get('REBUILD_PENB_QA_ROOT') else tmp_path/'annual-qa'
        target=qa/('shared-dhw' if shared else 'uncoupled-zones');target.mkdir(parents=True,exist_ok=True)
        for name in ['report.pdf','replay.zip','result.json','configuration.json','protocol-data.json','enex-handoff.json']:
            (target/name).write_bytes((location/name).read_bytes())
        package(result,qa/'runtime')
    assert store.get(doc.id).model_dump_json()==before
