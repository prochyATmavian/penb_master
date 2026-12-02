"""Compare production primitives with unvetted public cases, without fitting.

Strict printed-precision failures and rounding compatibility are separate.
Supplied energy needs/aggregate corrections/export credits are boundary inputs;
this audit does not claim to simulate them or validate a complete PENB.
"""
import hashlib,html,json,math,sqlite3,sys
from decimal import Decimal,ROUND_HALF_UP
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_constructions as constructions,penb_normative as calc

DATA=ROOT/'validation/penb/public-cases-2026-10-19'
OUT=ROOT/'artifacts/penb-public-validation'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def precision(s):return len(s.split('.')[1]) if '.' in s else 0
def interval(s):
    if s=='0':return 0.,0. # Encodes an explicitly absent service/carrier, not a rounded measurement.
    value=float(s);half=.5*10**-precision(s)
    return max(0.,value-half),value+half
def summed_intervals(values):return tuple(math.fsum(x[n] for x in values) for n in [0,1])

def check(case,metric,value,printed,range_=None,scope='component'):
    digits=precision(printed);quantum=Decimal(1).scaleb(-digits)
    strict=Decimal(str(value)).quantize(quantum,rounding=ROUND_HALF_UP)==Decimal(printed).quantize(quantum)
    target_range=interval(printed)
    compatible=None if range_ is None else range_[0]<target_range[1] and target_range[0]<range_[1]
    return dict(case=case,metric=metric,calculated=value,published=float(printed),published_decimals=digits,
        difference=value-float(printed),strict_status='pass' if strict else 'fail',scope=scope,
        input_rounding_interval=range_,published_rounding_interval=target_range,
        rounding_compatible=compatible,strict_failure_preserved=not strict,
        interpretation=('Shoda při zveřejněné přesnosti.' if strict else
            'Bodový přepočet nesouhlasí, ale intervaly zveřejněného zaokrouhlení se překrývají; příčina není tímto prokázaná.' if compatible else
            'Rozpor není vysvětlen testovanými intervaly zaokrouhlení a vyžaduje kontrolu zdroje a přepisu.'))

def assembly_calculation(row,source_sha):
    basis=dict(title='VUT 2023, původní protokol Tepelná technika 1D 3.2.0',edition='2023 / 3.2.0',sha256=source_sha,locator='PDF strany '+str(row['source_pages']))
    materials={}
    included=[l for l in row['layers'] if l['included_in_calculation']]
    for l in included:
        m=dict(name=l['name'],basis=basis)
        if l['equivalent_air_layer']:m.update(kind='air_layer',resistance_m2k_w=l['thickness_m']/l['conductivity_w_mk'])
        else:m.update(kind='solid_nonmetal',conductivity_w_mk=l['conductivity_w_mk'])
        materials[l['id']]=m
    assembly=dict(name=row['title'],scope='opaque_plane_air_to_air',source_basis=basis,input_status='documented',
        layout_note='Jedna zveřejněná cesta vrstev; přepočet publikovaného ekvivalentního odporu, nikoli ověření skutečného provedení nebo klínové izolace.',
        surface_resistance_inside_m2k_w=row['inside'],surface_resistance_outside_m2k_w=row['outside'],surface_resistance_basis=basis,
        layers=[{k:l[k] for k in ['id','name','thickness_m']} for l in included],
        sections=[dict(id='published-layer-path',area_fraction=1,materials=materials)],
        corrections=[dict(kind=k,status='unknown',note='zdroj uvádí pouze souhrnnou přirážku bez členění na její fyzikální příčiny') for k in ['air_voids','mechanical_fasteners','inverted_roof']],correction_policy='apply_all')
    result=constructions.calculate(constructions.Assembly.model_validate(assembly))
    assert result['corrected_u_w_m2k'] is None and not result['all_corrections_resolved']
    value=result['uncorrected_u_w_m2k']+row['declared_aggregate_correction']
    r_min=r_max=row['inside']+row['outside']
    for l in included:
        d=interval(l['printed_thickness'].replace(',','.'));lam=interval(l['printed_conductivity'].replace(',','.'))
        assert lam[0]>0
        r_min+=d[0]/lam[1];r_max+=d[1]/lam[0]
    delta=interval(row['printed_correction'].replace(',','.'))
    bounds=(1/r_max+delta[0],1/r_min+delta[1])
    naive_r=row['inside']+row['outside']+math.fsum(l['thickness_m']/l['conductivity_w_mk'] for l in row['layers'])
    return dict(engine_result=result,conditional_u=value,conditional_resistance=1/value,
        excluded_layer_ids=[l['id'] for l in row['layers'] if not l['included_in_calculation']],
        naive_text_only_u=1/naive_r+row['declared_aggregate_correction'],
        conditional_u_range=bounds,conditional_resistance_range=(1/bounds[1],1/bounds[0]),
        aggregate_correction_source_validated=False,ground_model_validated=False,
        wedge_method_validated=False,equivalent_thickness_diagnostic=row['equivalent_thickness_diagnostic'])

