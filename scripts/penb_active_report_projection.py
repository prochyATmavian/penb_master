"""Bounded saved projections and CSV audit. No backend or large result load."""
from copy import deepcopy
import csv,gzip,hashlib,io,json,math,re,zipfile
from pathlib import Path

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb')as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def load(path,limit=8*1024*1024):
    path=Path(path)
    if path.stat().st_size>limit:raise ValueError('Projection exceeds bounded JSON size.')
    value=json.loads(path.read_text())
    if not isinstance(value,dict):raise ValueError('Projection requires an object.')
    return value
def close(a,b):
    return type(a)in(int,float)and type(b)in(int,float)and math.isfinite(a)and math.isfinite(b)and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-8)
def require(value,reason):
    if not value:raise ValueError(reason)
def csv_rows(path):
    with gzip.open(path,'rb')as stream:raw=stream.read(32*1024*1024+1)
    require(len(raw)<=32*1024*1024,'CSV exceeds the explicit decompressed bound.')
    return list(csv.DictReader(io.StringIO(raw.decode())))
def projected(value):
    if isinstance(value,dict):return {k:projected(v)for k,v in value.items()}
    if isinstance(value,list):
        if len(value)>64:return dict(omitted_list=True,count=len(value),canonical_sha256=hashlib.sha256(canonical(value)).hexdigest())
        return [projected(v)for v in value]
    if isinstance(value,str)and len(value)>20000:return dict(omitted_string=True,length=len(value),sha256=hashlib.sha256(value.encode()).hexdigest())
    return value

def bundle(directory,*,root,expected,cohort):
    directory=Path(directory);root=Path(root)
    receipt=load(directory/'extraction-receipt.json',2*1024*1024)
    require(receipt['implementation_sha256']==expected,'Projection belongs to another source engine.')
    require(receipt['single_original_result_load']is True and receipt['annual_calls']==0
        and receipt['backend_imports']==0 and receipt['method_or_PENB_acceptance_performed']is False,
        'Unexpected extraction boundary; this is not an approval.')
    outputs=receipt['outputs']
    for name in ('document-projection.json','H-numeric-projection.json','baseline-physical-H.csv.gz','candidate-physical-H.csv.gz'):
        file=directory/name;record=outputs[name]
        require(file.stat().st_size==record['bytes']and sha(file)==record['sha256'],'Projection output bytes changed: '+name)
    source=Path(receipt['source_result']['path'])
    require(source.resolve().is_relative_to(root.resolve()),'Foreign result location.')
    require(source.parent.name==receipt['job_id']and source.parent.parent.name==receipt['project_id'],'Projection job identity differs.')
    manifest_path=Path(receipt['source_manifest']['path'])
    if not manifest_path.is_absolute():manifest_path=root/manifest_path
    require(sha(manifest_path)==receipt['source_manifest']['sha256'],'Original source manifest changed.')
    manifest=load(manifest_path)
    require(manifest['implementation_sha256']==expected and manifest['files']['result.json']==receipt['source_result']['sha256'],
        'Original result hash is not bound by the calculation manifest.')
    # No source.read_bytes/json.load here: only the existing file size is read.
    require(source.stat().st_size==receipt['source_result']['bytes'],'Original result byte count differs.')
    public=root/'artifacts/penb-active-systems-2026-10-28/intake-e2e'/f'{cohort}-live-joint001'
    http=load(public/'receipt.json',2*1024*1024)if(public/'receipt.json').is_file()else{}
    if http:require(http['project_id']==receipt['project_id'],'Projection is from another cohort project.')
    if http.get('job_id')is not None:require(http['job_id']==receipt['job_id'],'Projection is from another cohort job.')
    public_manifest=load(public/'published/manifest.json')
    require(public_manifest==manifest,'Private and published source manifests differ.')
    document=load(directory/'document-projection.json');numeric=load(directory/'H-numeric-projection.json')
    require(document['schema']=='rebuild.penb.actual-result-document-projection/v1','Unknown document projection format.')
    require(document['source']==receipt['source_result'],'Document projection source differs.')
    require(document['data']['implementation_sha256']==expected,'Document engine differs.')
    require(document['data']['project_id']==receipt['project_id'],'Document projection project differs.')
    require(numeric['lineage']['implementation_sha256']==expected and numeric['lineage']['source_result']==receipt['source_result'],
        'H numeric projection source differs.')
    return dict(directory=directory,root=root,receipt=receipt,manifest=manifest,http=http,data=document['data'],H=numeric,
        projection_integrity_verified=True,large_result_or_checkpoint_reads=0)

