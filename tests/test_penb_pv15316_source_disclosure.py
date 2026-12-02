"""Photographed PV clauses do not approve storage, exports or the whole PENB."""
import copy
import json
from pathlib import Path

import pytest

from backend import epb_building,epb_research,penb_hourly
from backend import penb_compliance as compliance,penb_standards_review as sources

ROOT=Path(__file__).resolve().parents[1]
CATALOGUE='508725'
SHA='a09ee3ea954fbb99c0cf8c73b6df1a0674d3cd1679b9e072718116a31d653f84'


@pytest.fixture(autouse=True)
def metadata_does_not_start_a_thermal_solver(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('PV source metadata must not run a thermal simulation')
    for module in [epb_building,epb_research,penb_hourly]:
        monkeypatch.setattr(module,'calculate',forbidden)


def test_current_czech_translation_is_registered_once_with_actual_supplied_source():
    rows=[s for s in compliance.register()['standards'] if s['catalogue_number']==CATALOGUE]
    assert len(rows)==1
    row=rows[0]
    assert row['code']=='ČSN EN 15316-4-3'
    assert row['edition']=='2019 / EN 2017'
    assert row['effective_from']=='2019-12-01'
    assert row['catalogue_checked_on']=='2026-10-27'
    assert row['catalogue_status']=='no_withdrawal_listed'
    source=row['access']['user_provided_document_observation']
    assert source['source_sha256']==SHA
    assert source['source_bytes']==334072965 and source['pages']==91
    assert source['source_supplied'] and source['direct_visual_reading']
    assert source['selected_clauses_read'] and not source['full_text_read']
    assert row['access']['full_text_locally_available']
    assert not row['access']['full_text_available_online']
    assert row['access']['sponsored_availability_for_this_edition']=='not_checked'
    assert not source['method_implementation_verified']
    assert not source['protected_original_touched'] and not source['norm_pages_or_fulltext_retained']


def test_selected_photo_reading_keeps_scope_and_legal_choices_separate():
    row=sources.review(CATALOGUE)
    assert row['access']=='user_provided_photographic_pdf'
    assert row['scope']=='selected_clauses' and row['direct_visual_reading']
    assert row['source_sha256']==SHA
    assert not row['full_text_available_online'] and not row['full_text_retained']
    assert not row['complete_text_reviewed'] and not row['implementation_validated']
    assert not row['complete_czech_choices_verified']
    notes=' '.join(row['findings'])
    assert 'elektrickou akumulaci' in notes and 'fotovoltaicko-tepelné systémy' in notes
    assert 'českého zápočtu primární energie' in notes
    assert 'kWh/m²' in notes and 'W/m²' in notes
    assert 'solárních tepelných soustav' in notes
    assert 'nesmějí bez výslovné metody automaticky započítat dvakrát' in notes
    assert '§7.2/8.2' in notes


def test_source_queue_cannot_unlock_issuance_or_global_method_acceptance():
    data=compliance.register()
    queue=sources.review_schedule(CATALOGUE)
    assert queue['status']=='selected_user_source_review'
    assert not queue['method_approval'] and not queue['development_blocking']
    assert not data['complete_standards_register']
    assert not data['complete_czech_penb'] and not data['can_generate_unsigned_penb']
    assert not data['can_issue']
    assert data['standards_access_review']['full_standard_implementations_verified']==0
    assert not data['standards_access_review']['complete_applicable_set_verified']
    system=next(g for g in data['release_gates'] if g['id']=='systems')
    assert system['status']=='partial'


def test_calls_return_copies_and_do_not_modify_previously_supplied_or_pending_sources():
    before=dict(user=copy.deepcopy(sources.USER_PROVIDED_DOCUMENTS),
        reviews=copy.deepcopy(sources.REVIEWS),paid=copy.deepcopy(sources.PAID_DOCUMENTS),
        historical=copy.deepcopy(sources.UNAVAILABLE_FULL_TEXT))
    returned=sources.user_document_observation(CATALOGUE)
    returned['printed_pages_read'].clear()
    returned=sources.review(CATALOGUE)
    returned['findings'].clear()
    compliance.register();sources.summary()
    assert before['user']==sources.USER_PROVIDED_DOCUMENTS
    assert before['reviews']==sources.REVIEWS
    assert before['paid']==sources.PAID_DOCUMENTS
    assert before['historical']==sources.UNAVAILABLE_FULL_TEXT
    for number in ['506178','516448','511613','505871','507363','72542']:
        assert sources.user_document_observation(number)==before['user'][number]


def test_catalogue_receipt_confirms_translation_not_an_obsolete_edition():
    path=ROOT/'artifacts/penb-pv15316-2026-10-27/scope001/catalogue-review.json'
    receipt=json.loads(path.read_text())
    assert receipt['catalogue_number']==CATALOGUE
    assert receipt['international_core']=='EN 15316-4-3:2017'
    assert receipt['adoption']=='translation'
    assert receipt['supersedes_catalogue_number']=='503073'
    assert not receipt['withdrawal_listed'] and not receipt['replacement_listed']
    assert receipt['source_read_is_not_method_acceptance'] and not receipt['can_issue']


def test_selected_page_registry_records_the_unusual_original_order_without_copying_pages():
    source=sources.user_document_observation(CATALOGUE)
    assert 'PDF1=printed61' in source['page_mapping']
    assert 'duplicate back cover' in source['page_mapping']
    assert {2,13,38,39,40,41,42,43,44,45,46}.issubset(source['printed_pages_read'])
    assert source['source_review_artifact']=='artifacts/penb-pv15316-2026-10-27/source001/source-review.json'
    assert not source['norm_pages_or_fulltext_retained']


def test_claimed_reading_binds_to_the_actual_independent_source_receipt():
    source=sources.user_document_observation(CATALOGUE)
    receipt=json.loads((ROOT/source['source_review_artifact']).read_text())
    assert receipt['source']['sha256']==source['source_sha256']==SHA
    assert receipt['source']['size_bytes']==source['source_bytes']==334072965
    assert receipt['source']['pdf_pages']==source['pages']==91
    assert receipt['selected_printed_pages']==source['printed_pages_read']
    assert receipt['page_mapping']['specific_visual_checks']['31']==62
    assert receipt['page_mapping']['specific_visual_checks']['32']==60
    assert receipt['normative_priority']['annex_C_status']=='informative'
    assert receipt['normative_priority']['annex_D_status']=='normative'
    assert not receipt['normative_priority']['czech_climate_from_C1_C2_verified']
    assert not receipt['full_text_read'] and not receipt['whole_standard_verified']
    assert not receipt['whole_penb_verified'] and not receipt['can_issue']
    assert not receipt['source']['source_images_redistributed']
    notes=' '.join(sources.review(CATALOGUE)['findings'])
    assert 'francouzských klimatických zón' in notes

