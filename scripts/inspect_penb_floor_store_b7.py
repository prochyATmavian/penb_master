#!/usr/bin/env python3
"""Source-only preflight for a distinct normatively selected B7 case."""
import hashlib,json,sys,tempfile,threading,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))


def run(name,complete_BC=False):
    import pytest
    from penb_floor_store_b7_sources import prepared_api_case,prepared_completed_BC_case
    from backend import penb_pipeline,penb_project_adapter,penb_multizone_reporting,epb_building,penb_hourly,penb_pipeline_calculation
    from backend import penb_zone_delineation,penb_useful_area_binding,penb_reference_area_binding
    from backend import penb_active_scope,penb_assessment_calc,penb_reference_calculation,penb_workflow
    from backend.penb_assessment_models import Assessment
    output=ROOT/'artifacts/penb-full-chain-2026-10-29'/name;output.mkdir(parents=True,exist_ok=False)
    patch=pytest.MonkeyPatch()
    # Inspectors legitimately read the original calculate source. Replacing
    #that callable would manufacture a source-drift failure. Observe actual
    #calls by their original code object instead, before its first operation.
    blocked_codes=tuple(module.calculate.__code__ for module in [epb_building,penb_hourly,penb_pipeline_calculation])
    annual_attempts=[]
    def no_annual_profile(frame,event,arg):
        if event=='call' and any(frame.f_code is code for code in blocked_codes):
            annual_attempts.append(frame.f_code.co_filename+':'+frame.f_code.co_name)
            raise AssertionError('B7 source preflight attempted an annual solver.')
    old_profile=sys.getprofile();old_thread_profile=threading.getprofile()
    sys.setprofile(no_annual_profile);threading.setprofile(no_annual_profile)
    with tempfile.TemporaryDirectory(prefix='floor-store-B7-inputs-') as tmp:
        try:
            amendment=None
            if complete_BC:
                client,doc,body,amendment=prepared_completed_BC_case(Path(tmp),patch)
            else:client,doc,body=prepared_api_case(Path(tmp),patch)
            response=client.post('/api/projects/'+doc.id+'/penb/pipeline/preview',json=body)
            (output/'preview.json').write_text(response.text)
            assert response.status_code==200,(response.status_code,response.text[:2000])
            preview=response.json();assert preview['ready_to_calculate'],preview.get('blockers')
            cfg=Assessment.model_validate(preview['configuration'])
            compiled=penb_project_adapter.compile_project(doc,cfg)
            compiled['pipeline_input_features']=penb_workflow.report(doc).get('features',{})
            compiled['input_review']=preview['evidence_workflow']
            plan=penb_assessment_calc.reference_plan(compiled,cfg)
            refs=penb_reference_calculation.build_references(compiled,cfg,
                requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
                requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
                boundary_contexts=cfg.reference_boundary_contexts)
            multi=penb_multizone_reporting.observe(cfg,compiled,source_document=doc,references=refs)
            zoning=penb_zone_delineation.evaluate(cfg,compiled,source_document=doc)
            useful=penb_useful_area_binding.compiler_observation(doc,compiled)
            external=penb_reference_area_binding.observe(doc,compiled,cfg)
            scope=penb_active_scope.report(cfg,compiled,source_document=doc)
            (output/'source-project.json').write_text(doc.model_dump_json())
            (output/'source-configuration.json').write_text(cfg.model_dump_json())
            (output/'source-bound-multizone-review.json').write_text(json.dumps(multi,ensure_ascii=False,indent=2))
            (output/'source-bound-zoning-review.json').write_text(json.dumps(zoning,ensure_ascii=False,indent=2))
            (output/'source-bound-useful-area-review.json').write_text(json.dumps(useful,ensure_ascii=False,indent=2))
            (output/'source-bound-external-area-review.json').write_text(json.dumps(external,ensure_ascii=False,indent=2))
            (output/'input-method-review.json').write_text(json.dumps(scope,ensure_ascii=False,indent=2))
            source_dir=Path(tmp)/'isolated-floor-store'/'evidence'/doc.id/'B7-explicit-building-source'
            (output/'authored-source.txt').write_bytes((source_dir/'source.txt').read_bytes())
            from backend import store
            for asset in doc.evidence:
                target=output/'source-files'/asset['id']/asset['filename'];target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(store.DATA/'evidence'/doc.id/asset['id']/asset['filename'],target)
            receipt=dict(status='source_preflight_completed',annual_solver_called=bool(annual_attempts),
                source_inspected_callables_not_monkeypatched=True,annual_call_guard='original_code_objects_sys_and_threading_setprofile',
                source_BC_completed=complete_BC,source_amendment=amendment,
                source_only_intake_ready=preview['ready_to_calculate'],configuration_coupling=cfg.zone_coupling,
                compiled_coupling=compiled['actual'].partition_coupling,
                source_zone_delineation_verified=zoning['data_binding_verified'] and zoning['selected_zoning_criteria_verified'],
                useful_source_review=useful,external_area_review=external,
                selected_method_review={key:multi.get(key) for key in ['status','selected_czech_default_route_verified',
                    'uncoupled_operator_mapping_verified','selected_zone_delineation_criteria_verified','dependencies','reasons','reference_reasons']},
                component_states=[dict(id=r['id'],status=r['status'],reason=r['reason']) for r in scope['components']],
                implementation=penb_pipeline.implementation(),source_project_sha256=hashlib.sha256(doc.model_dump_json().encode()).hexdigest(),
                prior_research_witness001_modified=False,whole_PENB_accepted=False,can_issue=False)
            (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
            print(json.dumps({key:receipt[key] for key in ['status','annual_solver_called','configuration_coupling',
                'compiled_coupling','source_zone_delineation_verified','selected_method_review']},ensure_ascii=False))
            return receipt
        finally:
            sys.setprofile(old_profile);threading.setprofile(old_thread_profile);patch.undo()


if __name__=='__main__':
    if len(sys.argv) not in (2,3) or Path(sys.argv[1]).name!=sys.argv[1] or (len(sys.argv)==3 and sys.argv[2]!='--complete-bc'):
        raise ValueError('Use a new simple output name, optionally --complete-bc.')
    run(sys.argv[1],complete_BC=len(sys.argv)==3)
