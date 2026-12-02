"""Isolated original-Perez comparison, NOT a replacement of current ISO52010.

The research literature distinguishes ISO's altitude/1.014 expression from
the original Perez zenith/1.041 expression. All targets remain untouched;
this diagnostic tests whether the vendor mismatch is in this solar chain.
"""
import argparse
import gzip
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_building, penb_climate, penb_solar_iso, penb_shading
from compare_energie_lt_controlled_run import blocks, values


def planes(mode, clock_shift_hours=0):
    weather = penb_climate.hourly()
    day = np.arange(8760) // 24 + 1
    hours = np.arange(8760) % 24 + 1
    s = penb_solar_iso.sun_path(day, hours, 50.1, 15.34, 1)
    if clock_shift_hours:
        # An explicitly labelled phase experiment, not a fabricated site or
        # time-zone declaration and never a change to the normative function.
        s['omega_rad'] -= np.radians(15 * clock_shift_hours)
        sine = (np.sin(s['declination_rad']) * np.sin(s['latitude_rad'])
                + np.cos(s['declination_rad']) * np.cos(s['latitude_rad']) * np.cos(s['omega_rad']))
        s['altitude_deg'] = np.maximum(np.degrees(np.arcsin(np.clip(sine, -1, 1))), 0)
    ar = np.radians(s['altitude_deg']); zen = np.pi / 2 - ar
    dhi = np.array([r['diffuse_horizontal_w_m2'] for r in weather])
    beam = np.array([r['beam_horizontal_w_m2'] for r in weather])
    dni = np.divide(beam, np.sin(ar), out=np.zeros(8760), where=ar > 0)
    k, angle = (1.041, zen) if mode == 'original_perez' else (1.014, ar)
    eps = np.divide(dni, dhi, out=np.zeros(8760), where=dhi > 0) / (1 + k * angle ** 3) + 1
    eps = np.where(dhi > 0, eps, 999.)
    mass = np.where(s['altitude_deg'] < 10,
        1 / (np.sin(ar) + .15 * (s['altitude_deg'] + 3.885) ** -1.253),
        1 / np.maximum(np.sin(ar), 1e-300))
    extra = 1370 * (1 + .033 * np.cos(np.radians(360 / 365 * day)))
    bright = mass * dhi / extra
    index = np.searchsorted(np.array([1.065,1.230,1.500,1.950,2.800,4.500,6.200]), eps, side='right')
    c = penb_solar_iso.COEFFICIENTS[index]; c = np.where((dhi > 0)[:, None], c, 0)
    f1 = np.maximum(0, c[:, 0] + c[:, 1] * bright + c[:, 2] * zen)
    f2 = c[:, 3] + c[:, 4] * bright + c[:, 5] * zen
    denom = np.maximum(np.cos(np.radians(85)), np.cos(zen))
    result = {}
    for direction, azimuth in [('N',0),('E',90),('S',180),('W',270)]:
        for tilt in [90, 45]:
            beta = np.radians(tilt); gamma = np.radians(180 - azimuth)
            dec = s['declination_rad']; lat = s['latitude_rad']; omega = s['omega_rad']
            incidence = (np.sin(dec)*np.sin(lat)*np.cos(beta)-np.sin(dec)*np.cos(lat)*np.sin(beta)*np.cos(gamma)
                +np.cos(dec)*np.cos(lat)*np.cos(beta)*np.cos(omega)
                +np.cos(dec)*np.sin(lat)*np.sin(beta)*np.cos(gamma)*np.cos(omega)
                +np.cos(dec)*np.sin(beta)*np.sin(gamma)*np.sin(omega))
            a = np.maximum(incidence, 0)
            sky = dhi * ((1-f1)*(1+np.cos(beta))/2 + f1*a/denom + f2*np.sin(beta))
            ground = (dhi + beam) * .1 * (1-np.cos(beta))/2
            result[direction + ('' if tilt == 90 else '45')] = dni * a + sky + ground
    return result


def run(out, phase_only=False):
    out.mkdir(parents=True, exist_ok=True)
    previous = ROOT / 'artifacts/penb-completion-2026-10-21'
    raw = json.loads(gzip.decompress((previous / 'native-thermal-current/capacitive_coupled-actual-input.json.gz').read_bytes()))
    native = blocks(previous / 'native-zero-leakage/files/Demo LT 2026_HodinovaData_Zona01.csv')[1]
    expected = values(native, 'Energy need for heating [Wh]')
    results = []
    settings = ([('iso52010_altitude_1.014', shift) for shift in [-.5, .5]] if phase_only else
                [(mode, 0) for mode in ['iso52010_altitude_1.014', 'original_perez']])
    for mode, shift in settings:
        solar = planes(mode, shift)
        for roof45 in ([False] if phase_only else [False, True]):
            case = epb_building.Building.model_validate(raw)
            for i, s in enumerate(x for x in case.zones[0].surfaces if x.kind == 'window'):
                direction = ['W','E','S','W','N','E','S','N'][i]
                solar['win' + str(i)] = solar[direction] * np.array(penb_shading.manual_factors(solar[direction], closed_factor=.9)['factors'])
            if roof45:
                for s in case.zones[1].surfaces:
                    if s.id in ['attic2','attic3']:
                        s.solar_plane += '45'; s.sky_view = (1 + np.cos(np.radians(45))) / 2
            for z in case.zones:
                for i, h in enumerate(z.hours):
                    n = (i - 744) % 8760
                    h.irradiation_w_m2.update({key:float(series[n]) for key,series in solar.items()})
            result = epb_building.calculate(case, include_hourly=True)
            q = np.array([r['zones']['RD']['power_w'] for r in result['hourly']]); error = q - expected
            name = mode + ('-phase' + str(shift) if phase_only else '') + ('-roof45' if roof45 else '-roof90')
            (out / (name + '-input.json.gz')).write_bytes(gzip.compress(case.model_dump_json().encode(), mtime=0))
            (out / (name + '-result.json.gz')).write_bytes(gzip.compress(json.dumps(result).encode(), mtime=0))
            row = dict(mode=mode, phase_shift_hours=shift, roof45=roof45, heating_kwh=float(q.sum()/1000),
                native_kwh=float(expected.sum()/1000), difference_percent=float(100*error.sum()/expected.sum()),
                maximum_hourly_difference_w=float(abs(error).max()), rms_hourly_difference_w=float(np.sqrt(np.mean(error**2))),
                source_precision_matching_hours=int(np.sum(abs(error) <= .0005)),
                diagnostic_only=True, normative_acceptance=False, production_solar_method_changed=False)
            results.append(row); print(json.dumps(row), flush=True)
            (out / 'comparison.json').write_text(json.dumps(dict(cases=results, can_issue=False,
                source='https://www.mdpi.com/1996-1073/14/14/4371',
                source_role='Independent research on the actual algorithm difference; not authorisation to change ISO equations'), indent=2)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--phase-only', action='store_true')
    args = p.parse_args(); run(args.output_dir, args.phase_only)
