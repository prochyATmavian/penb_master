"""Publish controlled ground/sky experiments without accepting annual fits.

Account exports and licensed standards stay outside the publication allowlist.
Every native comparison is recomputed from ordered full-year values.
"""
import csv, gzip, hashlib, html, json, math, shutil, sys
import xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.validate_public_penb_native import read_export, series, comparison

D=ROOT/'artifacts/penb-sky-cause-2026-10-23'
OLD=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23'

def load(p):return json.loads(p.read_text())
def loadz(p):return json.loads(gzip.decompress(p.read_bytes()))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def fmt(n):return f'{n:,.2f}'.replace(',',' ').replace('.',',')
def table(head,rows):
    return '<table><thead><tr>'+''.join('<th>'+html.escape(str(v))+'</th>' for v in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in r)+'</tr>' for r in rows)+'</tbody></table>'

def run():
    original=OLD/'run-1007186/data_hodnocena_budova_1007186.xlsx'
    base=read_export(original)
    power=series(base,'Z1','Phi_HC_ld_un_ztc_t','W')
    own=loadz(OLD/'explicit-heat-recovery-v1/previous_hour_air-result.json.gz')
    native_total=math.fsum(max(v,0) for v in power)/1000
    definitions=[
      ('1007424','Okno SZ: vlastní emisivita 0,05','prospective/window_emissivity005-result.json.gz'),
      ('1007427','Vypnuté měsíční kolísání zeminy','ground-prospective/no_periodic-result.json.gz'),
      ('1007429','Obě zemní konstrukce změněny na venkovní','outdoor-prospective/nodal_cp033645-result.json.gz'),
      ('1007446','U stěny suterénu změněno na 0,010','wall-resistance-prospective/wallU001-result.json.gz')]
    controls=[]
    for identifier,label,own_path in definitions:
        path=D/f'native-{identifier}/data_hodnocena_budova_{identifier}.xlsx'
        native=read_export(path);p=series(native,'Z1','Phi_HC_ld_un_ztc_t','W')
        result=loadz(D/own_path);ours=result['annual_heating_need_kwh']
        checks=[]
        for field,unit in [('Phi_sol_ztc_t','W'),('Phi_int_A_t','W'),('Phi_int_Oc_t','W'),
                           ('Phi_int_L_t','W'),('Phi_int_W_t','W'),('V_nd_arg','m3/h'),('V_nd_VZT_1','m3/h')]:
            checks.append(comparison(field,series(native,'Z1',field,unit),series(base,'Z1',field,unit),unit,1e-8))
        if not all(c['passed'] for c in checks):raise ValueError('Unexpected gain/flow change: '+identifier)
        native_heat=math.fsum(max(v,0) for v in p)/1000
        controls.append(dict(calculation_id=identifier,label=label,hours=8760,
            native_heating_kwh=native_heat,own_heating_kwh=ours,difference_kwh=ours-native_heat,
            native_change_kwh=native_heat-native_total,
            own_change_kwh=ours-own['annual_heating_need_kwh'],
            unchanged_gain_and_design_flow_checks=checks,
            native_sha256=sha(path),own_result_sha256=sha(D/own_path),
            complete_physical_input_equivalence_proven=False,
            whole_building_comparison_accepted=False))
    six=load(D/'six-cases-complete-reports.json')
    targets_path=ROOT/'validation/penb/iso52016-current-2026-10-19/published-targets.json'
    if sha(targets_path)!=six['printed_targets_sha256']:raise ValueError('Printed targets changed')
    targets=load(targets_path)
    daily=[]
    for case in six['cases']:
        for day,report in case['required_daily_reports'].items():
            for h in report['hours']:
                expected_power=expected_temperature=None
                if day=='January_04':
                    if case['case'] in targets['controlled_cases']:
                        index=targets['controlled_cases'].index(case['case'])
                        expected_power=targets['january4_power_w_rows'][h['hour_ending']-1][index]
                    else:
                        index=targets['free_floating_cases'].index(case['case'])
                        expected_temperature=targets['january4_ff_operative_c_rows'][h['hour_ending']-1][index]
                daily.append(dict(case=case['case'],day=day,**h,
                    published_power_w=expected_power,published_operative_temperature_c=expected_temperature,
                    power_difference_w=h['power_w']-expected_power if expected_power is not None else None,
                    operative_difference_k=h['operative_temperature_c']-expected_temperature if expected_temperature is not None else None))
    if len(daily)!=6*2*24:raise ValueError('Incomplete required daily reports')
    with (D/'six-cases-required-days.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(daily[0]));writer.writeheader();writer.writerows(daily)
    findings=[
      dict(id='thermal',problem='Základní přepočet se stále liší o '+fmt(own['annual_heating_need_kwh']-native_total)+' kWh/rok; kontrolní varianty ukazují hlavní nesoulad ve vazbě suterénu na zeminu.',
           resolution='Uzavřít rozhraní účinného odporu a virtuální vrstvy podle ISO 13370 §7.6/F a ISO 52016 §6.5.7.3 a následně ověřit samostatný zemní prvek i celý dům.',solved=False),
      dict(id='sky',problem='Změna emisivity okna ovlivnila oba programy přibližně stejně, takže úplné vypnutí sálání není doloženou opravou.',
           resolution='Ponechat fyzikální sálání a porovnávat jednotlivé konstrukce při shodné volbě součinitele.',solved=True,scope='Rejected unsupported zero-sky fix, not acceptance of the full sky model'),
      dict(id='resistance',problem='Přímé použití účinného odporu v uzlech spolu s nezměněnou virtuální vrstvou snižuje rozdíl jen částečně a současně mění ustálenou vodivost celého schématu.',
           resolution='Před změnou produkční metody doložit společnou interpretaci obou norem a ověřit, že výsledné odpory nereprezentují zeminu dvakrát.',solved=False),
      dict(id='reference',problem='Reference dříve mohla převzít skutečnou kapacitu vzduchu a nábytku místo předepsané agregované vnitřní kapacity 165 kJ/(m²K).',
           resolution='Opraveno automatické nastavení pro upravované zóny bez samostatné vnitřní hmoty; odděleně zadaná vnitřní hmota vyžaduje doložené rozdělení, aby se nepočítala dvakrát.',solved=True,scope='Automatic reference input convention, not full reference method acceptance'),
      dict(id='six-cases',problem=f"Zůstává {six['outside_printed_precision']} z {six['published_comparisons']} porovnání mimo rozlišení původních tabulek; shoda dvou řešičů společně přepsaných vstupů není nezávislé ověření těchto vstupů.",
           resolution='Nezávisle uzavřít přepis zadání a rozpor zveřejněných výsledků podle aktuálního vydání a formálních oprav bez změny cílových hodnot nebo vymyšlené tolerance.',solved=False),
      dict(id='daily-report',problem='V souhrnném protokolu scházely požadované hodinové výstupy 27. července.',
           resolution='Doplněno všech 288 řádků pro šest případů a oba předepsané dny, přičemž nepřítomné červencové tištěné cíle zůstávají označené jako nedostupné.',solved=True),
      dict(id='systems',problem='Shodné konstantní účinnosti soustav při společné potřebě tepla neověřují výkonové mapy, cyklování, časové sdílení a chybějící pomocné příkony.',
           resolution='Každou podporovanou větev samostatně porovnat se zdrojově doloženým zadáním a nedoložené parametry požadovat místo jejich nahrazení nulou.',solved=False),
      dict(id='reference-lighting',problem='Referenční osvětlení DEKSOFTu odpovídá zachování skutečného řízení 0,95 a proti výslovné referenční volbě 1 se liší o 56,44 kWh/rok.',
           resolution='Ověřit přenos parametru v samostatném nativním případě a uchovat zákonnou i pozorovanou variantu bez přizpůsobování výpočtu dodavateli.',solved=False),
      dict(id='reference-openings',problem='Zbývá ověřit zahrnutí neprůsvitných dveří do podílu otvorů a omezení referenčního U i úplnou referenční optiku a aktivní stínění.',
           resolution='Uzavřít definice podle platného českého požadavku a ověřit jednotlivé druhy výplní i jejich sklony na společném zadání.',solved=False),
      dict(id='solar-coefficient',problem='Nativní koeficient převodu záření 1,041 reprodukuje exportované zisky, ale tato shoda sama nepotvrzuje českou normovou volbu koeficientu.',
           resolution='Doložit výběr podle platného ISO 52010 a českých parametrů a ponechat pozorovanou dodavatelskou variantu oddělenou.',solved=False),
      dict(id='dhw-geometry',problem='Dvoumetrový rozvod TV je označený srovnávací ekvivalent celkové účinnosti a nepopisuje skutečnou délku, izolaci ani zásobník domu.',
           resolution='Pro konkrétní konečný PENB dodat skutečné údaje systému nebo doložit použitelný normový náhradní postup.',solved=False),
      dict(id='public-inputs',problem='Veřejný PENB a karta domu neobsahují celé původní zadání a pozdější standardy popisují odlišný stav s klimatizací.',
           resolution='Chybějící vstupy konkrétní budovy doložit nebo vyžádat a porovnávat vždy shodný, výslovně označený stav.',solved=False),
      dict(id='enex',problem='Úplný elektronický přenos výsledku do ENEX zatím nemá nezávisle ověřený integrační průchod.',
           resolution='Ověřit aktuální rozhraní a přenos samostatně po uzavření výpočtu a úplnosti protokolu.',solved=False),
      dict(id='complete-penb',problem='Uzavřený a nezávisle ověřený celý PENB zatím není k dispozici.',
           resolution='Po vyřešení tepelných a referenčních metod zopakovat skutečnou i referenční budovu, soustavy, klasifikaci a úplnost protokolu; samotné podpisové místo tyto kontroly nenahrazuje.',solved=False)]
    report=dict(schema='penb-controlled-ground-investigation-1',date='2026-10-23',can_issue=False,
        complete_unsigned_penb=False,own_baseline_heating_kwh=own['annual_heating_need_kwh'],
        native_baseline_heating_kwh=native_total,baseline_difference_kwh=own['annual_heating_need_kwh']-native_total,
        controls=controls,findings=findings,required_daily_report_rows=len(daily),
        six_case_summary={k:six[k] for k in ['hours','published_comparisons','outside_printed_precision','shared_source_input_transcription','printed_targets_sha256']},
        native_original_sha256=sha(original),producer_sha256=sha(Path(__file__)),
        reference_implementation_sha256=sha(ROOT/'backend/penb_assessment_calc.py'),
        prospective_effective_resistance=load(D/'effective-resistance-prospective/prospective.json'),
        software_tests_report='current-tests.xml',full_normative_validation_passed=False)
    e2e=D/'http-mcp-e2e/verification.json'
    if e2e.exists():
        data=load(e2e)
        if not all(c['passed'] for c in data['checks']):raise ValueError('E2E failed')
        for path in (ROOT/'backend').glob('*.py'):
            frozen=D/'http-mcp-e2e/frozen-engine/backend'/path.name
            if frozen.read_bytes()!=path.read_bytes():raise ValueError('Backend changed after E2E: '+path.name)
        report['current_isolated_e2e_checks_passed']=len(data['checks'])
        report['source_extraction_by_ai_tested']=data['source_extraction_by_ai_tested']
    tests=ET.parse(D/'current-targeted/regression.xml').getroot()
    if tests.findall('.//failure') or tests.findall('.//error'):raise ValueError('Targeted tests failed')
    report['targeted_software_tests_passed']=len(tests.findall('.//testcase'))
    selection=load(D/'current-targeted/selection.json')
    if selection['historical_targets_executed']:raise ValueError('Historical targets in current verification')
    report['excluded_historical_tests']=selection['excluded']
    report['prior_mixed_diagnostic_run_not_used_for_current_acceptance']=True
    dump(D/'investigation.json',report)
    body='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB — kontrolní výpočty zeminy a reference</title><style>body{margin:0;background:#f5f5ef;color:#183e40;font:16px/1.5 system-ui}main{max-width:1120px;margin:auto;padding:30px 24px}h1{font-size:34px;line-height:1.15}table{border-collapse:collapse;background:white;width:100%;font-size:14px;margin:18px 0}td,th{padding:10px;text-align:left;vertical-align:top;border-bottom:1px solid #d4dfd9}th{background:#deebe5}a{color:#086a75}.status{padding:20px;background:#fff0df;border-left:5px solid #a25b30}details{margin:20px 0}summary{cursor:pointer;font-weight:600}.scroll{overflow:auto}@media(max-width:650px){main{padding:20px 12px}h1{font-size:27px}table{font-size:12px}td,th{padding:7px}}</style><main><p>RE:BUILD · 23. 10. 2026</p><h1>Kontrolní výpočty zeminy a referenční budovy</h1><p class="status"><strong>Celý ověřený PENB zatím není dokončen.</strong> Výsledky níže rozlišují opravu, izolovanou diagnostiku a otevřený normový problém.</p>'''
    body+=table(['Základní pracovní dům','Potřeba tepla kWh/rok'],[['RE:BUILD',fmt(report['own_baseline_heating_kwh'])],['DEKSOFT 1007186',fmt(native_total)],['Rozdíl',fmt(report['baseline_difference_kwh'])]])
    body+='<h2>Řízené kontrolní kopie</h2><p>V každé kopii zůstalo všech sedm kontrolovaných řad solárních a vnitřních zisků a návrhového větrání shodných ve všech 8 760 hodinách; tato kontrola sama neprokazuje shodu všech fyzikálních vstupů.</p><div class="scroll">'+table(['Změna / DEKSOFT ID','RE:BUILD kWh','DEKSOFT kWh','Rozdíl kWh'],[[f"{c['label']} / {c['calculation_id']}",fmt(c['own_heating_kwh']),fmt(c['native_heating_kwh']),fmt(c['difference_kwh'])] for c in controls])+'</div>'
    body+='<p>U venkovní kontrolní varianty s alternativní kapacitou vzduchu 0,33 Wh/(m³K) je roční rozdíl −4,99 kWh, ale maximální hodinový rozdíl je 44,67 W; tato diagnostika nebyla přijata jako změna normových vstupů.</p>'
    body+='<h2>Opravy a otevřené body</h2>'+table(['Bod','Zjištění','Řešení'],[[f['id'],f['problem'],f['resolution']] for f in findings])
    body+='<h2>Šest zkoušek aktuálního ISO 52016</h2><p>Nový úplný protokol obsahuje oba dny předepsané článkem 7.2.4, 4. leden a 27. červenec; červencové tištěné srovnávací cíle norma neposkytuje.</p><p><a href="six-cases-required-days.csv">Všech 288 hodinových řádků CSV</a> · <a href="investigation.json">Původ výsledků a kontrolní součty JSON</a></p>'
    for case in six['cases']:
        body+='<details><summary>Případ '+case['case']+'</summary>'
        ledger=[v for v in six['ledger'] if v['case']==case['case']]
        body+='<p>'+str(sum(not v['within_printed_precision'] for v in ledger))+' z '+str(len(ledger))+' porovnání mimo rozlišení tištěných tabulek; toto rozlišení není předepsaná normová tolerance.</p>'
        for day,r in case['required_daily_reports'].items():
            chosen=[v for v in daily if v['case']==case['case'] and v['day']==day]
            body+='<h3>'+('4. leden' if day=='January_04' else '27. červenec')+'</h3>'+table(['Konec hodiny','Výkon W','Operativní teplota °C','Tištěný výkon W','Tištěná teplota °C'],[[h['hour_ending'],fmt(h['power_w']),fmt(h['operative_temperature_c']),fmt(h['published_power_w']) if h['published_power_w'] is not None else 'neudáno',fmt(h['published_operative_temperature_c']) if h['published_operative_temperature_c'] is not None else 'neudáno'] for h in chosen])
        body+='</details>'
    body+='<h2>Podklady a stav celého průchodu</h2><p>'+str(report['targeted_software_tests_passed'])+' cílených softwarových testů reference, kapacity, zeminy a integrity protokolu prošlo; dva historické testy byly z aktuální sady vyloučeny a tato sada byla znovu spuštěna, přičemž softwarové testy nenahrazují neuzavřené normové ověření.</p>'
    if 'current_isolated_e2e_checks_passed' in report:body+=f"<p>Po poslední opravě proběhlo {report['current_isolated_e2e_checks_passed']} kontrol izolované cesty HTTP a instalovaného pluginu včetně pracovního PDF a samostatného opakovaného výpočtu.</p>"
    body+='<p><a href="../penb-hlusickova-native-2026-10-23/PENB_Hlusickova_A_pracovni_20261023.pdf">Dosavadní pracovní podklad PENB s podpisovým místem</a> — tento dřívější dokument zůstává neověřený a nové opravy jsou popsány v tomto protokolu.</p><p><a href="https://www.iso.org/standard/65716.html">ISO 13370:2017</a> · <a href="https://www.iso.org/standard/65696.html">ISO 52016-1:2017</a> · <a href="https://www.e-sbirka.cz/sb/2020/264">Vyhláška 264/2020 Sb.</a> · <a href="https://deksoft.eu/technicke-forum/technicka-knihovna/story-199">DEKSOFT: hodinová metoda a tepelná kapacita</a></p><p>Čtené aktuální ČSN: ISO 13370, katalog 508211, §7.3, §7.6 a příloha F; ISO 52016-1, katalog 508210, §6.5.7.3, §6.5.8.2 a §7.2.4; úplná chráněná znění ani účtové nativní soubory nejsou zveřejněny.</p></main></html>'
    (D/'verification.html').write_text(body)
    dest=ROOT/'web/verification/penb-ground-reference-2026-10-23';dest.mkdir(parents=True,exist_ok=True)
    for name in ['verification.html','investigation.json','six-cases-required-days.csv']:
        p=D/name
        if any(token in p.read_text() for token in ['access_key=','Bearer ']):raise ValueError('Account credential in publication')
        shutil.copy2(p,dest/name)
    shutil.copy2(D/'current-targeted/regression.xml',dest/'current-tests.xml')
    obsolete=dest/'reviewed-reference-and-report-tests.xml'
    if obsolete.exists():obsolete.unlink()  # Original mixed diagnostic XML stays in private artifacts.
    dump(dest/'publication-manifest.json',dict(files_sha256={p.name:sha(p) for p in dest.iterdir() if p.is_file() and p.name!='publication-manifest.json'},can_issue=False))
    print(json.dumps(dict(report=str(dest/'verification.html'),controls=len(controls),required_daily_rows=len(daily),can_issue=False)))

if __name__=='__main__':run()
