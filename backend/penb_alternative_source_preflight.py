"""Reject missing static source methods before spending a candidate year.

The real per-result method review is still mandatory after calculation.
This only checks already implemented solar/lighting/capacity source paths;
it does not accept a source generator, thermal result or complete PENB.
"""
from copy import deepcopy


def evaluate(document, current):
    from . import penb_reference_calculation as refs, penb_multizone_reporting as capacity
    from . import penb_assessment_calc as assessment, penb_active_scope as scope
    cfg = current['configuration']
    compiled = deepcopy(current['compiled'])
    plan = assessment.reference_plan(compiled, cfg)
    references = refs.build_references(compiled, cfg,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=cfg.reference_selection_policy, boundary_contexts=cfg.reference_boundary_contexts)
    compiled.update({key: references['classification']['audit'][key] for key in refs.AUDIT_KEYS})
    proof = capacity.reference_capacity_observations(cfg, compiled, references, source_document=document)
    report = scope.report(cfg, compiled, system_cases=None,
        reference_capacity_acceptance=proof, source_document=document)
    indexed = {r['id']: r for r in report['components']}
    if len(indexed) != len(report['components']):
        raise ValueError('Duplicate static method identities in H preflight.')
    required = {'lighting', 'solar', 'capacity', 'reference_internal_aggregate_classification'}
    if plan['requirement_applicable']:
        required.add('reference_internal_aggregate_requirement')
    if indexed.get('solar', {}).get('applicability') == 'present':
        required.add('reference_shading')
    blockers = []
    rows = []
    for ident in sorted(required):
        row = indexed.get(ident)
        if row is None:
            blockers.append(dict(id=ident, reason='Missing explicit static method row.'))
            continue
        rows.append(deepcopy(row))
        accepted = row['status'] == 'verified_component_for_declared_scope' and row['applicability'] == 'present'
        absent = row['status'] == 'not_applicable' and row['applicability'] == 'absent'
        if not (accepted or absent):
            blockers.append(dict(id=ident, reason=row['reason'], status=row['status'], scope=row.get('scope')))
    from . import penb_source_admission_census
    return penb_source_admission_census.overlay(dict(static_source_methods_prepared=not blockers, blockers=blockers, components=rows,
        reference_capacity_source_review=proof, reference_plan=plan,
        annual_calculation_performed=False, energy_result_reviewed=False,
        full_four_family_H_accepted=False, can_issue=False), document, current, report)