def energy_calculation(row):
    ledger={carrier:{use:float(v) for use,v in uses.items()} for carrier,uses in row['carrier_end_uses_mwh'].items()}
    by_use={use:calc.primary_energy({c:uses[use] for c,uses in ledger.items()},dict.fromkeys(ledger,1.)) for use in ledger['electricity']}
    carriers={c:math.fsum(uses.values()) for c,uses in ledger.items()}
    primary={c:{use:calc.primary_energy({c:v},{c:row['primary_factors'][c]}) for use,v in uses.items()} for c,uses in ledger.items()}
    gross=calc.primary_energy(carriers,row['primary_factors'])
    return dict(delivered_by_use=by_use,delivered_total=calc.primary_energy(carriers,dict.fromkeys(carriers,1.)),
        primary_by_carrier=primary,gross_primary=gross,
        net_primary_with_supplied_credit=gross-float(row['declared_export_credit_mwh']),
        runtime_factor_gross_primary=calc.primary_energy(carriers,{k:calc.CZ_NREN[k] for k in carriers}),
        plant={s['id']:calc.system_delivery(float(s['need_mwh']),s['generation'],s['distribution'],s['emission']) for s in row['plant']},
        thermal_needs_computed=False,export_credit_computed=False,annual_ledger_is_supplied_boundary_input=True)

def joint_rounding_diagnostic(row,target):
    """One common unrounded ledger must satisfy ALL published constraints.

    This inverse feasibility witness is diagnostic only, never a physics input.
    """
    from scipy.optimize import linprog
    raw=row['carrier_end_uses_mwh']
    keys=[(c,u) for c,uses in raw.items() for u,v in uses.items() if float(v)]
    has_credit=float(row['declared_export_credit_mwh'])!=0
    bounds=[interval(raw[c][u]) for c,u in keys]
    if has_credit:bounds.append(interval(row['declared_export_credit_mwh']))
    constraints=[];limits=[]
    def add(weights,printed):
        lo,hi=interval(printed)
        constraints.extend([weights,[-x for x in weights]]);limits.extend([hi-1e-9,-lo])
    def vector(fn):return [fn(c,u) for c,u in keys]+([0.] if has_credit else [])
    for use,printed in target['delivered_by_use'].items():
        if float(printed):add(vector(lambda c,u:float(u==use)),printed)
    for carrier,uses in target['primary_by_carrier'].items():
        for use,printed in uses.items():
            if float(raw[carrier][use]):add(vector(lambda c,u:row['primary_factors'][c] if (c,u)==(carrier,use) else 0.),printed)
    add(vector(lambda c,u:1.),target['delivered_total'])
    weights=vector(lambda c,u:row['primary_factors'][c])
    if has_credit:weights[-1]=-1.
    add(weights,target['primary_total'])
    solved=linprog([0.]*len(bounds),A_ub=constraints,b_ub=limits,bounds=bounds,method='highs')
    return dict(feasible=bool(solved.success),constraints=len(constraints),
        diagnostic_only=True,witness_is_original_data=False,used_in_physical_calculation=False,
        witness={c+'.'+u:float(solved.x[i]) for i,(c,u) in enumerate(keys)} if solved.success else None,
        export_credit_witness=float(solved.x[-1]) if solved.success and has_credit else None,
        meaning='Existence jedné společné sady nezaokrouhlených hodnot potvrzuje slučitelnost tabulek, nikoli původní hodnoty ani správnost celého PENB.')

