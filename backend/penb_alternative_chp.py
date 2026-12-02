"""H Study provider for source-defined CHP installation and upgrade."""
from copy import deepcopy

from . import penb_chp_alternative as chp
from . import penb_alternative_cashflow as cash
from .penb_alternative_pv import _compile, _review_pair_methods, digest
from . import penb_solar_thermal_main as solar_main

METHOD = 'source-bound-CHP-alternatives-hourly-cost-v2'


def independent_heating_solar(configuration, system, *, active_systems=None, baseline_package=None):
    selected = solar_main.hourly.System.model_validate(system)
    loop = selected.collector.loop_location
    if (not selected.serve_heating or selected.serve_dhw or selected.method_a_store is not None
            or (loop is not None and loop.code != 'OUT')):
        raise ValueError('CHP H alternatives require independent heating-only solar with no indoor loop coupling.')
    pv = configuration.pv
    if (pv.capacity_kwp or pv.battery_kwh or pv.immersion_kw or pv.export_credit
            or any(getattr(pv, field) is not None for field in (
                'normative_production', 'accounting_evidence', 'grid_export_evidence',
                'battery_subsystem', 'thermal_preheater'))):
        raise ValueError('CHP H alternatives with solar thermal do not admit PV, a battery or electric preheating.')
    if active_systems is not None:
        if (active_systems.ahu or set(active_systems.chp) != {'actual'}
                or active_systems.alternative_chp):
            raise ValueError('CHP H alternatives with solar thermal admit exactly one actual CHP and no active AHU.')
        profile = active_systems.chp['actual']
        if profile.profile.fuel_code != 'NG' or profile.fuel_carrier != 'gas':
            raise ValueError('CHP H alternatives with solar thermal require a sourced natural-gas CHP.')
    return solar_main.validate(configuration, selected, active_systems=active_systems,
                               measures_package=baseline_package)


def _installation_design(design, compiled):
    from .penb_active_systems import ActiveSystems
    from .penb_active_composition import physical_sha

    if (design.after_chp.physical_input_sha256 != physical_sha(compiled['actual'])
            or design.after_chp.services_sha256 != digest(compiled['services'])):
        raise ValueError('CHP installation must cite the post-K1–3 physical and services origin.')
    return ActiveSystems.model_validate(dict(method='source-owned-active-systems-composition-v1',
        chp={'actual': design.after_chp.model_dump(mode='json')},
        chp_national={'actual': design.after_national.model_dump(mode='json')},
        chp_nameplates={'actual': design.after_nameplate.model_dump(mode='json')},
        chp_backup={'actual': design.after_backup.model_dump(mode='json')}))


