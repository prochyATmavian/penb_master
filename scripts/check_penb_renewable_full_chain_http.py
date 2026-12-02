"""Read-only checks of the updated loopback contract and report artifacts."""
from pathlib import Path
import hashlib,json,urllib.request
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-renewable-full-chain-2026-11-12'
BASE='http://127.0.0.1:8765'

def main():
    with urllib.request.urlopen(BASE+'/api/penb/accounting/renewable-dispatch/contract',timeout=20)as h:
        c=json.load(h)
    props=c['project_schema']['properties']
    assert 'electricity_dispatch_boundary'in props and'grid_export_benefit_limit'in props
    result=dict(contract_has_explicit_assessment_boundary=True,contract_has_optional_export_waiver=True,links={})
    names=['index.html','verification.json','penb-mapa-modulu-a-predani-dat.pdf']
    names+=[case+'-pracovni-PENB.pdf'for case in ['PV_TV','PV_BAT_TV','PV_CHP_TV','PV_CHP_BAT_TV']]
    for name in names:
        with urllib.request.urlopen(BASE+'/verification/penb-renewable-full-chain-2026-11-12/'+name,timeout=15)as h:
            b=h.read();assert b
            result['links'][name]=dict(status=h.status,bytes=len(b),sha256=hashlib.sha256(b).hexdigest())
    (OUT/'live-http-check.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(links_passed=len(names),current_API_fields_verified=True)))

if __name__=='__main__':main()
