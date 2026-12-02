"""Current-edition component evidence; withdrawn standards/drafts are excluded.

Catalogue validity, reproducibility of a public example and normative
acceptance are separate facts. No date heuristic promotes a draft or a
historical PENB to a current Czech acceptance case.
"""
import hashlib,html,json
from pathlib import Path
from datetime import datetime,date
from . import penb_normative as calc,penb_hourly

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'validation/penb'
AS_OF='2026-10-19'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def hourly_requirements(hourly_suite):
    """Legacy key: required executions, not mandatory numeric table matches."""
    from .penb_iso_tests import verification_summary
    ids=['600','640','900','940','600FF','900FF']
    cases=hourly_suite.get('cases',[])
    evidence=verification_summary(cases,ids)
    by_id={c['id']:c for c in cases}
    rows=[]
    for id_ in ids:
        case=by_id.get(id_,{})
        procedural=case.get('procedural_reporting_verified') is True
        numerical=case.get('scoped_numerical_verification',{}).get('verified') is True
        blocked=not (evidence['procedural_reporting_verified'] and
            evidence['scoped_numerical_verification']['verified'] and procedural and numerical)
        rows.append(dict(id=id_,standard_catalogue_number='508210',
            status=case.get('status','not_executed'),legacy_acceptance_key_name=True,
            numeric_reference_matching_required=False,procedural_reporting_verified=procedural,
            scoped_numerical_verification=case.get('scoped_numerical_verification',dict(verified=False)),
            source_input_uncertainty_preserved=True,original_table_discrepancies_resolved=False,
            blocks_complete_penb=blocked,
            reason=('Chybí úplné provedení šestipřípadové sady, povinné výstupy nebo nezávislé ověření rovnic.' if blocked else
                'Povinný výpočet a výkaz jsou provedené a numerické řešení je ověřené v omezeném rozsahu venkovních citelných bilancí. Porovnání s původními tabulkami má samostatný neuzavřený zdrojový audit a nemá normou předepsané číselné PASS/FAIL.'),
            proposed_resolution=('Doplnit všech šest případů,8760hodin,12měsíců a oba určené dny a nezávislou kontrolu rovnic.' if blocked else
                'Zachovat všechny publikované odchylky a nejistotu přepisu; širší tvrzení o shodě vyžaduje vlastní kontrolu vstupů, národních voleb a jevů mimo7.2.')))
    return rows


def standards():
    base=DATA/'current-2026-10-19'
    rows=json.loads((base/'catalogue.json').read_text())
    result={}
    for row in rows:
        path=base/row['raw_file']
        if path.parent!=base or sha(path)!=row['sha256']:raise ValueError('Katalogová evidence normy byla změněna.')
        fields=row['fields'];withdrawal=fields.get('Datum ukončení platnosti')
        effective=datetime.strptime(fields['Datum účinnosti'],'%d.%m.%Y').date()
        until=datetime.strptime(withdrawal,'%d.%m.%Y').date() if withdrawal else None
        valid=effective<=date.fromisoformat(AS_OF) and (until is None or date.fromisoformat(AS_OF)<until)
        result[row['catalogue_number']]=dict(**row,eligible_on_review_date=valid,
            validity_is_not_method_validation=True,full_text_redistributed=False)
    return result


