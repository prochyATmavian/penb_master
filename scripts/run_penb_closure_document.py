"""Generic frozen SOURCE -> HTTP -> unsigned PDF -> actual replay acceptance.

Preview mode forbids every thermal solve. Full mode requires an explicit
immutable all-backend source manifest. Both use a new isolated HTTP database.
"""
from __future__ import annotations
import argparse,copy,gzip,hashlib,json,os,socket,subprocess,sys,time,traceback,zipfile
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
THREAD_ENV={k:'1' for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']}
os.environ.update(THREAD_ENV)
sys.path.insert(0,str(ROOT))
def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def read(p):return json.loads(p.read_text())
def now():return datetime.now(timezone.utc).isoformat()
def source_map():return {str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'backend').glob('*.py'))}

def guard(manifest):
    current=source_map()
    if manifest is None:return dict(release_freeze=False,backend_sources_sha256=current)
    p=Path(manifest).resolve();raw=read(p)
    candidates=[raw]+[raw.get(k,{}) for k in ['files','backend_hashes','backend_sources_sha256']]
    maps=[{k:v for k,v in x.items() if k.startswith('backend/') and k.endswith('.py')} for x in candidates if isinstance(x,dict)]
    expected=next((x for x in maps if x),{})
    if expected!=current:raise ValueError('Immutable source manifest does not cover exactly the current backend source files.')
    return dict(release_freeze=True,manifest_path=str(p),manifest_sha256=sha(p),backend_sources_sha256=expected)

def fixture(folder):
    folder=Path(folder).resolve();m=read(folder/'fixture-manifest.json')
    for name,h in m['files'].items():
        if Path(name).name!=name or sha(folder/name)!=h:raise ValueError('Fixture hash mismatch: '+name)
    if m.get('synthetic') is not True:raise ValueError('This runner requires an explicitly synthetic source fixture.')
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    return m,Document.model_validate_json((folder/'document.json').read_text()),Assessment.model_validate_json((folder/'configuration.json').read_text()),read(folder/'synthetic-facts.json')

