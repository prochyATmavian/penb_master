"""Publish the scoped monthly-setback acceptance, including vendor failures."""
import hashlib,html,json,shutil,xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'artifacts/penb-coupled-norm-2026-11-12'
W=ROOT/'web/verification/penb-coupled-norm-2026-11-12'


def read(path):return json.loads((A/path).read_text())
def fmt(value,digits=2):return f'{value:,.{digits}f}'.replace(',',' ').replace('.',',')
def escaped(value):return html.escape(str(value))


def run():
    norm=read('normative-witness.json');cause=read('vendor-cause-witness.json')
    refresh=read('vendor-refresh.json');preservation=read('preservation.json')
    live=read('live-proof.json');review=read('norm-review.json')
    suites=[ET.parse(A/name).getroot().find('testsuite') for name in ('targeted-tests.xml','inventory-tests.xml','multizone-tests.xml')]
    test_count=sum(int(s.attrib['tests'])for s in suites)
    assert all(int(s.attrib['failures'])+int(s.attrib['errors'])==0 for s in suites)
    assert all(r['passed']for r in (norm,cause,refresh,preservation,live))
    cases=[]
    for key in ('','buffer','coupled'):
        base=A/key
        comparison=json.loads((base/'vendor-comparison.json').read_text())
        result=json.loads((base/'e2e/result.json').read_text())
        replay=json.loads((base/'e2e/replay.json').read_text())
        assert replay['protocol_reproduced'] and not result['can_issue']
        cases.append(dict(case=key or'baseline',vendor_passed=comparison['passed'],
            vendor_checks=len(comparison['checks']),vendor_failed_checks=sum(not x['passed']for x in comparison['checks']),
            source_geometry_bound=result['project_geometry_bound'],
            source_fact_bound=result['project_source_binding'],protocol_reproduced=True,
            protocol_sha256=result['protocol_sha256'],PDF_sha256=hashlib.sha256((base/'e2e/working-penb.pdf').read_bytes()).hexdigest(),
            heat_kwh=result['actual']['annual_heating_need_kwh'],
            annual_delivered_kwh=result['actual']['delivered_energy']['annual_delivered_kwh']))
    decomposition=[]
    for annual in norm['annual']:
        rows=[r for r in norm['rows']if r['role']==annual['role']]
        vendor=sum(r['reconstructed_vendor_Z1_kwh']+r['reconstructed_vendor_Z2_kwh']for r in rows)
        partition=sum(r['reconstructed_vendor_partition_residual_kwh']for r in rows)
        decomposition.append(dict(role=annual['role'],asymmetric_partition_kwh=partition,
            time_constant_effect_kwh=vendor-partition-annual['norm_and_own_need_kwh'],
            vendor_print_rounding_kwh=annual['vendor_need_kwh']-vendor,
            total_printed_difference_kwh=annual['vendor_need_kwh']-annual['norm_and_own_need_kwh']))
    report=dict(date='2026-11-12',task='Normative closure of the explicitly coupled monthly heating setback only',
        scoped_method_review_complete=True,whole_PENB_accepted=False,can_issue=False,
        commercial_parity=False,all_checks_passed_including_vendor=False,
        normative_witness_checks=len(norm['checks']),vendor_cause_witness_checks=len(cause['checks']),
        fresh_visible_vendor_checks=len(refresh['checks']),targeted_and_inventory_tests=test_count,
        live_roles_checked=len(live['checks']),cases=cases,decomposition=decomposition,
        preserved_closed_leaf_count=preservation['closed_leaf_count'],
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [ROOT/'backend/penb_monthly_balance.py',ROOT/'backend/penb_monthly_boundaries.py',ROOT/'backend/penb_monthly_project.py',ROOT/'backend/penb_document.py']})
    (A/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    annual_rows=''.join(f'<tr><td>{label}</td><td>{fmt(r["norm_and_own_need_kwh"])}</td><td>{fmt(r["vendor_need_kwh"])}</td><td>{fmt(r["difference_kwh"])}</td><td>{fmt(r["difference_percent"]) } %</td></tr>'
        for label,r in zip(('Hodnocená budova','Klasifikační reference','Požadavková reference'),norm['annual']))
    rules=''.join(f'<tr><td>{escaped(r["clause"])}</td><td>{escaped(r.get("rule_cs",r["rule"]))}</td><td>{escaped(r.get("decision_cs",r["decision"]))}</td></tr>'for r in review['rules'])
    decomposition_rows=''.join(f'<tr><td>{label}</td><td>{fmt(r["asymmetric_partition_kwh"])}</td><td>{fmt(r["time_constant_effect_kwh"])}</td><td>{fmt(r["vendor_print_rounding_kwh"],3)}</td><td>{fmt(r["total_printed_difference_kwh"])}</td></tr>'for label,r in zip(('Hodnocená','Klasifikační reference','Požadavková reference'),decomposition))
    case_rows=''.join(f'<tr><td>{label}</td><td>{fmt(r["heat_kwh"])}</td><td>{r["vendor_checks"]-r["vendor_failed_checks"]}/{r["vendor_checks"]}</td><td>{"Shoda v tištěné přesnosti" if r["vendor_passed"] else "Odlišná konvence DEKSOFT; příčina doložena"}</td></tr>'for label,r in zip(('80 m², stálých20 °C','80 m² + nevytápěný přístavek20 m²','Dvě vytápěné zóny80+20 m², noční útlum'),cases))
    page=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Normové ověření propojeného útlumu · RE:BUILD</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;color:#1e3038;margin:0;background:#f3f5f6}}main{{max-width:1060px;margin:auto;padding:40px 28px 70px;background:white}}h1{{font-size:30px;line-height:1.25}}h2{{font-size:22px;margin-top:36px}}h3{{font-size:18px}}p{{max-width:90ch}}a{{color:#166687}}table{{border-collapse:collapse;width:100%;font-size:14px;margin:18px 0}}th,td{{text-align:left;vertical-align:top;border-bottom:1px solid #d5dfe3;padding:10px 12px}}th{{background:#eef3f4}}td:not(:first-child){{font-variant-numeric:tabular-nums}}.note{{background:#f6f2e8;border-left:4px solid #9e762c;padding:14px 18px}}.done{{background:#eef6f0;border-left:4px solid #3a7754;padding:14px 18px}}small,.meta{{color:#526970}}code{{font-size:13px}}img{{max-width:100%;height:auto;border:1px solid #d4dfe2}}.scroll{{overflow-x:auto}}li{{margin:8px 0}}@media(max-width:680px){{main{{padding:24px 16px}}h1{{font-size:26px}}table{{min-width:660px}}}}</style>
<main><p class="meta">RE:BUILD · 12. listopadu 2026 · izolovaná přejímka otevřené větve</p>
<h1>Propojený měsíční útlum: oprava a normové ověření</h1>
<p class="done"><strong>Metoda vytápění je v doloženém rozsahu uzavřena.</strong> Opravená větev odpovídá čteným vztahům ČSN EN ISO52016-1, metoděA a přílozeD.3. Prošlo {test_count} cílených výpočtových a projektových testů, {len(norm['checks'])} samostatných normových kontrol a všech9 živých výpočtů tří rolí.</p>
<p class="note"><strong>Shoda s DEKSOFTem u propojeného útlumu neprošla.</strong> Zbývající rozdíl má doloženou příčinu v použité sousední teplotě a časové konstantě. Do našeho výpočtu se nepřebírá. Celková vydatelnost PENB se touto komponentní přejímkou neuděluje.</p>
<h2>Výsledek na stejných vstupech</h2><p>Potřeba energie na vytápění v kWh/rok. Záporný rozdíl znamená nižší výsledek našeho výpočtu.</p><div class="scroll"><table><tr><th>Role</th><th>ČSN / RE:BUILD</th><th>DEKSOFT</th><th>Rozdíl</th><th>Rozdíl vůči DEK</th></tr>{annual_rows}</table></div>
<p>Syntetická budova má dvě zóny80 a20 m², Cm165 kJ/(m²·K), nulové zisky a průtoky. První zóna20/15 °C má8 hodin útlumu každou noc; druhá zůstává na20 °C. Hodnocené venkovní H jsou69,06 a23,34 W/K, příčka8,1 W/K. Obě reference mají venkovní H44,8448 a15,7472 W/K a příčku49,14 W/K. Všechna tato zadání jsou uchována v původních zdrojových faktech. Referenční U a přirážky byly normalizovány stejným projektovým adaptérem jako dříve.</p>
<h2>Co bylo u nás chybně a co je opraveno</h2><ol>
<li>Vlastní RC zobecnění nahrazovalo venkovní vzduch váženou teplotou okolí. MetodaA nyní používá měsíční venkovní vzduch podle vztahů140–150.</li>
<li>Do časové konstanty se přidávala vodivost k další vytápěné zóně. Časová konstanta nyní používá H definované v6.6.5 a139; přenos mezi upravovanými zónami je samostatný člen energieD.1.</li>
<li>K výstupní teplotě režimu vytápění se přičítala volná korekce ze zbývajících zisků. V souladu s6.6.11.6 je střední teplota režimu vytápění rovna jeho výpočtové teplotě. Výstup chlazení podle155 není vydáván za výstup vytápění.</li>
</ol><p>Nová větev aktualizuje všechny sousední teploty současně a dokládá konvergenci. I při uživatelem zadané hrubší toleranci0,3 K dopočítá účetní přesnost alespoň10⁻¹⁰ K. Roční teplota pro samostatný energetický člen zeminy zůstává zachována; vlastní uzavřená metoda zeminy se neměnila.</p>
<h2>Jak je doložen rozpor DEKSOFTu s D.1</h2><p>DEKSOFT uvádí v první zóně lednovou výpočtovou teplotu19,50 °C, ale při výpočtu druhé zóny používá sousední teplotu odpovídající18,33 °C. Druhou hodnotu lze zpětně dopočítat přímo z jeho potřeby tepla, venkovní ztráty a známé příčky. Ani interval daný zaokrouhlením na1 kWh tyto hodnoty nespojí. Tato kontrola nevyžaduje znát proprietární kód.</p>
<p>Podle6.6.11.6 má mít režim vytápění střední teplotu rovnou výpočtové; D.1 požaduje právě tuto sousední střední teplotu. Kalendářní průměr nastavení18,333 °C ji nenahrazuje. Dva protisměrné toky přes tutéž příčku se v kontrolním výsledku DEKSOFTu nevyruší. Samostatná diagnostika reprodukuje {len(cause['checks'])}/{len(cause['checks'])} tištěných hodnot bez změny vstupů. Jde o doložené chování tohoto kontrolního případu ve verzi8.1.4 MĚS, nikoli obecný závěr o všech výpočtech programu.</p>
<div class="scroll"><table><tr><th>Přebytek DEK oproti normovému výpočtu [kWh/rok]</th><th>Nesymetrický tok příčkou</th><th>Vliv H/τ na útlum</th><th>Zaokrouhlení tisku</th><th>Celkem</th></tr>{decomposition_rows}</table></div>
<p>Výrobce také veřejně popisuje omezování výsledků při záporné časové konstantě: <a href="https://deksoft.eu/technicke-forum/pdf?id=139">technická poznámka DEKSOFT</a>. To vysvětluje zastropování červnové referenční teploty při uvedeném τ−80,9 h; samotné zastropování není důkazem správné volby sousední teploty.</p>
<h2 id="norma">Ověření vůči aktuálním zdrojům</h2><div class="scroll"><table><tr><th>Článek</th><th>Pravidlo</th><th>Závěr kontroly</th></tr>{rules}</table></div>
<p>Plné dodané české znění bylo vizuálně čteno na stranách65,100–101,109–114,154 a175–176; přístupové ochrany se neobcházely. <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210">ČSN EN ISO52016-1:2019, kat.508210</a> byla ověřena také proti oficiální <a href="https://seznamcsn.agentura-cas.cz/soubory/opravy/73/508210/Zmeny/516447.pdf">Opravě1:2023, kat.516447</a>. Oprava mění čtyři řádky tabulky4 a použitá pravidla D.1/139–150 nemění. Úplné znění normy se zde znovu nezveřejňuje; otisky a přečtené články jsou v <a href="norm-review.json">záznamu kontroly</a>.</p>
<p>TabulkaB.7 má jako informativní výchozí volbu nepropojené zóny. Tato oprava ji automaticky nepřepíná: vyžaduje výslovné <code>monthly_coupling</code>, podklad použitelnosti a doložené vazby. Komplikované dynamické provozy zůstávají ve své hodinové cestě. Kalendář tohoto kontrolního modelu bez zisků není prohlášen za zákonný profil typického užívání.</p>
<h2>Celý měsíční průchod a zachování uzavřených částí</h2><p>Připravené podklady → kontrola zdroje a geometrie → potřeba vytápění zón → hodnocená budova a obě reference → sdílení, rozvody, plynový zdroj a pomocná elektřina → dodaná a primární energie vM6 → protokol, opakovaná reprodukce otisku a šestistránkové pracovní PDF.</p>
<div class="scroll"><table><tr><th>Kontrolní případ</th><th>Naše potřeba [kWh/rok]</th><th>Kontroly proti DEK</th><th>Závěr</th></tr>{case_rows}</table></div>
<p>{preservation['closed_leaf_count']} dříve uzavřených položek registru zůstalo beze změny. Šest původních jednozónových zadání a oba celé již uzavřené kontrolní průchody mají stejné hodnoty mimo otisky změněné implementace. Projektový adaptér i dokumentový modul mají totožné bajty jako před touto opravou. <a href="preservation.json">Podrobný důkaz zachování</a>.</p>
<p>Živý server byl před restartem zálohován. Projektová data, revize a úlohy při restartu zůstaly stejné; devět následných čistých výpočtů nevytvářelo projekty ani úlohy. <a href="live-proof.json">Živé API</a> · <a href="verification.json">souhrnná evidence</a> · <a href="normative-witness.json">327 normových kontrol</a> · <a href="vendor-refresh.json">279 znovu odečtených kontrol DEK</a> · <a href="monthly-norm-versus-deksoft.csv">měsíční CSV a zpětně určené sousední teploty</a>.</p>
<h2>Výstupní dokumenty</h2><ul><li><a href="coupled-penb.pdf">PENB kontrolního modelu s opraveným propojeným útlumem</a></li><li><a href="baseline-penb.pdf">Původní kontrola80 m²</a></li><li><a href="buffer-penb.pdf">Kontrola nevytápěného přístavku</a></li></ul>
<p>PDF je výslovně pracovní kontrolní dokument. Identifikace skutečné budovy, zákonný profil užívání, samostatné přijetí celého PENB a údaje specialisty nejsou předstírány; <code>can_issue=false</code> zůstává zachováno. Aktuální úkol uzavírá výpočtovou větev propojeného měsíčního vytápění, ne ostatní otevřené položky celého nástroje.</p>
<h2>Autentický doklad DEKSOFT</h2><p>Nezměněné uložené zadání bylo opět odesláno přes běžné rozhraní. Server vrátil existující ID1013321; netvrdíme nový nezávislý běh bez použití serverové mezipaměti. Znovu byly přečteny skutečné tabulky hodnocené budovy, obou referencí a celkového přehledu. Přístupové odkazy a klíče se do evidence neukládají.</p><img src="deksoft-overview.png" alt="DEKSOFT: kontrolní potřeba8588,2 kWh a referenční6262,6 kWh za rok">
<p class="meta">Spustitelné ověření: scripts/validate_penb_coupled_norm.py, validate_penb_coupled_vendor_capture.py, validate_penb_coupled_preservation.py a validate_penb_coupled_live.py. Rovnice ani parametry nebyly přizpůsobovány výstupu DEKSOFTu.</p></main></html>'''
    (A/'index.html').write_text(page)
    W.mkdir(parents=True,exist_ok=True)
    for name in ('verification.json','norm-review.json','normative-witness.json','vendor-cause-witness.json','vendor-refresh.json','preservation.json','live-proof.json','monthly-norm-versus-deksoft.csv','targeted-tests.xml','inventory-tests.xml','multizone-tests.xml'):
        shutil.copy2(A/name,W/name)
    for case,name in [('','baseline'),('buffer','buffer'),('coupled','coupled')]:
        shutil.copy2(A/case/'e2e/working-penb.pdf',W/f'{name}-penb.pdf')
    shutil.copy2(A/'deksoft/overview.png',W/'deksoft-overview.png')
    shutil.copy2(A/'index.html',W/'index.html')
    print(json.dumps(dict(report=str(W/'index.html'),scoped_method_closed=True,commercial_parity=False,
        whole_PENB_accepted=False,tests=test_count),ensure_ascii=False,indent=2))


if __name__=='__main__':run()
