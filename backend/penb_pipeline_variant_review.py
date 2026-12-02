"""Rebuild proposed variants and review their current used-method contexts.

No annual solver runs here and no saved combined-measures PASS is consumed.
Source declarations and method choices are reviewed by the existing current
evaluators against freshly recompiled proposals, with separate role cases.
"""
from copy import deepcopy
import hashlib
from pathlib import Path

from .models import Document
from .penb_assessment_models import Assessment
from .epb_building import Building
from . import epb_building
from . import penb_pipeline_measures as measures
from . import penb_pipeline_document_inputs as document_inputs
from . import penb_project_adapter as adapter
from . import penb_assessment_calc as calculation
from . import penb_reference_calculation as references
from . import penb_multizone_reporting as capacity
from . import penb_recovery_binding as recovery
from . import penb_active_scope as scope
from . import penb_completion as completion

VERSION='fresh-proposed-variant-method-review-1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
ERRORS=(ValueError,KeyError,TypeError,AttributeError,ArithmeticError)


def _plain(value):
    if hasattr(value,'model_dump'):return value.model_dump(mode='json')
    if isinstance(value,dict):return {str(k):_plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [_plain(v) for v in value]
    return value


def _hash(value):return document_inputs.digest(_plain(value))


def _block(rows,prefix,id_,reason,*,scope_='calculation'):
    rows.append(dict(id='variant.'+prefix+'.'+id_,variant=prefix,scope=scope_,reason=str(reason)))


def _clock_and_engine(case,prefix,key,blockers):
    """No solver replay; reject incomplete or superseded result contexts."""
    physical=case.get('physical_input');thermal=case.get('thermal') or {};systems=case.get('systems') or {}
    if not isinstance(physical,Building):
        _block(blockers,prefix,key+'.physical_input','Chybí aktuální typovaný fyzický vstup varianty.');return
    if (thermal.get('engine')!=epb_building.VERSION or
            thermal.get('implementation_sha256')!=epb_building.IMPLEMENTATION_SHA256):
        _block(blockers,prefix,key+'.thermal_revision','Tepelný výsledek varianty nepatří současné revizi řešiče.')
    if (type(thermal.get('hours_calculated')) is not int or thermal['hours_calculated']!=8760 or
            thermal.get('warmup_hours')!=744 or not isinstance(thermal.get('hourly'),list) or len(thermal['hourly'])!=8760):
        _block(blockers,prefix,key+'.thermal_calendar','Chybí úplných8760 výsledných a744 inicializačních hodin varianty.')
    hourly=systems.get('hourly')
    if (not isinstance(hourly,list) or len(hourly)!=8760 or
            any(not isinstance(r,dict) or type(r.get('hour_of_year')) is not int or r['hour_of_year']!=i+1 for i,r in enumerate(hourly))):
        _block(blockers,prefix,key+'.service_calendar','Soustavová řada varianty nemá vlastní souvislé8760 hodinové pořadí.')
    native=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
    if native!=thermal.get('input_sha256'):
        _block(blockers,prefix,key+'.thermal_input','Tepelný výsledek varianty nepatří skutečně použitému fyzickému vstupu.')


def _method_rows(cfg,compiled,review,prefix,plan,blockers):
    components=review.get('components')
    if not isinstance(components,list) or any(not isinstance(row,dict) for row in components):
        _block(blockers,prefix,'method_inventory','Čerstvý přehled použitých metod varianty chybí.');return
    ids=[r.get('id') for r in components]
    required=set(completion.BASE_COMPONENTS)
    if plan.get('requirement_applicable') is True:
        required.update({'reference_internal_aggregate_requirement','systems_reference_requirement_heating'})
    physical=review.get('physical') or {}
    if not physical.get('physical_input_known'):
        _block(blockers,prefix,'physical_model','Čerstvý přehled nepotvrzuje úplný fyzický kontext varianty.')
    if (physical.get('zone_count') or 0)>1 and getattr(compiled.get('actual'),'partitions',None):
        required.update({'multizone_operator','multizone_method_selection','multizone_delineation'})
    floor_id=scope.REFERENCE_FLOOR_MINIMUM_ID
    if physical.get('ground')=='present':required.update({'uem',floor_id})
    if len(ids)!=len(set(ids)) or not required<=set(ids):
        _block(blockers,prefix,'method_inventory','Chybí jednoznačné současné ověření některé skutečně použité metody varianty.')
    scalar=[r for r in components if r.get('id')=='uem']
    scalar_ok=len(scalar)==1 and scalar[0].get('status')=='verified_component_for_declared_scope' and scalar[0].get('applicability')=='present'
    floor=None
    if floor_id in ids:
        from . import penb_ground_acceptance
        from . import penb_sale_reference_scope
        try:
            candidate=penb_sale_reference_scope.floor_interpretation_overlay(penb_ground_acceptance.reference_floor_minimum_interpretation(cfg,compiled), cfg,compiled)
            if candidate==review.get('reference_floor_minimum_interpretation'):floor=candidate
        except ERRORS:pass
    for row in components:
        accepted=row.get('status')=='verified_component_for_declared_scope' and row.get('applicability')=='present'
        unused=row.get('status')=='not_applicable' and row.get('applicability')=='absent'
        if row.get('id')==floor_id:
            disclosed=scalar_ok and scope.reference_floor_minimum_notice_is_disclosed(row,floor)
            inactive=(scalar_ok and isinstance(floor,dict) and unused and row.get('scope')==scope.REFERENCE_FLOOR_MINIMUM_SCOPE
                and floor.get('status')=='not_applicable' and floor.get('active') is False and floor.get('blocking') is False
                and floor.get('scalar_requirement_verified') is True and floor.get('hourly_minimum_transform_verified') is False
                and floor.get('can_issue') is False)
            if disclosed or inactive:continue
            accepted=unused=False
        if not (accepted or unused):
            _block(blockers,prefix,'method.'+str(row.get('id','unknown')),row.get('reason') or 'Použitá metoda varianty nemá čerstvé ověření.',
                scope_='building_input' if row.get('status')=='input_context_missing' else 'calculation')


def _review_variant(configuration,compiled,calculated,package,source_document,prefix,blockers,*,source_H_proof=None):
    output=dict(prefix=prefix,recompiled=False,verified=False,blockers=[],role_cases={},fresh_reviews={})
    start=len(blockers)
    try:
        cfg=measures.apply(configuration,package)
        fresh=adapter.compile_project(source_document,cfg)
        from . import penb_pipeline_variant_source_binding
        penb_pipeline_variant_source_binding.bind(fresh,cfg,source_document,package,
            stage='before_alternatives' if prefix=='before_alternatives' else 'whole_package')
        # This retains the source intake's observations, not a cached method
        # approval; applicability, references and every result gate are fresh.
        fresh['input_review']=deepcopy(compiled.get('input_review',{}))
        fresh['pipeline_input_features']=deepcopy(compiled.get('pipeline_input_features',{}))
        active = None
        if compiled.get('pipeline_active_systems') or package.chp_designs:
            from . import penb_active_systems,penb_active_variants
            raw = compiled.get('pipeline_active_systems')
            active=penb_active_variants.derive(
                penb_active_systems.ActiveSystems.model_validate(raw) if raw else None, fresh,cfg,package)
            fresh['pipeline_active_systems']=active.model_dump(mode='json')
            fresh['pipeline_active_original_services']=deepcopy(fresh['services'])
        from . import penb_solar_thermal_main
        selected_solar = None
        raw_solar = compiled.get('pipeline_solar_thermal')
        if raw_solar is not None:
            raw_solar = penb_solar_thermal_main.hourly.System.model_validate(raw_solar)
        installed = penb_solar_thermal_main.selection(source_document, raw_solar)
        if package.solar_designs:
            from . import penb_alternative_solar_thermal
            design = penb_alternative_solar_thermal.validate_recommendation(
                package, fresh, cfg, installed=installed, active_systems=active)
            selected_solar = design.after_solar_thermal
        elif installed is not None:
            selected_solar = penb_solar_thermal_main.validate(
                cfg, installed, active_systems=active, measures_package=package)
        if selected_solar is not None:
            fresh['pipeline_solar_thermal'] = selected_solar.model_dump(mode='json')
        expected_port=document_inputs.build(fresh,cfg)
        plan=calculation.reference_plan(fresh,cfg)
        if type(plan.get('requirement_applicable')) is not bool:
            raise ValueError('Účel požadavkové reference varianty není jednoznačně doložen.')
        refs=references.build_references(fresh,cfg,
            requirement_regime=plan.get('requirement_regime') or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
            boundary_contexts=cfg.reference_boundary_contexts)
        if not refs.get('classification') or plan['requirement_applicable'] and not refs.get('requirement'):
            raise ValueError('Čerstvý překlad varianty neobsahuje všechny požadované referenční účely.')
        fresh.update({key:refs['classification']['audit'][key] for key in references.AUDIT_KEYS})
        capacity_review=capacity.reference_capacity_observations(cfg,fresh,refs,source_document=source_document)
        roles=[('actual',prefix,None,fresh['actual']),('reference',prefix+'_reference','classification',refs['classification']['case'])]
        if plan['requirement_applicable']:roles.append(('reference_requirement',prefix+'_reference_requirement','requirement',refs['requirement']['case']))
        elif prefix+'_reference_requirement' in calculated.get('cases',{}):
            _block(blockers,prefix,'unexpected_requirement_reference','Výsledky varianty obsahují požadavkový účel, který současný plán nepoužívá.')
        mapped={};role_bindings={}
        for key,stored_key,purpose,base in roles:
            row=(calculated.get('cases') or {}).get(stored_key)
            if not isinstance(row,dict):
                _block(blockers,prefix,key+'.missing_result','Chybí samostatný výsledný případ '+stored_key+'.');continue
            mapped[key]=row
            _clock_and_engine(row,prefix,key,blockers)
            binding=recovery.evaluate(cfg,dict(fresh,actual=base),row,reference=purpose is not None,purpose=purpose)
            role_bindings[key]=binding
            if binding.get('verified') is not True:
                _block(blockers,prefix,key+'.recovery_binding','Vstup a vratné teplo varianty nejsou svázány s čerstvým překladem: '+'; '.join(binding.get('reasons') or ['missing fresh binding']))
            output['role_cases'][key]=dict(case_key=stored_key,purpose=purpose,
                freshly_compiled_base_input_sha256=hashlib.sha256(base.model_dump_json().encode()).hexdigest(),
                result_input_sha256=(row.get('thermal') or {}).get('input_sha256'),
                thermal_rows_sha256=_hash((row.get('thermal') or {}).get('hourly')),
                systems_sha256=_hash(row.get('systems')))
        if selected_solar is not None and len(mapped) == len(roles):
            solar_review = penb_solar_thermal_main._review_selected(cfg, fresh, {'cases': mapped}, selected_solar)
            output['solar_thermal_source_review'] = solar_review
            if not solar_review['verified']:
                _block(blockers,prefix,'solar_source_feedback','Solární bilance doporučené varianty se liší.')
        observed_port=(calculated.get('case_document_operands') or {}).get(prefix)
        document_review=document_inputs.verify(fresh,cfg,observed_port)
        if observed_port!=expected_port or document_review.get('verified') is not True:
            _block(blockers,prefix,'document_operands','Dokumentové operandové řady varianty nesouhlasí s čerstvě přeloženou konfigurací a službami: '+'; '.join(document_review.get('reasons') or ['exact current port mismatch']))
        extra={}
        if calculated.get('chp_alternative_cases'):
            extra['chp_alternative_context']=scope.alternative_context(calculated,compiled['pipeline_active_systems'])
        reviewed=scope.report(cfg,fresh,system_cases=mapped,reference_capacity_acceptance=capacity_review,source_document=source_document,**extra)
        gaps=scope.gaps(cfg,fresh,system_cases=mapped,reference_capacity_acceptance=capacity_review,source_document=source_document,**extra)
        from . import penb_special_envelope_acceptance
        assemblies = {kind for kind in ('curtain_wall', 'projected_skylight')
                      if any(kind in row for row in fresh['envelope'])}
        if assemblies:
            try:
                envelope_review = penb_special_envelope_acceptance.review_variant(
                    cfg, fresh, mapped, refs, source_document, assemblies)
            except ERRORS as error:
                _block(blockers,prefix,'special_envelope_method',str(error))
            else:
                output['special_envelope_review'] = envelope_review
                covered = {'solar', 'reference_shading', 'solar_obstacle_operator_definition'}
                reviewed = dict(reviewed, components=[
                    dict(row, status='verified_component_for_declared_scope', applicability='present',
                         reason='Ověřen prostup a hodinové solární zisky všech použitých rolí této varianty.',
                         scope='current_special_envelope_variant')
                    if row['id'] in covered else row for row in reviewed['components']])
                gaps = [row for row in gaps if row['id'] not in covered]
        if source_H_proof is not None:
            from . import penb_h_study_document
            reviewed,gaps=penb_h_study_document.project_component_rows(reviewed,gaps,source_H_proof)
        _method_rows(cfg,fresh,reviewed,prefix,plan,blockers)
        deferred=[]
        for row in gaps:
            if row.get('scope')=='integration' and row.get('status')=='deferred' and row.get('development_blocking') is False:deferred.append(row)
            else:_block(blockers,prefix,'gap.'+row['id'],row['reason'],scope_=row.get('scope','calculation'))
        output.update(recompiled=True,configuration_sha256=_hash(cfg),
            compiled_configuration_sha256=fresh.get('configuration_sha256'),
            physical_source_input_sha256=hashlib.sha256(fresh['actual'].model_dump_json().encode()).hexdigest(),
            source_services_sha256=_hash(fresh['pipeline_document_original_services']),
            measures_ids=[r.id for r in package.measures],reference_plan=plan,
            document_operands_sha256=_hash(expected_port),
            fresh_reviews=dict(recovery_binding_by_role=role_bindings,reference_capacity_by_purpose=capacity_review,
                document_operands=document_review,verification_scope=reviewed,verification_gaps=gaps,deferred=deferred))
    except ERRORS as error:
        _block(blockers,prefix,'fresh_context_failed',type(error).__name__+': '+str(error))
    output['blockers']=deepcopy(blockers[start:]);output['verified']=not output['blockers']
    return output


def evaluate(configuration,compiled,calculated,package,source_document,*,source_H_request=None,_source_H_review=None):
    blockers=[];variants={}
    result=dict(version=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,applicable=package is not None,
        verified=False,blockers=blockers,variants=variants,annual_solver_calls=0,
        cached_combined_measures_review_consumed=False,whole_document_verified=False,can_issue=False)
    from . import penb_method_case_views
    try:
        if penb_method_case_views.selected(configuration,compiled):
            view_cfg=Assessment.model_validate(configuration.model_dump(mode='python')
                if isinstance(configuration,Assessment) else configuration)
            view_plan=calculation.reference_plan(compiled,view_cfg)
            case_inventory=penb_method_case_views.require_variant_request(
                calculated.get('cases') if isinstance(calculated,dict) else None,package,
                requirement_applicable=view_plan['requirement_applicable'])
            if case_inventory['separate_variant_review_required']:
                result['case_view_inventory']=case_inventory
    except ERRORS as error:
        _block(blockers,'request','case_role_inventory',str(error),scope_='calculation')
        return result
    if package is None:result['verified']=True;return result
    try:
        cfg=Assessment.model_validate(configuration.model_dump(mode='python') if isinstance(configuration,Assessment) else configuration)
        pack=measures.Package.model_validate(package.model_dump(mode='python') if isinstance(package,measures.Package) else package)
        doc=Document.model_validate(source_document.model_dump(mode='python') if isinstance(source_document,Document) else source_document)
        if not isinstance(compiled,dict) or not isinstance(calculated,dict):raise ValueError('Chybí aktuální základní překlad nebo výsledné případy.')
        if compiled.get('configuration_sha256')!=_hash(cfg):raise ValueError('Základní konfigurace opatření neodpovídá aktuálnímu překladu.')
        result['binding']=dict(configuration_sha256=_hash(cfg),package_sha256=_hash(pack),source_document_sha256=_hash(doc))
        # This proof binds the whole native before/after pair to the same
        # current source, not a result of either variant review.
        source_H_proof=None
        if source_H_request is not None:
            from . import penb_h_study_document
            source_H_proof=(_source_H_review() if _source_H_review is not None else
                penb_h_study_document.fresh(calculated,cfg,
                    source_document=doc,expected_request=source_H_request))
        variants['recommended_package']=_review_variant(cfg,compiled,calculated,pack,doc,'recommended_package',blockers,
            source_H_proof=source_H_proof)
        if pack.included_alternative_ids:
            excluded={id_ for ids in pack.alternative_measure_ids.values() for id_ in ids}
            retained=[r for r in pack.changes if r.id not in excluded]
            if retained:
                raw=pack.model_dump(mode='python');raw.update(changes=[r.model_dump(mode='python') for r in retained],
                    measures=[r.model_dump(mode='python') for r in pack.measures if r.id not in excluded],
                    included_alternative_ids=[],alternative_measure_ids={},chp_designs={},solar_designs={})
                before=measures.Package.model_validate(raw)
                variants['before_alternatives']=_review_variant(cfg,compiled,calculated,before,doc,'before_alternatives',blockers,
                    source_H_proof=source_H_proof)
            else:
                main=(calculated.get('cases') or {}).get('actual');baseline=(calculated.get('cases') or {}).get('before_alternatives')
                ports=calculated.get('case_document_operands') or {}
                same=bool(isinstance(main,dict) and isinstance(baseline,dict) and _hash(main)==_hash(baseline)
                    and 'actual' in ports and ports.get('before_alternatives')==ports['actual'])
                if not same:_block(blockers,'before_alternatives','unchanged_actual_binding','Bez opatření K1–3 musí být výchozí stav K4 přesně hlavním skutečným případem i jeho dokumentovými operandy.')
                variants['before_alternatives']=dict(prefix='before_alternatives',verified=same,recompiled=False,
                    reuses_main_actual=True,parent_fresh_actual_gate_required=True,removed_K4_measure_ids=sorted(excluded),
                    case_sha256=_hash(main) if isinstance(main,dict) else None,
                    configuration_sha256=_hash(cfg),document_operands_sha256=_hash(ports.get('actual')))
    except ERRORS as error:_block(blockers,'request','invalid_context',type(error).__name__+': '+str(error),scope_='building_input')
    unique={(r['id'],r['scope'],r['reason']):r for r in blockers}
    result['blockers']=list(unique.values());result['verified']=not result['blockers']
    return result
