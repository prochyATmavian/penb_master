"""Audit preserved SEAS26 native energy ledgers without fitting any coefficient.

The input block, native heating need and native lighting are explicit boundary
data. This verifies seasonal arithmetic only, not our thermal model or a PENB.
"""
import hashlib
import json
import argparse
from decimal import Decimal
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from compare_energie_lt_controlled_run import blocks, values

BASE = ROOT / 'artifacts/penb-seasonal-completion-2026-10-25'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def printed_steps(block, title):
    """Conservative last printed decimal place, preserving source formatting.

    Integer or trailing-zero-suppressed cells may have a coarser bound than
    their underlying export format. This is deliberately disclosed, not fitted.
    Zero cells retain the export's observed minimum0.001Wh step.
    """
    header, rows = block
    i = header.index(title)
    return np.array([.001 if Decimal(row[i].replace(',', '.')) == 0 else
        float(Decimal(10) ** Decimal(row[i].replace(',', '.')).as_tuple().exponent)
        for row in rows])


def run(case='SEAS26', runtime_seconds=344):
    if case not in ('SEAS26', 'SEAS10'):
        raise ValueError('Only preserved synthetic native cases are supported')
    native = BASE / ('windows/native-' + case.lower())
    collection = next((BASE / ('windows/collect-' + case.lower())).glob('*.stdout.txt'))
    manifest = json.loads(collection.read_text(encoding='utf-8-sig'))
    assert manifest['NativeSolverExited']
    for entry in manifest['Files']:
        assert Path(entry['Name']).name == entry['Name']
        assert sha(native / entry['Name']).upper() == entry['SHA256']
    inp, actual, reference = blocks(native / (case + '_HodinovaData_Zona01.csv'))
    labels = dict(heating_need='Energy need for heating [Wh]',
        heating_delivered='Energy use for heating [Wh]',
        dhw_delivered='Energy use for hot water preparation [Wh]',
        lighting='Energy use for lighting (+ appliances) [Wh]',
        auxiliary='Energy use for auxiliary devices including warm/cold air transport [Wh]',
        delivered='Total energy use [Wh]',
        nonrenewable_primary='Non-renewable primary energy use [Wh]')
    x = {k: values(actual, v) for k, v in labels.items()}
    steps = {k: printed_steps(actual, v) for k, v in labels.items()}
    # Gross H and W end-use columns include electricity AND environmental heat,
    # as independently stated by the native protocol's carrier breakdown.
    # The explicit two-decimal representation was declared from input readback
    # before obtaining these results; it is not selected from numerical errors.
    representations = [('requested_SEI_example', 3.818, 3.151),
                       ('native_UI_precision_representation', 3.82, 3.15)]
    checks = []
    for name, h_factor, w_factor in representations:
        unit_h = x['heating_delivered'] / h_factor
        unit_w = x['dhw_delivered'] / w_factor
        ambient = x['heating_delivered'] + x['dhw_delivered'] - unit_h - unit_w
        electricity = unit_h + unit_w + x['lighting'] + x['auxiliary']
        error = electricity * 2.1 - x['nonrenewable_primary']
        # Preserve the literal precision of each source cell, including zeros.
        # This conservative envelope uses the literal final printed place of
        # each contributing cell, not any accepted normative tolerance.
        envelope = .5 * (steps['nonrenewable_primary'] + 2.1 * (
            steps['heating_delivered']/h_factor + steps['dhw_delivered']/w_factor
            + steps['lighting'] + steps['auxiliary']))
        bad = np.flatnonzero(np.abs(error) > envelope + 1e-10)
        checks.append(dict(representation=name, heating_factor=h_factor,
            dhw_factor=w_factor, unit_heating_electricity_kwh=float(unit_h.sum()/1000),
            unit_dhw_electricity_kwh=float(unit_w.sum()/1000),
            environmental_energy_kwh=float(ambient.sum()/1000),
            electricity_including_external_aux_and_lighting_kwh=float(electricity.sum()/1000),
            primary_difference_kwh=float(error.sum()/1000),
            maximum_hourly_primary_difference_wh=float(np.abs(error).max()),
            independent_export_cell_rounding_envelope_wh=dict(min=float(envelope.min()),max=float(envelope.max())),
            outside_display_rounding_envelope_hours=len(bad),
            first_outside_hours=(bad[:12]+1).tolist(), normative_tolerance=False))
    # Diagnose coupling to native terminal heat independently of the factor
    # ledger above; retain every hour including the known final-row anomaly.
    eta = .89 * .88
    heating_error = x['heating_need'] / eta - x['heating_delivered']
    h_envelope = .5 * (steps['heating_need']/eta + steps['heating_delivered'])
    h_bad = np.flatnonzero(np.abs(heating_error) > h_envelope + 1e-10)
    volume_l = np.array([float(row[9].replace(',', '.')) * 1000 for row in inp[1]])
    useful_water_wh = volume_l * 4.18 * (55-10) / 3.6
    daily = volume_l.reshape(365, 24).sum(axis=1)
    water_error = useful_water_wh - x['dhw_delivered']
    pump_audit = {}
    for label, block in [('actual', actual), ('reference', reference)]:
        need = values(block, labels['heating_need'])
        observed = values(block, labels['auxiliary'])
        expected = np.where(need > 0, 13.6, 0.)
        differing = np.flatnonzero(observed != expected)
        pump_audit[label] = dict(explicit_controlled_average_w=13.6,
            hours_with_heating_need=int((need > 0).sum()),
            native_auxiliary_hours=int((observed > 0).sum()),
            native_auxiliary_kwh=float(observed.sum()/1000),
            direct_when_demand_identity_differing_hours=(differing+1).tolist(),
            rated_to_average_factor_independently_verified=False,
            reference_control_transformation_verified=False)
    # Direct factor ratios use hours when the other thermal service is zero;
    # subtract native lighting and external auxiliaries once. No regression.
    unit_combined = x['nonrenewable_primary']/2.1 - x['lighting'] - x['auxiliary']
    ratios = {}
    for service, numerator, mask in [
        ('heating', x['heating_delivered'], (x['dhw_delivered']==0) & (x['heating_delivered']>0)),
        ('dhw', x['dhw_delivered'], (x['heating_delivered']==0) & (x['dhw_delivered']>0))]:
        indexes = np.flatnonzero(mask & (unit_combined>0))
        selected = sorted(set([int(indexes[0]), int(indexes[-1]),
            int(indexes[np.argmax(numerator[indexes])])])) if indexes.size else []
        ratios[service] = [dict(hour=i+1, native_gross_service_wh=float(numerator[i]),
            electricity_after_lighting_and_external_aux_wh=float(unit_combined[i]),
            observed_operating_factor=float(numerator[i]/unit_combined[i])) for i in selected]
    out = dict(schema='native-seasonal-source-arithmetic-1', case=case, reviewed_at='2026-10-25',
        native_program='Energie2026.0LT', completed=True, observed_runtime_seconds=runtime_seconds,
        collected_after_solver_exit=True, exported_hours_per_block=[8760]*3,
        source_files=[dict(name=e['Name'], sha256=e['SHA256'].lower()) for e in manifest['Files']],
        collection_manifest_sha256=sha(collection),
        conditional_boundary='Native gross H/W energies, native lighting and native external auxiliaries; no own thermal solver executed.',
        actual_totals_kwh={k:float(v.sum()/1000)for k,v in x.items()},
        reference_totals_kwh={k:float(values(reference,v).sum()/1000)for k,v in labels.items()},
        seasonal_arithmetic_representations=checks, isolated_service_factor_ratios=ratios,
        controlled_average_pump_audit=pump_audit,
        heating_need_to_gross_distribution_check=dict(distribution_efficiency=.89,
            emission_efficiency=.88, independent_export_rounding_envelope_wh=dict(min=float(h_envelope.min()),max=float(h_envelope.max())),
            outside_display_rounding_envelope_hours=len(h_bad),
            outside_hours=(h_bad+1).tolist(), maximum_difference_wh=float(np.abs(heating_error).max()),
            maximum_difference_excluding_final_hour_wh=float(np.abs(heating_error[:-1]).max()),
            residual_excluding_final_hour_wh=float(heating_error[:-1].sum()),
            first_and_last=dict(native_need_wh=[float(x['heating_need'][i])for i in [0,-1]],
                native_gross_heating_wh=[float(x['heating_delivered'][i])for i in [0,-1]],
                declared_need_divided_by_efficiencies_wh=[float(x['heating_need'][i]/eta)for i in [0,-1]])),
        water_input_check=dict(hot_c=55,cold_c=10,source_heat_capacity_kj_per_lk=4.18,
            annual_volume_l=float(volume_l.sum()), active_days=int((daily>0).sum()),
            distinct_daily_l=sorted(set(np.round(daily,9).tolist())),
            useful_from_native_input_volume_kwh=float(useful_water_wh.sum()/1000),
            native_gross_dhw_kwh=float(x['dhw_delivered'].sum()/1000),
            maximum_hourly_difference_wh=float(np.abs(water_error).max())),
        lighting=dict(native_actual_kwh=float(x['lighting'].sum()/1000),
            ui_context='Switch means artificial lighting is off WHEN sufficient daylight exists; it is not global lighting off.',
            native_protocol_source_factor=1.10,native_protocol_specific_w_m2_lx=.032,
            native_protocol_daylight_factor_percent=1.0),
        native_document_findings=dict(
            final_heating_row_repeats_first_gross_value=bool(x['heating_delivered'][-1]==x['heating_delivered'][0]),
            final_heating_need_differs_from_first=bool(x['heating_need'][-1]!=x['heating_need'][0]),
            final_need_to_gross_residual_wh=float(heating_error[-1]),
            nonfinal_need_to_gross_outside_printed_precision=int(np.sum(np.abs(heating_error[:-1])>h_envelope[:-1]+1e-10)),
            nonfinal_maximum_need_to_gross_residual_wh=float(np.abs(heating_error[:-1]).max()),
            reference_protocol_printed_pump_w=0,
            reference_csv_auxiliary_kwh=float(values(reference,labels['auxiliary']).sum()/1000),
            reference_protocol_and_csv_pump_conflict=True,
            cause_proven=False),
        prior_frozen_case_mismatches=([ 'Native zone internal capacity110 vs frozen own air/furniture10 kJ/m²K.'] if case=='SEAS26' else []) + [
            'Native4.7people and4653L/year vs own80/17people and4705.882352941356L/year.',
            'Lighting algorithm and inputs differ; native599kWh/year is not zero.',
            'Legal requirement route differs even when nzeb2022 classification reference is selected.'],
        expected_targets_modified=False, coefficient_fitting_performed=False,
        display_precision_limitation='Conservative half last printed place for each literal native cell; suppressed trailing zeros make some bounds loose. Zero cells use0.001Wh. This is not a normative acceptance tolerance.',
        whole_building_inputs_identical=False, whole_building_agreement=False,
        normative_acceptance=False, can_issue=False)
    dest=BASE/('systems/native-' + case.lower() + '-source-arithmetic.json')
    dest.write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    assert json.loads(dest.read_text())==out
    print(json.dumps(dict(output=str(dest.relative_to(ROOT)),
        seasonal_arithmetic_representations=checks,
        isolated_service_factor_ratios=ratios,
        heating_distribution_outside_hours=(h_bad+1).tolist(),can_issue=False),ensure_ascii=False,indent=2))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case',choices=['SEAS26','SEAS10'],default='SEAS26')
    parser.add_argument('--runtime-seconds',type=int,default=344)
    args=parser.parse_args()
    run(args.case,args.runtime_seconds)
