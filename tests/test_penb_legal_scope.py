"""Source-first legal threshold and misuse tests, no energy solver."""
from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path

import pytest

from backend import penb_legal_scope as l,penb_requirements


OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-pipeline-2026-10-28/legal'
WITNESS_SHA='f62ae6175015ed4a7ae8d2e2af54888ab7717581b57f5d47614daa517898d153'
WITNESS=json.loads((OUT/'legal-boundary-witness-before-implementation001.json').read_text())


def basis(label='scope'):
    return dict(title='Authored synthetic '+label,edition='test-only2026',locator='Witness '+label,
        sha256=hashlib.sha256(label.encode()).hexdigest())


def request(purpose='sale',area=100):
    result=dict(method=l.METHOD,source_basis=basis(),purpose=purpose,
        assessment_date='2026-10-28',building_id='building1',variant_id='actual1',
        building_state='existing_actual',state_basis=basis('current-state'),boundary_kind='whole_building',
        geometry_basis=basis('external-area'),energy_reference_area_m2=area,
        public_authority_use=False,intended_for_public_use=False,use_basis=basis('building-use'),
        exemption_review_basis=basis('exemption-inventory'),exemptions=[])
    if purpose in {'new_building','major_change','other_change','extension'}:
        result.update(building_state='proposed',variant_id='proposed1',decision_date='2026-09-01',
            decision_event='permit_became_final',decision_date_basis=basis('permit'))
    if purpose in {'major_change','other_change','extension'}:
        result['change']=dict(source_basis=basis('change'),original_energy_reference_area_m2=area,
            resulting_energy_reference_area_m2=area,changed_envelope_area_m2=30 if purpose!='other_change' else 20,
            final_envelope_area_m2=100)
    if purpose=='district_heating_change':
        result.update(building_state='proposed',district_heating_present=True,district_heating_connection_basis=basis('district-connection'),
            existing_heating_cannot_continue=False,heating_continuation_basis=basis('heating-continuation'),
            residential_unit_count=2)
    return result


def part_request(area=40):
    c=request(area=area);c['boundary_kind']='self_contained_part'
    c['part']=dict(source_basis=basis('part-supply'),part_id='unit1',whole_building_id='building1',
        intended_for_independent_use=True,independent_heat_or_cold_source=True,
        separately_metered_supply=False,centrally_regulated_supply=False,supply_independent_of_remaining_building=False)
    return c


def claim(c,kind,**kw):c['exemptions']=[dict(kind=kind,source_basis=basis('claim-'+kind),**kw)];return c


