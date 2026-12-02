"""Owner-entered device/nameplate data, separate from accepted PENB operands."""
import hashlib
from math import isfinite
from pydantic import Field, StrictStr, StrictInt, StrictFloat
from .models import Model

GROUPS={'heating','dhw','ventilation','cooling','humidity','lighting','renewables'}
UNKNOWN_NUMBERS={'-','–','—','?','n/a','neuvedeno','nezjištěno','nevím','není určeno','není zjištěno'}
def unknown_number(value):return isinstance(value,str) and value.strip().casefold() in UNKNOWN_NUMBERS

class Device(Model):
    id: str = Field(min_length=1,max_length=80,pattern=r'^[a-zA-Z0-9_-]+$')
    values: dict[str,StrictStr|StrictInt|StrictFloat] = Field(max_length=35)

class Selection(Model):
    equipment: list[Device] = Field(min_length=1,max_length=50)

def text(id,label,limit=200,**extra):return dict(id=id,label=label,type='text',max_length=limit,**extra)
def number(id,label,unit,min=0,max=1000000,integer=False):return dict(id=id,label=label,type='number',unit=unit,min=min,max=max,integer=integer)
def choice(id,label,items):return dict(id=id,label=label,type='choice',options=[dict(id=k,label=v) for k,v in items])

def supported(requirement):return requirement.split('.')[0] in GROUPS

