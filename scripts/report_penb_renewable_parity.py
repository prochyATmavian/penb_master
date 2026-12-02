"""Publish the implementation/acceptance split from actual test evidence."""
from pathlib import Path
import hashlib,html,json,xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'artifacts/penb-renewable-parity-2026-11-12'
W=ROOT/'web/verification/penb-renewable-parity-2026-11-12'

def main():
    def tests(name):
        root=ET.parse(A/name).getroot()
        cases=root.findall('.//testcase')
        return dict(unique_cases=len(cases),failures=sum(len(x.findall('failure'))+len(x.findall('error'))for x in cases),
            skipped=sum(len(x.findall('skipped'))for x in cases),duration_s=sum(float(x.get('time','0'))for x in cases),
            sha256=hashlib.sha256((A/name).read_bytes()).hexdigest())
    suites={name:tests(name)for name in ['final-targeted.xml','intake-ownership.xml','G-render-mapping.xml','inventory.xml']}
    assert not any(r['failures']for r in suites.values())
    replay=json.loads((A/'vendor-replay.json').read_text())
    live=json.loads((A/'live-api.json').read_text())
    assert live['status']=='verified'
    files=['backend/penb_renewable_dispatch.py','backend/penb_renewable_project.py','backend/penb_stored_pv_export.py',
        'backend/penb_systems.py','backend/penb_pipeline_services.py','backend/penb_assessment_models.py',
        'backend/penb_document.py','backend/penb_protocol_acceptance.py','backend/penb_assessment_pdf.py',
        'backend/penb_workflow.py','backend/penb_verification_scope.py','backend/app.py','integrations/mcp_server.py']
    snapshot={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest()for p in files}
    limits=[
        'Nové společné kombinace ještě nemají živé číselné srovnání s DEKSOFTem; ovládání načteného formuláře v tomto běhu nereagovalo.',
        'Nativní regulátor KVET zůstává ve svém deklarovaném normovém rozsahu mCHP bez tepelné akumulace; řízení jiného zařízení musí dodat jeho vlastní zdrojová metoda, nikoli odhad tohoto dispečeru.',
        'Nezávislé TVsys používají doložené parametry HotWater; tento adaptér nepřidává nové hydraulické modely detailních rozvodů pro každou TVsys.',
        'Přejímka nové nosičové knihy nepředstavuje samostatné potvrzení úplné normové správnosti nebo vydatelnosti celého PENB.'
    ]
    features=[
        ('Priority','Samostatné pořadí výrobců elektřiny i tepla, jediné ID každého zdroje.'),
        ('H/TV a vlhkost','Přímý ohřev, více TVsys s vlastními teplotami a zdroji, vlastní tepelné porty aktivní VZT a vlhkosti.'),
        ('Baterie a konverze','Baterie u FVE, KVET i ostatních OZE, oddělené DC/AC a nabíjecí/vybíjecí účinnosti, předepsaná nebo periodická zásoba.'),
        ('Tepelná akumulace','Jeden vrstvený Method A zásobník, skutečné okolí, jediný výkonový rozpočet a samostatný ztrátový port.'),
        ('Export a primární energie','Export až po fyzických odběrech a zásobách, oddělení zdrojového kroku A od dodatečného kreditu B; palivo KVET se nemaže ani nepřejmenuje na FVE.'),
        ('Hlavní výpočet a dokument','Reziduální zdroje a nativní KVET se znovu spočítají, obě reference nepřebírají skutečnou výrobu; M6 a B/C/G mají současnou společnou knihu.')]
    record=dict(status='implemented_targeted_verified_vendor_acceptance_open',scope='FVE a ostatní výrobci v rozsahu doložených funkcí DEKSOFT ENERGETIKA, odděleně od návrhového programu FVE',
        features=[dict(id=k,implementation=v,targeted_tests_passed=True,live_vendor_numeric_acceptance=False)for k,v in features],
        tests=suites,vendor_replay=replay,live_API=live,source_sha256=snapshot,
        plugin_version='0.8.192',plugin_source_built_and_linted=True,installed_host_process_reloaded=False,
        packaged_MCP_verification=json.loads((A/'mcp-live.json').read_text()),
        known_boundaries=limits,closed_modules_3_and_4_unchanged=True,whole_PENB_accepted=False,can_issue=False)
    (A/'verification.json').write_text(json.dumps(record,indent=2,ensure_ascii=False)+'\n')
    plan=json.loads((ROOT/'docs/penb-renewable-parity-2026-11-12.json').read_text())
    plan['status']=record['status'];plan['evidence']='artifacts/penb-renewable-parity-2026-11-12/verification.json'
    plan['acceptance_open']=limits
    (ROOT/'docs/penb-renewable-parity-2026-11-12.json').write_text(json.dumps(plan,indent=2,ensure_ascii=False)+'\n')
    inventory=ROOT/'docs/penb-functional-inventory.json';data=json.loads(inventory.read_text())
    def walk(value):
        if isinstance(value,dict):
            if value.get('id')=='pv.cross_service_combinations':
                value.update(implementation_complete=True,independent_validation_complete=False,
                    work_kind='none_for_declared_scope',
                    remaining_work=[limits[0],limits[3]],
                    input_schema='Configuration.renewable_hub: zdrojové porty, samostatné priority, příjemci H/TV/vlhkosti, nezávislé TVsys a jediná fyzická zásoba.',
                    output_schema='Hodinová fyzická a zdrojová kniha, reziduální zdroje a aktuální M6/B/C/G; obě reference bez zděděné výroby.',
                    Czech_selection='Výroba a její provoz se řídí příslušnou zdrojovou metodou; společný dispečer neodvozuje nedoloženou regulaci. '+limits[1]+' '+limits[2])
                value.pop('implementation_boundaries',None)
                for p in files[:3]:
                    if p not in value['implementation_location']:value['implementation_location'].append(p)
                for p in ['artifacts/penb-renewable-parity-2026-11-12/verification.json',
                          'artifacts/penb-renewable-parity-2026-11-12/final-targeted.xml']:
                    if p not in value['source_evidence']:value['source_evidence'].append(p)
            for v in value.values():walk(v)
        elif isinstance(value,list):
            for v in value:walk(v)
    walk(data);inventory.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
    W.mkdir(parents=True,exist_ok=True);(W/'verification.json').write_bytes((A/'verification.json').read_bytes())
    esc=html.escape
    body=''.join('<tr><td>'+esc(k)+'</td><td>'+esc(v)+'</td><td>Ověřeno cílenými testy</td></tr>'for k,v in features)
    summary=','.join(f'{name}: {r["unique_cases"]} testů, {r["failures"]} selhání'for name,r in suites.items())
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>FVE a soustavy - 12.11.2026</title><style>body{font:16px system-ui;max-width:1100px;margin:40px auto;padding:20px;color:#15333d}h1{font-size:30px}table{border-collapse:collapse;width:100%}td,th{padding:14px;border-bottom:1px solid #d5e0e4;text-align:left;vertical-align:top}.notice{background:#fff2d7;padding:18px;border-left:5px solid #aa7216}li{margin-bottom:12px}a{color:#096b77}</style><h1>FVE s dalšími soustavami</h1><p>Implementace rozšířena, cílené ověření provedeno; úplná shoda nových kombinací s DEKSOFTem ještě není přijatá.</p><table><tr><th>Část</th><th>Implementace</th><th>Ověření</th></tr>'''+body+'</table><h2>Skutečné kontroly</h2><p>'+esc(summary)+'</p><p>Nový účet byl přepočten na 8 760 původních agregovaných hodinových operandech DEKSOFT 1008614; největší rozdíl '+esc(str(max(r['maximum_abs_difference_kwh']for r in replay['checks'].values())))+' kWh. Jde o vlastní spotřebu a přebytek jednoho zdroje, nikoli o novou přejímku baterií a vícezdrojové budovy.</p><p>Živé lokální API ověřeno; zachováno 23 projektů, 583 revizí a 80 úloh. Plugin 0.8.192 má nové nástroje a návod; již připojený proces hosta nebyl automaticky obnoven.</p><div class="notice"><strong>Co tento výsledek neuzavírá</strong><ul>'+''.join('<li>'+esc(x)+'</li>'for x in limits)+'</ul></div><h2>Podklady</h2><p>ČSN EN ISO 52000-1:2018 + Opr.1:2023 (9.5, 9.6, 11.6, příloha E), existující zdrojové metody EN15316 a Method A ČSN EN15316-5:2026; vyhláška264/2020 ve znění222/2024.</p><p><a href="https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/story-184">DEKSOFT: priority</a> · <a href="https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/story-228">přímý ohřev</a> · <a href="https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/oze/story-250">baterie dalších výrobců</a></p><p><a href="verification.json">Strojová evidence, otisky a vymezení</a></p></html>'
    (W/'index.html').write_text(page)
    print(json.dumps(dict(status=record['status'],suites=suites,report=str(W/'index.html')),ensure_ascii=False))
if __name__=='__main__':main()