@pytest.fixture(autouse=True)
def no_energy_solver(monkeypatch):
    from backend import epb_building,penb_systems
    def forbidden(*a,**kw):pytest.fail('Legal preselection must not compute energy or change its acceptance.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(penb_systems,'calculate',forbidden)


def test_original_requirement_math_and_targets_are_preserved():
    c=json.loads((OUT/'legal-contract-before-implementation001.json').read_text())
    original=Path(penb_requirements.__file__)
    source=original.read_bytes()
    for optional_evidence_addition in (
        b'from .penb_changed_equipment_rating import EquipmentRating\n',
        b'    equipment_rating:EquipmentRating|None=Field(default=None,exclude_if=lambda value:value is None)\n',
        b'from .penb_reference_values import ChangedWallMass, round_changed_element_u\n',
        b'    wall_mass:ChangedWallMass|None=Field(default=None,exclude_if=lambda value:value is None)\n',
        b"        wall_evidence = {'wall_mass': item.wall_mass.model_dump(mode='json')} if item.wall_mass else {}\n",
        b'        assessed_u = item.actual_u_w_m2k if item.id in refrigerated_ids else round_changed_element_u(item.actual_u_w_m2k)\n',
        b"        raw_u = {'unrounded_actual': item.actual_u_w_m2k} if assessed_u != item.actual_u_w_m2k else {}\n",
        b',**wall_evidence,**raw_u',
    ):
        assert source.count(optional_evidence_addition)==1
        source=source.replace(optional_evidence_addition,b'')
    for rounded in (b'actual=assessed_u,', b'satisfied=assessed_u<='):
        assert source.count(rounded)==1
        source=source.replace(rounded,rounded.replace(b'assessed_u',b'item.actual_u_w_m2k'))
    for signature, legacy in ((b', refrigerated_ids', b''), (b',*,refrigerated_ids=()', b''),
                              (b',refrigerated_ids)', b')')):
        assert source.count(signature)==1
        source=source.replace(signature,legacy)
    assert hashlib.sha256(source).hexdigest()==c['legacy_preservation']['backend/penb_requirements.py']
    assert hashlib.sha256((OUT/'legal-boundary-witness-before-implementation001.json').read_bytes()).hexdigest()==WITNESS_SHA
    assert WITNESS['created_before_implementation'] and not WITNESS['production_imported']
    assert not WITNESS['production_outputs_used_to_define_targets']


@pytest.mark.parametrize('purpose,legacy,needs',[
    ('sale','existing_sale_or_rent',True),('rent','existing_sale_or_rent',True),
    ('new_building','new_building_from_2022',True),('major_change','major_change',True),
    ('other_change','other_change',False),('extension','major_change',True),
    ('public_authority','existing_sale_or_rent',False),('voluntary','existing_sale_or_rent',False),
    ('district_heating_change','existing_sale_or_rent',True)])
def test_selected_purpose_has_explicit_compatible_legacy_route(purpose,legacy,needs):
    r=l.evaluate(request(purpose));assert r['ready_for_assessment'],r
    assert r['requirement_route']['purpose']==legacy
    assert r['needs_penb'] is needs
    assert not r['energy_methods_validated'] and not r['source_facts_authenticated']
    assert not r['whole_PENB_accepted'] and not r['can_issue']


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='major_fraction'])
def test_strict_major_change_threshold_uses_final_envelope(w):
    c=request('extension');c['change'].update(changed_envelope_area_m2=w['changed'],final_envelope_area_m2=w['final'])
    r=l.evaluate(c);assert r['derived_change_kind']==('major_change' if w['major'] else 'other_change')
    assert r['needs_penb'] is w['major']
    assert ('changed_element_and_system_records' in r['required_outputs']) is not w['major']


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='expansion'])
def test_exact_two_and_half_extension_switch_preserves_existing_requirement_contract(w):
    c=request('extension',area=w['final']);c['change'].update(original_energy_reference_area_m2=w['original'])
    r=l.evaluate(c);assert r['ready_for_assessment']
    downstream=penb_requirements.reference_contract(r['requirement_route'])
    assert downstream['extension_requires_new_building'] is w['new']


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='authority'])
def test_authority_obligation_is_strict_over_250(w):
    c=request('public_authority',w['area']);c.update(public_authority_use=True,intended_for_public_use=True)
    r=l.evaluate(c);assert r['ready_for_assessment'];assert r['needs_penb'] is w['needs']
    assert r['display_required'] is w['needs']


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='sale_public_display'])
def test_display_500_threshold_is_inclusive_when_public(w):
    c=request(area=w['area']);c['intended_for_public_use']=True
    assert l.evaluate(c)['display_required'] is w['display']
    c['intended_for_public_use']=False;assert l.evaluate(c)['display_required'] is False


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='small'])
def test_under_50_is_strict(w):
    c=claim(request(area=w['area']),'under_50_m2');r=l.evaluate(c)
    assert r['exemption_claims'][0]['certificate_exemption'] is w['exempt']
    assert r['needs_penb'] is (not w['exempt'])


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='recreation'])
def test_recreation_strict_fraction_requires_seasonal_use(w):
    c=claim(request(),'seasonal_family_recreation',seasonal_use=True,recreation_energy_fraction_of_full_year=w['fraction'])
    assert l.evaluate(c)['exemption_claims'][0]['certificate_exemption'] is w['exempt']
    c['exemptions'][0]['seasonal_use']=False
    assert not l.evaluate(c)['exemption_claims'][0]['certificate_exemption']


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='industrial'])
def test_industrial_195_MWh_is_inclusive(w):
    c=claim(request(),'industrial_workshop_agricultural',annual_energy_kwh=w['kwh'])
    assert l.evaluate(c)['exemption_claims'][0]['certificate_exemption'] is w['exempt']