def fields(requirement):
    group=requirement.split('.')[0]
    common=[text('label','Označení a umístění zařízení',required=True),text('manufacturer','Výrobce'),text('model','Typ / model'),
            number('count','Počet shodných zařízení','ks',1,10000,True),text('serves','Zásobované prostory / část budovy',500)]
    heat_kinds=[
        ('district','Dálkové teplo / předávací místo'),('gas_boiler','Plynový kotel'),('heat_pump','Tepelné čerpadlo'),
        ('electric','Elektrický zdroj / ohřívač'),('biomass','Zdroj na biomasu'),('solid_fuel','Kotel na tuhá paliva'),
        ('storage','Zásobník'),('other','Jiné zařízení')]
    kinds={
        'heating':heat_kinds if requirement!='heating.distribution' else [('pump','Oběhové čerpadlo'),('heating_circuit','Otopný okruh / rozvody'),('radiator','Otopná tělesa'),('floor_heating','Podlahové vytápění'),('other','Jiné zařízení')],
        'dhw':heat_kinds if requirement!='dhw.storage' else [('storage','Zásobník'),('pump','Cirkulační čerpadlo'),('dhw_distribution','Rozvody a cirkulace TV'),('other','Jiné zařízení')],
        'ventilation':[('exhaust_fan','Odtahový ventilátor'),('ventilation_unit','Přívodní / odvodní jednotka'),('ventilation_recovery','Větrací jednotka s rekuperací'),('other','Jiné zařízení')],
        'cooling':[('air_conditioner','Klimatizace'),('chiller','Zdroj chlazené vody'),('free_cooling','Volné chlazení'),('other','Jiné zařízení')],
        'humidity':[('humidifier','Zvlhčovač'),('dehumidifier','Odvlhčovač'),('combined','Kombinované zařízení'),('other','Jiné zařízení')],
        'lighting':[('luminaire','Svítidlo / skupina svítidel'),('led_strip','LED pásek'),('emergency_light','Nouzové osvětlení'),('other','Jiné zařízení')],
        'renewables':[('pv_panels','Fotovoltaické panely'),('inverter','Střídač'),('battery','Baterie'),('solar_thermal','Solární tepelné kolektory'),('other','Jiné zařízení')]
    }
    kind={**choice('kind','Druh zařízení',kinds.get(group,[])+[('unknown','Typ zatím není znám')]),'required':True}
    fuel=choice('fuel','Energonositel',[(k,v) for k,v in [('electricity','Elektřina'),('gas','Zemní plyn'),('district','Dodané teplo'),
        ('wood','Dřevo'),('pellets','Pelety'),('coal','Uhlí'),('oil','Topný olej'),('other','Jiný')]])
    power=number('power_kw','Jmenovitý tepelný výkon','kW')
    input_power=number('input_power_kw','Elektrický příkon','kW')
    volume=number('volume_l','Objem zásobníku','l')
    def when(rule,*conditions):return {**rule,'when_any':list(conditions)}
    def types(rule,*values):return when(rule,dict(kind=list(values)))
    yn=lambda id,label:choice(id,label,[('yes','Ano'),('no','Ne'),('unknown','Nevím')])
    thermal=['gas_boiler','heat_pump','electric','biomass','solid_fuel','district','other']
    boilers=['gas_boiler','biomass','solid_fuel']
    if group in ('heating','dhw'):
        extra=[types(fuel,*boilers,'other'),choice('service','Použití zařízení',[('heating','Vytápění'),('dhw','Ohřev vody'),('both','Vytápění a ohřev vody')]),
          types(power,*thermal,'radiator','floor_heating'),types(input_power,'electric','heat_pump'),
          types(choice('boiler_type','Provedení kotle',[('condensing','Kondenzační'),('conventional','Nekondenzační'),('unknown','Nevím')]),*boilers),
          types(number('efficiency_percent','Doložená účinnost kotle','%',0,150),*boilers),
          types(number('cop','Doložené COP','',0,20),'heat_pump'),types(number('scop','Doložené SCOP','',0,20),'heat_pump'),
          types(text('performance_conditions','Podmínky uvedeného COP / SCOP (např. A7/W35)',300),'heat_pump'),
          types(yn('has_storage','Je součástí tohoto zdroje zásobník?'),*thermal),
          when(volume,dict(kind=['storage']),dict(kind=thermal,has_storage=['yes'])),
          when(number('storage_loss_kwh_day','Doložená tepelná ztráta zásobníku','kWh/24 h',0,1000),dict(kind=['storage']),dict(kind=thermal,has_storage=['yes'])),
          types(yn('has_auxiliary','Má zdroj samostatně vykazovanou pomocnou spotřebu elektřiny?'),*thermal),
          when(choice('auxiliary_power_basis','Druh údaje o pomocném příkonu',[('rated','Jmenovitý údaj ze štítku'),('operating_mean','Doložený provozní průměr')]),dict(kind=thermal,has_auxiliary=['yes'])),
          when(number('auxiliary_power_w','Pomocný elektrický příkon čerpadla / ventilátoru / regulace','W'),dict(kind=thermal,has_auxiliary=['yes'])),
          types(number('pump_power_w','Elektrický příkon čerpadla','W'),'pump'),
          types(text('control','Regulace a provozní režim',500),'pump','heating_circuit','radiator','floor_heating','dhw_distribution'),
          types(number('pipe_length_m','Délka rozvodů','m'),'heating_circuit','dhw_distribution'),
          types(text('insulation','Izolace a umístění rozvodů',500),'heating_circuit','dhw_distribution')]
    elif group=='ventilation':
        extra=[types(input_power,'exhaust_fan','ventilation_unit','ventilation_recovery','other'),
               types(number('airflow_m3_h','Jmenovitý průtok vzduchu','m³/h'),'exhaust_fan','ventilation_unit','ventilation_recovery','other'),
               types(number('recovery_percent','Doložená účinnost rekuperace','%',0,100),'ventilation_recovery'),
               text('control','Ovládání a provozní režim',500)]
    elif group=='cooling':
        extra=[types(number('cooling_kw','Jmenovitý chladicí výkon','kW'),'air_conditioner','chiller','other'),
               types(input_power,'air_conditioner','chiller','free_cooling','other'),
               types(number('eer','Doložené EER','',0,20),'air_conditioner','chiller'),
               types(text('performance_conditions','Podmínky uvedeného EER',300),'air_conditioner','chiller'),text('control','Ovládání a provozní režim',500)]
    elif group=='renewables':
        extra=[types(number('pv_kwp','Instalovaný výkon FVE','kWp'),'pv_panels'),types(number('inverter_kw','Výkon střídače','kW'),'inverter'),
               types(number('battery_kwh','Kapacita baterie','kWh'),'battery'),types(number('collector_area_m2','Plocha solárních kolektorů','m²'),'solar_thermal')]
    elif group=='lighting':
        extra=[types(number('lighting_power_w','Příkon jednoho svítidla','W'),'luminaire','emergency_light','other'),
               types(number('led_power_w_m','Příkon LED pásku na metr','W/m'),'led_strip'),types(number('led_length_m','Délka LED pásku','m'),'led_strip'),
               text('control','Ovládání a doba provozu',500)]
    else:extra=[types(input_power,'humidifier','dehumidifier','combined','other'),text('control','Ovládání a provozní režim',500)]
    return [common[0],kind,*common[1:],*extra,text('notes','Další relevantní parametry a poznámky',2000)]

