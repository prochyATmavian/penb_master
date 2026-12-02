"""New explicit air/capacity/shared-boiler inputs reach annual PDF and replay."""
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
from test_penb_shared_boiler import configuration as shared_configuration
from test_epb_building import BASIS
from scripts.package_penb_runtime import package


def test_evidence_to_annual_document_with_current_capacity_air_and_shared_boiler(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-data');store.init()
    original=demo_document('hourly-systems-synthetic');original.name='SYNTETICKÁ ZKOUŠKA - vzduch, kapacity a společný kotel'
    base=store.save(original);doc=supplied(base,profile='Obyt1',residential=True)
    cfg=workflow.configuration(doc);cfg.include_sensitivity=False
    cfg.zone_coupling='simultaneous_research';cfg.stair_mixing_air_changes=0
    cfg.document_data=DocumentData.model_validate(metadata(list(cfg.zones)))
    ids=list(cfg.zones)
    from backend.penb_airflow import DirectedNetwork
    cfg.directed_airflow=DirectedNetwork(method='iso52016_one_way_airflow',source_basis=BASIS,
        air_capacity_wh_m3k=.3364511111111111,
        transfers=[dict(id='to_'+b,source_zone=a,target_zone=b,flow_m3_h=20) for a,b in zip(ids,ids[1:])],
        outdoor_supply_m3_h={z:20 if z==ids[0] else 0 for z in ids},
        outdoor_exhaust_m3_h={z:20 if z==ids[-1] else 0 for z in ids})
    for k,v in list(cfg.constructions.items()):
        if k in ['window','door']:continue
        raw=v.model_dump(mode='json');raw.pop('capacity_j_m2k');raw.pop('mass_class')
        raw['capacity_input']=dict(method='iso52016_b14',source_basis=BASIS,mass_class='D',capacity_class='medium')
        cfg.constructions[k]=Construction.model_validate(raw)
    cfg.heating.performance=1;cfg.heating.auxiliary_active_w=0;cfg.heating_supply=None
    cfg.hot_water.enabled=True;cfg.hot_water.generator.performance=1;cfg.hot_water.generator.auxiliary_active_w=0
    cfg.shared_heating_dhw_supply=shared_configuration()
    device=cfg.shared_heating_dhw_supply.sources[0]
    device.boiler.recoverable_zone_id=ids[0]
    device.boiler.equipment.nominal_output_kw=40
    device.heating_available_kw=40.;device.dhw_available_kw=40.
    raw=cfg.model_dump(mode='json');records=penb.input_map(doc)
    records['heating']['value']['generators']=[dict(id='common')]
    records['dhw']['value']['installed']=True
    for group,fields in workflow.GROUP_FIELDS.items():
        for key in fields:
            if key in raw:records[group]['value'].setdefault('calculation',{})[key]=raw[key]
    for field in ['constructions','reference_un20']:
        records['opaque']['value']['calculation'][field]={k:v for k,v in raw[field].items() if k not in ['window','door']}
        records['openings']['value']['calculation'][field]={k:raw[field][k] for k in ['window','door']}
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    doc=store.save(doc,expected=base.revision);before=doc.model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post(f'/api/projects/{doc.id}/penb/assessment/preview',json={'revision':doc.revision})
        assert response.status_code==200,response.text
        preview=response.json();assert preview['evidence_workflow']['building_inputs']['complete']
        job=store.new_job(doc.id,'penb-assessment',doc.revision)
        assessment.worker(job,doc,RunRequest(revision=doc.revision,preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft'),preview)
        saved=store.get_job(job['id']);assert saved['status']=='complete',saved.get('error')
        result=saved['result'];actual=result['cases']['actual']
        assert actual['thermal']['directed_airflow_audit']['maximum_volume_balance_error_m3_h']==0
        assert actual['systems']['shared_heating_dhw_dispatch']['detailed_boiler_sources']==['common']
        assert result['construction_capacity_calculations']['wall']['capacity_j_m2k']==110000
        assert not result['can_issue'] and not result['full_czech_penb_validated']
        assert all(v=='' for v in result['signature_block'].values())
        import fitz
        with fitz.open(stream=client.get(result['files']['report.pdf']).content,filetype='pdf') as pdf:
            text=''.join(p.get_text() for p in pdf)
            assert 'Jednosměrný přenos' in text and 'EN-15316-4-1:2017-efficiency-points' in text
            assert 'iso52016_b14' in text
        source=store.DATA/'penb-assessments'/doc.id/job['id']
        qa=Path(os.environ['REBUILD_PENB_QA_ROOT']) if os.environ.get('REBUILD_PENB_QA_ROOT') else tmp_path/'qa'
        destination=qa/'air-capacity-boiler';destination.mkdir(parents=True,exist_ok=True)
        for name in ['report.pdf','result.json','configuration.json','protocol-data.json','enex-handoff.json','replay.zip']:
            (destination/name).write_bytes((source/name).read_bytes())
        package(result,qa/'runtime')
    assert store.get(doc.id).model_dump_json()==before
