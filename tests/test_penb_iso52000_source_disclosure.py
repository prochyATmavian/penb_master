"""Supplied source reading must remain separate from calculation acceptance."""
import copy
import json
from pathlib import Path

import pytest

from backend import epb_building,epb_research,penb_hourly
from backend import penb_compliance as compliance,penb_standards_review as review

BASE_SHA='6728771b1c1debdd781ab1f9283f3a2e50a6114db68b394de154d1acd31d9f2e'
CORR_SHA='4850f58e149f944119b6670da30e6ebb5bfe27436502ee241b6c5940cad6d90c'


@pytest.fixture(autouse=True)
def no_annual_solver_for_source_metadata(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('Source disclosure never runs a thermal solver')
    for module in [epb_building,epb_research,penb_hourly]:monkeypatch.setattr(module,'calculate',forbidden)


def test_existing_base_edition_is_promoted_to_selected_reading_without_an_extra_edition(monkeypatch):
    data=review.summary()
    # Other agents may legitimately add other standards. Test this edition's
    # transition, not a historical global count from before their additions.
    assert data['basic_editions_readable']==len(review.REVIEWS)
    assert data['selected_clause_reviews']==sum(r['scope']=='selected_clauses' for r in review.REVIEWS.values())
    assert data['browser_editions_opened']==data['basic_editions_opened']
    assert data['user_photographic_editions_selected_read']==sum(r.get('access')=='user_provided_photographic_pdf' for r in review.REVIEWS.values())
    assert data['historical_browser_and_photographic_overlap']>=1
    assert data['user_photographic_corrections_read']>=1
    assert '516448' not in review.REVIEWS
    assert not data['complete_applicable_set_verified']
    assert data['full_standard_implementations_verified']==0
    previous=copy.deepcopy(review.REVIEWS)
    previous['506178']['scope']='availability_only'
    monkeypatch.setattr(review,'REVIEWS',previous)
    before=review.summary()
    assert before['basic_editions_readable']==data['basic_editions_readable']
    assert before['selected_clause_reviews']+1==data['selected_clause_reviews']


def test_mixed_page_order_and_selected_source_are_not_whole_text_or_online_access():
    source=review.user_document_observation('506178');observed=review.review('506178')
    assert source['source_supplied'] and source['source_sha256']==BASE_SHA
    assert source['source_bytes']==547131872 and source['pages']==140
    assert source['page_order']=='PDF1=printed1; PDFn>=2 has printed_page=142-n'
    assert {4,51,52}.issubset(source['printed_pages_read'])
    assert source['direct_visual_reading'] and source['selected_clauses_read']
    assert not source['full_text_read'] and not source['method_implementation_verified']
    assert observed['access']=='user_provided_photographic_pdf'
    assert observed['scope']=='selected_clauses' and observed['source_sha256']==BASE_SHA
    assert observed['historical_browser_opened']
    assert observed['previous_browser_observation']['scope']=='availability_only'
    assert observed['previous_browser_observation']['locators']==['titulní strana']
    assert not observed['full_text_available_online']
    assert not observed['complete_text_reviewed'] and not observed['complete_czech_choices_verified']
    assert not observed['implementation_validated'] and not observed['full_text_retained']


def test_whole_two_page_corrigendum_is_separate_from_base_and_equations():
    correction=review.user_document_observation('516448')
    assert correction['is_corrigendum'] and correction['base_catalogue_number']=='506178'
    assert correction['source_sha256']==CORR_SHA and correction['source_bytes']==4447955
    assert correction['pages']==2 and correction['page_order']=='PDF1=printed2; PDF2=printed1'
    assert correction['printed_pages_read']==[1,2] and correction['full_text_read']
    assert correction['changed_terminology_clauses']==['3.2.6','3.2.7','3.3.13','3.4.4','3.6.10']
    assert not correction['changes_equations'] and not correction['method_implementation_verified']
    assert not correction['norm_pages_or_fulltext_retained'] and not correction['protected_original_touched']


def test_source_receipt_binds_actual_supplied_photos_without_a_method_approval():
    source=review.user_document_observation('506178')
    path=Path(__file__).resolve().parents[1]/source['source_review_artifact']
    proof=json.loads(path.read_text())
    assert proof['source']['sha256']==BASE_SHA and proof['source']['pages']==140
    assert proof['corrigendum']['sha256']==CORR_SHA and proof['corrigendum']['pages']==2
    assert proof['base_printed_pages_directly_viewed']==[4,51,52]
    assert not proof['base_full_text_read'] and proof['corrigendum_complete_text_read']
    assert not proof['corrigendum_equations_changed'] and not proof['implementation_validated']
    assert not proof['norm_pages_or_fulltext_retained'] and not proof['can_issue']


def test_compliance_preserves_correction_and_source_versus_implementation_boundary():
    data=compliance.register();row=next(s for s in data['standards'] if s['catalogue_number']=='506178')
    assert len([s for s in data['standards'] if s['catalogue_number']=='506178'])==1
    assert all(s['catalogue_number']!='516448' for s in data['standards'])
    assert row['effective_from']=='2018-12-01' and row['catalogue_checked_on']=='2026-10-27'
    assert row['access']['full_text_locally_available']
    assert not row['access']['full_text_available_online']
    assert row['access']['sponsored_availability_for_this_edition']=='not_checked'
    correction=next(c for c in row['corrections'] if c['catalogue_number']=='516448')
    assert correction['full_corrigendum_read'] and not correction['changes_equations']
    assert correction['supplied_source_observation']['source_sha256']==CORR_SHA
    assert not row['national_choices_verified'] and not row['full_text_reviewed']
    assert not row['review_schedule']['method_approval']
    assert not data['complete_czech_penb'] and not data['can_generate_unsigned_penb'] and not data['can_issue']


def test_new_sources_are_copy_safe_and_other_pending_standards_do_not_gain_approval():
    original=copy.deepcopy(review.user_document_observation('506178'))
    observed=review.user_document_observation('506178');observed['printed_pages_read'].clear()
    assert review.user_document_observation('506178')==original
    correction=review.user_document_observation('516448');correction['full_text_read']=False
    assert review.user_document_observation('516448')['full_text_read']
    for number in ['515061','511613','522970']:
        expected='selected_user_source_review' if number in review.USER_PROVIDED_DOCUMENTS else 'active_method_review_required'
        assert review.review_schedule(number)['status']==expected
        assert not review.review_schedule(number)['method_approval']
