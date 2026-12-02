"""RD1 physical-input regression; targets never enter predict().

Run .venv/bin/python scripts/validate_penb_deksoft_independent.py.
Partial chains are counted separately; full heating/reference remain open.
"""
import hashlib
import html
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_ground,penb_monthly_services as services,penb_monthly_balance
from scripts import validate_penb_deksoft_live as previous

DATA=ROOT/'validation/penb/deksoft-rd1-independent-2026-10-21'
OUT=ROOT/'artifacts/penb-deksoft-independent-2026-10-21'
DAYS=[31,28,31,30,31,30,31,31,30,31,30,31]


def read(name):return json.loads((DATA/(name+'.json')).read_text())


def value(rows,label):return previous.field(rows,label)


def radio_value(rows,label):
    matches=[r for r in rows if r['text'].split('\t')[0].strip()==label]
    if len(matches)!=1 or len(matches[0]['fields'])!=2 or matches[0]['fields'][0].get('checked') is not True:
        raise ValueError('Expected one active source radio input: '+label)
    return previous.number(matches[0]['fields'][1]['value'])


def basis(path,locator):
    return dict(title='DEKSOFT RD1 original visible physical inputs',edition='8.1.4 captured2026-10-21',
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),locator=locator)


def extract_inputs():
    # Do not call the historical extract(), which includes vendor heat needs.
    zone=previous.form('zone');surface=previous.form('surfaces')
    profile=read('rd1-profile-form');light=read('rd1-lighting-form');pv=read('rd1-pv-form')
    f=lambda label:value(light,label)
    g=lambda label:value(pv,label)
    redis=next(r for r in light if r['text'].startswith('redistribuční činitel fL'))
    ground_path=previous.DATA/'rd1-surfaces-form.json'
    b=basis(ground_path,'Plochy: ground geometry, Rf, vertical edge insulation; ISO13370 Rsi .17 Rse .04, read ČAS508211')
    # Source floor/slab data, not b or Hg from the output protocol.
    slab=dict(method='ISO-13370:2017-steady-slab-annex-D',source_basis=b,
        area_m2=value(surface,'Plocha podlahy na terénu'),
        exposed_perimeter_m=value(surface,'Exponovaný obvod podlahy na terénu'),
        wall_thickness_m=value(surface,'Průměrná tloušťka obvodové stěny při exponovaném obvodu'),
        floor_resistance_m2k_w=value(surface,'Tepelný odpor charakterizující podlahu na terénu'),
        ground_conductivity_w_mk=next(previous.number(r['fields'][0]['value']) for r in surface if 'λgr=' in r['text'] and len(r['fields'])==1),
        interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
        edge_insulation=[dict(source_basis=b,orientation='vertical',
            thickness_m=value(surface,'Tloušťka svislé okrajové tepelné izolace'),
            conductivity_w_mk=value(surface,'Návrhový součinitel tepelné vodivosti použité svislé okrajové tepelné izolace'),
            width_or_depth_m=value(surface,'Hloubka svislé okrajové tepelné izolace'),
            small_compared_to_building_width_confirmed=True,junction_psi_already_includes_this_insulation=False)])
    exterior=[dict(area_m2=previous.number(r['fields'][5]['value']),u_w_m2k=previous.number(r['text'].split('\t')[3]))
        for r in surface if r['text'].split('\t')[0].startswith(('VYP-','STN-','STR-'))]
    actual=(previous.DATA/'rd1-monthly-actual.txt').read_text()
    # Only original climate inputs are read here, no calculated gain/loss/need.
    climate={key:[previous.number(v) for v in previous.protocol_row(actual,label)]
        for key,label in [('temperature_c','θe (°C)'),('horizontal_kwh_m2','Hsol,hor (kWh/m2)')]}
    return dict(slab=slab,exterior=exterior,climate=climate,net_area_m2=value(zone,'Čistá podlahová plocha zóny'),
        heating_setpoint_c=value(profile,'Požadovaná teplota pro režim vytápění v provozní době'),
        people_w_m2=next(previous.number(r['fields'][0]['value']) for r in profile if 'ɸint,Oc  W/m2' in r['text']),
        people_presence=value(profile,'Časový podíl přítomnosti osob'),
        equipment_w_m2=value(profile,'Vnitřní tepelné zisky od zařizovacích spotřebičů'),
        equipment_presence=value(profile,'Časový podíl provozu zařizovacích předmětů'),
        exterior_bridge_delta_u=.02,ground_bridge_delta_u=.02,
        lighting=dict(area_m2=value(zone,'Čistá podlahová plocha zóny'),
            power_w_m2_lx=f('Základní měrný požadavek na příkon umělého osvětlení (stanovený z kz, způsobu osvětlení)'),
            illuminance_lx=f('Vztažný požadavek na udržovanou osvětlenost'),area_factor=f('Činitel plošného využití'),
            source_factor=f('Korekční činitel typu zdroje umělého světla'),
            maintenance_factor=f('Korekční činitel započítání činitele údržby - vstup pro výpočet pL,A'),
            constant_illuminance_factor=f('Činitel konstantní osvětlenosti'),occupancy_factor=f('Činitel závislosti na obsazení'),
            daylight_factor=f('Činitel závislosti umělého osvětlení na denním světle v řešené zóně'),
            daylight_hours=f('Doba provozu umělého osvětlení v době nedostatečného denního světla (přímo zadaná)'),
            night_hours=f('Doba provozu umělého osvětlení v době bez denního světla (přímo zadaná)'),
            luminous_efficiency=f('Průměrná účinnost tohoto zdroje umělého osvětlení')/100,
            monthly_redistribution=[previous.number(v['value']) for v in redis['fields'][:12]]),
        pv=dict(gross_area_m2=g('Celková hrubá plocha panelů'),
            active_area_fraction=radio_value(pv,'Podíl celkové účinné plochy panelů')/100,
            peak_w_m2_active=radio_value(pv,'Měrný špičkový výkon vztažený k účinné ploše panelu'),
            tilt_orientation_factor=g('Korečkní faktor orientace sklonu PV systému'),
            performance_ratio=next(previous.number(r['fields'][0]['value']) for r in pv if 'fperf=' in r['text'] and len(r['fields'])==1),
            inverter_efficiency=g('Průměrná účinnost střídače DC/AC')/100,
            wiring_efficiency=g('Účinnost produkce elektřiny po zahrnutí ztrát kabeláží, svorek, konektorů atd.')/100,
            monthly_horizontal_kwh_m2=climate['horizontal_kwh_m2']))


