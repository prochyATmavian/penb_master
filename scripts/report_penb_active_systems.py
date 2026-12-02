"""Read saved active-system evidence and render a conservative local report.

Standard library only: no backend imports, solver, subprocess, HTTP, database
or vendor UI. Only index.html and verification-summary.json are written.
Missing or incomplete evidence never becomes a passing E2E/PDF/replay claim.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import math
from pathlib import Path
from urllib.parse import quote
import xml.etree.ElementTree as ET
import zipfile


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/penb-active-systems-2026-10-28'
CURRENT_COHORT = 'v5'
EXPECTED_IMPLEMENTATION = '2dad54f238ce30842abb6548f7f238dcdf61f58b99801abe295efda38edcc8f0'
V4_IMPLEMENTATION = '4e2cbf72de770d895cb8bc6deaef1519f711d195971fe1acc35ea6976bed0b85'
V3_IMPLEMENTATION = '42d1ad036fbd5b9244884c4965a1625727c0d3555796bb90985d964697a959ef'
V2_IMPLEMENTATION = '1e7e7f9a8edf5b9d82f5d990105dc9bf6ef3b72ba8f7068d7070ec290173ce9e'
RUNTIMES = {
    'v3':dict(implementation=V3_IMPLEMENTATION,directory='runtime003',freeze='implementation-freeze002.json',engine='engine-receipt002.json',closed='closed-eight-verified002.json',archive='frozen-engine002/engine.zip'),
    'v4':dict(implementation=V4_IMPLEMENTATION,directory='runtime004',freeze='implementation-freeze001.json',engine='engine-receipt001.json',closed='closed-eight-verified001.json',archive='frozen-engine001/engine.zip'),
    'v5':dict(implementation=EXPECTED_IMPLEMENTATION,directory='runtime005',freeze='implementation-freeze001.json',engine='engine-receipt001.json',closed='closed-eight-verified001.json',archive='frozen-engine001/engine.zip'),
}

def cohort_implementation(cohort):
    if cohort=='v2':return V2_IMPLEMENTATION
    return RUNTIMES[cohort]['implementation']

ORIGINAL_044_SHA256 = 'dd9ca01c17284036d888f8bf819e855addf9d21a3d54686973e5de45238bf31a'
VERSION = 'rebuild.penb.active-systems-evidence-report/v1'
H_NEED_AUDIT_SHA256 = '291df5dcaae280bde4c75da4e7aaec40e2fc9b30104c82b26367e936da7c1f9e'
SELECTED_H_NEED_AUDIT_SHA256 = 'b2586860e67e9f470338cf5d77462fe666884364acd9f75fa8850942d34d9046'
LEGACY_DRAFT_SHA256 = '419d3f3e33bf52869aa46a40baca79316e40992adb6056d8f8691402ecdab219'
REPLAY_FLAGS = ('all_compact_results_equal', 'current_case_readiness_equal',
    'original_source_bytes_restored', 'source_to_configuration_repeated',
    'source_to_compile_repeated', 'can_generate_complete_unsigned_penb')
CLOSED_EIGHT = ('penb_assessment_calc.py', 'penb_assessment_models.py', 'penb_systems.py',
    'penb_verification_scope.py', 'penb_assessment.py', 'penb_project_adapter.py',
    'penb_workflow.py', 'penb_seasonal_gas_proof.py')
# Final, selected evidence only. Earlier failed/incomplete runs remain on disk
# but cannot increase a test total or erase an original vendor failure.
FINAL_XML = (
    'ahu/final-tests001.xml',
    'chp/post-activation008/owned134-derived.xml',
    'chp/post-activation008/artifact16.xml',
    'combinations/tests002.xml',
    'acceptance/scope-candidate-v2/owned-tests001.xml',
    'acceptance/variant-boundary-fixture-tests014.xml',
    'acceptance/scope-candidate-v2/tests003.xml',
    'runtime002/activation-tests001.xml',
    'acceptance/exports-and-closed-tests002.xml',
    'acceptance/reporting-tests003.xml',
    'acceptance/closed-document-frozen-tests006.xml',
    'acceptance/plugin109-tests001.xml',
    'ahu/counterfactual-analytic001/tests003.xml',
    'ahu-H-need-boundary051/basic-need-view-tests005.xml',
    'acceptance/section-E-and-export-v3-002.xml',
    'acceptance/completion-boundary-fixture-tests012.xml',
    'acceptance/orchestration-boundary-fixture-tests013.xml',
    'acceptance/inactive-dispatch-boundary-tests015.xml',
    'acceptance/legacy-preservation-audit001/activated-source-tests007.xml',
    'intake-e2e/prepared-ui-tests002.xml',
    'intake-e2e/prepare-active-tests001.xml',
    'intake-e2e/harness-tests002.xml',
)


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def load(path, limit=32 * 1024 * 1024):
    path = Path(path)
    try:
        if path.stat().st_size > limit:
            return None
        value=json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value,dict) else None
    except (OSError, ValueError, UnicodeError):
        # A writer may not yet have finished its receipt. Do not turn that
        # transient absence into evidence of completion.
        return None


def load_job(path,plain_limit=32*1024*1024):
    """Project small job metadata without parsing a repeated 130 MB result.

    For large canonical job wrappers, the skipped result value must be byte
    identical to the independently published, manifest-bound result.json.
    Only that one value is replaced with null for metadata parsing; its
    numerical contents are never regenerated, relabelled or approved here.
    """
    path=Path(path)
    try:
        if path.stat().st_size<=plain_limit:return load(path,limit=plain_limit)
        if path.stat().st_size>768*1024*1024:return None
        result=path.parent/'published/result.json'
        if not result.is_file():result=path.parent/'result.json'
        manifest=load(result.parent/'manifest.json') or {}
        files=manifest.get('files')
        if not isinstance(files,dict):return None
        wanted=files.get('result.json')
        if not isinstance(wanted,str) or not result.is_file():return None
        # A canonical wrapper has bounded metadata around its single result
        # value. A different shape is unsupported and fails closed.
        with path.open('rb') as stream:
            head=stream.read(64*1024)
            marker=b'"result":'
            start=head.index(marker)+len(marker)
            stream.seek(start)
            remaining=result.stat().st_size;value=hashlib.sha256()
            while remaining:
                block=stream.read(min(remaining,1024*1024))
                if not block:return None
                value.update(block);remaining-=len(block)
            suffix=stream.read(64*1024+1)
            if len(suffix)>64*1024 or stream.read(1):return None
        if value.hexdigest()!=wanted or sha(result)!=wanted:return None
        metadata=json.loads(head[:start]+b'null'+suffix)
        if not isinstance(metadata,dict) or metadata.get('result','missing') is not None:return None
        metadata['_report_metadata_projection']=dict(
            embedded_result_bytes_identical_to_published_manifest=True,
            skipped_result_sha256=wanted,result_payload_reparsed=False)
        return metadata
    except (OSError,ValueError,UnicodeError,TypeError):
        return None


def load_rows(path,limit=2*1024*1024):
    try:
        path=Path(path)
        if path.stat().st_size>limit:return []
        value=json.loads(path.read_text())
        return value if isinstance(value,list) else []
    except (OSError,ValueError,UnicodeError):return []


def evidence(relative):
    path = OUT / relative
    if not path.is_file() or not path.resolve().is_relative_to(OUT.resolve()):
        return None
    return dict(path=relative, href=quote(relative, safe='/'), sha256=sha(path), bytes=path.stat().st_size)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def state(ok, present, missing, failed):
    return dict(status='pass' if ok else 'blocked' if present else 'pending',
        reason='' if ok else failed if present else missing)


def runtime_review(cohort=CURRENT_COHORT):
    spec=RUNTIMES[cohort];expected=spec['implementation'];directory=spec['directory']
    frozen = load(OUT/directory/spec['freeze']) or {}
    engine = load(OUT/directory/spec['engine']) or {}
    closed = load(OUT/directory/spec['closed']) or {}
    file = OUT/directory/spec['archive']
    checks = dict(expected_implementation=frozen.get('sha256') == expected,
        engine_implementation=engine.get('implementation_sha256') == expected,
        engine_bytes=file.is_file() and sha(file) == engine.get('sha256'),
        closed_eight=(closed.get('all_eight_byte_identical') is True and closed.get('implementation_sha256')==expected
            and all(closed.get('current',{}).get(name)==frozen.get('files',{}).get(name) for name in CLOSED_EIGHT))
            if cohort=='v3' else (closed.get('current_implementation_sha256')==expected and closed.get('changed')==[]
                and set(closed.get('unchanged',[]))==set(CLOSED_EIGHT)
                and all(frozen.get('files',{}).get(name)==(load(OUT/'runtime003/implementation-freeze002.json') or {}).get('files',{}).get(name) for name in CLOSED_EIGHT)))
    declared=dict(files=frozen.get('files'),runtime=frozen.get('runtime'))
    canonical=json.dumps(declared,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    checks['freeze_fingerprint_recomputed']=hashlib.sha256(canonical).hexdigest()==expected
    if cohort=='v5':
        checks['native_codec_runtime_versions_pinned']=(frozen.get('runtime',{}).get('pydantic')=='2.14.1' and
            frozen.get('runtime',{}).get('pydantic_core')=='2.50.1')
    try:
        with zipfile.ZipFile(file) as archive:
            checks['frozen_code_bytes_match_declared_files']=all(
                hashlib.sha256(archive.read('backend/'+name)).hexdigest()==digest
                for name,digest in frozen.get('files',{}).items()) and bool(frozen.get('files'))
    except (OSError,ValueError,KeyError,zipfile.BadZipFile):
        checks['frozen_code_bytes_match_declared_files']=False
    return dict(status='pass' if all(checks.values()) else 'blocked', checks=checks,
        implementation_sha256=frozen.get('sha256'), expected_implementation_sha256=expected,
        engine_archive_sha256=engine.get('sha256'), files=engine.get('files'), backend_modules=len(frozen.get('files',{})),
        scope='Samostatně ověřený '+directory+'/'+spec['freeze']+' a zachování osmi původních modulů; žádná historická kohorta se tím nepovyšuje na aktuální.',
        evidence=[v for v in (evidence(directory+'/'+spec['freeze']),evidence(directory+'/'+spec['engine']),evidence(directory+'/'+spec['closed'])) if v])

def canonical_node(classname, name):
    # This exact mapping is recorded and collection-verified by the
    # permanent-test-registration receipt; do not merge merely similar names.
    if classname.endswith('.scope-candidate-v2.test_scope_candidate_v2'):
        file = 'tests/test_penb_active_scope_statutory.py'
    else:
        file = classname.replace('.', '/') + '.py'
    return file + '::' + name


def test_review():
    nodes, reports = {}, []
    for relative in FINAL_XML:
        path = OUT/relative
        record = dict(path=relative, evidence=evidence(relative), status='pending', test_cases=0)
        try:
            data = path.read_bytes()
            if len(data) > 25*1024*1024 or b'<!DOCTYPE' in data or b'<!ENTITY' in data:
                raise ValueError('Unacceptable report XML.')
            tree = ET.fromstring(data)
            cases = list(tree.iter('testcase'))
            if not cases:
                raise ValueError('No concrete test IDs.')
            outcomes = []
            for row in cases:
                ident = canonical_node(row.get('classname', ''), row.get('name', ''))
                outcome = ('failed' if row.find('failure') is not None or row.find('error') is not None
                    else 'skipped' if row.find('skipped') is not None else 'passed')
                item = nodes.setdefault(ident, dict(node_id=ident, outcomes=[], reports=[]))
                item['outcomes'].append(outcome); item['reports'].append(relative); outcomes.append(outcome)
            record.update(test_cases=len(cases), status='pass' if set(outcomes) == {'passed'} else 'blocked')
        except (OSError, ValueError, ET.ParseError):
            record['reason'] = 'Finální XML zatím chybí, není dokončené nebo neobsahuje konkrétní testové případy.'
        reports.append(record)
    for row in nodes.values():
        # Selected contradictory evidence is shown, never erased by adding a
        # passing rerun. Old failures are deliberately outside FINAL_XML.
        row['status'] = 'failed' if 'failed' in row['outcomes'] else 'skipped' if 'skipped' in row['outcomes'] else 'passed'
        row['reports'] = sorted(set(row['reports'])); row.pop('outcomes')
    groups = {}
    for ident, row in nodes.items():
        file = ident.split('::', 1)[0]
        counts = groups.setdefault(file, dict(total=0, passed=0, failed=0, skipped=0))
        counts['total'] += 1; counts[row['status']] += 1
    return dict(unique_total=len(nodes), passed=sum(r['status'] == 'passed' for r in nodes.values()),
        failed=sum(r['status'] == 'failed' for r in nodes.values()),
        skipped=sum(r['status'] == 'skipped' for r in nodes.values()),
        pending_reports=sum(r['status'] == 'pending' for r in reports),
        deduplication='Přesná cesta testu a celý parametrizovaný node ID ve zvolených verzovaných komponentních/regresních dokladech; opakované běhy se nesčítají a součet není počtem normových zkoušek ani přejímkou celého PENB.',
        not_normative_or_whole_PENB_acceptance=True, reports=reports,
        by_file=groups, node_ids=sorted(nodes), node_evidence=nodes)


def pdf_header(path):
    try:
        with Path(path).open('rb') as stream:
            return stream.read(5) == b'%PDF-'
    except OSError:
        return False


def archive_matches_manifest(path,manifest):
    """Read/hash the actual flat archive without extracting or executing it."""
    try:
        expected=manifest['files']
        if not isinstance(expected,dict) or not expected:return False
        with zipfile.ZipFile(path) as archive:
            names=archive.namelist()
            if len(set(names))!=len(names) or set(names)!=set(expected)|{'manifest.json'}:return False
            if sum(info.file_size for info in archive.infolist())>1024*1024*1024:return False
            if any('/' in n or '\\' in n or n in {'.','..'} for n in names):return False
            if json.loads(archive.read('manifest.json'))!=manifest:return False
            for name,wanted in expected.items():
                value=hashlib.sha256()
                with archive.open(name) as stream:
                    for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
                if value.hexdigest()!=wanted:return False
        return True
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile):
        return False


def qa_review(case, preview, receipt, *, cohort='v2', expected=None):
    expected=expected or cohort_implementation(cohort)
    case_name='legacy001' if case=='legacy' else 'live-'+case+'001'
    case_prefix=f'intake-e2e/{cohort}-legacy001' if case=='legacy' else f'intake-e2e/{cohort}-live-{case}001'
    expected_job=receipt.get('job_id') or (load_job(OUT/case_prefix/'job.json') or {}).get('id')
    relative=f'pdf-qa-{cohort}/{case_name}/receipt.json'
    qa = load(OUT/relative)
    if not isinstance(qa, dict):
        return dict(status='pending', reason='Čeká se na skutečnou vizuální a obsahovou kontrolu obou PDF.', evidence=None)
    identity = (qa.get('schema_version') == 'rebuild.penb.pdf-qa/v1'
        and qa.get('result_implementation_sha256') == expected
        and qa.get('project_id') == preview.get('project_id')
        and isinstance(qa.get('job_id'), str) and bool(qa['job_id'])
        and isinstance(qa.get('findings'),list) and qa.get('can_issue') is False
        and isinstance(expected_job,str) and qa['job_id']==expected_job)
    pdf_rows=qa.get('pdfs') if isinstance(qa.get('pdfs'),dict) else {}
    content=True
    for kind, file in [('client', 'penb.pdf'), ('annex', 'calculation-annex.pdf')]:
        path=OUT/(f'intake-e2e/{cohort}-legacy001/{file}' if case=='legacy' else f'intake-e2e/{cohort}-live-{case}001/published/{file}')
        row=pdf_rows.get(kind) if isinstance(pdf_rows.get(kind),dict) else {}
        identity = identity and (pdf_header(path) and row.get('sha256') == sha(path)
            and type(row.get('page_count')) is int and row['page_count'] > 0
            and row.get('all_pages_visually_reviewed') is True)
        content=content and row.get('content_verified') is True
    critical = sum(str(row.get('severity', '')).lower() in {'error', 'critical', 'high', 'p0', 'p1'}
        for row in (qa.get('findings') or []) if isinstance(row, dict))
    okay = identity and content and qa.get('verified') is True and not critical
    faithful=identity and qa.get('rendered_content_fidelity_verified') is True
    source_consistency=qa.get('source_consistency_verified') if identity else None
    return dict(status='pass' if okay else 'blocked',
        reason='' if okay else
            'PDF věrně zobrazuje aktuální neúplný draft; přijetí brání zdrojový / metodický rozpor uvedený v přejímce, nikoli vada rendereru.'
            if faithful and source_consistency is False else 'PDF přejímka není kladná nebo není svázána s aktuálními soubory a implementací.',
        evidence=evidence(relative), critical_findings=critical,
        PDF_identity_and_all_page_review_bound=identity,
        total_pages_reviewed=(sum(pdf_rows[kind]['page_count'] for kind in ('client','annex')) if identity else None),
        rendered_content_fidelity_verified=faithful,
        source_consistency_verified=source_consistency,
        findings=qa.get('findings') if identity else [],
        review_scope='Vizuální kontrola všech stran klientského PENB i přílohy a shoda s aktuálními výstupními knihami.')


def open_method_gates():
    """Known defects of frozen1e remain open even if old readiness says PASS.

    This is a source-reviewed negative constraint on this exact snapshot,
    not an approval supplied by an application result, fixture or operator.
    A later implementation needs its own explicitly reviewed report update.
    """
    heat_path='ahu-H-need-boundary051/normative-boundary-audit001.json'
    heat=load(OUT/heat_path) or {}
    heat_bound=(bool(heat) and sha(OUT/heat_path)==H_NEED_AUDIT_SHA256)
    selection_path='ahu-H-need-boundary051/selected-application-proof003.json'
    selection=load(OUT/selection_path) or {}
    selected_bound=(bool(selection) and sha(OUT/selection_path)==SELECTED_H_NEED_AUDIT_SHA256
        and selection.get('schema')=='selected-current-system-specific-M2-H-application-proof003'
        and selection.get('bounded_decision',{}).get('whole_PENB_accepted') is False)
    prefix='acceptance/legacy-preservation-audit001/'
    legacy=load(OUT/prefix/'audit.json') or {}
    draft=evidence(prefix+'legacy_scope_draft.py')
    activation=load(OUT/prefix/'activation-source006.json') or {}
    intake=load(OUT/prefix/'fresh-intake-source-evidence009.json') or {}
    intake_verified=(intake.get('ordinary_typed_save_inputs_used') is True
        and intake.get('manual_input_binding_rewrite') is False and intake.get('unchanged_fact_records') is True
        and intake.get('current_group_count')==20 and intake.get('complete_group_count')==20
        and intake.get('unchanged_typed_configuration') is True
        and intake.get('unchanged_exact_actual_compiled_input') is True
        and not intake.get('workflow_building_blockers') and intake.get('annual_solver_calls')==0)
    module=ROOT/'backend/penb_legacy_scope_preservation.py'
    wrapper=ROOT/'backend/penb_active_scope.py'
    source_fix=(activation.get('authorized_by_parent') is True and module.is_file()
        and sha(module)==activation.get('activated_legacy_module_sha256')
        and wrapper.is_file() and sha(wrapper)==activation.get('activated_active_scope_sha256'))
    return [dict(id='active_AHU_statutory_H_need_semantics',
        status='source_adjudicated_for_selected_method' if selected_bound else 'pending',severity='P1',
        blocks_current_document_completion_without_fresh_role_and_counterfactual_proof=True,
        applies_to_implementation=EXPECTED_IMPLEMENTATION,
        source_boundary_review_present=heat_bound,
        selected_system_specific_source_review_verified=selected_bound,
        selected_application_is_not_a_universal_Czech_default=True,
        universal_Czech_election_established=False,BASIC_activation='optional_unactivated',
        primary_review_extent='Indexed primary clauses and current legal boundaries; no newly read full licensed standard is claimed.',
        root_fresh_coupled_physics_acceptance_required=True,
        current_companion_is_fingerprint_not_fresh_M5_join=True,
        current_view_and_matching_E_counterfactual_E2E_pending=True,
        reason=('Kontrola dostupných primárních článků připouští explicitně zvolenou system-specific M2 potřebu prostoru; M5 teplo výměníku se nepřičítá a univerzální česká volba se netvrdí, ale nové výsledkové návaznosti dosud nemají kompletní aktuální E2E.' if selected_bound else
            'Není doložená zdrojová volba hranice potřeby M2; dodaná energie vytápění zůstává samostatnou M5/source knihou.'),
        required_resolution=('Na novém zmrazeném runtime ověřit aktuální zdrojově svázaný M2 view všech rolí, příslušnou EVP, stejnou aplikaci v E s/bez zisků a všechny závislé ukazatele, PDF a replay; žádný uložený flag tuto přejímku nenahradí.' if selected_bound else
            'Zdrojově určit použitou potřebu M2 a propojit vlastní aktuální výsledky se všemi závislými ukazateli bez změny doložené dodané energie.'),
        evidence=[v for v in (evidence(selection_path),evidence('ahu-H-need-boundary051/implementation-freeze006.json'),
            evidence(heat_path),evidence('intake-e2e/active-H-need-port-to-PDF-review001.json')) if v],
        current_statutory_result_mapping_accepted=False,normative_mapping_accepted=False),
        dict(id='inactive_legacy_preservation_regression',status='pending',severity='P1',
        blocks_complete_tool_acceptance=True,applies_to_implementation=EXPECTED_IMPLEMENTATION,
        regression_reproduced=legacy.get('regression_confirmed') is True,
        draft_source_matches_review=draft is not None and draft['sha256']==LEGACY_DRAFT_SHA256,
        source_fix_written_in_checkout=source_fix,
        fresh_twenty_group_source_intake_verified=intake_verified,
        reason=('Původní runtime1e obchází preservation a regreduje v kapacitě/pasivní VZT; autorizovaná oprava je nyní zapsaná ve zdrojích, ale dosud nemá nový zmrazený šestipřípadový PENB průchod.' if source_fix else
            'Neaktivní původní větev obchází přezkoumaný preservation důkaz a její kapacitní/pasivní přejímka regreduje; návrh opravy zatím nemá doloženou aktivaci a nový E2E.'),
        required_resolution=('Běžná nová validace20 skupin už má vlastní kladný doklad; zbývá na společném novém runtime provést kompletní původní šestipřípadovou regresi až po nepodepsané PDF a nový replay.' if intake_verified else
            'Dokončit běžnou novou validaci20 vstupních skupin a na společném novém runtime provést kompletní původní šestipřípadovou regresi až po nepodepsané PDF a nový replay.'),
        evidence=[v for v in (evidence(prefix+'audit.json'),evidence(prefix+'draft-receipt004.json'),
            evidence(prefix+'fresh-intake-regression-plan005.md'),evidence(prefix+'integration-candidate005.patch'),
            evidence(prefix+'activation-source006.json'),evidence(prefix+'fresh-intake-source-evidence009.json'),
            evidence(prefix+'activation-release010.json')) if v],
        source_activation_is_not_E2E_acceptance=True,live_fix_or_legacy_E2E_accepted=False)]


def case_semantics_review(prefix,manifest,replay_ok,expected,*,legacy=False):
    """Cross-check real archived view/witnesses, never accept a bare PASS flag.

    This performs saved-result/source joins only. The required fresh replay
    reruns the pinned source evaluators and native cases independently.
    """
    archive=OUT/prefix/('replay.zip' if legacy else 'published/replay.zip')
    if not archive.is_file():
        return dict(status='pending',reason='Chybí skutečný archiv výsledků a aktuální výsledková metodická přejímka.')
    try:
        if not archive_matches_manifest(archive,manifest):raise ValueError('Archiv není svázán s aktuálním manifestem.')
        with zipfile.ZipFile(archive) as z:
            if z.getinfo('result.json').file_size>300*1024*1024:raise ValueError('Příliš velká výsledková kniha.')
            result=json.loads(z.read('result.json'))
            if result.get('implementation_sha256')!=expected:raise ValueError('Výsledková kniha patří jiné implementaci.')
            cases=result.get('cases',{});review=result.get('verification_scope',{})
            readiness=result.get('pipeline_readiness',{}).get('method_review',{})
            section=readiness.get('section_E_reporting_review',{})
            if section.get('reporting_convention_verified') is not True or section.get('reasons'):
                raise ValueError('Chybí aktuální zdrojová přejímka části E.')
            if legacy:
                proof=review.get('inactive_legacy_core_preservation',{})
                if proof.get('verified') is not True or proof.get('original_globals_modified') is not False:
                    raise ValueError('Legacy výsledek postrádá konkrétní preservation přejímku.')
                for key in cases:
                    raw=json.loads(gzip.decompress(z.read(key+'-physical-input.json.gz')))
                    if any(zone.get('active_ahu_supply') is not None for zone in raw['zones']):
                        raise ValueError('Legacy archiv obsahuje skrytý aktivní přívod.')
            else:
                views=result.get('heating_need_views',{})
                bindings=review.get('active_systems_method_extension',{}).get('fresh_bindings',{})
                for key,role in [('actual','actual'),('reference','classification'),('reference_requirement','requirement')]:
                    view=views.get(key,{});thermal=cases.get(key,{}).get('thermal',{})
                    native=view.get('native_result',{});binding=bindings.get(role,{})
                    actual_bytes=gzip.decompress(z.read(key+'-physical-input.json.gz'))
                    if (view.get('method')!='CSN-ISO52016-source-bound-system-specific-M2-H-view-v1'
                            or view.get('role')!=role or view.get('source_review_sha256')!=SELECTED_H_NEED_AUDIT_SHA256
                            or native.get('physical_input_sha256')!=hashlib.sha256(actual_bytes).hexdigest()
                            or native.get('physical_input_sha256')!=thermal.get('input_sha256')
                            or native.get('hours')!=8760 or native.get('warmup_hours')!=744
                            or native.get('annual_heating_need_kwh')!=thermal.get('annual_heating_need_kwh')
                            or view.get('audit',{}).get('M5_coil_energy_added') is not False
                            or binding.get('verified') is not True or binding.get('source_book_recomputed') is not True):
                        raise ValueError('M2 view, skutečný native vstup a čerstvá M5/source vazba nejsou shodně doloženy pro '+role+'.')
                    powers={}
                    for row in csv.DictReader(io.StringIO(gzip.decompress(z.read(key+'-zones.csv.gz')).decode())):
                        power=float(row['power_w'])
                        if not finite(power):raise ValueError('Native CSV obsahuje nečíselný výkon.')
                        powers.setdefault(row['zone_id'],[]).append(max(0.,power)/1000)
                    for zid,zone in native.get('zones',{}).items():
                        if (len(powers.get(zid,[]))!=8760 or not finite(zone.get('reference_area_m2'))
                                or zone['reference_area_m2']<=0 or zone.get('native_hours')!=8760
                                or not math.isclose(math.fsum(powers[zid]),zone.get('annual_heating_need_kwh',float('nan')),rel_tol=1e-12,abs_tol=1e-8)):
                            raise ValueError('Potřeba nebo EVP nemá odpovídajících8760 native výkonů v '+role+'.')
                attribution=result.get('interior_gain_attribution',{})
                witness=attribution.get('active_counterfactual_witness',{})
                thermal=witness.get('thermal',{})
                if (attribution.get('active_supply_repredicted_for_counterfactual') is not True
                        or witness.get('method')!='source-bound-repredicted-no-interior-gain-AHU-v1'
                        or thermal.get('input_sha256')!=attribution.get('counterfactual_input_sha256')
                        or thermal.get('implementation_sha256')!=cases['actual']['thermal'].get('implementation_sha256')
                        or thermal.get('hours_calculated')!=8760 or len(thermal.get('hourly',[]))!=8760
                        or not witness.get('applied_ahu_result') or not witness.get('services_sha256')):
                    raise ValueError('Část E postrádá vlastní skutečný roční aktivní přívod bez zisků.')
        if not replay_ok:return dict(status='pending',reason='Archivované operandové vazby jsou přítomné; čeká se na skutečný čerstvý replay všech zdrojů a výsledků.')
        return dict(status='pass',reason='Skutečné native/view/source/částE operandy souhlasí a čerstvý replay znovu ověřil všechny případy; nejde o univerzální ani vendor přejímku.',
            archived_numeric_and_hash_witnesses_checked=True,bare_flags_not_sufficient=True,solver_calls_by_report=0)
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as error:
        return dict(status='blocked',reason=str(error),bare_flags_not_sufficient=True)


def e2e_review(case,method_gates=None,*,cohort='v2'):
    expected=cohort_implementation(cohort)
    prefix=f'intake-e2e/{cohort}-legacy001' if case=='legacy' else f'intake-e2e/{cohort}-live-{case}001'
    contract = load(OUT/prefix/'frozen/contract.json') or {}
    preview = load(OUT/prefix/'preview.json') or {}
    legacy=case=='legacy'
    published=OUT/prefix if legacy else OUT/prefix/'published'
    receipt=load(OUT/prefix/('completion.json' if legacy else 'receipt.json')) or {}
    job=load_job(OUT/prefix/'job.json') or {}
    # Annual execution and its later HTTP/method acceptance are independent
    # stages. A failed acceptance receipt must not pretend that no PDF or
    # completed solver output exists, nor may job complete imply E2E PASS.
    job_failed=job.get('status')=='failed'
    job_error=str(job.get('error') or receipt.get('error') or 'Běh nedokončil výpočet.')
    replay=load(OUT/prefix/('replay.stdout.json' if legacy else 'fresh-replay.json')) or {}
    readiness=load(published/'pipeline-readiness.json') or {}
    manifest=load(published/'manifest.json') or {}
    pdf=published/'penb.pdf';archive=published/'replay.zip'
    expected_cases=set(contract.get('expected_cases',[])) if not legacy else {
        'actual','reference','reference_requirement','recommended_package','recommended_package_reference','recommended_package_reference_requirement'}
    cases = replay.get('cases', [])
    source_ok = (contract.get('expected_implementation_sha256') == expected
        and preview.get('implementation_sha256') == expected
        and preview.get('ready_to_calculate') is True and not preview.get('blockers'))
    legacy_checks=load_rows(OUT/prefix/'checks.json') if legacy else []
    if legacy:
        recorded=load(OUT/prefix/'backend-freeze.json') or {}
        spec=RUNTIMES[cohort]
        frozen=(load(OUT/spec['directory']/spec['freeze']) or {}).get('files',{})
        code_ok=bool(frozen) and {n:v for n,v in recorded.items() if n.startswith('backend/')}=={'backend/'+n:v for n,v in frozen.items()}
        source_ok=(code_ok and preview.get('implementation_sha256')==expected and preview.get('ready_to_calculate') is True
            and not preview.get('blockers') and any(r.get('id')=='source_configuration_exact' and r.get('passed') is True for r in legacy_checks))
    pdf_ok = (pdf_header(pdf) and manifest.get('implementation_sha256')==expected
        and isinstance(manifest.get('files'),dict) and manifest['files'].get('penb.pdf')==sha(pdf))
    method = readiness.get('method_review', {})
    document_ok = (pdf_ok and readiness.get('can_generate_complete_unsigned_penb') is True
        and not readiness.get('blockers') and method.get('can_generate_complete_unsigned_penb') is True
        and method.get('used_method_chain_and_document_complete') is True and not method.get('blockers')
        and readiness.get('document_contract', {}).get('current_template_verified') is True
        and readiness.get('rendered_current_template_verified') is True
        and readiness.get('current_template_pdf_sha256') == sha(pdf))
    archive_ok = (archive.is_file() and manifest.get('implementation_sha256') == expected
        and isinstance(manifest.get('files'), dict) and manifest['files'].get('penb.pdf') == (sha(pdf) if pdf_ok else None)
        and (legacy or receipt.get('replay_archive_sha256') == sha(archive)) and archive_matches_manifest(archive,manifest))
    replay_ok = (archive_ok and all(replay.get(k) is True for k in REPLAY_FLAGS)
        and replay.get('can_issue') is False and replay.get('archive_sha256') == sha(archive)
        and isinstance(cases, list) and bool(expected_cases) and expected_cases <= set(cases)
        and replay.get('case_hours_checked') == 8760*len(cases)
        and type(replay.get('scalar_values_checked')) is int and replay['scalar_values_checked'] > 0)
    receipt_ok = (receipt.get('status') == 'passed' and receipt.get('e2e_complete') is True
        and receipt.get('test_mode') is False and receipt.get('live_http_verified') is True
        and receipt.get('fresh_replay_performed') is True and receipt.get('contract_checks_passed') is True
        and receipt.get('can_issue') is False
        and receipt.get('contract_sha256') == (sha(OUT/prefix/'frozen/contract.json') if contract else None))
    if legacy:
        required={'source_configuration_exact','pipeline_preview_ready','all_hour_replay_reproduced',
            'sources_stable_during_worker','sources_stable_after_replay','protocol_case_method_status_consistent','no_issuance_claim'}
        receipt_ok=(receipt.get('source_to_PDF_and_hourly_replay_passed') is True
            and receipt.get('can_generate_complete_unsigned_penb') is True and not receipt.get('blockers')
            and receipt.get('can_issue') is False and pdf_ok and receipt.get('PDF_sha256')==sha(pdf)
            and type(receipt.get('checks')) is int and receipt['checks']==receipt.get('passed')==len(legacy_checks)
            and required<={r.get('id') for r in legacy_checks if r.get('passed') is True}
            and bool(receipt.get('native_calls')) and all(r.get('completed') is True for r in receipt['native_calls']))
    qa=qa_review(case,preview,receipt,cohort=cohort,expected=expected)
    semantic=next(r for r in (method_gates or open_method_gates())
        if r['id']=='active_AHU_statutory_H_need_semantics')
    stages = dict(
        source_preview=state(source_ok, bool(preview), 'Čeká se na připravený zdrojový preview.', 'Preview není svázán s runtime002 nebo obsahuje blokátory.'),
        annual_job=dict(status='failed' if job_failed else 'pass' if job.get('status')=='complete' else 'pending',
            reason=job_error if job_failed else '' if job.get('status')=='complete' else 'Roční úloha dosud nemá dokončený výsledek.',
            evidence=evidence(prefix+'/job.json')),
        live_http=state(receipt_ok, bool(receipt), 'HTTP průchod ještě nemá závěrečný přejímací doklad.', 'HTTP přejímka není dokončená nebo skončila bez potvrzení celého průchodu.'),
        recorded_document_checks=state(document_ok, bool(readiness), 'Čeká se na uloženou formální a obsahovou kontrolu dokumentu.', 'Uložený výstup nesplňuje ani zaznamenanou dokumentovou přejímku.'),
        unsigned_document=dict(status='pending',reason='Kompletní aktuální průchod PENB dosud není přijat: '+semantic['reason'],evidence=semantic['evidence']),
        H_need_semantics=dict(status=semantic['status'],reason=semantic['reason'],evidence=semantic['evidence']),
        published_PDF=state(pdf_ok, pdf.is_file() and bool(manifest), 'Klientské PDF a jeho manifest dosud nebyly úplně publikovány.', 'Publikované PDF neodpovídá platnému souboru a aktuálnímu manifestu.'),
        replay_archive=state(archive_ok, archive.is_file(), 'Replay archiv dosud nebyl publikován a svázán s výsledkem.', 'Archiv, manifest nebo jeho otisk neodpovídá aktuálnímu průchodu.'),
        fresh_replay=state(replay_ok, bool(replay), 'Čeká se na čerstvý replay všech případů a hodin.', 'Replay nedoložil všechny požadované původní zdroje, výsledky a hodiny.'),
        PDF_QA=qa)
    receipt_failed=receipt.get('status')=='failed'
    if receipt_failed:
        stages['live_http']=dict(status='failed',
            reason='Uložená přejímka HTTP průchodu selhala: '+str(receipt.get('error') or 'bez popisu chyby'),
            evidence=evidence(f'{prefix}/receipt.json'))
    if not contract and not legacy and not job_failed:
        stages['source_preview']=dict(status='pending',reason='Zdrojový preview může být připravený, ale finální přejímací kontrakt této kohorty zatím není doložen.')
    if case=='legacy':
        stages['H_need_semantics']=dict(status='not_applicable',reason='Původní legacy případ nepoužívá aktivní AHU ani nový M2/M5 aplikační sidecar.')
    if job_failed:
        for key in ('live_http','recorded_document_checks','unsigned_document','published_PDF','replay_archive','fresh_replay','PDF_QA'):
            if stages[key]['status'] in {'pending','blocked'}:
                stages[key]=dict(status='blocked',reason='Roční úloha skončila chybou „'+job_error+'“; tento krok nebyl dokončen a žádný PDF/replay PASS se nepřijímá.',
                    evidence=stages[key].get('evidence'))
        stages['PDF_QA'].update(review_not_performed=True,blocking_origin='annual_export_failure',
            reason='Vizuální ani obsahová přejímka PDF neproběhla, protože roční úloha selhala před exportem a PDF nevzniklo; nejde o zjištěnou chybu rozvržení stránek.')
    operational_passed=source_ok and receipt_ok and document_ok and archive_ok and replay_ok and qa['status']=='pass'
    semantic_current=case_semantics_review(prefix,manifest,replay_ok,expected,legacy=case=='legacy') if cohort in RUNTIMES else dict(status='blocked',reason='Historický runtime002 nevydává přejímku nové v3 metody.')
    stages['current_method_result_binding']=semantic_current
    stages['unsigned_document']=dict(status='pass' if document_ok and semantic_current['status']=='pass' else 'blocked' if semantic_current['status']=='blocked' else 'pending',reason=semantic_current['reason'])
    passed=operational_passed and semantic_current['status']=='pass'
    blocked = any(v['status'] in {'blocked','failed'} for v in stages.values())
    publication_prefix=prefix if legacy else prefix+'/published'
    files=[evidence(f'{publication_prefix}/{name}') for name in ('penb.pdf','calculation-annex.pdf','replay.zip','pipeline-readiness.json','manifest.json')]
    return dict(id=case, label='Aktivní VZT + kogenerace + TV' if case=='joint' else 'Původní legacy009 bez aktivní VZT/CHP' if case=='legacy' else 'Aktivní VZT + původní plynové H/TV',
        cohort=cohort,case_id=contract.get('case_id'), status='failed' if job_failed or receipt_failed else 'pass' if passed else 'blocked' if blocked else 'pending',
        scope='Původní zdrojově vázaná legacy009 větev: skutečnost, dvě reference a přepočtený soubor opatření.' if case=='legacy' else 'Zdrojově zadaný syntetický jednozónový suchý případ s vytápěním a dvěma referenčními rolemi.',
        implementation_sha256=preview.get('implementation_sha256') if legacy else contract.get('expected_implementation_sha256'), stages=stages,
        expected_implementation_sha256=expected,observed_preview_implementation_sha256=preview.get('implementation_sha256'),
        operational_HTTP_replay_PDF_chain_verified=operational_passed,
        statutory_document_completion_accepted=passed,
        recorded_method_blockers=readiness.get('blockers',[]),
        job_status=job.get('status'),job_error=job_error if job_failed else None,
        published_PDF_present=pdf.is_file(),published_replay_present=archive.is_file(),
        expected_cases=sorted(expected_cases), replay_cases=cases, case_hours_checked=replay.get('case_hours_checked'),
        scalar_values_checked=replay.get('scalar_values_checked'),
        replay_files_verified=replay.get('files_verified'),active_fixed_points_verified=replay.get('active_fixed_points_verified'),
        recorded_receipt_status=receipt.get('status'),recorded_receipt_error=receipt.get('error'),
        worker_native_calls_completed=(sum(r.get('completed') is True for r in receipt.get('native_calls',[]))
            if legacy and isinstance(receipt.get('native_calls'),list) else None),
        live_receipt=evidence(f'{prefix}/'+('completion.json' if legacy else 'receipt.json')),fresh_replay_evidence=evidence(f'{prefix}/'+('replay.stdout.json' if legacy else 'fresh-replay.json')),
        published_files=[v for v in files if v], whole_vendor_parity_claimed=False, can_issue=False)


def joint_diagnostic_replay_review():
    """A reproducible incomplete draft is still an incomplete draft.

    This separately requested replay never replaces the failed original HTTP
    receipt and is excluded from accepted-cohort totals.
    """
    prefix='intake-e2e/v5-joint-diagnostic-replay001'
    replay=load(OUT/prefix/'replay.stdout.json') or {}
    original='intake-e2e/v5-live-joint001'
    manifest=load(OUT/original/'published/manifest.json') or {}
    readiness=load(OUT/original/'published/pipeline-readiness.json') or {}
    receipt=load(OUT/original/'receipt.json') or {}
    contract=load(OUT/original/'frozen/contract.json') or {}
    archive=OUT/original/'published/replay.zip'
    cases=replay.get('cases',[])
    expected_cases=contract.get('expected_cases',[])
    archived_files=manifest.get('files')
    archived_cases=([name.removesuffix('-physical-input.json.gz') for name in archived_files
        if name.endswith('-physical-input.json.gz')] if isinstance(archived_files,dict) else [])
    physical_flags=[k for k in REPLAY_FLAGS if k!='can_generate_complete_unsigned_penb']
    checks=dict(
        original_V5_manifest=manifest.get('implementation_sha256')==EXPECTED_IMPLEMENTATION,
        archive_hash=(archive.is_file() and replay.get('archive_sha256')==sha(archive)),
        archive_manifest=(archive.is_file() and archive_matches_manifest(archive,manifest)),
        original_failed_receipt_preserved=receipt.get('status')=='failed' and receipt.get('e2e_complete') is False,
        original_draft_not_promoted=readiness.get('can_generate_complete_unsigned_penb') is False,
        replay_retains_incomplete_draft=replay.get('can_generate_complete_unsigned_penb') is False,
        all_physical_replay_flags=all(replay.get(k) is True for k in physical_flags),
        contract_minimum_cases=(isinstance(cases,list) and all(isinstance(v,str) for v in cases)
            and isinstance(expected_cases,list) and all(isinstance(v,str) for v in expected_cases)
            and bool(expected_cases) and set(expected_cases)<=set(cases)),
        exact_archived_cases=(isinstance(cases,list) and all(isinstance(v,str) for v in cases) and bool(archived_cases)
            and sorted(cases)==sorted(archived_cases)),
        exact_hour_count=isinstance(cases,list) and replay.get('case_hours_checked')==8760*len(cases),
        positive_scalar_count=type(replay.get('scalar_values_checked')) is int and replay['scalar_values_checked']>0,
        cannot_issue=replay.get('can_issue') is False)
    verified=bool(replay) and all(checks.values())
    return dict(status='physical_reproduction_pass' if verified else 'failed' if replay else 'pending',
        reason=('Čerstvý replay reprodukoval fyziku a shodný neúplný draft; původní selhanou přejímku ani neuzavřenou část H neopravuje.'
            if verified else 'Čeká se na samostatný fyzikální replay neúplného joint draftu.' if not replay
            else 'Diagnostický replay nedoložil všechny původní zdroje, výsledky a zachování neúplného stavu.'),
        checks=checks,replay_cases=cases,case_hours_checked=replay.get('case_hours_checked'),
        scalar_values_checked=replay.get('scalar_values_checked'),
        replay_files_verified=replay.get('files_verified'),
        active_fixed_points_verified=replay.get('active_fixed_points_verified'),
        evidence=evidence(prefix+'/replay.stdout.json'),
        complete_unsigned_PENB_accepted=False,original_HTTP_receipt_replaced=False,
        included_in_accepted_cohort_totals=False,whole_vendor_parity_claimed=False,can_issue=False)


def vendor_review():
    original = load(OUT/'vendor/three-way-comparison044.json') or {}
    actual = load(OUT/'vendor/SC1R3-harmonized-thermal046/causal-comparison.json') or {}
    lighting = load(OUT/'vendor/lighting-source-addendum048.json') or {}
    light_source=load(OUT/'vendor/deksoft/lighting-readback047/receipt.json') or {}
    lt = load(OUT/'vendor/energie-only/LT-source-light-049/causal-comparison.json') or {}
    reference = load(OUT/'vendor/DEK-reference-harmonized050/causal-comparison.json') or {}
    numbers = original.get('numerical_comparison', {})
    heat = numbers.get('actual_heating_need_kwh', {})
    threshold = numbers.get('predeclared_actual_heating_target', {})
    original_evidence=evidence('vendor/three-way-comparison044.json')
    original_preserved=bool(original_evidence and original_evidence['sha256']==ORIGINAL_044_SHA256)
    original_rows = []
    for vendor, key in [('DEKSOFT', 'DEK'), ('Energie LT', 'LT')]:
        delta = heat.get(key+'_minus_own')
        okay = finite(delta) and abs(delta) <= threshold.get('absolute_kwh', 3.)
        original_rows.append(dict(vendor=vendor, difference_kwh=delta,
            status=('pass' if okay else 'fail') if original_preserved and finite(delta) else 'blocked' if original else 'pending',
            absolute_limit_kwh=threshold.get('absolute_kwh', 3.),
            original_case_not_replaced=True))
    return dict(original_3kWh=dict(rows=original_rows, evidence=original_evidence,
            source_sha256_unchanged=original_preserved,
            same_inputs_accepted=original.get('scope', {}).get('all_inputs_same_accepted') is True,
            note='Původní předem stanovený limit se nemění; následná harmonizace jiné diagnostické varianty tento výsledek nepřepisuje.'),
        DEK_actual=dict(status='conditional' if actual else 'pending',
            heating=actual.get('actual_heating_need_kwh', {}), hourly=actual.get('all8760_output_comparison', {}).get('power_w', {}),
            decomposition=actual.get('signed_decomposition_kwh', {}),
            lighting_source_confirmed=lighting.get('status_transition', {}).get('lighting_convective_source_gap_now_closed_for_identified_clone_lineage') is True,
            lighting_source_parameters={key:light_source.get(key) for key in ('FDS','FDC','FD','radiant_fraction','lighting_efficiency')},
            evidence=[v for v in (evidence('vendor/SC1R3-harmonized-thermal046/causal-comparison.json'),
                evidence('vendor/deksoft/lighting-readback047/receipt.json'), evidence('vendor/lighting-source-addendum048.json')) if v],
            note='Přesný replay actual 8760 hodin po explicitní harmonizaci Cvol a světelných zisků; produkční normový výchozí parametr se nezměnil.'),
        DEK_reference=dict(status='conditional' if reference else 'pending',
            heating=reference.get('reference_heating_need_kwh', {}), hourly=reference.get('all8760_output_comparison', {}).get('power_w', {}),
            decomposition=reference.get('signed_decomposition_kwh', {}),
            evidence=evidence('vendor/DEK-reference-harmonized050/causal-comparison.json'),
            note='Podmíněný známý klasifikační případ s convective podílem 0,4; samostatný druhý requirement solve neproběhl.'),
        Energie_LT=dict(status='conditional' if lt else 'pending', heating=lt.get('actual_heating_need_kwh', {}),
            remaining=lt.get('remaining_residual', {}), scoring=lt.get('scoring', {}),
            evidence=evidence('vendor/energie-only/LT-source-light-049/causal-comparison.json'),
            note='Změna doloženého pL vysvětluje většinu původní odchylky; zbývající příčina 0,3806 kWh není prokázaná a nejde o nezávislý holdout.'),
        accounting=dict(status='not_reconciled',
            delivered= numbers.get('delivered_indices_not_equivalent_definitions', {}),
            primary=numbers.get('primary_PE_B_kwh', {}),
            evidence=[v for v in (evidence('vendor/three-way-comparison044.json'),
                evidence('acceptance/CZ-CHP-statutory-index-algebra-review003.json')) if v],
            note='Dodaný národní službový index, fyzický dovoz a účty primární energie jsou různé hranice; samotné podobné roční číslo nedokazuje shodné PENB.'),
        comparison_case_differs_from_v2_intake=True, whole_PENB_parity_accepted=False)


def plugin_review():
    smoke=load(OUT/'acceptance/installed-plugin109-stdio-smoke001.json') or {}
    installed=Path.home()/'.codex/plugins/cache/rebuild-local-dev/rebuild-assistant/0.8.109'
    manifest=load(installed/'package-manifest.json') or {}
    install=load(OUT/'acceptance/installed-plugin109-receipt.json') or {}
    lint=load(OUT/'acceptance/plugin109-lint001.json') or {}
    packaged=ROOT/'artifacts/rebuild-assistant-0.8.109.zip'
    needed={'get_penb_pipeline_schema','prepare_penb_active_inputs','preview_penb_pipeline','run_penb_pipeline'}
    package_ok=(manifest.get('version')=='0.8.109' and bool(manifest.get('files'))
        and all((installed/n).is_file() and (installed/n).resolve().is_relative_to(installed.resolve())
            and sha(installed/n)==v for n,v in manifest.get('files',{}).items()))
    okay=(package_ok and smoke.get('passed') is True and smoke.get('installed_version')=='0.8.109'
        and smoke.get('mode')=='actual_installed_stdio_server_readonly_schema_call'
        and smoke.get('backend_mutated') is False and smoke.get('annual_solver_run') is False
        and needed<=set(smoke.get('required_tools',[])) and lint.get('passed') is True
        and lint.get('regression_cases')==47 and install.get('version')=='0.8.109'
        and packaged.is_file() and sha(packaged)==install.get('sha256'))
    return dict(status='pass' if okay else 'pending',version='0.8.109',registered_tools=smoke.get('registered_tool_count'),
        required_tools=sorted(needed),package_manifest_verified=package_ok,package_files=len(manifest.get('files',{})),
        process_tests=install.get('process_tests'),lint_cases=lint.get('regression_cases'),
        lint_behaviour_measurement_claimed=False,current_chat_registry_refresh_verified=False,annual_E2E_proved_by_smoke=False,
        note='Ověřeny soubory skutečné instalace0.8.109 a nový čtecí stdio proces; není tím prokázán další roční běh ani obnovení registru již otevřeného chatu.',
        evidence=[v for v in (evidence('acceptance/installed-plugin109-stdio-smoke001.json'),evidence('acceptance/plugin109-tests001.xml'),
            evidence('acceptance/plugin109-lint001.json'),evidence('acceptance/installed-plugin109-receipt.json')) if v])


def source_provenance():
    spec=RUNTIMES[CURRENT_COHORT];frozen=load(OUT/spec['directory']/spec['freeze']) or {};files=frozen.get('files',{})
    mappings=[('counterfactual20','ahu/counterfactual-analytic001/receipt.json','final_source_snapshot_sha256'),
        ('selected_M2_45','ahu-H-need-boundary051/implementation-freeze006.json','owned_source_files'),
        ('orchestration_fixture69','acceptance/completion-fixture-boundary-release016.json','changed_test_files'),
        ('legacy_source19','acceptance/legacy-preservation-audit001/activation-release010.json','permanent_test_sha256')]
    rows=[]
    for name,path,key in mappings:
        receipt=load(OUT/path) or {};raw=receipt.get(key,{})
        if isinstance(raw,list):
            declared={x.get('path',x.get('file','')):x.get('sha256') for x in raw if isinstance(x,dict)}
        else:declared=raw if isinstance(raw,dict) else {}
        if name in {'orchestration_fixture69','legacy_source19'}:
            declared={'tests/'+p:v for p,v in declared.items()}
        if name=='legacy_source19':
            # The19 recorded node IDs all belong to this one file; the same
            # release also observed an auxiliary scope test file, not run as
            # part of those19, so it is not attributed to this evidence.
            declared={p:v for p,v in declared.items() if p=='tests/test_penb_legacy_scope_preservation.py'}
        module_checks={p:dict(tested_sha256=v,current_frozen_sha256=files.get(Path(p).name),
            same_bytes=v==files.get(Path(p).name)) for p,v in declared.items() if str(p).startswith('backend/')}
        rows.append(dict(name=name,evidence=evidence(path),module_observations=module_checks,
            all_declared_backend_modules_identical_to_current_freeze=(all(x['same_bytes'] for x in module_checks.values()) if module_checks else None),
            test_source_observations={p:dict(tested_sha256=v,observed_now_sha256=sha(ROOT/p) if (ROOT/p).is_file() else None,
                same_bytes=(ROOT/p).is_file() and sha(ROOT/p)==v) for p,v in declared.items() if str(p).startswith('tests/')},
            scope='Původní zdrojový snapshot konkrétního komponentního testu; změněný soubor se neoznačuje za znovu otestovaný.'))
    return rows

def renderer_preflight_review():
    """Exact checkpoint preview rendering is separate from a pipeline result."""
    rows=[]
    for directory in sorted((OUT/'renderer-preflight').glob('v4-exact-*')):
        path=directory/'receipt.json';r=load(path)
        if not r:continue
        compatibility=r.get('input',{}).get('implementation_compatibility',{})
        changed=compatibility.get('changed_source_files',{})
        allowed={'penb_assessment_pdf.py'}
        projection=compatibility.get('document_projection_review') or {}
        projection_allowed=(compatibility.get('explicit_document_projection_substitution') is True and
            changed.get('penb_active_reporting.py')==dict(
                original_compute_sha256='7e1a36cfc2ca75ea9d2c47312f7052d81385c8bf841738b8971b48280c338389',
                current_report_sha256='594113c7f6413ac196279d29862940821c1cdf28ce0bcbf6aa786451bb9f8544') and
            projection.get('sha256')=='c0b722f5563d29fe87f11c3f886ffe4931675266756a0a4f19cdd97f123b2d1f')
        if projection_allowed:allowed.add('penb_active_reporting.py')
        rendered=r.get('renderers',{})
        pdfs_ok=bool(rendered) and all(v.get('status')=='rendered_and_rasterized' and
            Path(v.get('path','')).is_file() and sha(v['path'])==v.get('sha256') for v in rendered.values())
        render_ok=(r.get('preflight_success') is True and pdfs_ok and
            r.get('sources_before')==r.get('sources_after') and r.get('blocked_prohibited_calls')==[] and
            r.get('result_implementation_sha256')==RUNTIMES['v4']['implementation'] and
            compatibility.get('verified') is True and set(changed)<=allowed)
        qa_path=directory/'visual-review/receipt.json';q=load(qa_path)
        qa_bound=bool(q) and q.get('preflight_receipt_sha256')==sha(path) and all(
            q.get('pdfs',{}).get(k,{}).get('sha256')==v.get('sha256') and
            q.get('pdfs',{}).get(k,{}).get('page_count')==v.get('page_count') and
            q.get('pdfs',{}).get(k,{}).get('all_pages_visually_reviewed') is True for k,v in rendered.items())
        content_ok=render_ok and qa_bound and q.get('verified') is True and q.get('content_verified') is True
        rows.append(dict(id=directory.name,render_status='pass' if render_ok else 'failed',
            all_pages_content_status='pass' if content_ok else 'failed' if q and qa_bound else 'pending',
            original_compute_implementation_sha256=r.get('result_implementation_sha256'),
            current_renderer_sha256=r.get('sources_before',{}).get('penb_assessment_pdf.py'),
            current_document_projection_sha256=r.get('sources_before',{}).get('penb_active_reporting.py'),
            explicit_reviewed_document_projection_substitution=projection_allowed,
            pages={k:v.get('page_count') for k,v in rendered.items()},
            all_pages_visually_reviewed=qa_bound and q.get('all_pages_visually_reviewed') is True,
            findings=q.get('findings',[]) if qa_bound else [],source_questions=q.get('source_questions',[]) if qa_bound else [],
            source_data_valid_for_complete_PENB=q.get('source_data_valid_for_complete_PENB') if qa_bound else None,
            evidence=[evidence(str(path.relative_to(OUT))),evidence(str(qa_path.relative_to(OUT)))],
            whole_PENB_accepted=False,current_pipeline_job_repaired=False))
    return rows


def build_summary():
    runtime=runtime_review();tests=test_review();method_gates=open_method_gates()
    cases=[e2e_review(k,method_gates,cohort=CURRENT_COHORT) for k in ('joint','ahu','legacy')]
    historical_v4=[e2e_review(k,method_gates,cohort='v4') for k in ('joint','ahu','legacy')]
    historical_v3=[e2e_review(k,method_gates,cohort='v3') for k in ('joint','ahu','legacy')]
    historical_v2=[e2e_review(k,method_gates,cohort='v2') for k in ('joint','ahu')]
    history = []
    for name in ('live-joint001', 'live-joint002', 'live-joint-resume001', 'live-ahu001', 'live-ahu-resume001'):
        row = evidence('intake-e2e/'+name+'/receipt.json')
        if row:
            history.append(dict(name=name, status='interrupted_no_PASS', evidence=row,
                reason='Původní diagnostika v1 byla nahrazena zmrazenou verzí v2 a nedokládá dokončenou přejímku E2E.'))
    all_cases = runtime['status'] == 'pass' and all(c['status'] == 'pass' for c in cases)
    operational_all=runtime['status']=='pass' and all(c['operational_HTTP_replay_PDF_chain_verified'] for c in cases)
    active_done=all(c['status']=='pass' for c in cases if c['id']!='legacy')
    legacy_done=next(c for c in cases if c['id']=='legacy')['status']=='pass'
    method_gates[0]['current_view_and_matching_E_counterfactual_E2E_pending']=not active_done
    method_gates[0]['current_statutory_result_mapping_accepted']=active_done
    if not legacy_done and next(c for c in historical_v4 if c['id']=='legacy')['status']=='pass':
        method_gates[1].update(reason='Původní legacy oprava je prokázána kompletním průchodem v4/4e2c; nový v5/2dad má vlastní samostatnou regresi, replay a PDF přejímku.',
            historical_v4_legacy_fix_accepted=True,current_v5_legacy_regression_pending=True)
    if legacy_done:
        method_gates[1].update(status='pass',live_fix_or_legacy_E2E_accepted=True,
            reason='Oprava původní legacy větve má skutečný aktuální šestipřípadový zdrojový průchod, replay a přejímku obou PDF.',
            required_resolution='Tento vymezený legacy průchod je uzavřen; nerozšiřuje automaticky normové nebo vendor pokrytí.')
    return dict(version=VERSION,current_cohort=CURRENT_COHORT, generated_at_utc=datetime.now(timezone.utc).isoformat(),
        report_operation=dict(saved_evidence_read_only=True, solver_calls=0, database_mutations=0,
            vendor_UI_calls=0, private_norms_or_credentials_published=False),
        status='E2E_failed' if any(c['status']=='failed' for c in cases) else
            'scoped_E2E_all_three_verified' if all_cases else
            'operational_E2E_recorded_normative_completion_blocked' if operational_all else 'E2E_pending_or_blocked',
        runtime=runtime, tests=tests, e2e_cases=cases,
        fresh_replay_counts=dict(
            basis='Only independently bound fresh replay evidence whose stage is pass; repeated component test runs are excluded.',
            verified_cohorts=[c['id'] for c in cases if c['stages']['fresh_replay']['status']=='pass'],
            replay_case_instances=sum(len(c['replay_cases']) for c in cases if c['stages']['fresh_replay']['status']=='pass'),
            case_hours_checked=sum(c['case_hours_checked'] for c in cases if c['stages']['fresh_replay']['status']=='pass'),
            scalar_values_checked=sum(c['scalar_values_checked'] for c in cases if c['stages']['fresh_replay']['status']=='pass'),
            all_three_current_cohorts_verified=all(c['stages']['fresh_replay']['status']=='pass' for c in cases)),
        vendor=vendor_review(), plugin=plugin_review(),joint_diagnostic_replay=joint_diagnostic_replay_review(),
        renderer_preflights=renderer_preflight_review(),
        renderer_preflight_io=dict(encoded_and_expanded_input_cap_bytes=768*1024*1024,
            process_RSS_limited=False,full_preflights_must_run_sequentially=True,
            note='IO limit 768 MiB není limit paměti procesu: gzip se rozbaluje před kontrolou velikosti a nativní modely i renderer používají další kopie; oba úplné checkpointy se načítají a vykreslují sekvenčně.',
            evidence=evidence('acceptance/renderer-768MiB-io-release037.json')),
        historical_v2_failed_cases=historical_v2,historical_v3_cases=historical_v3,
        historical_v4_cases=historical_v4,historical_v4_runtime=runtime_review('v4'),
        historical_v3_runtime=runtime_review('v3'),component_source_provenance=source_provenance(),
        root43_source_provenance=dict(XML=evidence('acceptance/section-E-and-export-v3-002.xml'),
            context='Final43 prefreeze checks; no separate per-file test-run source manifest was supplied, so the XML is not treated as whole-runtime acceptance.'),
        historical_draft_test_failures=[dict(evidence=evidence(path),status='historical_diagnostic_not_PASS',reason=reason)
            for path,reason in [('ahu/counterfactual-analytic001/tests002.xml','Historical2 draft failures; final20-test003 source receipt remains separate.'),
                ('acceptance/section-E-and-export-v3-001.xml','Interrupted37PASS/28FAIL fixture boundary run; replaced by separately recorded corrected selected tests, never overwritten.')]],
        unused_runtime003_initial_freeze=dict(implementation_sha256='36ae325dc296210712ed57cc81d043321e57121afc7518d0e6d9998181bc6e11',
            status='unused_diagnostic_no_PASS',reason='CLI měl BLASenvNone, server čtyři hodnoty1; stejný source240, žádný annual před korekcí42d1.',
            evidence=evidence('runtime003/server-live-identity002.json')),
        historical_v1_diagnostics=history, scoped_E2E_all_three_cases_verified=all_cases,scoped_E2E_both_cases_verified=all_cases,
        operational_HTTP_replay_PDF_both_cases_verified=operational_all,
        open_method_gates=method_gates,normative_completion_blocked=not all_cases,
        limits=['Přejímka se vztahuje pouze k přesně popsaným zdrojům a případům; nevytváří univerzální rozsah PENB.',
            'Nové aktuální roční průchody pokrývají suchou aktivní VZT s ohřevem; kladné chlazení, odvlhčování ani zvlhčování nejsou těmito E2E případy přijaty.',
            'Neuzavřené společné referenční H/C, jiná kritéria či kladné CHP standby bez vlastního důkazu nejsou tímto přehledem přijaty.',
            'Nenulové přímé pokojové zisky AHU vyžadují samostatnou návaznost výkazu E.',
            'Harmonizované komponentní replaye nedokazují shodu dodané energie, primární energie a celého PENB obou komerčních programů.',
            'Explicitní system-specific M2 volba má samostatné zdrojové odůvodnění; kladná uložená readiness ani render neprokazují aktuální výsledkovou vazbu všech rolí a protějšku E bez zisků.',
            ('Vymezený původní neaktivní průchod má aktuální samostatnou přejímku; nejde o automatický důkaz všech starších zadání.' if legacy_done else
             'Zpětná kompatibilita původní neaktivní větve zůstává blokována do skutečné aktivace a přejímky samostatného preservation návrhu.'),
            'Výstupy jsou nepodepsané; autorizovaný ENEX import zůstává uživatelem odložené TODO.'],
        whole_PENB_parity_accepted=False, full_universal_normative_acceptance=False, can_issue=False)


def number(value):
    if not finite(value):
        return '—'
    if value and abs(value) < .001:
        return f'{value:.4g}'.replace('.', ',')
    return f'{value:,.6f}'.replace(',', '\u202f').replace('.', ',').rstrip('0').rstrip(',')


def badge(status):
    labels = {'pass':'OVĚŘENO', 'fail':'FAIL', 'failed':'FAIL', 'blocked':'BLOKOVÁNO',
        'not_applicable':'NEPOUŽITO',
        'pending':'ČEKÁ', 'conditional':'PODMÍNĚNÁ DIAGNOSTIKA', 'not_reconciled':'NESJEDNOCENO',
        'source_adjudicated_for_selected_method':'ZDROJOVĚ ROZHODNUTO · VYMEZENÁ METODA',
        'interrupted_no_PASS':'PŘERUŠENO · BEZ PASS'}
    return f'<span class="badge {escape(status)}">{escape(labels.get(status, status))}</span>'


def links(items):
    if isinstance(items, dict): items = [items]
    return ' · '.join(f'<a href="{escape(v["href"], quote=True)}">{escape(Path(v["path"]).name)}</a>'
        for v in items or [] if isinstance(v, dict) and v.get('href')) or 'Doklad zatím chybí'


def table(headers, rows):
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+escape(h)+'</th>' for h in headers)+\
        '</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+v+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def render(summary):
    r=summary['runtime'];t=summary['tests'];v=summary['vendor'];parts=[]
    failed=sum(c['status']=='failed' for c in summary['e2e_cases'])
    cohort=summary['current_cohort'].upper()
    title=(str(failed)+' aktuální průchody '+cohort+' selhaly; přejímka zůstává otevřená' if failed else
        'Tři vymezené průchody '+cohort+' mají vlastní dokončenou přejímku' if summary['scoped_E2E_all_three_cases_verified'] else
        'Zvolená hranice M2 je zdrojově rozhodnuta; tři nové průchody '+cohort+' čekají na přejímku')
    parts += [f'<h1>Aktivní VZT a kogenerace</h1><p class="lead">{escape(title)}.</p>',
        '<p>Generátor pouze čte uložené důkazy; nespouští výpočet, API, databázi ani komerční programy.</p>',
        '<div class="cards">'+f'<div><strong>{t["passed"]}</strong> zvolených unikátních komponentních / regresních případů<br><small>není to počet normových zkoušek ani přejímka celého PENB</small></div>'+
        f'<div><strong>{sum(c["operational_HTTP_replay_PDF_chain_verified"] for c in summary["e2e_cases"])}/3</strong> provozní HTTP / replay / PDF průchody<br><small>neznamená normově dokončený PENB</small></div>'+
        '<div><strong>Neuzavřena</strong> shoda celého PENB<br><small>DEKSOFT i Energie LT</small></div></div>',
        '<h2>Zmrazená implementace</h2><p>'+badge(r['status'])+' <code>'+escape(str(r['implementation_sha256']))+'</code></p>',
        '<p>'+escape(r['scope'])+' '+links(r['evidence'])+'</p>',
        '<h2>Metodická rozhodnutí a zbývající přejímka</h2>',
        table(['Bod','Stav','Co chybí / jak dokončit'],[[escape(g['id']),badge(g['status']),
            escape(g['reason'])+'<br>'+escape(g['required_resolution'])+'<br>'+links(g['evidence'])] for g in summary['open_method_gates']]),
        '<h2>Od podkladů po nepodepsaný PENB</h2>']
    stage_names={'source_preview':'Podklady a preview','annual_job':'Skutečný roční běh','live_http':'HTTP průchod','unsigned_document':'Normová úplnost nepodepsaného PENB',
        'current_method_result_binding':'Aktuální M2 / zdrojová / E výsledková vazba','recorded_document_checks':'Zaznamenaná obsahová / formální kontrola','H_need_semantics':'Národní hranice potřeby tepla',
        'published_PDF':'Publikované PDF','replay_archive':'Svázaný replay archiv','fresh_replay':'Čerstvý úplný replay','PDF_QA':'Vizuální a obsahová přejímka PDF'}
    for c in summary['e2e_cases']:
        parts += [f'<h3>{escape(c["label"])} {badge(c["status"])}</h3><p>{escape(c["scope"])}</p>',
            table(['Krok','Stav','Důvod / doklad'],[[escape(stage_names[k]),badge(s['status']),escape(s['reason'])+' '+links(s.get('evidence')) if s.get('evidence') else escape(s['reason'])] for k,s in c['stages'].items()]),
            '<p>'+links(c['published_files']+[v for v in (c['live_receipt'],c['fresh_replay_evidence']) if v])+'</p>']
        if c['recorded_method_blockers']:
            parts += [table(['Skutečný uložený blokátor','Důvod'],[
                [escape(str(row.get('id',''))),escape(str(row.get('reason','')))]
                for row in c['recorded_method_blockers'] if isinstance(row,dict)])]
    counts=summary['fresh_replay_counts']
    parts += ['<h3>Počet skutečně ověřených replay výsledků</h3>',
        table(['Případ','Replay případů','Hodin případů','Skalárních hodnot','Přejímka replay'],[
            [escape(c['label']),str(len(c['replay_cases'])) if c['replay_cases'] else '—',
             number(c['case_hours_checked']),number(c['scalar_values_checked']),badge(c['stages']['fresh_replay']['status'])]
            for c in summary['e2e_cases']]),
        '<p>Součet pouze přijatých čerstvých replayů: '+str(counts['replay_case_instances'])+' instancí případů, '+
        number(counts['case_hours_checked'])+' hodin případů a '+number(counts['scalar_values_checked'])+
        ' skalárních hodnot; nezahrnuje opakované komponentní testy.</p>']
    diag=summary['joint_diagnostic_replay']
    parts += ['<h3>Oddělený fyzikální replay neúplného joint draftu V5</h3>',
        '<p>'+badge(diag['status'])+' '+escape(diag['reason'])+' '+links(diag['evidence'])+'</p>',
        '<p>Hodin případů: '+number(diag['case_hours_checked'])+'; skalárních hodnot: '+number(diag['scalar_values_checked'])+
        '. Nezahrnuje se do počtu přijatých PENB průchodů a nemění původní HTTP přejímku.</p>']
    parts += ['<h2>Historické v2 – skutečně FAILED, beze změny</h2>',
        table(['Případ','Stav','Příčina','PDF / replay'],[[escape(c['label']),badge(c['status']),escape(c.get('job_error') or ''),str(c['published_PDF_present'])+' / '+str(c['published_replay_present'])] for c in summary['historical_v2_failed_cases']]),
        '<p>První runtime00336ae byl nepoužitý diagnostický otisk; opravený V3 byl freeze00242d1; V4 je samostatný4e2c a aktuální V5 má nový2dad včetně Pydantic runtime identity. '+links(summary['unused_runtime003_initial_freeze']['evidence'])+'</p>',
        '<h2>Historické V3 – vlastní42d1, žádný převod na V5 PASS</h2>',
        table(['Případ','Stav veV3','Příčina / rozsah','Samostatné doklady'],[[escape(c['label']),badge(c['status']),escape(c.get('job_error') or 'Vymezený legacy průchod se svým replayem a QA; není aktuálníV5.'),links(c['published_files'])] for c in summary['historical_v3_cases']]),
        '<h2>Historické V4 – vlastní4e2c a původní chyby, beze změny</h2>',
        table(['Případ','Stav veV4','Příčina / rozsah','Samostatné doklady'],[[escape(c['label']),badge(c['status']),escape(c.get('job_error') or 'Vymezený legacy průchod se svým replayem a QA; není aktuálníV5.'),links(c['published_files'])] for c in summary['historical_v4_cases']]),
        '<h2>Původní limit 3 kWh zůstává beze změny</h2>',
        '<p>'+escape(v['original_3kWh']['note'])+'</p>',
        table(['Program','Původní rozdíl proti nám [kWh]','Limit [kWh]','Výsledek'],
            [[escape(x['vendor']),number(x['difference_kwh']),number(x['absolute_limit_kwh']),badge(x['status'])] for x in v['original_3kWh']['rows']]),
        '<p>'+links(v['original_3kWh']['evidence'])+'</p>',
        '<h2>Co vysvětlují samostatné tepelné replaye</h2>']
    a=v['DEK_actual'];q=v['DEK_reference'];lt=v['Energie_LT']
    parts += [table(['Případ','Roční residual [kWh]','Největší hodinový rozdíl [W]','Rozsah'],[
        ['DEK actual',number(a['heating'].get('new_minus_fresh_native')),number(a['hourly'].get('max_absolute_difference')),badge(a['status'])],
        ['DEK reference – klasifikace',number(q['heating'].get('new_minus_native')),number(q['hourly'].get('max_absolute_difference')),badge(q['status'])],
        ['Energie LT – doložený pL',number(lt['heating'].get('native_minus_pL_harmonized')),'—',badge(lt['status'])]])]
    for key in ('DEK_actual','DEK_reference','Energie_LT'):
        x=v[key];parts.append('<p>'+escape(x['note'])+' '+links(x['evidence'])+'</p>')
    lp=a['lighting_source_parameters']
    parts += ['<p>Doložené DEK vstupy světla: FDS '+number(lp.get('FDS'))+', FDC '+number(lp.get('FDC'))+
        ', FD '+number(lp.get('FD'))+', sálavý podíl '+number(lp.get('radiant_fraction'))+'. Samostatné FDS/FDC byly přečtené ze zdrojového formuláře.</p>']
    parts += ['<p>DEK actual rozklad: Cvol '+number(a['decomposition'].get('Cvol_change_existing_isolated_witness'))+
        ' kWh + osvětlení '+number(a['decomposition'].get('current_lighting_gain_change_on_point33_context'))+' kWh.</p>',
        '<p>DEK reference rozklad: Cvol '+number(q['decomposition'].get('Cvol_existing_isolated_reference_witness'))+
        ' kWh + osvětlení '+number(q['decomposition'].get('reference_light_gain_change_on_point33_context'))+' kWh.</p>',
        '<p class="notice">Tato SC1R3 diagnostika používá jiný případ než nové průchody VZT/CHP; přesná tepelná reprodukce sama neuzavírá normovou volbu Cvol, druhou referenci ani celý PENB.</p>',
        '<h2>Dodaná a primární energie</h2><p>'+badge(v['accounting']['status'])+' '+escape(v['accounting']['note'])+'</p>']
    d=v['accounting']['delivered'];pe=v['accounting']['primary']
    parts += [table(['Historický SC1R3 ukazatel','Hodnota [kWh]'],[
        ['Náš zvolený národní DEL s aW=1/3',number(d.get('own_selected_allocation_aW_one_third'))],
        ['LT – veškeré palivo + hrubá EPB elektřina',number(d.get('LT_allfuel_plus_gross_EPB_electricity'))],
        ['DEK – pozorované palivo + zbytkový grid',number(d.get('DEK_observed_allfuel_plus_residual_grid'))],
        ['LT primární energie z konečné RTF tabulky',number(pe.get('LT_final_RTF_carrier_table_reconstruction'))],
        ['LT raw hodinové CSV – jiný ukazatel',number(pe.get('LT_raw_hourly_CSV_not_equivalent_metric'))]]),
        '<p>'+links(v['accounting']['evidence'])+'</p>', '<h2>Testy a opakovatelnost</h2>',
        '<p>'+escape(t['deduplication'])+' Souhrn a konkrétní IDs: <a href="verification-summary.json">verification-summary.json</a>.</p>',
        table(['Soubor testů','Unikátní případy','PASS','FAIL / skipped'],[[escape(k),str(n['total']),str(n['passed']),str(n['failed'])+' / '+str(n['skipped'])] for k,n in sorted(t['by_file'].items())]),
        '<details><summary>Finální XML doklady a jejich stav</summary>'+table(['Doklad','Zaznamenaných případů','Stav'],[[links(x['evidence']),str(x['test_cases']),badge(x['status'])] for x in t['reports']])+'</details>']
    parts += ['<h2>Zdrojové verze komponentních důkazů</h2>']
    for item in summary['component_source_provenance']:
        parts += ['<h3>'+escape(item['name'])+'</h3><p>'+escape(item['scope'])+' '+links(item['evidence'])+'</p>',
            table(['Soubor','Testovaný otisk','Současný freeze / pozorování','Shodné bajty'],[[escape(k),escape(str(v['tested_sha256'])),escape(str(v['current_frozen_sha256'])),str(v['same_bytes'])] for k,v in item['module_observations'].items()]+
                [[escape(k),escape(str(v['tested_sha256'])),escape(str(v['observed_now_sha256'])),str(v['same_bytes'])] for k,v in item['test_source_observations'].items()])]
    parts += ['<p>'+escape(summary['root43_source_provenance']['context'])+' '+links(summary['root43_source_provenance']['XML'])+'</p>',
        '<details><summary>Zachované historické chyby draftů</summary>'+table(['Doklad','Stav','Výklad'],[[links(x['evidence']),badge(x['status']),escape(x['reason'])] for x in summary['historical_draft_test_failures']])+'</details>']
    plugin=summary['plugin']
    parts += ['<h2>Instalovaný plugin</h2><p>'+badge(plugin['status'])+' Verze '+escape(str(plugin['version']))+
        ', '+escape(str(plugin['registered_tools']))+' registrovaných nástrojů, '+escape(str(plugin['process_tests']))+' procesních testů.</p>',
        '<p>'+escape(plugin['note'])+' '+links(plugin['evidence'])+'</p>',
        '<h2>Oddělené úplné rendererové preflighty</h2>',
        '<p>Jde o přesné původní checkpointy s oddělenými výslovnými oprávněními pro PDF a konkrétní auditovaný dokumentový mapper; výpočetní zdroje se nezaměňují. Tyto náhledy neopravují původní selhané joby a nejsou novým průchodem PENB.</p>',
        table(['Případ','Render obou PDF','Věrnost zdroj → všechny strany','Strany','Známé vady vstupu','Doklady'],[[escape(x['id']),badge(x['render_status']),badge(x['all_pages_content_status']),escape(str(x['pages'])),str(len(x['source_questions'])),links(x['evidence'])] for x in summary['renderer_preflights']]),
        ''.join('<p class="notice">'+escape(x['id'])+': '+escape(str(item.get('description','')))+' Přesný náhled takovou vadu podkladů neopravuje ani nepřijímá celý původní PENB.</p>' for x in summary['renderer_preflights'] for item in x['source_questions']),
        '<h2>IO a paměť rendererového preflightu</h2><p>'+escape(summary['renderer_preflight_io']['note'])+' '+links(summary['renderer_preflight_io']['evidence'])+'</p>',
        '<h2>Omezení závěru</h2><ul>'+''.join('<li>'+escape(s)+'</li>' for s in summary['limits'])+'</ul>',
        '<details><summary>Historické diagnostiky v1 – přerušeno, bez E2E PASS</summary>'+table(['Diagnostika','Stav','Doklad'],[[escape(x['name']),badge(x['status']),links(x['evidence'])] for x in summary['historical_v1_diagnostics']])+'</details>',
        '<footer>Vytvořeno '+escape(summary['generated_at_utc'])+' · výstup bez soukromých norem a přihlašovacích údajů.</footer>']
    return '<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Aktivní VZT a CHP – přejímka</title><style>'+\
        'body{font:16px/1.55 system-ui,sans-serif;color:#172534;background:#f4f7fa;margin:0}main{max-width:1180px;margin:auto;padding:36px 24px}h1{font-size:34px;margin:0}h2{margin-top:36px}h3{margin-top:24px}.lead{font-size:21px}.cards{display:flex;gap:16px;flex-wrap:wrap;margin:24px 0}.cards>div{flex:1;min-width:220px;background:white;border:1px solid #d6e0e8;border-radius:12px;padding:20px}.cards strong{display:block;font-size:28px}small{color:#526577}.badge{display:inline-block;padding:2px 9px;border-radius:6px;background:#e8edf2;font-size:12px;font-weight:700}.pass{background:#d8eee3;color:#13502d}.fail,.failed,.blocked{background:#fbe0dd;color:#85291f}.pending,.conditional,.not_reconciled{background:#fff0c7;color:#755100}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;background:white;margin:12px 0}th,td{border:1px solid #d6e0e8;padding:10px;text-align:left;vertical-align:top}th{background:#eaf0f5}a{color:#075a9b;overflow-wrap:anywhere}code{overflow-wrap:anywhere;font-size:12px}.notice{border-left:4px solid #d7a125;padding:12px 16px;background:#fff6db}details{margin:20px 0}footer{margin-top:36px;border-top:1px solid #ccd8e2;padding-top:16px;font-size:12px;color:#526577}</style><main>'+''.join(parts)+'</main></html>'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-write', action='store_true', help='Read and validate saved evidence without writing either report.')
    args=parser.parse_args();summary=build_summary();html=render(summary)
    if not args.no_write:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT/'verification-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        (OUT/'index.html').write_text(html, encoding='utf-8')
    print(json.dumps(dict(status=summary['status'], unique_tests=summary['tests']['unique_total'],
        test_failures=summary['tests']['failed'], runtime=summary['runtime']['status'],
        e2e={c['id']:c['status'] for c in summary['e2e_cases']}, whole_PENB_parity_accepted=False,
        wrote_reports=not args.no_write), ensure_ascii=False))


if __name__ == '__main__':
    main()
