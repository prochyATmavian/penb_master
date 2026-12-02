"""Source contract for a distinct solar-thermal alternative in section H."""
from pydantic import Field

from .models import Model
from .penb_normative import Basis
from .penb_solar_thermal_hourly import System

METHOD = 'source-bound-solar-thermal-alternative-hourly-cost-v1'


class SolarThermalAlternative(Model):
    assessment_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    physical_input_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    services_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    after_solar_thermal: System
    installed_system_sha256: str | None = Field(
        default=None, pattern=r'^[0-9a-f]{64}$', exclude_if=lambda value: value is None)


def validate_replacement(design, installed):
    from .penb_solar_thermal_main import digest

    if installed is None:
        if design.installed_system_sha256 is not None:
            raise ValueError('Návrh výměny odkazuje na chybějící instalovanou solární soustavu.')
    elif design.installed_system_sha256 != digest(installed.model_dump(mode='json')):
        raise ValueError('Náhrada instalované solární termiky vyžaduje vlastní zdrojový návrh se shodným otiskem původní soustavy.')
    elif design.after_solar_thermal == installed:
        raise ValueError('Návrh výměny musí popisovat odlišnou solární soustavu.')


def bind_system(design, compiled, configuration):
    from .penb_active_composition import physical_sha
    from .penb_alternative_pv import digest
    from .penb_solar_thermal_main import validate

    if (design.physical_input_sha256 != physical_sha(compiled['actual'])
            or design.services_sha256 != digest(compiled['services'])):
        raise ValueError('Návrh solární termiky neodpovídá výchozímu tepelnému modelu nebo službám po opatřeních.')
    return validate(configuration, design.after_solar_thermal)


def validate_recommendation(package, compiled, configuration, *, installed=None,
                            active_systems=None, cooling_profiles=None):
    design = next(iter(package.solar_designs.values()), None)
    if design is None:
        return None
    validate_replacement(design, installed)
    from .penb_solar_thermal_main import validate
    system = bind_system(design, compiled, configuration)
    validate(configuration, system, active_systems=active_systems, cooling_profiles=cooling_profiles)
    return design