def visible_fields(schema,values):
    result=[];active={}
    for rule in schema:
        if rule.get('when_any') and not any(all(active.get(key) in allowed for key,allowed in condition.items()) for condition in rule['when_any']):continue
        result.append(rule);active[rule['id']]=values.get(rule['id'])
    return result

def manual_fields(requirement,source_fields):
    result=[]
    for field in source_fields:
        if field['dataset']!='source':
            result.append({**field,**({'equipment_fields':fields(requirement)} if field['dataset']=='equipment' else {})});continue
        result.append({**field,'manual_available':True,'equipment_source':True,
            'manual_hint':'Přepište známé údaje ze štítku nebo dokumentace. Prázdná pole zůstanou nezjištěná; uveďte jednotky a podmínky v poznámce. Každý odlišný zdroj přidejte zvlášť.'})
        name='manual_'+hashlib.sha256(field['id'].encode()).hexdigest()[:12]+'_equipment'
        if any(f['id']==name for f in source_fields):raise ValueError('Duplicitní ID zařízení.')
        result.append(dict(id=name,label='Parametry zařízení',dataset='equipment',when=[field['id'],'@manual'],manual_input=True,equipment_fields=fields(requirement)))
    return result

def chosen(selection,field,*,allow_partial=False):
    devices=[];ids=set()
    for device in selection.equipment:
        schema={f['id']:f for f in visible_fields(field['equipment_fields'],device.values)}
        if device.id in ids:raise ValueError('Duplicitní zařízení.')
        ids.add(device.id)
        if set(device.values)-schema.keys():raise ValueError('Parametr nepatří do tohoto formuláře zařízení.')
        parameters={};unknown_inputs={}
        for key,rule in schema.items():
            value=device.values.get(key)
            if value is None or value=='':
                if rule.get('required') and not allow_partial:raise ValueError('Vyplňte označení a umístění zařízení.')
                continue
            if rule['type']=='text':
                if not isinstance(value,str) or not value.strip() or len(value)>rule['max_length']:raise ValueError('Neplatný textový údaj zařízení.')
                parameters[key]=dict(value=value.strip(),label=rule['label'])
            elif rule['type']=='choice':
                option=next((o for o in rule['options'] if o['id']==value),None)
                if option is None:raise ValueError('Vyberte platný druh nebo energonositel zařízení.')
                parameters[key]=dict(value=value,label=rule['label'],choice_label=option['label'])
            else:
                if unknown_number(value):
                    unknown_inputs[key]=dict(input=value,label=rule['label'],unit=rule['unit']);continue
                if type(value) not in (int,float) or not isfinite(value) or not rule['min']<=value<=rule['max'] or rule['integer'] and value!=int(value):
                    raise ValueError('Parametr zařízení je mimo uvedený rozsah nebo nemá číselnou hodnotu.')
                parameters[key]=dict(value=value,label=rule['label'],unit=rule['unit'])
        devices.append(dict(id=device.id,parameters=parameters,missing_fields=[key for key in schema if key not in parameters],
                            **({'unknown_inputs':unknown_inputs} if unknown_inputs else {})))
    return dict(field_id=field['id'],label=field['label'],dataset='equipment',mode='equipment',basis='user_entry',devices=devices)
