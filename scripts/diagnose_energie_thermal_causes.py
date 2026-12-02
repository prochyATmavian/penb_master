"""One-factor diagnostics, never parameter fitting or normative acceptance."""
import argparse
import gzip
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_building, penb_climate, penb_solar_iso
from compare_energie_lt_controlled_run import blocks, values


def roof_planes():
    weather = penb_climate.hourly()
    days = [i // 24 + 1 for i in range(8760)]
    hours = [i % 24 + 1 for i in range(8760)]
    sun = penb_solar_iso.sun_path(days, hours, 50.1, 15.34, 1)
    up = np.sin(np.radians(sun['altitude_deg']))
    beam = np.array([r['beam_horizontal_w_m2'] for r in weather])
    dni = np.divide(beam, up, out=np.zeros(8760), where=up > 0)
    result = penb_solar_iso.transpose(days, hours,
        [r['diffuse_horizontal_w_m2'] for r in weather], dni,
        {d + '45': dict(azimuth_deg=a, tilt_deg=45) for d, a in [('N', 0), ('S', 180)]},
        latitude_deg=50.1, longitude_deg=15.34, utc_offset_hours=1,
        ground_reflectivity=.1, epsilon_coefficient=1.014)
    return result['planes']


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    previous = ROOT / 'artifacts/penb-completion-2026-10-21'
    source = previous / 'native-thermal-current/capacitive_coupled-actual-input.json.gz'
    raw = json.loads(gzip.decompress(source.read_bytes()))
    targets = blocks(previous / 'native-zero-leakage/files/Demo LT 2026_HodinovaData_Zona01.csv')[1]
    expected = values(targets, 'Energy need for heating [Wh]')
    expected_air = values(targets, 'Internal air temperature [C]')
    planes = roof_planes()
    variants = ['unchanged', 'attic_roof_45', 'no_normal_incidence_correction',
                'lighting_heat_fraction_1', 'air_furniture_10000', 'floor_bridge_not_outdoor',
                'prescribed_capacity_classes', 'attic_roof_45_and_classes']
    results = []
    for variant in variants:
        case = epb_building.Building.model_validate(raw)
        if variant in ['attic_roof_45', 'attic_roof_45_and_classes']:
            for s in case.zones[1].surfaces:
                if s.id in ['attic2', 'attic3']:
                    s.solar_plane += '45'
                    s.sky_view = (1 + math.cos(math.radians(45))) / 2
            for z in case.zones:
                for i, h in enumerate(z.hours):
                    n = (i - 744) % 8760
                    for key, p in planes.items():
                        h.irradiation_w_m2[key] = p['total_w_m2'][n]
        if variant == 'no_normal_incidence_correction':
            for s in case.zones[0].surfaces:
                if s.kind == 'window':
                    s.window_solar_transmittance /= .9
        if variant == 'lighting_heat_fraction_1':
            saved = json.loads(gzip.decompress((previous / 'native-thermal-current/capacitive_coupled-actual-result.json.gz').read_bytes()))
            light = saved['services']['zones']['RD']['lighting_kwh']
            for i, h in enumerate(case.zones[0].hours):
                h.internal_gains_w += .2 * light[(i - 744) % 8760] * 1000
        if variant == 'air_furniture_10000':
            case.zones[0].air_furniture_capacity_j_m2k = 10000
        if variant == 'floor_bridge_not_outdoor':
            case.zones[0].thermal_bridges_w_k -= 1.2
        if variant in ['prescribed_capacity_classes', 'attic_roof_45_and_classes']:
            for z in case.zones:
                for s in z.surfaces:
                    if s.id.startswith(('wall', 'plinth')) or s.id.startswith('attic') and s.id not in ['attic2', 'attic3']:
                        s.capacity_j_m2k = 250000
                    if s.id == 'floor':
                        s.capacity_j_m2k = 110000
            case.partitions[0].capacity_j_m2k = 250000
        # Serialise diagnostics as separate files; original fixtures stay intact.
        (output / (variant + '-input.json.gz')).write_bytes(gzip.compress(case.model_dump_json().encode(), mtime=0))
        result = epb_building.calculate(case, include_hourly=True)
        q = np.array([r['zones']['RD']['power_w'] for r in result['hourly']])
        air = np.array([r['zones']['RD']['air_temperature_c'] for r in result['hourly']])
        error = q - expected
        row = dict(variant=variant, heating_kwh=float(q.sum() / 1000), native_kwh=float(expected.sum() / 1000),
            difference_kwh=float(error.sum() / 1000), difference_percent=float(100 * error.sum() / expected.sum()),
            maximum_hourly_difference_w=float(abs(error).max()), mean_absolute_hourly_difference_w=float(abs(error).mean()),
            rms_hourly_difference_w=float(np.sqrt(np.mean(error ** 2))),
            rms_air_temperature_difference_k=float(np.sqrt(np.mean((air - expected_air) ** 2))),
            maximum_zone_balance_error_w=result['maximum_whole_zone_balance_error_w'],
            normative_acceptance=False, diagnostic_only=True)
        results.append(row)
        (output / (variant + '-result.json.gz')).write_bytes(gzip.compress(json.dumps(result).encode(), mtime=0))
        (output / 'ablation.json').write_text(json.dumps(dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            kernel_sha256=epb_building.IMPLEMENTATION_SHA256,targets_unchanged=True,can_issue=False,cases=results), indent=2) + '\n')
        print(json.dumps(row), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    run(parser.parse_args().output_dir)
