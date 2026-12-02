"""Real H1 API/source/MCP tests; no energy-method doubles or annual runs."""
import asyncio
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend import store, source_data, penb_alternative_intake as intake
from backend import penb_measures_proposals as proposals
from backend.models import demo_document
from backend.app import app

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture
def context(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'private-data');store.init()
    from backend import epb_building,penb_systems
    def no_year(*args,**kwargs):pytest.fail('H1 must never execute an annual solver.')
    monkeypatch.setattr(epb_building,'calculate',no_year)
    monkeypatch.setattr(penb_systems,'calculate',no_year)
    doc=store.save(demo_document('H1 authored source test'))
    raw=b'Authored H1 test source: explicit fictional designs, site findings, and prices.\n'
    sha=hashlib.sha256(raw).hexdigest()
    asset=dict(id='source',filename='authored-design.txt',kind='document',sha256=sha,bytes=len(raw),pages=1)
    doc.evidence.append(asset)
    path=store.DATA/'evidence'/doc.id/'source'/asset['filename'];path.parent.mkdir(parents=True);path.write_bytes(raw)
    doc=store.save(doc,expected=doc.revision)
    basis=dict(title='Authored H1 source',edition='test-v1',sha256=sha,locator='One authored source page')
    def package(ident,field,value):
        return dict(id=ident,source_basis=basis,
            changes=[dict(id=ident,title='Authored physical design',source_basis=basis,path=field,value=value)],
            measures=[dict(id=ident,description='Authored design for an explicitly fictional H1 test.',technical_feasibility_basis=basis)],
            indoor_environment_and_cost_effectiveness_basis=basis)
    baseline=package('baseline','constructions.wall.u_w_m2k',.2)
    design=package('pvdesign','pv.kwp',5.)
    for p in (baseline,design):
        receipt=proposals.record(doc.id,proposals.Request(revision=doc.revision,package=p));doc=store.get(doc.id)
    baseline=deepcopy(doc.penb[proposals.REGISTRY]['baseline'])
    design=deepcopy(doc.penb[proposals.REGISTRY]['pvdesign'])
    ref=lambda fact,target:dict(fact_id=fact,target_path=target,asset_sha256=sha,locator='Explicit authored source finding')
    candidate=dict(id='solar',family='renewables',source_basis=basis,
        technical=dict(declaration='proposed_feasible',finding='Fictional test roof explicitly accommodates the proposed panels.',
            source_refs=[ref('study',intake.target('study1'))]),
        design=dict(provider_id='renewables_pv_v1',source_ref=ref('pvdesign',proposals.target('pvdesign'))),
        economics=dict(investment_czk=100000.,lifetime_years=20.,annual_fixed_om_delta_czk=0.,source_basis=basis,
            tariffs=[dict(direction='import',port_id='grid',energy_basis='electricity_AC',czk_per_kwh=5.,source_basis=basis)]))
    study=dict(id='study1',source_basis=basis,post_steps_1_3_package_id='baseline',candidates=[candidate])
    receipt=intake.record(doc.id,intake.Request(revision=doc.revision,study=study));doc=store.get(doc.id)
    study=receipt['study']
    def fact(ident,target,value):
        return dict(id=ident,subject='Authored source design',property='whole_design',status='documented',value=value,
            unit='JSON',source_refs=[dict(asset_id='source',page=1,locator='Authored source page',method='text')],
            targets=[target],scope='whole_building',disposition='use',note='Whole authored design, not method acceptance.')
    facts=[fact('baseline',proposals.target('baseline'),baseline),fact('pvdesign',proposals.target('pvdesign'),design),
        fact('study',intake.target('study1'),study)]
    request=source_data.Record(revision=doc.revision,facts=facts,pages=[dict(asset_id='source',page=1,status='extracted',method='text',
        note='Authored fictional source designs and prices; no energy result or method acceptance.',fact_ids=['baseline','pvdesign','study'])])
    doc=store.save(source_data.record(doc,request),expected=doc.revision)
    observed=source_data.assess(doc)
    assert observed['ready'],observed['issues']
    with TestClient(app,base_url='http://127.0.0.1') as client:
        yield client,doc,study,path


