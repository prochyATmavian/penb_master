"""Bounded source-before-year census, never an annual/method approval.

Only the already supported one-zone SALE shared-gas/dry-VZT/PV composition
is selected. Outside it the previous preflight is retained verbatim. Inside,
every component must be source/operator-ready or one exact result-dependent
leaf with freshly recomputed input evidence. This never changes a raw row.
"""
from copy import deepcopy
import hashlib
import json
import math

METHOD='source-bound-sale-gas-PV-all-component-preannual-census-v1'
PASS='verified_component_for_declared_scope'
PV_SCOPE='single_building_hourly_method6_PV_EPB_self_consumption_no_storage_no_export_benefit'
EXPECTED={
    'ground':'present','interzone':'absent','cooling':'absent',
    'mechanical_ventilation':'present','humidity':'absent','lighting':'present',
    'solar':'absent','pv':'present','storage':'absent','uem':'present',
    # floor activation is determined afresh from the current scalar.
    'reference_ground_hourly_minimum':None,'actual_ventilation_port':'present',
    'thermal':'present','reference_u':'present','capacity':'present',
    'reference_internal_aggregate_classification':'present',
    'reference_H_coefficient':'present','reference_ventilation':'present',
    'reference_ventilation_fans':'present','supply_air':'absent',
    'passive_balanced_heat_recovery':'present','systems_actual_heating':'present',
    'systems_reference_classification_heating':'present',
    'systems_reference_requirement_heating':'absent','systems':'present',
}
PENDING={
    'pv':('input_context_missing',PV_SCOPE),
    'systems_actual_heating':('method_evidence_missing','selected_actual_heating'),
    'systems_reference_classification_heating':('method_evidence_missing','classification_reference_heating'),
    'systems':('method_evidence_missing','all_used_system_components'),
}


def _hash(v):
    return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


CONTEXT_VERSION='immutable-source-candidate-provider-context-v1'
CONTEXT_KEYS={'version','study_id','candidate_id','provider_id','source_document_identity',
    'configuration_sha256','source_study_sha256'}


def _context_candidate(document,current,study_id,candidate_id,provider_id):
    from .penb_alternative_models import Study
    from . import penb_alternative_intake as intake,penb_useful_area_binding as identities
    cfg=current['configuration'];compiled=current['compiled'];identity=identities.document_identity(document)
    if _hash(compiled.get('source_document_identity'))!=_hash(identity) or compiled.get('configuration_sha256')!=_hash(cfg.model_dump(mode='json')):
        raise ValueError('Provider context has another/stale current source document or configuration.')
    try:study=Study.model_validate(document.penb[intake.REGISTRY][study_id])
    except (KeyError,TypeError,ValueError)as error:raise ValueError('Provider context has no current complete typed source Study.')from error
    found=[c for c in study.candidates if c.id==candidate_id]
    if(study.id!=study_id or len(found)!=1 or found[0].technical.declaration!='proposed_feasible'
            or found[0].design is None or found[0].design.provider_id!=provider_id):
        raise ValueError('Provider context candidate/provider differs from the immutable source Study.')
    return dict(version=CONTEXT_VERSION,study_id=study_id,candidate_id=candidate_id,provider_id=provider_id,
        source_document_identity=identity,configuration_sha256=compiled['configuration_sha256'],
        source_study_sha256=_hash(study.model_dump(mode='json')))


def _provider_context(document,current):
    if 'provider_context'not in current:return None
    context=current['provider_context']
    if not isinstance(context,dict)or set(context)!=CONTEXT_KEYS or context.get('version')!=CONTEXT_VERSION:
        raise ValueError('Malformed immutable provider context; do not fall back outside census.')
    fresh=_context_candidate(document,current,context['study_id'],context['candidate_id'],context['provider_id'])
    if _hash(fresh)!=_hash(context):raise ValueError('Stale/foreign provider context does not match current source/configuration/Study.')
    return fresh


def bind_provider_context(current,document,study_id,candidate_id,provider_id):
    """Called only by the server-owned typed Study dispatcher, not a client."""
    context=_context_candidate(document,current,study_id,candidate_id,provider_id)
    if 'provider_context'in current and _provider_context(document,current)!=context:
        raise ValueError('Do not overwrite a different immutable provider route.')
    return dict(current,provider_context=context)


