"""Saved-evidence V6 scaffold. Run only after the owner freezes its real engine.

No backend imports, solver, API, DB, or vendor UI. V5 genuine passes remain
historical2dad; only the new seven-case joint project can be current V6.
"""
from __future__ import annotations
import argparse,csv,gzip,io,json,math,re,sys,zipfile
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
from html import escape
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import report_penb_active_systems as common

BASE=common.OUT
H_ID='SC1D0-SYNTHETIC-cogeneration'
H_CASE='alternative_chp_'+H_ID
EXPECTED_CASES=('actual','reference','reference_requirement','recommended_package',
    'recommended_package_reference','recommended_package_reference_requirement',H_CASE)
SOURCE006_SHA='7b366e404be4ba3726cf03786a9b69045cf150352847fa81f1e299f6c7910c0b'
CONTRACT006_SHA='e20b23384776a12943a5b3a6a9833fa9b06f34cde42e523689b948344a31f4d0'
HISTORICAL_V5_SHA='deb73cd7895a70c6f5fb9e9ae81b03a3e7d7a8f4ed15cb134bbb2ad88ab20498'

def close(a,b):
    return common.finite(a) and common.finite(b) and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-7)

def original_proposal(value):
    value=deepcopy(value)
    for key in ('physical_input_sha256','services_sha256'):value['after_chp'].pop(key,None)
    return value

def source006():
    folder=BASE/'intake-e2e/joint-prepared006'
    raw=folder/'joint-chp-upgrade-source006.json';contract=folder/'intake-contract-draft002.json'
    checks=dict(raw_source_bytes=raw.is_file() and common.sha(raw)==SOURCE006_SHA,
        draft_contract_bytes=contract.is_file() and common.sha(contract)==CONTRACT006_SHA)
    data=common.load(contract) or {}
    return dict(status='pass' if all(checks.values()) else 'blocked',checks=checks,
        evidence=[common.evidence(str(p.relative_to(BASE))) for p in (raw,contract) if p.is_file()],
        original_expected_implementation_is_not_fabricated=data.get('expected_implementation_sha256') is None),data

def runtime(expected):
    common.RUNTIMES['v6']=dict(implementation=expected,directory='runtime006',
        freeze='implementation-freeze001.json',engine='engine-receipt001.json',
        closed='closed-eight-verified001.json',archive='frozen-engine001/engine.zip')
    row=common.runtime_review('v6')
    freeze=common.load(BASE/'runtime006/implementation-freeze001.json') or {}
    old=common.load(BASE/'runtime005/implementation-freeze001.json') or {}
    row['checks']['closed_eight_also_match_V5']=all(
        freeze.get('files',{}).get(k)==old.get('files',{}).get(k) and k in freeze.get('files',{})
        for k in common.CLOSED_EIGHT)
    row['checks']['native_codec_runtime_versions_pinned']=(freeze.get('runtime',{}).get('pydantic')=='2.14.1'
        and freeze.get('runtime',{}).get('pydantic_core')=='2.50.1')
    row['status']='pass' if all(row['checks'].values()) else 'blocked'
    return row

def cash_book(case,archive,key):
    systems=case['systems'];account=systems['CHP_national_accounting'];physical=systems['CHP_annual_physical']
    gas=account['physical_carrier_import_series_kwh']['gas'];fuel=physical['series']['fuel_input_lhv_kwh']
    assert len(gas)==len(fuel)==8760 and all(common.finite(v) and v>=0 for v in gas+fuel)
    assert all(g>=f for g,f in zip(gas,fuel)), 'Full production fuel was excluded from physical gas.'
    rows=list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(key+'-systems.csv.gz')).decode())))
    assert len(rows)==8760 and [int(r['hour_of_year'])for r in rows]==list(range(1,8761))
    columns={k:[float(r[k])for r in rows]for k in ('grid_all_kwh','CHP_physical_grid_export_kwh','export_kwh','total_physical_grid_export_kwh')}
    assert all(common.finite(v) and v>=0 for values in columns.values()for v in values)
    assert all(close(t,c+p)for t,c,p in zip(columns['total_physical_grid_export_kwh'],columns['CHP_physical_grid_export_kwh'],columns['export_kwh']))
    assert all(close(a,b)for a,b in zip(columns['CHP_physical_grid_export_kwh'],physical['series']['physical_grid_export_kwh']))
    return dict(gas_lhv_import_kwh=math.fsum(gas),grid_import_kwh=math.fsum(columns['grid_all_kwh']),
        CHP_grid_export_kwh=math.fsum(columns['CHP_physical_grid_export_kwh']),
        PV_grid_export_kwh=math.fsum(columns['export_kwh']),total_grid_export_kwh=math.fsum(columns['total_physical_grid_export_kwh']))