def validate(inputs,expected):
    checks=[];assemblies=[];energy=[]
    at={r['id']:r for r in expected['assemblies']};et={r['id']:r for r in expected['energy']}
    for row in inputs['assemblies']:
        result=assembly_calculation(row,inputs['source_files']['vut-constructions.pdf']['sha256']);target=at[row['id']]
        checks.extend([check(row['id'],'conditional_corrected_u_w_m2k',result['conditional_u'],format(target['corrected_u'],'.'+str(target['u_decimals'])+'f'),result['conditional_u_range'],scope='declared_aggregate_correction_audit'),
            check(row['id'],'conditional_corrected_resistance_m2k_w',result['conditional_resistance'],format(target['corrected_resistance'],'.3f'),result['conditional_resistance_range'],scope='declared_aggregate_correction_audit')])
        assemblies.append(dict(id=row['id'],title=row['title'],**result))
    for row in inputs['energy']:
        result=energy_calculation(row);target=et[row['id']];raw=row['carrier_end_uses_mwh']
        for use,printed in target['delivered_by_use'].items():
            if float(printed):checks.append(check(row['id'],'delivered.'+use,result['delivered_by_use'][use],printed,summed_intervals([interval(raw[c][use]) for c in raw]),scope='supplied_ledger_accounting'))
        for c,uses in target['primary_by_carrier'].items():
            for use,printed in uses.items():
                if float(raw[c][use]):
                    lo,hi=interval(raw[c][use]);factor=row['primary_factors'][c]
                    checks.append(check(row['id'],'primary.'+c+'.'+use,result['primary_by_carrier'][c][use],printed,(lo*factor,hi*factor),scope='supplied_ledger_accounting'))
        ranges=[interval(v) for uses in raw.values() for v in uses.values() if float(v)]
        checks.append(check(row['id'],'delivered_total_mwh',result['delivered_total'],target['delivered_total'],summed_intervals(ranges),scope='supplied_ledger_accounting'))
        prim_ranges=[tuple(x*row['primary_factors'][c] for x in interval(v)) for c,uses in raw.items() for v in uses.values() if float(v)]
        lo,hi=summed_intervals(prim_ranges);credit=row['declared_export_credit_mwh'];cl,ch=interval(credit) if float(credit) else (0,0)
        checks.append(check(row['id'],'net_primary_with_supplied_credit_mwh',result['net_primary_with_supplied_credit'],target['primary_total'],(lo-ch,hi-cl),scope='supplied_ledger_and_export_credit_accounting'))
        for plant in row['plant']:
            factor=plant['generation']*plant['distribution']*plant['emission'];lo,hi=interval(plant['need_mwh'])
            checks.append(check(row['id'],'plant.'+plant['id'],result['plant'][plant['id']],target['plant'][plant['id']],(lo/factor,hi/factor),scope='supplied_thermal_need_constant_factors'))
        energy.append(dict(id=row['id'],program=row['program'],joint_rounding_diagnostic=joint_rounding_diagnostic(row,target),**result))
    source_checks=[]
    for row in inputs['mpo_geometry']:
        v={k:float(x.replace(' ','').replace(',','.')) for k,x in row['printed'].items()}
        printed=lambda k:row['printed'][k].replace(' ','').replace(',','.')
        tests=[('transparent_plus_opaque',v['transparent']+v['opaque'],'area'),('windows_plus_doors',v['windows']+v['doors'],'openings'),('area_over_volume',v['area']/v['volume'],'shape')]
        if not row['curtain_wall']:tests.append(('wall_roof_floor_openings',v['walls']+v['roof']+v['floor']+v['openings'],'area'))
        for metric,value,target in tests:source_checks.append(check(row['id'],metric,value,printed(target),scope='source_consistency_only_not_engine_validation'))
    return dict(checks=checks,assembly_results=assemblies,energy_results=energy,source_consistency_checks=source_checks)

