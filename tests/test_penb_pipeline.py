"""Real API/preflight/MCP smoke tests, without starting an annual worker.

All data are authored synthetic inputs. A successful preview is readiness to
calculate only, never acceptance of the selected methods or an issued PENB.
"""
from copy import deepcopy
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from backend import store,penb_pipeline as pipeline,penb_pipeline_measures as measures,penb_workflow
from backend.app import app
from backend.models import demo_document
from test_penb_workflow import supplied,replace
from test_penb_legal_scope import request,basis

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-pipeline-2026-10-28/output'


def save(name,payload):
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/('pipeline-smoke-'+name+'.json')).write_text(json.dumps(payload,ensure_ascii=False,indent=2))


@pytest.mark.parametrize('accepted',[False,True])
def test_protocol_exports_only_the_fresh_case_method_decision(accepted):
    protocol=dict(calculation_acceptance_status='not_established_for_complete_used_method_chain',
        sections=[dict(id=k,calculation_validated=False,calculation_status='method_acceptance_not_established',
            status='awaiting_specialist' if k=='K' else 'working_data_available') for k in 'ABCDEFGHIJK'])
    original=deepcopy(protocol)
    review=dict(method_review={'used_method_chain_and_document_complete':accepted},
        can_generate_complete_unsigned_penb=accepted)
    pipeline._bind_protocol_review(protocol,review)
    assert protocol['case_readiness']==review['method_review']
    assert protocol['can_generate_complete_unsigned_penb'] is accepted
    for row,before in zip(protocol['sections'],original['sections']):
        if not accepted or row['id'] in 'AJK':
            assert row==before
        else:
            assert row['calculation_validated'] is True
            assert row['calculation_status']=='verified_for_this_declared_used_method_chain'
    assert protocol['calculation_acceptance_status']==(
        'verified_for_this_declared_used_method_chain' if accepted else original['calculation_acceptance_status'])


def test_prepared_cases_preserve_the_annual_calculation(monkeypatch):
    from backend import penb_pipeline_calculation,penb_project_adapter,penb_reference_calculation
    from backend.penb_assessment_models import Assessment

    doc=supplied(demo_document('SYNTHETIC staged calculation'),profile='Obyt1',residential=True)
    legal=request(area=90);legal['building_id']=doc.id
    body=pipeline.Request(revision=doc.revision,legal_scope=legal)
    preview,compiled,references=pipeline._prepare_run(doc,body)
    assert preview['ready_to_calculate'],preview['blockers']
    cfg=Assessment.model_validate(preview['configuration'])
    direct=penb_pipeline_calculation.calculate(penb_project_adapter.compile_project(doc,cfg),cfg,source_document=doc)
    expected={key:(row['thermal']['input_sha256'],row['thermal']['annual_heating_need_kwh'],
        row['systems']['annual_delivered_kwh']) for key,row in direct['cases'].items()}
    indicators=direct['indicators']
    del direct

    roles=dict(actual=compiled['actual'],**{key:row['case'] for key,row in references.items() if row is not None})
    solved=[]
    coupled=penb_pipeline_calculation.coupled_systems
    def run_role(case,*a,**k):
        role=k['reference_purpose'] or 'actual'
        assert case is roles[role]
        result=coupled(case,*a,**k)
        solved.append(role)
        return result

    def only_for_review(operation):
        def guarded(*a,**k):
            # Independent method review may reconstruct its own operands
            # after the annual solvers; it must not feed them back into a role.
            assert solved==list(roles)
            return operation(*a,**k)
        return guarded

    monkeypatch.setattr(penb_pipeline_calculation,'coupled_systems',run_role)
    monkeypatch.setattr(penb_project_adapter,'compile_project',only_for_review(penb_project_adapter.compile_project))
    monkeypatch.setattr(penb_reference_calculation,'build_references',only_for_review(penb_reference_calculation.build_references))
    staged=penb_pipeline_calculation.calculate(compiled,cfg,source_document=doc,prepared_references=references)
    assert solved==list(roles)
    assert {key:(row['thermal']['input_sha256'],row['thermal']['annual_heating_need_kwh'],
        row['systems']['annual_delivered_kwh']) for key,row in staged['cases'].items()}==expected
    assert staged['indicators']==indicators
    assert 'actual' not in preview and 'services' not in preview