def _document_plan(document,context):
    if context is None:return None
    registry=(document.penb or{}).get('H_document_plans',{})
    if not isinstance(registry,dict):raise ValueError('The H document plan registry is malformed.')
    if context['study_id']not in registry:return None
    from .penb_h_study_document import HDocumentPlan
    try:plan=HDocumentPlan.model_validate(registry[context['study_id']])
    except (ValueError,TypeError)as error:raise ValueError('The present H document plan is malformed.')from error
    if plan.study_id!=context['study_id']:
        raise ValueError('The present H document plan belongs to another source Study.')
    return plan


def selected(document,current):
    # Validate the route BEFORE deciding outside: relabelling PV as HP must
    # not suppress a missing-source failure. No required evidence is a switch.
    context=_provider_context(document,current)
    plan=_document_plan(document,context)
    c=current['configuration'];p=current['compiled']
    from .penb_solar_thermal_main import registered_system
    return(context is not None and plan is not None and context['provider_id']=='renewables_pv_v1'
        and c.requirement_route is not None and c.requirement_route.purpose=='existing_sale_or_rent'
        and p.get('pipeline_active_systems')is None and registered_system(document) is None)


def _series(v,label,*,fraction=False,positive=False):
    a=v if isinstance(v,list)else[v]*8760
    if len(a)!=8760 or any(type(x)not in(int,float)or not math.isfinite(x)
            or x<0 or positive and x<=0 or fraction and x>1 for x in a):
        raise ValueError('Invalid explicit source8760 series: '+label)
    return a


def _aux(aux,facts,label):
    if aux is None:raise ValueError('Missing explicit auxiliary source: '+label)
    keys=('pump_power_basis','pump_rated_power_w','pump_control_factor',
        'regulation_power_w','other_power_w','operation')
    if any(getattr(aux,k)!=getattr(facts,k)for k in keys):
        raise ValueError('Auxiliary actual/evidence operands differ: '+label)
    if aux.pump_power_basis!='control_adjusted_average' or aux.pump_control_factor not in(1.,.83,.54):
        raise ValueError('This census admits documented controlled operating means only: '+label)
    time=_series(aux.operating_fraction,label+'.time',fraction=True)
    if time!=_series(facts.operating_fraction,label+'.source_time',fraction=True):
        raise ValueError('Auxiliary source calendars differ: '+label)
    # This is an INPUT power/clock check. No predicted H demand, fictitious
    # thermal year, operating-hour result or annual auxiliary kWh is created.
    base=aux.pump_rated_power_w/aux.pump_control_factor
    return dict(source_mean_w=aux.pump_rated_power_w,unregulated_equivalent_mean_w=base,
        control_factor=aux.pump_control_factor,operation=aux.operation,
        declared_clock_sha256=_hash(time),actual_power_if_running_w=aux.pump_rated_power_w+aux.regulation_power_w+aux.other_power_w,
        reference_power_if_running_w=.54*base+aux.regulation_power_w+aux.other_power_w,
        annual_operating_time_or_energy_checked=False)


def _clock(zones):
    rows={}
    for z in zones:
        if z.warmup_hours!=744 or len(z.hours)!=9504 or len(z.hours[744:])!=8760:
            raise ValueError('The typed source clock must retain744 warmup plus8760 annual input hours.')
        rows[z.id]=dict(warmup_hours=744,input_hours=9504,annual_input_hours=8760,
            annual_input_hours_sha256=_hash([h.model_dump(mode='json')for h in z.hours[744:]]))
    return rows


def _original_hashes(value):
    if isinstance(value,dict):
        out={value['sha256']}if set(value)=={'title','edition','sha256','locator'}else set()
        for v in value.values():out.update(_original_hashes(v))
        return out
    if isinstance(value,list):return set().union(*(_original_hashes(v)for v in value))if value else set()
    return set()


