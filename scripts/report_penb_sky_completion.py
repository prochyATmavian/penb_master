"""Consolidate the input fix and remaining acceptance gaps without issuing PENB."""
import hashlib
import html
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/penb-thermal-cause-2026-10-21'


def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,value):p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


GAPS=[
    dict(id='hourly-thermal',reason='Po opravě vstupu zůstává v původní úloze roční rozdíl+0,159% a+0,633% a největší hodinový rozdíl1230,68W, takže celá tepelná úloha ještě není přijata.',
        solution='Izolovanými nativními testy oddělit uzlové parametry obálky, průběh půdy, sluneční zisky a tlakové proudění bez přizpůsobování koeficientů ročnímu cíli.'),
    dict(id='six-hourly-tests',reason='Všech šest případů má požadované výstupy, ale315/340porovnání je mimo přesnost původního tisku a část rozdílů není vysvětlena ani autorskými připomínkami.',
        solution='Porovnat úplné hodinové toky stejného zadání s nezávislým současným řešičem a získat vyjasnění rozporů zdroje bez přepisování původních cílů či vlastní normové tolerance.'),
    dict(id='zones-reference',reason='Převod vnitřní kapacity konkrétního vzoru je nativně potvrzený, ale všechny české referenční volby a vícezónové případy nejsou nezávisle přijaty.',
        solution='Doplnit vícezónový současný kontrolní projekt s úplnými vstupy a ověřit referenci i tepelné vazby po jednotlivých tocích.'),
    dict(id='ground',reason='Okrajová izolace a F.2 jsou implementované, ale shodné měsíční podmínky obou budov a všechny zvláštní zemní větve nejsou ověřené.',
        solution='Porovnat přesné měsíční virtuální teploty a samostatné zemní komponenty v dalších doložených současných zadáních.'),
    dict(id='systems',reason='Dílčí TV a pomocná elektřina souhlasí, ale podrobné TČ, chlazení, centrální vzduchotechnika a některé akumulační a obnovitelné větve nejsou úplně implementované nebo přijaté.',
        solution='Postupně doplnit chybějící modely zařízení a jejich vazby a pro každý doložený režim porovnat výkon, dodanou energii i vratné teplo s nezávislým současným výpočtem.'),
    dict(id='moisture-input-and-plant',reason='Nová vlhkostní bilance prošla12analytickými a API testy, ale přepočet venkovní vlhkosti a centrální úprava vzduchu v celém PENB nejsou přijaté.',
        solution='Ověřit vstupní měrnou vlhkost M1-13 a doplnit skutečné centrální zařízení včetně energie, citelného účinku a vazby na zóny.'),
    dict(id='lighting-boundary',reason='Vlastní osvětlení souhlasí v8756/8760hodinách vzoru a nativní poslední hodina má nevysvětlenou nesrovnalost.',
        solution='Ověřit denní světlo, profil absence a hranici roku z nativních mezivýpočtů bez nulování správných hodin nebo opisování výsledkové chyby.'),
    dict(id='public-reference-precision',reason='Ve183současných dílčích porovnáních zůstávají3původní přísné neshody a dvě nemají dostatečně přesné zveřejněné vstupy.',
        solution='Získat přesné původní hodnoty těchto dvou příkladů a přepočítat je při zachování původního auditu a tištěných cílů.'),
    dict(id='document',reason='Pracovní cesta do nepodepsaného PDF funguje, ale úplnost závazného PENB včetně částiE a všech podkladových metod není přijata.',
        solution='Po ověření metod dokončit mapování závazné přílohy vyhlášky a porovnat celý protokol i grafickou část s nezávislým současným PENB.'),
    dict(id='enex',reason='Originální export Energie je zachovaný, ale náš výstup nebyl ověřen proti aktuálnímu závaznému XSD ani skutečnému importu ENEX.',
        solution='Získat aktuální specifikaci nebo autorizovaný testovací import a ověřit připravený export ve spolupráci se specialistou.')]


