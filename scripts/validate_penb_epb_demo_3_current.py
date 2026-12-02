"""Re-read untouched EPB 3.00 originals and reproduce BEST600/BEST940 locally.

No Excel, formula evaluation, macro, external workbook link or downloaded code
is executed. Expected values come only from the publisher's numeric cache.
This confirms a publisher example; it never replaces ISO clause 7.2 targets.
Use with all BLAS thread limits set to one. Derived files remain local research
artifacts under the source's CC BY-NC-ND terms, outside plugin/web packaging.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import sys

import numpy as np
import openpyxl
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_research, penb_hourly

SOURCE = ROOT / 'validation/penb/epb-demo-3.00-2026-02-16'
ORIGINALS = SOURCE / 'selected-originals'
OLD = ROOT / 'validation/penb/epb-2026'
GUIDE = 'Application-Guide-XLS-52016-1_v.3.00_2026-02-16.pdf'
BUNDLE = 'Demo_XLS_on_ISO_52016-1_v3.00_2026-02-16.zip'
SOURCE_URL = 'https://epb.center/document/demo-en-iso-52016-1/'
BUNDLE_SHA = '53563bf1fe4b5dbf9cff59768532ff6edafd49598361d994f859e41a1d2edb8e'
GUIDE_SHA = 'b342251dceee3e351509776740c5bf41541a5996b20135984a706040235dae82'
CLIMATE_MEMBER = 'Climatic data files/Demo_ISO_52010-1_Output_DRYCOLD_TMY_2019-11-19_8_planes.xlsx'
FIELDS = ('power_w', 'operative_temperature_c', 'air_temperature_c', 'radiant_temperature_c')


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def save_gz(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode(), mtime=0))


def rows(workbook, sheet, first, last, columns):
    return list(workbook[sheet].iter_rows(min_row=first, max_row=last, max_col=columns, values_only=True))


def number(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError('Missing/non-finite numeric cache; workbook was not recalculated: ' + repr(value))
    return float(value)


def tree_difference(left, right):
    if isinstance(left, dict) and isinstance(right, dict):
        if set(left) != set(right):
            return dict(equal=False, reason='dictionary keys differ')
        checks = [tree_difference(left[k], right[k]) for k in left]
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return dict(equal=False, reason='list lengths differ')
        checks = [tree_difference(a, b) for a, b in zip(left, right)]
    else:
        return dict(equal=left == right, differing_leaves=int(left != right))
    return dict(equal=all(c['equal'] for c in checks), differing_leaves=sum(c.get('differing_leaves', 1) for c in checks))


def verify_originals():
    inventory = json.loads((SOURCE / 'inventory.json').read_text())
    if sha(SOURCE / BUNDLE) != BUNDLE_SHA or sha(SOURCE / GUIDE) != GUIDE_SHA:
        raise ValueError('Official bundle/guide SHA256 mismatch')
    for record in inventory['selected_originals']:
        if sha(ROOT / record['path']) != record['sha256']:
            raise ValueError('Official member SHA256 mismatch: ' + record['path'])
    return inventory


def extract(name, external_climate):
    member = f'Demo calculated cases/DemoCalc_ISO_52016-1_v3.00_{name}_DRYCOLD_2026-02-16.xlsm'
    path = ORIGINALS / member
    w = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
    iz = rows(w, 'Input_z', 1, 84, 13)
    v = lambda row, col=4: iz[row - 1][col - 1]
    basis = dict(title=f'EPB Center ISO 52016-1 demo {name}', edition='3.00 / 2026-02-16', sha256=sha(path), locator=member)
    surfaces, networks = [], []
    for col in range(6, 13):
        letter = get_column_letter(col)
        subtype = v(30, col)
        if subtype not in ('OP', 'W'):
            raise ValueError('Only the source OP/W outdoor case is supported')
        surface = dict(id=str(v(29, col)), kind='window' if subtype == 'W' else 'opaque', boundary='outdoors',
            area_m2=number(v(33, col)), resistance_m2k_w=number(v(35, col)),
            capacity_j_m2k=0. if subtype == 'W' else number(v(36, col)), mass_class=v(37, col),
            solar_absorptance=number(v(38, col)), window_solar_transmittance=number(v(83, col)) if subtype == 'W' else 0.,
            solar_plane=v(41, col), hci_w_m2k=number(v(43, col)), hri_w_m2k=number(v(44, col)),
            hce_w_m2k=number(v(45, col)), hre_w_m2k=number(v(46, col)), sky_view=number(v(47, col)))
        if subtype == 'OP':
            surface['nodal_conductance'] = dict(conductances_w_m2k=[number(v(r, col)) for r in range(69, 73)],
                source_basis={**basis, 'locator': member + f'!Input_z!{letter}69:{letter}72'})
        nodes = 2 if subtype == 'W' else 5
        source_kappa = [number(v(r, col)) for r in range(73, 73 + nodes)]
        model = epb_research.Surface.model_validate(surface)
        kappa, links = penb_hourly._nodes(model)
        source_links = [number(v(r, col)) for r in range(69, 69 + nodes - 1)]
        networks.append(dict(surface_id=surface['id'], source_column=letter, nodes=nodes,
            source_raw_capacity_j_m2k=number(v(36, col)), modeled_capacity_j_m2k=surface['capacity_j_m2k'],
            source_node_capacities_j_m2k=source_kappa, source_conductances_w_m2k=source_links,
            maximum_capacity_mapping_difference_j_m2k=float(np.max(np.abs(kappa - source_kappa))),
            maximum_conductance_mapping_difference_w_m2k=float(np.max(np.abs(links - source_links)))))
        if networks[-1]['maximum_capacity_mapping_difference_j_m2k'] != 0 or networks[-1]['maximum_conductance_mapping_difference_w_m2k'] != 0:
            raise ValueError('Source nodal network is not exactly representable')
        surfaces.append(surface)
    climate = rows(w, 'ClimDat_t', 21, 9524, 36)
    profiles = rows(w, 'Input_t', 7, 9510, 21)
    output = rows(w, 'Output_t', 7, 9510, 33)
    input_p = rows(w, 'Input_p', 17, 9520, 29)
    heads = rows(w, 'ClimDat_t', 16, 16, 36)[0]
    # Match the existing eight-plane fixture as well as all five used planes.
    planes = {heads[c]: c for c in range(20, 36, 2)}
    if any(s['solar_plane'] not in planes for s in surfaces):
        raise ValueError('Source solar-plane label is missing')
    hours, cached_all = [], []
    profile_delta = dict(airflow_m3_h=0., internal_gains_w=0., heating_setpoint_c=0., cooling_setpoint_c=0.)
    climate_delta = 0.
    derived_airflow_delta = 0.
    for n, (c, p, out, raw) in enumerate(zip(climate, profiles, output, input_p)):
        if len(climate) != 9504 or number(p[0]) != n + 1 or number(out[0]) != n + 1 or number(out[28]) != 1:
            raise ValueError('Incomplete/non-contiguous cached calculation')
        # Input_p labels preconditioning -743..0, while the climate labels
        # those same December hours 8017..8760 in the preceding year.
        climate_annual_hour = raw[3] + (8760 if n < 744 else 0)
        if c[5] != p[2] or c[7] != p[5] or c[4] != climate_annual_hour:
            raise ValueError('Source hourly calendars are not aligned')
        hour = dict(month=int(c[5]), hour_ending=int(c[7]), temperature_c=number(c[12]),
            irradiation_w_m2={plane: number(c[index]) for plane, index in planes.items()},
            heating_setpoint_c=number(p[13]), cooling_setpoint_c=number(p[14]),
            airflow_m3_h=number(p[16]), internal_gains_w=number(p[20]))
        hours.append(hour)
        cached_all.append({key: number(out[29 + i]) for i, key in enumerate(FIELDS)})
        source_profile = dict(airflow_m3_h=number(raw[19]) * number(v(12)) * 3.6,
            internal_gains_w=sum(number(raw[index]) for index in (20, 21, 22)) * number(v(12)),
            heating_setpoint_c=number(raw[15]), cooling_setpoint_c=number(raw[16]))
        for key, val in source_profile.items():
            profile_delta[key] = max(profile_delta[key], abs(val - hour[key]))
        derived_airflow_delta = max(derived_airflow_delta, abs(number(p[15]) - number(p[16])))
        for index in (12, *planes.values()):
            climate_delta = max(climate_delta, abs(number(c[index]) - number(external_climate[n][index])))
    annual = cached_all[744:]
    om = rows(w, 'Output_m', 9, 21, 27)
    expected = dict(annual_heating_need_kwh=number(om[-1][25]), annual_cooling_need_kwh=number(om[-1][26]),
        monthly=[dict(month=i + 1, heating_need_kwh=number(row[25]), cooling_need_kwh=number(row[26])) for i, row in enumerate(om[:12])], hourly=annual)
    detail = rows(w, 'Output_details', 1, 66, 37)
    selected = []
    for rowno in (*range(10, 34), *range(43, 67)):
        r = detail[rowno - 1]
        annual_hour = int(number(r[1]))
        node_values = [number(vv) for vv in r[4:37]]
        cached = annual[annual_hour - 1]
        if node_values[0] != cached['air_temperature_c'] or number(r[3]) != hours[744 + annual_hour - 1]['temperature_c']:
            raise ValueError('Detailed cached node row does not map to hourly cache')
        selected.append(dict(annual_hour=annual_hour, source_row=rowno, source_label=r[2], nodes_c=node_values))
    case = dict(name=f'EPB {name} hourly', method='EPB-Center-3.00-research',
        scope='single_zone_sensible_with_slab_and_internal_mass', source_basis=basis,
        solar_data_policy='signed_published_reference', floor_area_m2=number(v(12)),
        air_furniture_capacity_j_m2k=number(v(13)), air_capacity_wh_m3k=number(v(8)),
        internal_convective_fraction=number(v(14)), solar_convective_fraction=number(v(15)),
        heating_convective_fraction=number(v(16)), cooling_convective_fraction=number(v(17)),
        heating_capacity_w=number(v(18)), cooling_capacity_w=abs(number(v(19))),
        thermal_bridges_w_k=number(v(21)), sky_temperature_difference_k=number(v(6)),
        initial_temperature_c=20., warmup_hours=744, surfaces=surfaces, hours=hours, ground=None)
    site_rows = rows(w, 'ClimDat_t', 11, 14, 2)
    site = dict(latitude=site_rows[0][1], longitude=site_rows[1][1], altitude_m=site_rows[2][1], timezone=site_rows[3][1])
    w.close()
    # Compare separate input workbook physical fields and profiles to operands
    # actually stored in the calculated workbook, not to the new solver result.
    inp_member = f'Input data files/Input_ISO_52016-1_v2.40_BESTEST{name[4:]}_2026-02-12.xlsx'
    source_input = openpyxl.load_workbook(ORIGINALS / inp_member, read_only=True, data_only=True, keep_links=False)
    raw_iz = rows(source_input, 'Input_z', 1, 48, 13)
    raw_ic = rows(source_input, 'Input_c', 7, 16, 8)
    construction_rows = {r[2]: (index + 7, r) for index, r in enumerate(raw_ic)}
    physical_differences, physical_cell_mapping = [], []
    zone_row_mapping = {29: 29, 30: 30, 32: 32, 33: 33, 41: 36, 43: 38, 44: 39, 45: 40, 46: 41, 47: 42}
    for col in range(6, 13):
        letter = get_column_letter(col)
        construction_row, construction = construction_rows[raw_iz[31][col - 1]]
        for row in (29, 30, 32, 33, 35, 36, 37, 38, 39, 41, 43, 44, 45, 46, 47):
            # Input schema 2.40 keeps R/kappa/class/alpha/g in Input_c;
            # calculated schema 3.00 expands them and shifts the film rows.
            if row in zone_row_mapping:
                input_row = zone_row_mapping[row]
                a = raw_iz[input_row - 1][col - 1]
                source_cell = f'Input_z!{letter}{input_row}'
            else:
                source_col = row - 31  # calculated35:39 -> Input_c D:H
                a = construction[source_col - 1]
                source_cell = f'Input_c!{get_column_letter(source_col)}{construction_row}'
            b = iz[row - 1][col - 1]
            physical_cell_mapping.append(dict(input_cell=source_cell, calculated_cell=f'Input_z!{letter}{row}'))
            if a != b:
                physical_differences.append(dict(input_cell=source_cell, calculated_cell=f'Input_z!{letter}{row}', input_file=a, calculated_file=b))
    raw_p = rows(source_input, 'Input_p', 17, 9520, 29)
    profile_cell_differences = sum(a[index] != b[index] for a, b in zip(raw_p, input_p) for index in (3, 5, 15, 16, 19, 20, 21, 22))
    source_input.close()
    if physical_differences or profile_cell_differences:
        raise ValueError('The source input/cached calculation snapshots differ; inspect the explicit input-schema mapping before claiming equivalence')
    # Formula strings are inspected as text only. No formula engine is used.
    wf = openpyxl.load_workbook(path, read_only=True, data_only=False, keep_links=False)
    frows = rows(wf, 'Input_z', 69, 83, 13)
    formulas = {f'{get_column_letter(c)}{r}': frows[r - 69][c - 1] for c in (6, 7, 8, 12) for r in (69, 73, 77, 83)}
    wf.close()
    old_expected = json.loads(gzip.decompress((OLD / f'{name}-hourly-expected.json.gz').read_bytes()))
    old_input = json.loads(gzip.decompress((OLD / f'{name}-hourly-input.json.gz').read_bytes()))
    compatible = dict(case)
    compatible.update(method=old_input['method'], scope=old_input['scope'])
    compatible.pop('ground')
    compatible['surfaces'] = [{k: v for k, v in s.items() if k != 'nodal_conductance'} for s in surfaces]
    audit = dict(workbook=str(path.relative_to(ROOT)), workbook_sha256=sha(path), input_workbook=inp_member,
        extracted_input_hours=len(hours), cached_output_hours=len(cached_all), annual_hours=len(annual),
        detailed_cached_rows=len(selected), detailed_cached_node_values=sum(len(s['nodes_c']) for s in selected),
        site=site, source_networks=networks, inspected_formula_strings=formulas,
        original_input_vs_calculated_input=dict(physical_fields_compared=105, physical_differences=physical_differences,
            physical_cell_mapping=physical_cell_mapping, profile_cells_compared=9504 * 8, differing_profile_cells=profile_cell_differences),
        raw_Input_p_vs_derived_Input_t_maximum_difference=profile_delta,
        normal_vs_actual_airflow_maximum_difference_m3_h=derived_airflow_delta,
        embedded_vs_external_climate_maximum_difference=climate_delta,
        old_extracted_input_equivalence=tree_difference(old_input, compatible),
        old_extracted_expected_equivalence=tree_difference(old_expected, expected),
        hourly_cache_vs_monthly_cache_annual_difference_kwh=dict(
            heating=sum(max(0, r['power_w']) for r in annual) / 1000 - expected['annual_heating_need_kwh'],
            cooling=sum(max(0, -r['power_w']) for r in annual) / 1000 - expected['annual_cooling_need_kwh']),
        initial_state_basis='20 C is the pre-existing project numerical initialization; no independently specified all-node source seed was found. Exact 744-hour source December prefix retained.',
        source_irradiance_anomaly=dict(negative_plane_values=sum(x < 0 for h in hours for x in h['irradiation_w_m2'].values()), clipping_applied=False))
    return case, expected, selected, audit


def compare(result, expected, tolerance):
    error = {}
    for key in FIELDS:
        differences = [abs(a[key] - b[key]) for a, b in zip(result['hourly'], expected['hourly'])]
        index = int(np.argmax(differences))
        limit = tolerance['absolute_w'] if key == 'power_w' else tolerance['absolute_k']
        error[key] = dict(maximum_absolute_difference=max(differences), annual_hour=index + 1,
            source_value=expected['hourly'][index][key], calculated_value=result['hourly'][index][key],
            pre_existing_project_limit=limit, within_pre_existing_project_limit=max(differences) <= limit,
            values_compared=len(differences))
    annual = {key: dict(source_value=expected[key], calculated_value=result[key], difference_kwh=result[key] - expected[key],
        within_pre_existing_project_limit=bool(abs(result[key] - expected[key]) <= tolerance['absolute_kwh']))
        for key in ('annual_heating_need_kwh', 'annual_cooling_need_kwh')}
    monthly_error = max(abs(a[key] - b[key]) for a, b in zip(result['monthly'], expected['monthly']) for key in ('heating_need_kwh', 'cooling_need_kwh'))
    return dict(hourly=error, annual=annual, maximum_monthly_absolute_difference_kwh=monthly_error,
        all_within_pre_existing_project_limits=bool(all(v['within_pre_existing_project_limit'] for v in error.values())
        and all(v['within_pre_existing_project_limit'] for v in annual.values()) and monthly_error <= tolerance['absolute_kwh']))


def run(output):
    for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
        if os.environ.get(key) != '1':
            raise ValueError('Set all BLAS thread limits to one: ' + key)
    inventory = verify_originals()
    implementation = epb_research.IMPLEMENTATION_SHA256
    code_before = {str(p.relative_to(ROOT)): sha(p) for p in (ROOT / 'backend').glob('*.py')}
    climate_w = openpyxl.load_workbook(ORIGINALS / CLIMATE_MEMBER, read_only=True, data_only=True, keep_links=False)
    external_climate = rows(climate_w, 'Data', 21, 9524, 36)
    climate_w.close()
    summary = dict(reviewed_at='2026-10-25', source_edition='EPB Center demo 3.00 / 2026-02-16',
        new_reading_and_new_local_numerical_runs=True, previously_archived_source_reused=True,
        solver='backend.epb_research.calculate', implementation_sha256=implementation,
        runtime=epb_research.RUNTIME, source_archive_sha256=BUNDLE_SHA, guide_sha256=GUIDE_SHA,
        expected_values_origin='Untouched publisher numeric caches only; no own result is used as an expected value.',
        normative_acceptance=False, original_ISO_clause_7_2_targets_modified=False,
        excel_or_vba_executed=False, workbook_modified=False, energyplus_used=False,
        license='CC BY-NC-ND 4.0; unmodified originals retained locally; derived research JSON is not a modified spreadsheet or a redistributed workbook.',
        cases={})
    for name in ('BEST600', 'BEST940'):
        raw, expected, node_expected, audit = extract(name, external_climate)
        case = epb_research.Zone.model_validate(raw)
        for suffix, data in (('input', raw), ('expected', expected), ('node-expected', node_expected)):
            save_gz(output / f'{name}-{suffix}.json.gz', data)
        write_json(output / f'{name}-source-mapping.json', audit)
        tolerance_source = OLD / f'{name}-hourly.json'
        tolerance = json.loads(tolerance_source.read_text())['tolerance']
        outcomes = {}
        for policy in ('conservative_binary64', 'epb_vba_single'):
            result = epb_research.calculate(case, include_hourly=True, arithmetic_policy=policy)
            outcomes[policy] = dict(comparison=compare(result, expected, tolerance),
                maximum_matrix_residual_w=result['maximum_matrix_residual_w'],
                maximum_whole_zone_balance_error_w=result['maximum_whole_zone_balance_error_w'],
                source_arithmetic_roundoff_kwh=result['annual_balance']['source_arithmetic_roundoff_kwh'],
                maximum_source_arithmetic_roundoff_w=result['maximum_source_arithmetic_roundoff_w'],
                input_sha256=result['input_sha256'])
        # Production hourly trace exports nodes; the research entry point does
        # not expose node state. Its outdoor network is identical, independently
        # verified above. Compare both entry points and the publisher node cache.
        hourly_raw = dict(raw, method='ISO-52016-1:2017-6.5-sensible', scope='single_zone_outdoor_sensible')
        hourly_raw.pop('ground')
        hourly_case = penb_hourly.HourlyZone.model_validate(hourly_raw)
        traced = penb_hourly.calculate(hourly_case, include_hourly=True, arithmetic_policy='epb_vba_single',
            trace_hours=[x['annual_hour'] - 1 for x in node_expected])
        node_errors, details = [], []
        for exp, trace in zip(node_expected, traced['nodal_trace']):
            actual = [trace['air_c']] + [v for s in trace['surfaces'] for v in s['node_temperature_c']]
            if trace['annual_hour_index'] + 1 != exp['annual_hour'] or len(actual) != 33:
                raise ValueError('Wrong traced cached-node mapping')
            differences = [abs(a - b) for a, b in zip(actual, exp['nodes_c'])]
            node_errors.extend(differences)
            details.append(dict(annual_hour=exp['annual_hour'], source_row=exp['source_row'],
                source_label=exp['source_label'], maximum_node_temperature_difference_k=max(differences),
                maximum_node_balance_residual_w=trace['maximum_node_balance_error_w']))
        outcomes['publisher_node_cache'] = dict(values_compared=len(node_errors), selected_hours=48,
            maximum_absolute_difference_k=max(node_errors), rms_difference_k=float(np.sqrt(np.mean(np.square(node_errors)))),
            pre_existing_project_temperature_limit=tolerance['absolute_k'],
            within_pre_existing_project_limit=max(node_errors) <= tolerance['absolute_k'],
            new_normative_tolerance_invented=False, rows=details,
            hourly_entry_point_comparison=compare(traced, expected, tolerance),
            limitations='Node state exported by penb_hourly trace; epb_research outdoor equations share the same explicit network. Node cache is two selected source days, not all 8760 node vectors.')
        write_json(output / f'{name}-comparisons.json', outcomes)
        summary['cases'][name] = dict(comparison_file=f'{name}-comparisons.json', source_mapping_file=f'{name}-source-mapping.json',
            tolerance_source=str(tolerance_source.relative_to(ROOT)), tolerance_source_sha256=sha(tolerance_source),
            imported_limits=tolerance, annual_source_heating_kwh=expected['annual_heating_need_kwh'],
            annual_source_cooling_kwh=expected['annual_cooling_need_kwh'],
            conservative_within_project_limits=outcomes['conservative_binary64']['comparison']['all_within_pre_existing_project_limits'],
            source_arithmetic_within_project_limits=outcomes['epb_vba_single']['comparison']['all_within_pre_existing_project_limits'],
            source_node_maximum_absolute_difference_k=max(node_errors),
            source_input_equivalent_to_earlier_extraction=audit['old_extracted_input_equivalence'],
            source_expected_equivalent_to_earlier_extraction=audit['old_extracted_expected_equivalence'])
        print(name, json.dumps(summary['cases'][name], ensure_ascii=False), flush=True)
    code_after = {str(p.relative_to(ROOT)): sha(p) for p in (ROOT / 'backend').glob('*.py')}
    summary['backend_sources_unchanged_during_run'] = code_before == code_after
    if code_before != code_after:
        raise RuntimeError('Backend changed during run; this evidence must be rerun on frozen sources')
    summary['backend_source_hashes'] = code_after
    summary['files'] = {p.name: sha(p) for p in output.iterdir() if p.is_file() and p.name != 'summary.json'}
    summary['runner_sha256'] = sha(Path(__file__))
    write_json(output / 'summary.json', summary)
    # Re-read every own JSON/gzip output and verify the manifest after writing.
    for filename, digest in summary['files'].items():
        p = output / filename
        if sha(p) != digest:
            raise RuntimeError('Written research artifact hash mismatch')
        json.loads(gzip.decompress(p.read_bytes()) if filename.endswith('.gz') else p.read_text())
    if json.loads((output / 'summary.json').read_text()) != summary:
        raise RuntimeError('Written summary did not round-trip')
    print('summary', output / 'summary.json', sha(output / 'summary.json'), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'artifacts/penb-seasonal-completion-2026-10-25/thermal/epb-demo-3-confirmation')
    run(parser.parse_args().output)
