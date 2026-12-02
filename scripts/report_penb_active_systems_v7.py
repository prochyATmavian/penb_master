"""Saved-evidence V7 scaffold. Run only after the owner freezes its real engine.

No backend imports, solver, API, DB, or vendor UI. V5 genuine passes remain
historical2dad; only the new seven-case joint project can be current V7.
"""
from __future__ import annotations
import argparse,csv,gzip,io,json,math,re,sys,zipfile
import xml.etree.ElementTree as ET
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
from html import escape
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import report_penb_active_systems as common
from scripts import penb_active_report_projection as projection

BASE=common.OUT
H_ID='SC1D0-SYNTHETIC-cogeneration'
H_CASE='alternative_chp_'+H_ID
EXPECTED_CASES=('actual','reference','reference_requirement','recommended_package',
    'recommended_package_reference','recommended_package_reference_requirement',H_CASE)
SOURCE006_SHA='7b366e404be4ba3726cf03786a9b69045cf150352847fa81f1e299f6c7910c0b'
CONTRACT006_SHA='e20b23384776a12943a5b3a6a9833fa9b06f34cde42e523689b948344a31f4d0'
HISTORICAL_V5_SHA='deb73cd7895a70c6f5fb9e9ae81b03a3e7d7a8f4ed15cb134bbb2ad88ab20498'
HISTORICAL_V6_IMPLEMENTATION='61072b7328088a46c4c6bf96677a162c14523f99f0f69e6f73e6c02160fad169'
HISTORICAL_V6_REPORT_SHA='9fc17ade6a5aa2be30029946ed0cb33e1101f1d6bfcdc94f9b1d562e76164473'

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


def plugin110_review():
    installed=common.load(BASE/'acceptance/installed-plugin110-receipt.json') or {}
    stdio=common.load(BASE/'acceptance/installed-plugin110-stdio-smoke001.json') or {}
    lint=common.load(BASE/'plugin110-lint001.json') or {}
    archive=Path(installed.get('archive_path','not-a-file'))
    try:
        nodes=ET.parse(BASE/'plugin110-process-tests001.xml').getroot().findall('.//testcase')
    except (OSError,ET.ParseError):nodes=[]
    process_ok=len(nodes)==12 and all(n.find('failure')is None and n.find('error')is None and n.find('skipped')is None for n in nodes)
    required={'get_penb_pipeline_schema','prepare_penb_active_inputs','preview_penb_pipeline','run_penb_pipeline'}
    checks=dict(actual_package_archive=archive.is_file() and common.sha(archive)==installed.get('archive_sha256'),
        installed_version=installed.get('version')=='0.8.110',
        actual_stdio_schema=stdio.get('passed')is True and stdio.get('installed_version')=='0.8.110'
            and stdio.get('registered_tool_count')==224 and required<=set(stdio.get('required_tools',[]))
            and stdio.get('annual_solver_run')is False and stdio.get('backend_mutated')is False,
        lint48=lint.get('passed')is True and lint.get('regression_cases')==48 and not lint.get('problems'),
        process12=process_ok)
    audit_rel='runtime007/plugin110-final-byte-audit010/receipt.json';audit_path=BASE/audit_rel
    audit=common.load(audit_path)or{}
    audit_bound=audit_path.is_file()and common.sha(audit_path)=='63fac998c61d6138f07078dc130b5f0852f6f7703410d8aac83f494fe7348937'
    current_targets=[]
    for row in audit.get('targets',[])if audit_bound else[]:
        file=Path(row['canonical_path']);pkg=common.ROOT/'integrations/plugins/rebuild-assistant'/row['package_path']
        inst=Path(installed.get('installedPath','not-a-directory'))/row['package_path']
        current_targets.append(file.is_file()and pkg.is_file()and inst.is_file()
            and common.sha(file)==row['sha256']['canonical']and common.sha(pkg)==row['sha256']['packaged']
            and common.sha(inst)==row['sha256']['installed'])
    manifest_path=common.ROOT/'integrations/plugins/rebuild-assistant/package-manifest.json'
    checks['final_canonical_and_installed_byte_audit']=(audit_bound and all(audit.get('checks',{}).values())
        and len(current_targets)==2 and all(current_targets)
        and manifest_path.is_file()and common.sha(manifest_path)==audit['manifest_sha256'])
    return dict(status='installed_schema_and_process_checks_verified'if all(checks.values())else'not_fully_recorded',
        version='0.8.110',checks=checks,registered_tools_observed=stdio.get('registered_tool_count'),
        whole_calculation_quality_proved=False,AB_behaviour_measured=False,
        this_chat_registry_refresh_verified=False,annual_solver_run=False,
        evidence=[v for v in (common.evidence(p)for p in ('acceptance/installed-plugin110-receipt.json',
            'acceptance/installed-plugin110-stdio-smoke001.json','plugin110-lint001.json','plugin110-process-tests001.xml',audit_rel))if v])