def render(report):
    e=lambda x:html.escape(str(x))
    rows=''.join('<tr><td>'+e(c['case'])+'</td><td>'+e(c['metric'])+'</td><td>'+f"{c['calculated']:.6g}"+'</td><td>'+e(c['published'])+'</td><td>'+e(c['strict_status'])+'</td><td>'+e(c['rounding_compatible'])+'</td></tr>' for c in report['checks'])
    findings=''.join('<section><h3>'+e(x['title'])+'</h3><p><b>Důvod:</b> '+e(x['reason'])+'</p><p><b>Řešení:</b> '+e(x['resolution'])+'</p></section>' for x in report['findings'])
    failures=''.join('<section><h3>'+e(c['case'])+' / '+e(c['metric'])+'</h3><p><b>Problém:</b> '+e(c['interpretation'])+'</p><p><b>Řešení:</b> Získat nezaokrouhlené vstupy této veličiny a příslušný mezivýsledek a zopakovat přepočet při zachování původní striktní neshody.</p></section>' for c in report['checks'] if c['strict_status']=='fail')
    s=report['summary'];summary=f"{s['component_comparisons']} dílčích porovnání: {s['strict_pass']} striktních shod, {s['strict_fail']} zachovaných neshod; {s['rounding_compatible_failures']} neshod je slučitelných s tiskovou přesností. Kontrola zdrojů: {s['source_consistency_checks']} aritmetických kontrol parametrů 13 budov MPO, {s['source_consistency_failures']} rozporů. Úplně validovaných PENB: 0."
    return '<!doctype html><html lang="cs"><meta charset="utf-8"><title>Veřejné podklady – nezávislá kontrola PENB</title><style>body{max-width:1150px;margin:32px auto;padding:24px;font:16px/1.55 system-ui;color:#203e39}table{border-collapse:collapse;width:100%}td,th{padding:7px;border-bottom:1px solid #ccd9d8;text-align:left}section{border:1px solid #ccd9d8;padding:16px;margin:16px 0}.note{background:#fff1d6;padding:16px}</style><h1>Kontrola proti veřejným vstupům a výsledkům</h1><p class="note">Žádný nalezený jednotlivý PENB není automaticky správný etalon; tato kontrola nevaliduje celý český PENB.</p><p>'+e(summary)+'</p><p>Výpočetní jádro se neměnilo a cíle ani tolerance nebyly přizpůsobovány výsledkům; intervalová slučitelnost nemění striktní fail na pass. Pro oba energetické protokoly se navíc ověřuje existence jedné společné nezaokrouhlené bilance splňující všechny testované tabulky; její svědek se nikdy nevrací do fyzikálního výpočtu.</p>'+findings+'<h2>Porovnání skutečných funkcí</h2><p>Jednotky podle názvu veličiny: U ve W/(m²K), odpory v m²K/W a energie v MWh; u skladeb je souhrnná korekce převzatý auditní operand, u energetické bilance jsou převzaté roční odběry, potřeby a případný kredit exportu.</p><table><tr><th>Případ</th><th>Veličina</th><th>Náš přepočet</th><th>Publikováno</th><th>Striktní shoda</th><th>Slučitelné se zaokrouhlením</th></tr>'+rows+'</table><h2>Jednotlivé striktní neshody a další postup</h2>'+failures+'<h2>Zdroje a reprodukce</h2><ul><li><a href="https://www.vut.cz/studenti/zav-prace/detail/143576?zp_id=143576">Původní práce VUT a příloha s oběma PENB</a></li><li><a href="https://deksoft.eu/programy/energetika/testovani-energetika">Výrobce DEKSOFT: nativní zadání a výsledky</a></li><li><a href="https://mpo.gov.cz/cz/energetika/energeticka-ucinnost/strategicke-dokumenty/stanoveni-nakladove-optimalni-urovne-pro-budovy--275447/">MPO: aktualizace nákladového optima a parametry 13 budov</a></li></ul><p><a href="verification.json">Čísla, zdroje a otisky</a> · <a href="../../validation/penb/public-cases-2026-10-19/benchmark-inputs.json">Oddělené vstupy</a> · <a href="../../validation/penb/public-cases-2026-10-19/benchmark-expected.json">Oddělené zdrojové výsledky</a></p><p>Reprodukce: .venv/bin/python scripts/validate_penb_public_benchmarks.py</p></html>'

