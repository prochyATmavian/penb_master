"""New primary receipts must preserve old evidence and never issue a PENB."""
import hashlib
import json
from pathlib import Path

from backend import penb_standards_review as core


ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-four-new-standards-2026-10-28'


def test_all_preexisting_records_preserved_without_refreshing_a_gate():
    previous=json.loads((OUT/'registry-existing-records001.json').read_text())
    for key,value in previous['user'].items():assert core.USER_PROVIDED_DOCUMENTS[key]==value
    for key,value in previous['reviews'].items():assert core.REVIEWS[key]==value


def test_five_supplied_sources_bind_actual_source_receipts_and_no_method_approval():
    intake=json.loads((OUT/'received-files002.json').read_text())
    serialized=json.dumps(intake,ensure_ascii=False)
    for number in ['514042','515325','505872','505873','506228']:
        row=core.user_document_observation(number)
        assert row['source_sha256'] in serialized
        assert row['source_supplied'] and row['selected_clauses_read'] and row['direct_visual_reading']
        assert not row['method_implementation_verified'] and not row['protected_original_touched']
        assert not row['norm_pages_or_fulltext_retained']
        assert (ROOT/row['source_review_artifact']).is_file()
        schedule=core.review_schedule(number)
        assert schedule['status']=='selected_user_source_review'
        assert not schedule['method_approval']


def test_missing_and_damaged_pages_are_not_silently_marked_read():
    for number in ['514042','505872','505873']:
        row=core.user_document_observation(number)
        assert not row['full_text_read']
        unavailable=set(row.get('missing_printed_pages',[]))|set(row.get('damaged_printed_pages',[]))
        assert not unavailable&set(row['printed_pages_read'])
    assert core.user_document_observation('505872')['damaged_printed_pages']==[18,20]
    assert core.user_document_observation('505873')['missing_printed_pages']==[11,13,17]


def test_corrigendum_changes_the_title_not_a_calculation():
    row=core.user_document_observation('506228')
    assert row['is_corrigendum'] and row['base_catalogue_number']=='505873'
    assert row['full_text_read'] and not row['changes_equations']


def test_selected_components_are_not_registered_as_full_standards_or_issuance():
    for number in ['514042','515325','505872','505873']:
        row=core.review(number)
        assert row['scope']=='selected_clauses'
        assert not row['complete_text_reviewed'] and not row['complete_czech_choices_verified']
        assert not row['implementation_validated'] and not row['full_text_retained']
    summary=core.summary()
    assert not summary['complete_applicable_set_verified']
    assert summary['full_standard_implementations_verified']==0


def test_standalone_contracts_cannot_promote_the_main_worker():
    from backend import penb_cooling_generation as generation,penb_cooling_network as network
    for contract in [generation.contract(),network.contract()]:
        assert not contract['main_integrated'] and not contract['annual_solve'] and not contract['can_issue']


def test_source_review_files_are_authored_notes_without_norm_images():
    assert not list(OUT.rglob('*.pdf')) and not list(OUT.rglob('*.png'))
    for number in ['514042','515325','505872','505873']:
        row=core.user_document_observation(number)
        assert row['source_sha256']!=hashlib.sha256((ROOT/row['source_review_artifact']).read_bytes()).hexdigest()
