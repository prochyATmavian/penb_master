"""Compare preserved, genuinely computed nonzero-gain native controls.

No native result is an input to the solver and no numerical comparison is
promoted to normative acceptance. The two explicit reference mass variants
remain separate. Missing CSV sections, hours or numeric operands fail closed.
"""
import csv,gzip,hashlib,io,json,math,zipfile
from pathlib import Path
import openpyxl

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-iso-root-cause-2026-10-22'


def number(text):
    value=float(str(text).strip().replace(',','.'))
    if not math.isfinite(value):raise ValueError('Nonfinite native operand')
    return value


def ordered(rows,key):
    if len(rows)!=8760 or [int(r[key]) for r in rows]!=list(range(1,8761)):
        raise ValueError('Native annual series is incomplete, duplicated or shifted')
    return rows


def energie(path):
    rows=list(csv.reader(path.read_text(encoding='cp1250').splitlines(),delimiter=';'))
    headers=[i for i,r in enumerate(rows) if r and r[0]=='Hour' and 'Energy need for heating [Wh]' in r]
    if len(headers)!=2:raise ValueError('Both native actual and reference output sections are required')
    inputs=ordered([dict(zip(rows[0],r)) for r in rows[1:8761]],'Hour')
    required={'Temperature: heating [°C]':20,'Internal gains: people [W/m2]':2.5,
        'Internal gains: appliances [W/m2]':0,'Hot water: water volume [m3/h]':.001,
        'Natural ventilation: air change rate in naturally ventilated part of zone [1/h]':0,
        'Forced ventilation: supply air flow [m3/h]':0,'Forced ventilation: exhaust air flow [m3/h]':0}
    for row in inputs:
        for key,value in required.items():
            if abs(number(row[key])-value)>1e-12:raise ValueError('Native input contract differs: '+key)
    results={}
    for name,i in zip(['actual','reference'],headers):
        results[name]=ordered([dict(zip(rows[i],r)) for r in rows[i+1:i+8761]],'Hour')
    return results,dict(annual_input_hours_verified=8760,verified_profile_fields=required,
        geometry_and_construction_basis='Preserved common 80m2/216m3 native control; not inferred from result matching',
        complete_input_equivalence_proven_by_this_csv=False)


def own_archive(path,case):
    with zipfile.ZipFile(path) as z:
        zones=list(csv.DictReader(io.StringIO(gzip.decompress(z.read(case+'-zones.csv.gz')).decode())))
        systems=list(csv.DictReader(io.StringIO(gzip.decompress(z.read(case+'-systems.csv.gz')).decode())))
        result=json.loads(z.read('result.json'))['cases'][case]
    return ordered(zones,'hour_of_year'),ordered(systems,'hour_of_year'),result


def own_folder(path,case):
    zones=ordered(list(csv.DictReader(gzip.open(path/(case+'-zones.csv.gz'),'rt'))),'hour_of_year')
    systems=ordered(list(csv.DictReader(gzip.open(path/(case+'-systems.csv.gz'),'rt'))),'hour_of_year')
    result=json.loads((path/'expected-result.json').read_text())['cases'][case]
    return zones,systems,result


def difference(ours,native,*,power=False):
    if len(ours)!=8760 or len(native)!=8760:raise ValueError('Annual comparison requires all8760hours')
    differences=[a-b for a,b in zip(ours,native)]
    result=dict(own_annual_sum=math.fsum(ours),native_annual_sum=math.fsum(native),
        annual_sum_difference=math.fsum(differences),maximum_absolute_hourly_difference=max(map(abs,differences)),
        hours_compared=8760)
    if power:
        result.update(own_heating_kwh=math.fsum(max(0,v) for v in ours)/1000,
            native_heating_kwh=math.fsum(max(0,v) for v in native)/1000,
            heating_on_off_differences=sum((a>1e-6)!=(b>1e-6) for a,b in zip(ours,native)))
    return result


