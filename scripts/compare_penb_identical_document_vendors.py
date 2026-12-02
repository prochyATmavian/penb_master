"""Read original native exports AFTER the identical-input HTTP/PDF runs.

Bundled Python with openpyxl. No simulation, target fitting or tolerance claim.
"""
import argparse,csv,gzip,hashlib,json,math,sys,zipfile
from pathlib import Path
import numpy as np
import openpyxl

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from compare_penb_vendors_common import native_csv,column


def compare(output,path):
    native=ROOT/'artifacts/penb-vendor-full-chain-2026-10-22'
    seal=json.loads((native/'final-manifest.json').read_text())
    sources=[]
    def original(relative):
        p=native/relative;actual=hashlib.sha256(p.read_bytes()).hexdigest()
        if actual!=seal['files'][relative]:raise ValueError('Preserved native source changed: '+relative)
        sources.append(dict(path=str(p.relative_to(ROOT)),sha256=actual))
        return p
    blocks=native_csv(original('energie-clean/Demo LT 2026_HodinovaData_Zona01.csv'))
    dek={}
    for case,file in [('actual','actual.xlsx'),('reference','reference-classification.xlsx')]:
        w=openpyxl.load_workbook(original('deksoft/normalized-pump/'+file),read_only=True,data_only=True)
        rows=list(w['Z1'].values);w.close()
        if rows[1][6]!='Phi_HC_ld_un_ztc_t' or [r[0] for r in rows[3:]]!=list(range(1,8761)):
            raise ValueError('Native DEK hours or quantity changed')
        dek[case]=np.array([float(r[6]) for r in rows[3:]])
    comparisons=[];annual=[]
    for mass in ['D','I']:
        folder=path/('reference-'+mass)
        result=json.loads((folder/'result.json').read_text())
        with zipfile.ZipFile(folder/'replay.zip') as archive:
            for case,index in [('actual',1),('reference',2)]:
                rows=list(csv.DictReader(gzip.decompress(archive.read(case+'-zones.csv.gz')).decode().splitlines()))
                if len(rows)!=8760 or [int(r['hour_of_year']) for r in rows]!=list(range(1,8761)) or {r['zone_id'] for r in rows}!={'Z1'}:
                    raise ValueError('Own HTTP export has incomplete hours')
                own=np.array([float(r['power_w']) for r in rows])
                for label,values in [('DEKSOFT',dek[case]),('Energie2026.0LT',column(blocks[index],'Energy need for heating [Wh]'))]:
                    delta=own-values
                    comparisons.append(dict(reference_distribution=mass,case=case,vendor=label,hours=8760,
                        own_need_kwh=math.fsum(own)/1000,native_need_kwh=math.fsum(values)/1000,
                        annual_difference_kwh=math.fsum(delta)/1000,maximum_hourly_difference_wh=float(max(abs(delta))),
                        rms_hourly_difference_wh=float(np.sqrt(np.mean(delta**2))),
                        on_off_disagreements=int(np.count_nonzero((own>1e-6)!=(values>1e-6)))))
                system=result['cases'][case]['systems']
                for ownkey,label in [('annual_delivered_kwh','Total energy use [Wh]'),('annual_nonrenewable_primary_kwh','Non-renewable primary energy use [Wh]')]:
                    expected=math.fsum(column(blocks[index],label))/1000
                    annual.append(dict(reference_distribution=mass,case=case,metric=ownkey,vendor='Energie2026.0LT',
                        own=system[ownkey],native=expected,difference=system[ownkey]-expected))
    data=dict(source_files=sources,thermal_comparisons=comparisons,annual_system_comparisons=annual,
        compared_http_outputs_not_kernel_shortcut=True,source_results_used_as_model_operands=False,
        vendor_exports_recalculated_this_campaign=False,complete_czech_penb_accepted=False,
        source_scope='Same original2026-10-22 native runs; controlled zero-use profile, no claim of statutory use or full-system validation.',
        unresolved_issues=['Reference mass-distribution convention remains an explicit alternative.',
            'Nonzero DHW, ventilation, cooling, PV and storage are absent from this control.',
            'Six ISO published-table discrepancies remain unaccepted.'])
    output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(comparisons,ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--path',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();compare(a.output,a.path)
