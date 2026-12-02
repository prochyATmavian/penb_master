"""Allowed owner answers and their units, independent of calculation defaults."""
from datetime import date, datetime
import hashlib
from decimal import Decimal
from math import isfinite
from typing import Literal
from zoneinfo import ZoneInfo
from pydantic import Field, StrictFloat, StrictInt, StrictStr, model_validator
from .models import Model
from . import intake_equipment as equipment

ESTIMATE = '@estimate'
SOURCE = '@source'
MANUAL = '@manual'
UNKNOWN = '@unknown'
OPENING_ESTIMATE_POLICY='missing-opening-parameters-v1'
OPENING_REQUIREMENTS={'openings.windows','openings.doors'}


def choices(*items):
    return [dict(id=key, label=label, value=value) for key, label, value in items]


def categories(*items):
    return choices(*[(key, label, key) for key, label in items])


def numbers(values, unit):
    return [dict(id=str(value), label=str(value).replace('.', ','), value=float(value), unit=unit) for value in values]


def grid(start, end, step):
    return [format(Decimal(i)*Decimal(step),'f') for i in range(start,end+1)]


def scaled(start, end, step, unit):
    return numbers(grid(start,end,step),unit)


SAP_TABLES = 'https://files.bregroup.com/SAP/SAP%2010.2%20-%2021-04-2022.pdf#page=179'
SAP_U_VALUES = {'title':'SAP 10.2 (21. 4. 2022), tabulka 6e',
                'url':SAP_TABLES.replace('#page=179','#page=180')}
SECTIONAL_GATE_REFERENCE = {
    'title':'Hörmann, průmyslová sekční vrata SPU F42 a ALR F42, katalog 2019',
    'url':'https://www.hoermann.com/fileadmin/_country/kataloge/pdf/86465-Industrie-Sectionaltore-EN.pdf',
}

# Table 6e for vertical windows. Double and triple values assume argon
# and a 16 mm cavity, and use emissivity 0.20/0.05 for hard/soft coatings.
# Columns are wood/PVC and metal frame with a 4 mm thermal break.
VERTICAL_WINDOW_U = {
    'single': (4.8,5.7), 'double': (2.6,3.2),
    'double_low_e_hard': (2.0,2.5), 'double_low_e_soft': (1.7,2.1),
    'triple': (1.9,2.4), 'triple_low_e_hard': (1.5,1.9), 'triple_low_e_soft': (1.3,1.6),
}
# No coating/gas claim is inferred from a count of panes. These two rows use
# ordinary AIR-filled glazing, >=16 mm, from the same table 6e.
UNKNOWN_COATING_U={'double_coating_unknown':(2.7,3.3),'triple_coating_unknown':(2.0,2.5)}
WINDOW_FRAME_COLUMN = {'pvc':0,'wood':0,'wood_pvc':0,'aluminium':1,'steel':1}


def glazing_thermal_estimate(assembly, glazing, frame):
    # The suggested scope survives while the specialist looks up or derives
    # the value. Rooflights and mixed assemblies need their own product data.
    estimate=dict(property='door_ud' if assembly=='glazed_door' else 'window_uw',
                  unit='W/(m²·K)',assembly=assembly)
    if assembly in ('window','roof_window','glazed_door'):
        estimate['source']=SAP_U_VALUES
    table=UNKNOWN_COATING_U if glazing in UNKNOWN_COATING_U else VERTICAL_WINDOW_U
    if assembly not in ('window','glazed_door') or glazing not in table or frame not in WINDOW_FRAME_COLUMN:
        return estimate
    assumption='Svislé typové okno, dřevěný či PVC profil nebo kovový profil s přerušením tepelného mostu 4 mm.'
    if glazing in UNKNOWN_COATING_U:
        assumption+=' Běžné zasklení se vzduchem, mezera alespoň 16 mm; povlak není doložen. Plyn ani skryté provedení nejsou zjištěné vlastnosti.'
    elif glazing!='single':
        assumption+=' Argon, mezera 16 mm; u vrstvy low-E emisivita 0,20 (tvrdá) nebo 0,05 (měkká).'
    if assembly=='glazed_door':
        assumption+=' Použitelné pro svislé převážně prosklené dveře; plné díly a samostatné stěny se posuzují zvlášť.'
    return dict(**estimate,value=table[glazing][WINDOW_FRAME_COLUMN[frame]],
                status='estimated',assumption=assumption,
                uncertainty='Typový srovnávací výrobek 1,23 × 1,48 m; skutečný rozměr, členění, profil a povlak mohou hodnotu změnit. Nejde o měření ani přijatý normový vstup.')


