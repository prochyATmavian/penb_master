"""Fresh native XLSX vs the real dispatch operator, without fitting annual totals.

Native source-side heating and electric loads are shared operands, NOT an
independent validation of the building heat solver or reference building.
PV is the pre-existing, independently hashed CSV. CHP fuel/electricity and
direct heat are calculated from the declared efficiencies and demand ports.
"""
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import penb_renewable_dispatch as hub

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'artifacts/penb-renewable-deksoft-2026-11-12'
PV = ROOT/'artifacts/penb-pv-accounting-2026-10-27/deksoft001/PV_hourly.csv'
BASIS = dict(title='Frozen native synthetic source-port operands', edition='2026-11-12',
             sha256=hashlib.sha256((OUT/'frozen-policy.json').read_bytes()).hexdigest(),
             locator='frozen-policy.json; 8760 shared source-side loads, not building prediction')


def workbook(path):
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    data = {}
    for sheet in book:
        rows = list(sheet.values)
        keys = rows[1]
        assert len(rows[3:]) == 8760
        assert [r[0] for r in rows[3:]] == list(range(1, 8761))
        data[sheet.title] = {key: [float(r[j])/1000 if type(r[j]) in (int,float) and math.isfinite(r[j]) else None for r in rows[3:]]
                             for j, key in enumerate(keys) if j and rows[2][j] == 'W'}
    book.close()
    return data


def metric(own, native):
    assert len(own) == len(native) == 8760
    assert all(type(x) in (int,float) and math.isfinite(x) for x in own+native), 'Missing numeric data is not zero'
    delta = [a-b for a, b in zip(own, native)]
    policy = json.loads((OUT/'frozen-policy.json').read_text())['tolerance']
    return dict(own_kwh=math.fsum(own), native_kwh=math.fsum(native),
                own_minus_native_kwh=math.fsum(delta),
                max_hour_kwh=max(map(abs, delta)),
                first_mismatch_hour=next((i for i, d in enumerate(delta, 1)
                                         if abs(d) > policy['hour_abs_kwh']), None),
                accepted=max(map(abs, delta)) <= policy['hour_abs_kwh'] and
                abs(math.fsum(delta)) <= policy['annual_abs_kwh'])


def battery(chp=False, alternate=False):
    return dict(capacity_kwh=4.75, charge_kw=1e6, discharge_kw=1e6,
                charge_efficiency=.95, discharge_efficiency=.95,
                ac_dc_efficiency=(.9 if alternate else .98) if chp else 1.,
                dc_ac_efficiency=(.8 if alternate else .97) if chp else 1.,
                self_discharge_per_hour=0., boundary='prescribed', initial_kwh=0.,
                initial_resource_factor=0., source_basis=BASIS,
                surplus_path='through_AC_DC_and_DC_AC' if chp else 'AC_bypass',
                first_sample='opening_state_only')


def request(case, native):
    pv = [float(r[1].replace(',', '.'))/1000
          for r in list(csv.reader(PV.read_text().splitlines(), delimiter=';'))[3:8763]]
    assert len(pv) == 8760
    nd = native['TVsys1']['Qw_TVsys_nd']
    zeros = [0.]*8760
    # Official DEKSOFT description id=170 specifies a 99% heating cartridge;
    # the tank-volume field at FVE is explicitly informational, not a controller.
    hpv = [min(p*.99, q) for p, q in zip(pv, nd)]
    chp = 'CHP' in case
    bat = 'BAT' in case
    source = native['KVET1' if chp else 'K1']
    h = source['Q_H_sys_Z1']
    useful = [a+b-c for a, b, c in zip(h, nd, hpv)]
    p = dict(id='PV', kind='pv', source_basis=BASIS, electricity_kwh=pv,
             electricity_boundary='DC_before_inverter', inverter_efficiency=1.,
             available_heat_kwh=zeros, direct_heat_sinks=['TV'], direct_electric_heat=True,
             direct_heat_tap='AC_after_inverter', electricity_to_heat_efficiency=.99,
             direct_heat_power_kw=1e6, heat_position='before_electricity',
             battery=battery() if bat else None,
             electricity_resource_factor=0., heat_resource_factor=0.)
    producers = [p]
    if chp:
        fuel = [q/.6 for q in useful]
        producers.append(dict(id='CHP', kind='chp', source_basis=BASIS,
            electricity_kwh=[q*.3 for q in fuel],
            electricity_boundary='AC_NET_after_internal_auxiliaries', inverter_efficiency=1.,
            available_heat_kwh=useful, direct_heat_sinks=['H','TV'],
            heat_position='before_electricity', battery=battery(True, 'ALT' in case) if bat else None,
            electricity_resource_factor=10/9, heat_resource_factor=10/9,
            fuel_carrier='gas', fuel_input_lhv_kwh=fuel, thermal_resource_fraction=2/3,
            zero_output_heat_weights={'heating':1.}))
    return dict(source_basis=BASIS, producers=producers,
                electricity_priority=['CHP','PV'] if chp else ['PV'],
                heat_priority=['PV','CHP'] if chp else ['PV'],
                electrical_loads_kwh={'auxiliary':native['FVE-1']['Q_SUM_el']},
                non_epb_load_kwh=zeros,
                heat_sinks=[dict(id=i, service=u, source_basis=BASIS, required_kwh=q)
                            for i, u, q in [('H','heating',h),('TV','dhw',nd)]])


