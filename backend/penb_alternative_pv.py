"""Internal H2 PV pair: own full cases and physical cash ports, not a PENB.

One-zone, source-owned method6 PV can include a declared PV-only battery.
An independent installed solar thermal system can remain in both cases
without a battery, with its own hourly balance.
"""
from copy import deepcopy
import math

from . import store,source_data,penb_workflow,penb_project_adapter as adapter
from . import penb_alternative_intake as intake,penb_alternative_cashflow as cash
from . import penb_pipeline_measures as measures,penb_pv_accounting as pv_review
from . import penb_pipeline_calculation as calculation,penb_assessment_calc as assessment
from . import penb_active_scope as scope,penb_pipeline_variant_review as variant
from . import penb_solar_thermal_main
from .penb_alternative_models import Study
from .penb_solar_thermal_hourly import System as SolarThermalSystem

METHOD='source-bound-one-zone-method6-PV-alternative-pair-v1'


def digest(value):return intake.digest(value.model_dump(mode='json') if hasattr(value,'model_dump') else value)


def _support(configuration, *, allow_absent=False):
    p=configuration.pv
    absent = allow_absent and not p.capacity_kwp and p.normative_production is None and p.accounting_evidence is None
    if (len(configuration.zones)!=1 or (not absent and (p.normative_production is None or p.accounting_evidence is None))
            or p.battery_kwh!=0 or p.immersion_kw!=0 or p.export_credit
            or getattr(p,'thermal_preheater',None) is not None
            or getattr(p,'grid_export_evidence',None) is not None
            or getattr(configuration,'heating_emission',None) is not None):
        raise ValueError('This PV pair requires one zone, method6/accounting evidence, no battery proxy, preheater, emission or export-benefit.')
    sources=[]
    if configuration.shared_heating_dhw_supply is not None:
        sources.extend(configuration.shared_heating_dhw_supply.sources)
    else:
        sources.extend(configuration.heating_supply.sources if configuration.heating_supply is not None else [configuration.heating])
        if configuration.hot_water.enabled:
            sources.extend(configuration.dedicated_dhw_supply.sources if configuration.dedicated_dhw_supply is not None else [configuration.hot_water.generator])
    if any(g.carrier not in {'gas','electricity'} or g.kind=='heat_pump'
            or getattr(g,'seasonal_heat_pump',None) is not None or getattr(g,'heat_pump_profile',None) is not None for g in sources):
        raise ValueError('The initial PV cash-port adapter only accepts gas/electric sources, without heat pumps or district heat.')


def _pv_review(configuration, compiled, system_cases=None):
    if configuration.pv.battery_subsystem is None:
        return pv_review.evaluate(configuration, compiled, system_cases=system_cases)
    from . import penb_battery_project
    if system_cases is not None:
        return penb_battery_project.evaluate(configuration, compiled, system_cases=system_cases)
    # Preflight verifies source values and the production operator. Battery
    # dispatch and allocation are verified on the fresh results for each side.
    without, upstream, _ = penb_battery_project.upstream_view(configuration, compiled)
    return pv_review.evaluate(without, upstream, system_cases=None)


def _compile(document,configuration,*,workflow=None):
    # Match the established main pipeline's SOURCE declarations. Do not
    # infer absence from zero predicted consumption or an approval boolean.
    if workflow is None:
        workflow=penb_workflow.report(document)
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('Current source intake is not ready for this H case.')
    compiled=adapter.compile_project(document,configuration)
    compiled['pipeline_input_features']=deepcopy(workflow.get('features',{}))
    compiled['input_review']=deepcopy(workflow)
    return compiled


