"""Evidence-driven Czech PENB preparation, exchange and result verification.

This module does not implement ISO 52016 or impersonate an energy specialist.
Operational Ideal Loads results are intentionally never accepted as a PENB.
"""
import copy
import hashlib
import html
import importlib.metadata
import json
import math
import re
import sys
import zipfile
from pathlib import Path
from typing import Literal

from pydantic import Field, JsonValue, model_validator

from . import store, penb_compliance
from .models import Model

VERSION = 'cz-penb-preparation-2'
METHOD = 'CZ-264-2020-222-2024'
RESEARCH_DATE = '2026-10-17'
UNTYPED_INPUT_JSON_CHARACTERS = 50_000
TYPED_INPUT_MAX_JSON_BYTES = 32 * 1024 * 1024
RUNTIME=dict(python=sys.version.split()[0],packages={name:importlib.metadata.version(name) for name in ['pydantic','numpy','shapely','lxml']})
# Frozen when this implementation is loaded. Updating source requires restart;
# old receipts/exports never silently acquire new verifier/geometry semantics.
IMPLEMENTATION_SHA256=hashlib.sha256(b'\n'.join(p.name.encode()+b'\0'+p.read_bytes() for p in
    [Path(__file__).parent/name for name in ['penb.py','penb_exchange.py','penb_normative.py','penb_validation.py','penb_climate.py','penb_hourly.py','penb_czech.py','penb_compliance.py','epb_ground.py','epb_research.py','epb_building.py','penb_surface_lag.py','epb_workbench.py','models.py','geometry.py','energy.py','energy_surfaces.py','thermal_mesh.py','roof_geometry.py','thermal_boundaries.py','construction_inputs.py','roof_openings.py']])+json.dumps(RUNTIME,sort_keys=True).encode()).hexdigest()
OPERAND_BINDING_SCHEMA = 'penb-source-operands-v1'
# Recognize bindings written by the preceding release when their full
# historical context still matches. Calculation receipts keep their own hash.
LEGACY_OPERAND_IMPLEMENTATION = '5eee64be209ebfabde8f5940c1a51f7e63101141f3b68fbfe0663fd96bfb7f00'
SOURCES = [
    dict(id='law406', title='Zákon 406/2000 Sb., § 7a a § 10', url='https://www.zakonyprolidi.cz/cs/2000-406', kind='legislation'),
    dict(id='decree264', title='Vyhláška 264/2020 Sb. ve znění 222/2024 Sb.', url='https://www.zakonyprolidi.cz/cs/2020-264', kind='legislation'),
    dict(id='decree280', title='Vyhláška 280/2023 Sb. - evidence a podklady specialisty', url='https://www.zakonyprolidi.cz/cs/2023-280', kind='legislation'),
    dict(id='mpo2024', title='MPO: Metodika výkonu činnosti ES, říjen 2024, kap. 5', url='https://mpo.gov.cz/assets/cz/energetika/uspory-energie/energeticti-specialiste/informace-pro-energeticke-specialisty/2024/10/Metodika-vykon-cinnosti-ES-rijen-2024.pdf', kind='official_guidance'),
    dict(id='deksoft', title='DEKSOFT ENERGETIKA - import a zveřejněné testy', url='https://deksoft.eu/energetika', kind='vendor_documentation'),
    dict(id='energie', title='Energie 2026 - podporované metody a platformy', url='https://kcad.cz/cz/stavebni-fyzika/tepelna-technika/energie/', kind='vendor_documentation'),
    dict(id='bre', title='BRE: Internationally approved Ene 01 software', url='https://kb.breeam.com/us/knowledgebase/internationally-approved-ene-01-calculation-software/', kind='certification_scheme'),
    dict(id='mpo_validation2014',title='MPO/EFEKT: validační příklady 2014 pro 78/2013 Sb.',url='https://efekt.gov.cz/upload/7799f3fd595eeee1fa66875530f33e8a/ef13_3130_new_web_cvut_projekt-zprava_celek_v0.pdf',kind='historical_reference_tests'),
    dict(id='epb_demo2026',title='EPB Center: příklady ISO 52016-1, 3.00 / únor 2026',url='https://epb.center/document/demo-en-iso-52016-1/',kind='reference_examples'),
    dict(id='mpo_climate2022',title='MPO: normová hodinová klimadata a profily 2022',url='https://mpo.gov.cz/cz/energetika/energeticka-ucinnost/prohlaseni-k-vyuzivani-hodinovych-klimatickych-dat-pri-vypoctu-energeticke-narocnosti-budov--270834/',kind='official_guidance'),
]

# key, label, group, consequence, agent's next question, expected input form.
INPUTS = [
    ('identity', 'Identita a rozsah budovy', 'identity', 'Nesprávný objekt nebo rozsah znehodnotí celý průkaz.', 'Které konkrétní budovy nebo části se PENB týká a na jaké adrese?', 'object: address, building_identifier, scope'),
    ('purpose', 'Účel a hodnocený stav', 'identity', 'Od účelu a stavu se odvíjí posouzení požadavků.', 'Jde o prodej/pronájem, novostavbu, změnu budovy, nebo jiný účel; hodnotíme současný či navržený stav?', 'object: purpose, assessed_state'),
    ('geometry', 'Ověřené rozměry a geometrické konvence', 'geometry', 'Vnitřní scan nelze bez úpravy vydávat za vnější rozměry obálky.', 'Jsou k dispozici ověřené rozměry nebo tloušťky stěn pro převod scanu na obálku?', 'object: dimension_basis, verification, north_deg, opening_inventory_verified, opening_inventory_method'),
    ('reference_area', 'Energeticky vztažná plocha', 'geometry', 'Záměna za čistou podlahovou plochu mění všechny měrné ukazatele.', 'Z jakého zaměření nebo výkresu stanovíme energeticky vztažnou plochu z vnějších rozměrů?', 'object: value_m2, method'),
    ('zones', 'Normové zónování a typické užívání', 'profiles', 'Místnosti ze scanu nejsou automaticky normové zóny; obytné a neobytné nelze sloučit.', 'K čemu slouží jednotlivé prostory a které jsou vytápěné či nevytápěné?', 'object: assignments [{zone_id, profile_id, residential, conditioned}]'),
    ('opaque', 'Stěny, střechy, stropy a podlahy', 'envelope', 'Je nutné určit návrhové tepelné vlastnosti, nikoli jen vzhled fasády.', 'Co víme o konstrukcích a izolaci; pokud nejsou podklady, jakou náhradní normovou metodu přijme specialista?', 'object: constructions [{id, kind, u_w_m2k, method, zone_ids}]'),
    ('openings', 'Okna, dveře a vrata', 'envelope', 'Uw celé výplně se liší od Ug zasklení; chybějící okno není nulová plocha.', 'Máme technické údaje výplní, nebo alespoň typ, přibližné stáří a ověřené rozměry?', 'object: types [{id, kind, u_w_m2k, g_value?, method, opening_ids}]'),
    ('bridges', 'Tepelné vazby a opakované prvky', 'envelope', 'Jejich vynechání podhodnotí prostup tepla.', 'Máme detaily vazeb, nebo bude specialista používat přípustnou souhrnnou metodu?', 'object: method, parameters, justification'),
    ('boundaries', 'Zemina, soused a nevytápěné prostory', 'envelope', 'Styk se zeminou nebo sousedem není venkovní stěna.', 'Které konstrukce sousedí se zeminou, půdou, garáží nebo sousedním domem?', 'object: method, contacts, assumptions'),
    ('shading', 'Stínění a solární vlastnosti', 'envelope', 'Okolní i vlastní překážky ovlivňují solární zisky.', 'Které překážky a stínicí prvky jsou skutečné a jakou metodou bude jejich vliv zahrnut?', 'object: method, sources, assumptions'),
    ('climate', 'Normové klimatické údaje', 'profiles', 'Nejbližší EPW pro provoz nenahrazuje předepsaná klimadata PENB.', 'Který normový klimatický soubor a jeho vydání použije výpočtový program?', 'object: dataset_id, edition, sha256, normative_basis'),
    ('profiles', 'Typické profily, zisky a větrání', 'profiles', 'PENB nelze libovolně přizpůsobit fakturám nebo osobním teplotám.', 'Jaké normové profily přísluší jednotlivým provozům a systémům?', 'object: standard, edition, profile_ids, assignments'),
    ('heating', 'Vytápění včetně pomocných energií', 'systems', 'Potřeba tepla není dodaná energie ani spotřeba plynu.', 'Jaký je zdroj, rozvody, regulace a způsob předávání tepla?', 'object: installed, generators, distribution, emission, control, auxiliary'),
    ('cooling', 'Chlazení', 'systems', 'Přítomné chlazení vyžaduje hodinový výpočet.', 'Je instalováno chlazení; pokud ano, jaké a pro které prostory?', 'object: installed, details'),
    ('ventilation', 'Větrání a zpětné získávání tepla', 'systems', 'Je třeba zahrnout průtoky, rekuperaci a příkony ventilátorů.', 'Větrá se okny, nebo je instalována vzduchotechnika či rekuperace?', 'object: mode, details'),
    ('humidity', 'Úprava vlhkosti', 'systems', 'Přítomné vlhčení či odvlhčování vyžaduje hodinový výpočet.', 'Je instalováno řízené vlhčení nebo odvlhčování?', 'object: installed, details'),
    ('dhw', 'Příprava teplé vody', 'systems', 'Zdroj, zásobník, cirkulace a ztráty ovlivňují dodanou energii.', 'Jak se připravuje teplá voda a je instalována cirkulace nebo předřazený zásobník?', 'object: installed, details'),
    ('lighting', 'Osvětlení', 'systems', 'Je nutné posoudit příslušný režim a přípustné normové zjednodušení.', 'Kdo rozhoduje o osvětlení a jaké jsou jeho parametry podle druhu prostor?', 'object: method, details'),
    ('renewables', 'OZE, výroba a přidělení energie', 'systems', 'Výrobu, vlastní využití, export a případnou alokaci nelze zaměnit nebo započítat dvakrát.',
     'Je instalována FVE, solární ohřev, kogenerace nebo dodávka z areálu a jak jsou zapojené? '
     'U FVE uveďte, kam po vlastní spotřebě a nabití případné baterie odcházejí přebytky, '
     'jaký platí limit dodávky do sítě a zda se má tato dodávka započítat do primární energie.',
     'object: installed, produces_electricity, details'),
    ('alternatives', 'Alternativní systémy a doporučená opatření', 'recommendations', 'Průkaz zahrnuje příslušné posouzení proveditelnosti a doporučení.', 'Jaké alternativy a opatření zpracovatel posoudil a s jakým výsledkem?', 'object: alternatives, measures, technical_economic_environmental_assessment'),
]
INDEX = {x[0]: x for x in INPUTS}
GROUPS = dict(identity='Identita a účel', geometry='Geometrie a plochy', envelope='Obálka', profiles='Normové podmínky', systems='Technické systémy', recommendations='Opatření')
ACCEPTED = {'documented', 'derived', 'normative'}


