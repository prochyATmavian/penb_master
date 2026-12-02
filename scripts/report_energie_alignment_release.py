"""Assemble current evidence without promoting regression to PENB approval."""
import json,hashlib,html,xml.etree.ElementTree as ET
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/penb-energie-lt-live-2026-10-21'


def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def tests(path):
    root=ET.parse(path).getroot();suites=root.findall('testsuite')
    result={k:sum(int(s.get(k,0)) for s in suites) for k in ['tests','failures','errors','skipped']}
    if result['failures'] or result['errors']:raise ValueError('Implementation regression failed: '+str(path))
    return result


def report():
    from backend import penb_energie_live
    native=penb_energie_live.read()
    result=read(OUT/'verified-path/result.json');combined=read(OUT/'verified-path/verification.json')
    layout=read(OUT/'verified-path/qa/pdf-layout.json')
    if not layout['visual_review_complete'] or layout['bounds_issues']:raise ValueError('Final PDF review incomplete')
    if combined['standalone_replay']['status']!='reproduced':raise ValueError('Standalone replay incomplete')
    frozen=OUT/'qa-layout-lighting'
    if any(sha(frozen/'backend'/name)!=digest for name,digest in result['source_hashes'].items()):raise ValueError('Archived implementation differs from executed case')
    if any(sha(ROOT/'backend'/name)!=digest for name,digest in result['source_hashes'].items()):raise ValueError('Live source differs from final case; inspect concurrent edits')
    prior=read(OUT/'combined-path-003/result.json')
    numerical=[]
    for key,case in result['cases'].items():
        values={'heat_need_kwh':case['thermal']['annual_heating_need_kwh'],
            'delivered_kwh':case['systems']['annual_delivered_kwh'],
            'nonrenewable_primary_kwh':case['systems']['annual_nonrenewable_primary_kwh']}
        old=prior['cases'][key];oldvalues=[old['thermal']['annual_heating_need_kwh'],old['systems']['annual_delivered_kwh'],old['systems']['annual_nonrenewable_primary_kwh']]
        numerical.append(dict(case=key,**values,previous_values=dict(zip(values.keys(),oldvalues)),
            differences=dict(zip(values.keys(),[a-b for a,b in zip(values.values(),oldvalues)])),
            change_basis='H.5 edge-periodic coefficient, F.2/C.4 with explicit MPO monthly means and explicit hourly lighting/control inputs; combined change, not isolated ground sensitivity or a fitted correction'))
    normative=read(OUT/'normative-release/report.json')
    lighting_profile=read(OUT/'lighting-profile-reconstruction.json')
    unresolved=[dict(id='native.'+r['id'],reason=r['reason'],solution=r['solution']) for r in native['unresolved']]
    unresolved.append(dict(id='native.lighting_profile_precision',reason=lighting_profile['reason'],solution=lighting_profile['proposed_resolution']))
    unresolved += [dict(id='engine.'+r['id'],reason=r['reason'],solution=r['proposed_resolution']) for r in result['verification']]
    for issue in normative['hourly_verification_suite']['input_transcription_source']['issues']:
        unresolved.append(dict(id='source.'+issue['id'],reason=issue['reason'],solution=issue['proposed_resolution']))
    for case in normative['cases']:
        for check in case['checks']:
            if check['status']!='fail':continue
            resolution=check.get('resolution',{})
            unresolved.append(dict(id='comparison.'+case['id']+'.'+check['metric'],
                reason=resolution.get('reason','Přepočet neodpovídá publikované přesnosti zdroje.'),
                solution=('Zachovat výpočet bez předčasného zaokrouhlení a původní publikovaný cíl uvádět jako zdrojový rozpor.'
                    if resolution.get('status')=='explained_premature_source_rounding' else
                    'Získat nezaokrouhlené vstupy tohoto konkrétního příkladu nebo jej nahradit dalším nezávislým úplně doloženým současným případem bez změny původního cíle.')))
    payload=dict(status='working_route_verified_complete_penb_unfinished',complete_solution=False,can_issue=False,
        implemented=['ISO13370 AnnexD vertical/horizontal edge insulation','separate floor-U/soil/hourly film contexts',
            'ISO13370 H.5 periodic edge coefficient and F.2-from-C.4 monthly virtual boundary',
            'explicit internal capacity without envelope rescaling','EN16798-7 mass pressure balance and current-hour thermal feedback',
            'DHW draw-only pipe operation and explicit pump controls','HHV to LHV conversion before Czech indicators',
            'current EN15193-1+A1 hourly maintenance, occupancy, daylight shortfall and separate heat/electricity',
            'glass/frame fractions and glazed doors','standalone replay independent of local vendor fixtures'],
        regression=tests(OUT/'regression-release.xml'),subsequent_ground_pressure_regression=tests(OUT/'regression-ground-pressure.xml'),
        subsequent_report_workflow_regression=tests(OUT/'regression-touchups.xml'),
        subsequent_periodic_ground_regression=tests(OUT/'regression-ground-periodic.xml'),
        subsequent_final_document_regression=tests(OUT/'regression-layout-final.xml'),
        plugin_transport=read(OUT/'plugin-package-execution.json'),
        installed_plugin=read(OUT/'plugin-installed-execution.json'),
        original_MPO_lighting_profile_reconstruction=lighting_profile,
        regression_suites_overlap_not_additive=True,combined_route=combined,pdf=layout,
        native_conditional_system_replay=native['conditional_system_replay'],native_repeat=native['repeat_native_run'],
        normative_components=normative['summary'],hourly_normative_tests=dict(executed=6,accepted=0,
            **normative['hourly_verification_suite']['summary']),
        complete_independent_vendor_buildings_accepted=0,combined_method_change_comparison=numerical,
        historical_acceptance_targets_used=False,original_targets_modified=False,
        deployment=read(OUT/'deployment.json'),unresolved=unresolved,
        current_user_action_required=None,
        remaining_engine_work_is_not_missing_building_input=True)
    (OUT/'verification.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    e=lambda s:html.escape(str(s))
    parts=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>RE:BUILD – stav sjednocení s Energií LT</title>',
        '<style>body{font:16px/1.55 system-ui;max-width:1100px;margin:30px auto;padding:20px;color:#203e37}h1,h2{line-height:1.2}.notice{padding:18px;background:#fff0cf;border-left:5px solid #b77c21}section{border-top:1px solid #ced8d2;padding-top:18px;margin-top:24px}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:10px;border-bottom:1px solid #d8e0da}a{color:#14705e}code{overflow-wrap:anywhere}</style>',
        '<h1>Sjednocení s Energií 2026 LT: ověřený stav</h1><p class="notice"><b>Úplný PENB shodný s Energií ještě není dokončený.</b> Pracovní průchod, dílčí metody a reprodukce jsou ověřené samostatně; žádný celý nezávislý roční případ zatím není přijatý.</p>',
        '<section><h2>Co bylo doplněno</h2><ul>']
    changes=['Okrajové izolace desky a rozlišení odporů podlahy, zeminy a hodinového přestupu.',
        'Oprava periodického vlivu izolace podle H.5 a měsíční virtuální hranice F.2 z C.4, s oddělenou diagnostikou C.3 a volbou hloubky průniku podle H.1.',
        'Doložená vnitřní kapacita a tlaková infiltrace propojená s aktuální teplotou zóny.',
        'Provoz potrubí TV podle odběrů a samostatná regulace čerpadel ve skutečné a referenční budově.',
        'Hodinové osvětlení odděluje údržbu 0,8/MF, obsazenost, deficit denních lx a přeměnu elektřiny na vnitřní teplo.',
        'Explicitní prosklení a rámy včetně prosklených dveří a převod spalného tepla na výhřevnost.',
        'Pracovní PDF a samostatný reprodukční balíček bez závislosti na lokálních výsledcích výrobce.']
    parts += ['<li>'+e(x)+'</li>' for x in changes]
    parts+=['</ul></section><section><h2>Ověření</h2><p>'+str(payload['regression']['tests']-payload['regression']['skipped'])+' testů implementace prošlo v poslední široké sadě; navazující kontroly se překrývají a jejich počty se nesčítají. Kombinovaný syntetický případ vytvořil '+str(layout['pages'])+'stránkové PDF, čtyři roční varianty i citlivost a byl zopakován samostatnou kopií enginu.</p>',
        '<p>TV a čerpadla souhlasí v přesnosti původního CSV ve všech 8 760 hodinách hodnocené i referenční budovy; vytápění má 8 759 shodných hodin a opakovanou nativní nesrovnalost na konci roku.</p>',
        '<p>Osvětlení se již počítá samostatně z původních vstupních lx, absence a klimatu: shodných je 8 756 hodin v obou budovách; tři rozdíly přesahují polovinu tištěné jednotky pouze o 0,000004 Wh a poslední hodina má při požadavku 7,5 lx nativní nulu oproti vypočteným 29,376 Wh.</p>',
        '<p>Převzatou hranicí zůstává potřeba tepla z Energie; dílčí test soustav a světel proto nepotvrzuje vlastní úplný tepelný model, geometrii denního světla ani celý PENB.</p>',
        '<p>Další test vytvořil lx i absenci samostatně z původního profilu MPO: lx souhlasí ve všech hodinách, absence se liší v 1 575 hodinách a výsledná roční elektřina světel se liší přibližně o 0,0245 kWh; nižší číselná přesnost reprodukuje nativní absenci, ale dosud není prokázána jako vnitřní postup výrobce a nestává se pravidlem našeho enginu.</p>',
        '<p>Aktuální normové komponenty: 180/183 shod, tři přísné rozdíly zůstávají viditelné; šest hodinových zkoušek bylo vypočteno, žádná dosud není normově přijatá.</p>',
        '<p>Šest hodinových zkoušek obsahuje 340 porovnání, z nichž je 25 v přesnosti tištěných cílů a 315 mimo ni; komentáře autorů popisují chyby některých původních tabulek, ale samy neprokazují příčinu všech rozdílů.</p>',
        '<p>Balíček pluginu 0.8.40 prošel kontrolou manifestů, archivu a třemi skutečnými MCP voláními; po obnovení připojeného hostu byla navíc jeho nová funkce osvětlení a opravená zemina skutečně zavolána a ověřena.</p>',
        '<p><a href="verified-path/report.pdf">Syntetický pracovní podklad PDF</a> · <a href="verified-path/replay.zip">Reprodukční vstup</a> · <a href="verified-path/runtime/engine.zip">Přesný engine</a> · <a href="normative-release/report.html">Aktuální normové kontroly</a> · <a href="plugin-package-execution.json">Ověření balíčku pluginu</a> · <a href="plugin-installed-execution.json">Skutečné volání instalovaného pluginu</a> · <a href="../rebuild-assistant-0.8.40.zip">Plugin 0.8.40 ZIP</a> · <a href="http://127.0.0.1:8765/api/penb/energie-lt-live-report">Živý audit v MVP</a></p></section>',
        '<section><h2>Každý zbývající problém a jeho řešení</h2>']
    for row in unresolved:parts+=['<article><h3>'+e(row['id'])+'</h3><p><b>Důvod:</b> '+e(row['reason'])+'</p><p><b>Řešení:</b> '+e(row['solution'])+'</p></article>']
    parts+=['</section><section><h2>Součinnost</h2><p>V této etapě nepotřebuji další podklady konkrétní budovy; zbývající implementace a přejímka jsou prací vývoje.</p><p>Případné ověření importu ENEX vyžaduje oficiální specifikaci nebo oprávněný zkušební přístup; podpis specialisty zůstává prázdný.</p></section></html>']
    (OUT/'verification.html').write_text(''.join(parts))
    print(json.dumps(dict(status=payload['status'],regression=payload['regression'],combined_route='reproduced',pages=layout['pages'],can_issue=False),ensure_ascii=False))


if __name__=='__main__':report()
