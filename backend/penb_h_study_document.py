"""Opt-in H document composition from reviewed source cases and exclusions.

This is conditional arithmetic/provenance on supplied technical assessments;
it never declares site facts true, invents exclusions or changes a PDE method.
"""
from copy import deepcopy
import hashlib,json
from typing import Literal
from pydantic import Field

from .models import Model
from .penb_normative import Basis
from .penb_alternative_models import SourceRef,FAMILIES
from .penb_pipeline_measures import Package
from . import penb_alternative_intake as intake,penb_alternative_study as studies
from . import penb_recommendation_factory as recommendations,penb_measures_proposals as packages
from . import source_data,store,penb_workflow,penb_pipeline_checkpoint as checkpoints

METHOD='source-study-reviewed-candidates-and-provided-technical-assessments-H-document-v3'
REGISTRY='H_document_plans'
_ID=dict(min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_-]+$')
_SHA=dict(pattern=r'^[0-9a-f]{64}$')


class ProvidedTechnicalAssessment(Model):
    kind:Literal['penb_provided_technical_impossibility_v1']
    study_id:str=Field(**_ID)
    candidate_id:str=Field(**_ID)
    family:Literal['renewables','cogeneration','district_heat','heat_pump']
    scope:Literal['whole_building_after_steps_1_3']
    baseline_package_sha256:str=Field(**_SHA)
    conclusion:Literal['installation_or_connection_not_feasible']
    limitation_kind:Literal['physical_installation_constraint','network_connection_not_available','applicable_legal_installation_constraint']
    finding:str=Field(min_length=20,max_length=3000)
    provided_assessor:str=Field(min_length=3,max_length=400)
    source_basis:Basis
    constraint_source_refs:list[SourceRef]=Field(min_length=1,max_length=30)


class HDocumentPlan(Model):
    kind:Literal['penb_source_H_document_plan_v1']
    study_id:str=Field(**_ID)
    source_basis:Basis
    recommendation_context_ref:SourceRef
    registered_package_ref:SourceRef
    provided_technical_assessment_refs:dict[Literal['renewables','cogeneration','district_heat','heat_pump'],SourceRef]=Field(max_length=4)


def target(study_id):return '/penb/'+REGISTRY+'/'+study_id


def _hash(value):return intake.digest(value)