def prepare(project_id, revision, study_id, candidate_id):
    from . import penb_alternative_study as study, penb_alternative_intake as intake
    from . import penb_active_systems, penb_active_variants, penb_workflow, source_data
    from . import penb_pipeline_measures as measures

    request = study.PreviewRequest(revision=revision, study_id=study_id)
    doc, source, preview = study._source(project_id, request)
    if not preview['source_intake_complete']:
        raise ValueError('Complete H1 intake before preparing a CHP upgrade.')
    proposal = next((item for item in source.candidates if item.id == candidate_id), None)
    if (proposal is None or proposal.technical.declaration != 'proposed_feasible'
            or proposal.design.provider_id not in {'chp_upgrade_v1', 'chp_installation_v1'}):
        raise ValueError('This candidate is not a source-proposed CHP alternative.')
    economics = proposal.economics
    if {(t.direction, t.port_id, t.energy_basis) for t in economics.tariffs} != {
            ('import', 'gas', 'fuel_LHV'), ('import', 'grid', 'electricity_AC'),
            ('actual_export', 'grid', 'electricity_AC')}:
        raise ValueError('CHP requires gas-LHV, grid-AC and actual grid export tariffs.')
    raw, _ = intake._ref(doc, source_data.assess(doc), proposal.design.source_ref)
    installation = proposal.design.provider_id == 'chp_installation_v1'
    design = (chp.CHPInstallationDesign if installation else chp.CHPAlternativeProposal).model_validate(raw)
    if (design.assessment_id != candidate_id or design.source_basis.sha256 != proposal.design.source_ref.asset_sha256
            or design.technical_basis != proposal.source_basis):
        raise ValueError('The CHP design does not belong to the current H candidate.')
    if not installation and (design.economics.investment_czk, design.economics.lifetime_years,
            design.economics.annual_fixed_cost_delta_czk) != (
            economics.investment_czk, economics.lifetime_years, economics.annual_fixed_om_delta_czk):
        raise ValueError('The two source contracts specify different CHP investment, lifetime or operating costs.')

    active, _ = penb_active_systems.selection(doc, None)
    if installation and active is not None:
        raise ValueError('This installation case needs a baseline without existing active-system equipment.')
    if not installation and (active is None or 'actual' not in active.chp or active.alternative_chp):
        raise ValueError('CHP upgrade requires installed CHP without a second alternative dispatcher.')
    workflow = solar_main.workflow(doc, penb_workflow.report(doc))
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('Complete the source building before preparing a CHP alternative.')
    from .penb_assessment_models import Assessment
    cfg = Assessment.model_validate(workflow['calculation']['configuration'])
    installed = solar_main.registered_system(doc)
    baseline = measures.Package.model_validate(preview['baseline']['full_package'])
    excluded = set(preview['baseline']['excluded_alternative_measure_ids'])
    if (set(baseline.solar_designs) | set(baseline.chp_designs)) - excluded:
        raise ValueError('The CHP pair cannot discard a source-owned baseline system design.')
    retained = [change for change in baseline.changes if change.id not in excluded]
    effective = None
    if retained:
        effective = measures.Package.model_validate(dict(baseline.model_dump(mode='json'),
            changes=[change.model_dump(mode='json') for change in retained],
            measures=[m.model_dump(mode='json') for m in baseline.measures if m.id not in excluded],
            included_alternative_ids=[], alternative_measure_ids={},chp_designs={},solar_designs={}))
        cfg = measures.apply(cfg, effective)
    if installation and (cfg.pv.thermal_preheater is not None or cfg.heating_emission is not None
            or cfg.heating_emissions_by_zone):
        raise ValueError('CHP installation requires a supported baseline with directly replayable services.')
    compiled = _compile(doc, cfg, workflow=workflow)
    if retained:
        active = penb_active_variants.derive(active, compiled, cfg, effective)
    compiled['pipeline_active_original_services'] = deepcopy(compiled['services'])
    chp._source_alternative(cfg, design)
    before, after = (None, _installation_design(design, compiled)) if installation else (
        chp._candidate_design(design, active, compiled))
    _, _, final = study._source(project_id, request)
    if final['preview_sha256'] != preview['preview_sha256']:
        raise ValueError('Source CHP alternative changed during preparation.')

    prepared = {}
    for side, plant in [('before', before), ('after', after)]:
        current = deepcopy(compiled)
        if plant is not None:
            current['pipeline_active_systems'] = plant.model_dump(mode='json')
        prepared[side] = dict(configuration=cfg, compiled=current, active_systems=plant)
        if installed is not None:
            solar = independent_heating_solar(cfg, installed, active_systems=plant,
                                              baseline_package=effective)
            current['pipeline_solar_thermal'] = solar.model_dump(mode='json')
            prepared[side]['solar_installed'] = solar
    return dict(document=doc, proposal=proposal, **prepared, binding=dict(
        project_id=project_id, revision=revision, study_id=study_id, candidate_id=candidate_id,
        source_document_sha256=digest(doc), H1_preview_sha256=preview['preview_sha256'],
        baseline_package_sha256=digest(baseline), candidate_design_sha256=digest(design),
        before_configuration_sha256=digest(cfg), after_configuration_sha256=digest(cfg),
        before_active_sha256=digest(before), after_active_sha256=digest(after),
        **({'installed_solar_sha256': digest(installed)} if installed is not None else {})))


