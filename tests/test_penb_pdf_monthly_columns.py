"""Actual D table binding survives a canonical JSON roundtrip.

The archived PDF and numerical results stay untouched. No thermal solver is
called; a changed PDF cell/header must still fail the exact source-row proof.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from backend import penb_assessment_pdf as pdf

ROOT=Path(__file__).resolve().parents[1]
CASE=ROOT/'artifacts/penb-full-chain-2026-10-29/floor-store-annual001'
CARRIERS=('ambient','electricity','gas','onsite_solar')
HEADER='D – Roční průběh dodané energie\nMěsíc\nElektřina\nVlastní solární energie\nTeplo prostředí\nZemní plyn\nCelkem MWh\n'


def test_rendered_header_binds_carriers_independently_of_dictionary_order():
    assert pdf._client_rendered_monthly_carrier_columns(HEADER,CARRIERS)==[
        'electricity','onsite_solar','ambient','gas']
    assert pdf._client_rendered_monthly_carrier_columns(HEADER,list(reversed(CARRIERS)))==[
        'electricity','onsite_solar','ambient','gas']


@pytest.mark.parametrize('header',[
    HEADER.replace('Zemní plyn','Neznámý nositel'),
    HEADER.replace('Zemní plyn','Elektřina'),
    HEADER.replace('Zemní plyn\n',''),
    HEADER.replace('Celkem MWh','Celkem'),
    HEADER.replace('Měsíc','Chybějící hlavička'),
    HEADER.replace('Teplo prostředí','Vlastní solární energie navíc'),
])
def test_unknown_duplicate_missing_or_changed_carrier_header_is_rejected(header):
    with pytest.raises(ValueError):
        pdf._client_rendered_monthly_carrier_columns(header,CARRIERS)


def test_valid_prefix_labels_are_distinguished_by_their_complete_names():
    assert pdf._client_rendered_monthly_carrier_columns(
        'Měsíc Ostatní dodané teplo Ostatní Celkem MWh',('other','district_other'))==['district_other','other']


@pytest.fixture(scope='module')
def actual_case():
    raw=(CASE/'result.json').read_bytes()
    result=json.loads(raw)
    source_pdf=(CASE/'penb.pdf').read_bytes()
    # Canonical sort is exactly how the real replay restores this case.
    result=json.loads(json.dumps(result,sort_keys=True,ensure_ascii=False))
    return result,hashlib.sha256(raw).hexdigest(),hashlib.sha256(source_pdf).hexdigest()


def test_actual_pdf_and_twelve_source_rows_pass_after_canonical_JSON_roundtrip(actual_case,monkeypatch):
    result,source_sha,pdf_sha=actual_case
    from backend import epb_building,epb_research,penb_hourly
    def forbidden(*args,**kwargs):
        raise AssertionError('The document replay guard must not repeat a thermal calculation.')
    for module in (epb_building,epb_research,penb_hourly):
        monkeypatch.setattr(module,'calculate',forbidden)
    outcome=pdf.verify_client_pdf(CASE/'penb.pdf',result)
    rows=[row for row in outcome['source_table_rows_verified'] if row['key'].startswith('carrier_month.')]
    assert len(rows)==12
    assert rows[0]['cells']==['1','0,044','0,117','0,000','6,049','6,210']
    assert outcome['sha256']==pdf_sha
    assert not outcome['can_issue']
    assert hashlib.sha256((CASE/'result.json').read_bytes()).hexdigest()==source_sha
    assert hashlib.sha256((CASE/'penb.pdf').read_bytes()).hexdigest()==pdf_sha


def test_swapping_actual_PDF_cells_is_still_rejected_as_a_wrong_source_row(actual_case,tmp_path):
    import fitz
    result,_,source_pdf_sha=actual_case
    altered=tmp_path/'swapped-january-cells.pdf'
    with fitz.open(CASE/'penb.pdf') as document:
        page=document[4]
        electricity=page.search_for('0,044')
        solar=page.search_for('0,117')
        assert len(electricity)==len(solar)==1
        for rect in (electricity[0],solar[0]):
            page.add_redact_annot(rect,fill=(1,1,1))
        page.apply_redactions()
        page.insert_text((electricity[0].x0,electricity[0].y1-2),'0,117',fontname='helv',fontsize=7)
        page.insert_text((solar[0].x0,solar[0].y1-2),'0,044',fontname='helv',fontsize=7)
        document.save(altered)
    with pytest.raises(ValueError,match=r'D\.carrier_month\.1'):
        pdf.verify_client_pdf(altered,result)
    assert hashlib.sha256((CASE/'penb.pdf').read_bytes()).hexdigest()==source_pdf_sha
