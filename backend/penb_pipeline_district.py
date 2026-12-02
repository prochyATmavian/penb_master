"""Fresh SZTE before/after composition; annual totals are never public inputs.

The separate before project retains its own source records and revision. Its
cross-project identity is an explicit source claim, not an address heuristic.
This module composes the already separate legal comparison and calculation
method reviews; it does not prove an unverified source method or issue a PENB.
"""
from copy import deepcopy
import hashlib
import math

from pydantic import Field

from .models import Model
from .penb_normative import Basis
from .penb_energy_carriers import DISTRICT
from .penb_assessment_models import Assessment
from . import penb_legal_scope as legal
from . import penb,penb_workflow,penb_project_adapter,store
from .penb_useful_area_binding import document_identity

METHOD='source-bound-SZTE-before-after-pipeline-v1'


class BeforeState(Model):
    project_id: legal.Identifier
    revision: int = Field(strict=True,ge=0)
    variant_id: legal.Identifier
    building_id: legal.Identifier
    source_basis: Basis


class InspectionError(ValueError):
    def __init__(self,code,reason,*,scope='building_input'):
        super().__init__(reason)
        self.code=code;self.scope=scope;self.reason=reason


def _request(value):
    c=legal.Request.model_validate(value.model_dump(mode='python') if isinstance(value,legal.Request) else value)
    if c.purpose!='district_heating_change':
        raise InspectionError('district_purpose','Předchozí stav patří výhradně výslovnému porovnání změny vytápění SZTE.')
    if not legal.evaluate(c)['ready_for_assessment']:
        raise InspectionError('district_legal_scope','Nejdříve doplňte konkrétní právní podklady změny vytápění SZTE.')
    return c


def _district_heating(cfg):
    if cfg.shared_heating_dhw_supply is not None:sources=cfg.shared_heating_dhw_supply.sources
    elif cfg.heating_supply is not None:sources=cfg.heating_supply.sources
    else:sources=[cfg.heating]
    return any(s.kind=='district' and s.carrier in DISTRICT for s in sources)


def inspect(after_document,legal_request,before_spec):
    c=_request(legal_request)
    spec=BeforeState.model_validate(before_spec.model_dump(mode='python') if isinstance(before_spec,BeforeState) else before_spec)
    if after_document.id!=c.building_id or spec.building_id!=c.building_id:
        raise InspectionError('district_building_identity','Doložení totožné fyzické budovy musí výslovně patřit hodnocené budově po změně.')
    if spec.project_id==after_document.id:
        raise InspectionError('district_separate_before_project','Stav před změnou musí mít samostatný zdrojový projekt; projekt po změně se nesmí přepsat ani porovnat sám se sebou.')
    if spec.variant_id==c.variant_id:
        raise InspectionError('district_distinct_variants','Stav před a po změně musí mít různé identifikátory variant.')
    try:doc=store.get(spec.project_id)
    except KeyError as error:
        raise InspectionError('district_before_project_missing','Doplňte existující lokální projekt s podklady stavu před změnou vytápění.') from error
    if doc.id!=spec.project_id or doc.revision!=spec.revision:
        raise InspectionError('district_before_revision','Revize předchozího stavu neodpovídá aktuálnímu zdrojovému projektu; obnovte jeho náhled.')
    workflow=penb_workflow.report(doc)
    unsupported=workflow.get('engine',{}).get('unsupported_inputs',[])
    if unsupported:
        raise InspectionError('district_before_unsupported_method','; '.join(r['reason'] for r in unsupported),scope='engine')
    if workflow.get('calculation',{}).get('ready_for_working_preview') is not True:
        details=[r.get('reason',r.get('path','')) for r in workflow.get('building_inputs',{}).get('missing_parameters',[])]
        details.extend(r['reason'] for r in workflow.get('building_inputs',{}).get('conflicts',[]))
        raise InspectionError('district_before_intake','Předchozí stav nemá úplné zdrojové podklady: '+'; '.join(details))
    purpose=(penb.input_map(doc).get('purpose',{}).get('value') or {})
    if purpose.get('assessed_state')!='existing':
        raise InspectionError('district_before_actual_state','Podklady předchozího stavu musí popisovat skutečné provedení před změnou, nikoli návrh.')
    cfg=penb_workflow.configuration(doc)
    if cfg.model_dump(mode='json')!=Assessment.model_validate(workflow['calculation']['configuration']).model_dump(mode='json'):
        raise InspectionError('district_before_configuration_source','Konfigurace předchozího stavu není totožná s aktuálními strukturovanými podklady.')
    if cfg.energy_reference_area_m2!=c.energy_reference_area_m2:
        raise InspectionError('district_before_area','Stavy před a po změně vytápění musí používat stejnou doloženou energeticky vztažnou plochu.')
    if not _district_heating(cfg):
        raise InspectionError('district_before_heat_source','Zdrojové zadání předchozího vytápění neobsahuje skutečný zdroj SZTE s odpovídajícím energonositelem.')
    compiled=penb_project_adapter.compile_project(doc,cfg)
    if compiled.get('energy_reference_area_m2')!=c.energy_reference_area_m2 or compiled.get('energy_reference_area_verified') is not True:
        raise InspectionError('district_before_area_source','Energeticky vztažná plocha předchozího stavu není svázána s aktuálním zdrojovým dokladem a kompilací.')
    compiled['input_review']=workflow
    compiled['district_before_state']=spec.model_dump(mode='json')
    compiled['district_before_services_input']=deepcopy(compiled['services'])
    compiled['district_before_services_input_sha256']=legal.digest(compiled['services'])
    compiled['district_before_physical_input_sha256']=hashlib.sha256(compiled['actual'].model_dump_json().encode()).hexdigest()
    review=dict(method=METHOD,before_project_id=doc.id,before_revision=doc.revision,
        before_variant_id=spec.variant_id,after_building_id=c.building_id,after_variant_id=c.variant_id,
        cross_project_identity_basis=spec.source_basis.model_dump(mode='json'),
        cross_project_identity_inferred_from_address=False,
        source_configuration_sha256=compiled['configuration_sha256'],
        energy_reference_area_m2=compiled['energy_reference_area_m2'],
        ready_to_calculate=True,source_facts_semantically_authenticated=False,
        energy_methods_accepted=False,can_issue=False)
    return dict(before_document=doc,configuration=cfg,compiled=compiled,public_review=review)


