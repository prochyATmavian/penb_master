"""Internal H2 independent aggregate seasonal HP H+TV pair.

Source preparation is separate from running/reviewing a year. No catalogue
SCOP, source share, mixed plant or physical electricity port is inferred from
an annual delivered/primary index. This is not a public H/PENB dispatcher.
"""
from copy import deepcopy
import hashlib
import math

from . import store, source_data, penb_workflow, penb_project_adapter as adapter
from . import penb_alternative_intake as intake, penb_alternative_cashflow as cash
from . import penb_pipeline_measures as measures, penb_seasonal_heat_pump_acceptance as hp
from . import penb_pipeline_calculation as calculation, penb_assessment_calc as assessment
from . import penb_seasonal_gas as reference_heating
from . import penb_solar_thermal_main as solar_main
from .penb_alternative_models import Study

METHOD = 'source-bound-independent-seasonal-HP-H-TV-alternative-pair-v1'
YEAR = 8760


def digest(value):
    return intake.digest(value.model_dump(mode='json') if hasattr(value, 'model_dump') else value)


def _close(a, b, label):
    if type(a) not in (float, int) or type(b) not in (float, int) or not math.isfinite(a) or not math.isfinite(b):
        raise ValueError('Nonfinite or nonnumeric HP physical operand: ' + label)
    if abs(a-b) > 16*YEAR*math.ulp(1.)*max(1., abs(a), abs(b)):
        raise ValueError('HP physical source book differs: ' + label)


def _pump_source(aux, facts, label):
    if aux is None:
        raise ValueError('Missing explicit external auxiliary input before a year: ' + label)
    for key in ('pump_power_basis', 'pump_rated_power_w', 'pump_control_factor',
            'regulation_power_w', 'other_power_w', 'operation'):
        if getattr(aux, key) != getattr(facts, key):
            raise ValueError('HP external auxiliary source differs before a year: ' + label + '.' + key)
    if hp._series(aux.operating_fraction, label, fraction=True) != hp._series(facts.operating_fraction, label, fraction=True):
        raise ValueError('HP external auxiliary source calendar differs before a year: ' + label)


def _support(c):
    if len(c.zones) != 1 or c.zone_coupling != 'uncoupled_iso52016':
        raise ValueError('The first HP pair requires one uncoupled outdoor zone.')
    if c.requirement_route is None:
        raise ValueError('The HP provider requires an explicit source-owned legal route before references.')
    if c.ground_slabs or c.ground_basements or c.ground_assemblies or c.directed_airflow:
        raise ValueError('Ground/airflow compositions are outside the initial HP pair.')
    if any(z.cooling_enabled or z.mechanical_ventilation for z in c.zones.values()):
        raise ValueError('Cooling or mechanical ventilation needs a separately reviewed HP composition.')
    if getattr(c, 'heating_emission', None) is not None or c.shared_constant_gas_evidence is not None:
        raise ValueError('Another source/emission method cannot be hidden inside this HP pair.')
    if c.seasonal_heat_pump_evidence is None:
        raise ValueError('The full seasonal H+TV source evidence is required before a year.')
    evidence = hp.validate_inputs(c, c.seasonal_heat_pump_evidence)
    if evidence.heating_allocation.generator_id == evidence.dhw_allocation.generator_id:
        raise ValueError('The initial HP pair supports independently allocated H/TV devices, not a shared source.')
    _pump_source(c.heating.auxiliary_input, evidence.heating_pump, 'heating')
    _pump_source(c.hot_water.generator.auxiliary_input, evidence.dhw_pump, 'dhw')
    return evidence


def _compile(document, configuration, workflow):
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('Complete the original source building before the HP pair.')
    compiled = adapter.compile_project(document, configuration)
    # Same original declarations/context as the main worker, not an inferred
    # absence of humidity because an output happens to contain zero energy.
    compiled['pipeline_input_features'] = deepcopy(workflow.get('features', {}))
    compiled['input_review'] = deepcopy(workflow)
    if compiled['pipeline_input_features'].get('humidity') is not False:
        raise ValueError('The first HP provider needs explicit source absence of humidity treatment.')
    if any(s.boundary != 'outdoors' for z in compiled['actual'].zones for s in z.surfaces):
        raise ValueError('The first HP pair does not admit non-outdoor thermal boundaries.')
    return compiled


