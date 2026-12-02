"""Same frozen80m2 vendor control through real geometry, HTTP and working PDF.

No native result is read until both calculations finish. Constant zero-use
profiles are explicitly diagnostic and cannot become statutory use profiles.
The live project database is never opened or changed by the test server.
"""
import argparse,calendar,gzip,hashlib,json,os,socket,subprocess,sys,time,zipfile
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]


def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


def configuration(mass_class):
    from backend.penb_assessment_models import Assessment
    from test_penb_document_data import metadata
    source=ROOT/'artifacts/penb-vendor-full-chain-2026-10-22/own/configuration.json'
    raw=json.loads(source.read_text())
    # The prior direct-kernel fixture explicitly used Htb=0, while its
    # incomplete adapter configuration inherited deltaU=.05. Source contract
    # wins: align this INPUT before calculation, never subtract output energy.
    raw['thermal_bridge_delta_u']=0.
    basis=dict(title='Common vendor80m2 declared input contract',edition='2026-10-22',
        sha256=hashlib.sha256(source.read_bytes()).hexdigest(),locator='Frozen source configuration; no vendor result operands')
    raw['controlled_bridge_input_basis']=basis
    use=raw['zones']['Z1'];use['profile_id']='DECLARED:vendor80-constant20'
    use['declared_profile']=dict(id=use['profile_id'],label='SYNTHETIC constant20C zero gains/flow, not statutory use',
        purpose='controlled_validation',source_basis=basis,hours=[dict(month=m,day=d,hour_ending=h,heating_c=20)
        for m in range(1,13) for d in range(1,calendar.monthrange(2001,m)[1]+1) for h in range(1,25)])
    raw['address']='SYNTHETICKÁ KONTROLNÍ BUDOVA80m2'
    raw['document_data']=metadata(['Z1'])
    raw['document_data'].update(source_basis=basis,zone_reference_areas_m2={'Z1':80},external_conditioned_volume_m3=216,
        building_description='Synthetic identical-input vendor comparison. Constant-use diagnostic profile is not a statutory occupancy declaration.')
    raw['source_notes']=['SYNTHETIC diagnostic profile; source-bound common80m2 input, not a statutory PENB.',
        'Reference opaque mass distribution '+mass_class+' is an explicit controlled variant, not an accepted unique Czech national convention.']
    if mass_class=='I':
        raw['reference_capacity_inputs']={k:dict(method='iso52016_b14',source_basis=basis,mass_class='I',capacity_class='medium')
                                          for k in ['wall','roof','floor']}
    return Assessment.model_validate(raw)


