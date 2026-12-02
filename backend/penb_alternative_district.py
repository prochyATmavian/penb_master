"""Meter-side hourly energy for gas/district heat cost comparisons."""
from math import fsum, isclose

from . import penb_systems
from . import penb_solar_thermal_main as solar_main
from .penb_alternative_cashflow import BOOK_TYPE, YEAR, PhysicalBook
from .penb_energy_carriers import DISTRICT


def calculate_cost_input(thermal, services, configuration, ownership_id, *, heating_emission=None,
                         solar_system=None):
    """Calculate an actual service case and carry its imports to the H cost book."""
    pv = configuration.pv
    if (pv.capacity_kwp or pv.battery_kwh or pv.immersion_kw
            or pv.battery_subsystem is not None or pv.thermal_preheater is not None):
        raise ValueError('District cost input requires the case without onsite electricity or storage.')
    if solar_system is None:
        result = penb_systems.calculate(
            thermal, services, configuration, heating_emission=heating_emission,
            include_hourly_carriers=True,
        )
    else:
        from . import penb_solar_thermal_services
        solar_system = _independent_solar(configuration, solar_system)
        result = penb_solar_thermal_services.calculate(
            thermal, services, configuration, heating_emission=heating_emission,
            solar_context=solar_main.context(configuration, solar_system),
            include_hourly_carriers=True,
        )
    carriers = result['hourly_carriers_kwh']
    clock = [row['hour_of_year'] for row in result['hourly']]
    allowed = DISTRICT | {'electricity', 'gas'}
    if solar_system is not None:
        allowed = allowed | {'onsite_solar_thermal'}
    if any(len(values) != YEAR for values in carriers.values()):
        raise ValueError('District cost input requires complete hourly carrier series.')
    for carrier, values in carriers.items():
        if not isclose(fsum(values), result['carriers'][carrier], rel_tol=1e-10, abs_tol=1e-8):
            raise ArithmeticError(f'Hourly imports do not reconcile for {carrier}.')
        if carrier not in allowed and any(values):
            raise ValueError(f'District cost input has no supported price port for {carrier}.')
    grid = carriers['electricity']
    if any(row['export_kwh'] or not isclose(grid[i], row['grid_regulated_kwh'],
            rel_tol=1e-10, abs_tol=1e-8) for i, row in enumerate(result['hourly'])):
        raise ArithmeticError('District cost input does not reconcile with regulated grid imports.')
    district_series = [carriers[key] for key in sorted(DISTRICT & carriers.keys())]
    district_heat = [fsum(values) for values in zip(*district_series)] if district_series else [0.] * YEAR
    book = PhysicalBook(
        book_type=BOOK_TYPE, scope='regulated_only', ownership_id=ownership_id,
        hour_of_year=clock,
        ports=[
            dict(direction='import', port_id='grid', energy_basis='electricity_AC', hourly_kwh=grid),
            dict(direction='import', port_id='gas', energy_basis='fuel_LHV',
                 hourly_kwh=carriers.get('gas', [0.] * YEAR)),
            dict(direction='import', port_id='district_heat', energy_basis='delivered_heat',
                 hourly_kwh=district_heat),
        ],
    )
    return result, book


METHOD = 'source-bound-gas-replacement-district-heat-alternative-v2'


def _independent_solar(configuration, system, *, baseline_package=None):
    system = solar_main.validate(configuration, system, measures_package=baseline_package)
    if system.serve_heating or not system.serve_dhw or system.method_a_store is not None:
        raise ValueError('District heating comparison requires independent DHW-only solar thermal without a shared store.')
    return system


def _support(configuration):
    """Admit a single heating generator and the existing unmodified TV route."""
    c = configuration
    pv = c.pv
    if (pv.capacity_kwp or pv.battery_kwh or pv.immersion_kw or pv.export_credit
            or any(getattr(pv, field) is not None for field in (
                'normative_production', 'accounting_evidence', 'grid_export_evidence',
                'battery_subsystem', 'thermal_preheater'))):
        raise ValueError('The district pair requires a source case without onsite electricity or storage.')
    if any(getattr(c, field, None) for field in (
            'heating_supply', 'shared_heating_dhw_supply', 'heating_emission',
            'heating_emissions_by_zone', 'seasonal_heat_pump_evidence')):
        raise ValueError('The district pair requires an independent single heating generator.')
    if c.hot_water.enabled and (c.dedicated_dhw_supply is not None
            or c.hot_water.generator.carrier not in {'gas', 'electricity'}):
        raise ValueError('The district pair requires unchanged independent gas or electric TV.')