def H_audit(packet,source_contract):
    h=packet['H'];d=packet['data'];ident='SC1D0-SYNTHETIC-cogeneration';key='alternative_chp_'+ident
    original=source_contract['pipeline_systems_by_group']['heating'];p=original['alternative_chp'][ident]
    require(h['source006_sha256']==p['source_basis']['sha256'],'H proposal is not sourced to006.')
    require(h['assessment_id']==ident and h['baseline_case_key']=='recommended_package'and h['candidate_case_key']==key,
        'H pair keys changed.')
    require(h['source_configuration_H']==next(r for r in d['configuration']['alternative_assessments']if r['id']==ident),
        'H original source configuration differs.')
    require(all(h['source_configuration_H'][k]is None for k in ('economics','before_nonrenewable_primary_kwh','after_nonrenewable_primary_kwh','energy_calculation_basis')),
        'Original H targets were overwritten.')
    require(h['source_configuration_H']['technical_basis']==p['technical_basis'],'H technical evidence differs.')
    used=deepcopy(d['chp_alternative_cases'][ident]['proposal']);wanted=projected(p)
    for obj in (used,wanted):
        obj['after_chp'].pop('physical_input_sha256',None);obj['after_chp'].pop('services_sha256',None)
    require(used==wanted,'H proposal differs outside server-derived binding hashes.')
    rows_by_role={};books={};primary={}
    row=h['derived_assessment'];derived=row['economic_derivation'];tariffs=p['economics']
    for role,source_profile in [('baseline',original['chp']['actual']['profile']),('candidate',p['after_chp']['profile'])]:
        require(h['used_product_profiles'][role]==source_profile,'H product data changed: '+role)
        annual=original['chp']['actual']if role=='baseline'else p['after_chp']
        for k,v in h['used_annual_control_operands'][role].items():
            if k=='availability':require(v['count']==8760 and v['canonical_sha256']==hashlib.sha256(canonical(annual[k])).hexdigest(),'H availability source differs.')
            else:require(v==annual[k],'H control source differs: '+k)
        path=packet['directory']/h['hourly_files'][role]['path']
        require(sha(path)==h['hourly_files'][role]['sha256'],'H CSV changed.')
        rows=csv_rows(path)
        require(len(rows)==8760 and[int(r['hour_of_year'])for r in rows]==list(range(1,8761)),'H hourly clock differs.')
        values={k:[float(r[k])for r in rows]for k in rows[0]if k!='hour_of_year'}
        require(all(math.isfinite(v)and v>=-1e-12 for vs in values.values()for v in vs),'Nonfinite/negative physical H value.')
        for fuel,gas,q,e,loss,export,c,pv in zip(values['CHP_fuel_lhv_kwh'],values['full_gas_lhv_import_kwh'],
                values['CHP_useful_heat_output_kwh'],values['CHP_usable_NET_electricity_kwh'],values['CHP_source_generation_loss_kwh'],
                values['total_physical_grid_export_kwh'],values['CHP_physical_grid_export_kwh'],values['PV_export_kwh']):
            require(close(gas,fuel),'A no-backup source did not preserve full production gas.')
            require(close(fuel,q+e+loss)and close(export,c+pv),'H physical energy/export balance differs.')
        book=dict(gas_lhv_import_kwh=math.fsum(values['full_gas_lhv_import_kwh']),grid_import_kwh=math.fsum(values['grid_all_kwh']),
            CHP_grid_export_kwh=math.fsum(values['CHP_physical_grid_export_kwh']),PV_grid_export_kwh=math.fsum(values['PV_export_kwh']),
            total_grid_export_kwh=math.fsum(values['total_physical_grid_export_kwh']))
        source_key='recommended_package'if role=='baseline'else key
        source_csv=h['hourly_files'][role]['source_csv'];source_path=Path(source_csv['path'])
        if not source_path.is_absolute():source_path=packet['root']/source_path
        require(source_path.resolve().is_relative_to(packet['root'].resolve()),'Foreign original H CSV location.')
        require(source_path.is_file()and sha(source_path)==source_csv['sha256'],'Original H source CSV differs.')
        require(packet['manifest']['files'][source_key+'-systems.csv.gz']==source_csv['sha256'],'H source CSV is outside manifest.')
        source_rows=csv_rows(source_path)
        require(len(source_rows)==8760,'Original H source CSV clock differs.')
        for left,right in [('grid_all_kwh','grid_all_kwh'),('CHP_physical_grid_export_kwh','CHP_physical_grid_export_kwh'),
                           ('PV_export_kwh','export_kwh'),('total_physical_grid_export_kwh','total_physical_grid_export_kwh'),
                           ('nonrenewable_primary_kwh','nonrenewable_primary_kwh')]:
            require(all(close(a,float(b[right]))for a,b in zip(values[left],source_rows)),'Projected H electricity/PE differs from original CSV.')
        before_after='before'if role=='baseline'else'after'
        require(all(close(v,derived[before_after+'_book'][k])for k,v in book.items()),'H cash book differs from physical vectors.')
        primary[role]=math.fsum(values['nonrenewable_primary_kwh'])
        require(close(primary[role],d['cases'][source_key]['systems']['annual_nonrenewable_primary_kwh']),'H PE differs from original case.')
        books[role]=book;rows_by_role[role]=values
    def cost(v):return math.fsum([v['gas_lhv_import_kwh']*tariffs['gas_lhv_czk_kwh'],v['grid_import_kwh']*tariffs['electric_import_czk_kwh'],
        -v['total_grid_export_kwh']*tariffs['export_czk_kwh']])
    saving=math.fsum([cost(books['baseline']),-cost(books['candidate']),-tariffs['annual_fixed_cost_delta_czk']])
    payback=tariffs['investment_czk']/saving if saving>0 else None
    require(close(saving,derived['annual_saving_czk'])and close(saving,row['inputs']['economics']['annual_saving_czk']),'H saving does not derive from physical prices.')
    require((payback is None and row['simple_payback_years']is None)or close(payback,row['simple_payback_years']),'H payback differs.')
    require(close(primary['baseline'],row['inputs']['before_nonrenewable_primary_kwh'])and close(primary['candidate'],row['inputs']['after_nonrenewable_primary_kwh']),'H ecological inputs differ.')
    ecological=primary['candidate']<=primary['baseline'];economic=saving>0 and payback<tariffs['lifetime_years']
    require(row['ecological']is ecological and row['economic']is economic and row['all_feasible']is(economic and ecological),'H feasibility differs from derived values.')
    require(h['included_alternative_ids']==d['pipeline_request']['measures_package']['included_alternative_ids']==[],'Unexpected included alternative.')
    require(not(economic and ecological),'An all-feasible omitted alternative must block completion.')
    return dict(status='pass',before_book=books['baseline'],after_book=books['candidate'],annual_saving_czk=saving,
        before_primary_kwh=primary['baseline'],after_primary_kwh=primary['candidate'],
        investment_czk=tariffs['investment_czk'],lifetime_years=tariffs['lifetime_years'],
        payback_years=payback,economic=economic,ecological=ecological,raw_hours_checked_per_role=8760,
        source_NULL_targets_preserved=True,physical_cost_not_Edel=True,bare_flags_not_sufficient=True,
        full_pipeline_replay_and_QA_required=True,large_result_or_checkpoint_reads=0,solver_calls=0,can_issue=False)