def disputed_public_checks():
    """Review the original 14 failures without rewriting their archived audit."""
    base=DATA/'public-cases-2026-10-19'
    # The original report is immutable evidence from before this engine change.
    report=json.loads((ROOT/'artifacts/penb-public-validation/verification.json').read_text())
    inputs=json.loads((base/'benchmark-inputs.json').read_text())
    if sha(base/'benchmark-inputs.json')!=report['input_sha256'] or sha(base/'benchmark-expected.json')!=report['expected_sha256']:
        raise ValueError('Původní vstupy nebo cíle veřejného auditu se změnily.')
    for name,item in inputs['source_files'].items():
        if sha(base/name)!=item['sha256']:raise ValueError('Změněný původní veřejný podklad.')
    cases={r['id']:r for r in inputs['energy']}
    audit=[]
    for c in report['checks']:
        if c['strict_status']!='fail':continue
        historic=c['case'] in cases
        if historic:
            reason='Zdrojový PENB z roku 2023 používá historické právní parametry včetně faktoru elektřiny 2,6, proto jeho výsledek není přejímacím cílem současného českého výpočtu.'
            remedy='Pro současnou přejímku získat kompletní zadání přepočtené podle nynějšího znění vyhlášky a přesná nezaokrouhlená data; původní neshodu ponechat v archivu.'
        else:
            reason='Výstup skladby přebírá nerozlišenou korekci U a zaokrouhlené materiály bez potvrzení použitého vydání výpočtové normy, proto nejde o ověřenou referenci současné metody.'
            remedy='Doložit přesné materiály, samostatné korekce a vydání metody a zopakovat přepočet podle platné ISO 6946; do té doby výsledek nezapočítávat do přejímky.'
        audit.append(dict(**c,acceptance_eligible=False,strict_status_preserved=True,
            current_review_status='excluded_historical_legal_basis' if historic else 'excluded_unverified_method_and_corrections',
            reason=reason,proposed_resolution=remedy,
            proven_calculation_bug=False,rounding_cause_proven=False,
            archived_input_factors=cases[c['case']]['primary_factors'] if historic else None))
    return audit


def current_public_ledger():
    """Current legal factor, but supplied annual consumption is NOT predicted."""
    from .penb_validation import compare
    base=DATA/'current-2026-10-19'
    manifest=json.loads((base/'new-public-sources.json').read_text())
    for name,key in [('trnava-input.json','inputs_sha256'),('trnava-expected.json','expected_sha256')]:
        if sha(base/name)!=manifest[key]:raise ValueError('Změněný vstup nebo cíl nového veřejného případu.')
    for source in manifest['sources']:
        if sha(base/source['file'])!=source['sha256']:raise ValueError('Změněný nový veřejný originál.')
    data=json.loads((base/'trnava-input.json').read_text());target=json.loads((base/'trnava-expected.json').read_text())
    ledger=data['supplied_annual_ledger_mwh'];uses=list(ledger['electricity']);checks=[]
    def bounds(s):
        if s=='0':return 0.,0.
        step=.5*10**(-len(s.split('.')[1]) if '.' in s else 0)
        return max(0,float(s)-step),float(s)+step
    def number(k,v,s,range_):
        row=compare(k,v,float(s),precision=len(s.split('.')[1]) if '.' in s else 0)
        target_range=bounds(s)
        row['input_rounding_interval']=range_
        row['published_rounding_interval']=target_range
        row['rounding_compatible']=range_[0]<target_range[1] and target_range[0]<range_[1]
        if row['status']=='fail':
            row['resolution']=dict(status='printed_input_precision_not_original_data',strict_status_preserved=True,
                reason='Bodový součin zaokrouhlené dodané energie a současného faktoru nesouhlasí při publikované přesnosti a původní nezaokrouhlená bilance není zveřejněná; samotná slučitelnost se zaokrouhlením neurčuje příčinu.')
        checks.append(row)
    for use in uses:
        value=calc.primary_energy({c:float(row[use]) for c,row in ledger.items()},dict.fromkeys(ledger,1.))
        range_=tuple(sum(bounds(values[use])[i] for values in ledger.values()) for i in [0,1])
        number('delivered.'+use,value,target['delivered_by_use'][use],range_)
        primary=calc.primary_energy({c:float(row[use]) for c,row in ledger.items()},calc.CZ_NREN)
        range_=tuple(sum(bounds(values[use])[i]*calc.CZ_NREN[c] for c,values in ledger.items()) for i in [0,1])
        number('primary.'+use,primary,target['primary_by_use'][use],range_)
    by_carrier={c:sum(float(x) for x in values.values()) for c,values in ledger.items()}
    number('delivered_total_mwh',calc.primary_energy(by_carrier,dict.fromkeys(ledger,1.)),target['delivered_total'],tuple(sum(bounds(s)[i] for row in ledger.values() for s in row.values()) for i in [0,1]))
    number('primary_total_mwh',calc.primary_energy(by_carrier,calc.CZ_NREN),target['primary_total'],tuple(sum(bounds(s)[i]*calc.CZ_NREN[c] for c,row in ledger.items() for s in row.values()) for i in [0,1]))
    return dict(id=data['id'],scope='Pouze součet převzaté roční bilance a současné faktory; potřeby, tepelné čerpadlo a profily nejsou tímto přepočtené.',
        source_kind='current_public_project_conditional_bookkeeping',checks=checks,status='fail' if any(c['status']=='fail' for c in checks) else 'pass',
        source_pages=data['source_pages'],supplied_boundary_input='annual energy carrier ledger',
        thermal_needs_computed=False,full_case_validated=False,native_project_published=False),manifest