def prepare(project_id,revision,study_id,candidate_id):
    before_store=store.get(project_id);intake._revision(before_store,revision)
    preview=intake.preview(project_id,intake.PreviewRequest(revision=revision,study_id=study_id))
    if not preview['source_intake_complete']:
        raise ValueError('Complete the current H1 source intake before preparing a PV pair.')
    document=store.get(project_id);intake._revision(document,revision)
    if digest(document)!=preview['source_document_sha256']:raise ValueError('The H1 source document changed.')
    study=Study.model_validate(deepcopy(document.penb[intake.REGISTRY][study_id]))
    found=[c for c in study.candidates if c.id==candidate_id]
    if len(found)!=1:raise ValueError('The candidate does not belong to this source Study.')
    proposal=found[0]
    if (proposal.family!='renewables' or proposal.technical.declaration!='proposed_feasible'
            or proposal.design.provider_id!='renewables_pv_v1'):
        raise ValueError('This internal provider accepts only a source-proposed feasible PV design.')
    prices={(t.direction,t.port_id,t.energy_basis) for t in proposal.economics.tariffs}
    if prices!={('import','gas','fuel_LHV'),('import','grid','electricity_AC'),('actual_export','pv','electricity_AC')}:
        raise ValueError('The initial PV pair needs explicit gas-LHV, grid-AC and actual PV-export prices, including zero ports.')
    workflow=penb_solar_thermal_main.workflow(document,penb_workflow.report(document))
    from . import penb_active_systems
    selected,_=penb_active_systems.selection(document,None)
    if selected is not None:
        raise ValueError('The first PV pair does not accept active CHP/AHU/local-source compositions.')
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('The base building has no complete source-owned configuration.')
    from .penb_assessment_models import Assessment
    cfg=Assessment.model_validate(workflow['calculation']['configuration'])
    installed_solar=penb_solar_thermal_main.registered_system(document)
    if installed_solar is not None and installed_solar.method_a_store is not None:
        raise ValueError('The PV pair needs independent solar thermal without a shared solar store.')
    review=source_data.assess(document)
    candidate_raw,_=intake._ref(document,review,proposal.design.source_ref)
    candidate_package=measures.Package.model_validate(candidate_raw)
    if ({c.path.split('.')[0] for c in candidate_package.changes}!={'pv'}
            or candidate_package.solar_designs or candidate_package.chp_designs):
        raise ValueError('The candidate must change PV alone, without hidden envelope or service changes.')
    # The H1 receipt retains the whole original package and deterministic
    # before-alternative filter. Never substitute an arbitrary caller subset.
    baseline=measures.Package.model_validate(preview['baseline']['full_package'])
    excluded=set(preview['baseline']['excluded_alternative_measure_ids'])
    if (set(baseline.solar_designs) | set(baseline.chp_designs)) - excluded:
        raise ValueError('The PV pair cannot discard a source-owned baseline system design.')
    retained=[c for c in baseline.changes if c.id not in excluded]
    baseline_effective=None
    if retained:
        baseline_effective=measures.Package.model_validate(dict(baseline.model_dump(mode='json'),
            changes=[c.model_dump(mode='json') for c in retained],
            measures=[m.model_dump(mode='json') for m in baseline.measures if m.id not in excluded],
            included_alternative_ids=[],alternative_measure_ids={},chp_designs={},solar_designs={}))
        before_cfg=measures.apply(cfg,baseline_effective)
    else:before_cfg=cfg.model_copy(deep=True)
    after_cfg=measures.apply(before_cfg,candidate_package)
    _support(before_cfg,allow_absent=True);_support(after_cfg)
    prepared={}
    for role,current in [('before',before_cfg),('after',after_cfg)]:
        compiled=_compile(document,current,workflow=workflow)
        if installed_solar is not None:
            if current.pv.battery_subsystem is not None:
                raise ValueError('A PV pair with both a battery and installed solar thermal needs a joint cash-port proof.')
            penb_solar_thermal_main.validate(current,installed_solar,measures_package=baseline_effective)
            compiled['pipeline_solar_thermal']=installed_solar.model_dump(mode='json')
        operator=_pv_review(current,compiled)
        absent = current.pv.capacity_kwp == 0 and current.pv.normative_production is None
        if not absent and (operator.get('status')!='verified_component_for_declared_scope'
                or operator.get('operator_verified') is not True or operator.get('results_checked') is not False):
            raise ValueError('Current PV input/operator preflight failed for '+role+': '+repr(operator.get('reasons')))
        prepared[role]=dict(configuration=current,compiled=compiled,operator=operator)
        if installed_solar is not None:
            prepared[role]['solar_installed']=installed_solar
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('Complete the original source building before any candidate year.')
    if digest(document)!=preview['source_document_sha256']:
        raise ValueError('Read-only compilation changed the source document.')
    return dict(document=document,proposal=proposal,before=prepared['before'],after=prepared['after'],
        binding=dict(project_id=project_id,revision=revision,study_id=study_id,candidate_id=candidate_id,
            source_document_sha256=digest(document),H1_preview_sha256=preview['preview_sha256'],
            baseline_package_sha256=digest(baseline),candidate_package_sha256=digest(candidate_package),
            before_configuration_sha256=digest(before_cfg),after_configuration_sha256=digest(after_cfg),
            **({'installed_solar_sha256':digest(installed_solar)} if installed_solar is not None else {})),
        source_semantics_certified=False,annual_calculation_performed=False)


