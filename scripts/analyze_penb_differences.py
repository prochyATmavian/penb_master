"""Localize preserved vendor discrepancies; never fit the production engine.

COP intervals below are inverse diagnostic witnesses from printed outputs,
not recovered source inputs and not a normative validation of the model.
All previous sealed audit files remain read-only.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import html
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_energie_system_replay as native
from scripts import validate_penb_deksoft_live as dek
from scripts.verify_energie_lt_thermal import source

AUDIT=ROOT/'artifacts/penb-e2e-2026-10-22'
DEK=ROOT/'validation/penb/deksoft-e2e-2026-10-22'
COMMENT_URL='https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf'


def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def run(output):
    output.mkdir(parents=True,exist_ok=True)
    seal=read(AUDIT/'final-manifest.json')
    consumed={}
    def audited(path):
        key=str(path.relative_to(AUDIT))
        if sha(path)!=seal['files'][key]:raise ValueError('Changed sealed evidence: '+key)
        consumed[str(path.relative_to(ROOT))]=sha(path)
        return path
    source()  # Verifies the original native fixture before reading its outputs.
    native_blocks=native.blocks()
    input_header,input_rows=native_blocks[0]
    setpoints=np.array([native.number(r[input_header.index('Temperature: heating [°C]')]) for r in input_rows])
    cases=[]
    for label,(header,rows) in zip(['actual','reference'],native_blocks[1:]):
        saved=audited(AUDIT/'energie-original-final'/('capacitive_coupled-'+label+'-result.json.gz'))
        result=json.loads(gzip.decompress(saved.read_bytes()))
        series=result['thermal']['hourly']
        ours=np.array([h['zones']['RD']['power_w'] for h in series])
        values=lambda title:np.array([native.number(r[header.index(title)]) for r in rows])
        expected=values('Energy need for heating [Wh]')
        delta=ours-expected
        total_square=float(np.sum(delta**2))
        assert len(series)==8760
        masks=dict(both_heating=(ours>1e-3)&(expected>1e-3),
            both_off=(ours<=1e-3)&(expected<=1e-3),
            ours_only=(ours>1e-3)&(expected<=1e-3),
            native_only=(ours<=1e-3)&(expected>1e-3))
        groups={name:dict(hours=int(mask.sum()),net_error_kwh=float(delta[mask].sum()/1000),
            absolute_error_kwh=float(np.abs(delta[mask]).sum()/1000),
            squared_error_percent=float(np.sum(delta[mask]**2)/total_square*100)) for name,mask in masks.items()}
        precision=np.abs(delta)<=.0005
        states_differ=masks['ours_only']|masks['native_only']
        top=[]
        for i in np.argsort(abs(delta))[-10:][::-1]:
            i=int(i)
            top.append(dict(hour_index=i,hour_number=i+1,day_number=i//24+1,hour_ending=i%24+1,
                difference_w=float(delta[i]),our_power_w=float(ours[i]),native_power_w=float(expected[i]),
                our_operative_c=series[i]['zones']['RD']['operative_temperature_c'],
                native_operative_c=float(values('Internal operative temperature [C]')[i]),
                heating_setpoint_c=float(setpoints[i])))
        lag={str(k):float(np.sqrt(np.mean((ours-np.roll(expected,k))**2))) for k in [-2,-1,0,1,2]}
        cases.append(dict(case=label,annual_net_error_kwh=float(delta.sum()/1000),
            annual_positive_error_kwh=float(delta[delta>0].sum()/1000),
            annual_negative_error_kwh=float(delta[delta<0].sum()/1000),
            sum_absolute_hourly_error_kwh=float(np.abs(delta).sum()/1000),
            matching_printed_precision_hours=int(precision.sum()),
            matching_precision_while_heating_hours=int((precision & ~masks['both_off']).sum()),
            exact_matches_are_zero_loads=bool(np.all(masks['both_off'][precision])),
            heating_state_disagreement_hours=int(states_differ.sum()),
            state_disagreement_squared_error_percent=float(np.sum(delta[states_differ]**2)/total_square*100),
            above_500w=dict(hours=int((abs(delta)>500).sum()),
                squared_error_percent=float(np.sum(delta[abs(delta)>500]**2)/total_square*100)),
            group_stats=groups,lag_test_rms_w=lag,lag_shift_is_not_a_model_correction=True,
            setpoint_changes=int((setpoints[1:]!=setpoints[:-1]).sum()),
            top_hours=top,
            conclusion='Largest errors are concentrated in differing thermal states and on/off hours; controller, heat storage, gains and boundary differences remain confounded.',
            root_cause_proven=False))

    vendor_receipt=read(audited(AUDIT/'vendor-comparison/verification.json'))
    for path,digest in vendor_receipt['source_sha256'].items():
        if sha(ROOT/path)!=digest:raise ValueError('Vendor source changed: '+path)
        consumed[path]=digest
    forecast=read(DEK/'no-solar-zero-leak-prospective.json')
    # Independently recorded physical source allocations; these are not inferred.
    hp=dek.form('heatpump');boiler=dek.form('boiler')
    allocation=[r for r in hp if r['text'].strip()=='' and len(r['fields'])==2][-1]
    share,backup_share=[dek.number(f['value'])/100 for f in allocation['fields']]
    efficiency=dek.field(boiler,'Výsledná sezónní účinnost tepelného zdroje po zahrnutí činitele regulace')/100
    cop=dek.field(hp,'Výsledný sezónní topný faktor tepelného čerpadla po zahrnutí činitele regulace pro vytápění')
    assert math.isclose(share+backup_share,1)
    q=np.array([math.fsum(r[k] for k in ['heating_need_kwh','emission_loss_kwh','distribution_loss_kwh']) for r in forecast['prediction']])
    predictions=q*(share/cop+backup_share/efficiency)
    assert max(abs(predictions-np.array([r['heating_electricity_kwh'] for r in forecast['prediction']])))<1e-9
    variants=[];texts=[]
    for stem in ['no-solar-zero-leak','no-solar-zero-leak-exact-cop']:
        text=(DEK/(stem+'-actual.txt')).read_text();texts.append(text)
        target=[dek.number(v) for v in dek.protocol_row(text,'QH,el (kWh)')]
        candidates=[]
        for qi,y in zip(q,target):
            if not qi:
                assert y==0
                continue
            a=qi*share;b=qi*backup_share/efficiency
            candidates.append((a/(y+.5-b),a/(y-.5-b)))
        annual_literals=[line.split('\t')[-1] for line in text.splitlines() if line.startswith('QH,el (kWh)\t') and len(line.split('\t'))==14]
        assert len(set(annual_literals))==1
        annual=dek.number(annual_literals[0]);a=float(q.sum())*share;b=float(q.sum())*backup_share/efficiency
        candidates.append((a/(annual+.5-b),a/(annual-.5-b)))
        lo=max(v[0] for v in candidates);hi=min(v[1] for v in candidates)
        assert lo<hi
        variants.append(dict(variant='B' if 'exact' in stem else 'A',printed_annual_electricity_kwh=annual,
            diagnostic_implied_cop_interval=dict(lower=lo,upper=hi),
            displayed_2_91_is_compatible=bool(lo<=cop<=hi),
            compatible_with_two_decimal_display_2_91=bool(max(lo,2.905)<min(hi,2.915)),
            this_is_not_an_observed_native_cop=True,used_as_production_input=False))
    upstream=['QT,H (kWh)','QV,H (kWh)','QT+V,H (kWh)','ΣQH,int (kWh)','γH,I (-)','ηH,gn,I (-)',
              'QH,nd (kWh)','ΔQH,em (kWh)','ΔQH,dis+st (kWh)','ΣQH (kWh)']
    upstream_changes=[dict(metric=label,month=i+1,before=a,after=b) for label in upstream
        for i,(a,b) in enumerate(zip(dek.protocol_row(texts[0],label),dek.protocol_row(texts[1],label))) if a!=b]
    assert not upstream_changes

    normative=read(audited(AUDIT/'current-normative-final/report.json'))['hourly_verification_suite']
    iso=[]
    for case in normative['cases']:
        diag=case['discrepancy_diagnosis']
        iso.append(dict(case=case['id'],comparisons=len(case['comparisons']),
            failed_with_relevant_source_comment=diag['failed_with_source_comment'],
            failed_without_relevant_source_comment=diag['failed_without_source_comment'],
            comment_is_not_proof_of_each_error=True))
    assert sum(r['failed_with_relevant_source_comment']+r['failed_without_relevant_source_comment'] for r in iso)==315
    result=dict(created=datetime.now(timezone.utc).isoformat(),energy=cases,
        deksoft=dict(upstream_monthly_cells_compared=120,upstream_changes=upstream_changes,
            original_declared_cop=cop,source_heat_shares=[share,backup_share],backup_efficiency=efficiency,
            variants=variants,localized_to_heat_to_electricity_conversion=True,
            hidden_precision_versus_stale_derived_state_not_distinguished=True,
            inverse_witness_is_not_source_data_and_never_enters_engine=True),
        iso=dict(cases=iso,source_comment_url=COMMENT_URL,
            source_comment_rechecked_on='2026-10-22',relevant_comments=[28,29,31],
            covers_case_900_copied_targets_and_light_cases_mass_distribution=True,
            formal_corrigendum=False,original_targets_unchanged=True),
        prior_sky_input_bug=dict(status='previously_proven_and_corrected',
            cause='Explicit native sky-view factor 0 was replaced by the default 0.5 in the comparison mapping.',
            not_a_new_production_fix=True),
        unresolved_energy=dict(candidates=['Layer-to-node heat capacity and thermal history',
            'Heating/free-float control coupling','Attic coupling','Ground monthly boundaries and solar gains'],
            observations_do_not_identify_a_unique_cause=True,
            resolution='Use a native controlled copy, identical audited inputs and intermediate temperatures; vary one physical branch at a time and compare all hours before changing production methods.'),
        consumed_source_sha256=consumed,production_code_changed=False,
        previous_sealed_audit_modified=False,can_issue=False)
    assert all(sha(ROOT/path)==digest for path,digest in consumed.items())
    (output/'diagnosis.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    e=lambda x:html.escape(str(x))
    parts=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Příčiny rozdílů PENB</title><style>body{font:16px/1.6 system-ui;color:#203b35;max-width:1080px;margin:32px auto;padding:20px;background:#f8faf7}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:12px;border-bottom:1px solid #ccd7d0}aside{background:#fff0cf;padding:20px}h2{margin-top:34px}</style><h1>Čím jsou způsobené rozdíly PENB</h1><aside>Část příčin je doložená, zbývající hodinové rozdíly zatím nemají jednoznačně prokázanou příčinu; tento rozbor nemění engine ani přejímací cíle.</aside><h2>1. Energie: shoda ročního součtu skrývá hodinové rozdíly</h2><table><tr><th>Budova</th><th>Roční rozdíl</th><th>Součet absolutních hodinových odchylek</th><th>Rozdílný stav vytápění</th><th>Přesná shoda při zapnutém vytápění</th></tr>']
    for r in cases:parts.append('<tr><td>'+e(r['case'])+'</td><td>'+e(round(r['annual_net_error_kwh'],3))+' kWh</td><td>'+e(round(r['sum_absolute_hourly_error_kwh'],3))+' kWh</td><td>'+e(r['heating_state_disagreement_hours'])+' hodin</td><td>'+e(r['matching_precision_while_heating_hours'])+' hodin</td></tr>')
    parts.append('</table><p>Všech 4932 shodných hodin skutečné budovy i 3808 hodin reference jsou hodiny s nulovou potřebou vytápění; nejde o shodu dynamického výkonu během topení. U skutečné budovy tvoří pouhých 21 odchylek větších než 500 W přibližně polovinu součtu čtverců hodinových chyb. V nejhorší hodině náš model dodává 1231 W a Energie ještě netopí; v jiné náš model netopí a Energie dodává 996 W.</p><p><b>Co je doložené:</b> zásadní rozdíly se projevují v tepelném průběhu a při přechodu do vytápění; požadovaná teplota je přitom stále 20 °C a prostý posun celé řady o hodinu výsledek výrazně zhorší.</p><p><b>Co není doložené:</b> samotný algoritmus regulace nemusí být chybný, protože k odlišnému okamžiku sepnutí může vést i jiná akumulace tepla, zisky, vazba půdy nebo zeminy.</p><p><b>Řešení:</b> porovnat mezivýsledky teplot a toků a provést řízené nativní testy jedné větve při zachování shodného zadání.</p><h2>2. DEKsoft: lokalizováno na převod tepla na elektřinu</h2><p>V obou kontrolovaných bězích je všech 120 tištěných měsíčních hodnot prostupu, větrání, zisků, využitelnosti, potřeby tepla a tepelných ztrát shodných; liší se elektřina pro zdroj.</p><table><tr><th>Varianta</th><th>Roční elektřina DEKsoft</th><th>Zpětně slučitelný interval COP</th><th>COP přesně 2,91 slučitelné?</th></tr>')
    for r in variants:parts.append('<tr><td>'+e(r['variant'])+'</td><td>'+e(r['printed_annual_electricity_kwh'])+' kWh</td><td>'+e(round(r['diagnostic_implied_cop_interval']['lower'],6))+' až '+e(round(r['diagnostic_implied_cop_interval']['upper'],6))+'</td><td>'+('ano' if r['displayed_2_91_is_compatible'] else 'ne')+'</td></tr>')
    parts.append('</table><p>Intervaly používají původní podíly zdrojů 96/4 %, účinnost zálohy 0,99 a přesnost vytištěných měsíčních i ročních hodnot. První varianta je slučitelná se skrytou hodnotou kolem 2,905, která se může zobrazovat jako 2,91; druhá je slučitelná s výslovně zadaným 2,91. Zpětná slučitelnost není odečtená nativní hodnota ani důkaz skryté přesnosti a žádné takto dopočtené COP se nepoužije v produkčním výpočtu.</p><p><b>Řešení:</b> v kontrolované kopii ověřit uloženou přesnou hodnotu a obnovu odvozených polí; do té doby uchovat obě varianty.</p><h2>3. Šest ISO zkoušek: část problémů je i ve zdrojových tabulkách</h2><p>EPB Center v komentáři 31 uvádí, že cíle lehkých případů vycházely ze staršího rozložení kapacity; komentář 28 upozorňuje na chybně zkopírované sloupce případu 900. Dokument sám výslovně není formální opravou normy.</p><p><a href="'+e(COMMENT_URL)+'">Primární zdroj EPB Center, připomínky 28–31 a upozornění na jejich neformální status</a></p><table><tr><th>Případ</th><th>Neshody s relevantním komentářem zdroje</th><th>Neshody bez tohoto vysvětlení</th></tr>')
    for r in iso:parts.append('<tr><td>'+e(r['case'])+'</td><td>'+e(r['failed_with_relevant_source_comment'])+'</td><td>'+e(r['failed_without_relevant_source_comment'])+'</td></tr>')
    parts.append('</table><p>Celkem 191 neshod spadá do oblastí s relevantním komentářem a 124 takové vysvětlení nemá; komentář neprokazuje příčinu jednotlivých 191 odchylek ani správnost našeho výpočtu.</p><p><b>Řešení:</b> zachovat původní cíle, ověřit současné rovnice na nezávislém případu a požadovat doložený výklad nebo formální opravu tabulek.</p><h2>4. Již prokázaná a opravená příčina původního rozdílu</h2><p>Při převodu zadání Energie se výslovně zadaný nulový faktor výhledu na oblohu nahrazoval výchozí hodnotou 0,5, což vytvářelo dodatečné sálavé ztráty; tato chyba už byla opravena a není vysvětlením všech současných zbytkových odchylek.</p><h2>5. Referenční zemina DEKsoftu</h2><p>Varianta s měsíčním minimem 5 °C vysvětluje rozdíl vůči fyzické roční hranici ve 24 hodnotách, její použitelnost pro dané české zadání však není normově potvrzená.</p><p><b>Řešení:</b> doložit správnou okrajovou podmínku a použít ji stejně v obou programech bez volby podle výsledku.</p><p>Žádný původní zapečetěný audit, parametr enginu, cíl ani tolerance se tímto rozborem nemění.</p></html>')
    document=''.join(parts)
    (output/'diagnosis.html').write_text(document)
    (ROOT/'web/verification/penb-difference-diagnosis-2026-10-22.html').write_text(document)
    manifest={str(p.relative_to(output)):sha(p) for p in output.iterdir() if p.is_file()}
    (output/'manifest.json').write_text(json.dumps(dict(files=manifest,source_files=consumed,
        script_sha256=sha(Path(__file__)),production_code_changed=False),ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(energy=[{k:r[k] for k in ['case','annual_net_error_kwh','sum_absolute_hourly_error_kwh','heating_state_disagreement_hours','matching_precision_while_heating_hours']} for r in cases],
        deksoft_cop_variants=variants,iso_explanation_not_proven_for_all_315=True,can_issue=False)))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();run(args.output.resolve())