def _collect(document,current,full_report):
    """Only live typed inputs/current original bytes enter this collector."""
    from . import source_data,penb_workflow,penb_alternative_pv as pv
    from . import penb_shared_constant_gas_proof as gas,penb_seasonal_gas as seasonal
    from . import penb_reference_calculation as refs,penb_assessment_calc as calc
    from . import penb_multizone_reporting as capacity,penb_active_scope as scope
    from . import penb_useful_area_binding as identities,penb_measures_proposals as originals
    from . import penb_verification_scope as closed
    c=current['configuration'];compiled=deepcopy(current['compiled'])
    provider_context=_provider_context(document,current)
    if provider_context is None or provider_context['provider_id']!='renewables_pv_v1':
        raise ValueError('This collector requires its current source-owned PV provider route.')
    document_plan=_document_plan(document,provider_context)
    if document_plan is None:raise ValueError('This collector belongs only to the explicit H document workflow.')
    source=source_data.assess(document)
    if not source['ready']:raise ValueError('Current Facts/pages/original bytes are not ready.')
    from . import penb_alternative_intake as intake
    registered,_=intake._whole(document,source,intake.target(provider_context['study_id']))
    if _hash(registered)!=provider_context['source_study_sha256']:
        raise ValueError('Provider context source Study is not owned by a current whole source Fact.')
    from . import penb_h_study_document as hdoc
    raw_plan,plan_binding=intake._whole(document,source,hdoc.target(provider_context['study_id']))
    if(_hash(raw_plan)!=_hash(document_plan.model_dump(mode='json'))
            or document_plan.source_basis.sha256 not in set(plan_binding['source_hashes'].values())):
        raise ValueError('The H document plan lacks its current full source Fact/basis ownership.')
    workflow=penb_workflow.report(document)
    if not workflow['calculation']['ready_for_working_preview']:raise ValueError('Whole current source workflow is not ready.')
    if compiled.get('source_document_identity')!=identities.document_identity(document):
        raise ValueError('Current compiled/source document identity differs.')
    if compiled.get('configuration_sha256')!=_hash(c.model_dump(mode='json')):
        raise ValueError('Current compiled/configuration identity differs.')
    pv._support(c)
    if any(z.cooling_enabled for z in c.zones.values())or compiled['actual'].partitions or compiled['actual'].internal_masses:
        raise ValueError('The source composition exceeds this one-zone H/TV/PV scope.')
    e,s=gas.validate_inputs(c,c.shared_constant_gas_evidence)
    if set(compiled['services']['zones'])!=set(c.zones):
        raise ValueError('Current services/thermal source clock inventory differs.')
    thermal_clock=_clock(compiled['actual'].zones)
    for zid,v in compiled['services']['zones'].items():_series(v['dhw_l'],'DHW source '+zid)
    availability={k:_series(getattr(s,k),k,fraction=k=='available_hours',positive=True)
        for k in('heating_available_kw','dhw_available_kw','available_hours')}
    pumps=dict(heating=_aux(c.heating.auxiliary_input,e.heating_pump,'H'),
        dhw=_aux(c.hot_water.generator.auxiliary_input,e.dhw_pump,'TV'))
    seasonal.validate_reference_inputs(c)
    plan=calc.reference_plan(compiled,c)
    if plan['requirement_applicable']is not False or plan['requirement_regime']is not None:
        raise ValueError('The source must retain genuine SALE requirement N/A.')
    references=refs.build_references(compiled,c,requirement_regime='nzeb_2022',
        requirement_applicable=False,selection_policy=c.reference_selection_policy,boundary_contexts=c.reference_boundary_contexts)
    if references.get('classification')is None or references.get('requirement')is not None:
        raise ValueError('Current classification-only reference inventory differs.')
    ref=references['classification']
    if ref.get('purpose')!='classification'or ref['audit']['parameters']['purpose']!='classification' or ref['thermal_input_sha256']!=_hash(ref['case'].model_dump(mode='json')):
        raise ValueError('Current reference purpose/native operands differ.')
    aux,binding=seasonal.reference_input(c,'classification')
    if aux is None or binding is None or binding.get('purpose')!='classification':
        raise ValueError('Current classification H pump source is missing.')
    _series(aux.operating_fraction,'reference H source time',fraction=True)
    original_hashes=_original_hashes(dict(shared=e.model_dump(mode='json'),source=s.model_dump(mode='json'),
        reference_heating=c.reference_heating_evidence['classification'].model_dump(mode='json'),
        heating_aux=c.heating.auxiliary_input.model_dump(mode='json'),dhw_aux=c.hot_water.generator.auxiliary_input.model_dump(mode='json')))
    observed={h:originals._original_sources(document,h)for h in sorted(original_hashes)}
    compiled.update({k:ref['audit'][k]for k in refs.AUDIT_KEYS})
    cap=capacity.reference_capacity_observations(c,compiled,references,source_document=document)
    fresh=scope.report(c,compiled,system_cases=None,reference_capacity_acceptance=cap,source_document=document)
    if _hash(fresh)!=_hash(full_report):raise ValueError('Full report differs from a freshly recomputed source-only report.')
    pvproof=fresh.get('photovoltaic_accounting_acceptance')or{}
    pv_ready=(pvproof.get('status')==PASS and pvproof.get('phase')=='inputs_and_operator_only'
        and pvproof.get('operator_verified')is True and pvproof.get('results_checked')is False
        and all(pvproof.get(k)is True for k in('PV_plane_verified','production_verified','non_EPB_profile_verified'))
        and pvproof.get('required_reference_purposes')==['classification']and pvproof.get('reasons')==[]
        and pvproof.get('configuration_sha256')==compiled['configuration_sha256'])
    actual_air=fresh.get('actual_ventilation_acceptance')or{};ref_air=fresh.get('reference_ventilation_acceptance')or{}
    air_ready=(actual_air.get('status')==PASS and actual_air.get('phase')=='inputs_and_operator_only'
        and all(actual_air.get(k)is True for k in('actual_ventilation_operator_verified','current_hour_matrix_addition_verified','actual_fans_verified'))
        and actual_air.get('reasons')==[] and ref_air.get('status')==PASS and ref_air.get('phase')=='inputs_and_operator_only'
        and ref_air.get('reference_operator_verified')is True and ref_air.get('reference_fans_verified')is True and ref_air.get('reasons')==[])
    shared=fresh.get('shared_constant_gas_acceptance')or{};systems=fresh.get('systems_acceptance')or{}
    gas_ready=(shared.get('required_roles')==['actual','classification']
        and shared.get('unsupported_used_components')==[]
        and systems.get('selected_method')=='declared_seasonal_constant_shared_H_TV'
        and (systems.get('source_preservation')or{}).get('verified')is True)
    scalar=fresh.get('existing_sale_reference_context_review')or{}
    floor=fresh.get('reference_floor_minimum_interpretation')or{}
    floor_row=next((r for r in fresh['components']if r['id']=='reference_ground_hourly_minimum'),None)
    floor_ready=(scalar.get('verified')is True and scalar.get('scalar',{}).get('status')==PASS
        and floor.get('scalar_requirement_verified')is True and floor.get('blocking')is False
        and(floor.get('active')is False or floor_row is not None and closed.reference_floor_minimum_notice_is_disclosed(floor_row,floor)))
    return dict(fresh_full_report_sha256=_hash(fresh),source_document_sha256=_hash(document.model_dump(mode='json')),
        immutable_provider_context=provider_context,
        typed_H_document_plan_sha256=_hash(document_plan.model_dump(mode='json')),
        configuration_sha256=compiled['configuration_sha256'],required_roles=['actual','classification'],
        PV_source_operator_ready=pv_ready,gas_source_operator_ready=gas_ready,ventilation_source_operators_ready=air_ready,
        scalar_Uem_and_floor_source_ready=floor_ready,reference_case_sha256=ref['thermal_input_sha256'],
        pump_inputs=pumps,reference_heating_input_audit=binding,original_source_bytes=observed,
        typed_thermal_input_clock=thermal_clock,
        available_source_series_sha256={k:_hash(v)for k,v in availability.items()},
        remaining_result_obligations=['actual and classification H+TV8760 fuel/auxiliary/time coverage','actual and classification PV/grid/carrier books','actual fan/room/domain/quality results','classification fan results','full systems composition with no double counting'],
        annual_solver_calls=0,energy_result_reviewed=False,full_PENB_accepted=False,can_issue=False)


