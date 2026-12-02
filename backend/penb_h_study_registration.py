"""Typed source-only H/J registration; it never supplies calculated results.

Every value is a full immutable registry target. Independent current source
Facts/pages and the ordinary preview remain required before calculation.
"""
from copy import deepcopy
from typing import Annotated
from pydantic import Field
from .models import Model
from .penb_alternative_models import Study
from .penb_recommendation_factory import CombinationContext,CombinedInvestment,ImplementationInformation,ProposalRequest,propose
from .penb_h_study_document import HDocumentPlan,ProvidedTechnicalAssessment,REGISTRY as PLANS
from . import store,penb_alternative_intake as intake

VERSION='typed-source-H-document-registration-v1'
REGISTRY='H_document_source_inputs'
_ID=dict(min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_-]+$')
SourceValue=Annotated[CombinationContext | CombinedInvestment | ImplementationInformation | ProvidedTechnicalAssessment | HDocumentPlan,Field(discriminator='kind')]

class Request(Model):
    revision:int=Field(strict=True,ge=0)
    registration_id:str=Field(**_ID)
    value:SourceValue


def target(identifier,*,plan=False):
    return '/penb/'+(PLANS if plan else REGISTRY)+'/'+identifier


def _hashes(value):
    """Every original citation in this bounded source schema is checked."""
    if isinstance(value,dict):
        result=set()
        if set(value)=={'title','edition','sha256','locator'}:result.add(value['sha256'])
        if set(value)=={'fact_id','target_path','asset_sha256','locator'}:result.add(value['asset_sha256'])
        for item in value.values():result.update(_hashes(item))
        return result
    if isinstance(value,list):return set().union(*(_hashes(x)for x in value))if value else set()
    return set()


def schema():
    return dict(version=VERSION,source_registration=Request.model_json_schema(),recommendation_preview=ProposalRequest.model_json_schema(),
        endpoints=dict(schema='/api/penb/h-document/schema',registration='/api/projects/{project_id}/penb/h-document/source-inputs',
            recommendation_preview='/api/projects/{project_id}/penb/h-document/recommendation-preview'),
        supported_H_scope='Four source families, with supported designs for feasible alternatives and explicit assessments for technical exclusions; a separate native recommendation supports multiple selections or an exclusion-only study.',
        steps=['Register whole source Study and complete current input groups.',
            'Register supplied technical assessments, combined investment and J realization/cost/financing information; separately record full current source Facts and reviewed original pages.',
            'Register CombinationContext referring to those whole source targets; separately record its full Fact/pages.',
            'Preview the explicit recommended Package; register it using the ordinary measures-proposals API and full Fact/pages.',
            'Register HDocumentPlan using its study_id as registration_id; separately record full Fact/pages.',
            'Preview/run the main pipeline with the exact same alternative_study_id and recommended Package. Only fresh complete document readiness permits an unsigned complete label.'],
        mutation='Only these typed new source registries; current revision required; same full body is idempotent, a different body at an existing ID is rejected.',
        creates_source_fact=False,certifies_supplied_assessment=False,annual_calculation_performed=False,
        method_acceptance_granted=False,can_generate_complete_unsigned_penb=False,can_issue=False)


def record(project_id,request:Request):
    intake._implementation_sources()
    request=Request.model_validate(request.model_dump(mode='python'))
    doc=store.get(project_id);intake._revision(doc,request.revision)
    body=request.value.model_dump(mode='json');study_id=request.value.study_id
    studies=(doc.penb or {}).get(intake.REGISTRY,{})
    if not isinstance(studies,dict)or study_id not in studies:
        raise ValueError('Register this complete source Study before its H/J inputs.')
    study=Study.model_validate(studies[study_id])
    if study.id!=study_id:raise ValueError('The source Study registry identity differs.')
    isplan=isinstance(request.value,HDocumentPlan)
    if isplan and request.registration_id!=study_id:raise ValueError('An H document plan is registered exactly under its source study_id.')
    originals=intake._originals(doc,_hashes(body))
    penb=deepcopy(doc.penb or {});key=PLANS if isplan else REGISTRY;registry=penb.get(key,{})
    if not isinstance(registry,dict):raise ValueError('Preserve the existing source registry: it is not an object.')
    existing=request.registration_id in registry
    if existing and intake.canonical(registry[request.registration_id])!=intake.canonical(body):
        raise ValueError('This source ID already has another complete body. Preserve history and register a new ID.')
    intake._implementation_sources()
    if not existing:
        registry=deepcopy(registry);registry[request.registration_id]=body;penb[key]=registry
        draft=doc.model_copy(deep=True);draft.penb=penb
        doc=store.save(draft,expected=request.revision,actor='penb-H-source-registration',description='PENB · typed H/J source registration · no calculation or method approval')
    else:
        doc=store.get(project_id);intake._revision(doc,request.revision)
    return dict(version=VERSION,project_id=doc.id,revision=doc.revision,study_id=study_id,
        registration_id=request.registration_id,registry_target=target(request.registration_id,plan=isplan),value=body,
        value_sha256=intake.digest(body),original_source_assets=originals,idempotent=existing,
        source_fact_created=False,method_acceptance_granted=False,source_semantics_certified=False,
        annual_calculation_performed=False,can_generate_complete_unsigned_penb=False,can_issue=False,
        instruction='Record a separate current documented/use/whole_building Fact with this exact target and FULL value, genuine original source/page references and current PageReview; registration does not authenticate technical meaning or annual energy.')
