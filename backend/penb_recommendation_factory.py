"""Two-phase source-owned recommendation composition, no energy solver.

PRE proposals can be registered BEFORE H2 calculation. POST selects only an
already registered full proposal using freshly reviewed own H2 cases. Source
revision/whole-document identities are never normalized away. J is sourced
information, not generated investment, financing advice or method approval.
"""
from copy import deepcopy
import math
from typing import Literal

from pydantic import Field,model_validator

from .models import Model
from .penb_normative import Basis
from .penb_alternative_models import SourceRef,Study,FAMILIES,Economics
from .penb_pipeline_measures import Package,apply,reporting,RecommendedMeasure
from .penb_alternative_solar_thermal import SolarThermalAlternative
from .penb_chp_alternative import CHPAlternativeProposal, CHPInstallationDesign
from . import penb_alternative_intake as intake,penb_alternative_study as studies
from . import penb_measures_proposals as registry,source_data,store

METHOD='source-owned-pre-H2-composition-post-H2-selection-v1'
_ID=dict(min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_-]+$')
_SHA=dict(pattern=r'^[0-9a-f]{64}$')


class CombinationContext(Model):
    kind:Literal['penb_source_combination_context_v1']
    package_id:str=Field(**_ID)
    study_id:str=Field(**_ID)
    baseline_package_sha256:str=Field(**_SHA)
    selected_candidate_ids:list[str]=Field(default_factory=list,max_length=4)
    source_basis:Basis
    indoor_environment_and_cost_effectiveness_basis:Basis
    combined_investment_ref:SourceRef|None=None
    implementation_information_refs:list[SourceRef]=Field(default_factory=list,max_length=20)

    @model_validator(mode='after')
    def unique(self):
        if len(self.selected_candidate_ids)!=len(set(self.selected_candidate_ids)):
            raise ValueError('Duplicate explicit candidate selection.')
        return self


class CombinedInvestment(Model):
    kind:Literal['penb_whole_combination_investment_v1']
    package_id:str=Field(**_ID)
    study_id:str=Field(**_ID)
    baseline_package_sha256:str=Field(**_SHA)
    selected_candidate_ids:list[str]=Field(max_length=4)
    total_investment_czk:float=Field(strict=True,ge=0,le=1e14,allow_inf_nan=False)
    source_basis:Basis
    operating_economics:Economics|None=Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def combined_operating_costs(self):
        economics = self.operating_economics
        if economics is not None and (economics.investment_czk != self.total_investment_czk
                or economics.district_comparison_design_ref is not None):
            raise ValueError('Combined operating costs must describe this whole investment and its actual comparison.')
        return self



class ImplementationInformation(Model):
    kind:Literal['penb_combination_implementation_information_v1']
    package_id:str=Field(**_ID)
    study_id:str=Field(**_ID)
    baseline_package_sha256:str=Field(**_SHA)
    selected_candidate_ids:list[str]=Field(max_length=4)
    topics:list[Literal['realization','costs','financing']]=Field(min_length=1,max_length=3)
    description:str=Field(min_length=10,max_length=4000)
    source_basis:Basis

    @model_validator(mode='after')
    def unique(self):
        if len(self.topics)!=len(set(self.topics)):
            raise ValueError('Duplicate implementation-information topic.')
        return self


class ProposalRequest(Model):
    revision:int=Field(strict=True,ge=0)
    study_id:str=Field(**_ID)
    context_ref:SourceRef


class SelectionRequest(ProposalRequest):
    registered_package_ref:SourceRef


def _flags():
    return dict(annual_calculation_performed=False,source_semantics_certified=False,
        full_four_family_H_accepted=False,calculation_methods_accepted=False,
        can_generate_complete_unsigned_penb=False,can_issue=False)


def _question(path,text):return dict(scope='building_input',path=path,question=text)