def H_review(expected,source_contract):
    prefix='intake-e2e/v6-live-joint001/published';path=BASE/prefix/'replay.zip'
    manifest=common.load(BASE/prefix/'manifest.json') or {}
    if not path.is_file():return dict(status='pending',reason='Čeká se na skutečný sedmipřípadový archiv a pár A→B.')
    try:
        assert common.archive_matches_manifest(path,manifest) and manifest['implementation_sha256']==expected
        with zipfile.ZipFile(path)as archive:
            assert archive.getinfo('result.json').file_size<=300*1024*1024
            result=json.loads(archive.read('result.json'));cases=result['cases']
            assert sorted(cases)==sorted(EXPECTED_CASES)
            assert result['implementation_sha256']==expected
            proposal=source_contract['pipeline_systems_by_group']['heating']['alternative_chp'][H_ID]
            record=result['chp_alternative_cases'][H_ID]
            assert record['baseline_case_key']=='recommended_package' and record['candidate_case_key']==H_CASE
            assert original_proposal(record['proposal'])==original_proposal(proposal)
            source=next(r for r in result['configuration']['alternative_assessments']if r['id']==H_ID)
            assert source['technically_feasible'] is True and source['technical_basis']==proposal['technical_basis']
            assert all(source.get(k) is None for k in ('economics','before_nonrenewable_primary_kwh','after_nonrenewable_primary_kwh','energy_calculation_basis'))
            review=record['paired_review'];row=review['assessment']
            assert row['source_inputs']==source and row['inputs_origin']=='fresh_source_bound_comparison'
            before=cash_book(cases['recommended_package'],archive,'recommended_package')
            after=cash_book(cases[H_CASE],archive,H_CASE)
            tariffs=proposal['economics'];derived=row['economic_derivation']
            for role,book in [('before',before),('after',after)]:
                assert all(close(value,derived[role+'_book'][key])for key,value in book.items())
            def cost(book):return math.fsum([book['gas_lhv_import_kwh']*tariffs['gas_lhv_czk_kwh'],
                book['grid_import_kwh']*tariffs['electric_import_czk_kwh'],-book['total_grid_export_kwh']*tariffs['export_czk_kwh']])
            saving=math.fsum([cost(before),-cost(after),-tariffs['annual_fixed_cost_delta_czk']])
            assert close(saving,derived['annual_saving_czk']) and close(saving,row['inputs']['economics']['annual_saving_czk'])
            payback=tariffs['investment_czk']/saving if saving>0 else None
            assert (payback is None and row['simple_payback_years'] is None) or close(payback,row['simple_payback_years'])
            before_PE=cases['recommended_package']['systems']['annual_nonrenewable_primary_kwh']
            after_PE=cases[H_CASE]['systems']['annual_nonrenewable_primary_kwh']
            assert close(before_PE,row['inputs']['before_nonrenewable_primary_kwh']) and close(after_PE,row['inputs']['after_nonrenewable_primary_kwh'])
            economic=saving>0 and payback<tariffs['lifetime_years'];ecological=after_PE<=before_PE
            assert row['economic'] is economic and row['ecological'] is ecological and row['all_feasible'] is (economic and ecological)
            package=result['pipeline_request']['measures_package']
            assert package['included_alternative_ids']==[]
            assert package['alternatives_evaluation_basis']['sha256']==SOURCE006_SHA
            # Omission of an all-feasible result is not silently accepted.
            omission_clear=not (economic and ecological)
            return dict(status='pass' if omission_clear else 'blocked',reason='' if omission_clear else
                'B vyšla všestranně proveditelná, ale není zařazena v doporučeném souboru; dokončení musí zůstat blokované.',
                before_physical_cash_book=before,after_physical_cash_book=after,derived_saving_czk=saving,
                derived_payback_years=payback,economic=economic,ecological=ecological,
                all_seven_case_inventory_verified=True,source_NULL_targets_preserved=True,
                original_vs_derived_values_separate=True,bare_approval_flags_not_sufficient=True,
                fresh_replay_and_QA_still_required=True,solver_calls=0)
    except (AssertionError,KeyError,TypeError,ValueError,OSError,AttributeError,ArithmeticError,RecursionError,zipfile.BadZipFile)as error:
        return dict(status='blocked',reason='Neuzavřený zdrojový nebo účetní pár H: '+str(error),solver_calls=0)

