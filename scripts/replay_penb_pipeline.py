"""Verify every archived byte, rerun all requested cases and compare all hours."""
import argparse,csv,gzip,hashlib,io,json,sys,zipfile
from copy import deepcopy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import penb_pipeline as pipeline,penb_pipeline_calculation as calculation
from backend import penb_assessment,penb_document
from backend.penb_assessment_models import Assessment
from backend.epb_building import Building
from backend.models import Document
from scripts.replay_epb_research import compare_tree
from scripts.replay_penb_assessment import compare_csv_scalar,compare_zone_csv_state


def compare_calculated_compact(saved, current):
    """Original calculation diagnostics and rendered reporting gaps are distinct.

    The worker retains the raw inventory explicitly before projecting current
    report gaps. Compare raw-to-raw; the report projection is checked again
    against freshly evaluated readiness below. Never skip either comparison.
    """
    for key,value in current.items():
        saved_key=('original_calculation_verification'
            if key=='verification' and 'original_calculation_verification' in saved else key)
        compare_tree(saved[saved_key],value,saved_key)


def replay(path):
    with zipfile.ZipFile(path) as archive:
        names=[p.filename for p in archive.infolist()]
        if len(names)!=len(set(names)) or any('/' in n or '\\' in n for n in names):raise ValueError('Nepovolené názvy v balíčku.')
        if sum(p.file_size for p in archive.infolist())>300*1024*1024:raise ValueError('Příliš velký balíček.')
        manifest=json.loads(archive.read('manifest.json'))
        if set(names)!=set(manifest['files'])|{'manifest.json'}:raise ValueError('Neúplný manifest.')
        files={name:archive.read(name) for name in manifest['files']}
    for name,value in files.items():
        if hashlib.sha256(value).hexdigest()!=manifest['files'][name]:raise ValueError('Změněný soubor '+name)
    if pipeline.implementation()['sha256']!=manifest['implementation_sha256']:raise ValueError('Je nutná přesně zaznamenaná verze výpočtu a runtime.')
    body=pipeline.RunRequest.model_validate_json(files['pipeline-request.json'])
    from backend import penb_pipeline_sources
    if 'source-index.json' not in files:raise ValueError('Tento starší balíček neobsahuje originální zdrojové soubory pro čerstvou kompilaci opatření.')
    with penb_pipeline_sources.restore(json.loads(files['source-index.json']),files):
        return recalculate(files,path,manifest)