def run():
    from backend import penb_energie_live
    penb_energie_live.verified()
    tests=read(OUT/'software-tests.json')
    current=read(OUT/'current-normative/report.json');suite=current['hourly_verification_suite']
    corrected=read(OUT/'corrected-full-pipeline/verification.json')
    original=read(OUT/'original-source-thermal/verification.json')
    capacity=read(OUT/'native-capacity-total/verification.json')
    deployment=read(OUT/'deployment.json')
    frozen=read(OUT/'frozen-engine/manifest.json')
    assert all(sha(ROOT/'backend'/name)==value for name,value in frozen.items())
    baseline=read(ROOT/'artifacts/penb-completion-2026-10-21/verification.json')
    assert deployment['project_document_hashes']==baseline['project_document_hashes']
    result=dict(complete=False,complete_unsigned_penb=False,can_issue=False,full_czech_penb_validated=False,
        validation_policy='current_editions_only',energyplus_used=False,
        root_cause=dict(corrected=True,source_main_zone_sky_factor=0,incorrect_conversion_default=.5,
            native_source_elements_reviewed=16,generic_default_changed=False,coefficients_fitted=False,
            baseline_before_difference_percent=4.388574961562033,
            controlled_after=corrected['cases'][0],source_evidence='../../validation/penb/energie-lt-sky-inputs-2026-10-21/sky-inputs.json'),
        original_input_thermal=original['cases'],controlled_recalculations=corrected['cases'],
        capacity_unit_equivalence=capacity,software_tests=tests,
        current_component_checks=current['summary'],
        six_hourly_tests=dict(executed=6,accepted=0,**suite['summary'],clause_review=suite['current_clause_review']),
        moisture_component=read(OUT/'moisture-component/verification.json'),
        native_completed_controlled_runs_this_turn=4,native_vm_pause_idle_restored=True,
        source_files_frozen=len(frozen),project_documents_preserved=9,
        expected_targets_modified=False,unresolved=GAPS,
        user_cooperation=dict(required_for_current_development=False,
            helpful='Anonymizovaný současný vícezónový nativní projekt s přesnými vstupy a výstupy by pomohl další nezávislé přejímce.',
            later_for_enex='Přístup specialisty k povolenému testovacímu importu až po přípravě konkrétního předávacího souboru.'),
        deployment=deployment,full_thermal_predictions_use_native_heating_or_temperature_outputs_as_inputs=False,
        conditional_component_boundaries_are_reported_separately=True)
    write(OUT/'verification.json',result)
    e=lambda x:html.escape(str(x));rows=[]
    for r in original['cases']:
        rows.append('<tr>'+''.join('<td>'+e(r[k] if k=='case' else f'{r[k]:.6f}')+'</td>' for k in
            ['case','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent','rms_hourly_power_difference_w'])+'</tr>')
    body=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>PENB: opravený převod vstupů a skutečný stav ověření</title><style>body{font:16px/1.55 system-ui;max-width:1120px;margin:35px auto;padding:20px;color:#203e39}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:10px;border-bottom:1px solid #ced8d3}section{padding:16px 0;border-top:1px solid #ced8d3}aside{background:#fff0cf;padding:20px}a{color:#12644c}code{overflow-wrap:anywhere}</style>'
        '<h1>Příčina rozdílu 4,4 % je opravená</h1><p>Náš převod nahrazoval výslovnou nulovou viditelnost oblohy výchozí hodnotou 0,5; skutečná zadání všech osmi neprůsvitných prvků a osmi výplní byla znovu přečtená v kopii původní úlohy Energie.</p>'
        '<p>Kontrolní případ bez netěsnosti nyní dává <b>4 455,091 kWh proti 4 456,357 kWh</b>, tedy <b>−0,0284 %</b>; tato hodnota se týká roční potřeby tepla kontrolního případu.</p>'
        '<aside><b>Úplný ověřený PENB ještě nevzniká.</b> Dobrá roční shoda neuzavírá hodinové rozdíly, šest normových porovnání ani zbývající soustavy a závazný dokument.</aside>'
        '<section><h2>Původní zadání včetně infiltrace a TV</h2><p>Potřeba je vypočtená vlastním řešičem ze zdrojových vstupů a předaná soustavám; původní výsledky Energie se použijí až pro porovnání.</p><table><tr><th>Budova</th><th>Náš výpočet kWh</th><th>Energie kWh</th><th>Roční rozdíl %</th><th>Hodinová RMS W</th></tr>'+''.join(rows)+'</table></section>',
        '<section><h2>Ověřené změny</h2><ul><li>Zadaná viditelnost oblohy včetně nuly přežije převod, referenci a opatření; obecný geometrický výchozí činitel zůstává zachovaný.</li>'
        '<li>Nativní zadání 165 kJ/(m²·K) a 14,85 MJ/K dává totožné výsledky ve všech 8 760 hodinách obou budov.</li>'
        '<li>Nová vlhkostní bilance podle ISO 52016 zachovává vodní bilanci a rozlišuje latentní potřebu od spotřeby zařízení; centrální soustava tím není doplněná.</li>'
        '<li>'+e(tests['unique_passed_tests'])+' různých softwarových testů prošlo; '+e(len(frozen))+' souborů backendu je zachycených pro reprodukci a všech devět projektových dokumentů zůstalo beze změny.</li></ul></section>',
        '<section><h2>Normová porovnání</h2><p>Současné dílčí příklady: 180/183 shod, tři původní přísné neshody zachované.</p><p>Šest hodinových případů je vypočtených včetně ročních, měsíčních a obou požadovaných dnů; 25/340 porovnání souhlasí při přesnosti tisku, 315 nikoli a žádný případ se nevykazuje jako normově přijatý.</p><p>Článek 7.2.4 neudává číselnou přejímací toleranci; autorské připomínky k původním tabulkám nejsou formálním přepsáním očekávaných cílů.</p>'
        '<p><a href="current-normative/report.html">Všechna současná porovnání a původní cíle</a></p></section>',
        '<section><h2>Každý zbývající problém a řešení</h2>']
    for gap in GAPS:body.append('<h3>'+e(gap['id'])+'</h3><p><b>Důvod:</b> '+e(gap['reason'])+'</p><p><b>Další krok:</b> '+e(gap['solution'])+'</p>')
    body+=['</section><section><h2>Součinnost</h2><p>Pro pokračování vývoje nyní není nutný nový podklad od uživatele; nehotové metody zůstávají úkolem vývoje.</p><p>'+e(result['user_cooperation']['helpful'])+'</p><p>'+e(result['user_cooperation']['later_for_enex'])+'</p></section>',
        '<section><h2>Doklady a opakování</h2><p><a href="corrected-full-pipeline/verification.html">Oprava a čtyři řízené nativní zásahy</a> · <a href="original-source-thermal/verification.html">Původní úplné zdrojové zadání</a> · <a href="native-capacity-total/verification.json">Převod kapacity</a> · <a href="verification.json">Úplný strojový přehled</a> · <a href="README.md">Postup reprodukce a rozsah metod</a></p><p><a href="http://127.0.0.1:8765/api/penb/energie-lt-live-report">Živý přehled v MVP</a></p></section></html>']
    (OUT/'verification.html').write_text(''.join(body))
    print(json.dumps(dict(complete=False,software_tests=tests['unique_passed_tests'],root_cause_fixed=True,six_cases_accepted=0,projects_preserved=9),ensure_ascii=False))


if __name__=='__main__':run()