def prepare(project_id, revision, study_id, candidate_id):
    from . import penb_alternative_study as study, penb_alternative_intake as intake
    from . import penb_active_systems, penb_solar_thermal_main, penb_workflow, source_data
    from . import penb_pipeline_measures as measures
    from .penb_alternative_pv import _compile, digest

    request = study.PreviewRequest(revision=revision, study_id=study_id)
    document, source, receipt = study._source(project_id, request)
    proposal = next((item for item in source.candidates if item.id == candidate_id), None)
    if not receipt['source_intake_complete'] or proposal is None or proposal.design is None or (
            proposal.design.provider_id != 'renewables_solar_thermal_v1'):
        raise ValueError('Nejprve doložte úplné zadání solární alternativy v části H.')
    tariff_keys = {(tariff.direction, tariff.port_id, tariff.energy_basis)
                   for tariff in proposal.economics.tariffs}
    if tariff_keys != {('import', 'gas', 'fuel_LHV'), ('import', 'grid', 'electricity_AC'),
                       ('actual_export', 'grid', 'electricity_AC')}:
        raise ValueError('Solární alternativa vyžaduje ceny plynu, nákupu elektřiny a skutečné dodávky do sítě.')
    raw, _ = intake._ref(document, source_data.assess(document), proposal.design.source_ref)
    design = SolarThermalAlternative.model_validate(raw)
    if design.assessment_id != proposal.id or design.source_basis.sha256 != proposal.design.source_ref.asset_sha256:
        raise ValueError('Solární alternativa neodpovídá původnímu zadání kandidáta.')

    installed = penb_solar_thermal_main.registered_system(document)
    validate_replacement(design, installed)
    active, _ = penb_active_systems.selection(document, None)
    if active is not None:
        raise ValueError('Souběh solární alternativy s aktivní soustavou vyžaduje vlastní návrh.')
    from .penb_assessment_models import Assessment

    workflow = penb_solar_thermal_main.workflow(document, penb_workflow.report(document))
    if not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('Chybí zdrojová konfigurace výchozí budovy.')
    configuration = Assessment.model_validate(workflow['calculation']['configuration'])
    baseline = measures.Package.model_validate(receipt['baseline']['full_package'])
    excluded = set(receipt['baseline']['excluded_alternative_measure_ids'])
    retained = [change for change in baseline.changes if change.id not in excluded]
    effective = None
    if retained:
        effective = measures.Package.model_validate(dict(baseline.model_dump(mode='json'),
            changes=[change.model_dump(mode='json') for change in retained],
            measures=[measure.model_dump(mode='json') for measure in baseline.measures if measure.id not in excluded],
            included_alternative_ids=[], alternative_measure_ids={}, chp_designs={}, solar_designs={}))
        configuration = measures.apply(configuration, effective)
    if installed is not None:
        penb_solar_thermal_main.validate(configuration, installed, measures_package=effective)
    compiled = _compile(document, configuration, workflow=workflow)
    system = bind_system(design, compiled, configuration)
    _, _, fresh = study._source(project_id, request)
    if fresh['preview_sha256'] != receipt['preview_sha256']:
        raise ValueError('Zdrojové zadání se během přípravy solární alternativy změnilo.')
    return dict(document=document, proposal=proposal, configuration=configuration, compiled=compiled,
        design=design, system=system,
        before=dict(configuration=configuration, compiled=compiled, solar_installed=installed),
        after=dict(configuration=configuration, compiled=compiled, solar_design=design),
        binding=dict(project_id=project_id, revision=revision,
            study_id=study_id, candidate_id=candidate_id, source_document_sha256=digest(document),
            H1_preview_sha256=receipt['preview_sha256'], baseline_package_sha256=digest(baseline),
            candidate_design_sha256=digest(design), before_configuration_sha256=digest(configuration),
            after_configuration_sha256=digest(configuration)))


def calculate_pair(prepared, *, progress=None, result_observer=None):
    """Run independently compiled cases while keeping the original project read-only."""
    from copy import deepcopy
    from . import penb_pipeline_calculation

    results = {}
    installed = prepared.get('before', {}).get('solar_installed')
    solar_kwargs = {'solar_thermal':installed} if installed is not None else {}
    for role, design in (('before', None), ('after', prepared['design'])):
        compiled = deepcopy(prepared['compiled'])
        results[role] = penb_pipeline_calculation.calculate(
            compiled, prepared['configuration'],
            source_document=prepared['document'], solar_alternative_design=design, **solar_kwargs,
            progress=(lambda key, i, side=role: progress(side+'.'+key, i)) if progress else None)
        if result_observer is not None:
            result_observer(role, prepared['configuration'], compiled, results[role])
    return results


