"""Source-frozen synthetic P9: evidence -> HTTP preview -> annual -> H/I PDF/replay.

Reuse S02/S04 input archetypes only and recompute all four comparisons with
MPO Adm1; never reuse their numerical results. Compute the combined scenario.
No normative acceptance, vendor agreement or issued certificate is asserted.
"""
from __future__ import annotations
import argparse,copy,gzip,hashlib,importlib.util,json,math,os,socket,subprocess,sys,time,traceback,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import run_penb_parity_systems as systems_runner
BASE=ROOT/'artifacts/penb-parity-2026-10-26/systems/document'
PARENT=ROOT/'artifacts/penb-seasonal-completion-2026-10-25/pipeline018/run_generic_intake_http_018.py'
THREAD_ENV={key:'1' for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS')}

def configure_runtime():
    # Runtime values are part of the engine fingerprint, so the coordinator
    # must use the same declared environment before importing the backend.
    os.environ.update(THREAD_ENV)

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def read(p):return json.loads(p.read_text())
def gzread(p):return json.loads(gzip.decompress(p.read_bytes()))
def gzdump(p,v):
    with gzip.GzipFile(filename=str(p),mode='wb',mtime=0) as f:f.write(canonical(v))

def authored_facts():
    return dict(schema='P9-authored-fiction-not-real-property-v1',date='2026-10-26',
        hypothetical_building='Opaque80m2/216m3 authored hypothetical office, one conditioned nonresidential zone, real MPO Adm1 normative use profile. No real house data.',
        normative_profile=dict(id='Adm1',source='Current bundled public MPO normative hourly profile; exact corpus and calendar hashes recorded by adapter.'),
        requirement_route=dict(purpose='new_building_from_2022',exemptions_claimed=False,meaning='Authored test purpose; failure to meet limits must be reported, not changed to pass.'),
        wall_insulation=dict(thickness_m=.16,conductivity_w_mk=.039,meaning='Authored additional resistance; other layers, area and capacity unchanged for this declared controlled comparison.'),
        financial=dict(prices_czk_kwh={'gas':2.,'electricity':6.},HP_investment_czk=300000.,insulation_investment_czk=160000.,combined_investment_czk=460000.,combined_lifetime_years=20.,costs_are_synthetic_declared_not_quoted=True),
        technical_test_decisions=dict(heat_pump='Hypothetical controlled installation allowed, exact S04 seasonal method and auxiliary boundary retained.',
            renewables='Authored test condition: no additional structural load or ground area is allowed for onsite solar; hypothetical infeasibility declaration, not a structural assessment of a real roof.',
            cogeneration='Authored test condition: no installation space or exhaust route for a CHP device; hypothetical technical exclusion.',
            district_heat='Authored test condition: no accessible heat network exists for this hypothetical site; not inferred from a real location.'),
        data_status='All new facts syntheticdeclared; schema/transport does not authenticate technical feasibility or accept national methods.',
        ENEX='Deferred TODO; no submission',specialist='Identity and signature must remain blank',can_issue=False)

def basis(facts,locator):return dict(title='Explicit synthetic P9 test input and computed comparison',edition='2026-10-26',sha256=hashlib.sha256(canonical(facts)).hexdigest(),locator=locator+'; authored hypothetical case, not a real property or normative default')

def insulation_config(config,facts):
    from backend.penb_assessment_models import Assessment
    raw=config.model_dump(mode='json');r=facts['wall_insulation']['thickness_m']/facts['wall_insulation']['conductivity_w_mk']
    raw['constructions']['wall']['u_w_m2k']=1/(1/raw['constructions']['wall']['u_w_m2k']+r)
    raw['constructions']['wall']['assembly']=None
    raw['include_sensitivity']=False;raw['include_gain_attribution']=False
    return Assessment.model_validate(raw)

def cost(carriers,prices):return math.fsum(carriers.get(k,0.)*v for k,v in prices.items())

def normative_profile(config):
    from backend.penb_assessment_models import Assessment
    from backend import penb_profiles
    raw=config.model_dump(mode='json')
    profile=penb_profiles.expand('Adm1')
    required_lux={h['illuminance_lx'] for h in profile['hours'] if h['illuminance_lx']}
    if required_lux!={500.}:raise ValueError('MPO Adm1 required illuminance changed; review reporting input.')
    report_basis=dict(title='Synthetic office lighting design matched to MPO Adm1 target',edition='MPO-ENB2023 selected profile',sha256=penb_profiles.PROFILE_SHA,locator='Adm1-profil illumination500lux; authored synthetic LED design target matched to this profile, not measured real installation.')
    for record in raw['document_data']['equipment_metadata']['lighting'].values():
        record.update(average_required_illuminance_lx=500.,light_source_type='Synthetic LED office design',source_basis=report_basis)
    raw['document_data']['predominant_use']='Syntetická administrativa - profil MPO Adm1'
    for use in raw['zones'].values():
        use['profile_id']='Adm1';use['declared_profile']=None;use['design_units']=None
    raw['source_notes']=[]
    return Assessment.model_validate(raw)


def comparisons(output,facts):
    from backend.models import Document
    from backend import penb_project_adapter as adapter,penb_assessment_calc as calc,epb_building
    doc=Document.model_validate_json(systems_runner.PROJECT.read_text());doc.name='Parita PENB - syntetická administrativa'
    for room in doc.rooms:room.name='Syntetická administrativní zóna'
    items={};calls=[]
    for name,case in [('baseline','S02'),('HP','S04'),('insulation','S02'),('combined','S04')]:
        cfg,_=systems_runner.build_configuration(case);cfg=normative_profile(cfg)
        if name in ['insulation','combined']:cfg=insulation_config(cfg,facts)
        compiled=adapter.compile_project(doc,cfg)
        gzdump(output/(name+'-services.json.gz'),compiled['services']);dump(output/(name+'-configuration.json'),cfg.model_dump(mode='json'))
        result=calc.coupled_systems(compiled['actual'],compiled['services'],cfg)
        if result['recoverable_loss_iterations']!=1:raise ValueError('Unexpected additional comparison iteration.')
        payload={k:v for k,v in result.items() if k!='physical_input'};payload['physical_input']=result['physical_input'].model_dump(mode='json')
        gzdump(output/(name+'-result.json.gz'),payload);items[name]=payload
        calls.append(dict(name=name,hours=len(result['thermal']['hourly']),input_sha256=result['thermal']['input_sha256'],completed=True))
        print(json.dumps(dict(stage='comparison',case=name,status='annual_completed',Hneed_kwh=result['thermal']['annual_heating_need_kwh'])),flush=True)
    rows={name:dict(annual_primary_kwh=item['systems']['annual_nonrenewable_primary_kwh'],annual_carriers_kwh=item['systems']['carriers'],annual_cost_czk=cost(item['systems']['carriers'],facts['financial']['prices_czk_kwh']),annual_heating_need_kwh=item['thermal']['annual_heating_need_kwh']) for name,item in items.items()}
    baseline=rows['baseline'];savings={name:{k:baseline[k]-r[k] for k in ['annual_primary_kwh','annual_cost_czk','annual_heating_need_kwh']} for name,r in rows.items() if name!='baseline'}
    synergy={k:savings['combined'][k]-savings['HP'][k]-savings['insulation'][k] for k in savings['combined']}
    report=dict(schema='P9-computed-synergy-v1',rows=rows,savings=savings,interaction=synergy,
        definition='Interaction=saving(combined)-saving(HP)-saving(insulation); combined is independently recalculated, not sum of standalone savings.',
        prices=facts['financial']['prices_czk_kwh'],input_template_sources=dict(S02_fixture=dict(path=str(systems_runner.FIXTURE),sha256=digest(systems_runner.FIXTURE)),HP_profile=dict(path=str(systems_runner.HP_SOURCE),sha256=digest(systems_runner.HP_SOURCE))),old_S02_S04_numerical_results_reused=False,
        new_comparison_annual_calls=calls,full_czech_penb_validated=False,can_issue=False)
    dump(output/'synergy-report.json',report)
    return report

def authored_configuration(report,facts):
    from backend.penb_assessment_models import Assessment
    cfg,_=systems_runner.build_configuration('S02');cfg=normative_profile(cfg);raw=cfg.model_dump(mode='json');b=basis(facts,'synthetic-facts.json; new-building test purpose and scoped decisions')
    raw['source_notes']=[]
    raw['purpose']='SYNTHETIC P9 new-building documentation/requirements experiment'
    raw['address']='Parita PENB - syntetická administrativa'
    raw['requirement_route']=dict(method='CZ264:2024-explicit-requirement-route',source_basis=b,purpose='new_building_from_2022',exemptions_claimed=False)
    raw['requirement_reference_regime']='nzeb_2022'
    raw['include_gain_attribution']=True;raw['include_sensitivity']=False
    raw['investment_czk']=facts['financial']['combined_investment_czk'];raw['energy_prices_czk_kwh']=facts['financial']['prices_czk_kwh']
    eb=dict(title='Actually executed synthetic HP and insulation synergy comparison',edition='2026-10-26',sha256=hashlib.sha256(canonical(report)).hexdigest(),locator='synergy-report.json; baseline S02 vs independently recalculated combined S04+160mm/.039 insulation, exact recorded prices. Not a vendor or normative acceptance.')
    annual=report['savings']['combined']['annual_cost_czk']
    if annual<=0:raise ValueError('Computed annual saving is nonpositive; current economic schema needs a reported limitation, not a fitted price.')
    alternatives=[]
    for system in ['renewables','cogeneration','district_heat']:
        bb=copy.deepcopy(b);bb['locator']='synthetic-facts.json/technical_test_decisions/'+system+'; explicitly hypothetical technical decision'
        alternatives.append(dict(id='P9-HYPOTHETICAL-'+system,system=system,technically_feasible=False,technical_basis=bb))
    alternatives.append(dict(id='P9-HP-PLUS-INSULATION-COMPUTED',system='heat_pump',technically_feasible=True,technical_basis=b,
        economics=dict(comparison='alternative_investment',investment_czk=facts['financial']['combined_investment_czk'],annual_saving_czk=annual,lifetime_years=facts['financial']['combined_lifetime_years'],basis=eb),
        before_nonrenewable_primary_kwh=report['rows']['baseline']['annual_primary_kwh'],after_nonrenewable_primary_kwh=report['rows']['combined']['annual_primary_kwh'],energy_calculation_basis=eb))
    raw['alternative_assessments']=alternatives
    raw['document_data']['building_description']='Explicit fictional P9 building: complete test inputs for requirement assessment and a recalculated HP/insulation combination; no real building or authority to issue.'
    return Assessment.model_validate(raw)

def records_for(doc,cfg,facts,report):
    from backend import penb
    sys.path.insert(0,str(PARENT.parent));spec=importlib.util.spec_from_file_location('_P9_generic018',PARENT);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    records=module.authored_records(doc,cfg);zones=cfg.zones
    for record in records:
        record.update(source_note='Explicit authored P9 test group '+record['key']+'; synthetic-facts.json SHA256 '+hashlib.sha256(canonical(facts)).hexdigest()+'; source-backed computed comparison synergy-report.json SHA256 '+hashlib.sha256(canonical(report)).hexdigest(),
            uncertainty='Controlled hypothetical test values; technical feasibility and normative applicability are not independently authenticated.',next_action='Preserve exact saved value and evidence-derived preview; do not promote input completeness to engine acceptance.')
        v=record['value'];group=record['key']
        if group=='purpose':v.update(purpose='new_building',assessed_state='proposed')
        if group=='zones':v['assignments']=[dict(zone_id=k,profile_id=z.profile_id,residential=z.residential,conditioned=True) for k,z in zones.items()]
        if group=='profiles':record.update(status='normative',basis='norm');v.update(standard='Public MPO normative hourly use profiles',edition='Current bundled MPO profile corpus; exact profile and calendar SHA256 recorded',profile_ids=[z.profile_id for z in zones.values()])
        if group=='dhw':v.update(installed=True,details='Separate synthetic gas DHW device, authored40L/day and exact loss/temperature contract.')
        if group=='ventilation':v.update(mode='natural',details='Authored natural design-or-off calendar; no actual fans/heat recovery/infiltration in this source case.')
        if group=='alternatives':v.update(alternatives=[x.id for x in cfg.alternative_assessments],measures=['160mm/.039 authored wall insulation','Explicit shared seasonalHP3.82/3.15 source','Independently recalculated combined scenario; interaction in synergy-report.json'],technical_economic_environmental_assessment='Three explicit hypothetical technical exclusions and one quantified HP+insulation alternative; every assumption and actual calculation has a source digest.')
    return [penb.Input.model_validate(x).model_dump(mode='json') for x in records]

def server_entrypoint(path,output):
    text='''import sys,json,hashlib\nfrom pathlib import Path\nsys.path.insert(0,ROOT)\nfrom backend import store,epb_building\nstore.DATA=Path(DATA)\noriginal=epb_building.calculate\ncalls=[]\ndef observed(case,**kwargs):\n    if len(calls)>=6:raise AssertionError("P9 refuses a seventh worker annual call")\n    item=dict(name=case.name,input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),hours=8760,completed=False)\n    calls.append(item);Path(LOG).write_text(json.dumps(calls))\n    result=original(case,**kwargs);item["completed"]=True;Path(LOG).write_text(json.dumps(calls))\n    return result\nepb_building.calculate=observed\nimport uvicorn\nuvicorn.run("backend.app:app",host="127.0.0.1",port=PORT,access_log=False)\n'''
    text='ROOT='+repr(str(ROOT))+'\nDATA='+repr(str(output/'data'))+'\nLOG='+repr(str(output/'worker-annual-calls.json'))+'\nPORT=int(__import__("sys").argv[1])\n'+text
    path.write_text(text)

def execute(output,sourceguard,comparison_source=None):
    import httpx
    from backend.models import Document
    from backend import penb_assessment
    facts=authored_facts();dump(output/'synthetic-facts.json',facts)
    if comparison_source is None:
        report=comparisons(output,facts);new_comparison_calls=4
    else:
        source=Path(comparison_source).resolve()
        if read(source/'synthetic-facts.json')!=facts or read(source/'source-guard.json')!=sourceguard:
            raise ValueError('Comparison reuse has different authored facts or source freeze.')
        names=['synergy-report.json','insulation-configuration.json','combined-configuration.json','insulation-result.json.gz','combined-result.json.gz','insulation-services.json.gz','combined-services.json.gz']
        for name in names:(output/name).write_bytes((source/name).read_bytes())
        report=read(output/'synergy-report.json');new_comparison_calls=0
        for name in ['insulation','combined']:
            payload=gzread(output/(name+'-result.json.gz'))
            if payload['systems']['annual_nonrenewable_primary_kwh']!=report['rows'][name]['annual_primary_kwh']:
                raise ValueError('Reused comparison primary operand differs.')
        dump(output/'comparison-reuse.json',dict(source=str(source),files={name:digest(source/name) for name in names},new_comparison_annual_calls=0,prior_completed_annual_calls=len(report['new_comparison_annual_calls'])))
    cfg=authored_configuration(report,facts)
    dump(output/'expected-configuration.json',cfg.model_dump(mode='json'))
    doc=Document.model_validate_json(systems_runner.PROJECT.read_text());doc.name='Parita PENB - syntetická administrativa'
    for room in doc.rooms:room.name='Syntetická administrativní zóna'
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    entry=output/'isolated-server.py';server_entrypoint(entry,output)
    env={**os.environ,**THREAD_ENV,'PYTHONDONTWRITEBYTECODE':'1'}
    checks=[]
    def check(name,ok,**details):
        checks.append(dict(id=name,passed=bool(ok),**details));dump(output/'checks.json',checks)
        if not ok:raise AssertionError(name+' '+str(details))
    with (output/'server.log').open('w') as log:
        server=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(entry),str(port)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(base_url='http://127.0.0.1:'+str(port),timeout=180,trust_env=False) as client:
                for _ in range(250):
                    if server.poll() is not None:raise RuntimeError('Isolated P9 server stopped')
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    time.sleep(.1)
                else:raise TimeoutError('Isolated server startup')
                response=client.post('/api/projects',json=dict(name='SYNTHETIC P9 H-I documentation test',demo=False));response.raise_for_status();created=response.json();doc.id=created['id'];doc.revision=created['revision']
                response=client.put('/api/projects/'+doc.id,json=doc.model_dump(mode='json'));response.raise_for_status();response=client.get('/api/projects/'+doc.id);response.raise_for_status();doc=Document.model_validate(response.json())
                records=records_for(doc,cfg,facts,report);dump(output/'records.json',records);dump(output/'synced-project-before-evidence.json',doc.model_dump(mode='json'))
                url='/api/projects/'+doc.id
                response=client.post(url+'/penb/inputs',json=dict(revision=doc.revision,engine='custom',inputs=records));response.raise_for_status()
                saved=client.get(url);saved.raise_for_status();saved=saved.json();dump(output/'saved-project.json',saved)
                stored={r['key']:r for r in saved['penb']['inputs']};check('all_records_saved_exact',all(stored[r['key']]==r for r in records))
                response=client.get(url+'/penb/workflow');response.raise_for_status();workflow=response.json();dump(output/'workflow.json',workflow)
                check('evidence_workflow_ready',workflow['calculation']['ready_for_working_preview'],issues=workflow['calculation'].get('issues'),missing=workflow['calculation'].get('missing_parameters'))
                check('configuration_from_records_exact',workflow['calculation']['configuration']==cfg.model_dump(mode='json'))
                response=client.post(url+'/penb/assessment/preview',json=dict(revision=saved['revision']));response.raise_for_status();preview=response.json();dump(output/'preview.json',preview)
                check('preview_without_configuration_evidence_origin',preview['configuration_origin']=='current_building_evidence')
                check('preview_configuration_exact',preview['configuration']==cfg.model_dump(mode='json'))
                check('preview_current_frozen_implementation',preview['implementation_sha256']==penb_assessment.IMPLEMENTATION_SHA256)
                body=dict(revision=saved['revision'],preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft')
                response=client.post(url+'/penb/assessment/run',json=body);response.raise_for_status();job=response.json();dump(output/'run-request.json',body)
                start=time.monotonic()
                while time.monotonic()-start<600:
                    response=client.get('/api/jobs/'+job['id']);response.raise_for_status();job=response.json()
                    if job['status'] in ['complete','failed']:break
                    time.sleep(.25)
                dump(output/'job.json',job);check('annual_HTTP_worker_completed',job['status']=='complete',error=job.get('error'))
                result=job['result'];protocol=result['protocol'];sections={x['id']:x for x in protocol['sections']}
                check('H_complete_from_computed_alternatives',sections['H']['data_available'] and result['alternative_review']['complete_inputs'])
                check('I_complete_from_explicit_route',sections['I']['data_available'] and protocol['requirement_assessment'] is not None)
                check('I_does_not_invent_compliance',protocol['requirement_assessment']['all_applicable_requirements_satisfied'] is False)
                check('K_identity_signature_blank',all(v=='' for v in protocol['signature_block'].values()))
                check('engine_acceptance_not_inherited',not result['can_issue'] and not result['full_czech_penb_validated'] and not protocol['can_generate_complete_unsigned_penb'])
                check('worker_uses_source_intake',result['configuration_origin']=='current_building_evidence')
                before=report['rows']['baseline']['annual_primary_kwh'];fresh=result['cases']['actual']['systems']['annual_nonrenewable_primary_kwh']
                check('alternative_before_matches_actual_fresh_worker',abs(before-fresh)<=1e-8,old=before,fresh=fresh)
                files={}
                for name,urlfile in result['files'].items():
                    response=client.get(urlfile);response.raise_for_status();(output/name).write_bytes(response.content);files[name]=digest(output/name)
                check('PDF_and_replay_downloaded',bool((output/'report.pdf').read_bytes().startswith(b'%PDF')) and zipfile.is_zipfile(output/'replay.zip'))
                check('source_project_not_mutated_by_preview_worker',client.get(url).json()==saved)
                calls=read(output/'worker-annual-calls.json');check('exact_six_observed_worker_annual_calls',len(calls)==6 and all(x['completed'] for x in calls))
                dump(output/'worker-summary.json',dict(status='H_I_data_available_not_normative_acceptance',checks=len(checks),passed=sum(x['passed'] for x in checks),sections=sections,requirements=protocol['requirement_assessment'],actual_primary_kwh=fresh,worker_annual_calls=calls,comparison_annual_calls=new_comparison_calls,files=files,normative_profile_id='Adm1',old_S02_S04_numeric_reused=False,source_intake_E2E=True,production_data_used=False,new_vendor_runs=0,can_issue=False,full_czech_penb_validated=False))
                print(json.dumps(dict(stage='HTTP_worker',status='completed',checks=len(checks),H=sections['H']['data_available'],I=sections['I']['data_available'],K_blank=True)),flush=True)
        finally:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()
    # Repository replay actually recomputes all five cases plus counterfactual.
    replay=subprocess.run([str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/replay_penb_assessment.py'),str(output/'replay.zip')],cwd=ROOT,env=env,text=True,capture_output=True,timeout=600)
    (output/'replay.stdout.json').write_text(replay.stdout);(output/'replay.stderr.txt').write_text(replay.stderr)
    check('actual_replay_recomputed_success',replay.returncode==0,error=replay.stderr[-2000:]);reproduced=json.loads(replay.stdout)
    check('replay_all_cases_and8760',reproduced['cases']==5 and reproduced['hours_per_case']==8760 and reproduced['status']=='reproduced')
    dump(output/'completion.json',dict(status='HTTP_H_I_and_actual_replay_completed_visual_review_pending',checks=len(checks),passed=sum(x['passed'] for x in checks),guard_unchanged=systems_runner.guard(Path(sourceguard['manifest_path']))==sourceguard,summary_sha256=digest(output/'worker-summary.json'),synergy_report_sha256=digest(output/'synergy-report.json'),replay=reproduced,source_intake_E2E=True,comparison_annual_calls=new_comparison_calls,worker_annual_calls=6,replay_annual_calls=6,new_vendor_runs=0,PDF_visual_review=False,can_issue=False,full_czech_penb_validated=False))

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--source-manifest',type=Path,default=systems_runner.RELEASE/'source-manifest-release018.json');parser.add_argument('--reuse-comparisons',type=Path);args=parser.parse_args()
    configure_runtime()
    guard=systems_runner.guard(args.source_manifest);output=systems_runner.new_output(args.output);dump(output/'source-guard.json',guard)
    try:execute(output,guard,args.reuse_comparisons)
    except Exception:dump(output/'failure.json',dict(traceback=traceback.format_exc(),can_issue=False));raise
if __name__=='__main__':main()
