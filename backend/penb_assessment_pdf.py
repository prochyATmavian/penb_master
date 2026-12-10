"""Clearly marked unsigned working protocol, with embedded Czech fonts."""
import json
import math
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak,KeepTogether,Flowable
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib.enums import TA_RIGHT
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.pagesizes import A4
from . import penb_protocol_acceptance

LABELS=dict(actual='Výchozí stav',reference='Reference pro klasifikaci',reference_requirement='Reference pro požadavky',retrofit='Zateplení a zdroj',heat_pump='Tepelné čerpadlo')
USES=dict(heating='Vytápění',cooling='Chlazení',ventilation='Větrání',humidity='Vlhkost',dhw='Teplá voda',lighting='Osvětlení',auxiliary='Pomocná energie')
MATS=dict(wall='Stěna',roof='Střecha',floor='Podlaha',window='Okno',door='Dveře',internal='Vnitřní konstrukce',
    curtain_wall='Lehký obvodový plášť',**{'attic-ceiling':'Strop pod půdou'})
from .penb_energy_carriers import ADDITIONAL_LABELS
ENERGY=dict(gas='Zemní plyn',electricity='Elektřina',ambient='Teplo prostředí',onsite_solar='Vlastní solární energie',wood='Dřevo',pellets='Pelety',district_efficient_other='Účinná soustava zásobování teplem',district_other='Ostatní dodané teplo',other='Ostatní',**ADDITIONAL_LABELS)
GENERATORS=dict(undocumented='Nedoložený druh zdroje',none='Bez zdroje',boiler='Kotel',resistance='Odporový zdroj',heat_pump='Tepelné čerpadlo',district='Dodané teplo',cooling='Zdroj chladu',cogeneration='Kogenerační jednotka',cogeneration_with_source_proven_backup='Kogenerační jednotka s doloženou zálohou',lighting='Osvětlení',active_AHU='Aktivní VZT',source_bound_active_humidity='Úprava vlhkosti',multiple_sources='Více zdrojů – jednotlivě níže')
GENERATORS['local_room_heater'] = 'Lokální doplňkový zdroj tepla'
GENERATORS['local_hydronic_stove'] = 'Kamna s teplovodním výměníkem'
CORRECTIONS=dict(air_voids='Dutiny v izolaci',mechanical_fasteners='Mechanické spojovací prvky',inverted_roof='Déšť u obrácené střechy')
BOUNDARIES=dict(explicit='Výslovně zadané okrajové podmínky',outside_air='Venkovní vzduch',well_ventilated_cavity='Silně větraná mezera; vnější vrstvy vyloučené',inside_or_unheated='Vnitřní nebo nevytápěný prostor')


def case_label(key):
    if key=='before_alternatives':return 'Stav po krocích 1–3 před alternativami'
    if key.startswith('before_'):return 'Před změnou / '+case_label(key[len('before_'):])
    if key.startswith('recommended_package_'):return 'Po opatřeních / '+case_label(key[len('recommended_package_'):])
    if key=='recommended_package':return 'Doporučený soubor opatření'
    return LABELS.get(key,key)


def monthly_case_table(result,number):
    """Only existing calculated cases; no synthetic retrofit placeholder."""
    keys=[key for key in ('actual','reference') if key in result['cases']]
    keys.extend(key for key in result['cases'] if key not in keys)
    return ['Měsíc']+[case_label(key)+' kWh' for key in keys],[[month+1]+
        [number(result['cases'][key]['systems']['monthly'][month]['delivered_kwh']) for key in keys]
        for month in range(12)]


def _register_rebuild_fonts():
    for name, candidates in [
        (
            'Rebuild',
            [
                Path('/System/Library/Fonts/Supplemental/Arial.ttf'),
                Path('C:/Windows/Fonts/arial.ttf'),
                Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
            ],
        ),
        (
            'RebuildBold',
            [
                Path('/System/Library/Fonts/Supplemental/Arial Bold.ttf'),
                Path('C:/Windows/Fonts/arialbd.ttf'),
                Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
            ],
        ),
    ]:
        if name not in pdfmetrics.getRegisteredFontNames():
            font_path = next((str(p) for p in candidates if p.is_file()), str(candidates[0]))
            pdfmetrics.registerFont(TTFont(name, font_path))


def create_monthly_working_pdf(protocol, project_name):
    """Render a monthly calculation sheet from the bound protocol data."""
    from io import BytesIO

    _register_rebuild_fonts()
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=42, rightMargin=42,
                                 topMargin=38, bottomMargin=38, title='Měsíční výpočet PENB')
    body = ParagraphStyle('monthly_body', fontName='Rebuild', fontSize=9, leading=13,
                          spaceAfter=7, textColor=colors.HexColor('#203e39'))
    title = ParagraphStyle('monthly_title', parent=body, fontName='RebuildBold',
                           fontSize=22, leading=27, spaceAfter=10)
    heading = ParagraphStyle('monthly_heading', parent=body, fontName='RebuildBold',
                             fontSize=12, leading=16, spaceBefore=12, keepWithNext=True)

    def p(text, style=body):
        return Paragraph(escape(str(text)), style)

    def number(value):
        return (f'{value:,.1f}'.replace(',', ' ') if abs(value)<1e8 else f'{value:.5g}').replace('.', ',')

    def table(rows, widths):
        result = Table(rows, colWidths=widths, repeatRows=1)
        result.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, -1), 'Rebuild'),
            ('FONTNAME', (0, 0), (-1, 0), 'RebuildBold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#dcebe6')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f3f7f5')]),
            ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
        ]))
        return result

    width = document.width
    story = [p('Měsíční výpočet energetické náročnosti', title),
             p('Pracovní výpočetní příloha PENB'),
             p(project_name),
             p(f"Revize {protocol['revision']} | Energeticky vztažná plocha {number(protocol['energy_reference_area_m2'])} m²"),
             p('Souhrn ukazatelů', heading)]
    rows = [['Ukazatel v kWh/(m²·rok)', 'Hodnocená', 'Reference', 'Třída']]
    for key, label in [('delivered', 'Dodaná energie'), ('nonrenewable_primary', 'Neobnovitelná primární energie')]:
        value = protocol['indicators'][key]
        rows.append([label, number(value['actual_kwh_m2a']), number(value['reference_kwh_m2a']),
                     value['energy_class'] or '—'])
    story.append(table(rows, [width*.46, width*.19, width*.19, width*.16]))
    story.append(p('Měsíční dodaná energie v kWh', heading))
    monthly = protocol['monthly_delivered_by_case']
    labels = {'actual': 'Hodnocená', 'reference': 'Klasifikační ref.', 'reference_requirement': 'Požadavková ref.'}
    rows = [['Měsíc', *(labels[key] for key in monthly)]]
    rows.extend([[index+1, *(number(values[index]['delivered_kwh']) for values in monthly.values())]
                 for index in range(12)])
    rows.append(['Celkem', *(number(math.fsum(r['delivered_kwh'] for r in values)) for values in monthly.values())])
    story.append(table(rows, [width*.19]+[width*.81/len(monthly)]*len(monthly)))
    if protocol.get('project_source_binding'):
        carriers = protocol['graphical_indicator_data']['delivered_by_carrier']
        if len([row for row in carriers.values() if row['annual_kwh'] > 0]) > 4:
            story.append(p('Rozpis energonositelů', heading))
            rows = [['Energonošitel', 'MWh/rok', 'Podíl']]
            for key,row in carriers.items():
                if row['annual_kwh'] > 0:
                    rows.append([p(ENERGY.get(key,key)), number(row['annual_kwh']/1000),
                                 number(row['share_percent'])+' %'])
            story.append(table(rows,[width*.6,width*.2,width*.2]))
    story.extend([Spacer(1, 10), p('Rozsah přílohy zahrnuje měsíční bilanci a pracovní ukazatele. '
                                  'Úplný protokol a odborná přejímka jsou samostatné kroky.'),
                  p('Otisk výpočtu '+protocol['calculation_input_sha256'])])
    if protocol.get('project_source_binding'):
        identity = protocol['identification'].get('formal_identity')
        if identity:
            story.append(PageBreak())
            story.append(p('A · Identifikace a popis budovy', heading))
            items = [('Obec', identity['municipality']), ('Část obce', identity['municipality_part']),
                     ('Adresa', ' '.join(filter(None, (identity['street'], identity['house_number'],
                                                      identity.get('postal_code'))))),
                     ('Katastrální území', identity['cadastral_territory']),
                     ('Parcelní čísla', ', '.join(identity['parcel_numbers'])),
                     ('Převažující užívání', identity['predominant_use']),
                     ('Období výstavby', identity['construction_period']),
                     ('Památková ochrana budovy', 'Ano' if identity['building_heritage_protected'] else 'Ne'),
                     ('Památková ochrana území', 'Ano' if identity['territory_heritage_protected'] else 'Ne'),
                     ('Vnější objem zón', number(identity['external_conditioned_volume_m3'])+' m³')]
            story.append(table([['Údaj', 'Doložená hodnota'], *[[p(k), p(v or '–')] for k,v in items]],
                               [width*.43,width*.57]))
            story.append(p(identity['building_description']))
    if (protocol.get('project_source_binding') or protocol.get('mean_envelope')
            or protocol.get('reference_heating_auxiliary_by_purpose')):
        story.append(PageBreak())
        story.extend(_monthly_detail_sections(protocol, p, heading, table, width, number, labels))
    alternatives = protocol.get('alternative_review')
    recommendation = protocol.get('recommendation_review')
    requirements = protocol.get('requirement_assessment')
    if alternatives or recommendation or requirements:
        story.append(PageBreak())
    if alternatives:
        story.append(p('H · Posouzení alternativních systémů', heading))
        systems = {'renewables': 'Obnovitelné zdroje', 'cogeneration': 'Kogenerace',
                   'district_heat': 'Dálkové teplo', 'heat_pump': 'Tepelné čerpadlo'}
        state = {True: 'Ano', False: 'Ne', None: 'Neposouzeno'}
        rows = [['Alternativa', 'Technicky', 'Ekonomicky', 'Ekologicky', 'Návratnost']]
        for row in alternatives['assessments']:
            years = row['simple_payback_years']
            rows.append([systems[row['system']], state[row['technical']], state[row['economic']],
                         state[row['ecological']], '–' if years is None else number(years)+' let'])
        story.append(table(rows, [width*.28]+[width*.18]*4))
        for row in alternatives['assessments']:
            finding = row.get('documented_technical_finding', {}).get('finding') or row.get('technical_finding')
            interval = ' (hodinový výpočet)' if row.get('calculation_interval') == 'hourly' else ''
            if finding or interval:
                story.append(p(systems[row['system']]+interval+' · '+(finding or 'Doložená studie alternativ.')))
    if requirements:
        story.append(p('I · Plnění požadavků na energetickou náročnost', heading))
        if not requirements['applicable']:
            story.append(p(requirements['reason']))
        else:
            verdict = {True: 'Splněno', False: 'Nesplněno', None: 'Nelze uzavřít'}
            purpose = {'new_building_from_2022': 'Nová budova od roku 2022',
                       'major_change': 'Větší změna dokončené budovy',
                       'other_change': 'Jiná změna dokončené budovy'}
            indicator = {'delivered': 'Celková dodaná energie',
                         'nonrenewable_primary': 'Neobnovitelná primární energie',
                         'mean_u': 'Průměrný součinitel prostupu tepla',
                         'thermal_transmittance': 'Součinitel prostupu tepla'}
            branches = {'new_building_all_three': 'Ukazatele celé budovy',
                        'primary_and_mean_u': 'Primární energie a obálka',
                        'delivered_and_mean_u': 'Dodaná energie a obálka',
                        'changed_elements_and_systems': 'Měněné prvky a technické systémy'}
            story.append(p(purpose[requirements['purpose']]+' · '+verdict[
                requirements['all_applicable_requirements_satisfied']]))
            for branch in requirements['branches']:
                story.append(p(branches[branch['id']]+' · '+verdict[branch['satisfied']]))
                rows = [['Ukazatel', 'Hodnocená', 'Mez', 'Výsledek']]
                for check in branch['checks']:
                    name = check['indicator']
                    label = indicator.get(name, name)
                    if 'id' in check:
                        label = check['id']+' · '+label
                    unit = check.get('unit', 'W/(m²·K)' if name=='mean_u' else 'kWh/(m²·rok)')
                    key, sign = ('minimum', '≥') if 'minimum' in check else ('maximum', '≤')
                    rows.append([p(label+' ['+unit+']'), _client_number(check['actual']),
                                 sign+' '+_client_number(check[key]), verdict[check['satisfied']]])
                if len(rows) > 1:
                    story.append(table(rows, [width*.49,width*.16,width*.17,width*.18]))
                missing = [indicator[k] for k in branch.get('missing_indicators', [])]
                if branch.get('missing_inputs'):
                    missing.append('Doložený soupis měněných prvků, soustav a jejich kritérií')
                if missing:
                    story.append(p('Chybí · '+', '.join(missing)))
    if recommendation:
        story.append(p('J · Doporučený soubor opatření', heading))
        for measure in recommendation['measures']:
            story.append(p(measure['description']))
        rows = [['Roční úspora', 'kWh/rok']]
        for key,label in [('heating_need_saving_kwh','Potřeba tepla na vytápění'),
                          ('delivered_energy_saving_kwh','Dodaná energie'),
                          ('nonrenewable_primary_saving_kwh','Neobnovitelná primární energie')]:
            rows.append([label,number(recommendation[key])])
        story.append(table(rows,[width*.70,width*.30]))
        for key,label in [('realization','Realizace'),('costs','Náklady'),('financing','Financování')]:
            story.append(p(label+' · '+recommendation[key]))
    if (alternatives or recommendation or requirements) and protocol.get('project_operands_sha256'):
        story.append(p('Otisk úplného zadání '+protocol['project_operands_sha256']))
    if protocol.get('project_source_binding'):
        story[:0] = [ClientGraphic(_monthly_client_graphic(protocol), width-12, preview=True), PageBreak()]
    document.build(story)
    return buffer.getvalue()


def _monthly_detail_sections(protocol, p, heading, table, width, number, labels):
    """Render source-bound monthly protocol sections without recomputing classes."""
    output = []
    caption = ParagraphStyle('monthly_case_caption', fontName='Rebuild', fontSize=9,
                             leading=13, spaceAfter=7, keepWithNext=True)
    for letter, label, key in (
        ('B','Dodaná energie','annual_delivered_by_carrier_and_use_kwh'),
        ('C','Primární energie z neobnovitelných zdrojů','annual_primary_by_carrier_and_use_kwh'),
    ):
        output.append(p(letter+' · '+label, heading))
        rows = [['Energonošitel', 'Služba', 'kWh/rok']]
        for carrier, uses in protocol[key].items():
            for service, value in uses.items():
                if value:
                    rows.append([p(ENERGY.get(carrier,carrier)), p(USES.get(service,service)), number(value)])
        if len(rows) == 1:
            rows.append(['Bez nenulových položek', '–', '0'])
        output.append(table(rows,[width*.45,width*.35,width*.20]))

    output.append(p('D · Měsíční dodaná energie podle služeb',heading))
    services = ('heating','dhw','ventilation','lighting')
    for role, months in protocol['monthly_delivered_by_case'].items():
        output.append(p(labels[role]+' [kWh]', caption))
        rows = [['Měsíc', *(USES[service] for service in services)]]
        rows.extend([row['month'], *(number(math.fsum(row['carrier_kwh_by_service']
            .get(service,{}).values())) for service in services)] for row in months)
        output.append(table(rows,[width*.12]+[width*.22]*4))

    output.append(p('E · Roční tepelná bilance zón', heading))
    for role, zones in protocol['monthly_thermal_balance_by_zone'].items():
        output.append(p(labels[role]+' [kWh/rok]', caption))
        rows = [['Zóna', 'Prostup', 'Větrání', 'Zisky', 'Potřeba tepla']]
        for zid, months in zones.items():
            rows.append([p(zid), *(number(math.fsum(row[key] for row in months)) for key in (
                'transmission_kwh','ventilation_kwh','gains_kwh','heating_need_kwh'))])
        output.append(table(rows,[width*.28]+[width*.18]*4))

    output.append(p('F · Konstrukce obálky', heading))
    schedule = protocol['envelope_schedule']
    shown = lambda value: '—' if value is None else _client_number(value)
    rows = [['Zóna / konstrukce', 'Plocha m²', 'U', 'U N,20', 'U ref. klas.', 'U ref. pož.', 'U / U ref. klas.']]
    for item in schedule['exterior']:
        references = item['reference_u_by_purpose_w_m2k']
        rows.append([p(item['zone_id']+' / '+item['id']), number(item['area_m2']),
            shown(item['construction_u_w_m2k']), shown(item['required_un20_w_m2k']),
            shown(references.get('classification')), shown(references.get('requirement')),
            shown(item['ratio_actual_to_classification_reference'])])
    output.append(p('Součinitele prostupu tepla v W/(m²·K). Poměr U / U ref. je bezrozměrný.'))
    output.append(table(rows,[width*fraction for fraction in (.28,.12,.10,.11,.12,.12,.15)]))
    if schedule['ground']:
        output.append(p('Zemní konstrukce a návrhový měrný tepelný tok', caption))
        rows = [['Zóna / konstrukce', 'Plocha m²', 'U konstrukce', 'H hodn.', 'H ref. klas.', 'H ref. pož.']]
        for item in schedule['ground']:
            conductance = item['design_conductance_by_case_w_k']
            rows.append([p(item['zone_id']+' / '+item['id']), number(item['area_m2']),
                shown(item['construction_u_w_m2k']), *(shown(conductance.get(role))
                for role in ('actual', 'classification', 'requirement'))])
        output.append(p('U konstrukce je ve W/(m²·K), návrhový měrný tepelný tok H je ve W/K. Pomlčka označuje nedoloženou nebo nepoužitou hodnotu.'))
        output.append(table(rows,[width*fraction for fraction in (.32,.12,.14,.14,.14,.14)]))
    if protocol.get('mean_envelope'):
        for role in protocol['mean_envelope']:
            label = {'actual':'Hodnocená','classification':'Klasifikační ref.','requirement':'Požadavková ref.'}[role]
            output.append(p(label+' · Uem '+_client_number(protocol['mean_envelope'][role]['mean_u_w_m2k'])+' W/(m²·K)'))

    output.append(p('G · Technické systémy a pomocná energie', heading))
    output.append(p('Dodaná energie zahrnuje pomocnou elektřinu. Pomocná elektřina je zobrazena také samostatně.'))
    for role, schedule in protocol['system_schedule_by_case'].items():
        output.append(p(labels[role], caption))
        rows = [['Zóna', 'Služba', p('Energonošitel a dodávka [kWh/rok]'),
                 p('Pomocná elektřina [kWh/rok]'), p('Výpočtový parametr zdroje')]]
        for item in schedule['rows']:
            source = item['source_inputs']
            parameter = '—'
            if item['shared_generation']:
                parameter = 'Společný zdroj'
            elif source is not None and 'efficiency' in source:
                efficiency = source['efficiency']
                parameter = ('Účinnost I–XII: ' + ' / '.join(_client_number(value) for value in efficiency)
                             if isinstance(efficiency, list) else 'Účinnost '+_client_number(efficiency))
            elif source is not None and 'specific_power_ws_m3' in source:
                parameter = 'SFP '+_client_number(source['specific_power_ws_m3'])+' Ws/m³'
            carriers = '; '.join(ENERGY.get(carrier, carrier)+' '+number(energy)
                                 for carrier, energy in item['annual_carrier_kwh'].items() if energy)
            rows.append([p(item['zone_id']), p(USES[item['service']]), p(carriers or '—'),
                         number(item['annual_auxiliary_kwh']), p(parameter)])
        output.append(table(rows,[width*fraction for fraction in (.15,.16,.29,.18,.22)]))
        solar = schedule.get('solar_thermal')
        if schedule.get('solar_thermal_method') == 'tested_system_method1':
            output.append(p('Solární příprava teplé vody · metoda 1 ze zkoušek soustavy [kWh/rok]', caption))
            if schedule['monthly_solar_thermal_balance_checked']:
                method = solar['method1']
                annual = method['annual']
                if solar.get('shared_backup'):
                    output.append(p('Společné zdroje pokrývají zbývající potřebu po započtení solárního tepla. '
                                    'Pomocná elektřina solární soustavy je vedena odděleně od pomocné energie '
                                    'společných zdrojů.'))
                zonal = schedule.get('solar_thermal_by_zone')
                headers = ['Zóna soustavy', 'Zapojení', 'Solární teplo', 'Příspěvek zálohy', 'Pomocná elektřina solární soustavy']
                values = [p(solar['zone_id']), p(method['layout']), number(annual['solar_output_kwh']),
                          number(annual['backup_output_kwh']), number(annual['solar_auxiliary_kwh'])]
                output.append(table([[p(header) for header in headers], values], [width/5]*5))
                if zonal is not None:
                    output.append(p('Rozdělení solárního systému mezi odběrné zóny [kWh/rok]', caption))
                    output.append(p('Podíly vycházejí z měsíčních potřeb teplé vody jednotlivých odběrných zón.'))
                    if (standing_owner := solar.get('zero_demand_flow_owner_zone_id')) is not None:
                        months = ', '.join(str(month) for month in solar['zero_demand_flow_months'])
                        output.append(p(f'Pro měsíce bez odběru ({months}) jsou zbývající toky přiřazeny zóně {standing_owner}.'))
                    headers = ['Odběrná zóna', 'Solární teplo', 'Výstup záložního zdroje',
                               'Pomocná elektřina solární soustavy']
                    keys = ['solar_output_kwh', 'backup_source_output_kwh', 'solar_auxiliary_kwh']
                    rows = [[p(header) for header in headers]]
                    rows.extend([p(zone_id), *(number(ports['dhw'][key]) for key in keys)]
                                for zone_id, ports in zonal.items())
                    output.append(table(rows, [width/len(headers)]*len(headers)))
                    first_port = next(iter(zonal.values()))['dhw']
                    optional = [(key, label) for key, label in (
                        ('backup_store_loss_kwh', 'Výměna záložní části zásobníku (9)'),
                        ('backup_pipe_loss_kwh', 'Ztráta záložního okruhu (10)'),
                        ('backup_auxiliary_kwh', 'Pomocná elektřina zálohy (12)'),
                        ('backup_losses_kwh', 'Ztráta záložního ohřívače (13)'))
                        if key in first_port]
                    if optional:
                        headers = ['Odběrná zóna', *(label for _, label in optional)]
                        rows = [[p(header) for header in headers]]
                        rows.extend([p(zone_id), *(number(ports['dhw'][key]) for key, _ in optional)]
                                    for zone_id, ports in zonal.items())
                        output.append(table(rows, [width/len(headers)]*len(headers)))
                headers = ['Ztráta solární části zásobníku (8)',
                           'Ztráta záložního okruhu (10)', 'Pomocná elektřina zálohy (12)',
                           'Ztráta záložního ohřívače (13)']
                keys = ['solar_storage_loss_kwh', 'backup_pipe_loss_kwh', 'backup_auxiliary_kwh', 'backup_losses_kwh']
                if method['layout'] == 'PAR':
                    headers.insert(1, 'Výměna tepla záložní části zásobníku (9)')
                    keys.insert(1, 'backup_storage_loss_kwh')
                values = [number(annual[key]) for key in keys]
                output.append(table([[p(header) for header in headers], values], [width/len(headers)]*len(headers)))
                if solar.get('shared_backup'):
                    shared = protocol['shared_supply_by_case'][role]
                    if (source_id := shared.get('solar_backup_eq12_source_id')) is not None:
                        output.append(p(f'Pomocná elektřina teplé vody podle rovnice 12 vstupuje jednou do účtu '
                                        f'zdroje {source_id}. Tabulka ji uvádí před rozdělením podle rovnice 30.'))
                    if (source_id := shared.get('solar_backup_eq13_source_id')) is not None:
                        output.append(p(f'Tepelná ztráta podle rovnice 13 je rezervována zdroji {source_id}. '
                                        'Započítává se do jeho provozní doby.'))
                if method['layout'] == 'PAR':
                    output.append(p('U paralelní soustavy už příspěvek zálohy vychází ze zkoušek soustavy '
                                    'podle rovnice 5. Rovnice 9 vykazuje samostatnou výměnu tepla s okolím. '
                                    'Kladná hodnota znamená ztrátu do okolí, záporná přínos okolí.'))
                if solar.get('recoverable_heat_basis') is not None:
                    thermal = protocol['monthly_thermal_balance_by_zone'][role][solar['zone_id']]
                    utilized = math.fsum(row['recoverable_solar_system_gain_kwh']*row['gain_utilization']
                                         for row in thermal)
                    output.append(p('Vratné teplo solární soustavy podle rovnice 11 [kWh/rok]', caption))
                    if zonal is not None:
                        output.append(p(f'Vratné teplo připadá zóně {solar["zone_id"]}, ve které je soustava umístěna.'))
                    headers = ['Vratné teplo do zóny', 'Využitá část', 'Potřeba vytápění před započtením',
                               'Potřeba vytápění po započtení']
                    values = (annual['recoverable_loss_kwh'], utilized, math.fsum(solar['initial_heating_need_kwh']),
                              math.fsum(solar['recalculated_heating_need_kwh']))
                    output.append(table([[p(header) for header in headers], [number(value) for value in values]],
                                        [width/4]*4))
            else:
                output.append(p('Měsíční bilance solární soustavy podle metody 1 vyžaduje kontrolu.'))
        elif solar is not None:
            parallel = solar['method2']['input']['system']['layout'] == 'PAR'
            has_backup_pipe = bool(solar['method2']['input']['system']['backup_pipe_loss_factor'])
            has_backup_auxiliary = solar.get('backup_auxiliary_basis') is not None
            has_backup_thermal_loss = solar.get('backup_thermal_loss_basis') is not None
            services = solar['method2']['monthly'][0]['services']
            combined = len(services) == 2
            heating_only = services.keys() == {'heating'}
            if combined:
                title = ('Společná solární soustava vytápění a teplé vody s paralelním zásobníkem' if parallel
                         else 'Společný sériový solární předehřev vytápění a teplé vody')
            elif heating_only:
                title = ('Solární vytápění s paralelním zásobníkem' if parallel
                         else 'Sériový solární předehřev vytápění')
            else:
                title = ('Solární ohřev teplé vody s paralelním zásobníkem' if parallel
                         else 'Sériový solární předehřev teplé vody')
            output.append(p(title+' [kWh/rok]', caption))
            if schedule['monthly_solar_thermal_balance_checked']:
                zonal = schedule.get('solar_thermal_by_zone')
                if zonal is not None:
                    output.append(p(f'Vlastník solární soustavy je zóna {solar["zone_id"]}. '
                                    'Solární teplo, dohřev a elektřina čerpadla jsou rozděleny mezi odběrné zóny '
                                    'podle jejich měsíční potřeby jednotlivých služeb.'))
                elif len(protocol['monthly_thermal_balance_by_zone'][role]) > 1:
                    output.append(p(f'Vlastník solární soustavy v měsíční bilanci je zóna {solar["zone_id"]}. '
                                    'Solární výroba a pomocná elektřina jsou přiřazeny této zóně.'))
                if solar.get('shared_backup'):
                    shared_title = 'Společná záloha vytápění' if heating_only else 'Společná záloha vytápění a teplé vody'
                    output.append(p(shared_title+' pokrývá zbývající potřebu po započtení '
                                    'solárního tepla. Elektřina solárního čerpadla se vykazuje jednou mimo '
                                    'pomocnou energii společných zdrojů.'))
                backup_label = ('Výstup záložního zdroje' if has_backup_pipe or has_backup_thermal_loss
                                else 'Teplo záložního zdroje')
                headers = ['Zóna', 'Solární teplo', backup_label, 'Elektřina čerpadla']
                if combined:
                    headers.insert(1, 'Služba')
                if parallel:
                    headers.append('Výměna tepla záložní části zásobníku')
                if has_backup_pipe:
                    headers.append('Ztráta záložního potrubí')
                rows = [[p(header) for header in headers]]
                reports = zonal if zonal is not None else {solar['zone_id']: solar['method2']['annual_by_service']}
                for zone_id, ports in reports.items():
                    for service in (use for use in ('heating', 'dhw') if use in services):
                        annual = ports[service]
                        backup_output = (annual['backup_source_output_kwh'] if zonal is not None else
                            math.fsum(annual[key] for key in ('backup_output_kwh', 'backup_pipe_loss_kwh',
                                                              'backup_losses_kwh')))
                        values = [p(zone_id), number(annual['solar_output_kwh']),
                                  number(backup_output), number(annual['solar_auxiliary_kwh'])]
                        if combined:
                            values.insert(1, p(USES[service]))
                        if parallel:
                            values.append(number(annual['backup_store_loss_kwh']))
                        if has_backup_pipe:
                            values.append(number(annual['backup_pipe_loss_kwh']))
                        rows.append(values)
                output.append(table(rows, [width/len(headers)]*len(headers)))
                if has_backup_pipe:
                    output.append(p('Výstup záložního zdroje zahrnuje ztrátu jeho vlastního potrubí podle rovnice 42.'))
                if has_backup_auxiliary or has_backup_thermal_loss:
                    output.append(p('Pomocná energie a tepelné ztráty záložního zdroje [kWh/rok]', caption))
                    headers = ['Zóna', 'Služba', 'Pomocná elektřina zálohy (rovnice 46)',
                               'Tepelné ztráty zálohy (rovnice 48)']
                    rows = [[p(header) for header in headers]]
                    for zone_id, ports in reports.items():
                        for use in (service for service in ('heating', 'dhw') if service in services):
                            annual = ports[use]
                            rows.append([p(zone_id), p(USES[use]), number(annual.get('backup_auxiliary_kwh', 0.)),
                                         number(annual.get('backup_losses_kwh', 0.))])
                    output.append(table(rows, [width/4]*4))
                    if has_backup_auxiliary:
                        output.append(p('Pomocná elektřina zálohy se vykazuje odděleně od elektřiny kolektorového čerpadla.'))
                        if solar.get('shared_backup'):
                            source = protocol['shared_supply_by_case'][role]['solar_backup_eq46_source_id']
                            output.append(p(f'Elektřina podle rovnice 46 vstupuje jednou do účtu zdroje {source} '
                                            'a následně se rozděluje podle rovnice 30. Tabulka uvádí hodnoty '
                                            'před tímto rozdělením.'))
                            if len(schedule['shared_sources']) > 1:
                                output.append(p('Do rozdělení podle rovnice 30 vstupuje i samostatně vypočtená '
                                                'pomocná elektřina ostatních zdrojů.'))
                    if has_backup_thermal_loss:
                        output.append(p('Výstup záložního zdroje zahrnuje tepelné ztráty zálohy. '
                                        'Při solárním pokrytí pod 80 % se tyto ztráty nesnižují.'))
                        if solar.get('shared_backup'):
                            source = protocol['shared_supply_by_case'][role].get('solar_backup_eq48_source_id')
                            if source is not None:
                                output.append(p(f'Tepelná ztráta podle rovnice 48 je rezervována zdroji {source}. '
                                                'Jeho provozní doba zahrnuje čas potřebný k pokrytí této ztráty.'))
                if parallel:
                    if combined:
                        demand = 'Potřeby rozvodů vytápění a TV se vykazují samostatně. '
                    elif heating_only:
                        demand = 'Potřeba rozvodu vytápění se vykazuje samostatně. '
                    else:
                        demand = 'Potřeba rozvodu TV se vykazuje samostatně. '
                    output.append(p('Solární teplo a teplo zálohy jsou výstupy výroby. '+demand+
                                    'Kladná výměna znamená ztrátu do okolí. Záporná znamená tepelný příspěvek okolí.'))
                if solar.get('recoverable_heat_basis') is not None:
                    thermal = protocol['monthly_thermal_balance_by_zone'][role][solar['zone_id']]
                    recovered = math.fsum(row['recoverable_heat_kwh']
                                         for row in solar['method2']['annual_by_service'].values())
                    utilized = math.fsum(row['recoverable_solar_system_gain_kwh']*row['gain_utilization']
                                         for row in thermal)
                    output.append(p('Vratné teplo solární soustavy podle rovnice 43 [kWh/rok]', caption))
                    if zonal is not None:
                        heating_scope = ('Potřeba vytápění v tabulce zahrnuje všechny odběrné zóny.' if 'heating' in services
                            else 'V tabulce je potřeba vytápění pro ověření podmínky vratného tepla. '
                                 'Soustava dodává solární teplo přímo do přípravy teplé vody.')
                        output.append(p(f'Příjemcem vratného tepla je zóna {solar["zone_id"]}, ve které je soustava '
                                        'umístěna. '+heating_scope))
                        if 'heating' not in services:
                            output.append(p('Podmínku vratného tepla určuje potřeba vytápění v zónách '
                                            + ', '.join(solar['recovery_heating_zone_ids']) + '.'))
                    headers = ['Vratné teplo do zóny', 'Využitá část', 'Potřeba vytápění před započtením',
                               'Potřeba vytápění po započtení']
                    values = (recovered, utilized, math.fsum(solar['initial_heating_need_kwh']),
                              math.fsum(solar['recalculated_heating_need_kwh']))
                    output.append(table([[p(header) for header in headers], [number(value) for value in values]],
                                        [width/4]*4))
                    if (iteration := solar.get('recovery_iteration')) is not None:
                        iteration_scope = 'otopné bilance' if heating_only else 'společné bilance H/TV'
                        output.append(p(f'Počet iterací {iteration_scope} {iteration["iterations"]}. '
                                        f'Největší měsíční reziduum {iteration["maximum_residual_kwh"]:.2e} kWh.'))
                        if solar.get('shared_backup'):
                            output.append(p('Společné zdroje přebírají potřebu po uzavření bilance vratného tepla. '
                                            'Pomocná energie zdrojů se rozděluje z jejich výsledné výroby.'))
            else:
                output.append(p('Měsíční bilance solárního předehřevu vyžaduje kontrolu.'))
        if schedule['shared_sources']:
            output.append(p('Rozdělení výroby společných zdrojů [kWh/rok]', caption))
            allocation = schedule.get('shared_generation_auxiliary_allocation')
            if allocation is not None:
                output.append(p('Tabulka zdrojů uvádí pomocnou elektřinu před rozdělením podle rovnice 30.'))
            rows = [['Zdroj', 'Služba', 'Energonošitel', p('Vstup'), p('Teplo prostředí'),
                     p('Užitečný výstup'), p('Pomocná elektřina')]]
            for source in schedule['shared_sources']:
                for service, item in source['services'].items():
                    rows.append([p(source['id']), p(USES[service]), p(ENERGY.get(item['carrier'],item['carrier'])),
                        *(number(item[key]) for key in ('carrier_input_kwh','ambient_input_kwh',
                                                        'useful_output_kwh','auxiliary_kwh'))])
            output.append(table(rows,[width*fraction for fraction in (.15,.15,.16,.13,.13,.14,.14)]))
            if allocation is not None:
                by_service = allocation['allocated_kwh_by_service']
                output.append(p('Pomocná elektřina společné výroby po rozdělení podle rovnice 30 [kWh/rok] '
                    + ', '.join(USES[service]+' '+number(math.fsum(values))
                                for service, values in by_service.items())))
            for source in schedule['shared_sources']:
                for service, item in source['services'].items():
                    if isinstance(efficiency := item.get('performance'), list):
                        output.append(p(source['id']+' / '+USES[service]+' · Účinnost I–XII: '
                                        + ' / '.join(_client_number(value) for value in efficiency)))
        transfers = [item for item in schedule['rows'] if item['service'] in ('heating', 'dhw')]
        if transfers:
            output.append(p('Tepelná bilance rozvodů a sdílení [kWh/rok]', caption))
            rows = [['Zóna / služba', p('Užitečné teplo'), p('Ztráty sdílením'),
                     p('Ztráty rozvodu a zásobníku'), p('Teplo čerpadel'),
                     p('Doprovodný ohřev'), p('Výstup zdroje')]]
            for item in transfers:
                label = p(item['zone_id']+' / '+USES[item['service']])
                transfer = item['thermal_transfer']
                if transfer is None:
                    rows.append([label, p('Samostatná bilance chybí'), '—', '—', '—', '—', '—'])
                    continue
                keys = ('useful_heat_kwh', 'emission_loss_kwh',
                        'distribution_loss_kwh' if item['service'] == 'heating'
                        else 'gross_storage_and_distribution_loss_kwh',
                        'applied_pump_heat_kwh', 'electric_trace_kwh', 'generator_output_required_kwh')
                rows.append([label, *(number(transfer[key]) if key in transfer else '—' for key in keys)])
            output.append(table(rows,[width*fraction for fraction in (.24,.13,.12,.15,.12,.12,.12)]))
        output.append(p('Roční pomocná elektřina '+number(math.fsum(
            row['annual_auxiliary_kwh'] for row in schedule['rows']))+' kWh'))
    reference_auxiliary = protocol.get('reference_heating_auxiliary_by_purpose', {})
    if reference_auxiliary:
        output.append(p('Referenční pomocná elektřina vytápění po měsících [kWh]', caption))
        review = protocol.get('reference_heating_auxiliary_source_review', {})
        output.append(p('Podklady ověřeny proti přezkoumaným originálům.' if review.get('verified')
                        else 'Vazba podkladů na přezkoumané originály není doložena.'))
        for purpose, zones in reference_auxiliary.items():
            role = 'reference' if purpose == 'classification' else 'reference_requirement'
            output.append(p(labels[role], caption))
            rows = [['Zóna', 'Měsíc', p('Neobsazenost'), p('Čerpadlo'), p('Ostatní'), 'Celkem']]
            for zone_id, audit in zones.items():
                modes = audit.get('occupancy_operands_by_month', {})
                for month, (pump, total) in enumerate(zip(audit['pump_electricity_kwh'],
                        audit['total_auxiliary_electricity_kwh'], strict=True), 1):
                    mode = modes.get(month, modes.get(str(month)))
                    if total or mode is not None:
                        vacancy = number(100*mode['unoccupied_fraction'])+' %' if mode is not None else '—'
                        rows.append([p(zone_id), month, vacancy, number(pump), number(total-pump), number(total)])
            if len(rows) > 1:
                output.append(table(rows, [width*fraction for fraction in (.25,.11,.18,.16,.15,.15)]))
            else:
                output.append(p('Všechny měsíční hodnoty jsou nulové.'))
    ratings = protocol['generator_ratings']['records']
    zone_equipment = protocol['zone_equipment']
    equipment_rows = [['Zóna / zdroj', 'Služba', 'Doložený údaj zařízení']]
    for item in ratings:
        label = 'Společná výroba' if item['service'] == 'shared' else USES[item['service']]
        equipment_rows.append([p(item['zone_id'] or item['source_id']), p(label),
                               p('Jmenovitý výkon '+_client_number(item['nominal_output_kw'])+' kW')])
    for zid, item in zone_equipment['ventilation']['records'].items():
        equipment_rows.append([p(zid), p(USES['ventilation']),
                               p('Jmenovitý průtok '+_client_number(item['nominal_flow_m3_h'])+' m³/h')])
    for zid, scope in protocol.get('module_3_future_fitout_handoff', {}).items():
        ventilation = scope.get('monthly_reference_ventilation')
        if ventilation:
            design = ventilation['fan_design']
            detail = ('Referenční výpočet budoucí VZT podle § 4 odst. 9 písm. f) vyhlášky. Návrhový průtok '+
                _client_number(design['nominal_flow_m3_h'])+' m³/h, počet ventilátorů '+str(design['fan_count'])+'.')
            equipment_rows.append([p(zid), p(USES['ventilation']), p(detail)])
    for zid, services in protocol.get('monthly_future_thermal_audit', {}).get('actual', {}).items():
        for service, item in services.items():
            shared = item.get('existing_shared_generator_ids')
            solar_storage = item.get('existing_solar_dhw_storage')
            if shared:
                supply = 'Doložený společný zdroj '+', '.join(shared)+'. '
            elif solar_storage or item.get('existing_solar_heating'):
                supply = 'Stávající solární soustava a doložený dohřev. '
            else:
                supply = 'Účinnost zdroje '+_client_number(100*item['generation_efficiency'])+' %. '
            if solar_storage:
                supply += ('Ztráta zásobníku je v solární bilanci. ' if solar_storage == 'part_of_solar_plant' else
                           'Samostatný zásobník je v bilanci rozvodu. ')
            detail = ('Referenční výpočet budoucí soustavy podle § 4 odst. 9 písm. f) vyhlášky. '
                +supply+'Podklad '+item['source_basis']['title']+'.')
            equipment_rows.append([p(zid),p(USES[service]),p(detail)])
    for zid, item in zone_equipment['lighting']['records'].items():
        equipment_rows.append([p(zid), p(USES['lighting']), p(item['light_source_type']+
            ' · požadovaná osvětlenost '+_client_number(item['average_required_illuminance_lx'])+' lx')])
    for zid, item in protocol.get('actual_reference_lighting_audit',{}).items():
        user_decision=item.get('user_decision_source_basis')
        fitout=item.get('future_fitout_source_basis')
        if fitout:
            detail='Referenční výpočet budoucího osvětlení podle § 4 odst. 9 písm. f) vyhlášky. Profil '+item['intended_profile_id']+'. Podklad '+fitout['title']+'.'
        elif user_decision:
            detail='Referenční výpočet podle § 4 odst. 8 vyhlášky. O osvětlení rozhoduje uživatel. Podklad '+user_decision['title']+'.'
        else:
            source=item['new_building_no_spec_source_basis']
            detail='Referenční výpočet podle přílohy 5 části D. Novostavba nemá specifikaci osvětlení. Podklad '+source['title']+'.'
        equipment_rows.append([p(zid), p(USES['lighting']), p(detail)])
    if len(equipment_rows) > 1:
        output.append(p('Doložené jmenovité údaje hodnocené budovy', caption))
        output.append(table(equipment_rows,[width*.25,width*.25,width*.50]))
    return output


def _monthly_client_graphic(protocol):
    graphic = protocol['graphical_indicator_data']
    identity = protocol['identification']['declared_identity'] or {}
    metadata = protocol['identification'].get('formal_identity') or dict(
        street=identity.get('address'), predominant_use=identity.get('building_type'),
        cadastral_territory=identity.get('cadastral_territory'), parcel_numbers=identity.get('parcel_numbers'))
    indicators = {key: dict(value=row.get('actual'), energy_class=row.get('energy_class'),
        upper_bounds=row.get('upper_bounds_A_to_F')) for key,row in graphic['classification_indicators'].items()}
    indicators['heating_need'] = dict(value=graphic['heating_need_kwh_m2a'])
    carriers = {key: row['annual_kwh']/1000 for key,row in graphic['delivered_by_carrier'].items()}
    requirements = protocol.get('requirement_assessment') or {}
    nzeb = (requirements.get('all_applicable_requirements_satisfied')
            if requirements.get('purpose') == 'new_building_from_2022' else None)
    return dict(presentation=dict(metadata=metadata,
        graphic=dict(energy_reference_area_m2=graphic['energy_reference_area_m2'], indicators=indicators),
        energy={'B': {'carrier_mwh': carriers, 'total_mwh': graphic['annual_delivered_kwh']/1000}},
        formal={'monthly_working_preview': True, 'nzeb_2022_satisfied': nzeb}))


def ventilation_recovery_cell(row):
    """The same selected operand and meaning are used in PDF and JSON G."""
    if not row['present']:return '—'
    choice=row['heat_recovery_active_choice']
    if choice=='predictive_passive_component':
        return 'Návrhová η komponenty: '+f"{row['nominal_component_heat_recovery_efficiency']:.3f}".replace('.',',')
    if choice=='externally_prescribed_supply':return 'Předepsaná Tsup; η nezadána'
    if choice=='legacy_scalar':return f"{row['declared_heat_recovery_efficiency']:.3f}".replace('.',',')
    if choice=='source_bound_active_AHU':return 'Hodinová aktivní VZT; vlastní bilance'
    if choice=='source_documented_absent':return 'ZZT není instalováno'
    if choice=='source_bound_detailed_recovery':return 'ZZT skutečných jednotek; hodinová bilance'
    raise ValueError('Neznámá aktivní větev vykázání ZZT.')


def ventilation_recovery_notes(row,systems):
    """Use the actual active source, never an inherited passive annotation.

    The active composer deliberately keeps the fan/nameplate row but replaces
    its recovery choice. Its old passive label, nominal eta and source are no
    longer the selected recovery method and cannot describe that installation.
    """
    if not row['present'] or row['heat_recovery_active_choice']=='legacy_scalar':return []
    if row['heat_recovery_active_choice']=='source_bound_detailed_recovery':
        ids=row.get('physical_unit_ids');matches=[a for a in systems.get('active_AHU',[])if a['system_id']==row.get('active_system_id')and a['source_profile_sha256']==row.get('active_AHU_source_profile_sha256')and a.get('physical_device_id')in(ids or [])]
        if not ids or len(set(ids))!=len(ids)or len(matches)!=len(ids)or not any(a.get('heat_recovery')for a in matches):
            raise ValueError('Hodinové ZZT nemá vlastní přesný inventář skutečných jednotek.')
        return [(active_ahu_heat_recovery_note(a)or 'Jednotka '+a['physical_device_id']+' nemá instalované ZZT.',
            a['heat_recovery']['source_basis']if a.get('heat_recovery')else a['source_basis'])for a in matches]
    if row['heat_recovery_active_choice']=='source_documented_absent':
        from .penb_detailed_ahu_models import METHOD
        matches=[a for a in systems.get('active_AHU',[])if a['system_id']==row.get('active_system_id')and a['source_profile_sha256']==row.get('active_AHU_source_profile_sha256')]
        ids=row.get('physical_unit_ids')
        if (not isinstance(ids,list)or len(set(ids))!=len(ids)or any(a.get('generation_method')!=METHOD for a in matches)
                or set(ids)!={a.get('physical_device_id')for a in matches if row['zone_id']in a.get('recipient_room_ids',[])}):
            raise ValueError('Detailed recovery absence lacks its own physical-unit/recipient source inventory.')
        return [('Zdrojově doložená jednotka bez zpětného získávání tepla; skutečné proudy přívodu a odvodu se vyhodnocují samostatně.',a['source_basis'])for a in matches if a['physical_device_id']in ids]
    if row['heat_recovery_active_choice']!='source_bound_active_AHU':
        return [(row['heat_recovery_parameter_label']+'. '+row['heat_recovery_limitation'],
                 row['heat_recovery_source_basis'])]
    matches=[a for a in systems.get('active_AHU',[]) if a['system_id']==row.get('active_system_id')
        and a['source_profile_sha256']==row.get('active_AHU_source_profile_sha256')]
    if len(matches)!=1:raise ValueError('Aktivní větev ZZT nemá jednoznačný skutečný zdroj VZT.')
    zones=[z for z in matches[0]['zones'] if z['zone_id']==row['zone_id']]
    if len(zones)!=1:raise ValueError('Aktivní větev ZZT nemá jednoznačnou skutečnou zónu VZT.')
    zone=zones[0];basis=zone['recovery_source_basis']
    if not basis or not all(basis.get(k) for k in ('title','locator','sha256')):
        raise ValueError('Aktivní větev ZZT postrádá vlastní zdroj provozních parametrů.')
    shown=lambda value:f'{value:.3f}'.replace('.',',')
    return [('Zdrojově vázaná hodinová aktivní VZT; provozní teplotní parametr '+
        shown(zone['sensible_operating_effectiveness'])+' a vlhkostní parametr '+
        shown(zone['moisture_operating_effectiveness'])+'. Teplota a vlhkost přívodu mají vlastní '
        'hodinovou bilanci. Tyto provozní parametry se nezaměňují s jmenovitou účinností '
        'pasivní komponenty ani s ročním referenčním ηH,hr,R.',basis)]


def active_ahu_label(row):
    return row['system_id']+(' / '+row['physical_device_id']if row.get('physical_device_id')else '')


def active_ahu_recirculation_frost_note(row):
    notes=[]
    for device in (row.get('recirculation') or {}).get('devices',[]):
        upstream=device.get('upstream_frost_return')
        if upstream is not None:
            notes.append(
                f"Recirkulace {device['physical_device_id']} před výměníkem pro protimrazovou ochranu. "
                f"Přívod výměníkem {upstream['annual_supply_through_core_m3']:.0f} m³/rok, "
                f"odvod výměníkem {upstream['annual_extract_through_core_m3']:.0f} m³/rok. "
                f"Počet hodin pod doloženou mezí odpadního vzduchu "
                f"{upstream['hours_with_unmet_frost_limit']}."
            )
            if upstream.get('effectiveness_source')=='documented_dry_40_43_curve_on_actual_core_flows':
                notes[-1]+=' Účinnost vychází z doložené výrobkové křivky při skutečných průtocích.'
            if (wet:=upstream.get('moisture_recovery')) is not None:
                notes[-1]+=(
                    f" Přenos vody výměníkem {wet['signed_water_transfer_kg']:.3f} kg/rok. "
                    f"Pomocná elektřina {wet['auxiliary_electricity_kwh']:.3f} kWh/rok je zahrnuta do větrání."
                )
            if (loop:=upstream.get('liquid_loop')) is not None:
                notes[-1]+=(
                    f" Kapalinový okruh předal {upstream['annual_actual_core_sensible_heat_kwh']:.3f} kWh/rok. "
                    f"Elektřina čerpadla {loop['pump_auxiliary_electricity_kwh']:.3f} kWh/rok je zahrnuta do větrání."
                )
            if (speed:=upstream.get('rotor_speed')) is not None:
                notes[-1]+=(
                    f" Nejvyšší dosažené otáčky {speed['maximum_attained_rpm']:.2f} min⁻¹. "
                    "Požadavek D.2 vychází ze stavu před protimrazovou směsí."
                )
            if (other:=upstream.get('other_control')) is not None:
                notes[-1]+=(
                    f" Řízený obtok OTHER, podíl vzduchu jádrem "
                    f"{other['minimum_recovery_air_path_fraction']:.1%} až "
                    f"{other['maximum_recovery_air_path_fraction']:.1%} za "
                    f"{other['evaluated_hours']} hodin."
                )
        frost=device.get('frost_protection')
        if frost is None:
            continue
        method={'DIRECT':'přímé odmrazování','INDIRECT_PREHEAT':'elektrický předehřev',
            'INDIRECT_BYPASS':'nepřímý obtok'}[frost['method']]
        notes.append(
            f"Recirkulace {device['physical_device_id']}, {method}. Čerstvý proud výměníkem "
            f"{frost['annual_core_air_m3']:.0f} m³/rok. Zpětné získávání tepla podle 77 "
            f"{frost['recovered_sensible77_kwh']:.3f} kWh/rok, teplo vratného proudu podle 79 "
            f"{frost['recirculated_sensible79_kwh']:.3f} kWh/rok. Skutečná elektřina předehřevu "
            f"{frost['actual_electricity90_kwh']:.3f} kWh/rok je zahrnuta do větrání."
        )
    return ' '.join(notes)


def active_ahu_heat_recovery_note(row):
    source=row.get('heat_recovery')
    if source is None:return None
    from .penb_detailed_heat_recovery import METHOD
    from .penb_rotary_heat_recovery import METHOD as ROTARY_METHOD
    from .penb_liquid_loop_recovery import METHOD as LOOP_METHOD
    from .penb_other_heat_recovery import METHOD as OTHER_METHOD
    if source.get('method')not in (METHOD,ROTARY_METHOD,LOOP_METHOD,OTHER_METHOD)or source.get('recovered_heat_already_in_air_not_second_M2_or_M3')is not True or source.get('extract_fan_heat_is_subset_of_same_fan_electricity')is not True:
        raise ValueError('Hodinové ZZT nemá vlastní současný tepelný a ventilátorový účet.')
    a=source['annual'];keys=('signed_recovered_sensible_heat_kwh','signed_recovered_latent_heat_kwh','signed_recovered_total_heat77_kwh','recovered_heating_kwh','recovered_cooling_kwh','extract_upstream_fan_air_heat_kwh')
    modular=source['product'].get('air_boundary','').startswith('normative_M5_ports_')
    if modular!=(source.get('exterior_exhaust_physics_claimed')is False)or(modular and source.get('maximum_heat_exchange_residual_kwh')is not None):
        raise ValueError('Vykázaná hranice vnějšího odpadního proudu neodpovídá skutečně zvolené zdrojové metodě.')
    if any(type(a.get(k))not in(int,float)or not math.isfinite(a[k])for k in keys)or min(a[k]for k in keys[3:])<0:
        raise ValueError('Hodinové ZZT nemá konečné vlastní roční operandy.')
    if not math.isclose(a['signed_recovered_total_heat77_kwh'],a['recovered_heating_kwh']-a['recovered_cooling_kwh'],rel_tol=1e-10,abs_tol=1e-8)or not math.isclose(a['signed_recovered_total_heat77_kwh'],a['signed_recovered_sensible_heat_kwh']+a['signed_recovered_latent_heat_kwh'],rel_tol=1e-10,abs_tol=1e-8):
        raise ValueError('Roční ZZT nemá uzavřený vlastní podepsaný tepelný součet77.')
    if source.get('method')==ROTARY_METHOD:
        from .penb_humidity_path import AHU_EVAPORATION_KWH_KG
        keys_rotor=('rotor_auxiliary_electricity88a_kwh','signed_recovered_water_kg')
        if any(type(a.get(k))not in(int,float)or not math.isfinite(a[k])for k in keys_rotor)or a['rotor_auxiliary_electricity88a_kwh']<0 or not math.isclose(a['signed_recovered_latent_heat_kwh'],AHU_EVAPORATION_KWH_KG*a['signed_recovered_water_kg'],rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError('Rotační ZZT nemá samostatný konečný motorový a latentní vodní účet.')
        rotary_preheat=source.get('rotary_indirect_preheat')
        if (source['product']['frost_protection']['method']=='INDIRECT_PREHEAT')!=(rotary_preheat is not None):
            raise ValueError('Rotační předehřev nemá vlastní společný výkaz34/D2/47/88a/90.')
        if rotary_preheat is not None:
            from .penb_rotary_heat_recovery import Source as RotarySource
            rp=RotarySource.model_validate(source['product']);counts=rotary_preheat.get('branch_hours',{});gap=rotary_preheat.get('maximum_abs_requested_minus_attained_raw_core_k')
            allowed={'off_no_two_sided_flow','stopped'}|({'fixed_NO_CTRL'}if rp.heat_recovery_control=='NO_CTRL'else {'maximum','modulating_literal_D2'})
            if not isinstance(counts,dict)or not set(counts)<=allowed or any(type(v)is not int or v<0 for v in counts.values())or sum(counts.values())!=8760 or rotary_preheat.get('active34_hours')!=8760-counts.get('off_no_two_sided_flow',0)or type(gap)not in(int,float)or not math.isfinite(gap)or gap<0:
                raise ValueError('Rotační D2/47 nemá úplné skutečné roční větve a rozdíl dosaženého stavu.')
            if rotary_preheat.get('boundary')!=rp.indirect_preheat_control_boundary or rotary_preheat.get('request_boundary')!=rp.indirect_preheat_request_boundary or any(rotary_preheat.get(k)is not True for k in ('literal_D2_ODApreh_and_actual_frost_state_separate','D5_saturation_uses_outdoor_temperature_as_printed','same_actual47_and_no_second_90_purchase','no_invented_external_NOCTRL_target','full_capability_probe_not_second_water_or_energy'))or rotary_preheat.get('independent_normative_acceptance')is not False:
                raise ValueError('Rotační výkaz zaměnil normový D2/D5 stav, zdvojil energii nebo převzal neověřenou přejímku.')
    if source.get('method')==LOOP_METHOD and (type(a.get('pump_auxiliary_electricity88b_kwh'))not in(int,float)or not math.isfinite(a['pump_auxiliary_electricity88b_kwh'])or a['pump_auxiliary_electricity88b_kwh']<0):
        raise ValueError('Kapalinové ZZT nemá samostatný konečný čerpadlový účet.')
    if source.get('method')==LOOP_METHOD:
        from .penb_liquid_loop_recovery import Source as LoopSource
        product_loop=LoopSource.model_validate(source['product']);combined=source.get('indirect_preheat_pump')
        if (product_loop.frost_protection.preheater is not None)!=(combined is not None):
            raise ValueError('Kapalinový předehřev nemá vlastní propojenou knihu47/77/88/90.')
        if combined is not None:
            free=combined.get('annual_actual_free_recovery_transfer_for_capacity_kwh')
            if combined.get('boundary')!=product_loop.indirect_preheat_pump_boundary or combined.get('source_maximum_free_recovery_output_kw')!=product_loop.maximum_free_recovery_output_kw or combined.get('source_maximum_formal77_output_for88b_kw')!=product_loop.maximum_recovery_output_kw or type(free)not in(int,float)or not math.isfinite(free)or not math.isclose(free,a.get('actual_free_extract_recovery_sensible_heat_kwh',float('nan')),rel_tol=1e-10,abs_tol=1e-8)or any(combined.get(k)is not True for k in ('purchased_preheat_not_misclassified_as_free_recovery_capacity','formal77_including_preheat_used_for_literal88b')):
                raise ValueError('Kapalinové88b zaměnilo formální77 s vlastním volným přenosem nebo zdědilo nedoloženou výkonovou mez.')
    if source.get('method')==OTHER_METHOD:
        from .penb_other_heat_recovery import B7_DEFAULT, Source
        from .penb_humidity_path import AHU_EVAPORATION_KWH_KG
        product45b=Source.model_validate(source['product'])
        b7_other=product45b.moisture_method==B7_DEFAULT
        if b7_other:
            if (source.get('informative_B7_default_used') is not True
                or a.get('signed_recovered_water_kg') != 0.
                or a.get('signed_recovered_latent_heat_kwh') != 0.):
                raise ValueError('Výchozí volba B.7 pro OTHER nemá nulový roční přenos vlhkosti.')
        elif 'informative_B7_default_used' in source:
            raise ValueError('Výrobková funkce 45b nemůže současně používat výchozí B.7.')
        if source.get('manufacturer_moisture_function45b_source_owned')is not (not b7_other) or source.get('rotor_motor_or_pump_inferred')is not False or type(a.get('signed_recovered_water_kg'))not in(int,float)or not math.isfinite(a['signed_recovered_water_kg'])or not math.isclose(a['signed_recovered_latent_heat_kwh'],a['signed_recovered_water_kg']*AHU_EVAPORATION_KWH_KG,rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError('OTHER nemá vlastní doloženou funkci45b a shodný vodní/latentní účet77.')
        controlled45b=product45b.controlled_moisture_function is not None
        other_frost=source.get('OTHER_frost_control')
        if (product45b.frost_control_boundary is not None)!=(other_frost is not None):
            raise ValueError('Protimrazová ochrana OTHER potřebuje vlastní roční účet 34/39/44.')
        if other_frost is not None:
            active_hours=other_frost.get('active_request_hours')
            has_map=product45b.frost_moisture_function is not None
            if (other_frost.get('boundary')!=product45b.frost_control_boundary
                or type(active_hours) is not int or not 0<=active_hours<=8760
                or other_frost.get('capability_probe_used_no_second_energy_or_water') is not True
                or other_frost.get('attained_inlet_map_used') is not has_map
                or other_frost.get('same_attained_inlet_and_original_44_water') is not (True if has_map else None)):
                raise ValueError('Protimrazový účet OTHER nedokládá vlastní stav jádra a správný přenos vlhkosti.')
        if controlled45b:
            paths=source.get('actual_recovery_air_path_fraction_range')
            if not isinstance(paths,list)or len(paths)!=2 or any(type(v)not in(int,float)or not math.isfinite(v)or not 0<=v<=1 for v in paths)or paths[0]>paths[1]or any(source.get(k)is not True for k in ('controlled_manufacturer45b_used','same_actual39_product_for_moisture45b'))or source.get('proportional_thermal_to_moisture_bypass_inferred')is not False:
                raise ValueError('Řízený OTHER nemá vlastní společnou45b a skutečný obtok39, nebo odvozuje vodu z tepelné účinnosti.')
        elif any(k in source for k in ('controlled_manufacturer45b_used','same_actual39_product_for_moisture45b','actual_recovery_air_path_fraction_range')):
            raise ValueError('NO_CTRL OTHER nesmí zdědit jiný řízený výrobek45b.')
    allocation=source.get('fan_pressure_allocation89')
    if allocation is not None:
        from .penb_liquid_loop_recovery import FanPressureAllocation,fan_allocation
        spec=FanPressureAllocation.model_validate(allocation['source']);actual=row['annual_physical_unit']['total_fan_electricity_kwh']
        expected=fan_allocation(spec,existing_fan_electricity_kwh=actual)['allocated_recovery_fan_electricity89_kwh']
        if allocation.get('additional_purchased_electricity_kwh')!=0. or allocation.get('already_in_same_fan_book')is not True or not math.isclose(allocation['annual_allocated_fan_electricity_kwh'],expected,rel_tol=1e-10,abs_tol=1e-8)or not math.isclose(allocation['annual_existing_fan_electricity_kwh'],actual,rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError('89 není doloženou částí stejného již započteného účtu ventilátorů.')
    quantity_note=active_ahu_prescribed_recovery_energy_note(row)
    preheat_note=active_ahu_frost_preheat_note(row)
    extract_fan_note=active_ahu_extract_fan_layout_note(row)
    shown=lambda n:f'{n:.3f}'.replace('.',',')
    return ('ZZT jednotky '+row['physical_device_id']+': návrhová účinnost výrobku '+shown(source['product']['nominal_temperature_effectiveness'])+
        '; hodinové opravy průtoku a rychlosti 40–43, regulace '+{'NO_CTRL':'bez regulace ZZT','controlled_bypass':'řízený obtok','SPEED_from_defining_D1':'otáčkami podle definujícího vztahu D.1','controlled_liquid_loop':'řízený kapalinový okruh'}[source['product']['heat_recovery_control']]+', protimrazová metoda '+{'source_documented_frost_free_domain':'doložená oblast bez námrazy','DIRECT':'přímé odmrazování podle výrobku','INDIRECT_BYPASS':'nepřímá ochrana obtokem','INDIRECT_PREHEAT':'nepřímý předehřev47b'}[source['product']['frost_protection']['method']]+
        ('. Formální teplo77 'if preheat_note else '. Získané teplo ')+shown(a['recovered_heating_kwh']/1000)+' MWh/rok, '+('formální chlad77 'if preheat_note else 'získaný chlad ')+shown(a['recovered_cooling_kwh']/1000)+
        ' MWh/rok. Účinek je v přívodním vzduchu a nepřičítá se podruhé do M2 ani do energie zdroje. Teplo odvodního ventilátoru je částí stejné jednou účtované elektřiny. Jmenovitá účinnost není ročním českým referenčním parametrem.'+
        (' Použitý zdrojový výklad řízených39b–d nebo48c vyžaduje samostatné normové ověření; nejde o potvrzenou opravu ČSN.'if source.get('controlled39_or_indirect48_interpretation_review_required')else '')+
        (' Rotační výměník má vlastní přenos vody '+shown(a['signed_recovered_water_kg'])+' kg/rok a pomocnou elektřinu pohonu '+shown(a['rotor_auxiliary_electricity88a_kwh']/1000)+' MWh/rok, zahrnutou jednou do větrání. Voda se odebírá ze stejného odpadního proudu, nikoli z dodatečného zvlhčovače.'if source.get('method')==ROTARY_METHOD else '')+
        (' Protimrazová větev zachovává tištěný vstup D.2 před protimrazovým předehřevem a venkovní teplotu pro D.5 až D.7. Skutečný stav jádra používá dosažený výkon tělesa; největší rozdíl proti požadavku jádra je '+shown(rotary_preheat['maximum_abs_requested_minus_attained_raw_core_k'])+' K. Výpočet plné schopnosti podle34 ani příprava otáček nevytvářejí druhou spotřebu, vlhkost nebo domyšlenou teplotu NO_CTRL.'if source.get('method')==ROTARY_METHOD and rotary_preheat is not None else '')+
        ((' Pro vlhkostní přenos výměníku OTHER je zvolena informativní výchozí hodnota podle B.7. Roční přenos vody je nulový.' if b7_other else ' Nerotační výrobek OTHER používá vlastní doloženou funkci45b '+('podle skutečné rychlosti43 a skutečného obtoku39; vlhkostní účinnost se nepřebírá jako poměr tepelné účinnosti'if controlled45b or product45b.frost_moisture_function is not None else 'podle skutečné rychlosti43')+'; roční přenos vody je '+shown(a['signed_recovered_water_kg'])+' kg. Nepřebírá rotační přílohuD ani neexistující rotorový motor či čerpadlo. Samostatný skutečný přenos vody již mění přívod, nejde o další pokojový zvlhčovač.') if source.get('method')==OTHER_METHOD else '')+
        (' Protimrazová mapa OTHER používá dosaženou vstupní teplotu a vztah 44 zachovává vlhkost z ODApreh. Doklad volby A.7 patří k zadání.' if source.get('method')==OTHER_METHOD and product45b.frost_moisture_function is not None else '')+
        (' Shoda výpočtu otáček D.1 a D.3 je ověřena podle ČSN EN 16798-5-1:2020, str. 63.'
         if source.get('csn_511613_d1_d3_equivalence_verified') else
         ' Zdrojové řízení kontroluje definující vztah D.1. Přejímka této volby v uloženém výsledku není doložena.'
         if source.get('defining_D1_speed_interpretation_review_required') else '')+
        (' Kapalinový okruh má vlastní měrnou elektřinu čerpadla '+shown(source['product']['specific_pump_energy'])+' '+source['product']['specific_pump_energy_unit'].replace('m3','m³')+
         ' a pomocnou elektřinu88b '+shown(a['pump_auxiliary_electricity88b_kwh']/1000)+' MWh/rok, započtenou jednou do větrání. Při zpětném získávání chladu zůstává v tištěné88b podepsané Q a minimum částečného zatížení.'if source.get('method')==LOOP_METHOD else '')+
        (' Při současném předehřevu používá88b formální77 včetně nakoupeného tepla. Samotný výměník má oddělenou doloženou mez volného přenosu '+shown(product_loop.maximum_free_recovery_output_kw)+' kW; jmenovatel88b je doložen samostatně jako '+shown(product_loop.maximum_recovery_output_kw)+' kW. Předehřívač ani čerpadlo nejsou druhým zdrojem téhož tepla.'if source.get('method')==LOOP_METHOD and combined is not None else '')+
        (' Část elektřiny ventilátorů připadající na tlak ZZT podle89 je '+shown(allocation['annual_allocated_fan_electricity_kwh']/1000)+' MWh/rok; je již v celkovém účtu ventilátorů, nejde o další dodanou energii.'if allocation is not None else '')+
        (' Zvolená normová hranice M5 podle tabulky4 vykazuje přívod, zdrojové energie a celkovou odcházející vodu. Fázové rozdělení vnějšího odpadního proudu na páru, kapalinu či led není řešeno; suchý odpadní teplotní odhad je diagnostika, nikoli potvrzený fyzický výstup nebo důkaz jeho kondenzace.'if source.get('exterior_exhaust_physics_claimed')is False else '')+
        (' '+preheat_note if preheat_note else '')+(' '+extract_fan_note if extract_fan_note else '')+(' '+quantity_note if quantity_note else ''))



def active_ahu_prescribed_recovery_energy_note(row):
    hr=row.get('heat_recovery',{});book=hr.get('prescribed_energy77')
    if book is None:return None
    from .penb_humidity_path import AHU_EVAPORATION_KWH_KG
    from .penb_recovery_flow_correction import Source,factors
    correction=Source.model_validate(row['recovery_flow_correction']['source'])
    owned_rca=correction.recirculation is not None
    if owned_rca:
        from .penb_prescribed_recirculation import reported38
        from .penb_active_ahu_models import digest
        expected=reported38(correction,row['recovery_flow_correction'])
        if book.get('actual38_sha256')!=digest(expected):raise ValueError('77 nepřevzala totožný hodinový účet38.')
    else:expected=[factors(correction,k)['outdoor_factor_after_recovery']for k in range(8760)]
    if book.get('actual38_range')!=[min(expected),max(expected)]or any(book.get(k)is not True for k in ('same_actual38_and_raw_core_states','base_producer_book_retained','not_extra_M2_or_M3_heat','not_a_microscopic_exhaust_water_claim')):
        raise ValueError('Množství77 nemá stejný vlastní38, skutečné stavy nebo oddělený výrobkový účet.')
    a=hr['annual'];base=hr.get('base_producer_annual');m=book['annual'];rho=book.get('air_density_kg_m3');cp=book.get('air_capacity_kwh_kgk')
    vals=[rho,cp,*m.values(),*(base.values()if isinstance(base,dict)else [])]
    if not isinstance(base,dict)or not base or any(type(v)not in(int,float)or not math.isfinite(v)for v in vals)or min(rho,cp)<=0:
        raise ValueError('77 postrádá konečné vlastní roční operandy a základní výrobkovou knihu.')
    close=lambda x,y:math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-8)
    if m['prescribed_recovery_air_volume_m3']<0 or not close(a['signed_recovered_sensible_heat_kwh'],rho*cp*m['volume_temperature_difference_m3_k'])or not close(a['signed_recovered_water_kg'],rho*m['volume_humidity_difference_m3'])or not close(a['signed_recovered_latent_heat_kwh'],AHU_EVAPORATION_KWH_KG*a['signed_recovered_water_kg']):
        raise ValueError('Normové množství77 neodpovídá vlastním hodinovým průtokům a rozdílům stavů.')
    if 'specific_pump_energy'in hr['product']and book.get('same_prescribed77_and_actual38_in_pump88b')is not True:
        raise ValueError('Čerpadlo88b nepřevzalo stejné normové77/38.')
    rc=row['recovery_flow_correction'].get('prescribed_energy79',{})
    if rc.get('installed')is not owned_rca or(not owned_rca and rc.get('annual_signed_prescribed_energy_kwh')!=0.)or rc.get('absent_RCA_not_inferred_from_leakage_coefficient')is not True:
        raise ValueError('Neinstalovaná RCA nesmí vyrábět energii79 z netěsnostního činitele.')
    if owned_rca:
        if (rc.get('actual38_sha256')!=digest(expected)or rc.get('air_density_kg_m3')!=rho or rc.get('air_capacity_kwh_kgk')!=cp
            or not close(rc['annual_signed_prescribed_energy_kwh'],rho*cp*rc['volume_temperature_difference_m3_k'])):
            raise ValueError('Instalovaná recirkulace79 není stejným hodinovým38 a podepsaným tepelným účtem.')
    ground=row.get('ground_air_preheater')
    if ground is not None:
        g=ground.get('prescribed_energy76',{})
        if type(g.get('annual_signed_prescribed_energy_kwh'))not in(int,float)or not math.isfinite(g['annual_signed_prescribed_energy_kwh'])or any(g.get(k)is not True for k in ('same_actual38_and_ODApreh_state','C1_base_performance_not_silently_rescaled','not_an_additional_generator_input')):
            raise ValueError('Zemní76 nemá vlastní38/ODApreh nebo zdvojuje zdrojovou energii.')
    return ('Normové množství77 používá skutečný činitel38 a stav samotného jádra před směšováním36. Základní výrobková bilance je zachována samostatně; vykázaná normová voda není tvrzením o mikroskopickém odpadním proudu. '+
        ('Instalovaná recirkulace79 má vlastní totožný hodinový činitel38 a není dalším nákupem energie.'if owned_rca else 'Bez instalované recirkulace je79 nulová.')+
        ' Zemní76 a diagnostika90 nejsou dalšími nákupy energie.')


def active_ahu_extract_adiabatic_note(row):
    book=row.get('extract_adiabatic_cooling')
    if book is None:return None
    from .penb_extract_adiabatic import Source
    source=Source.model_validate(book['source']);a=book['annual']
    if book.get('after_fan_51_interpretation_review_required')!=(source.temperature_symbols_interpretation=='source_declared51_52_on_actual_after_fan_state_normative_review_required'):
        raise ValueError('Odvodní51 nesmějí skrýt odlišný zdrojový výklad distribuce a horního ventilátoru.')
    keys=('requested_evaporation_kg_h','actual_evaporated_water_kg_h','unmet_evaporation_kg_h',
        'signed_extract_sensible_change_kwh','existing_auxiliary_allocation_kwh','additional_electricity_kwh')
    if any(type(a.get(k))not in(int,float)or not math.isfinite(a[k])for k in keys)or any(a[k]<0 for k in keys if k!='signed_extract_sensible_change_kwh'):
        raise ValueError('Odvodní51/52 nemají vlastní konečnou vodní a pomocnou knihu.')
    if not math.isclose(a['requested_evaporation_kg_h'],a['actual_evaporated_water_kg_h']+a['unmet_evaporation_kg_h'],rel_tol=1e-10,abs_tol=1e-8)or a['signed_extract_sensible_change_kwh']>0 or a['additional_electricity_kwh']!=0.:
        raise ValueError('Odvodní51/52 nemají uzavřenou skutečnou kapacitu nebo zdvojují pomocnou elektřinu.')
    if any(book.get(k)is not True for k in ('actual_water_to_same_extract_before_HR','auxiliary_already_in_same_unit87','same_fan_heat_once')):
        raise ValueError('Odvodní51/52 postrádají stejný skutečný odvodní a ventilátorový okraj.')
    shown=lambda n:f'{n:.3f}'.replace('.',',')
    return ('Nepřímé adiabatické chlazení odvodu51/52: zařízení '+source.physical_evaporator_id+
        ', skutečný odpar '+shown(a['actual_evaporated_water_kg_h'])+' kg/rok, nesplněná odpařovací kapacita '+
        shown(a['unmet_evaporation_kg_h'])+' kg/rok. Voda vstupuje před stejné ZZT na odvodní straně; není druhým zvlhčovačem místností.'+
        ' Mokrá teplota se iteruje z výslovně zvolené kapalné psychrometrické bilance se stejnou ISO křivkou sytosti; ledová oblast se nepředstírá.'+
        ' Pomocná elektřina '+shown(a['existing_auxiliary_allocation_kwh']/1000)+' MWh/rok je částí téhož účtu87, teplo ventilátoru je započteno jednou.'+
        (' Zdrojový výklad51 po ohřevu horním ventilátorem vyžaduje samostatné normové ověření; není doslovnou tištěnou distribucí51.'if book.get('after_fan_51_interpretation_review_required')else '')+
        ' Tato komponenta nepotvrzuje nezávislou normovou přejímku celého PENB.')


def active_ahu_extract_fan_layout_note(row):
    hr=row.get('heat_recovery',{});p=hr.get('product',{});fraction=p.get('extract_downstream_fan_air_heat_fraction')
    if fraction is None:
        if hr.get('downstream_extract_fan_is_same_existing_extract_fan'):raise ValueError('Odvodní ventilátor za ZZT nemá vlastní zdroj.')
        return None
    h=hr['annual'];heat=h.get('extract_downstream_fan_air_heat_kwh');existing=row['annual_physical_unit']['extract_fan_electricity_kwh']
    if not p.get('fan_layout','').endswith('_ETA_fan_downstream_of_recovery')or p.get('extract_upstream_fan_air_heat_fraction')!=0. or type(fraction)not in(int,float)or not math.isfinite(fraction)or not 0<=fraction<=1 or type(heat)not in(int,float)or not math.isfinite(heat)or heat<0 or h['extract_upstream_fan_air_heat_kwh']!=0. or not math.isclose(heat,existing*fraction,rel_tol=1e-10,abs_tol=1e-8)or any(hr.get(key)is not True for key in ('downstream_extract_fan_heat_not_recovered_into_supply','downstream_extract_fan_is_same_existing_extract_fan')):
        raise ValueError('Teplo ventilátoru za ZZT neodpovídá témuž již účtovanému ventilátoru nebo se započítalo před výměníkem.')
    return ('Odvodní ventilátor je za ZZT podle31b. Jeho teplo '+_client_number(heat/1000)+
        ' MWh/rok odchází s odpadním vzduchem a nevstupuje do přívodu, požadavku47b ani získaného tepla77; nejde o další ventilátor nebo další nakoupenou elektřinu.')


def active_ahu_recovery_correction_note(row):
    b=row.get('recovery_flow_correction')
    if b is None:return None
    from .penb_recovery_flow_correction import Source,factors
    source=Source.model_validate(b['source']);a=b['annual'];bounds=b['normative_outdoor_factor38_range']
    owned_rca=source.recirculation is not None
    if owned_rca:
        from .penb_prescribed_recirculation import reported38
        expected=reported38(source,b)
    else:expected=[factors(source,k)['outdoor_factor_after_recovery']for k in range(8760)]
    if bounds!=[min(expected),max(expected)]:raise ValueError('Vykázaná35c/38 neodpovídá vlastním koeficientům zdroje nebo byla oříznutá.')
    if any(type(v)not in(int,float)or not math.isfinite(v)for v in a.values())or min(a[k]for k in a if k not in('standardized_internal_mixing_water_kg','standardized_internal_mixing_sensible_kwh'))<0:
        raise ValueError('Normové korekce25–38 nemají vlastní konečný proudový a vodní účet.')
    if len(bounds)!=2 or any(type(x)not in(int,float)or not math.isfinite(x)or(x<0 if owned_rca else x<=0)for x in bounds)or bounds[0]>bounds[1]or any(b.get(k)is not True for k in ('same_fan72_already_in_ventilation_once','core77_not_replaced_by_apparent_mixing_heat','standardized_cut_is_not_extra_room_humidifier'))or b.get('whole_physical_internal_paths_claimed')is not False:
        raise ValueError('25–38 zaměnily normové M5 korekce se skutečnými vnitřními cestami nebo druhým zdrojem.')
    extra=''
    core35=b.get('minimum35_core_corrections')
    if core35 is not None:
        minimum=[factors(source,k)['minimum_outdoor_factor35c']for k in range(8760)]if owned_rca else expected
        if core35.get('factor_range')!=[min(minimum),max(minimum)]or any(core35.get(k)is not True for k in ('same_owned35_factor_in41_43_and_rotary_D8','not_implicitly_reset_to_one')):
            raise ValueError('Jádro41/43 nebo rotačníD.8 nepřevzaly stejný vlastní činitel35 jako směšování.')
        extra+=' Tentýž vlastní činitel35 vstupuje také do poměru průtoků41, skutečné rychlosti43 a při použití rotačního jádra doD.8/D.9; není zde skrytě nahrazen jedničkou.'
    controlled=b.get('controlled34_36b');adiabatic=b.get('adiabatic50')
    if (controlled is not None)!=(source.controlled_temperature_interpretation is not None)or(adiabatic is not None)!=(source.adiabatic50_interpretation is not None):
        raise ValueError('Výkaz34/36b nebo50 neodpovídá vlastní doložené volbě zdroje.')
    def count(value):return type(value)is int and 0<=value<=8760
    def nonnegative(value):return type(value)in(int,float)and math.isfinite(value)and value>=0
    if controlled is not None:
        n=controlled.get('active_control_hours');residual=controlled.get('maximum_actual_post36_residual_k')
        ranges=[controlled.get(k)for k in ('requested_post36b_range_c','actual_core39_request_range_c')]
        valid_ranges=all((v is None if n==0 else isinstance(v,list)and len(v)==2 and all(type(x)in(int,float)and math.isfinite(x)for x in v)and v[0]<=v[1])for v in ranges)
        if not count(n)or not nonnegative(residual)or not valid_ranges or any(controlled.get(k)is not True for k in ('full_thermal_probe_is_not_second_energy_input','actual_partials_and_core_request_chained_once'))or controlled.get('independent_normative_choice_accepted')is not owned_rca:
            raise ValueError('Řízená34/36b nemá vlastní dosažený stav, oddělený požadavek39 nebo přiznaný výklad.')
        extra+=(' Řízená34/36b zachovává tištěný požadavek34 na jádro39 a omezení38; nedosažený požadavek převezme skutečný navazující registr. 'if owned_rca else ' Řízená34/36b převádí výsledný požadavek na port samotného jádra39 přes tutéž35c; ')+str(n)+' aktivních hodin, největší rozdíl dosaženého stavu od požadavku '+_client_number(residual)+' K. Plná tepelná sonda neurčuje druhý nákup energie; skutečná regulace a její teplotní citlivost se účtují jednou.'+(''if owned_rca else ' Výklad plné účinnosti a převodu36b/39 vyžaduje samostatné normové ověření.')
    if adiabatic is not None:
        if not count(adiabatic.get('active_cooling_hours'))or not nonnegative(adiabatic.get('unserved_free_cooling50_sensible_kwh'))or any(adiabatic.get(k)is not True for k in ('actual51_52_preserved_not_replaced_by_ideal50','residual_is_request_to_real_downstream_coil_not_extra_free_cold'))or adiabatic.get('independent_normative_choice_accepted')is not False:
            raise ValueError('Adiabatická50 nahrazuje skutečný51/52 ideálním chladem nebo skrývá nedosažený požadavek.')
        extra+=' Adiabatická50 zachovává skutečně dosažený stav51/52; chybějící citelný chlad '+_client_number(adiabatic['unserved_free_cooling50_sensible_kwh']/1000)+' MWh/rok je požadavek na skutečný navazující chladič, nikoli další bezplatný chlad nebo automaticky konečné nesplnění přívodu.'
    return ('Normové korekce ZZT25/26,'+('35a/b,'if owned_rca else '35c,')+('36/37/38'if controlled is not None or adiabatic is not None else '36a/37/38')+': '+source.recovery_type+', přívodní ventilátor '+source.SUP_FAN_LOC+
        ', odvodní '+source.ETA_FAN_LOC+'. Zdroj koeficientů '+source.coefficients.selection+
        ', normový činitel venkovního vzduchu '+_client_number(bounds[0])+' až '+_client_number(bounds[1])+'. Hodnoty nad1 se neořezávají.'+
        ' Průtoky jsou jednou ve stejné72 elektřině; jádro77 a následná normová úprava stavu jsou oddělené. Podepsaný vodní řez '+
        _client_number(a['standardized_internal_mixing_water_kg'])+' kg/rok je standardizovaným M5 účtem, nikoli dalším pokojovým zvlhčovačem.'+
        ' Podepsaný citelný řez '+_client_number(a['standardized_internal_mixing_sensible_kwh']/1000)+' MWh/rok se nepřičítá jako další nákup M3 nebo přímý zisk M2.'+
        ' Neprohlašuje měřené mikroskopické úniky/carryover/purge ani úplnou fyzikální bilanci vnějšího odpadního proudu; česká normová přejímka je samostatná.'+extra)


def active_ahu_supply_fan_position_note(row):
    b=row.get('supply_fan_position')
    if b is None:return None
    from .penb_supply_fan_position import Source
    source=Source.model_validate(b['source']);a=b['annual'];fraction=b.get('air_heat_fraction')
    keys=('actual_same_fan_electricity_kwh','actual_same_fan_air_heat_kwh','upstream32_heat_kwh','downstream70_heat_kwh','additional_purchased_electricity_kwh')
    if any(type(a.get(k))not in(int,float)or not math.isfinite(a[k])or a[k]<0 for k in keys)or type(fraction)not in(int,float)or not 0<=fraction<=1:
        raise ValueError('Přívodní ventilátor nemá vlastní konečný tepelný a elektrický účet.')
    close=lambda x,y:math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-8)
    if not close(a['actual_same_fan_electricity_kwh'],row['annual_physical_unit']['supply_fan_electricity_kwh'])or not close(a['actual_same_fan_air_heat_kwh'],a['actual_same_fan_electricity_kwh']*fraction)or not close(a['actual_same_fan_air_heat_kwh'],a['upstream32_heat_kwh']+a['downstream70_heat_kwh'])or a['additional_purchased_electricity_kwh']!=0.:
        raise ValueError('Stejné teplo nebo elektřina přívodního ventilátoru se započítaly dvakrát.')
    if (source.SUP_FAN_LOC=='UP_HR'and a['downstream70_heat_kwh']!=0.)or(source.SUP_FAN_LOC=='DOWN_HR'and a['upstream32_heat_kwh']!=0.)or any(b.get(k)is not True for k in ('same_fan72_already_in_ventilation_once','one_physical_position_interpretation_review_required')):
        raise ValueError('Poloha přívodního ventilátoru nemá stejný skutečný zdroj nebo skrývá neověřený výklad32/70.')
    return ('Přívodní ventilátor má zdrojově doloženou polohu '+source.SUP_FAN_LOC+
        ': teplo před ZZT32 '+_client_number(a['upstream32_heat_kwh']/1000)+' MWh/rok a za úpravou70 '+_client_number(a['downstream70_heat_kwh']/1000)+
        ' MWh/rok jsou části téhož motorového tepla. Elektřina72 je ve větrání jednou. Fyzikální výklad jediného umístění32/70 vyžaduje samostatné normové ověření; není neoznačenou opravou ČSN.')


def active_ahu_frost_preheat_note(row):
    hr=row.get('heat_recovery',{});p=hr.get('frost_preheater')
    if p is None:
        if hr.get('formal77_includes_frost_preheater_heat'):raise ValueError('Formální77 nemá vlastní předehřívač.')
        return None
    from .penb_ahu_frost_preheat import Source,uses_ground_inlet
    source=Source.model_validate(p['source']);a=p['annual']
    if source.model_dump(mode='json')!=hr['product']['frost_protection'].get('preheater')or hr.get('formal77_includes_frost_preheater_heat')is not True or any(p.get(k)is not True for k in
            ('useful_heat_already_in_air_not_second_M2_or_M3','electricity_once_in_same_ventilation_auxiliary87','actual_free_recovery_not_confused_with_formal77')):
        raise ValueError('Předehřívač nemá stejný vlastní tepelný a elektrický účet.')
    keys=('requested_useful_heat_kwh','actual_useful_heat_kwh','electricity90_kwh','unmet_useful_heat_kwh')
    if any(type(a.get(k))not in(int,float)or not math.isfinite(a[k])or a[k]<0 for k in keys):raise ValueError('Neplatné roční operandy předehřívače.')
    close=lambda x,y:math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-8)
    free=hr['annual'].get('actual_free_extract_recovery_sensible_heat_kwh')
    if type(free)not in(int,float)or not math.isfinite(free)or not close(a['actual_useful_heat_kwh'],a['electricity90_kwh'])or not close(a['requested_useful_heat_kwh'],a['actual_useful_heat_kwh']+a['unmet_useful_heat_kwh'])or not close(hr['annual']['signed_recovered_sensible_heat_kwh'],free+a['actual_useful_heat_kwh'])or a['electricity90_kwh']>row['annual_physical_unit']['auxiliary_ventilation_electricity_kwh']+1e-8:
        raise ValueError('Teplo předehřívače, skutečné získané teplo a formální77/elektřina90 se zaměnily.')
    diagnostic=p.get('prescribed90')
    ground_inlet=uses_ground_inlet(source)
    if ground_inlet:
        ground=row.get('ground_air_preheater',{});g=ground.get('prescribed_energy76',{})
        if diagnostic is None or diagnostic.get('same_ground_inlet_not_purchased_again')is not True or type(g.get('annual_signed_prescribed_energy_kwh'))not in(int,float)or not math.isfinite(g['annual_signed_prescribed_energy_kwh'])or any(g.get(k)is not True for k in ('same_actual38_and_ODApreh_state','C1_base_performance_not_silently_rescaled','not_an_additional_generator_input')):
            raise ValueError('Společný zemní/protimrazový zdroj nemá samostatnou76 a skutečnou elektřinu90.')
    if diagnostic is not None:
        literal=diagnostic.get('annual_literal_outdoor_reference_kwh');difference=diagnostic.get('annual_actual_minus_literal_kwh')
        if any(type(v)not in(int,float)or not math.isfinite(v)for v in (literal,difference))or not close(literal+difference,a['electricity90_kwh'])or diagnostic.get('actual_source_input_not_literal_diagnostic_counted_once')is not True:
            raise ValueError('Doslovná90 a skutečný vstup předehřívače byly zaměněny nebo započteny dvakrát.')
    return ('Samostatný přímý elektrický předehřívač má jmenovitý příkon '+_client_number(source.maximum_electric_input_kw)+
        ' kW; dodal '+_client_number(a['actual_useful_heat_kwh']/1000)+' MWh tepla a jeho stejná elektřina90 '+_client_number(a['electricity90_kwh']/1000)+
        ' MWh je jednou ve větrání87. Formální77 zahrnuje toto nakoupené teplo; čistý podepsaný přenos z odvodu je samostatně '+_client_number(free/1000)+
        ' MWh. Teplo se nepřičítá podruhé do M2 nebo do hlavního ohřívače. Použita doslovná47b '+('se stejným35 a účinným odvodním jmenovatelem; skutečný příkon je vztažen ke skutečnému vstupu po '+('zemním výměníku a témže ventilátoru'if ground_inlet else 'ventilátoru')+', diagnostika90 k venkovní teplotě'if diagnostic is not None else 's poměrem SUP/ETA')+', bez skryté změny na opačný poměr. '+('Zemní76, protimrazové těleso90 a teplo ventilátoru mají oddělené knihy; volné zemní teplo se znovu nenakupuje.'if ground_inlet else 'Širší zemní a výrobkové kombinace tato vybraná větev nepokrývá.'))


def active_ahu_temperature_control_note(row):
    control=row.get('supply_temperature_control')
    if control is None:return None
    from pydantic import TypeAdapter
    from .penb_ahu_temperature_control import Control,METHOD,oda_law_interpretation
    source=TypeAdapter(Control).validate_python(control['source'])
    if control.get('method')!=METHOD or control.get('actual_same_supply_fan_heat_accounted_once')is not True or control.get('method_acceptance_inferred')is not False:
        raise ValueError('Teplotní regulátor nemá vlastní zdroj a stejný jednou účtovaný ventilátor.')
    low=control['minimum_requested_final_temperature_c'];high=control['maximum_requested_final_temperature_c']
    attained_low=control['minimum_attained_final_temperature_c'];attained_high=control['maximum_attained_final_temperature_c']
    if (attained_low is None)!=(attained_high is None)or(attained_low is not None and
            (any(type(x)not in(int,float)or not math.isfinite(x)for x in (attained_low,attained_high))or attained_low>attained_high)):
        raise ValueError('Skutečný přívod nemá konečný a uspořádaný rozsah teplot.')
    if source.mode=='NO_CTRL':
        humidity_only=source.uncontrolled_boundary=='no_temperature_coils_independent_humidifier_no_thermal_setpoint'
        internal_control=source.uncontrolled_boundary=='internal_53a_54_67a_control_without_external_temperature_setpoint'
        thermal_only=('served_heating_kwh','served_cooling_kwh')
        if low is not None or high is not None or control.get('uncontrolled_pass_through_is_not_a_temperature_requirement')is not True or any(
                row['annual_physical_unit'][key]!=0. for key in (()if internal_control else thermal_only if humidity_only else (*thermal_only,'steam_electricity_kwh','humidifier_pump_electricity_kwh'))):
            raise ValueError('NO_CTRL nemá požadovanou teplotu ani v deklarované větvi aktivní úpravu.')
        request=('bez vnějšího teplotního zadání; požadovaná teplota není stanovena. 'if humidity_only or internal_control else 'bez teplotní regulace; požadovaná teplota není stanovena. ')+('Samostatný zvlhčovač mění skutečný stav podle65/66, teplotní výměníky a dohřev jsou doloženě nepřítomné'if humidity_only else 'Vlastní instalované výměníky plní pouze interní požadavky53a/54/67a podle skutečné kapacity a vlhkosti'if internal_control else 'Jednotka má doloženě nepřítomné teplotní a vlhkostní akční členy')
        if humidity_only or internal_control:
            requested=control.get('internal_reheat_requirement67_kwh');unmet=control.get('unmet_internal_reheat67_kwh');actual=control.get('actual_internal_reheat67_kwh')
            if any(type(x)not in(int,float)or not math.isfinite(x)or x<0 for x in (requested,unmet,actual))or not math.isclose(requested,actual+unmet,rel_tol=1e-10,abs_tol=1e-8)or not math.isclose(actual,row['annual_physical_unit']['served_heating_kwh'],rel_tol=1e-10,abs_tol=1e-8)or control.get('internal_reheat67_actual_source_capacity_not_ideal')is not True:
                raise ValueError('Interní požadavek67a potřebuje vlastní skutečně dodané teplo a nesplněný zbytek, bez ideálního ohřívače.')
            request+='; interní požadavek dohřevu67a '+_client_number(requested/1000)+' MWh, skutečně dodáno '+_client_number(actual/1000)+' MWh, nesplněno '+_client_number(unmet/1000)+' MWh. Nesplněná část není nakoupenou energií'
    else:
        if any(type(x)not in(int,float)or not math.isfinite(x)for x in (low,high))or low>high or control.get('uncontrolled_pass_through_is_not_a_temperature_requirement')is not False:
            raise ValueError('Požadovaný rozsah regulátoru29 je neplatný.')
        if source.mode=='CONST'and (low!=source.setpoint_temperature_c or high!=source.setpoint_temperature_c):
            raise ValueError('Konstantní požadavek29a neodpovídá zdroji.')
        request={'CONST':'konstantní požadavek29a','ODA_COMP':'kompenzace podle současné venkovní teploty29b','LOAD_COMP':'vlastní zdrojový požadavek rozvodu M5-5 podle29c'}[source.mode]+': '+_client_number(low)+' až '+_client_number(high)+' °C'
    interpretation=''
    if source.mode=='ODA_COMP':
        law=oda_law_interpretation(source)
        if control.get('oda_temperature_law_interpretation')!=law:
            raise ValueError('Výklad29b v G neodpovídá vlastnímu zdroji nebo potlačil neuzavřené normové ověření.')
        interpretation=(' Použita doslovná číselná29b se sčítáním f_e a venkovní teploty; rozměrový a český normový výklad vyžaduje samostatné ověření.'if source.outdoor_temperature_law=='printed29b_additive'else
            ' Použit násobný výklad f_e × venkovní teplota. EPB Center jej uvádí jako návrh opravy, nikoli vydané corrigendum; česká normová volba není tímto potvrzena.')
        if law['legacy_unlabelled_source_requires_review']:interpretation+=' Jde o zachovaný dřívější neoznačený násobný algoritmus; zdrojovou volbu je nutné přezkoumat.'
    return ('Regulace přívodu jednotky '+row['physical_device_id']+': '+request+'. '+
        ('Při nulovém průtoku není dosažená přívodní teplota.'if attained_low is None else 'Dosažený přívod při nenulovém průtoku '+_client_number(attained_low)+' až '+_client_number(attained_high)+' °C.')+
        ' Zvýšení teploty stejným přívodním ventilátorem je zohledněno jednou; požadavek a dosažený stav jsou odlišné veličiny.'+
        (' Požadavek rozvodu je doloženým vstupem, nikoli zde automaticky odvozeným výsledkem tepelné zátěže místností.'if source.mode=='LOAD_COMP'else '')+interpretation)


def active_ahu_cooling_boundary_note(row):
    p=row.get('cooling_control_boundary')
    if p is None:return None
    from .penb_active_ahu_annual import CoolingCoil
    from .penb_m5_coil_boundary import NOCTRL
    s=CoolingCoil.model_validate(p['source']);approx=s.m5_intermediate_boundary is not None
    if approx and s.m5_intermediate_boundary.role!=row.get('role','actual'):
        raise ValueError('Mezivrstva B8 v G nepatří stejné skutečné/referenční roli.')
    hours=p.get('positive_cooling_hours');applied=p.get('intermediate_B8_approximation_hours')
    if any(type(v)is not int or not 0<=v<=8760 for v in (hours,applied))or applied>hours or (not approx and applied)or p.get('final_SUP_physical_check_kept')is not True or p.get('intermediate_exact_phase_claimed')!=(not approx)or p.get('explicit_NOCTRL53a_M4_source_controller_selected')!=(s.controller==NOCTRL):
        raise ValueError('Chladič nemá vlastní oddělenou normovou mezivrstvu, skutečný provoz nebo zachovanou kontrolu konečného přívodu.')
    for key in ('required_fluid61_range_c','attained_fluid_range_c'):
        v=p.get(key)
        if v is not None and (not isinstance(v,list)or len(v)!=2 or any(type(x)not in(int,float)or not math.isfinite(x)for x in v)or v[0]>v[1]):
            raise ValueError('Chladič nemá oddělený konečný požadovaný a dosažený rozsah teploty teplonosné látky.')
    note=('Mezistav chladiče používá výslovnou exponenciální aproximaci B.8 ve '+str(applied)+' hodinách. Nepotvrzuje přesnou fyzikální fázi tohoto mezistavu; konečný skutečný přívod se nadále kontroluje původním fyzikálním vztahem, bez změny tolerance.'if approx else
        'Mezistav i konečný skutečný přívod zachovávají původní fyzikální kontrolu nasycení.')
    if s.controller==NOCTRL:
        note+=' Bez vnějšího teplotního zadání se použije53a a samostatná54. Vlastní doložený M4 regulátor plní energetický požadavek80 ve své skutečné kapacitě a nezámrzné oblasti; není normovým výchozím regulátorem ani přejmenovanou53b. Požadovaná teplota látky61 a skutečně dosažená teplota jsou oddělené; nesplněná vlhkost zůstává požadavkem.'
        shown=lambda key:('bez aktivního výsledku'if p.get(key)is None else _client_number(p[key][0])+' až '+_client_number(p[key][1])+' °C')
        note+=' Požadavek61: '+shown('required_fluid61_range_c')+'; skutečná látka: '+shown('attained_fluid_range_c')+'.'
    return note


def active_ahu_steam_carrier_note(row):
    p=row.get('steam_carrier_source')
    if p is None:return None
    from .penb_steam_carrier import Source,METHOD,ratio
    from .penb_steam_humidity import DirectEN16798SteamEnergy
    from .penb_humidity_path import AHU_EVAPORATION_KWH_KG
    s=Source.model_validate(p['source']);a=p['annual']
    if p.get('method')!=METHOD or any(p.get(k)is not True for k in
            ('existing_generator_electric_auxiliaries_not_added_again','source_capacity_applied_before_actual_water_transport','input_not_sent_to_room_heating_generator_or_electric_PV_load')):
        raise ValueError('Parní zdroj nemá vlastní oddělený energonositel, kapacitu nebo zdrojový účet.')
    keys=('generated_water_kg','EN_vapour_energy82_kwh','carrier_input_kwh','raw_generator_input_on_declared_basis_kwh')
    if any(type(a.get(k))not in(int,float)or not math.isfinite(a[k])or a[k]<0 for k in keys):raise ValueError('Neplatné vlastní operandy parního zdroje.')
    close=lambda x,y:math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-8)
    expected_raw=a['EN_vapour_energy82_kwh']/ratio(s)
    expected_final=expected_raw/s.fuel_hhv_lhv_ratio if s.input_energy_basis=='gross_calorific_value'else expected_raw
    if not close(a['EN_vapour_energy82_kwh'],a['generated_water_kg']*AHU_EVAPORATION_KWH_KG)or not close(a['raw_generator_input_on_declared_basis_kwh'],expected_raw)or not close(a['carrier_input_kwh'],expected_final):
        raise ValueError('Množství páry, přímá82 nebo vlastní poměr a palivová konverze nejsou totožné v účtu zdroje.')
    method=('Přímá82 je již vstup energonositele a nedělí se další účinností.'if isinstance(s.energy_method,DirectEN16798SteamEnergy)else
        'Použit samostatně doložený poměr energie vyrobené páry k vlastnímu vstupu '+_client_number(ratio(s))+'; nejde o další účinnost odvozenou z přímé82.')
    return ('Samostatný parní zdroj '+s.physical_generator_id+', '+ENERGY.get(s.energy_carrier,s.energy_carrier)+
        ', jmenovitý vstup '+_client_number(s.maximum_generator_input_kw)+' kW na bázi '+
        {'net_calorific_value':'výhřevnosti','gross_calorific_value':'spalného tepla','final_imported_heat':'dodaného tepla'}[s.input_energy_basis]+
        ': vyrobil '+_client_number(a['generated_water_kg'])+' kg páry, vlastní konečný vstup '+_client_number(a['carrier_input_kwh']/1000)+
        ' MWh je jednou v účelu úpravy vlhkosti. '+method+
        (' Spalná báze se převedla na výhřevnost právě jednou s doloženým HHV/LHV '+_client_number(s.fuel_hhv_lhv_ratio)+'.'if s.input_energy_basis=='gross_calorific_value'else '')+
        ' Vstup nebyl zaměněn za elektřinu ani předán podruhé do pokojového zdroje vytápění. Doložené tepelné ztráty generátoru jsou mimo upravovaný vzduch a vytápěné místnosti; žádný pokojový zisk se nepředpokládá. Elektrické pomocné části mají vlastní doložené započtení v existujícím účtu jednotky87/91; zde se znovu nepřičítají. Solární a společné generátory potřebují skutečné napojení výrobce a nejsou touto samostatnou větví předstírány.')


def active_ahu_ground_preheat_note(row):
    source=row.get('ground_air_preheater')
    if source is None:return None
    from .penb_ground_air_preheat import METHOD
    if source.get('method')!=METHOD or source.get('ground_heat_not_added_again_to_M2_or_M3')is not True or source.get('fan_pressure_already_owned_no_second_electricity')is not True:
        raise ValueError('Zemní předehřev nemá vlastní současný tepelný a ventilátorový účet.')
    a=source.get('annual',{});keys=('signed_sensible_ground_heat_kwh','actual_condensate_drain_kg_h','preheating_sensible_kwh','precooling_sensible_kwh')
    if any(type(a.get(k))not in (int,float)or not math.isfinite(a[k])for k in keys)or any(a[k]<0 for k in keys[1:]):
        raise ValueError('Zemní předehřev nemá konečné roční zdrojové operandy.')
    if not math.isclose(a['signed_sensible_ground_heat_kwh'],a['preheating_sensible_kwh']-a['precooling_sensible_kwh'],rel_tol=1e-11,abs_tol=1e-8):
        raise ValueError('Roční saldo zemního předehřevu neodpovídá vlastnímu ohřevu a předchlazení.')
    return ('Zemní vzduchový výměník '+str(row.get('physical_device_id',row.get('system_id','')))+
        ': ohřev '+_client_number(a['preheating_sensible_kwh']/1000)+' MWh/rok, předchlazení '+_client_number(a['precooling_sensible_kwh']/1000)+
        ' MWh/rok, odvod kondenzátu '+_client_number(a['actual_condensate_drain_kg_h'])+
        ' kg/rok. Účinek je zahrnut ve vzduchu před výměníky jednotky; nepřičítá se podruhé jako zisk místností nebo energie zdroje. '
        'Tlaková ztráta patří do stejného účtu ventilátorů. '+
        ('Použita doslovná číselná C.5; rozměrový výklad tohoto vztahu vyžaduje samostatné normové ověření.'if source.get('C5_dimensional_interpretation_review_required')else
         'Použito doložené U vztažené k vnitřní ploše zemního výměníku.'))


def active_ahu_generation_loss_note(row):
    """Render signed M2 transfer from the consumed G source, never as M3 load."""
    loss=row.get('normative_generation_loss')
    if loss is None:return None
    from .penb_ahu_generation_loss import METHOD
    if loss.get('method')!=METHOD or loss.get('signed_heat_sent_once_to_M2_not_added_to_M3')is not True:
        raise ValueError('Chybí vlastní podepsaný M2 zdroj ztrát jednotky.')
    annual=loss.get('annual',{});keys=('generation_loss_kwh','recoverable_M2_heat_kwh','M3_coil_heat_added_again_kwh')
    if any(type(annual.get(k))not in (int,float)or not math.isfinite(annual[k])for k in keys):
        raise ValueError('Ztráty jednotky nemají konečné roční zdrojové operandy.')
    if annual['M3_coil_heat_added_again_kwh']!=0.:raise ValueError('Ztráty jednotky se nesmějí přidat podruhé do M3.')
    if loss.get('location')=='COND':
        if not loss.get('recipient_thermal_zone_id')or not math.isclose(annual['generation_loss_kwh'],annual['recoverable_M2_heat_kwh'],rel_tol=1e-12,abs_tol=1e-9):
            raise ValueError('85a/86a potřebuje stejný podepsaný přenos do vlastní vytápěné místnosti.')
        destination=' do místnosti '+loss['recipient_thermal_zone_id']
    elif loss.get('location')=='UNCOND'and annual['recoverable_M2_heat_kwh']==0.:
        destination='; jednotka mimo upravovaný prostor'
    else:raise ValueError('Neplatný příjemce nebo nenulové86b.')
    return ('Jednotka '+str(row.get('physical_device_id',row.get('system_id','')))+
        ': podepsané ztráty 85a/b '+_client_number(annual['generation_loss_kwh']/1000.)+
        ' MWh/rok, využitelné teplo 86 do M2 '+_client_number(annual['recoverable_M2_heat_kwh']/1000.)+
        ' MWh/rok'+destination+'. Záporná hodnota místnost ochlazuje. Tento přenos je zahrnut v tepelné bilanci místnosti; nepřičítá se podruhé do energie výměníku M3. '
        'Vodní účet standardizovaného rozhraní M5 není úplnou fyzickou bilancí vody budovy.')


def active_ahu_rating_note(row):
    basis=row.get('nameplate_source_basis')
    if not basis:return None
    prefix='Jmenovitý podklad aktivní VZT '+active_ahu_label(row)+': '+basis['title']+'; '+basis['locator']+'; SHA-256 '+basis['sha256']+'. '
    if row.get('nominal_output_origin')=='estimated':
        note=row.get('nameplate_estimate_note')
        if not note:raise ValueError('Odhad jmenovitého údaje nemá vlastní odůvodnění.')
        return prefix+'Údaj je označený odborný odhad, nikoli doložený výrobní štítek: '+note
    return prefix+'Výkon je doložený štítkový údaj, nikoli odhad z tepelného maxima.'


def service_efficiency_label(service,systems):
    """Room distribution/emission operands do not describe the M5 coil path."""
    active_heat=any(z['annual'].get('coil_useful_heat_by_service_kwh',{}).get('heating',0.)>0.
        for a in systems.get('active_AHU',[]) for z in a['zones'])
    return 'Vytápění - místnosti M2' if service=='heating' and active_heat else USES.get(service,service)


def _fitout_humidity_cells(row):
    names={'humidification':'Vlhčení','dehumidification':'Odvlhčení'}
    return [[row['zone_id'],names[direction],ENERGY.get(entry['carrier'],entry['carrier']),
        _client_number(entry['efficiency']*100,digits=0),_client_number(entry['useful_need_kwh']/1000),
        _client_number(entry['delivered_kwh']/1000)] for direction,entry in row['directions'].items()]


def _fitout_humidity_room_cells(row):
    room=row['room_effects']
    return [row['zone_id'],_client_number(room['convective_kwh']/1000),_client_number(room['radiant_kwh']/1000)]


def _fitout_humidity_recovery_cells(row):
    return [row['zone_id'],_client_number(row['moisture_supply']['annual_recovered_water_kg'])]


def active_coil_heat_distribution_rows(result):
    """Report the consumed M5 ports using the source-port envelope's role.

    active_AHU is the compact summary emitted by pipeline_services, not the
    full predictor result. Its role and complete design digest live on the
    outer active_systems_source_ports envelope. Neither an invented summary
    role nor a full predictor object may replace that consumed source port.
    """
    from .penb_active_systems import digest
    systems=result['cases']['actual']['systems'];raw=systems.get('active_systems_design')
    if raw is None or 'actual' not in raw.get('ahu',{}):return []
    ports=systems['active_systems_source_ports'];book=ports['active_AHU'];design=raw['ahu']['actual']
    if (ports.get('role')!='actual' or ports.get('design_sha256')!=digest(raw)
            or book.get('role','actual')!='actual' or book.get('system_id')!=design['system_id']
            or book.get('source_profile_sha256')!=digest(design)):
        raise ValueError('Vykázání rozvodu výměníku nemá vazbu na skutečnou aktivní VZT.')
    from .penb_detailed_ahu_models import selected
    if selected(design):
        from .penb_detailed_ahu_services import heat_distribution_rows
        return heat_distribution_rows(design,ports)
    supply_rows=raw['coil_supplies']['actual'];supplies={p['zone_id']:p for p in supply_rows}
    zone_ids=[z['zone_id'] for z in design['zones']]
    if (len(supplies)!=len(supply_rows) or len(set(zone_ids))!=len(zone_ids)
            or set(book['zones'])!=set(zone_ids) or set(supplies)!=set(zone_ids)):
        raise ValueError('Vykázání rozvodu výměníku má jiné skutečné zóny nebo dodávky.')
    rows=[];totals={'heating':0.,'humidity':0.}
    for zid,z in book['zones'].items():
        supply=supplies[zid];eta=supply['heating_distribution_efficiency'];basis=supply['heating_distribution_basis']
        if type(eta) not in (float,int) or not math.isfinite(eta) or not 0.<eta<=1.:
            raise ValueError('Vykázání rozvodu výměníku obsahuje neplatnou účinnost.')
        if not basis or not all(basis.get(k) for k in ('title','locator','sha256')):
            raise ValueError('Vykázání rozvodu výměníku postrádá vlastní podklad účinnosti.')
        useful=z['annual']['coil_useful_heat_by_service_kwh']
        if set(useful)!=set(totals):
            raise ValueError('Vykázání rozvodu výměníku postrádá přesné tepelné účely.')
        for use,q in useful.items():
            if type(q) not in (float,int) or not math.isfinite(q) or q<0.:
                raise ValueError('Vykázání rozvodu výměníku má neplatný tepelný účel nebo energii.')
            totals[use]+=q/eta
            if q:
                rows.append(dict(system_id=design['system_id'],zone_id=zid,service=use,
                    useful_coil_heat_kwh=q,distribution_efficiency=eta,
                    generator_heat_request_kwh=q/eta,distribution_basis=basis,
                    room_emission_efficiency_applicable=False))
    for use,field in [('heating','heating_coil_generator_need_kwh'),('humidity','humidity_coil_generator_need_kwh')]:
        expected=ports[field]
        if (type(expected) not in (int,float) or not math.isfinite(expected)
                or not math.isclose(totals[use],expected,rel_tol=1e-11,abs_tol=1e-7)):
            raise ValueError('Vykazovaný rozvod výměníku neodpovídá spotřebovanému tepelnému portu.')
    return rows


def chp_primary_accounting_rows(systems):
    """Project the final combined Step A/B, not the pre-PV CHP baseline.

    The CHP/PV audit is source metadata, deliberately not a PV-shaped
    weighted-ledger result. A combined Step A need not equal a simple
    delivered-energy matrix multiplied by scalar carrier factors.
    """
    audit=systems.get('iso52000_accounting_audit') or {}
    if audit.get('status')!='CHP_source_aware_plus_closed_PV_residual_composition':return None
    if not systems.get('CHP_annual_physical') or not systems.get('CHP_national_accounting'):
        raise ValueError('Vykázání kogenerace postrádá vlastní fyzikální a národní knihu.')
    method='source-bound-CHP-first-residual-PV-composition-1'
    if (audit.get('method')!=method or systems.get('CHP_PV_composition',{}).get('method')!=method
            or systems['CHP_annual_physical'].get('role')!='actual'
            or systems['CHP_national_accounting'].get('role')!='actual'):
        raise ValueError('Vykázání kogenerace nemá aktuální metodu nebo skutečnou roli.')
    if audit.get('weighted_result_used_in_primary_indicator') is not True:
        raise ValueError('Kombinovaný účet kogenerace není označen jako skutečně použitý.')
    keys=('annual_primary_before_export_kwh','export_credit_kwh','annual_nonrenewable_primary_kwh')
    values=[systems[k] for k in keys]
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in values):
        raise ValueError('Vykázání kogenerace obsahuje neplatný kombinovaný ukazatel.')
    step_a,credit,net=values
    if not math.isclose(step_a-credit,net,rel_tol=1e-11,abs_tol=1e-7):
        raise ValueError('Kombinovaný účet kogenerace nemá konzistentní kroky A a B.')
    for field,target in (('primary_carrier_end_uses_kwh',step_a),('net_primary_carrier_end_uses_kwh',net)):
        if field not in systems:continue
        entries=[v for row in systems[field].values() for v in row.values()]
        if (any(type(v) not in (int,float) or not math.isfinite(v) for v in entries)
                or not math.isclose(math.fsum(entries),target,rel_tol=1e-11,abs_tol=1e-7)):
            raise ValueError('Kombinovaná matice primární energie neodpovídá vykazovanému kroku A nebo B.')
    return [('Krok A - primární energie po přiřazení zdrojů',step_a),
        ('Úprava za vývoz A-B (krok B; kladná snižuje)',credit),
        ('Výsledná neobnovitelná primární energie',net)]


def consumed_chp_working_descriptions(systems,technical):
    """Describe the actual consumed plant, never the legacy boiler slot.

    Installed purposes come from the source-owned documentary projection;
    zero annual energy does not establish installation or absence. Backup is
    described only by its explicit source declaration, without assigning a
    new fuel input or deriving an efficiency from annual output.
    """
    raw=systems.get('active_systems_design') or {}
    if 'actual' not in raw.get('chp',{}):return {}
    profile=raw['chp']['actual'];physical=systems['CHP_annual_physical']
    if (profile['role']!='actual' or physical['role']!='actual'
            or physical['system_id']!=profile['system_id']
            or physical['declared_fuel_carrier']!=profile['fuel_carrier']):
        raise ValueError('Pracovní popis kogenerace neodpovídá skutečně použitému zdroji.')
    records=[r for r in technical.get('cogeneration',[]) if r['role']=='actual' and r['system_id']==profile['system_id']]
    if len(records)!=1:raise ValueError('Pracovní popis kogenerace nemá jednoznačný skutečný záznam zařízení.')
    backup=raw.get('chp_backup',{}).get('actual');answer={}
    for use in ('heating','dhw'):
        if use not in records[0]['services']:continue
        if use not in profile['heat_service_priority']:
            raise ValueError('Pracovní popis kogenerace má jiný skutečně obsluhovaný účel.')
        text='Kogenerační jednotka '+profile['system_id']+' / '+ENERGY.get(profile['fuel_carrier'],profile['fuel_carrier'])+'; výroba podle doloženého diagramu zatížení; společná palivová a elektrická bilance v části G.'
        if backup is None:text+=' Rozsah samostatné zálohy je nutné převzít z doloženého záznamu zařízení.'
        elif backup[use]=='absent':text+=' Samostatný záložní zdroj pro tento účel není deklarován.'
        elif backup[use] in ('base_heating_source','base_DHW_source'):
            text+=' Doložený záložní zdroj je vykázán samostatně v části G.'
        else:raise ValueError('Pracovní popis kogenerace má neznámou deklaraci zálohy.')
        if use=='heating':text+=' Rozvody a sdílení jsou popsány po jednotlivých větvích místností M2 a výměníků M5 v části G.'
        answer[use]=text
    return answer


def supplied_daylight_paragraphs(row, shown):
    """Section G uses the typed control point and pre-control operating times."""
    supplied=row['supplied_daylight_factors']
    reference=row['reference_supplied_daylight_factors']
    lines=['Zóna '+row['zone_id']+': zdrojově dodané hodinové činitele přísunu denního světla FDS a jeho využití řízením FDC; '+
        str(supplied['hours_count'])+' hodin, hodnocená plocha '+shown(supplied['evaluated_area_m2'])+' m², pracovní rovina '+
        shown(supplied['working_plane_height_m'])+' m. D v procentech ani další násobitel clon se k nim nepřidávají. '+
        'Skutečná a referenční budova mají vlastní řadu FDS; bod řízení x/y/výška = '+
        ', '.join(shown(supplied['control_point'][key]) for key in ['x_m','y_m','height_m'])+' m. '+
        'Přijetí externího stanovení činitelů a normové metody je uvedeno samostatně v přezkumu výpočtu.',
        'Hodinový koeficient energie: tD × (1 − FDS × FDC) + tN. Denní tD a noční tN jsou samostatné provozní podíly před účinkem FD/FO/FC; '+
        'zbytek hodiny je vypnutí, nikoli noční svícení. Časový základ: '+supplied['time_basis']+'.']
    for key in ['source_basis','control_source_basis','shading_source_basis','operating_time_source_basis']:
        source=supplied[key]
        lines.append('Podklad '+key+' '+row['zone_id']+': '+source['title']+'; '+source['locator']+'; SHA-256 '+source['sha256']+'.')
    source=reference['source_basis']
    lines.append('Referenční denní světlo '+row['zone_id']+': '+source['title']+'; '+source['locator']+'; SHA-256 '+source['sha256']+'.')
    return lines


def battery_subsystem_paragraphs(record,*,thermal_preheater_used=False):
    """Keep physical ports and the loss-inclusive EPB input book distinct."""
    spec=record['input']['spec']
    return [
        'Baterie se nabíjí pouze z FVE, nepřijímá síťové nabíjení a nedodává z baterie do sítě. '+
        'Roční počáteční a konečná zásoba jsou periodické. Skutečné nabíjení, vybíjení, stav zásoby a ztráty zůstávají samostatnou fyzickou bilancí.',
        'Do knihy dodané energie PENB vstupuje přímá FVE, terminálový výstup baterie pro daný účel a jeho podíl skutečných bateriových ztrát. '+
        'Podíly společného vstupu odpovídají ročním AC výstupům baterie pro jednotlivé účely včetně ostatní nehodnocené spotřeby. Její podíl není započten do ukazatelů PENB.',
        'Toto přiřazení vstupů není výrobou FVE ani skutečným nabíjením v téže hodině. Jde o zdrojově deklarovanou inženýrskou volbu subsystému v rozhraní ISO52000, nikoli předepsanou rovnici ČSN pro SOC. '+
        'Ztráty baterie se nepřidávají do tepelných zisků místností; '+
        ('předřazený tepelný zásobník má samostatnou normovou bilanci níže; benefit přetoků se nepoužije.' if thermal_preheater_used else
         'přebytkový tepelný předehřev a benefit přetoků se v této větvi nepoužijí.'),
        *['Podklad baterie '+key+': '+spec[key]['title']+'; '+spec[key]['locator']+'; SHA-256 '+spec[key]['sha256']+'.'
            for key in ['source_basis','dispatch_control_basis','loss_allocation_basis']],
    ]


def thermal_preheater_paragraphs(record):
    """One conditional disclosure shared by PDF and its regression excerpt."""
    from .penb_document import thermal_preheater_summary
    s=thermal_preheater_summary(record);loss=s['loss_basis']
    return [
        'Předřazený zásobník TV používá vybranou homogenní MethodB podle aktuální ČSN EN15316-5:2026 / EN15316-5:2025. '+
        'Odběr vody předchází ohřevu patronou a podepsané tepelné výměně s vlastní zónou '+s['zone_id']+'. '+
        'Objem v litrech není zaměněn za energetickou kapacitu v kWh.',
        'Skutečný AC vstup patrony, teplo dodané patronou a užitečný předehřev vody jsou samostatné veličiny. '+
        'Dostupný přebytek FVE není automaticky spotřebovaná elektřina; AC příkon se odečítá z přebytku a účtuje právě jednou. '+
        'Zbývající užitečnou potřebu přepočítává následný zdroj TV; jeho samostatná normová přejímka se tím nenahrazuje.',
        'Podepsaná výměna voda-místnost je vnitřní tepelný přenos, nikoli nová výroba FVE ani dodaná energie prostředí. '+
        'Záporná ztráta znamená ohřev vody teplem místnosti. Užitečný předehřev proto není měřidlem původu solární energie. '+
        'Vazba na aktuální teplotu místnosti vyžaduje samostatně ověřenou konvergenci; nepodporovaný záporný výsledný zisk zóny se nesmí oříznout na nulu.',
        'Skutečný profil odběru vody a jeho časování zůstávají zachované. Reziduální virtuální litry slouží pouze jako výpočetní vstup následného zdroje pro zbývající teplo; '+
        'nejsou novou skutečnou spotřebou vody ani novým časováním cirkulace nebo rozvodů. Počáteční a konečná teplota mají výslovnou periodickou hranici.',
        'Ztrátový činitel zásobníku: '+loss['title']+'; '+loss['locator']+'; SHA-256 '+loss['sha256']+'. '+
        'Podklad musí být doložen samostatně; samotný objem, příkon patrony a horní teplota jej neurčují. '+
        'Tento souhrn nepřijímá celý PENB, výrobek ani úplné pokrytí všech metod akumulace.',
    ]


def thermal_preheater_capacity_rows(record,shown):
    from .penb_document import thermal_preheater_summary
    s=thermal_preheater_summary(record)
    return [['Objem vody',shown(s['volume_l'])+' l'],
        ['Tepelná kapacita vody C',f"{s['water_heat_capacity_kwh_per_k']:.6g}".replace('.',',')+' kWh/K'],
        ['Skutečný jmenovitý AC příkon patrony',shown(s['heater_ac_power_kw'])+' kW'],
        ['Tepelný výkon patrony',shown(s['heater_thermal_power_kw'])+' kW'],
        ['Zapínací / vypínací teplota',shown(s['heater_on_c'])+' / '+shown(s['heater_off_c'])+' °C'],
        ['Ztrátový činitel zásobníku Hsto',shown(s['heat_loss_w_k'])+' W/K'],
        ['Podíl výměny do vlastní zóny fr',shown(s['recoverable_fraction'])],
        ['Počáteční / konečná teplota',shown(s['initial_temperature_c'])+' / '+shown(s['final_temperature_c'])+' °C']]


def photovoltaic_storage_scope_sentence(systems):
    if systems.get('photovoltaic_thermal_store'):
        return ('Bateriový subsystém a jeho ztráty mají vlastní knihu; ' if systems.get('photovoltaic_battery_subsystem') else 'Baterie se v této větvi nepoužije; ')+\
            'předřazený homogenní zásobník TV má samostatnou bilanci skutečné elektřiny a podepsané tepelné výměny níže; '
    return ('Bateriový subsystém a jeho ztráty mají samostatnou knihu níže; přebytkový tepelný předehřev se nepoužije; ' if systems.get('photovoltaic_battery_subsystem') else
        'Baterie a přebytkový předehřev nejsou v této větvi použity; ')


def renewable_source_tables(systems):
    """G: terminal production and allocated heat are distinct physical ports."""
    book=systems.get('renewable_dispatch')
    if book is None:return []
    sources=[]
    for sid,r in book['producers'].items():
        t=r['totals']
        sources.append([sid,r['kind'],t['production_native_kwh']/1000,
            t['battery_charge_input_kwh']/1000,t['battery_discharge_output_kwh']/1000,
            t['electricity_to_heat_output_kwh']/1000,t['export_kwh']/1000])
    heat=[]
    for service,r in book['thermal_service_coverage'].items():
        if not r['source_output_need_kwh']:continue
        for sid,q in r['renewable_output_by_source_kwh'].items():
            heat.append([service,sid,q/1000,100*r['coverage_by_source'][sid]])
        heat.append([service,'Zbylá potřeba záložních zdrojů',r['residual_backup_output_kwh']/1000,
            100*r['residual_backup_share']])
    return [(['Zdroj','Druh','Výroba na deklarovaném el. portu MWh','Baterie vstup MWh','Baterie výstup MWh',
        'Elektrické teplo MWh','Skutečný export MWh'],sources),
        (['Služba','Zdroj / zbývající port','Výstup zdroje MWh','Podíl %'],heat)]


def alternative_outcome_cell(row, field):
    """Technical exclusion makes downstream feasibility unassessed, not missing."""
    if field not in ('technical', 'economic', 'ecological'):
        raise ValueError('Neznámý druh posouzení alternativy.')
    if field != 'technical' and row['technical'] is False:
        return 'NEPOSUZUJE SE'
    value = row[field]
    return 'ANO' if value is True else 'NE' if value is False else 'NEDOLOŽENO'


def _client_alternative_row(assessment):
    labels=dict(renewables='Obnovitelné zdroje',cogeneration='Kombinovaná výroba',
        district_heat='Zásobování teplem',heat_pump='Tepelné čerpadlo')
    decisions=[_client_number(assessment['technical'])]
    for field in ('economic','ecological'):
        value=assessment[field]
        decisions.append('neposuzuje se' if not assessment['technical'] and value is None
            else _client_number(value))
    return [labels[assessment['system']],*decisions,assessment['inputs']['technical_basis']['title']]


def chp_alternative_detail_table(assessment, number):
    """Section H only: expose the distinct ecological and physical-cash pair."""
    from .penb_chp_alternative_reporting import comparison_details
    data = comparison_details(assessment)
    if data is None:
        return None
    return dict(title='Zdrojové porovnání upgradu kogenerace po krocích1–3',
        pair='Stávající zdroj '+data['baseline_system_id']+' → navržený zdroj '+data['candidate_system_id']+'.',
        rows=[['Neobnovitelná primární energie kWh/rok',number(data['before_primary_kwh']),number(data['after_primary_kwh'])],
            ['Fyzické palivo zemní plyn LHV kWh/rok']+[number(data['physical_cash_books'][r]['gas_lhv_import_kwh']) for r in ('before','after')],
            ['Konečný nákup elektřiny kWh/rok']+[number(data['physical_cash_books'][r]['grid_import_kwh']) for r in ('before','after')],
            ['Fyzický vývoz elektřiny kWh/rok']+[number(data['physical_cash_books'][r]['total_grid_export_kwh']) for r in ('before','after')],
            ['Cena plynu Kč/kWh LHV']+[number(data['physical_tariffs']['gas_lhv_czk_kwh'])]*2,
            ['Cena nákupu elektřiny Kč/kWh']+[number(data['physical_tariffs']['electric_import_czk_kwh'])]*2,
            ['Ocenění vývozu elektřiny Kč/kWh']+[number(data['physical_tariffs']['export_czk_kwh'])]*2,
            ['Fyzické variabilní náklady Kč/rok',number(data['before_variable_cost_czk']),number(data['after_variable_cost_czk'])],
            ['Změna pevných nákladů Kč/rok','—',number(data['annual_fixed_cost_delta_czk'])],
            ['Roční peněžní úspora Kč/rok','—',number(data['annual_saving_czk'])],
            ['Dodatečná investice Kč','—',number(data['investment_czk'])],
            ['Doložená životnost roky','—',number(data['lifetime_years'])],
            ['Prostá návratnost roky','—',number(data['simple_payback_years']) if data['simple_payback_years'] is not None else 'Nestanovuje se při nekladné roční úspoře']],
        energy_boundary=data['energy_boundary'],cost_boundary=data['cost_boundary'],
        source_bases=[data['energy_source_basis'],data['money_source_basis']])


def distribution_quality_rows(q, number):
    """Keep missing/undefined diagnostic values visible; never render as zero."""
    def shown(key):
        value=q.get(key)
        if value is not None and key in ('mean_partial_load_fraction','pump_energy_effort_factor'):
            return f'{value:.4f}'.replace('.',',')
        return 'NESTANOVENO' if value is None else number(value)
    balancing=dict(balanced='Vyvážený',unbalanced='Nevyvážený',
        not_documented='NEDOLOŽENO',not_applicable='Nepoužije se')
    rows=[['Činitel energetické náročnosti čerpadla',shown('pump_energy_effort_factor')],
        ['Hydraulická energie kWh',shown('hydraulic_energy_kwh')],
        ['Elektřina čerpadla kWh',shown('pump_electricity_kwh')],
        ['Hydraulické vyvážení',balancing.get(q.get('hydraulic_balancing'),'NEDOLOŽENO')]]
    if 'operating_hours' in q:
        rows.insert(0,['Střední částečné zatížení za provozu',shown('mean_partial_load_fraction')])
    return rows


class ContentDocTemplate(SimpleDocTemplate):
    """A trailing spacer must not turn a section break into an empty page."""
    def beforePage(self):
        self._page_has_content=False

    def afterFlowable(self,flowable):
        if isinstance(flowable,(Paragraph,Table,ClassScale,GraphicSummary,MonthlyEnergyChart)):
            self._page_has_content=True

    def filterFlowables(self,flowables):
        if isinstance(flowables[0],PageBreak) and not self._page_has_content:
            flowables[0]=None

class ClassScale(Flowable):
    def __init__(self,energy_class,value,working=True):
        Flowable.__init__(self);self.width=480;self.height=132;self.energy_class=energy_class;self.value=value;self.working=working
    def draw(self):
        c=self.canv
        for i,(letter,color) in enumerate(zip('ABCDEFG',['#3c7c51','#68a65b','#a0bf58','#d3c34b','#d6a14f','#c77548','#b65743'])):
            y=112-i*16;w=105+i*20
            c.setFillColor(colors.HexColor(color));p=c.beginPath();p.moveTo(0,y);p.lineTo(w,y);p.lineTo(w+8,y+6);p.lineTo(w,y+12);p.lineTo(0,y+12);p.close();c.drawPath(p,fill=1,stroke=0)
            c.setFillColor(colors.white);c.setFont('RebuildBold',9);c.drawString(7,y+3,letter)
            if letter==self.energy_class:
                c.setFillColor(colors.HexColor('#203e39'));c.drawString(w+17,y+3,f'{self.value:.1f} kWh/(m²·rok) - '+('pracovní třída ' if self.working else 'třída ')+letter)


CHART_COLORS = ('#4477aa','#ee6677','#228833','#ccbb44','#66ccee','#aa3377','#888888','#e69534','#7455a1','#2e938c')
CLASS_COLORS = ('#168c42','#53ac4f','#9bc84c','#f3dc30','#f2ad32','#e57829','#dc3c32')


class GraphicSummary(Flowable):
    """Two explicitly working A4 summaries built from actual calculated data."""
    def __init__(self,result,graphic,tables,page,width):
        Flowable.__init__(self)
        self.result=result;self.graphic=graphic;self.tables=tables;self.page=page
        self.width=width;self.height=714;self.hAlign='CENTER'

    @staticmethod
    def number(value,decimals=1):
        return f'{value:,.{decimals}f}'.replace(',',' ').replace('.',',')

    def text(self,text,x,top,width,size=9,bold=False,color='#203e39',align=0):
        style=ParagraphStyle('graphic',fontName='RebuildBold' if bold else 'Rebuild',fontSize=size,
            leading=size*1.27,textColor=colors.HexColor(color),alignment=align)
        p=Paragraph(escape(str(text)).replace('\n','<br/>'),style)
        _,h=p.wrap(width,self.height)
        p.drawOn(self.canv,x,top-h)
        return h

    def box(self,x,y,w,h,fill='#ffffff'):
        self.canv.setFillColor(colors.HexColor(fill));self.canv.setStrokeColor(colors.HexColor('#9eaca4'))
        self.canv.setLineWidth(.6);self.canv.rect(x,y,w,h,fill=1,stroke=1)

    def pie(self,x,y,w,h,title,values,labels,*,note=None):
        self.box(x,y,w,h)
        self.text(title,x+9,y+h-9,w-18,10,True)
        self.text('MWh/rok; podíl z ročního součtu',x+9,y+h-25,w-18,7.5)
        items=[(k,v) for k,v in values.items() if abs(v)>1e-12]
        total=math.fsum(values.values())
        if total<=0 or any(v<0 for _,v in items):
            self.text('Koláčový graf nelze sestavit ze záporného nebo nulového součtu.',x+12,y+h-58,w-24,9)
        else:
            cx=x+57;cy=y+h-111;radius=43;angle=90.
            for i,(_,value) in enumerate(items):
                sweep=360*value/total
                self.canv.setFillColor(colors.HexColor(CHART_COLORS[i%len(CHART_COLORS)]))
                path=self.canv.beginPath();path.moveTo(cx,cy)
                path.arcTo(cx-radius,cy-radius,cx+radius,cy+radius,angle,sweep)
                path.close();self.canv.drawPath(path,fill=1,stroke=0);angle+=sweep
        ly=y+h-49
        for i,(key,value) in enumerate(items):
            self.canv.setFillColor(colors.HexColor(CHART_COLORS[i%len(CHART_COLORS)]))
            self.canv.rect(x+111,ly-8,6,6,fill=1,stroke=0)
            share=self.number(100*value/total)+' %' if total>0 else 'podíl neurčen'
            height=self.text(labels.get(key,key)+'\n'+self.number(value,3)+' MWh; '+share,x+121,ly,w-129,7.3)
            ly-=max(23,height+5)
        self.text('Celkem '+self.number(total,3)+' MWh/rok',x+10,y+28,w-20,8.5,True)
        if note:self.text(note,x+10,y+14,w-20,6.8)

    def signed_balance_panel(self,x,width,title,values,labels,*,note=None):
        values={key:0. if abs(value)<=1e-12 else value for key,value in values.items()}
        if all(value >= 0. for value in values.values()):
            self.pie(x,2,width,237,title,values,labels,note=note)
            return
        self.box(x,2,width,237)
        self.text(title,x+9,230,width-18,10,True)
        self.text('Kladné a záporné příspěvky v MWh/rok',x+9,214,width-18,7.5)
        axis=x+width/2
        scale=(width/2-12)/max(abs(value) for value in values.values())
        self.canv.setStrokeColor(colors.HexColor('#9eaca4'))
        for i,(key,value) in enumerate(values.items()):
            top=196-i*44
            self.text(labels[key]+' '+self.number(value,3),x+9,top,width-18,8)
            length=abs(value)*scale
            self.canv.line(axis,top-26,axis,top-14)
            self.canv.setFillColor(colors.HexColor(CHART_COLORS[i%len(CHART_COLORS)]))
            self.canv.rect(axis-length if value < 0. else axis,top-24,length,8,fill=1,stroke=0)
        if note:
            self.text(note,x+10,16,width-20,6.8)

    def draw(self):
        w=self.width
        ready=self.result.get('case_readiness',{}).get('can_generate_complete_unsigned_penb') is True
        self.box(0,0,w,self.height)
        self.text('PENB – NEPODEPSANÝ PRŮKAZ' if ready else 'PRACOVNÍ GRAFICKÝ SOUHRN PENB',12,700,w-24,17,True,align=1)
        self.text('K odbornému převzetí a podpisu oprávněného specialisty.' if ready else 'Nepodepsaný výpočet – nelze vydat jako ověřený PENB.',12,674,w-24,9,True,color='#8b3e24',align=1)
        self.text('Právní rámec: vyhláška 264/2020 Sb. ve znění 222/2024 Sb.; '+('ověření výpočtu platí pro uvedený rozsah.' if ready else 'úplná normová shoda zůstává neověřená.'),12,657,w-24,7.5,align=1)
        if self.page==1:self.indicators_page()
        else:self.energy_page()
        self.text('Energetický specialista / oprávnění: ____________________    Evidence: ____________________',12,48,w-24,8)
        self.text('Datum vyhotovení a podpis: ____________________    K doplnění při odborném převzetí.',12,29,w-24,8)

    def indicators_page(self):
        w=self.width;g=self.graphic
        self.box(12,551,w-24,86,'#f4f6f4')
        metadata=self.result.get('protocol',{}).get('metadata') or {}
        address=(' / '.join(filter(None,[metadata.get('street'),metadata.get('house_number'),metadata.get('municipality')])))
        address=address or self.result.get('configuration',{}).get('address') or 'Adresa není doložená'
        name=self.result.get('project_name','Budova')
        self.text(name,22,628,w-44,11,True)
        self.text(address,22,610,w-44,9)
        self.text('K. ú.: '+(metadata.get('cadastral_territory') or 'neuvedeno')+'; parcely: '+
            (', '.join(metadata.get('parcel_numbers',[])) or 'neuvedeny'),22,591,w-44,8)
        self.text('Typ: '+(metadata.get('predominant_use') or 'není doložený')+
            '; energeticky vztažná plocha: '+self.number(g['energy_reference_area_m2'])+' m²',22,574,w-44,8)
        left=(w-39)*.46;right=w-39-left;xright=27+left
        self.box(12,144,left,393)
        self.text('PRIMÁRNÍ ENERGIE\nZ NEOBNOVITELNÝCH ZDROJŮ',20,527,left-16,10,True,align=1)
        primary=g['indicators']['nonrenewable_primary']
        self.text(self.number(primary['value'])+' kWh/(m²·rok)',20,491,left-16,13,True,align=1)
        ready=self.result.get('case_readiness',{}).get('can_generate_complete_unsigned_penb') is True
        self.text(('Třída: ' if ready else 'Pracovní třída: ')+(primary['energy_class'] or 'neurčena'),20,469,left-16,10,True,align=1)
        labels=['Mimořádně úsporná','Velmi úsporná','Úsporná','Méně úsporná','Nehospodárná','Velmi nehospodárná','Mimořádně nehospodárná']
        for i,(letter,color,label) in enumerate(zip('ABCDEFG',CLASS_COLORS,labels)):
            y=423-i*35;bar=92+i*9
            self.canv.setFillColor(colors.HexColor(color));path=self.canv.beginPath()
            path.moveTo(22,y);path.lineTo(22+bar,y);path.lineTo(31+bar,y+13);path.lineTo(22+bar,y+26);path.lineTo(22,y+26);path.close()
            self.canv.drawPath(path,fill=1,stroke=0)
            self.text(letter,28,y+23,18,13,True,color='#ffffff')
            self.text(label,49,y+21,bar-27,6.7,True,color='#ffffff')
            if primary['energy_class']==letter:
                self.text('◄',33+bar,y+24,20,13,True)
            limit=(primary.get('upper_bounds') or {}).get(letter)
            if limit is not None:self.text('≤ '+self.number(limit),24,y-1,left-24,6.4)
        self.text('Meze A–F v kWh/(m²·rok), odvozené od reference pro klasifikaci.',22,176,left-20,7)
        self.box(xright,144,right,393)
        self.text('DALŠÍ UKAZATELE',xright+8,527,right-16,10,True,align=1)
        labels=dict(mean_u='Průměrný součinitel prostupu tepla',heating_need='Měrná potřeba tepla na vytápění',
            delivered='Celková dodaná energie',heating='Vytápění',cooling='Chlazení',ventilation='Nucené větrání',
            humidity='Úprava vlhkosti',dhw='Příprava teplé vody',lighting='Osvětlení')
        for i,key in enumerate(labels):
            row=g['indicators'][key];top=502-i*37.5
            self.text(labels[key],xright+9,top,right-52,8,True)
            unit='W/(m²·K)' if key=='mean_u' else 'kWh/(m²·rok)'
            self.text(self.number(row['value'],3 if key=='mean_u' else 1)+' '+unit,xright+9,top-15,right-52,8)
            cl=row['energy_class']
            if cl:
                self.canv.setFillColor(colors.HexColor(CLASS_COLORS['ABCDEFG'.index(cl)]))
                self.canv.rect(xright+right-34,top-26,25,25,fill=1,stroke=0)
                self.text(cl,xright+right-34,top-3,25,16,True,color='#ffffff',align=1)
            elif key!='heating_need':self.text('—',xright+right-33,top-6,24,12,True,align=1)
        self.text('— třída se neurčuje nebo chybí použitelná reference. Potřeba tepla nemá klasifikační stupnici.',xright+9,158,right-18,6.7)
        self.box(12,66,w-24,65,'#f4f6f4')
        req=g.get('requirement_assessment')
        if req is None:verdict='Použitelný režim požadavků není doložený.'
        elif not req['applicable']:verdict='Pro deklarovaný účel se plnění požadavků nehodnotí.'
        else:verdict={True:'Pracovní výsledek: požadavky splněny.',False:'Pracovní výsledek: požadavky nesplněny.',None:'Plnění požadavků nelze určit z neúplných podkladů.'}[req['all_applicable_requirements_satisfied']]
        if ready:verdict=verdict.replace('Pracovní výsledek: ','')
        self.text(verdict,22,122,w-44,9,True)
        self.text('Třídy všech ukazatelů používají klasifikační referenci; požadavky mají samostatný účel a referenci. '+('Přejímka výpočtu se vztahuje pouze na doložený rozsah tohoto zadání.' if ready else 'Číselné výsledky zde nejsou potvrzením správnosti podkladových metod.'),22,104,w-44,7.5)

    def energy_page(self):
        w=self.width;gap=12;tile=(w-36)/2
        self.text('ROZDĚLENÍ ROČNÍCH ENERGIÍ',12,631,w-24,13,True,align=1)
        self.text('Skutečný výchozí stav; stejné součty jako tabulky B a C pracovního protokolu.',16,608,w-32,8,align=1)
        b,c=self.tables['B'],self.tables['C']
        self.pie(12,354,tile,237,'B / dle energonositele',b['carrier_mwh'],ENERGY)
        self.pie(24+tile,354,tile,237,'B / dle účelu',b['end_use_mwh'],USES)
        self.pie(12,105,tile,237,'C / dle energonositele',c['carrier_mwh'],ENERGY,
            note='Primární energie před zápočtem exportu.' if not c['matrix_is_net_total'] else None)
        self.pie(24+tile,105,tile,237,'C / dle účelu',c['end_use_mwh'],USES,
            note='Primární energie před zápočtem exportu.' if not c['matrix_is_net_total'] else None)
        self.text('B celkem '+self.number(b['total_mwh'],3)+' MWh/rok = '+self.number(b['total_kwh_m2_year'])+
            ' kWh/(m²·rok). C po zápočtu exportu '+self.number(c['net_total_mwh'],3)+' MWh/rok = '+
            self.number(c['net_total_kwh_m2_year'])+' kWh/(m²·rok).',20,91,w-40,7.5)
        if not c['matrix_is_net_total']:
            self.text('Zápočet exportu: −'+self.number(c['export_credit_mwh'],3)+' MWh/rok; čisté podíly podle účelů/energonositelů nejsou bez doložené alokace určeny.',20,69,w-40,7.2)


class SectionEBalanceCharts(GraphicSummary):
    """Aggregate reporting pies; no invented surface-category attribution."""
    def __init__(self,section,width,*,annual=False):
        Flowable.__init__(self);self.section=section;self.width=width;self.height=242;self.hAlign='CENTER'
        self.annual=annual

    def draw(self):
        heat=self.section['heating_annual_gains' if self.annual else 'heating']
        losses=heat['losses_kwh'];useful=heat['useful_gains_kwh'];tile=(self.width-12)/2
        self.signed_balance_panel(0,tile,'E / vykazované ztráty',
            {k:losses[k]/1000 for k in ['envelope','ventilation','infiltration']},
            dict(envelope='Obálka a akumulace',ventilation='Větrání',infiltration='Infiltrace'),
            note='Agregované kategorie; podrobný audit zůstává samostatný.')
        values={k:useful[k]/1000 for k in ['solar','people','lighting_technology']}
        values['heating']=heat['actual_heating_need_kwh' if self.annual else 'heating_need_kwh']/1000
        self.signed_balance_panel(tile+12,tile,'E / pokrytí potřeby',values,
            dict(solar='Solární zisky okny',people='Lidé',lighting_technology='Osvětlení a ostatní',heating='Potřeba vytápění'),
            note='Využité zisky z ročních přepočtů.' if self.annual else 'Využité zisky podle denní konvence, bez ořezu.')


class SectionECoolingCharts(GraphicSummary):
    """Visualize the same signed annual components as the cooling tables."""
    def __init__(self,report,width):
        Flowable.__init__(self)
        self.report=report
        self.width=width
        self.height=242
        self.hAlign='CENTER'

    def draw(self):
        tile=(self.width-12)/2
        gains=self.report['gains']
        self.signed_balance_panel(0,tile,'E / zisky pro chlazení',{k:v/1000 for k,v in gains['gains_kwh'].items()},
            dict(internal='Vnitřní zisky',transmitted_solar='Solární zisky okny',other='Ostatní zisky'))
        effects=self.report['effects_kwh']
        values=dict(envelope=self.report.get('envelope',{}).get('effect_kwh',0.)/1000,
            ventilation=effects['ventilation']/1000,infiltration=effects['infiltration']/1000,
            cooling=gains['actual_cooling_need_kwh']/1000)
        self.signed_balance_panel(tile+12,tile,'E / předchlazení a potřeba',values,
            dict(envelope='Prostup obálkou',ventilation='Větrání',infiltration='Infiltrace',cooling='Potřeba chlazení'))


def _section_e_humidity_rows(balance,number):
    labels={'heating':'Vytápění','cooling':'Chlazení','free':'Bez vytápění a chlazení'}
    rows=[(label,balance['by_mode'][mode]) for mode,label in labels.items()]
    rows.append(('Celkem',balance['annual']))
    return [[label,*[number(row[key]/1000) for key in ('added_kwh','removed_kwh','net_kwh')]]
            for label,row in rows]


def _section_e_humidity_effect_rows(balance,number):
    effect=balance.get('load_effect')
    if effect is None:
        return []
    return [[label,number(effect['annual'][key]/1000)] for key,label in (
        ('heating_kwh','Změna potřeby vytápění'),('cooling_kwh','Změna potřeby chlazení'))]


HUMIDITY_LOAD_EFFECT_NOTE=('Rozdíl vůči přepočtu bez těchto citelných toků při zachování ostatních tepelných vstupů. '
    'Kladná hodnota znamená vyšší potřebu energie.')


def _section_e_outdoor_air_rows(report, number):
    rows = []
    envelope = report.get('envelope')
    if envelope:
        if envelope.get('observed_outgoing_by_environment_kwh', {}).keys() - {'outdoors'}:
            label = 'Prostup obálkou'
        elif any(envelope.get('selected_hours_by_bridge', {}).values()):
            label = 'Prostup venkovními plochami a mosty'
        else:
            label = 'Prostup venkovními plochami'
        rows.append([label, number(envelope['effect_kwh']/1000)])
    elif report.get('gains'):
        rows.append(['Prostup obálkou',number(0.)])
    if effects := report.get('effects_kwh'):
        rows.extend([[label, number(effects[key]/1000)] for key, label in (
            ('ventilation', 'Větrání'), ('infiltration', 'Netěsnosti obálky'))])
        if envelope and report.get('fresh_active_supply_in_each_variant') and not report.get('envelope_after_removing_outdoor_air'):
            rows.append(['Větrání a infiltrace celkem',number(effects['combined']/1000)])
        else:
            total = math.fsum((effects['combined'], envelope['effect_kwh'] if envelope else 0.))
            rows.append(['Celkem', number(total/1000)])
    return rows


def _section_e_cooling_gain_rows(gains, number):
    return [[label, number(gains['gains_kwh'][key]/1000)] for key,label in (
        ('internal','Vnitřní zisky'), ('transmitted_solar','Solární zisky průsvitnými konstrukcemi'),
        ('other','Ostatní zisky'))] + [['Zisky celkem',number(gains['total_gains_kwh']/1000)]]


def _section_e_heating_gain_rows(gains, number):
    if 'useful_gains_kwh' not in gains:
        return []
    rows = []
    if losses := gains.get('losses_kwh'):
        audit=gains.get('loss_audit') or {}
        interzone=audit.get('interzone')
        rows.extend((label,losses[key]) for key,label in (
            ('envelope','Prostup obálkou a akumulace'),('ventilation','Větrání'),
            ('infiltration','Netěsnosti obálky – infiltrace'),('total','Ztráty celkem')))
        if interzone:
            rows.append(('Přenos a akumulace mezi zónami',interzone['net_kwh']))
        if effects := audit.get('room_system_exchange'):
            rows.append(('Místní tepelná výměna se soustavami',effects['net_loss_kwh']))
    rows.extend((label,gains['useful_gains_kwh'][key]) for key,label in (
        ('solar','Solární zisky okny'),('people','Tepelné zisky od osob'),
        ('lighting_technology','Osvětlení, technologie a vratné teplo')))
    rows.extend((label,gains[key]) for label,key in (
        ('Využitelné zisky celkem','total_useful_gains_kwh'),
        ('Potřeba tepla bez těchto zisků','without_gains_heating_need_kwh'),
        ('Potřeba tepla se zisky','actual_heating_need_kwh')))
    return [[label,number(0. if abs(value)<=1e-9 else value/1000)] for label,value in rows]


HEATING_ANNUAL_GAIN_NOTE = (
    'Roční rozdělení průměruje příspěvky zdrojů ve všech pořadích jejich zapojení. '
    'Každá varianta zahrnuje hodinovou akumulaci tepla. Záporný příspěvek zvyšuje potřebu vytápění.')
HEATING_ANNUAL_LOSS_NOTE = (
    'Ztráty vycházejí z hodin, kdy varianta bez vykazovaných zisků vyžadovala vytápění. '
    'Prostup zahrnuje tepelné vazby a akumulaci. Audit tyto členy rozepisuje samostatně. '
    'Větrání zahrnuje čistý účinek přívodu vzduchu po odečtení infiltrace.')
HEATING_INTERZONE_NOTE = (
    'Přenos a akumulace mezi zónami mají vlastní řádek. Jeho znaménko vyjadřuje čistý tok '
    'z právě vytápěných zón do ostatních zón a do společných příček.')
HEATING_ROOM_SYSTEM_NOTE = (
    'Místní výměna se soustavami zahrnuje doložené toky do vzduchu a na povrchy. '
    'Kladná hodnota znamená odběr tepla z místnosti, záporná hodnota jeho předání.')
HUMIDITY_REPORTING_REPLAY_NOTE = (
    'V jednotlivých ročních variantách se znovu počítá tepelný účinek místní úpravy vlhkosti. '
    'Zkouška předchlazení zachovává zdrojové průtoky pro bilanci vody. '
    'Potřeby vytápění a chlazení již obsahují vykázané citelné toky úpravy vlhkosti.')


def _section_e_cooling_need_row(gains, number):
    return ['Potřeba energie na chlazení', number(gains['actual_cooling_need_kwh']/1000),
        number(gains['actual_cooling_need_kwh_m2'])]


COOLING_GAIN_NOTE = (
    'Vnitřní a okenní solární zisky jsou průměrem změn ve dvou pořadích vynechání. '
    'Ostatní zisky jsou potřeba chlazení ve variantě bez obou skupin zisků a bez vybraného předchlazení. '
    'Součet zisků po odečtení předchlazení odpovídá vypočtené potřebě chlazení.')


OUTDOOR_AIR_COOLING_NOTE = (
    'Přepočet vynechává jednotlivé proudy vzduchu v hodinách, kdy je venku chladněji než uvnitř. '
    'Ostatní tepelné vstupy se zachovávají. Rozdíl zahrnuje změnu potřeby chlazení v dalších hodinách. '
    'Podíly se počítají z obou pořadí vynechání proudů. Kladná hodnota znamená úsporu chladu.')

PASSIVE_SUPPLY_COOLING_NOTE = (
    'U pasivní rekuperace se při chladnějším venkovním vzduchu vynechává přívod pouze tehdy, '
    'když přiváděný vzduch skutečně ochlazuje zónu. Infiltrace se vyhodnocuje samostatně.')

EXTERIOR_CONDUCTION_NOTE = (
    'V kontrolní variantě se při chladnějším venkovním vzduchu vypnou venkovní cesty s čistým odtokem tepla. '
    'Do čistého toku vstupují i záporné korekce mostů. Sluneční zisky a sálání k obloze se zachovávají.')

OTHER_BOUNDARY_CONDUCTION_NOTE = (
    'Na hranici se zeminou, u předepsané teploty a u nevytápěného prostoru rozhoduje teplota dané hranice. '
    'Po odpojení vazby k nevytápěnému prostoru se jeho teplota přepočte ze zbývajících vazeb. '
    'Změna potřeby chlazení se vykazuje společně za všechny vynechané cesty prostupu.')


def _section_e_envelope_notes(envelope):
    environments = envelope.get('observed_outgoing_by_environment_kwh', {})
    if not environments or 'outdoors' in environments:
        yield EXTERIOR_CONDUCTION_NOTE
    if environments.keys() - {'outdoors'}:
        yield OTHER_BOUNDARY_CONDUCTION_NOTE


def _section_e_precooling_notes(report):
    if report.get('effects_kwh'):
        yield OUTDOOR_AIR_COOLING_NOTE
    if {'predictive_passive','prescribed_passive'}.intersection(report.get('supply_air_representations',{}).values()):
        yield PASSIVE_SUPPLY_COOLING_NOTE
    if report.get('pressure_infiltration'):
        yield ('U tlakové infiltrace se v kontrolním přepočtu vynechává pouze její citelný tepelný tok v hodinách odvodu tepla. '
            'Tlak, průtoky a hmotnostní bilance se dál počítají pro teplotu dané varianty.')
    if report.get('fresh_active_supply_in_each_variant'):
        yield ('Aktivní VZT se znovu přepočítává pro každou variantu. Předchlazení zahrnuje jen hodiny, kdy přívod '
            'ochlazoval zónu bez ohřevu, chlazení nebo úpravy vlhkosti v jednotce. Chlad z chladicího registru zůstává v bilanci soustavy.')
        if report.get('active_air_cuts_keep_physical_flows'):
            yield ('V přepočtu se vynechává pouze citelný tepelný účinek venkovní složky přívodu a infiltrace. '
                'Účinek venkovní složky vychází z jejího průtoku a teploty vzduchu na výústce. '
                'Soustava dál počítá skutečné průtoky, včetně recirkulace a tlakové infiltrace.')
        if report.get('detailed_ventilation_selected_hours'):
            yield ('V podrobné soustavě se účinek posuzuje samostatně u každé jednotky a u doloženého přirozeného '
                'větrání. Teplota směsi může zakrýt současný chladicí účinek samostatného proudu.')
        if report.get('envelope') and not report.get('envelope_after_removing_outdoor_air'):
            yield 'Prostup obálkou je samostatný přepočet a nesčítá se s účinkem proudů vzduchu.'
    if report.get('envelope_active_supply_held_at_actual'):
        yield 'Při samostatném přepočtu obálky se přívod aktivní VZT přebírá z hodnoceného stavu.'
    if envelope := report.get('envelope'):
        yield from _section_e_envelope_notes(envelope)
    if report.get('envelope_after_removing_outdoor_air'):
        yield 'Účinek prostupu se dopočítává po odebrání předchlazení větráním a infiltrací.'
    for field in ('air_unavailable_reason','envelope_unavailable_reason','gains_unavailable_reason'):
        if reason := report.get(field):
            yield reason


class MonthlyEnergyChart(Flowable):
    """Stacked monthly delivered-energy chart with the same units as D."""
    def __init__(self,months,key,labels,width):
        Flowable.__init__(self);self.months=months;self.key=key;self.labels=labels
        self.width=width;self.height=252;self.hAlign='CENTER'

    def draw(self):
        c=self.canv;left=38;bottom=66;plot_h=157;plot_w=self.width-left-8
        keys=[k for k in self.months[0][self.key] if any(abs(m[self.key][k])>1e-12 for m in self.months)]
        peak=max((math.fsum(m[self.key].values()) for m in self.months),default=0.)
        top=max(peak*1.1,.001)
        c.setFont('Rebuild',7);c.setFillColor(colors.HexColor('#203e39'));c.drawString(0,self.height-9,'Dodaná energie / MWh za měsíc')
        for tick in range(5):
            y=bottom+plot_h*tick/4
            c.setStrokeColor(colors.HexColor('#d9e2dc'));c.setLineWidth(.4);c.line(left,y,self.width-8,y)
            c.setFillColor(colors.HexColor('#203e39'));c.drawRightString(left-5,y-2,f'{top*tick/4:.3f}'.replace('.',','))
        step=plot_w/12;bar=step*.62
        for i,m in enumerate(self.months):
            y=bottom;x=left+i*step+(step-bar)/2
            for j,k in enumerate(keys):
                h=m[self.key][k]/top*plot_h
                c.setFillColor(colors.HexColor(CHART_COLORS[j%len(CHART_COLORS)]));c.rect(x,y,bar,h,fill=1,stroke=0);y+=h
            c.setFillColor(colors.HexColor('#203e39'));c.drawCentredString(left+(i+.5)*step,bottom-12,str(m['month']))
        for i,k in enumerate(keys):
            col=i%3;row=i//3;x=col*self.width/3;y=35-row*15
            c.setFillColor(colors.HexColor(CHART_COLORS[i%len(CHART_COLORS)]));c.rect(x,y-2,7,7,fill=1,stroke=0)
            c.setFillColor(colors.HexColor('#203e39'));c.drawString(x+12,y,self.labels.get(k,k))

def _client_number(value, digits=3):
    if value is None:return 'neuvedeno'
    if type(value) is bool:return 'ano' if value else 'ne'
    if type(value) in (int,float):return f'{value:.{digits}f}'.replace('.',',')
    return str(value)


class ClientGraphic(Flowable):
    """Current Annex4 arrangement: identity, two columns, specialist footer."""
    def __init__(self,contract,width,preview,photograph=None):
        self.photograph=photograph
        super().__init__();self.contract=contract;self.width=width;self.height=748;self.preview=preview

    def draw(self):
        c=self.canv;w=self.width;p=self.contract['presentation'];m=p.get('metadata') or {};g=p.get('graphic') or {};formal=p.get('formal') or {}
        ink=colors.HexColor('#17382f');palette=CLASS_COLORS
        def text(value,x,y,size=8,bold=False):
            c.setFillColor(ink);c.setFont('RebuildBold' if bold else 'Rebuild',size);c.drawString(x,y,str(value))
        def para(value,x,y,width,size=8,leading=11):
            q=Paragraph(escape(str(value)).replace('\n','<br/>'),ParagraphStyle('graphic-flow',fontName='Rebuild',fontSize=size,leading=leading,textColor=ink))
            _,h=q.wrap(width,300);q.drawOn(c,x,y-h);return h
        def arrow(x,y,width,height,color,label,size=9):
            c.setFillColor(colors.HexColor(color));path=c.beginPath();path.moveTo(x,y);path.lineTo(x+width-10,y);path.lineTo(x+width,y+height/2);path.lineTo(x+width-10,y+height);path.lineTo(x,y+height);path.close();c.drawPath(path,fill=1,stroke=0)
            c.setFillColor(colors.white if color==palette[0] else ink);c.setFont('RebuildBold',size);c.drawString(x+6,y+height/2-size*.35,label)
        text('PRŮKAZ ENERGETICKÉ NÁROČNOSTI BUDOVY',0,731,14,True)
        text('Zákon č.406/2000 Sb.; vyhláška č.264/2020 Sb. v účinném znění',0,714,7)
        text('PRACOVNÍ NÁHLED – NEÚPLNÉ OVĚŘENÍ' if self.preview else 'NEPODEPSANÝ PODKLAD K ODBORNÉMU PŘEVZETÍ',0,699,7,True)
        para('Adresa: '+' '.join(str(m.get(k) or '') for k in ('street','house_number','postal_code','municipality')),0,682,w*.65,9,12)
        para('Katastrální území: '+str(m.get('cadastral_territory') or 'neuvedeno')+'\nParcelní čísla: '+', '.join(m.get('parcel_numbers') or [])+'\nTyp budovy: '+str(m.get('predominant_use') or 'neuvedeno'),0,648,w*.65,8,12)
        text('Energeticky vztažná plocha: '+_client_number(g.get('energy_reference_area_m2'))+' m²',0,598,9,True)
        # The explicitly labelled illustration does not masquerade as a photo.
        bx=w*.70;bw=w-bx;c.setStrokeColor(colors.HexColor('#b6c6bc'));c.rect(bx,608,bw,77)
        if self.photograph is not None:
            c.drawImage(self.photograph,bx,608,bw,77,preserveAspectRatio=True,anchor='c')
        else:
            c.setLineWidth(1);c.line(bx+15,627,bx+bw/2,666);c.line(bx+bw/2,666,bx+bw-15,627);c.rect(bx+24,618,bw-48,28)
            text('Schéma budovy',bx+8,612,7)
        left=w*.465;right=left+14;rw=w-right
        c.setStrokeColor(colors.HexColor('#b6c6bc'));c.line(left+6,79,left+6,579)
        text('Primární energie',0,575,11,True);text('z neobnovitelných zdrojů',0,560,10,True)
        text('kWh/(m²·rok)',0,545,8)
        primary=(g.get('indicators') or {}).get('nonrenewable_primary') or {};selected=primary.get('energy_class')
        descriptions=['Mimořádně úsporná','Velmi úsporná','Úsporná','Méně úsporná','Nehospodárná','Velmi nehospodárná','Mimořádně nehospodárná']
        for n,letter in enumerate('ABCDEFG'):
            y=497-n*45;aw=left-65+(n*4)
            arrow(0,y,aw,35,palette[n],letter,14)
            para(descriptions[n],23,y+31,aw-34,7,8)
            bound=(primary.get('upper_bounds') or {}).get(letter)
            if bound is not None:text('≤ '+_client_number(bound,1),23,y+6,7)
            if letter==selected:
                badge=left-35;c.setStrokeColor(ink);c.setLineWidth(1.5);c.rect(badge,y,37,35,stroke=1,fill=0)
                text(letter,badge+12,y+21,12,True);text(_client_number(primary.get('value'),1),badge+4,y+7,8,True)
        # A separate exact-value token is independently checked from the ledger.
        text(_client_number(primary.get('value'))+' / '+str(selected or '—'),0,188,12,True)
        text('Požadavky pro výstavbu nové',0,164,9,True);text('budovy po roce 2022',0,151,9,True)
        verdict=formal.get('nzeb_2022_satisfied')
        text('SPLNĚNY' if verdict is True else 'NESPLNĚNY' if verdict is False else 'NEVYHODNOCENO',0,129,12,True)
        para('Grafické porovnání s referencí nZEB2022; závaznost požadavků podle účelu je uvedena v protokolu I.',0,116,left,7,9)
        text('Rozdělení dodané energie',right,575,10,True)
        b=(p.get('energy') or {}).get('B') or {};carriers=[(k,v) for k,v in b.get('carrier_mwh',{}).items() if v>0]
        total=sum(v for _,v in carriers);cx=right+43;cy=514;radius=34;angle=90
        compact_monthly_legend = formal.get('monthly_working_preview') and len(carriers) > 4
        for n,(key,value) in enumerate(carriers):
            sweep=360*value/total if total else 0;c.setFillColor(colors.HexColor(CHART_COLORS[n%len(CHART_COLORS)]));c.wedge(cx-radius,cy-radius,cx+radius,cy+radius,angle,sweep,fill=1,stroke=0);angle+=sweep
            if compact_monthly_legend:
                continue
            yy=550-n*22;c.rect(right+90,yy-2,7,7,fill=1,stroke=0);para(ENERGY.get(key,key),right+101,yy+7,rw-101,7,8)
            text(_client_number(value)+' MWh/rok; '+_client_number(value/total*100 if total else 0,1)+' %',right+101,yy-10,6)
        if compact_monthly_legend:
            para('Úplný rozpis energonositelů je v měsíční výpočetní příloze.',right+88,542,rw-88,7,9)
        text('Celkem '+_client_number(b.get('total_mwh'))+' MWh/rok',right,464,8,True)
        text('Ukazatele energetické náročnosti',right,442,10,True)
        labels=dict(mean_u='Průměrný součinitel prostupu tepla',heating_need='Potřeba tepla na vytápění',delivered='Celková dodaná energie',**USES)
        for n,key in enumerate(('mean_u','heating_need','delivered')+penb_protocol_acceptance.END_USES):
            row=(g.get('indicators') or {}).get(key) or {};yy=418-n*35
            para(labels[key],right,yy,rw-45,7,9)
            unit='W/(m²·K)' if key=='mean_u' else 'kWh/(m²·rok)'
            text(_client_number(row.get('value'))+' '+unit+'   '+str(row.get('energy_class') or '—'),right,yy-19,7)
            cls=row.get('energy_class')
            arrow(right+rw-38,yy-19,38,23,palette['ABCDEFG'.index(cls)] if cls and cls in 'ABCDEFG' else '#bbbbbb',str(cls or '—'),10)
        c.setStrokeColor(ink);c.setLineWidth(.6);c.line(0,73,w,73)
        text('Energetický specialista: __________________   Číslo oprávnění: __________________',0,57,8)
        text('Kontakt: __________________   Evidenční číslo ENEX: __________________',0,41,8)
        text('Datum vypracování: __________________   Platnost do: __________________',0,25,8)
        text('Podpis specialisty: __________________',0,9,8)


class ClientPiePair(Flowable):
    def __init__(self,left,right,width,titles):
        super().__init__();self.left=left;self.right=right;self.width=width;self.height=165;self.titles=titles
    def draw(self):
        c=self.canv
        for j,data in enumerate((self.left,self.right)):
            x=j*self.width/2;values=[(k,v) for k,v in data.items() if v>0];total=sum(v for _,v in values)
            c.setFont('RebuildBold',8);c.setFillColor(colors.HexColor('#17382f'));c.drawString(x,153,self.titles[j]);angle=90;cx=x+43;cy=92;r=34
            for n,(label,value) in enumerate(values):
                color=colors.HexColor(CHART_COLORS[n%len(CHART_COLORS)]);c.setFillColor(color);sweep=value/total*360;c.wedge(cx-r,cy-r,cx+r,cy+r,angle,sweep,fill=1,stroke=0);angle+=sweep
                yy=137-n*18;c.rect(x+87,yy-2,6,6,fill=1,stroke=0);c.setFillColor(colors.HexColor('#17382f'));c.setFont('Rebuild',6.5)
                c.drawString(x+97,yy,ENERGY.get(label,USES.get(label,label))[:27]);c.drawString(x+97,yy-8,_client_number(value,3)+' MWh; '+_client_number(value/total*100,1)+' %')
            if not values:c.setFont('Rebuild',8);c.drawString(x+8,90,'Nulová energie – bez výsečí')


class ClientMonthlyChart(Flowable):
    def __init__(self,months,key,width,title):
        super().__init__();self.months=months;self.key=key;self.width=width;self.height=153;self.title=title
    def draw(self):
        c=self.canv;left=28;bottom=29;height=95;width=self.width-left-5
        keys=list(self.months[0][self.key]);maximum=max(sum(m[self.key].values()) for m in self.months) or 1
        c.setFont('RebuildBold',8);c.setFillColor(colors.HexColor('#17382f'));c.drawString(0,140,self.title+' [MWh]')
        for n,m in enumerate(self.months):
            x=left+n*width/12;y=bottom
            for j,key in enumerate(keys):
                h=m[self.key][key]/maximum*height;c.setFillColor(colors.HexColor(CHART_COLORS[j%len(CHART_COLORS)]));c.rect(x,y,width/12-7,h,fill=1,stroke=0);y+=h
            c.setFont('Rebuild',7);c.setFillColor(colors.HexColor('#17382f'));c.drawString(x,bottom-11,str(m['month']))
        c.setFont('Rebuild',7);c.drawString(0,bottom,'0');c.drawString(0,bottom+height,_client_number(maximum,1))
        xx=0
        for n,key in enumerate(keys):
            if not any(m[self.key][key]>0 for m in self.months):continue
            c.setFillColor(colors.HexColor(CHART_COLORS[n%len(CHART_COLORS)]));c.rect(xx,3,6,6,fill=1,stroke=0);c.setFillColor(colors.HexColor('#17382f'));c.setFont('Rebuild',6);label=ENERGY.get(key,USES.get(key,key));c.drawString(xx+9,3,label);xx+=11+pdfmetrics.stringWidth(label,'Rebuild',6)+10

def _dhw_heat_port_tables(system):
    """Separate one common need from both physical generators; percent units."""
    c=system['common_need_summary'];sources=system['generation_sources'];ports=system['heat_ports'];n=_client_number
    names=dict(gas_boiler_shared_H_DHW='Sdílený plynový kotel pro TV',electrical_immersion_preheater='Elektrická vložka předehřevu',electrical_immersion_shared_solar_store='Elektrický dohřev solárního zásobníku',boiler='Záložní kotel',heat_pump='Záložní tepelné čerpadlo',assessed_fitout_reference='Referenčně doplněný zdroj TV')
    tables = [
        (['Společná soustava TV / zóny','Objem m³/rok','Potřeba kWh/rok',_diagnostic_DHW_eta_caption('dhw','Distribuce a akumulace %',{'normative_reporting_DHW_eta_unverified':system.get('normative_DHW_eta_verified')is False}),'Pokrytí potřeby %'],
            [['TV / '+', '.join(c['zone_ids']),n(c['actual_DHW_volume_m3']),n(c['useful_need_heat_kwh']),n(c['distribution_storage_percent']),n(c['need_coverage_percent'])]],
            [.28,.15,.19,.20,.18]),
        (['Zdroj přípravy TV','Energonositel','Výkon kW','Vstup MWh/rok','Teplo MWh/rok',_diagnostic_DHW_eta_caption('dhw','η zdroje',{'normative_reporting_DHW_eta_unverified':system.get('normative_DHW_eta_verified')is False})],
            [[names.get(r['kind'],r['kind'])+(' / '+r['source_id'] if r['kind']=='electrical_immersion_shared_solar_store' else ''),ENERGY.get(r['carrier'],'Elektřina AC' if r['carrier']=='electricity_AC' else r['carrier']),
                n(r['nominal_thermal_output_kw']),n(r['annual_carrier_input_kwh']/1000),n(r['thermal_outlet_kwh']/1000),n(r['generation_efficiency'])] for r in sources],
            [.28,.16,.11,.16,.17,.12]),
        (['Tepelná hranice společné soustavy TV','kWh/rok'],
            [['Užitečná potřeba původního odběru vody',n(system['heat_port_numerator_kwh'])],
             [system.get('denominator_label','Součet tepla z kotle a elektrické vložky'),n(system['heat_port_denominator_kwh'])],
             [system.get('room_exchange_label','NET tepelná výměna předehřevu do místnosti (se znaménkem)'),n(system['signed_room_heat_transfer_kwh'])],
             ['Teplo přijaté vodou z místnosti (součást NET výměny)',n(ports['room_heat_absorbed_by_water_kwh'])]]+
             ([['Objem fyzického zásobníku',n(system['physical_store_volume_l'])+' l'],
               ['Změna akumulované energie fyzického zásobníku',n(system['periodic_enthalpy_change_kwh'])]]
                 if 'physical_store_volume_l' in system else []),
            [.76,.24])]
    if coverage := system.get('useful_need_coverage'):
        tables.append((['Pokrytí užitečného odběru TV','kWh/rok','%'],
            [[('Výstup smíšeného zásobníku / ' if row['scope']=='mixed_store_outlet' else 'Navazující zdroj / ')+row['source_id'],
              n(row['useful_need_kwh']),n(row['coverage_percent'])] for row in coverage], [.64,.21,.15]))
    return tables


def _solar_thermal_table(solar):
    """Current G product/output columns, with the actual gain boundary named."""
    n=_client_number
    if solar.get('incomplete'):
        return [['Instalována solární termická soustava','Chybí doložené výrobkové nebo vykazovací údaje; viz přehled chybějících podkladů.']]
    use=' + '.join(USES[k] for k in solar['services'])
    return [['Využití soustavy',use],['Typ kolektorů',solar['collector_type']],
        ['Celková plocha apertury / počet kolektorů',n(solar['total_aperture_area_m2'])+' m² / '+str(solar['collector_count'])+' ks'],
        ['Objem fyzického zásobníku',n(solar['store_volume_l'])+' l'],
        ['Celkový roční tepelný zisk kolektorů',n(solar['annual_total_collector_gain_kwh']/1000)+' MWh/rok'],
        ['Roční využitý zisk na výslovně uvedené hranici',n(solar['annual_reported_used_gain_kwh']/1000)+' MWh/rok'],
        ['Měrný využitý zisk / plocha apertury',n(solar['specific_reported_used_gain_kwh_m2'])+' kWh/(m²·rok)'],
        ['Hranice vykázaného zisku',solar['gain_boundary_description']]]


def _client_envelope_element_label(row):
    kind = row['kind']
    name = 'Projekční světlík' if row.get('projected_skylight') else MATS.get(kind, kind)
    return name+' / '+row['zone_id']


def _client_expectations(contract):
    """Expected text is independently rebuilt from current source operands."""
    p=contract['presentation'];m=p.get('metadata') or {};energy=p.get('energy') or {}
    expected=['PRŮKAZ ENERGETICKÉ NÁROČNOSTI BUDOVY']
    expected.extend(key+' – '+title for key,title in __import__('backend.penb_document_contract',fromlist=['SECTION_TITLES']).SECTION_TITLES.items())
    expected.extend(str(m[key]) for key in ('municipality','house_number','cadastral_territory','predominant_use') if m.get(key))
    for key in ('B','C'):
        table=energy.get(key)
        if table:
            expected.extend(_client_number(value) for value in table['carrier_mwh'].values())
            expected.extend(_client_number(value) for value in table['end_use_mwh'].values())
            expected.append(_client_number(table['total_mwh']))
    expected.extend(['MWh/rok','kWh/(m²·rok)','Podpis specialisty: __________________'])
    expected.extend(_client_field_values(contract).values())
    return expected



def _technical_service_efficiencies(row, formal_g):
    """Use the selected common TV reporting boundary in both G summaries.

    Shared generator ports have neutral calculation efficiencies because their
    losses are already calculated explicitly. Those neutral ports must not be
    presented as a second, contradictory distribution efficiency. Other
    services and legacy TV retain their original displayed operands.
    """
    systems = formal_g.get('dhw_systems') or {}
    if row['service'] == 'dhw' and systems:
        if len(systems) != 1:
            return 'X', 'X'
        common = next(iter(systems.values()))['common_need_summary']
        return common['distribution_storage_efficiency'], 'X'
    return row.get('distribution_efficiency'), row.get('emission_efficiency')


def _client_field_values(contract):
    """Field → expected displayed value, rebuilt from current content operands."""
    p=contract['presentation'];values={};energy=p.get('energy') or {}
    for section in ('B','C'):
        for carrier,row in (energy.get(section) or {}).get('matrix_mwh',{}).items():
            for use,value in row.items():values[section+'.matrix.'+carrier+'.'+use]=_client_number(value)
    for row in (energy.get('D') or {}).get('monthly',[]):
        for use,value in row['end_use_mwh'].items():
            # The statutory renderer includes the six regulated services;
            # optional "other" stays in the carrier ledger and annual B/C.
            if use in penb_protocol_acceptance.END_USES:values['D.month.'+str(row['month'])+'.'+use]=_client_number(value)
        values['D.month.'+str(row['month'])+'.total']=_client_number(row['total_mwh'])
    section_e=p.get('section_E') or {}
    annual_heat=section_e.get('heating_annual_gains') or {}
    heat={} if annual_heat.get('losses_kwh') else section_e.get('heating') or {}
    if 'heating_need_kwh' in heat:values['E.heating_need_kwh']=_client_number(heat['heating_need_kwh']/1000)
    for group in ('losses_kwh','useful_gains_kwh'):
        for key,value in heat.get(group,{}).items():values['E.'+group+'.'+key]=_client_number(value/1000)
    for label,value in _section_e_heating_gain_rows(annual_heat,_client_number):
        values['E.heating.annual_gains.'+label]=value
    humidity=(p.get('section_E') or {}).get('humidity_sensible_balance')
    if humidity:
        for label,*cells in _section_e_humidity_rows(humidity,_client_number):
            for column,value in zip(('added','removed','net'),cells,strict=True):
                values['E.humidity.'+label+'.'+column]=value
        for label,value in _section_e_humidity_effect_rows(humidity,_client_number):
            values['E.humidity.effect.'+label]=value
    outdoor_air = (p.get('section_E') or {}).get('cooling_outdoor_air')
    if outdoor_air:
        for label, value in _section_e_outdoor_air_rows(outdoor_air, _client_number):
            values['E.cooling.outdoor_air.'+label] = value
        if gains := outdoor_air.get('gains'):
            for label,value in _section_e_cooling_gain_rows(gains,_client_number):
                values['E.cooling.gains.'+label] = value
            _, need, intensity = _section_e_cooling_need_row(gains,_client_number)
            values['E.cooling.need_mwh'] = need
            values['E.cooling.need_kwh_m2'] = intensity
    envelope=p.get('envelope') or {}
    for row in envelope.get('rows',[]):
        values['F.'+row['id']+'.id']=row['id']
        for key in ('area_m2','construction_u_w_m2k','required_un20_w_m2k','reference_construction_u_w_m2k','design_indoor_temperature_c'):
            values['F.'+row['id']+'.'+key]=_client_number(row.get(key))
    for key in ('area_m2','mean_u_w_m2k'):
        if envelope:values['F.'+key]=_client_number(envelope.get(key))
    systems=p.get('systems') or {}
    for row in systems.get('services',[]):
        for key in ('nominal_output_kw','generation_factor','distribution_efficiency','emission_efficiency','end_use_delivered_mwh'):
            values['G.'+row['service']+'.'+key]=_client_number(row.get(key,0. if key=='end_use_delivered_mwh' else None))
        if row['service']=='dhw' and (p.get('formal') or {}).get('G',{}).get('dhw_systems'):
            distribution,emission=_technical_service_efficiencies(row,p['formal']['G'])
            values['G.dhw.distribution_efficiency']=_client_number(distribution)
            values['G.dhw.emission_efficiency']=_client_number(emission)
    for group,keys in [('equipment_sources',('nominal_output_kw',)),
            ('ventilation',('nominal_flow_m3_h','sfp_ws_m3')),
            ('lighting',('average_required_illuminance_lx','installed_input_kw','lighting_w_m2_lx'))]:
        for index,row in enumerate(systems.get(group,[])):
            for key in keys:values['G.'+group+'.'+str(index)+'.'+key]=_client_number(row.get(key))
            if group=='lighting' and row.get('light_source_type'):values['G.lighting.'+str(index)+'.type']=row['light_source_type']
    for index,row in enumerate(systems.get('cogeneration',[])):
        for key in ('nominal_thermal_output_kw','nominal_gross_electric_output_kw'):
            values['G.cogeneration.'+str(index)+'.'+key]=_client_number(row[key])
        for key in ('fuel_input_lhv_kwh','useful_heat_output_kwh','usable_NET_electricity_kwh'):
            values['G.cogeneration.'+str(index)+'.'+key]=_client_number(row['annual_physical'][key]/1000)
    for index,row in enumerate(systems.get('active_AHU',[])):
        for key in ('nominal_flow_m3_h','nominal_heating_output_kw','nominal_cooling_output_kw','nominal_humidifier_input_kw'):
            values['G.active_AHU.'+str(index)+'.'+key]=_client_number(row.get(key))
    measures=p.get('measures') or {}
    if measures.get('required'):
        for row in measures['package']['measures']:values['H.measure.'+row['id']]=row['description']
        for key,value in measures['savings'].items():values['H.savings.'+key]=_client_number(value/1000)
    for row in (p.get('requirements') or {}).get('checks',[]):
        for key in ('actual','maximum'):values['I.'+row['indicator']+'.'+key]=_client_number(row[key])
    metadata=p.get('metadata') or {}
    for key,value in metadata.get('project_documentation',{}).items():values['J.project_documentation.'+key]=str(value)
    for index,basis in enumerate(metadata.get('implementation_information_sources',[])):
        values['J.implementation_source.'+str(index)+'.title']=basis['title']
        values['J.implementation_source.'+str(index)+'.locator']=basis['locator']
    formal=p.get('formal') or {}
    for key in ('envelope_area_m2','shape_m_inv','translucent_vertical_share_percent'):
        if formal.get('A'):values['A.'+key]=_client_number(formal['A'][key])
    for r in (formal.get('A') or {}).get('zones',[]):
        for key in ('profile','design_temperature_c','area_m2'):values['A.zone.'+r['id']+'.'+key]=_client_number(r[key])
    for row in (energy.get('D') or {}).get('monthly',[]):
        for carrier,value in row['carrier_mwh'].items():values['D.carrier.'+str(row['month'])+'.'+carrier]=_client_number(value)
    fg=formal.get('G') or {}
    if (fg.get('solar_thermal') or {}).get('present'):
        for i,row in enumerate(_solar_thermal_table(fg['solar_thermal'])):
            for j,value in enumerate(row):values['G.solar_thermal.'+str(i)+'.'+str(j)]=value
    for index,r in enumerate(fg.get('services',[])):
        for key in ('coverage_percent','generation_factor','distribution_storage_efficiency','emission_efficiency'):
            values['G.formal.service.'+str(index)+'.'+key]=_client_number(r[key])
        values['G.formal.service.'+str(index)+'.generator_input_mwh']=_client_number(r['generator_input_kwh']/1000)
        values['G.formal.service.'+str(index)+'.useful_mwh']=_client_number(r['useful_need_kwh']/1000)
    for system_id,system in fg.get('dhw_systems',{}).items():
        for table_index,(_,rows,_) in enumerate(_dhw_heat_port_tables(system)):
            for row_index,row in enumerate(rows):
                for column,value in enumerate(row):values['G.dhw_system.'+system_id+'.'+str(table_index)+'.'+str(row_index)+'.'+str(column)]=value
    if fg.get('dhw_volume_m3') is not None:values['G.dhw_volume_m3']=_client_number(fg['dhw_volume_m3'])
    for r in fg.get('ventilation',[]):
        for key in ('operating_mean_flow_m3_h','runtime_percent','annual_mwh','seasonal_recovery_efficiency','system_sfp_ws_m3','control_factor'):
            values['G.vent.'+r['zone_id']+'.'+key]=_client_number(r[key])
    if 'ventilation_auxiliary_mwh'in fg:values['G.ventilation_auxiliary_mwh']=_client_number(fg['ventilation_auxiliary_mwh'])
    for r in fg.get('lighting',[]):
        for key,value in r['factors'].items():
            if key in ('Fsource','FO','FD','FC'):values['G.light.'+r['zone_id']+'.'+key]=_client_number(value)
    h=formal.get('H') or {}
    if h.get('required'):
        for key in ('title','locator'):values['H.formal.alternatives_scope.'+key]=h['alternatives_scope']['source_basis'][key]
        for role in ('before','after','savings'):
            for key,value in h[role].items():
                values['H.formal.'+role+'.'+key+'.MWh']=_client_number(value/1000)
                values['H.formal.'+role+'.'+key+'.specific']=_client_number(value/h['area_m2'])
    for assessment in p.get('alternatives',[]):
        if assessment.get('economic_explanation'):values['H.economic.'+assessment['id']+'.explanation']=assessment['economic_explanation']
        detail=chp_alternative_detail_table(assessment,_client_number)
        if detail is None:continue
        prefix='H.source_pair.'+assessment['id']+'.'
        values[prefix+'title']=detail['title']
        for i,row in enumerate(detail['rows']):
            for j,value in enumerate(row):
                if value!='—':values[prefix+str(i)+'.'+str(j)]=value
    for r in (formal.get('I') or {}).get('zones',[]):
        for key in ('reference_area_m2','heating_need_kwh_m2a','reduction_percent'):values['I.zone.'+r['id']+'.'+key]=_client_number(r[key])
    for key,value in (formal.get('J') or {}).items():values['J.formal.'+key]=str(value)
    return values


def _client_rendered_monthly_carrier_columns(section_text, carrier_ids):
    """Read the real D table header; JSON object order is not a column binding.

    Every source carrier must have its exact display label exactly once.
    Numbers are still checked as whole ordered source rows by the caller;
    this only recovers the column order actually printed in the document.
    """
    import unicodedata
    compact=lambda value:''.join(unicodedata.normalize('NFKC',value).split())
    carriers=list(carrier_ids)
    if len(carriers)!=len(set(carriers)) or not carriers:
        raise ValueError('Část D nemá jednoznačný zdrojový seznam energonositelů.')
    labels={compact(ENERGY.get(key,key)):key for key in carriers}
    if len(labels)!=len(carriers) or '' in labels:
        raise ValueError('Zdrojové energonositele části D nelze jednoznačně rozlišit podle hlavičky.')
    text=compact(section_text)
    start=text.find('Měsíc')
    end=text.find('CelkemMWh',start+len('Měsíc')) if start>=0 else -1
    if start<0 or end<0:
        raise ValueError('V části D chybí úplná hlavička tabulky energonositelů.')
    header=text[start+len('Měsíc'):end]
    ordered=[]
    while header:
        matches=[label for label in labels if header.startswith(label)]
        if not matches:
            raise ValueError('Hlavička části D obsahuje neznámý nebo změněný název energonositele.')
        # "Ostatní" may prefix "Ostatní dodané teplo"; the full label wins.
        label=max(matches,key=len)
        carrier=labels[label]
        if carrier in ordered:
            raise ValueError('Hlavička části D obsahuje energonositel více než jednou.')
        ordered.append(carrier)
        header=header[len(label):]
    if set(ordered)!=set(carriers):
        raise ValueError('Hlavička části D nepokrývá každý zdrojový energonositel právě jednou.')
    return ordered


def verify_client_pdf(path,result,configuration=None):
    """Text/layout witness for this file; never promotes calculation methods."""
    from . import penb_document_contract
    contract=penb_document_contract.evaluate(result,configuration)
    return _verify_client_pdf(path,contract)


def _verify_client_pdf(path,contract):
    import hashlib
    import unicodedata
    from pypdf import PdfReader
    from . import penb_document_contract
    path=Path(path);reader=PdfReader(path)
    if reader.is_encrypted or len(reader.pages)<2:raise ValueError('Klientský dokument nemá grafiku a protokol.')
    texts=[page.extract_text() or '' for page in reader.pages]
    if any(not text.strip() for text in texts):raise ValueError('Klientský dokument obsahuje prázdnou stranu.')
    normalize=lambda value:' '.join(unicodedata.normalize('NFKC',value).split())
    text=normalize(' '.join(texts));fields=_client_field_values(contract)
    wrapped_ids={value for key,value in fields.items() if key.startswith('F.') and key.endswith('.id')}
    compact_text=''.join(text.split())
    absent=[value for value in _client_expectations(contract) if normalize(value) not in text
        and not (value in wrapped_ids and ''.join(value.split()) in compact_text)]
    if absent:raise ValueError('V PDF chybí vykazovaný obsah: '+', '.join(absent))
    graphic=contract['presentation'].get('graphic') or {};first=normalize(texts[0])
    primary=(graphic.get('indicators') or {}).get('nonrenewable_primary') or {}
    primary_token=_client_number(primary.get('value'))+' / '+str(primary.get('energy_class'))
    if primary.get('energy_class') is not None and primary_token not in first:
        raise ValueError('Grafická strana neobsahuje aktuální primární energii a její třídu.')
    for name,row in (graphic.get('indicators') or {}).items():
        if name=='nonrenewable_primary':continue
        unit='W/(m²·K)' if name=='mean_u' else 'kWh/(m²·rok)'
        expected=normalize(_client_number(row['value'])+' '+unit+' '+str(row.get('energy_class') or '—'))
        if expected not in first:raise ValueError('Grafická strana neodpovídá aktuálnímu ukazateli: '+name)
    positions=[text.index(normalize(key+' – '+title)) for key,title in penb_document_contract.SECTION_TITLES.items()]
    if positions!=sorted(positions):raise ValueError('Oddíly A–K nejsou v pořadí.')
    # A number found elsewhere on the page is insufficient. Reconstruct
    # complete matrix/month/service rows and require their cells in order in
    # the correct statutory section, allowing only whitespace line wrapping.
    p=contract['presentation'];energy=p.get('energy') or {};formal=p.get('formal') or {};systems=p.get('systems') or {};row_witness=[]
    def row(section,key,cells):row_witness.append(dict(section=section,key=key,cells=[str(v) for v in cells]))
    a=formal.get('A') or {}
    for key,label,unit in [('envelope_area_m2','Celková plocha obálky A','m²'),('shape_m_inv','Objemový faktor tvaru A/V','m²/m³'),('translucent_vertical_share_percent','Podíl průsvitných konstrukcí ve svislé obálce','%')]:
        if a:row('A','geometry.'+key,[label,_client_number(a[key])+' '+unit])
    for r in a.get('zones',[]):
        row('A','zone.'+r['id'],[r['id']+' / '+r['name'],r['profile'],_client_number(r['heating'])+' / '+_client_number(r['cooling']),_client_number(r['design_temperature_c']),_client_number(r['area_m2'])])
    for section in ('B','C'):
        values=energy.get(section)
        if not values:continue
        uses=list(penb_protocol_acceptance.END_USES)+(['other'] if 'other' in values['end_use_mwh'] else [])
        for carrier,values_ in values['matrix_mwh'].items():
            row(section,'carrier_matrix.'+carrier,[ENERGY.get(carrier,carrier)]+[_client_number(values_[u]) for u in uses]+[_client_number(values['carrier_mwh'][carrier])])
    months=(energy.get('D') or {}).get('monthly',[])
    carrier_columns=[]
    if months:
        index=list(penb_document_contract.SECTION_TITLES).index('D')
        carrier_columns=_client_rendered_monthly_carrier_columns(
            text[positions[index]:positions[index+1]],months[0]['carrier_mwh'])
    for m in months:
        row('D','carrier_month.'+str(m['month']),[m['month']]+[_client_number(m['carrier_mwh'][key]) for key in carrier_columns]+[_client_number(m['total_mwh'])])
        row('D','service_month.'+str(m['month']),[m['month']]+[_client_number(m['end_use_mwh'][u]) for u in penb_protocol_acceptance.END_USES]+[_client_number(m['total_mwh'])])
    annual_heat=(p.get('section_E') or {}).get('heating_annual_gains') or {}
    for cells in _section_e_heating_gain_rows(annual_heat,_client_number):
        row('E','heating.annual_gains.'+cells[0],cells)
    if annual_heat.get('losses_kwh'):
        need=annual_heat['actual_heating_need_kwh']
        area=p.get('energy_reference_area_m2') or 1
        row('E','heating.annual_need_per_area',['Vytápění',_client_number(need/1000),
            _client_number(need/area)])
    humidity=(p.get('section_E') or {}).get('humidity_sensible_balance')
    if humidity:
        for cells in _section_e_humidity_rows(humidity,_client_number):
            row('E','humidity.'+cells[0],cells)
        for cells in _section_e_humidity_effect_rows(humidity,_client_number):
            row('E','humidity.effect.'+cells[0],cells)
    outdoor_air = (p.get('section_E') or {}).get('cooling_outdoor_air')
    if outdoor_air:
        for cells in _section_e_outdoor_air_rows(outdoor_air, _client_number):
            row('E', 'cooling.outdoor_air.'+cells[0], cells)
        if gains := outdoor_air.get('gains'):
            for cells in _section_e_cooling_gain_rows(gains,_client_number):
                row('E','cooling.gains.'+cells[0],cells)
            row('E','cooling.need',_section_e_cooling_need_row(gains,_client_number))
    boundaries=dict(Ground='Zemina',Outdoors='Venkovní vzduch',Surface='Sousední zóna',Adiabatic='Adiabatická hranice')
    for r in (p.get('envelope') or {}).get('rows',[]):
        row('F','element.'+r['id'],[_client_envelope_element_label(r)+' '+r['id'],boundaries.get(r['boundary'],r['boundary'])+' / '+_client_number(r.get('design_indoor_temperature_c'))]+[_client_number(r.get(k)) for k in ('area_m2','construction_u_w_m2k','required_un20_w_m2k','reference_construction_u_w_m2k','ratio_actual_to_reference')])
    for n,r in enumerate((formal.get('G') or {}).get('services',[])):
        row('G','source.'+str(n),[_diagnostic_DHW_eta_caption(r['service'],USES.get(r['service'],r['service'])+' / '+r['id'],formal.get('G') or {}),ENERGY.get(r['carrier'],r['carrier']),_client_number(r['nominal_output_kw']),_client_number(r['generator_input_kwh']/1000),_client_number(r['generation_factor']),_client_number(r['coverage_percent'])])
        row('G','distribution.'+str(n),[_diagnostic_DHW_eta_caption(r['service'],service_efficiency_label(r['service'],systems),formal.get('G') or {}),_client_number(r['distribution_storage_efficiency']),_client_number(r['emission_efficiency']),_client_number(r['useful_need_kwh']/1000)])
    for system_id,system in (formal.get('G') or {}).get('dhw_systems',{}).items():
        for table_index,(_,rows,_) in enumerate(_dhw_heat_port_tables(system)):
            for row_index,cells in enumerate(rows):row('G','dhw_system.'+system_id+'.'+str(table_index)+'.'+str(row_index),cells)
    if ((formal.get('G') or {}).get('solar_thermal') or {}).get('present'):
        for i,cells in enumerate(_solar_thermal_table(formal['G']['solar_thermal'])):
            row('G','solar_thermal.'+str(i),cells)
    for r in systems.get('services',[]):
        if r['service']=='dhw' and (formal.get('G') or {}).get('dhw_systems'):
            row('G','dhw_technical_summary',[_diagnostic_DHW_eta_caption('dhw',USES['dhw'],formal.get('G') or {}),
                ' / '.join(_client_number(value) for value in _technical_service_efficiencies(r,formal['G'])),
                _client_number(r.get('end_use_delivered_mwh',0.))])
    for r in (formal.get('G') or {}).get('ventilation',[]):
        row('G','ventilation.'+r['zone_id'],[r['zone_id'],_client_number(r['nominal_flow_m3_h'])+' / '+_client_number(r['operating_mean_flow_m3_h'])]+[_client_number(r[k]) for k in ('runtime_percent','annual_mwh','seasonal_recovery_efficiency','system_sfp_ws_m3','control_factor')])
    for r in (formal.get('G') or {}).get('lighting',[]):
        row('G','lighting.'+r['zone_id'],[r['zone_id']+' / '+_client_number(r['area_m2']),r['light_source_type'],_client_number(r['average_required_illuminance_lx'])]+[_client_number(r['factors'][k]) for k in ('Fsource','FO','FD','FC')])
    for n,r in enumerate((formal.get('G') or {}).get('cogeneration',[])):
        row('G','cogeneration.'+str(n),[r['system_id']+' / '+ENERGY.get(r['carrier'],r['carrier'])]+[_client_number(r[k]) for k in ('nominal_thermal_output_kw','nominal_gross_electric_output_kw')]+[_client_number(r['annual_physical'][k]/1000) for k in ('fuel_input_lhv_kwh','useful_heat_output_kwh','usable_NET_electricity_kwh')])
    for n,r in enumerate((formal.get('G') or {}).get('active_AHU',[])):
        row('G','active_AHU.'+str(n),[active_ahu_label(r)]+[_client_number(r.get(k)) for k in ('nominal_flow_m3_h','nominal_heating_output_kw','nominal_cooling_output_kw','nominal_humidifier_input_kw')])
    for n,r in enumerate((formal.get('G') or {}).get('humidity',[])):
        if r.get('future_fitout'):
            for k,cells in enumerate(_fitout_humidity_cells(r)):
                row('G','fitout_humidity.'+str(n)+'.'+str(k),cells)
            if r.get('room_effects'):
                row('G','fitout_humidity_room.'+str(n),_fitout_humidity_room_cells(r))
            if r.get('moisture_supply'):
                row('G','fitout_humidity_recovery.'+str(n),_fitout_humidity_recovery_cells(r))
    for n,r in enumerate((formal.get('G') or {}).get('shared_cold_storage_humidity',[])):
        row('G','shared_cold_storage_humidity.'+str(n),[r['storage_id'],_client_number(r['humidity_coil_useful_kwh']/1000),
            _client_number(r['humidity_header_kwh']/1000),_client_number(r['humidity_input_kwh']/1000)])
    for r in (formal.get('I') or {}).get('zones',[]):
        row('I','reference_zone.'+r['id'],[r['id']+' / '+('obytná' if r['residential'] else 'neobytná')+' / '+r['profile']]+[_client_number(r[k]) for k in ('reference_area_m2','heating_need_kwh_m2a','reduction_percent')])
    for n,r in enumerate((formal.get('I') or {}).get('selected_checks',[])):
        labels=dict(nonrenewable_primary='Primární energie kWh/(m²·rok)',delivered='Dodaná energie kWh/(m²·rok)',mean_u='Průměrný součinitel W/(m²·K)')
        label=(r.get('id','')+(' / '+r['criterion_id'] if r.get('criterion_id') else '')+' / '+r['indicator']+' ['+r.get('unit','')+']') if r.get('kind') else labels.get(r['indicator'],r['indicator'])
        row('I','requirement.'+str(n),[label,_client_number(r['actual']),('≤ ' if 'maximum' in r else '≥ ')+_client_number(r.get('maximum',r.get('minimum'))),_client_number(r['satisfied'])])
    h=formal.get('H') or {}
    for assessment in p.get('alternatives',[]):
        row('H','alternative.'+assessment['id'],_client_alternative_row(assessment))
    if h.get('required'):
        for key in ('needs_kwh','delivered_kwh','primary_kwh'):
            row('H','combined.'+key+'.MWh',['MWh/rok']+[_client_number(h[x][key]/1000) for x in ('before','after','savings')])
            row('H','combined.'+key+'.specific',['kWh/(m²·rok)']+[_client_number(h[x][key]/h['area_m2']) for x in ('before','after','savings')])
    labels=list(penb_document_contract.SECTION_TITLES);ends=positions[1:]+[len(text)]
    scopes={key:''.join(text[start:end].split()) for key,start,end in zip(labels,positions,ends)}
    for witness in row_witness:
        token=''.join(normalize(' '.join(witness['cells'])).split())
        if token not in scopes[witness['section']]:raise ValueError('V PDF neodpovídá celá zdrojová řádka '+witness['section']+'.'+witness['key'])
    section_pages={key:next(index for index,page in enumerate(texts,1)
        if normalize(key+' – '+title) in normalize(page))
        for key,title in penb_document_contract.SECTION_TITLES.items()}
    if any(abs(float(page.mediabox.width)-A4[0])>.1 or abs(float(page.mediabox.height)-A4[1])>.1 for page in reader.pages):
        raise ValueError('Klientský dokument není A4 na výšku.')
    # Verify the required arrangement in this rendered file, not a public
    # "approved" flag. Text matrices include Flowable translations.
    points=[]
    def collect(value,cm,tm,font,size):
        if value.strip():points.append((normalize(value),tm[4]*cm[0]+tm[5]*cm[2]+cm[4],tm[4]*cm[1]+tm[5]*cm[3]+cm[5]))
    reader.pages[0].extract_text(visitor_text=collect)
    def point(label):return next((x,y) for token,x,y in points if label in token)
    layout_reasons=[]
    try:
        left=point('Primární energie');right=point('Rozdělení dodané energie')
        if right[0]-left[0]<200:layout_reasons.append('Chybí dvousloupcové uspořádání grafiky.')
        if abs(left[1]-right[1])>25:layout_reasons.append('Nadpisy obou grafických sloupců nejsou ve stejné úrovni.')
        if point('Podpis specialisty:')[1]>140:layout_reasons.append('Podpisový blok není v dolní části grafiky.')
    except StopIteration:layout_reasons.append('Chybí pozice předepsaných grafických bloků.')
    verbal=('Mimořádně úsporná','Velmi úsporná','Úsporná','Méně úsporná','Nehospodárná','Velmi nehospodárná','Mimořádně nehospodárná')
    if any(normalize(v) not in first for v in verbal):layout_reasons.append('Chybí slovní označení tříd A–G.')
    if 'budovy po roce 2022' not in first:layout_reasons.append('Chybí samostatné grafické hodnocení nové budovy po2022.')
    if b' c' not in reader.pages[0].get_contents().get_data():layout_reasons.append('Grafika neobsahuje skutečně vykreslené výseče koláčového grafu.')
    for title in ('Měsíční dodaná energie podle energonositelů','Měsíční dodaná energie podle účelů','Podíl podle energonositelů','Podíl podle účelů'):
        if normalize(title) not in text:layout_reasons.append('Chybí předepsaný graf: '+title)
    template_verified=contract['current_template_verified'] and not layout_reasons
    return dict(version='penb-client-pdf-content-proof-2',output_kind='client_penb',pages=len(reader.pages),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),configuration_sha256=contract['configuration_sha256'],
        fields_complete=contract['fields_complete'],all_expected_text_present=True,sections_a_to_k_ordered=True,
        section_pages=section_pages,field_values_verified=_client_field_values(contract),
        source_table_rows_verified=row_witness,source_table_row_count=len(row_witness),
        section_source_map={key:dict(source_paths=list(paths),heading_page=1 if key=='graphic' else section_pages[key])
            for key,paths in penb_document_contract.FIELD_MAP.items()},
        page_format='A4_portrait',blank_specialist_slot_present=True,
        visual_appearance_verified_for_this_file=False,source_artwork_current_version_verified=contract['source_artwork_current_version_verified'],
        current_template_version=penb_document_contract.TEMPLATE_VERSION,
        rendered_current_template_verified=template_verified,current_template_pdf_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        current_template_layout_reasons=layout_reasons,
        calculation_methods_not_promoted_by_pdf_check=True,can_issue=False)


def _diagnostic_DHW_eta_caption(service,caption,formal_G):
    if service=='dhw' and formal_G.get('normative_reporting_DHW_eta_unverified') is True:
        return caption+' (ηTV diagnostická / normově neověřeno)'
    return caption


def _coupled_bridge_table(envelope, number):
    rows = [[f"{path['detail_id']} · {path['zone_a']} → {path['zone_b'] or 'venek'}",
             number(path['incremental_conductance_w_k']), number(path['design_heat_from_a_w']),
             number(path['envelope_conductance_w_k'])] for path in envelope['coupled_thermal_bridge_paths']]
    names = dict(classification='Klasifikační reference', requirement='Požadavková reference')
    rows.extend([names[role], '—', '—', number(value)]
                for role,value in envelope['reference_thermal_bridges_w_k_by_purpose'].items())
    return (['Tepelná vazba / směr', 'Přírůstek W/K', 'Návrhový tok W', 'V obálce W/K'], rows,
            'Vnitřní tok vstupuje do bilancí obou zón s opačným znaménkem. '
            'Uem zahrnuje vnější cesty. Referenční řádky uvádějí předepsanou přirážku celé obálky.')


def _refrigerated_uem_notes(result):
    for issue in (result.get('case_readiness') or {}).get('blockers', ()):
        if issue['id'] in ('refrigerated_uem_deksoft_comparison', 'refrigerated_uem_reference_reduction'):
            yield issue['reason']
    envelope = result.get('envelope_actual', {})
    for zone_id, comparison in envelope.get('refrigerated_uem_comparison', {}).items():
        yield (f"Srovnávací konvence DEKSOFT pro zónu {zone_id}: návrhová teplota "
            f"{comparison['uem_indoor_c']:+g} °C pouze pro Uem. Výběr U podle ČSN 14 8102 používá "
            f"doložených {comparison['design_indoor_c']:+g} °C. Pracovní výsledek pro porovnání.")
        if comparison['method'] == 'deksoft_design_c':
            yield 'Při shodě návrhové teploty mrazírny a venku vykazuje tento režim b = 0 a zachovává plochu rozhraní se skladem.'
    for element in envelope.get('elements', []):
        response = element.get('cold_envelope_response', {})
        if 'design_indoor_minus_outdoor_k' not in response:
            continue
        difference = _client_number(response['design_indoor_minus_outdoor_k'], 2)
        flow_w = response['signed_design_construction_flow_w']
        flow = _client_number(flow_w if abs(flow_w) >= .005 else 0., 2)
        reduction = _client_number(element['reduction_b'])
        conductance = _client_number(element['htr_w_k'], 2)
        yield (f"Mrazírna {element['zone_id']} a sousední prostor {element['adjacent_zone_id']}. "
            f"Návrhový rozdíl proti venku je {difference} K. Z návrhové sítě nebo doložené odezvy "
            f"vychází b = {reduction} a měrný prostup {conductance} W/K. "
            f"Návrhový tok z mrazírny přes tuto konstrukci je {flow} W.")


def create_client_pdf(path,result,*,configuration=None,compiled=None,source_document=None,pipeline_request=None,
        preview=False,_review_H=None,_annual_E_review=None):
    """Create the client document separately from create()'s development annex.

    Full mode recomputes completion from the typed config and compiled source;
    a saved public readiness flag never authorizes full-mode generation.
    """
    from . import penb_document_contract,penb_completion
    contract_arguments = dict(_annual_E_review=_annual_E_review) if _annual_E_review else {}
    if (configuration is not None and source_document is not None and pipeline_request is not None
            and pipeline_request.alternative_study_id is not None):
        from . import penb_pipeline
        _review_H = _review_H or penb_pipeline._source_H_review(
            result, configuration, pipeline_request, source_document)
        contract_arguments['_source_H_review'] = _review_H
    readiness=None
    contract=None
    if not preview:
        if configuration is None or compiled is None:raise ValueError('Úplný klientský PENB vyžaduje aktuální typovanou konfiguraci a kompilaci.')
        if pipeline_request is not None:
            from . import penb_pipeline
            readiness=penb_pipeline.evaluate(configuration,compiled,result,result.get('protocol') or {},
                request=pipeline_request,source_document=source_document,_review_H=_review_H,
                **(dict(_annual_E_review=_annual_E_review) if _annual_E_review else {}))
            contract=readiness['document_contract']
        else:
            readiness=penb_completion.evaluate(configuration,compiled,result,result.get('protocol') or {},source_document=source_document)
    if contract is None:
        contract=penb_document_contract.evaluate(result,configuration,**contract_arguments)
    if not preview:
        if readiness['can_generate_complete_unsigned_penb'] is not True or not contract['fields_complete'] or not contract['current_template_verified']:
            raise ValueError('Úplný klientský PENB není připraven: '+str([row.get('reason') for row in readiness['blockers']+contract['blockers']+contract['template_blockers']]))
    return _render_client_document(path,result,configuration,contract,readiness if not preview else None)


def create_reconciled_preview(path,result,configuration,presentation,*,limitations,photograph=None,notes=None):
    """Render a project reconciliation and independently audit its printed rows.

    A document assembled from an external case ledger can only be a preview.
    Generation of a complete client document uses create_client_pdf.
    """
    contract=dict(presentation=presentation,missing_fields=[],template_missing_fields=limitations,
        configuration_sha256=result['configuration_sha256'],fields_complete=False,current_template_verified=False,
        source_artwork_current_version_verified=result['protocol']['source_artwork_current_version_verified'])
    return _render_client_document(path,result,configuration,contract,None,photograph=photograph,notes=notes)


def _render_client_document(path,result,configuration,contract,readiness,*,photograph=None,notes=None):
    from . import penb_document_contract
    preview=readiness is None
    _register_rebuild_fonts()
    pdfmetrics.registerFontFamily('Rebuild',normal='Rebuild',bold='RebuildBold',italic='Rebuild',boldItalic='RebuildBold')
    styles=getSampleStyleSheet()
    for style in styles.byName.values():style.fontName='Rebuild'
    styles['BodyText'].fontSize=8;styles['BodyText'].leading=11;styles['BodyText'].spaceAfter=6
    styles['Heading1'].fontSize=15;styles['Heading1'].leading=19
    small=ParagraphStyle('client-cell',parent=styles['BodyText'],fontSize=7,leading=9,spaceAfter=0)
    p=lambda value,style='BodyText':Paragraph(escape(str(value)).replace('\n','<br/>'),styles[style])
    width=A4[0]-84;story=[ClientGraphic(contract,width-12,preview,photograph=photograph),PageBreak()]
    def table(headers,rows,widths=None):
        cells=lambda row:[Paragraph(escape(str(value)).replace('\n','<br/>'),small) for value in row]
        data=[cells(headers)]+[cells(row) for row in rows]
        t=Table(data,colWidths=widths or [width/len(headers)]*len(headers),repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e3ebe6')),('LINEBELOW',(0,0),(-1,0),.5,colors.HexColor('#547065')),('LINEBELOW',(0,1),(-1,-1),.25,colors.HexColor('#d9e2dc')),('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]))
        story.extend([t,Spacer(1,5)])
    def heading(key):
        story.append(p(key+' – '+penb_document_contract.SECTION_TITLES[key],'Heading1'))
        gaps=[row['reason'] for row in contract['missing_fields'] if row['section']==key or key in row['section'].split('/')]
        for gap in gaps:story.append(p('Chybějící podklad: '+gap))
    def source(basis):
        if basis:story.append(p('Podklad: '+basis['title']+'; '+basis['locator']))
    data=contract['presentation'];metadata=data.get('metadata') or {};energy=data.get('energy') or {}
    formal=data.get('formal') or {};area=result.get('energy_reference_area_m2') or 1
    def new_section(key):
        if key!='A':story.append(PageBreak())
        heading(key)
        for note in (notes or {}).get(key,()):story.append(p(note))
        for gap in contract.get('template_missing_fields',[]):
            if gap['section']==key:story.append(p('K doplnění aktuálního vzoru: '+gap['reason']))
    new_section('A')
    document_value=lambda value:', '.join(str(v) for v in value) if isinstance(value,list) else _client_number(value) if type(value) is bool or value is None else str(value)
    table(['Identifikační údaj','Hodnota'],[[name,document_value(metadata.get(key))] for key,name in [
        ('municipality','Obec'),('municipality_part','Část obce'),('street','Ulice'),('house_number','Číslo domu'),('postal_code','PSČ'),('cadastral_territory','Katastrální území'),('parcel_numbers','Parcelní čísla'),('predominant_use','Převažující účel'),('construction_period','Období výstavby'),('building_heritage_protected','Památková ochrana budovy'),('territory_heritage_protected','Památková ochrana území'),('building_description','Popis budovy')]], [width*.32,width*.68])
    a=formal.get('A') or {}
    table(['Geometrické charakteristiky','Hodnota'],[['Energeticky vztažná plocha',_client_number(result.get('energy_reference_area_m2'))+' m²'],['Vnější objem upravovaných prostorů',_client_number(metadata.get('external_conditioned_volume_m3'))+' m³'],['Celková plocha obálky A',_client_number(a.get('envelope_area_m2'))+' m²'],['Objemový faktor tvaru A/V',_client_number(a.get('shape_m_inv'))+' m²/m³'],['Podíl průsvitných konstrukcí ve svislé obálce',_client_number(a.get('translucent_vertical_share_percent'))+' %']])
    if a:
        story.append(p(a['ratio_basis']))
        table(['Zóna / název','Typ užívání','Vytápění / chlazení','Návrhová teplota °C','Vztažná plocha m²'],[[r['id']+' / '+r['name'],r['profile'],_client_number(r['heating'])+' / '+_client_number(r['cooling']),_client_number(r['design_temperature_c']),_client_number(r['area_m2'])] for r in a['zones']])
        for zone in a['zones']:
            fitout=zone.get('future_fitout')
            if fitout:
                systems={'specified':'doložená specifikace', 'unspecified':'referenční parametry',
                    'distribution_only':'jen rozvody, použity referenční parametry'}
                labels=', '.join(USES[key]+' – '+systems[entry['status']] for key,entry in fitout['services'].items())
                story.append(p(zone['id']+' – předpokládané využití '+fitout['intended_profile_id']
                    +' podle § 4 odst. 9 písm. f). Soustavy '+labels+'.'))
                source(fitout['use_basis'])
            statutory=(zone.get('profile_basis') or {}).get('statutory_use')
            if statutory is None:
                continue
            if 'ventilation_method' not in statutory:
                story.append(p(zone['id']+' – profil ČSN pro neprovozovanou stávající budovu bez projektové dokumentace.'))
                source(statutory['use_assignment_basis'])
                continue
            gains={'csn_730331_profile':'typický profil ČSN 73 0331',
                'detailed_technology_and_schedule':'podrobný výpočet podle technologie a časového rozvrhu',
                'project_assumption_with_runtime':'projektový předpoklad s dobou provozu zařízení'}
            story.append(p(zone['id']+' – individuální typický profil podle přílohy 5 D.2, '
                +_client_number(statutory['typical_operating_hours'])+' provozních hodin za rok. '
                +'Stanovení venkovního vzduchu: '+statutory['ventilation_method']+'. '
                +'Citelné technologické zisky: '+gains[statutory['technical_gains_method']]+', '
                +_client_number(zone['annual_technical_sensible_gain_kwh'])+' kWh/rok.'))
            source(statutory['technical_gains_basis'])
    source(metadata.get('source_basis'))
    for key in ('B','C'):
        new_section(key);values=energy.get(key)
        if values:
            uses=list(penb_protocol_acceptance.END_USES)
            if 'other' in values['end_use_mwh']:uses.append('other')
            table(['MWh/rok']+[USES.get(u,'Ostatní') for u in uses]+['Celkem'],[[ENERGY.get(carrier,carrier)]+[_client_number(row[u]) for u in uses]+[_client_number(values['carrier_mwh'][carrier])] for carrier,row in values['matrix_mwh'].items()]+[['Celkem']+[_client_number(values['end_use_mwh'][u]) for u in uses]+[_client_number(values['total_mwh'])]])
            table(['Účel','MWh/rok','kWh/(m²·rok)','Podíl %'],[[USES.get(u,'Ostatní'),_client_number(v),_client_number(v*1000/area),_client_number(v/values['total_mwh']*100 if values['total_mwh'] else 0)] for u,v in values['end_use_mwh'].items()]+[['Celkem',_client_number(values['total_mwh']),_client_number(values['total_kwh_m2_year']),'100,000' if values['total_mwh'] else '0,000']])
            table(['Energonositel','MWh/rok','kWh/(m²·rok)','Podíl %'],[[ENERGY.get(k,k),_client_number(v),_client_number(v*1000/area),_client_number(v/values['total_mwh']*100 if values['total_mwh'] else 0)] for k,v in values['carrier_mwh'].items()])
            if key=='C':
                factors=result['cases']['actual']['systems'].get('carrier_factors',{})
                table(['Energonositel','Faktor neobnovitelné primární energie'],[[ENERGY.get(k,k),_client_number(v)] for k,v in factors.items()])
                story.append(p('Hrubá primární energie před zápočtem: '+_client_number(result['cases']['actual']['systems']['annual_primary_before_export_kwh']/1000)+' MWh/rok; zápočet skutečného přetoku: '+_client_number(values['export_credit_mwh'])+' MWh/rok; čistá primární energie: '+_client_number(values['net_total_mwh'])+' MWh/rok. Faktory se vztahují k hrubým vstupům; čistá matice po zápočtu není při přetoku součinem jednotlivé buňky B a faktoru. Způsob alokace je doložen ve výpočetní příloze.'))
            story.append(ClientPiePair(values['carrier_mwh'],values['end_use_mwh'],width,('Podíl podle energonositelů','Podíl podle účelů')))
    new_section('D')
    if energy.get('D'):
        months=energy['D']['monthly'];carriers=list(months[0]['carrier_mwh'])
        table(['Měsíc']+[ENERGY.get(k,k) for k in carriers]+['Celkem MWh'],[[r['month']]+[_client_number(r['carrier_mwh'][k]) for k in carriers]+[_client_number(r['total_mwh'])] for r in months]+[['Rok']+[_client_number(energy['B']['carrier_mwh'][k]) for k in carriers]+[_client_number(energy['B']['total_mwh'])]])
        story.append(ClientMonthlyChart(months,'carrier_mwh',width,'Měsíční dodaná energie podle energonositelů'))
        story.append(PageBreak())
        table(['Měsíc']+[USES[u] for u in penb_protocol_acceptance.END_USES]+['Celkem MWh'],[[r['month']]+[_client_number(r['end_use_mwh'][u]) for u in penb_protocol_acceptance.END_USES]+[_client_number(r['total_mwh'])] for r in months]+[['Rok']+[_client_number(energy['B']['end_use_mwh'][u]) for u in penb_protocol_acceptance.END_USES]+[_client_number(energy['B']['total_mwh'])]])
        story.append(ClientMonthlyChart(months,'end_use_mwh',width,'Měsíční dodaná energie podle účelů'))
    new_section('E');section_e=data.get('section_E')
    if section_e and section_e.get('heating_applicable') is False:
        story.append(p('Vytápění není deklarováno. Bilance vytápění: X.'))
    annual_gains=(section_e or {}).get('heating_annual_gains') or {}
    annual_losses=annual_gains.get('losses_kwh')
    if result.get('heating_need_views',{}).get('actual'):
        story.append(p('Vymezení potřeby tepla: systémově specifická potřeba vytápění místností M2 podle ČSN EN ISO 52016-1, se skutečně dosaženým přívodem vzduchu. Ohřev hygienického větracího vzduchu M5 má vlastní bilanci výměníku a zdroje; jeho energie je zahrnuta v příslušném účelu dodané energie. Referenční snížení primární energie používá potřebu M2 a vztažnou plochu téže referenční role.'))
    if section_e and section_e.get('heating') and not annual_losses:
        heat=section_e['heating'];thermal_labels=dict(envelope='Prostup obálkou včetně uvedené akumulace',ventilation='Větrání',infiltration='Infiltrace',total='Celkem',solar='Sluneční záření',people='Osoby',lighting_technology='Osvětlení a technologie')
        table(['Tepelná bilance pro vytápění','MWh/rok'],[[('Ztráty / ' if group=='losses_kwh' else 'Využité zisky / ')+thermal_labels.get(name,name),_client_number(value/1000)] for group in ('losses_kwh','useful_gains_kwh') for name,value in heat[group].items()]+[['Potřeba tepla na vytápění',_client_number(heat['heating_need_kwh']/1000)]])
        table(['Potřeba tepla','MWh/rok','kWh/(m²·rok)'],[['Vytápění',_client_number(heat['heating_need_kwh']/1000),_client_number(heat['heating_need_kwh']/area)]])
        story.append(p('Použitá vykazovací konvence: společný přepočet s vnitřními zisky a bez nich, denní poměrné přiřazení využití. Prostup obálkou zahrnuje tepelné vazby a uvedenou akumulaci; fyzikální členy jsou samostatně v auditu. Toto rozdělení není tvrzením jedinečného normového algoritmu využití.'))
        story.append(SectionEBalanceCharts(section_e,width))
    if section_e and section_e.get('cooling',{}).get('applicable') is False:
        story.append(p('Chlazení není deklarováno; bilance chlazení: X.'))
    if annual_gains:
        story.append(p('Roční bilance vytápění' if annual_losses else 'Roční rozdělení využitelných zisků pro vytápění','Heading2'))
        if rows := _section_e_heating_gain_rows(annual_gains,_client_number):
            table(['Tok nebo potřeba tepla','MWh/rok'],rows)
            if annual_losses:
                table(['Potřeba tepla','MWh/rok','kWh/(m²·rok)'],[['Vytápění',
                    _client_number(annual_gains['actual_heating_need_kwh']/1000),
                    _client_number(annual_gains['actual_heating_need_kwh']/area)]])
                story.append(p(HEATING_ANNUAL_LOSS_NOTE))
                if (annual_gains.get('loss_audit') or {}).get('interzone'):
                    story.append(p(HEATING_INTERZONE_NOTE))
                if (annual_gains.get('loss_audit') or {}).get('room_system_exchange'):
                    story.append(p(HEATING_ROOM_SYSTEM_NOTE))
            story.append(p(HEATING_ANNUAL_GAIN_NOTE))
            if annual_losses:
                story.append(SectionEBalanceCharts(section_e,width,annual=True))
            elif reason := annual_gains.get('losses_unavailable_reason'):
                story.append(p(reason))
        elif reason := annual_gains.get('unavailable_reason'):
            story.append(p(reason))
    if section_e and section_e.get('humidity_sensible_balance'):
        balance=section_e['humidity_sensible_balance']
        story.append(p('Citelné teplo úpravy vlhkosti podle režimu zóny','Heading2'))
        if annual_gains.get('humidity_replay_bound') and not section_e.get('cooling_outdoor_air'):
            story.append(p('V jednotlivých ročních variantách vytápění se znovu počítá tepelný účinek místní úpravy vlhkosti.'))
        table(['Režim zóny','Předáno MWh/rok','Odebráno MWh/rok','Čistý tok MWh/rok'],
            _section_e_humidity_rows(balance,_client_number))
        story.append(p('Hodnoty vycházejí ze skutečně použitých hodinových toků do vzduchu a na povrchy.'))
        if effect_rows:=_section_e_humidity_effect_rows(balance,_client_number):
            table(['Účinek citelných toků','MWh/rok'],effect_rows)
            story.append(p(HUMIDITY_LOAD_EFFECT_NOTE))
    if section_e and (outdoor_air := section_e.get('cooling_outdoor_air')):
        story.append(p('Předchlazení venkovním prostředím', 'Heading2'))
        if outdoor_air.get('humidity_replay_bound'):
            story.append(p(HUMIDITY_REPORTING_REPLAY_NOTE))
        if rows := _section_e_outdoor_air_rows(outdoor_air, _client_number):
            table(['Cesta odvodu tepla', 'Změna potřeby po vynechání MWh/rok'], rows)
        story.extend(p(note) for note in _section_e_precooling_notes(outdoor_air))
        if gains := outdoor_air.get('gains'):
            story.append(p('Bilance zisků pro chlazení','Heading2'))
            table(['Zdroj zisků','MWh/rok'],_section_e_cooling_gain_rows(gains,_client_number))
            table(['Potřeba','MWh/rok','kWh/(m²·rok)'],[_section_e_cooling_need_row(gains,_client_number)])
            story.append(p(COOLING_GAIN_NOTE))
            story.append(SectionECoolingCharts(outdoor_air,width))
    new_section('F')
    if (((result['configuration'].get('document_data') or {}).get('template_facts') or {}).get('estimated_zone_design')
            and result['configuration'].get('envelope_design') is None):
        story.append(p('Návrhové teploty v následující tabulce jsou odhady podle účelu a provozu jednotlivých místností.'))
    envelope=data.get('envelope') or {};boundary_labels=dict(Ground='Zemina',Outdoors='Venkovní vzduch',Surface='Sousední zóna',Adiabatic='Adiabatická hranice')
    story.extend(p(note) for note in _refrigerated_uem_notes(result))
    table(['Konstrukce / zóna','Prostředí / návrhová °C','Plocha m²','U W/(m²·K)','UN,20','UR','U/UR'],[[_client_envelope_element_label(r)+'\n'+r['id'],boundary_labels.get(r['boundary'],r['boundary'])+' / '+_client_number(r.get('design_indoor_temperature_c')),_client_number(r['area_m2']),_client_number(r['construction_u_w_m2k']),_client_number(r['required_un20_w_m2k']),_client_number(r['reference_construction_u_w_m2k']),_client_number(r.get('ratio_actual_to_reference'))] for r in envelope.get('rows',[])],[width*.24,width*.18,width*.12,width*.12,width*.12,width*.12,width*.10])
    table(['Tepelné vazby a souhrn obálky','Hodnota'],[['Plocha obálky',_client_number(envelope.get('area_m2'))+' m²'],['Průměrný součinitel prostupu tepla',_client_number(envelope.get('mean_u_w_m2k'))+' W/(m²·K)'],['Přirážka tepelných vazeb',_client_number(envelope.get('thermal_bridge_delta_u'))+' W/(m²·K)'],['Měrný tok tepelných vazeb',_client_number(envelope.get('thermal_bridges_w_k'))+' W/K']])
    if envelope.get('coupled_thermal_bridge_paths'):
        labels, rows, note = _coupled_bridge_table(envelope, _client_number)
        table(labels, rows, [width*.48,width*.17,width*.17,width*.18])
        story.append(p(note))
    story.append(p('U je součinitel samotné konstrukce, u okna celého Uw. Ekvivalentní prostup zeminou se s U konstrukce nezaměňuje. Nevyskytující se skupiny konstrukcí: X.'))
    if any(r.get('projected_skylight') for r in envelope.get('rows', [])):
        story.append(p('U projekčního světlíku je vztaženo k teplosměnné ploše sestavy uvedené v tabulce. '
            'V souhrnné ploše obálky se započítává jeho průmět v rovině střechy.'))
    new_section('G');systems=data.get('systems') or {};fg=formal.get('G') or {}
    pv=systems.get('pv') or {};solar=fg.get('solar_thermal') or {};story.append(p('Fotovoltaika: '+('viz doložené instalace níže' if pv.get('present') else 'X – není instalována')+'. Úprava vlhkosti: '+('viz doložené jednotky níže' if systems.get('humidity') else 'X')+'. Kogenerace: '+('viz doložené jednotky níže' if systems.get('cogeneration') else 'X')+'. Solární termická soustava: '+('viz instalovaná soustava níže' if solar.get('present') else 'X')+'.'))
    if solar.get('present'):
        story.append(p('Solární termická soustava','Heading2'))
        table(['Solární soustava / vykazovaný údaj','Hodnota'],_solar_thermal_table(solar),[width*.47,width*.53])
    table(['Služba / zdroj','Energonositel','Výkon kW','Vstup zdroje MWh/rok','Sezonní η / COP','Podíl pokrytí %'],[[_diagnostic_DHW_eta_caption(r['service'],USES.get(r['service'],r['service'])+' / '+r['id'],fg),ENERGY.get(r['carrier'],r['carrier']),_client_number(r['nominal_output_kw']),_client_number(r['generator_input_kwh']/1000),_client_number(r['generation_factor']),_client_number(r['coverage_percent'])] for r in fg.get('services',[])])
    table(['Služba / větev potřeby','Účinnost distribuce a akumulace','Účinnost sdílení','Potřeba MWh/rok'],[[_diagnostic_DHW_eta_caption(r['service'],service_efficiency_label(r['service'],systems),fg),_client_number(r['distribution_storage_efficiency']),_client_number(r['emission_efficiency']),_client_number(r['useful_need_kwh']/1000)] for r in fg.get('services',[])])
    story.append(p('Vstup zdroje je palivo nebo elektřina zdroje, bez vnější pomocné elektřiny a bez energie prostředí. Sdílený zdroj se uvádí v obou službách, jeho jmenovitý výkon se nesčítá. η je poměr 1=100%; COP je bezrozměrný.'))
    if not fg.get('services') and systems.get('services'):
        # An incomplete formal G (e.g. a missing PV nameplate) must not
        # suppress the known generator operands from a marked preview.
        # This table reports inputs only and cannot release the document.
        table(['Služba - doložený výpočtový vstup','Jmenovitý výkon kW','Sezonní η / COP'],
            [[USES.get(r['service'],r['service']),_client_number(r.get('nominal_output_kw')),
              _client_number(r.get('generation_factor'))] for r in systems['services']])
    for system in fg.get('dhw_systems',{}).values():
        title=('Příprava teplé vody - '+system['system_id'] if len(fg['dhw_systems'])>1
               else 'Příprava teplé vody - společná soustava')
        story.append(p(title,'Heading2'))
        for headers,rows,fractions in _dhw_heat_port_tables(system):table(headers,rows,[width*f for f in fractions])
        story.append(p(system.get('reporting_explanation','Účinnost distribuce a akumulace je zde poměr užitečné potřeby TV k teplu z kotle a elektrické vložky. NET tepelná výměna předehřevu s místností zůstává se znaménkem. Jde o výslovně zvolenou vykazovací konvenci, nikoli o účinnost kotle ani jedinečný normový vzorec. Pokrytí 100 % patří společné soustavě; jednotlivým zdrojům se pokrytí potřeby nepřiřazuje. Palivo, pomocná elektřina čerpadel a výroba FVE nejsou tepelným jmenovatelem této účinnosti.')))
    if systems.get('equipment_sources'):
        table(['Vazba jednotlivého zařízení','Druh / energonositel','Jmenovitý výkon kW'],[[r['binding_id'],GENERATORS.get(r['kind'],r['kind'])+' / '+ENERGY.get(r['carrier'],r['carrier']),_client_number(r['nominal_output_kw'])] for r in systems['equipment_sources']])
    for headers,rows in renewable_source_tables(systems):
        if rows:table(headers,[[cell if isinstance(cell,str)else _client_number(cell)for cell in row]for row in rows])
    if systems.get('renewable_dispatch'):
        story.append(p('Výroba na deklarovaném elektrickém portu, vstup a výstup baterie i teplo nejsou zaměnitelné. '
            'Pořadí výrobců elektřiny a tepla je samostatné. Podíly společného zásobníku jsou ročním poměrným '
            'přiřazením jeho vstupů; neurčují hodinový původ tepla ve vrstvách. Palivo KVET se nevydává za bezpalivovou FVE.'))
    if fg.get('cogeneration'):
        story.append(p('Kombinovaná výroba elektřiny a tepla','Heading2'))
        table(['KVET / energonositel','Tepelný výkon kW','Elektrický výkon kW','Palivo MWh/rok','Teplo MWh/rok','NET elektřina MWh/rok'],[[r['system_id']+' / '+ENERGY.get(r['carrier'],r['carrier'])]+[_client_number(r[k]) for k in ('nominal_thermal_output_kw','nominal_gross_electric_output_kw')]+[_client_number(r['annual_physical'][k]/1000) for k in ('fuel_input_lhv_kwh','useful_heat_output_kwh','usable_NET_electricity_kwh')] for r in fg['cogeneration']])
        story.append(p('Palivo KVET je ve vlastní fyzikální bilanci uvedeno jednou; rozdělení pro vytápění a TV označuje příjemce tepla ze stejného společného zařízení. Stejné palivo současně vyrábí elektřinu. Český ukazatel dodané energie a zdrojové vážení primární energie se vykazují samostatně v částech B a C; fyzický odběr ze sítě je ve výpočetní příloze.'))
    if fg.get('active_AHU'):
        story.append(p('Aktivní úprava přiváděného vzduchu','Heading2'))
        table(['Jednotka VZT','Jmenovitý průtok m³/h','Ohřívač kW','Chladič kW','Zvlhčovač kW'],[[active_ahu_label(r)]+[_client_number(r.get(k)) for k in ('nominal_flow_m3_h','nominal_heating_output_kw','nominal_cooling_output_kw','nominal_humidifier_input_kw')] for r in fg['active_AHU']])
        for r in fg['active_AHU']:
            note=active_ahu_generation_loss_note(r)
            if note:story.append(p(note))
            note=active_ahu_ground_preheat_note(r)
            if note:story.append(p(note))
            note=active_ahu_heat_recovery_note(r)
            if note:story.append(p(note))
            note=active_ahu_recirculation_frost_note(r)
            if note:story.append(p(note))
            note=active_ahu_extract_adiabatic_note(r)
            if note:story.append(p(note))
            note=active_ahu_supply_fan_position_note(r)
            if note:story.append(p(note))
            note=active_ahu_recovery_correction_note(r)
            if note:story.append(p(note))
            note=active_ahu_cooling_boundary_note(r)
            if note:story.append(p(note))
            note=active_ahu_temperature_control_note(r)
            if note:story.append(p(note))
            note=active_ahu_steam_carrier_note(r)
            if note:story.append(p(note))
            for z in r['zones']:
                a=z['annual'];story.append(p(r['system_id']+' / '+z['zone_id']+': teplotní provozní účinnost '+_client_number(z['sensible_operating_effectiveness'])+', vlhkostní provozní účinnost '+_client_number(z['moisture_operating_effectiveness'])+'. Hodinový ohřev výměníku '+_client_number(sum(a['coil_useful_heat_by_service_kwh'].values())/1000)+' MWh/rok; elektřina výroby páry '+_client_number(a['steam_electricity_kwh']/1000)+' MWh/rok. Jde o samostatné tepelné a elektrické porty; ventilátory jsou započteny jednou do větrání.'))
        branches=active_coil_heat_distribution_rows(result)
        if branches:
            table(['Účel / výměník M5','Teplo výměníku MWh/rok','η rozvodu k výměníku','Požadavek na zdroj MWh/rok'],[[USES[r['service']]+' / '+r['system_id']+' / '+r['zone_id'],_client_number(r['useful_coil_heat_kwh']/1000),_client_number(r['distribution_efficiency']),_client_number(r['generator_heat_request_kwh']/1000)] for r in branches])
            story.append(p('Účinnosti rozvodu a sdílení uvedené u vytápění místností popisují pouze větev M2. Výměník hygienického vzduchu M5 má výše vlastní zdrojově zadaný rozvod; další účinnost sdílení místností se na jeho výměnu nepoužije. Souhrnný vstup zdroje a dodaná energie účelu vytápění zahrnují obě větve. Z účinnosti větve místností se neodvozuje účinnost celého smíšeného účelu.'))
            for r in branches:source(r['distribution_basis'])
    if fg.get('humidity') or fg.get('shared_cold_storage_humidity'):
        story.append(p('Úprava vlhkosti vnitřního vzduchu','Heading2'))
        installed=[r for r in fg.get('humidity', []) if not r.get('future_fitout')]
        if installed:
            table(['Jednotka / zóna','Vlhčení / odvlhčení','Jmenovitý příkon kW','Výpočtová metoda'],[[r['system_id']+' / '+r['zone_id'],('ano' if r['humidification_installed'] else 'X')+' / '+('ano' if r['dehumidification_installed'] else 'X'),_client_number(r.get('nominal_input_kw')),r['generation_method']] for r in installed])
        if fg.get('shared_cold_storage_humidity'):
            table(['Zásobník chladu','Odvlhčování v registru MWh/rok','Odběr z rozdělovače MWh/rok','Elektřina MWh/rok'],
                [[r['storage_id'],_client_number(r['humidity_coil_useful_kwh']/1000),_client_number(r['humidity_header_kwh']/1000),
                  _client_number(r['humidity_input_kwh']/1000)] for r in fg['shared_cold_storage_humidity']])
        future=[r for r in fg.get('humidity', []) if r.get('future_fitout')]
        if future:
            story.append(p('Budoucí místní úprava vlhkosti s referenční účinností.'))
            table(['Zóna','Směr úpravy','Energonositel','Účinnost %','Potřeba MWh/rok','Dodávka MWh/rok'],
                [cells for r in future for cells in _fitout_humidity_cells(r)])
            for r in future:source(r['source_basis'])
            recovery=[r for r in future if r.get('moisture_supply')]
            if recovery:
                table(['Zóna','Roční přenos vody do přívodu kg/rok'],
                    [_fitout_humidity_recovery_cells(r) for r in recovery])
                for r in recovery:source(r['moisture_supply']['source_basis'])
            room=[r for r in future if r.get('room_effects')]
            if room:
                table(['Zóna','Citelné teplo do vzduchu MWh/rok','Citelné teplo na povrchy MWh/rok'],
                    [_fitout_humidity_room_cells(r) for r in room])
                for r in room:source(r['room_effects']['source_basis'])
    if not fg.get('dhw_systems'):
        if fg.get('dhw_volume_m3') is not None:
            table(['Příprava teplé vody','Hodnota'],[['Skutečný použitý roční objem vody',_client_number(fg['dhw_volume_m3'])+' m³/rok'],['Užitečná potřeba energie pro TV',_client_number(fg['dhw_useful_kwh']/1000)+' MWh/rok']])
    story.append(p('Nucené větrání a zpětné získávání tepla','Heading2'))
    table(['Zóna','Jmenovitý / provozní průtok m³/h','Doba provozu %','Elektřina MWh/rok','Sezonní ZZT η','SFP soustavy Ws/m³','Regulační činitel'],[[r['zone_id'],_client_number(r['nominal_flow_m3_h'])+' / '+_client_number(r['operating_mean_flow_m3_h']),_client_number(r['runtime_percent']),_client_number(r['annual_mwh']),_client_number(r['seasonal_recovery_efficiency']),_client_number(r['system_sfp_ws_m3']),_client_number(r['control_factor'])] for r in fg.get('ventilation',[])])
    for r in fg.get('ventilation',[]):story.append(p(r['zone_id']+': '+r['recovery_basis']+' Součet SFP '+str(r['fan_count'])+' ventilátorů; regulace je zahrnuta ve skutečném průtoku.'))
    if 'ventilation_auxiliary_mwh'in fg:
        story.append(p('Samostatná pomocná elektřina VZT '+_client_number(fg['ventilation_auxiliary_mwh'])+' MWh/rok je zahrnuta v celkové dodané energii větrání; není přičtena do výrobkového SFP jednotlivých ventilátorů.'))
    story.append(p('Osvětlení','Heading2'))
    table(['Zóna / vztažná plocha m²','Typ světelného zdroje','Požadovaná osvětlenost lx','Činitel zdroje','Činitel přítomnosti FO','Denní světlo FD','Konstantní osvětlenost FC'],[[r['zone_id']+' / '+_client_number(r['area_m2']),r['light_source_type'],_client_number(r['average_required_illuminance_lx']),_client_number(r['factors']['Fsource']),_client_number(r['factors']['FO']),_client_number(r['factors']['FD']),_client_number(r['factors']['FC'])] for r in fg.get('lighting',[])])
    lighting_notes={}
    for row in fg.get('lighting',[]):
        lighting_notes.setdefault(row['factors']['aggregation'],[]).append(row['zone_id'])
    for note,zones in lighting_notes.items():
        scope='Všechny uvedené zóny' if len(lighting_notes)==1 and len(zones)>1 else ', '.join(zones)
        story.append(p(scope+' – '+note))
    # Shared TV retains the same derived reporting boundary in both summaries.
    # All other branches preserve their original displayed calculation ports.
    table((['Služba – technický souhrn','η distribuce a akumulace / sdílení','Celková dodaná energie účelu MWh/rok'] if fg.get('dhw_systems') else ['Služba – výpočtové údaje','η rozvodu / sdílení příslušné větve','Celková dodaná energie účelu MWh/rok']),[[_diagnostic_DHW_eta_caption(r['service'],USES.get(r['service'],r['service'])+(' (η místností M2)' if service_efficiency_label(r['service'],systems)!=USES.get(r['service'],r['service']) else ''),fg),' / '.join(_client_number(value) for value in _technical_service_efficiencies(r,fg)),_client_number(r.get('end_use_delivered_mwh',0.))] for r in systems.get('services',[])])
    table(['Osvětlení / zóna','Doplňující instalovaný příkon kW','Měrný příkon W/(m²·lx)'],[[r['zone_id'],_client_number(r.get('installed_input_kw')),_client_number(r.get('lighting_w_m2_lx'))] for r in systems.get('lighting',[])])
    table(['Větrání – ventilátorový operand / zóna','SFP jednotlivého ventilátoru Ws/m³','Jmenovitý průtok m³/h'],[[r['zone_id'],_client_number(r.get('sfp_ws_m3')),_client_number(r.get('nominal_flow_m3_h'))] for r in systems.get('ventilation',[])])
    fpv=fg.get('pv') or {}
    if fpv.get('present'):
        table(['Fotovoltaická soustava','Hodnota'],[['Využití soustavy','Dodávky službám PENB podle hodinové knihy, odděleně od ostatních spotřebičů'],['Celková účinná plocha / počet panelů',_client_number(fpv['collector_area_m2'])+' m² / '+str(fpv['module_count'])+' ks'],['Instalovaný špičkový výkon / účinnost panelu',_client_number(fpv['capacity_kwp'])+' kWp / '+_client_number(fpv['panel_efficiency']*100)+' %'],['Objem zásobníku vody',_client_number(fpv['thermal_store_l'])+' l'],['Typ akumulátorů / využitelná kapacita',fpv['reported_battery_type']+' / '+_client_number(fpv['battery_capacity_kwh'])+' kWh'],['Celková roční výroba',_client_number(fpv['annual_generation_kwh']/1000)+' MWh/rok'],['Využito pro výpočet neobnovitelné primární energie',_client_number(fpv['annual_credited_solar_input_kwh']/1000)+' MWh/rok']])
        story.append(p(fpv['primary_benefit_basis']+' Účetní příspěvek: '+_client_number(fpv['annual_grid_primary_displacement_kwh']/1000)+' MWh/rok. Výroba, terminálový výstup baterie, alokovaný vstup včetně ztrát a teplo předehřevu nejsou zaměnitelné; úplná samostatná kniha je ve výpočetní příloze.'))
    if configuration is not None and configuration.pv.array_planes:
        table(['Pole FVE','Špičkový výkon','Azimut od severu','Sklon','Podklad'],
            [[plane.id,_client_number(plane.capacity_kwp)+' kWp',_client_number(plane.azimuth_deg)+'°',
              _client_number(plane.tilt_deg)+'°',plane.basis] for plane in configuration.pv.array_planes])
    new_section('H');measures=data.get('measures')
    if measures:
        if not measures['required']:story.append(p(measures['reason']))
        else:
            stage_labels=['KROK1 – Obálka budovy a sluneční zisky','KROK2 – Zpětné získávání energie','KROK3 – Technické systémy']
            grouped=[[],[],[]]
            for row in measures['package']['measures']:
                stage=((formal.get('H') or {}).get('measure_steps') or {}).get(row['id']);index={'envelope':0,'recovery':1,'systems':2}.get(stage,2);grouped[index].append(row)
            for label,rows in zip(stage_labels,grouped):
                story.append(p(label,'Heading2'))
                if not rows:story.append(p('Samostatné opatření v tomto kroku se v doloženém souboru nenavrhuje; stávající soustava zůstává zachována.'))
                for row in rows:story.append(p(row['description']));source(row['technical_feasibility_basis'])
            source(measures['package']['indoor_environment_and_cost_effectiveness_basis'])
    story.append(p('KROK4 – Posouzení alternativních systémů','Heading2'))
    table(['Alternativa','Technicky','Ekonomicky','Ekologicky','Popis návrhu / zdůvodnění'],
        [_client_alternative_row(row) for row in data.get('alternatives',[])],
        [width*.22,width*.12,width*.12,width*.12,width*.42])
    technical_bases={json.dumps(r['inputs']['technical_basis'],sort_keys=True):r['inputs']['technical_basis'] for r in data.get('alternatives',[])}
    for basis in technical_bases.values():source(basis)
    for assessment in data.get('alternatives',[]):
        if assessment.get('economic_explanation'):story.append(p(assessment['economic_explanation']))
        detail=chp_alternative_detail_table(assessment,_client_number)
        if detail is None:continue
        story.append(p(detail['title'],'Heading2'));story.append(p(detail['pair']))
        table(['Položka','Výchozí stav po krocích1–3','Navržený upgrade'],detail['rows'],[width*.54,width*.23,width*.23])
        story.append(p(detail['energy_boundary']));story.append(p(detail['cost_boundary']))
        for basis in detail['source_bases']:source(basis)
    h=formal.get('H') or {}
    if h.get('required'):
        story.append(p('Alternativní systémy byly zdrojově posouzeny pro stav po doporučených krocích1–3.'))
        source(h['alternatives_scope']['source_basis'])
        for key,label in [('needs_kwh','Potřeba energie na vytápění, chlazení a TV'),('delivered_kwh','Celková dodaná energie'),('primary_kwh','Neobnovitelná primární energie')]:
            table([label,'Stávající stav','Po opatřeních','Úspora'],[['MWh/rok']+[_client_number(h[x][key]/1000) for x in ('before','after','savings')],['kWh/(m²·rok)']+[_client_number(h[x][key]/area) for x in ('before','after','savings')]])
        story.append(p('Třída neobnovitelné primární energie: '+h['before_class']+' → '+h['after_class']+'. Všechny účinky jsou z jednoho společného přepočtu, nikoli součtem samostatných úspor.'))
    if measures and measures.get('required'):
        savings_labels=dict(heating_need_kwh='Potřeba tepla na vytápění',delivered_kwh='Dodaná energie',nonrenewable_primary_kwh='Neobnovitelná primární energie')
        table(['Doplňující úspora společného přepočtu','MWh/rok'],[[savings_labels[k],_client_number(v/1000)] for k,v in measures['savings'].items()])
    new_section('I');requirements=data.get('requirements');fi=formal.get('I') or {}
    if requirements:
        story.append(p('Účel a právní režim: '+requirements['purpose']+'; '+fi.get('applicability_reason','')))
        story.append(p('Závazné plnění požadavků pro tento účel: '+(_client_number(requirements['all_applicable_requirements_satisfied']) if requirements['applicable'] else 'X – požadavek se nestanovuje')))
        if fi.get('statutory_exemption'):
            exemption=fi['statutory_exemption']
            story.append(p('Doložený právní důvod: '+exemption['source_locator']+'. Výjimka nenahrazuje klasifikaci ani výpočet energie.'))
            for claim in exemption['claims']:
                source=claim['source_basis']
                story.append(p('Podklad výjimky '+claim['kind']+': '+source['title']+'; '+source['locator']+'.'))
        rp=fi.get('reference_parameters') or {};cp=fi.get('classification_parameters') or {}
        story.append(p(('Požadavková' if fi.get('reference_role')=='requirement' else 'Klasifikační')+' referenční úroveň: '+str(rp.get('requirement_regime','neuvedeno'))+'; redukční činitel obálky fR='+_client_number(rp.get('envelope_reduction_factor'))+'.'))
        story.append(p('Samostatná klasifikační stupnice grafiky: nZEB2022; fR='+_client_number(cp.get('envelope_reduction_factor'))+'. Požadavková a klasifikační reference se nezaměňují.'))
        table(['Referenční zóna / druh užívání','Vztažná plocha m²','Potřeba vytápění kWh/(m²·rok)','Redukce primární energie %'],[[r['id']+' / '+('obytná' if r['residential'] else 'neobytná')+' / '+r['profile'],_client_number(r['reference_area_m2']),_client_number(r['heating_need_kwh_m2a']),_client_number(r['reduction_percent'])] for r in fi.get('zones',[])])
        story.append(p('Plošně vážená redukce primární energie: '+_client_number(fi.get('reduction_percent'))+' %.'))
        selected=fi.get('selected_checks',[]);labels=dict(nonrenewable_primary='Primární energie kWh/(m²·rok)',delivered='Dodaná energie kWh/(m²·rok)',mean_u='Průměrný součinitel W/(m²·K)')
        branch_labels=dict(new_building_all_three='Novostavba – současné splnění tří ukazatelů',primary_and_mean_u='§6(2)(a): primární energie a obálka',delivered_and_mean_u='§6(2)(b): dodaná energie a obálka',changed_elements_and_systems='§6(2)(c)+(d): měněné konstrukce a technické systémy')
        if fi.get('selected_branch_id'):story.append(p('Posuzovaná cesta: '+branch_labels.get(fi['selected_branch_id'],fi['selected_branch_id'])+'.'))
        if len(fi.get('branches',[]))>1:
            table(['Alternativní cesta – postačí jedna','Splněna'],[[branch_labels.get(b['id'],b['id']),_client_number(b['satisfied'])] for b in fi['branches']])
        def criterion_label(r):
            return (r.get('id','')+(' / '+r['criterion_id'] if r.get('criterion_id') else '')+' / '+r['indicator']+' ['+r.get('unit','')+']') if r.get('kind') else labels.get(r['indicator'],r['indicator'])
        table(['Závazný ukazatel / identifikace prvku nebo soustavy','Hodnocená budova','Přípustná mez','Splněno'],[[criterion_label(r),_client_number(r['actual']),('≤ ' if 'maximum' in r else '≥ ')+_client_number(r.get('maximum',r.get('minimum'))),_client_number(r['satisfied'])] for r in selected] or [['X','X','X','X']])
        if fi.get('nonbinding_checks'):
            story.append(p('Následující srovnání jsou pouze diagnostická; nezvolené alternativy §6(2) ani prodej/pronájem nejsou samostatným závazným nesplněním. Příslušné povinné tabulky mají X.'))
            table(['Diagnostika – nezávazné','Hodnocená budova','Referenční mez','Srovnání'],[[labels.get(r['indicator'],r['indicator']),_client_number(r['actual']),_client_number(r.get('maximum',r.get('minimum'))),_client_number(r['satisfied'])] for r in fi['nonbinding_checks']])
    new_section('J');j=formal.get('J') or {}
    table(['Výpočtové a klimatické údaje','Použitý zdroj'],[['Software',j.get('name','neuvedeno')],['Verze',j.get('version','neuvedeno')],['Výpočtová metoda',j.get('method','neuvedeno')],['Klimatická data',j.get('climate','neuvedeno')],['Otisk implementace',j.get('implementation_sha256','neuvedeno')],['Otisk profilů užívání',j.get('profiles_sha256','neuvedeno')],['Otisk kalendáře',j.get('calendar_sha256','neuvedeno')]],[width*.4,width*.6])
    story.append(p('Součást projektové dokumentace: '+_client_number(metadata.get('part_of_project_documentation'))))
    for key,value in metadata.get('project_documentation',{}).items():story.append(p(key+': '+value))
    story.append(p('Informace k realizaci, stanovení nákladů a možnostem financování:'))
    if not metadata.get('implementation_information_sources') and (data.get('measures') or {}).get('required') is False:story.append(p('V tomto případě nebyla navržena opatření; zákonná výjimka podle §7a(4)(e) je doložena v části H.'))
    for basis in metadata.get('implementation_information_sources',[]):source(basis)
    new_section('K')
    for label in ['Energetický specialista','Číslo oprávnění','Společnost','Kontaktní údaje','Určená osoba a její oprávnění','Evidenční číslo ENEX','Datum vypracování','Platnost do']:
        story.append(p(label+': __________________'))
    story.append(p('Podpis specialisty: __________________'))
    def footer(c,doc):
        c.saveState();c.setFont('Rebuild',7);c.setFillColor(colors.HexColor('#597167'));c.drawString(42,22,'Pracovní náhled – nelze vydat' if preview else 'Nepodepsaný podklad – vyžaduje odborné převzetí a podpis');c.drawRightString(A4[0]-42,22,str(doc.page));c.restoreState()
    import tempfile
    target=Path(path)
    with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.'+target.stem+'-',suffix='.pdf',delete=False) as pending:
        pending_path=Path(pending.name)
    try:
        SimpleDocTemplate(str(pending_path),pagesize=A4,leftMargin=42,rightMargin=42,topMargin=32,bottomMargin=36,title='PENB – nepodepsaný podklad',author='RE:BUILD').build(story,onFirstPage=footer,onLaterPages=footer)
        proof=_verify_client_pdf(pending_path,contract)
        if not preview and proof['rendered_current_template_verified'] is not True:
            raise ValueError('Aktuální předepsaný vzor nebyl ověřen: '+str(proof['current_template_layout_reasons']))
        pending_path.replace(target)
    except Exception:
        pending_path.unlink(missing_ok=True)
        raise
    proof.update(preview=preview,calculation_gate_recomputed=not preview,
        calculation_readiness_status=readiness['status'] if readiness else 'not_accepted_by_preview')
    return proof


def create_development_annex(path,result):
    """Explicit diagnostic/reproduction artifact, separate from client PENB."""
    return create(path,{**result,'document_output_kind':'development_annex'})


def create(path,result):
    ready=result.get('case_readiness',{}).get('can_generate_complete_unsigned_penb') is True
    annex=result.get('document_output_kind')=='development_annex'
    _register_rebuild_fonts()
    pdfmetrics.registerFontFamily('Rebuild',normal='Rebuild',bold='RebuildBold',italic='Rebuild',boldItalic='RebuildBold')
    styles=getSampleStyleSheet()
    for name in ['Normal','BodyText','Title','Heading1','Heading2','Heading3']:
        styles[name].fontName='Rebuild';styles[name].textColor=colors.HexColor('#203e39')
    styles['Normal'].fontSize=9;styles['Normal'].leading=13
    styles['BodyText'].fontSize=9;styles['BodyText'].leading=13;styles['BodyText'].spaceAfter=7
    styles['Title'].fontSize=27;styles['Title'].leading=32;styles['Title'].spaceAfter=15
    styles['Heading1'].fontSize=20;styles['Heading1'].leading=24;styles['Heading1'].spaceAfter=14
    styles['Heading2'].fontSize=12;styles['Heading2'].leading=16;styles['Heading2'].spaceBefore=10
    small=ParagraphStyle('small',parent=styles['Normal'],fontSize=7,leading=10)
    p=lambda text,style='BodyText':Paragraph(escape(str(text)).replace('\n','<br/>'),styles[style])
    number=lambda value:f'{value:,.1f}'.replace(',',' ').replace('.',',')
    story=[];width=A4[0]-92
    def table(headers,rows,widths=None,row_padding=7,compact=False):
        cell_style=ParagraphStyle('compact',parent=styles['Normal'],fontSize=7,leading=9) if compact else styles['Normal']
        cell=lambda x:Paragraph(escape(str(x)).replace('\n','<br/>'),cell_style)
        data=[[cell(x) for x in headers]]+[[cell(x) for x in row] for row in rows]
        t=Table(data,colWidths=widths or [width/len(headers)]*len(headers),repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e3ebe6')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,0),.6,colors.HexColor('#859c91')),('LINEBELOW',(0,1),(-1,-1),.3,colors.HexColor('#d9e2dc')),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),row_padding),('BOTTOMPADDING',(0,0),(-1,-1),row_padding)]))
        story.append(t);story.append(Spacer(1,8))
    def heading(title):story.extend([PageBreak(),p(title,'Heading1')])
    cfg=result['configuration'];actual=result['cases']['actual'];ref=result['cases']['reference'];area=result['energy_reference_area_m2']
    presentation=penb_protocol_acceptance.energy_tables(
        result, hourly_archive=Path(path).parent/'actual-systems.csv.gz')
    graphic=penb_protocol_acceptance.graphic_data(result)
    if not annex:
        story.extend([GraphicSummary(result,graphic,presentation,1,width),PageBreak(),
                      GraphicSummary(result,graphic,presentation,2,width),PageBreak()])
    story.extend([Spacer(1,24),p('RE:BUILD / ENERGETICKÉ POSOUZENÍ','Heading2'),p('Výpočetní příloha k PENB' if annex else 'Nepodepsaný PENB' if ready else 'Pracovní podklad\npro zpracování PENB','Title'),p(result['project_name'],'Heading1'),p(cfg['address'] or 'Adresa dosud neurčena'),Spacer(1,12)])
    area_caption=('zdrojově doložená vnější plocha' if result['geometry'].get('energy_reference_area_verified') else
        'zadaná, dosud nepotvrzená' if result['geometry'].get('energy_reference_area_provided') else 'odhad z vnitřních ploch')
    table(['Stav dokumentu','Identifikace'],[['VÝPOČETNÍ A REPRODUKČNÍ PŘÍLOHA' if annex else 'ÚPLNÝ NEPODEPSANÝ PENB – K ODBORNÉMU PŘEVZETÍ' if ready else 'NEOVĚŘENÝ PRACOVNÍ NÁVRH - NELZE VYDAT JAKO PENB',f"Revize {result['revision']} / {result['created'][:10]}"],['Výpočtová cesta', 'Vlastní hodinový vícezónový řešič; bez EnergyPlus, Excelu a VBA'],['Plocha pro přepočet',number(area)+' m² - '+area_caption]], [width*.42,width*.58])
    story.extend([p('Příloha dokumentuje podrobné vstupy, reference, bilance a přezkum použitých výpočtových metod. Klientský protokol a grafické znázornění se předávají v samostatném souboru s vlastní aktuální přejímkou.' if annex else 'Dokument obsahuje výpočet hodnocené budovy, použité reference, bilance soustav a povinné části protokolu v doloženém rozsahu; před vydáním jej musí odborně převzít oprávněný energetický specialista.' if ready else 'Dokument obsahuje skutečně provedený výpočet, pracovní referenční budovu, bilance technických systémů a návrhy opatření; výsledky ani třídy nelze použít jako ověřený průkaz, dokud nebudou odstraněny uvedené nedostatky.'),p('Přehled výchozího stavu','Heading2')])
    table(['Ukazatel','Roční hodnota','Měrná hodnota'],[['Potřeba tepla na vytápění',number(actual['thermal']['annual_heating_need_kwh'])+' kWh',number(actual['thermal']['annual_heating_need_kwh']/area)+' kWh/m²'],['Dodaná energie',number(actual['systems']['annual_delivered_kwh'])+' kWh',number(actual['systems']['annual_delivered_kwh']/area)+' kWh/m²'],['Neobnovitelná primární energie',number(actual['systems']['annual_nonrenewable_primary_kwh'])+' kWh',number(actual['systems']['annual_nonrenewable_primary_kwh']/area)+' kWh/m²']])
    pclass=result['indicators']['actual']['nonrenewable_primary']
    story.extend([p('Neobnovitelná primární energie' if ready else 'Neobnovitelná primární energie - pracovní klasifikace','Heading2'),ClassScale(pclass['energy_class'],pclass['actual'],working=not ready),p('Originály a původní geometrie byly zachovány; přesné vstupy a hodinová data jsou v přiloženém reprodukčním balíčku.')])
    review=result.get('evidence_workflow')
    heading('Budova, geometrie a zóny')
    if review:
        b=review['building_inputs']
        story.append(p('Podklady této budovy: '+('úplné výpočtové zadání' if b['complete'] else 'neúplné nebo rozporné zadání')+f"; {b['groups_complete']}/{b['groups_total']} skupin s aktuálním doložením. Stav implementace jádra je uveden samostatně."))
    g=result['geometry']
    declared={zid for zid,u in cfg['zones'].items() if u.get('declared_profile') is not None}
    verified={z['zone_id'] for z in result['zones'] if (z.get('profile_basis') or {}).get('normative_use_verified')}
    captions=[]
    if len(declared)<len(cfg['zones']):captions.append('Pojmenované profily MPO a jejich 365denní kalendáře.')
    if verified:captions.append('Doložené individuální typické profily neobytných zón podle přílohy 5 D.2.')
    if declared-verified:captions.append('Vlastní pracovní profily bez ověřeného přiřazení k české metodice.')
    profile_caption=' '.join(captions)
    has_ground=any(e['boundary']=='Ground' for e in result.get('envelope_elements',[]))
    table(['Kontrola','Výsledek'],[['Uzavření analytických obálek','Vyhovuje' if g['closed_shell'] else 'Nevyhovuje'],['Tepelné zóny / uzly',f"{len(result['zones'])} / {g['node_count']}"],['Fyzické příčky / vzduchová propojení',f"{g['partitions']} / {g['air_links']}"],['Normové klima','MPO ENB2023, 8760 hodin - společné české klima'],['Využití / kalendář',profile_caption]])
    table(['Zóna','Plocha m²','Objem m³','Profil / stav'],[[z['name'],number(z['area_m2']),number(z['volume_m3']),cfg['zones'][z['zone_id']]['profile_id']+(' / upravovaná' if z['conditioned'] else ' / nevytápěná')] for z in result['zones']],[width*.42,width*.15,width*.15,width*.28])
    if g['air_links']:story.append(p('Otevřená propojení mezi zónami mají oboustranný přenos vzduchu podle deklarovaného pracovního průtoku.'))
    if any(not z['conditioned'] for z in result['zones']):story.append(p('Nevytápěné prostory mají vlastní vypočtenou teplotu a sdílejí fyzické hranice se sousedními zónami.'))
    if g.get('adiabatic_groups'):story.append(p('Adiabatické hranice jsou převzaté z analytického modelu a nepřenášejí teplo do vnějšího prostředí.'))
    coupling=actual['thermal'].get('coupling_audit',{})
    if coupling.get('method')=='uncoupled_iso52016':
        story.append(p('Nepropojené tepelné zóny: příčky jsou rozdělené adiabatickým řezem se zachováním jedné fyzické kapacity; nejde o propojenou hodinovou metodu přílohy D.'))
    directed=actual['thermal'].get('directed_airflow')
    if directed:
        story.append(p('Jednosměrný přenos vzduchu: používá se aktuální teplota dodávající zóny a doložený venkovní přívod i odvod; základní vyvážené větrání je samostatné. Tato větev nepotvrzuje úplnou normovou vazbu příček.'))
        table(['Z dodávající zóny','Do přijímající zóny','Průtok m³/h'],[
            [x['source_zone'],x['target_zone'],number(x['flow_m3_h'])] for x in directed['transfers']])
        table(['Zóna','Venkovní přívod m³/h','Venkovní odvod m³/h'],[
            [z,number(q),number(directed['outdoor_exhaust_m3_h'][z])] for z,q in directed['outdoor_supply_m3_h'].items()])
    protocol=result.get('protocol',{})
    if protocol.get('metadata'):
        m=protocol['metadata']
        table(['Identifikační údaj','Doložená hodnota'],[
            ['Obec / část obce',m['municipality']+' / '+m['municipality_part']],
            ['Ulice / číslo',m['street']+' / '+m['house_number']],
            ['Katastrální území / parcely',m['cadastral_territory']+' / '+', '.join(m['parcel_numbers'])],
            ['Převládající využití / období výstavby',m['predominant_use']+' / '+m['construction_period']],
            ['Objem ve vnějších rozměrech',number(m['external_conditioned_volume_m3'])+' m³']], [width*.44,width*.56])
        story.append(p(m['building_description']))
    heading('Konstrukce a technické systémy')
    used_constructions={e.get('construction') for e in result.get('envelope_elements',[])}
    if result.get('geometry',{}).get('partitions'):used_constructions.add('internal')
    table(['Použitá konstrukce','U výchozí W/(m²K)','Kandidát UN,20','Použitá kapacita kJ/(m²K)'],[[MATS.get(k,k),f"{v['u_w_m2k']:.3f}".replace('.',','),f"{cfg['reference_un20'][k]:.3f}".replace('.',','),number(0 if (v.get('kind') or k) in ['window','door'] else v['capacity_j_m2k']/1000)] for k,v in cfg['constructions'].items() if k in used_constructions],[width*.4,width*.2,width*.2,width*.2])
    if used_constructions & {'window','door'}:
        story.append(p('Okna a dveře mají v hodinovém modelu dva bezkapacitní uzly podle ISO 52016-1 §6.5.7.4; původní zadané hodnoty zůstávají v reprodukčním balíčku.'))
    if actual['systems'].get('fuel_energy_output_basis')=='net_calorific_value':
        story.append(p('Palivové energie ukazatelů jsou vztažené k výhřevnosti podle §2 písm. h vyhlášky264/2020 Sb.; komponentní bilance kotlů na spalné teplo zůstávají samostatné. Převod používá doložený poměr HHV/LHV a provádí se jednou před součtem energonositelů a primární energie.'))
    accounting=actual['systems'].get('iso52000_accounting_audit')
    if accounting:
        heading('Hranice a vážení energie podle ISO 52000-1')
        chp_rows=chp_primary_accounting_rows(actual['systems'])
        if chp_rows is not None:
            table(['Kombinované započtení kogenerace a místní elektřiny','kWh/rok'],
                [[label,number(value)] for label,value in chp_rows],[width*.72,width*.28])
            story.append(p('Uvedeny jsou finální kroky A a B společného účtu skutečně použitého v části C. Samostatná národní kniha kogenerace je stav před navazujícím započtením FVE a akumulace; její roční součet se za kombinovaný výsledek nedosazuje. Krok A není automaticky prostým součinem dodané energie a jednoho skalárního faktoru.'))
            story.append(p('Fyzické palivo a NET elektřina kogenerace, elektřina po vlastní spotřebě, případná FVE a přetok mají oddělené zdrojové knihy. Český ukazatel dodané energie podle §4 a vážení primární energie podle §5 vyhlášky264/2020 Sb. nejsou totéž co fyzický odběr elektřiny ze sítě. Kogenerace se nevydává za solární zdroj ani za nepřítomnou místní výrobu.'))
        elif accounting.get('weighted_result_used_in_primary_indicator'):
            a=accounting['annual']
            table(['Použité neobnovitelné vážení','kWh/rok'],[
                ['Vážená dodaná energie',number(a['weighted_delivered_kwh'])],
                ['Vážený export',number(a['weighted_exported_kwh'])],
                ['Výsledný ukazatel',number(a['weighted_net_kwh'])]],[width*.72,width*.28])
            story.append(p('Ukazatel přímo používá časové vážení skutečné matice energonositelů a účelů podle vybraných článků 9.6 a 11.6 dodané ČSN EN ISO 52000-1:2018. Použity jsou české faktory neobnovitelné primární energie, nikoli automatické evropské informativní výchozí hodnoty.'))
            if actual['systems'].get('photovoltaic_grid_export'):
                story.append(p('Zvolená doložená větev uplatňuje podle §5 odst.2 a4 a přílohy3 vyhlášky264/2020 Sb. zápočet2,1 kWh neobnovitelné primární energie na každou skutečně modelovanou kWh přebytku dodaného do veřejné sítě. Vnitřní nehodnocená spotřeba se nepřejmenovává na přetok a její volitelný benefit se neuplatňuje. Zápočet nemění celkovou dodanou energii služeb a není záporným odběrem elektřiny.'))
            elif actual['systems'].get('photovoltaic_battery_subsystem'):
                story.append(p('Zvolená větev používá zdrojově deklarovaný bateriový subsystém a jeho úplný vstup včetně přidělených ztrát; vlastní solární energie má faktor0, síťová elektřina2,1. Volitelný benefit skutečných přetoků se neuplatňuje. Fyzické porty nejsou zaměněny za alokované vstupy služeb.'))
            elif actual['systems'].get('photovoltaic_accounting'):
                story.append(p('Zvolená hodinová větev FVE uplatňuje pouze současnou vlastní spotřebu pro služby PENB; volitelný benefit náhrady primární energie z přebytků se podle §5 odst.2 vyhlášky264/2020 Sb. výslovně neuplatňuje. Nulový exportní benefit není vydáván za českou výchozí hodnotu k_exp. Výroba, ostatní spotřeby a přetoky zůstávají vykázané.'))
            elif cfg.get('pv',{}).get('capacity_kwp'):
                story.append(p('Případ obsahuje místní výrobu elektřiny, která je vykázaná v samostatné bilanci. Úplné aktuální doložení zvoleného českého započtení FVE dosud není součástí tohoto pracovního zadání.'))
            else:
                story.append(p('Tento případ nemá výrobu místní elektřiny, akumulaci ani export.'))
        else:
            story.append(p('Tento případ používá pracovní větev místní elektřiny, akumulace nebo zápočtu exportu. Nezávislý komponentní výpočet ISO 52000 rozlišuje krok A a krok B i spotřeby mimo ENB; úplná normová výroba, akumulace a česká způsobilost tohoto pracovního scénáře zůstávají k doložení.'))
        story.append(p('Role energonositele se nezaměňuje s importem ze sítě: místní solární energie a teplo prostředí mají samostatné role v českém ukazateli dodané energie. Oprava 1:2023 upřesňuje terminologii; výkonová hustota záření W/m² není dávka energie za období Wh/m² a pasivní solární zisky nejsou aktivní solární zařízení.'))
    native_ventilation=actual['thermal'].get('passive_heat_recovery_audit',{})
    for zone_id,vent in native_ventilation.items():
        selected=vent.get('selected_standard') or {}
        if not selected.get('selected_CSN_route'):continue
        heading('Větrání - vybraná ČSN EN 16798-5-1')
        standard=selected['efficiency_test_standard'];quality=selected['quality_control'];fan=vent['fan_ledger_context']
        story.append(p('Zóna '+zone_id+'; hranice účinnosti '+standard+'; výběr voleb: '+selected['choices_basis']['title']+'. Výpočet používá aktuální teplotu odvodu téže hodiny, samostatný fyzický průtok a nerekuperovanou infiltraci.'))
        if standard in ['EN13141-7_unit','EN13141-8_unit']:
            story.append(p('Jednotka zkoušená podle EN 13141-7/-8: vztah 30a stanoví nulové dodatečné zvýšení teploty ventilátorem v přívodu i odvodu. Účinek ventilátorů se nepřidává znovu k účinnosti jednotky; jejich elektřina zůstává započtena jednou. Jde o ekvivalentní zkušební teplotní hranici, nikoli úplný důkaz bilance celé jednotky.'))
        else:
            story.append(p('Účinnost samotného výměníku; samostatně doložené teplo ventilátorů je přiřazeno podle jejich umístění a započteno jednou.'))
        table(['Kontrola podle článku 7','Hodnota'],[
            ['SFP jednoho ventilátoru W/(m³/s)',number(fan['sfp_ws_m3'])],
            ['Počet ventilátorů',str(fan['fan_count'])],
            ['Elektřina ventilátorů kWh/rok',number(vent['fan_electricity_kwh'])],
            ['Použitá objemová kapacita vzduchu Wh/(m³K)',f"{vent['air_capacity_wh_m3k']:.8f}"],
            ['Zemní předehřev / recirkulace kWh','0 / 0 - v deklarovaném rozsahu nejsou'],
            ['Ztráty potrubí / pláště kWh','0 / 0 - výslovně adiabatické'],
            ['Voda pro zvlhčování kg','0 - bez zvlhčování']],[width*.72,width*.28])
        story.append(p('Podklad nulových ostatních úprav: '+selected['zero_other_treatments_basis']['title']+'. Volby představují doložený vstup tohoto případu; automaticky neověřují skutečný výrobek ani instalaci podle článku 8. Bypass, námraza mimo doloženou oblast, aktivní úpravy a společné vícezónové jednotky do této větve nespadají.'))
        proof=result.get('verification_scope',{}).get('actual_ventilation_acceptance')
        if proof:
            accepted=proof['status']=='verified_component_for_declared_scope'
            composition=result['verification_scope'].get('actual_ventilation_thermal_composition',{})
            table(['Přejímka skutečné VZT','Aktuální stav'],[
                ['Zdrojový aktuální operátor','Ověřen' if accepted else 'Neuzavřen'],
                ['Výsledný tepelný port 8760 hodin','Ověřen' if accepted and proof.get('room_boundary_results_checked') else 'Neověřen'],
                ['Elektřina ventilátorů 8760 hodin','Ověřena' if accepted and proof.get('fan_results_checked') else 'Neověřena'],
                ['Vazba na přijatý jednozónový tepelný základ','Ověřena' if composition.get('accepted') else 'Neuzavřena']],
                [width*.72,width*.28])
            story.append(p('Přívodní teplota a teplota na vstupu do výměníku jsou uložené v hodinovém CSV a ověřují se také při skutečném replay. Současný vzduchový člen byl prověřen ve skutečné matici řešiče i s operativní regulací; přejímka není novým nezávislým odvozením všech povrchových uzlů ani potvrzením skutečného výrobku.'))
            for reason in proof.get('reasons',[]):story.append(p(reason['detail']))
    reference_ventilation_rows=[]
    for role in ('reference','reference_requirement'):
        case=result['cases'].get(role)
        if case is None:continue
        recoveries=case['thermal'].get('reference_ventilation_recovery_audit',{})
        fans=case['systems'].get('reference_ventilation_fan_audit',{})
        for zid,recovery in recoveries.items():
            model=recovery['model'];fan=fans.get(zid,{})
            current=model.get('coefficient_evidence') is not None
            reference_ventilation_rows.append([case_label(role)+' / '+zid,
                number(100*model['sensible_efficiency'])+' %',
                'Aktuální H' if current else 'Předchozí hodina',
                'Nedoložen' if fan.get('normalization_basis')!='source_declared_nominal_flow' else number(fan['nominal_flow_m3_h']),
                number(fan['profile_peak_flow_m3_h']) if fan else 'Nevykázán',
                number(fan['annual_electricity_kwh']) if fan else 'Nevykázána'])
    if reference_ventilation_rows:
        heading('Referenční větrání - oddělený roční H koeficient a ventilátory')
        story.append(p('Právní roční koeficient ηH,hr,R pro měrný tepelný tok je 0 % v obytné a 30 % v jiné než obytné zóně; není to jmenovitá účinnost skutečné jednotky. Aktuální H větev snižuje pouze vodivost způsobilého větracího proudu. Fyzický průtok zůstává zachován a infiltrace se nerekuperuje.'))
        table(['Účel / zóna','Roční ηH','Teplotní základ','q jmen. m³/h','Maximum profilu m³/h','Ventilátory kWh/rok'],
            reference_ventilation_rows,[width*.25,width*.10,width*.17,width*.15,width*.16,width*.17],compact=True)
        story.append(p('Referenční SFP jednoho ventilátoru je 1500 W·s/m³ násobené činitelem z poměru hodinového a doloženého jmenovitého průtoku podle přílohy 1 odst. 8 a 9 vyhlášky 264/2020 Sb.; elektřina se násobí počtem ventilátorů právě jednou. Údaje zařízení v části G mají vlastní vykazovací roli a nenahrazují chybějící výpočtový podklad. Nedoložený jmenovitý průtok znamená zachovanou starší normalizaci maximem profilu bez této zdrojové přejímky.'))
        review=result.get('verification_scope',{}).get('reference_ventilation_acceptance')
        if review:
            label=('Dílčí operátor i všech 8760 výsledných hodin ověřeny' if review.get('fan_results_checked') and review['status']=='verified_component_for_declared_scope' else
                'Ověřen pouze vstup a operátor' if review['status']=='verified_component_for_declared_scope' else 'Dílčí přejímka není úplná')
            story.append(p(label+'. Rozsah: mechanické větrání a roční vytápění; přirozená reference, chlazení a úplná přejímka PENB mají samostatné podmínky.'))
            for reason in review.get('reasons',[]):story.append(p(reason['detail']))
    pressure_audit=actual['thermal'].get('pressure_airflow_audit',{})
    if pressure_audit.get('thermal_feedback_integrated'):
        heading('Tlaková infiltrace a teplota zón')
        story.append(p('Netěsnosti obálky podle EN16798-7 se řeší společně s teplotou vzduchu aktuální hodiny; hygienické vyvážené větrání zůstává samostatné. Výšky, tlakové součinitele, n50, vzduchový objem a korekce větru mají doložený původ v zadání.'))
        table(['Kontrola konvergence','Největší odchylka'],[
            ['Hmotnostní bilance',f"{pressure_audit['maximum_mass_balance_error_kg_h']:.3g} kg/h"],
            ['Změna teploty mezi iteracemi',f"{pressure_audit['maximum_temperature_iteration_error_k']:.3g} K"],
            ['Změna tepelného toku prouděním',f"{pressure_audit['maximum_flow_heat_iteration_error_w']:.3g} W"]], [width*.7,width*.3])
        story.append(p('Numerická konvergence neprokazuje úplnou normovou přejímku; společná tlaková síť propojených větracích zón není touto dílčí větví pokrytá.'))
    story.append(p(cfg['reference_values_basis']))
    for key,value in cfg['constructions'].items():
        optics=value.get('glazing_optics')
        if optics:
            story.append(p('Prosklení '+key+': g zasklení '+format(optics['glass_solar_transmittance'],'.4g')+', podíl prosklení '+format(optics['glazing_fraction'],'.4g')+', propustnost celé výplně před stíněním '+format(value['effective_solar_transmittance'],'.4g')+'; zdroj '+optics['source_basis']['title']+'. Podíl rámu se uplatní jednou a referenční g zasklení 0,5 zachovává stejný podíl prosklení.'))
    for zid,row in result.get('hvac_gain_fraction_audit',{}).items():
        story.append(p('Konvektivní podíl v zóně '+zid+': vytápění '+number(100*row['heating_convective_fraction'])+' %, chlazení '+number(100*row['cooling_convective_fraction'])+' %; zbytek se předává povrchům. '+('Výslovně doložená odchylka.' if row['source_basis'] else 'Výchozí B.11 ISO 52016, popsané v nápovědě Energie2026.11; není potvrzením celého českého PENB.')))
    for key,row in result.get('glazing_u_audit',{}).items():
        story.append(p('U okna '+key+': deklarace '+row['declaration']+', sklon '+number(row['tilt_deg'])+'°; deklarované U '+number(row['declared_u_w_m2k'])+', přirážka '+number(row['delta_u_w_m2k'])+', výsledné U '+number(row['installed_u_w_m2k'])+' W/(m²K). Omezený postup popsaný v nápovědě výrobce, samostatný výběr referenčního střešního okna není tímto ověřený.'))
    for key,row in result.get('construction_capacity_calculations',{}).items():
        story.append(p(MATS.get(key,key)+': kapacita '+number(row['capacity_j_m2k']/1000)+' kJ/(m²K), třída rozložení '+row['mass_class']+', metoda '+row['method']+'; '+row['source_locator']+'.'))
    capacity=actual['thermal'].get('capacity_audit')
    if capacity:
        story.append(p('Kontrolní součet fyzických kapacit včetně vzduchu a nábytku: '+number(capacity['total_physical_j_k']/1e6)+' MJ/K; zemina není zahrnutá a sdílené příčky jsou započtené jednou. Tento součet není účinnou kapacitou referenční budovy.'))
    reference_capacity=result.get('reference_capacity_audit')
    if reference_capacity:
        story.append(p('Referenční vnitřní agregát 165 kJ/(m²K) je uplatněn na zdrojově doloženou užitnou plochu; fyzické kapacity obálky jsou vykázané samostatně.' if ready else reference_capacity['reason']))
    reference_calculations=result.get('reference_calculations')
    if reference_calculations:
        heading('Samostatné výpočty referenčních budov')
        story.append(p('Klasifikační a požadavková reference mají vlastní tepelné zadání, hodinovou bilanci, soustavy a primární energii. Výsledek jedné reference se nepřepočítává prostým poměrem U. Volba kapacit a úplné národní ověření se vykazují samostatně.'))
        table(['Účel / režim','fR / ΔU W/(m²K)','Teplo / chlad kWh','Dodaná / primární kWh'],[
            [('Klasifikace' if purpose=='classification' else 'Požadavky')+' / '+row['parameters']['primary_reduction_regime'],
             number(row['parameters']['envelope_reduction_factor'])+' / '+f"{row['parameters']['thermal_bridge_delta_u_w_m2k']:.3f}",
             number(row['annual_heating_need_kwh'])+' / '+number(row['annual_cooling_need_kwh']),
             number(row['annual_delivered_kwh'])+' / '+number(row['nonrenewable_primary_reference_kwh'])]
            for purpose,row in reference_calculations.items()], [width*.30,width*.18,width*.26,width*.26])
        for purpose,row in reference_calculations.items():
            story.append(p(purpose+'; otisk tepelného zadání: '+row['thermal_input_sha256']))
        plan=result.get('reference_plan',{})
        story.append(p('Režim požadavků: '+plan.get('evaluation','neuveden')+'; '+plan.get('source_locator','bez doložené právní větve')+'.'))
    shared=actual['systems'].get('shared_heating_dhw_dispatch')
    if shared:
        story.append(p('Společná výroba pro vytápění a TV: '+shared['service_priority']+'; dostupná provozní doba každého zařízení se započte jednou. '+
            ('Vybrané kotle používají metodu zkušebních bodů a vlastní teploty každé služby; pohotovost má jeden společný interval a doložené rozdělení mezi služby.' if shared.get('detailed_boiler_sources') else 'Účinnosti jsou doložené souhrnné vstupy.')+
            (' Vybraná deklarovaná sezonní větev H/TV je ověřená v rozsahu tohoto zadání.' if ready else ' Úplná normová validace soustav a národních voleb zůstává otevřená.')))
        table(['Zdroj','Provoz h/rok','Teplo H kWh','Teplo TV kWh','Pomocná elektřina kWh'],[
            [s['id'],number(s['active_hours']),number(s['services']['heating']['useful_output_kwh']),number(s['services']['dhw']['useful_output_kwh']),
             number(sum(v['auxiliary_kwh'] for v in s['services'].values()))] for s in shared['sources']],
            [width*.24,width*.19,width*.19,width*.19,width*.19])
        for source in shared['sources']:
            details=[x['equipment_calculation'] for x in source['services'].values() if x.get('equipment_calculation')]
            if details:
                story.append(p(source['id']+': '+details[0]['method']+'; palivo pohotovosti na spalné teplo je rozdělené mezi služby jednou, celkem '+number(sum(x['standby_allocation_kwh'] for x in details))+' kWh; ukazatele používají přepočtenou výhřevnost a údaje zkoušek a teplot mají samostatný původ v reprodukčním balíčku.'))
    for key,c in result.get('construction_calculations',{}).items():
        assembly=cfg['constructions'][key]['assembly'];basis=c['source_basis']
        status={'documented':'doložené vstupy','assumed':'pracovní předpoklady','mixed':'doložené údaje a předpoklady'}[c['input_status']]
        story.append(p(MATS.get(key,key)+': U odvozeno z výslovné skladby; horní/dolní mez odporu '+f"{c['upper_resistance_m2k_w']:.3f}/{c['lower_resistance_m2k_w']:.3f}"+' m²K/W, součet zadaných korekcí '+f"{c['calculated_correction_sum_w_m2k']:.4f}"+' W/(m²K); materiálové vstupy a národní volby tím nejsou automaticky ověřené.'))
        story.append(p('Původ: '+status+'; '+basis['title']+' ('+basis['edition']+'), '+basis['locator']+'. '+assembly['layout_note']))
        for conversion in c.get('conductivity_conversions',[]):
            story.append(p('Izolace '+conversion['layer_id']+': deklarovaná lambda '+str(conversion['declared_lambda_w_mk'])+', přirážka '+str(100*conversion['uplift_fraction'])+' %, použitá návrhová lambda '+str(conversion['design_lambda_w_mk'])+' W/(mK); příloha 5 C.1(c) vyhlášky 264/2020 Sb.'))
        table(['Vrstva','Tloušťka mm','Ekvivalentní odpor m²K/W'],[[layer['name'],number(layer['thickness_m']*1000) if layer['thickness_m'] is not None else 'Zadaný odpor',f"{calculated['equivalent_resistance_m2k_w']:.3f}"] for layer,calculated in zip(assembly['layers'],c['layers'])],[width*.48,width*.22,width*.3])
        if c.get('tapered_layer_calculation'):
            taper=c['tapered_layer_calculation']
            story.append(p('Spádová vrstva podle přílohy E ČSN EN ISO 6946:2020: plošný integrál místo průměrné tloušťky, oba povrchové odpory jsou zahrnuté jednou; vodivost '+str(taper['design_conductivity_w_mk'])+' W/(mK).'))
            table(['Část / vztah','Plocha m²','Tloušťka min–max mm','Spád %','U W/(m²K)'],[
                [row['id']+' / '+row['clause'],number(row['area_m2']),number(row['minimum_thickness_m']*1000)+'–'+number(row['maximum_thickness_m']*1000),number(row['slope_fraction']*100),f"{row['u_w_m2k']:.5f}"] for row in taper['parts']],
                [width*.25,width*.16,width*.25,width*.14,width*.2])
            story.append(p('Podklad geometrie: '+taper['geometry_basis']['title']+'; '+taper['geometry_basis']['locator']))
        if c.get('surface_convention_checked'):
            story.append(p('Povrchové odpory: '+BOUNDARIES[c['surface_boundary']]+f"; vnitřní/vnější {assembly['surface_resistance_inside_m2k_w']:.2f}/{assembly['surface_resistance_outside_m2k_w']:.2f} m²K/W; tato kontrola nepotvrzuje skutečné provedení na stavbě."))
        calculated_corrections=[row for row in c.get('correction_calculations',[]) if row['status']=='calculated']
        if calculated_corrections:
            table(['Vliv','Způsob stanovení','Korekce W/(m²K)'],[[CORRECTIONS[row['kind']],row.get('clause','Předem doložená hodnota'),f"{row['delta_u_w_m2k']:.5f}"] for row in calculated_corrections],[width*.38,width*.4,width*.22])
            story.append(p(f"U před korekcemi {c['uncorrected_u_w_m2k']:.6f}, použitá přirážka {c['applied_correction_w_m2k']:.6f} W/(m²K); do bilance se přenáší nezaokrouhlené U."))
    h=cfg['heating'];w=cfg['hot_water'];pv=cfg['pv']
    dispatch=actual['systems'].get('heating_source_dispatch')
    heating_description=(f"Samostatné zdroje podle tabulky; řazení {'prioritní' if dispatch['mode']=='priority' else 'paralelní'}; společný rozvod {h['distribution_efficiency']}; sdílení {h['emission_efficiency']}" if dispatch else f"{GENERATORS[h['kind']]} / {ENERGY[h['carrier']]}; účinnost nebo COP {h['performance']}; rozvod {h['distribution_efficiency']}; sdílení {h['emission_efficiency']}")
    if not dispatch and h['kind']=='boiler':
        heating_description+='; účinnost na '+('spalné teplo, poměr HHV/LHV '+str(h['fuel_hhv_lhv_ratio']) if h.get('fuel_energy_basis')=='gross_calorific_value' else 'výhřevnost')
    if shared:
        priority='přednost TV' if shared['service_priority']=='dhw_first' else 'přednost vytápění'
        heating_description=f"Společné zdroje vytápění a TV; {priority}; rozvod {h['distribution_efficiency']}; sdílení {h['emission_efficiency']}"
    if cfg.get('heating_circuits'):heating_description+='; rozvody a čerpadla jsou počítané výslovně podle samostatné tabulky'
    ground_description=('Celá rovnoměrná deska bez okrajové izolace podle vybraných článků ISO 13370; podlahové vrstvy, půl metru zeminy a virtuální vrstva jsou oddělené.' if cfg.get('ground_slabs') else 'Harmonická teplota a jednorozměrný odpor půdy - pracovní aproximace.' if has_ground else 'V zadání není kontakt se zeminou.')
    if any(g.get('edge_insulation') for g in cfg.get('ground_slabs',{}).values()):
        ground_description='Celá rovnoměrná deska s doloženou okrajovou izolací podle přílohy D ISO 13370; izolační přínos vstupuje do ekvivalentního U a virtuální vrstvy jednou.'
    if cfg.get('ground_assemblies'):ground_description='Jedna společná rovnoměrná deska; okrajové a centrální místnosti podle informativní přílohy E ISO 13370, samostatné virtuální hranice podle F a zachovaný vnější obvod.'
    if cfg.get('ground_basements'):ground_description='Vytápěný suterén podle vybraných článků ISO13370; oddělené ustálené a periodické toky podlahy a podzemních stěn.'
    if not has_ground:ground_description='Bez styku se zeminou; zemní výpočet se v tomto modelu nepoužil.'
    water_carrier='Společné zdroje vytápění a TV podle tabulky' if shared else ENERGY[w['generator']['carrier']]
    if actual['systems'].get('dhw_source_dispatch') and not shared:
        water_carrier='Vyhrazené zdroje TV: '+', '.join(sorted({ENERGY[s['carrier']] for s in actual['systems']['dhw_source_dispatch']['sources']}))
    if actual['systems'].get('CHP_annual_physical'):
        descriptions=consumed_chp_working_descriptions(actual['systems'],penb_protocol_acceptance.systems_table(result))
        heating_description=descriptions.get('heating',heating_description)
        water_carrier=descriptions.get('dhw',water_carrier)
    local_cold=actual['systems'].get('local_cold_source_ports')
    if local_cold and local_cold.get('local_generation'):
        source=local_cold['local_generation']
        heating_description=f"Lokální zdroj {source['system_id']}; odvozené hodinové palivové a pomocné toky EN15316-4-8; souhrnná účinnost zdroje se nepoužívá."
    battery_capacity=(pv['battery_subsystem']['battery']['usable_capacity_kwh'] if pv.get('battery_subsystem') else pv['battery_kwh'])
    thermal_preheater=actual['systems'].get('photovoltaic_thermal_store')
    pv_description=(f"{pv['capacity_kwp']} kWp; střídač {pv['inverter_kw']} kW; baterie {battery_capacity} kWh; patrona {pv['immersion_kw']} kW" if pv['capacity_kwp'] or battery_capacity or pv['immersion_kw'] else 'Bez FVE, baterie a elektrického předehřevu v zadání')
    if thermal_preheater:
        s=thermal_preheater['specification']
        pv_description=f"{pv['capacity_kwp']} kWp; baterie {battery_capacity} kWh; předřazený zásobník {s['store']['volume_l']} l; skutečný AC příkon patrony {s['heater_ac_power_kw']} kW; vypínací teplota {s['heater']['off_c']} °C"
    if pv.get('array_planes'):
        pv_description += '. ' + ', '.join(f"{a['id']} {a['capacity_kwp']:g} kWp (azimut {a['azimuth_deg']:g}°, sklon {a['tilt_deg']:g}°)" for a in pv['array_planes'])
    table(['Soustava hodnocené budovy','Deklarované pracovní zadání'],[['Vytápění',heating_description],['Teplá voda',(f"{water_carrier}; {w['hot_c']}/{w['cold_c']} °C; zásobník {w['storage_l']} l; rozvody {w['pipe_length_m']} m" if w['enabled'] else 'Příprava teplé vody není v zadání instalovaná')],['FVE a akumulace',pv_description],['Regulace', 'Automatický útlum '+('zahrnut' if cfg['automatic_setback'] else 'nezahrnut')],['Zemina',ground_description]], [width*.3,width*.7])
    if local_cold and local_cold.get('cold_storage'):
        cold=local_cold['cold_storage'];book=cold['calculation']
        heading('Chlazení s akumulací - skutečné hodinové porty')
        table(['Veličina','Hodnota'],[
            ['Dodané užitečné chlazení',number(book['totals']['delivered_cooling_kwh'])+' kWh'],
            ['Teplo odebrané generátorem',number(book['totals']['required_generator_extraction_kwh'])+' kWh'],
            ['Elektřina kompresoru',number(book['totals']['generator_electricity_kwh'])+' kWh'],
            ['Samostatná čerpadla',number(book['totals']['pump_electricity_kwh'])+' kWh'],
            ['Počáteční / konečná zásoba chladu',number(book['initial_cooling_stock_kwh'])+' / '+number(book['terminal_cooling_stock_kwh'])+' kWh']],
            [width*.63,width*.37])
        story.append(p('Cyklický fyzický stav je řešen z předepsané roční regulace. Výkon a elektřina kompresoru mají vlastní teplotní model; tepelné toky zásobníku nejsou elektřinou. Tato pracovní bilance sama nepotvrzuje formální výklad všech normových variant.'))
    if result.get('lighting_audit'):
        heading('Hodinové osvětlení - oddělené činitele')
        data=[]
        for zid,audit in result['lighting_audit'].items():
            data.append([zid,number(audit['actual']['maintenance_power_correction']),
                number(audit['actual']['total_kwh']),number(audit['reference']['total_kwh'])])
        table(['Zóna','Korekce údržby 0,8/MF','Skutečná kWh','Reference kWh'],data,[width*.25,width*.3,width*.225,width*.225])
        story.append(p('Činitel údržby není činitelem denního světla; elektřina a podíl tepla z osvětlení jsou oddělené. '+('V tomto ověřeném rozsahu je doložena absence využití denního světla, F_D=1; skutečné i referenční parametry se ověřují samostatně.' if ready else 'Hodinová větev používá doložené vnitřní denní lx a obsazenost, ale nenahrazuje úplný geometrický výpočet denního světla a clon podle přílohy F/ISO10916 ani nezávislou přejímku české reference.')))
    if pv['immersion_kw'] and not thermal_preheater:
        story.append(p('Provoz přebytkového předehřevu z FVE: '+('jen při odběru vody nejpozději do 24 hodin' if pv.get('preheat_operation')=='draw_within_24h' else 'trvalé nabíjení při dostupném přebytku')+'. Toto nastavení nenahrazuje model sezonního vypnutí centrálního zásobníku.'))
    if dispatch:
        source_table_start=len(story)
        table(['Zdroj / energonositel','Výstup tepla kWh','Vstup kWh','Pomocná kWh'],[[r['id']+' / '+ENERGY[r['carrier']],number(r['useful_output_kwh']),number(r['carrier_input_kwh']),number(r['auxiliary_kwh'])] for r in dispatch['sources']],[width*.46,width*.18,width*.18,width*.18])
        story.append(p(('Tabulka uvádí podíl společných zdrojů připadající na vytápění; výroba TV je vykázána ve společné bilanci výše.' if shared else 'Zdroje jsou vyhrazené pro vytápění; dostupné hodinové výkony jsou doložené vstupy.')+' Teplo prostředí čerpadla je v bilanci energonositelů samostatně; pomocná elektřina zdrojů se přičítá ke společnému rozvodu pouze jednou.'))
        for source in dispatch['sources']:
            detail=source.get('equipment_calculation')
            if detail and source['kind']=='heat_pump':
                heading('Tepelné čerpadlo - nepřetržitá modulace')
                story.append(p('Použita doložená větev EN15316-4-2, rovnice18-24 a31-32; výkon aCOP při skutečných teplotách zdroje a kondenzátoru jsou výslovné vstupy, nikoli sezónníSCOP.'))
                if detail.get('performance_interpolation'):
                    story.append(p('Provozní body pocházejí z doložené společné mapy EN14511; výkon aCOP jsou interpolovány odděleně podle rovnic5,6,8 a mimo doložený rozsah se neextrapoluje.'))
                table(['Tok / režim TČ','Hodnota'],[
                    ['Celková hnací elektřina',number(detail['annual_electricity_kwh'])+' kWh'],
                    ['Z toho zahrnutá pomocná elektřina',number(detail['included_nonadditive_auxiliary_kwh'])+' kWh; nepřičítá se znovu'],
                    ['Teplo odebrané z okolního zdroje',number(detail['annual_source_heat_kwh'])+' kWh'],
                    ['Pohotovost / odpojení',str(detail['powered_idle_hours'])+' / '+str(detail['off_hours'])+' h'],
                    ['Nejnižší aktivní poměr zatížení',str(round(detail['minimum_active_load_ratio'],6))]],
                    [width*.58,width*.42])
                story.append(p('Tato větev nepodporuje cyklování pod minimem modulace, společnou přípravuTV ani akumulaci; nepodporovaný stav zastaví výpočet a úplná soustava ani český PENB tím nejsou přijaty.'))
                if source.get('below_minimum_load_skipped_hours'):
                    story.append(p('Doložené prioritní řízení předalo potřebu dalšímu skutečnému zdroji v '+str(source['below_minimum_load_skipped_hours'])+' hodinách pod minimem modulace; potřeba se nevynechala a pohotovost TČ zůstala v bilanci.'))
            elif detail and detail.get('source_derived') and source['kind'] in ['air_heater','luminous_radiant','radiant_tube']:
                heading('Lokální zdroj - odvozená hodinová energetická bilance')
                f=detail['annual']
                story.append(p('Zdroj '+source['id']+' používá vlastní ztrátové a provozní podklady EN15316-4-8. Palivo je na výhřevnosti; pomocná elektřina vstupuje do vytápění jednou a její užitečné teplo již obsahuje výstup zdroje.'))
                table(['Tok lokálního zdroje','kWh/rok'],[
                    ['Užitečné dodané teplo',number(f['useful_heat_delivered_kwh'])],
                    ['Palivo - výhřevnost',number(f['fuel_input_kwh'])],
                    ['Pomocná elektřina',number(f['auxiliary_electricity_kwh'])],
                    ['Z pomocné elektřiny již v tepelném výstupu',number(f['useful_auxiliary_heat_kwh'])],
                    ['Pouze dodatečný přebytek do místnosti',number(f['additional_zone_gain_kwh'])],
                    ['Tepelné ztráty',number(f['thermal_loss_kwh'])]], [width*.72,width*.28])
            elif detail:
                f=detail['annual_flows_kwh']
                heading('Kotel - zkušební body a roční bilance')
                story.append(p(f"Kotel {source['id']}: metoda zkušebních bodů EN 15316-4-1; palivo na základě spalného tepla, teplotní korekce a pohotovostní režim; {number(detail['operating_hours'])} hodin dostupného provozu, největší zatížení {detail['maximum_load_fraction']:.4f}."))
                table(['Tok kotle','kWh/rok'],[['Teplo do rozvodu',number(f['output_kwh'])],['Palivo (spalné teplo)',number(f['fuel_input_hhv_kwh'])],['Pomocná elektřina',number(f['auxiliary_electricity_kwh'])],['Z elektřiny do vody',number(f['auxiliary_to_water_kwh'])],['Využitelné teplo do zóny '+str(detail['recoverable_zone_id']),number(f['recoverable_to_room_kwh'])],['Nevyužitelné ztráty',number(f['unrecoverable_kwh'])]],[width*.72,width*.28])
                if source.get('fuel_basis_audit'):
                    audit=source['fuel_basis_audit']
                    story.append(p('Poměr HHV/LHV '+number(audit['fuel_hhv_lhv_ratio'])+'; palivo na výhřevnost pro ukazatele '+number(audit['output_kwh'])+' kWh.'))
                story.append(p(('Provozní doby vytápění a TV pocházejí z jednoho rozpočtu společného zařízení; tabulka uvádí pouze podíl vytápění včetně přiřazené pohotovosti.' if shared else 'Provozní teploty a doby jsou výslovné vstupy; zařízení je v tomto zadání vyhrazené pro vytápění.')+' Výpočet nelze považovat za ověření všech národních voleb a typů kotlů.'))
            else:story.append(p(f"Zdroj {source['id']} používá doložený souhrnný faktor {source['performance']}; podrobný model tohoto zařízení nebyl použit."))
        if not any(s.get('equipment_calculation') for s in dispatch['sources']):
            story[source_table_start:]=[KeepTogether(story[source_table_start:])]
    if actual['systems'].get('heating_circuits'):
        heading('Otopné rozvody - potrubí a čerpadla')
        story.append(p('Výslovné okruhy nahrazují souhrnnou distribuční účinnost a společný pomocný příkon. Teplo čerpadla do vody snižuje požadavek na zdroj; využitelné ztráty se vracejí do konkrétních tepelných zón a jejich vliv je iterován.'))
        for circuit in actual['systems']['heating_circuits']:
            f=circuit['annual_flows_kwh']
            if circuit.get('pump_calculation'):
                pump=circuit['pump_calculation']
                story.append(p('Čerpadlo: výslovný mokroběžný odhad EEI; hydraulický výkon '+number(pump['hydraulic_power_w'])+' W a referenční příkon '+number(pump['reference_power_w'])+' W; vstupní výkon byl převeden na watty před vyhodnocením vztahu a na kW až po něm.'))
            story.append(p('Okruh '+circuit['id']+'; obsluhované zóny: '+', '.join(circuit['served_zone_ids'])+f"; provoz {number(circuit['operating_hours'])} h; největší průtok {number(circuit['maximum_flow_m3_h'])} m³/h."))
            if circuit.get('nominal_emitter_input_kw') is not None:
                story.append(p(f"Poměrná doba chodu při doloženém příkonu sdílení {number(circuit['nominal_emitter_input_kw'])} kW; překročení dostupného výkonu a doby výpočet odmítá."))
            table(['Úsek / okolní zóna','Délka + ekv. m','Lineární U W/(mK)','Ztráta kWh'],[[p0['id']+' / '+str(p0['ambient_zone_id'] or 'doložená teplotní řada'),number(p0['length_m']+p0.get('equivalent_length_m',0)),f"{p0['linear_transmittance_w_mk']:.4f}",number(p0['thermal_loss_kwh'])] for p0 in circuit['pipes']],[width*.4,width*.15,width*.23,width*.22])
            for p0 in circuit['pipes']:
                if p0.get('geometry_calculation'):
                    g=p0['geometry_calculation'];story.append(p('Lineární U úseku '+p0['id']+' bylo vypočteno z geometrie metodou '+g['method']+' podle '+g['reviewed_locator']+'.'))
            table(['Tok okruhu','kWh/rok'],[['Teplo do sdílení',number(f['emitter_input_kwh'])],['Ztráty potrubí',number(f['pipe_loss_kwh'])],['Elektřina čerpadla',number(f['auxiliary_electricity_kwh'])],['Z čerpadla do vody',number(f['auxiliary_to_water_kwh'])],['Využitelné teplo do místností',number(f['recoverable_to_room_kwh'])],['Požadavek na zdroj',number(f['generator_required_kwh'])]],[width*.72,width*.28])
            if circuit.get('quality_control'):
                q=circuit['quality_control']
                table(['Kontrola rozvodu podle článku 7','Hodnota'],distribution_quality_rows(q,number),[width*.72,width*.28])
                story.append(p('Střední zatížení je vážené skutečnou dobou chodu; činitel čerpadla je poměr elektřiny a hydraulické energie za stejné období. Při nulové nebo nedoložené hydraulické energii zůstává nestanovený.'))
            story.append(p('Původ: '+circuit['source_basis']['title']+'; '+circuit['source_basis']['locator']))
        story.append(p('Vybrané vztahy byly znovu přímo ověřeny v dodané ČSN EN 15316-3:2018, katalog 505871. Odhad mokroběžného čerpadla je omezen na 1 W < hydraulický výkon < 2500 W; skutečná příkonová křivka odhad nahrazuje. Výchozí přílohu B lze použít jen bez odlišné úpravy v platném právu nebo ČSN. Pracovní reference zachovává návrhové příkony instalovaných čerpadel s činitelem 0,54; podrobná referenční regulace zůstává neověřená.'))
        story.append(p('Rozdělení tepla čerpadla je doložený fyzikální vstup, nikoli tvrzení o automatické národní výchozí volbě; nejasnost tištěného vztahu 34 zůstává výslovně evidovaná.'))
    water_distribution=actual['systems'].get('dhw_distribution')
    if water_distribution:
        heading('Rozvody teplé vody - cirkulace a slepé větve')
        story.append(p('Podrobná větev nahrazuje souhrnnou ztrátu potrubí; ztráta zásobníku se počítá samostatně. Teploty mimo provoz i četnost odběrů jsou doložené vstupy a nejsou automaticky odhadovány.'))
        f=water_distribution['annual_flows_kwh']
        table(['Tok rozvodu TV','kWh/rok'],[['Požadavek za rozvodem včetně zásobníku',number(f['downstream_heat_kwh'])],['Cirkulace v provozu',number(f['circulation_active_loss_kwh'])],['Cirkulace mimo provoz',number(f['circulation_off_loss_kwh'])],['Slepé větve při odběrech',number(f['stub_loss_kwh'])],['Pomocná elektřina rozvodu',number(f['auxiliary_electricity_kwh'])],['Z toho doprovodný ohřev',number(f.get('electric_trace_kwh',0))],['Z elektřiny do vody',number(f['auxiliary_to_water_kwh'])],['Využitelné teplo do určených místností',number(f['recoverable_to_room_kwh'])],['Požadavek na zdroj',number(f['generator_required_kwh'])]],[width*.72,width*.28])
        if water_distribution.get('quality_control'):
            table(['Kontrola rozvodu TV podle článku 7','Hodnota'],distribution_quality_rows(water_distribution['quality_control'],number),[width*.72,width*.28])
            story.append(p('Činitel čerpadla nezahrnuje elektřinu doprovodného ohřevu; nedoložený hydraulický výkon nebo vyvážení jsou výslovně označené.'))
        story.append(p('Původ: '+water_distribution['source_basis']['title']+'; '+water_distribution['reviewed_locators']+'. Vybrané vztahy byly přímo ověřeny v dodané ČSN EN 15316-3:2018; úplná česká reference, ostatní metody a nejasnost rozdělení tepla čerpadla tím nejsou přijaty.'))
    for note in cfg['source_notes']:story.append(p(note))
    if cfg.get('ground_assemblies'):
        heading('Společná deska - rozdělení mezi místnosti')
        for assembly_id,assembly in cfg['ground_assemblies'].items():
            source=assembly['slab'];grounds=actual['thermal']['grounds'];ref_grounds=ref['thermal']['grounds']
            story.append(p(f"Deska {assembly_id}: plocha {number(source['area_m2'])} m², jeden exponovaný obvod {number(source['exposed_perimeter_m'])} m, společný charakteristický rozměr {2*source['area_m2']/source['exposed_perimeter_m']:.4f} m; obvody jednotlivých místností se nepoužívají."))
            data=[]
            for zid,room in assembly['rooms'].items():
                g=grounds[zid];rg=ref_grounds[zid];temps=[m['virtual_temperature_c'] for m in g['monthly']]
                data.append([zid+' / '+('okrajová' if room['region']=='perimeter' else 'centrální'),number(room['area_m2']),f"{g['u_ground_w_m2k']:.4f} / {rg['u_ground_w_m2k']:.4f}",f"{min(temps):.2f} až {max(temps):.2f}"])
            table(['Místnost / oblast','Plocha m²','Ug skutečné / ref.','Virtuální teplota °C'],data,[width*.34,width*.16,width*.24,width*.26])
            data=[]
            for n in range(12):
                edge=sum(grounds[z]['monthly'][n]['heat_flow_w'] for z,r in assembly['rooms'].items() if r['region']=='perimeter')
                central=sum(grounds[z]['monthly'][n]['heat_flow_w'] for z,r in assembly['rooms'].items() if r['region']=='central')
                data.append([str(n+1),number(edge),number(central),number(edge+central)])
            table(['Měsíc','Okrajová oblast W','Centrální oblast W','Součet W'],data)
            story.append(p('Tabulka toků určuje měsíční virtuální hranice při deklarované stálé vnitřní teplotě, nikoli výsledné hodinové toky vytápěné budovy. Vnější roční periodická složka náleží jen okrajové oblasti; nenulová vnitřní roční amplituda, samostatný obvodový most a různé odpory jedné desky jsou v této větvi odmítnuty.'))
            story.append(p('Zdroj vymezení: '+assembly['source_basis']['title']+'; '+assembly['source_basis']['locator']))
    if cfg.get('ground_slabs'):
        heading('Deska na zemině - výpočtová vazba')
        story.append(p('Vymezení celé desky se přebírá z doloženého vstupu, nikoli z obvodu jednotlivé místnosti; tato větev podporuje jednu rovnoměrnou desku v jedné tepelné zóně.'))
        for zid,inputs in cfg['ground_slabs'].items():
            ground=actual['thermal']['grounds'][zid];reference_ground=ref['thermal']['grounds'][zid]
            table(['Veličina','Hodnota'],[['Plocha / exponovaný obvod',number(inputs['area_m2'])+' m² / '+number(inputs['exposed_perimeter_m'])+' m'],
                ["Charakteristický rozměr B'",number(ground['characteristic_dimension_m'])+' m'],
                ['U samotné podlahy',f"{1/(inputs['floor_resistance_m2k_w']+inputs['interior_surface_resistance_m2k_w']+(inputs['floor_u_exterior_surface_resistance_m2k_w'] if inputs.get('floor_u_exterior_surface_resistance_m2k_w') is not None else inputs['exterior_surface_resistance_m2k_w'])):.4f} W/(m²K)"],
                ['Ekvivalentní U včetně zeminy / reference',f"{ground['u_ground_w_m2k']:.4f} / {reference_ground['u_ground_w_m2k']:.4f} W/(m²K)"],
                ['Fyzický odpor vrstev podlahy Rf',f"{inputs['floor_resistance_m2k_w']:.4f} m²K/W"],
                ['Použitý uzlový odpor Rc / 0,5 m zeminy / virtuální vrstva',f"{ground['nodal_floor_resistance_m2k_w']:.4f} / {ground['half_metre_ground_resistance_m2k_w']:.4f} / {ground['virtual_layer_resistance_m2k_w']:.4f} m²K/W"],
                ['Periodická hloubka průniku',number(inputs['periodic_penetration_depth_m'])+' m; '+ground.get('periodic_penetration_method','')],
                ['Vnitřní / vnější periodický součinitel',f"{ground['internal_periodic_coefficient_w_k']:.4f} / {ground['external_periodic_coefficient_w_k']:.4f} W/K"]], [width*.58,width*.42])
            mapping=ground.get('hourly_resistance_audit',{}).get('selected_resistance_mapping','physical_layers_annex_f')
            story.append(p('Použité mapování uzlového odporu: '+mapping+'. Fyzický odpor Rf a uzlový odpor Rc jsou vykázány samostatně; jejich případná rozdílnost není automatickým potvrzením normové správnosti zvolené metody.'))
            story.append(p('Virtuální teploty: F.2 z měsíčního toku C.4; '+ground.get('monthly_temperature_method','')+'. Fázově posunutý C.3 zůstává odděleným diagnostickým tokem. Příloha H.5 zohledňuje periodický vliv okrajové izolace samostatně od jejího ustáleného U.'))
            table(['Měsíc','Virtuální teplota °C','Měsíční tok při deklarovaném režimu W'],
                [[r['month'],number(r['virtual_temperature_c']),number(r['heat_flow_w'])] for r in ground['monthly']], [width*.15,width*.3,width*.55],row_padding=5)
            source=inputs['source_basis']
            story.append(p('Původ: '+source['title']+'; '+source['locator']+'. Vnitřní a venkovní roční teplotní statistiky jsou výslovnými vstupy; úplná národní validace a rozdělení po místnostech zůstávají neověřené.'))
    basement_grounds={zid:g for zid,g in actual['thermal'].get('grounds',{}).items() if g.get('hourly_elements')}
    if basement_grounds:
        heading('Suterén - audit hodinové odporové sítě')
        selected_ground=cfg.get('ground_hourly_interfaces',{})
        story.append(p('Pro každou část jsou oddělené fyzické vrstvy, půl metru zeminy a virtuální vrstva. '+
            ('Výslovně zvolená alternativa ISO52016 §6.5.6.3.1/7.3 používá fyzické Rf/Rw; součet ustálených H a měsíčních toků C.4 podlahy a zasypaných stěn je zachovaný. Předepsané mapování zemních prvků do uzlů podle A.10 není zvoleno (NE); rozdělení H.7/C.4 a virtuálních hranic mezi podlahu a stěny je popsaná modelová alternativa, nikoli doslovné rozdělení společného vztahu F.2. Virtuální teploty se počítají znovu i pro každou referenční budovu.' if selected_ground else
             'Shoda ustáleného odporu sama nepotvrzuje rozdělení dynamické hranice mezi podlahu a stěny; tato původní metodická vazba není přijatá.')))
        for zid,ground in basement_grounds.items():
            rows=[]
            for role,element in ground['hourly_elements'].items():
                audit=element.get('hourly_resistance_audit') or dict(physical_construction_resistance_m2k_w=element['physical_construction_resistance_m2k_w'],selected_resistance_mapping=element['method'])
                # Keep the physical construction distinct from the selected
                # nodal operand, including an explicitly selected effective Rc.
                rows.append([zid+' / '+role,
                    f"{audit['physical_construction_resistance_m2k_w']:.5f}",
                    f"{element['nodal_floor_resistance_m2k_w']:.5f}",
                    f"{element['half_metre_ground_resistance_m2k_w']:.5f}",
                    f"{element['virtual_layer_resistance_m2k_w']:.5f}",
                    f"{element['u_ground_w_m2k']:.5f}"])
            table(['Zóna / část','Rf fyzické','Rc uzlové','R zeminy','R virtuální','U včetně zeminy'],rows,[width*.27,width*.15,width*.15,width*.14,width*.14,width*.15])
            mappings=sorted({e.get('hourly_resistance_audit',{}).get('selected_resistance_mapping',e.get('method','physical_layers_annex_f')) for e in ground['hourly_elements'].values()})
            story.append(p('Použitá mapování uzlového odporu pro zónu '+zid+': '+', '.join(mappings)+'.'))
        story.append(p('Odpory jsou v m²K/W, součinitel U ve W/(m²K); přesné součty odporů, povrchové filmy, metodické hypotézy a měsíční virtuální teploty jsou zachované v JSON výsledku.'))
        floor_interpretation=result.get('verification_scope',{}).get('reference_floor_minimum_interpretation',{})
        if floor_interpretation.get('active') is True:
            heading('Aktivní referenční minimum podlahy - použitý výklad')
            story.append(p(floor_interpretation['disclosure']))
            story.append(p('Návrhové skalární minimum podle přílohy 1 odst. 4-6 vyhlášky 264/2020 Sb. je oddělené od hodinové hranice zeminy. Použitý výklad má při převzetí posoudit energetický specialista; samostatný hodinový převod minima se nevydává za ověřený.'))
    ground_characterizations={}
    for item in result.get('envelope_actual',{}).get('elements',[]):
        audit=item.get('ground_characterization_audit')
        if audit:
            key=(item['zone_id'],audit['role'],audit['annual_ground_conductivity_w_mk'],
                audit['characterization_ground_conductivity_w_mk'],item['u_assessed_w_m2k'])
            ground_characterizations[key]=audit
    if ground_characterizations:
        heading('Zemina pro Uem a pro roční výpočet')
        story.append(p('Uem je standardizovaná charakteristika obálky podle ČSN 73 0540-4, H.1/H.2, a ČSN EN ISO 13789, 9.1/9.2; pro její ustálený zemní přenos používá vodivost zeminy 2 W/(m·K). Roční model si ponechává doloženou fyzickou vodivost, kapacity a virtuální teploty; tento skalární přepočet je nemění.'))
        data=[]
        for key,audit in ground_characterizations.items():
            zid,role,annual_lambda,scalar_lambda,scalar_u=key
            ground=actual['thermal'].get('grounds',{}).get(zid,{})
            annual_u=ground.get('hourly_elements',{}).get(role,{}).get('u_ground_w_m2k')
            if annual_u is None:
                annual_u=ground.get('basement_floor_u_w_m2k' if role=='floor' else 'basement_wall_u_w_m2k',ground.get('u_ground_w_m2k'))
            data.append([zid+' / '+('podlaha' if role=='floor' else 'stěna'),
                number(annual_lambda),number(scalar_lambda),
                f'{annual_u:.5f}' if annual_u is not None else '-',f'{scalar_u:.5f}'])
        table(['Zóna / část','λ roční','λ pro Uem','Ug roční','Ug pro Uem'],data,
            [width*.30,width*.15,width*.17,width*.19,width*.19])
        story.append(p('Vodivosti λ jsou ve W/(m·K), Ug ve W/(m²K). Uplatní se Ug zahrnující zeminu při b=1; další zemní redukce by stejný vliv započetla dvakrát. Zákonné minimum referenční podlahy se posuzuje samostatně.'))
    if result.get('reference_value_audit'):
        heading('Volba referenčních konstrukcí')
        story.append(p('Zdrojově zkontrolovaný výběr běžných konstrukcí rozlišuje požadované U_N,20 a doporučené vnitřní U; U podlahové konstrukce je oddělené od výsledného přenosu zeminou.'))
        rows=[]
        for id_,item in result['reference_value_audit'].items():
            s=item['selection'];rec=item['recommended_u_w_m2k']
            rows.append([id_,s['element']+' / '+s['adjacent'],str(item['required_un20_w_m2k']),str(rec) if rec is not None else '-',item['source_locator']])
        table(['ID prvku','Prvek / sousední prostředí','U_N,20','U doporučené','Podklad'],rows,[width*.20,width*.30,width*.11,width*.13,width*.26])
        story.append(p('Přepočet obálky používá redukční činitel a návrhovou teplotu zóny; vnitřní konstrukce mezi vytápěnými prostory používají doporučenou hodnotu bez jejich záměny. '+('Použité referenční volby jsou ověřené v rozsahu tohoto zadání.' if ready else 'Úplné ověření české referenční budovy zbývá.')))
    solar_review=result.get('verification_scope',{}).get('solar_acceptance')
    if solar_review is not None:
        heading('Přejímka oken, slunečních zisků a stínění')
        accepted_solar=(solar_review.get('status')=='verified_component_for_declared_scope'
            and solar_review.get('heat_results_checked') is True)
        story.append(p(('Ověřeno v deklarovaném rozsahu: ' if accepted_solar else 'Neuzavřená solární větev: ')
            +solar_review.get('scope','')+'. Skutečná optika a obě použité reference se vyhodnocují samostatně; zdrojová propustnost skla, plocha rámu a souhrnné pevné stínění jsou různé vstupy.'))
        solar_rows=[]
        for role,values in solar_review.get('observations_by_role',{}).items():
            solar_rows.append([{'actual':'Skutečnost','reference':'Klasifikační reference','reference_requirement':'Reference požadavků'}.get(role,role),
                number(values.get('transmitted_solar_kwh',0)),number(values.get('exterior_absorbed_solar_kwh',0))])
        if solar_rows:
            table(['Role','Zisk okny kWh/rok','Vnější absorpce kWh/rok'],solar_rows,[width*.46,width*.27,width*.27])
        for reason in solar_review.get('reasons',[]):story.append(p(reason['detail']))
        operator=solar_review.get('selected_obstacle_operator')
        solar_input=(result.get('configuration',{}).get('solar_evidence') or {}).get('method')
        if solar_input=='iso52016_detailed':
            story.append(p('Zadání používá podrobné geometrické stínění C.5(b). Pevné překážky jsou zohledněny v hodinovém ozáření jednotlivých ploch před aktivní clonou.'))
        elif operator=='cz264_C5_aggregate_total_irradiance':
            story.append(p('Zvolena je zjednodušená alternativa podle přílohy 5 C.5(a) vyhlášky 264/2020 Sb.: souhrnný faktor nejvýše 0,75 se použije jednou na celé dopadající ozáření. Je oddělen od optiky skla, podílu rámu a pohyblivé clony. Podrobný výpočet překážek C.5(b) podle přílohy F se v této alternativě současně nepoužívá. Souhrnný faktor není koeficient pouze přímé složky rovnice 69.'))
        elif operator=='ISO52016_Eq69_pure_beam_only':
            story.append(p('Zvolen je výslovný koeficient doslovného portu rovnice 69 ČSN EN ISO 52016-1: tlumí přímé záření bez cirkumsolární složky; difuzní záření včetně cirkumsolární složky zůstává. Tato definice se automaticky neztotožňuje se souhrnným Fsh podle C.5 ani s výstupním koeficientem přílohy F.'))
        if operator or solar_input=='iso52016_detailed':
            story.append(p('Referenční ruční clona se řídí ozářením po pevných překážkách, před aktivní clonou. Výstup F.1 je poměr celkových toků a má vlastní použití v bilanci ozáření.'))
    if result.get('reference_glazing_optics_audit'):
        heading('Optika referenčního zasklení')
        story.append(p('Referenční solární faktor 0,5, podíl skutečného prosklení a korekce dopadu jsou oddělené; pohyblivá clona se vyhodnocuje až nad touto optikou.'))
        table(['ID výplně','Základ g_R','Korekce dopadu','Podíl skla','Efektivní propustnost'],
            [[r['surface_id'],str(r['reference_solar_factor']),str(r['incidence_correction_factor']),str(r['glazing_fraction']),
                str(round(r['effective_before_active_shading'],5))] for r in result['reference_glazing_optics_audit']],
            [width*.32,width*.14,width*.18,width*.14,width*.22])
        bases={json.dumps(r['source_basis'],sort_keys=True,ensure_ascii=False) for r in result['reference_glazing_optics_audit'] if r['source_basis'] is not None}
        for source in sorted(bases):
            row=json.loads(source);story.append(p('Původ referenční korekce: '+row['title']+'; '+row['locator']+'.'))
        if any(r['source_basis'] is None for r in result['reference_glazing_optics_audit']):
            story.append(p('U části výplní není doloženo, zda je referenční g již korigované na dopad; pracovní výchozí interpretace není nezávisle přijatá.'))
    if result.get('reference_shading_audit'):
        heading('Referenční aktivní stínění')
        story.append(p('Ruční řízení podle ISO 52016-1 zavírá při ozáření roviny nad 300 W/m² a otevírá pod 200 W/m²; na prahu zachovává předchozí stav a při zavření násobí ozáření referenční výplně činitelem 0,2.'))
        table(['ID výplně','Orientace','Hodiny zavření za rok','Pevné překážky / aktivní clona'],
            [[r['surface_id'],r['orientation']['direction'],r['closed_hours'],str(r['fixed_obstacle_factor'])+' / '+str(r['active_closed_factor'])] for r in result['reference_shading_audit']],
            [width*.32,width*.15,width*.23,width*.30])
        shading_note='Pevné překážky zůstávají společným vstupem skutečné a referenční budovy; aktivní referenční clona nemění ozáření neprůsvitných konstrukcí ani skutečná okna.'
        if not (solar_review and solar_review.get('status')=='verified_component_for_declared_scope'
                and solar_review.get('heat_results_checked') is True):
            shading_note+=' Použité přiřazení orientací a solární optika vyžadují samostatnou přejímku.'
        story.append(p(shading_note))
    if result.get('solar_audit',{}).get('input_conversion'):
        audit=result['solar_audit']
        story.append(p('Převod klimatického ozáření','Heading2'))
        story.append(p('Vodorovná přímá složka BR se převádí na normálovou DNI dělením sinem výšky slunce pro danou hodinu; nulové slunce nepovoluje zahodit kladné přímé záření a hodnoty se neořezávají na zvolený strop.'))
        table(['Kontrola převodu / transpozice','Výsledek'],[
            ['Metoda',audit['method']+'; epsilon '+str(audit['epsilon_coefficient'])],
            ['Největší chyba zpětné projekce DNI na BR',f"{audit['maximum_direct_projection_error_w_m2']:.2e} W/m²"],
            ['Největší chyba vodorovné identity nad 5°',f"{audit['maximum_high_sun_horizontal_identity_error_w_m2']:.2e} W/m²"],
            ['Hodiny s přímým zářením při nízkém slunci',audit['low_sun_hours_with_positive_beam']],
            ['Zachovaný rozdíl vodorovné bilance při nízkém slunci',f"{audit['low_sun_horizontal_identity_difference_wh_m2']:.5f} Wh/m² za rok"]], [width*.65,width*.35])
        story.append(p(audit['verification_gap']))
    if review and review.get('evidence'):
        heading('Původ vstupních údajů')
        for key,source in review['evidence'].items():
            refs=', '.join(ref['asset_id']+' / str. '+str(ref['page']) for ref in source['source_refs'])
            story.append(p(key+': '+source['source_note']+(' / '+refs if refs else '')+'; nejistota: '+source['uncertainty']))

    element_shading=result.get('solar_audit',{}).get('element_shading_audit')
    if element_shading:
        heading('Překážky přiřazené konkrétním plochám')
        story.append(p('Vzdálený obzor ovlivňuje přímou a cirkumsolární složku právě jednou; difuzní složka zůstává zachovaná. Stejné pevné překážky jsou použité ve skutečné i referenční budově před aktivními clonami.'))
        table(['Zdrojové plochy','Bez překážky kWh/m²','Se stíněním kWh/m²'],[[', '.join(r['source_ids']),number(r['unshaded_wh_m2']/1000),number(r['shaded_wh_m2']/1000)] for r in element_shading['planes']],[width*.5,width*.25,width*.25])
        for row in element_shading['planes']:story.append(p('Původ: '+row['source_basis']['title']+'; '+row['source_basis']['locator']))
    heading('F / Obálka budovy – fyzické prvky')
    envelope=penb_protocol_acceptance.envelope_table(result)
    shown=lambda value,digits=3:'—' if value is None else f'{value:.{digits}f}'.replace('.',',')
    boundary_labels=dict(Outdoors='EXT',Ground='ZEM',UnheatedZone='NEVYT',Adiabatic='ADIAB')
    table(['Prvek / zóna','Hranice','Plocha m²','Návrh °C','U W/(m²K)','U_N,20 W/(m²K)','U_ref W/(m²K)','U / U_ref'],[
        [(MATS.get(r['kind'],r['kind']) or 'Prvek')+' / '+r['zone_id']+'\n'+r['id'],
         boundary_labels.get(r['boundary'],r['boundary']),shown(r['area_m2'],2),shown(r['design_indoor_temperature_c'],1),
         shown(r['construction_u_w_m2k']),shown(r['required_un20_w_m2k']),shown(r['reference_construction_u_w_m2k']),
         shown(r['ratio_actual_to_reference'],2)] for r in envelope['rows']],
        [width*.24,width*.08,width*.11,width*.10,width*.12,width*.12,width*.12,width*.11],compact=True,row_padding=5)
    story.append(p('U je vstupní hodnota hodnocené konstrukce; u okna jde o celé Uw výplně. Doložené Uw nemusí být znovu odvozováno z rámu. U_N,20 pochází ze zdrojového výběru nebo je výslovně deklarovaným kandidátem. U_ref patří k referenci pro klasifikaci. Ekvivalentní prostup zeminou se nezaměňuje za U samotné podlahové konstrukce.'))
    story.append(p('EXT = venkovní vzduch; ZEM = zemina; NEVYT = nevytápěná zóna; ADIAB = modelová adiabatická hranice, jejíž skutečné sousední prostředí vyžaduje podklad. Symbol — označuje chybějící údaj, nikoli nulu.'))
    table(['Parametr obálky','Hodnota'],[
        ['Plocha obálky',shown(envelope['area_m2'],2)+' m²'],
        ['Průměrný součinitel prostupu tepla',shown(envelope['mean_u_w_m2k'])+' W/(m²K)'],
        ['Přirážka tepelných vazeb',shown(envelope['thermal_bridge_delta_u'])+' W/(m²K)'],
        ['Měrný tok tepelných vazeb',shown(envelope['thermal_bridges_w_k'])+' W/K']], [width*.65,width*.35])
    if envelope.get('coupled_thermal_bridge_paths'):
        labels, rows, note = _coupled_bridge_table(envelope, shown)
        table(labels, rows, [width*.48,width*.17,width*.17,width*.18])
        story.append(p(note))
    story.extend(p(note) for note in _refrigerated_uem_notes(result))
    omissions=envelope.get('thermal_bridge_omission_audit')
    if omissions is not None:
        count=len(omissions['omitted_detail_ids'])
        absolute=shown(omissions['absolute_omitted_w_k'])
        share=shown(100*omissions['absolute_impact_fraction'],6)
        before=shown(omissions['assessed_htr_before_omission_w_k'])
        after=shown(omissions['assessed_htr_after_omission_w_k'])
        story.append(p('Kontrola vynechaných tepelných vazeb podle přílohy 5 C.4 písm. b) vyhlášky č. 264/2020 Sb. '
            f'Počet vynechaných vazeb je {count}. Součet absolutních vlivů je {absolute} W/K ({share} % úplného prostupu). '
            f'Měrný tok prostupem obálkou činí {before} W/K před vynecháním a {after} W/K po vynechání.'))
    missing=sorted({field for row in envelope['rows'] for field in row['missing_fields']})
    if missing:story.append(p('Neúplná pole tabulky F: '+', '.join(missing)+'. Chybějící návrhové teploty se nenahrazují hodinovým setpointem.'))
    heading('G / Technické systémy budovy')
    technical=penb_protocol_acceptance.systems_table(result)
    if technical.get('active_AHU'):
        table(['Jednotka aktivní VZT','Jmenovitý průtok m³/h','Ohřívač kW','Chladič kW','Zvlhčovač kW'],[
            [active_ahu_label(r)]+[shown(r.get(k)) for k in ('nominal_flow_m3_h','nominal_heating_output_kw','nominal_cooling_output_kw','nominal_humidifier_input_kw')]
            for r in technical['active_AHU']],[width*.28,width*.21,width*.17,width*.17,width*.17],compact=True)
        for r in technical['active_AHU']:
            note=active_ahu_rating_note(r)
            if note:story.append(p(note))
            note=active_ahu_generation_loss_note(r)
            if note:story.append(p(note))
            note=active_ahu_ground_preheat_note(r)
            if note:story.append(p(note))
            note=active_ahu_heat_recovery_note(r)
            if note:story.append(p(note))
            note=active_ahu_recirculation_frost_note(r)
            if note:story.append(p(note))
            note=active_ahu_extract_adiabatic_note(r)
            if note:story.append(p(note))
            note=active_ahu_supply_fan_position_note(r)
            if note:story.append(p(note))
            note=active_ahu_recovery_correction_note(r)
            if note:story.append(p(note))
            note=active_ahu_cooling_boundary_note(r)
            if note:story.append(p(note))
            note=active_ahu_temperature_control_note(r)
            if note:story.append(p(note))
            note=active_ahu_steam_carrier_note(r)
            if note:story.append(p(note))
    if technical.get('cogeneration'):
        table(['Kogenerační jednotka','Palivo LHV MWh/rok','Užitečné teplo MWh/rok','NET elektřina MWh/rok'],[
            [r['system_id']]+[shown(r['annual_physical'][k]/1000) for k in ('fuel_input_lhv_kwh','useful_heat_output_kwh','usable_NET_electricity_kwh')]
            for r in technical['cogeneration']],[width*.31,width*.23,width*.23,width*.23],compact=True)
        story.append(p('Fyzické palivo společné kogenerační jednotky je v této bilanci uvedeno jednou. Jeho rozdělení mezi příjemce tepla neznamená druhé palivo pro výrobu elektřiny. Tato fyzikální bilance a české ukazatele dodané a primární energie mají samostatné hranice. Nevyužitý a nedoložený záložní kotel není instalovaným zdrojem.'))
    table(['Služba','Doložená přítomnost / zdroj','Energonositel','Jmenovitý výkon kW','Sezonní faktor η / COP','Distribuce η','Sdílení η'],[
        [service_efficiency_label(r['service'],technical),GENERATORS.get(r.get('kind'),r.get('kind','')) if r['present'] else 'Výslovně vypnuto',
         ENERGY.get(r.get('carrier'),r.get('carrier','—')),shown(r.get('nominal_output_kw'),1),
         shown(r.get('generation_factor')),shown(r.get('distribution_efficiency')),shown(r.get('emission_efficiency'))]
        for r in technical['services']], [width*.13,width*.23,width*.16,width*.12,width*.14,width*.11,width*.11],compact=True)
    table(['Služba','Potřeba tepla / chladu MWh/rok','Vstup zdroje přiřazený zónám MWh/rok','Celková dodaná energie MWh/rok','Vnější pomocná elektřina MWh/rok'],[
        [USES[r['service']],shown(r.get('heat_need_mwh')),shown(r.get('unit_input_allocated_to_zones_mwh')),
         shown(r.get('end_use_delivered_mwh')),shown(r.get('external_auxiliary_mwh'))] for r in technical['services'] if r['present']],
        [width*.14,width*.21,width*.24,width*.21,width*.20],compact=True)
    for r in technical['services']:
        if r.get('unit_input_allocation_scope')=='not_applicable_to_CHP_common_fuel_source':
            story.append(p(USES[r['service']]+': sloupec vstupu jednotlivého zdroje přiřazeného zónám se na společné palivo KVET nevztahuje. Pomlčka znamená samostatnou společnou palivovou bilanci KVET v této části, nikoli nulové palivo. Zákonný ukazatel dodané energie účelu zůstává samostatně vykázaný.'))
            backup_input=r.get('backup_unit_input_allocated_to_zones_mwh')
            if backup_input is not None and backup_input>0:
                story.append(p('Samostatně evidovaný vstup doloženého záložního zdroje pro '+USES[r['service']]+': '+shown(backup_input)+' MWh/rok; společné palivo KVET není v této hodnotě zahrnuto.'))
    story.append(p('Faktor η je poměr 1 = 100 %, COP/EER je bezrozměrný. U sezonního TČ se vykazuje samostatný doložený faktor služby, nikoli hodinový COP. Celková dodaná energie TČ obsahuje také energii prostředí; tato energie se nepřičítá k elektrickému vstupu zdroje podruhé. Pomocná elektřina je neaditivním rozkladem dodané energie. Jmenovitý výkon se neodvozuje z roční spotřeby ani z ideálního topného výkonu.'))
    branches=active_coil_heat_distribution_rows(result)
    if branches:
        table(['Účel / výměník M5','Teplo výměníku MWh/rok','η rozvodu k výměníku','Požadavek na zdroj MWh/rok'],[[USES[r['service']]+' / '+r['system_id']+' / '+r['zone_id'],shown(r['useful_coil_heat_kwh']/1000),shown(r['distribution_efficiency']),shown(r['generator_heat_request_kwh']/1000)] for r in branches],[width*.34,width*.22,width*.19,width*.25],compact=True)
        story.append(p('Účinnosti distribuce a sdílení u vytápění místností jsou výpočtové operandy pouze větve M2. Výměník M5 má vlastní výše doložený rozvod; další sdílení místností se na jeho výměnu nepoužije. Celkový vstup zdroje a dodaná energie vytápění obsahují obě větve, nikoli společnou účinnost odvozenou z větve M2.'))
        for r in branches:
            basis=r['distribution_basis'];story.append(p('Podklad rozvodu '+r['system_id']+' / '+r['zone_id']+': '+basis['title']+'; '+basis['locator']+'; SHA-256 '+basis['sha256']+'.'))
    for r in technical['services']:
        if r['present'] and r['missing_fields']:story.append(p('K doplnění pro '+USES[r['service']]+': '+', '.join(r['missing_fields'])+'.'))
    table(['Vazba na zdroj','Služba','Druh / energonositel','Jmenovitý výkon kW','Faktor služby'],[
        [r['binding_id'],USES[service]+(' / společné zařízení' if r.get('shared_between_services',len(r['services'])>1) else ''),
         GENERATORS.get(r['kind'],r['kind'])+' / '+ENERGY.get(r['carrier'],r['carrier']),
         shown(r['nominal_output_kw'],1),shown(r['generation_factors'][service])]
        for r in technical['equipment_sources'] for service in r['services']],
        [width*.25,width*.22,width*.24,width*.15,width*.14],compact=True)
    for r in technical['equipment_sources']:
        source=r.get('nameplate_source_basis') if r.get('branch')=='active_systems.chp.actual' else r['source_basis']
        source_path=({'active_systems.chp.actual':'active_systems.chp_nameplates.actual.nominal_thermal_output_kw',
            'local_generation':'pipeline_systems.local_generation.actual.nominal_useful_output_kw',
            'cold_storage':'pipeline_systems.cold_storage.actual.compressor.rated_capacity_kw'}.get(r.get('branch'))
            or r.get('nominal_output_source_path'))
        if source:story.append(p('Jmenovitý podklad '+r['binding_id']+': '+source['title']+'; '+source['locator']+'; vstup '+source_path+'; SHA-256 '+source['sha256']+'.'))
    story.append(p('Jmenovité údaje slouží pouze k vykázání vybavení. Nemění dostupný výkon, účinnost, COP, instalovaný příkon výpočtového modelu ani profil požadované osvětlenosti. Společné zařízení se opakuje pouze v kontextu služby; jeho výkon se nesčítá. U více zdrojů se souhrnný jmenovitý výkon bez samostatného podkladu nedopočítává. Shoda štítku s plným zatížením modelu se tam, kde tento údaj chybí, neposuzuje.'))
    ventilation_heading=p('Nucené větrání','Heading2');ventilation_heading.keepWithNext=True
    story.append(ventilation_heading)
    table(['Zóna','Systém','Počet ventilátorů','SFP W·s/m³','Účinnost ZZT / význam','Jmenovitý průtok m³/h'],[
        [r['zone_id'],'Přítomen' if r['present'] else 'Výslovně vypnuto',str(r['fan_count']) if r['present'] else '—',
         shown(r['sfp_ws_m3'],0) if r['present'] else '—',ventilation_recovery_cell(r),
         shown(r['nominal_flow_m3_h'],1)] for r in technical['ventilation']],
        [width*.16,width*.20,width*.13,width*.15,width*.18,width*.18],compact=True)
    story.append(p('Roční elektřina nuceného větrání: '+shown(technical['annual_mechanical_ventilation_mwh'])+' MWh/rok. Profilový průtok není jmenovitý průtok zařízení.'))
    for r in technical['ventilation']:
        for note,source in ventilation_recovery_notes(r,technical):
            story.append(p('ZZT '+r['zone_id']+': '+note))
            if source:story.append(p('Podklad aktivní větve ZZT '+r['zone_id']+': '+source['title']+'; '+source['locator']+'; SHA-256 '+source['sha256']+'.'))
        source=r['equipment_source_basis']
        if source:story.append(p('Jmenovitý průtok '+r['zone_id']+': '+source['title']+'; '+source['locator']+'; SHA-256 '+source['sha256']+'.'))
    lighting_heading=p('Osvětlení','Heading2');lighting_heading.keepWithNext=True
    story.append(lighting_heading)
    table(['Zóna','W/(m²·lx)','Zdrojový činitel','Denní světlo','Použitá metoda','Doplňující příkon kW (volitelný)'],[
        [r['zone_id'],shown(r['lighting_w_m2_lx']) if r['present'] else '—',shown(r['source_factor']) if r['present'] else '—',
         ('Hodinové FDS/FDC' if r.get('supplied_daylight_factors') else
          'D = '+shown(r['unshaded_daylight_factor_percent'],2)+' %' if r['active_choice']=='explicit_hourly' else shown(r['daylight_factor'])) if r['present'] else '—',
         ('Doložené FDS/FDC' if r.get('supplied_daylight_factors') else
          'Hodinový deficit lx' if r['active_choice']=='explicit_hourly' else 'Konstantní násobitel') if r['present'] else 'Výslovně vypnuto',shown(r['installed_input_kw'])]
        for r in technical['lighting']], [width*.17,width*.15,width*.17,width*.16,width*.18,width*.17],compact=True)
    table(['Zóna','Doložený typ světelného zdroje','Průměrná požadovaná osvětlenost lx'],[
        [r['zone_id'],r['light_source_type'] or '—',shown(r['average_required_illuminance_lx'],1)]
        for r in technical['lighting']], [width*.17,width*.48,width*.35],compact=True)
    for r in technical['lighting']:
        source=r['equipment_source_basis']
        if source:story.append(p('Podklad osvětlení '+r['zone_id']+': '+source['title']+'; '+source['locator']+'; SHA-256 '+source['sha256']+'.'))
        user_decision=r.get('user_decision_source_basis')
        if user_decision:
            story.append(p('V zóně '+r['zone_id']+' rozhoduje o osvětlení uživatel. Hodnocená zóna používá referenční hodnoty podle § 4 odst. 8 vyhlášky. Podklad '+user_decision['title']+', '+user_decision['locator']+'.'))
        missing_specification=r.get('new_building_no_spec_source_basis')
        if missing_specification:
            story.append(p('Dokumentace novostavby pro zónu '+r['zone_id']+' neobsahuje projekt ani technickou specifikaci osvětlení. Výpočet používá referenční hodnoty podle přílohy 5 části D. Podklad '+missing_specification['title']+', '+missing_specification['locator']+'.'))
        future=r.get('future_fitout_source_basis')
        if future:
            story.append(p('Osvětlení zóny '+r['zone_id']+' bez technické specifikace používá referenční parametry podle § 4 odst. 9 písm. f). Podklad '+future['title']+', '+future['locator']+'.'))
        if r['missing_fields']:story.append(p('K doplnění osvětlení '+r['zone_id']+': '+', '.join(r['missing_fields'])+'.'))
    for r in technical['lighting']:
        if r['active_choice']!='explicit_hourly':continue
        if r.get('supplied_daylight_factors'):
            story.extend(p(line) for line in supplied_daylight_paragraphs(r,shown))
            continue
        shade=r['shading_multiplier']
        shade_text='hodinová řada ('+str(len(shade))+' h)' if isinstance(shade,list) else shown(shade)
        absence='profilová' if r['absence_method']=='profile_occupancy' else 'konstantní '+shown(r['constant_absence_factor'])
        occupancy='vliv přítomnosti je vypnutý' if r['occupancy_dependency']=='forced_one' else 'úseková závislost na přítomnosti'
        story.append(p('Zóna '+r['zone_id']+': hodinový deficit požadované osvětlenosti, D = '+shown(r['unshaded_daylight_factor_percent'],2)+
            ' %, násobitel clon '+shade_text+', absence '+absence+', '+occupancy+'. Činitel údržby '+shown(r['maintenance_factor'])+
            ', konstantní osvětlenosti '+shown(r['constant_illuminance_factor'])+', řízení přítomností '+shown(r['occupancy_control_factor'])+
            '. Pohotovostní příkon řízení '+shown(r['controls_standby_power_w'])+' W, nabíjení nouzového osvětlení '+shown(r['emergency_charging_power_w'])+
            ' W. Původní konstantní násobitel denního světla se v této větvi nepoužívá.'))
    story.append(p('Roční elektřina osvětlení: '+shown(technical['annual_lighting_mwh'])+' MWh/rok. Typ světelných zdrojů, instalovaný příkon a průměrná požadovaná osvětlenost pocházejí z výslovných podkladů soustavy; roční kWh ani průměr hodinového profilu je nenahrazují. Datová úplnost relevantních podporovaných polí G: '+('ano' if technical['complete_row_data'] else 'ne')+'. Nejde o přejímku výpočtové metody nebo celého PENB.'))
    story.append(p('Fotovoltaika: '+('instalovaný špičkový výkon '+shown(technical['pv']['declared_input']['capacity_kwp'])+' kWp' if technical['pv']['present'] else 'výslovně není instalovaná v konfiguraci')+'. Úprava vlhkosti, kogenerace a solární termická soustava se bez výslovné podporované metody a podkladů nedoplňují náhradními hodnotami.'))
    requirements=result.get('protocol',{}).get('requirement_assessment')
    if requirements:
        heading('Posouzení zadaného režimu požadavků')
        story.append(p('Doložený účel: '+requirements['purpose']+'; '+('splnění požadavků je oddělené od úplnosti výpočtu a dokumentu.' if ready else 'závěr této tabulky vychází z pracovních energetických výsledků a nepotvrzuje jejich normovou validaci.')))
        if requirements['applicable']:
            table(['Ukazatel','Vypočteno','Maximum','Pracovní závěr'],[[r['indicator'],
                (f"{r['actual']:.3f} W/(m²K)" if r['indicator']=='mean_u' else number(r['actual'])),
                (f"{r['maximum']:.3f} W/(m²K)" if r['indicator']=='mean_u' else number(r['maximum'])),
                'Splňuje' if r['satisfied'] else 'Nesplňuje'] for r in requirements['checks']],[width*.4,width*.2,width*.2,width*.2])
            verdict=lambda value:'Splňuje' if value is True else 'Nesplňuje' if value is False else 'Neurčeno - chybějí podklady'
            for branch in requirements.get('branches',[]):
                story.append(p('Alternativa '+branch['id']+': '+verdict(branch['satisfied'])+'.','Heading2'))
                component=[row for row in branch['checks'] if row.get('kind')]
                if component:
                    table(['Prvek / soustava','Kritérium','Vypočteno','Mez','Závěr'],[
                        [r['id'],r['indicator'],number(r['actual'])+' '+r['unit'],
                         ('≥ '+number(r['minimum']) if 'minimum' in r else '≤ '+number(r['maximum']))+' '+r['unit'],
                         verdict(r['satisfied'])] for r in component],[width*.2,width*.23,width*.18,width*.18,width*.21])
                absent=branch.get('missing_inputs',[])+branch.get('missing_indicators',[])
                if absent:story.append(p('K doplnění: '+', '.join(absent)))
            story.append(p('Celkový pracovní závěr použitelného režimu: '+verdict(requirements['all_applicable_requirements_satisfied'])+'. U změny budovy pod hranicí §6(3) stačí jedna úplná alternativa §6(2); nesplněný ukazatel jiné alternativy není samostatným celkovým závěrem.'))
        else:story.append(p(requirements['reason']))
    section_E=(result.get('interior_gain_attribution') or {}).get('section_E')
    if section_E:
        annual_gains=section_E.get('heating_annual_gains') or {}
        annual_losses=annual_gains.get('losses_kwh')
        heading('E / Bilance tepelných toků')
        if result.get('heating_need_views',{}).get('actual'):
            story.append(p('Hranice potřeby: systémově specifická potřeba místností M2 podle ISO 52016-1 §6.5.3 a §6.5.4.1. Hygienický ohřev vzduchu M5 a jeho zdroj zůstávají samostatně v soustavové bilanci. Stejná hranice M2 je zachována pro obě příslušné reference a jejich redukci primární energie podle přílohy 1 tabulek 5 a 6 vyhlášky 264/2020 Sb.'))
        if section_E.get('heating') and not annual_losses:
            story.append(p('Omezená konvence pro vytápění: další úplný roční výpočet bez interiérových zisků. Levá strana používá jeho vlastní hodiny vytápění; vykazovaná obálka zahrnuje prostup, tepelné vazby a změnu akumulace vzduchu a vybavení. Jednotlivé členy zůstávají samostatně v auditu. Rozdělení rozdílu vypočtených potřeb mezi zdroje podle denních podílů je orientační. '+('Tato pojmenovaná vykazovací konvence a její vazba na skutečné výsledky jsou samostatně ověřené; nejde o tvrzení jedinečného normového algoritmu pro rozdělení zisků.' if ready else 'Datová úplnost této části není normovou přejímkou metody ani celého PENB.')))
            heat=section_E['heating'];losses=heat['losses_kwh'];useful=heat['useful_gains_kwh']
            table(['Ztráty energie','MWh/rok','Využité zisky podle denní konvence','MWh/rok'],[
                ['Obálka včetně uvedené akumulace',number(losses['envelope']/1000),'Solární zisky okny',number(useful['solar']/1000)],
                ['Větrání',number(losses['ventilation']/1000),'Vnitřní zisky - lidé',number(useful['people']/1000)],
                ['Netěsnosti - infiltrace',number(losses['infiltration']/1000),'Osvětlení, technologie a vrácené teplo soustav',number(useful['lighting_technology']/1000)],
                ['Celkem',number(losses['total']/1000),'Celkem',number(useful['total']/1000)]],
                [width*.34,width*.13,width*.40,width*.13])
            table(['Potřeba energie na vytápění','MWh/rok','kWh/(m²·rok)'],[
                ['Hodnocená budova',number(heat['heating_need_kwh']/1000),number(heat['heating_need_kwh']/area)]],
                [width*.60,width*.20,width*.20])
            audit=section_E['audit'];zones=audit['zones']
            table(['Audit obálky - samostatné členy','kWh/rok'],[
                ['Prostup na vnitřních fyzických površích',number(sum(z['transmission_kwh'] for z in zones.values()))],
                ['Tepelné vazby',number(sum(z['thermal_bridges_kwh'] for z in zones.values()))],
                ['Akumulace vzduchu a vybavení',number(sum(z['air_furniture_storage_kwh'] for z in zones.values()))],
                ['Nepřiřazený denní účinek - součet absolutních hodnot',number(audit['unallocated_daily_absolute_kwh'])]],
                [width*.78,width*.22])
            story.append(p('Denní využití nad100% ani záporné hodnoty se neořezávají. Přenos účinku do dne bez zdrojových zisků zůstává nepřiřazený a brání úplnosti vykazovaných zdrojů. Zdroj konvence: DEKSOFT, HOD modul - bilance v kapitole E, aktualizace28.2.2025. Zaokrouhlená shoda s jedním protokolem nedokazuje jedinečný interní algoritmus výrobce.'))
        from .penb_section_e_acceptance import ANNUAL_VERSION
        annual_review=(result.get('case_readiness') or {}).get('section_E_reporting_review') or {}
        if annual_review.get('version')==ANNUAL_VERSION and annual_review.get('reporting_convention_verified') is True:
            story.append(p('Roční bilance části E prošla přejímkou pro použitý rozsah.'))
        elif section_E.get('data_available'):
            story.append(p('Část E je úplná v uvedené ověřené vykazovací konvenci.' if ready else 'Datová struktura části E je úplná v uvedeném omezeném rozsahu; výpočtové metody zůstávají samostatně nepřijaté.'))
            if not annual_losses:
                story.append(SectionEBalanceCharts(section_E,width))
        else:
            story.append(p('Část E zůstává neúplná: '+', '.join(section_E.get('blocking_reasons',[]))))
        if section_E.get('scope_supported') and not section_E.get('cooling',{}).get('applicable'):
            story.append(p('Budova nemá deklarované chlazení; bilance pro režim chlazení se nesestavuje. Tím není posouzena letní tepelná stabilita.'))
        if annual_gains:
            heading('Roční bilance vytápění' if annual_losses else 'Roční rozdělení využitelných zisků pro vytápění')
            if rows := _section_e_heating_gain_rows(annual_gains,_client_number):
                table(['Tok nebo potřeba tepla','MWh/rok'],rows)
                if annual_losses:
                    story.append(p(HEATING_ANNUAL_LOSS_NOTE))
                    if (annual_gains.get('loss_audit') or {}).get('interzone'):
                        story.append(p(HEATING_INTERZONE_NOTE))
                    if (annual_gains.get('loss_audit') or {}).get('room_system_exchange'):
                        story.append(p(HEATING_ROOM_SYSTEM_NOTE))
                story.append(p(HEATING_ANNUAL_GAIN_NOTE))
                if annual_losses:
                    story.append(SectionEBalanceCharts(section_E,width,annual=True))
                elif reason := annual_gains.get('losses_unavailable_reason'):
                    story.append(p(reason))
            elif reason := annual_gains.get('unavailable_reason'):
                story.append(p(reason))
        if section_E.get('humidity_sensible_balance'):
            balance=section_E['humidity_sensible_balance']
            heading('Citelné teplo úpravy vlhkosti podle režimu zóny')
            table(['Režim zóny','Předáno MWh/rok','Odebráno MWh/rok','Čistý tok MWh/rok'],
                _section_e_humidity_rows(balance,number),[width*.4,width*.2,width*.2,width*.2])
            story.append(p('Hodnoty vycházejí ze skutečně použitých hodinových toků do vzduchu a na povrchy.'))
            if effect_rows:=_section_e_humidity_effect_rows(balance,number):
                table(['Účinek citelných toků','MWh/rok'],effect_rows,[width*.78,width*.22])
                story.append(p(HUMIDITY_LOAD_EFFECT_NOTE))
        if outdoor_air := section_E.get('cooling_outdoor_air'):
            heading('Předchlazení venkovním prostředím')
            if outdoor_air.get('humidity_replay_bound'):
                story.append(p(HUMIDITY_REPORTING_REPLAY_NOTE))
            if rows := _section_e_outdoor_air_rows(outdoor_air, _client_number):
                table(['Cesta odvodu tepla', 'Změna potřeby po vynechání MWh/rok'], rows)
            story.extend(p(note) for note in _section_e_precooling_notes(outdoor_air))
            if gains := outdoor_air.get('gains'):
                heading('Bilance zisků pro chlazení')
                table(['Zdroj zisků','MWh/rok'],_section_e_cooling_gain_rows(gains,_client_number))
                table(['Potřeba','MWh/rok','kWh/(m²·rok)'],[_section_e_cooling_need_row(gains,_client_number)])
                story.append(p(COOLING_GAIN_NOTE))
                story.append(SectionECoolingCharts(outdoor_air,width))
    zone_balance=actual['thermal'].get('monthly_zone_balance')
    if zone_balance:
        for zid,months in zone_balance['zones'].items():
            heading('Měsíční tepelná bilance zóny '+zid)
            story.append(p('Bilance je sestavena na vnitřních fyzických površích; kladný prostup a větrání znamenají ztrátu. Zahrnuje skutečně vrácené teplo soustav. Dělení podle hodin chodu není součinitel využitelnosti zisků a nenahrazuje samostatnou tabulku využitých zisků v části E.'))
            table(['Měsíc','Vzduch °C','Operativní °C','Prostup + vazby kWh','Větrání kWh','Zisky vnitřní + solární kWh','Vytápění kWh','Chlazení kWh'],[[str(r['month']),number(r['mean_air_c']),number(r['mean_operative_c']),number(r['transmission_loss_kwh']+r['thermal_bridges_loss_kwh']),number(r['ventilation_loss_kwh']),number(r['internal_gains_kwh']+r['solar_gains_kwh']),number(r['heating_kwh']),number(r['cooling_kwh'])] for r in months],[width*.07,width*.10,width*.12,width*.16,width*.12,width*.17,width*.13,width*.13])
            rows=[]
            for mode,label in [('heating','Vytápění'),('cooling','Chlazení'),('free','Bez dodávky tepla/chladu')]:
                values={k:sum(r['modes'][mode][k] for r in months) for k in months[0]['modes'][mode]}
                rows.append([label,str(values['hours']),number(values['transmission_loss_kwh']+values['thermal_bridges_loss_kwh']),number(values['ventilation_loss_kwh']),number(values['internal_gains_kwh']+values['solar_gains_kwh']),number(values['air_furniture_storage_kwh'])])
            table(['Hodiny provozu','h','Prostup + vazby kWh','Větrání kWh','Zisky kWh','Akumulace vzduchu/vybavení kWh'],rows,[width*.25,width*.08,width*.18,width*.15,width*.14,width*.20])
            story.append(p('Největší hodinová odchylka vykazované bilance: '+f"{zone_balance['maximum_hourly_balance_error_w']:.2e}"+' W; výpočetní přesnost není normová přejímací tolerance.'))
    interior=result.get('interior_gain_attribution')
    if interior and 'heating_without_interior_gains_kwh' in interior:
        heading('Využití vnitřních a okenních zisků – doplňkový roční přepočet')
        story.append(p('Samostatný roční tepelný výpočet odstranil vnitřní zisky včetně skutečně vráceného tepla soustav a přímé solární zisky okny; neprůsvitné osluněné konstrukce a sálání k obloze zůstaly zachované. Výsledek je citlivostní rozdíl potřeb, nikoli úplná normová část E, a vratné ztráty soustav jsou při tomto přepočtu zmrazené.'))
        table(['Veličina','kWh za rok'],[
            ['Potřeba vytápění bez těchto zisků',number(interior['heating_without_interior_gains_kwh'])],
            ['Potřeba skutečného zadání',number(interior['actual_heating_kwh'])],
            ['Rozdíl pokrytý těmito zisky',number(interior['effective_interior_gains_kwh'])]], [width*.7,width*.3])
        table(['Zóna','Vnitřní + soustavy kWh','Okenní slunce kWh','Nepřiřazeno kWh'],[
            [r['zone_id'],number(r['annual']['attributed_internal_and_system_kwh']),number(r['annual']['attributed_transmitted_solar_kwh']),number(r['annual']['unattributed_storage_or_signed_input_kwh'])] for r in interior['zones']], [width*.16,width*.30,width*.27,width*.27])
        story.append(p('Rozdělení mezi zdroje podle denních podílů je pouze orientační; přenos akumulovaného tepla do dne bez zisků, záporné rozdíly a využití nad 100 % se neořezávají a zůstávají v podrobném JSON.'))
    heading('B / Celková dodaná energie')
    purpose_keys=['heating','cooling','ventilation','humidity','dhw','lighting']
    mwh=lambda v:f'{v/1000:,.3f}'.replace(',',' ').replace('.',',')
    precise=lambda v:f'{(v if abs(v)>=.0005 else 0):,.3f}'.replace(',',' ').replace('.',',')
    percent=lambda v:'—' if v is None else number(v)+' %'
    b=presentation['B'];c=presentation['C']
    uses=list(b['end_use_mwh'])
    table(['Energonositel']+[USES.get(k,k) for k in uses]+['Celkem MWh/rok'],
        [[ENERGY.get(k,k)]+[precise(row[u]) for u in uses]+[precise(b['carrier_mwh'][k])]
         for k,row in b['matrix_mwh'].items() if abs(b['carrier_mwh'][k])>1e-12]+
        [['CELKEM']+[precise(b['end_use_mwh'][u]) for u in uses]+[precise(b['total_mwh'])]],
        [width*.24]+[width*.76/(len(uses)+1)]*(len(uses)+1),compact=True)
    table(['Účel','MWh/rok','kWh/(m²·rok)','Podíl'],
        [[USES.get(k,k),precise(v),number(v*1000/area),percent(b['end_use_percent'][k])] for k,v in b['end_use_mwh'].items()]+
        [['CELKEM',precise(b['total_mwh']),number(b['total_kwh_m2_year']),percent(100. if b['total_mwh'] else None)]],
        [width*.4,width*.2,width*.2,width*.2])
    story.append(p('Pomocná elektřina je započtena jednou do příslušného účelu; samostatný přehled čerpadel je rozkladem těchto hodnot. Teplo prostředí a vlastní solární energie jsou výslovné energonositele a nejsou skryté v palivech.'))
    aux=actual['systems']['auxiliary_by_end_use_kwh']
    table(['Pomocná elektřina uvnitř účelu','kWh/rok'],[[USES[k],number(v)] for k,v in aux.items()],[width*.7,width*.3])
    solar_thermal=actual['systems'].get('solar_thermal')
    if solar_thermal:
        heading('Solární termika – hodinový zásobník a skutečný dohřev')
        a=solar_thermal['annual']
        table(['Veličina','kWh/rok'],[
            ['Teplo přijaté solárním zásobníkem',number(a['accepted_solar_kwh'])],
            ['Teplo předané vytápění',number(a['heating_kwh'])],
            ['Teplo předané přípravě TV',number(a['dhw_kwh'])],
            ['Ztráty solárního zásobníku',number(a['store_loss_kwh'])],
            ['Čerpadlo a regulátor – již zahrnuto v účelech',number(a['pump_kwh']+a['controller_kwh'])],
        ],[width*.72,width*.28])
        if solar_thermal.get('one_store_and_one_electricity_budget'):
            table(['Společný zásobník podle aktuální MethodA','kWh/rok'],[
                *[['Dohřev – '+ENERGY.get(carrier,carrier),number(value)]
                  for carrier,value in solar_thermal.get('annual_store_carriers_kwh',
                    {'electricity':a['resistance_input_kwh']}).items()],
                ['Pomocná elektřina dohřevu – již zahrnuto v příslušných účelech',
                 number(solar_thermal.get('annual_store_auxiliary_electricity_kwh',0.))],
                ['Podepsaná výměna s místností – vstup pro přepočet tepelné bilance',number(a['recoverable_to_room_kwh'])],
                ['Zbývající odběr TV pro navazující záložní zdroj',number(a['dhw_shortfall_kwh'])],
                *([['Zbývající odběr vytápění pro záložní zdroj',number(a['heating_shortfall_kwh'])]]
                  if solar_thermal.get('input',{}).get('serve_heating') else []),
            ],[width*.72,width*.28])
            story.append(p('Integrovaný solární zásobník s dohřevem používá jeden fyzický stav vrstev podle ČSN EN15316-5:2026 / EN15316-5:2025. Vstup solárního tepla a energie zdrojů zahrnuje skutečné ztráty zásobníku; elektřina dohřevu se alokuje vůči FVE až nad jeho skutečnou spotřebou. Souhrnný zásobník TV je vypnutý, rozvody zůstávají započtené jednou a reference skutečnou solární soustavu nepřebírají.'))
            story.append(p('Jde o pracovní podklad s kontrolovanou tepelnou knihou; celá normová metoda a průchod PENB dosud nemají uzavřenou nezávislou přejímku.'))
        else:
            story.append(p('Solární výkon snížil skutečné hodinové potřeby záložních zdrojů před jejich účinností a řazením. Původní odběry TV a ztráty záložního zásobníku a rozvodů zůstaly zachované; reference skutečnou solární soustavu nepřebírají.'))
            story.append(p('Vymezená varianta: samostatný vrstvený solární zásobník v nevytápěném umístění a dohřev za ním. Číselná bilance je kontrolována, ale výklad sporných tištěných rovnic a normová přejímka celé solární metody ještě nejsou potvrzené; tento výstup zůstává pracovním podkladem.'))
    heading('C / Neobnovitelná primární energie')
    factors=actual['systems']['carrier_factors'];uses=list(c['end_use_mwh'])
    table(['Energonositel','f_p']+[USES.get(k,k) for k in uses]+['Celkem MWh/rok'],
        [[ENERGY.get(k,k),str(factors[k])]+[precise(row[u]) for u in uses]+[precise(c['carrier_mwh'][k])]
         for k,row in c['matrix_mwh'].items() if abs(b['carrier_mwh'][k])>1e-12]+
        [['CELKEM','']+[precise(c['end_use_mwh'][u]) for u in uses]+[precise(c['total_mwh'])]],
        [width*.21,width*.07]+[width*.72/(len(uses)+1)]*(len(uses)+1),compact=True)
    table(['Primární energie','MWh/rok','kWh/(m²·rok)'],[
        ['Před zápočtem exportu',precise(c.get('gross_before_export',c)['total_mwh']),number(c.get('gross_before_export',c)['total_mwh']*1000/area)],
        ['Zápočet exportu',precise(-c['export_credit_mwh']),number(-c['export_credit_mwh']*1000/area if c['export_credit_mwh'] else 0)],
        ['Po zápočtu exportu',precise(c['net_total_mwh']),number(c['net_total_kwh_m2_year'])]],
        [width*.5,width*.25,width*.25])
    if not c['matrix_is_net_total']:
        story.append(p('Matice a koláčové grafy C zobrazují primární energii před zápočtem exportu. Čisté podíly podle energonositelů a účelů nejsou bez doložené alokace určeny. '+
            ('Samostatný zápočet skutečného přetoku má vlastní přezkum; při nulovém hrubém váženém základu chybí doložené rozdělení výsledku mezi služby.' if actual['systems'].get('photovoltaic_grid_export') else 'Normová způsobilost exportu zůstává neověřená.')))
    elif c.get('annual_net_allocation_ratio') is not None:
        story.append(p('Čistá roční primární energie je rozdělena mezi služby podle přílohyE rovnicE13/E14 ČSN EN ISO52000-1 poměrem čisté a hrubé roční vážené energie. Rozpad čistého výsledku po energonositelích je poměrné prezentační rozdělení zachované hrubé knihy, nikoli nový zákonný faktor nositele. Uvedené faktory patří k hrubé knize před touto alokací; hodinové a měsíční dodané energie se nepřepočítávají tímto ročním poměrem.'))
    heading('D / Roční průběh dodané energie')
    d=presentation['D'];months=d['monthly']
    for key,labels,title in [('carrier_mwh',ENERGY,'Bilance dle energonositelů'),('end_use_mwh',USES,'Bilance dle účelů spotřeby')]:
        if key=='end_use_mwh':story.extend([PageBreak(),p('D / Roční průběh dodané energie','Heading1')])
        story.append(p(title+' / MWh za měsíc','Heading2'))
        keys=[k for k in months[0][key] if any(abs(m[key][k])>1e-12 for m in months)]
        table(['Měsíc']+[labels.get(k,k) for k in keys]+['Celkem'],
            [[str(m['month'])]+[precise(m[key][k]) for k in keys]+[precise(m['total_mwh'])] for m in months]+
            [['ROK']+[precise(sum(m[key][k] for m in months)) for k in keys]+[precise(d['annual_total_mwh'])]],
            [width/(len(keys)+2)]*(len(keys)+2),row_padding=5,compact=True)
        story.append(MonthlyEnergyChart(months,key,labels,width))
    story.append(p('Měsíce 1–12 odpovídají lednu až prosinci. Roční součty všech řádků i obou rozdělení jsou kontrolovány proti stejné hodinové energetické knize; nevzniká další výpočtový model.'))
    heading('Porovnání s pracovní referencí a bilance výroby')
    table(['Účel','Výchozí kWh','Reference kWh','Pracovní třída'],[[USES[key],number(actual['systems']['end_uses'][key]),number(ref['systems']['end_uses'][key]),str(result['indicators']['actual'].get(key,{}).get('energy_class') or '-')] for key in purpose_keys],[width*.34,width*.23,width*.23,width*.20])
    table(['Energonositel','Výchozí kWh','Referenční kWh'],[[ENERGY.get(k,k),number(actual['systems']['carriers'].get(k,0)),number(ref['systems']['carriers'].get(k,0))] for k in sorted(set(actual['systems']['carriers'])|set(ref['systems']['carriers']))])
    storage=actual['systems']['storage'];t=storage['totals']
    energy_labels=dict(pv_kwh='Výroba FVE',onsite_regulated_kwh='FVE pro regulované elektrické odběry',battery_charge_kwh='Nabíjení baterie',battery_discharge_kwh='Dodávka z baterie',battery_loss_kwh='Ztráty baterie',immersion_kwh='Elektřina do předehřevu',preheat_delivered_kwh='Teplo z předehřevu do TV',preheat_loss_kwh='Ztráty předehřevu',export_kwh='Přetok do sítě')
    table(['Bilance FVE / baterie','kWh za rok'],[[label,number(t.get(key,0))] for key,label in energy_labels.items()],[width*.7,width*.3])
    pv_production=storage.get('photovoltaic_production_audit')
    if pv_production:
        heading('Doložená výroba FVE podle ČSN EN 15316-4-3:2019')
        table(['Vstup / postup','Použitá hodnota'],[
            ['Metoda / rovnice','6 / 68; čistá hodinová výroba'],
            ['Špičkový výkon STC',number(pv_production['resolved_peak_power_kw'])+' kWp'],
            ['Činitel výkonnosti',str(pv_production['resolved_performance_factor'])],
            ['Montáž',pv_production['configuration']['performance']['mounting']],
            ['Roční dávka záření v rovině panelů',number(pv_production['plane_irradiation_total_kwh_m2'])+' kWh/m²'],
            ['Zdroj výpočtu',pv_production['source_review']['standard']+'; katalog508725'],
            ['Otisk dodaného PDF',pv_production['source_review']['source_sha256']],
        ],[width*.40,width*.60])
        story.append(p('Hodinové střední ozáření ve W/m² je jednou převedeno na energii kWh/m². Rovnice68 používá doložený výkon STC a zvolený činitel; původní pracovní PR ani dodatečný ořez střídačem se nepoužily. Teplotní vliv není přičten podruhé.'))
        story.append(p('Výroba se nejprve přiřadí regulovaným odběrům PENB, potom ostatním spotřebičům a přetoku. Neregulovaná spotřeba není součástí dodané energie PENB. '+
            photovoltaic_storage_scope_sentence(actual['systems'])+
            ('skutečný přetok do veřejné sítě má samostatný doložený zápočet.' if actual['systems'].get('photovoltaic_grid_export') else 'přetok je vykázán bez benefitu náhrady primární energie.')+
            ' Přijetí výroby samo nepotvrzuje úplný PENB ani solární ohřev podle metod1–3.'))
        pv_accounting=actual['systems'].get('photovoltaic_accounting')
        if pv_accounting:
            heading('Hodinové započtení FVE do ukazatelů PENB')
            export_record=actual['systems'].get('photovoltaic_grid_export')
            a=(export_record or pv_accounting)['calculation']['annual']
            table(['Tok / ukazatel','kWh za rok'],[
                ['Čistá výroba FVE',number(a['pv_net_production_kwh'])],
                ['FVE pro služby PENB',number(a['pv_epb_kwh'])],
                ['FVE pro modelované ostatní spotřebiče',number(a['pv_non_epb_kwh'])],
                ['Přebytek za hranicí hodnocení PENB',number(a['assessment_export_kwh'])],
                ['Modelovaný fyzický přetok do sítě',number(a['grid_export_kwh'])],
                ['Síťová elektřina pro služby PENB',number(a['grid_epb_kwh'])],
                ['Uplatněný benefit přetoků',number(a['export_benefit_kwh'])],
            ],[width*.72,width*.28])
            story.append(p('V každé hodině se pokryjí nejprve elektrické služby PENB, potom výslovně modelované ostatní spotřeby a teprve zbytek odchází do sítě. Přebytek za hranicí hodnocení PENB proto není automaticky fyzickým přetokem do sítě. Ostatní spotřeby vycházejí z typických profilů užívání; uvedený fyzický přetok je modelovaný, nikoli měřený.'))
            story.append(p('Vlastní elektřina nahrazuje síťový energonositel; potřebná energie služeb se tím nemaže. Použitá sluneční energie zůstává v celkové dodané energii s faktorem neobnovitelné primární energie0, síťová elektřina má faktor2,1. '+
                ('Benefit se uplatňuje pouze pro doložený skutečný přetok do veřejné sítě; vnitřní nehodnocené spotřeby mají samostatný tok bez tohoto benefitu.' if export_record else 'Započtení přetoků do primární energie není v tomto vymezeném hodnocení nárokováno;')+
                ' areálové sdílení, baterie a PVT se nepoužily. Jde o výslovný výklad zvolené omezené větve §5 odst.2, nikoli stanovisko MPO k celé metodice.'))
            acceptance=result.get('verification_scope',{}).get('photovoltaic_accounting_acceptance',{})
            if acceptance:
                physical_acceptance=acceptance.get('uncredited_physical_method_review',acceptance)
                policy_source=(acceptance.get('source_review',{}).get('official_selected_source_sha256')
                    if export_record else acceptance.get('national_policy_review',{}).get('source_review_sha256'))
                table(['Samostatná přejímka','Stav / zdroj'],[
                    ['Aktuální výpočet a výsledky',str(acceptance.get('status','-'))],
                    ['Přijetí zdrojové roviny FVE',str(physical_acceptance.get('PV_plane_verified',False))],
                    ['Hodinové výsledky ověřeny',str(acceptance.get('results_checked',False))],
                    ['Přezkum právní volby',str(policy_source or '-')],
                ],[width*.42,width*.58])
        battery_record=actual['systems'].get('photovoltaic_battery_subsystem')
        if battery_record:
            from .penb_battery_project import presentation
            b=presentation(battery_record)
            heading('Bateriový subsystém: fyzické porty a vstupní kniha služeb')
            table(['Oddělená veličina','kWh za rok'],[
                ['Skutečný AC vstup baterie',number(b['annual_charge_input_kwh'])],
                ['Skutečný AC výstup baterie',number(b['annual_terminal_battery_output_kwh'])],
                ['Celkové ztráty baterie',number(b['annual_battery_loss_kwh'])],
                ['Z toho podíl ztrát zahrnutý do PENB',number(b['EPB_battery_loss_kwh'])],
                ['Bateriový vstup ostatní spotřeby mimo PENB',number(b['non_EPB_battery_input_kwh'])],
                ['Terminálová dodaná energie služeb',number(b['terminal_delivered_kwh'])],
                ['Alokovaný dodaný vstup včetně ztrát',number(b['allocated_delivered_kwh'])],
            ],[width*.72,width*.28])
            table(['Účel výstupu baterie','Roční podíl společného vstupu'],
                [[USES.get(u,'Ostatní spotřeba mimo PENB'),f'{v:.6f}'] for u,v in b['allocation_weights'].items()],[width*.72,width*.28])
            for line in battery_subsystem_paragraphs(battery_record,thermal_preheater_used=thermal_preheater is not None):story.append(p(line))
    else:
        story.append(p('Neregulovaná elektřina spotřebičů je při souběhu výroby rozdělena poměrně a není skrytě započtena jako regulovaná spotřeba; baterie se nabíjí pouze z FVE a roční počáteční i konečný stav akumulátorů je periodický.'))
    if thermal_preheater:
        from .penb_document import thermal_preheater_summary
        summary=thermal_preheater_summary(thermal_preheater)
        heading('Předřazený zásobník TV - aktuální homogenní normová větev')
        table(['Vlastnost zásobníku / patrony','Zdrojově zadaná hodnota'],
            thermal_preheater_capacity_rows(thermal_preheater,number),[width*.65,width*.35])
        table(['Samostatný roční tok','kWh za rok'],[
            ['Skutečný AC vstup patrony',number(summary['annual_heater_ac_input_kwh'])],
            ['Tepelný vstup patrony',number(summary['annual_heater_thermal_input_kwh'])],
            ['Užitečný předehřev vody',number(summary['annual_useful_preheat_kwh'])],
            ['Zbývající užitečná potřeba následného zdroje',number(summary['annual_remaining_useful_dhw_kwh'])],
            ['Podepsaný přenos voda - místnost',number(summary['annual_signed_water_to_room_kwh'])],
            ['Teplo přijaté vodou z místnosti',number(summary['annual_room_to_water_gain_kwh'])],
        ],[width*.72,width*.28])
        for line in thermal_preheater_paragraphs(thermal_preheater):story.append(p(line))
    if actual['thermal'].get('boundary_flow_audit'):
        audit=actual['thermal']['boundary_flow_audit'];balance=actual['thermal']['annual_balance']
        local_lagged=audit.get('accounting_scope')=='zone_local_algorithm_with_delayed_boundary_reservoirs'
        heading('Bilance tepelných toků - '+('audit zónového algoritmu' if local_lagged else 'fyzikální audit'))
        names=dict(ventilation_net_kwh='Výměna venkovního vzduchu včetně infiltrace',thermal_bridges_net_kwh='Tepelné vazby',
            surface_conduction_net_kwh='Přenos na vnějších hranicích konstrukcí',absorbed_solar_kwh='Sluneční záření pohlcené vnějšími povrchy',longwave_sky_net_kwh='Dlouhovlnné vyzařování vůči obloze',
            lagged_partition_boundary_net_kwh='Tok na zpožděných hranicích kopií příček')
        rows=[[names[k],mwh(v)] for k,v in audit['annual'].items()]
        rows += [['Vnitřní citelné zisky',mwh(balance['internal_gains_kwh'])],['Sluneční záření propuštěné okny',mwh(balance['transmitted_solar_kwh'])],
            ['Vytápění dodané do zón',mwh(balance['heating_kwh'])],['Chlazení odvedené ze zón',mwh(-balance['cooling_kwh'])],['Změna akumulace '+('zónových výpočetních kopií' if local_lagged else 'fyzikální soustavy'),mwh(balance['storage_change_kwh'])]]
        table(['Složka','Čistý tok MWh/rok'],rows,[width*.75,width*.25])
        if local_lagged:
            story.append(p('Kladný tok směřuje do zónového výpočtu, záporný ven; změna akumulace se rovná součtu ostatních řádků. Každá zóna řeší celou kopii příčky s pevnou sousední teplotou z předchozí hodiny. Toky na těchto zpožděných hranicích se v téže hodině nemusí rušit a zahrnují výměnu s pamětí algoritmu; součet akumulace kopií není fyzická celková akumulace jediné budovy. Fyzické kapacity jsou doložené odděleně v auditu. Nejde o normovou tabulku využitelných zisků části E.'))
        else:
            story.append(p('Kladný tok směřuje do tepelné soustavy, záporný ven; změna akumulace se rovná součtu ostatních řádků. Jde o fyzikální celoroční bilanci včetně hmoty obálky, nikoli o normovou tabulku využitelných zisků odděleně pro režim vytápění a chlazení.'))
        lookup={e['id']:e for e in result['envelope_elements']};groups={}
        for row in audit['surfaces']:
            e=lookup.get(row['surface_id'],dict(construction='internal',boundary='Adiabatic'));key=(e['construction'],e['boundary'])
            groups[key]=groups.get(key,0)+row['conduction_net_kwh']
        table(['Konstrukce / hranice','Čistý přenos MWh/rok'],[[MATS.get(k,k)+' / '+boundary,mwh(v)] for (k,boundary),v in sorted(groups.items())],[width*.75,width*.25])
        story.append(p('Použité zemní hranice, konstrukční reference a jejich konkrétní přejímka jsou doložené v tomto výstupu; samotná uzavřená bilance nenahrazuje jejich samostatné ověření.' if ready else
            ('Zemina a referenční konstrukce mají dosud pracovní metodu uvedenou mezi neověřenými částmi; ' if has_ground else 'Referenční konstrukce a ostatní neověřené normové volby zůstávají výslovně uvedené; ')+'uzavření této bilance samo nepotvrzuje normovou správnost.'))
    heading('Měsíční výsledky a varianty')
    month_headers,month_rows=monthly_case_table(result,number)
    table(month_headers,month_rows)
    story.append(p('Porovnání pracovních opatření','Heading2'))
    table(['Varianta','Dodaná kWh/rok','Primární kWh/rok','Úspora dodané kWh'],[[case_label(k),number(v['systems']['annual_delivered_kwh']),number(v['systems']['annual_nonrenewable_primary_kwh']),number(result['savings'][k]['delivered_kwh']) if k in result['savings'] else '—'] for k,v in result['cases'].items() if k!='reference'],[width*.34,width*.22,width*.22,width*.22])
    if 'retrofit' in result['cases'] and 'heat_pump' in result['cases']:
        story.append(p(f"Zateplení přidává {cfg['retrofit_wall_insulation_mm']} mm izolace s vodivostí {cfg['retrofit_lambda_w_mk']} W/(mK) na venkovní stěny a nahrazuje zdroje jedním plynovým kotlem s účinností {cfg['retrofit_heating_performance']}; druhá alternativa nahrazuje zdroje jedním čerpadlem se stávající obálkou a pracovním COP 3,2."))
    else:
        story.append(p('Přehled obsahuje skutečně vypočtené stavy. Doporučený soubor opatření vychází z doložených změn a jednoho společného přepočtu včetně synergických vlivů.'))
    if cfg.get('shared_heating_dhw_supply') and 'retrofit' in result['cases']:
        story.append(p('Varianty mění pouze vytápění; původní společné zdroje zůstávají pro přípravu TV se svými doloženými výkony a účinnostmi a jejich pohotovostní elektřina se poté přiřadí celá TV.'))
    story.append(p('Technickou proveditelnost nelze potvrdit bez místního posouzení; cenu a návratnost nelze vyčíslit bez doložené investice a cen energií.'))
    alternative_review=result.get('alternative_review',{})
    if result.get('chp_alternative_cases') is not None:
        from .penb_chp_alternative_reporting import resolve_alternative_review
        alternative_review=resolve_alternative_review(result,cfg,alternative_review)
    if alternative_review.get('assessments'):
        heading('Doložená posouzení alternativních systémů')
        system_names=dict(renewables='Obnovitelné zdroje',cogeneration='Kogenerace',district_heat='Zásobování teplem',heat_pump='Tepelné čerpadlo')
        table(['Systém','Technicky','Ekonomicky','Ekologicky','Návratnost roky'],
            [[system_names[r['system']],alternative_outcome_cell(r,'technical'),alternative_outcome_cell(r,'economic'),alternative_outcome_cell(r,'ecological'),number(r['simple_payback_years']) if r['simple_payback_years'] is not None else '-'] for r in alternative_review['assessments']],
            [width*.30,width*.16,width*.17,width*.17,width*.20])
        for r in alternative_review['assessments']:
            b=r['inputs']['technical_basis'];story.append(p(system_names[r['system']]+': '+b['title']+'; '+b['locator']))
            if r.get('economic_explanation') and r['economic_explanation'] not in r.get('unverified',[]):story.append(p(r['economic_explanation']))
            for reason in r.get('unverified',[]):story.append(p(reason))
            detail=chp_alternative_detail_table(r,number)
            if detail is not None:
                story.append(p(detail['title'],'Heading2'));story.append(p(detail['pair']))
                table(['Položka','Výchozí stav po krocích1–3','Navržený upgrade'],detail['rows'],[width*.54,width*.23,width*.23])
                story.append(p(detail['energy_boundary']));story.append(p(detail['cost_boundary']))
                for basis in detail['source_bases']:
                    story.append(p(basis['title']+'; '+basis['locator']+'; SHA-256 '+basis['sha256']))
        if alternative_review['missing_systems']:story.append(p('Chybějící druhy: '+', '.join(system_names[k] for k in alternative_review['missing_systems'])))
        story.append(p('Výpočet návratnosti a porovnání primárních energií vychází z předaných doložených stavů; jejich energetická metoda a místní proveditelnost vyžadují odborné ověření a nejsou potvrzené samotným importem údajů.'))
    if result.get('sensitivity'):
        heading('Citlivost a pořadí dalších měření')
        story.append(p('Každý parametr se mění samostatně; rozpětí slouží k volbě dalšího měření a není statistickým intervalem spolehlivosti ani dovolenou odchylkou PENB.'))
        table(['Parametr','Interval','Rozpětí potřeby tepla kWh/rok','Podíl výchozí potřeby %'],[[r['label'],str(r['limits'][0]['value'])+' až '+str(r['limits'][1]['value'])+(' K' if r['id']=='temperature' else ' × vstup'),number(r['span_kwh']),number(r['span_percent'] or 0)] for r in result['sensitivity']],[width*.35,width*.23,width*.23,width*.19])
        story.append(p('Nejdříve má smysl zpřesnit položky s největším rozpětím; nedostupné podklady lze ponechat neznámé a jejich vliv dál sledovat.'))
    if protocol:
        heading('Úplnost protokolu a předání do ENEX')
        table(['Část','Obsah','Pracovní data'],[[r['id'],r['title'],'K dispozici' if r['data_available'] else 'Neúplné'] for r in protocol['sections']], [width*.10,width*.62,width*.28])
        for row in protocol['sections']:
            if row['reason']:story.append(p(row['id']+': '+row['reason']))
        story.append(p('Výpočtová přejímka platí pouze pro skutečně použité a ověřené větve tohoto zadání; údaje specialisty, podpis a evidenční číslo zůstávají prázdné.' if ready else 'Žádná část tohoto přehledu není potvrzením normové správnosti; údaje specialisty, podpis a evidenční číslo zůstávají prázdné.'))
        story.append(p(protocol['enex']['reason']))
        story.append(p('Řešení: '+protocol['enex']['proposed_resolution']))
        story.append(p('Výstup enex-draft.xml je pracovní XML podle pozorované struktury Energie. Soubor enex-export-audit.json uvádí vynechaná pole. Ověření proti oficiálnímu schématu a číselníkům zůstává otevřené. Autentizované odeslání do ENEX je odložené.'))
    heading('Neověřené části a jejich důvody')
    for scope,title in [('building_input','Podklady konkrétní budovy'),('engine','Implementace a validace výpočtového jádra')]:
        selected=[g for g in result['verification'] if g.get('scope','engine')==scope]
        story.append(p(title,'Heading2'))
        if not selected:story.append(p('Žádné otevřené položky v tomto přehledu.'))
        for i,gap in enumerate(selected,1):
            story.append(p(str(i)+'. '+gap['reason']))
            if gap.get('proposed_resolution'):story.append(p('Řešení: '+gap['proposed_resolution']))
            if gap.get('acceptance_criteria'):story.append(p('Ověření dokončení: '+gap['acceptance_criteria']))
    heading('Ověřitelnost a odborné převzetí')
    story.append(p('Číselné kontroly tohoto běhu','Heading2'))
    table(['Kontrola','Výsledek'],[[case_label(k)+' / max. bilance W',f"{v['thermal'].get('maximum_whole_zone_balance_error_w',0):.2e}"] for k,v in result['cases'].items()]+[['Bilance energonositelů / účelů',str(actual['systems']['maximum_carrier_use_balance_error_kwh'])+' kWh'],['Bilance FVE a zásobníků',str(storage['maximum_balance_error_kwh'])+' kWh']],[width*.65,width*.35])
    story.append(p('Zdroje a reprodukce','Heading2'))
    for title,url in result['sources'].items():
        story.append(Paragraph(escape(title)+': '+escape(url),small));story.append(Spacer(1,5))
    for label,key in [('Model','model_sha256'),('Konfigurace','configuration_sha256'),('Implementace','implementation_sha256')]:
        story.append(Paragraph(escape(label+': '+result[key]),small));story.append(Spacer(1,5))
    heading('K / Energetický specialista')
    story.extend([p('Údaje a podpis doplní oprávněný energetický specialista po odborném převzetí podkladů a výpočtu.' if ready else 'Údaje se nevyplňují automaticky; podpis sám neodstraňuje neověřený stav metodiky a vstupů.'),Spacer(1,8)])
    table(['Jméno specialisty','Číslo oprávnění'],[['',''],['Datum vyhotovení','Podpis'],['','']], [width*.5,width*.5])
    table(['Telefon','E-mail'],[['',''],['Určená osoba / oprávnění','Evidenční číslo / platnost do'],['','']], [width*.5,width*.5])
    def footer(c,doc):
        c.saveState();c.setStrokeColor(colors.HexColor('#ccd8cf'));c.line(46,43,A4[0]-46,43)
        c.setFont('Rebuild',7);c.setFillColor(colors.HexColor('#54685e'))
        c.drawString(46,31,'RE:BUILD | VÝPOČETNÍ PŘÍLOHA K PENB' if annex else 'RE:BUILD | NEPODEPSANÝ PENB – K ODBORNÉMU PŘEVZETÍ SPECIALISTOU' if ready else 'RE:BUILD | NEOVĚŘENÝ PRACOVNÍ PODKLAD - NENAHRAZUJE VYDANÝ PENB')
        c.drawRightString(A4[0]-46,31,str(doc.page));c.restoreState()
    ContentDocTemplate(str(path),pagesize=A4,rightMargin=46,leftMargin=46,topMargin=44,bottomMargin=58,title='RE:BUILD - výpočetní příloha k PENB' if annex else 'RE:BUILD - nepodepsaný PENB' if ready else 'RE:BUILD - pracovní podklad pro PENB',author='RE:BUILD').build(story,onFirstPage=footer,onLaterPages=footer)