def _require_roles(before, after, replacement):
    for config in (before, after, replacement):
        _support(config)
    if (replacement.heating.kind, replacement.heating.carrier) != ('boiler', 'gas'):
        raise ValueError('The independently sourced replacement must be a non-alternative gas boiler.')
    if after.heating.kind != 'district' or after.heating.carrier not in DISTRICT:
        raise ValueError('The proposed alternative must use a supported district heat carrier.')


def prepare(project_id, revision, study_id, candidate_id):
    from . import penb_alternative_study as study, penb_alternative_intake as intake
    from . import penb_active_systems, penb_workflow, source_data
    from . import penb_pipeline_measures as measures
    from .penb_alternative_pv import _compile, digest

    doc, source_study, preview = study._source(project_id, study.PreviewRequest(
        revision=revision, study_id=study_id))
    if not preview['source_intake_complete']:
        raise ValueError('Complete the H1 source intake before preparing the district pair.')
    proposal = next((item for item in source_study.candidates if item.id == candidate_id), None)
    if (proposal is None or proposal.technical.declaration != 'proposed_feasible'
            or proposal.design.provider_id != 'district_heat_v1'):
        raise ValueError('The candidate is not a source-proposed district heat design.')
    economics = proposal.economics
    if {(t.direction, t.port_id, t.energy_basis) for t in economics.tariffs} != {
            ('import', 'grid', 'electricity_AC'), ('import', 'gas', 'fuel_LHV'),
            ('import', 'district_heat', 'delivered_heat')}:
        raise ValueError('The district pair requires exact grid, gas-LHV and delivered-heat tariffs.')
    if economics.district_comparison_design_ref is None:
        raise ValueError('Provide the independently sourced non-alternative replacement design.')
    if penb_active_systems.selection(doc, None)[0] is not None:
        raise ValueError('The district pair requires separately assessed active system compositions.')
    workflow = solar_main.workflow(doc, penb_workflow.report(doc))
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('Complete the source building before preparing the district pair.')
    from .penb_assessment_models import Assessment
    configuration = Assessment.model_validate(workflow['calculation']['configuration'])
    installed = solar_main.registered_system(doc)

    review = source_data.assess(doc)
    def design_package(ref):
        raw, _ = intake._ref(doc, review, ref)
        package = measures.Package.model_validate(raw)
        if (package.source_basis.sha256 != ref.asset_sha256 or package.included_alternative_ids
                or package.solar_designs or package.chp_designs
                or any(change.path.split('.')[0] != 'heating' for change in package.changes)):
            raise ValueError('Each district design must source its own heating-only changes.')
        return package

    candidate = design_package(proposal.design.source_ref)
    replacement = design_package(economics.district_comparison_design_ref)
    baseline = measures.Package.model_validate(preview['baseline']['full_package'])
    excluded = set(preview['baseline']['excluded_alternative_measure_ids'])
    if (set(baseline.solar_designs) | set(baseline.chp_designs)) - excluded:
        raise ValueError('The district pair cannot discard a source-owned baseline system design.')
    retained = [change for change in baseline.changes if change.id not in excluded]
    before = configuration
    effective = None
    if retained:
        effective = measures.Package.model_validate(dict(baseline.model_dump(mode='json'),
            changes=[change.model_dump(mode='json') for change in retained],
            measures=[m.model_dump(mode='json') for m in baseline.measures if m.id not in excluded],
            included_alternative_ids=[], alternative_measure_ids={},chp_designs={},solar_designs={}))
        before = measures.apply(configuration, effective)
    after = measures.apply(before, candidate)
    replacement_cfg = measures.apply(before, replacement)
    _require_roles(before, after, replacement_cfg)
    replacement_hash = digest(replacement_cfg)
    configurations = {'before': before, 'after': after}
    if replacement_hash != digest(before):
        configurations['replacement'] = replacement_cfg
    prepared = {}
    for side, cfg in configurations.items():
        compiled = _compile(doc, cfg, workflow=workflow)
        current = dict(configuration=cfg, compiled=compiled)
        if installed is not None:
            solar = _independent_solar(cfg, installed, baseline_package=effective)
            compiled['pipeline_solar_thermal'] = solar.model_dump(mode='json')
            current['solar_installed'] = solar
        prepared[side] = current
    _, _, final = study._source(project_id, study.PreviewRequest(revision=revision, study_id=study_id))
    if preview['preview_sha256'] != final['preview_sha256']:
        raise ValueError('The district design changed during preparation.')
    return dict(document=doc, proposal=proposal, case_roles=tuple(configurations), **prepared, binding=dict(
        project_id=project_id, revision=revision, study_id=study_id, candidate_id=candidate_id,
        source_document_sha256=digest(doc), H1_preview_sha256=preview['preview_sha256'],
        baseline_package_sha256=digest(baseline), candidate_package_sha256=digest(candidate),
        replacement_package_sha256=digest(replacement),
        replacement_configuration_sha256=replacement_hash,
        before_configuration_sha256=digest(before), after_configuration_sha256=digest(after),
        **({'installed_solar_sha256': digest(installed)} if installed is not None else {})))