def _classify(full_report,proof):
    """Pure control algebra; production evaluate always creates its own proof."""
    raw=full_report.get('components');blockers=[];rows=[]
    if not isinstance(raw,list):raw=[];blockers.append(dict(id='inventory',reason='Missing full component list.'))
    ids=[r.get('id')for r in raw if isinstance(r,dict)]
    if len(ids)!=len(raw)or len(ids)!=len(set(ids))or set(ids)!=set(EXPECTED):
        blockers.append(dict(id='inventory',reason='Missing, duplicate or unknown component identities.',observed=ids))
    if proof.get('fresh_full_report_sha256')!=_hash(full_report)or proof.get('required_roles')!=['actual','classification']:
        blockers.append(dict(id='current_source',reason='Current full report or applicable source roles are not bound.'))
    for row in raw:
        if not isinstance(row,dict):continue
        ident=row.get('id');mode='results_pending'if ident in PENDING else'input_operator_required'
        reasons=[];pending=False
        if ident not in EXPECTED:reasons.append('Unknown component is never an admitted result leaf.')
        elif EXPECTED[ident]is not None and row.get('applicability')!=EXPECTED[ident]:reasons.append('Current source applicability differs.')
        if ident in PENDING:
            if(row.get('status'),row.get('scope'))!=PENDING[ident]:reasons.append('This is not the exact current missing-results leaf.')
            required=['PV_source_operator_ready']if ident=='pv'else['gas_source_operator_ready']
            if ident=='systems':required+=['PV_source_operator_ready','ventilation_source_operators_ready']
            if any(proof.get(k)is not True for k in required):reasons.append('A current required source/operator proof is missing.')
            pending=not reasons
        elif ident in EXPECTED:
            if ident in('uem','reference_ground_hourly_minimum'):
                if proof.get('scalar_Uem_and_floor_source_ready')is not True:reasons.append('Uem/floor must be source-verified/disclosed before the year.')
            accepted=(row.get('status')==PASS and row.get('applicability')=='present')
            absent=(row.get('status')=='not_applicable'and row.get('applicability')=='absent')
            disclosed=(ident=='reference_ground_hourly_minimum'and proof.get('scalar_Uem_and_floor_source_ready')is True
                and row.get('status')=='active_reference_floor_minimum_interpretation_disclosed'and row.get('applicability')=='present')
            if not(accepted or absent or disclosed):reasons.append('A source/input/operator failure is not results_pending.')
        state='preyear_blocker'if reasons else'results_pending'if pending else'source_operator_ready'
        rows.append(dict(id=ident,category=mode,state=state,raw_component=deepcopy(row),reasons=reasons))
        if reasons:blockers.append(dict(id=ident,reason='; '.join(reasons),raw_status=row.get('status')))
    # The aggregate is pending only if the complete remaining inventory is
    # independently ready/pending. It cannot hide a failed unrelated method.
    if blockers:
        for row in rows:
            if row['id']=='systems'and row['state']=='results_pending':
                row.update(state='preyear_blocker',reasons=['Another required source/operator component is blocked.'])
    return dict(method=METHOD,scope='one_zone_SALE_shared_constant_gas_passive_dry_VZT_PV_no_storage',
        source_admission_ready=not blockers,blockers=blockers,components=rows,source_operator_proofs=deepcopy(proof),
        raw_full_report=deepcopy(full_report),annual_calculation_performed=False,energy_result_reviewed=False,
        calculation_methods_accepted=False,full_four_family_H_accepted=False,whole_PENB_accepted=False,can_issue=False)


