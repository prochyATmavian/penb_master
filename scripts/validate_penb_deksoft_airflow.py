"""Retain the first RD1 pressure/flow divergence without fitting coefficients.

The original source has only monthly mean wind, not the >=5 wind states
required by EN16798-7 §6.4.1. These are explicitly DIAGNOSTIC comparisons.
"""
import copy
import hashlib
import html
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_pressure_airflow as pressure
from scripts import validate_penb_deksoft_independent as independent
from scripts import validate_penb_deksoft_live as original

OUT=independent.OUT


def extract_inputs():
    zone=original.form('zone');profile=independent.read('rd1-profile-form')
    surfaces=original.form('surfaces')
    facade=[];roof=[]
    for row in surfaces:
        code=row['text'].split('\t')[0]
        if not code.startswith(('VYP-','STN-','STR-')):continue
        area=original.number(row['fields'][5]['value'])
        if code.startswith('VYP-'):
            n=int(code.split('-')[1]);details=independent.read(f'rd1-window-{n}')
            category=next(r['fields'][0]['selected'] for r in details
                if r['text'].startswith('Požadavek na konstrukci pro základní teplotní rozdíl'))
            is_roof='sklonem do 60' in category
        else:is_roof=code.startswith('STR-')
        (roof if is_roof else facade).append(dict(id=code,area_m2=area))
    cross=next(r['fields'][0]['selected'] for r in zone if r['text'].startswith('Umožňuje zóna příčné provětrávání'))
    if cross!='NE':raise ValueError('This diagnostic supports only the source-declared single-sided B.8 case.')
    volume=independent.value(zone,'Objem vzduchu v zóně')
    height=independent.value(zone,'Průměrná výška zóny')
    floor=independent.value(zone,'Výška podlahy zóny nad terénem')
    if floor!=0:raise ValueError('Above-ground floor wind-profile/source translation has not been reviewed for this adapter.')
    flow=independent.value(profile,'Vnd, násobnost  1/h')*volume
    source=(original.DATA/'rd1-monthly-actual.txt').read_text()
    climate={k:[original.number(x) for x in original.protocol_row(source,label)]
        for k,label in [('temperature_c','θe (°C)'),('mean_wind_m_s','vw (m/s)')]}
    return dict(facade=facade,roof=roof,height_m=height,volume_m3=volume,
        n50_h=independent.radio_value(profile,'Násobnost výměny vzduchu v prostoru při tlakovém rozdílu 50 Pa'),
        heating_c=independent.value(profile,'Požadovaná teplota pro režim vytápění v provozní době'),
        cooling_c=independent.value(profile,'Požadovaná teplota pro režim chlazení v provozní době'),
        known_supply_reference_m3_h=flow,known_extract_reference_m3_h=flow,climate=climate,
        source_basis=independent.basis(original.DATA/'rd1-zone-form.json','RD1 n50, air volume, cross-ventilation=NO, height, floor=0; areas separately frozen in surface/window captures'),
        reviewed_defaults=dict(edition='ČSN EN16798-7:2021, catalogue513771; read2026-10-21',
            path_basis='B.3.3.13–16, table B.12',cp_basis='B.3.3.2, table B.8 (single-sided)',
            exponent=.667,cp_wind=.05,cp_lee=-.05,cp_roof=0),
        unresolved_inputs=['terrain class / actual site-wind correction has not been frozen',
            'building altitude needs a fresh visible-form capture; 300m retained only as a labeled sensitivity',
            '>=5 monthly wind speeds and their frequencies (§6.4.1) are not in the frozen source'])


def requests(inputs):
    facade=math.fsum(s['area_m2'] for s in inputs['facade']);roof=math.fsum(s['area_m2'] for s in inputs['roof'])
    fraction=facade/(facade+roof);h=inputs['height_m'];d=inputs['reviewed_defaults']
    paths=[dict(id=side+'-'+level,fraction=fraction/4,height_m=level_fraction*h,wind_pressure_coefficient=d['cp_'+side])
        for side in ['wind','lee'] for level,level_fraction in [('low',.25),('high',.75)]]
    paths.append(dict(id='roof',fraction=1-fraction,height_m=h,wind_pressure_coefficient=d['cp_roof']))
    envelope=dict(method='EN16798-7:2017-explicit-envelope-leaks',source_basis=inputs['source_basis'],
        n50_air_changes_h=inputs['n50_h'],air_volume_m3=inputs['volume_m3'],exponent=d['exponent'],
        paths=paths,other_pressure_dependent_paths_absent_confirmed=True)
    return {mode:dict(envelope=copy.deepcopy(envelope),hours=[dict(outdoor_c=t,indoor_c=inputs[mode+'_c'],
        site_wind_m_s=v,other_supply_reference_m3_h=inputs['known_supply_reference_m3_h'],
        other_extract_reference_m3_h=inputs['known_extract_reference_m3_h'])
        for t,v in zip(inputs['climate']['temperature_c'],inputs['climate']['mean_wind_m_s'])])
        for mode in ['heating','cooling']}


def predict(requests):
    """Targets are neither arguments nor read here."""
    return {mode:pressure.calculate(pressure.Request.model_validate(request)) for mode,request in requests.items()}