def _reference_inputs(c, compiled):
    from . import penb_reference_calculation as refs
    plan = assessment.reference_plan(compiled, c)
    purposes = {'classification'} | ({'requirement'} if plan['requirement_applicable'] else set())
    if set(c.reference_heating_evidence or {}) != purposes:
        raise ValueError('HP input preflight requires exact applicable purpose-specific reference pump contracts.')
    reference_heating.validate_reference_inputs(c)
    for purpose in sorted(purposes):
        aux, binding = reference_heating.reference_input(c, purpose)
        if aux is None or binding is None:
            raise ValueError('Missing current source pump base for HP reference ' + purpose)
        hp._series(c.reference_heating_evidence[purpose].operating_fraction,
            purpose + ' reference pump calendar', fraction=True)
    references = refs.build_references(compiled, c,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=c.reference_selection_policy, boundary_contexts=c.reference_boundary_contexts)
    identities = {purpose:hashlib.sha256(references[purpose]['case'].model_dump_json().encode()).hexdigest()
        for purpose in sorted(purposes)}
    return dict(reference_plan=plan, reference_input_sha256=identities,
        actual_pump_sources_checked=True, applicable_reference_pump_sources_checked=True,
        seasonal_source_inputs_checked=True, annual_result_reviewed=False,
        method_acceptance_granted=False)


def prepare(project_id, revision, study_id, candidate_id):
    document = store.get(project_id); intake._revision(document, revision)
    preview = intake.preview(project_id, intake.PreviewRequest(revision=revision, study_id=study_id))
    if not preview['source_intake_complete']:
        raise ValueError('Complete the current H1 source intake before an HP pair.')
    document = store.get(project_id); intake._revision(document, revision)
    if digest(document) != preview['source_document_sha256']:
        raise ValueError('The source document changed during HP intake.')
    study = Study.model_validate(deepcopy(document.penb[intake.REGISTRY][study_id]))
    candidates = [c for c in study.candidates if c.id == candidate_id]
    if len(candidates) != 1:
        raise ValueError('The HP candidate does not belong to this source Study.')
    proposal = candidates[0]
    if (proposal.family != 'heat_pump' or proposal.technical.declaration != 'proposed_feasible'
            or proposal.design.provider_id != 'heat_pump_seasonal_v1'):
        raise ValueError('This provider accepts only a source-proposed independent seasonal HP design.')
    if {(t.direction,t.port_id,t.energy_basis) for t in proposal.economics.tariffs} != {('import','grid','electricity_AC')}:
        raise ValueError('The no-PV independent HP upgrade uses exactly one physical grid-AC tariff.')
    workflow = solar_main.workflow(document, penb_workflow.report(document))
    from . import penb_active_systems
    active, _ = penb_active_systems.selection(document, None)
    if active is not None:
        raise ValueError('The first HP pair cannot include an active AHU/CHP/local source.')
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('The original source configuration is incomplete.')
    from .penb_assessment_models import Assessment
    cfg = Assessment.model_validate(workflow['calculation']['configuration'])
    installed = solar_main.registered_system(document)
    source = source_data.assess(document)
    raw, _ = intake._ref(document, source, proposal.design.source_ref)
    candidate = measures.Package.model_validate(raw)
    allowed = {'heating','hot_water','seasonal_heat_pump_evidence'}
    if not {change.path.split('.')[0] for change in candidate.changes} <= allowed:
        raise ValueError('A seasonal HP candidate cannot hide changes to geometry, PV or unrelated services.')
    if candidate.included_alternative_ids or candidate.solar_designs or candidate.chp_designs:
        raise ValueError('The separate HP source design cannot already include an assessed alternative.')
    if installed is not None and any(change.path.split('.')[0] == 'hot_water' for change in candidate.changes):
        raise ValueError('An HP alternative with independent solar must keep the DHW equipment unchanged.')
    baseline = measures.Package.model_validate(preview['baseline']['full_package'])
    excluded = set(preview['baseline']['excluded_alternative_measure_ids'])
    if (set(baseline.solar_designs) | set(baseline.chp_designs)) - excluded:
        raise ValueError('The HP pair cannot discard a source-owned baseline system design.')
    retained = [change for change in baseline.changes if change.id not in excluded]
    effective = None
    if retained:
        effective = measures.Package.model_validate(dict(baseline.model_dump(mode='json'),
            changes=[change.model_dump(mode='json') for change in retained],
            measures=[m.model_dump(mode='json') for m in baseline.measures if m.id not in excluded],
            included_alternative_ids=[], alternative_measure_ids={},chp_designs={},solar_designs={}))
        before = measures.apply(cfg, effective)
    else:
        before = cfg.model_copy(deep=True)
    after = measures.apply(before, candidate)
    result = {}
    evidence_by_role = {}
    for side, current in [('before',before),('after',after)]:
        evidence_by_role[side] = _support(current)
        compiled = _compile(document, current, workflow)
        if installed is not None:
            solar_main.validate(current, installed, measures_package=effective)
            solar = hp.independent_dhw_solar(current, installed)
            compiled['pipeline_solar_thermal'] = solar.model_dump(mode='json')
        operator = _reference_inputs(current, compiled)
        result[side] = dict(configuration=current,compiled=compiled,operator=operator)
        if installed is not None:
            result[side]['solar_installed'] = solar
    if installed is not None and any(
            getattr(evidence_by_role['before'], key) != getattr(evidence_by_role['after'], key)
            for key in ('dhw_allocation', 'dhw_profile', 'hot_water', 'dhw_pump')):
        raise ValueError('An HP alternative with independent solar cannot change the DHW source evidence.')
    current = store.get(project_id); intake._revision(current, revision)
    if digest(current) != preview['source_document_sha256']:
        raise ValueError('Read-only HP compilation changed or lost the source document.')
    # Re-read raw originals after compilation; no stale H1 receipt is trusted.
    final = intake.preview(project_id, intake.PreviewRequest(revision=revision, study_id=study_id))
    if final['preview_sha256'] != preview['preview_sha256']:
        raise ValueError('Source-owned HP preparation changed during compilation.')
    return dict(method=METHOD,document=document,proposal=proposal,**result,
        binding=dict(project_id=project_id,revision=revision,study_id=study_id,candidate_id=candidate_id,
            source_document_sha256=digest(document),H1_preview_sha256=preview['preview_sha256'],
            baseline_package_sha256=digest(baseline),candidate_package_sha256=digest(candidate),
            before_configuration_sha256=digest(before),after_configuration_sha256=digest(after),
            **({'installed_solar_sha256': digest(installed)} if installed is not None else {})),
        annual_calculation_performed=False,technical_source_accepted=False,
        method_acceptance_granted=False,can_issue=False)