def test_unknown_public_display_is_a_question_not_false_or_approved():
    c=request(area=500);c['intended_for_public_use']=None
    r=l.evaluate(c);assert not r['ready_for_assessment'] and r['display_required'] is None
    assert 'intended_for_public_use' in {q['field'] for q in r['missing_inputs']}


def test_unknown_authority_use_cannot_hide_display_below_500():
    c=request(area=300);c.update(public_authority_use=None,intended_for_public_use=True)
    r=l.evaluate(c);assert not r['ready_for_assessment'] and r['display_required'] is None
    assert 'public_authority_use' in {q['field'] for q in r['missing_inputs']}


def test_voluntary_label_does_not_waive_an_independent_authority_obligation():
    c=request('voluntary',300);c.update(public_authority_use=True,intended_for_public_use=False)
    r=l.evaluate(c);assert r['needs_penb'] and not r['display_required']
    c['public_authority_use']=None
    assert not l.evaluate(c)['ready_for_assessment']


def test_pre1947_transaction_agreement_does_not_waive_authority_duty():
    c=claim(request(area=300),'sale_rent_pre1947_agreement',constructed_on='1900-01-01',
        last_major_change_on='1946-12-31',written_bilateral_agreement=True)
    c.update(public_authority_use=True,intended_for_public_use=True)
    r=l.evaluate(c);assert r['needs_penb'] and r['display_required']


def test_missing_geometry_source_prevents_threshold_decision():
    c=claim(request(area=40),'under_50_m2');c['geometry_basis']=None
    r=l.evaluate(c);assert not r['ready_for_assessment']
    assert not r['exemption_claims'][0]['certificate_exemption']


@pytest.mark.parametrize('value',[True,'100',float('inf'),float('nan'),0,-1])
def test_invalid_geometry_operands_cannot_cross_a_legal_threshold(value):
    c=request();c['energy_reference_area_m2']=value
    with pytest.raises(ValueError):l.evaluate(c)


def test_change_claim_must_agree_with_derived_scope_and_area():
    c=request('major_change');c['change']['changed_envelope_area_m2']=25
    r=l.evaluate(c);assert any(x['code']=='change_purpose_mismatch' for x in r['blockers'])
    c=request('major_change');c['change']['resulting_energy_reference_area_m2']=101
    assert any(x['code']=='resulting_area_mismatch' for x in l.evaluate(c)['blockers'])


def test_missing_change_scope_or_envelope_produces_exact_questions():
    c=request('major_change');c['change']=None
    assert 'change' in {q['field'] for q in l.evaluate(c)['missing_inputs']}
    c=request('major_change');c['change']['final_envelope_area_m2']=None
    assert 'change.envelope_areas' in {q['field'] for q in l.evaluate(c)['missing_inputs']}


def test_part_needs_real_independent_supply_not_only_a_cost_allocator():
    c=part_request();assert l.evaluate(c)['ready_for_assessment']
    p=c['part'];p.update(independent_heat_or_cold_source=False,separately_metered_supply=True,
        centrally_regulated_supply=False,supply_independent_of_remaining_building=True)
    r=l.evaluate(c);assert not r['ready_for_assessment'] and not r['standalone_part_eligible']
    p['centrally_regulated_supply']=True;assert l.evaluate(c)['standalone_part_eligible']


def test_small_apartment_does_not_exempt_a_large_building():
    c=claim(part_request(40),'under_50_m2')
    r=l.evaluate(c);assert not r['ready_for_assessment'] and not r['exemption_claims'][0]['certificate_exemption']
    c.update(whole_building_energy_reference_area_m2=3000,whole_building_geometry_basis=basis('whole-area'))
    r=l.evaluate(c);assert r['ready_for_assessment'] and r['needs_penb']


