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


def test_evidence_to_annual_document_with_foreign_pipe_pump_and_dhw(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-data');store.init()
    original=demo_document('foreign-methods-synthetic');original.name='SYNTETICKÁ ZKOUŠKA - potrubí, čerpadlo a rozvod TV'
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
    from test_penb_distribution import circuit
    from test_penb_foreign_methods import geometry,water_distribution
    from backend.penb_distribution import Circuit
    raw_circuit=circuit(ids[0],operation_mode='load_proportional_runtime',nominal_emitter_input_kw=20).model_dump(mode='json')
    raw_circuit['served_zone_ids']=ids
    raw_circuit['pipes'][0].update(geometry=geometry().model_dump(mode='json'),linear_transmittance_w_mk=None,equivalent_length_m=2)
    raw_circuit['pump'].update(control_c1=1,control_c2=0,power_curve=[dict(flow_m3_h=0,electrical_kw=.004),dict(flow_m3_h=.5,electrical_kw=.012),dict(flow_m3_h=1,electrical_kw=.02)])
    cfg.heating_circuits=[Circuit.model_validate(raw_circuit)]
    cfg.heating.distribution_efficiency=1;cfg.heating.recoverable_distribution_fraction=0
    cfg.dhw_distribution=water_distribution(ids[0])
    cfg.dhw_distribution.circulation[0].off_mean_water_c=50.
    cfg.dhw_distribution.source_basis.locator+="; synthetic annual fixture: declared mean off-water 50 C, not inferred from a building"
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
        detail=actual['systems']['dhw_distribution']
        assert detail['maximum_balance_error_kwh']<1e-10
        assert detail['annual_flows_kwh']['circulation_off_loss_kwh']>0
        assert abs(detail['annual_flows_kwh']['auxiliary_electricity_kwh']-87.6)<1e-9
        assert actual['systems']['heating_circuits'][0]['pipes'][0]['geometry_calculation']['international_equation_reviewed']
        import fitz
        with fitz.open(stream=client.get(result['files']['report.pdf']).content,filetype='pdf') as pdf:
            text=''.join(p.get_text() for p in pdf)
            assert 'Jednosměrný přenos' in text and 'EN-15316-4-1:2017-efficiency-points' in text
            assert 'iso52016_b14' in text
            assert 'Rozvody teplé vody' in text and 'insulated_air' in text
        source=store.DATA/'penb-assessments'/doc.id/job['id']
        qa=Path(os.environ['REBUILD_PENB_QA_ROOT']) if os.environ.get('REBUILD_PENB_QA_ROOT') else tmp_path/'qa'
        destination=qa/'pipe-pump-dhw';destination.mkdir(parents=True,exist_ok=True)
        for name in ['report.pdf','result.json','configuration.json','protocol-data.json','enex-handoff.json','replay.zip']:
            (destination/name).write_bytes((source/name).read_bytes())
        package(result,qa/'runtime')
    assert store.get(doc.id).model_dump_json()==before