def preview(ctx):
    client,doc,_,_=ctx
    return client.post(f'/api/projects/{doc.id}/penb/alternative-studies/preview',json=dict(revision=doc.revision,study_id='study1'))


def test_real_H1_source_preview_and_schema_never_grant_generic_method_or_technical_acceptance(context):
    client,doc,_,_=context;before=store.get(doc.id).model_dump_json()
    response=preview(context);assert response.status_code==200,response.text
    r=response.json();assert r['source_intake_complete']
    assert r['covered_families']==['renewables'] and len(r['missing_families'])==3
    assert not r['four_family_inventory_present']
    assert r['candidates'][0]['source_binding_verified']
    assert r['candidates'][0]['typed_payload_validated']
    assert r['candidates'][0]['state']=='provider_not_implemented'
    assert not r['candidates'][0]['typed_design_accepted']
    assert r['questions']==[] and {b['scope'] for b in r['blockers']}=={'engine'}
    for key in ('ready_to_calculate','annual_calculation_performed','method_acceptance_granted','can_generate_complete_unsigned_penb','can_issue'):
        assert r[key] is False
    assert not any(p['generic_runner_implemented'] for p in r['provider_catalogue'])
    assert r['baseline']['retained_changes'][0]['path']=='constructions.wall.u_w_m2k'
    assert store.get(doc.id).model_dump_json()==before and store.jobs(doc.id)==[]
    schema=client.get('/api/penb/alternative-studies/schema').json()
    assert schema['registration']['additionalProperties'] is False
    assert schema['policy']['generic_annual_runner_implemented'] is False


def test_registration_is_idempotent_requires_full_source_and_preserves_same_id_history(context):
    client,doc,study,_=context;url=f'/api/projects/{doc.id}/penb/alternative-studies'
    r=client.post(url,json=dict(revision=doc.revision,study=study));assert r.status_code==200,r.text
    assert r.json()['idempotent'] and r.json()['revision']==doc.revision
    assert not r.json()['source_fact_created'] and not r.json()['calculation_case_activated']
    changed=deepcopy(study);changed['candidates'][0]['economics']['investment_czk']+=1
    r=client.post(url,json=dict(revision=doc.revision,study=changed));assert r.status_code==422,r.text
    assert store.get(doc.id).revision==doc.revision
    r=client.post(url,json=dict(revision=doc.revision-1,study=study));assert r.status_code==409,r.text


@pytest.mark.parametrize('location',['study','candidate','economics'])
def test_api_rejects_client_annual_results_and_approval_fields(context,location):
    client,doc,study,_=context;study=deepcopy(study)
    node={'study':study,'candidate':study['candidates'][0],'economics':study['candidates'][0]['economics']}[location]
    node['annual_saving_czk']=1000.
    r=client.post(f'/api/projects/{doc.id}/penb/alternative-studies',json=dict(revision=doc.revision,study=study))
    assert r.status_code==422 and store.jobs(doc.id)==[]


def test_changed_raw_source_with_same_size_and_mtime_is_rejected(context):
    _,doc,_,path=context
    original=path.read_bytes();stat=path.stat()
    path.write_bytes(original.replace(b'fictional',b'changedxx'));os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
    assert path.stat().st_size==stat.st_size
    response=preview(context);assert response.status_code==200,response.text
    r=response.json();assert not r['source_intake_complete']
    assert all(not c['source_binding_verified'] for c in r['candidates'])
    assert all(c['state']=='missing_building_facts' for c in r['candidates'])


@pytest.mark.parametrize('mutation',['study_fact_not_documented','page_fact','wrong_ref_owner','different_whole_value'])
def test_source_fact_page_owner_and_exact_whole_value_required(context,mutation):
    client,doc,_,_=context;draft=doc.model_copy(deep=True)
    if mutation=='study_fact_not_documented':next(f for f in draft.source_data['facts'] if f['id']=='study')['status']='estimated'
    elif mutation=='page_fact':draft.source_data['pages'][0]['fact_ids'].remove('study')
    elif mutation=='wrong_ref_owner':
        candidate=draft.penb[intake.REGISTRY]['study1']['candidates'][0]
        candidate['design']['source_ref']['fact_id']='baseline'
        # Update the complete documented Study too; the exact referenced target
        # must still be checked, not just a client's self-consistent new hash.
        next(f for f in draft.source_data['facts'] if f['id']=='study')['value']=deepcopy(draft.penb[intake.REGISTRY]['study1'])
    else:
        f=next(f for f in draft.source_data['facts'] if f['id']=='pvdesign')
        f['value']['changes'][0]['value']+=1e-10 # smaller than source_data.equal tolerance
    draft=store.save(draft,expected=doc.revision)
    r=client.post(f'/api/projects/{doc.id}/penb/alternative-studies/preview',json=dict(revision=draft.revision,study_id='study1'))
    assert r.status_code==200,r.text
    assert not r.json()['source_intake_complete']