def run():
    from . import penb_validation as v
    catalogue=standards();cases=[];sources=[];excluded=[]
    def add(row,number,kind):
        if not catalogue[number]['eligible_on_review_date']:
            raise ValueError('Vydání použité testem není k datu kontroly platné: '+number)
        row.update(current_standard_catalogue_number=number,source_kind=kind,
            czech_national_choices_validated=False,full_case_validated=False)
        cases.append(row)
    def blocked(id_,scope,error):cases.append(dict(id=id_,scope=scope,status='blocked',reason=str(error),checks=[],full_case_validated=False))
    for name in ['BEST600','BEST940']:
        try:
            p=DATA/'epb-2026'/(name+'.json');fixture=json.loads(p.read_text())
            original=DATA/'epb-2026/demo.zip'
            if sha(original)!=fixture['source_archive_sha256']:raise ValueError('Změněný původní sešit EPB.')
            add(v.epb_case(fixture),'508210','public_current_standard_component_reproduction')
            sources.append(dict(id='EPB-2026-'+name,url=calc.EPB_URL,sha256=sha(original)))
        except (OSError,KeyError,ValueError) as e:blocked('EPB-2026-'+name,'ISO 52016 current examples',e)
    try:
        original=DATA/'constructions/tgd-l-2022.pdf'
        for name in ['cases.json','corrections-cases.json']:
            for fixture in json.loads((DATA/'constructions'/name).read_text()):
                if sha(original)!=fixture['source_sha256']:raise ValueError('Změněný vládní příklad ISO 6946.')
                add(v.construction_case(fixture),'510854','public_government_current_standard_component')
        sources.append(dict(id='TGD-2022-ISO6946-2017',url=fixture['source_url'],sha256=sha(original)))
    except (OSError,KeyError,ValueError) as e:blocked('ISO6946-TGD2022','ISO 6946:2017 Annex F',e)
    # These targets come from the current public Czech annexes, not the old
    # MPO-2014 model. Do not feed a 2.6 source factor into a 2.1 acceptance test.
    checks=[v.compare('gas_factor',calc.CZ_NREN['gas'],1.),v.compare('electricity_factor',calc.CZ_NREN['electricity'],2.1),v.compare('wood_factor',calc.CZ_NREN['wood'],.1),
        v.compare('primary_1000gas_100electricity',calc.primary_energy({'gas':1000,'electricity':100},calc.CZ_NREN),1210.),
        v.compare('reference_primary_by_end_use',calc.reference_primary_energy({'heating':1000,'dhw':200,'lighting':100,'auxiliary':10}),1431.)]
    for indicator,actual,reference,expected in [('nonrenewable_primary',80,100,'A'),('nonrenewable_primary',120,100,'B'),('nonrenewable_primary',160,100,'C'),('delivered',120,100,'C'),('heating_cooling',110,100,'C'),('mean_u',.48,.4,'C')]:
        got=calc.classify(indicator,actual,reference)['energy_class']
        checks.append(dict(metric=f'class.{indicator}.{actual}/{reference}',calculated=got,expected=expected,status='pass' if got==expected else 'fail'))
    cases.append(dict(id='CZ-264-222-2024',scope='Aktuální přílohy 2 a 3 vyhlášky, nikoli celý PENB',checks=checks,status='pass' if all(x['status']=='pass' for x in checks) else 'fail',source_kind='current_public_legislation_arithmetic',source_url=calc.DECREE_URL,full_case_validated=False))
    try:
        row,new_sources=current_public_ledger();cases.append(row)
        sources.extend(dict(id=s['id'],url=s['record'],sha256=s['sha256']) for s in new_sources['sources'])
    except (OSError,KeyError,ValueError) as e:
        blocked('VUT-2026-current-ledger','Současná veřejná bilance',e);new_sources=dict(sources=[])
    for id_,reason in [
        ('MPO-2014','Zadání vychází z vyhlášky 78/2013 a ISO 13790 a není přijatelné pro současný PENB.'),
        ('boiler-2013','Příklad vznikl před konečnou EN 15316-4-1:2017 a neověřuje její finální metodu.'),
        ('distribution-2014','Příklad vznikl před konečnou EN 15316-3:2017 a neověřuje její finální metodu.'),
        ('ground-2015','Návrh před konečnou ISO 13370:2017 není přijatým etalonem platného vydání.'),
        ('public-PENB-2023','Historické faktory, odlišná zadání a neurčené korekce neověřují současný úplný PENB.'),
        ('EPB-2026-SFHn','Odkaz na nulový odpor Rsi odporuje ověřenému vztahu ISO 13370, proto shoda této reprodukce není normovou přejímkou desky ani celého domu.'),
        ('EPB-2026-BEST-hourly','Zachované záporné ozáření a reprodukční aritmetika Single nejsou potvrzené normové okrajové podmínky, proto přesná reprodukce neověřuje platné hodinové zkoušky.'),
    ]:excluded.append(dict(id=id_,reason=reason,executed=False,counted_in_acceptance=False,deleted=False))
    # The unresolved coefficient and source/standard sign conflict must remain
    # visible, although both referenced standard families are still current.
    from . import penb_iso_tests,penb_foreign_validation,penb_discrepancy_review,penb_analytical_checks
    foreign_methods=penb_foreign_validation.run()
    try:
        hourly_suite=penb_iso_tests.run()
    except (OSError,ValueError,KeyError,ArithmeticError) as exc:
        hourly_suite=dict(executed_cases=0,all_cases_accepted=False,cases=[],reason=str(exc),can_issue=False,
            required_case_set_verified=False,procedural_reporting_verified=False,blocks_complete_penb=True,
            scoped_numerical_verification=dict(verified=False,status='incomplete_or_failed',
                scope=penb_iso_tests.IMPLEMENTATION_SCOPE,normative_acceptance=False))
    not_run=[
        'Povinné výpočty a výkazy šesti případů ISO52016 a nezávislá numerická kontrola mají vlastní stav; samostatně zůstává přezkum přepisu vstupů a rozporů původních tabulek bez vymyšlené číselné přejímací tolerance.',
        'Koeficient ISO 52010 1,014 byl potvrzen v britském převzetí a nové ruční kontroly mezinárodních rovnic se skutečně počítají, ale odlišná aritmetika EPB2019 s 1,104 zůstává oddělená od normové přejímky.',
        'Okruh EN 15316-1 z roku 2021 nebyl spuštěn, protože zdroj a čtený český vztah mají nevyřešený rozpor znaménka; reprodukce Excelu jej normově neřeší.',
        'Spádová izolace nově používá E.1–E.8 platné ISO 6946 a nezávislou numerickou integraci, ale úplný veřejný PENB s přesným spádovým zadáním dosud nebyl přijat.',
        'Iterace povrchů, vazba stínění jednotlivých ploch, vychladnutí a doprovodný ohřev TV i fyzický suterén jsou nově implementované; česká kapacita, zbývající technologie a úplný závazný výstup nadále vyžadují dokončení a nezávislé přijetí.',
    ]
    rows=[c for case in cases for c in case['checks']]
    summary=dict(cases=len(cases),passed_cases=sum(c['status']=='pass' for c in cases),failed_cases=sum(c['status']=='fail' for c in cases),checks=len(rows),passed_checks=sum(c['status']=='pass' for c in rows),failed_checks=sum(c['status']=='fail' for c in rows),
        explained_source_conflicts=sum(c['status']=='fail' and c.get('resolution',{}).get('status')=='explained_premature_source_rounding' for c in rows),
        unexplained_failed_checks=sum(c['status']=='fail' and c.get('resolution',{}).get('status')!='explained_premature_source_rounding' for c in rows))
    from . import penb_vendor_validation,penb_kcad_validation
    try:vendor_evidence=penb_vendor_validation.run()
    except (OSError,ValueError,KeyError) as exc:
        vendor_evidence=dict(status='blocked',reason=str(exc),can_issue=False,full_czech_penb_validated=False)
    try:kcad_evidence=penb_kcad_validation.run()
    except (OSError,ValueError,KeyError) as exc:
        kcad_evidence=dict(status='blocked',reason=str(exc),can_issue=False,full_czech_penb_validated=False)
    return dict(version='penb-current-reference-report-2',engine=calc.VERSION,hourly_engine=penb_hourly.VERSION,assessed_on=AS_OF,
        status='fail' if any(c['status'] in ['fail','blocked'] for c in cases) else 'incomplete',summary=summary,cases=cases,sources=sources,standards=catalogue,
        validation_policy='current_editions_only',historical_drafts_executed=False,excluded_sources=excluded,
        hourly_verification_suite=hourly_suite,
        analytical_hourly_checks=penb_analytical_checks.run(),
        international_method_checks=foreign_methods,
        vendor_evidence=vendor_evidence,
        kcad_evidence=kcad_evidence,
        public_precision_review=penb_discrepancy_review.run(),
        required_hourly_acceptance_tests=hourly_requirements(hourly_suite),
        required_hourly_acceptance_tests_legacy_name=True,
        required_hourly_acceptance_tests_meaning='Required case execution/reporting and bounded equation verification; this legacy key does not define normative numeric acceptance.',
        previous_fourteen_discrepancies=disputed_public_checks(),not_run=not_run,
        newly_reviewed_public_sources=new_sources['sources'],
        energyplus_used=False,can_issue=False,full_czech_penb_validated=False,complete_penb_acceptance_cases=0,
        implementation_sha256=calc.IMPLEMENTATION_SHA256,hourly_implementation_sha256=penb_hourly.IMPLEMENTATION_SHA256,
        policy='Platné vydání je nutná podmínka použití reference; reprodukce sešitu ani shoda dílčí veličiny nejsou normovou přejímkou celého českého PENB a historické cíle se nepřelaďují na současná pravidla.')


