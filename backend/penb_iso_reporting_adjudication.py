"""Bounded ISO 7.2 reporting evidence, separate from optional target matching.

Staging proposal only. No physical solver or production acceptance is imported.
This does not accept an alternative algorithm, Czech national choices or PENB.
"""
import gzip
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

import numpy as np

VERSION = 'current-iso-reporting-source-adjudication-proposal-1'
CASE_IDS = ('600', '640', '900', '940', '600FF', '900FF')
MONTH_HOURS = (744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744)
DATA = 'validation/penb/iso52016-current-2026-10-26'
PRIMARY_BASE = 'artifacts/penb-parity-2026-10-26/coordinator/dek-B0'
PRIMARY = {
    'cas-7-2-general.txt': ('dc1a7f970727b623f4b86bef23454bc5e71397694aa13db79ec200e3f7f3686e', '§7.2.1–7.2.2.2, printed119–120: scope and year'),
    'cas-7-2-reporting.txt': ('dcb584777932f43073c6aa8a71317cd338750a09cd2a323cc010cf9f1b6e8e08', '§7.2.2.13–7.2.4, printed126–128: profile, Table27, mandatory reports, optional comparison and annual means'),
    'cas-7-3-primary.txt': ('bca3c7f1d73eaf9af659c56f8232b83f2fd199ed2b6907a4c0ba3fd7bd14f64c', '§7.3 printed130: use validation cases and disclose deviations'),
    'cas-A10-primary.txt': ('1b1d46fc65541ed7ab3c0483be248f40a798714d663ef8c4ccf2369fed37e213', 'TableA.10 printed135: record chosen method and describe/reference an alternative'),
    'cas-B10-primary.txt': ('f45c10a16ee5774cf14b9c9c216a63ee2e4a9707ab39905bbea8448085bca850', 'TableB.10 printed155: informative defaults, not a numerical acceptance tolerance'),
    'cas-correction-516447.txt': ('7e15b43bcb1470ac68c8d5984b6cae101b6662e8016be969ffec5b32374f6356', 'Opr.1/2023 both pages: output-temperature notation inTable4; no7.2replacement target'),
}
SOURCE_META_SHA = '12946e6afee08252916f3a564dc6e597c83b00ab99ff6695161c73b9bce076f4'
TARGET_SHA = '9d473e966d2d0b5923ce60bdbe286e7caf9eee085c37e3892331bf3566a5314f'
NATIVE_KEYS = ('power_w', 'operative_temperature_c', 'air_temperature_c', 'radiant_temperature_c')
CORE_MODULES = ('__init__.py', 'models.py', 'penb_normative.py', 'penb_hourly.py', 'epb_arithmetic.py', 'penb_hourly_trace.py')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def power_energy_aggregation(hourly):
    """Independent one-hour P[W] -> monthly/year H/C[kWh] reproduction.

    Captured native rows exclude the744 warmup rows. Each accepted quantity
    is summed anew with fsum; neither summary book nor a published target is
    an oracle. The physical solver is not called or validated by this check.
    """
    if not isinstance(hourly, list) or len(hourly) != 8760 or any(
            not isinstance(row, dict) or not finite(row.get('power_w')) for row in hourly):
        raise ValueError('complete_finite_8760_hourly_power_required')
    heating = [max(0., row['power_w']) / 1000. for row in hourly]
    cooling = [max(0., -row['power_w']) / 1000. for row in hourly]
    monthly = []
    offset = 0
    for month, hours in enumerate(MONTH_HOURS, 1):
        monthly.append(dict(month=month,
            heating_need_kwh=math.fsum(heating[offset:offset + hours]),
            cooling_need_kwh=math.fsum(cooling[offset:offset + hours])))
        offset += hours
    return dict(monthly=monthly,
        annual=dict(heating_need_kwh=math.fsum(heating), cooling_need_kwh=math.fsum(cooling)),
        source='native.hourly[0:8760].power_w;744warmup_rows_excluded',
        interval_conversion='max(0,+P)/1000 heating;max(0,-P)/1000 cooling;kWh per one-hour interval',
        published_target_or_summary_used_as_expected=False, algorithm_accepted=False)