def pending_case(expected):
    """Metadata only: never race a worker into a large result/CP read."""
    prefix='intake-e2e/v6-live-joint001'
    job=common.load(BASE/prefix/'job.json',limit=2*1024*1024) or {}
    receipt=common.load(BASE/prefix/'receipt.json',limit=2*1024*1024) or {}
    readiness=common.load(BASE/prefix/'published/pipeline-readiness.json',limit=2*1024*1024) or {}
    issue=common.load(BASE/'runtime006/document-wiring-P1-observation004.json') or {}
    issue_bound=issue.get('implementation_sha256')==expected and issue.get('finding_id')=='V6_H_document_evidence_workflow_missing'
    recorded_wiring_missing=any('evidence_workflow' in str(r.get('reason',''))for r in readiness.get('blockers',[])if isinstance(r,dict))
    job_failed=job.get('status')=='failed';receipt_failed=receipt.get('status')=='failed'
    failed=job_failed or receipt_failed
    reason=str(job.get('error')or receipt.get('error')or 'Čeká se na dokončení workeru, projekci rootu, fresh replay a PDF přejímku.')
    return dict(status='failed' if failed else 'blocked' if issue_bound else 'pending',cohort='v6',
        expected_implementation_sha256=expected,job_status=job.get('status'),
        replay_cases=[],case_hours_checked=None,scalar_values_checked=None,
        stages=dict(annual_job=dict(status='failed' if job_failed else 'pass' if job.get('status')=='complete' else 'pending',
                reason=reason if job_failed else 'Malý metadata-only reader nepřejímá velký job/result JSON; samotný následný HTTP/dokumentový FAIL neznamená selhání fyzikálního výpočtu.'),
            HTTP_acceptance=dict(status='failed'if receipt_failed else 'pending',reason=reason),
            document_source_wiring=dict(status='blocked'if issue_bound or recorded_wiring_missing else 'pending',
                reason=('Uložená readiness potvrzuje chybějící evidence_workflow v předběžném document evaluate; jde o propojení zdrojové evidence, nikoli zjištěný fyzikální nebo normový rozdíl.' if recorded_wiring_missing else
                    'Rootem hlášený P1: předběžné document evaluate postrádá evidence_workflow; jde o propojení zdrojové evidence, nikoli zjištěný fyzikální nebo normový rozdíl.'
                    if issue_bound else 'Čeká se na dokončenou zdrojovou dokumentovou přejímku.')),
            fresh_replay=dict(status='pending',reason='Pending-only režim nečte velký replay ani výsledkový JSON.'),
            PDF_QA=dict(status='pending',reason='Dosud se nepřejímá PDF, H pár ani dokončený PENB.')),
        recorded_method_blockers=readiness.get('blockers',[]),
        document_wiring_missing_observed_in_saved_readiness=recorded_wiring_missing,
        owner_reported_document_finding=issue if issue_bound else None,
        large_result_or_checkpoint_reads=0,statutory_document_completion_accepted=False)


def projected_QA(expected):
    """Bind small actual QA through the owner's recorded result extraction."""
    relative='intake-e2e/v6-document-projections001/extraction-receipt.json'
    extraction=common.load(BASE/relative,limit=2*1024*1024) or {}
    try:
        assert extraction['implementation_sha256']==expected
        source_manifest=Path(extraction['source_manifest']['path'])
        if not source_manifest.is_absolute():source_manifest=common.ROOT/source_manifest
        assert common.sha(source_manifest)==extraction['source_manifest']['sha256']
        manifest=common.load(source_manifest) or {}
        assert manifest['implementation_sha256']==expected
        assert manifest['files']['result.json']==extraction['source_result']['sha256']
        receipt=common.load(BASE/'intake-e2e/v6-live-joint001/receipt.json') or {}
        assert receipt['project_id']==extraction['project_id']
        assert source_manifest.parent.name==extraction['job_id']
        assert source_manifest.parent.parent.name==extraction['project_id']
        qa=common.qa_review('joint',dict(project_id=extraction['project_id']),
            dict(job_id=extraction['job_id']),cohort='v6',expected=expected)
        qa['owner_small_projection_binding_verified']=True
        qa['large_result_or_checkpoint_reads']=0
        return qa
    except (KeyError,ValueError,AssertionError,OSError):
        return dict(status='pending',reason='Dosud nelze svázat skutečnou PDF přejímku s malou extrakcí původního V6 výsledku.',
            owner_small_projection_binding_verified=False,large_result_or_checkpoint_reads=0)


