"""Read cached public EPB outputs; never run Excel, VBA or our implementation.

The published saved run contains 2850 intervals and distribution temperatures
for the first, mixed ON/OFF floor-heating circuit. Other controls are not
validated by this data set. Upstream emission loss is the source's explicit
90% factor; explicit gain feedback leaves its heating demand unchanged.
"""
import gzip
import hashlib
import json
from pathlib import Path
import openpyxl

BASE=Path(__file__).resolve().parents[1]/'validation/penb/systems-2021'


def main():
    original=BASE/'original.xlsm';source=json.loads((BASE/'source.json').read_text())
    assert hashlib.sha256(original.read_bytes()).hexdigest()==source['sha256']
    w=openpyxl.load_workbook(original,data_only=True,read_only=True,keep_links=False)
    calculation_settings=dict(iterate=w.calculation.iterate,iterate_count=w.calculation.iterateCount,
        iterate_delta=w.calculation.iterateDelta,calc_id=w.calculation.calcId)
    # Only source cells, never solver-derived expected values or formulas.
    mc=list(w['Method_calculation'].iter_rows(min_row=1,max_row=199,max_col=8,values_only=True))
    p=list(w['Product_tech_data'].iter_rows(min_row=8,max_row=17,max_col=7,values_only=True))
    pd=list(w['Process_design_data'].iter_rows(min_row=1,max_row=93,max_col=7,values_only=True))
    other=list(w['Other modules'].iter_rows(min_row=1,max_row=49,max_col=8,values_only=True))
    assert pd[33][3]=='Type 3 - ON-OFF' and pd[49][3]==1
    assert mc[67][4] is False, 'Explicit gains are required; no hidden reduction of source heating need.'
    assert other[42][4]==0, 'Auxiliary recovery changes emitter input.'
    efficiency=other[41][4]/100
    count=next(w['Output_series'].iter_rows(min_row=9,max_row=9,min_col=32,max_col=32,values_only=True))[0]
    inputs=list(w['Input_series'].iter_rows(min_row=39,max_row=38+count,max_col=23,values_only=True))
    outputs=list(w['Output_series'].iter_rows(min_row=38,max_row=37+count,max_col=8,values_only=True))
    rows=[];expected=[]
    for i,(inp,out) in enumerate(zip(inputs,outputs),1):
        assert inp[0]==out[0]==i
        assert isinstance(out[6],(int,float)) and isinstance(out[7],(int,float))
        # VBA writes an empty heating-demand cell as zero into the numeric
        # calculation input; keep a visible marker rather than hide coercion.
        rows.append(dict(interval=i,energy_input_kwh=(inp[9] if inp[9] is not None else 0)/efficiency,
            original_heating_demand_empty=inp[9] is None,available_hours=inp[6],internal_c=inp[19]))
        expected.append(dict(distribution_supply_c=out[6],distribution_return_c=out[7]))
    case=dict(method='EN-15316-1:2017-operating-conditions',source_basis=dict(title='EPB Center public system example, first mixed ON/OFF floor-heating circuit',edition='2021-09-15',sha256=source['sha256'],locator='Product_tech_data D16/D17; Process_design_data D47:D53/D93; Input_series J/G/T; Other modules E42/E43; Method_calculation E68; cached Output_series G/H rows38:2887'),
        control='on_off',nominal_power_kw=p[8][3],nominal_emitter_air_delta_k=p[1][1],nominal_water_delta_k=p[1][3],emitter_exponent=p[1][2],
        water_capacity_kwh_m3k=pd[92][3],mixing_valve=True,mixing_delta_k=pd[50][3],target_duty_fraction=pd[51][3]/100)
    for name,data in [('input',dict(configuration=case,rows=rows)),('expected',expected)]:
        path=BASE/(name+'.json.gz');path.write_bytes(gzip.compress((json.dumps(data,separators=(',',':'))+'\n').encode(),mtime=0))
        source[name+'_file']=path.name;source[name+'_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    source.update(stage='cached_reference_extracted',intervals=count,positive_demand_intervals=sum(r['energy_input_kwh']>0 for r in rows),
        scope='First mixed ON/OFF heating circuit distribution supply/return, 2850 published cached intervals; no other control/equipment validation',
        upstream_input_conversion=dict(emission_efficiency=efficiency,auxiliary_w=0,recoverable_gains='explicit feedback, not subtracted from given demand',
            empty_heating_demand_policy='VBA numeric empty-to-zero, separately marked in each extracted input',empty_heating_demand_intervals=sum(r['original_heating_demand_empty'] for r in rows)),macros_executed=False,
        workbook_calculation_settings=calculation_settings,
        reference_convergence_explanation=dict(maximum_change=.001,threshold_origin='Documented Excel default; no explicit iterateDelta in the original workbook',
            source_url='https://support.microsoft.com/en-gb/excel/remove-or-allow-a-circular-reference-in-excel?nochrome=true',
            scope='Inputs-only prediction of previous-interval emitter input in this saved ON/OFF circuit run; not a general Excel emulator or normative energy calculation'))
    (BASE/'source.json').write_text(json.dumps(source,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:source[k] for k in ['intervals','positive_demand_intervals','input_sha256','expected_sha256']}))


if __name__=='__main__':main()
