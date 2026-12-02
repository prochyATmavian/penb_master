"""Check fresh visible DEK tables against the frozen common-input controls."""
import hashlib,json
from pathlib import Path

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-coupled-norm-2026-11-12'


def number(text):return float(text.replace('\xa0','').replace(' ','').replace(',','.'))


def run():
    target=json.loads((OUT/'vendor-coupled-targets.json').read_text())
    checks=[];hashes={}
    for name,role in [('actual','actual'),('reference','requirement'),('classification','classification')]:
        file=OUT/'deksoft'/f'{name}-tables.json'
        hashes[file.name]=hashlib.sha256(file.read_bytes()).hexdigest()
        rows=[row for table in json.loads(file.read_text()) for row in table]
        labels={'need':'ΣQH,nd (kWh)','gas':'QH (kWh)','auxiliary':'QH,aux (kWh)'}
        for metric,label in labels.items():
            # The final whole-building table; QH is delivered gas in this
            # gas-only control. Earlier rows may belong to individual zones.
            found=[r for r in rows if r and r[0]==label and len(r)==14]
            if not found:raise ValueError(f'Missing visible row {name}/{label}')
            observed=list(map(number,found[-1][1:]))
            expected=target['roles'][role][metric]
            for month,(a,b) in enumerate(zip(observed,expected),1):
                checks.append(dict(role=role,metric=metric,month=month,observed=a,expected=b,passed=a==b))
        zonal=target['zonal']['actual' if role=='actual' else 'reference']
        for metric,label,expected_key in [('temperature','θint,H,výp (°C)','calculation_temperature_c'),('zonal_heat','QH,nd (kWh)','need')]:
            found=[r for r in rows if r and r[0]==label and len(r)==14]
            assert len(found)==2,(name,label,len(found))
            for zid,row in zip(('Z1','Z2'),found):
                for i,b in enumerate(zonal[zid][expected_key]):
                    a=number(row[i+1])
                    checks.append(dict(role=role,zone=zid,metric=metric,month=i+1,observed=a,expected=b,passed=a==b))
    file=OUT/'deksoft/overview-tables.json';hashes[file.name]=hashlib.sha256(file.read_bytes()).hexdigest()
    rows=[r for t in json.loads(file.read_text()) for r in t]
    heating=[r for r in rows if len(r)==8 and r[0]=='vytápění' and not '%'in r[1]]
    for role,row in zip(('actual','requirement','classification'),heating):
        for metric,index in [('heating_need_kwh',2),('gas_kwh',3),('auxiliary_kwh',4),('delivered_kwh',5)]:
            a=number(row[index]);b=target['overview'][role][metric]
            checks.append(dict(role=role,metric='overview.'+metric,observed=a,expected=b,passed=a==b))
    assert len(heating)==3
    result=dict(passed=all(c['passed']for c in checks),checks=checks,captured_tables_sha256=hashes,
        vendor_calculation_id=1013321,
        resubmitted_unchanged_source=True,server_returned_existing_id=True,
        distinct_uncached_computation_claimed=False,
        sensitive_access_urls_saved=False)
    (OUT/'vendor-refresh.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(passed=result['passed'],checks=len(checks))))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':run()
