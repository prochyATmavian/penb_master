"""Complete unsigned monthly A–K protocol; presentation only, no simulation."""
from io import BytesIO
import math
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate,Paragraph,Table,TableStyle,PageBreak,Spacer
from .penb_assessment_pdf import ClientGraphic,_monthly_client_graphic,USES,ENERGY,GENERATORS
from .penb_monthly_document import require_complete


def number(value,digits=3):
    if value is None:return '—'
    return f'{value:,.{digits}f}'.replace(',',' ').replace('.',',')


def create(package):
    require_complete(package)
    p=package['protocol'];old=package['calculation']['protocol_data']
    for name, candidates in [
        ('Rebuild', [Path('/System/Library/Fonts/Supplemental/Arial.ttf'), Path('C:/Windows/Fonts/arial.ttf'), Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')]),
        ('RebuildBold', [Path('/System/Library/Fonts/Supplemental/Arial Bold.ttf'), Path('C:/Windows/Fonts/arialbd.ttf'), Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')]),
    ]:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, next((str(p) for p in candidates if p.is_file()), str(candidates[0]))))
    buf=BytesIO();doc=SimpleDocTemplate(buf,pagesize=A4,leftMargin=40,rightMargin=40,topMargin=35,bottomMargin=35,
        title='Průkaz energetické náročnosti budovy — nepodepsaný podklad',author='RE:BUILD')
    base=ParagraphStyle('monthly-complete-body',fontName='Rebuild',fontSize=8,leading=11,spaceAfter=6)
    title=ParagraphStyle('monthly-complete-title',parent=base,fontName='RebuildBold',fontSize=14,leading=18,spaceAfter=12)
    sub=ParagraphStyle('monthly-complete-sub',parent=base,fontName='RebuildBold',fontSize=10,leading=13,spaceBefore=9,keepWithNext=True)
    text=lambda v,style=base:Paragraph(escape(str(v)).replace('\n','<br/>'),style)
    story=[];w=doc.width
    def table(rows,weights=None):
        weights=weights or [1.]*len(rows[0]);widths=[w*f/sum(weights)for f in weights]
        t=Table([[text(c)for c in row]for row in rows],colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e4eeeb')),
            ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f4f7f6')]),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5),
            ('LINEBELOW',(0,0),(-1,0),.3,colors.HexColor('#93aaa2'))]))
        story.append(t);story.append(Spacer(1,8))
    def section(letter):
        story.append(PageBreak());story.append(text(letter+' · '+p['sections'][letter]['title'].upper(),title))
    graphic=_monthly_client_graphic(old)
    graphic['presentation']['formal']['monthly_working_preview']=False
    story.append(ClientGraphic(graphic,w,preview=False))
    section('A');identity=p['identification']['formal_identity']
    story.append(text('Výpočetní krok: měsíční. Vyhláška č.264/2020 Sb. v účinném znění; protokol a grafické znázornění podle přílohy4.'))
    fields=[('Obec','municipality'),('Část obce','municipality_part'),('Ulice','street'),('Číslo domu','house_number'),
        ('PSČ','postal_code'),('Katastrální území','cadastral_territory'),('Převažující užívání','predominant_use'),('Výstavba / změna','construction_period')]
    table([['Identifikační údaj','Hodnota'],*[(label,identity[key]or'—')for label,key in fields],
        ['Parcelní čísla',', '.join(identity['parcel_numbers'])],
        ['Památková ochrana budovy / území',('Ano'if identity['building_heritage_protected']else'Ne')+' / '+('Ano'if identity['territory_heritage_protected']else'Ne')],
        ['Vnější objem',number(identity['external_conditioned_volume_m3'])+' m³'],
        ['Energeticky vztažná plocha',number(p['energy_reference_area_m2'])+' m²']], [1,2])
    story.append(text(identity['building_description']))
    table([['Zóna','Název a typické užívání','EVP [m²]'],*[
        [zid,p['supplement']['zone_names'][zid]+'\n'+p['supplement']['profile_descriptions'][zid],number(area)]
        for zid,area in identity['zone_reference_areas_m2'].items()]], [1,5,1])
    for letter,key in [('B','annual_delivered_by_carrier_and_use_kwh'),('C','annual_primary_by_carrier_and_use_kwh')]:
        section(letter)
        rows=[['Energonošitel','Účel užití','Energie [MWh/rok]','Podíl [%]']]
        total=sum(v for services in old[key].values()for v in services.values())
        for carrier,services in old[key].items():
            for service,value in services.items():
                rows.append([ENERGY.get(carrier,carrier),USES.get(service,service),number(value/1000),number(100*value/total if total else 0.,1)])
        rows.append(['Celkem','',number(total/1000),'100,0'if total else'0,0'])
        table(rows,[2,2,1.5,1])
        story.append(text('Měrná hodnota: '+number(total/p['energy_reference_area_m2'])+' kWh/(m²·rok).'))
        story.append(text('Pomocná elektřina je součástí celkové dodávky a není přičtena podruhé.'if letter=='B'else
            'Primární energie je převzata z téže bilance energonositelů s příslušnými faktory.'))
    section('D');months=old['monthly_delivered_by_case']['actual']
    carriers=sorted({c for m in months for values in m['carrier_kwh_by_service'].values()for c,v in values.items()if v})
    table([['Měsíc',*[ENERGY.get(c,c)+' [MWh]'for c in carriers],'Celkem [MWh]'],*[
        [str(m['month']),*[number(sum(s.get(c,0.)for s in m['carrier_kwh_by_service'].values())/1000)for c in carriers],number(m['delivered_kwh']/1000)]for m in months]])
    table([['Měsíc',*[USES[s]+' [MWh]'for s in ('heating','dhw','ventilation','lighting')]],*[
        [str(m['month']),*[number(sum(m['carrier_kwh_by_service'].get(s,{}).values())/1000)for s in ('heating','dhw','ventilation','lighting')]]for m in months]])
    section('E');e=p['section_E']
    table([['Ztráty energie pro režim vytápění','MWh/rok'],
        ['Prostup obálkou včetně zeminy',number(e['losses_kwh']['envelope']/1000)],
        ['Větrání',number(e['losses_kwh']['ventilation']/1000)],
        ['Netěsnosti / infiltrace',number(e['losses_kwh']['infiltration']/1000)],
        ['Celkem',number(e['losses_kwh']['total']/1000)]],[4,1])
    group_names=dict(wall='Vnější stěny',roof='Střechy',floor='Podlahy k venkovnímu vzduchu',
        window='Okna',door='Dveře',ground='Konstrukce k zemině',unheated='K nevytápěným prostorům',bridges='Tepelné mosty')
    table([['Rozdělení prostupu obálkou','MWh/rok'],*[
        [group_names[k],number(v/1000)]for k,v in e['envelope_groups_kwh'].items()]],[4,1])
    story.append(text('Jde o podepsané roční součty měsíční bilance; případný letní tok směrem dovnitř není nahrazen nulou.'))
    table([['Využitelné zisky energie','MWh/rok'],*[
        [label,number(e['known_useful_gains_kwh'][key]/1000)]for key,label in
        [('solar','Solární zisky z oken'),('people','Osoby'),('lighting_technology','Osvětlení, vybavení a vratné teplo soustav')]]],[4,1])
    labels=dict(opaque_solar_kwh='Solární zisky neprůsvitných konstrukcí',sky_kwh='Sálání vůči obloze',
        unclassified_internal_kwh='Nerozdělené vnitřní zisky',interzone_transmission_kwh='Čistý přenos mezi zónami',
        zero_floor_adjustment_kwh='Korekce nezáporné potřeby',heating_cutoff_adjustment_kwh='Vyloučení vytápění při dostatečných ziscích')
    table([['Samostatné podepsané bilanční členy','MWh/rok'],*[
        [labels[k],number(v/1000)]for k,v in e['signed_adjustments'].items()]],[4,1])
    story.append(text('Potřeba energie na vytápění: '+number(e['heating_need_kwh']/1000)+' MWh/rok; '+number(e['heating_need_kwh_m2'])+' kWh/(m²·rok).',sub))
    story.append(text('Bilance zachovává znaménka a využitelnost zisků měsíční metody. Korekce nejsou skryty do kladných zisků. Mezizónové toky jsou při součtu budovy zkontrolovány.'))
    story.append(text('Chlazení a úprava vlhkosti nejsou v tomto měsíčním zadání instalovány; použitelnost časového kroku ověřuje příjem výpočtu.'))
    section('F')
    table([['Označení / název','Zóna / prostředí / °C','Plocha [m²]','U / U N,20','U ref. klas. / pož. / poměr'],*[
        [r['id']+' / '+r['name'],r['zone_id']+' / '+str(r.get('boundary','ZEM'))+' / '+number(r.get('design_indoor_c'),1),number(r['area_m2']),
         number(r['construction_u_w_m2k'])+' / '+number(r.get('required_un20_w_m2k')),
         number(r.get('reference_u_by_purpose_w_m2k',{}).get('classification'))+' / '+number(r.get('reference_u_by_purpose_w_m2k',{}).get('requirement'))+' / '+number(r.get('ratio_actual_to_classification_reference'))]for r in p['section_F']]], [3,1.4,1,1.4,1.8])
    story.append(text('Součinitele U jsou ve W/(m²·K); konstrukční U podlahy je oddělené od účinku zeminy v H.'))
    for r in p['section_F']:story.append(text(r['id']+' · '+r['description']))
    for role,envelope in old['mean_envelope'].items():
        story.append(text({'actual':'Hodnocená budova','classification':'Klasifikační reference','requirement':'Požadavková reference'}[role]+
            ': Uem '+number(envelope['mean_u_w_m2k'])+' W/(m²·K), H '+number(envelope['htr_w_k'])+' W/K, plocha '+number(envelope['area_m2'])+' m².'))
    section('G');g=p['section_G']
    table([['Označení','Zdroj / umístění','Druh / palivo','Jmenovitý výkon [kW]'],*[
        [key,row['name'],GENERATORS.get(row['kind'],row['kind'])+' / '+ENERGY.get(row['carrier'],row['carrier']),number(row['nominal_output_kw'])]
        for key,row in g['generators'].items()]],[1.5,3,2,1.2])
    for item in g['schedules']['actual']['rows']:
        service=item['service'];transfer=item.get('thermal_transfer')or{};source=item.get('source_inputs')or{}
        story.append(text(item['zone_id']+' · '+USES.get(service,service),sub))
        rows=[['Veličina','Hodnota'],['Energie podle energonositelů', '; '.join(ENERGY.get(c,c)+': '+number(v/1000)+' MWh/rok'for c,v in item['annual_carrier_kwh'].items())],
            ['Pomocná elektřina (již v dodávce)',number(item['annual_auxiliary_kwh']/1000)+' MWh/rok']]
        if transfer:rows.extend([
            ['Užitečné teplo',number(transfer.get('useful_heat_kwh')/1000 if transfer.get('useful_heat_kwh')is not None else None)+' MWh/rok'],
            ['Výstup zdroje',number(transfer.get('generator_output_required_kwh')/1000 if transfer.get('generator_output_required_kwh')is not None else None)+' MWh/rok'],
            ['Sezonní účinnost / COP zdroje',number(item.get('seasonal_generation_efficiency_or_cop'))if not item['shared_generation']else'Jednotlivé společné zdroje jsou uvedeny níže.'],
            ['Podíl pokrytí potřeby zóny',number(100*item['demand_coverage_fraction'],1)+' %'if item.get('demand_coverage_fraction')is not None else'Rozdělení společných zdrojů je uvedeno níže.'],
            ['Účinnost sdílení',number(transfer.get('declared_emission_efficiency'))if service=='heating'else'Pro TV se samostatně neuplatňuje.'],
            ['Účinnost distribuce / akumulace',number(item.get('annual_distribution_storage_ratio')if service=='dhw'else transfer.get('calculated_annual_distribution_ratio'))]])
        if service=='dhw':rows.append(['Roční potřeba teplé vody',number(item['annual_hot_water_m3'])+' m³/rok'])
        table(rows,[2,3])
    for row in g['shared_generators']:
        story.append(text('Společný zdroj · '+row['source_id']+' · '+USES[row['service']],sub))
        table([['Veličina','Hodnota'],['Energonošitel',ENERGY.get(row['carrier'],row['carrier'])],
            ['Výstup / vstup zdroje',number(row['output_kwh']/1000)+' / '+number(row['carrier_input_kwh']/1000)+' MWh/rok'],
            ['Pomocná elektřina',number(row['auxiliary_kwh']/1000)+' MWh/rok'],
            ['Sezonní účinnost / COP',number(row['seasonal_generation_efficiency_or_cop'])],
            ['Podíl na výrobě tepla pro tuto službu',number(100*row['generation_coverage_fraction'],1)+' %'if row['generation_coverage_fraction']is not None else'Bez požadavku na výrobu']],[2,3])
    solar_names=dict(solar_output_kwh='Solární teplo',backup_output_kwh='Příspěvek zálohy',
        backup_source_output_kwh='Výstup záložního zdroje',solar_auxiliary_kwh='Pomocná elektřina solární soustavy',
        backup_store_loss_kwh='Výměna záložní části zásobníku',backup_pipe_loss_kwh='Ztráta potrubí zálohy',
        backup_auxiliary_kwh='Pomocná elektřina zálohy',backup_losses_kwh='Tepelné ztráty zálohy',
        recovered_loss_kwh='Vratné teplo',solar_input_kwh='Vstup solární energie')
    for row in g['solar']:
        story.append(text('Solární termická soustava · '+row['zone_id']+' · '+USES[row['service']]+
            ' · metoda '+str(row['method'])+' / '+str(row['layout']or'viz zdrojový podklad'),sub))
        table([['Bilanční člen','MWh/rok'],*[[solar_names.get(k,k),number(v/1000)]
            for k,v in row['annual_flows_kwh'].items()if k.endswith('_kwh')and type(v)in(int,float)]],[4,1])
        story.append(text('Záloha, pomocná elektřina a vratné teplo jsou již zahrnuté v navazujících účtech; k dodané energii se znovu nepřičítají.'))
    if g['ventilation']:
        table([['VZT / zóna','Jmenovitý / provozní průtok [m³/h]','Elektřina [MWh]','Provoz / ZZT [%]','SFP [Ws/m³] / regulace'],*[
            [r['system_description']+' / '+r['zone_id'],number(r['nominal_flow_m3_h'])+' / '+number(r['average_operating_flow_m3_h']),
             number(r['annual_electricity_kwh']/1000),number(100*r['operating_fraction'],1)+' / '+number(100*r['seasonal_recovery_efficiency'],1),
             number(r['nominal_total_sfp_ws_m3'])+' / '+number(r['control_factor'])]for r in g['ventilation']]], [2,2,1.3,1.4,1.6])
    if g['lighting']:
        table([['Zóna / světelné zdroje','EVP [m²] / lx','Činitelé typ / řízení / konstantní / denní'],*[
            [r['zone_id']+' / '+r['light_source_type'],number(r['reference_area_m2'])+' / '+number(r['average_required_illuminance_lx'],0),
             ' / '.join(number(r[k])for k in ('source_type_factor','occupancy_factor','constant_illuminance_factor','daylight_factor'))]for r in g['lighting']]], [2,1,3])
        for r in g['lighting']:story.append(text(r['zone_id']+' · '+r['aggregation_basis']))
    installed={r['service']for r in g['schedules']['actual']['rows']}
    for use in ('cooling','humidity','dhw','ventilation','lighting'):
        if use not in installed:story.append(text(USES[use]+': soustava není instalována podle zdrojového zadání.'))
    section('H')
    for row in p['section_H']['assessments']:
        names=dict(renewables='Obnovitelné zdroje',cogeneration='Kogenerace',district_heat='Zásobování teplem',heat_pump='Tepelné čerpadlo')
        story.append(text(names.get(row['system'],row['system']),sub))
        verdict=lambda v:'Ano'if v is True else'Ne'if v is False else'Neposuzováno při technické nemožnosti'
        story.append(text('Technicky: '+verdict(row['technical'])+'; ekonomicky: '+verdict(row['economic'])+'; ekologicky: '+verdict(row['ecological'])+'.'))
        finding=row.get('documented_technical_finding')or{}
        story.append(text(finding.get('finding')or row.get('technical_finding')or'Závěr doložen samostatnou studií.'))
        if row.get('simple_payback_years')is not None:story.append(text('Prostá návratnost: '+number(row['simple_payback_years'],1)+' let.'))
    recommendation=p['section_J']['recommendation']
    story.append(text('Doporučený soubor opatření',sub))
    for measure in recommendation['measures']:story.append(text(measure['description']))
    table([['Roční úspora ze společného přepočtu','MWh/rok'],*[
        [label,number(recommendation[key]/1000)]for key,label in [('heating_need_saving_kwh','Potřeba vytápění'),('delivered_energy_saving_kwh','Dodaná energie'),('nonrenewable_primary_saving_kwh','Neobnovitelná primární energie')]]],[4,1])
    section('I');requirements=p['section_I']
    story.append(text(requirements.get('reason')or requirements['purpose']))
    verdict=lambda value:'Splněno'if value is True else'Nesplněno'if value is False else'Nepoužije se'
    if requirements['applicable']:
        story.append(text('Celkové hodnocení: '+verdict(requirements['all_applicable_requirements_satisfied']),sub))
        for branch in requirements['branches']:
            story.append(text(branch['id']+' · '+verdict(branch['satisfied']),sub))
            table([['Ukazatel','Hodnocená','Mez','Výsledek'],*[[r.get('id',r['indicator']),number(r['actual']),
                ('≥ 'if'minimum'in r else'≤ ')+number(r.get('minimum',r.get('maximum'))),verdict(r['satisfied'])]for r in branch['checks']]])
    else:story.append(text('Klasifikace je vypočtená. Požadavky na novou budovu nejsou pro tento účel automaticky požadovány.'))
    section('J')
    for key,label in [('realization','Realizace'),('costs','Náklady'),('financing','Financování')]:
        story.append(text(label,sub));story.append(text(recommendation[key]))
    story.append(text('Zdroje informací k realizaci opatření',sub))
    for source in p['section_J']['information_sources']:story.append(text(source))
    pd=p['section_J']['project_documentation']
    if pd:table([['Projektová dokumentace','Údaj'],*pd.items()],[2,3])
    else:story.append(text('Průkaz není podle podkladů součástí projektové dokumentace.'))
    section('K')
    for label in ['Energetický specialista','Číslo oprávnění','Společnost','Telefon / e-mail','Pověřená osoba a číslo oprávnění',
        'Evidenční číslo ENEX','Datum vypracování','Platnost do','Podpis specialisty']:
        story.append(text(label+': __________________________________________'));story.append(Spacer(1,10))
    story.append(text('Údaje, převzetí odpovědnosti, evidenci a podpis doplní oprávněný energetický specialista.'))
    story.append(text('Otisk dokumentového protokolu: '+package['protocol_sha256']))
    def footer(c,doc):
        c.setFont('Rebuild',7);c.setFillColor(colors.HexColor('#566e68'))
        c.drawString(40,20,'Nepodepsaný podklad k odbornému převzetí · '+str(doc.page))
    def maker(*args,**kwargs):
        kwargs['invariant']=1
        return canvas.Canvas(*args,**kwargs)
    doc.build(story,onFirstPage=footer,onLaterPages=footer,canvasmaker=maker)
    return buf.getvalue()
