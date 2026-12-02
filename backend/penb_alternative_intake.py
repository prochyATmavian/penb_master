"""Register and inspect source-owned H designs, without calculating a year.

Raw source integrity, documentary transfer, physical-method acceptance and a
technical conclusion are distinct. This H1 intake grants none of the latter.
"""
from copy import deepcopy
import hashlib
from pathlib import Path

from . import source_data, store, penb_measures_proposals as measures
from . import penb_alternative_models as models
from .penb_alternative_models import Request, PreviewRequest, Study, FAMILIES
from . import penb_alternative_registry as providers

VERSION = 'source-bound-H-alternatives-intake-v1'
REGISTRY = 'alternative_source_studies'
ENDPOINT = '/api/projects/{project_id}/penb/alternative-studies'

def _source_hashes():
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(Path(__file__).parent.glob('*.py'))}


PROCESS_SOURCE_HASHES = _source_hashes()


def _implementation_sources():
    current = _source_hashes()
    if current != PROCESS_SOURCE_HASHES:
        raise ValueError('Zdroj H1 se od načtení procesu změnil; před příjmem nebo náhledem restartujte server.')
    return current


def canonical(value):
    return measures.canonical(value)


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def target(ident):
    return '/penb/' + REGISTRY + '/' + ident


def schema():
    from .penb_chp_alternative import CHPInstallationDesign
    _implementation_sources()
    return dict(version=VERSION, registration=Request.model_json_schema(),
        preview=PreviewRequest.model_json_schema(), providers=providers.catalogue(),
        provider_designs={'chp_installation_v1': CHPInstallationDesign.model_json_schema()},
        endpoints=dict(schema='/api/penb/alternative-studies/schema', register=ENDPOINT,
            preview=ENDPOINT+'/preview'),
        policy=dict(source_fact_created=False, annual_calculation_performed=False,
            accepts_annual_savings_or_primary_energy_targets=False,
            registration_is_not_source_or_method_acceptance=True,
            unknown_or_missing_provider_is_not_technical_infeasibility=True,
            generic_annual_runner_implemented=False, can_issue=False),
        next_step='Record the returned FULL Study as one current documented/use/whole_building Fact and review its genuine source pages. Preview separately rechecks all current sources; it does not run an annual case.')


def _revision(document, expected):
    if document.revision != expected:
        raise ValueError('Konflikt revizí: načtěte aktuální projekt před příjmem alternativ H.')


def _basis_hashes(study):
    hashes = {study.source_basis.sha256}
    for candidate in study.candidates:
        hashes.add(candidate.source_basis.sha256)
        hashes.update(ref.asset_sha256 for ref in candidate.technical.source_refs)
        if candidate.design:
            hashes.add(candidate.design.source_ref.asset_sha256)
        if candidate.economics:
            hashes.add(candidate.economics.source_basis.sha256)
            for tariff in candidate.economics.tariffs:
                hashes.add(tariff.source_basis.sha256)
                for detail in (tariff.hourly_tariff, tariff.fixed_supply_charges):
                    if detail is not None:
                        hashes.add(detail.source_basis.sha256)
            if candidate.economics.district_comparison_design_ref:
                hashes.add(candidate.economics.district_comparison_design_ref.asset_sha256)
    return hashes


def _originals(document, hashes):
    # Existing source reader enforces original/non-generated assets and safe
    # resolved project/asset/filename paths, and hashes actual bytes afresh.
    return {sha: measures._original_sources(document, sha) for sha in sorted(hashes)}


def record(project_id, request: Request):
    _implementation_sources()
    request = Request.model_validate(request.model_dump(mode='python'))
    document = store.get(project_id); _revision(document, request.revision)
    study = request.study; value = study.model_dump(mode='json')
    original = _originals(document, _basis_hashes(study))
    penb = deepcopy(document.penb or {}); registry = penb.get(REGISTRY, {})
    if not isinstance(registry, dict):
        raise ValueError('The alternative-study registry is not an object; preserve its history.')
    existed = study.id in registry
    if existed and canonical(registry[study.id]) != canonical(value):
        raise ValueError('This study ID has a different full body; preserve it and use a new ID.')
    _implementation_sources()
    if not existed:
        registry = deepcopy(registry); registry[study.id] = value; penb[REGISTRY] = registry
        draft = document.model_copy(deep=True); draft.penb = penb
        document = store.save(draft, expected=request.revision, actor='penb-alternative-study',
            description='PENB · registrace zdrojových návrhů alternativ H · bez výpočtu nebo přejímky')
    else:
        current = store.get(project_id); _revision(current, request.revision); document = current
    return dict(version=VERSION, project_id=document.id, revision=document.revision,
        study_id=study.id, registry_target=target(study.id), study=value,
        study_sha256=digest(value), original_source_assets=original, idempotent=existed,
        source_fact_created=False, calculation_case_activated=False,
        annual_calculation_performed=False, method_acceptance_granted=False, can_issue=False,
        instruction=schema()['next_step'])


class IntakeIssue(ValueError):
    def __init__(self, code, reason, *, scope='building_input'):
        super().__init__(reason); self.code=code; self.scope=scope