def aggregation_matches(found, expected):
    """Forward binary64 accumulation bound, never a normative tolerance.

    The native engine sums nonnegative P/1000 terms ordinarily per month,
    then12 months for its annual report. At most9504 rounding operations
    conservatively cover the8760 hourly terms and the monthly/year sums.
    fsum supplies a separately evaluated expected sum; its final rounding
    receives one further unit roundoff. An exactly zero series sums exactly
    to zero and receives no artificial absolute energy allowance.
    """
    if not finite(found) or not finite(expected) or expected < 0. or found < 0.:
        return False
    if expected == 0.:
        return found == 0.
    unit_roundoff = 2. ** -53
    operations = 9504
    gamma = operations * unit_roundoff / (1. - operations * unit_roundoff)
    budget = (gamma + unit_roundoff) * expected
    return abs(found - expected) <= budget


def optional_reason(reason):
    return reason.startswith(('optional_', 'original_published_operand_changed:',
        'original_printed_target_source_missing_or_stale', 'suite_published_target_binding_stale')) or reason == 'execution_source_missing_or_stale:' + DATA + '/published-targets.json'


def read_json(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def expected_map(targets, case_id):
    k = targets['all_cases'].index(case_id)
    values = {f'month{i + 1:02}.mean_operative_c': row[k] for i, row in enumerate(targets['monthly_mean_operative_c_rows'])}
    values['annual_mean_operative_c'] = targets['annual_mean_operative_c'][k]
    if case_id in targets['controlled_cases']:
        j = targets['controlled_cases'].index(case_id)
        for use in ('heating', 'cooling'):
            values['annual_' + use + '_kwh'] = targets['annual_' + use + '_kwh'][j]
            values['peak_' + use + '_w'] = targets['peak_' + use + '_w'][j]
            values.update({f'month{i + 1:02}.{use}_kwh': row[j] for i, row in enumerate(targets['monthly_' + use + '_kwh_rows'])})
        values.update({f'January_04.hour{i + 1:02}.power_w': row[j] for i, row in enumerate(targets['january4_power_w_rows'])})
    else:
        j = targets['free_floating_cases'].index(case_id)
        for kind in ('maximum', 'minimum', 'mean'):
            values['free_floating_' + kind + '_c'] = targets['free_floating_' + kind + '_c'][j]
        values.update({f'January_04.hour{i + 1:02}.operative_c': row[j] for i, row in enumerate(targets['january4_ff_operative_c_rows'])})
    return values


def inspect_case(case, raw_input, native, ordered_rows, targets):
    """Dynamic row and report checks; no count/boolean alone establishes a year."""
    case_id = case.get('id', '?')
    reasons = []
    if case_id not in CASE_IDS:
        reasons.append('unsupported_case_identifier')
    comparisons = case.get('comparisons', [])
    expected = expected_map(targets, case_id) if case_id in CASE_IDS and targets is not None else {}
    if targets is None:
        reasons.append('optional_original_target_source_unavailable')
    if not isinstance(comparisons, list) or len(comparisons) != len(expected) or {r.get('metric') for r in comparisons if isinstance(r, dict)} != set(expected):
        reasons.append('optional_comparison_ledger_missing_or_duplicated')
    else:
        for row in comparisons:
            if row.get('published') != expected[row['metric']]:
                reasons.append('original_published_operand_changed:' + row['metric'])
            if not finite(row.get('calculated')) or not finite(row.get('published')) or type(row.get('published_decimals')) is not int or not 0 <= row['published_decimals'] <= 6:
                reasons.append('optional_comparison_nonfinite_or_missing_precision:' + row['metric'])
            elif row.get('within_printed_precision') is not (abs(row['calculated'] - row['published']) < .5 * 10 ** -row['published_decimals']):
                reasons.append('optional_printed_comparison_flag_changed:' + row['metric'])
    months = case.get('monthly')
    monthly_ok = isinstance(months, list) and len(months) == 12 and all(isinstance(r, dict) and type(r.get('month')) is int for r in months) and [r['month'] for r in months] == list(range(1, 13))
    if not monthly_ok:
        reasons.append('mandatory_month_sequence_missing_or_duplicated')
    elif any(not finite(r.get(key)) for r in months for key in ('heating_need_kwh', 'cooling_need_kwh', 'mean_operative_c')):
        reasons.append('mandatory_month_output_missing_or_nonfinite')
    annual = case.get('annual', {})
    if not isinstance(annual, dict) or any(not finite(annual.get(key)) for key in ('heating_need_kwh', 'cooling_need_kwh')):
        reasons.append('mandatory_annual_HC_missing_or_nonfinite')
    if not isinstance(annual, dict):
        annual = {}
    days = case.get('selected_days', {})
    for day in ('January_04', 'July_27'):
        rows = days.get(day) if isinstance(days, dict) else None
        if not isinstance(rows, list) or len(rows) != 24:
            reasons.append('mandatory_selected_day_missing_or_short:' + day)
        elif any(not isinstance(r, dict) or any(not finite(r.get(k)) for k in NATIVE_KEYS) for r in rows):
            reasons.append('mandatory_selected_day_nonfinite:' + day)
    inputs = raw_input.get('hours', []) if isinstance(raw_input, dict) else []
    if len(inputs) != 9504:
        reasons.append('source_input_744_plus_8760_rows_missing')
    if not isinstance(ordered_rows, list) or len(ordered_rows) != 8760:
        reasons.append('execution_8760_row_witness_missing')
    if not isinstance(native, dict) or not isinstance(native.get('hourly'), list) or len(native['hourly']) != 8760:
        reasons.append('native_8760_numeric_rows_missing')
    structural_missing = any(r in reasons for r in ('source_input_744_plus_8760_rows_missing', 'execution_8760_row_witness_missing', 'native_8760_numeric_rows_missing'))
    energy_aggregation = None
    if not structural_missing:
        month_clock = [m for m, hours in enumerate(MONTH_HOURS, 1) for _ in range(hours)]
        for i, (row, source, number) in enumerate(zip(ordered_rows, inputs[744:], native['hourly'])):
            if not isinstance(row, dict) or any(type(row.get(k)) is not int for k in ('hour_of_year', 'input_row', 'month', 'hour_ending')) or row.get('hour_of_year') != i + 1 or row.get('input_row') != i + 744 or row.get('month') != month_clock[i] or row.get('hour_ending') != i % 24 + 1:
                reasons.append('annual_clock_missing_duplicate_or_out_of_order:' + str(i + 1))
                break
            if any(row.get(k) != source.get(k) for k in ('month', 'hour_ending', 'temperature_c', 'heating_setpoint_c', 'cooling_setpoint_c')):
                reasons.append('annual_row_not_bound_to_source_clock_or_profile:' + str(i + 1))
                break
            if not isinstance(number, dict) or any(not finite(row.get(k)) or row.get(k) != number.get(k) for k in NATIVE_KEYS):
                reasons.append('annual_row_missing_nonfinite_or_not_native:' + str(i + 1))
                break
        # Reconstruct report aggregation from actual native numeric rows.
        all_finite = all(isinstance(r, dict) and all(finite(r.get(k)) for k in NATIVE_KEYS) for r in native['hourly'])
        if all_finite:
            energy_aggregation = power_energy_aggregation(native['hourly'])
            ts = np.asarray([r['operative_temperature_c'] for r in native['hourly']], dtype=np.float64)
            offset = 0
            native_months = native.get('monthly')
            native_months_ok = isinstance(native_months, list) and len(native_months) == 12 and all(isinstance(r, dict) and type(r.get('month')) is int for r in native_months) and [r['month'] for r in native_months] == list(range(1, 13))
            if not native_months_ok:
                reasons.append('native_monthly_aggregation_missing')
            # Both potentially coherent summary books must independently
            # reproduce the actual hourly powers. Matching each other alone
            # cannot establish a monthly or annual energy report.
            for index, expected_month in enumerate(energy_aggregation['monthly']):
                for key in ('heating_need_kwh', 'cooling_need_kwh'):
                    if native_months_ok and not aggregation_matches(native_months[index].get(key), expected_month[key]):
                        reasons.append('native_month_HC_not_from_hourly:' + str(index + 1) + ':' + key)
                    if monthly_ok and not aggregation_matches(months[index].get(key), expected_month[key]):
                        reasons.append('reported_month_HC_not_from_hourly:' + str(index + 1) + ':' + key)
            for key, expected_energy in energy_aggregation['annual'].items():
                if not aggregation_matches(native.get('annual_' + key), expected_energy):
                    reasons.append('native_annual_HC_not_from_hourly:' + key)
                if not aggregation_matches(annual.get(key), expected_energy):
                    reasons.append('reported_annual_HC_not_from_hourly:' + key)
            if monthly_ok and native_months_ok:
                for reported, physical, hours in zip(months, native.get('monthly', []), MONTH_HOURS):
                    if any(reported.get(k) != physical.get(k) for k in ('month', 'heating_need_kwh', 'cooling_need_kwh')) or reported.get('mean_operative_c') != float(ts[offset:offset + hours].mean()):
                        reasons.append('monthly_report_not_native_aggregation:' + str(reported.get('month')))
                    offset += hours
            if any(annual.get(k) != native.get('annual_' + k) for k in ('heating_need_kwh', 'cooling_need_kwh')):
                reasons.append('annual_HC_report_not_native')
            for day, first in [('January_04', 72), ('July_27', sum(MONTH_HOURS[:6]) + 26 * 24)]:
                selected = days.get(day) if isinstance(days, dict) else None
                if isinstance(selected, list) and len(selected) == 24 and selected != native['hourly'][first:first + 24]:
                    reasons.append('selected_day_not_native_clock_slice:' + day)
        else:
            reasons.append('native_output_nonfinite')
    mandatory_reasons = [r for r in reasons if not optional_reason(r)]
    return dict(case=case_id, reasons=reasons, complete=not reasons,
        mandatory_reasons=mandatory_reasons,
        mandatory_execution_reporting_complete=not mandatory_reasons,
        optional_comparison_ledger_integrity=not any(optional_reason(r) for r in reasons),
        actual_annual_rows_checked=0 if structural_missing else 8760,
        independent_hourly_power_energy_aggregation=energy_aggregation,
        aggregation_binary64_roundoff_is_not_normative_tolerance=True,
        mandatory_report_outputs_checked=True,
        optional_printed_comparisons=len(comparisons) if isinstance(comparisons, list) else 0,
        optional_outside_printed_precision=sum(r.get('within_printed_precision') is False for r in comparisons if isinstance(r, dict)) if isinstance(comparisons, list) else 0,
        matching_printed_targets_is_not_the_acceptance_condition=True)


def alternative_disclosure(disclosure, comparison_digest, *, root):
    """Disclosure only, never an automatic approval of alternative mathematics."""
    reasons = []
    if disclosure is None:
        return dict(status='not_asserted_by_this_outdoor_six_case_witness', complete=False,
            missing=['source_bound_actual_method_selection_and_applicability'], algorithm_accepted=False)
    if not isinstance(disclosure, dict):
        return dict(status='missing', complete=False, missing=['method_disclosure_object'], algorithm_accepted=False)
    for key in ('source_locator', 'method_identifier', 'description', 'scope'):
        if not isinstance(disclosure.get(key), str) or not disclosure[key].strip():
            reasons.append('method_disclosure_missing:' + key)
    relative, source_sha = disclosure.get('source_file'), disclosure.get('source_sha256')
    path = Path(root) / relative if isinstance(relative, str) else None
    source_verified = path is not None and path.resolve().is_relative_to(Path(root).resolve()) and path.is_file() and sha(path) == source_sha
    if not source_verified:
        reasons.append('method_disclosure_source_missing_or_stale')
    else:
        try:
            source = read_json(path)
            fields = ('source_locator', 'method_identifier', 'description', 'scope', 'A10_selected_choice',
                'alternative_method_reference', 'reported_reference_deviations_sha256')
            if not isinstance(source, dict) or any(source.get(k) != disclosure.get(k) for k in fields):
                reasons.append('method_disclosure_fields_not_bound_to_source_bytes')
        except (ValueError, OSError, EOFError):
            reasons.append('method_disclosure_source_unreadable')
    if disclosure.get('A10_selected_choice') not in ('YES', 'NO'):
        reasons.append('A10_choice_missing')
    if disclosure.get('A10_selected_choice') == 'NO' and not disclosure.get('alternative_method_reference'):
        reasons.append('alternative_method_reference_missing')
    if disclosure.get('reported_reference_deviations_sha256') != comparison_digest:
        reasons.append('7_3_deviation_report_not_bound')
    return dict(status='disclosure_complete_only' if not reasons else 'missing', complete=not reasons,
        missing=reasons, algorithm_accepted=False, national_choice_accepted=False,
        source_document_bytes_bound=source_verified,
        source_bound_choice_and_math_correctness_require_separate_case_review=True)


def evaluate(suite, manifest, *, root, method_disclosure=None):
    root = Path(root)
    reasons, checked_sources = [], []
    for filename, (expected, locator) in PRIMARY.items():
        path = root / PRIMARY_BASE / filename
        okay = path.is_file() and sha(path) == expected
        if not okay:
            reasons.append('primary_source_missing_or_stale:' + filename)
        checked_sources.append(dict(path=str(path), sha256=expected, locator=locator, verified=okay))
    meta_path, target_path = root / DATA / 'source.json', root / DATA / 'published-targets.json'
    if not meta_path.is_file() or sha(meta_path) != SOURCE_META_SHA:
        reasons.append('current_case_source_manifest_missing_or_stale')
    if not target_path.is_file() or sha(target_path) != TARGET_SHA:
        reasons.append('original_printed_target_source_missing_or_stale')
    if any(not optional_reason(r) for r in reasons):
        return dict(version=VERSION, mandatory_execution_reporting_verified=False, reasons=reasons,
            primary_sources=checked_sources, cases=[], can_issue=False, whole_czech_method_verified=False,
            alternative_algorithm_accepted=False)
    meta = read_json(meta_path)
    targets = read_json(target_path) if target_path.is_file() and sha(target_path) == TARGET_SHA else None
    cases = suite.get('cases', []) if isinstance(suite, dict) else []
    if not isinstance(cases, list) or len(cases) != 6 or {c.get('id') for c in cases if isinstance(c, dict)} != set(CASE_IDS):
        reasons.append('required_case_set_missing_or_duplicate')
    if not isinstance(cases, list):
        cases = []
    if not isinstance(suite, dict) or suite.get('expected_sha256') != TARGET_SHA:
        reasons.append('suite_published_target_binding_stale')
    if not isinstance(manifest, dict) or manifest.get('schema') != 'rebuild.current-ISO-native-series-witness.v1':
        return dict(version=VERSION, mandatory_execution_reporting_verified=False,
            reasons=reasons + ['actual_native_execution_manifest_missing'], primary_sources=checked_sources,
            cases=[], can_issue=False, whole_czech_method_verified=False, alternative_algorithm_accepted=False)
    source_map = manifest.get('source_raw_sha256', {})
    required_sources = {'backend/' + name for name in CORE_MODULES} | {DATA + '/' + c['input_file'] for c in meta['cases']} | {DATA + '/source.json', DATA + '/published-targets.json'}
    required_physical_sources = required_sources - {DATA + '/published-targets.json'}
    if not isinstance(source_map, dict) or not required_physical_sources <= set(source_map) or set(source_map) - required_sources:
        reasons.append('execution_source_inventory_missing_or_incomplete')
        source_map = source_map if isinstance(source_map, dict) else {}
    for relative, expected in source_map.items():
        if relative not in required_sources:
            continue
        path = root / relative
        if not path.is_file() or sha(path) != expected:
            reasons.append('execution_source_missing_or_stale:' + relative)
    core_paths = [root / 'backend' / name for name in ('penb_hourly.py', 'epb_arithmetic.py', 'penb_hourly_trace.py')]
    current_core = hashlib.sha256(core_paths[0].read_bytes() + sha(core_paths[1]).encode() + sha(core_paths[2]).encode()).hexdigest() if all(p.is_file() for p in core_paths) else None
    if manifest.get('current_small_core_sha256') != current_core:
        reasons.append('execution_hourly_core_identity_stale')
    if not isinstance(manifest.get('cases'), dict) or set(manifest['cases']) != set(CASE_IDS):
        reasons.append('native_case_manifest_missing_or_duplicate')
    by_id = {c.get('id'): c for c in cases if isinstance(c, dict)}
    results = []
    mandatory_reasons = [r for r in reasons if not optional_reason(r)]
    for entry in meta['cases']:
        case_id, filename = entry['id'], entry['input_file']
        path = root / DATA / filename
        if not path.is_file() or sha(path) != entry['input_sha256']:
            reasons.append('prescribed_input_missing_or_stale:' + case_id)
            mandatory_reasons.append('prescribed_input_missing_or_stale:' + case_id)
            continue
        case = by_id.get(case_id)
        if case is None:
            reasons.append('required_case_missing:' + case_id)
            mandatory_reasons.append('required_case_missing:' + case_id)
            continue
        if case.get('input_sha256') != entry['input_sha256']:
            reasons.append('case_input_binding_stale:' + case_id)
            mandatory_reasons.append('case_input_binding_stale:' + case_id)
        witness = manifest.get('cases', {}).get(case_id) if isinstance(manifest.get('cases'), dict) else None
        if not isinstance(witness, dict) or witness.get('raw_input_sha256') != entry['input_sha256']:
            reasons.append('case_native_input_binding_missing_or_stale:' + case_id)
            mandatory_reasons.append('case_native_input_binding_missing_or_stale:' + case_id)
            continue
        loaded = {}
        for kind in ('native_result', 'ordered_rows', 'typed_input'):
            relative, expected = witness.get(kind + '_file'), witness.get(kind + '_sha256')
            p = root / relative if isinstance(relative, str) else None
            if p is None or not p.resolve().is_relative_to(root.resolve()) or not p.is_file() or sha(p) != expected:
                reasons.append('native_evidence_file_missing_or_stale:' + case_id + ':' + kind)
                mandatory_reasons.append('native_evidence_file_missing_or_stale:' + case_id + ':' + kind)
            else:
                try:
                    loaded[kind] = read_json(p)
                except (OSError, ValueError, EOFError):
                    reasons.append('native_evidence_file_unreadable:' + case_id + ':' + kind)
                    mandatory_reasons.append('native_evidence_file_unreadable:' + case_id + ':' + kind)
        native = loaded.get('native_result', {})
        if not isinstance(native, dict):
            native = {}
            reasons.append('native_result_object_missing:' + case_id)
            mandatory_reasons.append('native_result_object_missing:' + case_id)
        if native.get('input_sha256') != witness.get('result_input_sha256') or native.get('implementation_sha256') != manifest.get('current_small_core_sha256'):
            reasons.append('native_result_input_or_core_identity_mismatch:' + case_id)
            mandatory_reasons.append('native_result_input_or_core_identity_mismatch:' + case_id)
        raw_input = read_json(path)
        normalized_input = deepcopy(raw_input)
        for surface in normalized_input['surfaces']:
            surface.setdefault('nodal_conductance', None)
        if loaded.get('typed_input') != normalized_input:
            reasons.append('native_typed_input_not_prescribed_transcription:' + case_id)
            mandatory_reasons.append('native_typed_input_not_prescribed_transcription:' + case_id)
        typed_path = root / witness['typed_input_file'] if isinstance(witness.get('typed_input_file'), str) else None
        bound_input_hash = hashlib.sha256(typed_path.read_bytes() + b'conservative_binary64').hexdigest() if 'typed_input' in loaded else None
        if native.get('arithmetic_policy') != 'conservative_binary64' or native.get('input_sha256') != bound_input_hash:
            reasons.append('native_result_not_bound_to_exact_typed_input_and_policy:' + case_id)
            mandatory_reasons.append('native_result_not_bound_to_exact_typed_input_and_policy:' + case_id)
        row = inspect_case(case, raw_input, native, loaded.get('ordered_rows'), targets)
        results.append(row)
        reasons.extend(case_id + ':' + reason for reason in row['reasons'])
        mandatory_reasons.extend(case_id + ':' + reason for reason in row['mandatory_reasons'])
    original_path = root / manifest['original_report'] if isinstance(manifest.get('original_report'), str) else None
    original_verified = original_path is not None and original_path.resolve().is_relative_to(root.resolve()) and original_path.is_file() and sha(original_path) == manifest.get('original_report_sha256')
    if not original_verified:
        reasons.append('optional_original_comparison_report_missing_or_stale')
    else:
        try:
            original = read_json(original_path)
            original_cases = {c['id']: c for c in original['hourly_verification_suite']['cases']}
            for case_id, case in by_id.items():
                if case.get('comparisons') != original_cases.get(case_id, {}).get('comparisons'):
                    reasons.append('optional_original_comparison_rows_changed:' + str(case_id))
        except (ValueError, OSError, KeyError, TypeError):
            original_verified = False
            reasons.append('optional_original_comparison_report_unreadable')
    ledger = [dict(r, case=c.get('id')) for c in cases if isinstance(c, dict) and isinstance(c.get('comparisons'), list) for r in c['comparisons'] if isinstance(r, dict)]
    try:
        ledger_digest = digest(ledger)
    except (ValueError, TypeError):
        ledger_digest = None
        reasons.append('optional_ledger_not_canonical_finite_JSON')
    optional = dict(comparisons=len(ledger), within_printed_precision=sum(r.get('within_printed_precision') is True for r in ledger),
        outside_printed_precision=sum(r.get('within_printed_precision') is False for r in ledger),
        raw_ledger_sha256=ledger_digest, raw_ledger=ledger if ledger_digest is not None else None, tolerance_is_normative=False,
        zero_discrepancies_required=False, original_numeric_ledger_source_verified=original_verified,
        raw_comparisons_untouched=not any(r.startswith('optional_original_comparison_') for r in reasons))
    disclosure = alternative_disclosure(method_disclosure, optional['raw_ledger_sha256'], root=root)
    return dict(version=VERSION, mandatory_execution_reporting_verified=not mandatory_reasons,
        mandatory_missing=mandatory_reasons, complete_readonly_evidence_integrity_verified=not reasons,
        reasons=reasons, primary_sources=checked_sources, cases=results,
        actual_case_hours_checked=sum(r['actual_annual_rows_checked'] for r in results),
        required_outputs=['monthly_and_annual_sensible_HC', 'monthly_mean_operative_temperature',
            'January04_hourly_HC_and_operative_temperature', 'July27_hourly_HC_and_operative_temperature'],
        optional_printed_target_comparison=optional, alternative_reporting_disclosure=disclosure,
        engineering_series_witness_requirement_is_not_a_normative_publication_requirement=True,
        source_input_uncertainty_not_erased=isinstance(suite, dict) and suite.get('source_input_uncertainty_preserved') is True,
        alternative_algorithm_accepted=False, whole_czech_method_verified=False,
        national_choices_verified=False, can_issue=False)
