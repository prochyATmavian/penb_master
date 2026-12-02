"""Publish bounded, reproducible evidence; failed commercial parity stays failed."""
import hashlib
import html
import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'artifacts/penb-monthly-boundaries-2026-11-12'
W=ROOT/'web/verification/penb-monthly-boundaries-2026-11-12'


def read(path):return json.loads((A/path).read_text())
def fmt(x,n=3):return f'{x:,.{n}f}'.replace(',',' ').replace('.',',')

def run():
    W.mkdir(parents=True,exist_ok=True)
    preservation=read('preservation.json');diagnosis=read('coupled/vendor-process-diagnosis.json')
    test_suites=[ET.parse(A/p).getroot().find('testsuite').attrib for p in ('final-tests.xml','inventory-tests.xml')]
    cases=[]
    for folder,label in [('', 'Kontrola: 80 m², stálých20°C'),('buffer/','80 m² a nevytápěný přístavek20 m²'),('coupled/','Propojené vytápěné zóny80+20 m², noční útlum20/15°C')]:
        report=read(folder+'vendor-comparison.json');result=read(folder+'e2e/result.json')
        target=read('vendor-'+folder.rstrip('/')+'-targets.json' if folder else 'vendor-targets.json')
        row=dict(label=label,folder=folder,checks=len(report['checks']),failed_checks=sum(not c['passed'] for c in report['checks']),
            passed=report['passed'],vendor_calculation_id=target['calculation_id'],
            roles={})
        for role in ('actual','classification','requirement'):
            book=result['actual'] if role=='actual' else result['references'][role]['building']
            row['roles'][role]=dict(own_heating_kwh=book['annual_heating_need_kwh'],vendor_heating_kwh=target['overview'][role]['heating_need_kwh'],
                own_delivered_kwh=book['delivered_energy']['annual_delivered_kwh'],vendor_delivered_kwh=target['overview'][role]['delivered_kwh'])
        cases.append(row)
        prefix=folder.rstrip('/') or 'baseline'
        for src,dest in [('e2e/working-penb.pdf','working-penb.pdf'),('e2e/request.json','prepared-request.json'),('e2e/result.json','own-result.json'),('e2e/replay.json','replay.json'),('vendor-comparison.json','vendor-comparison.json')]:
            shutil.copy2(A/(folder+src),W/(prefix+'-'+dest))
    report=dict(date='2026-11-12',task='Opt-in monthly coupled setback and external unconditioned spaces',
        cases=cases,tests=dict(passed=sum(int(s['tests'])-int(s['failures'])-int(s['errors'])-int(s['skipped']) for s in test_suites),
            failures=sum(int(s['failures'])+int(s['errors']) for s in test_suites)),
        preservation=preservation,vendor_process_diagnostic_checks=len(diagnosis['checks']),
        vendor_process_reproduced=diagnosis['vendor_process_reproduced'],
        external_unconditioned_control_parity=cases[1]['passed'],coupled_setback_parity=cases[2]['passed'],
        requested_complete_parity_achieved=False,independent_full_monthly_example_acceptance=False,whole_PENB_accepted=False,
        remaining_new_scope=['Nezávisle posoudit normové zobecnění metodyA při propojeném útlumu; 147 kontrol prokazuje odlišný postup DEKSOFTu, nikoli normovou přejímku našeho zobecnění.'],
        no_user_documents_requested=True,live_api=read('live-proof.json'),
        source_files_sha256={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('backend/penb_monthly_boundaries.py','backend/penb_monthly_balance.py','backend/penb_monthly_project.py','backend/penb_document.py')})
    (A/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    for p in ('verification.json','norm-review.json','preservation.json','vendor-buffer-targets.json','vendor-coupled-targets.json','live-proof.json'):
        shutil.copy2(A/p,W/p)
    for p in ('vendor-process-diagnosis.json','vendor-process-diagnosis.csv'):
        shutil.copy2(A/'coupled'/p,W/p)
    table=[]
    for case in cases:
        for role,title in [('actual','Hodnocená'),('classification','Klasifikační ref.'),('requirement','Požadavková ref.')]:
            r=case['roles'][role]
            table.append(f"<tr><td>{html.escape(case['label'])}<br><small>DEKSOFT #{case['vendor_calculation_id']}</small></td><td>{title}</td><td>{fmt(r['own_heating_kwh'])}</td><td>{fmt(r['vendor_heating_kwh'],1)}</td><td>{fmt(r['own_heating_kwh']-r['vendor_heating_kwh'])}</td></tr>")
    months=[]
    for r in diagnosis['rows']:
        if r['role']!='actual':continue
        months.append(f"<tr><td>{r['month']}</td><td>{fmt(r['profile_mean_Z1_c'],2)}</td><td>{fmt(r['vendor_reproduced_Z1_calculation_c'],2)}</td><td>{fmt(r['vendor_reproduced_building_need_kwh'],3)}</td><td>{fmt(r['own_building_need_kwh'],3)}</td><td>{fmt(r['asymmetric_partition_residual_kwh'],3)}</td></tr>")
    text=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Měsíční větve PENB — ověření12.11.2026</title>
<style>body{{font:16px/1.55 system-ui,sans-serif;color:#1c2928;max-width:1120px;margin:40px auto;padding:0 24px}}h1{{font-size:30px;line-height:1.2}}h2{{font-size:21px;margin-top:32px}}small,.meta{{color:#586963}}table{{border-collapse:collapse;width:100%;font-size:14px;margin:18px 0}}td,th{{padding:10px;border-bottom:1px solid #d4dcd8;text-align:right}}th{{background:#eaf0ec}}td:first-child,th:first-child,td:nth-child(2),th:nth-child(2){{text-align:left}}.status{{border-left:5px solid #b47323;background:#fff7ea;padding:16px 20px}}a{{color:#1b6556}}code{{background:#edf1ef;padding:2px 4px}}.scroll{{overflow:auto}}@media print{{body{{margin:0;max-width:none}}h2{{break-after:avoid}}tr{{break-inside:avoid}}}}</style>
<p class="meta">RE:BUILD · měsíční PENB · 12.listopadu2026 · DEKSOFT ENERGETIKA8.1.4</p><h1>Nevytápěné sousední prostory a propojené útlumy</h1>
<div class="status"><strong>Nevytápěný přístavek:240/240 kontrol souhlasí. Propojený útlum: plná shoda se nepotvrdila.</strong><br>Nové vstupy procházejí přes projektové API, obě reference, M6, kontrolu reprodukce a pracovní PDF. Výsledek s útlumem neoznačujeme za normově přijatý ani za dokončený ověřený PENB.</div>
<h2>Co přibylo</h2><p>Volitelné <code>external_unconditioned</code> eviduje skutečná rozhraní, venkovní vodivost, měsíční zisky a samostatnou návrhovou hranici. Zisky se omezí a přiřadí právě jednou; nevytápěná plocha nevstupuje do energeticky vztažné plochy. Každá reference počítá vlastní b ze svého U. <code>monthly_coupling</code> řeší propojené měsíční teploty, týdenní útlumy a společné stavy neobsazenosti. Výsledek obsahuje konvergenci, zdroje a otisky výpočtu.</p>
<p>Původní výchozí cesty se zachovaly: šest původních případů má přesně stejné výstupy mimo otisk implementace a těla funkcí potřeby tepla a samostatného útlumu jsou shodná. Původní implementační a přejímkové stavy všech54 položek registru se nezměnily; jiný souběžný úkol doplnil pouze evidenci FVE, kterou jsme zachovali.</p>
<h2>Stejné fyzické vstupy a oddělené referenční role</h2><p>Kontrolní geometrie10×8×2,7m, stěna U0,30, střecha U0,20, podlaha nad venkovním vzduchem U0,40, Cm165kJ/(m²K), nulové zisky a větrání, plyn: výroba95%, rozvod89%, sdílení88%, čerpadlo13,6W. Přístavek má10×2×2,7m, rozhraní27m², He23,34W/K. U útlumu je přístavek vytápěný20°C a hlavní zóna snižuje teplotu na15°C osm hodin každou noc. V referenci je správně vybraná stěna mezi vytápěnými prostory do5K, Urec1,80; srovnávací vodivost včetně výslovné přirážky je49,14W/K.</p>
<p>Jsou to syntetické numerické kontroly se shodnými připravenými údaji. Nulové zisky a nulové hygienické větrání nepředstavují standardizované užívání skutečného rodinného domu. Všechny přejímky celého PENB proto zůstávají vypnuté.</p>
<div class="scroll"><table><thead><tr><th>Případ</th><th>Role</th><th>RE:BUILD[kWh/rok]</th><th>DEKSOFT[kWh/rok]</th><th>Rozdíl[kWh/rok]</th></tr></thead><tbody>{''.join(table)}</tbody></table></div>
<p>Základní případ:132/132 kontrol; nevytápěný přístavek:240/240 kontrol včetně b/Tu odvozené vazby, časové konstanty, potřeb, plynu, pomocné elektřiny, dodané a primární energie. Tolerance energetických součtů0,5kWh vychází z tištěných výsledků; pro meziteploty0,005K, pro časovou konstantu0,05h. Rozdíl pomocné elektřiny119,136 proti119,26kWh se eviduje a nedolaďuje koeficientem.</p>
<h2>Proč se útlum rozchází</h2><p>Průměr nastavených teplot je(16×20+8×15)/24=18,333°C. DEKSOFT používá tuto hodnotu pro sousední zónu a pro předběžný ekvivalentní H/τ. Vlastní výpočtová teplota hlavní zóny přitom vychází přibližně19,50°C v lednu. Následné mezizónové toky proto používají rozdílné teploty téhož prostoru. Diagnostika bez přizpůsobení vstupů reprodukuje všech147 měsíčních a ročních kontrol hodnocené budovy a obou referencí. Diagnostika se nepoužívá ve výrobním výpočtu.</p>
<p>Po opravě kategorie společné stěny vykazuje referenční výpočet DEKSOFTu v červnu předběžné τ=−80,9h. Jde o důsledek přepočtu H při průměru nastavených teplot, nikoli o zápornou fyzickou vodivost. Tento postup nepřebíráme jako normovou referenci. ČSN EN ISO52016-1, D.3/D.1 vyžaduje skutečnou střední teplotu sousední zóny a iteraci; samotná shoda s komerčním programem tuto podmínku nenahrazuje.</p>
<div class="scroll"><table><thead><tr><th>Měsíc</th><th>Průměr nastavení[°C]</th><th>DEK výpočtová[°C]</th><th>DEK potřeba[kWh]</th><th>Naše potřeba[kWh]</th><th>Nesymetrie DEK mezizónových toků[kWh]</th></tr></thead><tbody>{''.join(months)}</tbody></table></div>
<p><strong>Zbývající přejímka:</strong> nezávisle posoudit normové zobecnění metodyA na pevné měsíční sousední teploty; analytický RC integrál, rovnice D.1 a konvergence jsou otestované, ale nejsou vydávány za nezávislou přejímku obecného vícezónového PENB. Nyní od uživatele nepožadujeme další podklady.</p>
<h2>Testy a opakovatelnost</h2><p>{report['tests']['passed']} cílených testů prošlo, {report['tests']['failures']} selhání. Případy prošly registrací zdroje, vazbou na geometrii, oběma referencemi, M6, přepočtem protokolu a exportem pracovního PDF. Živé lokální API ověřilo obě nové větve i shodu otisků načteného kódu; restart byl proveden se zálohou a shodnými obsahy projektů, revizí a úloh. Uzavření teplotní iterace je v API výslovně označeno jako numerické uzavření; nepovoluje vydání průkazu. Neplatná data, zdrojový rozpor a nedosažená konvergence se odmítají.</p>
<ul><li><a href="buffer-working-penb.pdf">Pracovní PENB — nevytápěný přístavek</a> · <a href="buffer-prepared-request.json">úplné připravené zadání</a> · <a href="buffer-vendor-comparison.json">240 porovnání</a></li><li><a href="coupled-working-penb.pdf">Pracovní PENB — propojený útlum</a> · <a href="coupled-prepared-request.json">úplné připravené zadání</a> · <a href="coupled-vendor-comparison.json">nezamaskované neshody</a></li><li><a href="vendor-process-diagnosis.json">Reprodukce postupu DEKSOFTu147/147</a> · <a href="vendor-process-diagnosis.csv">měsíční rozpisCSV</a></li><li><a href="verification.json">Strojový přehled ověření</a> · <a href="preservation.json">Zachování původních cest</a> · <a href="norm-review.json">Použité normy, články a otisky</a></li></ul>
<h2>Primární podklady</h2><p>Dodané plné znění ČSN EN ISO52016-1:2019 kat508210, zejména6.4.5,6.6.7–8,6.6.11.3,6.6.11.6 a přílohyD/E; ČSN EN ISO13789:2019 kat507363, C.1. Opravený přepočet Tu bez zisků potvrzuje <a href="https://deksoft.eu/technicke-forum/pdf?id=112">technický podklad DEKSOFTu</a>; způsob přerušovaného vytápění popisuje <a href="https://deksoft.eu/technicke-forum/pdf?id=128">DEKSOFT k metoděA</a>. <a href="https://epb.center/document/demo-en-iso-52016-1/">EPB Center</a> výslovně vymezuje demonstrační tabulky jako doplněk normy. Chráněné texty norem zde nezveřejňujeme.</p></html>'''
    # Typography applies to visible text only, never CSS, URLs or JSON operands.
    def readable(match):
        value=match.group(1)
        value=re.sub(r'(?<=[A-Za-zÁ-ž])(?=\d)', ' ',value)
        value=re.sub(r'(?<=\d)(?=(?:kWh|kJ|m²|°C|W|K|h\b))',' ',value)
        value=re.sub(r'(?<=\d)\.(?=[A-Za-zÁ-ž])','. ',value)
        value=value.replace('M 6','M6').replace(':240',': 240').replace(':132',': 132')
        return '>'+value+'<'
    body_start=text.index('</style>')+len('</style>')
    text=text[:body_start]+re.sub(r'>([^<>]+)<',readable,text[body_start:])
    (W/'index.html').write_text(text)
    (A/'index.html').write_text(text)
    print(json.dumps(dict(report=str(W/'index.html'),tests=report['tests'],requested_complete_parity_achieved=False),ensure_ascii=False,indent=2))

if __name__=='__main__':run()