def semantic_audit(packet,archive_path,*,M2_source_sha256,expected_cases):
    """Projection joins plus real native CSV; no large result.json read."""
    d=packet['data'];cases=d['cases'];views=d['heating_need_views']
    require(sorted(cases)==sorted(expected_cases),'Unexpected seven-case result inventory.')
    bindings=d['verification_scope']['active_systems_method_extension']['fresh_bindings']
    E=d['pipeline_readiness']['method_review']['section_E_reporting_review']
    require(E['reporting_convention_verified']is True and not E['reasons'],'Current E reporting review is not complete.')
    checked={}
    with zipfile.ZipFile(archive_path)as archive:
        for key,case in cases.items():
            raw=gzip.decompress(archive.read(key+'-physical-input.json.gz'))
            thermal=case['thermal'];require(hashlib.sha256(raw).hexdigest()==thermal['input_sha256'],'Native physical input differs: '+key)
            require(thermal['hours_calculated']==8760 and thermal['warmup_hours']==744,'Incomplete native year: '+key)
            rows=list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(key+'-zones.csv.gz')).decode())))
            zones={}
            for row in rows:
                power=float(row['power_w']);require(math.isfinite(power),'Nonfinite native CSV power.')
                zones.setdefault(row['zone_id'],[]).append(max(0.,power)/1000.)
            require(bool(zones)and all(len(v)==8760 for v in zones.values()),'Native CSV does not contain each whole zone year.')
            need=math.fsum(math.fsum(values)for values in zones.values())
            require(close(need,thermal['annual_heating_need_kwh']),'Native power/annual heating need differs: '+key)
            checked[key]=dict(hours=8760,native_input_sha256=thermal['input_sha256'],annual_heating_need_kwh=need)
            if key in views:
                view=views[key];native=view['native_result']
                require(view['method']=='CSN-ISO52016-source-bound-system-specific-M2-H-view-v1'
                    and view['source_review_sha256']==M2_source_sha256 and view['audit']['M5_coil_energy_added']is False,
                    'Unknown selected M2 interpretation: '+key)
                require(native['physical_input_sha256']==thermal['input_sha256']and native['hours']==8760
                    and native['warmup_hours']==744 and close(native['annual_heating_need_kwh'],need),'M2 view differs from actual native book.')
                require(set(native['zones'])==set(zones),'M2 zone inventory differs.')
                for z,info in native['zones'].items():
                    require(info['native_hours']==8760 and type(info['reference_area_m2'])in(int,float)
                        and info['reference_area_m2']>0 and close(math.fsum(zones[z]),info['annual_heating_need_kwh']),'M2 EVP/zone balance differs.')
        for key,role in [('actual','actual'),('reference','classification'),('reference_requirement','requirement')]:
            b=bindings[role];require(views[key]['role']==role and b['verified']is True
                and b['source_book_recomputed']is True and not b['reasons'],'Current M5/source review is missing: '+role)
    gains=d['interior_gain_attribution'];w=gains['active_counterfactual_witness'];t=w['thermal'];hours=t['hourly']
    require(gains['active_supply_repredicted_for_counterfactual']is True and w['method']=='source-bound-repredicted-no-interior-gain-AHU-v1'
        and t['input_sha256']==gains['counterfactual_input_sha256'] and t['implementation_sha256']==cases['actual']['thermal']['implementation_sha256']
        and t['hours_calculated']==8760 and hours['omitted_list']is True and hours['count']==8760
        and re.fullmatch('[a-f0-9]{64}',hours['canonical_sha256'])and w.get('applied_ahu_result')and w.get('services_sha256'),
        'No-gain E counterfactual is missing its current source/native witness.')
    return dict(status='pass',native_CSV_cases=checked,case_hours_checked=8760*len(checked),
        source_projection_integrity_verified=True,fresh_replay_still_required=True,
        counterfactual_hourly_data_checked_by_projection_hash_and_fresh_replay=True,
        large_result_or_checkpoint_reads=0,solver_calls=0,can_issue=False)


