"""Independent disclosure/access regressions; no annual or protected-PDF reads."""
import copy
import gzip
import hashlib
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from backend import epb_building,epb_research,penb_hourly
from backend import penb_assessment_pdf as pdf,penb_compliance as compliance
from backend import penb_standards_review as sources,penb_ground_acceptance as ground

ROOT=Path(__file__).resolve().parents[1]
FULL=ROOT/'artifacts/penb-ground-final-2026-10-26/full004'


@pytest.fixture(autouse=True)
def no_annual(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Disclosure/access review must not run annuals')
    for module in [epb_building,epb_research,penb_hourly]:monkeypatch.setattr(module,'calculate',forbidden)


@pytest.fixture(scope='module')
def saved_result():
    return json.loads((FULL/'result.json').read_text())


def read_pdf(path):
    return ' '.join(' '.join(page.extract_text() or '' for page in PdfReader(path).pages).split())


def test_paid_delivery_neither_reads_nor_accepts_the_transfer_method():
    data=compliance.register()
    row=next(s for s in data['standards'] if s['catalogue_number']=='507363')
    paid=row['access']['paid_document_observation']
    assert row['access']['full_text_available_online'] and row['access']['full_text_locally_available']
    assert paid['full_text_delivery_confirmed'] and paid['licensed_local_pdf_present']
    assert paid['reader_readability_verified']  # User confirmed local visible content, not a clause review.
    assert not paid['automation_content_readable'] and not paid['selected_clauses_read'] and not paid['full_text_read']
    assert not paid['method_implementation_verified']
    assert row['review']['access']=='user_provided_photographic_pdf'
    assert row['review']['scope']=='selected_clauses' and not row['review']['complete_text_reviewed']
    assert not row['review']['implementation_validated']
    assert not row['national_choices_verified'] and not row['full_text_reviewed']
    assert not data['complete_czech_penb'] and not data['can_issue']
    assert data['standards_access_review']['full_standard_implementations_verified']==0


def test_even_a_paid_metadata_read_flag_is_not_a_method_approval_switch(monkeypatch):
    # Trusted source metadata can gain a read observation in a later revision;
    # the compliance constructor must still not equate it to implementation.
    records=copy.deepcopy(sources.PAID_DOCUMENTS)
    records['507363'].update(reader_readability_verified=True,full_text_read=True,selected_clauses_read=True)
    monkeypatch.setattr(sources,'PAID_DOCUMENTS',records)
    row=compliance._standard('hypothetical paid-source readback','2019','507363','2019-07-01','test-only constructor')
    assert row['access']['paid_document_observation']['full_text_read']
    assert not row['full_text_reviewed'] and not row['national_choices_verified']
    assert row['review']['access']=='user_provided_photographic_pdf'
    assert not row['review']['implementation_validated'] and not row['review']['complete_czech_choices_verified']
    assert not sources.summary()['complete_applicable_set_verified']


def test_new_selected_ground_reading_does_not_claim_literal_F2_or_override_hourly_operands():
    # This is an authored review of selected photographs, independent from
    # FileOpen delivery and the separately reviewed ground implementation.
    row=sources.review('507363')
    notes=' '.join(row['findings'])
    assert row['source_sha256']=='942d141c6dbb91e869295ae3e3f86f3847673fa48892e2aaefa3c7d651dd4e7f'
    assert row['direct_visual_reading'] and not row['full_text_retained']
    assert 'měsíční redukce' in notes and 'není náhradou hodinového R/C rozhraní' in notes
    assert 'neprokazují nové jednoznačné rozdělení celého suterénu' in notes
    assert 'standardizovanou charakterizaci' in notes and '2W/(mK)' in notes
    assert 'nesmí automaticky zaměnit za skutečný hodinový roční model' in notes
    assert not row['implementation_validated'] and not row['complete_czech_choices_verified']


def test_current_storage_metadata_does_not_validate_declared_loss_or_entire_new_standard():
    row=sources.summary()['paid_read_only_access']['current_storage_edition']
    assert row['catalogue_number']=='522970'
    assert not row['full_text_read'] and not row['implementation_verified']
    assert row['review_status']=='selected_MethodB_supplied_source_read' and not row['development_blocking']
    assert row['existing_declared_storage_loss_input_is_not_a_claim_of_full_EN15316_5_implementation']
    row['implementation_verified']=True
    assert not sources.summary()['paid_read_only_access']['current_storage_edition']['implementation_verified']


def test_selected_distribution_source_discloses_ambiguities_without_approving_all_systems():
    reviewed=sources.review('505871');notes=' '.join(reviewed['findings'])
    assert reviewed['access']=='user_provided_photographic_pdf'
    assert reviewed['direct_visual_reading'] and reviewed['scope']=='selected_clauses'
    assert '1W<Phyd<2500W' in notes and 'obě mezní hodnoty jsou vyloučené' in notes
    assert '§7' in notes and 'středního částečného zatížení' in notes
    assert 'rovnice34' in notes and 'nevyřešenou nejasnost' in notes
    assert 'pouze doložený subset str.16–21' in notes
    assert not reviewed['implementation_validated'] and not reviewed['complete_text_reviewed']
    data=compliance.register()
    assert not data['complete_czech_penb'] and not data['can_generate_unsigned_penb'] and not data['can_issue']
    assert data['standards_access_review']['full_standard_implementations_verified']==0


def test_pdf_exposes_alternative_A10_NO_and_avoids_literal_whole_F2_claim(tmp_path,saved_result):
    # Rendering this preserved result tests the current display function only;
    # it is not a fresh source/worker/replay acceptance of the new release.
    result=copy.deepcopy(saved_result);before=copy.deepcopy(result)
    path=tmp_path/'disclosure-only.pdf';pdf.create(path,result);text=read_pdf(path)
    assert 'podle A.10 není zvoleno (NE)' in text
    assert 'popsaná modelová alternativa, nikoli doslovné rozdělení společného vztahu F.2' in text
    assert 'Virtuální teploty se počítají znovu i pro každou referenční budovu' in text
    assert 'K / Energetický specialista' in text
    assert result==before  # A renderer cannot promote source/method readiness.
    assert all(v=='' for v in result['signature_block'].values()) and result['can_issue'] is False


def test_unselected_legacy_ground_pdf_does_not_receive_the_alternative_disclosure(tmp_path,saved_result):
    result=copy.deepcopy(saved_result)
    result['configuration']['ground_hourly_interfaces']={}
    result['case_readiness']['can_generate_complete_unsigned_penb']=False
    path=tmp_path/'legacy-unaccepted.pdf';pdf.create(path,result);text=read_pdf(path)
    assert 'podle A.10 není zvoleno (NE)' not in text
    assert 'tato původní metodická vazba není přijatá' in text


def test_detailed_solar_pdf_discloses_selected_method_without_accepting_it(tmp_path,saved_result):
    result=copy.deepcopy(saved_result)
    result['configuration']['solar_evidence']={'method':'iso52016_detailed'}
    result.setdefault('verification_scope',{})['solar_acceptance']={
        'status':'method_evidence_missing','scope':'C.5(b)','reasons':[]}
    path=tmp_path/'detailed-solar-disclosure.pdf'
    pdf.create(path,result)
    rendered=read_pdf(path)
    assert 'Zadání používá podrobné geometrické stínění C.5(b).' in rendered
    assert 'Zvolen je výslovný koeficient doslovného portu rovnice 69' not in rendered
    assert 'Neuzavřená solární větev: C.5(b).' in rendered


def test_new_core_pin_matches_independent_receipt_and_unknown_hash_fails_closed(monkeypatch):
    source=ROOT/'backend/penb_ground_hourly.py'
    receipt=json.loads((ROOT/'artifacts/penb-ground-normative-closure-2026-10-26/acceptance/explicit-alternative001/acceptance-receipt.json').read_text())
    reviewed=receipt['disclosure_only_numerical_source_comparison']['new_source']['sha256']
    assert reviewed==hashlib.sha256(source.read_bytes()).hexdigest()==ground.REVIEWED_CORE_SHA256['penb_ground_hourly.py']
    raw=next((FULL/'data/penb-assessments').glob('*/*/actual-physical-input.json.gz'))
    case=epb_building.Building.model_validate_json(gzip.decompress(raw.read_bytes()))
    positive=ground.case_observation(case)
    assert positive['status']=='verified_component_for_declared_scope'
    assert not positive['mandatory_czech_default_claimed'] and not positive['full_universal_ground_coverage']
    wrong=dict(ground.REVIEWED_CORE_SHA256);wrong['penb_ground_hourly.py']='0'*64
    monkeypatch.setattr(ground,'REVIEWED_CORE_SHA256',wrong)
    negative=ground.case_observation(case)
    assert negative['status']=='method_evidence_missing'
    assert 'independently_reviewed_ground_core_changed' in negative['reasons']