def records_for(doc,cfg,facts,asset_id,case_id):
    from backend import penb,penb_climate,penb_workflow as w
    raw=cfg.model_dump(mode='json');ids=list(raw['zones'])
    data=dict(identity=dict(address=raw['address'],building_identifier=case_id,scope='Entire authored synthetic test building; no real property'),
        purpose=dict(purpose='new_building',assessed_state='proposed'),
        geometry=dict(dimension_basis='external',verification='Explicit synthetic coordinates, height and empty opening/holes inventory in registered source-specification.txt.',north_deg=doc.settings.north,opening_inventory_verified=True,opening_inventory_method='Complete authored opaque fixture explicitly has no windows or doors.'),
        reference_area=dict(value_m2=raw['energy_reference_area_m2'],method='Explicit external energy-reference area test specification; source bound separately from useful internal area.'),
        zones=dict(assignments=[dict(zone_id=z,profile_id=u['profile_id'],residential=u['residential'],conditioned=True) for z,u in raw['zones'].items()]),
        opaque=dict(constructions=[dict(id=k,kind=raw['constructions'][k].get('kind') or k,u_w_m2k=raw['constructions'][k]['u_w_m2k'],method='Explicit authored test specification, not a real construction survey.',zone_ids=ids) for k in ['wall','roof','floor']]),
        openings=dict(types=[]),bridges=dict(method='Declared synthetic deltaU',parameters={'delta_u':raw['thermal_bridge_delta_u']},justification='Source input is preserved; no bridge fitted to energy results.'),
        boundaries=dict(method='Explicit source geometry',contacts=['outdoors'],assumptions='All opaque faces contact outside air; no ground, neighbours or interzone contacts.'),
        shading=dict(method='No glazing or solar gains',sources=['Complete synthetic source inventory'],assumptions='No optical or shading branch is used.'),
        climate=dict(dataset_id='MPO-ENB2023-hourly-2022',edition='Current bundled public MPO normative hourly data',sha256=penb_climate.EXPECTED_SHA256,normative_basis=penb_climate.SOURCE),
        profiles=dict(standard='Public MPO normative hourly use profiles',edition='Current bundled source hashes',profile_ids=[u['profile_id'] for u in raw['zones'].values()],assignments=ids),
        heating=dict(installed=True,generators=[dict(id=s['id'],fuel=s['carrier'],kind=s['kind'],efficiency=s['heating_performance']) for s in raw['shared_heating_dhw_supply']['sources']],distribution='Explicit source H distribution and emission; one shared H/TV boiler; declared operating-mean auxiliary calendar.'),
        cooling=dict(installed=False),ventilation=dict(mode='natural',details='Normative source profile; no mechanical ventilation, infiltration or heat recovery.'),
        humidity=dict(installed=False),dhw=dict(installed=True,details='Same physical gas boiler as H; explicit source hot/cold temperatures, tank and pipe losses and independent draw-calendar auxiliary.'),
        lighting=dict(method='Explicit hourly no-daylight FD=1',details='Source p, maintenance, occupancy and reference choices preserved. D=0 means no daylight reduction.'),
        renewables=dict(installed=False,produces_electricity=False),
        alternatives=dict(alternatives=[x['id'] for x in raw['alternative_assessments']],measures=[facts['recommendation_test_specification']],technical_economic_environmental_assessment='Four explicit synthetic technical exclusion specifications; downstream economics/ecology not assessed, never asserted as real technical findings.'))
    for group,fields in w.GROUP_FIELDS.items():
        data[group]['calculation']={key:copy.deepcopy(raw[key]) for key in fields if key in raw}
    for key in ['constructions','reference_un20']:data['openings']['calculation'].pop(key,None)
    rows=[]
    for group,value in data.items():
        normative=group in ['climate','profiles']
        rows.append(penb.Input.model_validate(dict(key=group,status='not_applicable' if group=='openings' else 'normative' if normative else 'documented',value=value,basis='norm' if normative else 'document',source_refs=[] if normative else [dict(asset_id=asset_id,page=1)],
            source_note=('Actual bundled MPO source, exact corpus hashes validated by compiler.' if normative else 'Explicit synthetic source-specification.txt; authored fictional '+case_id+' test specification, not an actual property or expert survey.'+(' Complete authored source inventory has no windows or doors.' if group=='openings' else '')),
            uncertainty='All new property-specific facts are authored synthetic test values; no actual building or technical authenticity claimed.',next_action='Preserve exact source values and inspect evidence-origin preview; unsigned test output only.',availability='available')).model_dump(mode='json'))
    if {r['key'] for r in rows}!=set(w.GROUP_FIELDS):raise ValueError('Evidence input inventory differs from current GROUP_FIELDS.')
    return rows

def template_records(folder,cfg,asset_id):
    """Generic runtime transport: fixture owns all documentary statements."""
    from backend import penb,penb_workflow as w
    templates=read(Path(folder)/'record-templates.json');raw=cfg.model_dump(mode='json');result=[]
    if {r['key'] for r in templates}!=set(w.GROUP_FIELDS):raise ValueError('Fixture record templates must cover the current evidence groups exactly.')
    for template in templates:
        row=copy.deepcopy(template);group=row['key']
        row['value']['calculation']={k:copy.deepcopy(raw[k]) for k in w.GROUP_FIELDS[group] if k in raw}
        if group=='openings':
            for k in ['constructions','reference_un20']:row['value']['calculation'].pop(k,None)
        row['source_refs']=[{**r,'asset_id':asset_id} for r in row['source_refs']]
        result.append(penb.Input.model_validate(row).model_dump(mode='json'))
    return result