class SourceRef(Model):
    asset_id: str = Field(min_length=1, max_length=100)
    page: int = Field(default=1, ge=1, le=10000)


class Input(Model):
    key: str
    status: Literal['documented', 'derived', 'normative', 'unknown', 'conflict', 'not_applicable']
    value: JsonValue = None
    basis: Literal['document', 'survey', 'user', 'norm', 'calculation', 'unknown'] = 'unknown'
    source_refs: list[SourceRef] = Field(default_factory=list, max_length=100)
    source_note: str = Field(default='', max_length=6000)
    uncertainty: str = Field(min_length=5, max_length=4000)
    next_action: str = Field(min_length=5, max_length=4000)
    availability: Literal['available', 'unknown', 'unavailable'] = 'unknown'

    @model_validator(mode='after')
    def consistent(self):
        if self.key not in INDEX:
            raise ValueError('Neznámý vstup PENB: ' + self.key)
        if self.status in ACCEPTED:
            if not isinstance(self.value,dict) or self.basis == 'unknown':
                raise ValueError('Použitelný vstup vyžaduje hodnotu a metodu určení.')
            if not self.source_refs and len(self.source_note.strip()) < 10:
                raise ValueError('Použitelný vstup vyžaduje skutečný zdroj nebo konkrétní zdůvodnění.')
            list_field={'zones':'assignments','opaque':'constructions','openings':'types'}.get(self.key)
            if list_field:
                entries=self.value.get(list_field)
                if not isinstance(entries,list) or any(not isinstance(x,dict) for x in entries):
                    raise ValueError('Vstup vyžaduje seznam objektů '+list_field+'.')
                for entry in entries:
                    if self.key=='zones' and not isinstance(entry.get('zone_id'),str):raise ValueError('zone_id musí být text.')
                    ids_field={'opaque':'zone_ids','openings':'opening_ids'}.get(self.key)
                    if ids_field and (not isinstance(entry.get(ids_field),list) or any(not isinstance(x,str) for x in entry[ids_field])):
                        raise ValueError(ids_field+' musí být seznam textových ID.')
        if self.status == 'normative' and self.basis != 'norm':
            raise ValueError('Normová hodnota vyžaduje konkrétní normový podklad.')
        if self.status == 'unknown' and self.value is not None:
            raise ValueError('Neznámá hodnota není nula ani pracovní odhad.')
        if self.status == 'not_applicable' and len(self.source_note.strip()) < 10:
            raise ValueError('Netýká se vyžaduje fyzický nebo metodický důvod.')
        active=(self.value or {}).get('pipeline_systems') if isinstance(self.value,dict) else None
        solar=(self.value or {}).get('solar_thermal') if isinstance(self.value,dict) else None
        monthly_solar=(self.value or {}).get('solar_thermal_monthly') if isinstance(self.value,dict) else None
        monthly_solar_method1=(self.value or {}).get('solar_thermal_method1') if isinstance(self.value,dict) else None
        subdivision=(self.value or {}).get('imported_gbxml_transfer') if isinstance(self.value,dict) else None
        if subdivision is not None:
            from .penb_gbxml_exchange import ImportedTransfer
            if self.key!='boundaries':
                raise ValueError('Členění importované geometrie patří pouze k tepelným hranicím.')
            ImportedTransfer.model_validate(subdivision)
        if solar is not None:
            from .penb_solar_thermal_hourly import System as SolarThermalSystem
            if self.key!='renewables':
                raise ValueError('solar_thermal patří výhradně do podkladu renewables.')
            SolarThermalSystem.model_validate(solar)
        if monthly_solar is not None or monthly_solar_method1 is not None:
            from .penb_monthly_balance import MonthlySolarDhw, MonthlySolarDhwMethod1
            if (self.key != 'renewables' or self.value.get('installed') is not True
                    or self.value.get('produces_electricity') is not False or solar is not None
                    or (monthly_solar is not None and monthly_solar_method1 is not None)):
                raise ValueError('Měsíční solární soustava vyžaduje doloženou instalaci bez výroby elektřiny a jedinou výpočetní metodu.')
            if monthly_solar_method1 is not None:
                MonthlySolarDhwMethod1.model_validate(monthly_solar_method1)
            else:
                MonthlySolarDhw.model_validate(monthly_solar)
        if active is not None:
            from . import penb_active_systems
            penb_active_systems.validate_sidecar(self.key,active)
        serialized=json.dumps(self.value,allow_nan=False,ensure_ascii=False)
        if len(serialized)>UNTYPED_INPUT_JSON_CHARACTERS:
            if len(serialized.encode('utf-8'))>TYPED_INPUT_MAX_JSON_BYTES:
                raise ValueError('Hodnota vstupu PENB přesahuje pevný limit32MiB UTF-8 JSON.')
            if not isinstance(self.value,dict) or (not isinstance(self.value.get('calculation'),dict)
                    and subdivision is None and active is None and solar is None and monthly_solar is None and monthly_solar_method1 is None):
                raise ValueError('Vstup je příliš rozsáhlý; rozšířený příjem dovoluje pouze typované výpočtové parametry.')
            # solar_thermal was strictly validated above, just like the active
            # sidecar. Its real8760 source calendars are not untyped metadata.
            metadata={key:value for key,value in self.value.items()
                      if key not in ['imported_gbxml_transfer','calculation','pipeline_systems','solar_thermal','solar_thermal_monthly','solar_thermal_method1']}
            if len(json.dumps(metadata,allow_nan=False,ensure_ascii=False))>UNTYPED_INPUT_JSON_CHARACTERS:
                raise ValueError('Netypovaná metadata vstupu přesahují dosavadní limit50000 JSON znaků.')
            # Runtime imports avoid the penb -> workflow -> penb cycle. Each
            # supplied field retains all annotation/Field metadata constraints;
            # cross-field and compiled source binding checks remain in report().
            from typing import Annotated
            from pydantic import TypeAdapter
            from .penb_assessment_models import Assessment
            from .penb_workflow import GROUP_FIELDS
            for key,value in self.value.get('calculation',{}).items():
                if key not in GROUP_FIELDS[self.key]:
                    raise ValueError('Rozšířený výpočtový parametr '+key+' nepatří skupině '+self.key+' nebo není povolený.')
                field=Assessment.model_fields[key]
                annotation=Annotated.__class_getitem__((field.annotation,*field.metadata)) if field.metadata else field.annotation
                try:TypeAdapter(annotation).validate_python(copy.deepcopy(value))
                except ValueError as exc:
                    raise ValueError('Rozšířený výpočtový parametr '+key+' neprošel schématem: '+str(exc)) from exc
            # Validation never replaces or rounds the original source values.
        return self


