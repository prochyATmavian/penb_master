"""Causal controls for the sealed three-tool synthetic box, no engine fitting.

run-zero: application Python; compare: bundled Python (CSV/XLSX only).
The DEK custom-sky formula diagnoses an optional vendor setting; it is NOT
adopted as a current normative route in the production calculation.
"""
import argparse
import csv
import gzip
import hashlib
import json
import math
import re
from pathlib import Path
import urllib.request
from datetime import datetime, timedelta

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'artifacts/penb-three-way-cause-2026-10-22'
OLD = ROOT/'artifacts/penb-vendor-common-case-2026-10-22'
OWN = ROOT/'artifacts/penb-three-way-common-case-2026-10-22'


def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix=='.gz' else b)


def write(name,data):
    b=(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode()
    (OUT/name).write_bytes(gzip.compress(b,mtime=0) if name.endswith('.gz') else b)


def run_zero(floor_wall=False, sky_k=0):
    case=read(OWN/'hourly-zone-input.json')
    case['sky_temperature_difference_k']=sky_k
    stem=('wall-typed-floor-'+('zero-sky' if sky_k==0 else 'sky11')) if floor_wall else 'zero-sky'
    if floor_wall:
        # A categorical source-backed hypothesis, NOT a fitted coefficient:
        # the native Energie "Sokl" is still typed as heavy exterior WALL.
        # Check whether wall convection (2.5) was therefore applied to it.
        # Its documented U remains 0.40. This is a diagnostic, not a correction
        # to the physical floor or the production solver.
        s=case['surfaces'][2]
        s['hci_w_m2k']=2.5
        s['resistance_m2k_w']=1/.4-1/(2.5+5.13)-1/24.14
        case['name']='Diagnostic: native wall-type convection for nominal floor'
        case['source_basis']['title']='Diagnostic hypothesis from native Energie heavy exterior wall type for Sokl, not normative acceptance'
    write(stem+'-input.json',case) # input frozen before reference outputs
    request=urllib.request.Request('http://127.0.0.1:8765/api/penb/hourly-zone?include_hourly=true',
        data=json.dumps(case).encode(),headers={'Content-Type':'application/json'},method='POST')
    with urllib.request.urlopen(request,timeout=180) as r: result=json.loads(r.read())
    write(stem+'-api-result.json.gz',result)
    print(json.dumps({'case':stem,'heating_kwh':result['annual_heating_need_kwh'],
        'implementation_sha256':result['implementation_sha256']},indent=2))


def stats(a,b):
    d=np.array(a)-np.array(b)
    return dict(first_kwh=math.fsum(a)/1000,second_kwh=math.fsum(b)/1000,
        difference_kwh=math.fsum(d)/1000,max_abs_hourly_wh=float(abs(d).max()),
        rms_hourly_wh=float(np.sqrt(np.mean(d*d))),sum_abs_hourly_kwh=math.fsum(abs(d))/1000)


def native_energy_control(q, fixed, result):
    # Reuse the sealed read-only parser, never vendor numerical targets.
    from compare_penb_vendors_common import native_csv, column
    folder=OUT/'energie-floor-control'
    path=folder/'Demo LT 2026_HodinovaData_Zona01.csv'
    if not path.exists():
        return
    blocks=native_csv(path)  # rejects partial exports and unordered hours
    prior=native_csv(OLD/'energie-run-002/Demo LT 2026_HodinovaData_Zona01.csv')
    if blocks[0]!=prior[0]:
        raise ValueError('Native floor control changed hourly input profiles')
    energy=column(blocks[1], 'Energy need for heating [Wh]')
    if not np.all(np.isfinite(energy)):
        raise ValueError('Non-finite native Energy results')
    hashes=json.loads((folder/'before-run-hashes.json').read_text(encoding='utf-8-sig'))
    if [r['Name'] for r in hashes if r['Changed']]!=['Demo LT 2026.DT6']:
        raise ValueError('The floor experiment changed other archived native inputs')
    # Categorical change was read and made through the real native form.
    # This byte audit checks its scope, and does not edit native structures.
    a=(OLD/'energie-run-002/Demo LT 2026.DT6').read_bytes()
    b=(folder/'Demo LT 2026.DT6').read_bytes()
    positions=[i for i,(x,y) in enumerate(zip(a,b)) if x!=y]
    input_diffs=[]
    for suffix in ('D01','DT1','DT2','DT3','DT5','DT6','DT7','DT9','F01','K01','O01','P01','S01','Z01'):
        filename='Demo LT 2026.'+suffix
        old=OLD/'energie-run-002'/filename;new=folder/filename
        input_diffs.append({'file':filename,'same':old.read_bytes()==new.read_bytes(),
            'old_sha256':hashlib.sha256(old.read_bytes()).hexdigest(),
            'new_sha256':hashlib.sha256(new.read_bytes()).hexdigest()})
    if [r['file'] for r in input_diffs if not r['same']]!=['Demo LT 2026.DT6','Demo LT 2026.S01']:
        raise ValueError('Unexpected native inputs changed during recomputation')
    # Native calculation propagates the type into S01 construction copies.
    # Verify the actual report's entire input section as an independent check:
    # only graphic captions and the type-derived normative U requirement differ.
    captions={'Teplota venkovního vzduchu během roku [°C]:',
        'Intenzita globálního slunečního záření na horizontální rovinu během roku [W/m2]:'}
    def input_lines(path):
        text=path.read_text().split('PŘEHLEDNÉ VÝSLEDKY VÝPOČTU')[0]
        lines=[l.strip() for l in text.splitlines() if l.strip() and l.strip() not in captions]
        return [re.sub(r'(Sokl\s+80,00\s+0,40\s+1,00\s+32,000\s+)0,(30|24)$',r'\1<type-derived requirement>',l) for l in lines]
    if input_lines(OLD/'energie-run-002/actual-report.txt')!=input_lines(folder/'actual-report.txt'):
        raise ValueError('Native actual report changed other physical or operational inputs')
    result['native_floor_control']={
        'file':str(path.relative_to(ROOT)),
        'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
        'hours':len(energy), 'hourly_profiles_identical':True,
        'before_run_changed_native_input_files':['Demo LT 2026.DT6'],
        'after_run_changed_native_input_files':['Demo LT 2026.DT6','Demo LT 2026.S01'],
        'complete_native_input_comparison':input_diffs,
        'native_actual_report_input_section_matches':True,
        'native_report_type_derived_requirement_change':'floor UN20 .30 -> .24; actual U stays .40',
        'native_s01_propagation':'Native recalculation updates construction copies and type-derived parameters; reviewed using the actual report, no binary edits performed.',
        'dt6_same_length':len(a)==len(b), 'dt6_changed_bytes':positions,
        'old_category':'heavy external wall; native name Sokl',
        'new_category':'floor over external air; native name Sokl',
        'native_type_control_readback':'windows/set-floor-type and windows/save-floor-type',
        'rebuild_vs_energie':stats(q,energy),
        'dek_fixed_vs_energie':stats(fixed,energy),
        'old_vs_new_energie':stats(column(prior[1],'Energy need for heating [Wh]'),energy),
        'prediction_recorded_before_native_result_kwh':result['prospective_energy_floor_type_control_kwh'],
        'actual_minus_prediction_kwh':math.fsum(energy)/1000-result['prospective_energy_floor_type_control_kwh'],
        'residual_cause_proven':False,
        'residual_note':'Remaining numerical difference is measured; its exact internal cause is not established.'}
    result['prospective_control_not_yet_observed']=False
    months=np.array([(datetime(2001,1,1)+timedelta(hours=i)).month for i in range(8760)])
    result['monthly_controls']=[dict(month=m,rebuild_kwh=math.fsum(q[months==m])/1000,
        dek_fixed_kwh=math.fsum(fixed[months==m])/1000,
        energie_floor_kwh=math.fsum(energy[months==m])/1000,
        rebuild_minus_energie_kwh=math.fsum((q-energy)[months==m])/1000) for m in range(1,13)]
    result['native_floor_control']['heating_on_off_disagreement_hours']=int(np.sum((q>.0005)!=(energy>.0005)))
    with (OUT/'three-way-corrected-hourly.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['hour','month','rebuild_wh','dek_fixed_wh','energie_floor_control_wh','rebuild_minus_energie_wh'])
        w.writerows((i+1,months[i],q[i],fixed[i],energy[i],q[i]-energy[i]) for i in range(8760))
    with (OUT/'three-way-corrected-monthly.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(result['monthly_controls'][0]));w.writeheader();w.writerows(result['monthly_controls'])


def compare():
    import openpyxl
    case=read(OWN/'hourly-zone-input.json');ss=case['surfaces'];area=math.fsum(s['area_m2'] for s in ss)
    # DEK documentation story165, displayed equation51: deltaSky + 273, not
    # an inferred coefficient. The original wall alone had custom emissivity.
    custom_hr=4*.9*5.67e-8*(case['sky_temperature_difference_k']+273)**3
    n=len(ss);matrix=np.zeros((n+2,n+2));rhs=np.zeros(n+2)
    for i,s in enumerate(ss):
        total=s['hce_w_m2k']+s['hre_w_m2k'];k=1/(s['resistance_m2k_w']+1/total)
        matrix[i,i]=-k-s['hci_w_m2k']-s['hri_w_m2k']
        matrix[i,n]=s['hci_w_m2k']-s['hri_w_m2k'];matrix[i,n+1]=.6/area
        forcing=-(custom_hr-4.14)*.5*11 if i==0 else 0
        rhs[i]=-k*forcing/total
        matrix[n,i]=s['area_m2']*s['hci_w_m2k'];matrix[n+1,i]=s['area_m2']/area
    matrix[n,n]=-math.fsum(s['area_m2']*s['hci_w_m2k'] for s in ss)
    matrix[n,n+1]=.4;matrix[n+1,n]=1
    dc=np.linalg.solve(matrix,rhs)
    book=openpyxl.load_workbook(OLD/'deksoft/data_hodnocena_budova_1006890.xlsx',read_only=True,data_only=True)
    rows=list(book.active.iter_rows(min_row=4,values_only=True));book.close()
    own=read(OWN/'building-api-result.json.gz')
    q=np.array([h['zones']['Z1']['power_w'] for h in own['hourly']])
    air=np.array([h['zones']['Z1']['air_temperature_c'] for h in own['hourly']])
    qd=np.array([r[6] for r in rows]);td=np.array([r[17] for r in rows]);ad=np.array([r[9] for r in rows])
    t=np.array([h['temperature_c'] for h in case['hours'][744:]])
    zero=read(OUT/'zero-sky-api-result.json.gz')
    with (OLD/'comparison-sky0-hourly.csv').open() as f: oldzero=list(csv.DictReader(f))
    ze=np.array([float(r['energie_heat_need_Wh']) for r in oldzero])
    zq=np.array([r['power_w'] for r in zero['hourly']])
    result=dict(custom_wall_sky_coefficient_w_m2k=custom_hr,
        fixed_sky_coefficient_w_m2k=4.14,
        source_url='https://deksoft.eu/technicke-forum/pdf?id=165',
        original_wall_mode='custom emissivity 0.9',original_roof_floor_mode='fixed 4.14',
        old_input_equivalence_claim_rejected=True,engine_modified=False,outputs_fitted=False,
        max_climate_temperature_difference_c=float(abs(td-t).max()),
        predicted_cold_heating_offset_w=float(dc[-1]),
        observed_january_offset_min_w=float((qd-q)[:744].min()),
        observed_january_offset_max_w=float((qd-q)[:744].max()),
        january_offset_prediction_max_error_w=float(abs((qd-q)[:744]-dc[-1]).max()),
        predicted_cold_air_offset_k=float(dc[-2]),
        january_air_prediction_max_error_k=float(abs((ad-air)[:744]-dc[-2]).max()),
        zero_sky_our_vs_energie=stats(zq,ze),
        full_penb_validated=False,can_issue=False)
    if (OUT/'wall-typed-floor-zero-sky-api-result.json.gz').exists():
        variant=read(OUT/'wall-typed-floor-zero-sky-api-result.json.gz')
        result['wall_typed_floor_hypothesis_zero_sky']=stats([r['power_w'] for r in variant['hourly']],ze)
        result['wall_typed_floor_hypothesis_accepted_as_normative']=False
    if (OUT/'wall-typed-floor-sky11-api-result.json.gz').exists():
        with (OLD/'comparison-hourly.csv').open() as f: erows=list(csv.DictReader(f))
        eq=np.array([float(r['energie_heat_need_Wh']) for r in erows])
        variant=read(OUT/'wall-typed-floor-sky11-api-result.json.gz')
        result['wall_typed_floor_hypothesis_sky11']=stats([r['power_w'] for r in variant['hourly']],eq)
        result['prospective_energy_floor_type_control_kwh']=(
            math.fsum(eq)/1000 - (variant['annual_heating_need_kwh']-own['annual_heating_need_kwh']))
        result['prospective_control_not_yet_observed']=True
    if len(q)!=8760 or len(zq)!=8760:raise ValueError('Incomplete annual control')
    files=list((OUT/'deksoft-fixed').glob('*.xlsx')) if (OUT/'deksoft-fixed').exists() else []
    if len(files)==1:
        book=openpyxl.load_workbook(files[0],read_only=True,data_only=True)
        nr=list(book.active.iter_rows(min_row=4,values_only=True));book.close()
        if len(nr)!=8760:raise ValueError('Incomplete new DEK control')
        fixed=np.array([r[6] for r in nr]);result['fixed_dek_vs_our']=stats(fixed,q)
        result['fixed_dek_file']={'path':str(files[0].relative_to(ROOT)),'sha256':hashlib.sha256(files[0].read_bytes()).hexdigest()}
        result['dek_old_vs_fixed']=stats(qd,fixed)
        result['fixed_input_profile_checks']={
            'zero_all_gains':all(all(abs(float(r[i]))<1e-10 for i in range(1,6)) for r in nr),
            'zero_all_airflows':all(all(abs(float(r[i]))<1e-10 for i in (14,15,16)) for r in nr),
            'same_hourly_climate':all(r[17]==old[17] and r[18]==old[18] for r,old in zip(nr,rows)),
            'same_8760_order':all(int(r[0])==i+1 for i,r in enumerate(nr))}
        with (OUT/'fixed-control-hourly.csv').open('w',newline='') as f:
            w=csv.writer(f);w.writerow(['hour','rebuild_wh','dek_fixed_wh','dek_original_wh'])
            w.writerows((i+1,q[i],fixed[i],qd[i]) for i in range(8760))
        native_energy_control(q,fixed,result)
    write('diagnosis.json',result)
    render(result)
    print(json.dumps(result,ensure_ascii=False,indent=2))


def render(d):
    if 'fixed_dek_vs_our' not in d:return
    fmt=lambda x:f'{x:,.6f}'.replace(',',' ').replace('.',',')
    scientific=lambda x:f'{x:.3g}'.replace('.',',')
    fixed=d['fixed_dek_vs_our'];old=d['dek_old_vs_fixed'];zero=d['zero_sky_our_vs_energie']
    floor=d.get('wall_typed_floor_hypothesis_zero_sky')
    hypothesis=(f'<p>Samostatná lokální diagnostika: při použití přestupu vnější stěny pro prvek, který je v Energii pojmenován „Sokl“ a veden jako vnější stěna, zbývá bez sálání rozdíl {fmt(floor["difference_kwh"])} kWh/rok a RMS {fmt(floor["rms_hourly_wh"])} Wh. Jde zatím o hypotézu založenou na doloženém typu konstrukce, nikoli o přijatou změnu fyzické podlahy nebo normové metody.</p>' if floor else '')
    if 'wall_typed_floor_hypothesis_sky11' in d:
        h=d['wall_typed_floor_hypothesis_sky11']
        hypothesis+=f'<p>Také se sáláním 11 K dává tato stejná, předem určená diagnostika {fmt(h["first_kwh"])} kWh, proti původní Energii zůstává {fmt(h["difference_kwh"])} kWh. Pro přímý kontrolní zásah do Energie je před jeho výsledkem zaznamenána předpověď {fmt(d["prospective_energy_floor_type_control_kwh"])} kWh; přímý výsledek tohoto zásahu zatím není ověřen.</p>'
    native=d.get('native_floor_control')
    energy_row=''
    energy_section=f'''<div class="pending"><p>Původní Energie má 7 915,962767 kWh/rok, tedy o 33,004698 kWh více než náš výpočet a sjednocený DEKSOFT. Při nulovém sálání oblohy zůstává rozdíl {fmt(zero['difference_kwh'])} kWh (RE:BUILD − Energie); příčina tohoto rozdílu tedy není totožná s volbou vlastní emisivity stěny v DEKSOFTu.</p>{hypothesis}</div>'''
    heading='Rozdíl proti DEKSOFTu měl konkrétní příčinu v zadání'
    csv_name='fixed-control-hourly.csv'
    if native:
        n=native['rebuild_vs_energie'];delta=native['old_vs_new_energie']
        heading='Dvě neshody v zadání vysvětlily rozdíl mezi třemi nástroji'
        energy_row=f'<tr><td>Energie — nová kontrolní kopie s podlahou nad venkovním prostorem</td><td>{fmt(n["second_kwh"])}</td></tr>'
        energy_section=f'''<div class="box"><p>V původní Energii byl prvek „Sokl“ o ploše 80 m² stále veden jako těžká vnější stěna, přestože ve společném zadání představoval podlahu nad exteriérem. V samostatné kopii REBUILD_LT_FLOOR_CONTROL_20261022 jsme v nativním formuláři změnili jen typ na „strop s podlahou nad venkovním prostorem“; U = 0,40 W/(m²K), kapacita, geometrie, klima a hodinové profily zůstaly zachované.</p>
<p>Skutečný roční výpočet Energie po opravě: <b>{fmt(n['second_kwh'])} kWh</b>, změna o {fmt(delta['difference_kwh'])} kWh. Zbývá rozdíl RE:BUILD − Energie <b>{fmt(n['difference_kwh'])} kWh/rok ({fmt(100*n['difference_kwh']/n['second_kwh'])} %)</b>. Maximální hodinová odchylka je {fmt(n['max_abs_hourly_wh'])} Wh, RMS {fmt(n['rms_hourly_wh'])} Wh a součet absolutních hodinových odchylek {fmt(n['sum_abs_hourly_kwh'])} kWh.</p>
<p>Před výsledkem nativního zásahu byla z diagnostiky zaznamenána předpověď {fmt(native['prediction_recorded_before_native_result_kwh'])} kWh; skutečný výsledek se od ní liší o {fmt(native['actual_minus_prediction_kwh'])} kWh. Opravu tedy ověřuje nový běh výrobce, nikoli pouhé přizpůsobení našeho modelu jeho výsledku.</p>
<p>Porovnáno všech 8 760 hodin. Při uložení se změnil pouze soubor knihovny typů DT6, a to {len(native['dt6_changed_bytes'])} bajtů; samotný nativní přepočet potom promítl nový typ také do kopií konstrukcí S01. Ostatní vstupní soubory zůstaly stejné a fyzikální zadání je znovu porovnáno s úplnou vstupní částí skutečného protokolu; změnil se pouze požadavek U,N podle typu, nikoli skutečné U. Všechny exportované hodinové vstupní profily jsou totožné s původním během. Konkrétní příčina malé zbývající odchylky zatím není prokázána; neoznačujeme ji automaticky za zaokrouhlení ani chybu některého výrobce.</p></div>'''
        csv_name='three-way-corrected-hourly.csv'
    page=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Příčina rozdílu RE:BUILD × DEKSOFT × Energie</title>
<style>body{{font:16px/1.55 system-ui,sans-serif;background:#f3f5ef;color:#17312b;margin:0}}main{{max-width:1050px;padding:30px 24px;margin:auto}}h1{{font-size:32px;line-height:1.2}}h2{{font-size:23px;margin-top:30px}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}td,th{{text-align:right;padding:10px;border-bottom:1px solid #d4dfd3}}td:first-child,th:first-child{{text-align:left}}.box{{background:white;padding:18px;border:1px solid #ccd7cd;border-radius:12px;margin:22px 0}}.pending{{border-left:4px solid #b88327;background:#fff8e9;padding:14px 18px}}a{{color:#14624c}}small{{color:#52665d}}.scroll{{overflow:auto}}</style><main>
<small>RE:BUILD · řízené ověření stejného syntetického modelu 80 m² · 22. 10. 2026</small>
<h1>{heading}</h1>
<p>Původní stěna v DEKSOFTu měla vypnutou paušální hodnotu sálání k obloze a zapnutou vlastní emisivitu 0,9. Střecha, podlaha a náš výpočet používaly paušální součinitel 4,14 W/(m²K). Tyto volby se číselně nerovnají.</p>
<div class="box"><table><tr><th>Skutečný roční výpočet</th><th>kWh/rok</th></tr>
<tr><td>Náš RE:BUILD — původní, nezměněné jádro</td><td>{fmt(fixed['second_kwh'])}</td></tr>
<tr><td>DEKSOFT — nová kontrolní kopie s paušálním sáláním stěny</td><td>{fmt(fixed['first_kwh'])}</td></tr>
{energy_row}
<tr><td>DEKSOFT — původní vlastní emisivita stěny, zachováno pro audit</td><td>{fmt(old['first_kwh'])}</td></tr></table></div>
<p>Po změně jediné volby v nativním DEKSOFTu se roční potřeba snížila o <b>{fmt(old['difference_kwh'])} kWh</b>. Shoda s naším původním výpočtem platí po celém roce: maximální hodinový rozdíl <b>{scientific(fixed['max_abs_hourly_wh'])} Wh</b>, roční rozdíl {scientific(fixed['difference_kwh'])} kWh. Nejde o dodatečnou korekci výsledků ani ladění enginu.</p>
<h2>Dva nezávislé důkazy příčiny</h2>
<p>Rovnice zveřejněná DEKSOFTem pro jeho volbu vlastní emisivity dává {fmt(d['custom_wall_sky_coefficient_w_m2k'])} W/(m²K). Samostatná ustálená bilance předpovídá zimní posun {fmt(d['predicted_cold_heating_offset_w'])} W; chyba této předpovědi ve všech 744 lednových hodinách je nejvýše {scientific(d['january_offset_prediction_max_error_w'])} W. Druhým důkazem je nový skutečný serverový výpočet DEKSOFT č. 1006935 a jeho export všech 8 760 hodin.</p>
<p>U nového exportu jsou znovu ověřeny nulové zisky, nulové průtoky, stejná hodinová teplota klimatu a pořadí všech hodin. Původní soubory a oba starší zapečetěné reporty zůstaly zachované.</p>
<h2>Energie: kontrola typu podlahy</h2>
{energy_section}
<p>Původní rozdíl 3,148482 kWh mezi výrobci nebyl důkazem shodných vstupů ani normovou tolerancí; dvě rozdílné volby se v ročních součtech částečně kompenzovaly.</p>
<h2>Co musí kontrolovat další srovnání</h2>
<p>Vedle U, ploch a kapacit ověřit také skutečný typ každé konstrukce, směr toku tepla, filmové přestupy, způsob výpočtu sálání k obloze na každé ploše a všechny provozní profily. Shodná emisivita 0,9 sama nezaručuje shodný výsledný součinitel sálání. Při rozdílu těchto voleb nesmí být test označen za porovnání totožných zadání.</p>
<p><a href="penb-three-way-cause-2026-10-22.json">Strojový audit</a> · <a href="penb-three-way-cause-2026-10-22.csv">Hodinová kontrola</a> · <a href="penb-three-way-common-case-2026-10-22.html">Zachované původní srovnání</a> · <a href="https://deksoft.eu/technicke-forum/pdf?id=165">Oficiální vysvětlení obou voleb DEKSOFTu</a></p>
<small>Ověřuje se citelná potřeba tepla jedné kontrolní zóny. Diagnostika volby výrobce neznamená převzetí historické normové metody do našeho PENB; can_issue=false a úplný PENB tím není přijat.</small></main></html>'''
    (OUT/'diagnosis.html').write_text(page)
    web=ROOT/'web/verification';stem='penb-three-way-cause-2026-10-22'
    (web/(stem+'.html')).write_text(page)
    (web/(stem+'.json')).write_bytes((OUT/'diagnosis.json').read_bytes())
    (web/(stem+'.csv')).write_bytes((OUT/csv_name).read_bytes())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['run-zero','run-wall-floor','run-wall-floor-sky11','compare'])
    args=p.parse_args();OUT.mkdir(parents=True,exist_ok=True)
    {'run-zero':run_zero,'run-wall-floor':lambda:run_zero(True),
     'run-wall-floor-sky11':lambda:run_zero(True,11),'compare':compare}[args.action]()