def recalculate(files,path,manifest):
    body=pipeline.RunRequest.model_validate_json(files['pipeline-request.json'])
    cfg=Assessment.model_validate_json(files['configuration.json'])
    doc=Document.model_validate_json(files['project.json'])
    compiled=json.loads(gzip.decompress(files['compiled.json.gz']))
    compiled['actual']=Building.model_validate_json(gzip.decompress(files['actual-input.json.gz']))
    compiled['services']=json.loads(gzip.decompress(files.get('services-input.json.gz',files['services.json.gz'])))
    # Repeat the evidence intake and compiler over the restored original bytes,
    # rather than relying solely on the saved typed physical-input witness.
    from backend import penb_project_adapter,penb_workflow
    from backend import penb_active_systems
    workflow,active_systems=penb_active_systems.workflow(doc,penb_workflow.report(doc))
    from backend import penb_solar_thermal_main
    workflow=penb_solar_thermal_main.workflow(doc,workflow)
    penb_active_systems.selection(doc,body.active_systems)
    current_cfg,bound=pipeline._configuration(body,workflow)
    if not bound or current_cfg.model_dump(mode='json')!=cfg.model_dump(mode='json'):raise ValueError('Obnovené zdroje neposkytují totožnou konfiguraci.')
    cfg=current_cfg
    fresh=penb_project_adapter.compile_project(doc,cfg)
    if fresh['actual'].model_dump_json()!=compiled['actual'].model_dump_json():raise ValueError('Čerstvý překlad geometrie neodpovídá archivovanému vstupu.')
    compare_tree(compiled['services'],fresh['services'],'source_to_services')
    fresh['input_review']=workflow
    fresh['pipeline_input_features']=workflow.get('features',{})
    compiled=fresh
    original_services=deepcopy(compiled['services'])
    services_sha=pipeline.digest(compiled['services'])
    source_H_owned=None
    if body.alternative_study_id is not None:
        # This is the standalone CLI's already isolated restored source root,
        # never a live API store. Register the exact archived native document.
        from backend import store,penb_h_study_document
        store.init()
        with store.connect() as connection:
            connection.execute('INSERT INTO projects(id,document) VALUES(?,?)',(doc.id,doc.model_dump_json()))
        source_H_owned=penb_h_study_document.run_owned(doc,body,cfg,store.DATA/'H-replay-checkpoints')
    calculated=calculation.calculate(compiled,cfg,source_document=doc,measures_package=body.measures_package,cooling_profiles=body.cooling_profiles,active_systems=active_systems,solar_thermal=body.solar_thermal)
    calculated['configuration_sha256']=compiled['configuration_sha256'];calculated['services_input_sha256']=services_sha
    if body.alternative_study_id is not None:
        from backend import penb_pipeline_checkpoint
        penb_pipeline_checkpoint.write(store.DATA/'H-replay-checkpoints'/'main-before-H',
            dict(document=doc,configuration=cfg,compiled=compiled,calculated=calculated),implementation=pipeline.implementation())
        penb_h_study_document.attach(doc,body,cfg,calculated,source_H_owned)
    if body.before_state is not None:
        from backend import penb_pipeline_district
        before_doc=Document.model_validate_json(files['before-project.json'])
        before_cfg=Assessment.model_validate_json(files['before-configuration.json'])
        before_compiled=json.loads(gzip.decompress(files['before-compiled.json.gz']))
        before_compiled['actual']=Building.model_validate_json(gzip.decompress(files['before-actual-input.json.gz']))
        before_compiled['services']=json.loads(gzip.decompress(files.get('before-services-input.json.gz',files['before-services.json.gz'])))
        prior=penb_pipeline_district.calculate_before(before_doc,before_cfg,before_compiled,body.legal_scope,calculated)
        calculated['_pipeline_before_runtime']=dict(before_document=before_doc,configuration=before_cfg,compiled=before_compiled,calculated=prior['before_calculated'])
        calculated['district_before_after_comparison']=prior['comparison']
        for key,value in prior['before_calculated']['cases'].items():calculated['cases']['before_'+key]=value
    # Reproduce the same reporting-only source preparation as the worker;
    # it cannot change numerical cases or relax calculation admission.
    route=cfg.requirement_route
    if (route is not None and route.purpose=='existing_sale_or_rent'
            and compiled.get('pipeline_active_systems') is None
            and any(z.lighting_hourly is not None for z in cfg.zones.values())):
        from backend import penb_report_source_view
        view=penb_report_source_view.prepare(doc,cfg,compiled,calculated,original_services)
        calculated=dict(calculated,verification_scope=view['report_scope'],
            original_calculation_verification_scope=calculated.get('verification_scope'),
            report_source_view_proof=view['proof'])
        compiled=view['compiled']
    from backend import penb_report_design_conditions
    calculated=penb_report_design_conditions.prepare(doc,cfg,compiled,calculated)
    calculated=dict(calculated,original_services_for_reporting=original_services)
    saved=json.loads(files['result.json']);compact=penb_assessment.compact({k:v for k,v in calculated.items() if k!='_pipeline_before_runtime'})
    compare_calculated_compact(saved,compact)
    protocol=penb_document.prepare(saved,cfg)
    fresh=pipeline.evaluate(cfg,compiled,calculated,protocol,request=body,source_document=doc)
    if 'original_calculation_verification' in saved:
        compare_tree(saved['verification'],pipeline._current_report_gaps(fresh),'verification')
    if 'rendered_current_template_verified' in saved['pipeline_readiness']:
        import tempfile
        from backend import penb_assessment_pdf
        with tempfile.NamedTemporaryFile(suffix='.pdf') as proof_file:
            proof_file.write(files['penb.pdf']);proof_file.flush()
            # Worker renders and verifies against the full fresh cases, not
            # the compact export whose omitted hourly ports can change G.
            pdf_context=dict(saved,cases=calculated['cases'])
            if calculated.get('_pipeline_before_runtime') is not None:
                pdf_context['_pipeline_before_runtime']=calculated['_pipeline_before_runtime']
            proof=penb_assessment_pdf.verify_client_pdf(proof_file.name,pdf_context,cfg)
        fresh['rendered_current_template_verified']=proof.get('rendered_current_template_verified') is True
        fresh['current_template_pdf_sha256']=proof.get('current_template_pdf_sha256')
    # The transport contract is JSON: tuple-valued source maps become arrays.
    # Normalize representation only; no numeric tolerance or target changes.
    compare_tree(saved['pipeline_readiness'],json.loads(json.dumps(fresh,allow_nan=False)),'pipeline_readiness')
    hours=0;scalars=0;active_witnesses=0
    for key,case in calculated['cases'].items():
        from backend import penb_active_exports
        active_witnesses+=int(penb_active_exports.verify(files,key,case))
        rows=list(csv.DictReader(io.StringIO(gzip.decompress(files[key+'-systems.csv.gz']).decode())))
        if len(rows)!=8760:raise ValueError('Neúplný hodinový export '+key)
        for a,b in zip(rows,case['systems']['hourly']):
            if set(a)!=set(b):raise ValueError('Rozdílná pole hodinového exportu '+key)
            for field,value in b.items():compare_csv_scalar(a[field],value);scalars+=1
        zones=list(csv.DictReader(io.StringIO(gzip.decompress(files[key+'-zones.csv.gz']).decode())))
        if len(zones)!=8760*len(case['physical_input'].zones):raise ValueError('Neúplné teplotní řady '+key)
        for row in zones:
            compare_zone_csv_state(row,case['thermal']['hourly'][int(row['hour_of_year'])-1]['zones'][row['zone_id']]);scalars+=4
        physical=Building.model_validate_json(gzip.decompress(files[key+'-physical-input.json.gz']))
        if physical.model_dump_json()!=case['physical_input'].model_dump_json():raise ValueError('Odlišný fyzický vstup '+key)
        hours+=len(rows)
    return dict(version=pipeline.VERSION,archive_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        files_verified=len(files),cases=list(calculated['cases']),case_hours_checked=hours,
        scalar_values_checked=scalars,active_fixed_points_verified=active_witnesses,all_compact_results_equal=True,current_case_readiness_equal=True,
        original_source_bytes_restored=True,source_to_configuration_repeated=True,source_to_compile_repeated=True,
        can_generate_complete_unsigned_penb=fresh['can_generate_complete_unsigned_penb'],can_issue=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('archive',type=Path)
    print(json.dumps(replay(parser.parse_args().archive),ensure_ascii=False,indent=2))