def physical_book(configuration, compiled, calculated, ownership_id):
    """Reconstruct physical electricity from thermal/service/source operands.

    The caller must separately freshly accept its original case, references,
    all used methods and source binding. This pure adapter does not do that.
    """
    e = _support(configuration)
    if compiled.get('pipeline_input_features',{}).get('humidity') is not False:
        raise ValueError('Physical HP book has no explicit source humidity boundary.')
    if not isinstance(calculated,dict)or not isinstance(calculated.get('cases',{}).get('actual'),dict):
        raise ValueError('Physical HP electricity needs the actual thermal/service/system case, not a statutory index.')
    services=compiled['services'];case=calculated['cases']['actual'];systems=case['systems']
    if any(k in systems for k in ('CHP_annual_physical','photovoltaic_accounting','thermal_preheater','photovoltaic_battery_subsystem')):
        raise ValueError('An active/storage/PV book cannot enter this no-PV HP adapter.')
    installed = compiled.get('pipeline_solar_thermal')
    hp.verify(configuration,case['thermal'],services,systems,e,solar_system=installed)
    c=configuration;w=c.hot_water;ids=set(c.zones);thermal=case['thermal']['hourly']
    if len(thermal)!=YEAR or set(services['zones'])!=ids:
        raise ValueError('Physical HP ports need the complete current thermal/service zones.')
    qh=[]
    for row in thermal:
        if set(row['zones'])!=ids:raise ValueError('Physical HP thermal zone ownership changed.')
        powers=[row['zones'][z]['power_w']for z in sorted(ids)]
        if any(type(v)not in(int,float)or not math.isfinite(v)for v in powers):
            raise ValueError('Physical HP thermal powers must be finite numbers.')
        qh.append(math.fsum(max(0.,v)/1000 for v in powers))
    water=[math.fsum(values)for values in zip(*[hp._series(services['zones'][z]['dhw_l'],'actual DHW liters')for z in sorted(ids)])]
    rows=systems['hourly']
    qw=[]
    solar_aux=[]
    for i, liters in enumerate(water):
        useful=liters*e.hot_water.water_capacity_kj_l_k*(w.hot_c-w.cold_c)/3600
        solar_heat = min(useful, rows[i]['solar_thermal_dhw_kwh']) if installed is not None else 0.
        solar_aux.append(rows[i]['solar_thermal_pump_kwh']+rows[i]['solar_thermal_controller_kwh']
                         if installed is not None else 0.)
        qw.append(useful+w.storage_l*w.storage_loss_wh_l_day/24000+
                  (1. if w.pipe_loss_operation=='continuous'or liters>0 else 0.)*
                  w.pipe_length_m*w.pipe_loss_wh_m_day/24000-solar_heat)
    unit_h=[v/c.heating.distribution_efficiency/c.heating.emission_efficiency/hp._factor(c.heating.seasonal_heat_pump.heating)for v in qh]
    unit_w=[v/hp._factor(w.generator.seasonal_heat_pump.dhw)for v in qw]
    aux_h,_=hp._pump(c.heating.auxiliary_input,e.heating_pump,qh)
    aux_w,_=hp._pump(w.generator.auxiliary_input,e.dhw_pump,qw)
    other=hp._series(services['other_electricity_kwh'],'unchanged source other_load')
    lighting=[math.fsum(values)for values in zip(*[hp._series(services['zones'][z]['lighting_kwh'],'source actual lighting')for z in sorted(ids)])]
    if len(rows)!=YEAR or any(type(r.get('hour_of_year'))is not int or r['hour_of_year']!=i+1 for i,r in enumerate(rows)):
        raise ValueError('Physical HP system clock must be exactly 1..8760.')
    grid=[]
    zeros=('pv_kwh','export_kwh','onsite_regulated_kwh','battery_charge_kwh','battery_discharge_kwh',
        'battery_loss_kwh','battery_soc_kwh','immersion_kwh','preheat_delivered_kwh','preheat_loss_kwh',
        'preheat_soc_kwh','balance_error_kwh','cooling_kwh','ventilation_kwh','humidity_kwh')
    for i,row in enumerate(rows):
        for key in zeros:_close(row[key],0.,'inactive '+key+' hour '+str(i+1))
        _close(row['lighting_kwh'],lighting[i],'source lighting hour '+str(i+1))
        _close(row['other_load_kwh'],other[i],'source other_load hour '+str(i+1))
        # H/TV external pumps are already included in those served end uses;
        # the additive auxiliary USES carrier port is zero. hp.verify above
        # separately checks source pump calendars/audits/end-use breakdowns.
        # The physical grid still includes each reconstructed pump exactly
        # once below; do not mistake this zero additive port for zero pumps.
        _close(row['auxiliary_kwh'],0.,'no duplicate additive auxiliary hour '+str(i+1))
        regulated=math.fsum((unit_h[i],unit_w[i],aux_h[i],aux_w[i],solar_aux[i],lighting[i]))
        expected=math.fsum((regulated,other[i]))
        _close(row['grid_regulated_kwh'],regulated,'physical regulated AC hour '+str(i+1))
        _close(row['grid_all_kwh'],expected,'physical whole-building AC hour '+str(i+1))
        grid.append(expected)
    return cash.PhysicalBook(book_type=cash.BOOK_TYPE,scope='whole_building_including_other_load',
        ownership_id=ownership_id,hour_of_year=list(range(1,YEAR+1)),other_load_profile_kwh=other,
        ports=[dict(direction='import',port_id='grid',energy_basis='electricity_AC',hourly_kwh=grid)])


