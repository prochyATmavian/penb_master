"""Preserved authorised Energie LT execution and bounded current-engine checks.

The vendor's complete actual/reference outputs are available; our complete
building is NOT accepted merely because it ran in the other application.
"""
import hashlib
import json
import re
import html
from pathlib import Path
from . import penb_constructions, penb_reference_values

BASE = Path(__file__).resolve().parents[1]/'validation/penb/energie-lt-current-2026-10-21'
REPEAT = Path(__file__).resolve().parents[1]/'validation/penb/energie-lt-rerun-2026-10-21'


def current_hourly_audit():
    """Sealed current-code audit, distinct from complete normative acceptance."""
    from . import penb_hourly,penb_hourly_verifier,penb_heat_pump
    folder=Path(__file__).resolve().parents[1]/'artifacts/penb-hourly-audit-2026-10-22'
    seal=folder/'published-audit-manifest.json'
    if not seal.exists():return dict(status='not_available',can_issue=False)
    manifest=json.loads(seal.read_text())
    for name,digest in manifest['files'].items():
        path=folder/name
        if not path.resolve().is_relative_to(folder.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('Změnil se uzavřený doklad hodinového ověření.')
    audit=json.loads((folder/'published-audit.json').read_text())
    expected=dict(hourly=penb_hourly.IMPLEMENTATION_SHA256,
        independent=hashlib.sha256(Path(penb_hourly_verifier.__file__).read_bytes()).hexdigest(),
        heat_pump=penb_heat_pump.IMPLEMENTATION_SHA256)
    if audit['implementation_sha256']!=expected:
        return dict(status='stale_not_accepted',can_issue=False)
    return dict(audit,status='partial_current_code_verified',can_issue=False,
        full_czech_penb_validated=False,whole_building_accepted=False)


def repeat_evidence():
    manifest=json.loads((REPEAT/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        path=REPEAT/name
        if Path(name).name!=name or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('Změnil se uložený kontrolní běh Energie: '+name)
    return json.loads((REPEAT/'repeat-audit.json').read_text())


def verified():
    manifest = json.loads((BASE/'manifest.json').read_text())
    for name, expected in manifest['files'].items():
        path = BASE/name
        if not path.resolve().is_relative_to(BASE.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('Otisk uloženého běhu Energie LT nesouhlasí: '+name)
    return manifest, json.loads((BASE/'live-input-validation.json').read_text())



def thermal_recalculation_evidence():
    """Read only sealed diagnostic results; never promote aggregate agreement."""
    from . import epb_building
    folder=Path(__file__).resolve().parents[1]/'artifacts/penb-thermal-cause-2026-10-21/original-source-thermal'
    path=folder/'sealed-manifest.json'
    if not path.exists():return dict(status='not_available',whole_building_accepted=False,can_issue=False)
    manifest=json.loads(path.read_text())
    for name,digest in manifest['files'].items():
        if Path(name).name!=name or hashlib.sha256((folder/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('Změnil se uzavřený doklad samostatného tepelného přepočtu.')
    report=json.loads((folder/'verification.json').read_text())
    if report['kernel_sha256']!=epb_building.IMPLEMENTATION_SHA256:
        return dict(status='stale_not_accepted',whole_building_accepted=False,can_issue=False)
    if report['source_manifest_sha256']!=hashlib.sha256((BASE/'manifest.json').read_bytes()).hexdigest():
        raise ValueError('Tepelný přepočet patří jinému původnímu zadání.')
    keys=['case','attic_method','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent',
        'our_delivered_kwh','vendor_delivered_kwh','maximum_hourly_power_difference_w','whole_building_accepted','unresolved',
        'rms_hourly_power_difference_w','source_pressure_defaults_enabled']
    return dict(status='diagnostic_not_accepted',whole_building_accepted=False,can_issue=False,
        native_heating_need_used_as_input=False,cases=[{k:r[k] for k in keys} for r in report['cases']],
        note='Původní n50=0,6/h i profilTV jsou zahrnuté; roční a hodinové rozdíly se vykazují samostatně a úplná budova není přijatá.')


def sky_input_fix_evidence():
    """Read sealed experiments; a fixed input mapping is not a PENB licence."""
    from . import epb_building
    root=Path(__file__).resolve().parents[1]
    folder=root/'artifacts/penb-thermal-cause-2026-10-21/corrected-full-pipeline'
    seal=folder/'sealed-manifest.json'
    if not seal.exists():return dict(status='not_available',can_issue=False)
    manifest=json.loads(seal.read_text())
    for name,digest in manifest['files'].items():
        if Path(name).name!=name or hashlib.sha256((folder/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('Změnil se zapečetěný doklad opravy převodu oblohy.')
    report=json.loads((folder/'verification.json').read_text())
    if report['kernel_sha256']!=epb_building.IMPLEMENTATION_SHA256:
        return dict(status='stale_not_accepted',can_issue=False)
    keys=['id','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent',
          'rms_hourly_power_difference_w','maximum_hourly_power_difference_w']
    return dict(status='input_mapping_corrected',observed_source_factors=16,
        original_value=0,incorrect_default=.5,whole_building_accepted=False,can_issue=False,
        generic_default_unchanged=True,expected_targets_modified=False,coefficients_fitted=False,
        cases=[{k:r[k] for k in keys} for r in report['cases']])


def read():
    manifest, report = verified()
    checks = []
    for row in report['construction_comparisons']:
        if 'input' not in row:
            continue
        case = penb_constructions.Assembly.model_validate(row['input'])
        result = penb_constructions.calculate(case)
        values = dict(layer_resistance_m2k_w=result['total_resistance_m2k_w']-case.surface_resistance_inside_m2k_w-case.surface_resistance_outside_m2k_w,
                      uncorrected_u_w_m2k=result['uncorrected_u_w_m2k'])
        for target in row['checks']:
            value = values[target['metric']]
            checks.append(dict(target, construction=row['name'], calculated=value,
                status='match_printed_precision' if abs(value-target['vendor_printed'])<=target['comparison_limit']+1e-12 else 'difference'))
    basis = dict(title='Preserved official current Energie LT sample', edition='2026.0 LT',
        sha256=manifest['files']['Demo LT 2026.DT1'], locator='Original construction context and required U, 2025 standard')
    selections = []
    for target in report['required_u_selection_checks']:
        selection=penb_reference_values.Selection(element=target['element'],adjacent=target['adjacent'],
            tilt_deg=90 if target['element']=='window' else None,source_basis=basis)
        value=penb_reference_values.select(selection)['required_un20_w_m2k']
        selections.append(dict(target,calculated=value,status='match' if abs(value-target['vendor_declared'])<=1e-12 else 'difference'))
    native=report['native_run']
    from . import penb_energie_system_replay
    systems=penb_energie_system_replay.calculate()
    unresolved=json.loads(json.dumps(report['unresolved']))
    replacements={
        'slab-edge':('Okrajová izolace má opravený periodický součinitel H.5 a virtuální teplotu F.2 z C.4, ale úplné shodné hodinové podmínky vzoru ještě nejsou přijaté.','Ověřit nativní volbu tabulkové nebo rovnicové hloubky průniku, přesné měsíční teploty obou budov a potom přijmout roční tepelný přepočet.'),
        'capacity-and-options':('Převod165kJ/(m²K) na14,85MJ/K byl nativně ověřen ve všech8760hodinách, ale uzlové kapacity obálky a obecná česká reference nejsou úplně přijaty.','Ověřit uzlové parametry samostatných konstrukcí, inicializaci, vazbu půdy a další referenční budovy bez škálování kapacity podle ročního výsledku.'),
        'air-leakage':('Tlakové proudění i jeho vazba na teplotu zóny jsou implementované a analyticky ověřené, ale přesné výšky a tlakové součinitele vzoru ještě nejsou doložené pro roční srovnání.','Doplnit z původního zadání skutečné trasy, expozici a korekci větru a porovnat všechny hodinové hmotové a tepelné toky bez kalibrace na výsledky.'),
        'systems-and-solar':('TV a čerpadla odpovídají všem 8760 hodinám a vlastní osvětlení8756hodinám vzoru, ale tři drobné přesahy tiskové meze, poslední hodina a vlastní tepelná potřeba zůstávají nepřijaté.','Ověřit přesnost nativních čísel, profilovou absenci, úplný solární a světelný řetězec a hranici roku a potom všechny služby přepočítat na vlastní tepelné potřebě.')}
    for row in unresolved:
        if row['id'] in replacements:row['reason'],row['solution']=replacements[row['id']]
    repeat=repeat_evidence()
    unresolved.append(dict(id='native-final-hour',reason='Poslední nativní hodina opakuje první palivo při jiné potřebě tepla a uvádí nulové osvětlení při nenulových požadovaných lx, ale příčina hranice roku není prokázaná.',solution='Prověřit hranici roku v nativním hodinovém protokolu a datovém exportu a zachovat původní cíle, účinnosti i správné osvětlení bez ručního nulování.'))
    unresolved.append(dict(id='native-profile-regeneration',reason='Uložení nativního formuláře regenerovalo odběr TV na nulu, takže kontrolní běh potvrzuje opakovatelnost tepelné potřeby a paliva, ale není druhým totožným úplným zadáním.',solution='Před dalším společným testem obnovit původní nativní vstupy a kontrolovat všechny regenerované hodinové profily ještě před přijetím výsledků.'))
    return dict(case_id=report['case_id'],case_label='Oficiální Demo LT 2026 – jedna zóna 120 m²',
        observed_on=manifest['observed_on'],status='partial_validation' if all(x['status']=='match_printed_precision' for x in checks) and all(x['status']=='match' for x in selections) else 'component_difference',
        completed_native_runs=1 if native['completed'] else 0,verified_files=len(manifest['files']),
        native_program=native['program'],runtime_seconds=native['observed_runtime_seconds'],
        actual=native['outputs']['actual'],reference=native['outputs']['reference'],
        component_checks=checks,component_checks_matching=sum(x['status']=='match_printed_precision' for x in checks),
        required_u_selection_checks=selections,required_u_matching=sum(x['status']=='match' for x in selections),
        native_climate=report['native_climate'],profile_input_checks=report['profile_input_checks'],
        monthly_recap_checks=report['climate_checks'],unresolved=unresolved,
        conditional_system_replay=systems,source_thermal_recalculation=thermal_recalculation_evidence(),sky_input_correction=sky_input_fix_evidence(),
        repeat_native_run=repeat,current_hourly_audit=current_hourly_audit(),
        implemented_components=dict(edge_insulation=True,explicit_internal_capacity=True,pressure_thermal_feedback=True,
            explicit_glazing_and_glazed_doors=True,declared_sky_view=True,moisture_balance_component=True,
            continuous_heat_pump_component=True,explicit_bivalent_minimum_load_control=True,
            explicit_reference_glazing_optics=True,
            fuel_output_basis='net_calorific_value',complete_annual_acceptance=False),
        current_native_enex_export_available=True,enex_import_verified=False,
        independent_complete_building_comparisons=0,can_issue=False,full_czech_penb_validated=False,
        proprietary_engine_executed_by_this_call=False,
        report_url='/api/penb/energie-lt-live-report',
        scope='Three independent uncorrected construction recalculations and current U selection; full native outputs retained, whole annual matching remains unfinished')


def report_html():
    verified()
    body=(BASE/'verification.html').read_text()
    css=(Path(__file__).resolve().parents[1]/'web/penb-live-report.css').read_text()
    body=re.sub(r'<style>.*?</style>',lambda _: '<style>'+css+'</style>',body,flags=re.S)
    labels={'layer_resistance_m2k_w':'Tepelný odpor R [m²K/W]',
        'uncorrected_u_w_m2k':'Nekorigované U [W/(m²K)]',
        'heating_c':'Teplota vytápění [°C]',
        'air_changes_h':'Intenzita větrání [1/h]',
        'people_sensible_w_m2':'Teplo od osob [W/m²]',
        'equipment_w_m2':'Teplo od spotřebičů [W/m²]',
        'dhw_l_h_unit':'Odběr teplé vody [m³/h]',
        'moisture_g_h_m2':'Produkce vlhkosti [g/(h·m²)]'}
    for key,label in labels.items():body=body.replace('>'+key+'<','>'+label+'<')
    body=body.replace('>Shodných hodin<','>Shod v přesnosti zdroje<')
    body=re.sub(r'(?<=<td>)([-+]?[0-9]+\.[0-9]{7,}(?:e[-+]?[0-9]+)?)(?=</td>)',lambda m:format(float(m[0]),'.6g'),body)
    current=read();e=lambda x:html.escape(str(x))
    new=['<section id="system-replay"><h2>Dílčí přepočet soustav a aktuální změny</h2>',
        '<p>TV, čerpadla i osvětlení se přepočítávají samostatně z původních vstupů; osvětlení odděluje údržbu, obsazenost a deficit denních lx. V tomto dílčím testu je potřeba tepla převzatou hranicí z Energie; samostatný tepelný přepočet je vykázaný odděleně.</p>',
        '<table><tr><th>Budova / veličina</th><th>Shodné hodiny</th><th>Rozdíl ročního součtu [kWh]</th></tr>']
    names={'lighting_electricity':'Vlastní výpočet osvětlení','heating_fuel':'Palivo na vytápění','dhw_fuel':'Palivo na TV','auxiliary_electricity':'Pomocná elektřina',
        'conditional_total_delivered':'Dodaná energie při převzatých hranicích','conditional_unreduced_primary':'Primární energie při převzatých hranicích (před redukcí)'}
    for label,case in current['conditional_system_replay']['cases'].items():
        for row in case['checks']:
            new.append('<tr><td>'+('Hodnocená' if label=='actual' else 'Referenční')+' · '+e(names[row['metric']])+'</td><td>'+e(row['matching_hours'])+' / 8760</td><td>'+e(format(row['annual_difference_kwh'],'.6f'))+'</td></tr>')
    new.extend(['</table><p>Opakovaný běh potvrdil totožnou potřebu tepla i palivo ve všech8760hodinách včetně nesrovnalosti poslední hodiny; příčina není ověřená a náš vzorec ani očekávané výsledky se kvůli ní nemění.</p>',
        '<p>Při uložení nativního formuláře se regeneroval profil TV na nulu; proto druhý běh slouží jen ke kontrole opakovatelnosti vytápění a není přijímán jako druhý úplný shodný případ.</p>',
        '<p>Nově jsou zapojené okrajové izolace desky, doložená vnitřní kapacita, tlaková infiltrace s hodinovou tepelnou zpětnou vazbou, explicitní podíl prosklení včetně prosklených dveří a převod paliva na výhřevnost; úplná roční shoda domu zatím není potvrzená.</p></section>'])
    thermal=current['source_thermal_recalculation']
    sky=current['sky_input_correction']
    audit=current['current_hourly_audit']
    if audit['status']=='partial_current_code_verified':
        eq=audit['independent_equations'];inputs=audit['input_review'];path=audit['working_path']
        new+=['<section><h2>Nová kontrola hodinových rovnic a průchodu do PDF</h2>',
            '<p>Dvě samostatné numerické formulace se shodují v '+e(eq['hours_compared'])+' hodinách šesti současných ISO úloh; mají společný přepis vstupů a tato shoda nepřijímá rozpory publikovaných tabulek.</p>',
            '<p>Oddělená kontrola porovnala '+e(inputs['hourly_values_checked'])+' hodnot původního klimatu a profilů a '+e(inputs['climate_monthly_matching'])+' z '+e(inputs['climate_monthly_checks'])+' tištěných měsíčních hodnot; výklad podlahové sítě a přijetí rozporných výsledkových tabulek zůstávají otevřené.</p>',
            '<p>Zadání, kontrola revize, čtyři roční varianty, '+e(path['pdf_pages'])+'stránkové pracovní PDF a přepočet samostatným balíčkem prošly; tento syntetický případ používá výslovnou optiku reference a nepřetržitou modulaci TČ s doloženou prioritou záložního zdroje.</p>',
            '<p>Větev TČ podle EN15316-4-2 rozlišuje elektrický vstup, jednou započtenou pomocnou elektřinu, okolní teplo a pohotovost; cyklování, společná TV a akumulace nejsou touto větví ověřené.</p>',
            '<p><strong>Úplný ověřený PENB stále není dokončený:</strong> původní hodinové cíle zůstávají beze změny a výsledky ani tolerance se neupravují kvůli shodě.</p></section>']
    if sky['status']=='input_mapping_corrected':
        new+=['<section><h2>Opravená příčina rozdílu4,4%</h2><p>Převod zadání nahradil výslovnou nulovou viditelnost oblohy výchozí hodnotou0,5; skutečné hodnoty byly znovu přečtené u všech16stěn a výplní v kopii původního zadání.</p><p>Model nyní zachovává doložené činitele také v referenci a variantách opatření; normový vztah sálání a obecný výchozí činitel se neměnily.</p><table><tr><th>Kontrolní případ</th><th>Náš výpočet kWh</th><th>Energie kWh</th><th>Rozdíl %</th><th>Hodinová RMS W</th></tr>']
        for r in sky['cases']:
            new.append('<tr>'+''.join('<td>'+e(r[k] if k=='id' else format(r[k],'.5f'))+'</td>' for k in ['id','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent','rms_hourly_power_difference_w'])+'</tr>')
        new+=['</table><p>Dobrá roční shoda není normová přejímka a hodinové rozdíly nejsou skryté; úplný PENB ještě není ověřený.</p></section>']
    if thermal['status']=='diagnostic_not_accepted':
        new+=['<section><h2>Samostatný přepočet původní tepelné úlohy včetně infiltrace</h2><p>Vlastní řešič počítá z původních vstupů včetně n50=0,6/h a původního profiluTV a předává potřebu soustavám; výsledky Energie vstupují až do porovnání a hodinové rozdíly brání přijetí celé budovy.</p><table><tr><th>Budova / metoda půdy</th><th>Naše potřeba kWh</th><th>Energie kWh</th><th>Roční rozdíl %</th><th>Největší hodinový rozdíl W</th></tr>']
        for r in thermal['cases']:
            new.append('<tr><td>'+e(r['case']+' / '+r['attic_method'])+'</td><td>'+e(format(r['our_heating_need_kwh'],'.3f'))+'</td><td>'+e(format(r['vendor_heating_need_kwh'],'.3f'))+'</td><td>'+e(format(r['heating_difference_percent'],'.5f'))+'</td><td>'+e(format(r['maximum_hourly_power_difference_w'],'.2f'))+'</td></tr>')
        new+=['</table><p>'+e(thermal['note'])+'</p></section>']
    body=body.replace('</h1>','</h1>'+''.join(new),1)
    # Frozen historical evidence remains unmodified on disk; the live view
    # displays current resolutions rather than obsolete implementation claims.
    for old,new_row in zip(json.loads((BASE/'live-input-validation.json').read_text())['unresolved'],current['unresolved']):
        body=body.replace(html.escape(old['reason']),html.escape(new_row['reason'])).replace(html.escape(old['solution']),html.escape(new_row['solution']))
    return body.replace('href="live-input-validation.json"','href="/api/penb/energie-lt-live-evidence"')
