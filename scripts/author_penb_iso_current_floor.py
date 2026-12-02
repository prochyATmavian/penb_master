#!/usr/bin/env python3
"""Author a new, explicit ISO§7.2 floor optical boundary; preserve originals.

The prescribed opaque absorptance0.6 is a material property. Optical exposure
must be a separate reviewed operand; a thermal outdoor-air surrogate does not
select roof irradiation for a floor. This author deliberately requires that
decision instead of concealing optical exposure in absorptance0. All six
originals, their targets and climate are hash-bound and remain untouched.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import gzip
import hashlib
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT/'validation/penb/iso52016-current-2026-10-19'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    path = Path(path)
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def checked_optical_decision(contract):
    if contract.get('prescribed_opaque_absorptance') != .6:
        raise ValueError('Current §7.2.2.7 requires opaque material absorptance0.6.')
    if contract.get('thermal_outdoor_surrogate_is_not_optical_exposure') is not True:
        raise ValueError('Separate the thermal surrogate from the optical boundary.')
    decision = contract.get('optical_decision', {})
    if decision.get('status') not in ('primary_explicit', 'physical_inference', 'labelled_working_assumption'):
        raise ValueError('An explicit reviewed optical decision and its evidence status are required.')
    if not decision.get('basis') or not decision.get('reviewer'):
        raise ValueError('The optical choice needs a reviewer and concrete source/physical justification.')
    mode = decision.get('mode')
    if mode == 'covered_ground_contact':
        if decision.get('direct_and_diffuse_optical_occlusion') is not True:
            raise ValueError('Zero incidence requires explicit optical occlusion, not absorptance0.')
    elif mode == 'unobstructed_downward':
        rho = decision.get('ground_reflectivity')
        if (type(rho) not in (int, float) or not math.isfinite(rho) or not 0 <= rho <= 1 or
                not decision.get('ground_reflectivity_basis') or decision.get('tilt_deg') != 180):
            raise ValueError('Downward exposure requires tilt180 and explicit finite source-backed albedo.')
    else:
        raise ValueError('Implicit HOR/upward floor or unspecified optical exposure is not supported.')
    return deepcopy(decision)


def apply_floor_decision(raw, contract):
    """Pure authoring transformation, never selected from numerical targets."""
    decision = checked_optical_decision(contract)
    value = deepcopy(raw)
    floors = [s for s in value['surfaces'] if s['id'] == 'floor']
    if len(floors) != 1 or floors[0]['kind'] != 'opaque':
        raise ValueError('One explicit opaque verification floor is required.')
    floor = floors[0]
    # All opaque materials, not merely this floor: preserve the literal rule.
    for surface in value['surfaces']:
        if surface['kind'] == 'opaque':
            surface['solar_absorptance'] = .6
    floor['solar_plane'] = 'FLOOR_EXPLICIT'
    for hour in value['hours']:
        if decision['mode'] == 'covered_ground_contact':
            incidence = 0.
        else:
            # At beta180: no sky/direct/circumsolar exposure; ground view1.
            # Use the prescribed source horizontal irradiance verbatim. Any
            # choice of rho is explicit and cannot be derived from target QH.
            incidence = decision['ground_reflectivity']*hour['irradiation_w_m2']['HOR']
        hour['irradiation_w_m2']['FLOOR_EXPLICIT'] = incidence
    return value


def author(contract_path, output):
    if output.exists():
        raise ValueError('Output exists; a new immutable fixture version is required.')
    contract = read(contract_path)
    decision = checked_optical_decision(contract)
    original_source = read(ORIGINAL/'source.json')
    if contract.get('original_source_sha256') != sha(ORIGINAL/'source.json'):
        raise ValueError('Source catalogue is not bound to this optical review.')
    if contract.get('targets_sha256') != original_source['targets_sha256']:
        raise ValueError('Protected target binding differs.')
    reviews = contract.get('primary_reviews', [])
    if not reviews:
        raise ValueError('Primary material/boundary review references are required.')
    for review in reviews:
        path = ROOT/review['path']
        if not path.is_file() or sha(path) != review['sha256'] or not review.get('locator'):
            raise ValueError('Primary review source is missing, stale or lacks a locator.')
    climate = (ORIGINAL/original_source['climate_file']).resolve()
    target = ORIGINAL/original_source['targets_file']
    if sha(climate) != original_source['climate_sha256'] or sha(target) != contract['targets_sha256']:
        raise ValueError('Source climate/targets changed.')
    # Validate every original before writing any output.
    cases = []
    for row in original_source['cases']:
        source_path = ORIGINAL/row['input_file']
        if sha(source_path) != row['input_sha256']:
            raise ValueError('Original fixture changed.')
        cases.append((row, apply_floor_decision(read(source_path), contract)))
    output.mkdir(parents=True)
    source = deepcopy(original_source)
    source['climate_file'] = os.path.relpath(climate, output)
    (output/'published-targets.json').write_bytes(target.read_bytes())
    source['cases'] = []
    for row, case in cases:
        p = output/row['input_file']
        p.write_bytes(gzip.compress(json.dumps(case, separators=(',', ':'), allow_nan=False).encode(), mtime=0))
        source['cases'].append(dict(row, input_sha256=sha(p)))
    source['floor_optical_correction'] = dict(
        contract_path=os.path.relpath(contract_path.resolve(), ROOT), contract_sha256=sha(contract_path),
        author_script_sha256=sha(Path(__file__)), original_source_sha256=sha(ORIGINAL/'source.json'),
        prescribed_material_absorptance=.6, decision=decision,
        optical_incidence_is_source_explicit=decision['status']=='primary_explicit',
        remaining_optical_source_uncertainty=decision['status']!='primary_explicit',
        target_or_parameter_fit=False, targets_changed=False,
        alpha_zero_used_as_implicit_optical_occlusion=False)
    (output/'source.json').write_text(json.dumps(source, ensure_ascii=False, indent=2)+'\n')
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--optical-contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = author(args.optical_contract, args.output)
    print(json.dumps(dict(output=str(args.output), cases=len(result['cases']),
        source_sha256=sha(args.output/'source.json'), annual_solver_calls=0,
        remaining_optical_source_uncertainty=result['floor_optical_correction']['remaining_optical_source_uncertainty'])))


if __name__ == '__main__':
    main()