def test_part_can_use_current_whole_building_certificate_without_standalone_eligibility():
    c=part_request();c['part'].update(independent_heat_or_cold_source=False)
    c['existing_whole_building_certificate']=dict(source_basis=basis('existing-certificate'),
        validity_review_basis=basis('validity'),certificate_id='P123',whole_building_id='building1',
        issued_on='2025-01-01',declared_valid_until='2035-01-01',no_major_or_heating_cooling_DHW_change_since_issue=True)
    r=l.evaluate(c);assert r['existing_whole_building_certificate_can_cover_part']
    assert not r['needs_penb'] and r['certificate_required_by_purpose']
    assert r['workflow_disposition']=='reuse_existing_whole_building_certificate'
    assert not r['ready_for_assessment']
    c['existing_whole_building_certificate']['no_major_or_heating_cooling_DHW_change_since_issue']=False
    assert not l.evaluate(c)['existing_whole_building_certificate_can_cover_part']


def test_reused_certificate_does_not_waive_public_display():
    c=part_request();c.update(whole_building_energy_reference_area_m2=600,
        whole_building_geometry_basis=basis('whole-area'),intended_for_public_use=True)
    c['existing_whole_building_certificate']=dict(source_basis=basis('existing-certificate'),
        validity_review_basis=basis('validity'),certificate_id='P123',whole_building_id='building1',
        issued_on='2025-01-01',declared_valid_until='2035-01-01',no_major_or_heating_cooling_DHW_change_since_issue=True)
    assert l.evaluate(c)['display_required'] is True

    c.update(whole_building_energy_reference_area_m2=None, whole_building_geometry_basis=None,
        intended_for_public_use=None)
    result=l.evaluate(c)
    assert result['display_required'] is None
    assert result['workflow_disposition']=='resolve_legal_scope'
    assert 'whole_building_energy_reference_area_m2' in {row['field'] for row in result['missing_inputs']}


def test_part_does_not_waive_whole_building_authority_duty_when_not_open_to_public():
    c=part_request()
    c.update(public_authority_use=True,intended_for_public_use=False)
    result=l.evaluate(c)
    assert not result['ready_for_assessment']
    assert 'whole_building_energy_reference_area_m2' in {row['field'] for row in result['missing_inputs']}


@pytest.mark.parametrize('field,value',[('whole_building_id','other'),('declared_valid_until','2040-01-01'),('issued_on','2027-01-01')])
def test_invalid_existing_certificate_cannot_cover_part(field,value):
    c=part_request();c['part']['independent_heat_or_cold_source']=False
    c['existing_whole_building_certificate']=dict(source_basis=basis('existing-certificate'),validity_review_basis=basis('validity'),
        certificate_id='P123',whole_building_id='building1',issued_on='2025-01-01',declared_valid_until='2035-01-01',
        no_major_or_heating_cooling_DHW_change_since_issue=True)
    c['existing_whole_building_certificate'][field]=value
    r=l.evaluate(c);assert not r['existing_whole_building_certificate_can_cover_part'] and not r['ready_for_assessment']


def test_part_cannot_prove_new_building_requirement_for_whole():
    c=part_request();c.update(purpose='new_building',building_state='proposed',decision_date='2026-09-01',
        decision_event='permit_became_final',decision_date_basis=basis('permit'))
    assert any(x['code']=='whole_building_requirement_scope_required' for x in l.evaluate(c)['blockers'])


def test_site_requires_separate_building_assessments_and_does_not_clone_one_area():
    c=request();c.update(boundary_kind='multi_building_site',site_building_ids=['A','B'])
    r=l.evaluate(c);assert not r['ready_for_assessment']
    assert any(x['code']=='separate_building_assessments_required' for x in r['blockers'])
    assert 'per_building_assessments_and_site_energy_annex' in r['required_outputs']


def test_heritage_zone_is_not_reservation_and_does_not_waive_certificate():
    c=claim(request(),'heritage_zone_adverse_effect',binding_heritage_opinion_basis=basis('binding-opinion'),
        significant_character_or_appearance_change=True)
    r=l.evaluate(c);assert r['needs_penb'] and not r['exemption_claims'][0]['certificate_exemption']
    assert r['exemption_claims'][0]['requirement_exemption']
    for kind in ['cultural_monument','heritage_reservation']:
        r=l.evaluate(claim(request(),kind));assert not r['needs_penb']
        assert not r['exemption_claims'][0]['requirement_exemption']


