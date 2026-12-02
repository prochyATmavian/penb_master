"""Selected VZT source reading is separate from scope and method acceptance."""
import copy
import json
from pathlib import Path

import pytest

from backend import epb_building,epb_research,penb_hourly
from backend import penb_compliance as compliance,penb_standards_review as sources

ROOT=Path(__file__).resolve().parents[1]
CATALOGUE='511613'
SOURCE_SHA='838278df3f17473c5973a84e6e3d7ec2f06b1988099cfabd2305d83cb65c1ce0'


@pytest.fixture(autouse=True)
def no_annual_solver(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('VZT source metadata tests must not run annual solvers')
    for module in [epb_building,epb_research,penb_hourly]:
        monkeypatch.setattr(module,'calculate',forbidden)


def test_supplied_vzt_source_binds_actual_read_pages_to_the_authored_receipt():
    supplied=sources.user_document_observation(CATALOGUE)
    manifest=json.loads((ROOT/'artifacts/penb-en16798-5-1-2026-10-27/source-manifest.json').read_text())
    assert supplied['source_sha256']==manifest['sha256']==SOURCE_SHA
    assert supplied['pages']==manifest['pages']==68
    assert supplied['source_bytes']==manifest['bytes']==196446564
    assert supplied['direct_visual_reading'] and supplied['selected_clauses_read']
    assert not supplied['full_text_read'] and not supplied['method_implementation_verified']
    assert not supplied['protected_original_touched'] and not supplied['norm_pages_or_fulltext_retained']
    receipt_path=ROOT/supplied['source_review_artifact']
    assert receipt_path.suffix=='.json'
    assert ROOT/'artifacts/penb-en16798-5-1-2026-10-27' in receipt_path.parents
    receipt=json.loads(receipt_path.read_text())
    assert receipt['source_sha256']==SOURCE_SHA
    assert supplied['printed_pages_read']==receipt['source_pages_actually_viewed']
    assert receipt['not_a_complete_source_read'] and not receipt['source_pages_in_artifact']


def test_current_vzt_registration_does_not_claim_online_browser_access_or_full_method():
    row=next(x for x in compliance.register()['standards'] if x['catalogue_number']==CATALOGUE)
    assert row['edition']=='2020 / EN 2017'
    assert row['effective_from']=='2021-01-01' and row['catalogue_checked_on']=='2026-10-27'
    assert row['access']['full_text_locally_available']
    assert not row['access']['full_text_available_online']
    assert row['access']['sponsored_availability_for_this_edition']=='not_checked'
    assert row['review']['access']=='user_provided_photographic_pdf'
    assert row['review']['scope']=='selected_clauses'
    assert row['review']['source_sha256']==SOURCE_SHA
    assert not row['review']['complete_text_reviewed']
    assert not row['review']['implementation_validated']
    assert not row['review']['complete_czech_choices_verified']
    assert not row['full_text_reviewed'] and not row['national_choices_verified']


def test_vzt_notes_keep_component_test_boundary_reference_and_unsupported_scope_separate():
    reviewed=sources.review(CATALOGUE)
    notes=' '.join(reviewed['findings'])
    assert 'EN13141' in notes
    assert 'návrhovém stavu nebo vypnutí' in notes
    assert 'nevyvážený průtok' in notes
    assert 'namrzání' in notes and 'latentní' in notes
    assert 'Český roční referenční parametr' in notes
    assert 'nesmějí započítat dvakrát' in notes
    assert 'celý text o 68 stranách' in notes


def test_target_lookup_retains_all_other_records_and_their_existing_queue_states():
    before=dict(user=copy.deepcopy(sources.USER_PROVIDED_DOCUMENTS),
        reviews=copy.deepcopy(sources.REVIEWS),paid=copy.deepcopy(sources.PAID_DOCUMENTS),
        historical=copy.deepcopy(sources.UNAVAILABLE_FULL_TEXT),
        schedules={n:sources.review_schedule(n) for n in ['506178','516448','515061','522970']})
    returned=sources.user_document_observation(CATALOGUE)
    returned['printed_pages_read'].clear()
    returned_review=sources.review(CATALOGUE)
    returned_review['findings'].clear()
    compliance.register()
    assert before['user']==sources.USER_PROVIDED_DOCUMENTS
    assert before['reviews']==sources.REVIEWS
    assert before['paid']==sources.PAID_DOCUMENTS
    assert before['historical']==sources.UNAVAILABLE_FULL_TEXT
    assert before['schedules']=={n:sources.review_schedule(n) for n in before['schedules']}


def test_selected_vzt_source_cannot_unlock_global_normative_release():
    payload=compliance.register()
    assert sources.review_schedule(CATALOGUE)['status']=='selected_user_source_review'
    assert not sources.review_schedule(CATALOGUE)['method_approval']
    assert not payload['complete_standards_register']
    assert not payload['complete_czech_penb']
    assert not payload['can_generate_unsigned_penb'] and not payload['can_issue']
    assert payload['standards_access_review']['full_standard_implementations_verified']==0