def _close(a,b,label):
    if type(a) not in (int,float) or type(b) not in (int,float) or not math.isfinite(a) or not math.isfinite(b):
        raise ValueError('Nonfinite or nonnumeric '+label)
    # Float-book summation consistency, not a normative/vendor tolerance.
    if abs(a-b)>16*8760*math.ulp(1.)*max(1.,abs(a),abs(b)):
        raise ValueError('Physical PV port does not reproduce '+label)


def physical_book(configuration,calculated,ownership_id,*,compiled=None):
    _support(configuration,allow_absent=True)
    systems=calculated['cases']['actual']['systems']
    solar_input = (compiled or {}).get('pipeline_solar_thermal')
    if solar_input is not None:
        from . import penb_alternative_solar_thermal

        if configuration.pv.battery_subsystem is not None:
            raise ValueError('A PV pair with both a battery and installed solar thermal needs a joint cash-port proof.')
        selected = SolarThermalSystem.model_validate(solar_input)
        if selected.method_a_store is not None:
            raise ValueError('The PV pair needs independent solar thermal without a shared solar store.')
        book = penb_alternative_solar_thermal.physical_book(
            configuration, compiled, calculated, ownership_id, system=selected)
        return book.model_copy(update={'ports': [p.model_copy(update={'port_id':'pv'})
            if p.direction=='actual_export' else p for p in book.ports]})
    if 'solar_thermal' in systems:
        raise ValueError('The PV cash ports require the source-bound installed solar thermal system.')
    if configuration.pv.normative_production is None:
        from . import penb_alternative_chp
        if compiled is None:
            raise ValueError('The no-PV baseline requires its source-compiled services.')
        book = penb_alternative_chp.physical_book(configuration,
            {'pipeline_active_original_services': compiled['services']}, calculated, ownership_id)
        return book.model_copy(update={'ports': [p.model_copy(update={'port_id':'pv'})
            if p.direction=='actual_export' else p for p in book.ports]})
    if any(k in systems for k in ('CHP_annual_physical','thermal_preheater','photovoltaic_thermal_store')):
        raise ValueError('The PV cash-port adapter cannot decode an active CHP or preheater composition.')
    if configuration.pv.battery_subsystem is not None:
        from . import penb_battery_book
        raw=systems.get('photovoltaic_battery_subsystem') or {}
        bound=penb_battery_book.Request.model_validate(raw.get('input'))
        if bound.spec != configuration.pv.battery_subsystem:
            raise ValueError('The battery book does not match the actual variant specification.')
        request=bound.physical
        fresh=penb_battery_book.calculate(bound)
        physical=fresh['physical']['hourly']
        grid_epb=[row['grid_epb_kwh'] for row in physical]
        grid_non_epb=[row['grid_non_epb_kwh'] for row in physical]
        grid_export=[row['grid_export_kwh'] for row in physical]
    else:
        if 'photovoltaic_battery_subsystem' in systems:
            raise ValueError('The PV pair has an undeclared battery.')
        raw=systems.get('photovoltaic_accounting') or {}
        if raw.get('input_stage')!='Actual source and service demands before PV allocation, not annual imports fitted back into an hourly profile':
            raise ValueError('Missing explicit pre-PV physical service/carrier port provenance.')
        request=pv_review.Request.model_validate(raw.get('input'))
        fresh=pv_review.calculate(request)
        grid_epb=fresh['series']['grid_epb_kwh']
        grid_non_epb=fresh['series']['grid_non_epb_kwh']
        grid_export=fresh['series']['grid_export_kwh']
    if digest(fresh)!=digest(raw.get('calculation')):
        raise ValueError('The saved PV account differs from the independently repeated physical transform.')
    nonfuel={k:v for k,v in request.other_carriers_kwh.items() if k!='gas'}
    if any(value!=0 for services in nonfuel.values() for values in services.values() for value in values):
        raise ValueError('The initial physical adapter supports LHV gas and AC electricity only.')
    if systems.get('fuel_energy_output_basis')!='net_calorific_value':
        raise ValueError('The physical gas book must explicitly be LHV.')
    gas=[math.fsum(values[i] for values in request.other_carriers_kwh.get('gas',{}).values()) for i in range(8760)]
    hourly=systems['hourly']
    if len(hourly)!=8760 or any(type(r.get('hour_of_year')) is not int or r['hour_of_year']!=i+1 for i,r in enumerate(hourly)):
        raise ValueError('Missing ordered current physical system hours.')
    grid=[];exports=[]
    for i,row in enumerate(hourly):
        g=math.fsum([grid_epb[i],grid_non_epb[i]])
        e=grid_export[i]
        _close(row['grid_all_kwh'],g,'final AC import hour '+str(i+1))
        _close(row['export_kwh'],e,'actual PV export hour '+str(i+1))
        grid.append(g);exports.append(e)
    return cash.PhysicalBook(book_type=cash.BOOK_TYPE,scope='whole_building_including_other_load',
        ownership_id=ownership_id,hour_of_year=list(range(1,8761)),
        other_load_profile_kwh=request.non_epb_electricity_kwh,
        ports=[dict(direction='import',port_id='gas',energy_basis='fuel_LHV',hourly_kwh=gas),
            dict(direction='import',port_id='grid',energy_basis='electricity_AC',hourly_kwh=grid),
            dict(direction='actual_export',port_id='pv',energy_basis='electricity_AC',hourly_kwh=exports)])


