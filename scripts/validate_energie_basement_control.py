"""Check the consumed native basement inputs before accepting its U-only result.

The first real BG27 run had thickness/depth reversed and is retained as a
negative control. An inherited PENB PDF or an input-only CSV is not evidence
of a new annual calculation.
"""
import gzip
import hashlib
import json
import re
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_ground_basement as ground

B = ROOT / 'artifacts/penb-basement-three-way-2026-10-23'


def number(text, label):
    rows = [line for line in text.splitlines() if label in line]
    if len(rows) != 1:
        raise ValueError('Expected one native label: ' + label)
    value = rows[0].split(label, 1)[1].split('\\tab', 1)[-1]
    match = re.search(r'-?\d+(?:,\d+)?', value)
    if not match:
        raise ValueError('Missing native numeric value: ' + label)
    return float(match[0].replace(',', '.'))


def printed(value, digits):
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def check(text, case):
    calculated = ground.calculate(case)
    floor, wall = ground.element(case, 'floor'), ground.element(case, 'wall')
    definitions = [
        ('floor_area', 'Plocha podlahy mezi zónou a zeminou:', case.area_m2, 2),
        ('perimeter', 'Exponovaný obvod této podlahy:', case.exposed_perimeter_m, 2),
        ('conductivity', 'Tepelná vodivost zeminy:', case.ground_conductivity_w_mk, 2),
        ('wall_thickness', 'Tloušťka suterénní stěny:', case.wall_thickness_m, 2),
        ('basement_depth', 'Hloubka podlahy suterénu pod terénem:', case.basement_depth_m, 2),
        ('wall_area', 'Plocha suterénní stěny:', case.exposed_perimeter_m*case.basement_depth_m, 2),
        ('physical_floor_R', 'Tepelný odpor podlahy suterénu:', case.floor_resistance_m2k_w, 2),
        ('physical_wall_R', 'Tepelný odpor suterénní stěny:', case.wall_resistance_m2k_w, 2),
        ('ground_floor_U', 'Souč.prostupu tepla podlahy suterénu Ubf:', calculated['basement_floor_u_w_m2k'], 3),
        ('ground_wall_U', 'Souč.prostupu tepla suterénní stěny Ubw:', calculated['basement_wall_u_w_m2k'], 3),
        ('steady_H', 'Ustálený měrný tok zeminou Ht,g:', calculated['steady_coefficient_w_k'], 3),
        ('floor_virtual_R', 'Tepelný odpor virtuální vrstvy zeminy - podlaha:', floor['virtual_layer_resistance_m2k_w'], 2),
        ('wall_virtual_R', 'Tepelný odpor virtuální vrstvy zeminy - sut. stěna:', wall['virtual_layer_resistance_m2k_w'], 2),
    ]
    return [dict(id=key, native=number(text, label), ours=value, printed_digits=digits,
        passed=printed(number(text, label), digits) == printed(value, digits))
        for key, label, value, digits in definitions]


def main():
    model = json.loads(gzip.decompress((B/'two-surface-control/input.json.gz').read_bytes()))
    case = ground.Basement.model_validate(model['zones'][0]['ground'])
    old = B/'energie-bg27-native/BG27.out'
    current = B/'energie-bg27-corrected-native/BG27.out'
    rejected = check(old.read_bytes().decode('cp1250'), case)
    checks = check(current.read_bytes().decode('cp1250'), case)
    if any(next(c for c in rejected if c['id'] == key)['passed'] for key in ['wall_thickness', 'basement_depth']):
        raise ValueError('Known erroneous input mapping was not rejected')
    if not all(c['passed'] for c in checks):
        raise ValueError('Corrected native comparison failed: ' + str([c for c in checks if not c['passed']]))
    monthly_input = json.loads(gzip.decompress((B/'monthly-boundary-probes/actual_monthly_means_physical_R-input.json.gz').read_bytes()))
    monthly_case = ground.Basement.model_validate(monthly_input['zones'][0]['ground'])
    ranges = []
    for role, label in [('floor', 'Teplota virtuální vrstvy zeminy - podlaha suterénu:'),
                        ('wall', 'Teplota virtuální vrstvy zeminy - suter. stěna:')]:
        line = next(line for line in current.read_bytes().decode('cp1250').splitlines() if label in line)
        tail = line.split(label, 1)[1].split('\\tab', 1)[-1]
        match = re.search(r'od\s+(-?\d+,\d+)\s+do\s+(-?\d+,\d+)', tail)
        if not match:
            raise ValueError('Missing native virtual temperature range')
        native_range = [float(v.replace(',', '.')) for v in match.groups()]
        ours = [m['virtual_temperature_c'] for m in ground.element(monthly_case, role)['monthly']]
        own_range = [min(ours), max(ours)]
        ranges.append(dict(role=role, native_range_c=native_range, own_range_c=own_range,
            equal_at_printed_precision=all(printed(a, 1)==printed(b, 1) for a,b in zip(native_range,own_range)),
            complete_dynamic_input_equivalence_proven=False,
            scope='Range only, not twelve independently matched monthly temperatures; soil capacity and temperature statistics still need native confirmation.'))
    report = dict(scope='Native U-only component verification; no annual building/PENB acceptance',
        checks=checks, checks_passed=len(checks), rejected_input_mapping_checks=rejected,
        wrong_geometry_run_rejected=True, native_protocol_sha256=hashlib.sha256(current.read_bytes()).hexdigest(),
        rejected_protocol_sha256=hashlib.sha256(old.read_bytes()).hexdigest(),
        virtual_temperature_ranges=ranges,
        inherited_pdf_used=False, native_annual_result_present=False,
        complete_hidden_hourly_input_equivalence_proven=False,
        complete_unsigned_penb=False, can_issue=False)
    path=B/'energie-bg27-corrected-native/verification.json'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print(json.dumps(dict(checks_passed=len(checks), native_steady_H=number(current.read_bytes().decode('cp1250'), 'Ustálený měrný tok zeminou Ht,g:'), can_issue=False)))


if __name__ == '__main__':
    main()