def test_source_excluded_declaration_is_documentary_only_and_unknown_stays_question(context):
    client,doc,_,_=context;draft=doc.model_copy(deep=True)
    candidate=draft.penb[intake.REGISTRY]['study1']['candidates'][0]
    candidate.pop('design');candidate.pop('economics');candidate['technical']['declaration']='source_excluded'
    next(f for f in draft.source_data['facts'] if f['id']=='study')['value']=deepcopy(draft.penb[intake.REGISTRY]['study1'])
    draft=store.save(draft,expected=doc.revision)
    r=client.post(f'/api/projects/{doc.id}/penb/alternative-studies/preview',json=dict(revision=draft.revision,study_id='study1')).json()
    assert r['source_intake_complete'] and not r['can_generate_complete_unsigned_penb']
    row=r['candidates'][0];assert row['state']=='source_declared_technically_infeasible'
    assert not row['technical_conclusion_accepted'] and row['annual_case_required'] is False
    draft=store.get(doc.id);draft.penb[intake.REGISTRY]['study1']['candidates'][0]['technical']['declaration']='undetermined'
    next(f for f in draft.source_data['facts'] if f['id']=='study')['value']=deepcopy(draft.penb[intake.REGISTRY]['study1'])
    draft=store.save(draft,expected=draft.revision)
    r=client.post(f'/api/projects/{doc.id}/penb/alternative-studies/preview',json=dict(revision=draft.revision,study_id='study1')).json()
    assert r['candidates'][0]['state']=='technical_assessment_missing' and r['questions']
    assert not r['source_intake_complete'] and store.jobs(doc.id)==[]


def test_real_MCP_tools_use_same_API_and_expose_no_run_or_acceptance_switch(context,monkeypatch):
    client,doc,study,_=context
    path=Path(intake.__file__).resolve().parents[1]/'integrations/mcp_server.py'
    spec=importlib.util.spec_from_file_location('h1_real_bridge',path);bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
    tools=asyncio.run(bridge.mcp.list_tools());names={t.name for t in tools}
    assert {'get_penb_alternative_study_schema','record_penb_alternative_study','preview_penb_alternative_study'}<=names
    class Connection:
        def __enter__(self):return client
        def __exit__(self,*args):pass
    monkeypatch.setattr(bridge.httpx,'Client',lambda **kw:Connection())
    assert bridge.get_penb_alternative_study_schema()['version']==intake.VERSION
    assert bridge.record_penb_alternative_study(doc.id,doc.revision,study)['idempotent']
    assert bridge.preview_penb_alternative_study(doc.id,doc.revision,'study1')['source_intake_complete']
    assert store.jobs(doc.id)==[]


def test_registered_study_without_its_own_full_fact_cannot_inherit_source_acceptance(context):
    client,doc,study,_=context;fresh=deepcopy(study);fresh['id']='study2'
    fresh['candidates'][0]['technical']['source_refs'][0].update(fact_id='study2',target_path=intake.target('study2'))
    r=client.post(f'/api/projects/{doc.id}/penb/alternative-studies',json=dict(revision=doc.revision,study=fresh))
    assert r.status_code==200,r.text
    r=client.post(f'/api/projects/{doc.id}/penb/alternative-studies/preview',json=dict(revision=r.json()['revision'],study_id='study2'))
    assert r.status_code==200,r.text
    assert not r.json()['source_intake_complete']
    assert any(b['id']=='missing_whole_source_fact' for b in r.json()['blockers'])
    assert all(not c['source_binding_verified'] for c in r.json()['candidates'])