class Configuration(Model):
    revision: int
    engine: Literal['deksoft', 'energie', 'custom'] = 'custom'
    inputs: list[Input] = Field(default_factory=list, max_length=30)
    goal_enabled: bool = True


class PreviewRequest(Model):
    revision: int


class PrepareRequest(PreviewRequest):
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def requirements():
    return dict(version=VERSION, implementation_sha256=IMPLEMENTATION_SHA256, methodology=METHOD, research_date=RESEARCH_DATE, sources=SOURCES,
        output_target=penb_compliance.output_target(),
        input_requirements=[dict(key=k, label=l, group=g, consequence=c, question=q, expected_value=v,
            reference='264/2020 Sb., § 2-9 a příloha 5; normy a přípustné náhradní postupy ověřuje zpracovatel.') for k,l,g,c,q,v in INPUTS],
        output_requirements=[
            dict(id='real_reference', label='Hodnocená a referenční budova', reference='264/2020 Sb., § 2-6, přílohy 1-3'),
            dict(id='delivered', label='Dílčí a celková dodaná energie, pomocné energie a energonositele', reference='264/2020 Sb., § 3-5'),
            dict(id='hourly', label='Nejvýše hodinový krok při chlazení, úpravě vlhkosti nebo výrobě elektřiny', reference='264/2020 Sb., § 4 odst. 1'),
            dict(id='protocol', label='Úplný protokol a grafické znázornění', reference='264/2020 Sb., § 9, příloha 4'),
            dict(id='measures', label='Alternativní systémy a doporučená opatření v příslušném rozsahu', reference='406/2000 Sb., § 7a; 264/2020 Sb., § 7-8'),
            dict(id='native', label='Původní editovatelný vstup výpočtového programu', reference='MPO říjen 2024, kap. 5; 280/2023 Sb.'),
            dict(id='enex', label='Evidence, příslušná elektronická data a PDF', reference='406/2000 Sb., § 10 odst. 7; MPO říjen 2024, kap. 5'),
            dict(id='specialist', label='Kontrola a vydání oprávněným specialistou', reference='406/2000 Sb., § 7a a § 10'),
        ],
        validation_requirements=[
            'Jednotky, vnější/vnitřní rozměry, plochy, uzavřenost, orientace, kontakty a všechny výplně.',
            'Samostatná normová klimadata a profily, ověřené vydání norem a přípustná zjednodušení.',
            'Testy fyzikálního jádra podle použité metody, včetně zdokumentovaných odchylek a přesné verze.',
            'Samostatné testy české referenční budovy, energonositelů, faktorů, OZE, tříd a obsahu protokolu.',
            'Referenční příklady a porovnání se specialistou; shoda s jedním jiným programem není důkaz úplné shody s metodikou.',
            'Otisky vstupů, zdrojů, modelu a verze; změna zneplatní výsledek i přijetí vstupů.',
        ],
        certification=dict(mpo_software_certificate_found=False,
            meaning='Nebylo doloženo státní schválení celých programů pro PENB. Standardizované testování a schválení určité verze pro BREEAM nenahrazuje českou metodiku ani oprávnění specialisty.',
            bre_scope='Veřejná oznámení výrobců: ENERGETIKA 23. 5. 2014 a Energie 2017 14. 12. 2017; aktuální rozsah nových verzí není tímto prokázaný.'),
        limitations=['Plná znění ČSN nejsou součástí balíčku; příslušná vydání a oprávnění k jejich použití musí ověřit zpracovatel.',
            'Vlastní jádro obsahuje dílčí normové výpočty a referenční testy; úplný český PENB dosud není implementovaný ani validovaný. EnergyPlus se pro tuto výpočtovou cestu nepoužívá.',
            'Export zadání není ENEX XML ani vydaný PENB. Přenos do zvoleného programu vyžaduje ověření jeho konkrétního importu.'],
        policy='Agent vyčerpá podklady, nabídne konkrétní náhradní metodu a ptá se po malých skupinách. Nedostupnou odpověď neopakuje; neznámé hodnoty nevydává za normová data.')