def compare(prediction):
    text=(original.DATA/'rd1-monthly-actual.txt').read_text();checks=[]
    lines=text.splitlines()
    # Duplicate labels occur once for each operating temperature. Select the
    # source occurrence explicitly, never by numerical closeness to a result.
    for metric,label,key,unit in [('pressure','pz,ref (Pa)','reference_pressure_pa','Pa'),
        ('reference_infiltration','Vlea,in (m3/h)','infiltration_equivalent_reference_m3_h','m³/h')]:
        targets=[line.split('\t')[1:13] for line in lines if line.startswith(label+'\t')]
        if len(targets)!=2:raise ValueError('Expected exactly heating and cooling target rows: '+label)
        for mode,printed in zip(['heating','cooling'],targets):
            for n,(h,p) in enumerate(zip(prediction[mode]['hourly'],printed),1):
                checks.append(original.check('RD1 '+mode,f'{metric}.month{n}',h[key],p,unit,'diagnostic_monthly_mean_wind'))
    return checks


def run():
    inputs=extract_inputs();base_requests=requests(inputs);base=predict(base_requests)
    # 300m was observed during earlier browsing but the base form is not in
    # the frozen set. It MUST NOT be silently promoted into an accepted input.
    high_requests=copy.deepcopy(base_requests)
    for request in high_requests.values():
        request['envelope']['altitude_density']=dict(method='EN16798-7:2017-table-11-altitude',altitude_m=300,
            source_basis=inputs['source_basis'],same_reference_density_for_known_flows_confirmed=True)
    high=predict(high_requests)
    checks=compare(base);high_checks=compare(high)
    return dict(version='deksoft-rd1-pressure-diagnostic-1',inputs=inputs,requests=base_requests,
        prediction=base,checks=checks,summary=dict(Counter(c['strict_status'] for c in checks)),
        altitude_sensitivity_300m=dict(accepted_as_case_input=False,requests=high_requests,prediction=high,
            checks=high_checks,summary=dict(Counter(c['strict_status'] for c in high_checks))),
        first_divergence=next((c for c in checks if c['strict_status']!='pass'),None),
        reference_volume_convention='20°C at the declared common reference density, DEKSOFT technical note111 p6; not actual outdoor volume',
        missing_input_is_not_fitted=True,monthly_normative_method_validated=False,
        full_czech_penb_validated=False,can_issue=False)


def main():
    result=run();OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'airflow-diagnostic.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    labels={'pressure':'Referenční tlak','reference_infiltration':'Infiltrace při 20 °C'}
    rows=[]
    for c,h in zip(result['checks'],result['altitude_sensitivity_300m']['checks']):
        metric,month=c['metric'].split('.')
        rows.append('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in [c['case'],labels[metric],month,
            round(c['calculated'],4),round(h['calculated'],4),c['printed'],c['strict_status']])+'</tr>')
    body='''<!doctype html><html lang="cs"><meta charset="utf-8"><title>RD1 infiltrace: otevřená odchylka</title>
<style>body{font:16px system-ui;max-width:1150px;margin:32px auto;padding:0 18px;color:#182838}table{border-collapse:collapse;width:100%}td,th{padding:8px;border-bottom:1px solid #ddd;text-align:left}strong{color:#a43b22}</style>
<h1>RD1: tlak a infiltrace</h1><p><strong>Diagnostika, dosud nepřijatá měsíční shoda.</strong></p>
<p>Výpočet vychází z n50, objemu, ploch fasád a střechy, výšky zóny a měsíčního větru. Výstup DEKSOFTu slouží pouze jako cíl porovnání. Průtoky se porovnávají při referenční teplotě 20 °C.</p>
<p>Výchozí sloupec používá původní hustotu na hladině moře a nekorigovaný meteorologický vítr. Sloupec 300 m ukazuje pouze citlivost na normový přepočet hustoty; nadmořská výška a místní korekce větru zatím nejsou dostatečně zachycené jako vstupy.</p>
<p>Pro měsíční metodu článek 6.4.1 vyžaduje nejméně pět rychlostí větru. Uložený vzor obsahuje jen průměr. Součinitele ani n50 nejsou přizpůsobené výsledku.</p>
<p>Část výpočtu před první odchylkou: původní geometrie → rozdělení netěsností podle B.8/B.12. První číselná odchylka je již v tlaku, tedy před výpočtem tepelných ztrát a potřeby tepla.</p>
<p><a href="index.html">Přehled 77 dílčích shod</a> · <a href="https://deksoft.eu/technicke-forum/pdf?id=111">Metodický popis DEKSOFTu</a></p>
<table><thead><tr><th>Režim</th><th>Veličina</th><th>Měsíc</th><th>RE:BUILD původní</th><th>Citlivost 300 m</th><th>DEKSOFT</th><th>Shoda původní</th></tr></thead><tbody>'''+''.join(rows)+'</tbody></table></html>'
    (OUT/'airflow.html').write_text(body)
    print(json.dumps(dict(summary=result['summary'],sensitivity_summary=result['altitude_sensitivity_300m']['summary'],
        first_divergence=result['first_divergence'],report=str(OUT/'airflow.html')),ensure_ascii=False))


if __name__=='__main__':main()