def _same_scope(value,context):
    fields=('package_id','study_id','baseline_package_sha256','selected_candidate_ids')
    if any(getattr(value,key)!=getattr(context,key)for key in fields):
        raise ValueError('Source information belongs to another whole combination.')


def _sourced(document,review,ref,model):
    value,binding=intake._ref(document,review,ref)
    typed=model.model_validate(value)
    for name in ('source_basis','indoor_environment_and_cost_effectiveness_basis'):
        basis=getattr(typed,name,None)
        if basis is not None and basis.sha256 not in set(binding['source_hashes'].values()):
            raise ValueError('The factual basis is not owned by this current source Fact: '+name)
    return typed,binding


def compose(baseline:Package,candidates:dict[str,Package | CHPInstallationDesign | SolarThermalAlternative],context:CombinationContext,*,investment=None):
    """Pure explicit proposal algebra; never accepts source meaning or H2.

    Caller authenticates whole facts. No ranking, renaming IDs, overriding
    overlapping paths, summing savings or summing comparative investments.
    """
    baseline=Package.model_validate(baseline.model_dump(mode='python'))
    context=CombinationContext.model_validate(context.model_dump(mode='python'))
    if intake.digest(baseline.model_dump(mode='json'))!=context.baseline_package_sha256:
        raise ValueError('The complete baseline package differs from its source context.')
    selected=context.selected_candidate_ids
    if set(selected)!=set(candidates):raise ValueError('Candidate package inventory differs from explicit selection.')
    excluded={i for ids in baseline.alternative_measure_ids.values()for i in ids}
    changes=[deepcopy(c)for c in baseline.changes if c.id not in excluded]
    measures=[deepcopy(m)for m in baseline.measures if m.id not in excluded]
    owned={m.id for m in measures};mapping={};chp_designs={};solar_designs={}
    for ident in selected:
        design = candidates[ident]
        if isinstance(design, CHPInstallationDesign):
            if ident != design.assessment_id or ident in owned or chp_designs:
                raise ValueError('The selected CHP must own a distinct recommendation measure.')
            owned.add(ident)
            mapping[ident] = [ident]
            chp_designs[ident] = design
            measures.append(RecommendedMeasure(id=ident, description='Instalace nebo modernizace kogenerační jednotky.',
                technical_feasibility_basis=design.technical_basis, reporting_step='systems'))
            continue
        if isinstance(design, SolarThermalAlternative):
            if ident != design.assessment_id or ident in owned or solar_designs:
                raise ValueError('Vybraná solární termika musí mít samostatné opatření.')
            owned.add(ident)
            mapping[ident] = [ident]
            solar_designs[ident] = design
            measures.append(RecommendedMeasure(id=ident, description=('Výměna instalované solární termické soustavy.' if design.installed_system_sha256
                             else 'Instalace solární termické soustavy.'),
                technical_feasibility_basis=design.source_basis, reporting_step='systems'))
            continue
        p=Package.model_validate(candidates[ident].model_dump(mode='python'))
        if p.included_alternative_ids or p.alternative_measure_ids or p.chp_designs or p.solar_designs:
            raise ValueError('A candidate design cannot contain hidden assessed alternatives.')
        ids={m.id for m in p.measures}
        if owned&ids:raise ValueError('Measure IDs collide across full source packages; no implicit renaming.')
        owned|=ids;mapping[ident]=[m.id for m in p.measures]
        changes.extend(deepcopy(p.changes));measures.extend(deepcopy(p.measures))
    if not changes and not chp_designs and not solar_designs:raise ValueError('No remaining source-declared measure; do not invent a no-op package.')
    if investment is not None:
        investment=CombinedInvestment.model_validate(investment.model_dump(mode='python'))
        _same_scope(investment,context)
    return Package(id=context.package_id,source_basis=context.source_basis,changes=changes,measures=measures,
        chp_designs=chp_designs, solar_designs=solar_designs,
        included_alternative_ids=selected,alternative_measure_ids=mapping,
        alternatives_evaluation_basis=context.source_basis,
        indoor_environment_and_cost_effectiveness_basis=context.indoor_environment_and_cost_effectiveness_basis,
        investment_czk=investment.total_investment_czk if investment is not None else None,
        # H2 tariffs are physical-import cash inputs, not this legacy carrier
        # scalar diagnostic. A new combined physical cash provider is separate.
        energy_prices_czk_kwh={})