def predict(inputs):
    """Only physical source inputs. No expected or vendor-result argument."""
    ground=epb_ground.calculate_steady(epb_ground.SteadySlab.model_validate(inputs['slab']))
    outside=math.fsum(e['area_m2']*e['u_w_m2k'] for e in inputs['exterior'])
    area=math.fsum(e['area_m2'] for e in inputs['exterior'])
    total_area=area+inputs['slab']['area_m2']
    h_total=outside+ground['steady_coefficient_w_k']+inputs['exterior_bridge_delta_u']*area+inputs['ground_bridge_delta_u']*inputs['slab']['area_m2']
    annual_temp=math.fsum(t*d for t,d in zip(inputs['climate']['temperature_c'],DAYS))/365
    h_out=outside+inputs['exterior_bridge_delta_u']*area
    h_ground=ground['steady_coefficient_w_k']+inputs['ground_bridge_delta_u']*inputs['slab']['area_m2']
    ti=inputs['heating_setpoint_c']
    return dict(ground=ground,htr_total_w_k=h_total,mean_u_w_m2k=h_total/total_area,
        annual_temperature_c=annual_temp,
        monthly_equivalent_htr_w_k=[h_out+h_ground*(ti-annual_temp)/(ti-t) if ti!=t else None for t in inputs['climate']['temperature_c']],
        monthly_people_kwh=[inputs['net_area_m2']*inputs['people_w_m2']*inputs['people_presence']*d*24/1000 for d in DAYS],
        monthly_equipment_kwh=[inputs['net_area_m2']*inputs['equipment_w_m2']*inputs['equipment_presence']*d*24/1000 for d in DAYS],
        lighting=services.lighting(**inputs['lighting']),pv=services.photovoltaic(**inputs['pv']))


