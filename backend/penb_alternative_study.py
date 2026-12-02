"""Internal, source-bound dispatcher for declared H candidates.

Preview never runs a year. A missing provider or rejected composition is
an engine state, never a technical exclusion. Exclusions retain their
original documentary finding; this dispatcher does not certify its meaning.
Fresh physical/cash review is deliberately separate from complete-PENB H
acceptance and from the existing combined-recommendation calculation.
"""
from copy import deepcopy

from pydantic import Field

from .models import Model
from . import store, penb_alternative_intake as intake
from . import penb_alternative_cashflow as cash
from .penb_alternative_models import Study, FAMILIES

METHOD = 'source-bound-H-candidate-dispatch-and-fresh-review-v1'
IMPLEMENTED = {'renewables_pv_v1', 'renewables_solar_thermal_v1', 'heat_pump_seasonal_v1', 'district_heat_v1', 'chp_upgrade_v1', 'chp_installation_v1'}


class PreviewRequest(Model):
    revision: int = Field(strict=True, ge=0)
    study_id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')


class RunRequest(PreviewRequest):
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


def _provider(ident):
    # An input cannot select an arbitrary Python class/module or filepath.
    if ident == 'renewables_pv_v1':
        from . import penb_alternative_pv
        return penb_alternative_pv
    if ident == 'renewables_solar_thermal_v1':
        from . import penb_alternative_solar_thermal
        return penb_alternative_solar_thermal
    if ident == 'heat_pump_seasonal_v1':
        from . import penb_alternative_heat_pump
        return penb_alternative_heat_pump
    if ident == 'district_heat_v1':
        from . import penb_alternative_district
        return penb_alternative_district
    if ident in {'chp_upgrade_v1', 'chp_installation_v1'}:
        from . import penb_alternative_chp
        return penb_alternative_chp
    raise ValueError('No admitted internal H runner for ' + str(ident))


def _source(project_id, request):
    source = intake.preview(project_id, intake.PreviewRequest(
        revision=request.revision, study_id=request.study_id))
    doc = store.get(project_id)
    intake._revision(doc, request.revision)
    if intake.digest(doc.model_dump(mode='json')) != source['source_document_sha256']:
        raise ValueError('The source Study changed while preparing H candidates.')
    study = Study.model_validate(deepcopy(doc.penb[intake.REGISTRY][request.study_id]))
    return doc, study, source


def preview(project_id, request):
    """Return concrete source/provider states with zero annual calculations."""
    request = PreviewRequest(revision=request.revision, study_id=request.study_id)
    doc, study, source = _source(project_id, request)
    indexed = {row['id']: row for row in source['candidates']}
    rows = []
    for proposal in study.candidates:
        declaration = proposal.technical.declaration
        row = dict(id=proposal.id, family=proposal.family,
            technical_declaration=declaration, annual_case_required=declaration == 'proposed_feasible',
            annual_calculation_performed=False, ready_to_calculate=False,
            technical_conclusion_accepted=False, source_semantics_certified=False)
        if not source['source_intake_complete'] or not indexed[proposal.id]['source_binding_verified']:
            row.update(state='source_intake_incomplete', scope='building_input')
        elif declaration == 'source_excluded':
            row.update(state='source_exclusion_recorded', scope='documentary_source',
                source_finding=proposal.technical.finding,
                source_refs=[r.model_dump(mode='json') for r in proposal.technical.source_refs])
        elif declaration == 'undetermined':
            row.update(state='technical_facts_missing', scope='building_input')
        elif proposal.design.provider_id not in IMPLEMENTED:
            row.update(state='provider_not_implemented', scope='engine',
                provider_id=proposal.design.provider_id)
        else:
            provider = _provider(proposal.design.provider_id)
            try:
                prepared = provider.prepare(project_id, request.revision, study.id, proposal.id)
                from . import penb_alternative_source_preflight
                from . import penb_source_admission_census
                roles = prepared.get('case_roles', ('before', 'after'))
                static = {side: penb_alternative_source_preflight.evaluate(prepared['document'],
                    penb_source_admission_census.bind_provider_context(prepared[side],prepared['document'],
                        study.id,proposal.id,proposal.design.provider_id))
                    for side in roles}
                ready = all(r['static_source_methods_prepared'] for r in static.values())
                row.update(state='source_and_operator_prepared' if ready else 'static_source_method_not_prepared',
                    scope='candidate_input' if ready else 'source_method_preflight',
                    provider_id=proposal.design.provider_id, ready_to_calculate=ready,
                    binding=prepared['binding'], case_roles=list(roles), static_source_methods=static)
            except (ValueError, TypeError, KeyError) as exc:
                # A failed composition is not silently converted into NE or
                # an instruction to invent/change building facts.
                row.update(state='provider_preflight_rejected', scope='preflight',
                    provider_id=proposal.design.provider_id, reason=str(exc),
                    requires_diagnosis=True)
        rows.append(row)
    final_doc, _, final_source = _source(project_id, request)
    if (intake.digest(doc.model_dump(mode='json')) != intake.digest(final_doc.model_dump(mode='json')) or
            source['preview_sha256'] != final_source['preview_sha256']):
        raise ValueError('H sources or implementation changed during provider preparation.')
    computable = [r for r in rows if r['ready_to_calculate']]
    blockers = [r for r in rows if not r['ready_to_calculate'] and r['state'] != 'source_exclusion_recorded']
    documentary_only = (source['source_intake_complete'] and source['four_family_inventory_present']
        and bool(rows) and all(r['state'] == 'source_exclusion_recorded' for r in rows))
    result = dict(method=METHOD, project_id=project_id, revision=request.revision,
        study_id=study.id, source_document_sha256=source['source_document_sha256'],
        study_sha256=source['study_sha256'], H1_preview_sha256=source['preview_sha256'],
        implementation_sources=source['implementation_sources'],
        candidates=rows, missing_families=source['missing_families'],
        four_family_inventory_present=source['four_family_inventory_present'],
        source_intake_complete=source['source_intake_complete'],
        source_questions=source['questions'], blockers=blockers,
        ready_to_calculate=bool(computable) and not blockers and source['source_intake_complete'],
        documentary_only_ready=documentary_only, candidate_count_to_calculate=len(computable), annual_calculation_performed=False,
        full_four_family_H_accepted=False, main_pipeline_integrated=False,
        can_generate_complete_unsigned_penb=False, can_issue=False)
    result['preview_sha256'] = intake.digest(result)
    return result