def _indicator(case,*,building_id,variant_id,state,area,source_basis,configuration_sha256,services_input_sha256):
    from .epb_building import Building
    physical=case.get('physical_input');thermal=case.get('thermal') or {};system=case.get('systems') or {}
    if not isinstance(physical,Building):raise ValueError('SZTE comparison requires the actual current typed thermal case.')
    physical=Building.model_validate(physical.model_dump(mode='python'))
    physical_sha=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
    if thermal.get('input_sha256')!=physical_sha:
        raise ValueError('SZTE comparison thermal result does not belong to its current physical input.')
    if (type(thermal.get('hours_calculated')) is not int or thermal.get('hours_calculated')!=8760
            or thermal.get('warmup_hours')!=744 or not isinstance(thermal.get('hourly'),list)
            or len(thermal['hourly'])!=8760):
        raise ValueError('SZTE comparison requires its own complete8760-hour thermal result and744 warmup hours.')
    rows=system.get('hourly')
    if not isinstance(rows,list) or len(rows)!=8760 or any(type(r.get('hour_of_year')) is not int for r in rows) or [r['hour_of_year'] for r in rows]!=list(range(1,8761)):
        raise ValueError('SZTE comparison requires its own complete8760-hour system result.')
    carriers=system.get('carriers');total=system.get('annual_delivered_kwh')
    if not isinstance(carriers,dict) or not carriers or type(total) not in (int,float) or not math.isfinite(total) or total<0 or any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in carriers.values()) or not math.isclose(math.fsum(carriers.values()),total,rel_tol=1e-10,abs_tol=1e-6):
        raise ValueError('SZTE comparison needs a reconciled annual carrier ledger.')
    for value in (configuration_sha256,services_input_sha256):
        if not isinstance(value,str) or len(value)!=64 or any(ch not in '0123456789abcdef' for ch in value):
            raise ValueError('SZTE comparison needs the exact current configuration and service input hashes.')
    return legal.EnergyIndicators(source_basis=source_basis,building_id=building_id,variant_id=variant_id,state=state,
        physical_input_sha256=physical_sha,services_configuration_sha256=legal.digest(dict(configuration_sha256=configuration_sha256,services_input_sha256=services_input_sha256)),
        energy_reference_area_m2=area,annual_delivered_kwh=total,
        annual_nonrenewable_primary_kwh=system.get('annual_nonrenewable_primary_kwh'))