def closure_types(items, source_by_type):
    result=categories(*items)
    for option in result:
        estimate=dict(property='door_ud',unit='W/(m²·K)')
        basis=source_by_type.get(option['id'])
        if basis:
            source,value,assumption=basis
            estimate['source']=source
            if value is not None:
                estimate.update(value=value,status='estimated',assumption=assumption)
        option['reference_estimate']=estimate
    return result


def opening_types(property_name, table, items):
    result=[]
    for key,label,value in items:
        estimate=dict(property=property_name)
        if value is not None:
            estimate.update(value=value,unit='1',status='estimated',
                            source=dict(title=f'SAP 10.2 (21. 4. 2022), tabulka {table}',url=SAP_TABLES))
            if property_name=='glass_solar_transmittance':
                estimate['basis']='normal_incidence'
                if key.endswith('_coating_unknown'):
                    estimate['assumption']='Použita hodnota běžného zasklení se stejným počtem skel, typ vrstvy není doložen.'
        result.append(dict(id=key,label=label,value=key,reference_estimate=estimate))
    return result


YES_NO = choices(('yes','Ano',True),('no','Ne',False))
DATASETS = {
    'equipment': [],
    'source': [],
    'plan_elements': [],
    'plan_regions': categories(('marked','Vyznačená oblast'),('heated','Přímo vytápěný prostor'),
                               ('indirect','Nepřímo vytápěný prostor'),('unheated','Nevytápěný prostor'),
                               ('unknown','Režim není znám')),
    'decision_date': [],
    'decision_event': categories(
        ('permit_became_final','Povolení už nabylo právní moci'),
        ('permit_application_not_yet_decided','Povolení zatím nenabylo právní moci'),
        ('works_started_without_permit','Změna nevyžaduje povolení a práce už začaly'),
    ),
    'yes_no': YES_NO,
    'confirm': choices(('confirmed','Ověřeno, odpovídá uvedenému údaji',True)),
    'purpose': categories(('permit','Povolení stavby'),('completion','Dokončení stavby'),
                          ('sale','Prodej'),('rent','Pronájem'),('renovation','Změna dokončené budovy'),
                          ('mandatory','Plnění povinnosti vlastníka')),
    'building_state': categories(('existing','Skutečný stav'),('proposed','Navržený stav')),
    'official_number': categories(('not_assigned','Číslo dosud nebylo přiděleno'),
                                  ('descriptive','Přiděleno číslo popisné'),('registration','Přiděleno číslo evidenční'),
                                  ('registry','Identifikátor stavby z RÚIAN')),
    'building_scope': categories(('whole','Celý uvedený objekt'),('part','Část objektu podle označeného podkladu')),
    'room_use': categories(('garage','Garáž hasičských vozidel'),('changing','Šatna'),('storage','Sklad'),
                           ('office','Kancelář'),('training','Místnost odborné přípravy'),('kitchen','Kuchyňka'),
                           ('emergency_lodging','Nouzové ubytování'),('circulation','Chodba nebo schodiště'),
                           ('sanitary','WC nebo umývárna'),('technical','Technická místnost')),
    'heating_regime': categories(('unheated','Bez vytápění'),('continuous','Trvale vytápěno'),
                                 ('intermittent','Vytápěno při používání'),('setback','Vytápěno s pravidelným útlumem'),
                                 ('freeze_protection','Pouze ochrana proti mrazu')),
    'occupancy': categories(('daily','Denně'),('weekdays','V pracovní dny'),
                            ('weekly','Přibližně jednou týdně'),('monthly','Přibližně jednou měsíčně'),
                            ('emergency','Pouze při zásahu nebo nouzové události'),('unused','Bez pravidelného užívání')),
    'percent': [],
    'g_basis': categories(('normal_incidence','Výrobce uvádí hodnotu pro kolmý dopad'),
                          ('angle_corrected','Výrobce uvádí hodnotu upravenou pro úhel dopadu')),
    'frame_material': opening_types('glazing_fraction','6c',(
        ('pvc','Plast (PVC)',.70),('wood','Dřevo',.70),('aluminium','Hliník',.80),
        ('steel','Ocel',.80),('wood_pvc','Dřevěné jádro s plastovým pláštěm',.70),
        ('wood_aluminium','Dřevohliník',None))),
    'glazing_type': opening_types('glass_solar_transmittance','6b',(
        ('single','Jednoduché zasklení',.85),('double','Běžné dvojsklo',.76),
        ('double_low_e_hard','Dvojsklo s tvrdou nízkoemisní vrstvou',.72),
        ('double_low_e_soft','Dvojsklo s měkkou nízkoemisní vrstvou',.63),
        ('triple','Běžné trojsklo',.68),
        ('triple_low_e_hard','Trojsklo s tvrdou nízkoemisní vrstvou',.64),
        ('triple_low_e_soft','Trojsklo s měkkou nízkoemisní vrstvou',.57),
        ('double_coating_unknown','Dvojsklo, povrchová úprava neurčena',.76),
        ('triple_coating_unknown','Trojsklo, povrchová úprava neurčena',.68),
        ('solar_control','Protisluneční sklo',None),('polycarbonate','Komůrkový polykarbonát',None),
        ('acrylic','Akrylát',None))),
    'door_type': closure_types((
        ('steel_solid','Plné ocelové, zateplení neurčeno'),
        ('steel_insulated','Zateplené ocelové'),('steel_uninsulated','Nezateplené ocelové'),
        ('aluminium_insulated','Zateplené hliníkové'),('pvc_insulated','Plastové se zateplenou výplní'),
        ('wood_solid','Plné dřevěné'),('wood_insulated','Zateplené dřevěné'),
        ('glazed','Prosklené'),('other','Jiné provedení')),
        {'wood_solid':(SAP_U_VALUES,3.0,'Typová hodnota pro plné dřevěné dveře do exteriéru.')}),
    'opening_panel': categories(
        ('none','Bez neprůhledné výplně'),('wood_solid','Plné dřevo'),
        ('wood_insulated','Dřevěná zateplená výplň'),('steel_uninsulated','Ocelová nezateplená výplň'),
        ('steel_insulated','Ocelová zateplená výplň'),('aluminium_uninsulated','Hliníková nezateplená výplň'),
        ('aluminium_insulated','Hliníková zateplená výplň'),('pvc_insulated','Plastová zateplená výplň'),
        ('sandwich','Sendvičový panel'),('other','Jiné provedení')),
    'gate_type': closure_types((
        ('sectional_aluminium','Hliníková sekční, zateplení neurčeno'),
        ('sectional_aluminium_insulated','Zateplená hliníková sekční'),
        ('sectional_steel_insulated','Zateplená ocelová sekční'),
        ('sectional_steel_uninsulated','Nezateplená ocelová sekční'),
        ('rolling_insulated','Zateplená rolovací z kovových lamel'),
        ('rolling_uninsulated','Nezateplená rolovací z kovových lamel'),
        ('hinged_steel','Ocelová křídlová'),('hinged_wood','Dřevěná křídlová'),
        ('other','Jiné provedení')),
        {key:(SECTIONAL_GATE_REFERENCE,None,None)
         for key in ('sectional_aluminium','sectional_aluminium_insulated','sectional_steel_insulated')}),
    'transmittance': scaled(3,70,'0.1','W/(m²·K)'),
    'angle': numbers(range(91),'°'),
    'azimuth': numbers(range(360),'°'),
    'shading_type': categories(('outer_blind','Venkovní žaluzie'),('inner_blind','Vnitřní žaluzie'),
                               ('outer_shutter','Venkovní roleta'),('inner_shade','Vnitřní roleta nebo textilní clona'),
                               ('awning','Markýza'),('fixed','Pevná clona')),
    'shade_control': categories(('manual','Ruční'),('automatic','Automatické podle slunce'),
                                ('timer','Časové'),('fixed','Pevné bez ovládání'),
                                ('mixed','Různé ovládání u různých oken')),
    'shading_scope': categories(('all','Všechna okna v uvedené části budovy'),
                                ('some','Pouze některá okna v uvedené části budovy'),
                                ('none','Žádné okno v uvedené části budovy')),
    'seal_state': categories(('good','Souvislé a funkční'),('worn','Opotřebené nebo poškozené'),
                             ('missing','Bez těsnění')),
    'door_opening': categories(('transit','Jen pro průjezd nebo průchod'),('frequent','Opakovaně během provozu'),
                               ('open_during_work','Otevřeno během provozu'),('closed','Běžně uzavřeno')),
    'openings_vent': categories(('closable','Uzavíratelné klapkou'),
                                ('non_closable','Trvale otevřené'),('sealed','Trvale uzavřené')),
    'cooling_connection': categories(('vrv','Napojeno na VRV/VRF'),('separate','Samostatná chladicí jednotka'),
                                     ('chilled_water','Rozvod chlazené vody')),
    'efficiency_ratio': scaled(10,80,'0.1',''),
    'cooling_control': categories(('thermostat','Podle teploty'),('central','Centrální řízení budovy'),
                                  ('manual','Ruční spínání'),('schedule','Podle provozního kalendáře v podkladu')),
    'operating_days': categories(('all','Každý den'),('workdays','V pracovní dny'),
                                 ('weekends','O víkendech a svátcích'),('event','Při provozní události')),
    'operating_trigger': categories(('continuous','Nepřetržitě'),('manual','Ruční spínač'),
                                    ('vehicle','Příjezd nebo odjezd vozidla'),('sensor','Čidlo koncentrace'),
                                    ('schedule','Podle časového plánu v podkladu')),
    'hour': numbers(range(25),'h'),
    'minutes': numbers(range(61),'min'),
    'airflow': numbers([*range(10,501,10),550,600,650,700,714,750,800,900,1000,1250,1500,1750,2000,2100,2500,3000],'m³/h'),
    'power_w': numbers([*range(0,51),*range(55,101,5),*range(110,501,10),600,750,1000,1500,2000,2300,3000,5000],'W'),
    'small_power': scaled(0,100,'0.1','W'),
    'heat_loss': scaled(0,100,'0.05','kWh/24 h'),
    'temperature': numbers(range(0,91),'°C'),
    'humidity_method': categories(('humidification','Zvlhčování'),('dehumidification','Odvlhčování'),
                                   ('both','Zvlhčování i odvlhčování')),
    'dhw_configuration': [*categories(('central','Společná příprava teplé vody pro budovu'),('local','Místní ohřívače v bytech nebo u odběrů'),
                                      ('mixed','Společná i místní příprava teplé vody')),
        *[{**o,'legacy':True} for o in categories(('as_drawn_extra_200','Zařízení podle výkresů, včetně osazeného zásobníku 200 l v místě přípravy'),
                                     ('no_extra_200','Zařízení podle výkresů, druhý zásobník 200 l je pouze příprava'))]],
    'storage_location': categories(('heated','Vytápěný prostor'),('unheated','Nevytápěný prostor')),
    'storage_control': categories(('always_ready','Trvale udržovaná teplota'),
                                   ('scheduled','Ohřev v omezeném čase podle podkladu'),('on_demand','Spínání na vyžádání')),
    'length': scaled(1,150,'0.1','m'),
    'led_power': numbers([2.4,3.6,4.8,5,6,7.2,8,9.6,10,12,14.4,15,16,18,19.2,20,21.6,24,25,28.8,30],'W/m'),
    'lighting_control': categories(('switch','Ruční spínač'),('dim_manual','Ruční stmívání'),
                                   ('dim_automatic','Automatické stmívání'),('presence','Pohybové čidlo'),
                                   ('fixed','Bez stmívání')),
    'emergency_lighting': categories(('maintained','Trvale svítící'),('standby','Svítí jen při výpadku'),
                                      ('mixed','Kombinovaný režim podle doloženého rozpisu')),
    'pv_state': categories(('installed','Instalováno v hodnoceném stavu'),('planned','Součást hodnoceného návrhu'),
                           ('preparation','Pouze příprava'),('absent','V hodnoceném stavu chybí')),
    'meter': categories(('main','Hlavní odběr objektu SO-01'),('separate','Samostatný odběr soustavy'),
                        ('shared','Sdílený odběr podle doloženého zapojení')),
    'renewable_type': categories(('none','Žádný další zdroj'),('wind','Větrný zdroj'),
                                 ('cogeneration','Kogenerace'),('hydro','Vodní zdroj')),
    'solar_type': categories(('flat','Ploché kolektory'),('tube','Trubicové kolektory'),('unglazed','Nezasklené kolektory')),
    'count': numbers(range(1,101),'ks'),
    'area': scaled(1,100,'0.5','m²'),
    'solar_service': categories(('dhw','Teplá voda'),('heating','Vytápění'),('both','Vytápění a teplá voda')),
    'pv_kwp': scaled(1,120,'0.5','kWp'),
    'power_kw': scaled(1,100,'0.5','kW'),
    'battery_kwh': scaled(1,120,'0.5','kWh'),
    'mounting': categories(('ventilated','Větraná mezera pod panely'),
                           ('integrated','Integrovaný systém bez větrané mezery'),('free','Volně stojící')),
    'battery_mode': categories(('solar_only','Nabíjení z fotovoltaiky'),('solar_grid','Nabíjení ze sítě i fotovoltaiky')),
    'heating_source': categories(('district','Dálkové teplo'),('gas','Plynový kotel'),('heat_pump','Tepelné čerpadlo'),
                                 ('electric','Elektrické vytápění'),('biomass','Kotel na biomasu'),
                                 ('vrv','VRV/VRF v režimu vytápění')),
}


