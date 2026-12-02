"""Read-only native D0 component/own comparison, never a fitted annual run.

Inputs: immutable own full001, prospective common input, fresh native export.
Native Q is a boundary only for a separately labelled downstream identity.
Own thermal totals always come from the independently computed full001.
"""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from compare_energie_lt_controlled_run import blocks, values

BASE = ROOT/'artifacts/penb-closure-2026-10-26'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    folder = BASE/'systems/native-D0-run001'
    receipt = json.loads((folder/'native-export-receipt.json').read_text(encoding='utf-8-sig'))
    assert receipt['NewNativeAnnualRuns'] == 1 and receipt['OriginalSourceUnchanged']
    raw = folder/'native-after-run'
    for entry in receipt['Files']:
        assert sha(raw/entry['Name']) == entry['SHA256']
    native_csv = raw/'Demo LT 2026_HodinovaData_Zona01.csv'
    input_block, actual, reference = blocks(native_csv)
    source = BASE/'systems/SC1-common-MPO-input.csv'
    assert sha(source) == '74b8269d5b5ea5ca8a7e37fe9ecf0c5247e5cf876f9010348eef46c90b249552'
    source_rows = list(csv.reader(source.read_text(encoding='cp1250').splitlines(), delimiter=';'))
    h = next(i for i, row in enumerate(source_rows) if row and row[0] == 'Hour')
    assert input_block[1] == source_rows[h+1:h+8761]
    own_path = BASE/'document/SC1D0-full001/result.json'
    own = json.loads(own_path.read_text())
    archive = list((own_path.parent/'data/penb-assessments').glob('*/*'))
    assert len(archive) == 1
    archive = archive[0]
    manifest = json.loads((archive/'manifest.json').read_text())
    for name in ['actual-zones.csv.gz', 'reference-zones.csv.gz',
                 'reference_requirement-zones.csv.gz', 'services.json.gz']:
        assert sha(archive/name) == manifest['files'][name]
    cfg = own['configuration']
    spec = cfg['zones']['Z1']['lighting_hourly']
    assert spec['unshaded_daylight_factor_percent'] == 0.
    assert spec['parameters']['occupancy_dependency'] == 'standard_piecewise'
    assert spec['parameters']['occupancy_control_factor'] == 1.
    water_l = np.array([float(r[9].replace(',', '.'))*1000 for r in input_block[1]])
    lux = np.array([float(r[6].replace(',', '.')) for r in input_block[1]])
    absence = np.array([float(r[65].replace(',', '.')) for r in input_block[1]])
    fo = np.where(absence < .2, 1., np.where(absence < .9, 1.2-absence, -3*(absence-1)))
    hcfg = cfg['heating']
    wcfg = cfg['hot_water']
    plant = cfg['shared_heating_dhw_supply']['sources'][0]
    labels = dict(need='Energy need for heating [Wh]', H='Energy use for heating [Wh]',
        TV='Energy use for hot water preparation [Wh]', L='Energy use for lighting (+ appliances) [Wh]',
        aux='Energy use for auxiliary devices including warm/cold air transport [Wh]',
        total='Total energy use [Wh]', primary='Non-renewable primary energy use [Wh]')
    roles = {}
    for role, block, own_key in [('actual', actual, 'actual'), ('reference', reference, 'reference')]:
        ref = role == 'reference'
        observed = {key: values(block, label) for key,label in labels.items()}
        eta_h = .92*.90*.88 if ref else plant['heating_performance']*hcfg['distribution_efficiency']*hcfg['emission_efficiency']
        eta_w = .88 if ref else plant['dhw_performance']
        tank_loss = (7 if wcfg['storage_l'] <= 400 else 5) if ref else wcfg['storage_loss_wh_l_day']
        pipe_loss = 150 if ref else wcfg['pipe_loss_wh_m_day']
        native_p = .032 if ref else .023  # already sourced from nativeR3, preserved in D0.
        exact_p = .032 if ref else spec['parameters']['specific_power_w_m2_lx']
        expected = dict(
            H=observed['need']/eta_h,
            TV=(water_l*4.18*(wcfg['hot_c']-wcfg['cold_c'])/3.6+
                (wcfg['storage_l']*tank_loss+wcfg['pipe_length_m']*pipe_loss)/24)/eta_w,
            aux=(observed['need']>0)*13.6+(water_l>0)*3.,
            L=80*native_p*lux*1.7*.8*fo,
        )
        component = {}
        for key, array in expected.items():
            error = observed[key]-array
            component[key] = dict(native_kwh=float(observed[key].sum()/1000),
                independent_boundary_identity_kwh=float(array.sum()/1000),
                difference_kwh=float(error.sum()/1000),
                nonendpoint_maximum_difference_wh=float(abs(error[:-1]).max()),
                endpoint8760_native_wh=float(observed[key][-1]),
                endpoint8760_expected_wh=float(array[-1]),
                normative_tolerance=False, nativeQ_is_own_prediction=False)
        native_carrier_primary = observed['H']+observed['TV']+2.1*(observed['L']+observed['aux'])
        primary_error = observed['primary']-native_carrier_primary
        ledger_error = observed['total']-(observed['H']+observed['TV']+observed['L']+observed['aux'])
        own_case = own['cases'][own_key]
        own_zone_rows = list(csv.DictReader(gzip.decompress(
            (archive/(own_key+'-zones.csv.gz')).read_bytes()).decode().splitlines()))
        assert len(own_zone_rows) == 8760 and {row['zone_id'] for row in own_zone_rows} == {'Z1'}
        assert [int(row['hour_of_year']) for row in own_zone_rows] == list(range(1,8761))
        q = np.array([max(0., float(row['power_w'])) for row in own_zone_rows])
        system = own_case['systems']
        own_components = dict(need=float(q.sum()/1000),
            H=system['carrier_end_uses_kwh']['gas']['heating'],
            TV=system['carrier_end_uses_kwh']['gas']['dhw'],
            L=system['end_uses']['lighting'],
            aux=sum(system['auxiliary_by_end_use_kwh'].values()),
            total=system['annual_delivered_kwh'], primary=system['annual_nonrenewable_primary_kwh'])
        exact_light = 80*exact_p*lux*1.7*.8*fo
        assert abs(float(exact_light.sum()/1000)-own_components['L']) < 1e-8
        roles[role] = dict(native_totals_kwh={key: float(array.sum()/1000) for key,array in observed.items()},
            own_independently_computed_totals_kwh=own_components,
            own_minus_native_kwh={key: own_components[key]-float(array.sum()/1000) for key,array in observed.items()},
            native_component_arithmetic=component,
            native_primary_carrier_identity=dict(maximum_difference_wh=float(abs(primary_error).max()),
                annual_difference_kwh=float(primary_error.sum()/1000)),
            native_total_carrier_identity=dict(maximum_difference_wh=float(abs(ledger_error).max()),
                annual_difference_kwh=float(ledger_error.sum()/1000)),
            input_representation=dict(own_exact_p=exact_p, native_p=native_p,
                own_air_capacity_wh_m3k=.3364511111111111, vendor_air_convention_separate=True,
                pump_power_already_control_adjusted=True),
            raw_endpoint_retained=True)
    report = dict(case='SC1D0', native_run=receipt['RunId'], raw_csv_sha256=sha(native_csv),
        native_export_receipt_sha256=sha(folder/'native-export-receipt.json'),
        own_frozen_full001_sha256=sha(own_path), own_configuration_sha256=own['configuration_sha256'],
        strict_same_derived_input_claim=False, input_hours=8760, output_hours_each=8760,
        own_requirement_and_classification=dict(
            classification_need=own['cases']['reference']['thermal']['annual_heating_need_kwh'],
            requirement_need=own['cases']['reference_requirement']['thermal']['annual_heating_need_kwh'],
            distinct_own_roles_preserved=True, native_LT_has_one_replacement_reference=True),
        roles=roles, no_new_annual_calls=True, no_primary_result_correction=True,
        fitted_coefficients=False, complete_PENB_accepted_by_comparison=False, can_issue=False)
    (output/'comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    result = run(args.output)
    print(json.dumps({k:v['native_totals_kwh'] for k,v in result['roles'].items()}, indent=2))