def _review_pair_methods(document,current,calculated,*,pair_label):
    from . import penb_reference_calculation as refs,penb_multizone_reporting as capacity
    from . import penb_recovery_binding as recovery,penb_pipeline_document_inputs as doc_inputs
    from . import penb_explicit_operand_review
    cfg=current['configuration']
    solar_design = current.get('solar_design')
    installed_solar = current.get('solar_installed')
    if solar_design is not None or installed_solar is not None:
        from . import penb_solar_thermal_main, penb_alternative_solar_thermal
        workflow = penb_solar_thermal_main.workflow(document, penb_workflow.report(document))
        compiled = _compile(document,cfg,workflow=workflow)
        if solar_design is not None:
            penb_alternative_solar_thermal.validate_replacement(
                solar_design, penb_solar_thermal_main.registered_system(document))
            solar = penb_alternative_solar_thermal.bind_system(solar_design,compiled,cfg)
        else:
            solar = penb_solar_thermal_main.selection(document,installed_solar)
        compiled['pipeline_solar_thermal'] = solar.model_dump(mode='json')
    else:
        compiled=_compile(document,cfg)
    if current.get('active_systems') is not None:
        compiled['pipeline_active_systems'] = current['active_systems'].model_dump(mode='json')
        compiled['pipeline_active_original_services'] = deepcopy(compiled['services'])
    expected_port=doc_inputs.build(compiled,cfg)
    plan=assessment.reference_plan(compiled,cfg);blockers=[]
    references=refs.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    compiled.update({key:references['classification']['audit'][key] for key in refs.AUDIT_KEYS})
    fresh_capacity=capacity.reference_capacity_observations(cfg,compiled,references,source_document=document)
    if digest(fresh_capacity)!=digest(calculated['reference_capacity_acceptance_by_purpose']):
        blockers.append(dict(id='fresh_reference_capacity',reason='Result capacity context differs from independently recompiled references.'))
    if calculated['reference_plan']!=plan:raise ValueError('The result legal roles differ from the fresh plan.')
    roles={'actual':(None,compiled['actual']),'reference':('classification',references['classification']['case'])}
    if plan['requirement_applicable']:roles['reference_requirement']=('requirement',references['requirement']['case'])
    if set(calculated['cases'])!=set(roles):raise ValueError('The H pair has missing/extra reference roles.')
    recovery_reviews={}
    for role,(purpose,base) in roles.items():
        variant._clock_and_engine(calculated['cases'][role],pair_label,role,blockers)
        reviewed=recovery.evaluate(cfg,dict(compiled,actual=base),calculated['cases'][role],
            reference=purpose is not None,purpose=purpose)
        recovery_reviews[role]=reviewed
        if reviewed.get('verified') is not True:
            blockers.append(dict(id='fresh_recovery_'+role,reason=repr(reviewed.get('reasons'))))
    document_review=doc_inputs.verify(compiled,cfg,calculated.get('document_operands'))
    if calculated.get('document_operands')!=expected_port or document_review.get('verified') is not True:
        blockers.append(dict(id='fresh_service_operands',reason=repr(document_review.get('reasons'))))
    blockers.extend(penb_explicit_operand_review.gaps(cfg,compiled=compiled,calculated=calculated))
    fresh=scope.report(cfg,compiled,system_cases=calculated['cases'],reference_capacity_acceptance=fresh_capacity,source_document=document)
    variant._method_rows(cfg,compiled,fresh,pair_label,plan,blockers)
    excluded_H=[]
    for gap in scope.gaps(cfg,compiled,system_cases=calculated['cases'],reference_capacity_acceptance=fresh_capacity,source_document=document):
        if gap.get('id')=='alternatives':
            # Downstream H orchestration is separate from every underlying
            # heat/service/PV/source/reference method, and is not accepted here.
            excluded_H.append(gap);continue
        if gap.get('scope')=='integration' and gap.get('status')=='deferred' and gap.get('development_blocking') is False:continue
        blockers.append(gap)
    return dict(physical_energy_pair_side_verified=not blockers,blockers=blockers,
        components=fresh['components'],fresh_recovery_by_role=recovery_reviews,
        fresh_reference_capacity=fresh_capacity,fresh_document_operands=document_review,
        downstream_H_not_accepted_by_energy_review=excluded_H,reference_plan=plan), compiled