def schema():
    from . import penb_cold_store_floor
    from . import penb_questions
    from .penb_pressure_airflow import Request as PressureAirflow,DefaultPaths as DefaultPressurePaths
    from .penb_lighting import Request as Lighting, ProjectLighting
    from .penb_moisture import Request as Moisture
    from .penb_heat_pump import Request as HeatPump
    from .epb_ground import ISOSlab
    from .penb_ground_basement import Basement
    from .penb_ground_allocation import Allocation
    from .penb_normative import MonthlyZone,capabilities
    from .penb_hourly import HourlyZone
    from .penb_czech import ReferenceEnvelope,ReferencePrimary
    from .penb_measures import Alternative
    from .penb_solar_iso import SolarInput
    from .penb_reference_values import Selection
    from .penb_site_balance import Balance as SiteBalance
    from .penb_glazing_inclination import WindowU
    from .penb_hydronics import Circuit
    from .penb_boiler import Interval as BoilerInterval
    from .penb_distribution import Hour as DistributionHour
    from . import epb_ground,epb_research,epb_building,epb_workbench,penb_workflow,penb_capacity,penb_document,penb_shared_supply,penb_solar_weather,penb_pipe,penb_dhw_distribution
    from . import penb_monthly_balance,penb_monthly_project,penb_surface_lag,penb_vendor_transfer,penb_heat_pump_seasonal,penb_iso52000,penb_pv15316,penb_pv_accounting,penb_seasonal_heat_pump_acceptance,penb_pv_storage,penb_pv_export_project,penb_battery_project
    from . import penb_thermal_store15316
    from . import penb_thermal_store_project
    from . import penb_extended_methods
    # Keep the frozen numerical module/replay source intact. Current delivery
    # policy belongs to this public interface, not to its historical wording.
    native=capabilities()
    native['missing']=[
        ('Oddělené ověření normových metod a úplnosti konkrétního protokolu; místní ENEX XML, XSD a číselníky jsou aktivní práce a TODO zůstává pouze skutečné nahrání do portálu.'
         if row.startswith('Oddělené ověření normových metod a úplnosti konkrétního pracovního protokolu; ENEX') else row)
        for row in native['missing']]
    return dict(configuration=Configuration.model_json_schema(), calculation=Calculation.model_json_schema(),pressure_airflow_component=PressureAirflow.model_json_schema(),lighting_component=Lighting.model_json_schema(),
        moisture_component=Moisture.model_json_schema(),
        iso52000_electricity_accounting=penb_iso52000.ElectricityBalance.model_json_schema(),
        iso52000_source_review=penb_iso52000.source_review(),
        photovoltaic_production=penb_pv15316.contract(),
        photovoltaic_accounting=penb_pv_accounting.contract(),
        photovoltaic_storage_physics=penb_pv_storage.contract(),
        thermal_storage=penb_thermal_store15316.contract(),
        extended_source_methods=penb_extended_methods.contract(),
        photovoltaic_thermal_preheater=penb_thermal_store_project.contract(),
        photovoltaic_battery_subsystem=penb_battery_project.contract(),
        photovoltaic_grid_export=penb_pv_export_project.contract(),
        solar_quantity_semantics=dict(legacy_hourly_keys=['irradiation_w_m2','pv_irradiation_w_m2'],
            hourly_quantity='interval_mean_solar_irradiance',hourly_unit='W/m²',
            monthly_quantity='solar_irradiation',monthly_unit='kWh/m² over month',
            old_keys_retained_for_compatibility=True,correction_catalogue_number='516448'),
        heat_pump_continuous_component=HeatPump.model_json_schema(),
        pressure_default_path_selection=DefaultPressurePaths.model_json_schema(),
        reviewed_monthly_heating_zone=penb_monthly_balance.Zone.model_json_schema(),
        reviewed_monthly_heating_building=penb_monthly_balance.Building.model_json_schema(),
        reviewed_monthly_comparison=penb_monthly_balance.Comparison.model_json_schema(),
        reviewed_monthly_project_comparison=penb_monthly_project.Request.model_json_schema(),
        vendor_transfer_proxy=penb_vendor_transfer.contract(),
        heat_pump_seasonal_component=penb_heat_pump_seasonal.Request.model_json_schema(),
        seasonal_heat_pump_verification=dict(evidence_schema=penb_seasonal_heat_pump_acceptance.SeasonalHeatPumpEvidence.model_json_schema(),
            configuration_path='seasonal_heat_pump_evidence',result_path='verification_scope.seasonal_heat_pump_acceptance',
            source_facts_are_not_approval=True,reference_factors_independent=True),
        lighting_project=dict(configuration_schema=ProjectLighting.model_json_schema(),
            configuration_path='zones.<zone_id>.lighting_hourly',result_path='verification_scope.lighting_acceptance',
            daylight_factor_percent_is_not_daylight_supply_factor=True,
            imported_factor_transfer_is_not_external_daylight_geometry_validation=True),
        steady_ground_slab=epb_ground.SteadySlab.model_json_schema(),
        cold_store_ground_floor=penb_cold_store_floor.Request.model_json_schema(),
        construction_capacity=penb_capacity.Capacity.model_json_schema(),shared_heating_dhw_supply=penb_shared_supply.Supply.model_json_schema(),
        solar_weather_component=penb_solar_weather.Weather.model_json_schema(),pipe_geometry=penb_pipe.Geometry.model_json_schema(),dhw_distribution_component=penb_dhw_distribution.Hour.model_json_schema(),
        document_data=penb_document.DocumentData.model_json_schema(),enex=penb_document.enex_status(),site_balance=SiteBalance.model_json_schema(),window_inclination_u=WindowU.model_json_schema(),
        monthly_heating_zone=MonthlyZone.model_json_schema(),native_capability=native,
        hourly_sensible_zone=HourlyZone.model_json_schema(),reference_envelope=ReferenceEnvelope.model_json_schema(),
        reference_primary=ReferencePrimary.model_json_schema(),reference_value_selection=Selection.model_json_schema(),alternative=Alternative.model_json_schema(),normative_ground_slab=ISOSlab.model_json_schema(),normative_ground_basement=Basement.model_json_schema(),solar_perez_component=SolarInput.model_json_schema(),heating_circuit_component=Circuit.model_json_schema(),compliance=penb_compliance.register(),
        normative_ground_allocation=Allocation.model_json_schema(),boiler_component=BoilerInterval.model_json_schema(),heating_distribution_component=DistributionHour.model_json_schema(),epb_research_zone=epb_research.Zone.model_json_schema(),epb_slab=epb_ground.Slab.model_json_schema(),
        epb_research_run=epb_workbench.Run.model_json_schema(),
        epb_research_building=epb_building.Building.model_json_schema(),
        previous_surface_zone_coupling=penb_surface_lag.contract(),
        evidence_workflow=penb_workflow.contract(),input_questions=penb_questions.schema(),requirements=requirements(), expected_values={k:v for k,_,_,_,_,v in INPUTS},
        example_policy='Příklady a testovací výsledky nejsou skutečná budova ani platný průkaz.')


def physical(doc):
    # Exclude intake/receipt books before serialization; keep physical bytes identical.
    raw=doc.model_dump(mode='json',exclude={
        'revision','approved_revision','penb','sensitivity','source_data','evidence'})
    if raw.get('zoning'):
        raw['zoning'].pop('energy_export', None)
    return raw


def signature(doc):
    cfg=doc.penb or {}
    used={r['asset_id'] for item in cfg.get('inputs', []) for r in item.get('source_refs', [])}
    assets={e['id']:e.get('sha256') for e in doc.evidence if e['id'] in used}
    return digest(dict(model=physical(doc), engine=cfg.get('engine', 'custom'), inputs=cfg.get('inputs', []), assets=assets, methodology=METHOD,version=VERSION,implementation=IMPLEMENTATION_SHA256))


def operand_model(doc):
    model = physical(doc)
    intake = model.pop('intake_flow', None) or {}
    model['intake_values'] = {key: intake[key] for key in ('location', 'questionnaire') if intake.get(key)}
    return model


def binding(doc, item, *, legacy=False, model=None):
    ids={r['asset_id'] for r in item.get('source_refs',[])}
    sources={e['id']:e.get('sha256') for e in doc.evidence if e['id'] in ids}
    if legacy:
        return digest(dict(model=model if model is not None else physical(doc),sources=sources,
                           methodology=METHOD,version=VERSION,implementation=LEGACY_OPERAND_IMPLEMENTATION))
    model_sha256 = model if model is not None else digest(operand_model(doc))
    return digest(dict(model_sha256=model_sha256,sources=sources,methodology=METHOD,schema=OPERAND_BINDING_SCHEMA))


def current_inputs(doc):
    bindings = (doc.penb or {}).get('input_bindings', {})
    if not bindings:
        return {}
    model_sha256 = digest(operand_model(doc))
    legacy_model = None
    current = {}
    for key, item in input_map(doc).items():
        bound = bindings.get(key)
        if not bound:
            continue
        if bound != binding(doc,item,model=model_sha256):
            if legacy_model is None:
                legacy_model = physical(doc)
            if bound != binding(doc,item,legacy=True,model=legacy_model):
                continue
        current[key] = item
    return current


def input_map(doc):
    return {x['key']:x for x in (doc.penb or {}).get('inputs', [])}


def value(doc, key):
    return input_map(doc).get(key, {}).get('value')


def verify_refs(doc, refs):
    assets={e['id']:e for e in doc.evidence if not e.get('generated')}
    for ref in refs:
        if ref.asset_id not in assets:
            raise ValueError('Vstup PENB odkazuje na neexistující originál: '+ref.asset_id)
        if ref.page > (assets[ref.asset_id].get('pages') or 1):
            raise ValueError('Vstup PENB odkazuje na neexistující stranu.')


def save_inputs(doc, body):
    if len({x.key for x in body.inputs}) != len(body.inputs):
        raise ValueError('Duplicitní vstup PENB.')
    draft=doc.model_copy(deep=True)
    old=copy.deepcopy(doc.penb or {})
    merged={x['key']:x for x in old.get('inputs', [])}
    bindings=old.get('input_bindings',{}).copy()
    model_sha256=digest(operand_model(doc))
    for item in body.inputs:
        verify_refs(doc, item.source_refs)
        merged[item.key]=item.model_dump(mode='json')
        bindings[item.key]=binding(doc,merged[item.key],model=model_sha256)
    # Keep provenance/history of overwritten declarations without treating it as consent.
    old.update(engine=body.engine, goal_enabled=body.goal_enabled,
        inputs=sorted(merged.values(), key=lambda x:x['key']),input_bindings=bindings,
        history=[*old.get('history', [])[-99:], dict(created=store.now(), changed_keys=[x.key for x in body.inputs], actor='agent-or-user-input')])
    draft.penb=old
    # Source facts address the persisted JSON array. Preserve their target
    # groups when a newly supplied group sorts ahead of an existing group.
    previous=(doc.penb or {}).get('inputs',[])
    positions={entry['key']:n for n,entry in enumerate(old['inputs'])}
    for fact in (draft.source_data or {}).get('facts',[]):
        for n,target in enumerate(fact.get('targets',[])):
            parts=target.split('/')
            if (parts[1:3]==['penb','inputs'] and len(parts)>4 and parts[3].isdigit()
                    and int(parts[3])<len(previous)):
                parts[3]=str(positions[previous[int(parts[3])]['key']])
                fact['targets'][n]='/'.join(parts)
    issues=structural_issues(draft,current_only=True)
    if issues:
        raise ValueError('; '.join(issues))
    return draft


