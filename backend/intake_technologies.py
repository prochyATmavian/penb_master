"""Attributed first-step technology inventory; never an expert acceptance."""
import copy,hashlib,json
from datetime import date,datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from uuid import uuid4
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from . import store,source_data,intake_audit

CATALOG=[
 dict(id='heating',label='Vytápění',condition='heating',group='heating',kinds=[('gas_boiler','Plynový kotel'),('heat_pump','Tepelné čerpadlo'),('district','Dodávané teplo / předávací stanice'),('electric','Elektrické vytápění'),('biomass','Biomasa'),('solid_fuel','Tuhá paliva'),('other','Jiný zdroj')]),
 dict(id='dhw',label='Příprava teplé vody',condition='dhw',group='dhw',kinds=[('shared_heating','Společný zdroj s vytápěním'),('electric','Elektrický ohřívač'),('gas_boiler','Plynový ohřívač'),('heat_pump','Tepelné čerpadlo'),('district','Dodávané teplo'),('storage','Zásobník'),('other','Jiné')]),
 dict(id='ventilation',label='Nucené větrání / vzduchotechnika',condition='mechanical',group='ventilation',kinds=[('exhaust_fan','Místní odtahové ventilátory'),('ventilation_unit','Přívodní / odvodní jednotky'),('ventilation_recovery','Rekuperace'),('other','Jiné')]),
 dict(id='cooling',label='Chlazení a klimatizace',condition='cooling',group='cooling',kinds=[('air_conditioner','Klimatizace'),('chiller','Chlazená voda'),('free_cooling','Volné chlazení'),('other','Jiné')]),
 dict(id='humidity',label='Zvlhčování / odvlhčování',condition='humidity',group='humidity',kinds=[('humidifier','Zvlhčování'),('dehumidifier','Odvlhčování'),('combined','Obě funkce'),('other','Jiné')]),
 dict(id='lighting',label='Pevné osvětlení společných a nebytových prostor',condition=None,group='lighting',kinds=[('luminaire','Svítidla'),('led_strip','LED pásky'),('emergency_light','Nouzové osvětlení'),('other','Jiné')]),
 dict(id='pv',label='Fotovoltaika',condition='pv',group='renewables',kinds=[('pv_panels','Panely'),('inverter','Střídače'),('battery','Baterie')]),
 dict(id='solar',label='Solární tepelné kolektory',condition='solar',group='renewables',kinds=[('solar_thermal','Solární tepelné kolektory')]),
]
INDEX={item['id']:item for item in CATALOG}
SCHEMA_HASH=source_data.digest(CATALOG)

class Response(Model):
    presence: Literal['yes','no','unknown']|None=None
    kinds:list[str]=Field(default_factory=list,max_length=10)
    scope:str=Field(default='',max_length=500)
    notes:str=Field(default='',max_length=2000)
    @model_validator(mode='after')
    def scoped(self):
        if self.presence!='yes' and (self.kinds or self.scope.strip()):raise ValueError('Druhy a obsluhované části vyplňte jen u přítomné technologie.')
        if len(set(self.kinds))!=len(self.kinds):raise ValueError('Duplicitní druh technologie.')
        return self

class Inventory(Model):
    respondent_name:str=Field(default='',max_length=200)
    respondent_role:Literal['','specialist','manager','owner','other']=''
    observed_on:date|None=None
    assessment_state:Literal['unknown','existing','proposed']='unknown'
    building_use:str=Field(default='',max_length=500)
    operation:str=Field(default='',max_length=1000)
    responses:dict[str,Response]=Field(default_factory=dict,max_length=len(CATALOG))
    @model_validator(mode='after')
    def allowed(self):
        if set(self.responses)-INDEX.keys():raise ValueError('Neznámá kategorie technologií.')
        for key,response in self.responses.items():
            if not set(response.kinds)<={k for k,_ in INDEX[key]['kinds']}:raise ValueError('Druh zařízení nepatří do této kategorie.')
        if self.observed_on and self.observed_on>datetime.now(ZoneInfo('Europe/Prague')).date():raise ValueError('Datum zjištění nesmí ležet v budoucnosti.')
        return self

class Record(Inventory):
    revision:int
    schema_sha256:str

def stored(doc):return copy.deepcopy((doc.intake_flow or {}).get('technology_inventory') or {})

