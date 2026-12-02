"""Compose a freshly evaluated cooling service with independent H/TV proofs.

This private reporting helper does not calculate or certify a thermal need.
The caller must obtain cooling_review from penb_cooling_source.evaluate in
the same report call; an input preview or persisted acceptance is insufficient.
"""
from copy import deepcopy


def compose(systems_review, shared_review, cooling_review, *,
            ventilation_verified=False, photovoltaic_verified=False):
    if not (cooling_review and cooling_review.get('phase') == 'results'
            and cooling_review.get('normative_cooling_method_accepted') is True
            and cooling_review.get('results_checked') is True
            and cooling_review.get('input_binding_verified') is True
            and cooling_review.get('current_case_binding_verified') is True
            and cooling_review.get('accepted_scope_sha256')):
        return systems_review, None
    result = deepcopy(systems_review)
    if shared_review is not None:
        covered = {'cooling needs separate proof'}
        if ventilation_verified:
            covered.add('mechanical ventilation needs separate proof')
        if photovoltaic_verified:
            covered.add('PV/storage needs separate proof')
        remaining = [r for r in shared_review['unsupported_used_components'] if r not in covered]
        upstream = shared_review['shared_H_TV_component']['status'] == 'verified_component_for_declared_scope'
        missing = [] if upstream else ['Použité role H/TV dosud nemají vlastní aktuální přejímku.']
    else:
        # Earlier independently verified composition may already have removed
        # ventilation/PV. Remove only this proof's cooling service here.
        remaining = [r for r in result.get('other_used_branches', []) if r != 'cooling']
        result['other_used_branches'] = remaining
        leaves = [result['actual'], *result['references'].values()]
        upstream = all(r['status'] in ('verified_component_for_declared_scope', 'not_applicable') for r in leaves)
        missing = [r['reason'] for r in leaves if r['status'] not in ('verified_component_for_declared_scope', 'not_applicable')]
    verified = upstream and not remaining
    result['combined'] = dict(status='verified_component_for_declared_scope' if verified else 'method_evidence_missing',
        reason='Použité zdrojové komponenty H/TV mají vlastní důkazy a oddělená chladicí služba A25/A26 má aktuální zdrojovou i výsledkovou přejímku.'
            if verified else ' '.join(missing + remaining))
    return result, dict(cooling_scope_sha256=cooling_review['accepted_scope_sha256'],
        covers_only='separately source-bound A25/A26 sensible cooling service',
        upstream_source_components_verified=upstream, remaining_used_components=remaining,
        combined_verified=verified, heating_and_DHW_math_changed=False,
        cooling_room_need_verified=False, can_issue=False)