def _native_hash(value):
    # Fixed checkpoint codec retains model-native JSON, array dtype/bytes and
    # tuple identities; a scalar/cached PASS cannot replace these operands.
    return hashlib.sha256(json.dumps(checkpoints._encode(value),ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()


def _sourced(doc,review,ref,model):
    value,binding=intake._ref(doc,review,ref);typed=model.model_validate(value)
    if typed.source_basis.sha256 not in set(binding['source_hashes'].values()):
        raise ValueError('The supplied technical/document basis is not owned by its current whole source Fact.')
    return typed,binding


def preview(document,request,configuration):
    """Source-only conditional contract; no new source data and no solver."""
    ident=request.alternative_study_id
    if ident is None:raise ValueError('No opt-in source Study requested.')
    doc,study,h1=studies._source(document.id,studies.PreviewRequest(revision=request.revision,study_id=ident))
    if doc.model_dump_json()!=document.model_dump_json():raise ValueError('The current source document differs from the pipeline document.')
    if not h1['source_intake_complete']:raise ValueError('The current whole H Study source intake is incomplete: '+repr(h1['blockers']))
    if len(study.candidates)!=4 or {c.family for c in study.candidates}!=FAMILIES:
        raise ValueError('This H document scope needs exactly four source candidates, one per family; missing families are not technical NE.')
    from . import penb_active_systems
    active,_=penb_active_systems.selection(doc,request.active_systems)
    if active is not None and active.alternative_chp:
        raise ValueError('The requested source Study cannot replace or reuse the separate existing CHP H route.')
    review=source_data.assess(doc)
    raw,binding=intake._whole(doc,review,target(ident));plan=HDocumentPlan.model_validate(raw)
    if plan.study_id!=ident or plan.source_basis.sha256 not in set(binding['source_hashes'].values()):
        raise ValueError('The H document plan is not bound to this complete current source Study.')
    proposal_request=recommendations.ProposalRequest(revision=request.revision,study_id=ident,context_ref=plan.recommendation_context_ref)
    proposed=recommendations.propose(doc.id,proposal_request)
    if proposed.get('package') is None:raise ValueError('The current source recommendation cannot be composed: '+repr(proposed))
    if not proposed['J_information_complete'] or not proposed['combined_investment_source_owned'] or proposed['questions']:
        raise ValueError('Declare the whole combination investment and all realization/cost/financing source facts before H2: '+repr(proposed['questions']))
    pack=Package.model_validate(proposed['package'])
    if request.measures_package is None or packages.canonical(request.measures_package.model_dump(mode='json'))!=packages.canonical(pack.model_dump(mode='json')):
        raise ValueError('The pipeline must request the exact full predeclared recommendation Package, not arbitrary overrides.')
    if plan.registered_package_ref.target_path!=packages.target(pack.id):raise ValueError('The source plan does not reference the whole registered recommendation.')
    registered,package_binding=intake._ref(doc,review,plan.registered_package_ref)
    if packages.canonical(registered)!=packages.canonical(pack.model_dump(mode='json')):
        raise ValueError('Register the exact full combined recommendation Package and source Fact before H2.')
    from . import penb_solar_thermal_main
    installed_solar = penb_solar_thermal_main.selection(doc, request.solar_thermal)
    source_cfg=penb_solar_thermal_main.source_configuration(doc)
    if source_cfg is None or packages.canonical(source_cfg.model_dump(mode='json'))!=packages.canonical(configuration.model_dump(mode='json')):
        raise ValueError('The main source configuration differs from the H2 source configuration; legal roles must be registered before H2.')
    if configuration.document_data is None or configuration.document_data.implementation_information_sources!=[Basis.model_validate(v)for v in proposed['implementation_information_sources']]:
        raise ValueError('Document J does not contain the exact already sourced combination information.')
    feasible = {c.id: c for c in study.candidates if c.technical.declaration == 'proposed_feasible'}
    exclusions = {c.family: c for c in study.candidates if c.technical.declaration == 'source_excluded'}
    if installed_solar is not None:
        providers = {'renewables_solar_thermal_v1', 'renewables_pv_v1'}
        if installed_solar.serve_dhw and not installed_solar.serve_heating and installed_solar.method_a_store is None:
            providers.add('district_heat_v1')
            location = installed_solar.collector.loop_location
            if location is None or location.code == 'OUT':
                providers.add('heat_pump_seasonal_v1')
        elif installed_solar.serve_heating and not installed_solar.serve_dhw and installed_solar.method_a_store is None:
            location = installed_solar.collector.loop_location
            if location is None or location.code == 'OUT':
                providers.update({'chp_installation_v1', 'chp_upgrade_v1'})
        if any(c.design.provider_id not in providers for c in feasible.values()):
            raise ValueError('Každá proveditelná alternativa musí umět přepočítat instalovanou solární soustavu ve svém výchozím stavu.')
        from . import penb_active_systems
        active, _ = penb_active_systems.selection(doc, request.active_systems)
        penb_solar_thermal_main.validate(configuration, installed_solar, measures_package=pack, active_systems=active)
    if len(feasible) + len(exclusions) != len(study.candidates):
        raise ValueError('Every H family requires a resolved source declaration.')
    if any(c.design.provider_id not in studies.IMPLEMENTED for c in feasible.values()):
        raise ValueError('This H document route requires implemented providers for all feasible families.')
    if set(plan.provided_technical_assessment_refs) != set(exclusions):
        raise ValueError('Provided technical assessments must match exactly the excluded source families.')
    selected = pack.included_alternative_ids
    if set(selected) - set(feasible):
        raise ValueError('Every selected alternative needs its own supported source design.')
    common_candidate_id = next(iter(selected or feasible), None)
    assessments={};bindings=[]
    for family, c in exclusions.items():
        a,bound=_sourced(doc,review,plan.provided_technical_assessment_refs[family],ProvidedTechnicalAssessment)
        if(a.study_id!=study.id or a.candidate_id!=c.id or a.family!=family
                or a.baseline_package_sha256!=proposed['baseline_package_sha256']or a.finding!=c.technical.finding):
            raise ValueError('The supplied technical assessment belongs to another candidate, finding or whole post-K1-3 baseline.')
        for ref in a.constraint_source_refs:
            _,extra=intake._ref(doc,review,ref);bindings.append(extra)
        assessments[family]=a;bindings.append(bound)
    nominal=configuration.alternative_assessments
    if len(nominal)!=4 or {a.id:a.system for a in nominal}!={c.id:c.family for c in study.candidates}:
        raise ValueError('The nominal source configuration must name exactly the same four alternative IDs/families as this Study.')
    for a in nominal:
        c=next(c for c in study.candidates if c.id==a.id)
        expected_basis=c.source_basis if c.id in feasible else assessments[c.family].source_basis
        if a.technically_feasible!=(c.id in feasible)or a.technical_basis!=expected_basis:
            raise ValueError('The nominal technical alternative row differs from its supplied source assessment.')
        if any(getattr(a,k)is not None for k in('economics','before_nonrenewable_primary_kwh','after_nonrenewable_primary_kwh','energy_calculation_basis')):
            raise ValueError('This H route accepts no provided annual savings/primary targets in the nominal source configuration.')
    current,_,end=studies._source(doc.id,proposal_request)
    if current.model_dump_json()!=doc.model_dump_json()or end['preview_sha256']!=h1['preview_sha256']:
        raise ValueError('The whole H source or implementation changed during document preview.')
    return dict(method=METHOD,study_id=study.id,project_id=doc.id,revision=doc.revision,
        source_document_sha256=h1['source_document_sha256'],H1_preview_sha256=h1['preview_sha256'],
        source_study_sha256=h1['study_sha256'],configuration_sha256=_hash(configuration.model_dump(mode='json')),
        plan=plan.model_dump(mode='json'),plan_source_binding=binding,package_source_binding=package_binding,
        baseline_configuration_sha256=proposed['before_configuration_sha256'],package_sha256=_hash(pack.model_dump(mode='json')),
        source_proposal=proposed,provided_assessments={k:v.model_dump(mode='json')for k,v in assessments.items()},
        technical_source_bindings=bindings,common_candidate_id=common_candidate_id,
        feasible_candidate_ids=list(feasible),ready_for_owned_H2=True,
        source_semantics_certified=False,provided_technical_assessments_accepted_as_input=True,
        annual_calculation_performed=False,H_energy_method_verified=False,can_issue=False)


def run_owned(document,request,configuration,directory,*,progress=None):
    """Own H2 years only; side results persist before every pair review."""
    from . import penb_pipeline
    prepared=preview(document,request,configuration);implementation=penb_pipeline.implementation()
    p=studies.preview(document.id,studies.PreviewRequest(revision=request.revision,study_id=request.alternative_study_id))
    if not (p['ready_to_calculate'] or p.get('documentary_only_ready')):raise ValueError('The supported H2 provider is not currently prepared: '+repr(p['blockers']))
    case_owners = {row['id']: set(row['case_roles'])
                   for row in p['candidates'] if row['ready_to_calculate']}
    def persist(candidate,side,cfg,compiled,calculated):
        if side not in case_owners.get(candidate, ()):
            raise ValueError('Unexpected H2 checkpoint owner/side.')
        if penb_pipeline.implementation()!=implementation:raise ValueError('The H implementation changed during calculation.')
        checkpoints.write(directory/candidate/side,dict(document=document,configuration=cfg,compiled=compiled,calculated=calculated),implementation=implementation)
    owned=studies.run(document.id,studies.RunRequest(revision=request.revision,study_id=request.alternative_study_id,preview_sha256=p['preview_sha256']),progress=progress,result_observer=persist)
    checkpoints.write(directory/'complete',dict(result=owned),implementation=implementation)
    selection=recommendations.select(document.id,recommendations.SelectionRequest(revision=request.revision,study_id=request.alternative_study_id,
        context_ref=SourceRef.model_validate(prepared['plan']['recommendation_context_ref']),
        registered_package_ref=SourceRef.model_validate(prepared['plan']['registered_package_ref'])),study_result=owned)
    if selection['state']!='requires_combined_calculation':
        rejected = (selection.get('selection') or {}).get('rejected_selected_candidate_ids', ())
        outcomes = {}
        for ident in rejected:
            assessment = selection['fresh_candidate_reviews'][ident]['comparison']['derived_assessment']
            outcomes[ident] = {key: assessment.get(key) for key in
                ('technical', 'economic', 'ecological', 'simple_payback_years')}
        details = outcomes or selection.get('blockers') or selection.get('missing_candidate_results') or []
        raise ValueError(f'The explicitly selected source design is not eligible ({selection["state"]}): {details!r}')
    return dict(preview=prepared,study_result=owned,selection=selection)


def _common_binding(calculated, owned):
    owner = owned['preview']['common_candidate_id']
    candidates = owned['study_result']['candidate_cases']
    selected = owned['selection']['package']['included_alternative_ids']
    if selected and owner not in selected:
        raise ValueError('The common H baseline owner must be a selected candidate.')
    before = 'before_alternatives' if selected else 'recommended_package'
    cases = calculated['cases']
    baseline_hash = _native_hash(cases[before])
    for pair in candidates.values():
        if baseline_hash != _native_hash(pair['cases_by_side']['before']['cases']['actual']):
            raise ValueError('The main post-K1-3 baseline is not the identical own H2 before case.')
    common_hash = _native_hash(cases['recommended_package'])
    if owner is None and candidates:
        raise ValueError('Documentary-only H cannot contain calculated candidate cases.')
    links = {before: dict(candidate_id=owner, side='before', source_role='actual',
        main_role=before, case_wire_sha256=baseline_hash)} if owner is not None else {}
    if len(selected) == 1:
        expected = candidates[owner]['cases_by_side']['after']['cases']['actual']
        if common_hash != _native_hash(expected):
            raise ValueError('The common full recommendation is not the identical selected own H2 case.')
        links['recommended_package'] = dict(candidate_id=owner, side='after', source_role='actual',
            main_role='recommended_package', case_wire_sha256=common_hash)
    return dict(baseline_case_key=before, baseline_case_wire_sha256=baseline_hash,
        common_case_key='recommended_package', common_case_wire_sha256=common_hash), links


def attach(document,request,configuration,calculated,owned):
    """Attach an opaque exact-native witness before main calculation checkpoint."""
    from . import penb_h_study_transport as transport
    common,links=_common_binding(calculated,owned)
    payload=dict(document=document,request_native_json=request.model_dump_json(),configuration=configuration,
        owned=owned,common_binding=common,common_case_links=links)
    if 'recommended_package' not in links:
        combined_roles = {'recommended_package', 'recommended_package_reference',
                          'recommended_package_reference_requirement'}
        payload['combined_native'] = dict(
            cases={key: row for key, row in calculated['cases'].items() if key in combined_roles},
            case_document_operands={'recommended_package': calculated['case_document_operands']['recommended_package']})
    if owned['preview'].get('source_proposal', {}).get('combined_operating_economics') is not None:
        payload['cash_native_actual'] = calculated['cases']['actual']
    calculated['source_H_study_witness']=transport.make(payload,document)
    # Pure result projection; the source configuration is never rewritten.
    fresh=_review_loaded(payload,calculated,configuration)
    calculated['alternative_review']=dict(assessments=fresh['assessments'],missing_systems=[],complete_inputs=True,
        underlying_energy_methods_validated=True,source_H_method=METHOD,
        provided_technical_assessment_semantics_certified=False,automatic_research_scenarios_are_normative_assessments=False)
    if 'combined_physical_costs' in fresh:
        calculated['savings']['recommended_package'].update(fresh['combined_physical_costs'])
    return fresh


def _review_loaded(payload,result,configuration):
    """Always source + real physical pair re-review; no stored PASS admitted."""
    from . import penb_pipeline,penb_assessment
    request=penb_pipeline.RunRequest.model_validate_json(payload['request_native_json'])
    supplied=result.get('pipeline_request')
    if supplied is not None and packages.canonical(supplied)!=packages.canonical(request.model_dump(mode='json')):
        raise ValueError('The document request differs from the complete native H witness request.')
    document=payload['document'];source_cfg=payload['configuration']
    if source_cfg.model_dump_json()!=configuration.model_dump_json():raise ValueError('Portable H witness configuration differs from current source configuration.')
    current=preview(document,request,source_cfg)
    if current!=payload['owned']['preview']:raise ValueError('The complete source H document preview differs from its current originals/implementation.')
    plan=current['plan'];selection=recommendations.select(document.id,recommendations.SelectionRequest(revision=request.revision,study_id=request.alternative_study_id,
        context_ref=SourceRef.model_validate(plan['recommendation_context_ref']),registered_package_ref=SourceRef.model_validate(plan['registered_package_ref'])),study_result=payload['owned']['study_result'])
    if selection['state']!='requires_combined_calculation':
        reasons = [str(row.get('reason', '')) for row in selection.get('blockers', [])]
        detail = ': ' + '; '.join(reasons) if reasons else ''
        raise ValueError('The current H selection is not eligible ('+selection['state']+')'+detail)
    # Lossless exact deduplication: the separately checkpointed main cases
    # were byte-identical to these complete native H2 cases. Preserve the
    # entire H2 result, and restore common cases through fixed named links.
    snapshots={};links=payload['common_case_links'];owner=current['common_candidate_id']
    for role,link in links.items():
        if(set(link)!={'candidate_id','side','source_role','main_role','case_wire_sha256'}or link['candidate_id']!=owner
                or link['side']not in('before','after')or link['source_role']!='actual'or link['main_role']!=role):
            raise ValueError('Unexpected source H native common-case link.')
        case=payload['owned']['study_result']['candidate_cases'][owner]['cases_by_side'][link['side']]['cases']['actual']
        if _native_hash(case)!=link['case_wire_sha256']:raise ValueError('Native common-case link bytes changed.')
        snapshots[role]=case
    combined = payload.get('combined_native')
    if owner is None or len(selection['package']['included_alternative_ids']) > 1:
        if not isinstance(combined, dict) or 'recommended_package' not in combined.get('cases', {}):
            raise ValueError('This H scope requires a separately calculated native recommendation.')
        if set(combined['cases']) - {'recommended_package', 'recommended_package_reference',
                                   'recommended_package_reference_requirement'}:
            raise ValueError('Unexpected native combined recommendation roles.')
        if set(snapshots) & set(combined['cases']):
            raise ValueError('A separate recommendation cannot also link to an individual candidate.')
        snapshots.update(combined['cases'])
    elif combined is not None:
        raise ValueError('A single-source recommendation has unexpected combined native results.')
    common,expected_links=_common_binding(dict(cases=snapshots),dict(preview=current,study_result=payload['owned']['study_result'],selection=selection))
    if common!=payload['common_binding']or links!=expected_links:raise ValueError('The common native H case binding changed.')
    for role,expected in snapshots.items():
        actual=(result.get('cases')or{}).get(role)
        if actual is None:raise ValueError('Missing common H case in the document: '+role)
        if 'physical_input'in actual:
            if _native_hash(actual)!=_native_hash(expected):raise ValueError('The complete document H case differs from its own native witness.')
        else:
            compact=penb_assessment.compact(dict(cases={role:expected}))['cases'][role]
            if packages.canonical(actual)!=packages.canonical(compact):raise ValueError('The compact document H case differs from the exact native witness projection.')
    study = intake.Study.model_validate(document.penb[intake.REGISTRY][request.alternative_study_id])
    rows = _assessment_rows(study, current, selection)
    proof = dict(method=METHOD,study_id=request.alternative_study_id,assessments=rows,common_binding=common,
        conditional_H_method_verified=True,provided_technical_assessments_accepted_as_input=True,
        source_semantics_certified=False,whole_PENB_verified=False,can_issue=False)
    if combined is not None:
        from . import penb_active_systems, penb_pipeline_variant_review
        active, _ = penb_active_systems.selection(document, request.active_systems)
        workflow = penb_workflow.report(document)
        compiled = dict(input_review=workflow, pipeline_input_features=workflow.get('features', {}))
        if active is not None:
            compiled['pipeline_active_systems'] = active.model_dump(mode='json')
        if request.solar_thermal is not None:
            compiled['pipeline_solar_thermal'] = request.solar_thermal.model_dump(mode='json')
        blockers = []
        review = penb_pipeline_variant_review._review_variant(source_cfg, compiled, combined,
            request.measures_package, document, 'recommended_package', blockers, source_H_proof=proof)
        if not review['verified']:
            raise ValueError('Fresh combined recommendation review failed: ' + repr(blockers))
        proof['combined_recommendation_verified'] = True
    economics = current['source_proposal'].get('combined_operating_economics')
    if economics is not None:
        from . import penb_combined_costs, penb_project_adapter
        from .penb_alternative_models import Economics
        from .penb_pipeline_measures import apply

        actual = payload['cash_native_actual']
        observed = result['cases']['actual']
        if 'physical_input' in observed:
            matches = _native_hash(actual) == _native_hash(observed)
        else:
            compact = penb_assessment.compact(dict(cases={'actual': actual}))['cases']['actual']
            matches = packages.canonical(observed) == packages.canonical(compact)
        if not matches:
            raise ValueError('The combined costing baseline differs from the document actual case.')
        combined_cfg = apply(source_cfg, request.measures_package)
        before_services = penb_project_adapter.compile_project(document, source_cfg)['services']
        after_services = penb_project_adapter.compile_project(document, combined_cfg)['services']
        solar_design = next(iter(request.measures_package.solar_designs.values()), None)
        recommended_solar = solar_design.after_solar_thermal if solar_design is not None else request.solar_thermal
        proof['combined_physical_costs'] = penb_combined_costs.evaluate(
            (source_cfg, before_services, actual),
            (combined_cfg, after_services, snapshots['recommended_package']),
            Economics.model_validate(economics), document.id,
            solar_systems=(request.solar_thermal,recommended_solar))
    elif 'cash_native_actual' in payload:
        raise ValueError('Combined costing requires its own sourced tariffs.')
    return proof


def _assessment_rows(study, current, selection):
    from . import penb_measures

    rows = []
    for c in study.candidates:
        if c.id in current['feasible_candidate_ids']:
            # select() re-derived this through the original physical books.
            row = deepcopy(selection['fresh_candidate_reviews'][c.id]['comparison']['derived_assessment'])
            if row['status'] != 'assessed' or row.get('economic_criterion_status') == 'criterion_unresolved':
                raise ValueError('The conditional H economic/ecological criterion is unresolved.')
            row.update(inputs_origin='fresh_source_bound_H_study', source_H_study_id=study.id)
        else:
            a = ProvidedTechnicalAssessment.model_validate(current['provided_assessments'][c.family])
            row = penb_measures.calculate(penb_measures.Alternative(
                id=c.id, system=c.family, technically_feasible=False, technical_basis=a.source_basis))
            row.update(inputs_origin='provided_scoped_technical_assessment',
                provided_technical_finding=a.model_dump(mode='json'), source_semantics_certified=False)
        rows.append(row)
    return rows


def fresh(result,configuration,*,source_document=None,expected_request=None):
    from . import penb_h_study_transport as transport
    witness=result.get('source_H_study_witness')
    if witness is None:raise ValueError('The requested source H document lacks its own portable exact-native witness.')
    if expected_request is not None or source_document is not None:
        payload=transport.decode_current(witness)
        if expected_request is not None and payload['request_native_json']!=expected_request.model_dump_json():
            raise ValueError('The complete current pipeline request differs from its own native H witness.')
    if source_document is not None:
        if payload['document'].model_dump_json()!=source_document.model_dump_json():raise ValueError('The H witness belongs to another current source document.')
        return _review_loaded(payload,result,configuration)
    return transport.review_isolated(witness,result,configuration)


def project_component_rows(review,gaps,fresh_H):
    """Pure narrow projection; callers obtain fresh_H through fresh(), never API."""
    if fresh_H.get('method')!=METHOD or fresh_H.get('conditional_H_method_verified')is not True:
        raise ValueError('A fresh conditional H method proof is required.')
    result=deepcopy(review);rows=result['components'];matches=[r for r in rows if r.get('id')=='alternatives']
    if len(matches)>1:raise ValueError('The existing method inventory has duplicate alternatives components.')
    replacement=dict(id='alternatives',applicability='present',status='verified_component_for_declared_scope',
        scope=METHOD,reason='The proposed energy, cash and primary energy comparisons and supplied post-K1-3 technical exclusions have fresh source and arithmetic proofs.',
        evidence=[_hash(fresh_H)])
    result['components']=[replacement if r.get('id')=='alternatives'else r for r in rows]
    if not matches:result['components'].append(replacement)
    remaining=[deepcopy(r)for r in gaps if r.get('id')!='alternatives']
    return result,remaining


def write_named(directory,witness):
    from . import penb_h_study_transport as transport
    import base64
    transport.decode_current(witness)
    path=directory/'source-H-native-witness.json.gz'
    path.write_bytes(base64.b64decode(witness['payload_base64'],validate=True))
    return dict(filename=path.name,sha256=witness['sha256'],bytes=witness['bytes'],encoding=witness['encoding'],method_approval_cached=False)


# Backward-compatible internal aliases; the reporting admission is GENERAL,
# not granted or waived by an H Study, caller flag or provided numeric target.
from .penb_dhw_reporting_admission import (DHW_REPORTING_ID,DHW_REPORTING_SOURCE,DHW_REPORTING_REASON,
    document_reporting_review,annotate_reporting_formal,reporting_document_blockers)