def vendor_readiness():
    lt_rel='vendor/energie-only/headless-source-snapshot-V7-bounded002/compatibility-receipt003.json'
    dek_rel='vendor/deksoft/BGFINAL-common-20261029/runGASraw/root-cua-recheck002.json'
    lt=common.load(BASE/lt_rel)or{};dek=common.load(BASE/dek_rel)or{}
    lt_bound=(BASE/lt_rel).is_file()and common.sha(BASE/lt_rel)=='426c2fbe8dbca4099dcf1f67256a3cd460fd130f9edf170f3d6e8e207e45ec4c'
    dek_bound=(BASE/dek_rel).is_file()and common.sha(BASE/dek_rel)=='959acc55d453273d60eeab98087f0dc27dc1966294cf108421dd89aaca1c587b'
    return dict(LT_readonly_console_available=bool(lt_bound),LT_console_blocked_by_Mac_lock=False if lt_bound else None,
        LT_installed_version=lt.get('installed_version')if lt_bound else None,
        LT_current_open_context=lt.get('current_open_context')if lt_bound else None,
        LT_existing_GAS_control=lt.get('existing_GAS_control')if lt_bound else None,
        LT_compatibility_gaps=lt.get('compatibility_gaps')if lt_bound else [],
        existing_runtime_error5_dismissed=False,matched_current_native_GAS_run_verified=False,
        DEK_read_export_status=('Mac locked; readable old AHU page, native clicks no change and DOM actions timeout; required GAS exports not downloaded.'if dek_bound else 'Not currently bound to a verified saved observation.'),
        DEK_current_readback=dek if dek_bound else None,
        explanation=('Uložené kontroly potvrzují: zamčení Macu blokuje cestu interakce/exportu DEK, zatímco konzole Parallels šla číst. Starý E_R3 s přirozeným větráním a podlahou nad exteriérem má jiné vstupy než BGFINAL s mechanickým větráním a suterénem.'
            if lt_bound and dek_bound else 'Současná dostupnost obou komerčních nástrojů není úplně doložena svázanými uloženými kontrolami.'),
        fresh_same_input_vendor_result_accepted=False,whole_vendor_parity_accepted=False,
        evidence=[v for v in (common.evidence(lt_rel),common.evidence(dek_rel))if v])


def independent_H_decimal(expected):
    relative='intake-e2e/v7-independent-H-arithmetic-plan001/V7-numeric-diagnostic-receipt.json'
    path=BASE/relative;value=common.load(path)or{}
    bound=path.is_file()and common.sha(path)=='c33979c3119a2725bd657b3febd8ab07d146a9d7b17d38e36e255f4a4924d31e'
    checks=value.get('checks',{});scalars=value.get('scalar_checks',{})
    okay=(bound and value.get('implementation_sha256')==expected and len(checks)==34 and all(v is True for v in checks.values())
        and len(scalars)==16 and all(v.get('passed')is True for v in scalars.values()))
    return dict(status='independent_arithmetic_verified'if okay else'pending',source_and_CSV_checks=34 if okay else None,
        scalar_decimal_checks=16 if okay else None,not_ISO_test_count=True,
        normative_or_whole_vendor_equivalence_claimed=False,
        evidence=common.evidence(relative),same_V6_numbers_do_not_replace_new_V7_source=True)