def source_record(saved,asset_id,case_id,extra_templates=None):
    from backend import penb_useful_area_binding as a
    rooms=saved['thermal_zones'] if saved.get('thermal_zones') is not None else saved['rooms'];container='thermal_zones' if saved.get('thermal_zones') is not None else 'rooms'
    state=next(r for r in saved['penb']['inputs'] if r['key']=='purpose')['value']['assessed_state']
    if state not in ['existing','proposed']:raise ValueError('An explicit existing/proposed source model context is required.')
    facts=[]
    for i,r in enumerate(rooms):
        for key,prop in [('polygon',a.POLYGON_PROPERTY),('holes',a.HOLES_PROPERTY)]:
            facts.append(dict(id=case_id+'-'+r['id']+'-'+key,subject='Explicit synthetic useful internal outline '+r['id'],property=prop,status='documented',value=r[key],unit='m',state=state,scope='elements',element_ids=[r['id']],targets=[f'/{container}/{i}/{key}'],disposition='use',source_refs=[dict(asset_id=asset_id,page=1,locator='source-specification.txt / geometry / '+key,method='text')],note='Authored synthetic metric coordinates and every empty/nonempty hole are explicitly in the registered source.'))
    rows=saved['penb']['inputs'];index=next(i for i,r in enumerate(rows) if r['key']=='reference_area');value=rows[index]['value']['value_m2']
    facts.append(dict(id=case_id+'-external-EVP',subject='Explicit synthetic external energy-reference floor area',property='external_energy_reference_area_m2',status='documented',value=value,unit='m2',state=state,scope='whole_building',element_ids=[],targets=[f'/penb/inputs/{index}/value/value_m2'],disposition='use',source_refs=[dict(asset_id=asset_id,page=1,locator='source-specification.txt / external_energy_reference_area_m2',method='text')],note='This external energy-reference area is independently declared; equality with useful area in this test is not the proof.'))
    for template in extra_templates or []:
        indexes=[i for i,row in enumerate(rows) if row['key']==template['record_key']]
        if len(indexes)!=1:raise ValueError('Extra source fact must target a unique current evidence group.')
        i=indexes[0];pointer=template['pointer_within_record']
        if not pointer.startswith('/value/'):raise ValueError('Extra source fact must target a real evidence input value.')
        target=rows[i]
        for token in pointer[1:].split('/'):
            token=token.replace('~1','/').replace('~0','~');target=target[int(token)] if isinstance(target,list) else target[token]
        fact=copy.deepcopy(template['fact'])
        if target!=fact['value']:raise ValueError('Extra source fact differs from its current registered evidence target.')
        fact.update(state=state,targets=[f'/penb/inputs/{i}'+pointer])
        fact['source_refs']=[{**ref,'asset_id':asset_id} for ref in fact['source_refs']]
        facts.append(fact)
    return dict(revision=saved['revision'],facts=facts,pages=[dict(asset_id=asset_id,page=1,status='extracted',method='text',fact_ids=[f['id'] for f in facts],note='All current synthetic geometry and area source facts on this text page were explicitly reconciled.')],model_context=dict(state=state,note='Explicit synthetic '+state+' source model for an unsigned-document test; no real property or survey is asserted.',source_refs=[dict(asset_id=asset_id,page=1,locator='source-specification.txt / legal_test_purpose',method='text')]))

def server_file(path,output,allow_annual,budget):
    payload='''from pathlib import Path
import sys,json,hashlib
sys.path.insert(0,ROOT)
from backend import store,epb_building
store.DATA=Path(DATA)
original=epb_building.calculate
calls=[]
def observed(case,**kwargs):
    if not ALLOW:raise AssertionError("Preview mode forbids every annual thermal solve")
    if len(calls)>=BUDGET:raise AssertionError("Unexpected annual count exceeds source-declared closure budget")
    row=dict(name=case.name,input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),completed=False)
    calls.append(row);Path(LOG).write_text(json.dumps(calls))
    result=original(case,**kwargs);row["completed"]=True;Path(LOG).write_text(json.dumps(calls));return result
epb_building.calculate=observed
if not ALLOW:
    from backend import epb_research,penb_hourly,penb_assessment_calc
    def forbidden(*args,**kwargs):raise AssertionError("Preview mode forbids annual solver/orchestrator entry")
    epb_research.calculate=forbidden
    penb_hourly.calculate=forbidden
    penb_assessment_calc.calculate=forbidden
import uvicorn
uvicorn.run("backend.app:app",host="127.0.0.1",port=int(sys.argv[1]),access_log=False)
'''
    header='ROOT='+repr(str(ROOT))+'\nDATA='+repr(str(output/'data'))+'\nLOG='+repr(str(output/'worker-annual-calls.json'))+'\nALLOW='+repr(allow_annual)+'\nBUDGET='+repr(budget)+'\n'
    path.write_text(header+payload)