def run(output):
    from backend.models import Document,Room
    output.mkdir(parents=True,exist_ok=False)
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1',
        MPLCONFIGDIR='/private/tmp/rebuild-penb-mpl')
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    api='http://127.0.0.1:'+str(port)
    with (output/'server.log').open('w') as log:
        server=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/serve_penb_e2e.py'),
            '--data',str(output/'data'),'--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        checks=[];results={};paths={}
        def check(name,condition,**data):
            checks.append(dict(id=name,passed=bool(condition),**data));dump(output/'checks.json',checks)
            if not condition:raise AssertionError(name)
        try:
            with httpx.Client(base_url=api,timeout=120,trust_env=False) as client:
                for _ in range(150):
                    if server.poll() is not None:raise RuntimeError('Isolated server stopped; see log')
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    time.sleep(.1)
                else:raise RuntimeError('Isolated server did not start')
                created=client.post('/api/projects',json=dict(name='Synthetic identical80m2 control',demo=False)).json()
                pid=created['id']
                doc=Document(id=pid,revision=created['revision'],name='SYNTHETIC80m2,216m3',rooms=[Room(id='Z1',name='Control zone',
                    polygon=[(0,0),(10,0),(10,8),(0,8)],height=2.7,floor_boundary='outdoors',origin='manual',
                    notes=['Explicit suspended floor to outside air, same boundary as both native controls.'])])
                response=client.put('/api/projects/'+pid,json=doc.model_dump(mode='json'))
                check('geometry_saved_by_http',response.status_code==200,error=response.text[:150] if response.status_code!=200 else None)
                doc=Document.model_validate(response.json());dump(output/'project.json',doc.model_dump(mode='json'))
                for mass in ['D','I']:
                    cfg=configuration(mass);folder=output/('reference-'+mass);folder.mkdir()
                    dump(folder/'input-configuration.json',cfg.model_dump(mode='json'))
                    body=dict(revision=doc.revision,configuration=cfg.model_dump(mode='json'))
                    response=client.post(f'/api/projects/{pid}/penb/assessment/preview',json=body)
                    check(mass+'.preview',response.status_code==200,error=response.text[:300] if response.status_code!=200 else None)
                    preview=response.json();dump(folder/'preview.json',preview)
                    check(mass+'.closed_geometry',preview['geometry']['schema_valid'])
                    body.update(preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft')
                    response=client.post(f'/api/projects/{pid}/penb/assessment/run',json=body)
                    check(mass+'.background_started',response.status_code==200)
                    jid=response.json()['id'];start=time.monotonic()
                    while time.monotonic()-start<1200:
                        job=client.get('/api/jobs/'+jid).json()
                        if job['status'] in ['complete','failed','interrupted','cancelled']:break
                        time.sleep(.5)
                    dump(folder/'job.json',job)
                    check(mass+'.job_completed',job['status']=='complete',error=job.get('error'))
                    r=job['result'];results[mass]=r
                    for name,url in r['files'].items():
                        response=client.get(url);check(mass+'.download.'+name,response.status_code==200)
                        (folder/name).write_bytes(response.content)
                    check(mass+'.diagnostic_not_statutory',not r['can_issue'] and not r['full_czech_penb_validated']
                        and any(x['id']=='declared_profile.Z1' for x in r['verification']))
                    check(mass+'.protocol_A_to_K',{s['id'] for s in r['protocol']['sections']}==set('ABCDEFGHIJK'))
                    check(mass+'.signature_blank',all(v=='' for v in r['protocol']['signature_block'].values()))
                    with zipfile.ZipFile(folder/'replay.zip') as archive:
                        physical=json.loads(gzip.decompress(archive.read('actual-input.json.gz')))
                    z=physical['zones'][0]
                    check(mass+'.same_geometry_and_capacity',z['floor_area_m2']==80 and len(physical['zones'])==1
                        and abs(sum(s['area_m2'] for s in z['surfaces'])-257.2)<1e-9
                        and z['thermal_bridges_w_k']==0
                        and all(s['boundary']=='outdoors' and s['capacity_j_m2k']==110000 for s in z['surfaces']))
                    check(mass+'.same_hourly_inputs',len(z['hours'])==9504 and all(h['heating_setpoint_c']==20 and h['airflow_m3_h']==0
                        and h['internal_gains_w']==0 and not h['cooling_enabled'] for h in z['hours']))
                    paths[mass]=str(folder.relative_to(ROOT))
                check('project_not_mutated_by_runs',client.get('/api/projects/'+pid).json()==doc.model_dump(mode='json'))
            # Reference values are opened only after independent HTTP calculations.
            sealed=ROOT/'artifacts/penb-vendor-full-chain-2026-10-22'
            summaries={'D':json.loads((sealed/'own/summary.json').read_text()),
                       'I':json.loads((sealed/'own/reference-I/summary.json').read_text())}
            comparison=[]
            for mass,r in results.items():
                for key in ['actual','reference']:
                    actual=r['cases'][key]
                    expected=summaries['D']['actual'] if key=='actual' else summaries['D']['reference'] if mass=='D' else summaries['I']
                    for metric,value in [('heating_need_kwh',actual['thermal']['annual_heating_need_kwh']),
                        ('delivered_kwh',actual['systems']['annual_delivered_kwh']),
                        ('gas_kwh',actual['systems']['carriers']['gas'])]:
                        delta=value-expected[metric]
                        comparison.append(dict(reference_distribution=mass,case=key,metric=metric,http_document_path=value,
                            preserved_direct_kernel_path=expected[metric],difference=delta))
                        check(mass+'.same_input_path.'+key+'.'+metric,abs(delta)<1e-6,delta=delta,
                              criterion='Implementation replay criterion, not a normative tolerance')
            dump(output/'summary.json',dict(checks=len(checks),passed=sum(c['passed'] for c in checks),
                identical_input_comparisons=comparison,paths=paths,native_results_recalculated=False,
                native_evidence='Preserved original native full-chain exports from2026-10-22; earlier direct-kernel comparison remains linked separately.',
                common_geometry_from_project_adapter=True,ordinary_http_path=True,profile_normative=False,
                complete_penb_accepted=False,can_issue=False))
            print(json.dumps(dict(checks=len(checks),passed=sum(c['passed'] for c in checks),output=str(output))))
        finally:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    run(p.parse_args().output.resolve())