def remaining_scope():
    relative='reference-humidity-readonly060/audit001.json';file=BASE/relative
    bound=file.is_file()and common.sha(file)=='7e575a60f2c792c76f0c13205ba10d6e6079b36812ba300cc73397198be016a2'
    return dict(reference_humidity_bridge=dict(status='outside_closed_dry_H_V7_scope',primary_source_audit_bound=bound,
        reason='Pro širší referenční HU/DHU/adiabatickou větev zbývá implementační a normová návaznost nominálního20% zpětného získávání vlhkosti na hodinovou M2/M5 operaci. Nejde o účinnost generátoru ani o chybějící údaj vlastníka.',
        owner_data_or_repeated_CAS_login_required=False,closed_V7_dry_H_result_changed=False,
        evidence=common.evidence(relative)),positive_C_DHU_HU_whole_E2E_not_accepted=True)

def runtime(expected):
    common.RUNTIMES['v7']=dict(implementation=expected,directory='runtime007',
        freeze='implementation-freeze001.json',engine='engine-receipt001.json',
        closed='closed-eight-verified001.json',archive='frozen-engine001/engine.zip')
    row=common.runtime_review('v7')
    freeze=common.load(BASE/'runtime007/implementation-freeze001.json') or {}
    old=common.load(BASE/'runtime005/implementation-freeze001.json') or {}
    row['checks']['closed_eight_also_match_V5']=all(
        freeze.get('files',{}).get(k)==old.get('files',{}).get(k) and k in freeze.get('files',{})
        for k in common.CLOSED_EIGHT)
    row['checks']['native_codec_runtime_versions_pinned']=(freeze.get('runtime',{}).get('pydantic')=='2.14.1'
        and freeze.get('runtime',{}).get('pydantic_core')=='2.50.1')
    v6=common.load(BASE/'runtime006/implementation-freeze001.json') or {}
    changed=sorted(k for k in set(freeze.get('files',{}))|set(v6.get('files',{}))
        if freeze.get('files',{}).get(k)!=v6.get('files',{}).get(k))
    row['checks']['prior_V6_source_identity']=(v6.get('sha256')==HISTORICAL_V6_IMPLEMENTATION)
    row['checks']['only_pipeline_module_changed_from_V6']=(changed==['penb_pipeline.py'])
    row['changed_backend_modules_from_V6']=changed
    row['status']='pass' if all(row['checks'].values()) else 'blocked'
    return row

def H_review(*args,**kwargs):
    return dict(status="pending",reason="Je vyžadována svázaná malá root projection; velký result se nečte.",large_result_or_checkpoint_reads=0)