def _fact(document, review, ident, path, asset_sha=None):
    facts = [f for f in review['facts'] if f['id'] == ident]
    if len(facts) != 1:
        raise IntakeIssue('missing_source_fact', 'Doložte jednoznačný zdrojový údaj '+ident)
    fact = facts[0]
    if not (fact.get('status') == 'documented' and fact.get('disposition') == 'use'
            and fact.get('scope') == 'whole_building'
            and fact.get('state') == source_data.model_state(document)
            and fact.get('targets') == [path]
            and fact.get('transfer_status') in ('documented_used','documented_registered')):
        raise IntakeIssue('source_fact_not_current', 'Zdrojový údaj není úplný, aktuální a přiřazený přesnému celobudovovému cíli: '+ident)
    try:
        value = source_data.pointer(document, path)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise IntakeIssue('source_target_missing', 'Zdrojový cíl neexistuje: '+path) from exc
    if canonical(value) != canonical(fact.get('value')):
        raise IntakeIssue('source_value_differs', 'Celá hodnota zdrojového údaje se liší od aktuálního cíle: '+ident)
    refs = fact.get('source_refs') or []; hashes = fact.get('source_hashes') or {}
    if not refs or set(hashes) != {r['asset_id'] for r in refs}:
        raise IntakeIssue('source_hash_inventory', 'Neúplný původ zdrojového údaje: '+ident)
    if asset_sha is not None and asset_sha not in set(hashes.values()):
        raise IntakeIssue('source_ref_owner', 'Odkazovaný originál nepatří citovanému údaji: '+ident)
    aa=source_data.assets(document); pages={(p['asset_id'],p['page']):p for p in review['pages']}
    for ref in refs:
        asset=aa.get(ref['asset_id']); page=pages.get((ref['asset_id'],ref['page']))
        if asset is None or page is None or asset.get('kind') == 'penb_artifact':
            raise IntakeIssue('source_page_missing', 'Chybí původní stránka údaje: '+ident)
        try:
            originals = measures._original_sources(document, hashes[asset['id']])
        except (OSError,ValueError) as exc:
            raise IntakeIssue('source_bytes_changed', str(exc)) from exc
        if not any(o['asset_id']==asset['id'] for o in originals):
            raise IntakeIssue('source_ref_owner', 'Původní soubor nepatří citované stránce: '+ident)
        saved=page.get('review') or {}; sha=hashes[asset['id']]
        if not (page.get('status')=='extracted' and page.get('read_error') is None
                and page.get('sha256')==asset['sha256']==saved.get('sha256')==sha
                and ident in saved.get('fact_ids',[])
                and (not page.get('visual_required') or (saved.get('method')=='visual' and ref.get('method')=='visual'))):
            raise IntakeIssue('source_page_unreviewed', 'Stránka nebyla aktuálně zkontrolována pro údaj: '+ident)
    return deepcopy(value), dict(fact_id=ident,target_path=path,fact_sha256=digest(fact),source_hashes=hashes)


def _whole(document, review, path):
    matches=[f for f in review['facts'] if f.get('targets') == [path]]
    if len(matches)!=1:
        raise IntakeIssue('missing_whole_source_fact', 'Doložte právě jeden úplný zdrojový údaj pro '+path)
    return _fact(document,review,matches[0]['id'],path)


def _ref(document, review, ref):
    return _fact(document,review,ref.fact_id,ref.target_path,ref.asset_sha256)


