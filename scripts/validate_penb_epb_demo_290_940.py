"""Replay the archived EPB 2.90 case 940 using its cached effective inputs."""

import gzip
import hashlib
import json
import math
from pathlib import Path
import sys

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_hourly, penb_input_equivalence

ARCHIVE_URL = ('https://web.archive.org/web/20230303220746id_/https://epb.center/media/documents/'
               'Demo_XLS_on_ISO_52016-1_2023-01-19.zip')
ARCHIVE_SHA = 'df634ed96cf158190013a41750e796cf356a9b780700eacbb84217f74dfb011d'
MEMBER = 'Demo_ISO_52016-1_v2.9_BEST940_2023-01-19.xlsm'
WORKBOOK = ROOT / 'validation/penb/epb-demo-2.90-2023-01-19' / MEMBER
WORKBOOK_SHA = 'dcb164070f25e469d048e33011550b9e715c226c4d1b6b913c8d6de13904a690'
ISO = ROOT / 'validation/penb/iso52016-current-2026-10-26'
FIELDS = ('power_w', 'operative_temperature_c', 'air_temperature_c', 'radiant_temperature_c')
WARMUP_HOURS = 744
JAN04 = 3 * 24


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'Missing or invalid workbook numeric cache: {value!r}')
    return float(value)


def rows(workbook, sheet, first, last, width):
    return workbook[sheet].iter_rows(min_row=first, max_row=last, max_col=width, values_only=True)


def read_source(iso_case):
    if hashlib.sha256(WORKBOOK.read_bytes()).hexdigest() != WORKBOOK_SHA:
        raise ValueError('The archived workbook does not match the verified original.')
    workbook = openpyxl.load_workbook(WORKBOOK, read_only=True, data_only=True, keep_links=False)
    try:
        return read_cached_case(workbook, iso_case)
    finally:
        workbook.close()