def eligible_selection(assessments,selected_ids):
    """Scalar decision inventory only; caller must freshly review every pair."""
    ids=[row['id']for row in assessments]
    if len(ids)!=len(set(ids)):raise ValueError('Duplicate freshly derived assessment identity.')
    eligible=[row['id']for row in assessments if row.get('technical')is True and row.get('economic')is True
        and row.get('ecological')is True and row.get('all_feasible')is True and row.get('status')=='assessed']
    rejected=[ident for ident in selected_ids if ident not in eligible]
    return dict(eligible_candidate_ids=eligible,selected_candidate_ids=list(selected_ids),
        rejected_selected_candidate_ids=rejected,selection_eligible=not rejected,
        technical_exclusions_inferred=False,method_acceptance_granted=False)


def propose(project_id,request:ProposalRequest):
    """PRE-H2: produce one explicit FULL source proposal without saving it."""
    request=ProposalRequest.model_validate(request.model_dump(mode='python'))
    doc,study,h1=studies._source(project_id,request)
    if not h1['source_intake_complete']:
        return dict(method=METHOD,state='source_intake_incomplete',questions=h1['questions'],
            blockers=h1['blockers'],package=None,**_flags())
    review=source_data.assess(doc)
    context,context_binding=_sourced(doc,review,request.context_ref,CombinationContext)
    if context.study_id!=study.id:raise ValueError('Combination context names another source Study.')
    baseline=Package.model_validate(h1['baseline']['full_package'])
    if context.package_id==baseline.id:raise ValueError('Use a new package ID; preserve the original baseline.')
    indexed={p.id:p for p in study.candidates};packages={};bindings=[]
    for ident in context.selected_candidate_ids:
        if ident not in indexed:raise ValueError('Selected candidate is absent from current source Study: '+ident)
        candidate=indexed[ident]
        if candidate.technical.declaration!='proposed_feasible':
            raise ValueError('Selected candidate lacks an explicit proposed-feasible source design: '+ident)
        raw,bound=intake._ref(doc,review,candidate.design.source_ref)
        model = {
            'renewables_solar_thermal_v1': SolarThermalAlternative,
            'chp_installation_v1': CHPInstallationDesign,
            'chp_upgrade_v1': CHPAlternativeProposal,
        }.get(candidate.design.provider_id, Package)
        try:packages[ident]=model.model_validate(raw)
        except (ValueError,TypeError):
            return dict(method=METHOD,state='requires_source_package_provider_adapter',
                blockers=[dict(id=ident,scope='engine',reason='This source design is not an existing full Package; an explicit provider-to-Package adapter is required without changing declared operands.')],
                package=None,questions=[],missing_families=h1['missing_families'],**_flags())
        bindings.append(bound)
    questions=[];investment=None;investment_binding=None
    if context.combined_investment_ref is not None:
        try:
            investment,investment_binding=_sourced(doc,review,context.combined_investment_ref,CombinedInvestment)
            _same_scope(investment,context)
            if investment.operating_economics is not None:
                from .penb_h_study_registration import _hashes
                if not _hashes(investment.operating_economics.model_dump(mode='json')) <= set(investment_binding['source_hashes'].values()):
                    raise ValueError('The whole investment source Fact must cite all combined tariff and charge originals.')
        except (ValueError,KeyError,TypeError)as exc:
            investment=None;questions.append(_question('combined_investment',str(exc)))
    else:questions.append(_question('combined_investment','Doložte celkovou investici právě tohoto společného souboru; dílčí alternativní investice ani jejich součet ji nenahrazují.'))
    package=compose(baseline,packages,context,investment=investment)
    prior=(doc.penb or{}).get(registry.REGISTRY,{}).get(package.id)
    if prior is not None and registry.canonical(prior)!=registry.canonical(package.model_dump(mode='json')):
        raise ValueError('Proposed package ID already belongs to another complete source package.')
    from .penb_solar_thermal_main import source_configuration
    cfg=source_configuration(doc)
    if cfg is None:raise ValueError('The current whole source configuration is missing.')
    applied=apply(cfg,package)
    if package.solar_designs:
        from . import penb_alternative_solar_thermal, penb_project_adapter, penb_solar_thermal_main
        installed = penb_solar_thermal_main.registered_system(doc)
        if installed is not None:
            penb_solar_thermal_main.validate(cfg, installed, measures_package=package)
        compiled = penb_project_adapter.compile_project(doc,applied)
        penb_alternative_solar_thermal.validate_recommendation(package, compiled, applied, installed=installed)
    excluded={i for ids in baseline.alternative_measure_ids.values()for i in ids}
    retained=[c for c in baseline.changes if c.id not in excluded]
    if retained:
        effective=Package.model_validate(dict(baseline.model_dump(mode='json'),
            changes=[c.model_dump(mode='json')for c in retained],
            measures=[m.model_dump(mode='json')for m in baseline.measures if m.id not in excluded],
            included_alternative_ids=[],alternative_measure_ids={},chp_designs={},solar_designs={}))
        before=apply(cfg,effective)
    else:before=cfg.model_copy(deep=True)
    information=[];info_bindings=[];topics=set()
    for ref in context.implementation_information_refs:
        try:
            item,bound=_sourced(doc,review,ref,ImplementationInformation);_same_scope(item,context)
            if item.source_basis.model_dump(mode='json')not in information:
                information.append(item.source_basis.model_dump(mode='json'))
            info_bindings.append(bound);topics.update(item.topics)
        except (ValueError,KeyError,TypeError)as exc:
            questions.append(_question('implementation_information.'+ref.fact_id,str(exc)))
    for topic in ('realization','costs','financing'):
        if topic not in topics:questions.append(_question('implementation_information.'+topic,'Doložte konkrétní aktuální informační zdroj pro '+topic+' této kombinace.'))
    current,_,final=studies._source(project_id,request)
    if intake.digest(current.model_dump(mode='json'))!=h1['source_document_sha256']or final['preview_sha256']!=h1['preview_sha256']:
        raise ValueError('Source Study or whole combination changed during proposal composition.')
    return dict(method=METHOD,phase='pre_H2',state='proposal_requires_registration_before_H2',
        project_id=project_id,revision=request.revision,study_id=study.id,package=package.model_dump(mode='json'),
        context=context.model_dump(mode='json'),source_document_sha256=h1['source_document_sha256'],
        H1_preview_sha256=h1['preview_sha256'],source_bindings=dict(context=context_binding,
            candidates=bindings,investment=investment_binding,information=info_bindings),
        baseline_package_sha256=intake.digest(baseline.model_dump(mode='json')),
        before_configuration_sha256=intake.digest(before.model_dump(mode='json')),
        proposed_configuration_sha256=intake.digest(applied.model_dump(mode='json')),
        implementation_information_sources=information,J_information_topics=sorted(topics),
        J_information_complete=topics=={'realization','costs','financing'},questions=questions,
        combined_investment_source_owned=investment is not None,
        **(dict(combined_operating_economics=investment.operating_economics.model_dump(mode='json'))
           if investment is not None and investment.operating_economics is not None else {}),
        financial_savings_calculated=False,combined_physical_cash_provider_still_required=True,
        legacy_package_cash_summary_is_not_physical_cash_acceptance=True,
        independent_savings_added=False,independent_investments_added=False,
        energy_prices_transferred_from_H2=False,eligibility_assessed=False,
        missing_families=h1['missing_families'],H4_source_inventory_complete=h1['four_family_inventory_present'],
        registration=dict(target=registry.target(package.id),full_package_sha256=intake.digest(package.model_dump(mode='json')),
            source_fact_required=True,registration_performed=False,
            instruction='Register this FULL Package and its current whole-building source Fact/pages BEFORE H2; POST performs no source writes.'),**_flags())