def e2e_from_projection(packet,*,common,expected,cohort,expected_cases,M2_source_sha256):
    """Every original chain gate remains required; projection is not PASS."""
    prefix='intake-e2e/'+cohort+'-live-joint001';out=common.OUT/prefix;published=out/'published'
    contract=common.load(out/'frozen/contract.json')or{};preview=common.load(out/'preview.json')or{}
    http=common.load(out/'receipt.json')or{};replay=common.load(out/'fresh-replay.json')or{}
    readiness=common.load(published/'pipeline-readiness.json')or{};manifest=common.load(published/'manifest.json')or{}
    pdf=published/'penb.pdf';archive=published/'replay.zip'
    source=(contract.get('expected_implementation_sha256')==expected and preview.get('implementation_sha256')==expected
        and preview.get('ready_to_calculate')is True and not preview.get('blockers'))
    http_ok=(http.get('status')=='passed'and http.get('e2e_complete')is True and http.get('test_mode')is False
        and http.get('live_http_verified')is True and http.get('fresh_replay_performed')is True
        and http.get('contract_checks_passed')is True and http.get('can_issue')is False
        and http.get('contract_sha256')==common.sha(out/'frozen/contract.json'))
    pdf_ok=(common.pdf_header(pdf)and manifest.get('implementation_sha256')==expected
        and manifest.get('files',{}).get('penb.pdf')==common.sha(pdf))
    method=readiness.get('method_review',{})
    document=(pdf_ok and readiness.get('can_generate_complete_unsigned_penb')is True and not readiness.get('blockers')
        and method.get('can_generate_complete_unsigned_penb')is True and method.get('used_method_chain_and_document_complete')is True
        and not method.get('blockers') and readiness.get('document_contract',{}).get('current_template_verified')is True
        and readiness.get('rendered_current_template_verified')is True and readiness.get('current_template_pdf_sha256')==common.sha(pdf))
    archive_ok=(archive.is_file()and common.archive_matches_manifest(archive,manifest)
        and(not http or http.get('replay_archive_sha256')==common.sha(archive)))
    replay_cases=replay.get('cases',[])
    replay_ok=(archive_ok and all(replay.get(k)is True for k in common.REPLAY_FLAGS)
        and replay.get('can_issue')is False and replay.get('archive_sha256')==common.sha(archive)
        and sorted(replay_cases)==sorted(expected_cases)and len(replay_cases)==7
        and replay.get('case_hours_checked')==61320 and type(replay.get('scalar_values_checked'))is int
        and replay['scalar_values_checked']>0)
    # A failed historical HTTP receipt may omit job_id. The verified small
    # extraction already supplies it; never fall back to the huge job wrapper.
    qa=common.qa_review('joint',preview,dict(http,job_id=packet['receipt']['job_id']),cohort=cohort,expected=expected)
    if qa['status']=='pass':
        try:
            raw_QA=common.load(common.OUT/qa['evidence']['path'])or{}
            require(raw_QA['source_result']==packet['receipt']['source_result'],'QA original result differs.')
            require(raw_QA['source_projection']['sha256']==packet['receipt']['outputs']['document-projection.json']['sha256'],
                'QA document projection differs.')
            for name in ('source_content_audit','H_source_audit','visual_review'):
                ref=raw_QA[name];file=Path(ref['path'])
                require(file.resolve().is_relative_to(packet['root'].resolve())and sha(file)==ref['sha256'],'QA source reference changed: '+name)
            require(raw_QA['document_content_status']=='content_complete','QA content review is not complete.')
            qa.update(rendered_content_fidelity_verified=True,source_consistency_verified=True,
                referenced_source_audits_and_visual_log_bound=True)
        except (KeyError,ValueError,OSError)as error:
            qa.update(status='blocked',reason='PDF přejímka nemá aktuální svázané podkladové audity: '+str(error),
                referenced_source_audits_and_visual_log_bound=False)
    try:semantic=semantic_audit(packet,archive,M2_source_sha256=M2_source_sha256,expected_cases=expected_cases)
    except (ValueError,KeyError,TypeError,OSError,zipfile.BadZipFile)as error:semantic=dict(status='blocked',reason=str(error))
    stages={key:dict(status='pass'if value else'blocked',reason=''if value else'Příslušný aktuální uložený doklad nesplnil původní přejímací bránu.')
        for key,value in [('source_preview',source),('live_http',http_ok),('recorded_document_checks',document),('replay_archive',archive_ok),('fresh_replay',replay_ok)]}
    stages['PDF_QA']=qa;stages['current_method_result_binding']=dict(
        status='pass'if semantic['status']=='pass'and replay_ok else'pending'if semantic['status']=='pass'else'blocked',
        reason=''if semantic['status']=='pass'and replay_ok else'Projekce a všech7 native CSV souhlasí; čeká se na dokončený čerstvý sedmipřípadový replay.'if semantic['status']=='pass'
            else'Neuzavřená současná projekční/CSV vazba: '+semantic.get('reason',''))
    if not http:stages['live_http']=dict(status='pending',reason='HTTP harness stále čeká na vlastní dokončení a přejímku.')
    if not replay:stages['fresh_replay']=dict(status='pending',reason='Čerstvý sedmipřípadový replay dosud nemá dokončený doklad.')
    passed=source and http_ok and document and archive_ok and replay_ok and qa['status']=='pass'and semantic['status']=='pass'
    return dict(status='pass'if passed else'failed'if http.get('status')=='failed'else'pending'if not http or not replay else'blocked',cohort=cohort,
        implementation_sha256=expected,replay_cases=replay_cases,case_hours_checked=replay.get('case_hours_checked'),
        scalar_values_checked=replay.get('scalar_values_checked'),active_fixed_points_verified=replay.get('active_fixed_points_verified'),
        replay_files_verified=replay.get('files_verified'),stages=stages,semantic_audit=semantic,
        operational_HTTP_replay_PDF_chain_verified=bool(passed),statutory_document_completion_accepted=bool(passed),
        published_files=[common.evidence(prefix+'/published/'+name)for name in
            ('penb.pdf','calculation-annex.pdf','replay.zip','manifest.json','pipeline-readiness.json')],
        large_result_or_checkpoint_reads=0,whole_vendor_parity_claimed=False,can_issue=False)