def report_html(report):
    e=lambda x:html.escape(str(x))
    chunks=['<!doctype html><html lang="cs"><meta charset="utf-8"><title>PENB – platné normy a skutečný stav</title><style>body{max-width:1180px;margin:30px auto;padding:20px;font:15px/1.5 system-ui;color:#203c37}section{border:1px solid #ccd7d3;padding:16px;margin:20px 0}table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}td,th{border:1px solid #ccd7d3;text-align:left;padding:6px}.note{background:#fff1d6;padding:16px}</style><h1>PENB: kontrola pouze podle platných vydání</h1>',
        '<p class="note">Úplný PENB není dokončený ani validovaný; nejsou vytvořeny podpis, evidenční číslo ani schválení.</p><p>'+e(report['summary'])+'</p><p>'+e(report['policy'])+'</p><h2>Platnost konkrétních vydání</h2><table><tr><th>Norma</th><th>Účinnost</th><th>Evidence k datu</th><th>Platné vydání</th></tr>']
    for row in report['standards'].values():
        chunks.append('<tr><td><a href="'+e(row['url'])+'">'+e(row['fields']['Označení zákl. dokumentu'])+' / '+e(row['catalogue_number'])+'</a></td><td>'+e(row['fields']['Datum účinnosti'])+'</td><td>'+e(row['checked_on'])+'</td><td>'+e(row['eligible_on_review_date'])+'</td></tr>')
    chunks.append('</table><h2>Skutečně provedená dílčí porovnání</h2>')
    vendor=report.get('vendor_evidence',{})
    if vendor.get('published_case'):
        s=vendor['summary']
        chunks.append('<section><h2>Veřejné podklady DEKSOFT a Energie</h2><p>'+e(s['published_cells_matching'])+' / '+e(s['published_cells'])+' buněk veřejné přílohy 7 DEK se shoduje ('+e(s['unique_published_metrics'])+' různých veličin); jde pouze o roční bilanci již přidělené elektřiny, nikoli o tepelný výpočet nebo právní přípustnost areálu.</p><p>'+e(s['method_checks_matching'])+' / '+e(s['method_checks'])+' odvozených kontrol příkonu a doby chodu čerpadla a '+e(s['scope_guards_matching'])+' / '+e(s['scope_guards'])+' kontrol rozsahu rovinných oken; nejsou to publikované normové výsledky.</p><table><tr><th>Buňka / veličina</th><th>Náš výsledek</th><th>DEK</th><th>Stav</th></tr>')
        for c in vendor['published_case']['checks']:
            chunks.append('<tr><td>'+e(c['cell'])+' / '+e(c['metric'])+'</td><td>'+e(c['calculated'])+'</td><td>'+e(c['expected'])+'</td><td>'+e(c['status'])+'</td></tr>')
        chunks.append('</table><p>Úplných domů nezávisle porovnaných s těmito výrobci: 0. Historické sady se nespouštějí; doplňkové kontroly nemění původní souhrn normových komponent.</p>')
        for item in vendor.get('source_anomalies',[]):
            chunks.append('<p><b>Neshoda ve veřejném vzorci:</b> '+e(item['reason'])+'<br><b>Řešení:</b> '+e(item['proposed_resolution'])+'</p>')
        chunks.append('<h3>Posouzené zdroje</h3><table><tr><th>Zdroj / verze</th><th>Použitelný rozsah</th><th>Zařazení</th></tr>')
        for source in vendor['sources']:
            chunks.append('<tr><td><a href="'+e(source['url'])+'">'+e(source['id'])+'</a> '+e(source['version'])+'</td><td>'+e(source['eligible_scope'])+'</td><td>'+e(source['eligibility'])+'</td></tr>')
        chunks.append('</table>')
        for item in vendor['limitations']:
            chunks.append('<p><b>Důvod:</b> '+e(item['reason'])+'<br><b>Řešení:</b> '+e(item['proposed_resolution'])+'</p>')
        chunks.append('</section>')
    elif vendor:
        chunks.append('<section><h2>Podklady výrobců</h2><p>'+e(vendor.get('reason',vendor.get('status')))+'</p></section>')
    kcad=report.get('kcad_evidence',{})
    if kcad.get('summary'):
        s=kcad['summary']
        chunks.append('<section><h2>Energie 2026: aktuální nápověda a metodické parametry</h2><p>'+e(s['matching_parameters'])+' / '+e(s['documented_parameters'])+' zveřejněných parametrů odpovídá; '+e(s['matching_behavior_controls'])+' / '+e(s['behavior_controls'])+' nezávislých kontrol provozního pravidla se shoduje.</p><p>Úplně porovnané roční případy: '+e(kcad['independent_vendor_annual_output_cases'])+'. Dokončené nativní běhy výrobce: '+e(kcad.get('native_vendor_runs_completed',0))+'. Parametry nejsou výstupem výpočtu výrobce a nezvyšují počet přijatých normových zkoušek; '+e(kcad['legacy_help_rows_excluded'])+' historických položek nápovědy bylo vyřazeno.</p><table><tr><th>Parametr / kontrola</th><th>Náš výsledek</th><th>Podklad</th><th>Zdroj</th><th>Stav</th></tr>')
        for c in kcad['checks']+kcad['behavior_controls']:
            chunks.append('<tr><td>'+e(c['metric'])+'</td><td>'+e(c['calculated'])+'</td><td>'+e(c['expected'])+'</td><td>'+e(c['source_locator'])+'</td><td>'+e(c['status'])+'</td></tr>')
        chunks.append('</table>')
        if kcad.get('live_evidence'):
            live=kcad['live_evidence']
            chunks.append('<p>Oficiální Demo LT2026: '+e(live['component_checks_matching'])+' / 6 nezávislých přepočtů odporu a nekorigovaného U tří skladeb se shoduje; celý roční případ ještě není přijatý. <a href="/api/penb/energie-lt-live-report">Skutečný běh a zbývající rozdíly zadání</a>.</p>')
        for source in kcad['sources']:
            chunks.append('<p><a href="'+e(source['url'])+'">'+e(source['id'])+'</a>: '+e(source['scope'])+'</p>')
        for item in kcad['limitations']:
            chunks.append('<p><b>Důvod:</b> '+e(item['reason'])+'<br><b>Řešení:</b> '+e(item['proposed_resolution'])+'</p>')
        chunks.append('</section>')
    elif kcad:
        chunks.append('<section><h2>Energie: ověření podkladů</h2><p>'+e(kcad.get('reason',kcad.get('status')))+'</p></section>')
    for case in report['cases']:
        chunks.append('<section><h3>'+e(case['id'])+' · '+e(case['status'])+'</h3><p>'+e(case['scope'])+'</p><p>'+e(case.get('note',case.get('reason','')))+'</p><table><tr><th>Veličina</th><th>Náš výsledek</th><th>Reference</th><th>Stav</th></tr>')
        for c in case['checks']:chunks.append('<tr><td>'+e(c['metric'])+'</td><td>'+e(c['calculated'])+'</td><td>'+e(c['expected'])+'</td><td>'+e(c['status'])+'</td></tr>')
        chunks.append('</table></section>')
        for c in case['checks']:
            if c['status']=='fail':
                reason=c.get('resolution',{}).get('reason','Přepočet nesouhlasí s publikovaným cílem a příčina zatím není doložená.')
                chunks.append('<section><h3>Neshoda '+e(case['id'])+' / '+e(c['metric'])+'</h3><p><b>Důvod:</b> '+e(reason)+'</p><p><b>Řešení:</b> Zachovat striktní neshodu a nezaokrouhlený výpočet a ověřit opravu příkladu nebo další nezávislý příklad podle téhož platného vydání, bez přizpůsobování mezivýsledků cíli.</p></section>')
    foreign=report.get('international_method_checks')
    if foreign:
        chunks.append('<h2>Nově použité zahraniční normové texty</h2><p>'+e(foreign['passed_checks'])+' / '+e(foreign['checks'])+' ručních kontrol přečtených finálních rovnic; nejde o publikované normové etalony ani celou nezávislou přejímku.</p>')
        for r in foreign['cases']:
            chunks.append('<section><h3>'+e(r['id'])+'</h3><p>'+e(r['locator'])+'</p><table><tr><th>Veličina</th><th>Vypočteno</th><th>Ruční výpočet</th><th>Shoda</th></tr>')
            for c in r['checks']:chunks.append('<tr><td>'+e(c['metric'])+'</td><td>'+e(c['calculated'])+'</td><td>'+e(c['hand_calculation'])+'</td><td>'+e(c['passed'])+'</td></tr>')
            chunks.append('</table></section>')
    precision=report.get('public_precision_review')
    if precision:
        chunks.append('<h2>Společná kontrola zaokrouhlených veřejných vstupů</h2><p>'+e(precision['reason'])+'</p><p>'+e(precision['proposed_resolution'])+'</p><p>Matematický svědek není původní zadání a nevstupuje do energetického enginu; původní bodové neshody zůstávají zachované.</p>')
    analytic=report.get('analytical_hourly_checks')
    if analytic:
        chunks.append('<h2>Nezávislé analytické kontroly hodinového řešiče</h2><p>'+e(analytic['passed_cases'])+' / '+e(analytic['executed_cases'])+' případů; každý porovnává všech 8760 hodin s odvozenou skalární RC bilancí, bez volání produkční matice.</p><p>Jde o matematickou kontrolu výpočtu, nikoli publikované normové etalony; limity numerické přesnosti nejsou normové tolerance a neuzavírají český PENB.</p><table><tr><th>Případ</th><th>Shoda</th><th>Největší hodinové odchylky</th><th>Odchylky roční energie</th></tr>')
        for c in analytic['cases']:
            chunks.append('<tr><td>'+e(c['id'])+'</td><td>'+e(c['passed'])+'</td><td>'+e(c['maximum_absolute_errors'])+'</td><td>'+e(c['annual_energy_errors'])+'</td></tr>')
        chunks.append('</table>')
    chunks.append('<h2>Přezkum původních 14 neshod</h2><p>Původní neshody nejsou změněny na shody; nejsou přijatelné jako přejímací cíle současného PENB.</p>')
    for c in report['previous_fourteen_discrepancies']:
        chunks.append('<section><h3>'+e(c['case'])+' / '+e(c['metric'])+'</h3><p>Původní přepočet '+e(c['calculated'])+'; publikováno '+e(c['published'])+'; striktní stav zůstává fail.</p><p><b>Důvod:</b> '+e(c['reason'])+'</p><p><b>Řešení:</b> '+e(c['proposed_resolution'])+'</p></section>')
    chunks.append('<h2>Nově dohledané veřejné projekty 2026</h2>')
    for s in report.get('newly_reviewed_public_sources',[]):
        chunks.append('<section><h3><a href="'+e(s['record'])+'">'+e(s['id'])+'</a></h3><p>Publikovaný faktor elektřiny '+e(s['declared_factor'])+'; PDF strana '+e(s['source_page'])+'.</p><p>'+e(s['decision'])+'</p></section>')
    chunks.append('<h2>Vyřazené historické a metodicky neuzavřené zdroje</h2><ul>'+''.join('<li>'+e(r['id'])+': '+e(r['reason'])+'</li>' for r in report['excluded_sources'])+'</ul><h2>Povinné hodinové ověřovací případy</h2>')
    suite=report.get('hourly_verification_suite',{})
    chunks.append('<p>Skutečně spuštěno '+e(suite.get('executed_cases',0))+' ze šesti případů; '+e(suite.get('summary',{}))+'. Přesnost tisku je popisný interval porovnání; článek7.2.4 nestanoví číselné PASS/FAIL.</p>')
    scoped=suite.get('scoped_numerical_verification',{})
    chunks.append('<p><b>Povinné výpočty a výkazy ověřeny:</b> '+e(suite.get('procedural_reporting_verified',False))+
        '. <b>Omezená numerická kontrola:</b> '+e(scoped.get('status','incomplete_or_failed'))+
        ' · '+e(scoped.get('scope','single_zone_outdoor_sensible_current_equations'))+
        '. Přepis vstupů a původní tabulkové odchylky zůstávají samostatně neuzavřené; celé normové ani české přijetí tím nevzniká.</p>')
    if suite.get('independent_equation_checks'):
        check=suite['independent_equation_checks']
        chunks.append('<p><b>Samostatný numerický přepočet rovnic:</b> '+e(check['passed_cases'])+' / '+e(check['executed_cases'])+
            ' případů a '+e(check['hours_compared'])+' hodin porovnáno druhou formulací, která eliminuje konstrukční uzly a řeší dvě skalární bilance vzduchu a sálání; sdílený přepis vstupů a rozpory tištěných cílů tím nejsou ověřené ani přijaté.</p>')
    for t in report.get('required_hourly_acceptance_tests',[]):
        chunks.append('<section><h3>ISO52016 '+e(t['id'])+' · '+e(t['status'])+'</h3><p><b>Důvod:</b> '+e(t['reason'])+'</p><p><b>Řešení:</b> '+e(t['proposed_resolution'])+'</p>')
        case=next((c for c in suite.get('cases',[]) if c['id']==t['id']),None)
        if case:
            if case.get('independent_equation_check'):
                check=case['independent_equation_check']
                chunks.append('<p><b>Rozdíl dvou formulací:</b> '+e(check['maximum_absolute_differences'])+
                    '; největší rozdíl teplot uzlů '+e(check['maximum_surface_node_difference_k'])+' K; numerické limity nejsou normovou přejímací tolerancí.</p>')
            if case.get('nodal_audit'):
                chunks.append('<p><b>Audit jednotlivých uzlů a konstrukcí:</b> '+e(case['nodal_audit'])+'</p><p><b>Rozdělení neshod:</b> '+e(case['discrepancy_diagnosis'])+'</p>')
            chunks.append('<p>Vypočtené roční hodnoty: '+e(case['annual'])+'</p><details><summary>Všechny odchylky od publikovaných hodnot</summary><table><tr><th>Veličina</th><th>Vypočteno</th><th>Publikováno</th><th>Odchylka</th><th>V tištěné přesnosti</th></tr>')
            for c in case['comparisons']:chunks.append('<tr><td>'+e(c['metric'])+'</td><td>'+e(c['calculated'])+'</td><td>'+e(c['published'])+'</td><td>'+e(c['absolute_deviation'])+'</td><td>'+e(c['within_printed_precision'])+'</td></tr>'+('<tr><td colspan="5">Doložený problém zdroje: '+e(c['known_source_defect'])+'</td></tr>' if c.get('known_source_defect') else ''))
            chunks.append('</table></details>')
        chunks.append('</section>')
    chunks.append('<h2>Zbývá dokončit a ověřit</h2><ul>'+''.join('<li>'+e(s)+'</li>' for s in report['not_run'])+'</ul><h2>Veřejné zdroje</h2>')
    chunks.extend('<p><a href="'+e(s['url'])+'">'+e(s['id'])+'</a> · SHA-256 '+e(s['sha256'])+'</p>' for s in report['sources'])
    return ''.join(chunks)+'</html>'