def main():
    result = dict(schema='fresh-native-renewable-comparison-1', cases={},
        scope='Shared native source-side demand ports; independent PV CSV and source dispatch, not whole PENB',
        full_building_parity=False, tolerance_sha256=BASIS['sha256'])
    result['normalization'] = json.loads((OUT/'normalization-review.json').read_text())
    for case in ['PV_TV','PV_BAT_TV','PV_CHP_TV','PV_CHP_BAT_TV','PV_CHP_BAT_ALT']:
        path = OUT/(case+'.xlsx')
        if not path.exists():
            result['cases'][case] = dict(status='native_export_missing')
            continue
        native = workbook(path)
        raw = request(case, native)
        own = hub.calculate(raw)
        chp = 'CHP' in case
        metrics = {'DHW_heat_PV':metric([r['producers']['PV']['electricity_to_heat_output_kwh']
                  for r in own['hourly']], native['TVsys1']['QH_use_FVE-1'])}
        eta = .6 if chp else .95
        source = native['KVET1' if chp else 'K1']
        predicted_fuel = [(a+b-c)/eta for a,b,c in zip(raw['heat_sinks'][0]['required_kwh'],
            raw['heat_sinks'][1]['required_kwh'], [r['producers']['PV']['electricity_to_heat_output_kwh']for r in own['hourly']])]
        metrics['source_fuel'] = metric(predicted_fuel,
            [a+b for a,b in zip(source['Q_H_gen'],source['Q_W_gen'])])
        for ident in ['PV']+(['CHP'] if chp else []):
            key = 'FVE-1' if ident == 'PV' else 'KVET-1'
            rows = [r['producers'][ident] for r in own['hourly']]
            metrics[ident+'_self_use'] = metric([math.fsum(r['direct_electricity_by_service_kwh'].values())+
                math.fsum(r['battery_electricity_by_service_kwh'].values()) for r in rows],native[key]['Qel_in'])
            metrics[ident+'_export'] = metric([r['export_kwh']for r in rows],native[key]['Qel_exp'])
            metrics[ident+'_battery_discharge'] = metric([r['battery_discharge_output_kwh']for r in rows],native[key]['Qel_st_set'])
            if ident == 'CHP':
                metrics['CHP_production'] = metric(raw['producers'][1]['electricity_kwh'],native[key]['Qel'])
        with (OUT/(case+'-hourly.csv')).open('w') as f:
            writer = csv.writer(f);writer.writerow(['hour','PV_heat_own','PV_heat_native','PV_export_own','PV_export_native','PV_stock_end','CHP_export_own','CHP_export_native'])
            for i,r in enumerate(own['hourly']):
                p=r['producers']['PV'];c=r['producers'].get('CHP',{})
                writer.writerow([i+1,p['electricity_to_heat_output_kwh'],native['TVsys1']['QH_use_FVE-1'][i],p['export_kwh'],native['FVE-1']['Qel_exp'][i],p['storage_end_kwh'],c.get('export_kwh',0.),native.get('KVET-1',{}).get('Qel_exp',[0.]*8760)[i]])
        result['cases'][case] = dict(native_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            own_input_sha256=own['input_sha256'], accepted=all(m['accepted']for m in metrics.values()),
            metrics=metrics, own_totals=own['producers'])
    (OUT/'comparison.json').write_text(json.dumps(result,indent=2,ensure_ascii=False))
    print(json.dumps({k:{'accepted':v.get('accepted'),'metrics':v.get('metrics',v)}for k,v in result['cases'].items()},indent=2))


if __name__ == '__main__':
    main()