def test_requirements_exemption_does_not_become_a_fake_sale_route():
    c=claim(request('major_change'),'major_change_energy_audit_unfit',energy_audit_basis=basis('audit'),
        audit_proves_technically_or_economically_unsuitable=True)
    r=l.evaluate(c);assert r['needs_penb'] and r['requirement_route']['purpose']=='major_change'
    assert r['ready_for_assessment'] and r['statutory_requirement_exemption']
    assert not l.bind(c,r['requirement_route'])['assessment_binding_verified']
    assert l.bind(c,r['requirement_route'],requirement_exemption_scope=c)['assessment_binding_verified']
    c['purpose']='other_change';c['change']['changed_envelope_area_m2']=20
    assert not l.evaluate(c)['exemption_claims'][0]['requirement_exemption']


def test_voluntary_assessment_remains_possible_for_small_exempt_building():
    c=claim(request('voluntary',40),'under_50_m2');r=l.evaluate(c)
    assert r['ready_for_assessment'] and r['voluntary_assessment_requested'] and not r['needs_penb']


@pytest.mark.parametrize('date_string,agreement,exempt',[('1946-12-31',True,True),('1947-01-01',True,False),
    ('1946-12-31',False,False)])
def test_pre1947_needs_both_dates_and_bilateral_written_agreement(date_string,agreement,exempt):
    c=claim(request(),'sale_rent_pre1947_agreement',constructed_on='1900-01-01',last_major_change_on=date_string,
        written_bilateral_agreement=agreement)
    assert l.evaluate(c)['exemption_claims'][0]['certificate_exemption'] is exempt


@pytest.mark.parametrize('state',['proposed','as_built'])
def test_sale_or_public_duty_cannot_masquerade_proposed_as_current(state):
    c=request();c['building_state']=state
    assert any(x['code']=='actual_state_required' for x in l.evaluate(c)['blockers'])


@pytest.mark.parametrize('d',['2026-07-31','2027-01-01','2030-01-01'])
def test_outside_reviewed_legal_version_cannot_auto_accept(d):
    c=request();c['assessment_date']=d
    assert any(x['code']=='legal_version_review_required' for x in l.evaluate(c)['blockers'])


def test_requirement_date_is_source_bound_and_version_checked():
    c=request('new_building');c['decision_date_basis']=None
    assert 'decision_date' in {q['field'] for q in l.evaluate(c)['missing_inputs']}
    c=request('new_building');c['decision_date']='2024-08-31'
    assert any(x['code']=='requirement_version_review_required' for x in l.evaluate(c)['blockers'])


def test_design_for_permit_does_not_invent_future_final_permit_date():
    c=request('new_building');c.update(decision_event='permit_application_not_yet_decided',decision_date='2026-10-28')
    r=l.evaluate(c);assert r['ready_for_assessment'] and r['notices']
    c['decision_date']='2026-09-01'
    assert any(x['code']=='permit_application_current_date_required' for x in l.evaluate(c)['blockers'])


def indicators(state,delivered=100,nren=100,area=100):
    return dict(source_basis=basis(state),building_id='building1',variant_id=state+'1',state=state,
        physical_input_sha256=('a' if state=='before' else 'b')*64,
        services_configuration_sha256=('c' if state=='before' else 'd')*64,energy_reference_area_m2=area,
        annual_delivered_kwh=delivered,annual_nonrenewable_primary_kwh=nren)


@pytest.mark.parametrize('w',[w for w in WITNESS['cases'] if w['kind']=='szte'])
def test_district_indicator_OR_including_equality(w):
    c=request('district_heating_change');c['variant_id']='after1'
    r=l.compare_district_change(c,indicators('before',w['before_delivered'],w['before_nren']),
        indicators('after',w['after_delivered'],w['after_nren']))
    assert r['condition_satisfied'] is w['satisfied']
    assert not r['energy_methods_validated'] and not r['can_issue']


def test_district_compares_per_area_indicators_not_unscaled_annual_totals():
    c=request('district_heating_change',200);c['variant_id']='after1'
    r=l.compare_district_change(c,indicators('before',100,100,100),indicators('after',150,150,200))
    assert r['condition_satisfied']
    assert r['checks'][0]['before_kwh_m2_year']==1 and r['checks'][0]['after_kwh_m2_year']==.75


