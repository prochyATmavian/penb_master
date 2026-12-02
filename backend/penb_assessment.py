"""Project-to-document working calculation, separate from normative receipts."""
import csv,gzip,hashlib,io,json,os,sys,time,zipfile
from pathlib import Path
from . import store,penb,penb_climate,penb_profiles,penb_project_adapter as adapter,penb_assessment_calc as calc
from . import penb_assessment_models as models,penb_constructions,penb_workflow,penb_document,penb_capacity,penb_enex,penb_passive_heat_recovery
from .epb_workbench import canonical,sha

VERSION='cz-penb-working-assessment-1'
SOURCE_FILES=sorted(p.name for p in Path(__file__).parent.glob('*.py'))
SOURCE_HASHES={name:sha(Path(__file__).parent/name) for name in SOURCE_FILES}
RUNTIME=dict(python=sys.version.split()[0])
import numpy,scipy
RUNTIME.update(numpy=numpy.__version__,scipy=scipy.__version__)
RUNTIME['blas_threads']={k:os.environ.get(k) for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']}
IMPLEMENTATION_SHA256=hashlib.sha256(canonical(dict(files=SOURCE_HASHES,runtime=RUNTIME))).hexdigest()
SOURCES={'Vyhláška 264/2020 Sb.':'https://www.e-sbirka.cz/sb/2020/264','MPO klima a profily':penb_climate.SOURCE,'EPB Center - zveřejněné postupy':'https://epb.center/document/demo-en-iso-52016-1/',
    'EPB Center - nezávislé příklady transpozice':'https://epb.center/document/demo-en-iso-52010-1/',
    'ISO transpozice - původní odborná studie, nikoli plná norma':'https://www.mdpi.com/1996-1073/14/14/4371',
    'ČAS - české referenční konstrukce 2025':'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=520674',
    'ČAS - tepelná bilance a ruční stínění':'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210'}
SOURCES['ČAS - aktuální osvětlení EN15193-1+A1']='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=513061'
SOURCES['ČAS - české typické parametry osvětlení A.5']='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032'
SOURCES['ČAS - nepřetržitá modulace elektrického TČ']='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=509871'


def schema():
    from . import penb_solar_thermal15316
    from .penb_temperature_control import TemperatureControl
    from . import penb_thermal_store15316
    from . import penb_thermal_store_project
    from . import penb_zone_delineation
    from . import penb_cooling_source
    from . import penb_surface_lag,penb_heat_pump_seasonal,penb_gain_attribution,penb_supply_air,penb_passive_heat_recovery
    from . import penb_reference_ventilation,penb_pv15316,penb_pv_accounting,penb_seasonal_heat_pump_acceptance,penb_pv_storage,penb_pv_export_project,penb_battery_project
    return dict(version=VERSION,configuration=models.Assessment.model_json_schema(),run=models.RunRequest.model_json_schema(),profiles=penb_profiles.catalogue(),sources=SOURCES,
        temperature_control=dict(configuration_path='zones.<zone_id>.temperature_control',
            schema=TemperatureControl.model_json_schema(),default='operative',
            reference_policy='same declared quantity, independently compiled per purpose',
            air_method_normative_acceptance=False),
        solar_thermal=penb_solar_thermal15316.contract(),
        prescribed_ventilation_supply=penb_supply_air.contract(),
        predictive_passive_heat_recovery=penb_passive_heat_recovery.contract(),
        reference_ventilation=penb_reference_ventilation.contract(),
        actual_ventilation_verification=dict(
            configuration_path='zones.<zone_id>.passive_balanced_heat_recovery',
            result_path='verification_scope.actual_ventilation_acceptance',
            thermal_composition_path='verification_scope.actual_ventilation_thermal_composition',
            service_composition_path='verification_scope.ventilation_services_composition',
            scope='One heated zone, native CSN EN16798 dry balanced design/off, two equal per-fan SFP operands; residential EN13141 unit or source-declared EN308 core.',
            hourly_CSV_fields=['passive_supply_temperature_c','passive_return_hr_temperature_c'],
            input_preview_is_not_result_acceptance=True,
            server_recomputes_source_operator_and_hourly_result_checks=True,
            public_approval_flag=False,whole_AHU_or_product_authentication=False,can_issue=False),
        photovoltaic_production=penb_pv15316.contract(),
        photovoltaic_accounting=penb_pv_accounting.contract(),
        photovoltaic_storage_physics=penb_pv_storage.contract(),
        thermal_storage=penb_thermal_store15316.contract(),
        photovoltaic_thermal_preheater=penb_thermal_store_project.contract(),
        photovoltaic_battery_subsystem=penb_battery_project.contract(),
        photovoltaic_grid_export=penb_pv_export_project.contract(),
        solar_verification=dict(
            configuration_path='solar_evidence',
            evidence_schema=models.SolarEvidence.model_json_schema(),
            result_path='verification_scope.solar_acceptance',
            scope='Source-bound one-zone sensible H, explicit complete MPO/Perez inputs and cardinal glazing; explicit separate C5 aggregate-total or literal ISO52016 Eq69 coefficient operator, without silently identifying their factor definitions.',
            server_recomputes_all_hourly_irradiance_optics_and_heat_ledgers=True,
            input_preview_is_not_result_acceptance=True,
            public_approval_flag=False,
            detailed_obstacle_and_simplified_total_shading_are_not_compounded=True,
            can_issue=False),
        previous_surface_zone_coupling=penb_surface_lag.contract(),
        multizone_verification=dict(
            configuration_path='zone_coupling', supported_operator='uncoupled_iso52016',
            preview_path='multizone_acceptance', result_path='verification_scope.multizone_acceptance',
            source_bound_useful_area_required=True,
            zoning_input=penb_zone_delineation.contract(),
            actual_and_both_applicable_reference_contexts_checked=True,
            physical_partition_inventory_is_not_CR165_convention=True,
            scope='Conditioned zones, solid standard-class partitions, adiabatic model-centre cuts; no interzone airflow or unconditioned-neighbour shortcut.',
            public_approval_flag=False,full_thermal_solver_verified=False,can_issue=False),
        cooling_verification=penb_cooling_source.contract(),
        seasonal_heat_pump=dict(method=penb_heat_pump_seasonal.METHOD,
            calculation=penb_heat_pump_seasonal.Request.model_json_schema(),
            generator_field='seasonal_heat_pump',heating_source_performance_basis='seasonal_operating_factor',
            evidence_path='seasonal_heat_pump_evidence',
            evidence_schema=penb_seasonal_heat_pump_acceptance.SeasonalHeatPumpEvidence.model_json_schema(),
            result_path='verification_scope.seasonal_heat_pump_acceptance',
            input_preview_is_not_result_acceptance=True,
            independent_actual_and_reference_hourly_result_review=True,
            actual_factors_never_inherited_by_reference=True,
            note='Separate source-backed H and DHW operating factors; external auxiliaries once, internal electricity already included; no default coefficient or catalogue SCOP substitution.'),
        heating_gain_reporting=dict(method=penb_gain_attribution.SECTION_E_METHOD,
            enable_configuration_field='include_gain_attribution',
            result_path='interior_gain_attribution.section_E',
            source_url=penb_gain_attribution.SOURCE,
            separate_internal_gain_sources=list(penb_gain_attribution.SOURCE_KEYS),
            additional_annual_thermal_run=True,
            reporting_period='Heating hours of the counterfactual without interior gains',
            envelope_row_includes_separately_audited_air_furniture_storage=True,
            unsupported_features=['configured_cooling','directed_airflow','pressure_infiltration','interzone_interfaces'],
            daily_source_allocation_is_approximate=True,
            legacy_daily_diagnostic_only=True,
            annual_reporting=dict(method='section-e-heating-gains-annual-all-removal-orders-v1',
                result_path='interior_gain_attribution.section_E.heating_annual_gains',
                source_groups=['solar','people','lighting_technology'],
                retained_source_combinations=8,removal_order_average=6,
                interzone_losses_audited_separately=True,
                fresh_result_review='case_readiness.section_E_reporting_review',
                reporting_review_is_not_thermal_method_acceptance=True),
            calculation_methods_accepted=False,can_issue=False),
        documentary_equipment_reporting=dict(
            configuration_field='document_data.equipment_metadata',
            source_url=penb_document.PROTOCOL,
            generators_bound_to_selected_branch_and_source_id=True,
            ventilation_and_lighting_bound_to_zone_id=True,
            each_record_requires_source_basis=True,
            shared_device_is_one_record_for_multiple_services=True,
            nominal_power_is_not_available_power_or_thermal_peak=True,
            missing_metadata_is_not_inferred=True,
            changes_energy_calculation=False,
            data_completeness_is_not_method_acceptance=True,
            calculation_methods_accepted=False,can_issue=False),
        construction_calculation=penb_constructions.schema(),capacity_input=penb_capacity.Capacity.model_json_schema(),enex=penb_document.enex_status(),evidence_workflow=penb_workflow.contract(),
        can_issue=False,full_czech_penb_validated=False,energyplus_used=False,
        meaning='Skutečný celý pracovní průchod z geometrie projektu do nepodepsaného PDF; neověřený návrh nenahrazuje vydaný PENB.')


def cold_store_floor_thermal(doc,body,role,*,include_hourly=False):
    if doc.revision!=body.revision:
        raise ValueError('Konflikt revizí hodinového ověření ochranné roviny.')
    cfg=body.configuration
    if cfg is None:
        raise ValueError('Hodinové ověření ochranné roviny vyžaduje výslovné zadání.')
    compiled=adapter.compile_project(doc,cfg)
    floors=compiled.get('cold_store_floor_audit')
    if not floors:
        raise ValueError('Model neobsahuje doloženou ochrannou rovinu mrazírenské podlahy.')
    case=compiled['actual']
    envelope_options={}
    if role!='actual':
        from . import penb_reference_calculation as refs
        plan=calc.reference_plan(compiled,cfg)
        if role=='requirement' and not plan['requirement_applicable']:
            raise ValueError('V zadaném režimu chybí samostatná požadavková reference.')
        reference=refs.build_reference(compiled,cfg,purpose=role,
            requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
        case=reference['case']
        envelope_options=dict(reference_u=reference['limits'],reference_purpose=role,
            reference_bridge_delta_u=reference['audit']['parameters']['thermal_bridge_delta_u_w_m2k'])
    from . import epb_building,penb_cold_store_floor,penb_refrigerated_envelope
    systems_accounting=None
    accounting_declared=any('energy_accounting' in floor for floor in floors.values())
    if accounting_declared:
        if cfg.heating_emission is not None or cfg.heating_emissions_by_zone is not None:
            raise ValueError('Ochrana podlahy a podrobné sdílení tepla vyžadují společnou přejímku.')
        services=compiled['services'] if role=='actual' else adapter.reference_service_flows(compiled['services'])
        coupled=calc.coupled_systems(case,services,cfg,is_reference=role!='actual',
            reference_purpose=role if role!='actual' else None)
        thermal=coupled['thermal']
        systems=coupled['systems']
        systems_accounting={key:systems[key] for key in ('cold_store_floor_energy_accounting','auxiliary_by_end_use_kwh',
            'annual_delivered_kwh','annual_nonrenewable_primary_kwh','carrier_end_uses_kwh','reference_primary_accounting_kwh')}
    else:
        thermal=epb_building.calculate(case,include_hourly=include_hourly,boundary_conduction_surface_ids=tuple(floors))
    flows=thermal['boundary_conduction_hourly_w']
    zones={zone.id:zone for zone in case.zones}
    configured=penb_refrigerated_envelope.zones(cfg)
    heater_audit={element_id:penb_cold_store_floor.hourly_power(
        configured[floor['zone_id']].protected_floor.by_role[role].balance,flows[element_id],
        [hour.temperature_c for hour in zones[floor['zone_id']].hours[744:]],include_hourly=include_hourly)
        for element_id,floor in floors.items()}
    if not include_hourly:
        thermal.pop('boundary_conduction_hourly_w')
        thermal.update(hourly=None,partition_hourly=None)
    passive_envelope=(calc.envelope_indicator(compiled,case,configuration=cfg,**envelope_options)
        if all('passive_ground' in floor['roles'][role] for floor in floors.values()) else None)
    return dict(project_id=doc.id,revision=doc.revision,role=role,
        floor_audit={element_id:floor['roles'][role] for element_id,floor in floors.items()},
        thermal=thermal,heater_audit=heater_audit,passive_envelope_characterization=passive_envelope,
        systems_accounting=systems_accounting,
        standardized_ground_uem_verified=False,energy_service_allocation_verified=False,can_issue=False)


def preview(doc,body):
    result, _, _ = prepare_preview(doc,body)
    return result


def prepare_preview(doc,body,*,evidence_workflow=None):
    """Build physical inputs once and keep them separate from the public preview."""
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí pracovního výpočtu PENB.')
    cfg=body.configuration or adapter.candidate(doc)
    prepared=adapter.compile_project(doc,cfg)
    geometry=prepared['geometry_audit']
    # The legacy preview adds top-level reporting fields. Keep those out of
    # the prepared physical model passed on to the calculation.
    compiled=dict(prepared)
    calc.reference_value_audit(compiled,cfg)
    reference_plan=calc.reference_plan(compiled,cfg)
    from . import penb_reference_calculation as refs
    regime=reference_plan['requirement_regime'] or 'nzeb_2022'
    if regime!='nzeb_2022':
        # The public working preview still discloses the legacy 2022 audit.
        legacy=dict(compiled)
        for key in ('explicit_internal_mass_inventory_audit','source_ground_property_package_audit'):
            if key in legacy:legacy[key]=dict(legacy[key])
        calc.reference(legacy,cfg)
        compiled.update({key:legacy[key] for key in refs.AUDIT_KEYS})
    references=refs.build_references(compiled,cfg,
        requirement_regime=regime,
        requirement_applicable=reference_plan['requirement_applicable'],
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    shared_ground=calc.prepare_shared_ground_envelopes(compiled,cfg,references)
    if regime=='nzeb_2022':
        compiled.update({key:references['classification']['audit'][key] for key in refs.AUDIT_KEYS})
    from . import penb_multizone_reporting
    reference_capacity_acceptance=penb_multizone_reporting.reference_capacity_observations(
        cfg,compiled,references,source_document=doc)
    multizone_observation=penb_multizone_reporting.observe(cfg,compiled,
        source_document=doc,references=references)
    from . import penb_cooling_source
    cooling_observation=(penb_cooling_source.evaluate(cfg,compiled,source_document=doc)
        if any(z.cooling_enabled for z in cfg.zones.values()) else None)
    from .penb_declared_profiles import resolve as resolve_profile
    for use in cfg.zones.values():resolve_profile(use)
    model_sha=penb.digest(penb.physical(doc));config_sha=hashlib.sha256(canonical(cfg.model_dump(mode='json'))).hexdigest()
    signature=hashlib.sha256(canonical(dict(revision=doc.revision,model=model_sha,configuration=config_sha,implementation=IMPLEMENTATION_SHA256,geometry=geometry['xml_sha256'],
        **(dict(explicit_operand_contexts_requested=True) if body.include_explicit_operand_contexts else {})))).hexdigest()
    explicit_contexts={}
    if body.include_explicit_operand_contexts:
        from . import penb_ground_property_package,penb_reference_mass_inventory
        cases=dict(actual=compiled['actual'],**{role:entry['case'] if entry else None for role,entry in references.items()})
        explicit_contexts=dict(ground=penb_ground_property_package.preparation_contexts(cases),
            internal_mass_inventory_schema=penb_reference_mass_inventory.ZoneInventory.model_json_schema(),
            internal_mass_current_operands={role:dict(zones=[dict(zone_id=z.id,useful_area_m2=z.floor_area_m2,
                current_environment_capacity_j_m2k=z.air_furniture_capacity_j_m2k) for z in case.zones],
                internal_masses=[p.model_dump(mode='json') for p in case.internal_masses],
                partitions=[p.model_dump(mode='json') for p in case.partitions]) for role,case in cases.items() if case is not None},
            source_basis_or_missing_physical_values_invented=False,can_issue=False)
    changed_review={}
    if (cfg.requirement_route is not None and cfg.requirement_route.changed_requirements is not None
            and reference_plan.get('evaluation')=='changed_building_alternatives'
            and reference_plan.get('statutory_requirements_applicable') is not False):
        from . import penb_changed_requirement_binding
        reasons=penb_changed_requirement_binding.reasons(cfg,compiled,references['requirement'],doc)
        changed_review=dict(changed_requirements_review=dict(verified=not reasons,reasons=reasons))
    from . import penb_refrigerated_envelope
    cold_uem_comparison=penb_refrigerated_envelope.uem_comparison(cfg)
    result=dict(project_id=doc.id,revision=doc.revision,configuration=cfg.model_dump(mode='json'),configuration_sha256=config_sha,model_sha256=model_sha,
        construction_calculations={key:penb_constructions.calculate(value.assembly) for key,value in cfg.constructions.items() if value.assembly is not None},
        construction_capacity_calculations={key:penb_capacity.calculate(value.capacity_input) for key,value in cfg.constructions.items() if value.capacity_input is not None},
        hvac_gain_fraction_audit=compiled.get('hvac_gain_fraction_audit',{}),glazing_u_audit=compiled.get('glazing_u_audit',{}),
        internal_gain_fraction_audit=compiled.get('internal_gain_fraction_audit',{}),
        air_properties_audit=compiled.get('air_properties_audit',{}),
        **(dict(zone_method_input_report=compiled['zone_method_input_report']) if 'zone_method_input_report' in compiled else {}),
        **(dict(external_unconditioned_input_audit=compiled['external_unconditioned_input_audit']) if 'external_unconditioned_input_audit' in compiled else {}),
        **(dict(refrigerated_envelope_audit=compiled['refrigerated_envelope_audit']) if 'refrigerated_envelope_audit' in compiled else {}),
        **(dict(refrigerated_uem_comparison=cold_uem_comparison) if cold_uem_comparison else {}),
        **(dict(projected_skylight_audit={row['id']:row['projected_skylight'] for row in compiled['envelope']
            if 'projected_skylight' in row}) if cfg.projected_skylights else {}),
        **(dict(curtain_wall_audit={row['id']:row['curtain_wall'] for row in compiled['envelope']
            if 'curtain_wall' in row}) if cfg.curtain_walls else {}),
        **(dict(ground_floor_construction_checks=compiled['ground_floor_construction_checks']) if 'ground_floor_construction_checks' in compiled else {}),
        **(dict(module_3_ground_handoff={role:dict(domains=envelope['unconditioned_design_balance']['coupled_ground_domains'],
                conditioned_faces=envelope['unconditioned_design_balance'].get('conditioned_ground_by_face',{}))
            for role,envelope in shared_ground.items()}) if shared_ground else {}),
        **(dict(cold_store_floor_audit=compiled['cold_store_floor_audit']) if 'cold_store_floor_audit' in compiled else {}),
        **(dict(passive_heat_recovery_audit=penb_passive_heat_recovery.audit_rows(compiled['actual'].zones))
            if any(z.passive_balanced_heat_recovery is not None for z in compiled['actual'].zones) else {}),
        reference_capacity_acceptance_by_purpose=reference_capacity_acceptance,
        **(dict(multizone_acceptance=multizone_observation) if multizone_observation is not None else {}),
        **(dict(cooling_acceptance=cooling_observation) if cooling_observation is not None else {}),
        reference_capacity_audit=compiled['reference_capacity_audit'],
        reference_plan=reference_plan,
        **changed_review,
        reference_inputs={purpose:dict(thermal_input_sha256=item['thermal_input_sha256'],audit=item['audit'])
            for purpose,item in references.items() if item is not None},
        preview_sha256=signature,implementation_sha256=IMPLEMENTATION_SHA256,geometry=geometry,reference_elements=compiled['reference_elements'],can_issue=False,
        evidence_workflow=penb_workflow.report(doc) if evidence_workflow is None else evidence_workflow,
        configuration_origin='explicit_research_configuration' if body.configuration is not None else 'current_building_evidence',
        **(dict(explicit_operand_contexts=explicit_contexts) if body.include_explicit_operand_contexts else {}),
        status='unsigned_working_draft',full_czech_penb_validated=False,energyplus_used=False,
        warning='Vygeneruje se neověřený pracovní podklad s výslovnými odhady, nikoli právně vydaný PENB.')
    return result, prepared, references


def state(doc):
    from . import penb_standards_review
    signature=penb.digest(penb.physical(doc));runs=[]
    for job in store.jobs(doc.id):
        if job['kind']!='penb-assessment':continue
        row={k:job.get(k) for k in ['id','status','progress','created','revision','error','result']}
        row['current_model']=bool(job.get('result') and job['result']['model_sha256']==signature)
        row['current_implementation']=bool(job.get('result') and job['result']['implementation_sha256']==IMPLEMENTATION_SHA256)
        runs.append(row)
    workflow=penb_workflow.report(doc)
    return dict(project_id=doc.id,revision=doc.revision,candidate=workflow['calculation']['configuration'],workflow=workflow,runs=runs[:20],can_issue=False,
        standards_access_review=penb_standards_review.summary())


def compact(calculated):
    result={k:v for k,v in calculated.items() if k!='cases'}
    result['cases']={key:dict(thermal={k:v for k,v in row['thermal'].items() if k not in ['hourly','partition_hourly']},
        systems={k:v for k,v in row['systems'].items() if k not in ['hourly','recoverable_zone_kwh']},
        recoverable_loss_iterations=row['recoverable_loss_iterations'],maximum_recoverable_iteration_difference_kwh=row['maximum_recoverable_iteration_difference_kwh'],
        internal_gain_recovery_audit=row.get('internal_gain_recovery_audit',{})) for key,row in calculated['cases'].items()}
    return result


def write_hourly(destination,calculated):
    for key,row in calculated['cases'].items():
        if row.get('heating_emission_pair') is not None:
            # Preserve both complete native M2 books and source operands, not
            # just an annual effective factor. This is synthetic/project data,
            # never a copy of a protected standard.
            monthly=row['heating_emission_pair'].get('emission',{}).get('calculation_interval')=='calendar_month'
            book_name=key+('-emission-period-book.json.gz' if monthly else '-emission-M2-pair.json.gz')
            with gzip.open(destination/book_name,'wt',encoding='utf-8') as f:
                json.dump(row['heating_emission_pair'],f,ensure_ascii=False,allow_nan=False)
        with gzip.open(destination/(key+'-systems.csv.gz'),'wt',newline='',encoding='utf-8') as f:
            rows=row['systems']['hourly'];writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        with gzip.open(destination/(key+'-zones.csv.gz'),'wt',newline='',encoding='utf-8') as f:
            fields=['hour_of_year','zone_id','power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c']
            # Preserve existing exports when this boundary is absent; native
            # port temperatures must be available for an independent replay
            # and all-hour review instead of living only in an in-memory proof.
            fields += [name for name in ['passive_supply_temperature_c','passive_return_hr_temperature_c']
                if any(name in values for hour in row['thermal']['hourly'] for values in hour['zones'].values())]
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
            for i,h in enumerate(row['thermal']['hourly'],1):
                for z,values in h['zones'].items():
                    data={k:values[k] for k in fields[2:6]}
                    data.update({k:values.get(k) for k in fields[6:]})
                    w.writerow(dict(hour_of_year=i,zone_id=z,**data))
        with gzip.open(destination/(key+'-partitions.csv.gz'),'wt',newline='',encoding='utf-8') as f:
            fields=['hour_of_year','id','zone_a','zone_b','into_a_w','into_b_w','storage_change_w','distributed_gains_w','balance_error_w']
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
            for i,contacts in enumerate(row['thermal']['partition_hourly'],1):
                for contact in contacts:w.writerow(dict(hour_of_year=i,**{k:contact[k] for k in fields[1:]}))


def prepare_document_state(result,configuration,compiled,calculated,source_document):
    """Recompute the same case-scoped document decision for worker and replay."""
    from . import penb_completion,penb_section_e_acceptance
    protocol=penb_document.prepare(result,configuration)
    readiness=penb_completion.evaluate(configuration,compiled,calculated,protocol,
        source_document=source_document)
    protocol['case_readiness']=readiness
    protocol['can_generate_complete_unsigned_penb']=readiness['can_generate_complete_unsigned_penb']
    penb_section_e_acceptance.mark_annual_available(protocol,readiness.get('section_E_reporting_review') or {})
    if readiness['can_generate_complete_unsigned_penb']:
        protocol['calculation_acceptance_status']='verified_for_this_declared_used_method_chain'
        for row in protocol['sections']:
            if row['id'] not in ['A','J','K']:
                row.update(calculation_validated=True,
                    calculation_status='verified_for_this_declared_used_method_chain',
                    status='unsigned_data_and_used_methods_verified')
    return protocol,readiness


def worker(job,doc,body,inspected=None):
    started=time.monotonic()
    try:
        renewables = penb.input_map(doc).get('renewables', {}).get('value') or {}
        if renewables.get('solar_thermal') is not None:
            raise ValueError('Doložená solární termika vyžaduje pipeline se solar_thermal; starší pracovní výpočet ji nesmí vynechat.')
        if any(renewables.get(key) is not None for key in ('solar_thermal_monthly', 'solar_thermal_method1')):
            raise ValueError('Doložená solární termika vyžaduje odpovídající měsíční nebo hodinovou větev PENB.')
        inspected=inspected or preview(doc,body)
        if inspected['preview_sha256']!=body.preview_sha256:raise ValueError('Náhled výpočtu není aktuální.')
        config=models.Assessment.model_validate(inspected['configuration'])
        if any(zone.higher_mechanical_airflow is not None for zone in config.zones.values()):
            raise ValueError('Doložený vyšší průtok vyžaduje hlavní pipeline PENB s oddělenými referenčními službami.')
        def progress(text):job.update(status='running',progress=text);store.put_job(job)
        progress('PENB · převod skutečné geometrie, profilů a klimatu')
        compiled=adapter.compile_project(doc,config)
        compiled['input_review']=inspected['evidence_workflow']
        calculated=calc.calculate(compiled,config,source_document=doc,progress=lambda key,i:progress('PENB · '+key+' · hodinová bilance a soustavy'+(f' · iterace {i+1}' if i else '')))
        progress('PENB · dokument, hodinová data a reprodukční balíček')
        result=compact(calculated)
        result.update(project_id=doc.id,project_name=doc.name,revision=doc.revision,created=store.now(),kind='penb_working_assessment',configuration=config.model_dump(mode='json'),
            configuration_sha256=inspected['configuration_sha256'],model_sha256=inspected['model_sha256'],preview_sha256=body.preview_sha256,implementation_sha256=IMPLEMENTATION_SHA256,
            runtime=RUNTIME,source_hashes=SOURCE_HASHES,sources=SOURCES,zones=compiled['quantities'],
            evidence_workflow=inspected['evidence_workflow'],configuration_origin=inspected['configuration_origin'],
            geometry=dict(closed_shell=compiled['geometry_audit']['schema_valid'],xml_sha256=compiled['geometry_audit']['xml_sha256'],node_count=compiled['node_count'],
                partitions=len(compiled['actual'].partitions),air_links=len(compiled['actual'].air_links),ground_model=compiled['ground_model'],
                adiabatic_groups=sum(e['boundary']=='Adiabatic' for e in compiled['envelope']),
                energy_reference_area_verified=compiled['energy_reference_area_verified'],energy_reference_area_provided=compiled.get('energy_reference_area_provided',False)),
            source_data_hashes=dict(climate=penb_climate.EXPECTED_SHA256,profiles=penb_profiles.PROFILE_SHA,calendar=penb_profiles.CALENDAR_SHA))
        result['protocol'],result['case_readiness']=prepare_document_state(result,config,compiled,calculated,doc)
        result['document_status']=result['case_readiness']['status']
        result['energy_reference_area_binding']=compiled.get('energy_reference_area_binding')
        dest=store.DATA/'penb-assessments'/doc.id/job['id'];dest.mkdir(parents=True,exist_ok=False)
        (dest/'configuration.json').write_bytes(canonical(config.model_dump(mode='json')))
        (dest/'project.json').write_text(doc.model_dump_json())
        (dest/'building.gbxml').write_text(compiled['geometry_xml'])
        (dest/'geometry-audit.json').write_bytes(canonical(compiled['geometry_audit']))
        (dest/'compiled.json.gz').write_bytes(gzip.compress(canonical({k:v for k,v in compiled.items() if k not in ['actual','services']}),mtime=0))
        (dest/'actual-input.json.gz').write_bytes(gzip.compress(compiled['actual'].model_dump_json().encode(),mtime=0))
        (dest/'services.json.gz').write_bytes(gzip.compress(canonical(compiled['services']),mtime=0))
        for key,row in calculated['cases'].items():(dest/(key+'-physical-input.json.gz')).write_bytes(gzip.compress(row['physical_input'].model_dump_json().encode(),mtime=0))
        write_hourly(dest,calculated)
        result['elapsed_seconds']=time.monotonic()-started
        names=['report.pdf','result.json','replay.zip','manifest.json','configuration.json','protocol-data.json','enex-handoff.json','enex-draft.xml','enex-export-audit.json']
        result['files']={name:f'/api/projects/{doc.id}/penb/assessment/files/{job["id"]}/{name}' for name in names}
        (dest/'result.json').write_bytes(canonical(result))
        (dest/'protocol-data.json').write_bytes(canonical(result['protocol']))
        xml,export_audit=penb_enex.export(result)
        (dest/'enex-draft.xml').write_bytes(xml)
        (dest/'enex-export-audit.json').write_bytes(canonical(export_audit))
        (dest/'enex-handoff.json').write_bytes(canonical(dict(**penb_document.enex_status(),
            project_id=doc.id,implementation_sha256=IMPLEMENTATION_SHA256,configuration_sha256=inspected['configuration_sha256'],
            local_files=['report.pdf','protocol-data.json','configuration.json','replay.zip','enex-draft.xml','enex-export-audit.json'],
            format='local_handoff_manifest_not_ENEX_XML',signature_required=True)))
        from .penb_assessment_pdf import create
        create(dest/'report.pdf',result)
        from . import penb_completion
        result['document_export_verification']=penb_completion.verify_rendered_pdf(dest/'report.pdf',result['case_readiness'])
        (dest/'result.json').write_bytes(canonical(result))
        state=('ÚPLNÝ NEPODEPSANÝ PENB PRO DOLOŽENÝ ROZSAH; k odbornému převzetí a podpisu oprávněného specialisty.\n'
            if result['case_readiness']['can_generate_complete_unsigned_penb'] else
            'NEOVĚŘENÝ PRACOVNÍ NÁVRH; nelze vydat jako PENB.\n')
        (dest/'README.txt').write_text(state+'Opakování ve stejné verzi RE:BUILD: .venv/bin/python scripts/replay_penb_assessment.py replay.zip\nBalíček obsahuje neveřejné podklady konkrétní budovy; určeno pro lokální použití.\nOriginální tabulky EPB, normy a osobní údaje specialisty se nepřidávají.\n')
        manifest=dict(version=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,runtime=RUNTIME,can_issue=False,
            files={p.name:sha(p) for p in sorted(dest.iterdir()) if p.is_file()})
        (dest/'manifest.json').write_bytes(canonical(manifest))
        with zipfile.ZipFile(dest/'replay.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for p in sorted(dest.iterdir()):
                if p.name!='replay.zip':archive.write(p,p.name)
        job.update(status='complete',progress=('PENB · úplný nepodepsaný dokument pro odborné převzetí dokončen'
            if result['case_readiness']['can_generate_complete_unsigned_penb'] else
            'PENB · neověřený pracovní dokument a export dokončen'),result=result,finished=store.now());store.put_job(job)
    except Exception as exc:
        job.update(status='failed',progress='PENB · pracovní výpočet nebyl dokončen',error=str(exc),finished=store.now());store.put_job(job)
