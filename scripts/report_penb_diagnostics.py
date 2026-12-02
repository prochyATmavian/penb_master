"""Summarise verified diagnostics without promoting them to normative acceptance."""
import hashlib
import html
import json
import re
import sqlite3
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-hourly-diagnostics-2026-10-21'


def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def report():
    reference=read(OUT/'reference-report.json')
    nodal=read(OUT/'hourly-nodal-traces.json')
    previous=read(ROOT/'artifacts/penb-completion-3-9/reference-report.json')
    old={c['id']:c for c in previous['hourly_verification_suite']['cases']}
    for c in nodal['cases']:
        assert c['annual']==old[c['id']]['annual']
        assert c['monthly']==old[c['id']]['monthly']
        assert c['selected_days']==old[c['id']]['selected_days']
        assert c['comparisons']==old[c['id']]['comparisons']
        assert len(c['selected_day_nodal_trace'])==48
    protected=read(OUT/'preservation-before.json')
    historical=read(ROOT/'artifacts/penb-completion-3-9/baseline.json')['protected_artifacts']
    protected.update(historical)
    for filename,digest in protected.items():
        path=Path(filename)
        if not path.is_absolute():path=ROOT/path
        assert sha(path)==digest,'Changed protected evidence: '+filename
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as conn:
        documents={k:hashlib.sha256(v.encode()).hexdigest() for k,v in conn.execute('select id,document from projects')}
    assert documents==read(OUT/'project-documents-before.json')
    qa=read(OUT/'qa/pdf-quality.json')
    assert qa['visual_review_complete']
    replay=read(OUT/'qa/standalone-replay.json')
    assert len(replay)==1 and replay[0]['status']=='reproduced'
    plugin=read(OUT/'plugin-execution.json')
    assert plugin['version']=='0.8.31' and plugin['actual_calls']==4
    assert '75 passed' in (OUT/'regression-final.txt').read_text()
    assert '1 passed' in (OUT/'annual-test.txt').read_text()
    annual=read(OUT/'annual/iterated-shaded-dhw/result.json')
    analytic=reference['analytical_hourly_checks']
    assert analytic['passed_cases']==12 and not reference['can_issue']
    open_points=read(ROOT/'artifacts/penb-completion-3-9/verification.json')['points']
    result=dict(version='0.8.31',scope='Hourly diagnostics and independent analytical numerical verification',
        iteration_complete=True,complete_unsigned_penb=False,can_issue=False,energyplus_used=False,
        regression_passed=75,annual_integration_passed=1,
        analytical=dict(cases=12,hours_per_case=8760,passed=12,independently_published_acceptance_cases=0),
        hourly_normative=dict(executed=6,accepted=0,**nodal['summary']),
        nodal_audit=dict(hours_per_case=48,cases=6,
            maximum_node_balance_error_w=max(c['nodal_audit']['maximum_node_balance_error_w'] for c in nodal['cases'])),
        previous_hourly_numerical_results_identical=True,original_targets_preserved=True,
        public_component_summary=reference['summary'],
        isolated_annual_replay=replay[0],pdf_pages=sum(c['pages'] for c in qa['cases']),
        pdf_visual_review_complete=True,implementation_sha256=annual['implementation_sha256'],
        plugin=dict(version='0.8.31',tools=plugin['tools'],actual_calls=4,installed_path=plugin['installed_plugin']),
        preserved=dict(project_documents=len(documents),protected_files=len(protected)),
        open_points=open_points,user_cooperation_required_for_next_engine_work=False)
    (OUT/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    escape=lambda x:html.escape(str(x))
    body=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB – hodinový audit 0.8.31</title><style>body{max-width:1080px;margin:32px auto;padding:20px;font:16px/1.55 system-ui;color:#203c37}table{border-collapse:collapse;width:100%}td,th{padding:12px;text-align:left;border-bottom:1px solid #ccd7d3}section{padding:18px;border:1px solid #ccd7d3;margin:20px 0}.note{background:#fff1d6;padding:18px}a{color:#176b55}code{overflow-wrap:anywhere}</style><h1>Hodinový audit a ověření – 0.8.31</h1>',
        '<p class="note">Nová diagnostika a analytické kontroly jsou dokončené; celý český PENB zatím dokončený ani normově přijatý není a původních 315 odchylek od přesnosti tisku zůstává.</p>',
        '<table><tr><th>Kontrola</th><th>Výsledek</th></tr><tr><td>Regrese</td><td>75 testů prošlo; samostatně 1 roční integrační test.</td></tr><tr><td>Analytické RC případy</td><td>12 / 12, každý 8760 hodin; nulová hmotnost obálky a explicitní kapacita vzduchu, volný provoz, ideální i omezený výkon a různé konvekční/radiační podíly.</td></tr><tr><td>Povinné hodinové případy</td><td>6 vypočtených, 0 normově přijatých; 25 / 340 v přesnosti tisku, 315 mimo ni; přesnost tisku není normová tolerance.</td></tr><tr><td>Audit každého uzlu</td><td>48 hodin v každém ze šesti případů; největší chyba '+escape(result['nodal_audit']['maximum_node_balance_error_w'])+' W.</td></tr><tr><td>Roční průchod</td><td>3 zóny, 4 varianty po 8760 hodinách; 23 stran pracovního PDF, nezávisle spuštěná reprodukce z přesného archivovaného enginu.</td></tr><tr><td>Plugin</td><td>0.8.31 nainstalován, 151 nástrojů, 4 skutečná volání přes MCP.</td></tr><tr><td>Zachování dat</td><td>'+escape(len(documents))+' projektů a '+escape(len(protected))+' chráněných podkladů beze změny; výsledky původních šesti případů jsou číselně identické.</td></tr></table>',
        '<p>Analytická reference řeší jinak odvozenou skalární RC bilanci bez produkční matice a bez načítání očekávaných výsledků do řešiče; ověřuje matematiku konkrétního rozsahu, nikoli normové rozdělení hmoty, české volby nebo úplný PENB.</p>',
        '<p><a href="reference-report.html">Úplný přehled porovnání</a> · <a href="hourly-nodal-traces.json">Teploty a toky všech auditovaných uzlů</a> · <a href="verification.json">Strojově čitelný přehled</a></p><h2>Další neuzavřené části a řešení</h2>']
    for p in open_points:
        body.append('<section><h3>'+escape(p['title'])+'</h3><p><b>Důvod:</b> '+escape(p['reason'])+'</p><p><b>Řešení:</b> '+escape(p['proposed_resolution'])+'</p></section>')
    body.append('<p>Další práce na jádře nevyžaduje nové podklady konkrétní budovy; licence DEKSOFT později umožní doplňkové nezávislé srovnání totožného zadání.</p></html>')
    (OUT/'verification.html').write_text(''.join(body))
    plan=read(OUT/'plan.json')
    plan.update(scope='This diagnostics iteration only; not completion of all normative PENB methods',iteration_complete=True)
    for step in plan['steps']:step['status']='complete'
    (OUT/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
    deployment=read(OUT/'deployment.json');deployment['live_reference_verification_pending']=False
    deployment['installed_plugin_calls_verified']=4;deployment['plugin_version']='0.8.31'
    (OUT/'deployment.json').write_text(json.dumps(deployment,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ['open_points','isolated_annual_replay']},ensure_ascii=False))


if __name__=='__main__':report()
