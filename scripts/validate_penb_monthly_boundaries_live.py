"""Read-only local process proof using pure calculation API; no project writes."""
import hashlib,json,math,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'artifacts/penb-monthly-boundaries-2026-11-12'
checks=[]
for case in ('buffer','coupled'):
    request=json.loads((A/case/'e2e/request.json').read_text())
    expected=json.loads((A/case/'e2e/result.json').read_text())['actual']
    req=urllib.request.Request('http://127.0.0.1:8765/api/penb/monthly-building-heating',
        data=json.dumps(request['comparison']['actual']).encode(),headers={'Content-Type':'application/json'},method='POST')
    with urllib.request.urlopen(req,timeout=30)as response:actual=json.load(response)
    same=math.isclose(actual['annual_heating_need_kwh'],expected['annual_heating_need_kwh'],rel_tol=0.,abs_tol=1e-8)
    core_sha=hashlib.sha256((ROOT/'backend/penb_monthly_balance.py').read_bytes()).hexdigest()
    boundary_sha=hashlib.sha256((ROOT/'backend/penb_monthly_boundaries.py').read_bytes()).hexdigest()
    core_matches=all(z['implementation_sha256']==core_sha for z in actual['zones'].values())
    boundary_matches=actual['monthly_boundary_audit']['implementation_sha256']==boundary_sha
    checks.append(dict(case=case,result_matches_project_E2E=same,core_matches=core_matches,boundary_matches=boundary_matches,
        heat_kwh=actual['annual_heating_need_kwh'],numerical_closed=actual['monthly_boundary_audit']['closed'],
        normative_accepted=actual['monthly_boundary_audit']['normative_acceptance']))
    (A/case/'live-actual.json').write_text(json.dumps(actual,ensure_ascii=False,indent=2)+'\n')
proof=dict(checks=checks,passed=all(c['result_matches_project_E2E'] and c['core_matches'] and c['boundary_matches'] for c in checks),
    no_project_revision_or_job_writes=True,whole_PENB_accepted=False)
(A/'live-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(proof,ensure_ascii=False,indent=2))
if not proof['passed']:raise SystemExit(1)
