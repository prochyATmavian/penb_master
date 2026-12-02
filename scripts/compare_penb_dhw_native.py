"""Compare a fixed DHW input contract with native Energie and DEK exports.

No calculation or input fitting is performed here. Wrong native input volumes
reject the comparison before any claimed output match; originals stay intact.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
from openpyxl import load_workbook

from compare_penb_vendors_common import native_csv, column


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def series(own, mass, case):
    return json.loads(gzip.decompress((own / f'{mass}-{case}-systems.json.gz').read_bytes()))


def xlsx_column(book, sheet, field):
    rows = list(book[sheet].iter_rows(values_only=True))
    assert rows[1].count(field) == 1, 'Ambiguous native XLSX field'
    assert [r[0] for r in rows[3:]] == list(range(1, 8761)), 'Incomplete native hours'
    i = rows[1].index(field)
    values = np.asarray([r[i] for r in rows[3:]], dtype=float)
    assert np.all(np.isfinite(values))
    return values


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--contract', type=Path, required=True)
    p.add_argument('--own', type=Path, required=True)
    p.add_argument('--energie', type=Path, required=True)
    p.add_argument('--deksoft', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--policy-evidence', type=Path, help='Recorded native zone-type observation, independent of native output values')
    a = p.parse_args()
    own = json.loads((a.own / 'own-summary.json').read_text())
    declared = json.loads(a.contract.read_text())
    assert own['input_basis']['sha256'] == sha(a.contract), 'Own calculation uses another contract'
    assert declared['hours'] == 8760 and declared['litres_per_hour'] == 1
    blocks = native_csv(a.energie)
    volume = column(blocks[0], 'Hot water: water volume [m3/h]')
    audits = [dict(input='Hot water: water volume [m3/h]', expected=.001,
                   minimum=float(volume.min()), maximum=float(volume.max()),
                   annual_m3=float(volume.sum()), passed=bool(np.all(abs(volume-.001) <= 5e-11)))]
    for label, expected in [
        ('Temperature: heating [°C]', 20),
        ('Natural ventilation: total air flow in [m3/h]', 0),
        ('Forced ventilation: supply air flow [m3/h]', 0),
        ('Forced ventilation: exhaust air flow [m3/h]', 0),
        ('Internal gains: people [W/m2]', 0),
        ('Internal gains: appliances [W/m2]', 0),
        ('Internal gains: additional sources [W]', 0),
        ('Hot water: additional energy needs [MJ]', 0),
    ]:
        values = column(blocks[0], label)
        audits.append(dict(input=label, expected=expected, minimum=float(values.min()),
                           maximum=float(values.max()), passed=bool(np.all(values == expected))))
    result = dict(scope='Nenulový kontrolní případ TV; shoda není přejímkou celého PENB.',
                  input_contract_sha256=sha(a.contract), own_input_basis=own['input_basis'],
                  energie_file=str(a.energie), energie_sha256=sha(a.energie), input_audits=audits,
                  input_equivalence_passed=all(x['passed'] for x in audits),
                  comparisons=[], deksoft_comparisons=[], output_fitting_performed=False,
                  complete_penb_accepted=False, can_issue=False)
    a.output.parent.mkdir(exist_ok=True, parents=True)
    if not result['input_equivalence_passed']:
        result['scope'] = 'Běh Energie je zamítnutý pro neshodu vstupů; rozdíl výstupu se nehodnotí jako chyba výpočtu.'
        a.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
        raise SystemExit(2)
    for i, case in [(1, 'actual'), (2, 'reference')]:
        rows = series(a.own, 'D', case)
        water = np.asarray([r['dhw_kwh']*1000 for r in rows])
        native = column(blocks[i], 'Energy use for hot water preparation [Wh]')
        diff = water-native
        native_aux=column(blocks[i], 'Energy use for auxiliary devices including warm/cold air transport [Wh]')
        # This fixed contract has zero DHW/fan auxiliaries: all native auxiliary
        # electricity belongs to heating. Own end uses already include it once.
        native_heating=column(blocks[i], 'Energy use for heating [Wh]')+native_aux
        own_case=json.loads((a.own/'result-D.json').read_text())['cases'][case]['systems']
        result['comparisons'].append(dict(case=case, hours=8760,
            own_dhw_delivered_kwh=float(water.sum()/1000), native_dhw_delivered_kwh=float(native.sum()/1000),
            difference_kwh=float(diff.sum()/1000), max_hourly_difference_wh=float(abs(diff).max()),
            hours_within_print_resolution=int(np.sum(abs(diff) <= .000500001)),
            print_resolution_wh=.001, printing_is_normative_tolerance=False,
            whole_case={key:dict(own_kwh=float(np.sum([r[field] for r in rows])),
                native_kwh=float(column(blocks[i], label).sum()/1000)) for key, field, label in [
                ('delivered', 'delivered_kwh', 'Total energy use [Wh]'),
                ('nonrenewable_primary', 'nonrenewable_primary_kwh', 'Non-renewable primary energy use [Wh]'),
                ]},
            heating_including_auxiliary=dict(own_kwh=float(sum(r['heating_kwh'] for r in rows)),native_kwh=float(native_heating.sum()/1000)),
            heating_auxiliary_nonadditive_breakdown=dict(own_kwh=own_case['auxiliary_by_end_use_kwh']['heating'],native_kwh=float(native_aux.sum()/1000)),
            native_auxiliary_allocation_basis='Fixed control contract: no DHW, ventilation or other auxiliary devices; heating input includes allocated auxiliary electricity exactly once.'))
    for case, filename in [('actual', 'direct-profile-actual.xlsx'),
                           ('reference', 'direct-profile-reference-requirement.xlsx'),
                           ('reference', 'direct-profile-reference-classification.xlsx')]:
        path = a.deksoft / filename
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            v = xlsx_column(book, 'TV1', 'Vw')
            native = xlsx_column(book, 'TVsys1', 'Qw_TVsys')
        finally:
            book.close()
        assert np.all(abs(v-.001) < 1e-12), 'DEK water volumes differ from contract'
        water = np.asarray([r['dhw_kwh']*1000 for r in series(a.own, 'I', case)])
        result['deksoft_comparisons'].append(dict(case=case, native_file=filename,
            native_sha256=sha(path), hours=8760, annual_volume_m3=float(v.sum()),
            own_dhw_delivered_kwh=float(water.sum()/1000), native_dhw_delivered_kwh=float(native.sum()/1000),
            difference_kwh=float((water-native).sum()/1000), max_hourly_difference_wh=float(abs(water-native).max())))
    result['dhw_matches_energie_print_resolution'] = all(x['hours_within_print_resolution'] == 8760 for x in result['comparisons'])
    result['dhw_matches_deksoft_numerically'] = all(x['max_hourly_difference_wh'] < 1e-7 for x in result['deksoft_comparisons'])
    # XML is a native observed output, not a verified public ENEX schema.
    xml_path=a.energie.with_name(a.energie.name.replace('_HodinovaData_Zona01.csv','_DataProENEX.xml'))
    xml=ET.parse(xml_path).getroot()
    indicators=json.loads((a.own/'result-D.json').read_text())['indicators']['actual']
    mappings={'nonrenewable_primary':'neobnovitelnaPrimarniEnergie','delivered':'celkovaDodanaEnergie',
              'mean_u':'soucinitelProstupuTepla','heating':'vytapeni','dhw':'teplaVoda'}
    result['native_xml_sha256']=sha(xml_path)
    result['indicator_comparisons']={}
    for key,tag in mappings.items():
        el=xml.find(tag)
        assert el is not None and el.get('zatrideni') is not None
        result['indicator_comparisons'][key]=dict(own_value=indicators[key]['actual'],
            native_printed_value=float(el.text.replace(',','.')),own_class=indicators[key]['energy_class'],
            native_class=el.get('zatrideni'),class_equal=indicators[key]['energy_class']==el.get('zatrideni'),
            native_printing_is_normative_tolerance=False)
    result['controlled_case_classes_equal']=all(x['class_equal'] for x in result['indicator_comparisons'].values())
    result['native_zone_policy_verified']=False
    if a.policy_evidence:
        observed=json.loads(a.policy_evidence.read_text())
        assert a.energie.name.startswith(observed['native_case']+'_')
        own_zone=json.loads((a.own/'configuration-D.json').read_text())['zones']['Z1']
        result['native_zone_policy_verified']=True
        result['zone_policy_aligned']=observed['zone_residential']==own_zone['residential']
        result['zone_policy_evidence_sha256']=sha(a.policy_evidence)
        result['native_zone_residential']=observed['zone_residential']
        result['own_zone_residential']=own_zone['residential']
    a.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ['input_equivalence_passed','dhw_matches_energie_print_resolution','dhw_matches_deksoft_numerically']}))


if __name__ == '__main__':
    main()
