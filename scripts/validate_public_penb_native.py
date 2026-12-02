"""Audit real native hourly exports without treating vendor totals as truth.

The public Hlusickova comparison deliberately distinguishes an independently
calculated component from a conditional replay using vendor boundary series.
Neither kind of comparison accepts the six unresolved ISO validation cases or
authorizes issuance of a PENB. Export schemas, units and all 8760 hours are
checked before any comparison; missing data is never silently replaced by 0.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_climate, penb_lighting, penb_profiles
from backend.penb_normative import Basis


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def read_export(path):
    from openpyxl import load_workbook
    workbook = load_workbook(path, read_only=True, data_only=True)
    result = {}
    try:
        for sheet in workbook:
            rows = list(sheet.values)
            if len(rows) != 8763:
                raise ValueError(f'{sheet.title}: expected 3 header + 8760 data rows')
            labels, fields, units = rows[:3]
            if fields[0] != 'Yhour' or len(set(fields)) != len(fields):
                raise ValueError(f'{sheet.title}: ambiguous hourly schema')
            columns = {}
            for col, (field, unit, label) in enumerate(zip(fields, units, labels)):
                if not isinstance(field, str) or not field:
                    raise ValueError(f'{sheet.title}: missing field identifier')
                values = [row[col] for row in rows[3:]]
                if col == 0:
                    if values != list(range(1, 8761)):
                        raise ValueError(f'{sheet.title}: duplicate, missing or reordered hours')
                elif unit != '-' and any(v is not None and
                        (not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v)) for v in values):
                    raise ValueError(f'{sheet.title}.{field}: non-finite or non-numeric value')
                columns[field] = dict(unit=unit, label=label, values=values)
            result[sheet.title] = columns
    finally:
        workbook.close()
    return result


def series(data, sheet, field, unit):
    column = data[sheet][field]
    if column['unit'] != unit or any(v is None for v in column['values']):
        raise ValueError(f'{sheet}.{field}: incomplete values or unexpected unit, expected {unit}')
    return column['values']


def comparison(name, calculated, exported, unit, criterion):
    if len(calculated) != 8760 or len(exported) != 8760:
        raise ValueError('All comparisons must cover exactly 8760 hours')
    differences = [a-b for a, b in zip(calculated, exported)]
    worst = max(range(8760), key=lambda n: abs(differences[n]))
    return dict(id=name, unit=unit, hours=8760, criterion=criterion,
        maximum_absolute_difference=max(abs(d) for d in differences),
        first_maximum_hour=worst+1, difference_sum=math.fsum(differences),
        independently_calculated_sum=math.fsum(calculated), exported_sum=math.fsum(exported),
        passed=max(abs(d) for d in differences) <= criterion,
        criterion_is_software_replay_precision_not_normative_tolerance=True)


def lighting_component(profile, basis, area=163.64, reference=False, *, reference_occupancy_control=1.):
    """Explicit native input contract, not a fit to annual lighting output.

    E_m already contains the MPO area/usage fraction. F_Oc is a control
    parameter, not the hourly occupancy factor F_O. The current component
    implements the standard piecewise equation for F_O from absence F_A.
    Daylight F_D=1 is an explicit boundary of this actual diagnostic scenario.
    """
    parameters = penb_lighting.Parameters(source_basis=basis,
        specific_power_w_m2_lx=.032 if reference else .027,
        light_source_factor=1.7 if reference else .9,
        maintenance_factor=1 if reference else .8,
        constant_illuminance_factor=1 if reference else .9,
        occupancy_control_factor=reference_occupancy_control if reference else .95,
        occupancy_dependency='standard_piecewise', daylight_method='declared_factors',
        controls_standby_power_w=0, emergency_charging_power_w=0)
    design = profile['design_occupancy_m2_unit']
    hours = []
    for h in profile['hours']:
        density = h['occupancy_m2_person']
        absence = 1-design/density if density else 1.
        hours.append(penb_lighting.Hour(
            required_illuminance_lx=(h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0),
            absence_factor=absence, daylight_dependency_factor=1,
            daylight_time_fraction=0))
    return penb_lighting.calculate(penb_lighting.Request(parameters=parameters,
        floor_area_m2=area, lighting_heat_fraction=.8,
        required_lux_includes_usage_and_area_factor_confirmed=True, hours=hours))


def audit(export, output):
    output.mkdir(parents=True, exist_ok=False)
    data = read_export(export)
    profile = penb_profiles.expand('Obyt2')
    weather = penb_climate.hourly()
    basis = Basis(title='Explicit public-house native input contract, no energy output operands',
        edition='2026-10-23', sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        locator='MPO 11/2022 RD profile; recorded LED controls and area 163.64m2')
    lighting = lighting_component(profile, basis)
    checks = [comparison('lighting.electricity', [h['total_wh'] for h in lighting['hourly']],
        series(data, 'Z1-L1', 'Qel_item', 'W'), 'W', 1e-8)]
    for field, coefficient in [('Phi_int_A_t', 'equipment_w_m2'), ('Phi_int_Oc_t', 'people_sensible_w_m2')]:
        checks.append(comparison(field, [163.64*h[coefficient] for h in profile['hours']],
            series(data, 'Z1', field, 'W'), 'W', 1e-8))
    checks.append(comparison('lighting.heat', [h['internal_heat_wh'] for h in lighting['hourly']],
        series(data, 'Z1', 'Phi_int_L_t', 'W'), 'W', 1e-8))
    # This control uses the documented uniform 58m3 annual draw scenario.
    # The native UI rounds q_dis to two decimals; report its rounding rather
    # than subtracting or fitting the original PENB annual consumption.
    useful = 58*1000*4180*50/3600/8760
    loss = (58*1000*4180*50/3600)*(1/.766-1)/8760
    expected_dhw = [useful]*8760
    checks.append(comparison('dhw.useful_heat', expected_dhw,
        series(data, 'TV1', 'Qw_nd', 'W'), 'W', 1e-8))
    dhw_dis = series(data, 'TVsys1', 'Qw_dis', 'W')
    checks.append(comparison('dhw.equivalent_distribution', [loss]*8760, dhw_dis, 'W', .001))
    # Component input audit is deliberately distinct from solver accuracy.
    solar = series(data, 'Z1', 'Phi_sol_ztc_t', 'W')
    fan_sheets = [name for name in data if name.startswith('VZT')]
    findings = []
    if not any(solar) and any(h['global_horizontal_w_m2'] > 0 for h in weather):
        findings.append(dict(id='zero_solar_with_transparent_windows', severity='error',
            reason='Zero transmitted solar energy despite nonzero weather irradiation and declared g>0 windows.',
            resolution='Check global solar calculation method, diffuse source and per-window optical/shading inputs before accepting a comparison.'))
    if not fan_sheets:
        findings.append(dict(id='ventilation_electricity_not_in_hourly_export', severity='information',
            reason='This exporter does not include a VZT electrical sheet; its absence does not prove zero fan consumption.',
            resolution='Check the separate native protocol G.c and intermediate electrical balance; use its stated printing resolution for annual comparison.'))
    heat = series(data, 'Z1', 'Phi_HC_ld_un_ztc_t', 'W')
    report = dict(schema='public-native-component-audit-1',
        export_sha256=hashlib.sha256(export.read_bytes()).hexdigest(), export_filename=export.name,
        native_calculation_id=re.search(r'_(\d+)(?: \(\d+\))?$', export.stem).group(1), hours=8760,
        checks=checks, passed=sum(c['passed'] for c in checks), total=len(checks), findings=findings,
        native_heating_need_kwh=math.fsum(max(0, h) for h in heat)/1000,
        native_transmitted_solar_kwh=math.fsum(solar)/1000,
        native_lighting_kwh=lighting['total_kwh'], fan_sheet_names=fan_sheets,
        full_identical_input_contract_proven=False, full_thermal_comparison_accepted=False,
        normative_six_case_suite_accepted=False, can_issue=False,
        limitation='Component replay only; not acceptance of actual/reference whole-building, systems or a legally valid PENB.')
    dump(output/'audit.json', report)
    print(json.dumps({k:report[k] for k in ['hours','passed','total','native_heating_need_kwh','native_transmitted_solar_kwh','can_issue']}))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--export', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    audit(args.export.resolve(), args.output.resolve())