def test_district_entire_multiunit_scope_and_continuation_exception():
    c=part_request();c.update(purpose='district_heating_change',building_state='proposed',district_heating_present=True,
        district_heating_connection_basis=basis('district'),existing_heating_cannot_continue=False,
        heating_continuation_basis=basis('continue'),residential_unit_count=2)
    assert any(x['code']=='district_change_entire_multiunit_building' for x in l.evaluate(c)['blockers'])
    c=request('district_heating_change');c.update(variant_id='after1',existing_heating_cannot_continue=True)
    r=l.compare_district_change(c,indicators('before'),indicators('after',150,150))
    assert r['continued_heating_impossible_exception'] and r['condition_satisfied']
    c=request('district_heating_change',300);c.update(existing_heating_cannot_continue=True,
        public_authority_use=True,intended_for_public_use=False)
    assert l.evaluate(c)['needs_penb']


@pytest.mark.parametrize('field,value',[('building_id','other'),('variant_id','before1'),
    ('energy_reference_area_m2',101),('state','before')])
def test_district_cannot_swap_variant_role_building_or_area(field,value):
    c=request('district_heating_change');c['variant_id']='after1'
    a=indicators('before');b=indicators('after');b[field]=value
    with pytest.raises(ValueError):l.compare_district_change(c,a,b)


def test_district_source_replacement_can_preserve_exact_ideal_thermal_input():
    c=request('district_heating_change');c['variant_id']='after1'
    a=indicators('before',100,100);b=indicators('after',95,90)
    b['physical_input_sha256']=a['physical_input_sha256']
    r=l.compare_district_change(c,a,b)
    assert r['condition_satisfied']
    assert r['before']['physical_input_sha256']==r['after']['physical_input_sha256']
    assert r['before']['services_configuration_sha256']!=r['after']['services_configuration_sha256']
    b['services_configuration_sha256']=a['services_configuration_sha256']
    with pytest.raises(ValueError,match='physical/service input pairs'):
        l.compare_district_change(c,a,b)


def test_district_indicators_require_explicit_service_configuration_identity():
    c=indicators('before');c.pop('services_configuration_sha256')
    with pytest.raises(ValueError):l.EnergyIndicators.model_validate(c)


def test_binding_does_not_retarget_route_or_area():
    c=request();r=l.evaluate(c)
    assert l.bind(c,r['requirement_route'],compiled_energy_reference_area_m2=100)['assessment_binding_verified']
    assert not l.bind(c,None)['assessment_binding_verified']
    assert not l.bind(c,r['requirement_route'],compiled_energy_reference_area_m2=101)['assessment_binding_verified']
    bad=deepcopy(r['requirement_route']);bad['purpose']='new_building_from_2022'
    assert not l.bind(c,bad)['assessment_binding_verified']


def test_mutated_typed_objects_are_revalidated_without_mutating_callers():
    c=l.Request.model_validate(request());before=c.model_dump(mode='json');r=l.evaluate(c)
    assert c.model_dump(mode='json')==before
    c.energy_reference_area_m2=True
    with pytest.raises(ValueError):l.evaluate(c)


@pytest.mark.parametrize('day',['2026-11-04','2026-11-14','2026-11-19','2026-11-20','2026-11-22','2026-12-16','2026-12-31'])
def test_newly_reviewed_current_day_uses_same_legal_scope_without_future_approval(day):
    c=request();c['assessment_date']=day
    r=l.evaluate(c)
    assert r['ready_for_assessment']
    assert r['legal_version']['law_review_through']=='2026-12-31'
    assert r['legal_version']['fresh_version_check']['reviewed_on']=='2026-12-16'
    assert r['legal_version']['fresh_version_check']['current_decree_amendment']=='222/2024 Sb.'
    assert r['legal_version']['amendment_review']['identifier']=='197/2026 Sb.'
    assert not r['energy_methods_validated'] and not r['can_issue']
    c['assessment_date']='2027-01-01'
    assert any(x['code']=='legal_version_review_required' for x in l.evaluate(c)['blockers'])