def physical_book(configuration, compiled, calculated, ownership_id):
    _support(configuration)
    actual = calculated['cases']['actual']
    installed = compiled.get('pipeline_solar_thermal')
    fresh, book = calculate_cost_input(actual['thermal'], compiled['services'], configuration, ownership_id,
                                       solar_system=installed)
    stored = actual['systems']
    if fresh.get('solar_thermal') != stored.get('solar_thermal'):
        raise ValueError('District cost input does not reproduce the actual solar thermal ledger.')
    for field in ('hourly', 'carrier_end_uses_kwh', 'carriers', 'annual_delivered_kwh',
                  'annual_nonrenewable_primary_kwh'):
        if fresh[field] != stored[field]:
            raise ValueError('District cost input does not reproduce the actual system field ' + field)
    return book


def _review_energy(document, current, calculated):
    from .penb_alternative_pv import _review_pair_methods
    reviewed, compiled = _review_pair_methods(document, current, calculated, pair_label='district_pair')
    if (installed := current.get('solar_installed')) is not None:
        solar = solar_main._review_selected(current['configuration'], compiled, calculated, installed)
        reviewed['solar_thermal_review'] = solar
        if not solar['verified']:
            reviewed['blockers'].append(dict(id='solar_source_feedback',
                reason='The solar heat balance or thermal feedback differs from its independent replay.'))
            reviewed['physical_energy_pair_side_verified'] = False
    elif any('solar_thermal' in case['systems'] for case in calculated['cases'].values()):
        raise ValueError('The district pair contains unexpected solar thermal.')
    return reviewed


def run(project_id, revision, study_id, candidate_id, *, progress=None, result_observer=None):
    from . import penb_pipeline_calculation as calculation, penb_alternative_cashflow as cash

    prepared = prepare(project_id, revision, study_id, candidate_id)
    results = {}
    reviews = {}
    books = {}
    for side in prepared['case_roles']:
        current = prepared[side]
        cfg, compiled = current['configuration'], current['compiled']
        result = calculation.calculate(compiled, cfg, source_document=prepared['document'],
            solar_thermal=current.get('solar_installed'),
            progress=(lambda key, i, role=side: progress(role + '.' + key, i)) if progress else None)
        results[side] = result
        reviews[side] = _review_energy(prepared['document'], current, result)
        if not reviews[side]['physical_energy_pair_side_verified']:
            raise ValueError('Fresh district pair review failed for ' + side + ': ' + repr(reviews[side]['blockers']))
        if side != 'before' or 'replacement' not in prepared['case_roles']:
            books[side] = physical_book(cfg, compiled, result, project_id)
        if result_observer is not None:
            result_observer(side, cfg, compiled, result)
    final = prepare(project_id, revision, study_id, candidate_id)
    if final['binding'] != prepared['binding']:
        raise ValueError('The district pair sources changed during calculation.')
    primary = {side: result['cases']['actual']['systems']['annual_nonrenewable_primary_kwh']
               for side, result in results.items()}
    comparison = cash.derive_assessment(prepared['proposal'], before_book=books.get('before'),
        after_book=books['after'], replacement_book=books.get('replacement'),
        before_nonrenewable_primary_kwh=primary['before'],
        after_nonrenewable_primary_kwh=primary['after'], energy_calculation_basis=prepared['proposal'].source_basis)
    return dict(method=METHOD, binding=prepared['binding'], cases_by_side=results, reviews=reviews,
        comparison=comparison, annual_calculation_performed=True, physical_pair_reviewed=True,
        full_four_family_H_accepted=False, can_issue=False)
