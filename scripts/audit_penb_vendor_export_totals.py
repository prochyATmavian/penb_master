"""Bind vendor hourly exports to purpose-named, manually reviewed PDF totals.

This is a provenance/branch check, never a normative or hourly-parity verdict.
Only explicit same-run sources are accepted. Printed precision creates a closed
rounding interval; it is not a freely chosen numerical tolerance. No target is
scaled and no hourly export is synthesized from a named annual result.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.compare_penb_parity import (  # reuse the explicit, hash-bound parser
    PURPOSES, ParityError, artifact, clock, digest, load_json, read_series,
    required_text, stamp,
)

SCHEMA = 'penb-vendor-export-totals-v1'


def printed_range(review: dict) -> tuple[Decimal, Decimal, Decimal]:
    """The conservative closed interval of a reviewed decimal PDF value."""
    if not isinstance(review, dict) or review.get('manually_reviewed') is not True:
        raise ParityError('Explicit manual review of the named PDF value required')
    required_text(review.get('reviewed_by'), 'reviewed_by')
    stamp(review.get('reviewed_at'), 'reviewed_at')
    required_text(review.get('purpose_label'), 'purpose_label')
    if review.get('quantity') != 'heating_need' or review.get('unit') != 'kWh':
        raise ParityError('Named quantity must be heating_need in kWh')
    raw = required_text(review.get('printed_value'), 'printed_value decimal string')
    places = review.get('decimal_places')
    if type(places) is not int or not 0 <= places <= 12:
        raise ParityError('Explicit printed decimal_places 0..12 required')
    try:
        value = Decimal(raw)
    except InvalidOperation as error:
        raise ParityError('Invalid printed decimal value') from error
    if not value.is_finite() or value < 0 or value.as_tuple().exponent != -places:
        raise ParityError('Nonnegative printed value must retain exactly its displayed decimal places')
    half = Decimal(5).scaleb(-places - 1)
    return value, max(Decimal(0), value - half), value + half


def audit_contract(contract_path: str | Path) -> dict:
    path = Path(contract_path).resolve()
    initial_sha = digest(path)
    engine_sources = [
        {'path': str(source), 'sha256': digest(source)}
        for source in (Path(__file__).resolve(), ROOT / 'scripts/compare_penb_parity.py')
    ]
    contract = load_json(path)
    if contract.get('schema') != SCHEMA:
        raise ParityError('Unsupported vendor export totals contract schema')
    run = contract.get('native_run')
    if not isinstance(run, dict):
        raise ParityError('Explicit native_run object required')
    run_id = required_text(run.get('run_id'), 'native run_id')
    required_text(run.get('vendor'), 'native vendor')
    required_text(run.get('version'), 'native version')
    c = clock(contract.get('clock'))
    purposes = contract.get('purposes')
    if not isinstance(purposes, dict) or set(purposes) != set(PURPOSES):
        raise ParityError('Separate actual/classification/requirement bindings required')
    cache: dict = {}
    guarded: list[dict] = []
    provenance = contract.get('provenance_sources', [])
    if not isinstance(provenance, list):
        raise ParityError('provenance_sources must be an explicit list')
    for source in provenance:
        if not isinstance(source, dict):
            raise ParityError('Invalid provenance source')
        required_text(source.get('locator'), 'provenance source locator')
        artifact(source.get('artifact'), path.parent)
        guarded.append(source['artifact'])
    pdf_pages: dict[str, int] = {}
    checks = []
    for purpose in PURPOSES:
        binding = purposes[purpose]
        if not isinstance(binding, dict):
            raise ParityError('Invalid purpose binding: ' + purpose)
        pdf = binding.get('named_pdf')
        export = binding.get('hourly_export')
        if not isinstance(pdf, dict) or not isinstance(export, dict):
            raise ParityError('Explicit named_pdf and hourly_export required: ' + purpose)
        if pdf.get('native_run_id') != run_id or export.get('native_run_id') != run_id:
            raise ParityError('Different native run; controlled equivalents need their own contract')
        source_pdf = artifact(pdf.get('artifact'), path.parent)
        if not source_pdf.read_bytes().startswith(b'%PDF-'):
            raise ParityError('Named PDF source is not a PDF')
        if str(source_pdf) not in pdf_pages:
            from pypdf import PdfReader
            try:
                pdf_pages[str(source_pdf)] = len(PdfReader(source_pdf).pages)
            except Exception as error:
                raise ParityError('Unreadable named PDF: ' + str(source_pdf)) from error
        review = pdf.get('review')
        printed, lower, upper = printed_range(review)
        page = review.get('page_1based')
        if type(page) is not int or not 1 <= page <= pdf_pages[str(source_pdf)]:
            raise ParityError('Reviewed PDF page does not exist')
        spec = export.get('series')
        if not isinstance(spec, dict) or spec.get('format') != 'deksoft_xlsx':
            raise ParityError('Explicit DEKSOFT XLSX series required')
        if spec.get('unit') != 'W' or spec.get('unit_row') is None:
            raise ParityError('Hourly export must declare W and its source unit_row')
        if spec.get('transformation', 'identity') != 'identity':
            raise ParityError('Implicit series transformations are forbidden')
        extraction = export.get('heating_extraction')
        if extraction not in ('nonnegative_heating_power', 'positive_part_of_signed_heating_cooling_power'):
            raise ParityError('Explicit heating power semantics required')
        try:
            values = read_series(spec, path.parent, c, cache)
        except ParityError:
            raise
        except Exception as error:
            raise ParityError('Unreadable explicit hourly export: ' + str(error)) from error
        if extraction == 'nonnegative_heating_power' and any(value < 0 for value in values):
            raise ParityError('Negative power in declared nonnegative heating series')
        with localcontext() as context:
            context.prec = 50
            # Exactly one hour at each W value: Wh / 1000 = kWh.
            total = sum((Decimal(str(max(value, 0.))) for value in values), Decimal(0)) / 1000
            cooling = sum((Decimal(str(max(-value, 0.))) for value in values), Decimal(0)) / 1000
        source_export = artifact(spec.get('artifact'), path.parent)
        guarded.extend([pdf['artifact'], spec['artifact']])
        checks.append({
            'purpose': purpose, 'native_run_id': run_id,
            'status': 'consistent_with_printed_total' if lower <= total <= upper else 'branch_mismatch',
            'quantity': 'heating_need', 'unit': 'kWh', 'hours': len(values),
            'hourly_sum_kwh': str(total), 'separate_cooling_need_kwh': str(cooling),
            'printed_value_kwh': str(printed),
            'printed_closed_interval_kwh': {'lower': str(lower), 'upper': str(upper)},
            'difference_from_printed_kwh': str(total - printed),
            'named_pdf': {'path': str(source_pdf), 'sha256': digest(source_pdf),
                          'page_1based': page, 'manual_review': review},
            'hourly_export': {'path': str(source_export), 'sha256': digest(source_export),
                              'sheet': spec['sheet'], 'value_column': spec['value_column'],
                              'unit': 'W', 'heating_extraction': extraction},
        })
    # Do not silently accept a source changed while being parsed or compared.
    for source in guarded:
        artifact(source, path.parent)
    for source in engine_sources:
        artifact(source, path.parent)
    if digest(path) != initial_sha:
        raise ParityError('Contract changed during audit')
    aliases = []
    for i, first in enumerate(checks):
        for second in checks[i + 1:]:
            if first['hourly_export']['sha256'] == second['hourly_export']['sha256']:
                aliases.append({'purposes': [first['purpose'], second['purpose']],
                                'byte_identical_export': True,
                                'different_printed_values': Decimal(first['printed_value_kwh']) != Decimal(second['printed_value_kwh'])})
    return {
        'schema': 'penb-vendor-export-totals-audit-v1',
        'created_at': datetime.now(timezone.utc).isoformat(),
        'contract': {'path': str(path), 'sha256': initial_sha}, 'native_run': run,
        'engine_sources': engine_sources,
        'status': 'branch_mismatch' if any(x['status'] == 'branch_mismatch' for x in checks)
                  else 'consistent_with_named_printed_totals',
        'checks': checks, 'byte_identical_export_pairs': aliases,
        'meaning': 'Same-run export-purpose and printed-total provenance check only; not hourly or normative validation.',
        'PDF_values_automatically_extracted': False,
        'targets_scaled_or_hourly_exports_synthesized': False,
        'current_normative_acceptance': False, 'complete_penb_accepted': False, 'can_issue': False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        report = audit_contract(args.contract)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Historical contracts/reports must not be overwritten accidentally.
        with args.output.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
    except (ParityError, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({'status': 'invalid_evidence', 'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps({'status': report['status'], 'output': str(args.output), 'can_issue': False}))
    return 1 if report['status'] == 'branch_mismatch' else 0


if __name__ == '__main__':
    raise SystemExit(main())
