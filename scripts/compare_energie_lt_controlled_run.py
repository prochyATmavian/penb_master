"""Compare a preserved current Energie LT run without fitting our solver.

The input block is audited before any output comparison; regenerated profiles
are reported as changes and prevent treating the run as an identical whole PENB.
"""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def blocks(path):
    records = list(csv.reader(path.read_text(encoding='cp1250').splitlines(), delimiter=';'))
    starts = [i for i, row in enumerate(records) if row and row[0] == 'Hour']
    if len(starts) != 3:
        raise ValueError('Expected original input and actual/reference output blocks')
    result = []
    for start, end in zip(starts, starts[1:] + [len(records)]):
        header = records[start]
        rows = [r for r in records[start + 1:end] if r and r[0].isdigit()]
        if [r[0] for r in rows] != [str(i) for i in range(1, 8761)]:
            raise ValueError('Incomplete or nonchronological native hourly export')
        # The current vendor input block has three undocumented extra fields;
        # preserve and compare them rather than silently discard their values.
        widths = {len(r) for r in rows}
        if len(widths) != 1 or next(iter(widths)) < 67 and start == starts[0]:
            raise ValueError('Native row/header shape differs')
        header = header[:len(rows[0])]
        header += ['[unlabelled native field ' + str(i) + ']'
                   for i in range(len(header), len(rows[0]))]
        result.append((header, rows))
    return result


def number(value):
    return float(value.replace(',', '.'))


def input_shape(path):
    records = list(csv.reader(path.read_text(encoding='cp1250').splitlines(), delimiter=';'))
    start = next(i for i, row in enumerate(records) if row and row[0] == 'Hour')
    width = len(records[start + 1])
    return dict(declared_header_columns=len(records[start]), numeric_record_columns=width,
                declared_fields_without_record_value=records[start][width:],
                original_csv_preserved=True)


def values(block, title):
    header, rows = block
    if header.count(title) != 1:
        raise ValueError('Expected unique native output column: ' + title)
    index = header.index(title)
    return np.array([number(r[index]) for r in rows])


def compare(original, controlled, our_results, output):
    old, new = blocks(original), blocks(controlled)
    if any(a[0] != b[0] for a, b in zip(old[1:], new[1:])):
        raise ValueError('Native export schema changed')
    # Exactly one observed label change in the first 67 mapped input fields;
    # the following extra columns remain uninterpreted and audited by index.
    aliases = {'Natural ventilation: total air flow in [m3/h]':
               'Natural ventilation: total air flow [m3/h]'}
    if len(old[0][0]) != len(new[0][0]) or any(
            a != aliases.get(b, b) for a, b in zip(old[0][0][:67], new[0][0][:67])):
        raise ValueError('Mapped input schema changed')
    schema_changes = [dict(index=i, original=a, controlled=b)
                      for i, (a, b) in enumerate(zip(old[0][0], new[0][0])) if a != b]
    changed = []
    for index, title in enumerate(old[0][0]):
        cells_a = [r[index] for r in old[0][1]]
        cells_b = [r[index] for r in new[0][1]]
        if all(x == '' for x in cells_a + cells_b):
            continue
        if any(x == '' for x in cells_a + cells_b):
            raise ValueError('Missing native value cannot be interpreted as zero: ' + title)
        a = np.array([number(v) for v in cells_a])
        b = np.array([number(v) for v in cells_b])
        diff = np.flatnonzero(a != b)
        if diff.size:
            changed.append(dict(index=index, column=title, differing_hours=int(diff.size),
                first_differing_hours=(diff[:12] + 1).tolist(),
                maximum_absolute_difference=float(abs(a - b).max()),
                original_first_changed=float(a[diff[0]]), controlled_first_changed=float(b[diff[0]])))
    cases = []
    metric = 'Energy need for heating [Wh]'
    for label, before, after in zip(['actual', 'reference'], old[1:], new[1:]):
        a, b = values(before, metric), values(after, metric)
        row = dict(case=label, original_heating_need_kwh=float(a.sum() / 1000),
            controlled_heating_need_kwh=float(b.sum() / 1000),
            controlled_minus_original_kwh=float((b - a).sum() / 1000),
            maximum_native_hourly_change_wh=float(abs(b - a).max()),
            changed_native_heating_hours=int(np.sum(a != b)), own_comparisons=[])
        for method in ['external_58', 'capacitive_coupled']:
            path = our_results / (method + '-' + label + '-result.json.gz')
            if not path.exists():
                continue
            our = json.loads(gzip.decompress(path.read_bytes()))
            q = np.array([h['zones']['RD']['power_w'] for h in our['thermal']['hourly']])
            error = abs(q - b)
            row['own_comparisons'].append(dict(attic_method=method, own_result_sha256=sha(path),
                our_heating_need_kwh=float(q.sum() / 1000),
                our_minus_controlled_kwh=float((q - b).sum() / 1000),
                our_minus_controlled_percent=float(100 * (q - b).sum() / b.sum()),
                maximum_hourly_difference_wh=float(error.max()),
                matching_printed_precision_hours=int(np.sum(error <= .0005)),
                source_precision_is_normative_tolerance=False, whole_building_accepted=False))
        cases.append(row)
    report = dict(scope='Controlled native n50=0 run; hourly profiles compared before outputs',
        original_csv_sha256=sha(original), controlled_csv_sha256=sha(controlled),
        input_export_column_count=len(old[0][0]),
        input_export_shapes=dict(original=input_shape(original), controlled=input_shape(controlled)),
        input_schema_changes=schema_changes,
        native_extra_fields_interpretation_verified=False,
        original_inputs_modified=False, input_profile_changes=changed,
        input_profiles_identical=not changed,
        same_whole_building_input=False, expected_targets_modified=False,
        calibration_performed=False, whole_buildings_accepted=0, can_issue=False, cases=cases)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--original', type=Path, required=True)
    parser.add_argument('--controlled', type=Path, required=True)
    parser.add_argument('--our-results', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    compare(args.original, args.controlled, args.our_results, args.output)