@pytest.fixture
def context(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-synthetic-data');store.init()
    base=store.save(demo_document('SYNTHETIC pipeline API smoke'))
    doc=store.save(supplied(base,profile='Obyt1',residential=True),expected=base.revision)
    legal=request(area=90);legal['building_id']=doc.id
    body=dict(revision=doc.revision,legal_scope=legal)
    # Fail rather than synthesize any answer if preflight unexpectedly runs
    # the annual solver. This is not a positive method stub.
    from backend import epb_building,penb_systems
    def forbidden(*args,**kwargs):pytest.fail('Schema/preview must not execute an annual calculation.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(penb_systems,'calculate',forbidden)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        yield client,doc,body


def test_preview_reports_unsupported_active_ahu_with_zonal_emission(context, monkeypatch):
    from backend import penb_active_systems
    from test_penb_detailed_ahu_main import context as detailed_ahu_context
    from test_penb_emission_network import source_configuration

    client, doc, body = context
    _, configuration = source_configuration()
    _, _, active = detailed_ahu_context()
    # Supply the two typed outcomes normally read from project evidence.
    monkeypatch.setattr(pipeline, '_configuration', lambda *_: (configuration, True))
    monkeypatch.setattr(penb_active_systems, 'workflow', lambda _doc, workflow: (workflow, active))
    response = client.post(f'/api/projects/{doc.id}/penb/pipeline/preview', json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result['ready_to_calculate']
    assert any('Hodinové sdílení EN 15316-2 s aktivní VZT' in item['reason'] for item in result['blockers'])


def test_real_pipeline_schema_state_and_positive_source_bound_preview(context):
    client,doc,body=context;before=store.get(doc.id).model_dump_json()
    schema=client.get('/api/penb/pipeline/schema');assert schema.status_code==200,schema.text
    data=schema.json();assert data['policy']['norms_before_vendor_matching']
    assert data['policy']['automatic_research_scenarios'] is False
    assert data['policy']['implicit_heat_pump_COP'] is False
    assert data['policy']['client_approval_flags'] is False
    assert {'legal_scope','revision'}<=set(data['request']['required'])
    state=client.get(f'/api/projects/{doc.id}/penb/pipeline');assert state.status_code==200,state.text
    assert state.json()['runs']==[] and not state.json()['can_issue']
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json=body)
    assert response.status_code==200,response.text
    preview=response.json();assert preview['ready_to_calculate'],preview['blockers']
    assert preview['operand_source_binding_verified']
    assert preview['legal_binding']['assessment_binding_verified']
    assert preview['questions']==[] and preview['blockers']==[]
    assert not preview['calculation_methods_accepted'] and not preview['can_issue']
    assert len(preview['preview_sha256'])==64
    assert store.get(doc.id).model_dump_json()==before
    assert store.jobs(doc.id)==[]
    save('schema',data)
    save('preview', {key:preview[key] for key in ['version','project_id','revision','preview_sha256','implementation_sha256',
        'legal_scope','legal_binding','operand_source_binding_verified','questions','blockers','ready_to_calculate',
        'calculation_methods_accepted','can_issue','stages']})


def test_api_rejects_revision_and_public_approval_fields_without_creating_job(context):
    client,doc,body=context
    bad={**body,'revision':doc.revision-1}
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json=bad)
    assert response.status_code==409,response.text
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json={**body,'approved':True})
    assert response.status_code==422,response.text
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/run',json=body)
    assert response.status_code==422,response.text
    assert store.jobs(doc.id)==[]


def test_source_drift_is_a_blocker_and_cannot_replace_recorded_configuration(context):
    client,doc,body=context
    cfg=penb_workflow.configuration(doc).model_dump(mode='json')
    cfg['address']='Changed manually outside the source-bound input record'
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json={**body,'configuration':cfg})
    assert response.status_code==200,response.text
    preview=response.json()
    assert not preview['ready_to_calculate'] and not preview['operand_source_binding_verified']
    assert any(row['id']=='configuration_source_binding' for row in preview['blockers'])
    assert penb_workflow.configuration(store.get(doc.id)).address!=cfg['address']
    save('source-drift',dict(blockers=preview['blockers'],questions=preview['questions'],ready_to_calculate=False,can_issue=False))


@pytest.mark.parametrize('field,value,expected',[('building_id','different-building','legal_building_binding'),
    ('energy_reference_area_m2',100.,'legal_assessment_binding')])
def test_legal_scope_must_match_this_building_and_compiled_area(context,field,value,expected):
    client,doc,body=context;body=deepcopy(body);body['legal_scope'][field]=value
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json=body)
    assert response.status_code==200,response.text
    preview=response.json();assert not preview['ready_to_calculate']
    assert any(row['id']==expected for row in preview['blockers'])
    assert not preview['can_issue']


