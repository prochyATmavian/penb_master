#!/usr/bin/env python3
"""Independent annual-mean identity for current ISO free-floating cases.

This is a forward bilance and a labelled inverse source-consistency diagnostic,
not calibration. No source input, target, tolerance or production file changes.
The constant-coefficient annual mean equation eliminates heat capacity except
for the measured difference between the first and last stored node states.
"""
from pathlib import Path
import argparse, datetime, gzip, hashlib, json, sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_hourly

DATA = ROOT / 'validation/penb/iso52016-current-2026-10-19'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == '.gz' else raw+b'\n')


def mean_equation(case, first, last):
    """Assemble the STATIC network independently, without production helpers."""
    sizes = [2 if s.kind == 'window' else 5 for s in case.surfaces]
    starts = np.r_[1, 1+np.cumsum(sizes)[:-1]]
    ends = starts+np.array(sizes)-1
    count = 1+sum(sizes)
    matrix = np.zeros((count, count))
    average_forcing_without_internal = np.zeros(count)
    internal_response = np.zeros(count)
    internal_response[0] = case.internal_convective_fraction
    area = sum(s.area_m2 for s in case.surfaces)
    operative = np.zeros(count)
    operative[0] = .5
    year = case.hours[744:]
    if len({h.airflow_m3_h for h in year}) != 1:
        raise ValueError('The annual static identity here requires constant airflow.')
    hve = year[0].airflow_m3_h * case.air_capacity_wh_m3k
    matrix[0, 0] += hve+case.thermal_bridges_w_k
    mean_temperature = np.mean([h.temperature_c for h in year])
    mean_transmitted = np.mean([sum(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane]
        for s in case.surfaces if s.kind == 'window') for h in year])
    average_forcing_without_internal[0] = (hve+case.thermal_bridges_w_k)*mean_temperature + case.solar_convective_fraction*mean_transmitted
    state_start, state_end = np.zeros(count), np.zeros(count)
    state_start[0], state_end[0] = first['previous_air_c'], last['air_c']
    capacities = np.zeros(count)
    capacities[0] = case.air_furniture_capacity_j_m2k*case.floor_area_m2
    patterns = dict(I=[0, 0, 0, 0, 1], E=[1, 0, 0, 0, 0], IE=[.5, 0, 0, 0, .5],
        D=[.125, .25, .25, .25, .125], M=[0, 0, 1, 0, 0])
    first_surfaces = {s['surface_id']: s for s in first['surfaces']}
    last_surfaces = {s['surface_id']: s for s in last['surfaces']}
    for s, start, end in zip(case.surfaces, starts, ends):
        if s.kind == 'window':
            links = [1/s.resistance_m2k_w]
        else:
            links = (s.nodal_conductance.conductances_w_m2k if s.nodal_conductance is not None
                else np.array([6., 3., 3., 6.])/s.resistance_m2k_w)
            capacities[start:end+1] = s.area_m2*s.capacity_j_m2k*np.array(patterns[s.mass_class])
        state_start[start:end+1] = first_surfaces[s.id]['previous_node_temperature_c']
        state_end[start:end+1] = last_surfaces[s.id]['node_temperature_c']
        for i, h in enumerate(links):
            a, b, conductance = start+i, start+i+1, s.area_m2*h
            matrix[a, a] += conductance
            matrix[b, b] += conductance
            matrix[a, b] -= conductance
            matrix[b, a] -= conductance
        ci = s.area_m2*s.hci_w_m2k
        matrix[0, 0] += ci
        matrix[0, end] -= ci
        matrix[end, 0] -= ci
        matrix[end, end] += ci+s.area_m2*s.hri_w_m2k
        for other, other_end in zip(case.surfaces, ends):
            matrix[end, other_end] -= s.area_m2*s.hri_w_m2k*other.area_m2/area
        matrix[start, start] += s.area_m2*(s.hce_w_m2k+s.hre_w_m2k)
        mean_plane = np.mean([h.irradiation_w_m2[s.solar_plane] for h in year])
        average_forcing_without_internal[start] += s.area_m2*((s.hce_w_m2k+s.hre_w_m2k)*mean_temperature
            -s.sky_view*s.hre_w_m2k*case.sky_temperature_difference_k+s.solar_absorptance*mean_plane)
        internal_response[end] = (1-case.internal_convective_fraction)*s.area_m2/area
        average_forcing_without_internal[end] += (1-case.solar_convective_fraction)*mean_transmitted*s.area_m2/area
        operative[end] = .5*s.area_m2/area
    storage_average_w = capacities*(state_end-state_start)/(8760*3600)
    constant_mean = np.linalg.solve(matrix, average_forcing_without_internal)
    gain_response = np.linalg.solve(matrix, internal_response)
    storage_response = np.linalg.solve(matrix, -storage_average_w)
    return dict(mean_no_internal_c=float(operative@constant_mean),
        operative_gain_response_k_per_w=float(operative@gain_response),
        finite_year_storage_correction_k=float(operative@storage_response),
        measured_net_storage_change_kwh=float(np.sum(capacities*(state_end-state_start))/3600000),
        mean_ventilation_conductance_w_k=hve,mean_transmitted_solar_w=float(mean_transmitted),
        constant_matrix_sha256=hashlib.sha256(matrix.tobytes()).hexdigest(),
        capacities_absent_from_static_matrix=True,source_capacity_used_only_for_endpoint_storage_correction=True)