def physical_book(configuration, compiled, calculated, ownership_id, *, system=None):
    """Recompute actual purchased energy; on-site heat is not a cash import."""
    from . import penb_alternative_cashflow as cash, penb_systems
    from . import penb_solar_thermal_main, penb_solar_thermal_services
    from .penb_alternative_pv import digest

    actual = calculated['cases']['actual']
    services = compiled['services']
    if system is None:
        fresh = penb_systems.calculate(actual['thermal'], services, configuration,
                                       include_hourly_carriers=True)
    else:
        context = penb_solar_thermal_main.context(configuration, system)
        fresh = penb_solar_thermal_services.calculate(actual['thermal'], services, configuration,
            solar_context=context, include_hourly_carriers=True)
    carriers = fresh.pop('hourly_carriers_kwh')
    if digest(fresh) != digest(actual['systems']):
        raise ValueError('Hodinová bilance solární varianty se liší od nového výpočtu.')
    if fresh['fuel_energy_output_basis'] != 'net_calorific_value':
        raise ValueError('Nákup plynu vyžaduje bilanci na bázi výhřevnosti.')
    onsite = {'ambient', 'onsite_solar', 'onsite_solar_thermal'}
    unsupported = set(carriers)-onsite-{'gas', 'electricity'}
    if any(any(carriers[carrier]) for carrier in unsupported):
        raise ValueError('Solární varianta obsahuje nakupovaný energonositel bez cenového portu.')
    rows = fresh['hourly']
    return cash.PhysicalBook(book_type=cash.BOOK_TYPE, scope='whole_building_including_other_load',
        ownership_id=ownership_id, hour_of_year=[row['hour_of_year'] for row in rows],
        other_load_profile_kwh=services['other_electricity_kwh'], ports=[
            dict(direction='import', port_id='gas', energy_basis='fuel_LHV',
                 hourly_kwh=carriers.get('gas', [0.] * cash.YEAR)),
            dict(direction='import', port_id='grid', energy_basis='electricity_AC',
                 hourly_kwh=[row['grid_all_kwh'] for row in rows]),
            dict(direction='actual_export', port_id='grid', energy_basis='electricity_AC',
                 hourly_kwh=[row['export_kwh'] for row in rows]),
        ])


def compare_costs(prepared, results):
    from .penb_alternative_cashflow import derive_assessment

    systems = {'before':prepared.get('before', {}).get('solar_installed'), 'after':prepared['system']}
    books = {role: physical_book(prepared['configuration'], prepared['compiled'], result,
                prepared['binding']['project_id'], system=systems[role])
             for role,result in results.items()}
    primary = {role: result['cases']['actual']['systems']['annual_nonrenewable_primary_kwh']
               for role,result in results.items()}
    proposal = prepared['proposal']
    return derive_assessment(proposal, before_book=books['before'], after_book=books['after'],
        before_nonrenewable_primary_kwh=primary['before'], after_nonrenewable_primary_kwh=primary['after'],
        energy_calculation_basis=proposal.source_basis)


def _review_energy(document, current, calculated):
    from . import penb_solar_thermal_main
    from .penb_alternative_pv import _review_pair_methods

    review, compiled = _review_pair_methods(document, current, calculated, pair_label='solar_thermal_pair')
    if (raw := compiled.get('pipeline_solar_thermal')) is not None:
        selected = System.model_validate(raw)
        solar = penb_solar_thermal_main._review_selected(current['configuration'], compiled, calculated, selected)
        review['solar_thermal_review'] = solar
        if not solar['verified']:
            review['blockers'].append(dict(id='solar_source_feedback', reason='Solární bilance nebo tepelné vazby se liší.'))
            review['physical_energy_pair_side_verified'] = False
    elif any('solar_thermal' in case['systems'] for case in calculated['cases'].values()):
        raise ValueError('Výchozí stav solární alternativy obsahuje nečekanou termiku.')
    return review


def run(project_id, revision, study_id, candidate_id, *, progress=None, result_observer=None):
    prepared = prepare(project_id, revision, study_id, candidate_id)
    results = calculate_pair(prepared, progress=progress, result_observer=result_observer)
    reviews = {role: _review_energy(prepared['document'], prepared[role], result)
               for role,result in results.items()}
    if not all(review['physical_energy_pair_side_verified'] for review in reviews.values()):
        raise ValueError('Ověření solární alternativy neprošlo: '+repr(
            {role: review['blockers'] for role,review in reviews.items()}))
    comparison = compare_costs(prepared, results)
    if prepare(project_id, revision, study_id, candidate_id)['binding'] != prepared['binding']:
        raise ValueError('Zdroj solární alternativy se během výpočtu změnil.')
    return dict(method=METHOD, binding=prepared['binding'], cases_by_side=results, reviews=reviews,
                comparison=comparison, annual_calculation_performed=True, can_issue=False)