def reported_presence(doc):
    data=stored(doc)
    if data.get('assessment_state','unknown') not in ('unknown',source_data.model_state(doc)):return {}
    return {INDEX[key]['condition']:{**value,'created':data.get('created'),'asset_id':data.get('asset_id')}
            for key,value in data.get('responses',{}).items() if key in INDEX and INDEX[key]['condition'] and value.get('presence') is not None}

def state(doc):
    data=stored(doc);responses=copy.deepcopy(data.get('responses',{}));origins={}
    answers=((doc.intake_flow or {}).get('questionnaire') or {}).get('answers',{})
    for item in CATALOG:
        key=item['id'];answer=answers.get('gate-'+str(item['condition']),{})
        if key not in responses and (type(answer.get('value')) is bool or 'value' in answer and answer['value'] is None):
            responses[key]=dict(presence='yes' if answer['value'] is True else 'no' if answer['value'] is False else 'unknown',kinds=[],scope='',notes='')
            origins[key]='Dřívější odpověď zadavatele'
        responses.setdefault(key,dict(presence=None,kinds=[],scope='',notes=''))
    value=Inventory.model_validate({**{k:v for k,v in data.items() if k in Inventory.model_fields},'responses':responses}).model_dump(mode='json')
    return dict(project_id=doc.id,project_name=doc.name,revision=doc.revision,schema_sha256=SCHEMA_HASH,categories=CATALOG,
                value=value,origins=origins,saved=bool(data),completed=sum(r['presence'] is not None for r in responses.values()),total=len(CATALOG))

def record(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: obnovte přehled technologií.')
    if body.schema_sha256!=SCHEMA_HASH:raise ValueError('Formulář technologií se změnil. Obnovte jej.')
    value=Inventory.model_validate(body.model_dump(exclude={'revision','schema_sha256'})).model_dump(mode='json')
    value['responses']={key:r for key,r in value['responses'].items() if r['presence'] is not None}
    if not value['responses'] and not value['building_use'].strip() and not value['operation'].strip():raise ValueError('Vyplňte alespoň jednu informaci o budově nebo technologii.')
    old=stored(doc);out=doc.model_copy(deep=True);created=store.now();asset_id=uuid4().hex
    groups={INDEX[key]['group'] for key in value['responses']}
    requirements=sorted(row['id'] for row in intake_audit.coverage.CATALOG if row['group'] in groups or row['id']=='identity.scope')
    payload=dict(**value,created=created,basis='human_report',asset_id=asset_id)
    raw=('Přehled technologií budovy – sdělení specialisty / správce / vlastníka.\n'
         'yes = alespoň v části hodnocené budovy; no = výslovně nikde v hodnocené budově; unknown = nezjištěno.\n'
         'Nejde o odborné přijetí výpočtových vstupů. Stav a datum, rozsah i rozpory proti dokumentaci musí být posouzeny.\n'+json.dumps(payload,ensure_ascii=False,indent=2)+'\n').encode()
    folder=store.DATA/'evidence'/doc.id/asset_id;folder.mkdir(parents=True)
    filename='inventar-technologii-'+asset_id[:8]+'.txt';(folder/filename).write_bytes(raw)
    intake_audit.preserve_review_scopes(doc,out)
    out.evidence.append(dict(id=asset_id,filename=filename,kind='document',pages=1,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),created=created,
        owner_questionnaire=True,technology_inventory=True,owner_requirement_ids=requirements))
    from . import intake_questions as q
    ledger=q.ledger(doc);form=q.state(doc)
    if form['available']:
        ledger.update(external_sha256=form['external_sha256'],model_state=source_data.model_state(doc),
            questions=[{**q.question_data(item),'instruction':item['instruction'],'references':item['references']} for item in form['questions']],
            conditions=[g['condition'] for g in form['gates']])
    ledger.setdefault('asset_ids',[]).append(asset_id)
    history=old.pop('history',[])
    if old:history.append(old)
    out.intake_flow={**(out.intake_flow or {}),'technology_inventory':dict(**payload,history=history),'questionnaire':ledger}
    return out

def offline_html(doc):
    # Data are JSON escaped for a script context; user strings are rendered only with textContent/value.
    data=json.dumps(state(doc),ensure_ascii=False).replace('<','\\u003c')
    template=(Path(__file__).resolve().parents[1]/'web/technology-questionnaire.html').read_text()
    return template.replace('/*REBUILD_DATA*/null',data)