def _review_energy(document,current,calculated):
    """Fresh common method chain; no H/downstream document acceptance."""
    from . import penb_reference_calculation as refs,penb_multizone_reporting as capacity
    from . import penb_recovery_binding as recovery,penb_pipeline_document_inputs as doc_inputs
    from . import penb_active_scope as scope,penb_pipeline_variant_review as variant,penb_explicit_operand_review
    cfg=current['configuration'];workflow=solar_main.workflow(document,penb_workflow.report(document))
    _support(cfg);compiled=_compile(document,cfg,workflow)
    installed = solar_main.selection(document,current.get('solar_installed'))
    if installed is not None:
        installed = hp.independent_dhw_solar(cfg, installed)
        compiled['pipeline_solar_thermal'] = installed.model_dump(mode='json')
    _reference_inputs(cfg,compiled)
    # A fresh source compile has no original-services reporting snapshot.
    # Construct the exact current expected port before its independent check;
    # a failed verify must never short-circuit this source initialization.
    expected_port=doc_inputs.build(compiled,cfg)
    plan=assessment.reference_plan(compiled,cfg)
    references=refs.build_references(compiled,cfg,requirement_regime=plan['requirement_regime']or'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    compiled.update({key:references['classification']['audit'][key]for key in refs.AUDIT_KEYS})
    fresh_capacity=capacity.reference_capacity_observations(cfg,compiled,references,source_document=document)
    blockers=[]
    if digest(fresh_capacity)!=digest(calculated['reference_capacity_acceptance_by_purpose']):
        blockers.append(dict(id='fresh_reference_capacity',reason='Result capacity context differs from current independent references.'))
    if calculated['reference_plan']!=plan:raise ValueError('HP result has different legal roles.')
    roles={'actual':(None,compiled['actual']),'reference':('classification',references['classification']['case'])}
    if plan['requirement_applicable']:roles['reference_requirement']=('requirement',references['requirement']['case'])
    if set(calculated['cases'])!=set(roles):raise ValueError('HP case has missing/extra reference roles.')
    for role,(purpose,base)in roles.items():
        variant._clock_and_engine(calculated['cases'][role],'HP_pair',role,blockers)
        rr=recovery.evaluate(cfg,dict(compiled,actual=base),calculated['cases'][role],reference=purpose is not None,purpose=purpose)
        if rr.get('verified')is not True:blockers.append(dict(id='recovery_'+role,reason=repr(rr.get('reasons'))))
    ports=doc_inputs.verify(compiled,cfg,calculated.get('document_operands'))
    if ports.get('verified')is not True or calculated.get('document_operands')!=expected_port:
        blockers.append(dict(id='fresh_service_operands',reason=repr(ports.get('reasons'))))
    blockers.extend(penb_explicit_operand_review.gaps(cfg,compiled=compiled,calculated=calculated))
    fresh=scope.report(cfg,compiled,system_cases=calculated['cases'],reference_capacity_acceptance=fresh_capacity,source_document=document)
    variant._method_rows(cfg,compiled,fresh,'HP_pair',plan,blockers)
    excluded_H=[]
    for gap in scope.gaps(cfg,compiled,system_cases=calculated['cases'],reference_capacity_acceptance=fresh_capacity,source_document=document):
        if gap.get('id')=='alternatives':excluded_H.append(gap);continue
        if gap.get('scope')=='integration'and gap.get('status')=='deferred'and gap.get('development_blocking')is False:continue
        blockers.append(gap)
    seasonal=fresh['seasonal_heat_pump_acceptance']
    if seasonal['combined']['status']!='verified_component_for_declared_scope':
        blockers.append(dict(id='fresh_HP_results',reason=seasonal['combined']['reason']))
    solar_proof = {}
    if installed is not None:
        solar = solar_main._review_selected(cfg,compiled,calculated,installed)
        solar_proof['solar_thermal_review'] = solar
        if not solar['verified']:
            blockers.append(dict(id='solar_source_feedback',reason='Solar thermal balance or source feedback differs from its independent replay.'))
    return dict(physical_energy_pair_side_verified=not blockers,blockers=blockers,
        seasonal_HP_review=seasonal,components=fresh['components'],reference_plan=plan,
        downstream_H_not_accepted_by_energy_review=excluded_H, **solar_proof)


def run(project_id,revision,study_id,candidate_id,*,progress=None,result_observer=None):
    """Internal execution entry; not exercised or accepted by cheap tests."""
    prepared=prepare(project_id,revision,study_id,candidate_id);results={};reviews={}
    for side in ('before','after'):
        current=prepared[side]
        results[side]=calculation.calculate(current['compiled'],current['configuration'],source_document=prepared['document'],
            solar_thermal=current.get('solar_installed'),
            progress=(lambda key,i,s=side:progress(s+'.'+key,i))if progress else None)
        if result_observer is not None:
            # Private server-owned persistence callback, never an approval or
            # a callback supplied by a source Study/API request.
            result_observer(side,current['configuration'],current['compiled'],results[side])
        reviews[side]=_review_energy(prepared['document'],current,results[side])
        if not reviews[side]['physical_energy_pair_side_verified']:
            raise ValueError('Current HP pair method review failed for '+side+': '+repr(reviews[side]['blockers']))
    final=prepare(project_id,revision,study_id,candidate_id)
    if final['binding']!=prepared['binding']:raise ValueError('HP source-owned pair changed during its year.')
    books={side:physical_book(prepared[side]['configuration'],prepared[side]['compiled'],results[side],project_id)for side in('before','after')}
    comparison=cash.derive_assessment(prepared['proposal'],before_book=books['before'],after_book=books['after'],
        before_nonrenewable_primary_kwh=results['before']['cases']['actual']['systems']['annual_nonrenewable_primary_kwh'],
        after_nonrenewable_primary_kwh=results['after']['cases']['actual']['systems']['annual_nonrenewable_primary_kwh'],
        energy_calculation_basis=prepared['proposal'].source_basis)
    return dict(method=METHOD,binding=prepared['binding'],cases_by_side=results,reviews=reviews,
        comparison=comparison,annual_calculation_performed=True,physical_pair_reviewed=True,
        technical_source_accepted=False,full_four_family_H_accepted=False,can_issue=False)