def inspect_downloaded_archive(output,result,cfg,saved):
    """Inspect real downloaded bytes before the separate computational replay.

    This adds no solver call and authenticates no new source. The archived EVP
    witness is rechecked against its manifest-bound source Document and model.
    """
    from backend import epb_building,penb_reference_area_binding
    from backend.models import Document
    from backend.penb_useful_area_binding import document_identity
    expected=cfg.model_dump(mode='json');config_sha=hashlib.sha256(canonical(expected)).hexdigest()
    with zipfile.ZipFile(output/'replay.zip') as archive:
        names=archive.namelist()
        if len(names)!=len(set(names)) or any(Path(n).name!=n or '\\' in n for n in names):raise ValueError('Unsafe/duplicate replay member.')
        if sum(i.file_size for i in archive.infolist())>250*1024*1024:raise ValueError('Replay archive exceeds declared bounded size.')
        manifest=json.loads(archive.read('manifest.json'))
        if set(names)!=set(manifest['files'])|{'manifest.json'}:raise ValueError('Replay manifest member inventory differs.')
        contents={n:archive.read(n) for n in manifest['files']}
    if any(hashlib.sha256(data).hexdigest()!=manifest['files'][n] for n,data in contents.items()):raise ValueError('Replay member hash differs.')
    if manifest!=read(output/'manifest.json'):raise ValueError('Downloaded and archived manifests differ.')
    if json.loads(contents['result.json'])!=result or read(output/'result.json')!=result:raise ValueError('HTTP job, downloaded and archived results differ.')
    if json.loads(contents['protocol-data.json'])!=result['protocol'] or read(output/'protocol-data.json')!=result['protocol']:raise ValueError('Protocol download/archive/result differ.')
    if json.loads(contents['configuration.json'])!=expected or read(output/'configuration.json')!=expected:raise ValueError('Configuration does not reproduce source-intake preview.')
    archived_doc=Document.model_validate_json(contents['project.json'])
    expected_doc=Document.model_validate(saved)
    if archived_doc.model_dump(mode='json')!=expected_doc.model_dump(mode='json'):raise ValueError('Replay project differs from registered source project.')
    compiled=json.loads(gzip.decompress(contents['compiled.json.gz']))
    compiled['actual']=epb_building.Building.model_validate_json(gzip.decompress(contents['actual-input.json.gz']))
    if compiled.get('configuration_sha256')!=config_sha:raise ValueError('Archived compiler configuration SHA differs.')
    if compiled.get('source_document_identity')!=document_identity(archived_doc):raise ValueError('Archived compiler source identity differs.')
    witness=compiled.get('energy_reference_area_binding')
    if witness!=result.get('energy_reference_area_binding') or not compiled.get('energy_reference_area_verified'):raise ValueError('Archived and result EVP witnesses differ or are unverified.')
    proof=penb_reference_area_binding.reproduce_recorded(witness,archived_doc,compiled,cfg)
    if not witness.get('energy_reference_area_source_verified') or witness.get('configuration_sha256')!=config_sha:raise ValueError('EVP witness does not verify this configuration.')
    physical_hashes={}
    for key,row in result['cases'].items():
        physical=epb_building.Building.model_validate_json(gzip.decompress(contents[key+'-physical-input.json.gz']))
        fingerprint=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
        if fingerprint!=row['thermal']['input_sha256']:raise ValueError('Physical/result thermal binding differs for '+key)
        physical_hashes[key]=fingerprint
    pdf=contents['report.pdf'];pdf_sha=hashlib.sha256(pdf).hexdigest()
    if pdf!=(output/'report.pdf').read_bytes():raise ValueError('Downloaded and archived PDF differ.')
    verification=result.get('document_export_verification') or {}
    if not (verification.get('status')=='rendered_pdf_structure_checked' and verification.get('sha256')==pdf_sha and verification.get('every_page_has_text') is True and verification.get('pages',0)>0 and verification.get('calculation_readiness_status')==result['case_readiness']['status'] and verification.get('can_issue') is False):raise ValueError('Actual PDF verification receipt does not bind these bytes/readiness.')
    return dict(configuration_sha256=config_sha,source_document_identity=document_identity(archived_doc),EVP_witness_observation_sha256=witness['observation_sha256'],EVP_recorded_witness_reproduction=proof,physical_input_sha256=physical_hashes,replay_manifest_files=len(contents),all_member_hashes_verified=True,PDF_sha256=pdf_sha,PDF_pages=verification['pages'],no_solver_called_by_archive_inspection=True,no_new_source_authentication=True)