def select(project_id,request:SelectionRequest,*,study_result):
    """POST-H2: select a pre-registered proposal using fresh own pair reviews.

    study_result is a private server operand, not a Request/API field. Neither
    caller readiness flags nor result scalar cashflows can replace re-review.
    """
    request=SelectionRequest.model_validate(request.model_dump(mode='python'))
    proposed=propose(project_id,ProposalRequest(revision=request.revision,study_id=request.study_id,context_ref=request.context_ref))
    if proposed.get('package')is None:return proposed
    doc,study,source=studies._source(project_id,request)
    expected=Package.model_validate(proposed['package'])
    if request.registered_package_ref.target_path!=registry.target(expected.id):
        raise ValueError('POST requires the previously registered FULL recommended Package target.')
    registered,binding=intake._ref(doc,source_data.assess(doc),request.registered_package_ref)
    if registry.canonical(registered)!=registry.canonical(expected.model_dump(mode='json')):
        raise ValueError('Registered recommendation differs from complete current source composition.')
    if not isinstance(study_result,dict)or study_result.get('method')!=studies.METHOD:
        raise ValueError('POST requires the own current H2 Study result, not supplied savings or approval.')
    origin=study_result.get('preview')or{}
    if (origin.get('project_id')!=project_id or origin.get('revision')!=request.revision
            or origin.get('study_id')!=study.id or origin.get('source_document_sha256')!=source['source_document_sha256']
            or origin.get('H1_preview_sha256')!=source['preview_sha256']):
        raise ValueError('H2 source/revision/implementation is stale; no source rebasing is allowed.')
    required={p.id for p in study.candidates if p.technical.declaration=='proposed_feasible'}
    cases=study_result.get('candidate_cases')
    if not isinstance(cases,dict)or set(cases)!=required:
        return dict(method=METHOD,state='requires_remaining_H2_provider_results',
            missing_candidate_results=sorted(required-set(cases if isinstance(cases,dict)else{})),
            unknown_candidate_results=sorted(set(cases if isinstance(cases,dict)else{})-required),
            result_inventory_is_object=isinstance(cases,dict),
            missing_families=source['missing_families'],questions=[],**_flags())
    assessments=[];fresh_reviews={};blockers=[]
    for proposal in study.candidates:
        if proposal.technical.declaration!='proposed_feasible':continue
        try:
            fresh=studies._review_pair(project_id,request,proposal,cases[proposal.id])
            if fresh['binding']['before_configuration_sha256']!=proposed['before_configuration_sha256']:
                raise ValueError('Fresh H2 pair has another exact post-K1–3 baseline.')
            assessments.append(fresh['comparison']['derived_assessment']);fresh_reviews[proposal.id]=fresh
        except (ValueError,TypeError,KeyError,AttributeError)as exc:
            blockers.append(dict(id=proposal.id,scope='engine_or_current_pair_review',reason=str(exc)))
    if blockers:return dict(method=METHOD,state='requires_fresh_H2_provider_review',blockers=blockers,
        missing_families=source['missing_families'],questions=[],**_flags())
    selection=eligible_selection(assessments,expected.included_alternative_ids)
    _,_,final=studies._source(project_id,request)
    if final['preview_sha256']!=source['preview_sha256']:
        raise ValueError('The current H2 source changed during recommendation selection.')
    return dict(method=METHOD,phase='post_H2',state='requires_combined_calculation'if selection['selection_eligible']else'blocked_selected_candidate_not_eligible',
        package=expected.model_dump(mode='json')if selection['selection_eligible']else None,
        full_registered_package_verified=True,package_source_binding=binding,selection=selection,
        fresh_candidate_reviews=fresh_reviews,source_document_sha256=source['source_document_sha256'],
        current_source_revision=request.revision,missing_families=source['missing_families'],
        implementation_information_sources=proposed['implementation_information_sources'],
        J_information_complete=proposed['J_information_complete'],questions=proposed['questions'],
        source_writes_performed=False,independent_savings_added=False,**_flags())


