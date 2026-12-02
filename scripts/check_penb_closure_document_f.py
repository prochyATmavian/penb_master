"""Prove new authored F facts change reporting only; no annual/HTTP/DB calls."""
import argparse,copy,hashlib,json,math,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import run_penb_closure_document as runner

def inspect(parent,current,old_full,output):
    from backend import epb_building,epb_research,penb_hourly,penb_project_adapter,penb_assessment_calc as calc,penb_reference_calculation as refs,penb_protocol_acceptance as protocol,source_data,store
    def forbidden(*args,**kwargs):raise AssertionError('F metadata check forbids annual, HTTP and database operations.')
    for module in [epb_building,epb_research,penb_hourly]:module.calculate=forbidden
    calc.calculate=forbidden
    for name in ['connect','save','init','put_job']:setattr(store,name,forbidden)
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    before=runner.source_map();parent_m,doc0,cfg0,_=runner.fixture(parent);new_m,doc1,cfg1,_=runner.fixture(current)
    checkrows=[]
    def check(id_,ok,**details):
        checkrows.append(dict(id=id_,passed=bool(ok),**details));runner.dump(output/'checks.json',checkrows)
        if not ok:raise AssertionError(id_+' '+str(details))
    check('source_document_geometry_bytes_unchanged',doc0.model_dump_json()==doc1.model_dump_json())
    raw0,raw1=cfg0.model_dump(mode='json'),cfg1.model_dump(mode='json');raw1_without=copy.deepcopy(raw1);raw1_without['envelope_design']=raw0['envelope_design']
    check('only_configuration_change_is_explicit_authored_design_conditions',raw0==raw1_without and cfg1.envelope_design.zone_temperatures_c=={'Z1':20.} and cfg1.envelope_design.outdoor_temperature_c==-15.)
    sourcefacts=runner.read(Path(current)/'synthetic-envelope-design-facts.json')
    check('new_design_facts_are_independent_synthetic_source',sourcefacts['synthetic'] and not sourcefacts['real_property_claimed'] and 'neither temperature was inferred' in sourcefacts['fact_origin'] and cfg1.envelope_design.source_basis.sha256==runner.sha(Path(current)/'synthetic-envelope-design-facts.json'))
    models=[];hashrows={};envs=[]
    for tag,doc,cfg in [('old005',doc0,cfg0),('new006',doc1,cfg1)]:
        compiled=penb_project_adapter.compile_project(doc,cfg);plan=calc.reference_plan(compiled,cfg)
        references=refs.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
        compiled['reference_value_audit']=calc.reference_value_audit(compiled,cfg)
        cases={'actual':compiled['actual'],**{p:r['case'] for p,r in references.items()}}
        hashrows[tag]={k:hashlib.sha256(v.model_dump_json().encode()).hexdigest() for k,v in cases.items()}
        hashrows[tag]['services']=hashlib.sha256(runner.canonical(compiled['services'])).hexdigest()
        models.append((compiled,references,cases))
        actual_env=calc.envelope_indicator(compiled,cases['actual'],configuration=cfg)
        ref_env={p:calc.envelope_indicator(compiled,r['case'],reference_u=r['limits'],configuration=cfg,reference_bridge_delta_u=r['audit']['parameters']['thermal_bridge_delta_u_w_m2k']) for p,r in references.items()}
        envs.append(dict(actual=actual_env,**ref_env))
    check('actual_and_both_reference_physical_inputs_byte_identical',all(hashrows['old005'][k]==hashrows['new006'][k] for k in ['actual','classification','requirement']),hashes=hashrows)
    check('services_canonical_bytes_identical',hashrows['old005']['services']==hashrows['new006']['services'])
    changes={}
    for purpose in ['actual','classification','requirement']:
        changes[purpose]={k:dict(before=envs[0][purpose][k],after=envs[1][purpose][k],absolute_difference=abs(envs[0][purpose][k]-envs[1][purpose][k])) for k in ['mean_u_w_m2k','area_m2','htr_w_k']}
    check('actual_and_reference_numeric_envelope_indicators_unchanged',all(math.isclose(r['before'],r['after'],rel_tol=0,abs_tol=16*math.ulp(max(1.,abs(r['before'])))) for rows in changes.values() for r in rows.values()),floating_arithmetic_only_bound='16 ulp of the larger operand; not a normative tolerance',changes=changes)
    old_result=runner.read(Path(old_full)/'result.json');new_result=copy.deepcopy(old_result)
    new_result.update(configuration=raw1,envelope_actual=envs[1]['actual'],envelope_reference=envs[1]['classification'],envelope_references_by_purpose={p:envs[1][p] for p in ['classification','requirement']},reference_value_audit=models[1][0]['reference_value_audit'])
    oldF=protocol.envelope_table(old_result);newF=protocol.envelope_table(new_result)
    check('preserved_full001_F_was_incomplete_not_relabelled',oldF['complete_row_data'] is False and any('design_indoor_temperature_c' in row['missing_fields'] for row in oldF['rows']))
    check('new_F_all_rows_complete_with_explicit_20C',newF['complete_row_data'] and all(row['design_indoor_temperature_c']==20. and not row['missing_fields'] for row in newF['rows']))
    # Source fact values/pointers are authored, then bound to the actual sorted
    # record inventory. No new asset or semantic-source certification is claimed.
    records=runner.template_records(current,cfg1,'SYNTHETIC-SOURCE-ASSET');saved=doc1.model_dump(mode='json');saved['penb']={'inputs':sorted(records,key=lambda r:r['key'])}
    extras=runner.read(Path(current)/'source-fact-templates.json');request=runner.source_record(saved,'SYNTHETIC-SOURCE-ASSET',new_m['case_id'],extras);source_data.Record.model_validate(request)
    Ffacts=[f for f in request['facts'] if f['property'].startswith('design_')]
    check('F_source_fact_templates_resolve_exact_current_GROUP_FIELDS_targets',len(request['facts'])==5 and len(Ffacts)==2 and all('/value/calculation/envelope_design/' in f['targets'][0] and f['state']=='proposed' for f in Ffacts))
    check('parent_fixture_and_all_backend_sources_unchanged',runner.sha(Path(parent)/'fixture-manifest.json')==new_m['parent_fixture']['manifest_sha256'] and runner.source_map()==before)
    runner.dump(output/'F-source-data-request-template.json',request);runner.dump(output/'F-reporting-algebra-only-before-after.json',dict(before=oldF,after=newF,old_result_used_only_for_algebraic_metadata_diff_not_new_E2E=True,annual_results_reused_as_new_test=False))
    receipt=dict(schema='SC1D0-F-explicit-source-offline-diff/v1',checks=checkrows,parent_fixture_manifest_sha256=runner.sha(Path(parent)/'fixture-manifest.json'),new_fixture_manifest_sha256=runner.sha(Path(current)/'fixture-manifest.json'),physical_and_services_hashes=hashrows,configuration_sha256=hashlib.sha256(runner.canonical(raw1)).hexdigest(),source_guard_backend_sha256=before,annual_solver_calls=0,HTTP_started=False,production_DB_used=False,old_full001_relabelled=False,new_complete_unsigned_E2E_claimed=False,next_step='Use fixture006 in a fresh SOURCE->MCP/HTTP worker with the final code freeze, then render and inspect F and all other pages.',can_issue=False)
    runner.dump(output/'completion.json',receipt);print(json.dumps(dict(checks=len(checkrows),passed=sum(r['passed'] for r in checkrows),fixture_manifest_sha256=receipt['new_fixture_manifest_sha256'],configuration_sha256=receipt['configuration_sha256'],annual_solver_calls=0),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--parent',type=Path,required=True);p.add_argument('--current',type=Path,required=True);p.add_argument('--old-full',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();inspect(a.parent,a.current,a.old_full,a.output)