def execute(args):
    import httpx
    output=Path(args.output).resolve()
    if not output.is_relative_to(ROOT/'artifacts'):raise ValueError('The isolated E2E database must remain inside artifacts.')
    output.mkdir(parents=True,exist_ok=False)
    sourceguard=guard(args.source_manifest)
    if args.mode=='full' and not sourceguard['release_freeze']:raise ValueError('Full run requires --source-manifest.')
    dump(output/'source-guard.json',sourceguard)
    m,doc,cfg,facts=fixture(args.fixture);dump(output/'fixture-reference.json',dict(path=str(Path(args.fixture).resolve()),manifest_sha256=sha(Path(args.fixture)/'fixture-manifest.json')))
    dump(output/'expected-configuration.json',cfg.model_dump(mode='json'))
    expected_config_sha=hashlib.sha256(canonical(cfg.model_dump(mode='json'))).hexdigest()
    checks=[]
    def check(id_,condition,**details):
        checks.append(dict(id=id_,passed=bool(condition),**details));dump(output/'checks.json',checks)
        if not condition:raise AssertionError(id_+' '+str(details))
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    entry=output/'isolated-server.py';server_file(entry,output,args.mode=='full',args.annual_budget)
    dump(output/'execution-start.json',dict(started_at=now(),mode=args.mode,runner_sha256=sha(Path(__file__)),server_entrypoint_sha256=sha(entry),fixture_manifest_sha256=sha(Path(args.fixture)/'fixture-manifest.json'),configuration_sha256=expected_config_sha,source_guard=sourceguard,annual_worker_allowed=args.mode=='full'))
    env={**os.environ,**THREAD_ENV,'PYTHONDONTWRITEBYTECODE':'1'};result=None
    with (output/'server.log').open('w') as log:
        process=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(entry),str(port)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            def http_error(response):
                if response.is_error:
                    response.read()
                    try:
                        body=response.json()
                        if isinstance(body.get('detail'),list):body['detail']=[{k:v for k,v in row.items() if k!='input'} for row in body['detail']]
                    except (ValueError,AttributeError):body=response.text[:5000]
                    dump(output/'http-error.json',dict(url=str(response.url),status=response.status_code,body=body))
            with httpx.Client(base_url='http://127.0.0.1:'+str(port),timeout=180,trust_env=False,event_hooks={'response':[http_error]}) as client:
                for _ in range(250):
                    if process.poll() is not None:raise RuntimeError('Isolated server stopped; inspect server.log')
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    time.sleep(.1)
                else:raise TimeoutError('Isolated HTTP server startup')
                response=client.post('/api/projects',json=dict(name=doc.name,demo=False));response.raise_for_status();created=response.json();doc.id=created['id'];doc.revision=created['revision'];url='/api/projects/'+doc.id
                response=client.put(url,json=doc.model_dump(mode='json'));response.raise_for_status()
                sourcepath=Path(args.fixture)/'source-specification.txt'
                with sourcepath.open('rb') as f:response=client.post(url+'/assets',files=[('files',(sourcepath.name,f,'text/plain'))],data={'role':'document'})
                response.raise_for_status();saved=response.json();asset=next(e for e in saved['evidence'] if e['filename']==sourcepath.name)
                check('actual_source_bytes_uploaded',asset['sha256']==sha(sourcepath) and max(1,asset.get('pages') or 1)==1)
                rows=template_records(args.fixture,cfg,asset['id']);dump(output/'records.json',rows)
                response=client.post(url+'/penb/inputs',json=dict(revision=saved['revision'],engine='custom',inputs=rows));response.raise_for_status();saved=client.get(url).json()
                stored={r['key']:r for r in saved['penb']['inputs']};check('all_GROUP_FIELDS_records_saved_exact',all(stored[r['key']]==r for r in rows))
                extra_path=Path(args.fixture)/'source-fact-templates.json'
                body=source_record(saved,asset['id'],m['case_id'],read(extra_path) if extra_path.exists() else []);dump(output/'source-data-request.json',body)
                response=client.post(url+'/source-data',json=body);response.raise_for_status();source=response.json();dump(output/'source-data-review.json',source)
                saved=client.get(url).json();dump(output/'saved-project.json',saved)
                check('source_pages_and_targets_ready',source['ready'],issues=source.get('issues'))
                response=client.get(url+'/penb/workflow');response.raise_for_status();workflow=response.json();dump(output/'workflow.json',workflow)
                check('source_evidence_workflow_ready',workflow['calculation']['ready_for_working_preview'],missing=workflow['building_inputs'].get('missing_parameters'),conflicts=workflow['building_inputs'].get('conflicts'))
                check('configuration_reconstructed_from_GROUP_FIELDS',workflow['calculation']['configuration']==cfg.model_dump(mode='json'))
                previewbody=dict(revision=saved['revision']);response=client.post(url+'/penb/assessment/preview',json=previewbody);response.raise_for_status();preview=response.json();dump(output/'preview-request.json',previewbody);dump(output/'preview.json',preview)
                check('preview_has_no_internal_configuration_override','configuration' not in previewbody and preview['configuration_origin']=='current_building_evidence')
                check('preview_configuration_exact',preview['configuration']==cfg.model_dump(mode='json'))
                check('preview_configuration_SHA_exact',preview['configuration_sha256']==expected_config_sha)
                check('closed_source_geometry',preview['geometry']['schema_valid'] and preview['geometry']['enclosure']['closed'])
                capacity=preview['reference_capacity_acceptance_by_purpose'];check('both_CR165_useful_area_source_witnesses',set(capacity)=={'classification','requirement'} and all(r['useful_internal_area_source_verified'] and r['reference_internal_aggregate_component_verified'] for r in capacity.values()))
                check('preview_did_not_start_annual',not (output/'worker-annual-calls.json').exists())
                check('source_project_not_mutated_by_preview',client.get(url).json()==saved)
                if args.mode=='full':
                    check('source_freeze_before_worker',source_map()==sourceguard['backend_sources_sha256'])
                    runbody=dict(revision=saved['revision'],preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft');dump(output/'run-request.json',runbody)
                    response=client.post(url+'/penb/assessment/run',json=runbody);response.raise_for_status();job=response.json();start=time.monotonic();last=None
                    while time.monotonic()-start<args.timeout:
                        response=client.get('/api/jobs/'+job['id']);response.raise_for_status();job=response.json()
                        status=(job.get('status'),job.get('progress'))
                        if status!=last:print(json.dumps(dict(stage='HTTP-worker',status=status),ensure_ascii=False),flush=True);last=status
                        if job['status'] in ['complete','failed','interrupted','cancelled']:break
                        time.sleep(.25)
                    dump(output/'job.json',job);check('annual_HTTP_worker_complete',job['status']=='complete',error=job.get('error'))
                    result=job['result'];protocol=result['protocol'];sections={r['id']:r for r in protocol['sections']};readiness=result.get('case_readiness') or {}
                    check('all_A_to_J_data_complete',set(sections)==set('ABCDEFGHIJK') and all(sections[k]['data_available'] for k in 'ABCDEFGHIJ'))
                    if args.document_expectation=='complete_unsigned':
                        check('case_scoped_chain_ready',readiness.get('can_generate_complete_unsigned_penb') is True,blockers=readiness.get('blockers'))
                        check('complete_unsigned_document_status',readiness.get('status')=='complete_unsigned_penb_ready_for_specialist' and result.get('document_status')==readiness['status'])
                        check('protocol_case_readiness_ready',protocol.get('can_generate_complete_unsigned_penb') is True and (protocol.get('case_readiness') or {}).get('can_generate_complete_unsigned_penb') is True)
                    else:
                        check('working_chain_preserves_actual_blockers',readiness.get('can_generate_complete_unsigned_penb') is False and bool(readiness.get('blockers')))
                        check('working_document_is_not_promoted',readiness.get('status')!='complete_unsigned_penb_ready_for_specialist' and result.get('document_status')==readiness.get('status'))
                        check('working_protocol_preserves_readiness',protocol.get('can_generate_complete_unsigned_penb') is False and (protocol.get('case_readiness') or {}).get('can_generate_complete_unsigned_penb') is False)
                    check('result_readiness_and_source_configuration_SHA_exact',result.get('configuration')==cfg.model_dump(mode='json') and result.get('configuration_sha256')==readiness.get('configuration_sha256')==expected_config_sha)
                    witness=result.get('energy_reference_area_binding') or {}
                    check('result_has_current_source_bound_EVP',result.get('geometry',{}).get('energy_reference_area_verified') is True and witness.get('energy_reference_area_source_verified') is True and witness.get('configuration_sha256')==expected_config_sha)
                    check('specialist_K_and_ENEX_issuance_blank',all(v=='' for v in protocol['signature_block'].values()))
                    check('no_legal_or_universal_acceptance',result['can_issue'] is False and result['full_czech_penb_validated'] is False)
                    check('result_is_from_evidence_intake',result['configuration_origin']=='current_building_evidence')
                    files={}
                    for name,path in result['files'].items():
                        if Path(name).name!=name or '\\' in name:raise ValueError('Unsafe downloaded output name.')
                        response=client.get(path);response.raise_for_status();(output/name).write_bytes(response.content);files[name]=sha(output/name)
                    check('PDF_replay_downloaded',(output/'report.pdf').read_bytes().startswith(b'%PDF') and zipfile.is_zipfile(output/'replay.zip'))
                    dump(output/'downloaded-files.json',files)
                    archiveaudit=inspect_downloaded_archive(output,result,cfg,saved);dump(output/'archive-binding-check.json',archiveaudit)
                    check('downloaded_archive_config_EVP_physical_inputs_and_PDF_bound',archiveaudit['all_member_hashes_verified'] and archiveaudit['no_solver_called_by_archive_inspection'])
                    calls=read(output/'worker-annual-calls.json');check('all_observed_worker_calls_completed',bool(calls) and len(calls)<=args.annual_budget and all(r['completed'] for r in calls))
                    check('source_project_not_mutated_by_worker',client.get(url).json()==saved)
        finally:
            process.terminate()
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait()
    check('source_guard_unchanged',source_map()==sourceguard['backend_sources_sha256'])
    if args.mode=='full':
        import fitz
        pdf=fitz.open(output/'report.pdf');texts=[];rendered=[];renders=output/'rendered';renders.mkdir()
        for i,page in enumerate(pdf):
            texts.append(page.get_text());p=renders/f'page-{i+1:02}.png';page.get_pixmap(matrix=fitz.Matrix(1.2,1.2)).save(p);rendered.append(dict(page=i+1,path=str(p.relative_to(output)),sha256=sha(p)))
        pdf.close();text='\n'.join(texts);(output/'report-text.txt').write_text(text)
        check('PDF_is_nonempty_rendered_and_synthetic',len(rendered)>2 and 'SYNTET' in text.upper())
        check('PDF_reports_core_sections',all(label in text for label in ['Celková dodaná energie','Neobnovitelná primární energie','Technické systémy','Energetický specialista']))
        check('rendered_PDF_page_count_matches_server_receipt',len(rendered)==result['document_export_verification']['pages'])
        dump(output/'PDF-render-check.json',dict(pages=len(rendered),rendered=rendered,visual_review_performed=False,field_data_checks_from_protocol=True))
        replay=subprocess.run([str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/replay_penb_assessment.py'),str(output/'replay.zip')],cwd=ROOT,env=env,text=True,capture_output=True,timeout=args.timeout)
        (output/'replay.stdout.json').write_text(replay.stdout);(output/'replay.stderr.txt').write_text(replay.stderr)
        check('actual_frozen_replay_recomputed',replay.returncode==0,error=replay.stderr[-2000:]);reproduced=json.loads(replay.stdout)
        check('replay_has_every_case_and8760',reproduced['status']=='reproduced' and reproduced['cases']==len(result['cases']) and reproduced['hours_per_case']==8760)
        check('source_guard_after_replay',source_map()==sourceguard['backend_sources_sha256'])
    summary=dict(schema='source-HTTP-unsigned-document-E2E/v1',mode=args.mode,checks=len(checks),passed=sum(r['passed'] for r in checks),source_intake_HTTP=True,production_database_used=False,installed_plugin_call_performed=False,
        runner_sha256=sha(Path(__file__)),fixture_manifest_sha256=sha(Path(args.fixture)/'fixture-manifest.json'),
        finished_at=now(),configuration_sha256=expected_config_sha,annual_worker_started=args.mode=='full',PDF_and_replay_executed=args.mode=='full',PDF_visual_review=False,can_issue=False,
        document_expectation=args.document_expectation)
    dump(output/'completion.json',summary);print(json.dumps(summary,indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--fixture',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--mode',choices=['preview','full'],default='preview');p.add_argument('--source-manifest',type=Path);p.add_argument('--annual-budget',type=int,default=6);p.add_argument('--timeout',type=int,default=900)
    p.add_argument('--document-expectation',choices=['complete_unsigned','working'],default='complete_unsigned',help='Explicit expected outcome only: working requires retained method blockers and forbids promotion.')
    a=p.parse_args()
    existed=Path(a.output).exists()
    if existed:raise FileExistsError('Refusing to modify existing E2E output: '+str(a.output))
    try:execute(a)
    except Exception:
        output=Path(a.output)
        if output.exists():dump(output/'failure.json',dict(traceback=traceback.format_exc(),mode=a.mode,can_issue=False))
        raise
if __name__=='__main__':main()
