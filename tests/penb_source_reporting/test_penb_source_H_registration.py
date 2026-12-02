"""Source-only H intake through ordinary models/routes; no cached H PASS."""
from copy import deepcopy
import pytest
from backend import store,penb_h_study_registration as registration
from backend import penb_h_study_document as hdoc


def source_value(source,kind):
    doc=source.document
    if kind=='penb_source_H_document_plan_v1':
        return deepcopy(doc.penb[hdoc.REGISTRY][source.request.alternative_study_id])
    return deepcopy(next(v for v in doc.penb[registration.REGISTRY].values()if v['kind']==kind))


def request(source,kind):
    value=source_value(source,kind)
    ident=value['study_id']if kind=='penb_source_H_document_plan_v1'else'REGRESSION-H-SOURCE'
    return registration.Request.model_validate(dict(revision=source.document.revision,registration_id=ident,value=value))


@pytest.mark.parametrize('kind',['penb_source_combination_context_v1','penb_whole_combination_investment_v1',
    'penb_combination_implementation_information_v1','penb_provided_technical_impossibility_v1','penb_source_H_document_plan_v1'])
def test_source_registration_is_typed_immutable_and_does_not_create_Facts(source_H,kind):
    doc=source_H.document;before=deepcopy(doc.source_data)
    out=registration.record(doc.id,request(source_H,kind))
    now=store.get(doc.id)
    assert now.source_data==before
    assert not out['source_fact_created']and not out['method_acceptance_granted']and not out['annual_calculation_performed']
    again=registration.Request.model_validate(dict(revision=now.revision,registration_id=out['registration_id'],value=out['value']))
    assert registration.record(doc.id,again)['idempotent']is True
    changed=again.model_dump(mode='json');changed['value']['source_basis']['locator']+=' changed'
    with pytest.raises(ValueError,match='another complete body'):
        registration.record(doc.id,registration.Request.model_validate(changed))


@pytest.mark.parametrize('mutation',['stale_revision','wrong_original','client_result','wrong_study'])
def test_invalid_source_registration_cannot_accept_result_or_mutate_doc(source_H,mutation):
    body=request(source_H,'penb_source_combination_context_v1').model_dump(mode='json')
    before=store.get(source_H.document.id).model_dump_json()
    if mutation=='stale_revision':body['revision']-=1
    elif mutation=='wrong_original':body['value']['source_basis']['sha256']='f'*64
    elif mutation=='wrong_study':body['value']['study_id']='FOREIGN-STUDY'
    else:body['value']['annual_saving_czk']=1e9
    with pytest.raises(ValueError):registration.record(source_H.document.id,registration.Request.model_validate(body))
    assert store.get(source_H.document.id).model_dump_json()==before


def test_real_source_H_preview_has_four_source_families_and_no_energy_acceptance(source_H):
    before=store.get(source_H.document.id).model_dump_json()
    out=hdoc.preview(source_H.document,source_H.request,source_H.configuration)
    assert out['ready_for_owned_H2']is True
    assert set(out['provided_assessments'])=={'cogeneration','district_heat','heat_pump'}
    assert not out['source_semantics_certified']and not out['H_energy_method_verified']and not out['annual_calculation_performed']
    assert store.get(source_H.document.id).model_dump_json()==before


def test_missing_whole_plan_Fact_is_not_a_default_technical_NE(source_H):
    doc=source_H.document.model_copy(deep=True)
    path=hdoc.target(source_H.request.alternative_study_id)
    before=len(doc.source_data['facts'])
    doc.source_data['facts']=[f for f in doc.source_data['facts']if path not in f.get('targets',[])]
    assert len(doc.source_data['facts'])<before
    with store.connect()as connection:
        connection.execute('UPDATE projects SET document=?WHERE id=?',(doc.model_dump_json(),doc.id))
    with pytest.raises(ValueError):hdoc.preview(doc,source_H.request,source_H.configuration)