def compare_energie(native,ours,name):
    zones,systems,result=ours
    thermal=difference([number(r['power_w']) for r in zones],
        [number(r['Energy need for heating [Wh]']) for r in native],power=True)
    metrics={}
    fields={'delivered_kwh':'Total energy use [Wh]',
        'nonrenewable_primary_kwh':'Non-renewable primary energy use [Wh]',
        'heating_kwh':'Energy use for heating [Wh]',
        'dhw_kwh':'Energy use for hot water preparation [Wh]',
        'grid_regulated_kwh':'Energy use for auxiliary devices including warm/cold air transport [Wh]'}
    for own_field,native_field in fields.items():
        # Heating in our end-use ledger includes its separately itemised
        # auxiliaries; the native CSV reports these in a distinct column.
        values=[number(r[own_field]) for r in systems]
        if own_field=='heating_kwh':values=[v-number(r['grid_regulated_kwh']) for v,r in zip(values,systems)]
        metrics[own_field]=difference(values,[number(r[native_field])/1000 for r in native])
    # Independently check the native report against its declared efficiencies.
    # A vendor's internally inconsistent endpoint must not become a fitted
    # correction in our kernel merely to force CSV equality.
    eta=.88*.89*.95 if name=='actual' else .88*.90*.92
    closure=[number(r['Energy use for heating [Wh]'])-
        number(r['Energy need for heating [Wh]'])/eta for r in native]
    exceptions=[dict(hour=i+1,residual_wh=v) for i,v in enumerate(closure) if abs(v)>.002]
    return dict(case=name,own_heating_kwh=thermal['own_heating_kwh'],
        native_heating_kwh=thermal['native_heating_kwh'],
        maximum_hourly_power_difference_w=thermal['maximum_absolute_hourly_difference'],thermal=thermal,
        energy_metrics=metrics,native_hourly_energy_precision_wh=.001,
        reference_primary_hourly_basis='Before the Czech building-level reduction; not the classification denominator',
        native_declared_efficiency_crosscheck=dict(combined_efficiency=eta,
            print_error_allowance_wh=.002,allowance_is_normative_tolerance=False,
            hours_beyond_printing_error=exceptions,
            annual_residual_wh=math.fsum(closure),cause_proven=False),
        complete_penb_accepted=False)


def dek(path):
    workbook=openpyxl.load_workbook(path,read_only=True,data_only=True)
    result={}
    for sheet in workbook:
        rows=iter(sheet.values);next(rows);symbols=next(rows);next(rows)
        result[sheet.title]=ordered([dict(zip(symbols,row)) for row in rows],'Yhour')
    return result


def compare_dek(native,ours,name):
    zones,systems,result=ours
    for r in native['Z1']:
        if r['Phi_int_Oc_t']!=200 or any(r[key]!=0 for key in ['Phi_sol_ztc_t','Phi_int_A_t','Phi_int_L_t','Phi_int_W_t','V_nd','V_nd_arg','q_V_lea_in']):
            raise ValueError('DEK hourly profile differs from the common control')
    thermal=difference([number(r['power_w']) for r in zones],[r['Phi_HC_ld_un_ztc_t'] for r in native['Z1']],power=True)
    gas_heat=[r['Q_H_gen']/1000 for r in native['K1']]
    gas_dhw=[r['Q_W_gen']/1000 for r in native['K1']]
    return dict(case=name,thermal=thermal,energy_metrics={
        'gas_heating_kwh':difference([number(r['heating_kwh'])-number(r['grid_regulated_kwh']) for r in systems],gas_heat),
        'gas_dhw_kwh':difference([number(r['dhw_kwh']) for r in systems],gas_dhw)},
        auxiliary_hourly_series_exported=False,complete_penb_accepted=False)


def main():
    fresh=OUT/'frozen-integration/artifacts/mcp-interior-gains/replay.zip'
    energy_native,input_audit=energie(OUT/'energie-gains/G26_HodinovaData_Zona01.csv')
    energy_cases=[compare_energie(energy_native[c],own_archive(fresh,c),c+' / explicit mass D' if c=='reference' else c) for c in ['actual','reference']]
    report=dict(native_program='Energie2026.0LT',native_case='G26',native_calculation_completed=True,
        input_audit=input_audit,cases=energy_cases,can_issue=False,complete_penb_accepted=False)
    (OUT/'energie-gains/comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    own_i=OUT/'interior-control-I-hourly';direct=OUT/'interior-direct-pump-I'
    dek_cases=[compare_dek(dek(OUT/'deksoft-gains'/file),own_folder(own_i,c),c+' / explicit mass I' if c=='reference' else c) for file,c in [('actual.xlsx','actual'),('reference.xlsx','reference')]]
    direct_cases=[compare_dek(dek(OUT/'deksoft-direct-pump'/file),own_folder(direct,c),c+' / explicit mass I' if c=='reference' else c) for file,c in [('actual.xlsx','actual'),('reference.xlsx','reference')]]
    summary=dict(version='native-200W-gains-three-way-1',energie=report,deksoft_original=dek_cases,deksoft_direct_pump=direct_cases,
        reference_variants_D_I_both_retained=True,native_targets_are_not_solver_operands=True,
        normative_targets_modified=False,complete_penb_accepted=False,can_issue=False)
    (OUT/'three-way-gains-comparison.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(json.dumps(dict(energie=[dict(case=c['case'],own=c['own_heating_kwh'],native=c['native_heating_kwh']) for c in energy_cases],deksoft_cases=len(dek_cases)+len(direct_cases),can_issue=False)))


if __name__=='__main__':main()