class DocumentedChoice(Model):
    value: StrictStr | StrictInt | StrictFloat
    fact_ids: list[str] = Field(min_length=1,max_length=20)


class OwnerField(Model):
    id: str = Field(min_length=1,max_length=80,pattern=r'^[a-z][a-z0-9_]*$')
    label: str = Field(min_length=3,max_length=200)
    dataset: str = Field(json_schema_extra={'enum':list(DATASETS)})
    when: tuple[str,str | list[str]] | None = Field(default=None,exclude_if=lambda value:value is None)
    thermal_assembly: Literal['window','roof_window','rooflight','glazed_door'] | None = Field(default=None,exclude_if=lambda value:value is None)
    frame_field: str | None = Field(default=None,exclude_if=lambda value:value is None)
    documented_choice: DocumentedChoice | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Pouze pro doložený vstup dalšího odhadu nebo podmínky. Pole se použije automaticky a nezobrazí se zadavateli.')
    option_ids: list[str] | None = Field(default=None,min_length=1,exclude_if=lambda value:value is None,
        description='Omez nabídku na doložené varianty; u plan_regions vymez význam uživatelského vyznačení (např. heated/indirect/unheated/unknown nebo marked).')

    @model_validator(mode='after')
    def known_dataset(self):
        if self.dataset not in DATASETS:
            raise ValueError('Neznámý dataset odpovědí.')
        if (self.thermal_assembly and self.dataset!='glazing_type') or (self.frame_field and not self.thermal_assembly):
            raise ValueError('Tepelný odhad sestavy patří k typu zasklení.')
        if self.option_ids and not set(self.option_ids)<={option['id'] for option in DATASETS[self.dataset]}:
            raise ValueError('Použijte platné možnosti stejného datasetu.')
        if self.documented_choice:
            value=self.documented_choice.value
            if selected_option(self.dataset,value) is None or self.option_ids and value not in self.option_ids:
                raise ValueError('Doložená volba musí odpovídat možnosti pole.')
        return self