def test_actual_HTTP_schema_and_registration_keep_missing_Fact_explicit(source_H):
    from fastapi.testclient import TestClient
    from backend.app import app
    client=TestClient(app,base_url='http://127.0.0.1')
    assert client.get('/api/penb/h-document/schema').status_code==200
    out=client.post('/api/projects/'+source_H.document.id+'/penb/h-document/source-inputs',
        json=request(source_H,'penb_source_combination_context_v1').model_dump(mode='json'))
    assert out.status_code==200
    registered=out.json();basis=registered['value']['source_basis']
    missing=dict(fact_id='NOT-A-CURRENT-WHOLE-FACT',target_path=registered['registry_target'],
        asset_sha256=basis['sha256'],locator='A registry entry does not create a current source Fact.')
    out=client.post('/api/projects/'+source_H.document.id+'/penb/h-document/recommendation-preview',
        json=dict(revision=registered['revision'],study_id=registered['study_id'],context_ref=missing))
    assert out.status_code==422 and missing['fact_id']in out.text



def test_archived_input_binding_requires_explicit_registration(source_H):
    from backend import penb

    historical = source_H.archived_document.model_copy(deep=True)
    historical.penb['input_bindings']['identity'] = '0'*64
    assert next(row for row in penb.state(historical)['inputs'] if row['key']=='identity')['status'] == 'stale'
    current = source_H.document
    assert penb.input_map(current) == penb.input_map(historical)
    assert current.source_data == historical.source_data
    assert next(row for row in penb.state(current)['inputs'] if row['key']=='identity')['declared_complete']