def pending_case(expected):
    """Metadata only: never race a worker into a large result/CP read."""
    prefix='intake-e2e/v7-live-joint001'
    job=common.load(BASE/prefix/'job.json',limit=2*1024*1024) or {}
    receipt=common.load(BASE/prefix/'receipt.json',limit=2*1024*1024) or {}
    readiness=common.load(BASE/prefix/'published/pipeline-readiness.json',limit=2*1024*1024) or {}
    issue=common.load(BASE/'runtime006/document-wiring-P1-observation004.json') or {}
    issue_bound=issue.get('implementation_sha256')==expected and issue.get('finding_id')=='V6_H_document_evidence_workflow_missing'
    recorded_wiring_missing=any('evidence_workflow' in str(r.get('reason',''))for r in readiness.get('blockers',[])if isinstance(r,dict))
    job_failed=job.get('status')=='failed';receipt_failed=receipt.get('status')=='failed'
    failed=job_failed or receipt_failed
    reason=str(job.get('error')or receipt.get('error')or 'Čeká se na dokončení workeru, projekci rootu, fresh replay a PDF přejímku.')
    return dict(status='failed' if failed else 'blocked' if issue_bound else 'pending',cohort='v7',
        expected_implementation_sha256=expected,job_status=job.get('status'),
        replay_cases=[],case_hours_checked=None,scalar_values_checked=None,
        stages=dict(annual_job=dict(status='failed' if job_failed else 'pass' if job.get('status')=='complete' else 'pending',
                reason=reason if job_failed else 'Malý metadata-only reader nepřejímá velký job/result JSON; samotný následný HTTP/dokumentový FAIL neznamená selhání fyzikálního výpočtu.'),
            HTTP_acceptance=dict(status='failed'if receipt_failed else 'pending',reason=reason),
            document_source_wiring=dict(status='blocked'if issue_bound or recorded_wiring_missing else 'pending',
                reason=('Uložená readiness obsahuje chybějící evidence_workflow v document evaluate; jde o zdrojové propojení, nikoli důkaz numerické neshody.'if recorded_wiring_missing else
                    'Rootem hlášený P1: předběžné document evaluate postrádá evidence_workflow; jde o propojení zdrojové evidence, nikoli zjištěný fyzikální nebo normový rozdíl.'
                    if issue_bound else 'Čeká se na dokončenou zdrojovou dokumentovou přejímku.')),
            fresh_replay=dict(status='pending',reason='Pending-only režim nečte velký replay ani výsledkový JSON.'),
            PDF_QA=dict(status='pending',reason='Dosud se nepřejímá PDF, H pár ani dokončený PENB.')),
        recorded_method_blockers=readiness.get('blockers',[]),
        document_wiring_missing_observed_in_saved_readiness=recorded_wiring_missing,
        owner_reported_document_finding=issue if issue_bound else None,
        large_result_or_checkpoint_reads=0,statutory_document_completion_accepted=False)


def build(expected,*,pending_only=False,projection_directory=None):
    source,contract=source006();rt=runtime(expected)
    case=pending_case(expected)
    H=(dict(status='pending',reason='Pending-only režim nepřejímá H pár.',large_result_or_checkpoint_reads=0)
        if pending_only else H_review())
    if not pending_only and projection_directory is not None:
        try:
            packet=projection.bundle(projection_directory,root=common.ROOT,expected=expected,cohort='v7')
            H=projection.H_audit(packet,contract)
            case=projection.e2e_from_projection(packet,common=common,expected=expected,cohort='v7',
                expected_cases=EXPECTED_CASES,M2_source_sha256=common.SELECTED_H_NEED_AUDIT_SHA256)
        except (ValueError,KeyError,TypeError,OSError,AttributeError,ArithmeticError,zipfile.BadZipFile)as error:
            H=dict(status='blocked',reason='Malá source projekce nedoložila současný pár: '+str(error),large_result_or_checkpoint_reads=0)
    inventory=case.get('replay_cases') or []
    exact=(len(inventory)==7 and sorted(inventory)==sorted(EXPECTED_CASES)
        and case.get('case_hours_checked')==7*8760)
    independent=independent_H_decimal(expected)
    complete=(rt['status']==source['status']==case['status']==H['status']=='pass' and exact
        and independent['status']=='independent_arithmetic_verified')
    historical_path=BASE/'verification-summary-v5-final.json'
    historical=common.load(historical_path)if historical_path.is_file() and common.sha(historical_path)==HISTORICAL_V5_SHA else None
    v6_path=BASE/'verification-summary-v6-final.json'
    old6=common.load(v6_path)if v6_path.is_file() and common.sha(v6_path)==HISTORICAL_V6_REPORT_SHA else None
    return dict(schema='rebuild.penb.active-systems-V7-scaffold/v1',generated_at_utc=datetime.now(timezone.utc).isoformat(),
        status='selected_joint_E2E_pass' if complete else 'selected_joint_E2E_not_accepted',
        current_cohort='v7',pending_only=pending_only,runtime=rt,source006=source,current_joint=case,H_pair=H,
        H_independent_decimal=independent,
        historical_V6_owner_reported_document_wiring_finding=common.load(BASE/'runtime006/document-wiring-P1-observation004.json'),
        declared_case_inventory=list(EXPECTED_CASES),exact_seven_case_replay_verified=exact,
        selected_joint_complete_unsigned_PENB_accepted=complete,
        historical_V5=dict(snapshot_sha256=HISTORICAL_V5_SHA,verified=bool(historical),
            source_implementation_sha256=common.EXPECTED_IMPLEMENTATION,
            cases=historical.get('e2e_cases')if historical else [],not_current_V6=True,
            evidence=common.evidence('verification-summary-v5-final.json')),
        historical_V6=dict(implementation_sha256=HISTORICAL_V6_IMPLEMENTATION,
            status='document_source_wiring_P1_failed_draft',not_current_V7=True,
            immutable_snapshot_verified=bool(old6) and old6.get('runtime',{}).get('implementation_sha256')==HISTORICAL_V6_IMPLEMENTATION
                and old6.get('current_joint',{}).get('status')=='failed',
            snapshot_sha256=HISTORICAL_V6_REPORT_SHA,
            complete_unsigned_PENB_accepted=False,numerical_or_normative_disagreement_claimed=False,
            reason='Předběžné pipeline.evaluate neobsahovalo evidence_workflow potřebný pro vazbu H na zdrojový intake; V6 zůstává neúplný draft a jeho čísla nejsou přejmenována na V7.',
            evidence=[v for v in (common.evidence('runtime006/document-wiring-P1-observation004.json'),
                common.evidence('intake-e2e/v6-live-joint001/receipt.json'),common.evidence('verification-summary-v6-final.json'))if v]),
        vendor=common.vendor_review(),vendor_readiness=vendor_readiness(),plugin=plugin110_review(),remaining_scope=remaining_scope(),whole_vendor_parity_accepted=False,full_universal_normative_acceptance=False,
        positive_cooling_dehumidification_humidification_E2E_accepted=False,can_issue=False,
        operation=dict(saved_evidence_only=True,solver_calls=0,API_calls=0,DB_mutations=0,backend_imports=0))

