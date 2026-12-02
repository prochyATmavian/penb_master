"""Live pure API proof for all3 roles; no stored projects or jobs are changed."""
import copy,hashlib,json,math,urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-coupled-norm-2026-11-12'


def run():
    core=hashlib.sha256((ROOT/'backend/penb_monthly_balance.py').read_bytes()).hexdigest()
    extension=hashlib.sha256((ROOT/'backend/penb_monthly_boundaries.py').read_bytes()).hexdigest()
    checks=[]
    for case in ('','buffer','coupled'):
        request=json.loads((OUT/case/'e2e/request.json').read_text())
        expected=json.loads((OUT/case/'e2e/result.json').read_text())
        for role in ('actual','classification','requirement'):
            payload=copy.deepcopy(request['comparison']['actual']if role=='actual'else request['comparison'][role]['building'])
            book=expected['actual']if role=='actual'else expected['references'][role]['building']
            if role!='actual':
                # Repeat the project adapter's already documented reference
                # exterior operands, not the unnormalized user-side template.
                for zid,z in payload['zones'].items():
                    env=book['zones'][zid]['envelope_inputs']
                    u={s['id']:s['u_w_m2k']for s in env['exterior']}
                    for surface in z['surfaces']:surface['u_w_m2k']=u[surface['id']]
                    z['outdoor_bridges_w_k']=env['outdoor_bridges_w_k']
                if payload.get('external_unconditioned'):
                    # The project adapter also rebuilds the reference's own
                    # interface junction H. Retain that normalized operand.
                    payload['external_unconditioned']=copy.deepcopy(
                        book['monthly_boundary_audit']['unconditioned_inputs'])
            req=urllib.request.Request('http://127.0.0.1:8765/api/penb/monthly-building-heating',
                data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
            with urllib.request.urlopen(req,timeout=30)as response:actual=json.load(response)
            heat=math.isclose(actual['annual_heating_need_kwh'],book['annual_heating_need_kwh'],rel_tol=0.,abs_tol=1e-8)
            energy=math.isclose(actual['delivered_energy']['annual_delivered_kwh'],book['delivered_energy']['annual_delivered_kwh'],rel_tol=0.,abs_tol=1e-8)
            hashes=all(z['implementation_sha256']==core for z in actual['zones'].values())
            if case:hashes &= actual['monthly_boundary_audit']['implementation_sha256']==extension
            checks.append(dict(case=case or'baseline',role=role,heat_matches_project_E2E=heat,
                delivered_matches_project_E2E=energy,implementation_hashes_match=hashes,
                heat_kwh=actual['annual_heating_need_kwh'],passed=heat and energy and hashes))
            (OUT/case/f'live-{role}.json').write_text(json.dumps(actual,ensure_ascii=False,indent=2)+'\n')
    report=dict(passed=all(c['passed']for c in checks),checks=checks,no_project_revision_or_job_writes=True,
        core_sha256=core,extension_sha256=extension,whole_PENB_accepted=False)
    (OUT/'live-proof.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':run()
