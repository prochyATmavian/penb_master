"""Explicit statutory requirement relief, independent of energy/classification.

No equation, reference U or class limit is changed. A complete source-bound
legal request is re-evaluated and must match the actual requirement route and
external reference area. An exemption is reported as not applicable, never a
pass. Ordinary four-route calculations remain byte-for-byte unchanged.
"""
from . import penb_legal_scope as legal, penb_requirements, penb_refrigerated_envelope


def exemption(configuration):
    scope=getattr(configuration,'requirement_exemption_scope',None)
    if scope is None:return None
    result=legal.bind(scope,configuration.requirement_route,
        compiled_energy_reference_area_m2=configuration.energy_reference_area_m2,
        requirement_exemption_scope=scope)
    if not result['assessment_binding_verified'] or not result['statutory_requirement_exemption']:
        raise ValueError('Statutory requirement relief needs the complete matching current legal scope: '+
            ', '.join(result['binding_reasons']+[r['code'] for r in result['blockers']]))
    claims=[row for row in result['exemption_claims'] if row['requirement_exemption']]
    return dict(method='CZ406-7-5-source-bound-requirement-exemption-1',
        legal_scope_sha256=result['legal_scope_sha256'],claims=claims,
        legal_version=result['legal_version'],source_locator='406/2000 §7(5)',
        source_url=legal.LAW_URL,source_facts_authenticated=False,
        classification_required=True,energy_methods_validated=False,can_issue=False)


def calculate(configuration,indicators):
    evidence=exemption(configuration)
    if evidence is None:return penb_requirements.calculate(configuration.requirement_route,indicators,
        refrigerated_ids=penb_refrigerated_envelope.element_ids(configuration))
    return dict(purpose=configuration.requirement_route.purpose,applicable=False,
        checks=[],all_applicable_requirements_satisfied=None,
        reason='Požadavky podle §7(1) až (3) se v doloženém rozsahu výjimky §7(5) neuplatní; nejde o výsledek „splněno“.',
        statutory_exemption=evidence,
        reference_contract=penb_requirements.reference_contract(configuration.requirement_route),
        classification_and_calculated_energy_unchanged=True,
        can_issue=False)