def target_state(configuration,package:Package,combined_result=None,*,alternatives=()):
    """Existing document TARGET arithmetic only, never physical acceptance.

    Use only a common complete case, not the sum of independently reported
    savings. Caller still owes ordinary fresh source/used-method/variant review.
    """
    output=dict(method=METHOD,target_arithmetic_only=True,independent_savings_added=False,**_flags())
    if combined_result is None or not {'actual','recommended_package'}<=set(combined_result.get('cases')or{}):
        return dict(output,state='requires_combined_calculation')
    from . import penb_document_contract as document
    try:
        package=Package.model_validate(package.model_dump(mode='python'))
        result=deepcopy(combined_result);cfg=configuration.model_dump(mode='json')
        from .penb_requirements import reference_contract
        legal=reference_contract(configuration.requirement_route)
        required={'actual','reference','recommended_package','recommended_package_reference'}
        requirement_roles={'reference_requirement','recommended_package_reference_requirement'}
        if legal['requirement_applicable']:required|=requirement_roles
        missing=required-set(result.get('cases')or{})
        if missing:return dict(output,state='requires_combined_calculation',missing_role_cases=sorted(missing))
        if not legal['requirement_applicable']and requirement_roles&set(result['cases']):
            raise ValueError('Combined result contains inapplicable requirement reference roles.')
        if intake.canonical(result.get('configuration'))!=intake.canonical(cfg):raise ValueError('Combined result configuration differs from exact typed source configuration.')
        if intake.canonical((result.get('pipeline_request')or{}).get('measures_package'))!=intake.canonical(package.model_dump(mode='json')):
            raise ValueError('Combined result does not contain the exact FULL recommendation Package.')
        expected_cfg=apply(configuration,package)
        if(result.get('combined_measures_review')or{}).get('configuration_sha256')!=intake.digest(expected_cfg.model_dump(mode='json')):
            raise ValueError('Combined result is not bound to the complete applied source changes.')
        case=result['cases']['recommended_package'];sha=case['thermal']['input_sha256']
        expected=reporting(package,sha)
        if intake.canonical((result.get('document_context')or{}).get('recommended_package'))!=intake.canonical(expected):
            raise ValueError('Combined reporting package is not the exact current package/case binding.')
        area=cfg.get('energy_reference_area_m2')
        if area is None:
            return dict(output,state='requires_source_energy_reference_area_binding',
                questions=[_question('energy_reference_area_m2','Doložte přesnou energeticky vztažnou plochu před kontrolou cílové třídy; tento control helper ji neodvozuje z neověřeného výsledku.')])
        actual_area=result.get('energy_reference_area_m2')
        if type(area)not in(int,float)or not math.isfinite(area)or area<=0:
            raise ValueError('Source energy reference area must be a finite positive number.')
        if(type(actual_area)not in(int,float)or not math.isfinite(actual_area)or actual_area<=0
                or intake.canonical(actual_area)!=intake.canonical(area)):
            raise ValueError('Combined result energy reference area differs from exact typed source area.')
        report=document.measures_report(result,cfg,list(alternatives))
        return dict(output,state='combined_target_met_pending_used_method_review',report=report)
    except (ValueError,TypeError,KeyError,AttributeError)as exc:
        return dict(output,state='blocked_combined_target_or_document_contract',reason=str(exc))
