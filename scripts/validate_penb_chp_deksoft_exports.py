"""Read native CHP exports; report definitions and hours, never fit an engine."""
import argparse,gzip,hashlib,json,math
from pathlib import Path
import openpyxl


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def columns(path,sheet,required):
    book=openpyxl.load_workbook(path,read_only=True,data_only=True)
    try:
        ws=book[sheet];it=ws.iter_rows(values_only=True)
        labels=next(it);keys=next(it);units=next(it)
        positions={key:keys.index(key) for key in required}
        assert keys[0]=='Yhour' and units[0]=='-'
        out={key:[] for key in required}
        for i,row in enumerate(it,1):
            assert row[0]==i
            for key,index in positions.items():
                assert units[index]=='W',(key,units[index])
                value=row[index]
                # A missing native value is not evidence of zero demand.
                assert type(value) in (int,float) and math.isfinite(value),(sheet,key,i,value)
                out[key].append(value/1000.)
        assert i==8760
        return out
    finally:book.close()


def compare(a,b):
    assert len(a)==len(b)==8760
    delta=[y-x for x,y in zip(a,b)]
    return dict(own_kwh=math.fsum(a),native_kwh=math.fsum(b),native_minus_own_kwh=math.fsum(delta),
        max_absolute_hourly_difference_kwh=max(map(abs,delta)),
        signed_hourly_differences_cancel_in_annual_sum=math.fsum(map(abs,delta))>abs(math.fsum(delta)))


def main(source,own,out):
    actual=source/'data_hodnocena_budova_1008836 (1).xlsx'
    files={'actual':actual,'classification':source/'data_referencni_budova_klasifikace_1008836 (1).xlsx',
        'requirement':source/'data_referencni_budova_pozadavek_1008836 (1).xlsx'}
    result=dict(schema='native-CHP-exports-definition-and-hour-audit-1',files={k:dict(path=str(v),sha256=sha(v)) for k,v in files.items()},cases={})
    for role,path in files.items():
        heat=columns(path,'Z1',['Phi_HC_ld_un_ztc_t'])['Phi_HC_ld_un_ztc_t']
        row=json.loads(gzip.decompress((own/(role+'-result.json.gz')).read_bytes()))
        thermal=[math.fsum(max(v['power_w'],0.) for v in h['zones'].values())/1000 for h in row['thermal']['hourly']]
        result['cases'][role]=dict(heating=compare(thermal,[max(v,0.) for v in heat]))
    plant=columns(actual,'KVET1',['Q_H_gen','Q_W_gen'])
    el=columns(actual,'KVET-1',['Qel','Qel_in','Qel_exp','Q_SUM_el'])
    fuel=math.fsum(plant['Q_H_gen'])+math.fsum(plant['Q_W_gen'])
    grid=math.fsum(a-b for a,b in zip(el['Q_SUM_el'],el['Qel_in']))
    export=math.fsum(el['Qel_exp'])
    result['native_physical']=dict(fuel_kwh=fuel,gross_electricity_kwh=math.fsum(el['Qel']),
        EPB_self_use_kwh=math.fsum(el['Qel_in']),EPB_grid_input_kwh=grid,grid_export_kwh=export,
        EPB_only_fuel_plus_grid_import_kwh=fuel+grid,
        unique_fuel_grid_minus_export_primary_expression_kwh=fuel+grid*2.1-export*2.1)
    result.update(input_equivalence_accepted=False,whole_PENB_parity_accepted=False,
        observations=['The standalone no-PV native export has its own hashed bytes; the vendor reused output ID1008836 for changed files.',
            'Only native watts are converted to kWh for one-hour records; no correction, fitted source operand or acceptance tolerance is introduced.',
            'The original authored source case includes non-EPB electricity while the native comparison bus treats appliances as internal gains only; use the explicitly separate EPB-only own variant for source accounting.',
            'A national delivered-energy convention is not inferred from a physical import sum; formal protocol, primary matrix and export definitions must be reconciled separately.'],can_issue=False)
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2,ensure_ascii=False));print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('native',type=Path);parser.add_argument('own',type=Path);parser.add_argument('out',type=Path);a=parser.parse_args();main(a.native,a.own,a.out)