def physical_book(configuration, compiled, calculated, ownership_id):
    systems = calculated['cases']['actual']['systems']
    services = compiled['pipeline_active_original_services']
    solar = compiled.get('pipeline_solar_thermal')
    if ((solar is None) != ('solar_thermal' not in systems)
            or (solar is not None and systems['solar_thermal'].get('input') != solar)):
        raise ValueError('CHP costing requires the identical sourced solar thermal boundary.')
    if compiled.get('pipeline_active_systems') is not None:
        return chp.hourly_cost_book(systems, ownership_id, services['other_electricity_kwh'])
    if solar is not None:
        from . import penb_alternative_solar_thermal
        return penb_alternative_solar_thermal.physical_book(configuration,
            dict(services=services), calculated, ownership_id,
            system=independent_heating_solar(configuration, solar))

    from . import penb_systems
    fresh = penb_systems.calculate(calculated['cases']['actual']['thermal'], services, configuration,
        include_hourly_carriers=True)
    for field in ('hourly', 'carriers', 'annual_delivered_kwh', 'annual_nonrenewable_primary_kwh'):
        if fresh[field] != systems[field]:
            raise ValueError('CHP baseline physical operands changed: ' + field)
    carriers = fresh['hourly_carriers_kwh']
    for carrier, series in carriers.items():
        if carrier not in {'gas', 'electricity', 'onsite_solar', 'ambient'} and any(series):
            raise ValueError('CHP alternative lacks a baseline tariff for ' + carrier)
    rows = fresh['hourly']
    return cash.PhysicalBook(book_type=cash.BOOK_TYPE, scope='whole_building_including_other_load',
        ownership_id=ownership_id, hour_of_year=[row['hour_of_year'] for row in rows],
        other_load_profile_kwh=services['other_electricity_kwh'],
        ports=[
            dict(direction='import', port_id='gas', energy_basis='fuel_LHV',
                 hourly_kwh=carriers.get('gas', [0.] * cash.YEAR)),
            dict(direction='import', port_id='grid', energy_basis='electricity_AC',
                 hourly_kwh=[row['grid_all_kwh'] for row in rows]),
            dict(direction='actual_export', port_id='grid', energy_basis='electricity_AC',
                 hourly_kwh=[row['export_kwh'] for row in rows]),
        ])


def _review_energy(document, current, calculated):
    reviewed, compiled = _review_pair_methods(document, current, calculated, pair_label='CHP_pair')
    if current['active_systems'] is not None:
        chp._fresh_case_review(current['configuration'], compiled, current['active_systems'],
            calculated['cases']['actual'])
    installed = solar_main.selection(document, current.get('solar_installed'))
    if installed is not None:
        solar = solar_main._review_selected(current['configuration'], compiled, calculated, installed)
        reviewed['solar_thermal_review'] = solar
        if not solar['verified']:
            reviewed['blockers'].append(dict(id='solar_source_feedback',
                reason='The solar heat balance or thermal feedback differs from its independent replay.'))
            reviewed['physical_energy_pair_side_verified'] = False
    elif any('solar_thermal' in case['systems'] for case in calculated['cases'].values()):
        raise ValueError('The CHP pair contains unexpected solar thermal.')
    return reviewed


def run(project_id, revision, study_id, candidate_id, *, progress=None, result_observer=None):
    from . import penb_pipeline_calculation as calculation

    prepared = prepare(project_id, revision, study_id, candidate_id)
    results, reviews, books = {}, {}, {}
    for side in ('before', 'after'):
        current = prepared[side]
        cfg, compiled = current['configuration'], current['compiled']
        result = calculation.calculate(compiled, cfg, source_document=prepared['document'],
            active_systems=current['active_systems'], solar_thermal=current.get('solar_installed'),
            progress=(lambda key, i, role=side: progress(role + '.' + key, i)) if progress else None)
        reviews[side] = _review_energy(prepared['document'], current, result)
        if not reviews[side]['physical_energy_pair_side_verified']:
            raise ValueError('Fresh CHP method review failed for ' + side + ': ' + repr(reviews[side]['blockers']))
        books[side] = physical_book(cfg, compiled, result, project_id)
        results[side] = result
        if result_observer is not None:
            result_observer(side, cfg, compiled, result)
    if prepare(project_id, revision, study_id, candidate_id)['binding'] != prepared['binding']:
        raise ValueError('Source CHP alternative changed during calculation.')
    primary = {side: result['cases']['actual']['systems']['annual_nonrenewable_primary_kwh']
               for side, result in results.items()}
    comparison = cash.derive_assessment(prepared['proposal'], before_book=books['before'],
        after_book=books['after'], before_nonrenewable_primary_kwh=primary['before'],
        after_nonrenewable_primary_kwh=primary['after'], energy_calculation_basis=prepared['proposal'].source_basis)
    return dict(method=METHOD, binding=prepared['binding'], cases_by_side=results, reviews=reviews,
        comparison=comparison, annual_calculation_performed=True, physical_pair_reviewed=True,
        full_four_family_H_accepted=False, can_issue=False)