def _review_energy(document,current,calculated):
    reviewed, compiled = _review_pair_methods(document,current,calculated,pair_label='PV_pair')
    cfg = current['configuration']
    pv = _pv_review(cfg,compiled,system_cases=calculated['cases'])
    absent = cfg.pv.capacity_kwp == 0 and cfg.pv.normative_production is None
    if not absent and (pv.get('status')!='verified_component_for_declared_scope' or pv.get('results_checked') is not True):
        reviewed['blockers'].append(dict(id='PV_pair_results',reason=repr(pv.get('reasons'))))
        reviewed['physical_energy_pair_side_verified'] = False
    if (installed := current.get('solar_installed')) is not None:
        solar = penb_solar_thermal_main._review_selected(cfg,compiled,calculated,installed)
        reviewed['solar_thermal_review'] = solar
        if not solar['verified']:
            reviewed['blockers'].append(dict(id='solar_source_feedback',
                reason='Solární bilance nebo tepelné vazby se liší.'))
            reviewed['physical_energy_pair_side_verified'] = False
    elif any('solar_thermal' in case['systems'] for case in calculated['cases'].values()):
        raise ValueError('The PV pair contains unexpected solar thermal.')
    return dict(reviewed,current_PV_review=pv)


def run(project_id,revision,study_id,candidate_id,*,progress=None,result_observer=None):
    prepared=prepare(project_id,revision,study_id,candidate_id);results={};reviews={}
    for side in ('before','after'):
        current=prepared[side]
        results[side]=calculation.calculate(current['compiled'],current['configuration'],
            source_document=prepared['document'],solar_thermal=current.get('solar_installed'),
            progress=(lambda key,i,s=side:progress(s+'.'+key,i)) if progress else None)
        if result_observer is not None:
            # Private server-owned persistence callback, never an approval or
            # a callback supplied by a source Study/API request.
            result_observer(side,current['configuration'],current['compiled'],results[side])
        reviews[side]=_review_energy(prepared['document'],current,results[side])
        if not reviews[side]['physical_energy_pair_side_verified']:
            raise ValueError('Fresh PV pair method review failed for '+side+': '+repr(reviews[side]['blockers']))
    # Re-read/recompile all original source declarations, never accept the
    # old H1 PASS or a caller-provided configuration after a long calculation.
    final=prepare(project_id,revision,study_id,candidate_id)
    if final['binding']!=prepared['binding']:raise ValueError('The source-bound PV pair changed during its calculation.')
    books={side:physical_book(prepared[side]['configuration'],results[side],project_id,compiled=prepared[side]['compiled']) for side in ('before','after')}
    derived=cash.derive_assessment(prepared['proposal'],before_book=books['before'],after_book=books['after'],
        before_nonrenewable_primary_kwh=results['before']['cases']['actual']['systems']['annual_nonrenewable_primary_kwh'],
        after_nonrenewable_primary_kwh=results['after']['cases']['actual']['systems']['annual_nonrenewable_primary_kwh'],
        energy_calculation_basis=prepared['proposal'].source_basis)
    return dict(method=METHOD,binding=prepared['binding'],cases_by_side=results,reviews=reviews,
        comparison=derived,source_semantics_certified=False,annual_calculation_performed=True,
        physical_pair_reviewed=True,full_four_family_H_accepted=False,
        main_pipeline_dispatcher_integrated=False,can_generate_complete_unsigned_penb=False,can_issue=False)
