"""Immutable monthly kernels -> source-bound A–K -> PDF/ZIP -> exact replay.

Uses independent authored synthetic schedules, never a real-property PENB.
Commercial targets are frozen observations; no new vendor run is claimed.
"""
import ast,hashlib,json,sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from pytest import MonkeyPatch
from fastapi.testclient import TestClient
from pypdf import PdfReader

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend.app import app
from backend import penb_monthly_document as document
from test_penb_monthly_complete_document import prepared

OUT=ROOT/'artifacts/penb-monthly-complete-2026-11-12'


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    rows=[]
    for name,case,services,sale,shared in [
        ('new-building','baseline',False,False,False),('sale-coupled','coupled',False,True,False),
        ('unheated','buffer',False,False,False),('four-services','baseline',True,False,False),
        ('shared-heating-dhw','baseline',True,False,True),('ground','ground',False,False,False)]:
        folder=OUT/name;folder.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix='penb-complete-document-')as temp,MonkeyPatch.context()as mp:
            doc,request=prepared(Path(temp),mp,case=case,services=services,sale=sale,shared=shared)
            save(folder/'project.json',doc.model_dump(mode='json'));save(folder/'request.json',request)
            for original in (Path(temp)/'evidence').rglob('*.txt'):
                target=folder/'originals'/original.relative_to(Path(temp)/'evidence'/doc.id)
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(original.read_bytes())
            url='/api/projects/'+doc.id+'/penb/monthly-document'
            with TestClient(app,base_url='http://127.0.0.1:8765')as client:
                response=client.post(url,json=request);response.raise_for_status();package=response.json()
                assert package['content_complete'],package['missing']
                save(folder/'result.json',package)
                pdf=client.post(url+'/pdf',json=request);pdf.raise_for_status()
                (folder/'penb.pdf').write_bytes(pdf.content)
                archive=client.post(url+'/bundle',json=request);archive.raise_for_status()
                (folder/'podklady.zip').write_bytes(archive.content)
                replay=client.post(url+'/verify',json=dict(request=request,protocol_sha256=package['protocol_sha256'],
                    pdf_sha256=hashlib.sha256(pdf.content).hexdigest()))
                replay.raise_for_status();save(folder/'replay.json',replay.json())
                text='\n'.join(p.extract_text()for p in PdfReader(BytesIO(pdf.content)).pages)
                (folder/'pdf-text.txt').write_text(text)
                assert all(letter+' · '+r['title'].upper()in text for letter,r in package['protocol']['sections'].items())
                assert not any(package['protocol']['signature_block'].values())
        calculation=package['calculation']
        rows.append(dict(case=name,pages=len(PdfReader(BytesIO(pdf.content)).pages),content_complete=True,
            protocol_reproduced=replay.json()['protocol_reproduced'],pdf_reproduced=replay.json()['pdf_reproduced'],
            actual_heat_kwh=calculation['actual']['annual_heating_need_kwh'],
            delivered_kwh=calculation['actual']['delivered_energy']['annual_delivered_kwh'],
            primary_kwh=calculation['actual']['delivered_energy']['annual_nonrenewable_primary_kwh'],
            pdf_sha256=hashlib.sha256(pdf.content).hexdigest(),synthetic_not_real_property=True))
        # Read the historical vendor targets only after the new PDF is ready.
        if not services and case in ('baseline','buffer'):
            control=ROOT/'artifacts/penb-monthly-boundaries-2026-11-12'
            target=json.loads((control/('vendor-targets.json'if case=='baseline'else'vendor-buffer-targets.json')).read_text())
            checks=[];not_applicable=[]
            for role,series in target['roles'].items():
                if role!='actual'and role not in calculation['references']:
                    not_applicable.append(dict(role=role,reason='Sale/rent scenario has no new-building requirement reference.'));continue
                book=calculation['actual']if role=='actual'else calculation['references'][role]['building']
                own=dict(need=[x['heating_need_kwh']for x in book['monthly']],
                    gas=[x['carrier_kwh_by_service']['heating']['gas']for x in book['delivered_energy']['monthly']],
                    auxiliary=[x['auxiliary_kwh_by_service']['heating']for x in book['delivered_energy']['monthly']])
                for metric,printed in series.items():
                    if metric not in own:continue
                    for index,(value,expected)in enumerate(zip(own[metric]+[sum(own[metric])],printed)):
                        checks.append(dict(role=role,metric=metric,month=index+1,own=value,printed=expected,
                            tolerance_kwh=.500001,passed=abs(value-expected)<=.500001))
            for role,overview in target.get('overview',{}).items():
                if role!='actual'and role not in calculation['references']:continue
                book=calculation['actual']if role=='actual'else calculation['references'][role]['building']
                energy=book['delivered_energy']
                values=dict(heating_need_kwh=book['annual_heating_need_kwh'],
                    gas_kwh=sum(x['carrier_kwh_by_service']['heating']['gas']for x in energy['monthly']),
                    auxiliary_kwh=sum(x['auxiliary_kwh_by_service']['heating']for x in energy['monthly']),
                    delivered_kwh=energy['annual_delivered_kwh'],primary_kwh=energy['annual_nonrenewable_primary_kwh']if role=='actual'else
                    calculation['references'][role]['primary']['nonrenewable_primary_reference_kwh'])
                for metric,expected in overview.items():
                    value=values[metric];checks.append(dict(role=role,metric='overview.'+metric,own=value,
                        printed=expected,tolerance_kwh=.5,passed=abs(value-expected)<=.5))
            if case=='buffer':
                for role in ('actual','classification','requirement'):
                    book=calculation['actual']if role=='actual'else calculation['references'][role]['building']
                    expected=target['intermediates']['actual'if role=='actual'else'reference']
                    for index,row in enumerate(book['zones']['Z1']['monthly']):
                        state=next(x for x in book['monthly_boundary_audit']['states']if x['month']==index+1)
                        values=dict(unheated_temperature_c=state['neighbours']['annex']['temperature_without_gains_c'],
                            time_constant_h=row['time_constant_h'],outdoor_and_buffer_conductance_w_k=80.*165000./(3600.*row['time_constant_h']))
                        for metric,value in values.items():
                            printed=expected[metric][index]if isinstance(expected[metric],list)else expected[metric]
                            tolerance=.005001 if metric=='unheated_temperature_c'else .050001
                            checks.append(dict(role=role,metric=metric,month=index+1,own=value,printed=printed,
                                tolerance=tolerance,passed=abs(value-printed)<=tolerance))
            assert checks and all(c['passed']for c in checks)
            save(folder/'frozen-deksoft-comparison.json',dict(checks=checks,passed=True,
                vendor_calculation_id=target['calculation_id'],not_applicable=not_applicable,new_vendor_run_claimed=False))
    frozen=json.loads((OUT/'before/hashes.json').read_text())
    preserved={name:hashlib.sha256((ROOT/'backend'/name).read_bytes()).hexdigest()==frozen['backend/'+name]
        for name in document.PROTECTED}
    # A concurrent hourly-preview-only change is preserved, never reverted.
    # Monthly PDF helpers must remain identical; no closed calculation change
    # can pass this exception. Record the full-file mismatch transparently.
    old_pdf=(OUT/'before/penb_assessment_pdf.py').read_text()
    now_pdf=(ROOT/'backend/penb_assessment_pdf.py').read_text()
    defs=lambda value:{n.name:ast.dump(n,include_attributes=False)for n in ast.parse(value).body
        if isinstance(n,(ast.FunctionDef,ast.ClassDef))}
    a,b=defs(old_pdf),defs(now_pdf)
    changed=[k for k in a if a[k]!=b.get(k)]
    assert not any(not same for name,same in preserved.items()if name!='penb_assessment_pdf.py'),preserved
    assert set(changed)<= {'create_client_pdf'},changed
    before=json.loads((OUT/'before/penb-functional-inventory.json').read_text())
    after=json.loads((ROOT/'docs/penb-functional-inventory.json').read_text())
    lookup={l['id']:l for l in after['leaves']}
    differences={l['id']:{key:dict(before=value,after=lookup[l['id']].get(key))
        for key,value in l.items()if value!=lookup[l['id']].get(key)}
        for l in before['leaves']if lookup[l['id']]!=l}
    assert set(differences)<= {'pv.cross_service_combinations'},differences
    assert all(lookup[l['id']][key]==l[key]for l in before['leaves']
        for key in ('implementation_complete','independent_validation_complete','work_kind'))
    assert all(lookup[l['id']]==l for l in before['leaves']if l['area']=='monthly')
    save(OUT/'concurrent-unrelated-inventory-delta.json',differences)
    preservation=dict(protected_files_byte_identical=preserved,
        concurrent_hourly_pdf_preview_change_preserved=changed,
        monthly_pdf_and_graphic_helpers_AST_unchanged=all(a[k]==b[k]for k in a if k!='create_client_pdf'),
        every_existing_monthly_inventory_leaf_exactly_unchanged=True,
        every_existing_closure_state_preserved=True,
        concurrent_unrelated_inventory_metadata_change=list(differences),
        previously_closed_leaves_preserved=sum(l['implementation_complete']for l in before['leaves']))
    save(OUT/'preservation.json',preservation)
    report=dict(passed=True,scenarios=rows,preservation=preservation,implementation_sha256=document.hashes(),
        verification_scope='Source-bound synthetic numerical/document E2E, not blanket independent CSN acceptance',
        new_vendor_run_claimed=False,previous_coupled_normative_closure_preserved=True,
        commercial_parity_for_coupled_setback=False,whole_PENB_accepted=False,can_issue=False,
        specialist_fields_blank=True,enex_official_submission_deferred_by_user=True)
    save(OUT/'verification.json',report)
    print(json.dumps(dict(passed=True,scenarios=rows,preserved=preservation),ensure_ascii=False,indent=2))


if __name__=='__main__':run()