def main(output):
    output.mkdir(parents=True, exist_ok=False)
    targets = json.loads((DATA/'published-targets.json').read_text())
    tracked = [DATA/'source.json', DATA/'published-targets.json', Path(penb_hourly.__file__), ROOT/'backend/penb_hourly_trace.py']
    tracked += [DATA/(case+'-input.json.gz') for case in ['600FF', '900FF']]
    before = {str(p.relative_to(ROOT)): sha(p) for p in tracked}
    cases = []
    for name in ['600FF', '900FF']:
        raw = json.loads(gzip.decompress((DATA/(name+'-input.json.gz')).read_bytes()))
        case = penb_hourly.HourlyZone.model_validate(raw)
        actual = penb_hourly.calculate(case, trace_hours=[0, 8759])
        if any(abs(h['power_w']) > 0 for h in actual['hourly']):
            raise ValueError('The case was not free floating.')
        saved = output/(name+'-fresh.json.gz')
        save(saved, actual)
        identity = mean_equation(case, *actual['nodal_trace'])
        gain = case.hours[744].internal_gains_w
        finite_mean = float(np.mean([h['operative_temperature_c'] for h in actual['hourly']]))
        predicted = identity['mean_no_internal_c']+gain*identity['operative_gain_response_k_per_w']+identity['finite_year_storage_correction_k']
        if abs(predicted-finite_mean) > 1e-8:
            raise ArithmeticError('Independent annual mean identity does not close.')
        k = targets['all_cases'].index(name)
        j = targets['free_floating_cases'].index(name)
        published = [('Table30_annual_mean', targets['annual_mean_operative_c'][k]),
            ('Table32_free_floating_mean', targets['free_floating_mean_c'][j])]
        inverse = []
        for label, value in published:
            # A display interval, never an acceptance tolerance. A conditional
            # inverse only; endpoint storage comes from the prescribed forward
            # run and is explicitly reported rather than silently ignored.
            central = (value-identity['mean_no_internal_c']-identity['finite_year_storage_correction_k'])/identity['operative_gain_response_k_per_w']
            half_width = .05/identity['operative_gain_response_k_per_w']
            inverse.append(dict(source=label,printed_operative_mean_c=value,printed_half_width_k=.05,
                implied_constant_gain_w=central,
                implied_gain_display_interval_w=[central-half_width, central+half_width],
                conditional_on_prescribed_boundary_network_weather_and_endpoint_storage=True,
                gain_69_744w_in_interval=central-half_width <= 69.744 < central+half_width,
                gain_200w_in_interval=central-half_width <= 200 < central+half_width,
                adopted_as_input=False,normative_acceptance=False))
        monthly = [r[k] for r in targets['monthly_mean_operative_c_rows']]
        cases.append(dict(case=name,forward_run=str(saved.relative_to(ROOT)),forward_sha256=sha(saved),
            source_gain_w=gain,actual_annual_mean_operative_c=finite_mean,independent_identity=identity,
            identity_predicted_mean_c=predicted,identity_minus_forward_k=predicted-finite_mean,
            counterfactual_means_without_finite_year_storage_correction=[dict(gain_w=g,
                predicted_c=identity['mean_no_internal_c']+g*identity['operative_gain_response_k_per_w']) for g in [200,69.744]],
            published_inverse_diagnostic=inverse,
            source_monthly_weighted_mean_c=float(np.average(monthly,weights=penb_hourly.MONTH_HOURS)),
            source_monthly_rounding_half_width_k=.05,
            conclusions=['Heat capacity placement cannot change the constant-matrix cyclic annual mean; it only changes the finite-year endpoint storage term.',
                'The conditional inverse gain is a source-consistency diagnostic, not a calibrated input.',
                'The published free-floating mean is inconsistent with69.744W under this exact boundary/weather transcription; that source-gain literal cannot alone explain all six published cases.']))
    if before != {str(p.relative_to(ROOT)):sha(p) for p in tracked}:
        raise RuntimeError('Frozen file changed during diagnosis.')
    report = dict(generated_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        scope='Current ISO600FF/900FF mean-equation source consistency; no ASHRAE variants',
        evidence_kind='new_actual_forward_runs_plus_independent_static_balance',cases=cases,
        primary_source_confirmation_received_from_parent=dict(reviewed_on='2026-10-25',
            air_capacity='CurrentCSN508210p87§6.5.11eq63:C_m,int,a=κ_m,int,a*A_use;κalreadyincludesairandfurniture.',
            radiant_denominator='CurrentCSN508210p78eq39:A_tot=sumofallboundingelementareas,includingwindows.',
            native_DEK_unit='DirectnativeUIread2.78kJ/(m²K),notWh/(m²K);sourcepreservedas2780J/(m²K).',
            evidence_kind='fresh_authorized_primary_read_reported_by_parent;notanewlocalPDFextraction'),
        source_and_target_integrity=before,production_files_unchanged=True,original_inputs_unchanged=True,
        original_targets_unchanged=True,thresholds_changed=False,shared_kernel_patch_proposed=False,
        normative_acceptance=False)
    save(output/'annual-mean-report.json',report)
    check=json.loads((output/'annual-mean-report.json').read_text())
    assert len(check['cases']) == 2 and all(abs(c['identity_minus_forward_k']) < 1e-8 for c in check['cases'])
    print(json.dumps(dict(report=str(output/'annual-mean-report.json'),
        cases=[dict(case=c['case'],identity_error_k=c['identity_minus_forward_k'],
            storage_correction_k=c['independent_identity']['finite_year_storage_correction_k'],
            inverse=c['published_inverse_diagnostic']) for c in cases])))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    main(parser.parse_args().output.resolve())
