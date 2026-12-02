"""Access evidence must never silently become normative release approval."""
import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend import epb_building,epb_research,penb_hourly
from backend import penb_compliance, penb_standards_review as review, store
from penb_examples import candidate
from backend.penb_assessment_calc import verification_gaps
from backend.models import demo_document


@pytest.fixture(autouse=True)
def metadata_never_runs_annual_solver(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('Standards metadata review must not run annual solvers')
    for module in [epb_building,epb_research,penb_hourly]:
        monkeypatch.setattr(module,'calculate',forbidden)


def test_delivery_without_clause_reading_does_not_forge_a_selected_review(monkeypatch):
    # Delivery changes an access observation only. A separate reviewed source
    # receipt is required before this edition gains a selected-clause review.
    records=copy.deepcopy(review.USER_PROVIDED_DOCUMENTS)
    records['515061']=dict(observed_on='2026-10-27',source_supplied=True,
        selected_clauses_read=False,full_text_read=False,source_sha256='a'*64,
        method_implementation_verified=False)
    monkeypatch.setattr(review,'USER_PROVIDED_DOCUMENTS',records)
    row=penb_compliance._standard('test-only delivered source','2022','515061','2022-07-01','metadata isolation')
    assert row['access']['full_text_locally_available']
    assert not row['access']['full_text_available_online']
    assert row['review'] is None and not row['full_text_reviewed']
    observations=review.summary()
    assert '515061' not in {r['catalogue_number'] for r in observations['unavailable_full_text']}
    remaining=next(r for r in observations['unread_full_text_methods'] if r['catalogue_number']=='515061')
    assert remaining['review_status']=='source_supplied_selected_read_active'
    assert not remaining.get('selected_clauses_read',False)
    assert not row['review_schedule']['method_approval']
    assert not observations['complete_applicable_set_verified']


def test_authenticated_access_and_selected_reading_do_not_unlock_issuance(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.DATA.mkdir();store.init()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.get('/api/penb/compliance')
    assert response.status_code==200
    data=response.json()
    access_review=data['standards_access_review']
    assert access_review['browser_editions_opened']==access_review['basic_editions_opened']==11
    assert access_review['basic_editions_readable']==len(review.REVIEWS)
    assert access_review['selected_clause_reviews']==sum(r['scope']=='selected_clauses' for r in review.REVIEWS.values())
    assert access_review['user_photographic_editions_selected_read']>=5
    assert access_review['current_browser_source_reviews']==9
    assert access_review['historical_browser_and_photographic_overlap']==2
    assert access_review['user_photographic_corrections_read']==sum(
        bool(r.get('is_corrigendum') and r.get('full_text_read'))
        for r in review.USER_PROVIDED_DOCUMENTS.values())
    assert not data['complete_czech_penb'] and not data['can_generate_unsigned_penb'] and not data['can_issue']
    assert not data['complete_standards_register']
    for standard in data['standards']:
        # Access evidence covers only editions actually opened; unavailable
        # distribution/climate titles must not inherit another title's access.
        paid=standard['access']['paid_document_observation']
        user_source=standard['access']['user_provided_document_observation']
        selected=standard['review']
        assert standard['access']['full_text_available_online']==bool((selected and selected['full_text_available_online']) or (paid and paid['full_text_delivery_confirmed']))
        assert standard['access']['full_text_locally_available']==bool((paid and paid['licensed_local_pdf_present']) or
            (user_source and user_source['source_supplied'] and user_source.get('complete_document_supplied',True)))
        assert not standard['full_text_reviewed'] and not standard['national_choices_verified']
        if standard['review'] is not None:assert not standard['review']['implementation_validated']
    missing={s['catalogue_number'] for s in data['standards'] if not s['access']['full_text_available_online']}
    # EN16798-5-1 is also selected for mechanical-ventilation systems; adding
    # it to the method register must not inherit another standard's access.
    assert missing=={'505871','515061','511613','72542','506178','508725','508211',
        '505870','72612','507306','504684','503688','514567','505310'}
    ventilation=next(s for s in data['standards'] if s['catalogue_number']=='511613')
    assert ventilation['review']['scope']=='selected_clauses'
    assert ventilation['review']['access']=='user_provided_photographic_pdf'
    assert not ventilation['full_text_reviewed'] and not ventilation['national_choices_verified']
    assert next(s for s in data['standards'] if s['catalogue_number']=='508210')['review']['scope']=='selected_clauses'
    assert next(s for s in data['standards'] if s['catalogue_number']=='508211')['review']['scope']=='selected_clauses'
    assert next(s for s in data['standards'] if s['catalogue_number']=='509871')['review']['scope']=='selected_clauses'
    assert next(s for s in data['standards'] if s['catalogue_number']=='510854')['review']['scope']=='selected_clauses'
    assert 'NP5' in str(next(s for s in data['standards'] if s['catalogue_number']=='510854')['review']['locators'])
    assert review.review('unknown') is None
    data['standards'][0]['review']['locators'].clear()
    assert penb_compliance.register()['standards'][0]['review']['locators']


def test_paid_pdf_delivery_is_not_reading_method_approval_or_an_automatic_release():
    data=penb_compliance.register()
    ground_transfer=next(s for s in data['standards'] if s['catalogue_number']=='507363')
    paid=ground_transfer['access']['paid_document_observation']
    assert paid['full_text_delivery_confirmed'] and paid['licensed_local_pdf_present']
    assert paid['reader_fileopen_setup_verified'] and paid['protected_document_opened_in_reader']
    assert paid['native_properties_page_count']==32 and paid['accessibility_copy_allowed']
    assert not paid['ordinary_copy_and_print_allowed'] and not paid['automation_content_readable']
    assert not paid['local_visible_content_confirmation_pending']
    assert paid['reader_readability_verified'] and not paid['full_text_read']
    assert 'User confirmed' in paid['reader_readability_confirmation']
    assert not paid['selected_clauses_read'] and not paid['method_implementation_verified']
    photo_review=ground_transfer['review']
    assert photo_review['scope']=='selected_clauses'
    assert photo_review['access']=='user_provided_photographic_pdf'
    assert photo_review['direct_visual_reading'] and not photo_review['complete_text_reviewed']
    assert not photo_review['full_text_available_online'] and not photo_review['implementation_validated']
    assert ground_transfer['access']['sponsored_availability_for_this_edition']=='not_checked'
    assert photo_review['source_sha256']=='942d141c6dbb91e869295ae3e3f86f3847673fa48892e2aaefa3c7d651dd4e7f'
    assert not ground_transfer['full_text_reviewed'] and not ground_transfer['national_choices_verified']
    assert not data['complete_czech_penb'] and not data['can_issue']
    observations=data['standards_access_review']
    assert '507363' not in {r['catalogue_number'] for r in observations['unavailable_full_text']}
    assert '507363' in {r['catalogue_number'] for r in observations['unread_full_text_methods']}
    remaining=next(r for r in observations['unread_full_text_methods'] if r['catalogue_number']=='507363')
    assert remaining['selected_clauses_read'] and not remaining['full_text_read']
    assert remaining['review_status']=='selected_clauses_read_remaining_scope_active'
    storage=observations['paid_read_only_access']['current_storage_edition']
    assert storage['catalogue_number']=='522970' and storage['international_core']=='EN 15316-5:2025'
    assert storage['superseded_edition_withdrawn_on']=='2026-04-01'
    assert not storage['full_text_read'] and not storage['implementation_verified']
    paid['full_text_read']=True
    assert not review.paid_document_observation('507363')['full_text_read']


def test_current_Uem_standard_is_primary_without_online_or_annual_method_claim():
    data=penb_compliance.register()
    row=next(s for s in data['standards'] if s['catalogue_number']=='72542')
    assert row['code']=='ČSN 73 0540-4' and row['edition']=='2005'
    assert row['effective_from']=='2005-07-01' and row['catalogue_checked_on']=='2026-10-26'
    assert row['catalogue_status']=='no_withdrawal_listed' and 'Uem' in row['purpose']
    assert not row['access']['full_text_available_online']
    assert row['access']['sponsored_availability_for_this_edition']=='not_checked'
    assert row['access']['full_text_locally_available']
    supplied=row['access']['user_provided_document_observation']
    assert supplied['pages']==60
    assert supplied['source_sha256']=='acfb053f38759434bdc059da50516dcd946c2730be21b609f69e2549730c6fcd'
    assert not supplied['full_text_read'] and not supplied['norm_pages_or_fulltext_retained']
    assert supplied['selected_clauses_read'] and supplied['direct_visual_reading']
    assert row['review']['scope']=='selected_clauses'
    assert row['review']['access']=='user_provided_photographic_pdf'
    assert 'H.1.1' in str(row['review']['locators']) and 'B.5.1' in str(row['review']['locators'])
    assert not row['review']['implementation_validated'] and not row['review']['complete_text_reviewed']
    assert not row['full_text_reviewed'] and not row['national_choices_verified']
    assert not data['validation_policy']['historical_drafts_counted']


def test_only_portal_submission_is_deferred_and_active_review_cannot_approve_a_method():
    data=penb_compliance.register()
    for number in ['515061']:
        planned=data['standards_access_review']['review_schedule'][number]
        assert planned['status']=='active_method_review_required'
        assert not planned['development_blocking'] and not planned['method_approval']
        assert planned['existing_component_acceptance_unchanged']
    storage=data['standards_access_review']['review_schedule']['522970']
    assert storage['status']=='selected_user_source_review' and not storage['method_approval']
    supplied=data['standards_access_review']['review_schedule']['511613']
    assert supplied['status']=='selected_user_source_review' and not supplied['method_approval']
    cooperation=next(r for r in data['completion_cooperation'] if r['id']=='missing_method_access')
    assert cooperation['status']=='active_method_review_required'
    assert not cooperation['development_blocking'] and not cooperation['method_approval']
    assert [r['id'] for r in data['completion_cooperation'] if r.get('status')=='TODO_deferred_by_user']==['enex_submission']
    assert not data['complete_czech_penb'] and not data['can_issue']


def test_supplied_distribution_source_is_a_real_selected_review_not_a_browser_or_method_approval():
    data=penb_compliance.register()
    standard=next(s for s in data['standards'] if s['catalogue_number']=='505871')
    source=standard['access']['user_provided_document_observation']
    observed=standard['review']
    assert standard['catalogue_checked_on']=='2026-10-27'
    assert source['source_sha256']=='1088c2ae9ec7d8fa1ee04d77703d35ae111b1d9fd37000896034aceab440eb4d'
    assert source['source_bytes']==102423093 and source['pages']==36
    assert source['direct_visual_reading'] and source['selected_clauses_read']
    assert source['printed_pages_read']==[16,17,18,19,20,21]
    assert not source['full_text_read'] and not source['method_implementation_verified']
    assert standard['access']['full_text_locally_available']
    assert not standard['access']['full_text_available_online']
    assert standard['access']['sponsored_availability_for_this_edition']=='not_checked'
    assert observed['access']=='user_provided_photographic_pdf' and observed['scope']=='selected_clauses'
    assert observed['source_sha256']==source['source_sha256']
    assert not observed['implementation_validated'] and not observed['complete_czech_choices_verified']
    assert not observed['complete_text_reviewed'] and not observed['full_text_retained']
    assert standard['review_schedule']['status']=='selected_user_source_review'
    assert not standard['review_schedule']['method_approval']
    # The new read claim binds to an already authored, actual visual review.
    proof=json.loads((Path(__file__).resolve().parents[1]/source['source_review_artifact']).read_text())
    assert proof['source']['sha256']==source['source_sha256']
    assert proof['source']['catalog_id']=='505871' and proof['source']['pdf_pages']==source['pages']
    assert proof['selected_pages_actually_viewed']==source['printed_pages_read']
    assert not proof['full_standard_read_claimed'] and not proof['licensed_content_redistributed']
    # Historical sponsored-access evidence is preserved as history, while
    # current remaining work no longer falsely says this source is unavailable.
    access=data['standards_access_review']
    assert '505871' not in {r['catalogue_number'] for r in access['unavailable_full_text']}
    historical=next(r for r in access['historical_sponsored_full_text_gaps'] if r['catalogue_number']=='505871')
    assert historical['observed_on']=='2026-10-19' and not historical['full_text_read']
    assert 'sponzorovaném seznamu' in historical['reason']
    remaining=next(r for r in access['unread_full_text_methods'] if r['catalogue_number']=='505871')
    assert remaining['review_status']=='selected_clauses_read_remaining_scope_active'
    assert remaining['selected_clauses_read'] and not remaining['full_text_read']
    assert remaining['source_sha256']==source['source_sha256']
    assert not remaining['method_approval'] and not data['can_issue']
    source['printed_pages_read'].clear()
    observed['findings'].clear()
    assert review.user_document_observation('505871')['printed_pages_read']


def test_selected_ground_photographs_are_not_disclosed_as_a_complete_standard():
    data=penb_compliance.register()
    row=next(s for s in data['standards'] if s['catalogue_number']=='508211')
    source=row['access']['user_provided_document_observation']
    assert source['pages']==14 and source['photographic_excerpt']
    assert source['printed_pages_read']==[23,24,25,26,33,34,35,36,42,45,46,47,48,49]
    assert source['source_supplied'] and not source['complete_document_supplied']
    assert row['access']['selected_user_source_locally_available']
    assert not row['access']['full_text_locally_available']
    assert not row['access']['full_text_available_online']
    assert row['review']['source_sha256']==source['source_sha256']
    assert not source['full_text_read'] and not source['method_implementation_verified']
    assert not row['full_text_reviewed'] and not row['national_choices_verified']
    assert not data['can_issue']
    assert review.review('505871')['findings']


def test_photographic_review_is_copy_safe_and_does_not_rewrite_Reader_history():
    original=review.user_document_observation('507363')
    assert original['direct_visual_reading'] and original['selected_clauses_read']
    assert original['printed_pages_read']==[13,14,15,16,17,19,20,21,22]
    assert not original['protected_original_touched'] and not original['method_implementation_verified']
    original['printed_pages_read'].clear()
    original['full_text_read']=True
    assert review.user_document_observation('507363')['printed_pages_read']
    assert not review.user_document_observation('507363')['full_text_read']
    assert not review.paid_document_observation('507363')['selected_clauses_read']
    assert not review.paid_document_observation('507363')['automation_content_readable']


def test_current_gaps_explain_method_instead_of_missing_access():
    cfg=candidate(demo_document('standards-review'))
    gaps={r['id']:r['reason'] for r in verification_gaps(cfg,{'solar':{'verification_gap':'Neověřeno, protože jde o pracovní solární převod.'}})}
    assert 'nemáme jejich plná' not in gaps['norms']
    assert 'čtecí přístup' in gaps['norms'] and 'národních voleb' in gaps['norms']
    assert 'přílohy D' in gaps['thermal'] and 'promíchávání' in gaps['thermal']
    assert 'nevytápěnou půdou' in gaps['reference_u']
    assert '2025' in cfg.reference_values_basis
    assert 'nejsou ověřenou tabulkou' not in cfg.reference_values_basis