def compare(prediction):
    actual=(previous.DATA/'rd1-monthly-actual.txt').read_text()
    checks=[]
    def row(metric,calculated,printed,unit):
        checks.append(previous.check('RD1 actual',metric,calculated,printed,unit,'independent_source_input_component'))
    for metric,result,label,unit in [
        ('monthly_htr',prediction['monthly_equivalent_htr_w_k'],'Ht [W/K] : θint,H,avg','W/K'),
        ('people',prediction['monthly_people_kwh'],'QH,int,Oc (kWh)','kWh'),
        ('equipment',prediction['monthly_equipment_kwh'],'QH,int,A (kWh)','kWh'),
        ('lighting_heat',prediction['lighting']['monthly_heat_gains_kwh'],'QH,int,L (kWh)','kWh'),
        ('lighting_electric',prediction['lighting']['monthly_electricity_kwh'],'QL,el (kWh)','kWh'),
        ('pv_generation',prediction['pv']['monthly_generation_kwh'],'Qel,gen (kWh)','kWh')]:
        for n,(calculated,printed) in enumerate(zip(result,previous.protocol_row(actual,label)),1):row(f'{metric}.month{n}',calculated,printed,unit)
    row('htr_total',prediction['htr_total_w_k'],'101,74','W/K')
    row('mean_u',prediction['mean_u_w_m2k'],'0,275','W/(m²K)')
    row('ground_coupling',prediction['ground']['steady_coefficient_w_k'],'15,84','W/K')
    row('lighting_annual',prediction['lighting']['annual_electricity_kwh'],'469,48','kWh')
    row('pv_annual',prediction['pv']['annual_generation_kwh'],'1 164','kWh')
    return checks


def run():
    inputs=extract_inputs();prediction=predict(inputs);checks=compare(prediction)
    return dict(version='deksoft-independent-rd1-1',source_case='001_RD1 (MĚS_52016) v3.dkp',
        inputs=inputs,prediction=prediction,checks=checks,summary=dict(Counter(c['strict_status'] for c in checks)),
        acceptance='Equal at each vendor cell display precision; not a legal tolerance or full-building acceptance',
        full_building_heating_computed=False,full_reference_building_computed=False,full_czech_penb_validated=False,can_issue=False,
        normative_table_selection_independently_validated=False,
        declared_table_operands=['lighting power_w_m2_lx and control factors','PV tilt_orientation_factor and performance_ratio'],
        newly_confirmed_chains=['actual slab with vertical edge insulation → coupling → envelope H/Uem → 12 monthly transmission coefficients',
            'original profile → people/equipment gains','original lighting factors → electricity → 12 monthly heat gains',
            'original PV panel/optical/performance inputs → 12 monthly production values'],
        source_conflicts=[dict(field='PV',description='Description: south, 220 Wp/gross m²; actual form: west45°, active95%, 200 Wp/active m² = 1.71 kWp. Calculation follows the form.')],
        remaining_gates=[
            dict(id='infiltration',reason='Need replay from n50, height, shielding, wind and reviewed pressure-path defaults; no n50/20 fitting.',
                description_cs='Infiltrace: tlakový replay již eviduje první odchylku; zbývá potvrdit místní korekci větru, nadmořskou výšku a alespoň pět měsíčních větrných stavů.'),
            dict(id='solar',reason='Need independent horizontal-to-plane climate conversion and all actual/reference optical losses.',
                description_cs='Solární zisky: zbývá nezávislý převod vodorovného ozáření do rovin a všechny optické ztráty skutečné i referenční budovy.'),
            dict(id='tau_season',reason='ISO52016 seasonal ground adjustment in tau and vendor seasonal interpolation are different declarations; remaining need differences are retained.',
                description_cs='Časová konstanta a sezona: normová sezonní zemní vazba a dodatečné sezonní omezení DEKSOFTu musí být samostatně doloženy.'),
            dict(id='reference_and_systems',reason='Full reference ground limits, lighting, part-load fans, shared HP/pump allocation and PV onsite use need source-input replay.',
                description_cs='Referenční budova a soustavy: zbývají zemní limity, osvětlení, částečné zatížení ventilátorů, společné TČ/čerpadlo a přidělení využité výroby FVE.'),
            dict(id='sample_coverage',reason='RD1 is one sample; BD/AB and hourly variants have not been executed in this benchmark.',
                description_cs='Rozsah vzorků: tato sada obsahuje pouze RD1; bytový dům, administrativa a hodinové varianty dosud nejsou prověřené.')])