def render(summary):
    c=summary['current_joint'];H=summary['H_pair']
    body='<h1>V7: nový skutečný pár A→B v části H</h1>'
    body+='<p>'+escape(summary['status'])+'; žádný V5 výsledek není přeznačen na V7.</p>'
    body+='<p>Engine: <code>'+escape(str(summary['runtime']['implementation_sha256']))+'</code></p>'
    body+='<p>Aktuální joint: '+common.badge(c['status'])+'; přesně7 replay případů: '+str(summary['exact_seven_case_replay_verified'])+'</p>'
    body+='<p>H pár a fyzický cashflow: '+common.badge(H['status'])+' '+escape(H.get('reason',''))+'</p>'
    independent=summary['H_independent_decimal']
    body+='<p>Nezávislý Decimal audit nových V7 CSV: '+escape(independent['status'])+';34 zdrojových/CSV a16 skalárních kontrol jsou samostatné diagnostiky, nikoli počet ISO zkoušek. '+common.links(independent['evidence'])+'</p>'
    if c.get('case_hours_checked')is not None:
        body+='<p>Čerstvý replay: '+str(len(c.get('replay_cases',[])))+' případů, '+common.number(c['case_hours_checked'])+' hodin případů, '+common.number(c.get('scalar_values_checked'))+' skalárních hodnot.</p>'
    if H['status']=='pass':
        body+='<h2>Odvozené porovnání H pro syntetický benchmark</h2>'+common.table(['Položka','Výchozí A po krocích1–3','Nový B'],[
            ['Fyzický plyn LHV [kWh/rok]',common.number(H['before_book']['gas_lhv_import_kwh']),common.number(H['after_book']['gas_lhv_import_kwh'])],
            ['Neobnovitelná primární energie [kWh/rok]',common.number(H['before_primary_kwh']),common.number(H['after_primary_kwh'])]])
        body+='<p>Úspora '+common.number(H['annual_saving_czk'])+' Kč/rok; návratnost '+common.number(H['payback_years'])+' let proti zdrojově zadané životnosti '+common.number(H['lifetime_years'])+' let. Ekonomicky='+str(H['economic'])+', ekologicky='+str(H['ecological'])+'. Jde o výsledek předem stanovených fiktivních vstupů, nikoli o nabídku či měření skutečného zařízení.</p>'
    body+=common.table(['Krok','Stav','Důvod'],[[escape(k),common.badge(v['status']),escape(v['reason'])]for k,v in c['stages'].items()])
    body+='<p>'+common.links([p for p in c.get('published_files',[])if p])+'</p>'
    body+='<h2>Historie V5, původní engine2dad</h2>'+common.table(['Případ','Původní stav'],
        [[escape(r['id']),common.badge(r['status'])]for r in summary['historical_V5']['cases']])
    body+='<h2>Historie V6, původní engine61072</h2><p>'+escape(summary['historical_V6']['reason'])+'</p>'
    body+='<p>Původní3kWh vendor testy zůstávají beze změny; harmonizované komponenty nejsou přejímkou celého PENB.</p>'
    body+=common.table(['Původní případ','Náš rozdíl [kWh]','Limit [kWh]','Původní výsledek'],[
        [escape(r['vendor']),common.number(r['difference_kwh']),common.number(r['absolute_limit_kwh']),common.badge(r['status'])]
        for r in summary['vendor']['original_3kWh']['rows']])
    vr=summary['vendor_readiness']
    body+='<h2>Aktuální dostupnost komerčních nástrojů</h2><p>'+escape(vr['explanation'])+'</p>'
    body+='<p>Energie LT: konzole dostupná='+str(vr['LT_readonly_console_available'])+'; starýCHP60/30 a nedotčená chyba5 nejsou novým shodným GAS výpočtem. DEK: '+escape(vr['DEK_read_export_status'])+'</p>'
    body+=('<h2>Plugin0.8.110</h2><p>'+escape(summary['plugin']['status'])+(
        '; instalovaný stdio proces má224 nástrojů a samostatné48 lint/12 procesní kontroly.'
        if all(summary['plugin']['checks'].values())else'; úplná provozní evidence dosud není svázaná.')+
        ' Nejde o měření kvality A→B výpočtu ani důkaz obnovení registru tohoto chatu.</p>')
    body+='<p>Kladné chlazení, odvlhčování, zvlhčování, univerzální normový rozsah a shoda celého PENB s oběma komerčními nástroji nejsou tímto přehledem přijaty; can_issue=false.</p>'
    todo=summary['remaining_scope']['reference_humidity_bridge']
    body+='<p>Samostatné scopeTODO: '+escape(todo['reason'])+' '+common.links(todo['evidence'])+'</p>'
    return '<!doctype html><html lang="cs"><meta charset="utf-8"><title>V7 A→B PENB přejímka</title><style>body{font:16px sans-serif;max-width:1200px;margin:35px auto}table{border-collapse:collapse;width:100%}td,th{padding:9px;border:1px solid #ddd;text-align:left}.pass{color:green}.failed,.blocked{color:#a22}</style>'+body+'</html>'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-implementation-sha256',required=True,
        help='Actual observed source identity supplied by the owner only after runtime007 freeze; no default or invented hash.')
    parser.add_argument('--pending-only',action='store_true',
        help='Read only small metadata; never load complete results, archives or checkpoints while another owner is loading.')
    parser.add_argument('--projection-directory',type=Path,
        help='Small source-bound projection directory written by the owner after its single actual result load.')
    args=parser.parse_args()
    if not re.fullmatch('[a-f0-9]{64}',args.expected_implementation_sha256):parser.error('Expected a real recorded64hex implementation SHA.')
    if not args.pending_only and args.projection_directory is None:parser.error('Use --pending-only or provide --projection-directory; direct large result loads are disabled.')
    summary=build(args.expected_implementation_sha256,pending_only=args.pending_only,projection_directory=args.projection_directory)
    (BASE/'verification-summary-v7.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    (BASE/'index-v7.html').write_text(render(summary))
    print(json.dumps(dict(status=summary['status'],current_joint=summary['current_joint']['status'],
        seven_cases=summary['exact_seven_case_replay_verified'],H=summary['H_pair']['status'],whole_vendor_parity=False)))

if __name__=='__main__':main()