def read_cached_case(workbook, iso_case):
    fixed = list(rows(workbook, 'Input_0', 1, 82, 11))
    source = dict(title='EPB Center, BESTEST 940, archived workbook',
                  edition='2.90 / 2023-01-19', locator=f'{MEMBER}!Input_0; Input_t; Output_t; ClimDat_t',
                  sha256=WORKBOOK_SHA)
    case = dict(iso_case, name='EPB Center 2.90 BESTEST 940', source_basis=source)
    fixed_cells = dict(floor_area_m2=12, air_furniture_capacity_j_m2k=13, air_capacity_wh_m3k=8,
                       internal_convective_fraction=14, solar_convective_fraction=15,
                       heating_convective_fraction=16, cooling_convective_fraction=17,
                       heating_capacity_w=18, cooling_capacity_w=19, thermal_bridges_w_k=21,
                       sky_temperature_difference_k=6)
    case.update({field: number(fixed[row - 1][3]) for field, row in fixed_cells.items()})
    surfaces = []
    for column, original in enumerate(iso_case['surfaces'], 4):
        face = dict(original)
        if fixed[29][column] != ('W' if face['kind'] == 'window' else 'OP'):
            raise ValueError('Unexpected workbook surface type or order.')
        fields = dict(area_m2=35, resistance_m2k_w=66, capacity_j_m2k=34, solar_absorptance=36,
                      window_solar_transmittance=81, hci_w_m2k=40, hri_w_m2k=41,
                      hce_w_m2k=42, hre_w_m2k=43, sky_view=44)
        face.update({field: number(fixed[row - 1][column]) for field, row in fields.items()})
        nodes = int(number(fixed[81][column]))
        if face['kind'] == 'opaque':
            face['mass_class'] = fixed[30][column]
            face['nodal_conductance'] = dict(
                conductances_w_m2k=[number(fixed[row - 1][column]) for row in range(67, 66 + nodes)],
                source_basis=dict(source, locator=f'{MEMBER}!Input_0 rows 67–70'))
        capacities, conductances = penb_hourly._nodes(penb_hourly.HourlySurface.model_validate(face))
        for node, capacity in enumerate(capacities):
            if not math.isclose(capacity, number(fixed[70 + node][column]), abs_tol=1e-12):
                raise ValueError('Workbook nodal capacity is not representable by the selected mass class.')
        for link, conductance in enumerate(conductances):
            if not math.isclose(conductance, number(fixed[66 + link][column]), abs_tol=1e-12):
                raise ValueError('Workbook conductance is not represented by the local case.')
        surfaces.append(face)
    case['surfaces'] = surfaces
    if surfaces[0]['id'] != 'floor' or surfaces[0]['solar_absorptance'] != 0:
        raise ValueError('The archived floor needs its documented zero solar absorption.')
    effective, expected = [], []
    hourly_rows = zip(
        rows(workbook, 'Input_t', 7, 9510, 21),
        rows(workbook, 'ClimDat_t', 21, 9524, 13),
        rows(workbook, 'Output_t', 7, 9510, 33),
        iso_case['hours'], strict=True)
    for step, (profile, climate, output, original) in enumerate(hourly_rows, 1):
        if ((profile[0], profile[2], profile[5]) != (step, output[1], output[4])
                or output[0] != step or output[28] != 1 or climate[12] != profile[19]
                or (output[1], output[4]) != (original['month'], original['hour_ending'])):
            raise ValueError(f'Input/output timeline or supply boundary mismatch at step {step}.')
        airflow = number(profile[16])
        gains = number(profile[20])
        if not math.isclose(airflow * case['air_capacity_wh_m3k'], number(output[5]), abs_tol=1e-9) or gains != output[6]:
            raise ValueError(f'Effective airflow or heat gain differs at step {step}.')
        solar = {}
        for index, face in enumerate(surfaces):
            # Use the effective incident series. The bottom face has zero
            # absorption and transmittance, so zero is equivalent here.
            incident = 0. if face['id'] == 'floor' else number(output[7 + index])
            plane = face['solar_plane']
            if solar.setdefault(plane, incident) != incident:
                raise ValueError(f'Faces assigned to one solar plane disagree at step {step}.')
        effective.append(dict(month=output[1], hour_ending=output[4], temperature_c=number(climate[12]),
                              airflow_m3_h=airflow, internal_gains_w=gains, irradiation_w_m2=solar,
                              heating_setpoint_c=number(profile[13]), cooling_setpoint_c=number(profile[14])))
        if step > WARMUP_HOURS:
            expected.append(dict(zip(FIELDS, (number(value) for value in output[29:33]), strict=True)))
    case['hours'] = effective
    monthly = [(number(row[25]), number(row[26])) for row in rows(workbook, 'Output_m', 9, 20, 27)]
    annual = next(rows(workbook, 'Output_m', 21, 21, 27))
    if len(expected) != 8760 or annual[2] != 8760:
        raise ValueError('Incomplete cached benchmark year.')
    for sign, column in ((1, 25), (-1, 26)):
        total = math.fsum(max(sign * row['power_w'], 0.) / 1000 for row in expected)
        if not math.isclose(total, number(annual[column]), abs_tol=1e-8):
            raise ValueError('Hourly power does not close to the workbook annual value.')
    return case, expected, monthly, (number(annual[25]), number(annual[26]))


def solve(case):
    return penb_hourly.calculate(penb_hourly.HourlyZone.model_validate(case))


def summary(result):
    hours = result['hourly']
    return dict(heating_kwh=result['annual_heating_need_kwh'], cooling_kwh=result['annual_cooling_need_kwh'],
                jan04_hour_06_w=hours[JAN04 + 5]['power_w'], jan04_hour_07_w=hours[JAN04 + 6]['power_w'],
                jan04_hour_08_w=hours[JAN04 + 7]['power_w'])


def materialize_opaque_links(case):
    """Compare effective conductances even when only one source lists them explicitly."""
    surfaces = []
    for face in case['surfaces']:
        if face['kind'] == 'opaque' and face.get('nodal_conductance') is None:
            _, links = penb_hourly._nodes(penb_hourly.HourlySurface.model_validate(face))
            face = dict(face, nodal_conductance=dict(
                conductances_w_m2k=links.tolist(), source_basis=case['source_basis']))
        surfaces.append(face)
    return dict(case, surfaces=surfaces)


