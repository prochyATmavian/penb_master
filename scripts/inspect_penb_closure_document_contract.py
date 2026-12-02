"""Offline inspection of the registered synthetic E2E source and full runner.

No HTTP listener, SQLite connection, annual call or document is created. This
does not substitute for the pending full worker, PDF appearance or replay run.
"""
from pathlib import Path
import argparse,ast,hashlib,json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import run_penb_closure_document as runner

def inspect(fixture,registered_preview,output):
    from backend import store,epb_building,epb_research,penb_hourly,penb_assessment_calc,penb_project_adapter,penb_reference_area_binding,penb_reference_calculation,penb_workflow
    from backend.models import Document
    from backend.penb_useful_area_binding import document_identity
    def forbidden(*args,**kwargs):raise AssertionError('Offline inspection forbids HTTP/DB writes and every annual solver.')
    for module in [epb_building,epb_research,penb_hourly,penb_assessment_calc]:module.calculate=forbidden
    for name in ['connect','init','save','put_job']:setattr(store,name,forbidden)
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    before=runner.source_map();fixture_manifest_hash=runner.sha(Path(fixture)/'fixture-manifest.json')
    m,unused,cfg,facts=runner.fixture(fixture)
    previewdir=Path(registered_preview);store.DATA=previewdir/'data'
    saved=runner.read(previewdir/'saved-project.json');doc=Document.model_validate(saved)
    expected=cfg.model_dump(mode='json');expected_sha=hashlib.sha256(runner.canonical(expected)).hexdigest()
    workflow=penb_workflow.report(doc)
    compiled=penb_project_adapter.compile_project(doc,cfg)
    plan=penb_assessment_calc.reference_plan(compiled,cfg)
    refs=penb_reference_calculation.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    witness=compiled['energy_reference_area_binding']
    reproduced=penb_reference_area_binding.reproduce_recorded(witness,doc,compiled,cfg)
    checks=[]
    def check(id_,ok,**details):
        checks.append(dict(id=id_,passed=bool(ok),**details))
        runner.dump(output/'checks.json',checks)
        if not ok:raise AssertionError(id_)
    check('all_GROUP_FIELDS_reconstruct_exact_frozen_configuration',workflow['calculation']['configuration']==expected and workflow['calculation']['ready_for_working_preview'])
    check('compiled_configuration_SHA_equals_canonical_fixture',compiled['configuration_sha256']==expected_sha)
    check('compiled_source_identity_is_registered_HTTP_project',compiled['source_document_identity']==document_identity(doc))
    check('EVP_fresh_source_witness_verified',compiled['energy_reference_area_verified'] and witness['energy_reference_area_source_verified'] and witness['configuration_sha256']==expected_sha and not witness['reasons'] and not witness['binding_reasons'])
    check('EVP_is_explicit_80m2_not_inferred_from_Ause',witness['energy_reference_area_m2']==80 and witness['reference_area_never_inferred_from_useful_area'] is True and len(witness['source_facts'])==1 and witness['source_facts'][0]['property']=='external_energy_reference_area_m2')
    check('manifest_bound_recorded_EVP_reproduction_has_no_new_authentication',reproduced['no_new_source_authentication'] and reproduced['source_files_reread'] is False)
    check('both_current_reference_purposes_build_without_solver',set(refs)=={'classification','requirement'} and all(r is not None for r in refs.values()))
    source=(ROOT/'scripts/run_penb_closure_document.py').read_text();tree=ast.parse(source)
    helpers={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
    execute=helpers['execute'];calls=[n for n in ast.walk(execute) if isinstance(n,ast.Call)]
    labels={n.args[0].value for n in calls if isinstance(n.func,ast.Name) and n.func.id=='check' and n.args and isinstance(n.args[0],ast.Constant)}
    required={'preview_configuration_SHA_exact','result_readiness_and_source_configuration_SHA_exact','result_has_current_source_bound_EVP','downloaded_archive_config_EVP_physical_inputs_and_PDF_bound','rendered_PDF_page_count_matches_server_receipt','actual_frozen_replay_recomputed','replay_has_every_case_and8760','all_A_to_J_data_complete','case_scoped_chain_ready','complete_unsigned_document_status','specialist_K_and_ENEX_issuance_blank','no_legal_or_universal_acceptance'}
    check('full_worker_has_explicit_new_public_contract_checks',required<=labels,required=sorted(required))
    check('archive_inspection_is_in_actual_full_path',any(isinstance(n.func,ast.Name) and n.func.id=='inspect_downloaded_archive' for n in calls))
    archive_text=ast.get_source_segment(source,helpers['inspect_downloaded_archive'])
    check('archive_inspection_binds_config_EVP_physical_input_and_PDF',all(s in archive_text for s in ['reproduce_recorded','configuration_sha256','thermal','input_sha256','document_export_verification','report.pdf','protocol-data.json','all_member_hashes_verified']))
    check('runner_actually_invokes_existing_replay_not_only_inspects_archive',any(isinstance(n.func,ast.Attribute) and n.func.attr=='run' and isinstance(n.func.value,ast.Name) and n.func.value.id=='subprocess' for n in calls) and "scripts/replay_penb_assessment.py" in source)
    check('fixture_and_backend_unchanged',runner.sha(Path(fixture)/'fixture-manifest.json')==fixture_manifest_hash and runner.source_map()==before)
    runner.dump(output/'EVP-current-compiler-observation.json',witness)
    runner.dump(output/'source-guard-observed.json',dict(backend_sources_sha256=before,immutable_release_freeze=False))
    runner.dump(output/'completion.json',dict(schema='closure-document-full-contract-offline-inspection/v1',checks=checks,configuration_sha256=expected_sha,fixture_manifest_sha256=fixture_manifest_hash,runner_sha256=runner.sha(ROOT/'scripts/run_penb_closure_document.py'),inspector_sha256=runner.sha(Path(__file__)),source_document_identity=document_identity(doc),backend_files=len(before),annual_solver_calls=0,HTTP_server_started=False,SQLite_connection_opened=False,PDF_created=False,actual_replay_run=False,complete_unsigned_document_claimed=False,next_step='Await final immutable backend freeze and root authorization, then execute full runner once and inspect every rendered PDF page.',can_issue=False))
    print(json.dumps(dict(checks=len(checks),passed=sum(c['passed'] for c in checks),annual_solver_calls=0,fixture_manifest_sha256=fixture_manifest_hash,configuration_sha256=expected_sha),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--fixture',type=Path,required=True);p.add_argument('--registered-preview',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();inspect(a.fixture,a.registered_preview,a.output)
