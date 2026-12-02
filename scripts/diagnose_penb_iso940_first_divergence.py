#!/usr/bin/env python3
"""Source-bound ISO940 first published divergence and constant-gain exclusion.

This is a diagnostic, not a solver or an acceptance test for the ISO tables.
It reuses exact state-elimination certificates: no annual call, initial-state
fit, target modification or production parameter is made. Disjoint necessary
gain intervals exclude *any* constant gain for the fixed network/forcing,
rather than selecting a value which resembles the published result.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT/'artifacts/penb-seasonal-completion-2026-10-25/thermal'
DATA = ROOT/'validation/penb/iso52016-current-2026-10-19'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    path = Path(path)
    value = path.read_bytes()
    return json.loads(gzip.decompress(value) if path.suffix == '.gz' else value)


def constant_gain_intervals(certificate_report):
    """Exact interval intersection for affine, same-operator certificates.

    Each certificate eliminates every possible initial storage state. Its
    residual is affine in a constant source gain. The original integer-power
    publication interval supplies the unchanged bound; it is not a normative
    acceptance tolerance. This function never returns a fitted model input.
    """
    variants = certificate_report['variants']
    if len(variants) != 2:
        raise ValueError('Exactly two source-defined gain certificate sets are required.')
    a, b = variants
    ga, gb = Fraction(a['gain_exact']), Fraction(b['gain_exact'])
    if ga == gb:
        raise ValueError('The two source gains must differ.')
    left, right = a['certificates'], b['certificates']
    if not left or len(left) != len(right):
        raise ValueError('Missing or unequal exact certificate sets.')
    rows = []
    lower = upper = None
    ids = set()
    impossible = False
    for x, y in zip(left, right):
        if x['id'] in ids or x['id'] != y['id']:
            raise ValueError('Certificate IDs must be unique and aligned.')
        ids.add(x['id'])
        if (x['lambda_exact'] != y['lambda_exact'] or
                x['active_hours'] != y['active_hours'] or
                not x['state_annihilation_exact'] or not y['state_annihilation_exact']):
            raise ValueError('Gain variants do not share a proved state-elimination operator.')
        bound = Fraction(x['printed_power_uncertainty_bound_exact'])
        if bound < 0 or bound != Fraction(y['printed_power_uncertainty_bound_exact']):
            raise ValueError('Publication bounds must be nonnegative, unchanged and identical.')
        ra, rb = Fraction(x['residual_exact']), Fraction(y['residual_exact'])
        slope = (rb-ra)/(gb-ga)
        if slope:
            lo, hi = sorted((ga+(-bound-ra)/slope, ga+(bound-ra)/slope))
            lower = lo if lower is None else max(lower, lo)
            upper = hi if upper is None else min(upper, hi)
        else:
            lo = hi = None
            impossible |= abs(ra) > bound
        rows.append(dict(id=x['id'], residual_at_first_source_gain_exact=str(ra),
            slope_k_per_w_exact=str(slope), publication_uncertainty_bound_k_exact=str(bound),
            gain_interval_w_exact=None if lo is None else [str(lo), str(hi)],
            gain_interval_w=None if lo is None else [float(lo), float(hi)],
            zero_slope_contradiction=not slope and abs(ra) > bound))
    empty = impossible or (lower is not None and upper is not None and lower > upper)
    return dict(kind='necessary-condition diagnostic, not fitted input',
        same_fixed_network_and_weather_required=True,
        arbitrary_previous_storage_state_eliminated=True,
        constant_gain_allowed_over_all_real_numbers=True,
        all_constant_gains_excluded=bool(empty),
        intersection_lower_w=None if lower is None else float(lower),
        intersection_upper_w=None if upper is None else float(upper),
        certificates=rows, production_input_proposed=None,
        limit_is_normative_tolerance=False)


def build_report():
    feasibility = OLD/'next-hourly-audit-014/reference-day-feasibility.json'
    baseline = OLD/'iso-current-causes-stage1/prescribed_200W-result.json.gz'
    previous_variants = OLD/'iso-current-causes-stage1/causal-report.json'
    fixture = DATA/'940-input.json.gz'
    targets = DATA/'published-targets.json'
    source = read(DATA/'source.json')
    declared = next(c for c in source['cases'] if c['id'] == '940')
    if sha(fixture) != declared['input_sha256'] or sha(targets) != source['targets_sha256']:
        raise ValueError('Original source/target binding changed.')
    proof, run, expected = read(feasibility), read(baseline), read(targets)
    if proof['original_input_sha256'] != sha(fixture) or proof['original_targets_sha256'] != sha(targets):
        raise ValueError('Certificate is stale for the selected original input/targets.')
    if (proof.get('production_hourly_calculation_executed') is not False or
            proof.get('targets_changed') is not False or
            proof.get('thresholds_changed') is not False):
        raise ValueError('Unexpected certificate provenance.')
    source_gain = read(fixture)['hours'][0]['internal_gains_w']
    if Fraction(proof['variants'][0]['gain_exact']) != source_gain:
        raise ValueError('Certificate baseline gain differs from the saved baseline input.')
    col = expected['controlled_cases'].index('940')
    printed = [row[col] for row in expected['january4_power_w_rows']]
    positive = proof['positive_control']
    if positive['source_sha256'] != sha(baseline):
        raise ValueError('Saved own positive control is stale.')
    # Reuse the previously exact, independently reconstructed own day as the
    # unit/normalization control. Only its tiny reported residual is stored as
    # float; the interval is ~1e-3K, whereas that float residual is ~1e-15K.
    positive_proof = json.loads(json.dumps(proof))
    for variant in positive_proof['variants']:
        delta_gain = Fraction(variant['gain_exact'])-Fraction(str(source_gain))
        for n, certificate in enumerate(variant['certificates']):
            a = proof['variants'][0]['certificates'][n]
            b = proof['variants'][1]['certificates'][n]
            slope = (Fraction(b['residual_exact'])-Fraction(a['residual_exact']))/(Fraction(proof['variants'][1]['gain_exact'])-Fraction(proof['variants'][0]['gain_exact']))
            own_residual = Fraction(str(positive['certificates'][n]['residual_k']))
            certificate['residual_exact'] = str(own_residual+slope*delta_gain)
    own_gain_control = constant_gain_intervals(positive_proof)
    if (own_gain_control['all_constant_gains_excluded'] or
            not own_gain_control['intersection_lower_w'] <= source_gain <= own_gain_control['intersection_upper_w']):
        raise ArithmeticError('Own200W unit/normalization positive control failed.')
    traces = run['nodal_trace']
    if len(traces) != 24 or [t['hour_ending'] for t in traces] != list(range(1, 25)):
        raise ValueError('The saved Jan04 nodal trace is incomplete or reordered.')
    rows = []
    for target, trace in zip(printed, traces):
        power = trace['hvac_power_w']
        conv = sum(s['convection_to_air_w'] for s in trace['surfaces'])
        internal = .4*trace['internal_gain_w']
        solar = .1*trace['transmitted_solar_w']
        recovered = (trace['air_storage_w']-conv-trace['ventilation_into_air_w']-
            trace['bridges_into_air_w']-internal-solar)
        rows.append(dict(hour_ending=trace['hour_ending'], published_power_w=target,
            calculated_power_w=power, difference_w=power-target,
            outside_original_integer_publication_interval=abs(power-target) >= .5,
            operative_temperature_c=trace['operative_c'],
            ledger_w=dict(storage=trace['air_storage_w'], surface_convection_into_air=conv,
                ventilation_into_air=trace['ventilation_into_air_w'],
                internal_convective=internal, solar_convective=solar,
                recovered_hvac=recovered, equation_residual=recovered-power)))
    first = next(row for row in rows if row['outside_original_integer_publication_interval'])
    variants = []
    for variant in read(previous_variants)['variants940']:
        variant_rows = variant['january04']
        d = next((r for r in variant_rows if abs(r['residual_w']) >= .5), None)
        variants.append(dict(name=variant['name'], basis=variant['basis'],
            annual_heating_kwh=variant['annual_heating_kwh'],
            january04_rmse_w=variant['jan04_rmse_w'],
            january04_maximum_abs_difference_w=variant['jan04_max_absolute_residual_w'],
            first_published_difference=None if d is None else dict(hour_ending=d['hour_ending'],
                calculated_power_w=d['calculated_power_w'], published_power_w=d['published_power_w']),
            adopted=False))
    dependencies = [feasibility, baseline, previous_variants, fixture, targets, DATA/'source.json']
    return dict(schema='ISO940-first-published-divergence-diagnosis/v1',
        generated_at=datetime.now(timezone.utc).isoformat(),
        evidence_kind='new exact interval deduction and independent saved-hour ledger; no new thermal prediction',
        sources=[dict(path=str(p.relative_to(ROOT)), sha256=sha(p)) for p in dependencies],
        first_published_output_difference=first,
        first_internal_state_divergence_known=False,
        first_internal_state_limitation='Published Jan04 power alone does not expose the preceding physical storage state.',
        all24_january04=rows, previous_predetermined_interventions=variants,
        new_constant_gain_exclusion=constant_gain_intervals(proof),
        unit_and_normalization_control=dict(source_gain_w=source_gain,
            own_gain_control=own_gain_control,
            own_source_gain_inside_every_invariant=True,
            own24hour_independent_operative_reconstruction_error_k=positive['maximum_24hour_operative_difference_k'],
            published_january04_sum_wh=sum(printed),
            published_january04_sum_kwh=sum(printed)/1000,
            published_january04_peak_w=max(printed),
            published_annual_peak_w=expected['peak_heating_w'][col],
            daily_and_annual_peak_numeric_scale_agrees=max(printed)==expected['peak_heating_w'][col],
            original_table33_unit_ambiguity_preserved=True,
            exclusion_conditional_on_power_cells_interpreted_as_w=True,
            explanation='State elimination cancels the near-steady response to constant gain together with arbitrary prior storage temperatures; the remaining gain sensitivity is tiny (K/W). Large individually implied gain intervals therefore indicate ill-conditioning of this inverse diagnostic, not plausible internal gains. Their disjointness excludes a single constant gain for the fixed operators; it never supplies a replacement gain.'),
        concrete_source_transcription_defect=dict(surface='floor', present_absorptance=0,
            prescribed_all_opaque_absorptance=.6,
            primary_read='ČSN EN ISO52016-1 §7.2.2.7 p123; retained root source receipt',
            incident_irradiance_is_separate_operand=True,
            thermal_outdoor_surrogate_does_not_imply_upward_horizontal_optics=True,
            fixture_or_kernel_modified=False),
        annual_solver_calls=0, target_changes=False, tolerance_changes=False,
        gain_fit_or_initial_state_fit=False, normative_acceptance=False, can_issue=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists; use a new immutable evidence path.')
    report = build_report()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print(json.dumps(dict(output=str(args.output), sha256=sha(args.output),
        first_published_hour=report['first_published_output_difference']['hour_ending'],
        all_constant_gains_excluded=report['new_constant_gain_exclusion']['all_constant_gains_excluded'],
        annual_solver_calls=0)))


if __name__ == '__main__':
    if hasattr(sys, 'set_int_max_str_digits'):
        sys.set_int_max_str_digits(0)
    main()
