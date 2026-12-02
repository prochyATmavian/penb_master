"""Preserved SC1R3 native ledgers; no vendor launch or thermal prediction.

Native useful-H is an explicit boundary only for the downstream component
identity. Own annual predictions remain separate and retain all differences.
"""
import argparse
import csv
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from compare_energie_lt_controlled_run import blocks, values

BASE = ROOT/'artifacts/penb-closure-2026-10-26/systems'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(output):
    output.mkdir(exist_ok=False, parents=True)
    run = BASE/'native-run003'
    receipt = json.loads((run/'native-export-receipt.json').read_text(encoding='utf-8-sig'))
    assert receipt['NewNativeAnnualRuns'] == 1 and receipt['OriginalSourceUnchanged']
    raw = run/'native-after-run'
    for item in receipt['Files']:
        assert sha(raw/item['Name']) == item['SHA256']
    native = raw/'Demo LT 2026_HodinovaData_Zona01.csv'
    inp, actual, ref = blocks(native)
    canonical = list(csv.reader((BASE/'SC1-common-MPO-input.csv').read_text(encoding='cp1250').splitlines(), delimiter=';'))
    start = next(n for n, row in enumerate(canonical) if row and row[0] == 'Hour')
    assert inp[1] == canonical[start+1:start+8761]
    services = json.loads((BASE/'SC1R3-services.json').read_text())
    facts = json.loads((BASE/'synthetic-SC1R3-facts.json').read_text())
    water_l = np.array([float(row[9].replace(',', '.'))*1000 for row in inp[1]])
    assert np.max(abs(water_l-np.array(services['zones']['Z1']['dhw_l']))) < 1e-12
    labels = dict(need='Energy need for heating [Wh]', H='Energy use for heating [Wh]',
        TV='Energy use for hot water preparation [Wh]', L='Energy use for lighting (+ appliances) [Wh]',
        aux='Energy use for auxiliary devices including warm/cold air transport [Wh]',
        total='Total energy use [Wh]', primary='Non-renewable primary energy use [Wh]')
    results = {}
    for role, block in [('actual', actual), ('reference', ref)]:
        reference = role != 'actual'
        found = {k: values(block, label) for k, label in labels.items()}
        efficiency = .9*.88*.92 if reference else .89*.88*.95
        water_loss = (100*7+5*150)/24 if reference else (100*2+5*50)/24
        water_eta = .88 if reference else .95
        expected = dict(H=found['need']/efficiency,
            TV=(water_l*4.18*45/3.6+water_loss)/water_eta,
            aux=(found['need']>0)*13.6+(water_l>0)*3.)
        component = {}
        for key, prediction in expected.items():
            error = found[key]-prediction
            i = block[0].index(labels[key])
            steps = np.array([.001 if Decimal(row[i].replace(',', '.')) == 0 else
                float(Decimal(10)**Decimal(row[i].replace(',', '.')).as_tuple().exponent) for row in block[1]])
            # H uses a rounded native-Q boundary and a rounded output column.
            bound = .5*steps
            if key == 'H':
                j = block[0].index(labels['need'])
                bound += .5*np.array([.001 if Decimal(row[j].replace(',', '.')) == 0 else
                    float(Decimal(10)**Decimal(row[j].replace(',', '.')).as_tuple().exponent) for row in block[1]])/efficiency
            component[key] = dict(found_kwh=float(found[key].sum()/1000),
                boundary_identity_expected_kwh=float(prediction.sum()/1000),
                difference_kwh=float(error.sum()/1000), maximum_hourly_difference_wh=float(abs(error).max()),
                nonendpoint_maximum_hourly_difference_wh=float(abs(error[:-1]).max()),
                outside_literal_printing_envelope_hours=int(np.sum(abs(error)>bound+1e-9)),
                first_outside_literal_printing_hours=(np.flatnonzero(abs(error)>bound+1e-9)[:12]+1).tolist(),
                normative_tolerance=False, own_thermal_prediction=False)
        light = np.array(services['zones']['Z1']['reference_lighting_kwh' if reference else 'lighting_kwh'])*1000
        # The protocol independently prints actual p=.023; the UI preserves
        # physical k2.33918128655, while the native derived operand is quantized.
        exact_p = facts['profile']['lighting']['specific_power']
        native_p = .032 if reference else .023
        represented_light = light*(native_p/(.032 if reference else exact_p))
        error = found['L']-represented_light
        component['lighting'] = dict(found_kwh=float(found['L'].sum()/1000),
            own_source_exact_p_prediction_kwh=float(light.sum()/1000),
            source_protocol_p_operand=native_p, own_exact_p_operand=.032 if reference else exact_p,
            protocol_representation_prediction_kwh=float(represented_light.sum()/1000),
            representation_residual_kwh=float(error.sum()/1000),
            nonendpoint_maximum_error_wh=float(abs(error[:-1]).max()),
            endpoint8760=dict(native_wh=float(found['L'][-1]), source_wh=float(represented_light[-1]),
                retained_unchanged=True),
            interpretation='Native derived p quantization and known final-row export convention; no primary CSV/result correction.')
        own_role = 'classification' if reference else 'actual'
        own = json.loads(gzip.decompress((BASE/'own-run003'/f'{own_role}-result.json.gz').read_bytes()))
        q = np.array([max(0., row['zones']['Z1']['power_w']) for row in own['thermal']['hourly']])
        results[role] = dict(native_totals_kwh={k: float(v.sum()/1000) for k,v in found.items()},
            component_identities=component,
            own_independent_thermal_comparison=dict(own_need_kwh=float(q.sum()/1000),
                native_need_kwh=float(found['need'].sum()/1000),
                own_minus_native_kwh=float((q-found['need']).sum()/1000),
                hourly_rmse_w=float(np.sqrt(np.mean((q-found['need'])**2))),
                exact_input_equivalence=False,
                reasons=['Actual lighting p source conversion differs: exact interpolation versus native .023.',
                    'Independent native film/initialization conventions remain explicitly separate.']),
            native_Q_used_only_as_boundary_for_downstream_component=True)
    report = dict(case='SC1R3', native_run=receipt['RunId'], raw_csv_sha256=sha(native),
        export_receipt_sha256=sha(run/'native-export-receipt.json'), native_original_input_preserved=True,
        exact_MPO_input_rows_match=True, input_hours=8760, output_hours_each=8760,
        both_reference_purposes='Own classification and requirement separately run; Energie emits one replacement reference for this declared NZEB2022 case, not two independent native runs.',
        results=results, no_additional_annual_calls=True, fitted_coefficients=False,
        primary_outputs_modified=False, strict_three_way_same_derived_input_PASS=False,
        whole_PENB_accepted=False, can_issue=False)
    (output/'comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    r = compare(a.output)
    print(json.dumps({k: v['native_totals_kwh'] for k,v in r['results'].items()}, indent=2))