def run(destination=None):
    inputs=json.loads((DATA/'benchmark-inputs.json').read_text());expected=json.loads((DATA/'benchmark-expected.json').read_text())
    for name,row in inputs['source_files'].items():assert sha(DATA/name)==row['sha256'],name
    result=validate(inputs,expected);failed=[x for x in result['checks'] if x['strict_status']=='fail'];unexplained=[x for x in failed if x['rounding_compatible'] is not True]
    source_fail=[x for x in result['source_consistency_checks'] if x['strict_status']=='fail']
    geometry={r['id']:r['geometry'] for r in inputs['energy']}
    result.update(summary=dict(component_comparisons=len(result['checks']),strict_pass=len(result['checks'])-len(failed),strict_fail=len(failed),rounding_compatible_failures=len(failed)-len(unexplained),not_explained_by_printed_precision=len(unexplained),
        public_penb_cases=2,layer_cases=6,source_consistency_checks=len(result['source_consistency_checks']),source_consistency_failures=len(source_fail),full_penb_cases_validated=0),
        input_sha256=sha(DATA/'benchmark-inputs.json'),expected_sha256=sha(DATA/'benchmark-expected.json'),source_files=inputs['source_files'],geometry_comparison=geometry,
        module_hashes={str(p.relative_to(ROOT)):sha(p) for p in [ROOT/'backend/penb_normative.py',ROOT/'backend/penb_constructions.py']},
        full_czech_penb_validated=False,can_issue=False,expected_values_used_as_physical_inputs=False,
        supplied_boundary_inputs=['published energy carrier ledger','thermal need entering constant-factor plant test','unclassified aggregate U correction','published export credit used only in saldo audit'],
        findings=[
          dict(title='Opravená extrakce zelené střechy',reason='Původní textová extrakce nezachovala šedé označení tří výslovně vyloučených vrstev, takže způsobila zdánlivý rozpor U zelené střechy.',resolution='Extrakce nově čte barvu čísla vrstvy spolu s výslovnou legendou a zachovává zahrnuté i vyloučené vrstvy s odkazem na stránku; původní diagnostika zůstává v auditu.'),
          dict(title='Dva výpočty nejsou kontrolovaný test totožného zadání',reason='Protokoly stejného penzionu uvádějí pro JV okno O2 plochu 4,5 a 6,0 m² a odlišné další parametry, proto rozdíl celého výsledku nelze připsat pouze programu.',resolution='Sjednotit zdrojové plochy, provozní profily a parametry soustav podle výkresů a nativních zadání a teprve potom porovnávat celý výpočet.'),
          dict(title='Zaokrouhlené vstupy nejsou původní výpočtová data',reason='Veřejné protokoly uvádějí zaokrouhlené vstupy a část bodových přepočtů nesouhlasí při tiskové přesnosti, přičemž intervalová slučitelnost sama neprokazuje příčinu odchylky.',resolution='Zachovat striktní neshody a intervalovou diagnostiku a pro přesný etalon vyžadovat původní číselné zadání s doloženou přesností.'),
          dict(title='Korekce U a klínová izolace',reason='Zdroj udává souhrnné přirážky U a tloušťku spádových klínů bez jejich potřebného rozdělení, proto lze zopakovat jen podmíněnou aritmetiku vrstev.',resolution='Doložit fyzikální původ jednotlivých korekcí a metodu klínové izolace; produkční kalkulátor nadále vrací při neznámých korekcích U null.'),
          dict(title='Orientační profily MPO',reason='Příloha MPO výslovně označuje energetické profily za hrubé informativní podklady k nacenění a neposkytuje úplný výpočetní vstup pro jednotlivé varianty.',resolution='Používat ji jako kontrolu geometrie a plausibility a získat úplný vstup konkrétní varianty před přijetím její energetické hodnoty jako validačního cíle.'),
          dict(title='Nativní testy DEKSOFT',reason='Veřejná nativní zadání DKP jsou šifrovaná a výsledky 24 testů se vztahují ke starší Validaci 2014, proto samy nedokládají současný český výpočet.',resolution='Číst dostupné otevřené parametry a protokoly a pro přesnou reprodukci požadovat dokumentovaný otevřený export; šifrování se neobchází.'),
          dict(title='Úplná simulace obou PENB',reason='Veřejné PDF neobsahují celé časové profily a původní výpočetní zadání a současný modul nepokrývá všechny jejich soustavy, proto není ověřen celý průchod.',resolution='Doplnit chybějící obecné metody a sestavit jednotné kompletní zadání; do té doby vykazovat jen zde skutečně přepočtené komponenty.')])
    # The 2026-10-19 preservation snapshot describes that historical run.
    # A newer engine is precisely what this validator must be able to test;
    # neither an old code hash nor the existence of an unrelated project DB
    # is a numerical acceptance criterion. Keep the historical report intact.
    baseline_path=OUT/'baseline.json'
    baseline=json.loads(baseline_path.read_text()) if baseline_path.exists() else None
    changed={}
    if baseline is not None:
        for group in ['source_files','protected_latest_release']:
            changed[group]=[p for p,h in baseline[group].items() if not (ROOT/p).is_file() or sha(ROOT/p)!=h]
    result['preservation']=dict(historical_report_overwritten=False,historical_baseline_available=baseline is not None,
        historical_differences=changed,project_database_required=False,project_database_modified=False)
    destination=Path(destination) if destination is not None else ROOT/'artifacts/penb-public-validation-current'
    if destination.resolve()==OUT.resolve():
        raise ValueError('Historický report se nepřepisuje; zvolte novou výstupní složku.')
    destination.mkdir(parents=True,exist_ok=True)
    (destination/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    (destination/'verification.html').write_text(render(result))
    print(json.dumps(result['summary'],ensure_ascii=False))
    return result

if __name__=='__main__':
    report=run()
    # Diagnostic compatibility must not turn a strict validation failure into
    # a successful command in CI or a shell pipeline.
    raise SystemExit(1 if report['summary']['strict_fail'] or report['summary']['source_consistency_failures'] else 0)