@pytest.mark.parametrize('run_year', [False, pytest.param(True, marks=pytest.mark.penb_h_annual)])
def test_pv_recommendation_preserves_registered_independent_solar(source_H, refresh_archived_penb_inputs, run_year):
    import hashlib
    import json
    from backend import penb, penb_alternative_intake, penb_alternative_study, penb_solar_thermal_main, source_data
    from backend import penb_recommendation_factory as factory
    from backend.penb_pipeline_measures import Package
    from backend.penb_solar_thermal_hourly import Reporting
    from test_penb_solar_thermal_hourly import spec

    doc = source_H.document.model_copy(deep=True)
    solar = spec(serve_dhw=False)
    solar.reporting = Reporting(source_basis=solar.source_basis, collector_type='Syntetický plochý kolektor',
        collector_count=3, total_aperture_area_m2=solar.collector.area_m2, coefficient_reference_area='aperture',
        gain_boundary='solar_only_store_outlet', gain_boundary_basis=solar.interpretation_basis)
    penb.input_map(doc)['renewables']['value']['solar_thermal'] = solar.model_dump(mode='json')
    doc = refresh_archived_penb_inputs(doc)
    study_id = source_H.request.alternative_study_id
    study = doc.penb[penb_alternative_intake.REGISTRY][study_id]
    candidate = study['candidates'][0]
    # In the annual case retain the declared high-price upgrade as a studied
    # but unselected alternative. The preview also exercises explicit selection.
    selected = [] if run_year else [candidate['id']]
    packages = doc.penb['measures_source_packages']
    baseline_raw = packages[study['post_steps_1_3_package_id']]
    baseline_raw['changes'] = [row for row in baseline_raw['changes'] if row['id'] == 'H012-WALL-020']
    baseline_raw['measures'] = [row for row in baseline_raw['measures'] if row['id'] == 'H012-WALL-020']
    baseline = Package.model_validate(baseline_raw)
    baseline_sha = penb_alternative_intake.digest(baseline.model_dump(mode='json'))
    registry = doc.penb[registration.REGISTRY]
    for value in registry.values():
        if 'baseline_package_sha256' in value:
            value['baseline_package_sha256'] = baseline_sha
        if 'selected_candidate_ids' in value:
            value['selected_candidate_ids'] = selected
    context = factory.CombinationContext.model_validate(registry['H012-CONTEXT'])
    investment = factory.CombinedInvestment.model_validate(registry['H012-WHOLE-COST'])
    pv = Package.model_validate(source_data.pointer(doc, candidate['design']['source_ref']['target_path']))
    proposed = factory.compose(baseline, {} if run_year else {candidate['id']:pv}, context, investment=investment)
    packages[proposed.id] = proposed.model_dump(mode='json')
    changed = {fact['id']: source_data.pointer(doc, fact['targets'][0]) for fact in doc.source_data['facts']
               if fact['targets'] and source_data.pointer(doc, fact['targets'][0]) != fact['value']}
    asset = 'H-PV-WITH-INDEPENDENT-SOLAR'
    evidence = store.DATA/'evidence'/doc.id/asset
    evidence.mkdir()
    content = json.dumps(changed, ensure_ascii=False, sort_keys=True).encode()
    (evidence/'composition.txt').write_bytes(content)
    doc.evidence.append(dict(id=asset, filename='composition.txt', kind='document', pages=1,
        sha256=hashlib.sha256(content).hexdigest(), bytes=len(content)))
    facts = [dict({key:value for key,value in fact.items() if key != 'source_hashes'},
        value=changed[fact['id']], source_refs=[*fact['source_refs'],
            dict(asset_id=asset, page=1, method='text', locator=fact['id'])])
        for fact in doc.source_data['facts'] if fact['id'] in changed]
    doc = source_data.record(doc, source_data.Record(revision=doc.revision, facts=facts,
        pages=[dict(asset_id=asset, page=1, method='text', status='extracted',
            fact_ids=list(changed), note='Syntetická kombinace nezávislé termiky a rozšíření FVE.')]))
    with store.connect() as connection:
        connection.execute('UPDATE projects SET document=? WHERE id=?', (doc.model_dump_json(), doc.id))
    cfg = penb_solar_thermal_main.source_configuration(doc)
    body = source_H.request.model_copy(update={'configuration':cfg, 'solar_thermal':solar, 'measures_package':proposed})
    preview = hdoc.preview(doc, body, cfg)
    assert preview['ready_for_owned_H2']
    study = penb_alternative_study.preview(doc.id, penb_alternative_study.PreviewRequest(
        revision=doc.revision, study_id=body.alternative_study_id))
    assert study['ready_to_calculate'], study['blockers']
    candidate = next(row for row in study['candidates'] if row['ready_to_calculate'])
    assert candidate['provider_id'] == 'renewables_pv_v1'
    assert candidate['case_roles'] == ['before', 'after']
    assert candidate['binding']['installed_solar_sha256'] == penb_alternative_intake.digest(solar.model_dump(mode='json'))
    assert not candidate['annual_calculation_performed']

    raw = pv.model_dump(mode='json')
    pv_change = next(change for change in raw['changes'] if change['path'] == 'pv')
    pv_change['value']['immersion_kw'] = 2.
    pv_change['value'].pop('normative_production', None)
    pv_change['value'].pop('accounting_evidence', None)
    with pytest.raises(ValueError, match='předehřev'):
        penb_solar_thermal_main.validate(cfg, solar, measures_package=Package.model_validate(raw))
    if run_year:
        from backend import penb_pipeline

        inspected = penb_pipeline.preview(doc, body)
        assert inspected['ready_to_calculate'], inspected['blockers']
        run = penb_pipeline.RunRequest(**body.model_dump(), preview_sha256=inspected['preview_sha256'])
        job = dict(id='pv-upgrade-with-solar-H', project_id=doc.id, revision=doc.revision,
                   status='queued', kind='penb-pipeline', created=store.now())
        penb_pipeline.worker(job, doc, run)
        assert job['status'] == 'complete', job.get('error')
        path = store.DATA/'penb-pipeline'/doc.id/job['id']
        result = json.loads((path/'result.json').read_text())
        roles = ('actual', 'recommended_package')
        for role in roles:
            book = result['cases'][role]['systems']['solar_thermal']
            assert book['annual']['heating_kwh'] > 0.
            assert book['main_assessment_integration']
        alternative = next(row for row in result['alternative_review']['assessments']
                           if row['id'] == candidate['id'])
        assert alternative['technical'] is True and alternative['economic'] is False
        assert alternative['simple_payback_years'] > alternative['inputs']['economics']['lifetime_years']
        readiness = result['pipeline_readiness']
        report_h = readiness['document_contract']['presentation']['formal']['H']
        assert report_h['alternatives_scope']['alternative_measure_ids'] == {}
        assert set(report_h['measure_steps'].values()) == {'envelope'}
        assert readiness['variant_method_review']['verified']
        proof = result['client_pdf_verification']
        assert sum(row['section'] == 'H' for row in proof['source_table_rows_verified']) == 10
        assert hashlib.sha256((path/'penb.pdf').read_bytes()).hexdigest() == proof['sha256']