def _book(provider_id, provider, current, result, owner):
    if provider_id == 'renewables_pv_v1':
        return provider.physical_book(current['configuration'], result, owner, compiled=current['compiled'])
    if provider_id == 'renewables_solar_thermal_v1':
        design = current.get('solar_design')
        return provider.physical_book(current['configuration'], current['compiled'], result, owner,
                                      system=design.after_solar_thermal if design else current.get('solar_installed'))
    return provider.physical_book(current['configuration'], current['compiled'], result, owner)


def _review_pair(project_id, request, proposal, result):
    """Reproduce actual ports and cash, ignoring saved PASS/derived scalars."""
    provider = _provider(proposal.design.provider_id)
    prepared = provider.prepare(project_id, request.revision, request.study_id, proposal.id)
    if result.get('binding') != prepared['binding'] or result.get('method') != provider.METHOD:
        raise ValueError('The candidate result belongs to another source design or provider.')
    roles = prepared.get('case_roles', ('before', 'after'))
    if set(result.get('cases_by_side', {})) != set(roles):
        raise ValueError('The H result must preserve exactly its own source case roles.')
    reviews = {}; books = {}
    for side in roles:
        reviews[side] = provider._review_energy(prepared['document'], prepared[side], result['cases_by_side'][side])
        if reviews[side].get('physical_energy_pair_side_verified') is not True:
            raise ValueError('Fresh H method review failed for ' + proposal.id + '/' + side + ': ' + repr(reviews[side]['blockers']))
        if side != 'before' or 'replacement' not in roles:
            books[side] = _book(proposal.design.provider_id, provider, prepared[side], result['cases_by_side'][side], project_id)
    derived = cash.derive_assessment(proposal, before_book=books.get('before'), after_book=books['after'],
        before_nonrenewable_primary_kwh=result['cases_by_side']['before']['cases']['actual']['systems']['annual_nonrenewable_primary_kwh'],
        after_nonrenewable_primary_kwh=result['cases_by_side']['after']['cases']['actual']['systems']['annual_nonrenewable_primary_kwh'],
        energy_calculation_basis=proposal.source_basis, replacement_book=books.get('replacement'))
    if intake.digest(derived) != intake.digest(result.get('comparison')):
        raise ValueError('The saved H financial/primary result differs from fresh physical source books.')
    return dict(binding=prepared['binding'], reviews=reviews, comparison=derived,
        numerical_pair_freshly_reviewed=True, technical_semantics_certified=False)


def run(project_id, request, *, progress=None, result_observer=None):
    """Own provider years only; no project mutation, caller-supplied results or H waiver."""
    request = RunRequest.model_validate(request.model_dump(mode='python'))
    inspected = preview(project_id, request)
    if request.preview_sha256 != inspected['preview_sha256']:
        raise ValueError('The H preview is stale; repeat source/provider preparation.')
    if not (inspected['ready_to_calculate'] or inspected['documentary_only_ready']):
        raise ValueError('Complete the concrete source/provider blockers before running this Study.')
    _, study, source = _source(project_id, request)
    cases = {}; reviews = {}; exclusions = []
    common_baseline = None
    for proposal in study.candidates:
        if proposal.technical.declaration == 'source_excluded':
            exclusions.append(dict(id=proposal.id, family=proposal.family,
                source_finding=proposal.technical.finding,
                source_refs=[r.model_dump(mode='json') for r in proposal.technical.source_refs],
                annual_calculation_performed=False, technical_semantics_certified=False))
            continue
        provider = _provider(proposal.design.provider_id)
        cases[proposal.id] = provider.run(project_id, request.revision, study.id, proposal.id,
            progress=(lambda key, n, ident=proposal.id: progress(ident + '.' + key, n)) if progress else None,
            result_observer=(lambda side, cfg, compiled, result, ident=proposal.id:
                result_observer(ident, side, cfg, compiled, result)) if result_observer else None)
        reviews[proposal.id] = _review_pair(project_id, request, proposal, cases[proposal.id])
        # The candidate portfolios must share the exact same source building
        # after K1–3, not merely a nearby annual total or reference class.
        before = reviews[proposal.id]['binding']['before_configuration_sha256']
        if common_baseline is None:
            common_baseline = before
        elif before != common_baseline:
            raise ValueError('H candidates do not share one exact post-K1–3 baseline configuration.')
    _, _, final_source = _source(project_id, request)
    if final_source['preview_sha256'] != source['preview_sha256']:
        raise ValueError('The original source Study changed during the candidate years.')
    return dict(method=METHOD, preview=inspected, candidate_cases=cases,
        fresh_candidate_reviews=reviews, documentary_exclusions=exclusions,
        common_before_configuration_sha256=common_baseline,
        all_declared_candidates_numerically_reviewed=True,
        annual_calculation_performed=bool(cases),
        full_four_family_H_accepted=False, main_pipeline_integrated=False,
        can_generate_complete_unsigned_penb=False, can_issue=False)