def test_unknown_building_facts_are_questions_but_unsupported_engine_is_not(context):
    client,doc,body=context
    changed=replace(doc,'humidity',lambda row:row.update(value=dict(installed=True,details=dict(type='SYNTHETIC humidifier',power_w=100))))
    changed=store.save(changed,expected=doc.revision)
    body=deepcopy(body);body['revision']=changed.revision
    body['legal_scope']['purpose']='public_authority';body['legal_scope']['public_authority_use']=None
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json=body)
    assert response.status_code==200,response.text
    preview=response.json();assert not preview['ready_to_calculate']
    assert any(row['path']=='legal_scope.public_authority_use' for row in preview['questions'])
    assert all(row['scope']=='building_input' for row in preview['questions'])
    assert any(row['scope']=='engine' and row['id']=='unsupported_method' for row in preview['blockers'])
    assert not any('vzorec' in row['question'].lower() or 'normov' in row['question'].lower() for row in preview['questions'])
    save('questions-vs-engine',dict(questions=preview['questions'],blockers=preview['blockers'],can_issue=False))


def test_stale_preview_hash_does_not_start_the_worker(context):
    client,doc,body=context
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/run',json={**body,'preview_sha256':'0'*64})
    assert response.status_code==422,response.text
    assert 'Náhled pipeline není aktuální' in response.text
    assert store.jobs(doc.id)==[]


def change(path='constructions.wall.u_w_m2k'):
    return dict(id='wall',title='Synthetic envelope measure',source_basis=basis('measure'),path=path,value=.2)


@pytest.mark.parametrize('path',['document_data.postal_code','requirement_route.purpose','reference_un20.wall',
    'reference_capacity_inputs.z','zones.living.profile_id','zones.living.residential','zones.living.floor_area_m2',
    'climate','purpose','legal_scope','_hidden','constructions..u_w_m2k'])
def test_measures_cannot_rewrite_reference_purpose_geometry_or_approval(path):
    with pytest.raises(ValueError):measures.Change.model_validate(change(path))


def test_measures_require_sourced_nonoverlapping_changes_and_preserve_original(context):
    _,doc,_=context;cfg=penb_workflow.configuration(doc);before=cfg.model_dump(mode='json')
    raw=dict(id='package1',source_basis=basis('package'),changes=[change()],
        measures=[dict(id='wall',description='Synthetic documented external wall insulation.',technical_feasibility_basis=basis('feasibility'))],
        indoor_environment_and_cost_effectiveness_basis=basis('comfort-and-cost'))
    package=measures.Package.model_validate(raw);changed=measures.apply(cfg,package)
    assert changed.constructions['wall'].u_w_m2k==.2
    assert cfg.model_dump(mode='json')==before
    bad=deepcopy(raw);bad['changes'].append(change('constructions.wall'))
    with pytest.raises(ValueError,match='překrývají'):measures.Package.model_validate(bad)
    bad=deepcopy(raw);bad['changes'][0]['path']='constructions.unknown.u_w_m2k'
    with pytest.raises(ValueError,match='neexistující'):measures.apply(cfg,measures.Package.model_validate(bad))


def test_mcp_pipeline_tools_are_registered_and_schema_state_use_same_real_api(context,monkeypatch):
    client,doc,_=context
    path=Path(__file__).resolve().parents[1]/'integrations/mcp_server.py'
    spec=importlib.util.spec_from_file_location('penb_pipeline_smoke_bridge',path)
    bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
    tools=asyncio.run(bridge.mcp.list_tools());names={tool.name for tool in tools}
    required={'get_penb_pipeline_schema','get_penb_pipeline','preview_penb_pipeline','run_penb_pipeline'}
    assert required<=names
    schemas={tool.name:tool.inputSchema for tool in tools if tool.name in required}
    assert {'project_id','expected_revision','preview_sha256','legal_scope'}<=set(schemas['run_penb_pipeline']['required'])
    class Connection:
        def __enter__(self):return client
        def __exit__(self,*args):pass
    monkeypatch.setattr(bridge.httpx,'Client',lambda **kwargs:Connection())
    pipeline_schema=bridge.get_penb_pipeline_schema()
    assert pipeline_schema['version']==pipeline.VERSION
    solar_schema=pipeline_schema['solar_thermal']['schema']
    shading=solar_schema['$defs']['Collector']['properties']['distant_shading']
    assert shading['default'] is None
    assert '#/$defs/DistantShading' in {v.get('$ref') for v in shading['anyOf']}
    assert 'společné nule' in shading['description']
    assert {'source_basis','skyline','surface_base_height_m','surface_vertical_height_m'} <= set(
        solar_schema['$defs']['DistantShading']['required'])
    assert bridge.get_penb_pipeline(doc.id)['project_id']==doc.id
    save('mcp',dict(source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),registered_tools=sorted(required),schemas=schemas,
        real_api_schema_and_state_verified=True,annual_worker_run=False,calculation_methods_accepted=False,can_issue=False))