def run():
    manifest = json.loads((ISO / 'source.json').read_text())
    case_info = next(case for case in manifest['cases'] if case['id'] == '940')
    iso_bytes = (ISO / case_info['input_file']).read_bytes()
    if hashlib.sha256(iso_bytes).hexdigest() != case_info['input_sha256']:
        raise ValueError('The ISO benchmark input differs from its manifest.')
    iso_case = json.loads(gzip.decompress(iso_bytes))
    target_bytes = (ISO / manifest['targets_file']).read_bytes()
    if hashlib.sha256(target_bytes).hexdigest() != manifest['targets_sha256']:
        raise ValueError('The ISO benchmark tables differ from their manifest.')
    printed = json.loads(target_bytes)
    iso_index = printed['controlled_cases'].index('940')
    epb_case, expected, monthly, annual = read_source(iso_case)
    epb = solve(epb_case)
    iso_result = solve(iso_case)
    results = dict(iso_input=summary(iso_result), epb_290_inputs=summary(epb))
    for label, change in {
        'floor_only': dict(surfaces=[epb_case['surfaces'][0], *iso_case['surfaces'][1:]]),
        'window_only': dict(surfaces=[*iso_case['surfaces'][:2], epb_case['surfaces'][2], *iso_case['surfaces'][3:]]),
        'outdoor_temperature_and_radiation': dict(hours=[
            dict(a, temperature_c=b['temperature_c'], irradiation_w_m2=b['irradiation_w_m2'])
            for a, b in zip(iso_case['hours'], epb_case['hours'], strict=True)]),
        'heating_and_cooling_schedule': dict(hours=[
            dict(a, heating_setpoint_c=b['heating_setpoint_c'], cooling_setpoint_c=b['cooling_setpoint_c'])
            for a, b in zip(iso_case['hours'], epb_case['hours'], strict=True)]),
    }.items():
        results[label] = summary(solve(dict(iso_case, **change)))
    replay_errors = {metric: max(abs(a[metric] - b[metric]) for a, b in
                                zip(epb['hourly'], expected, strict=True)) for metric in FIELDS}
    jan04 = [
        dict(hour_ending=n + 1, iso_input_w=iso_result['hourly'][JAN04 + n]['power_w'],
             published_iso_w=row[iso_index], cached_epb_w=expected[JAN04 + n]['power_w'],
             epb_replay_w=epb['hourly'][JAN04 + n]['power_w'])
        for n, row in enumerate(printed['january4_power_w_rows'])
    ]
    if len(jan04) != 24:
        raise ValueError('Expected 24 published comparison hours for January 4.')
    return dict(source=dict(url=ARCHIVE_URL, archive_sha256=ARCHIVE_SHA,
                            workbook=str(WORKBOOK.relative_to(ROOT)), sha256=WORKBOOK_SHA),
                evaluated_hours=8760, input_audit=penb_input_equivalence.compare(
                    materialize_opaque_links(iso_case), epb_case),
                published_iso=dict(heating_kwh=printed['annual_heating_kwh'][iso_index],
                                   cooling_kwh=printed['annual_cooling_kwh'][iso_index]),
                cached_epb=dict(heating_kwh=annual[0], cooling_kwh=annual[1],
                                jan04_hour_06_w=expected[JAN04 + 5]['power_w'],
                                jan04_hour_08_w=expected[JAN04 + 7]['power_w']),
                replay_max_hourly_absolute_error=replay_errors,
                replay_max_monthly_absolute_error_kwh=max(
                    abs(actual[key] - reference) for actual, exp in zip(epb['monthly'], monthly, strict=True)
                    for key, reference in zip(('heating_need_kwh', 'cooling_need_kwh'), exp, strict=True)),
                january_04=jan04, results=results, local_diagnostic_only=True)


if __name__ == '__main__':
    print(json.dumps(run(), ensure_ascii=False, indent=2, allow_nan=False))