def validate_fields(fields):
    previous={}
    for field in fields:
        if field.id in previous:
            raise ValueError('Pole odpovědi mají duplicitní ID.')
        if field.when:
            parent,expected=field.when
            options=expected if isinstance(expected,list) else [expected]
            if parent not in previous or not options or not set(options)<={item['id'] for item in DATASETS[previous[parent]]}:
                raise ValueError('Podmínka musí odkazovat na možnost předchozího pole.')
        if field.frame_field and previous.get(field.frame_field)!='frame_material':
            raise ValueError('Tepelný odhad musí odkazovat na předchozí pole materiálu rámu.')
        previous[field.id]=field.dataset
    return fields


def form_fields(raw):
    fields=validate_fields([OwnerField.model_validate(field) for field in raw])
    return [field.model_dump(mode='json') for field in fields if field.dataset!='g_basis']


def opening_assembly(requirement_id,part=''):
    text=part.casefold()
    if any(word in text for word in ('světlík','svetlik')):return 'rooflight'
    if any(word in text for word in ('střešn','stresn')):return 'roof_window'
    return 'window' if requirement_id=='openings.windows' else 'glazed_door'


def manual_source_fields(requirement_id,fields,*,known_datasets=(),known_frame_field=None,assembly=None,direct_plan_fields=()):
    """Offer explicit property forms beside document-only opening/shading questions.

    The visible choices remain source statements. Missing numerical properties
    are estimated separately under the common policy, never marked as measured.
    The original field and its document/estimate answer remain editable.
    """
    if equipment.supported(requirement_id):
        return equipment.manual_fields(requirement_id,fields or [dict(id='equipment_source',label='Štítek, technický list nebo parametry zařízení',dataset='source')])
    if requirement_id not in OPENING_REQUIREMENTS|{'shading.devices'}:
        return fields
    if requirement_id=='shading.devices':
        specifications=[('scope','Která okna v uvedené části budovy mají žaluzie, rolety nebo jiné clony?','shading_scope'),
                        ('control','Jak se žaluzie, rolety nebo jiné clony ovládají?','shade_control')]
        hint='Vyplňte známý rozsah a způsob ovládání. Neznámý údaj můžete označit „Nevím“. Přesné přiřazení jednotlivým oknům se ověří při kontrole modelu.'
    else:
        fields=[field for field in fields if field['dataset']!='opening_panel']
        specifications=[('frame','Materiál rámu','frame_material'),('glazing','Druh zasklení','glazing_type')]
        hint='Vyplňte rozpoznatelné vnější vlastnosti. Chybějící tepelné a solární parametry doplníme označeným typovým odhadem; doložené údaje mají přednost.'
    # Hidden panel/profile construction belongs to a sourced product value or
    # a separate estimate, not a mandatory owner questionnaire.
    result=[]
    used={field['id'] for field in fields}
    for field in fields:
        if field['dataset']!='source' or field['id'] in direct_plan_fields:
            result.append(field)
            continue
        result.append({**field,'manual_available':True,'manual_hint':hint})
        # Do not truncate a long existing ID into a collision with another field.
        prefix='manual_'+hashlib.sha256(field['id'].encode()).hexdigest()[:12]
        for key,label,dataset in specifications:
            if dataset in known_datasets or any(other['dataset']==dataset for other in fields):
                continue
            name=prefix+'_'+key
            if name in used:raise ValueError('Duplicitní pole ručního zadání výplní.')
            used.add(name)
            condition=[field['id'],MANUAL]
            if requirement_id=='shading.devices' and dataset=='shade_control':
                scope=next((f['id'] for f in result if f['dataset']=='shading_scope' and f.get('when')==[field['id'],MANUAL]),None)
                if scope:condition=[scope,['all','some',UNKNOWN]]
            result.append(dict(id=name,label=label,dataset=dataset,when=condition,
                               manual_input=True,unknown_allowed=True,
                               **({'estimate_policy':OPENING_ESTIMATE_POLICY} if requirement_id in OPENING_REQUIREMENTS else {})))
        generated_frame=next((f['id'] for f in result if f['dataset']=='frame_material' and
            f.get('when')==[field['id'],MANUAL]),None)
        frame_id=generated_frame or next((f['id'] for f in fields if f['dataset']=='frame_material'),known_frame_field)
        for child in result:
            if child['dataset']=='glazing_type' and child.get('when')==[field['id'],MANUAL]:
                child['thermal_assembly']=assembly or opening_assembly(requirement_id)
                if frame_id:child['frame_field']=frame_id
    return result


