"""Cheap source/metadata checks. Every annual solver is explicitly forbidden."""
from pathlib import Path
import argparse,copy,hashlib,json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import run_penb_closure_document as runner

def differences(a,b,path=''):
    if type(a)!=type(b):return [path]
    if isinstance(a,dict):return [p for k in set(a)|set(b) for p in ([path+'/'+k] if k not in a or k not in b else differences(a[k],b[k],path+'/'+k))]
    if isinstance(a,list):return [path] if len(a)!=len(b) else [p for i,(x,y) in enumerate(zip(a,b)) for p in differences(x,y,path+'/'+str(i))]
    return [path] if a!=b else []
def numeric_input(x):
    if isinstance(x,dict):return {k:numeric_input(v) for k,v in x.items() if k not in ['name','source_basis']}
    if isinstance(x,list):return [numeric_input(v) for v in x]
    return x

def check_fixture(folder,output):
    from backend import epb_building,epb_research,penb_assessment_calc,penb_project_adapter,penb_reference_calculation,penb_lighting_acceptance,penb_equipment_metadata,penb_measures,source_data
    def forbidden(*a,**kw):raise AssertionError('Offline closure fixture inspection must never call an annual solver.')
    epb_building.calculate=forbidden;epb_research.calculate=forbidden;penb_assessment_calc.calculate=forbidden
    m,doc,cfg,facts=runner.fixture(folder);out=Path(output);out.mkdir(parents=True,exist_ok=False);checks=[]
    def check(id_,ok,**details):
        checks.append(dict(id=id_,passed=bool(ok),**details));runner.dump(out/'checks.json',checks)
        if not ok:raise AssertionError(id_+' '+str(details))
    rows=runner.template_records(folder,cfg,'SYNTHETIC-SOURCE-ASSET');saved=doc.model_dump(mode='json');saved['penb']=dict(inputs=sorted(rows,key=lambda r:r['key']))
    req=runner.source_record(saved,'SYNTHETIC-SOURCE-ASSET',m['case_id']);source_data.Record.model_validate(req)
    check('exact_polygon_holes_and_EVP_source_fact_schema',len(req['facts'])==3 and req['facts'][-1]['targets'][0].startswith('/penb/inputs/') and req['facts'][-1]['unit']=='m2')
    check('source_facts_use_explicit_proposed_context',req['model_context']['state']==facts['model_state']=='proposed' and all(f['state']=='proposed' for f in req['facts']))
    runner.dump(out/'source-fact-payload-template.json',req)
    metadata=penb_equipment_metadata.reporting_records(cfg);check('G_shared_nameplate_and_lighting_metadata_bound',len(metadata['generators'])==1 and metadata['generators'][0]['source_id']=='one-physical-boiler' and metadata['generators'][0]['nominal_output_kw']==15. and metadata['lighting']['Z1']['average_required_illuminance_lx']==150.)
    alternatives=[penb_measures.calculate(a) for a in cfg.alternative_assessments]
    check('H_all_four_explicit_synthetic_technical_exclusions',len(alternatives)==4 and {r['system'] for r in alternatives}=={'renewables','cogeneration','district_heat','heat_pump'} and all(r['status']=='technically_infeasible' for r in alternatives))
    check('A_J_geometry_areas_metadata_consistent',cfg.document_data.zone_reference_areas_m2=={'Z1':80.} and cfg.energy_reference_area_m2==80. and cfg.document_data.external_conditioned_volume_m3==216. and cfg.document_data.part_of_project_documentation is False)
    compiled=penb_project_adapter.compile_project(doc,cfg);plan=penb_assessment_calc.reference_plan(compiled,cfg);refs=penb_reference_calculation.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    light=penb_lighting_acceptance.evaluate(cfg,compiled,refs);runner.dump(out/'lighting-no-daylight-component-review.json',light)
    check('D0_FD1_lighting_component_source_arithmetic',light['selected_lighting_component_verified'] and light['normative_no_daylight_component_verified'])
    old=json.loads((ROOT/'artifacts/penb-closure-2026-10-26/systems/own-run003/actual-input.json').read_text());new=compiled['actual'].model_dump(mode='json');delta=differences(numeric_input(old),numeric_input(new))
    allowed=lambda p:'/hours/' in p and (p.endswith('/internal_gains_w') or p.endswith('/internal_convective_fraction'))
    check('only_daylight_changes_thermal_numeric_inputs',bool(delta) and all(allowed(p) for p in delta),changed_fields=len(delta),other_fields=[p for p in delta if not allowed(p)][:15])
    check('both_source_checked_reference_purposes_built',set(refs)=={'classification','requirement'} and all(v is not None for v in refs.values()))
    summary=dict(schema='closure-document-source-fixture-offline-checks/v1',fixture_manifest_sha256=runner.sha(Path(folder)/'fixture-manifest.json'),checks=checks,annual_solver_calls=0,HTTP_server_started=False,production_DB_used=False,actual_source_binding_not_yet_executed=True,can_issue=False)
    runner.dump(out/'completion.json',summary);print(json.dumps(dict(checks=len(checks),passed=sum(c['passed'] for c in checks),annual_solver_calls=0),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--fixture',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();check_fixture(a.fixture,a.output)