def main():
    result=run();OUT.mkdir(parents=True,exist_ok=True)
    (DATA/'inputs.json').write_text(json.dumps(result['inputs'],ensure_ascii=False,indent=2)+'\n')
    (OUT/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    rows=''.join('<tr>'+''.join(f'<td>{html.escape(str(c[k]))}</td>' for k in ['metric','calculated','printed','strict_status'])+'</tr>' for c in result['checks'])
    body=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><title>RD1 nezávislé dílčí ověření</title>
<style>body{{font:16px system-ui;max-width:1100px;margin:32px auto;padding:0 18px;color:#182838}}table{{border-collapse:collapse;width:100%}}td,th{{padding:8px;border-bottom:1px solid #ddd;text-align:left}}strong{{color:#a43b22}}</style>
<h1>RD1: výpočet z původních vstupů</h1><p>{result['summary']}: {len(result['checks'])} porovnání jednotlivých hodnot. <strong>Celý PENB dosud neověřen.</strong></p>
<p>Ověřené dílčí řetězce: podlaha s okrajovou izolací a prostup obálkou; osoby a spotřebiče; osvětlení; výroba FVE. Vstupem těchto výpočtů nejsou výsledné potřeby ani ztráty DEKSOFTu.</p>
<p>Tabulkové činitele osvětlení a korekce orientace a instalace FVE jsou deklarované hodnoty z formulářů. Jejich výběr z normových tabulek není touto sadou nezávisle ověřen.</p>
<p>Rozpor ve vzoru FVE: textový popis uvádí jiné parametry než formulář. Použit formulář: západ 45°, 9 m² × 95 % × 200 Wp/m² = 1,71 kWp.</p>
<p>Číselná shoda znamená shodu při zaokrouhlení na počet míst dané buňky DEKSOFTu.</p>
<p><a href="airflow.html">Nová diagnostika infiltrace: první odchylka v tlaku a průtoku, korekce hustoty</a>. Tyto nepřijaté diagnostické kontroly jsou vedené samostatně a nejsou přičtené k 77 shodám.</p>
<p><a href="replay.zip">Archiv původních vstupů, kódu a výsledků pro opakování</a>. Oba dílčí přepočty byly přesně zopakovány z rozbaleného archivu v samostatné dočasné složce. Úplné texty norem ani databáze projektů v něm nejsou.</p>
<h2>Neuzavřené části</h2><ul>{''.join('<li>'+html.escape(g['description_cs'])+'</li>' for g in result['remaining_gates'])}</ul>
<table><thead><tr><th>Veličina</th><th>RE:BUILD</th><th>DEKSOFT</th><th>Shoda</th></tr></thead><tbody>{rows}</tbody></table></html>'''
    (OUT/'index.html').write_text(body)
    manifest=dict(source_case=result['source_case'],captured_on='2026-10-21',full_standard_text_retained=False,
        physical_and_declared_coefficient_inputs_only=True,files={p.name:dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),bytes=p.stat().st_size)
        for p in sorted(DATA.glob('*.json')) if p.name!='source-manifest.json'},
        previous_frozen_source_set=str(previous.DATA.relative_to(ROOT)))
    (DATA/'source-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(summary=result['summary'],full_czech_penb_validated=False,report=str(OUT/'index.html')),ensure_ascii=False))


if __name__=='__main__':main()