def test_four_documented_technical_exclusions_still_cannot_grant_H_method_acceptance(context):
    client,doc,study,_=context;draft=doc.model_copy(deep=True);candidates=[]
    for family in ('renewables','cogeneration','district_heat','heat_pump'):
        c=deepcopy(study['candidates'][0]);c.pop('design');c.pop('economics')
        c.update(id='exclude_'+family,family=family);c['technical']['declaration']='source_excluded'
        candidates.append(c)
    draft.penb[intake.REGISTRY]['study1']['candidates']=candidates
    next(f for f in draft.source_data['facts'] if f['id']=='study')['value']=deepcopy(draft.penb[intake.REGISTRY]['study1'])
    draft=store.save(draft,expected=doc.revision)
    r=client.post(f'/api/projects/{doc.id}/penb/alternative-studies/preview',json=dict(revision=draft.revision,study_id='study1'))
    assert r.status_code==200,r.text
    result=r.json();assert result['four_family_inventory_present'] and result['source_intake_complete']
    assert not result['method_acceptance_granted'] and not result['can_generate_complete_unsigned_penb']
    assert all(not c['technical_conclusion_accepted'] for c in result['candidates'])
    assert store.jobs(doc.id)==[]


def test_imported_runtime_cannot_be_labelled_with_new_disk_source_hashes(context):
    _,doc,_,_=context;p=Path(intake.__file__);original=p.read_bytes()
    try:
        p.write_bytes(original+b'\n# Post-import mutation solely for source-guard regression.\n')
        with pytest.raises(ValueError,match='restartujte'):
            intake.preview(doc.id,intake.PreviewRequest(revision=doc.revision,study_id='study1'))
    finally:
        p.write_bytes(original)


def test_baseline_only_original_is_rechecked_after_candidate_inspection(context,monkeypatch):
    _,doc,_,_=context;draft=doc.model_copy(deep=True)
    raw=b'Separate authored baseline-only evidence.\n';sha=hashlib.sha256(raw).hexdigest()
    asset=dict(id='baseline-source',filename='baseline.txt',kind='document',sha256=sha,bytes=len(raw),pages=1)
    draft.evidence.append(asset)
    path=store.DATA/'evidence'/doc.id/asset['id']/asset['filename'];path.parent.mkdir(parents=True);path.write_bytes(raw)
    package=draft.penb[proposals.REGISTRY]['baseline'];package['source_basis']['sha256']=sha
    fact=next(f for f in draft.source_data['facts'] if f['id']=='baseline')
    fact.update(value=deepcopy(package),source_hashes={asset['id']:sha},
        source_refs=[dict(asset_id=asset['id'],page=1,locator='Separate baseline evidence',method='text')])
    draft.source_data['pages'].append(dict(asset_id=asset['id'],page=1,status='extracted',method='text',
        note='Separate authored baseline source, without method acceptance.',fact_ids=['baseline'],sha256=sha))
    draft=store.save(draft,expected=doc.revision)
    original_inspect=intake.providers.inspect_design
    def mutate_after_baseline(candidate,value):
        result=original_inspect(candidate,value);path.write_bytes(raw+b'changed during candidate check');return result
    monkeypatch.setattr(intake.providers,'inspect_design',mutate_after_baseline)
    with pytest.raises(ValueError,match='original source bytes differ'):
        intake.preview(doc.id,intake.PreviewRequest(revision=draft.revision,study_id='study1'))


def test_source_asset_path_escape_is_rejected_before_registration(context,tmp_path):
    _,doc,study,_=context;draft=doc.model_copy(deep=True)
    outside=tmp_path/'outside.txt';outside.write_bytes(b'Not a registered original evidence location.\n')
    asset=draft.evidence[0];asset['filename']=str(outside);asset['sha256']=hashlib.sha256(outside.read_bytes()).hexdigest()
    fresh=deepcopy(study);fresh['id']='escape';fresh['source_basis']['sha256']=asset['sha256']
    draft=store.save(draft,expected=doc.revision)
    with pytest.raises(ValueError,match='escapes'):
        intake.record(doc.id,intake.Request(revision=draft.revision,study=fresh))