def evaluate(document,current,full_report,source_operator_proofs=None):
    """Return the previous preflight AND the current complete census."""
    base=deepcopy(source_operator_proofs)if source_operator_proofs is not None else{}
    try:
        if not selected(document,current):return source_operator_proofs
        proof=_collect(document,current,full_report)
        census=_classify(full_report,proof)
    except (ValueError,KeyError,TypeError,AttributeError,OSError)as error:
        census=dict(method=METHOD,source_admission_ready=False,blockers=[dict(id='source_operator_context',reason=str(error))],
            components=[],raw_full_report=deepcopy(full_report),annual_calculation_performed=False,
            energy_result_reviewed=False,calculation_methods_accepted=False,whole_PENB_accepted=False,can_issue=False)
    old_ready=base.get('static_source_methods_prepared')is True
    prior=deepcopy(base);base['previous_static_source_preflight']=prior;base['full_component_source_admission']=census
    base['static_source_methods_prepared']=old_ready and census['source_admission_ready']
    base['blockers']=[*prior.get('blockers',[]),*census['blockers']]
    base.update(annual_calculation_performed=False,energy_result_reviewed=False,full_four_family_H_accepted=False,can_issue=False)
    return base


def overlay(base_result,document,current,full_report):
    """Exact additive return hook; outside this scope return base by identity."""
    return evaluate(document,current,full_report,base_result)