def preview(project_id, request: PreviewRequest):
    implementation_sources=_implementation_sources()
    request=PreviewRequest.model_validate(request.model_dump(mode='python'))
    document=store.get(project_id);_revision(document,request.revision)
    whole=document.model_dump(mode='json'); before=digest(whole)
    registry=(document.penb or {}).get(REGISTRY,{})
    if not isinstance(registry,dict) or request.study_id not in registry:
        raise KeyError('Registrovaný návrh alternativ H neexistuje.')
    study=Study.model_validate(deepcopy(registry[request.study_id]))
    if study.id!=request.study_id:raise ValueError('The stored Study ID differs from its registry key.')
    review=source_data.assess(document)
    issues=[]; questions=[]; bindings=[]; rows=[]; baseline=None
    def issue(exc, candidate_id=None):
        row=dict(id=exc.code,scope=exc.scope,reason=str(exc),candidate_id=candidate_id)
        issues.append(row)
        if exc.scope=='building_input':questions.append(dict(path=exc.code,candidate_id=candidate_id,question=str(exc)))
    if not review['ready']:
        issue(IntakeIssue('source_ledger_not_ready','Dokončete přenos původních podkladů: '+'; '.join(i['message'] for i in review['issues'][:5])))
    originals=None
    try:
        originals=_originals(document,_basis_hashes(study))
        value,bound=_whole(document,review,target(study.id));bindings.append(bound)
        if not _basis_hashes(study) <= set(bound['source_hashes'].values()):
            raise IntakeIssue('study_basis_owner','Celá studie musí citovat originály všech svých návrhových a cenových podkladů.')
        if canonical(value)!=canonical(study.model_dump(mode='json')):
            raise IntakeIssue('study_source_differs','Úplný zdrojový návrh neodpovídá registrované studii.')
        full,bound=_whole(document,review,measures.target(study.post_steps_1_3_package_id));bindings.append(bound)
        from .penb_pipeline_measures import Package
        package=Package.model_validate(full)
        if package.id!=study.post_steps_1_3_package_id:
            raise IntakeIssue('baseline_package_id','Zdrojový balíček jmenuje jinou výchozí variantu.')
        if package.source_basis.sha256 not in set(bound['source_hashes'].values()):
            raise IntakeIssue('baseline_basis_owner','Podklad výchozího balíčku nepatří jeho zdrojovému údaji.')
        excluded={i for ids in package.alternative_measure_ids.values() for i in ids}
        baseline=dict(full_package=full,full_package_sha256=digest(full),
            stage='before_alternatives' if package.included_alternative_ids else 'after_steps_1_3',
            excluded_alternative_measure_ids=sorted(excluded),
            retained_changes=[c.model_dump(mode='json') for c in package.changes if c.id not in excluded],
            physical_case_calculated=False)
    except IntakeIssue as exc: issue(exc)
    except (ValueError,OSError) as exc: issue(IntakeIssue('study_or_baseline_source',str(exc)))
    global_source_ready=baseline is not None and not any(i['scope']=='building_input' for i in issues)
    for candidate in study.candidates:
        row=dict(id=candidate.id,family=candidate.family,technical_declaration=candidate.technical.declaration,
            technical_conclusion_accepted=False,source_binding_verified=False,
            typed_design_accepted=False,method_acceptance_granted=False,ready_to_calculate=False)
        try:
            if not global_source_ready:
                raise IntakeIssue('study_source_not_ready','Nejprve dokončete úplnou zdrojovou studii a výchozí balíček.')
            for ref in candidate.technical.source_refs:
                _,bound=_ref(document,review,ref);bindings.append(bound)
            row['source_binding_verified']=True
            if candidate.technical.declaration=='undetermined':
                row['state']='technical_assessment_missing'
                issue(IntakeIssue('technical_facts_missing','Doplňte zdrojová zjištění o možnosti instalace pro '+candidate.id),candidate.id)
            elif candidate.technical.declaration=='source_excluded':
                # Documentary evidence of an explicit source conclusion only.
                # Semantic/professional acceptance is not granted by H1.
                row.update(state='source_declared_technically_infeasible',annual_case_required=False)
            else:
                raw,bound=_ref(document,review,candidate.design.source_ref);bindings.append(bound)
                if candidate.economics.district_comparison_design_ref:
                    _,bound=_ref(document,review,candidate.economics.district_comparison_design_ref);bindings.append(bound)
                result=providers.inspect_design(candidate,raw)
                row.update({k:v for k,v in result.items() if k!='design'})
                if result.get('design') is not None:row['typed_design_sha256']=digest(result['design'])
                issue(IntakeIssue('generic_provider_not_implemented',result['reason'],scope='engine'),candidate.id)
        except IntakeIssue as exc:
            row.update(state='missing_building_facts',source_binding_verified=False);issue(exc,candidate.id)
        except (ValueError,TypeError,KeyError) as exc:
            row.update(state='missing_building_facts',typed_design_accepted=False)
            issue(IntakeIssue('candidate_design_invalid',str(exc)),candidate.id)
        rows.append(row)
    coverage=set(c.family for c in study.candidates)
    consumed_hashes=set(_basis_hashes(study))
    for binding in bindings:
        consumed_hashes.update(binding['source_hashes'].values())
    consumed_originals=_originals(document,consumed_hashes) if originals is not None else None
    current=store.get(project_id);_revision(current,request.revision)
    if digest(current.model_dump(mode='json'))!=before:
        raise ValueError('Konflikt revizí: obsah projektu se během náhledu alternativ změnil.')
    if originals is not None:
        if _originals(current,_basis_hashes(study))!=originals or _originals(current,consumed_hashes)!=consumed_originals:
            raise ValueError('Original source bytes changed during H1 preview.')
    source_issues=[r for r in issues if r['scope']=='building_input']
    result=dict(version=VERSION,project_id=project_id,revision=current.revision,study_id=study.id,
        study_sha256=digest(study.model_dump(mode='json')),source_document_sha256=before,
        bindings=bindings,baseline=baseline,candidates=rows,blockers=issues,questions=questions,
        covered_families=sorted(coverage),missing_families=sorted(set(FAMILIES)-coverage),
        four_family_inventory_present=coverage==set(FAMILIES),
        source_intake_complete=not source_issues,
        provider_catalogue=providers.catalogue(),annual_calculation_performed=False,
        generic_annual_runner_implemented=False,ready_to_calculate=False,
        method_acceptance_granted=False,can_generate_complete_unsigned_penb=False,can_issue=False,
        source_semantics_certified=False,
        implementation_sources=implementation_sources)
    if _implementation_sources()!=implementation_sources:
        raise ValueError('H1 implementation changed during preview.')
    result['preview_sha256']=digest(result)
    return result
