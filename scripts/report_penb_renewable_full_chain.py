"""Current independent building/references -> M6 -> preview and comparison.

Native outputs are observations only. No native output enters the thermal
solver or the seasonal source calculation. A failed parity check stays failed.
"""
from pathlib import Path
import argparse,csv,gzip,hashlib,html,json,math,re,shutil,sys
from zipfile import ZipFile,ZIP_DEFLATED
import openpyxl

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
A=ROOT/'artifacts/penb-renewable-full-chain-2026-11-12'
N=ROOT/'artifacts/penb-renewable-deksoft-2026-11-12'
W=ROOT/'web/verification/penb-renewable-full-chain-2026-11-12'
CASES=['PV_TV','PV_BAT_TV','PV_CHP_TV','PV_CHP_BAT_TV']
IDS=dict(zip(CASES,[1013287,1013290,1013285,1013282]))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(gzip.decompress(p.read_bytes())if p.suffix=='.gz'else p.read_bytes())
def save(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def wb(p):
    book=openpyxl.load_workbook(p,read_only=True,data_only=True);answer={}
    for sheet in book:
        rows=list(sheet.values);assert len(rows[3:])==8760
        assert [r[0]for r in rows[3:]]==list(range(1,8761))
        answer[sheet.title]={k:[float(r[j])/(1000 if rows[2][j]=='W'else 1)if type(r[j])in(int,float)else r[j]for r in rows[3:]]
            for j,k in enumerate(rows[1])if j}
    book.close();return answer
def metric(own,native,*,arithmetic=False):
    assert len(own)==len(native)==8760
    delta=[a-b for a,b in zip(own,native)]
    total=math.fsum(native)
    return dict(own_kwh=math.fsum(own),native_kwh=total,difference_kwh=math.fsum(delta),
        difference_percent=100*math.fsum(delta)/total if total else None,
        maximum_hour_difference_kwh=max(map(abs,delta)),
        rms_hour_difference_kwh=math.sqrt(math.fsum(v*v for v in delta)/8760),
        first_difference_hour=next((i for i,v in enumerate(delta,1)if abs(v)>1e-7),None),
        arithmetic_port_parity=(max(map(abs,delta))<=1e-7 and abs(math.fsum(delta))<=.001)if arithmetic else None,
        previous_engineering_3kWh_target_met=abs(math.fsum(delta))<=3.,
        previous_engineering_target_is_not_a_CSN_tolerance=True)


def compare():
    from backend import penb_renewable_project as project,penb_protocol_acceptance as protocol
    report=dict(schema='independent-four-renewable-building-full-chain-1',cases={},
        scope='Independent own geometry/profiles/thermal/reference/system/M6/B/C/D/G calculation; native outputs only compared after own run.',
        native_version='ENERGETIKA 8.1.4',native_outputs=IDS,
        user_closed_modules=[3,4],whole_PENB_accepted=False,can_issue=False)
    for case in CASES:
        r=load(A/case/'calculated.json.gz');cfg=load(A/case/'configuration.json.gz')
        native=wb(N/(case+'.xlsx'));actual=r['cases']['actual'];systems=actual['systems']
        assert project.validate_output(systems)
        table=protocol.energy_tables(r)
        assert math.isclose(table['B']['total_mwh']*1000,systems['annual_delivered_kwh'],abs_tol=1e-8)
        assert math.isclose(table['C']['net_total_mwh']*1000,systems['annual_nonrenewable_primary_kwh'],abs_tol=1e-8)
        for key in ['reference','reference_requirement']:
            ref=r['cases'][key]['systems']
            assert 'renewable_dispatch'not in ref and ref['export_credit_kwh']==0
        observations={}
        for role,key in [('actual','actual'),('classification','reference'),('requirement','reference_requirement')]:
            nd=native if role=='actual'else wb(A/'native'/(case+'-'+role+'.xlsx'))
            current=r['cases'][key];s=current['systems'];z=nd['Z1']
            data={
                'heating_need':metric([h['zones']['Z1']['power_w']/1000 for h in current['thermal']['hourly']],z['Phi_HC_ld_un_ztc_t']),
                'lighting':metric([h['lighting_kwh']for h in s['hourly']],nd['Z1-L1']['Qel_item'],arithmetic=True),
            }
            if role=='actual':
                data['DHW_PV_heat']=metric([h['producers']['PV']['electricity_to_heat_output_kwh']for h in systems['renewable_dispatch']['physical']['hourly']],nd['TVsys1']['QH_use_FVE-1'],arithmetic=True)
                source=nd['KVET1'if'CHP'in case else'K1']
                ownfuel=(next(p['fuel_input_lhv_kwh']for p in systems['renewable_dispatch']['input']['producers']if p['id']=='CHP')
                    if'CHP'in case else[0.]*8760)
                # Ordinary boiler input comes from the actual current matrix;
                # CHP fuel is the physical producer port before exclusion.
                if'CHP'not in case:
                    ports=systems['renewable_source_ports']['before_PV_carrier_end_uses_kwh']['gas']
                    ownfuel=[math.fsum(a[i]for a in ports.values())for i in range(8760)]
                data['source_fuel']=metric(ownfuel,[a+b for a,b in zip(source['Q_H_gen'],source['Q_W_gen'])])
                for ident,nkey in [('PV','FVE-1')]+([('CHP','KVET-1')]if'CHP'in case else[]):
                    rows=[h['producers'][ident]for h in systems['renewable_dispatch']['physical']['hourly']]
                    data[ident+'_export_surplus']=metric([h['export_kwh']for h in rows],nd[nkey]['Qel_exp'])
                    data[ident+'_credited_export']=metric(systems['renewable_dispatch']['credited_export_by_producer_kwh'][ident],nd[nkey]['Qel_exp_calc'])
            else:
                source=nd['KVET1'if'KVET1'in nd else'K1']
                data['DHW_total_including_auxiliary']=dict(own_kwh=s['end_uses']['dhw'],
                    native_generator_fuel_kwh=math.fsum(source['Q_W_gen']),
                    own_separately_accounted_auxiliary_kwh=s['auxiliary_by_end_use_kwh']['dhw'],
                    source_note='Hourly source export excludes the TV pump; total service demand is not compared to the bare fuel port.')
            observations[role]=data
            with (A/case/(role+'-hourly.csv')).open('w')as f:
                writer=csv.writer(f);writer.writerow(['hour','heating_need_own_kWh','heating_need_DEK_kWh','lighting_own_kWh','lighting_DEK_kWh'])
                for i,h in enumerate(current['thermal']['hourly']):writer.writerow([i+1,h['zones']['Z1']['power_w']/1000,z['Phi_HC_ld_un_ztc_t'][i],s['hourly'][i]['lighting_kwh'],nd['Z1-L1']['Qel_item'][i]])
        f=native['FVE-1'];sources=[f]+([native['KVET-1']]if'CHP'in case else[])
        src=native['KVET1'if'CHP'in case else'K1']
        fuel=[a+b for a,b in zip(src['Q_H_gen'],src['Q_W_gen'])]
        native_primary=[fuel[i]+2.1*(f['Q_SUM_el'][i]-math.fsum(s['Qel_in'][i]for s in sources)-math.fsum(s['Qel_exp_calc'][i]for s in sources))for i in range(8760)]
        final_primary=metric([h['nonrenewable_primary_kwh']for h in systems['hourly']],native_primary)
        # The native intermediate Q_SUM is BEFORE the CHP electricity
        # allocation; it is not substituted for PENB table B.
        native_B=[fuel[i]+f['Q_SUM_el'][i]-math.fsum(s['Qel_in'][i]for s in sources)
            +native['TVsys1']['QH_use_FVE-1'][i]+f['Qel_in'][i]for i in range(8760)]
        delivered=metric([h['delivered_kwh']for h in systems['hourly']],native_B)
        law_cap=[];remaining_errors=[]
        for i in range(8760):
            remaining=2*f['Q_SUM'][i]
            for source in ([native['KVET-1']]if'CHP'in case else[])+[f]:
                predicted=min(source['Qel_exp'][i],max(0.,remaining));remaining-=predicted
                remaining_errors.append(abs(predicted-source['Qel_exp_calc'][i]))
        report['cases'][case]=dict(native_output_id=IDS[case],hourly=observations,
            native_optional_cap_rule_max_error_kwh=max(remaining_errors),
            actual_final_B=delivered,actual_final_C=final_primary,
            native_primary_from_hourly_sources_kwh=math.fsum(native_primary),
            own_reference_indicators=r['reference_primary_by_purpose'],
            own_B_C_D_tables=table,
            M6_arithmetic_passed=True,actual_and_two_references_calculated=True,
            references_do_not_inherit_actual_generation=True,
            full_native_numeric_parity=all(x['previous_engineering_3kWh_target_met']for x in [delivered,final_primary]+[observations[p]['heating_need']for p in observations]),
            full_PENB_release=False,
            own_configuration_sha256=sha(A/case/'configuration.json.gz'),
            own_calculation_sha256=sha(A/case/'calculated.json.gz'),
            native_files_sha256={str(p.relative_to(ROOT)):sha(p)for p in [N/(case+'.xlsx'),A/'native'/(case+'-classification.xlsx'),A/'native'/(case+'-requirement.xlsx'),A/'native'/(case+'-PENB.pdf')]})
    before=load(A/'plan.json')['source_sha256'];now={k:sha(ROOT/k)for k in before}
    assert all(before[k]==now[k]for k in before if k not in['backend/penb_renewable_dispatch.py','backend/penb_renewable_project.py','backend/penb_assessment_pdf.py'])
    report.update(status='four_independent_full_chains_executed_numeric_differences_remain',
        independent_thermal_not_native_result_replay=True,
        source_sha256=now,closed_modules_3_and_4_unchanged=True,
        outstanding=[
            'Samostatný tepelný výpočet se liší o20,36kWh/rok v hodnocené budově a19,57kWh/rok v obou referencích; uzavřené M3/M4 zůstaly beze změny a přesná příčina této malé odchylky nebyla prokázána.',
            'Dodaná energie kogenerace má odlišnou účetní konvenci: náš existující postup rozděluje vstupní palivo a zachovává hrubou elektrickou službu, zatímco nativní B používá celé palivo a elektřinu jako vedlejší produkt; tyto tabulky nelze označit za shodné.',
            'Čtyři syntetické kontrolní vstupy nemají vlastní nové posouzení alternativ a soubor doporučených opatření H, úplný zdrojový původ všech změněných faktů ani všechny jmenovité údaje G; proto vznikají označené pracovní náhledy, nikoli vydatelné PENB.'],
        export_setting=dict(native_selected='ANO - double gross step demand limit',own_selected='declared_double_gross_step_demand',
            currently_statutory_default=False,physical_grid_not_clipped=True,
            current_law='https://www.zakonyprolidi.cz/cs/2020-264#p5',
            interpretation='Explicit conservative optional benefit waiver, separate from the current general electricity-export rule.'),
        source_facts_review_complete=False)
    save(A/'comparison.json',report)
    print(json.dumps({c:{'B':r['actual_final_B']['difference_kwh'],'C':r['actual_final_C']['difference_kwh'],'full_parity':r['full_native_numeric_parity']}for c,r in report['cases'].items()},ensure_ascii=False),flush=True)


def documents():
    from backend.penb_assessment_models import Assessment
    from backend import penb_document,penb_document_contract,penb_assessment_pdf
    receipt={}
    out=ROOT/'output/pdf/penb-renewable-full-chain-2026-11-12';out.mkdir(exist_ok=True,parents=True)
    for case in CASES:
        r=load(A/case/'calculated.json.gz');cfg=Assessment.model_validate(load(A/case/'configuration.json.gz'))
        r.update(project_name='SYNTETICKÝ SROVNÁVACÍ MODEL / '+case,project_id='REN-TEST-'+case,
            revision=6,created='2026-11-12T10:06:02+01:00',configuration=cfg.model_dump(mode='json'))
        r['protocol']=penb_document.prepare(r,cfg)
        contract=penb_document_contract.evaluate(r,cfg)
        save(A/case/'document-contract.json',contract)
        save(A/case/'protocol-data.json',r['protocol'])
        path=out/(case+'-pracovni-PENB.pdf')
        penb_assessment_pdf.create_client_pdf(path,r,configuration=cfg,preview=True)
        check=penb_assessment_pdf.verify_client_pdf(path,r,cfg)
        save(A/case/'pdf-check.json',check)
        receipt[case]=dict(path=str(path.relative_to(ROOT)),sha256=sha(path),preview=True,
            complete_unsigned_PENB_released=False,fields_complete=contract['fields_complete'],
            blockers=contract['blockers'],PDF_check=check)
    save(A/'document-output.json',receipt)
    print(json.dumps({k:dict(path=v['path'],fields_complete=v['fields_complete'])for k,v in receipt.items()},ensure_ascii=False))


def publish():
    import xml.etree.ElementTree as ET
    report=load(A/'comparison.json');documents=load(A/'document-output.json')
    tests={}
    for name in ['targeted.xml','accounting-targeted.xml']:
        rows=ET.parse(A/name).getroot().findall('.//testcase')
        tests[name]=dict(count=len(rows),failed=sum(bool(x.findall('failure')or x.findall('error'))for x in rows),
            source_note='First suite precedes additive optional export limit; focused accounting suite verifies that later change.'if name=='targeted.xml'else'Current optional accounting selection and unchanged default formula, plus discharge regression.')
        assert not tests[name]['failed']
    report.update(test_suites=tests,documents=documents)
    save(A/'verification.json',report);W.mkdir(exist_ok=True,parents=True)
    for name in ['comparison.json','verification.json','document-output.json','input-audit.json']:
        shutil.copy2(A/name,W/name)
    number=lambda n:f'{n:,.2f}'.replace(',',' ').replace('.',',')
    rows='';links=''
    for case,record in report['cases'].items():
        native=record['native_primary_from_hourly_sources_kwh'];own=record['actual_final_C']['own_kwh']
        rows+=f'<tr><td>{case}</td><td>{number(own)}</td><td>{number(native)}</td><td>{number(own-native)}</td><td>{number(record["actual_final_B"]["difference_kwh"])}</td></tr>'
        shutil.copy2(ROOT/documents[case]['path'],W/(case+'-pracovni-PENB.pdf'))
        for role in ['actual','classification','requirement']:shutil.copy2(A/case/(role+'-hourly.csv'),W/(case+'-'+role+'-hourly.csv'))
        shutil.copy2(A/'native'/(case+'-PENB.pdf'),W/(case+'-DEKSOFT-PENB.pdf'))
        links+=f'<li>{case}: <a href="{case}-pracovni-PENB.pdf">náš pracovní PENB</a> · <a href="{case}-DEKSOFT-PENB.pdf">DEKSOFT</a> · '+ ' · '.join(f'<a href="{case}-{r}-hourly.csv">{l}</a>'for r,l in [('actual','hodnocená'),('classification','klasifikační reference'),('requirement','požadavková reference')])+'</li>'
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Čtyři kombinace FVE - celý průchod</title><style>body{font:16px system-ui;line-height:1.5;color:#19363d;max-width:1140px;padding:30px;margin:auto}h1{font-size:30px}.box{padding:20px;border-left:5px solid #c08620;background:#fff2d9}.ok{padding:16px;background:#e6f3ee}table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:12px;border-bottom:1px solid #ccdadd;text-align:right}td:first-child,th:first-child{text-align:left}li{margin:12px 0}a{color:#066a78}small{color:#50666c}</style>
<h1>FVE, baterie, kogenerace a TV: celý průchod</h1><p>12. listopadu 2026 · nezávislý výpočet hodnocené budovy a obou referencí · DEKSOFT ENERGETIKA 8.1.4</p>
<div class="box"><strong>4 ze 4 výpočtových průchodů dokončeny; úplná číselná přejímka PENB neprošla.</strong><br>Máme vlastní hodinové potřeby, obě reference, společnou knihu M6 a čtyři pracovní náhledy PENB; zjištěné rozdíly zůstávají uvedené a nepřeznačují se na shodu.</div>
<h2>Konečná neobnovitelná primární energie C</h2><p>Hodnoty jsou kWh/rok; B označuje celkovou dodanou energii. Údaje DEKSOFTu jsou rekonstruované z jeho hodinových nosičových portů a vybraného započitatelného exportu, ne z převzatých zaokrouhlených tříd.</p><table><tr><th>Kombinace</th><th>Náš C</th><th>DEKSOFT C</th><th>Rozdíl C</th><th>Rozdíl B</th></tr>'''+rows+'''</table>
<h2>Co je nyní skutečně ověřeno</h2><div class="ok">Každá kombinace běžela přes hlavní roční výpočet ze společné geometrie10×8×2,7m, MPO klimatu, profiluObyt2, venkovní podlahy, nulové infiltrace, přirozeného větrání64,8m³/h a výšky300m. Obě reference byly vypočteny samostatně a nepřevzaly skutečnou FVE, KVET ani baterie. B/C/D souhlasí s vlastní hodinovou, měsíční a roční knihou M6.</div>
<p>Osvětlení a přímé teplo FVE pro TV souhlasí po8760hodinách. Skutečné palivo kogenerace je odvozené z našich současných potřeb a deklarovaných sezonních účinností60/30%; nebere se z výsledku DEKSOFTu ani ze staršího výrobkového regulátoru s minimálním výkonem5W.</p>
<h2>Konkrétní opravy v tomto běhu</h2><ul><li>Odstraněno záměnné starší zadání se suterénem, mechanickým větráním, n50=1 a neznámou výškou; nebyly změněny uzavřené algoritmy M3/M4.</li><li>Opraven nepatrně záporný zůstatek po úplném vybití baterie, který v další hodině blokoval nosičovou knihu.</li><li>Oddělena bilance jen hodnocených služeb PENB od fyzické simulace nehodnocených spotřebičů; jejich normové tepelné zisky zůstaly zachované.</li><li>Výslovně přidána dobrovolná konzervativní volba omezení exportního benefitu jako v uložených kopiích DEKSOFTu: společný limit2×hrubá potřeba v každé hodině, čerpaný v pořadíKVET/FVE; fyzický přetok se neomezuje. Jde o volbu srovnávacího zadání, nikoli nový výchozí požadavek platné vyhlášky.</li></ul>
<h2>Co přejímku nepustilo</h2><ol>'''+''.join('<li>'+html.escape(x)+'</li>'for x in report['outstanding'])+'''</ol>
<p>Referenční osvětlení je458,1367kWh/rok a hodnocené333,8906kWh/rok v obou nástrojích. Tepelná potřeba je u nás8779,0506 oproti8799,4130kWh/rok; obě reference5447,6420 oproti5467,2137kWh/rok. Menší číselná odchylka se nezamlčuje ani neoznačuje za toleranci ČSN.</p>
<h2>Dokumenty a hodinová evidence</h2><ul>'''+links+'''</ul><p>Naše PDF mají viditelné označení pracovního náhledu a prázdný podpis; nesmějí být vydány jako potvrzené PENB.</p><p><a href="verification.json">Podrobný ověřovací protokol</a> · <a href="input-audit.json">Původ a sjednocení vstupů</a> · <a href="penb-mapa-modulu-a-predani-dat.pdf">Aktualizovaná mapa</a></p><p><small>Metody: ČSN EN ISO52016-1, ČSN EN15193-1+A1, zdrojová pravidla ČSN EN15316 a účtování ČSN EN ISO52000-1; rozsah přejímky a otisky použitých implementací jsou výše uvedené, neprohlašuje se tím obecná normová certifikace. <a href="https://www.zakonyprolidi.cz/cs/2020-264#p5">Aktuální vyhláška §5</a> odděluje zohlednění exportu od volitelného omezení zvoleného v testu.</small></p></html>'''
    (W/'index.html').write_text(page)
    print(json.dumps(dict(report=str(W/'index.html'),full_PENB_accepted=False,own_previews=4),ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['compare','documents','publish']);a=p.parse_args();globals()[a.stage]()