@pytest.mark.parametrize('run_year', [False, pytest.param(True, marks=pytest.mark.penb_h_annual)])
def test_solar_replacement_H_preview_uses_registered_design_and_baseline(
        source_H, refresh_archived_penb_inputs, run_year):
    import hashlib
    import json
    from backend import penb, penb_active_composition, penb_alternative_intake, penb_alternative_study
    from backend import penb_project_adapter, penb_recommendation_factory as factory
    from backend import penb_solar_thermal_main as solar_main, source_data
    from backend.penb_alternative_pv import digest
    from backend.penb_alternative_solar_thermal import SolarThermalAlternative
    from backend.penb_pipeline_measures import Package, apply
    from backend.penb_solar_thermal_hourly import Reporting
    from test_penb_solar_thermal_hourly import spec

    doc = source_H.document.model_copy(deep=True)
    study_id = source_H.request.alternative_study_id
    study = doc.penb[penb_alternative_intake.REGISTRY][study_id]
    candidate = study['candidates'][0]
    candidate_id = candidate['id']
    design_ref = candidate['design']['source_ref']
    design_asset_id = 'H-SOLAR-REPLACEMENT-DESIGN'
    design_content = json.dumps(dict(
        solar_thermal_candidate=dict(initial_aperture_m2=6., final_aperture_m2=9.,
            investment_czk=5_000. if run_year else candidate['economics']['investment_czk'],
            retained_components=['tank', 'controls', 'pipework'], export_credit_czk_per_kwh=0.)),
        sort_keys=True).encode()
    design_sha = hashlib.sha256(design_content).hexdigest()
    design_folder = store.DATA/'evidence'/doc.id/design_asset_id
    design_folder.mkdir()
    (design_folder/'solar-design.txt').write_bytes(design_content)
    doc.evidence.append(dict(id=design_asset_id,filename='solar-design.txt',kind='document',
        pages=1,sha256=design_sha,bytes=len(design_content)))
    solar_basis = dict(title='Syntetický návrh výměny solárních kolektorů',
        edition='2026-11-03',sha256=design_sha,locator='solar-design.txt / solar_thermal_candidate')
    candidate['source_basis'] = solar_basis
    candidate['technical']['finding'] = (
        'Výměna solárních termických kolektorů z 6 na 9 m² se zachováním zásobníku, regulace a potrubí.')
    for ref in (*candidate['technical']['source_refs'], design_ref):
        ref.update(asset_sha256=design_sha, locator=solar_basis['locator'])
    candidate['economics']['source_basis'] = solar_basis
    candidate['design']['provider_id'] = 'renewables_solar_thermal_v1'
    candidate['economics']['tariffs'][-1]['port_id'] = 'grid'
    candidate['economics']['tariffs'][-1]['source_basis'] = solar_basis
    if run_year:
        # Synthetic incremental price for replacing collector modules while
        # reusing the tank, controls and pipework. The study still has to
        # demonstrate eligibility at the original prices and service life.
        candidate['economics']['investment_czk'] = 5_000.0
    installed = spec(serve_dhw=False)
    installed.reporting = Reporting(
        source_basis=installed.source_basis, collector_type='Syntetický plochý kolektor',
        collector_count=3, total_aperture_area_m2=6.,
        coefficient_reference_area='aperture', gain_boundary='solar_only_store_outlet',
        gain_boundary_basis=installed.interpretation_basis)
    renewables = penb.input_map(doc)['renewables']['value']
    renewables['solar_thermal'] = installed.model_dump(mode='json')
    alternatives = penb.input_map(doc)['alternatives']['value']['calculation']['alternative_assessments']
    next(row for row in alternatives if row['id'] == candidate_id)['technical_basis'] = solar_basis
    doc = refresh_archived_penb_inputs(doc)

    study = doc.penb[penb_alternative_intake.REGISTRY][study_id]
    candidate = study['candidates'][0]
    design_ref = candidate['design']['source_ref']
    packages = doc.penb['measures_source_packages']
    baseline_raw = packages[study['post_steps_1_3_package_id']]
    baseline_raw['changes'] = [change for change in baseline_raw['changes']
                               if change['path'].startswith(('constructions.','ground_basements.'))]
    retained = {change['id'] for change in baseline_raw['changes']}
    baseline_raw['measures'] = [measure for measure in baseline_raw['measures'] if measure['id'] in retained]
    baseline = Package.model_validate(baseline_raw)
    baseline_sha = penb_alternative_intake.digest(baseline.model_dump(mode='json'))
    cfg = source_H.configuration.model_copy(deep=True)
    nominal_solar = next(row for row in cfg.alternative_assessments if row.id == candidate_id)
    nominal_solar.technical_basis = type(nominal_solar.technical_basis).model_validate(solar_basis)
    compiled = penb_project_adapter.compile_project(source_H.document,apply(cfg,baseline))
    after = installed.model_copy(deep=True)
    after.collector.area_m2 *= 1.5
    after.reporting.total_aperture_area_m2 = after.collector.area_m2
    basis = dict(candidate['source_basis'],sha256=design_ref['asset_sha256'])
    design = SolarThermalAlternative(assessment_id=candidate_id,source_basis=basis,
        physical_input_sha256=penb_active_composition.physical_sha(compiled['actual']),
        services_sha256=digest(compiled['services']),after_solar_thermal=after,
        installed_system_sha256=solar_main.digest(installed.model_dump(mode='json')))
    registry = doc.penb[registration.REGISTRY]
    for key in ('H012-CONTEXT','H012-WHOLE-COST','H012-J'):
        registry[key]['selected_candidate_ids'] = [candidate_id]
    for value in registry.values():
        if 'baseline_package_sha256' in value:
            value['baseline_package_sha256'] = baseline_sha
    context = factory.CombinationContext.model_validate(registry['H012-CONTEXT'])
    investment = factory.CombinedInvestment.model_validate(registry['H012-WHOLE-COST'])
    proposed = factory.compose(baseline,{candidate_id:design},context,investment=investment)
    solar_measure = next(measure for measure in proposed.measures if measure.id == candidate_id)
    assert solar_measure.technical_feasibility_basis.model_dump(mode='json') == solar_basis
    packages[proposed.id] = proposed.model_dump(mode='json')
    design_package_id = design_ref['target_path'].rsplit('/',1)[-1]
    packages[design_package_id] = proposed.model_copy(update={'id':design_package_id}).model_dump(mode='json')
    design_ref['target_path'] += '/solar_designs/'+candidate_id
    for fact in doc.source_data['facts']:
        if fact['id'] == design_ref['fact_id']:
            fact['targets'] = [design_ref['target_path']]

    # Record the changed synthetic declarations and their reviewed supplement.
    changed = [fact for fact in doc.source_data['facts'] if fact['targets'] and (
        source_data.pointer(doc,fact['targets'][0]) != fact['value'])]
    authored = {fact['id']: source_data.pointer(doc,fact['targets'][0]) for fact in changed}
    content = json.dumps(authored,ensure_ascii=False,sort_keys=True).encode()
    sha = hashlib.sha256(content).hexdigest()
    asset_id = 'H-SOLAR-REPLACEMENT-SYNTHETIC'
    folder = store.DATA/'evidence'/doc.id/asset_id
    folder.mkdir()
    (folder/'replacement.txt').write_bytes(content)
    doc.evidence.append(dict(id=asset_id,filename='replacement.txt',kind='document',
        pages=1,sha256=sha,bytes=len(content)))
    facts = [dict({key:value for key,value in fact.items() if key != 'source_hashes'},
        value=authored[fact['id']], source_refs=[*fact['source_refs'],
        *([dict(asset_id=design_asset_id,page=1,method='text',locator=solar_basis['locator'])]
          if fact['id'] in (design_ref['fact_id'], 'H012-STUDY') else []),
        dict(asset_id=asset_id,page=1,method='text',locator='Syntetický návrh výměny')])
        for fact in changed]
    doc = source_data.record(doc,source_data.Record(revision=doc.revision,facts=facts,
        pages=[dict(asset_id=asset_id,page=1,method='text',status='extracted',
            fact_ids=list(authored),note='Kontrola syntetického zadání výměny solární soustavy.'),
            dict(asset_id=design_asset_id,page=1,method='text',status='extracted',
                 fact_ids=[design_ref['fact_id'], 'H012-STUDY'],note=solar_basis['title'])]))
    with store.connect() as connection:
        connection.execute('UPDATE projects SET document=? WHERE id=?',(doc.model_dump_json(),doc.id))
    body = source_H.request.model_copy(update={'configuration':cfg,'measures_package':proposed,
        'solar_thermal':installed})
    preview = hdoc.preview(doc,body,cfg)
    assert preview['ready_for_owned_H2'] and preview['feasible_candidate_ids'] == [candidate_id]
    assert not preview['annual_calculation_performed']
    assert preview['source_proposal']['package']['solar_designs'][candidate_id] == design.model_dump(mode='json')
    admission = penb_alternative_study.preview(doc.id,
        penb_alternative_study.PreviewRequest(revision=doc.revision,study_id=study_id))
    assert admission['ready_to_calculate'], json.dumps([
        (row['state'],row.get('reason'), {side:(check['blockers'],[(role,proof['standard_mapping_reasons'],proof['reference_mapping_reasons'])
             for role,proof in check['reference_capacity_source_review'].items()]) for side,check in
         row.get('static_source_methods',{}).items()}) for row in admission['blockers']], ensure_ascii=False)
    assert admission['candidates'][0]['case_roles'] == ['before','after']
    for review in admission['candidates'][0]['static_source_methods'].values():
        assert review['reference_plan']['requirement_applicable'] is False
        lighting = next(row for row in review['components'] if row['id']=='lighting')
        assert lighting['status'] == 'verified_component_for_declared_scope'
    assert store.get(doc.id).model_dump_json() == doc.model_dump_json()
    if run_year:
        from backend import penb_pipeline
        from pypdf import PdfReader
        inspected = penb_pipeline.preview(doc, body)
        assert inspected['ready_to_calculate'], inspected['blockers']
        run = penb_pipeline.RunRequest(**body.model_dump(), preview_sha256=inspected['preview_sha256'])
        job = dict(id='solar-replacement-H', project_id=doc.id, revision=doc.revision,
                   status='queued', kind='penb-pipeline', created=store.now())
        penb_pipeline.worker(job,doc,run)
        assert job['status']=='complete', job.get('error')
        path = store.DATA/'penb-pipeline'/doc.id/job['id']
        result = json.loads((path/'result.json').read_text())
        proof = result['client_pdf_verification']
        assert hashlib.sha256((path/'penb.pdf').read_bytes()).hexdigest() == proof['sha256']
        pdf_text = '\n'.join(page.extract_text() for page in PdfReader(path/'penb.pdf').pages)
        assert 'solar-design.txt / solar_thermal_candidate' in pdf_text
        assert 'authored-source012.json / PV_candidate' not in pdf_text
        h_rows = {row['key'] for row in proof['source_table_rows_verified'] if row['section'] == 'H'}
        expected_combined = {f'combined.{indicator}.{unit}'
                             for indicator in ('needs_kwh','delivered_kwh','primary_kwh')
                             for unit in ('MWh','specific')}
        expected_alternatives = {f"alternative.{row['id']}" for row in study['candidates']}
        assert h_rows == expected_combined | expected_alternatives