def structural_issues(doc, *, current_only=False, only_key=None, records=None):
    """Validate structured input, rather than accepting a generic 'checked' flag."""
    issues=[]
    if records is None:
        records=current_inputs(doc) if current_only else input_map(doc)
    rooms={r.id:r for r in (doc.thermal_zones if doc.thermal_zones is not None else doc.rooms)}
    def data(key):
        if only_key is not None and key!=only_key:return None
        row=records.get(key)
        if not row or row['status'] not in ACCEPTED:return None
        if not isinstance(row['value'], dict):
            issues.append(INDEX[key][1]+': hodnota musí mít předepsanou strukturu objektu.')
            return None
        return row['value']
    def positive(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>0
    d=data('reference_area')
    if d is not None and (not positive(d.get('value_m2')) or not d.get('method')):
        issues.append('Energeticky vztažná plocha vyžaduje kladné value_m2 a metodu určení.')
    d=data('purpose')
    if d is not None and (d.get('purpose') not in ['sale_rent','new_building','renovation','other'] or d.get('assessed_state') not in ['existing','proposed']):
        issues.append('Uveďte platný účel a stávající/navrhovaný stav PENB.')
    d=data('identity')
    if d is not None and not all(d.get(k) for k in ['address','building_identifier','scope']):
        issues.append('Identita vyžaduje adresu, identifikátor budovy a rozsah hodnocení.')
    d=data('geometry')
    if d is not None and (d.get('dimension_basis') not in ['external','surveyed_external','derived_external'] or not d.get('verification') or not isinstance(d.get('north_deg'),(float,int)) or isinstance(d.get('north_deg'),bool) or not 0<=d['north_deg']<360):
        issues.append('Geometrie PENB vyžaduje vnější rozměry, popis ověření a sever 0 až méně než 360°; samotný vnitřní scan nestačí.')
    if d is not None and (d.get('opening_inventory_verified') is not True or len(str(d.get('opening_inventory_method','')).strip())<10):
        issues.append('Geometrie vyžaduje výslovné ověření úplnosti výplní a konkrétní metodu; nula modelovaných oken nedokládá jejich absenci.')
    d=data('zones')
    if d is not None:
        assignments=d.get('assignments',[])
        if not isinstance(assignments,list) or not assignments or any(not isinstance(a,dict) for a in assignments):
            issues.append('Zóny vyžadují seznam assignments pro skutečné prostory.')
        elif {a.get('zone_id') for a in assignments}!=set(rooms) or len(assignments)!=len(rooms):
            issues.append('Normové profily musí pokrývat právě všechny aktuální zóny, bez duplicit.')
        elif any(not a.get('profile_id') or not isinstance(a.get('residential'),bool) or not isinstance(a.get('conditioned'),bool) for a in assignments):
            issues.append('Každá zóna vyžaduje profile_id a výslovné residential/conditioned.')
        elif any(a['conditioned']!=(rooms[a['zone_id']].thermal_role=='conditioned') for a in assignments):
            issues.append('Vytápěnost normových zón neodpovídá tepelnému modelu; nejprve opravte skutečné členění.')
    d=data('opaque')
    if d is not None:
        items=d.get('constructions',[])
        if not isinstance(items,list) or not items or any(not isinstance(a,dict) or not a.get('id') or a.get('kind') not in ['wall','roof','floor','internal','ceiling'] or not positive(a.get('u_w_m2k')) or not a.get('method') or not a.get('zone_ids') or not set(a['zone_ids'])<=set(rooms) for a in items):
            issues.append('Konstrukce vyžadují ID, typ, kladné návrhové U, metodu a přiřazení ke skutečným zónám.')
        elif len({a['id'] for a in items})!=len(items):issues.append('ID konstrukcí musí být jedinečná.')
    d=data('openings')
    no_openings = (only_key in (None, 'openings')
        and records.get('openings',{}).get('status') == 'not_applicable')
    known = {}
    if d is not None or no_openings:
        known = {o.id:o.kind for r in rooms.values() for o in r.openings}
        imported=(doc.zoning or {}).get('gbxml_geometry') or {}
        if imported and (records.get('boundaries',{}).get('value') or {}).get('imported_gbxml_transfer'):
            known={row['id']:row['kind'] for row in imported['openings']}
        recipe = (doc.reconstruction or {}).get('document_recipe', {}).get('parameters', {})
        if recipe.get('rooflights'):
            from . import roof_openings
            try:
                roof_ids = {row['id'] for row in roof_openings.compile(doc)['openings']}
                if roof_ids.intersection(known):
                    issues.append('Střešní a stěnové otvory musí mít odlišná ID.')
                known.update(dict.fromkeys(roof_ids, 'window'))
            except ValueError as error:
                issues.append('Nelze ověřit soupis střešních otvorů: '+str(error))
    if d is not None:
        items=d.get('types',[])
        if not isinstance(items,list) or not items or any(not isinstance(a,dict) or not a.get('id') or a.get('kind') not in ['window','door'] or not positive(a.get('u_w_m2k')) or not a.get('method') or not a.get('opening_ids') for a in items):
            issues.append('Výplně vyžadují ID, typ, kladné Uw/Ud celé výplně, metodu a přiřazení otvorů.')
        else:
            assigned=[oid for a in items for oid in a['opening_ids']]
            if set(assigned)!=set(known) or len(set(assigned))!=len(assigned):issues.append('Typy výplní musí pokrývat všechny otvory právě jednou.')
            if any(known.get(oid)!=a['kind'] for a in items for oid in a['opening_ids']):issues.append('Typ okno/dveře neodpovídá skutečným otvorům.')
            if any(a['kind']=='window' and (not isinstance(a.get('g_value'),(float,int)) or isinstance(a.get('g_value'),bool) or not 0<a['g_value']<=1) for a in items):issues.append('Okna vyžadují solární faktor g v rozsahu (0, 1].')
    if no_openings and known:
        issues.append('Model obsahuje výplně; okna a dveře nelze označit za netýkající se.')
    for key in ['cooling','humidity','dhw','renewables','heating']:
        d=data(key)
        if d is not None and not isinstance(d.get('installed'),bool):
            issues.append(INDEX[key][1]+': vyžaduje výslovné installed=true/false.')
        if d is not None and d.get('installed') is True and len(json.dumps({k:v for k,v in d.items() if k!='installed'},ensure_ascii=False))<10:
            issues.append(INDEX[key][1]+': přítomný systém vyžaduje konkrétní parametry, ne pouze přepínač.')
    d=data('renewables')
    if d is not None and not isinstance(d.get('produces_electricity'),bool):
        issues.append('OZE vyžadují výslovné produces_electricity=true/false.')
    d=data('climate')
    if d is not None and (not all(d.get(k) for k in ['dataset_id','edition','normative_basis']) or not re.fullmatch(r'[0-9a-f]{64}',str(d.get('sha256','')))):
        issues.append('Normové klima vyžaduje dataset_id, vydání, normový podklad a skutečný SHA256 dat.')
    if d is not None and records['climate']['basis']!='norm':issues.append('Klima PENB musí mít konkrétní normový podklad, nikoli provozní EPW.')
    d=data('profiles')
    if d is not None and (not all(d.get(k) for k in ['standard','edition','profile_ids','assignments']) or records['profiles']['basis']!='norm'):
        issues.append('Typické užívání vyžaduje normu, vydání a přiřazené normové profily.')
    for key in ['opaque','openings','bridges','boundaries','shading','profiles','ventilation','lighting','alternatives']:
        d=data(key)
        if d is not None and len(json.dumps(d,ensure_ascii=False))<15:
            issues.append(INDEX[key][1]+': chybí konkrétní metodické zadání.')
    d=data('boundaries')
    if d is not None and (not isinstance(d.get('contacts'),list) or any(not isinstance(x,(str,dict)) for x in d.get('contacts',[]))):
        issues.append('Kontakty vyžadují seznam názvů nebo objektů skutečných tepelných hranic.')
    for key,fields in {'bridges':['method','parameters','justification'],'boundaries':['method','contacts','assumptions'],
            'shading':['method','sources','assumptions'],'ventilation':['mode','details'],'lighting':['method','details'],
            'alternatives':['alternatives','measures','technical_economic_environmental_assessment']}.items():
        d=data(key)
        if d is not None and any(k not in d for k in fields):issues.append(INDEX[key][1]+': chybí pole '+', '.join(fields))
    return issues


def has_declared_pv_capacity(renewables):
    calculation = renewables.get('calculation')
    pv = calculation.get('pv') if isinstance(calculation, dict) else None
    capacity = pv.get('capacity_kwp') if isinstance(pv, dict) else None
    if capacity is None or isinstance(capacity, bool):
        return False
    try:
        return float(capacity) > 0
    except (TypeError, ValueError, OverflowError):
        return False


def _zone_calculation(records):
    value = records.get('zones', {}).get('value')
    calculation = value.get('calculation') if isinstance(value, dict) else None
    zones = calculation.get('zones') if isinstance(calculation, dict) else None
    return zones if isinstance(zones, dict) else {}


def hourly_timestep_reasons(doc):
    records = input_map(doc)
    reasons = {}
    for key, flag in (('cooling','installed'), ('humidity','installed'), ('renewables','produces_electricity')):
        row = records.get(key)
        if not row or row['status'] not in ACCEPTED or not isinstance(row.get('value'), dict):
            reasons[key] = 'absence_not_documented'
        elif row['value'].get(flag) is not False:
            reasons[key] = 'present' if row['value'].get(flag) is True else 'absence_not_documented'
        elif key == 'renewables' and has_declared_pv_capacity(row['value']):
            reasons[key] = 'conflicting_pv_capacity'
    def actual_system(group, family):
        value = records.get(group, {}).get('value')
        systems = value.get('pipeline_systems') if isinstance(value, dict) else None
        roles = systems.get(family) if isinstance(systems, dict) else None
        return roles.get('actual') if isinstance(roles, dict) else None

    if actual_system('heating','chp') is not None:
        reasons['cogeneration'] = 'electricity_generation_present'
    if actual_system('cooling','cold_storage') is not None:
        reasons['cooling'] = 'cold_storage_present'
    ahu = actual_system('ventilation','ahu')
    if isinstance(ahu, dict):
        units = ahu.get('devices',ahu.get('zones'))
        for unit in units if isinstance(units,list) else ():
            if not isinstance(unit,dict):
                continue
            if unit.get('cooling_coil') is not None:
                reasons.setdefault('cooling','ahu_cooling_coil_present')
            if unit.get('humidifier') is not None or unit.get('dehumidification_reheat_service') is not None:
                reasons.setdefault('humidity','ahu_humidity_equipment_present')
    from .penb_future_fitout import raw_reference
    for service in ('cooling','humidity'):
        if any(isinstance(zone,dict) and raw_reference(zone,service) for zone in _zone_calculation(records).values()):
            reasons.setdefault(service,'assessed_future_fitout_service')
    return reasons


def monthly_unsupported_systems(doc):
    """List source-declared technologies without a monthly implementation."""
    records = input_map(doc)
    water = records.get('dhw', {}).get('value') or {}
    unsupported = [key for key in ('stratified_dhw_store', 'combined_stratified_store', 'dhw_distribution')
                   if (water.get('calculation') or {}).get(key) is not None]
    bridges = records.get('bridges', {}).get('value') or {}
    if (bridges.get('calculation') or {}).get('coupled_thermal_bridges') is not None:
        unsupported.append('coupled_thermal_bridges')
    heating = records.get('heating', {}).get('value') or {}
    hourly_emission = heating.get('calculation') or {}
    unsupported.extend(key for key in ('heating_emission', 'heating_emissions_by_zone')
                       if hourly_emission.get(key) is not None)
    if hourly_emission.get('heating_circuits'):
        unsupported.append('heating_circuits')
    shared = hourly_emission.get('shared_heating_dhw_supply')
    if isinstance(shared, dict) and isinstance(shared.get('sources'), list):
        unsupported.extend(key for key in ('alternating_heat_pump','simultaneous_heat_pump') if any(
            isinstance(source, dict) and source.get(key) for source in shared['sources']))
    for group, keys in (
        ('ventilation', ('ahu', 'supply_ducts')),
        ('heating', ('chp', 'local_generation', 'local_generation_network')),
        ('cooling', ('cold_storage',)),
    ):
        value = records.get(group, {}).get('value') or {}
        systems = value.get('pipeline_systems') or {}
        unsupported.extend(key for key in keys if systems.get(key))

    renewable = records.get('renewables', {}).get('value') or {}
    if renewable.get('solar_thermal') is not None:
        unsupported.append('solar_thermal')
    elif renewable.get('installed') is True and renewable.get('produces_electricity') is False:
        unsupported.append('non_electric_renewables')
    from .penb_future_fitout import FutureFitout

    for zone in _zone_calculation(records).values():
        if not isinstance(zone, dict) or zone.get('future_fitout') is None:
            continue
        try:
            fitout = FutureFitout.model_validate(zone['future_fitout'])
        except ValueError:
            unsupported.append('future_fitout')
            break
        heating = fitout.reference_for('heating')
        if fitout.services.keys() & {'cooling', 'humidity'} or (heating is not None and (
                heating.separate_ahu_terminal_basis or heating.shared_ahu_heating_basis or heating.local_supplemental_heating)):
            unsupported.append('future_fitout')
            break
    return unsupported


def required_timestep(doc):
    return 'hourly' if hourly_timestep_reasons(doc) else 'monthly_or_hourly'


def candidates(doc):
    """Existing facts are suggestions, never silently promoted to normative inputs."""
    result=[];facts={**(doc.intake or {}).get('facts',{}),**(doc.brief or {}).get('facts',{})}
    for key, field in [('identity','address'),('opaque','wall_description'),('opaque','roof_description'),('openings','window_description'),('openings','door_description'),('heating','heating_description'),('ventilation','ventilation_description'),('dhw','hot_water_description'),('renewables','pv_description')]:
        if facts.get(field):result.append(dict(key=key,value=facts[field],source='Uložený slovní popis: '+field,accepted=False))
    for key, raw in (doc.brief or {}).get('parameter_sources',{}).items():
        if raw.get('basis')=='user' and key in ['wall_u','roof_u','floor_u','window_u','door_u','shgc']:
            result.append(dict(key='openings' if key in ['window_u','door_u','shgc'] else 'opaque',value={key:getattr(doc.settings,key)},source=raw,accepted=False))
    return result


def state(doc,*,include_question_lifecycle=True):
    from .geometry import validate
    validation=validate(doc);records=input_map(doc);cfg=doc.penb or {};sig=signature(doc)
    current_records=current_inputs(doc)
    rows=[]
    issues_by_key={key:structural_issues(doc,only_key=key,records=current_records) for key in INDEX}
    for key,label,group,consequence,question,expected in INPUTS:
        row=records.get(key)
        # The meaning of every record is explicitly declared; it is not external certification.
        current_input=key in current_records
        accepted=bool(row and current_input and row['status'] in ACCEPTED)
        if row and row['status']=='not_applicable' and key in ['openings','alternatives']:
            accepted=current_input
        accepted=accepted and not issues_by_key[key]
        rows.append(dict(key=key,label=label,group=group,consequence=consequence,question=question,
            expected_value=expected,record=row,current=current_input,declared_complete=accepted,
            structural_issues=issues_by_key[key],availability=row['availability'] if row else 'unknown',
            status='stale' if row and not current_input else row['status'] if row else 'unknown'))
    missing=[r for r in rows if not r['declared_complete']]
    invalid=[issue for key in INDEX for issue in issues_by_key[key]]
    blockers=[dict(code='input.'+r['key'],label=r['label'],detail=r['consequence'],next_action=(r['record'] or {}).get('next_action') or r['question']) for r in missing]
    closure=None
    validation_errors=validation['errors']
    if (value(doc,'boundaries') or {}).get('imported_gbxml_transfer') and any(e['code']=='gbxml_geometry_draft' for e in validation_errors):
        from .penb_exchange import geometry_exchange
        closure=geometry_exchange(doc)['audit']
        if closure.get('schema_valid') and closure.get('enclosure',{}).get('closed'):
            validation_errors=[e for e in validation_errors if e['code']!='gbxml_geometry_draft']
    if validation_errors:
        blockers.insert(0,dict(code='geometry.invalid',label='Geometrie není připravená',detail='; '.join(x['message'] for x in validation_errors[:5]),next_action='Opravit doloženou geometrii a tepelné hranice stávajícími nástroji.'))
    blockers.extend(dict(code='input.structure',label='Neplatné zadání',detail=x,next_action='Opravit strukturovaný vstup.') for x in invalid)
    if (doc.reconstruction or {}).get('public_source_review'):
        from .public_sources import state as coverage_state
        coverage=coverage_state(doc)
        if coverage['known_gaps']:
            blockers.append(dict(code='geometry.known_gaps',label='Známé mezery podkladů',detail='; '.join(coverage['known_gaps']),next_action='Vyřešit ohlášené chybějící výplně a aktualizovat přiřazení zdrojů; nepřepsat je přepínačem úplnosti.'))
    closed=None
    if not blockers:
        from .penb_exchange import geometry_exchange
        closure=closure or geometry_exchange(doc)['audit']
        closed=bool(closure.get('enclosure',{}).get('closed'))
        if not closed:
            blockers.append(dict(code='geometry.enclosure',label='Tepelná síť není uzavřená',detail='; '.join(closure.get('errors',[])),next_action='Opravit skutečnou analytickou geometrii, znovu ověřit rozměry a vstupy.'))
    receipt=cfg.get('calculation')
    calculation_current=bool(receipt and receipt.get('input_sha256')==sig)
    questions=[dict(id=r['key'],question=('Je potřeba opravit tento rozpor v podkladech: '+'; '.join(r['structural_issues'])) if r['structural_issues'] else r['question'],consequence=r['consequence'],tools=['read_evidence','record_penb_inputs']) for r in missing if r['availability']!='unavailable'][:3]
    current=False
    if receipt:
        try:
            hashes=verify_calculation(doc, Calculation.model_validate(receipt['declaration']),check_files=False)
            current=calculation_current and hashes==receipt.get('source_hashes')
        except (ValueError,KeyError):pass
    complete=not blockers
    status='calculation_received' if current else 'calculation_stale' if receipt else 'ready_for_calculation' if complete else 'needs_inputs'
    hourly_reasons=hourly_timestep_reasons(doc)
    result=dict(project_id=doc.id,revision=doc.revision,version=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,methodology=METHOD,research_date=RESEARCH_DATE,
        enabled=cfg.get('goal_enabled',False),engine=cfg.get('engine','custom'),status=status,
        input_sha256=sig,groups=GROUPS,inputs=rows,declared_inputs_complete=complete,
        ready_for_calculation=complete,calculation_current=current,can_issue=False,
        blockers=blockers,questions=questions,candidates=candidates(doc),
        required_timestep='hourly' if hourly_reasons else 'monthly_or_hourly',hourly_timestep_reasons=hourly_reasons,
        monthly_unsupported_systems=monthly_unsupported_systems(doc),
        geometry=dict(valid=not validation_errors,closed=closed,zone_count=validation['rooms'],internal_floor_area_m2=validation['area_m2'],volume_m3=validation['volume_m3'],energy_reference_area_not_derived=True),
        calculation=receipt if receipt else None,
        engine_capability=dict(automated_normative_calculation=False,partial_normative_calculation=True,energyplus_used=False,
            implemented=['input_review','readiness','evidence_package','geometry_exchange','external_result_receipt','iso52016_monthly_continuous_zone','iso52016_hourly_outdoor_zone','czech_reference_components','reference_tests','compliance_register'],
            missing='Samostatný pracovní průchod výše převádí skutečný uzavřený model, MPO klima a profily do vícezónového výpočtu, souhrnných TZB/OZE, pracovní reference, citlivosti a nepodepsaného PDF. Neověřená zůstává úplná normová shoda, aktuální národní volby, prostorová zemina, podrobné soustavy, latentní bilance a závazný výstup ENEX.'),
        compliance=penb_compliance.register(),
        sources=SOURCES,meaning='Připravenost vyjadřuje kontrolu deklarovaných vstupů, nikoli schválení specialistou. Zde nevzniká právně vydaný PENB.',
        next_action='Získat skutečný normový výpočet pro tento otisk a odborné převzetí specialistou.' if complete else 'Agent nejdříve využije podklady a kandidáty; potom položí nejvýše tři konkrétní otázky. Nedostupné údaje řeší doloženou náhradní metodou, nikoli smyšlenou hodnotou.')
    if include_question_lifecycle:
        from . import penb_workflow
        workflow=penb_workflow.report(doc,intake=result)
        result['questions']=workflow['questions']
        result['question_lifecycle']=workflow['question_lifecycle']
    return result


def preview(doc):
    result=state(doc)
    stable={k:result[k] for k in ['input_sha256','methodology','engine','ready_for_calculation','required_timestep','blockers']}
    return {**result,'preview_sha256':digest(stable)}


def steps(doc):
    enabled=(doc.penb or {}).get('goal_enabled',False)
    return [dict(id='penb',status='needs_review' if enabled else 'available',required=enabled,
        tools=['get_penb_requirements','get_penb_assessment','record_penb_inputs','preview_penb_package','prepare_penb_package','record_penb_calculation'],
        reason='Samostatná cesta k PENB: normové vstupy → skutečný výpočet hodnocené/referenční budovy → odborné převzetí, podpis a evidence. Provozní Ideal Loads není PENB.')]


class Indicator(Model):
    actual: float = Field(ge=0)
    reference: float = Field(gt=0)


class PrimaryIndicator(Model):
    # Exported renewable energy can make the balance negative. Never clip it
    # merely to fit a display range; the selected normative engine owns it.
    actual: float
    reference: float = Field(gt=0)


class Calculation(Model):
    revision: int
    input_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    engine: Literal['deksoft','energie']
    engine_version: str = Field(min_length=3,max_length=100)
    methodology: Literal['CZ-264-2020-222-2024']
    timestep: Literal['hourly','monthly']
    scope: Literal['whole_building']
    reference_area_m2: float = Field(gt=0,le=1e8)
    delivered_kwh_m2a: Indicator
    nonrenewable_primary_kwh_m2a: PrimaryIndicator
    mean_u_w_m2k: Indicator
    monthly_delivered_kwh: list[float] = Field(min_length=12,max_length=12)
    protocol_asset_id: str
    native_input_asset_id: str
    result_asset_id: str
    energy_carriers: dict[str,float]
    uses: dict[str,float]
    author_note: str = Field(min_length=10,max_length=6000)
    # No signature or ENEX is fabricated by this declaration.

    @model_validator(mode='after')
    def finite_energy(self):
        vals=[*self.monthly_delivered_kwh,*self.energy_carriers.values(),*self.uses.values()]
        if any(not math.isfinite(x) or x<0 for x in vals):raise ValueError('Bilance musí obsahovat nezáporné konečné hodnoty.')
        if not self.energy_carriers or set(self.uses)!=set(['heating','cooling','ventilation','humidity','dhw','lighting']):
            raise ValueError('Doložte energonositele a všech šest dílčích účelů; neinstalovaný systém má výslovnou nulu.')
        target=self.delivered_kwh_m2a.actual*self.reference_area_m2
        for total in [sum(self.monthly_delivered_kwh),sum(self.energy_carriers.values()),sum(self.uses.values())]:
            if abs(total-target)>max(1.0,target*.005):raise ValueError('Roční, měsíční, účelová a energonositelová bilance dodané energie nesouhlasí v toleranci 0,5 % nebo 1 kWh.')
        return self


def verify_calculation(doc, body, *, check_files=True):
    if body.input_sha256!=signature(doc):raise ValueError('Výpočet nepatří aktuálnímu otisku modelu a normových vstupů.')
    if body.engine!=(doc.penb or {}).get('engine','deksoft'):raise ValueError('Výpočet pochází z jiného než zvoleného programu.')
    # Check readiness without recursively reading the receipt.
    draft=doc.model_copy(deep=True);draft.penb=copy.deepcopy(doc.penb or {});draft.penb.pop('calculation',None)
    assessment=state(draft)
    if not assessment['ready_for_calculation']:raise ValueError('Normové vstupy dosud nejsou připravené.')
    area=value(doc,'reference_area')['value_m2']
    if abs(body.reference_area_m2-area)>max(.01,area*1e-5):raise ValueError('Výpočet používá jinou energeticky vztažnou plochu.')
    if required_timestep(doc)=='hourly' and body.timestep!='hourly':raise ValueError('Tento objekt vyžaduje hodinový výpočet.')
    assets={e['id']:e for e in doc.evidence if not e.get('generated')}
    ids=[body.protocol_asset_id,body.native_input_asset_id,body.result_asset_id]
    if len(set(ids))!=3 or any(a not in assets for a in ids):raise ValueError('Doložte tři skutečné soubory: protokol PDF, nativní vstup a výsledková data.')
    if any(assets[aid].get('penb_role')!=role for aid,role in zip(ids,['protocol','native_input','result'])):
        raise ValueError('Soubory musí být vložené pro příslušné role PENB; fotografie ani provozní výsledky nejsou nativní zadání programu.')
    if Path(assets[body.protocol_asset_id]['filename']).suffix.lower()!='.pdf':raise ValueError('Výpočtový protokol musí být doložený PDF soubor.')
    if check_files:
        for aid in ids:
            asset=assets[aid];base=(store.DATA/'evidence'/doc.id/aid).resolve();path=(base/asset['filename']).resolve()
            if not path.is_relative_to(base) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=asset['sha256']:
                raise ValueError('Výpočtový soubor chybí nebo nesouhlasí jeho otisk: '+aid)
            if aid==body.protocol_asset_id and not path.read_bytes().startswith(b'%PDF-'):
                raise ValueError('Protokol nemá formát PDF.')
    return {a:assets[a]['sha256'] for a in ids}


def record_calculation(doc,body):
    hashes=verify_calculation(doc,body)
    draft=doc.model_copy(deep=True);draft.penb=copy.deepcopy(doc.penb or {})
    draft.penb['calculation']=dict(input_sha256=body.input_sha256,declaration=body.model_dump(mode='json'),source_hashes=hashes,created=store.now(),
        provenance='Agentem nebo uživatelem přepsané výsledky doložených souborů; původce, podpis a ENEX zde nejsou nezávisle ověřené.',can_issue=False)
    return draft


def report_html(doc,assessment):
    e=lambda x:html.escape(str(x),quote=True)
    groups=''.join('<tr><td>'+e(r['label'])+'</td><td>'+e(r['status'])+'</td><td>'+e((r['record'] or {}).get('value','Nezjištěno'))+'</td><td>'+e((r['record'] or {}).get('next_action') or r['question'])+'</td></tr>' for r in assessment['inputs'])
    sources=''.join('<li><a href="'+e(s['url'])+'">'+e(s['title'])+'</a></li>' for s in SOURCES)
    return '<!doctype html><html lang="cs"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>Příprava PENB</title><style>body{font:15px/1.5 sans-serif;max-width:1100px;margin:40px auto;color:#17353a}table{border-collapse:collapse;width:100%}td,th{padding:10px;border:1px solid #ccd9d9;text-align:left;vertical-align:top}h1{color:#16796f}@media print{body{margin:0;font-size:10pt}tr{break-inside:avoid}}</style><h1>'+e(doc.name)+' - příprava PENB</h1><p><b>PRACOVNÍ PODKLAD. NEJDE O VYDANÝ PENB.</b></p><p>Revize '+e(doc.revision)+'; metodika '+METHOD+'; vstupní otisk '+assessment['input_sha256']+'</p><p>'+e(assessment['next_action'])+'</p><table><thead><tr><th>Oblast</th><th>Stav</th><th>Zjištění</th><th>Další krok</th></tr></thead><tbody>'+groups+'</tbody></table><h2>Výpočtová cesta</h2><p>'+e(assessment['engine_capability']['missing'])+'</p><h2>Metodické zdroje</h2><ul>'+sources+'</ul></html>'


def package(doc,preview_sha256):
    inspected=preview(doc)
    if inspected['preview_sha256']!=preview_sha256:raise ValueError('Náhled PENB se změnil; načtěte nový náhled.')
    export_id='r'+str(doc.revision)+'-'+inspected['input_sha256'][:16]
    folder=store.DATA/'penb'/doc.id/export_id;folder.mkdir(parents=True,exist_ok=True)
    def write(name,body):
        (folder/name).write_text(json.dumps(body,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    write('assessment.json',inspected);write('requirements.json',requirements());write('input.json',dict(methodology=METHOD,input_sha256=signature(doc),penb_inputs=(doc.penb or {}).get('inputs',[]),physical_model=physical(doc)))
    (folder/'review.html').write_text(report_html(doc,inspected))
    from .penb_exchange import geometry_exchange
    exchange=geometry_exchange(doc)
    write('geometry-audit.json',exchange['audit'])
    if exchange['xml']:(folder/'geometry.gbxml').write_text(exchange['xml'])
    used={r['asset_id'] for row in (doc.penb or {}).get('inputs',[]) for r in row.get('source_refs',[])}
    if (doc.penb or {}).get('calculation'):used.update(doc.penb['calculation']['source_hashes'])
    # Keep original geometry/photo/document provenance even before normative
    # declarations are complete. Unrelated result uploads are not swept in.
    assets={e['id']:e for e in doc.evidence}
    def collect(raw):
        if isinstance(raw,str) and raw in assets:used.add(raw)
        elif isinstance(raw,list):
            for item in raw:collect(item)
        elif isinstance(raw,dict):
            for key,item in raw.items():collect(key);collect(item)
    collect(physical(doc))
    todo=list(used)
    while todo:
        for aid in assets.get(todo.pop(),{}).get('source_ids',[]):
            if aid not in used:used.add(aid);todo.append(aid)
    sources={e['id']:e for e in doc.evidence if e['id'] in used and not e.get('generated')}
    originals={}
    for aid,asset in sources.items():
        base=(store.DATA/'evidence'/doc.id/aid).resolve();path=(base/asset['filename']).resolve()
        if not path.is_relative_to(base) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=asset['sha256']:
            raise ValueError('Originál PENB chybí nebo se změnil: '+aid)
        originals['sources/'+aid+'/'+path.name.replace('\\','_')]=path
    local=['assessment.json','requirements.json','input.json','review.html','geometry-audit.json']+(['geometry.gbxml'] if exchange['xml'] else [])
    # Content-derived files avoid accidentally retaining a previous successful geometry export.
    files={name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in local}
    files.update({name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in originals.items()})
    write('manifest.json',dict(version=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,runtime=RUNTIME,methodology=METHOD,project_id=doc.id,revision=doc.revision,input_sha256=signature(doc),files=files,issued_penb=False,
        geometry_exchange=exchange['audit'],disclaimer='Samostatný balíček zadání, nikoli nativní zadání všech TZB, ENEX XML nebo vydaný PENB.'))
    with zipfile.ZipFile(folder/'bundle.zip','w',zipfile.ZIP_DEFLATED) as z:
        for name in [*local,'manifest.json']:z.write(folder/name,name)
        for name,path in originals.items():z.write(path,name)
    return dict(project_id=doc.id,revision=doc.revision,input_sha256=signature(doc),export_id=export_id,ready_for_calculation=inspected['ready_for_calculation'],issued_penb=False,
        url=f'/api/projects/{doc.id}/penb/files/{export_id}/bundle.zip',review_url=f'/api/projects/{doc.id}/penb/files/{export_id}/review.html',geometry=exchange['audit'])