def _bound_context(before_document,configuration,compiled,legal_request):
    c=_request(legal_request)
    spec=BeforeState.model_validate(compiled.get('district_before_state'))
    cfg=Assessment.model_validate(configuration.model_dump(mode='python'))
    if (spec.project_id!=before_document.id or spec.revision!=before_document.revision or spec.building_id!=c.building_id
            or spec.project_id==c.building_id or spec.variant_id==c.variant_id):
        raise InspectionError('district_before_snapshot','Předchozí projekt nebo jeho revize neodpovídá ověřenému zadání před změnou.')
    if compiled.get('source_document_identity')!=document_identity(before_document) or compiled.get('configuration_sha256')!=legal.digest(cfg.model_dump(mode='json')):
        raise InspectionError('district_before_snapshot_binding','Zdrojové podklady nebo konfigurace předchozího stavu se po kompilaci změnily.')
    if (compiled.get('energy_reference_area_verified') is not True or compiled.get('energy_reference_area_m2')!=c.energy_reference_area_m2
            or cfg.energy_reference_area_m2!=c.energy_reference_area_m2 or not _district_heating(cfg)):
        raise InspectionError('district_before_scope_drift','Předchozí plocha nebo zdroj vytápění již neodpovídá doloženému zadání SZTE.')
    if compiled.get('district_before_physical_input_sha256')!=hashlib.sha256(compiled['actual'].model_dump_json().encode()).hexdigest():
        raise InspectionError('district_before_physical_drift','Původní tepelný vstup předchozího stavu se po zdrojové kompilaci změnil.')
    original=compiled.get('district_before_services_input')
    if not isinstance(original,dict) or legal.digest(original)!=compiled.get('district_before_services_input_sha256'):
        raise InspectionError('district_before_services_snapshot','Chybí přesná původní identita služeb předchozího stavu.')
    working=deepcopy(compiled['services'])
    # The orchestrator annotates attribution after solving; restore only
    # these two reporting operands, never any consumed service parameter.
    for zid,zone in working.get('zones',{}).items():
        initial=original.get('zones',{}).get(zid,{})
        for key in ('hourly_gain_sources_w','gain_sources_stage'):
            if key in initial:zone[key]=deepcopy(initial[key])
            else:zone.pop(key,None)
    if legal.digest(working)!=legal.digest(original):
        raise InspectionError('district_before_services_drift','Původní provozní vstupy služeb předchozího stavu se po kompilaci změnily.')
    return c,spec,cfg,legal.digest(original)


def calculate_before(before_document,configuration,compiled,legal_request,after_calculated,*,progress=None):
    from . import penb_pipeline_calculation
    c,spec,cfg,services_sha=_bound_context(before_document,configuration,compiled,legal_request)
    from . import penb_active_systems
    active,_=penb_active_systems.selection(before_document,None)
    calculated=penb_pipeline_calculation.calculate(compiled,cfg,source_document=before_document,progress=progress,active_systems=active)
    calculated['configuration_sha256']=compiled['configuration_sha256']
    calculated['services_input_sha256']=services_sha
    return review_results(before_document,cfg,compiled,c,calculated,after_calculated)


def review_results(before_document,configuration,compiled,legal_request,before_calculated,after_calculated):
    """Re-evaluate current source composition without another annual solve."""
    from . import penb_recovery_binding,penb_assessment_calc
    c,spec,cfg,services_sha=_bound_context(before_document,configuration,compiled,legal_request)
    calculated=before_calculated
    if calculated.get('configuration_sha256')!=compiled['configuration_sha256'] or calculated.get('services_input_sha256')!=services_sha:
        raise InspectionError('district_before_result_inputs','Výsledek předchozího stavu nepatří jeho aktuální konfiguraci a provozním vstupům.')
    actual=calculated['cases']['actual']
    recovery=penb_recovery_binding.evaluate(cfg,compiled,actual)
    before=_indicator(actual,building_id=c.building_id,variant_id=spec.variant_id,state='before',area=compiled['energy_reference_area_m2'],source_basis=spec.source_basis,
        configuration_sha256=calculated['configuration_sha256'],services_input_sha256=services_sha)
    after=_indicator(after_calculated['cases']['actual'],building_id=c.building_id,variant_id=c.variant_id,state='after',area=c.energy_reference_area_m2,source_basis=c.source_basis,
        configuration_sha256=after_calculated.get('configuration_sha256'),services_input_sha256=after_calculated.get('services_input_sha256'))
    comparison=legal.compare_district_change(c,before,after)
    gaps=penb_assessment_calc.verification_gaps(cfg,compiled,system_cases=calculated['cases'],
        reference_capacity_acceptance=calculated.get('reference_capacity_acceptance_by_purpose'),source_document=before_document)
    blockers=[dict(id='before.'+r['id'],scope=r.get('scope','engine'),reason=r['reason']) for r in gaps
        if not (r.get('scope')=='integration' and r.get('status')=='deferred' and r.get('development_blocking') is False)]
    if not recovery['verified']:blockers.append(dict(id='before.recovery_binding',scope='calculation',reason='; '.join(recovery['reasons'])))
    if not comparison['condition_satisfied']:blockers.append(dict(id='district_indicator_increase',scope='legal_scope',reason='Při změně vytápění SZTE vzrostly oba měrné ukazatele podle §7(9).'))
    return dict(method=METHOD,before_calculated=calculated,comparison=comparison,recovery_binding=recovery,
        verification=gaps,blockers=blockers,source_bound_before_after_comparison_verified=not blockers,
        after_method_acceptance_must_be_evaluated_by_main_pipeline=True,
        methods_reproved_by_this_comparison=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,before_state=BeforeState.model_json_schema(),
        source_url=legal.LAW_URL,source_locator='§7(9)',
        before_project_is_separate=True,identity_inferred_from_address=False,
        annual_energy_scalar_is_public_input=False,requires_same_explicit_EVP=True,
        after_result_requires=['configuration_sha256','services_input_sha256','cases.actual'],
        source_and_method_failures_remain_separate=True,whole_PENB_accepted=False,can_issue=False)
