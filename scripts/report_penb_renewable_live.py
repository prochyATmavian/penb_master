"""Publish only the measured native/component acceptance and preserved scope."""
from pathlib import Path
import hashlib
import html
import json
import shutil
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'artifacts/penb-renewable-deksoft-2026-11-12'
W=ROOT/'web/verification/penb-renewable-deksoft-2026-11-12'
CASES=['PV_TV','PV_BAT_TV','PV_CHP_TV','PV_CHP_BAT_TV','PV_CHP_BAT_ALT']
IDS=[1013287,1013290,1013285,1013282,1013296]


def main():
    r=json.loads((A/'comparison.json').read_text())
    assert all(r['cases'][k]['accepted']for k in CASES)
    blind=json.loads((A/'ALT-blind-verification.json').read_text());assert blind['accepted']
    live=json.loads((A/'live-ALT-api.json').read_text());assert live['status']=='verified'
    tests=ET.parse(A/'targeted.xml').getroot().findall('.//testcase')
    assert tests and not any(t.findall('failure')or t.findall('error')or t.findall('skipped')for t in tests)
    before=json.loads((A/'initial-source-sha256.json').read_text())
    current={k:hashlib.sha256((ROOT/k).read_bytes()).hexdigest()for k in before}
    untouched=[k for k in before if before[k]==current[k]]
    assert set(untouched)==set(before)-{'backend/penb_renewable_dispatch.py'}
    baseline=json.loads((A/'comparison-before-normalization.json').read_text())
    limitations=[
        'Jde o shodu zdrojového dispečinku hodnocené budovy na společných potřebách; hodinové potřeby vytápění a elektřiny převzaté z DEKSOFTu izolují soustavy a neprokazují nezávislou předpověď obálky ani obě reference.',
        'Počáteční vzorek a cesta exportu přes AC/DC/AC jsou výslovné konvence ověřené pro DEKSOFT 8.1.4, nikoli nově odvozené české normové výchozí hodnoty; původní fyzická varianta AC bypass zůstává dostupná.',
        'Tento běh nepřijímá úplné národní účtování B/C ani vydatelnost celého PENB; ověřen je provoz zdrojů, hodinové teplo TV, palivo, elektrická vlastní spotřeba, vybíjení a fyzický export.',
        'Nativní DKP kopie zůstávají zachované na serveru DEKSOFT pod samostatnými názvy; lokálně jsou původní XLSX, hodinové porovnání a readbacky vybraných řídicích polí, nikoli dešifrované zadání.'
    ]
    receipt=dict(status='fresh_native_source_port_comparison_accepted',native_version='ENERGETIKA 8.1.4',
        native_law_setting='264/2020 ve znění 222/2024',cases={k:dict(output_id=i,
        native_case=f'REBUILD_REN_{k}_20261112.dkp',**r['cases'][k])for k,i in zip(CASES,IDS)},
        policy_sha256=hashlib.sha256((A/'frozen-policy.json').read_bytes()).hexdigest(),
        blind_prediction=blind,live_API=live,targeted_test_count=len(tests),targeted_tests_failed=0,
        baseline_CHP_export_difference_kwh=baseline['cases']['PV_CHP_BAT_TV']['metrics']['CHP_export']['own_minus_native_kwh'],
        source_sha256=current,unchanged_files=untouched,closed_modules_3_and_4_unchanged=True,
        known_boundaries=limitations,full_building_parity=False,whole_PENB_accepted=False,can_issue=False)
    if (A/'map/map-preservation.json').exists():
        receipt['map']=json.loads((A/'map/map-preservation.json').read_text())
    receipt['native_export_files']={f.name:hashlib.sha256(f.read_bytes()).hexdigest()for f in A.glob('*.xlsx')}
    receipt['report']='web/verification/penb-renewable-deksoft-2026-11-12/index.html'
    (A/'verification.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    plan_path=A/'plan.json'
    if not (A/'initial-plan.json').exists():shutil.copy2(plan_path,A/'initial-plan.json')
    phase=json.loads(plan_path.read_text());phase.update(no_live_vendor_calculation_yet=False,
        status=receipt['status'],numeric_criteria_to_be_frozen_after_operand_readback_before_scoring=False,
        frozen_numeric_policy='frozen-policy.json',evidence='verification.json',
        closed_modules_3_and_4_unchanged=True)
    plan_path.write_text(json.dumps(phase,ensure_ascii=False,indent=2)+'\n')
    inventory=ROOT/'docs/penb-functional-inventory.json';data=json.loads(inventory.read_text())
    leaf=next(x for x in data['leaves']if x['id']=='pv.cross_service_combinations')
    leaf['remaining_work']=[limitations[0],limitations[2]]
    leaf['input_schema']='Configuration.renewable_hub: oddělené priority, porty H/TV/vlhkosti; baterie má výslovnou cestu exportu a konvenci počátečního vzorku.'
    for p in ['artifacts/penb-renewable-deksoft-2026-11-12/verification.json',
              'artifacts/penb-renewable-deksoft-2026-11-12/ALT-blind-verification.json',
              'tests/test_penb_renewable_topology.py']:
        if p not in leaf['source_evidence']:leaf['source_evidence'].append(p)
    # The wider leaf includes other devices and full-document acceptance;
    # five source-port matches do not silently promote that global boolean.
    inventory.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    plan=ROOT/'docs/penb-renewable-parity-2026-11-12.json';obj=json.loads(plan.read_text())
    obj.update(status=receipt['status'],evidence='artifacts/penb-renewable-deksoft-2026-11-12/verification.json',
        acceptance_open=limitations[:3]);plan.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
    W.mkdir(parents=True,exist_ok=True)
    for name in ['comparison.json','verification.json','ALT-blind-verification.json']:
        shutil.copy2(A/name,W/name)
    rows=''
    number=lambda n:format(n,',.3f').replace(',',' ').replace('.',',')
    for k in CASES:
        c=r['cases'][k];metrics=c['metrics']
        heat=metrics['DHW_heat_PV']['native_kwh']
        fuel=metrics['source_fuel']['native_kwh']
        ex=sum(v['native_kwh']for n,v in metrics.items()if n.endswith('_export'))
        diff=max(v['max_hour_kwh']for v in metrics.values())
        rows+=f'<tr><td>{k}</td><td>{number(heat)}</td><td>{number(fuel)}</td><td>{number(ex)}</td><td>{diff:.2e}</td><td class="ok">SHODA</td></tr>'
        shutil.copy2(A/(k+'-hourly.csv'),W/(k+'-hourly.csv'))
    detail=''.join(f'<li><a href="{k}-hourly.csv">{k}: porovnání všech hodin</a></li>'for k in CASES)
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>FVE, KVET, baterie a TV - živé porovnání</title><style>body{font:16px system-ui;line-height:1.5;max-width:1160px;margin:36px auto;padding:24px;color:#17363d}h1{font-size:30px;line-height:1.2}h2{margin-top:30px}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border-bottom:1px solid #d5e0e2;padding:12px;text-align:right}td:first-child,th:first-child{text-align:left}.ok{color:#146b47;font-weight:bold}.notice{padding:18px;background:#fff3d9;border-left:5px solid #b17918}li{margin:10px 0}a{color:#046d7a}.top{padding:18px;background:#e9f6ef;border-left:5px solid #19834c}</style>
<h1>Číselné porovnání FVE, kogenerace, baterií a ohřevu TV</h1><p>12. listopadu 2026 · čerstvé serverové přepočty DEKSOFT ENERGETIKA 8.1.4</p>
<div class="top"><strong>4 původní kombinace + 1 předem predikovaná změna účinností: shoda po 8 760 hodinách.</strong><br>Porovnává se zdrojový dispečink na společných hodinových potřebách; nejde o přejímku celého PENB.</div>
<h2>Skutečné nativní výsledky a náš výpočet</h2><p>Roční hodnoty jsou v kWh; tabulka uvádí DEKSOFT, náš výpočet souhlasí na uvedeném hodinovém rozlišení.</p><table><tr><th>Kombinace</th><th>Teplo FVE pro TV</th><th>Palivo zdroje</th><th>Fyzický export celkem</th><th>Největší rozdíl / hod.</th><th>Výsledek</th></tr>'''+rows+'''</table>
<h2>Co způsobilo původní rozdíl 276,94 kWh</h2><p>Náš výchozí model posílal neuložený AC přebytek KVET přímo do sítě. DEKSOFT jej u této konfigurace baterie převádí přes AC/DC a DC/AC; při účinnostech 98 % a 97 % projde 95,06 %. Současně první vykázaná hodina zachová otevírací stav baterie a nabíjení začne v další hodině. Obě volby jsou nyní výslovné, ztráty se zachovají ve fyzické knize a původní AC bypass zůstává dostupný.</p>
<p>U přímého ohřevu byla sjednocena účinnost patrony 99 %, kterou <a href="https://deksoft.eu/technicke-forum/pdf?id=170">uvádí dokumentace DEKSOFTu</a>; oddělené konverzní a bateriové účinnosti popisuje <a href="https://deksoft.eu/technicke-forum/pdf?id=250">dokumentace verze 8.0.8</a>. Počáteční časová konvence je doložená čerstvým hodinovým přepočtem, nikoli tvrzená jako výchozí hodnota ČSN.</p>
<h2>Kontrola bez přizpůsobení ročnímu součtu</h2><p>Před pátým nativním přepočtem byla uložena a zahashována vlastní predikce pro změnu konverzí na 90 % a 80 %. Následný export DEKSOFTu potvrdil každou hodinu. Původní numerické meze zůstaly 10⁻⁷ kWh za hodinu a 0,001 kWh za rok; jde o aritmetickou kontrolu stejných operátorů, nikoli obecnou normovou toleranci.</p>
<p>Cílené testy komponent, zachování zdrojů a předání do modulu 6: '''+str(len(tests))+''' prošlo, 0 selhalo. Moduly 3 a 4 ani ostatní přijaté algoritmy nebyly změněny.</p>
<div class="notice"><strong>Přesná hranice přejímky</strong><ul>'''+''.join('<li>'+html.escape(x)+'</li>'for x in limitations)+'''</ul></div>
<h2>Opakovatelná evidence</h2><ul>'''+detail+'''</ul><p><a href="verification.json">Výstupy, otisky, verze a rozsah</a> · <a href="comparison.json">Všechny porovnávané veličiny</a> · <a href="ALT-blind-verification.json">Předem uložená predikce</a></p></html>'''
    (W/'index.html').write_text(page)
    print(json.dumps(dict(report=str(W/'index.html'),passed_cases=len(CASES),targeted_tests=len(tests)),ensure_ascii=False))


if __name__=='__main__':main()