def numeric_input(field):
    dataset=field['dataset']
    if dataset=='percent':
        return dict(min=0,max=100,unit='%',integer=False)
    option_ids=field.get('option_ids')
    options=[item for item in DATASETS[dataset] if not option_ids or item['id'] in option_ids]
    if len(options)<=5 or not all(type(item['value']) in (int,float) for item in options):
        return None
    values=[item['value'] for item in options]
    return dict(min=min(values),max=max(values),unit=options[0]['unit'],integer=dataset=='count',
                **({'allowed_values':values} if option_ids else {}))


def number_option(rule, value):
    if not rule['min']<=value<=rule['max'] or not isfinite(value):
        raise ValueError(f"Zadejte číslo od {rule['min']:g} do {rule['max']:g}.")
    if rule['integer'] and value!=int(value):
        raise ValueError('Zadejte celý počet kusů.')
    if rule.get('allowed_values') and value not in rule['allowed_values']:
        raise ValueError('Zadejte jednu z doložených hodnot.')
    return dict(value=value,unit=rule['unit'])


def selected_option(dataset, key):
    if dataset=='decision_date':
        try:
            value=date.fromisoformat(key) if isinstance(key,str) else None
        except ValueError:
            value=None
        if not value or value.isoformat()!=key or value>decision_date_max():
            raise ValueError('Zadejte platné rozhodné datum, které neleží v budoucnosti.')
        return dict(value=key,unit='datum')
    if dataset=='percent':
        if type(key) not in (int,float) or not 0<=key<=100 or not isfinite(key):
            raise ValueError('Zadejte číslo od 0 do 100 %. Je možné zadat i desetinnou hodnotu.')
        return dict(value=key,unit='%')
    return next((opt for opt in DATASETS[dataset] if opt['id']==key),None)

def decision_date_max():
    return datetime.now(ZoneInfo('Europe/Prague')).date()


def condition_matches(value, expected, numeric=False):
    options=expected if isinstance(expected,list) else [expected]
    if value in options:
        return True
    return numeric and type(value) in (int,float) and any(value==float(option) for option in options)


def relevant_fields(fields, selections):
    active=[]
    selected={}
    numeric=set()
    for field in fields:
        when=field.get('when')
        if when and not condition_matches(selected.get(when[0]),when[1],when[0] in numeric):
            continue
        active.append(field)
        selected[field['id']]=selections.get(field['id'])
        if field.get('numeric_input'):
            numeric.add(field['id'])
    return active