def build(expected,*,pending_only=False):
    source,contract=source006();rt=runtime(expected)
    m2=deepcopy(common.open_method_gates()[0]);m2['applies_to_implementation']=expected
    case=pending_case(expected)if pending_only else common.e2e_review('joint',[m2],cohort='v6')
    if pending_only:case['stages']['PDF_QA']=projected_QA(expected)
    inventory=case.get('replay_cases') or []
    exact=(len(inventory)==7 and sorted(inventory)==sorted(EXPECTED_CASES)
        and case.get('case_hours_checked')==7*8760)
    H=(dict(status='pending',reason='Pending-only režim čeká na rootem povolenou aktuální projekci skutečného H páru.',
        large_result_or_checkpoint_reads=0)if pending_only else H_review(expected,contract))
    complete=(rt['status']==source['status']==case['status']==H['status']=='pass' and exact)
    historical_path=BASE/'verification-summary-v5-final.json'
    historical=common.load(historical_path)if historical_path.is_file() and common.sha(historical_path)==HISTORICAL_V5_SHA else None
    return dict(schema='rebuild.penb.active-systems-V6-scaffold/v1',generated_at_utc=datetime.now(timezone.utc).isoformat(),
        status='selected_joint_E2E_pass' if complete else 'selected_joint_E2E_not_accepted',
        current_cohort='v6',pending_only=pending_only,runtime=rt,source006=source,current_joint=case,H_pair=H,
        known_owner_reported_document_wiring_finding=common.load(BASE/'runtime006/document-wiring-P1-observation004.json'),
        declared_case_inventory=list(EXPECTED_CASES),exact_seven_case_replay_verified=exact,
        selected_joint_complete_unsigned_PENB_accepted=complete,
        historical_V5=dict(snapshot_sha256=HISTORICAL_V5_SHA,verified=bool(historical),
            source_implementation_sha256=common.EXPECTED_IMPLEMENTATION,
            cases=historical.get('e2e_cases')if historical else [],not_current_V6=True,
            evidence=common.evidence('verification-summary-v5-final.json')),
        vendor=common.vendor_review(),whole_vendor_parity_accepted=False,full_universal_normative_acceptance=False,
        positive_cooling_dehumidification_humidification_E2E_accepted=False,can_issue=False,
        operation=dict(saved_evidence_only=True,solver_calls=0,API_calls=0,DB_mutations=0,backend_imports=0))

def render(summary):
    c=summary['current_joint'];H=summary['H_pair']
    body='<h1>V6: nový skutečný pár A→B v části H</h1>'
    body+='<p>'+escape(summary['status'])+'; žádný V5 výsledek není přeznačen na V6.</p>'
    body+='<p>Engine: <code>'+escape(str(summary['runtime']['implementation_sha256']))+'</code></p>'
    body+='<p>Aktuální joint: '+common.badge(c['status'])+'; přesně7 replay případů: '+str(summary['exact_seven_case_replay_verified'])+'</p>'
    body+='<p>H pár a fyzický cashflow: '+common.badge(H['status'])+' '+escape(H.get('reason',''))+'</p>'
    body+=common.table(['Krok','Stav','Důvod'],[[escape(k),common.badge(v['status']),escape(v['reason'])]for k,v in c['stages'].items()])
    body+='<h2>Historie V5, původní engine2dad</h2>'+common.table(['Případ','Původní stav'],
        [[escape(r['id']),common.badge(r['status'])]for r in summary['historical_V5']['cases']])
    body+='<p>Původní3kWh vendor testy zůstávají beze změny; harmonizované komponenty nejsou přejímkou celého PENB.</p>'
    body+='<p>Kladné chlazení, odvlhčování, zvlhčování, univerzální normový rozsah a shoda celého PENB s oběma komerčními nástroji nejsou tímto přehledem přijaty; can_issue=false.</p>'
    return '<!doctype html><html lang="cs"><meta charset="utf-8"><title>V6 A→B PENB přejímka</title><style>body{font:16px sans-serif;max-width:1200px;margin:35px auto}table{border-collapse:collapse;width:100%}td,th{padding:9px;border:1px solid #ddd;text-align:left}.pass{color:green}.failed,.blocked{color:#a22}</style>'+body+'</html>'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-implementation-sha256',required=True,
        help='Actual observed source identity supplied by the owner only after runtime006 freeze; no default or invented hash.')
    parser.add_argument('--pending-only',action='store_true',
        help='Read only small metadata; never load complete results, archives or checkpoints while another owner is loading.')
    args=parser.parse_args()
    if not re.fullmatch('[a-f0-9]{64}',args.expected_implementation_sha256):parser.error('Expected a real recorded64hex implementation SHA.')
    summary=build(args.expected_implementation_sha256,pending_only=args.pending_only)
    (BASE/'verification-summary-v6.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    (BASE/'index-v6.html').write_text(render(summary))
    print(json.dumps(dict(status=summary['status'],current_joint=summary['current_joint']['status'],
        seven_cases=summary['exact_seven_case_replay_verified'],H=summary['H_pair']['status'],whole_vendor_parity=False)))

if __name__=='__main__':main()
