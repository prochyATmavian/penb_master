"""Explicit PENB case orchestration reusing closed thermal/service primitives.

Unlike the legacy workbench this runs actual, required reference roles and an
explicitly supplied combined package only: no default gas retrofit or COP3.2.
The method review is independently recomputed and not granted by this runner.
"""
import copy
import math
from . import penb_mixed_boundary_area
from . import penb_capacity,penb_constructions,penb_standards_review
from .penb_assessment_calc import (reference_plan,coupled_systems,envelope_indicator,prepare_shared_ground_envelopes,
    classification,verification_gaps)


def validate_heating_emission_dispatch(configuration, *, cooling_profiles, active_systems):
    """Reject dispatchers that cannot consume the native two-pass emission result."""
    if getattr(configuration, 'heating_emission', None) is None and getattr(configuration, 'heating_emissions_by_zone', None) is None:
        return
    if cooling_profiles or (active_systems is not None and active_systems.chp):
        raise ValueError('Hodinové sdílení EN 15316-2 s aktivní VZT, kogenerací nebo předepsaným chlazením vyžaduje společný výpočet.')
    if active_systems is not None and 'actual' in active_systems.ahu:
        from .penb_active_coupling import validate_emission_configuration
        validate_emission_configuration(configuration, active_systems)


def calculate(compiled,configuration,*,progress=None,source_document=None,measures_package=None,cooling_profiles=None,active_systems=None,solar_thermal=None,solar_alternative_design=None,prepared_references=None,_report_section_e=True):
    validate_heating_emission_dispatch(configuration, cooling_profiles=cooling_profiles, active_systems=active_systems)
    from .penb_fitout_heat_water import bind as fitout_heat_water_zones
    from .penb_fitout_humidity import active_zones as active_humidity_zones, feedback_zones, validate_configuration as fitout_humidity_zones
    future_heat,future_water=fitout_heat_water_zones(configuration)
    future_humidity=fitout_humidity_zones(configuration)
    active_humidity=active_humidity_zones(configuration)
    humidity_feedback={zid:design for zid,design in feedback_zones(configuration).items() if zid not in active_humidity}
    if (future_heat or future_water or future_humidity) and (
            cooling_profiles or active_systems is not None and active_systems.chp):
        raise ValueError('Budoucí vytápění, TV a úprava vlhkosti s kogenerací nebo podrobným chlazením vyžadují samostatně přiřazené služby.')
    protected_floors=compiled.get('cold_store_floor_audit',{})
    if feedback_zones(configuration) and (protected_floors or configuration.heating_emission is not None
            or configuration.heating_emissions_by_zone is not None):
        raise ValueError('Citelné teplo úpravy vlhkosti potřebuje společnou bilanci s ochranou podlahy nebo dvouprůchodovým sdílením.')
    if protected_floors and (measures_package is not None or cooling_profiles or active_systems is not None
            or solar_alternative_design is not None or configuration.include_gain_attribution
            or configuration.heating_emission is not None or configuration.heating_emissions_by_zone is not None):
        raise ValueError('Tato kombinace s ochranou podlahy vyžaduje vlastní přejímku hodinového účtování.')
    solar_context=None
    solar_handoff=None
    if source_document is not None or solar_thermal is not None or solar_alternative_design is not None:
        from . import penb_solar_thermal_main
        if source_document is None:
            raise ValueError('Solární termika vyžaduje původní zdrojový projekt.')
        solar=penb_solar_thermal_main.selection(source_document,solar_thermal)
        if solar_alternative_design is not None:
            from .penb_alternative_solar_thermal import bind_system, validate_replacement
            validate_replacement(solar_alternative_design, solar)
            solar = bind_system(solar_alternative_design, compiled, configuration)
        if solar is not None:
            if protected_floors:
                raise ValueError('Souběh solární termiky s ochranou podlahy vyžaduje vlastní přejímku hodinového účtování.')
            penb_solar_thermal_main.validate(configuration,solar,cooling_profiles=cooling_profiles,
                active_systems=active_systems,measures_package=measures_package)
            solar_context=penb_solar_thermal_main.context(configuration,solar)
            solar_handoff=penb_solar_thermal_main.project_handoff(configuration,solar)
            compiled['pipeline_solar_thermal']=solar.model_dump(mode='json')
    if ((scope := configuration.hot_water.shared_detailed_scope) is not None
            and scope.solar_store is not None and solar_context is None):
        raise ValueError('Výpočet musí převzít doložený společný solární zásobník TV.')
    from . import penb_reference_calculation as refs
    from . import penb_reference_hvac
    services=compiled['services'];area=compiled['energy_reference_area_m2']
    from . import penb_local_cold_main
    local_cold_selected=penb_local_cold_main.selected(active_systems)
    if humidity_feedback and local_cold_selected:
        raise ValueError('Citelné teplo úpravy vlhkosti potřebuje vlastní návaznost na lokální výrobu a chlazení.')
    from . import penb_pipeline_document_inputs
    document_operands=penb_pipeline_document_inputs.build(compiled,configuration)
    if cooling_profiles:
        compiled['pipeline_cooling_profiles']={key:value.model_dump(mode='json') for key,value in cooling_profiles.items()}
        compiled['pipeline_cooling_original_services']=copy.deepcopy(services)
    if active_systems is not None:
        compiled['pipeline_active_systems']=active_systems.model_dump(mode='json')
        compiled['pipeline_active_original_services']=copy.deepcopy(services)
    plan=reference_plan(compiled,configuration)
    if protected_floors:
        roles=('actual','classification','requirement') if plan['requirement_applicable'] else ('actual','classification')
        for floor in protected_floors.values():
            if 'energy_accounting' not in floor or any('passive_ground' not in floor['roles'].get(role,{}) for role in roles):
                raise ValueError('Pracovní PENB s ochrannou rovinou vyžaduje doložené zařazení elektřiny a pasivní podlahu v každé výpočtové roli.')
    references=prepared_references
    if references is None:
        # Direct callers and separately configured variants prepare their own roles.
        references=refs.build_references(compiled,configuration,
            requirement_regime=plan['requirement_regime'] or 'nzeb_2022',requirement_applicable=plan['requirement_applicable'],
            selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
    hvac_inputs=penb_reference_hvac.prepare(compiled,references,
        active_systems=active_systems,cooling_profiles=cooling_profiles)
    ground_envelopes=prepare_shared_ground_envelopes(compiled,configuration,references)
    if local_cold_selected:
        if cooling_profiles:
            raise ValueError('A local/cold design cannot duplicate a separate prescribed cooling dispatch.')
        penb_local_cold_main.validate_role_origins(active_systems,configuration,compiled,references)
    from . import penb_multizone_reporting
    reference_capacity_acceptance=penb_multizone_reporting.reference_capacity_observations(
        configuration,compiled,references,source_document=source_document)
    classification_reference=references['classification']
    reference_case=classification_reference['case']
    compiled.update({key:classification_reference['audit'][key] for key in refs.AUDIT_KEYS})
    cases={}
    case_keys={'actual':'actual','classification':'reference','requirement':'reference_requirement'}
    planned_cases=[(case_keys[role],inputs.case) for role,inputs in hvac_inputs.items()]
    from . import penb_detailed_shading_binding
    penb_detailed_shading_binding.validate(configuration,compiled,planned_cases)
    if cooling_profiles:
        import hashlib
        thermal_cases = {'actual': compiled['actual'], 'classification': reference_case}
        if references['requirement'] is not None:
            thermal_cases['requirement'] = references['requirement']['case']
        compiled['pipeline_cooling_original_thermal_sha256_by_role'] = {
            role: hashlib.sha256(thermal_cases[role].model_dump_json().encode()).hexdigest()
            for role in cooling_profiles}
    for role,inputs in hvac_inputs.items():
        key=case_keys[role]
        case=inputs.case
        profile=inputs.cooling_profile
        calculator=coupled_systems;extra={}
        if humidity_feedback and inputs.active_ahu is None:
            from .penb_fitout_humidity_coupling import coupled_systems as humidity_coupled
            calculator=humidity_coupled
            if solar_context is not None and role=='actual':
                extra['solar_context']=solar_context
            elif solar_context is not None and solar_context['system'].method_a_store is not None:
                extra['reference_solar_system']=solar_context['system']
        elif solar_context is not None and role=='actual' and active_systems is not None:
            from .penb_active_coupling import coupled_systems as active_coupled
            calculator=active_coupled
            extra.update(active_systems=active_systems,compiled=compiled,solar_context=solar_context)
        elif solar_context is not None and role=='actual':
            calculator=penb_solar_thermal_main.coupled_systems
            extra['solar_context']=solar_context
        elif (solar_context is not None and solar_context['system'].method_a_store is not None
                and (active_systems is None or role not in set(active_systems.ahu)|set(active_systems.chp))):
            from .penb_solar_shared_reference import coupled_systems as shared_store_reference
            calculator=shared_store_reference
            extra['solar_system']=solar_context['system']
        elif local_cold_selected:
            calculator=penb_local_cold_main.coupled_systems
            extra.update(designs=active_systems,compiled=compiled)
        elif active_systems is not None and (inputs.active_ahu is not None or role in active_systems.chp):
            from .penb_active_coupling import coupled_systems as active_coupled
            calculator=active_coupled;extra.update(active_systems=active_systems,compiled=compiled,cooling=profile)
        elif profile is not None:
            from .penb_pipeline_coupling import coupled_systems as selected_coupled
            calculator=selected_coupled;extra['cooling']=profile
        # Specialized calculators retain the original source inputs and
        # select reference flows at their own service accounting boundary.
        role_services = inputs.services if calculator is coupled_systems else services
        cases[key]=calculator(case,role_services,configuration,**extra,
            is_reference=role!='actual',reference_purpose=role if role!='actual' else None,
            progress=(lambda i,k=key:progress(k,i)) if progress else None)
    penb_detailed_shading_binding.validate_results(configuration,compiled,cases,planned_cases)
    combined_review=None;combined_configuration=None;combined_compiled=None;alternative_baseline=None
    if measures_package is not None:
        from . import penb_pipeline_measures,penb_project_adapter
        if source_document is None:raise ValueError('Opatření vyžaduje původní zdrojový projekt.')
        combined_configuration=penb_pipeline_measures.apply(configuration,measures_package)
        combined_compiled=penb_project_adapter.compile_project(source_document,combined_configuration)
        from . import penb_pipeline_variant_source_binding
        penb_pipeline_variant_source_binding.bind(combined_compiled,combined_configuration,source_document,measures_package)
        combined_compiled['input_review']=copy.deepcopy(compiled.get('input_review',{}))
        if cooling_profiles:raise ValueError('Společný soubor opatření s předepsaným chladicím provozem potřebuje vlastní nové provozní zadání; původní nesmí být přeznačeno.')
        from . import penb_active_variants
        combined_active=penb_active_variants.derive(active_systems,combined_compiled,combined_configuration,measures_package)
        combined_solar_design = None
        if measures_package.solar_designs:
            from . import penb_alternative_solar_thermal
            combined_solar_design = penb_alternative_solar_thermal.validate_recommendation(
                measures_package, combined_compiled, combined_configuration,
                installed=solar_thermal, active_systems=combined_active)
        # H needs complete case and service results, while E describes the
        # assessed building. Do not replay the E-only perturbations for H.
        combined_calculated=calculate(combined_compiled,combined_configuration,source_document=source_document,
            solar_thermal=solar_thermal,solar_alternative_design=combined_solar_design,
            progress=(lambda key,i:progress('recommended_package.'+key,i)) if progress else None,
            active_systems=combined_active,_report_section_e=False)
        cases['recommended_package']=combined_calculated['cases']['actual']
        if measures_package.included_alternative_ids:
            excluded={id_ for ids in measures_package.alternative_measure_ids.values() for id_ in ids}
            retained=[change for change in measures_package.changes if change.id not in excluded]
            if not retained:
                cases['before_alternatives']=cases['actual']
                alternative_baseline=dict(document_operands=document_operands,scope=None,verification=[],recovery_binding=None,
                    configuration_sha256=compiled['configuration_sha256'],source='unchanged_actual_no_steps_1_to_3')
            else:
                before_package=measures_package.model_copy(update=dict(changes=retained,
                    measures=[m for m in measures_package.measures if m.id not in excluded],
                    included_alternative_ids=[],alternative_measure_ids={},chp_designs={},solar_designs={}))
                before_cfg=penb_pipeline_measures.apply(configuration,before_package)
                before_compiled=penb_project_adapter.compile_project(source_document,before_cfg)
                penb_pipeline_variant_source_binding.bind(before_compiled,before_cfg,source_document,before_package,stage='before_alternatives')
                before_compiled['input_review']=copy.deepcopy(compiled.get('input_review',{}))
                before_active=penb_active_variants.derive(active_systems,before_compiled,before_cfg,before_package)
                before_result=calculate(before_compiled,before_cfg,source_document=source_document,solar_thermal=solar_thermal,
                    progress=(lambda key,i:progress('before_alternatives.'+key,i)) if progress else None,
                    active_systems=before_active,_report_section_e=False)
                cases['before_alternatives']=before_result['cases']['actual']
                from . import penb_recovery_binding
                alternative_baseline=dict(document_operands=before_result['document_operands'],
                    scope=before_result['verification_scope'],verification=before_result['verification'],
                    recovery_binding=penb_recovery_binding.evaluate(before_cfg,before_compiled,before_result['cases']['actual']),
                    configuration_sha256=before_compiled['configuration_sha256'],source='actual_recompiled_steps_1_to_3')
                for key,value in before_result['cases'].items():
                    if key!='actual':cases['before_alternatives_'+key]=value
    env_actual=ground_envelopes.get('actual') or envelope_indicator(compiled,cases['actual']['physical_input'],configuration=configuration)
    # Keep the ISO M2 system-specific room need explicit. Hygienic-air M5
    # coil/source energy is already in the service books and is not added to
    # a room need a second time or silently presented as a BASIC calculation.
    heating_need_views={}
    if active_systems is not None and active_systems.ahu:
        from . import penb_basic_need_view as need_view
        from .penb_active_systems import digest as active_digest
        for key,_ in planned_cases:
            role='classification' if key=='reference' else 'requirement' if key=='reference_requirement' else 'actual'
            profile=active_systems.ahu.get(role)
            if profile is None:continue
            areas={z.id:configuration.document_data.zone_reference_areas_m2[z.id]
                for z in cases[key]['physical_input'].zones if not z.unconditioned}
            selection=need_view.SystemSpecificNeedSelection(method=need_view.CURRENT_METHOD,
                source_review_sha256=need_view.REVIEW_SHA256,
                assessment_boundary='on_site_hygienic_AHU_M5_separate_from_conditioned_space_M2',
                project_application_basis=profile.source_basis,
                typical_use_basis=dict(title='Current source-bound compiled service hours',
                    edition='Current PENB compiler profile selection',locator='Original service inputs; the separate typical-use method review remains required',
                    sha256=active_digest(compiled['pipeline_active_original_services'])),
                reference_area_basis=dict(title='Current externally sourced energy reference area',
                    edition='Source-bound project intake',locator='Current compiled energy_reference_area_binding and document zone areas',
                    sha256=active_digest(compiled.get('energy_reference_area_binding'))))
            heating_need_views[key]=need_view.system_specific_need_view(
                cases[key]['physical_input'],cases[key]['thermal'],
                compiled_origin=compiled['actual'] if role=='actual' else references[role]['case'],
                role=role,profile=profile,
                services=compiled['pipeline_active_original_services'],selection=selection,
                reference_areas_m2=areas,systems_ledger=cases[key]['systems'])
        if measures_package is not None:
            for key,value in combined_calculated.get('heating_need_views',{}).items():
                heating_need_views['recommended_package' if key=='actual' else 'recommended_package_'+key]=value
    reference_envelopes={};reference_primaries={};reference_calculations={}
    actual_zones={z.id:z for z in compiled['actual'].zones}
    for purpose,item in references.items():
        if item is None:continue
        key='reference' if purpose=='classification' else 'reference_requirement'
        row=cases[key];zones=[]
        for z in row['thermal']['zones']:
            meta=services['zones'][z['id']];actual_zone=actual_zones[z['id']]
            if not refs._conditioned(actual_zone):continue
            zone_area=configuration.document_data.zone_reference_areas_m2[z['id']] if configuration.document_data is not None else meta['area_m2']
            zones.append(dict(id=z['id'],residential=meta['residential'],reference_area_m2=zone_area,reference_heating_need_kwh=z['annual_heating_need_kwh']))
        if key in heating_need_views:
            operands=need_view.reference_reduction_inputs(heating_need_views[key],purpose=purpose)
            if operands!=zones:raise ValueError('The reference reduction changed its same-role M2 heating need, use or source area.')
        reference_primaries[purpose]=refs.primary_for_reference(item,zones,row['systems']['reference_primary_accounting_kwh'])
        reference_envelopes[purpose]=ground_envelopes.get(purpose) or envelope_indicator(compiled,row['physical_input'],reference_u=item['limits'],configuration=configuration,
            reference_bridge_delta_u=item['audit']['parameters']['thermal_bridge_delta_u_w_m2k'],reference_purpose=purpose)
        reference_calculations[purpose]=dict(case_key=key,purpose=purpose,requirement_regime=item['requirement_regime'],
            **(dict(reference_physical_storage_audit=row['systems']['reference_physical_storage_audit'])
               if 'reference_physical_storage_audit' in row['systems'] else {}),
            thermal_input_sha256=item['thermal_input_sha256'],thermal_result_input_sha256=row['thermal']['input_sha256'],
            parameters=item['audit']['parameters'],audit=item['audit'],
            annual_heating_need_kwh=row['thermal']['annual_heating_need_kwh'],annual_cooling_need_kwh=row['thermal']['annual_cooling_need_kwh'],
            annual_delivered_kwh=row['systems']['annual_delivered_kwh'],
            nonrenewable_primary_reference_kwh=reference_primaries[purpose]['nonrenewable_primary_reference_kwh'],
            complete_reference_calculation_accepted=False)
    env_reference=reference_envelopes['classification'];primary=reference_primaries['classification']
    indicator_envelopes={'actual':env_actual,'reference':env_reference}
    if measures_package is not None:
        indicator_envelopes['recommended_package']=combined_calculated['envelope_actual']
    indicators={key:classification(cases[key]['systems'],cases['reference']['systems'],area,
        reference_primary=primary['nonrenewable_primary_reference_kwh'],mean_u_actual=envelope['mean_u_w_m2k'],
        mean_u_reference=env_reference['mean_u_w_m2k']) for key,envelope in indicator_envelopes.items()}
    requirement_indicators=None
    if references['requirement'] is not None:
        ref_sys=cases['reference_requirement']['systems'];actual_sys=cases['actual']['systems']
        requirement_indicators={
            'nonrenewable_primary':dict(actual=actual_sys['annual_nonrenewable_primary_kwh']/area,reference=reference_primaries['requirement']['nonrenewable_primary_reference_kwh']/area),
            'delivered':dict(actual=actual_sys['annual_delivered_kwh']/area,reference=ref_sys['annual_delivered_kwh']/area),
            'mean_u':dict(actual=env_actual['mean_u_w_m2k'],reference=reference_envelopes['requirement']['mean_u_w_m2k'])}
    savings={}
    if measures_package is not None:
        from . import penb_pipeline_measures
        savings['recommended_package']=penb_pipeline_measures.savings(cases['actual'],cases['recommended_package'],measures_package)
    ranked=[]  # Operational sensitivity is a separate explicit task, not statutory document input.
    from . import penb_measures
    alternatives=[penb_measures.calculate(item) for item in configuration.alternative_assessments]
    covered={item.system for item in configuration.alternative_assessments}
    alternative_review=dict(assessments=alternatives,
        missing_systems=sorted({'renewables','cogeneration','district_heat','heat_pump'}-covered),
        complete_inputs=len(covered)==4 and all(row['status']!='incomplete' for row in alternatives),
        underlying_energy_methods_validated=False,automatic_research_scenarios_are_normative_assessments=False)
    interior_gains=None
    from . import penb_gain_attribution,penb_active_scope
    source_ledger=penb_gain_attribution.build_source_ledger(compiled['actual'],cases['actual']['physical_input'],
        services,cases['actual']['applied_recoveries_kwh'])
    if source_ledger['complete']:
        for zid,row in source_ledger['zones'].items():
            services['zones'][zid]['hourly_gain_sources_w']=copy.deepcopy(row['sources_w'])
            services['zones'][zid]['gain_sources_stage']='actually_applied_coupled_actual_input'
    section_e_active_source = None
    section_e_humidity_replay = None
    standalone_humidity_feedback = humidity_feedback and (active_systems is None or 'actual' not in active_systems.ahu)
    section_e_attribution = _report_section_e and configuration.include_gain_attribution
    if section_e_attribution and not standalone_humidity_feedback:
        if progress:progress('gain_counterfactual',0)
        counterfactual_solver=None
        if active_systems is not None and 'actual' in active_systems.ahu:
            from . import penb_active_variants
            counterfactual_solver=lambda case:penb_active_variants.thermal_counterfactual(case,active_systems,configuration,
                compiled['pipeline_active_original_services'])
        from . import penb_section_e_signed
        interior_gains=penb_section_e_signed.route(configuration,compiled,cases['actual'],
            source_document=source_document,source_ledger=source_ledger,services=services,
            thermal_calculator=counterfactual_solver)
        from . import penb_section_e_heating_gains
        annual_heating_gains = penb_section_e_heating_gains.calculate(cases['actual'],services,
            light_fractions=penb_section_e_heating_gains.lighting_fractions(configuration),
            thermal_calculator=counterfactual_solver)
        if annual_heating_gains is not None:
            interior_gains['section_E']['heating_annual_gains'] = annual_heating_gains
            if counterfactual_solver is not None:
                section_e_active_source = compiled['pipeline_active_systems']
    if _report_section_e and standalone_humidity_feedback:
        from . import penb_section_e_humidity,penb_section_e_heating_gains
        if progress and configuration.include_gain_attribution:progress('gain_counterfactual',0)
        balance=penb_section_e_humidity.calculate(cases['actual'],include_load_effect=configuration.include_gain_attribution)
        interior_gains=dict(actual_input_sha256=balance['input_sha256'],section_E=dict(
            humidity_sensible_balance=balance,scope_supported=False,data_available=False,
            blocking_reasons=['Místní úprava vlhkosti vyžaduje vlastní přejímku ročních tepelných toků.']))
        if configuration.include_gain_attribution:
            section_e_humidity_replay=penb_section_e_humidity.replay_for(cases['actual'],configuration,services)
            annual_heating=penb_section_e_heating_gains.calculate(cases['actual'],services,
                light_fractions=penb_section_e_heating_gains.lighting_fractions(configuration),
                humidity_replay=section_e_humidity_replay)
            if annual_heating is not None:
                interior_gains['section_E']['heating_annual_gains']=annual_heating
    elif _report_section_e and cases['actual']['systems'].get('fitout_humidity_coupling') is not None:
        from . import penb_section_e_humidity
        balance=penb_section_e_humidity.calculate(cases['actual'],include_load_effect=configuration.include_gain_attribution)
        if interior_gains is None:
            interior_gains=dict(actual_input_sha256=balance['input_sha256'],section_E=dict(scope_supported=False,data_available=False))
        interior_gains['section_E']['humidity_sensible_balance']=balance
    if section_e_attribution and any(zone.cooling_capacity_w > 0 for zone in cases['actual']['physical_input'].zones):
        from . import penb_section_e_outdoor_air, penb_section_e_active_air
        active_source = ((configuration,active_systems) if active_systems is not None
            and 'actual' in active_systems.ahu else None)
        air_services = compiled['pipeline_active_original_services'] if active_source else services
        outdoor_air = penb_section_e_outdoor_air.calculate(cases['actual'], air_services, include_envelope=True,
            cooling_reference_area_m2=area, active_source=active_source,
            **(dict(humidity_replay=section_e_humidity_replay) if section_e_humidity_replay else {}))
        if outdoor_air is not None:
            interior_gains['section_E']['cooling_outdoor_air'] = outdoor_air
            if outdoor_air.get('method') in penb_section_e_active_air.METHODS:
                section_e_active_source = compiled['pipeline_active_systems']
    document_context={}
    case_document_operands={'actual':document_operands}
    if measures_package is not None:
        from . import penb_pipeline_measures,penb_recovery_binding
        document_context['recommended_package']=penb_pipeline_measures.reporting(measures_package,cases['recommended_package']['thermal']['input_sha256'])
        document_context['alternatives_evaluation_scope']=penb_pipeline_measures.alternatives_context(measures_package,cases['recommended_package']['thermal']['input_sha256'],
            baseline_physical_sha256=cases['before_alternatives']['thermal']['input_sha256'] if alternative_baseline else None)
        case_document_operands['recommended_package']=combined_calculated['document_operands']
        if alternative_baseline:case_document_operands['before_alternatives']=alternative_baseline['document_operands']
        combined_review=dict(configuration_sha256=combined_compiled['configuration_sha256'],
            recovery_binding=penb_recovery_binding.evaluate(combined_configuration,combined_compiled,cases['recommended_package']),
            scope=combined_calculated['verification_scope'],
            verification=combined_calculated['verification'],
            reference_capacity_acceptance_by_purpose=combined_calculated['reference_capacity_acceptance_by_purpose'],
            reference_calculations=combined_calculated['reference_calculations'])
        for key,value in combined_calculated['cases'].items():
            if key!='actual':cases['recommended_package_'+key]=value
    h_records={};h_extra={}
    if active_systems is not None and active_systems.alternative_chp and measures_package is not None:
        from . import penb_chp_alternative
        if measures_package.included_alternative_ids:
            raise ValueError('This CHP H upgrade comparison requires a post-steps-1–3 package before inclusion of an alternative; selected final candidate designs require their own explicit package.')
        for ident,proposal in combined_active.alternative_chp.items():
            key='alternative_chp_'+ident
            current=penb_chp_alternative.run(proposal=proposal,
                baseline_case=cases['recommended_package'],configuration=combined_configuration,
                compiled=combined_compiled,active_systems=combined_active,
                progress=(lambda i,k=key:progress(k,i)) if progress else None)
            cases[key]=current['candidate_case']
            h_records[ident]=dict(proposal=proposal.model_dump(mode='json'),
                baseline_case_key='recommended_package',candidate_case_key=key,
                review_context=penb_chp_alternative.make_review_context(
                    configuration=combined_configuration,compiled=combined_compiled,
                    active_systems=combined_active,source_active_systems=active_systems,
                    baseline_case=cases['recommended_package'],candidate_case=cases[key],
                    candidate_case_key=key),paired_review=current['paired_review'])
            alternatives=[current['assessment'] if row['id']==ident else row for row in alternatives]
        alternative_review=dict(alternative_review,assessments=alternatives,
            complete_inputs=len(covered)==4 and all(row['status']!='incomplete' for row in alternatives),
            selected_source_bound_CHP_pair_calculated=True)
        h_extra['chp_alternative_context']=penb_active_scope.alternative_context(dict(
            cases=cases,chp_alternative_cases=h_records,combined_measures_review=combined_review),
            active_systems.model_dump(mode='json'))
    return dict(document_operands=document_operands,case_document_operands=case_document_operands,document_context=document_context,combined_measures_review=combined_review,
        module_3_hvac_handoff=penb_reference_hvac.describe(hvac_inputs),
        **(dict(module_3_dhw_handoff=compiled['services']['shared_detailed_dhw_scope'])
            if 'shared_detailed_dhw_scope' in compiled['services'] else {}),
        **(dict(module_3_solar_handoff=solar_handoff) if solar_handoff is not None else {}),
        **(dict(chp_alternative_cases=h_records) if h_records else {}),
        alternative_baseline_review=alternative_baseline,cases=cases,indicators=indicators,savings=savings,sensitivity=ranked,envelope_actual=env_actual,envelope_reference=env_reference,envelope_elements=compiled['envelope'],
        **penb_mixed_boundary_area.report_fields(compiled),
        interior_gain_attribution=interior_gains,
        **(dict(section_e_active_source=section_e_active_source) if section_e_active_source is not None else {}),
        **(dict(heating_need_views=heating_need_views) if heating_need_views else {}),
        reference_capacity_acceptance_by_purpose=reference_capacity_acceptance,
        alternative_review=alternative_review,reference_capacity_audit=compiled['reference_capacity_audit'],internal_capacity_audit=compiled.get('internal_capacity_audit',{}),
        hvac_gain_fraction_audit=compiled.get('hvac_gain_fraction_audit',{}),glazing_u_audit=compiled.get('glazing_u_audit',{}),
        lighting_audit=compiled.get('lighting_audit',{}),
        internal_gain_fraction_audit=compiled.get('internal_gain_fraction_audit',{}),
        air_properties_audit=compiled.get('air_properties_audit',{}),
        **(dict(passive_heat_recovery_scope=dict(
            audit=cases['actual']['thermal'].get('passive_heat_recovery_audit',{}),
            ventilation_sensitivity_evaluated=False,
            ventilation_sensitivity_limitation='OAT flow changes are outside the declared design-or-off operating point; other sensitivities and automatic thermal variants are recomputed.',
            current_hour_recomputed_for_variants_and_counterfactual=True,
            full_normative_validation=False)) if any(z.passive_balanced_heat_recovery is not None for z in compiled['actual'].zones) else {}),
        construction_capacity_calculations={k:penb_capacity.calculate(v.capacity_input) for k,v in configuration.constructions.items() if v.capacity_input is not None},
        construction_calculations={k:penb_constructions.calculate(v.assembly) for k,v in configuration.constructions.items() if v.assembly is not None},
        reference_primary=primary,reference_primary_by_purpose=reference_primaries,
        reference_calculations=reference_calculations,envelope_references_by_purpose=reference_envelopes,
        requirement_indicators=requirement_indicators,reference_plan=plan,
        verification=penb_active_scope.gaps(configuration,compiled,system_cases=cases,
            reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document,**h_extra),energy_reference_area_m2=area,
        verification_scope=penb_active_scope.report(configuration,compiled,system_cases=cases,
            reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document,**h_extra),
        reference_value_audit=compiled.get('reference_value_audit',{}),reference_shading_audit=compiled.get('reference_shading_audit',[]),
        **(dict(refrigerated_envelope_audit=compiled['refrigerated_envelope_audit']) if 'refrigerated_envelope_audit' in compiled else {}),
        **(dict(ground_floor_construction_checks=compiled['ground_floor_construction_checks']) if 'ground_floor_construction_checks' in compiled else {}),
        **(dict(cold_store_floor_audit=protected_floors) if protected_floors else {}),
        reference_glazing_optics_audit=compiled.get('reference_glazing_optics_audit',[]),solar_audit=compiled.get('solar',{}),
        standards_access_review=penb_standards_review.summary(),
        standards_clause_reviews={k:penb_standards_review.review(k) for k in penb_standards_review.REVIEWS},
        status='unsigned_working_draft',can_issue=False,full_czech_penb_validated=False,energyplus_used=False,
        signature_block=dict(specialist_name='',authorization_number='',preparation_date='',signature=''))
