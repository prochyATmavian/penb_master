"""Exercise the production export-purpose guard with synthetic PDF/XLSX sources."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
from openpyxl import Workbook, load_workbook
from reportlab.pdfgen import canvas

from scripts.audit_penb_vendor_export_totals import audit_contract, printed_range
from scripts.compare_penb_parity import ParityError

ROOT = Path(__file__).resolve().parents[1]


def ref(path):
    return {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


@pytest.fixture
def case(tmp_path):
    pdf = tmp_path / 'named-overview.pdf'
    doc = canvas.Canvas(str(pdf)); doc.drawString(30, 800, 'SYNTHETIC EXPORT GUARD FIXTURE'); doc.save()
    xlsx = tmp_path / 'native.xlsx'
    book = Workbook(); sheet = book.active; sheet.title = 'Z1'
    sheet.append(['hour', None, None, None, None, None, 'heating power'])
    sheet.append(['Yhour', None, None, None, None, None, 'QHC'])
    sheet.append(['-', None, None, None, None, None, 'W'])
    for hour in range(1, 8761):
        sheet.append([hour, None, None, None, None, None, 1000])
    book.save(xlsx); book.close()
    review = {'manually_reviewed': True, 'reviewed_by': 'synthetic-test-review',
              'reviewed_at': '2026-10-26T12:00:00+00:00', 'page_1based': 1,
              'purpose_label': 'SYNTHETIC named purpose', 'quantity': 'heating_need',
              'printed_value': '8760.0', 'decimal_places': 1, 'unit': 'kWh'}
    binding = {'named_pdf': {'native_run_id': 'synthetic-run', 'artifact': ref(pdf), 'review': review},
               'hourly_export': {'native_run_id': 'synthetic-run', 'heating_extraction': 'nonnegative_heating_power',
                                 'series': {'format': 'deksoft_xlsx', 'artifact': ref(xlsx), 'sheet': 'Z1',
                                            'start_row': 4, 'unit_row': 3, 'hour_column': '1',
                                            'value_column': '7', 'unit': 'W'}}}
    contract = {'schema': 'penb-vendor-export-totals-v1',
                'native_run': {'run_id': 'synthetic-run', 'vendor': 'synthetic vendor', 'version': '1'},
                'clock': {'hours': 8760, 'year': 2001, 'time_basis': 'local_standard',
                          'interval_hours': 1, 'hour_label': 'hour_ending', 'daylight_saving': False},
                'purposes': {p: copy.deepcopy(binding) for p in ('actual', 'classification', 'requirement')}}
    path = tmp_path / 'contract.json'; write(path, contract)
    return path, contract, xlsx, pdf


def change_workbook(case, mutate):
    path, contract, xlsx, _ = case
    book = load_workbook(xlsx); mutate(book['Z1']); book.save(xlsx); book.close()
    for binding in contract['purposes'].values():
        binding['hourly_export']['series']['artifact'] = ref(xlsx)
    write(path, contract)


def test_same_run_all_purposes_consistent_without_normative_acceptance(case):
    report = audit_contract(case[0])
    assert report['status'] == 'consistent_with_named_printed_totals'
    assert len(report['checks']) == 3 and len(report['byte_identical_export_pairs']) == 3
    assert all(row['hours'] == 8760 and row['hourly_sum_kwh'] == '8760.0' for row in report['checks'])
    assert all(not row['different_printed_values'] for row in report['byte_identical_export_pairs'])
    assert not report['can_issue'] and not report['current_normative_acceptance']
    assert not report['complete_penb_accepted'] and not report['PDF_values_automatically_extracted']


def test_identical_export_wrong_classification_is_branch_mismatch(case):
    path, contract, *_ = case
    contract['purposes']['classification']['named_pdf']['review']['printed_value'] = '5227.6'
    write(path, contract)
    report = audit_contract(path)
    assert report['status'] == 'branch_mismatch'
    assert {row['purpose']: row['status'] for row in report['checks']} == {
        'actual': 'consistent_with_printed_total', 'classification': 'branch_mismatch',
        'requirement': 'consistent_with_printed_total'}
    assert not report['targets_scaled_or_hourly_exports_synthesized']


@pytest.mark.parametrize('bound', ['8759.95', '8760.05'])
def test_printed_rounding_interval_is_closed_at_both_ends(case, bound):
    def mutate(sheet):
        for row in range(4, 8764): sheet.cell(row, 7, 0)
        sheet.cell(4, 7, float(bound) * 1000)
    change_workbook(case, mutate)
    assert audit_contract(case[0])['status'] == 'consistent_with_named_printed_totals'


@pytest.mark.parametrize('printed,places', [('8760', 1), ('8760.00', 1), ('NaN', 1), ('-1.0', 1)])
def test_printed_precision_is_explicit_and_finite(case, printed, places):
    review = case[1]['purposes']['actual']['named_pdf']['review']
    review['printed_value'] = printed; review['decimal_places'] = places
    with pytest.raises(ParityError): printed_range(review)


@pytest.mark.parametrize('defect', ['PDF_hash', 'XLSX_hash', 'PDF_page', 'unreviewed',
                                  'run_mismatch', 'missing_purpose', 'printed_unit', 'declared_unit', 'DST'])
def test_invalid_binding_evidence_rejected(case, defect):
    path, contract, *_ = case
    b = contract['purposes']['classification']
    if defect == 'PDF_hash': b['named_pdf']['artifact']['sha256'] = 'f' * 64
    elif defect == 'XLSX_hash': b['hourly_export']['series']['artifact']['sha256'] = 'f' * 64
    elif defect == 'PDF_page': b['named_pdf']['review']['page_1based'] = 2
    elif defect == 'unreviewed': b['named_pdf']['review']['manually_reviewed'] = False
    elif defect == 'run_mismatch': b['hourly_export']['native_run_id'] = 'other-controlled-run'
    elif defect == 'missing_purpose': del contract['purposes']['requirement']
    elif defect == 'printed_unit': b['named_pdf']['review']['unit'] = 'Wh'
    elif defect == 'declared_unit': b['hourly_export']['series']['unit'] = 'kWh'
    else: contract['clock']['daylight_saving'] = True
    write(path, contract)
    with pytest.raises(ParityError): audit_contract(path)


@pytest.mark.parametrize('defect', ['missing', 'duplicate', 'NaN', 'negative', 'unit_row', 'missing_value'])
def test_invalid_actual_hourly_source_rejected(case, defect):
    def mutate(sheet):
        if defect == 'missing': sheet.delete_rows(8763)
        elif defect == 'duplicate': sheet.cell(5, 1, 1)
        elif defect == 'NaN': sheet.cell(4, 7, 'NaN')
        elif defect == 'negative': sheet.cell(4, 7, -1000)
        elif defect == 'unit_row': sheet.cell(3, 7, 'kWh')
        else: sheet.cell(4, 7).value = None
    change_workbook(case, mutate)
    with pytest.raises(ParityError): audit_contract(case[0])


def test_signed_heating_cooling_is_explicit_and_not_absolute_value(case):
    change_workbook(case, lambda sheet: sheet.cell(4, 7, -1000))
    path, contract, *_ = case
    for binding in contract['purposes'].values():
        binding['hourly_export']['heating_extraction'] = 'positive_part_of_signed_heating_cooling_power'
        binding['named_pdf']['review']['printed_value'] = '8759.0'
    write(path, contract)
    report = audit_contract(path)
    assert report['status'] == 'consistent_with_named_printed_totals'
    assert report['checks'][0]['hourly_sum_kwh'] == '8759.0'
    assert report['checks'][0]['separate_cooling_need_kwh'] == '1.0'


def test_invalid_but_correctly_hashed_workbook_rejected(case):
    path, contract, xlsx, _ = case
    xlsx.write_text('not an XLSX workbook')
    for binding in contract['purposes'].values():
        binding['hourly_export']['series']['artifact'] = ref(xlsx)
    write(path, contract)
    with pytest.raises(ParityError, match='Unreadable explicit hourly export'):
        audit_contract(path)


def test_optional_source_provenance_hash_is_checked(case):
    path, contract, *_ = case
    proof = path.parent / 'review-proof.json'; write(proof, {'synthetic': True})
    contract['provenance_sources'] = [{'artifact': ref(proof), 'locator': 'synthetic review only'}]
    write(path, contract)
    write(proof, {'synthetic': 'changed'})
    with pytest.raises(ParityError, match='Stale/missing artifact'):
        audit_contract(path)


def test_cli_mismatch_and_no_overwrite(case):
    path, contract, *_ = case
    contract['purposes']['classification']['named_pdf']['review']['printed_value'] = '5227.6'
    write(path, contract)
    output = path.parent / 'audit.json'
    command = [sys.executable, str(ROOT / 'scripts/audit_penb_vendor_export_totals.py'),
               '--contract', str(path), '--output', str(output)]
    run = subprocess.run(command, capture_output=True, text=True)
    assert run.returncode == 1, run.stderr
    before = output.read_bytes()
    run = subprocess.run(command, capture_output=True, text=True)
    assert run.returncode == 2 and output.read_bytes() == before
