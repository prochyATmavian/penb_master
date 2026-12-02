"""Local, evidence-led energy investigation. No implicit calibration or control."""
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import statistics
import zipfile
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

from pydantic import Field, model_validator
from . import store
from .models import Model

UTC = timezone.utc
CET = timezone(timedelta(hours=1))  # Existing EnergyPlus annual run disables DST.
MAX_BYTES = 25 * 1024 * 1024
MAX_ROWS = 100000
METRICS = {
    'heat': 'Teplo do vytápění', 'gas_total': 'Plyn celkem', 'gas_heating': 'Plyn pouze na vytápění',
    'electricity_total': 'Elektřina celkem', 'electricity_heating': 'Elektřina na vytápění',
    'dhw': 'Energie TUV', 'pv': 'Výroba FVE', 'temperature_indoor': 'Teplota místnosti',
    'temperature_outdoor': 'Venkovní teplota', 'setpoint': 'Požadovaná teplota',
    'heating_on': 'Aktivní topný okruh', 'window_open': 'Otevřené okno',
    'occupancy': 'Přítomnost osob', 'tank_temperature': 'Teplota zásobníku', 'battery_soc': 'Stav baterie',
}
ENERGY = set(list(METRICS)[:7])
HYPOTHESES = {'data_quality', 'reference', 'meter_boundary', 'model_gap', 'verification', 'weather', 'comfort', 'schedule',
              'window_heating', 'dhw', 'hydraulics', 'envelope', 'devices'}


class Channel(Model):
    column: str = Field(min_length=1, max_length=200)
    metric: str
    name: str = Field(default='', max_length=200)
    scope: str = Field(default='building', min_length=1, max_length=150)
    unit: Literal['kWh', 'Wh', 'MWh', 'kW', 'W', 'm3', 'C', '%', 'bool', 'persons'] = 'kWh'
    mode: Literal['interval', 'counter', 'power', 'state'] = 'interval'
    filter_column: str | None = None
    filter_value: str | None = None

    @model_validator(mode='after')
    def valid(self):
        if self.metric not in METRICS: raise ValueError('Neznámá veličina měření.')
        if self.metric in ENERGY:
            if self.unit not in {'kWh', 'Wh', 'MWh', 'kW', 'W', 'm3'}: raise ValueError('Energie vyžaduje energetickou jednotku, výkon nebo objem plynu.')
            if self.unit == 'm3' and self.metric not in {'gas_total', 'gas_heating'}: raise ValueError('m³ jsou podporovány pouze pro plyn.')
            if self.mode == 'state' or (self.unit in {'W', 'kW'}) != (self.mode == 'power'): raise ValueError('Výkon W/kW musí mít režim power; energie interval nebo counter.')
        else:
            expected = 'C' if self.metric.startswith('temperature_') or self.metric in {'setpoint','tank_temperature'} else '%' if self.metric == 'battery_soc' else 'persons' if self.metric == 'occupancy' else 'bool'
            if self.mode != 'state' or self.unit != expected: raise ValueError(f'Tato veličina vyžaduje režim state a jednotku {expected}.')
        if bool(self.filter_column) != (self.filter_value is not None): raise ValueError('Filtr vyžaduje sloupec i hodnotu.')
        return self


class ImportRequest(Model):
    version: int = Field(ge=0)
    upload_id: str
    timestamp_column: str
    timezone: str = 'Europe/Prague'
    interval_minutes: float = Field(default=60, gt=0, le=527040)
    timestamp_position: Literal['start','end'] = 'end'
    channels: list[Channel] = Field(min_length=1, max_length=40)


class Configuration(Model):
    primary_id: str | None = None
    gas_kwh_m3: float | None = Field(default=None, ge=5, le=15)
    heat_per_input_low: float | None = Field(default=None, gt=0, le=10)
    heat_per_input_high: float | None = Field(default=None, gt=0, le=10)
    conversion_note: str = Field(default='', max_length=2000)
    notes: str = Field(default='', max_length=4000)
    screening_tolerance_percent: float = Field(default=15,ge=1,le=100)

    @model_validator(mode='after')
    def paired(self):
        if (self.heat_per_input_low is None) != (self.heat_per_input_high is None): raise ValueError('Převod na teplo vyžaduje obě meze.')
        if self.heat_per_input_low is not None:
            if self.heat_per_input_low > self.heat_per_input_high: raise ValueError('Dolní mez převodu je větší než horní.')
            if not self.conversion_note.strip(): raise ValueError('U převodu na teplo uveďte původ nebo označený předpoklad.')
        return self


class Decision(Model):
    version: int = Field(ge=0)
    hypothesis_id: str
    status: Literal['open','checking','unavailable','rejected','addressed']
    note: str = Field(min_length=3, max_length=4000)
    intervention_at: str | None = None


def digest(raw): return hashlib.sha256(raw).hexdigest()


def directory(pid):
    store.get(pid)
    # Project identities are database keys, never filesystem paths.
    return store.DATA / 'measurements' / digest(pid.encode())[:32]


def identifier(value):
    if not re.fullmatch(r'[a-f0-9-]{36}', value): raise ValueError('Neplatný identifikátor podkladu.')
    return value


def read_state(pid):
    store.get(pid)
    with store.connect() as c:
        row = c.execute('SELECT document FROM investigations WHERE project_id=?', (pid,)).fetchone()
    return json.loads(row[0]) if row else dict(project_id=pid, version=0, datasets=[], config=Configuration().model_dump(), decisions={}, history=[])


def write_state(state, expected, action):
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row = c.execute('SELECT version FROM investigations WHERE project_id=?', (state['project_id'],)).fetchone()
        if (row[0] if row else 0) != expected: raise ValueError('Konflikt revizí průvodce: obnovte měření a opakujte změnu.')
        state['version'] = expected + 1
        state['history'] = (state['history'] + [dict(at=store.now(), action=action, version=state['version'])])[-1000:]
        c.execute('INSERT OR REPLACE INTO investigations VALUES (?,?,?)', (state['project_id'], state['version'], json.dumps(state, ensure_ascii=False, allow_nan=False)))
    return state


def timestamp(value, tz='Europe/Prague'):
    try:zone = ZoneInfo(tz)
    except ZoneInfoNotFoundError as e:raise ValueError('Neznámá časová zóna; použijte například Europe/Prague.') from e
    if isinstance(value, datetime): d = value
    else:
        s = str(value).strip()
        try: d = datetime.fromisoformat(s.replace('Z','+00:00'))
        except ValueError:
            d = None
            for f in ['%d.%m.%Y %H:%M:%S','%d.%m.%Y %H:%M','%d.%m.%Y']:
                try: d = datetime.strptime(s, f); break
                except ValueError: pass
            if d is None: raise ValueError('Nečitelný čas: použijte ISO 8601 nebo DD.MM.RRRR HH:MM.')
    if d.tzinfo is None:
        a, b = d.replace(tzinfo=zone, fold=0), d.replace(tzinfo=zone, fold=1)
        if a.utcoffset() != b.utcoffset(): raise ValueError('Čas při změně letního času je nejednoznačný nebo neexistuje; uveďte +01:00/+02:00.')
        d = a
    if not 1990 <= d.year <= 2100: raise ValueError('Rok měření musí být 1990–2100.')
    return d.astimezone(UTC).timestamp()


def number(value):
    s = str(value).strip().lower()
    if s in {'on','open','true','zapnuto','otevřeno'}: return 1.
    if s in {'off','closed','false','vypnuto','zavřeno'}: return 0.
    n = float(s.replace('\u00a0','').replace(' ','').replace(',','.'))
    if not math.isfinite(n): raise ValueError('Hodnota není konečné číslo.')
    return n


def table(raw, suffix):
    warnings = []
    if suffix == '.xlsx':
        from openpyxl import load_workbook
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if sum(i.file_size for i in z.infolist()) > 100*1024*1024: raise ValueError('Rozbalený Excel překračuje 100 MB.')
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            try:
                rows = []
                for i, row in enumerate(book.worksheets[0].iter_rows(values_only=True)):
                    if i > MAX_ROWS: raise ValueError('Tabulka překračuje 100 000 řádků.')
                    if len(row) > 100: raise ValueError('Tabulka překračuje 100 sloupců.')
                    rows.append(list(row))
                if len(book.worksheets)>1: warnings.append('Použit první list Excelu; další listy nebyly importovány.')
            finally: book.close()
        except (zipfile.BadZipFile, KeyError) as e: raise ValueError('Nečitelný Excel XLSX.') from e
    else:
        try: text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('cp1250'); warnings.append('Použito kódování Windows-1250.')
        try: dialect = csv.Sniffer().sniff(text[:8192], delimiters=',;\t')
        except csv.Error: dialect = csv.excel
        rows = []
        for i, row in enumerate(csv.reader(io.StringIO(text), dialect)):
            if i > MAX_ROWS: raise ValueError('CSV překračuje 100 000 řádků.')
            if len(row)>100: raise ValueError('CSV překračuje 100 sloupců.')
            if any(str(v).strip() for v in row): rows.append(row)
    if len(rows)<2: raise ValueError('Tabulka musí mít hlavičku a alespoň jeden řádek.')
    headers = [str(h or '').strip() for h in rows[0]]
    while headers and not headers[-1]: headers.pop()
    if not headers or any(not h or len(h)>200 for h in headers) or len(set(headers)) != len(headers): raise ValueError('Sloupce musí mít neprázdné a jedinečné názvy do 200 znaků.')
    result=[]
    for row in rows[1:]:
        if len(row)>len(headers) and any(v is not None and str(v).strip() for v in row[len(headers):]): raise ValueError('Počet hodnot neodpovídá hlavičce.')
        result.append(dict(zip(headers,(row+[None]*len(headers))[:len(headers)])))
    return headers, result, warnings


def upload(pid, filename, raw):
    suffix=Path(filename).suffix.lower()
    if suffix not in {'.csv','.tsv','.xlsx','.pdf'}: raise ValueError('Podporujeme CSV, TSV, XLSX a faktury PDF.')
    if not 0 < len(raw) <= MAX_BYTES: raise ValueError('Soubor musí mít 1 B až 25 MB.')
    uid=str(uuid4()); root=directory(pid)/uid;root.mkdir(parents=True)
    meta=dict(id=uid, filename=Path(filename).name[:200], suffix=suffix, sha256=digest(raw), bytes=len(raw), created=store.now())
    if suffix=='.pdf':
        import fitz
        try:
            pdf=fitz.open(stream=raw,filetype='pdf')
            if pdf.is_encrypted or len(pdf)>100: raise ValueError('PDF musí být odemčené a mít nejvýše 100 stran.')
            pages=[dict(page=i+1,text=page.get_text()[:20000]) for i,page in enumerate(pdf)]
            pdf.close()
        except (RuntimeError, fitz.FileDataError) as e: raise ValueError('Nečitelná faktura PDF.') from e
        candidates=[];periods=[]
        for page in pages:
            date_pattern=r'(\d{1,2}\s*\.\s*\d{1,2}\s*\.\s*\d{4}|\d{4}-\d{2}-\d{2})'
            for m in re.finditer(date_pattern+r'\s*(?:-|–|—|až|do)\s*'+date_pattern,page['text'],re.I):
                try:
                    a=datetime.fromtimestamp(timestamp(re.sub(r'\s+','',m[1])),ZoneInfo('Europe/Prague')).date()
                    b=datetime.fromtimestamp(timestamp(re.sub(r'\s+','',m[2])),ZoneInfo('Europe/Prague')).date()
                except ValueError:continue
                if a<=b and (b-a).days<=366:
                    periods.append(dict(start=a.isoformat(),end_inclusive=b.isoformat(),page=page['page'],context=page['text'][max(0,m.start()-100):m.end()+80]))
            for m in re.finditer(r'(?<![\d.,])([\d][\d \u00a0]*(?:[.,]\d+)?)\s*(MWh|kWh|m³|m3)\b',page['text'],re.I):
                try: value=number(m[1])
                except ValueError: continue
                candidates.append(dict(value=value,unit={'m³':'m3'}.get(m[2],m[2]),page=page['page'],context=page['text'][max(0,m.start()-100):m.end()+100]))
        meta.update(kind='invoice',pages=pages,candidates=candidates[:100],period_candidates=periods[:30],needs_visual_review=not any(p['text'].strip() for p in pages),
                    warnings=['Nalezené částky jsou kandidáti, ne potvrzená spotřeba. Ověřte celkovou spotřebu, období, jednotky a rozsah měřidla.'])
    else:
        headers, rows, warnings=table(raw,suffix)
        safe=lambda v:v.isoformat() if isinstance(v,datetime) else v
        time_column=next((h for h in headers if re.search(r'timestamp|datetime|date|čas|cas',h,re.I)),headers[0])
        times=[]
        for row in rows[:200]:
            try:times.append(timestamp(row.get(time_column)))
            except (ValueError,TypeError,KeyError):pass
        times=sorted(set(times));gaps=[b-a for a,b in zip(times,times[1:])]
        suggested=statistics.median(gaps)/60 if gaps else None
        meta.update(kind='series',columns=headers,row_count=len(rows),preview=[{k:safe(v) for k,v in row.items()} for row in rows[:8]],warnings=warnings,
                    suggested_timestamp_column=time_column,suggested_interval_minutes=suggested if suggested and 0<suggested<=527040 else None)
    (root/('original'+suffix)).write_bytes(raw)
    (root/'upload.json').write_text(json.dumps(meta,ensure_ascii=False,allow_nan=False,default=str))
    return meta


def upload_meta(pid, uid):
    p=directory(pid)/identifier(uid)/'upload.json'
    if not p.is_file(): raise KeyError('Podklad nepatří tomuto projektu nebo neexistuje.')
    return json.loads(p.read_text())


def validate_scope(doc, scope):
    if scope!='building' and scope not in {r.id for r in [*doc.rooms,*(doc.thermal_zones or [])]}: raise ValueError('Vyberte existující místnost/zónu nebo celou budovu.')


def import_series(pid, body):
    state=read_state(pid);meta=upload_meta(pid,body.upload_id)
    if meta['kind']!='series': raise ValueError('Pro PDF použijte potvrzení faktury.')
    if len(state['datasets'])>=100: raise ValueError('Projekt má limit 100 datových sad.')
    doc=store.get(pid)
    for ch in body.channels: validate_scope(doc,ch.scope)
    root=directory(pid)/body.upload_id
    headers,rows,warnings=table((root/('original'+meta['suffix'])).read_bytes(),meta['suffix'])
    if body.timestamp_column not in headers: raise ValueError('Sloupec času nebyl nalezen.')
    channels=[]
    for i,ch in enumerate(body.channels):
        if ch.column not in headers or ch.filter_column and ch.filter_column not in headers: raise ValueError('Sloupec hodnot nebo filtru nebyl nalezen.')
        points=[];missing=0
        for rowno,row in enumerate(rows,2):
            if ch.filter_column and str(row.get(ch.filter_column))!=ch.filter_value: continue
            v=row.get(ch.column)
            if v is None or not str(v).strip() or str(v).lower() in {'unknown','unavailable','none','null'}:
                missing+=1
                if ch.mode=='state' and row.get(body.timestamp_column):points.append([timestamp(row[body.timestamp_column],body.timezone),None])
                continue
            try: t=timestamp(row[body.timestamp_column],body.timezone);n=number(v)
            except (ValueError,TypeError) as e: raise ValueError(f'Řádek {rowno}, {ch.column}: {e}') from e
            if ch.metric in ENERGY and n<0: raise ValueError(f'Řádek {rowno}: záporná energie/výkon vyžaduje oddělit odběr a dodávku.')
            if ch.unit=='bool' and n not in {0,1}: raise ValueError(f'Řádek {rowno}: stav musí být 0/1 nebo on/off.')
            if ch.unit=='C' and not -80<=n<=150 or ch.unit=='%' and not 0<=n<=100 or ch.unit=='persons' and n<0: raise ValueError(f'Řádek {rowno}: hodnota mimo fyzikální rozsah.')
            points.append([t,n])
        points.sort(key=lambda p:p[0])
        if not any(p[1] is not None for p in points): raise ValueError(f'Ve sloupci {ch.column} nejsou použitelné hodnoty.')
        if len({p[0] for p in points})!=len(points): raise ValueError(f'{ch.column}: duplicitní časy; u dlouhého exportu nastavte filtr entity.')
        gaps=[b[0]-a[0] for a,b in zip(points,points[1:])]
        cadence=statistics.median(gaps) if gaps else body.interval_minutes*60
        factor={'Wh':.001,'MWh':1000,'W':.001}.get(ch.unit,1)
        records=[];resets=0;large_gaps=0
        for j,(t,v) in enumerate(points):
            if ch.mode=='state': records.append(dict(t=t,value=v));continue
            if ch.mode=='interval':
                dt=body.interval_minutes*60;start=t if body.timestamp_position=='start' else t-dt
                records.append(dict(start=start,end=start+dt,value=v*factor));continue
            if j==0: continue
            prev,pv=points[j-1];dt=t-prev
            if ch.mode=='counter':
                if v<pv: resets+=1;continue
                value=(v-pv)*factor
            else:
                if dt>max(cadence*3,300): large_gaps+=1;continue
                value=(v+pv)/2*factor*dt/3600
            records.append(dict(start=prev,end=t,value=value))
        if ch.mode!='state' and not records: raise ValueError(f'{ch.column}: k výpočtu chybí alespoň dva platné odečty.')
        if ch.mode!='state' and any(a['end']>b['start']+.001 for a,b in zip(records,records[1:])): raise ValueError(f'{ch.column}: intervaly se překrývají; opravte délku nebo polohu časové značky.')
        channels.append(dict(id=f'{body.upload_id}:{i}',**ch.model_dump(exclude={'name','unit'}),name=ch.name or ch.column,unit='m3' if ch.unit=='m3' else 'kWh' if ch.metric in ENERGY else ch.unit,
            source_unit=ch.unit,records=records,cadence_seconds=cadence,missing=missing,counter_resets=resets,excluded_power_gaps=large_gaps))
    fingerprint=digest(json.dumps(dict(sha=meta['sha256'],mapping=body.model_dump(exclude={'version','upload_id'})),sort_keys=True).encode())
    if any(d['fingerprint']==fingerprint for d in state['datasets']): return state
    if any(d['id']==body.upload_id for d in state['datasets']): raise ValueError('Tento podklad už má potvrzený import. Pro jiné mapování nahrajte novou kopii; staré měření zůstane zachované.')
    data=dict(id=body.upload_id,kind='series',filename=meta['filename'],sha256=meta['sha256'],fingerprint=fingerprint,mapping=body.model_dump(),channels=channels,warnings=warnings,created=store.now())
    (root/'normalized.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False))
    state['datasets'].append({k:v for k,v in data.items() if k!='channels'}|dict(channels=[{k:v for k,v in ch.items() if k!='records'}|dict(points=len(ch['records'])) for ch in channels]))
    return write_state(state,body.version,'Import měření: '+meta['filename'])


def import_invoice(pid, version, uid, start, end, metric, value, unit, note, page=1):
    state=read_state(pid);meta=upload_meta(pid,uid)
    if meta['kind']!='invoice' or metric not in ENERGY or unit not in {'kWh','MWh','m3'}: raise ValueError('Vyberte fakturu, energetickou veličinu a správné jednotky.')
    if not 1<=page<=len(meta['pages']) or not note.strip(): raise ValueError('Potvrzení faktury vyžaduje zdrojovou stranu a poznámku k ověření.')
    a=timestamp(start);b=timestamp(end)
    if b<=a or b-a>367*86400: raise ValueError('Konec období musí následovat po začátku; maximum je 367 dnů. Konec je nezahrnutý.')
    ch=Channel(column='invoice',metric=metric,unit=unit)
    if not math.isfinite(value) or value<=0: raise ValueError('Spotřeba musí být kladná.')
    fp=digest(json.dumps([meta['sha256'],a,b,metric,value,unit]).encode())
    if any(d['fingerprint']==fp for d in state['datasets']): return state
    if any(d['id']==uid for d in state['datasets']): raise ValueError('Tato faktura je již potvrzená. Pro opravu nahrajte novou kopii a zvolte správnou hlavní řadu.')
    channel=dict(id=uid+':0',**ch.model_dump(exclude={'name','unit'}),name=METRICS[metric],unit='m3' if unit=='m3' else 'kWh',source_unit=unit,
                 records=[dict(start=a,end=b,value=value*(1000 if unit=='MWh' else 1))],cadence_seconds=b-a,missing=0,counter_resets=0,excluded_power_gaps=0)
    data=dict(id=uid,kind='invoice',filename=meta['filename'],sha256=meta['sha256'],fingerprint=fp,channels=[channel],
              confirmation=dict(start=start,end=end,value=value,unit=unit,page=page,note=note),warnings=['Faktura nemá denní ani hodinový profil.'],created=store.now())
    (directory(pid)/uid/'normalized.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False))
    state['datasets'].append({k:v for k,v in data.items() if k!='channels'}|dict(channels=[{k:v for k,v in channel.items() if k!='records'}|dict(points=1)]))
    return write_state(state,version,'Potvrzená spotřeba z faktury: '+meta['filename'])


def configure(pid,version,config):
    state=read_state(pid)
    ids={c['id'] for d in state['datasets'] for c in d['channels'] if c['metric'] in ENERGY}
    from . import local_sources
    ids.update(ch['id'] for d in local_sources.live_datasets(pid) for ch in d['channels'] if ch['metric'] in ENERGY)
    if config.primary_id and config.primary_id not in ids: raise ValueError('Hlavní měřicí řada není v projektu.')
    state['config']=config.model_dump()
    return write_state(state,version,'Nastavení rozsahu a převodů měření')


def decide(pid,body):
    if body.hypothesis_id not in HYPOTHESES: raise ValueError('Neznámá hypotéza.')
    state=read_state(pid)
    if body.intervention_at: timestamp(body.intervention_at)
    state['decisions'][body.hypothesis_id]=body.model_dump(exclude={'version'})|dict(at=store.now(),evidence_version=state['version'],reported_by='user_or_agent',model_revision=store.get(pid).revision)
    return write_state(state,body.version,'Ověření '+body.hypothesis_id+': '+body.status+' · '+body.note)


def datasets(pid,state):
    return [json.loads((directory(pid)/identifier(d['id'])/'normalized.json').read_text()) for d in state['datasets']]


@lru_cache(maxsize=8)
def sql_reference(path,size,mtime,zone_ids=()):
    with sqlite3.connect('file:'+path+'?mode=ro',uri=True) as c:
        query="""SELECT t.Month,t.Day,t.Hour,t.Minute,t.Interval,SUM(r.Value),d.Units FROM ReportData r
        JOIN ReportDataDictionary d USING(ReportDataDictionaryIndex) JOIN Time t USING(TimeIndex)
        WHERE COALESCE(t.WarmupFlag,0)=0 AND d.ReportingFrequency='Hourly'
        AND d.Name='Zone Ideal Loads Supply Air Total Heating Energy'"""
        if zone_ids:query+=' AND UPPER(d.KeyValue) IN ('+','.join('?' for _ in zone_ids)+')'
        rows=c.execute(query+' GROUP BY t.TimeIndex,d.Units ORDER BY t.TimeIndex',tuple(z.upper() for z in zone_ids)).fetchall()
    result={}
    for month,day,hour,minute,interval,joules,unit in rows:
        if unit!='J' or interval!=60 or not math.isfinite(joules): raise ValueError('Reference má nepodporované jednotky nebo časový krok.')
        t=datetime(2024,month,day)+timedelta(hours=hour,minutes=minute)-timedelta(hours=1)
        key=(t.month,t.day,t.hour)
        if key in result: raise ValueError('Reference obsahuje duplicitní roční hodiny.')
        result[key]=joules/3600000
    if len(result)<8760: raise ValueError('Reference není kompletní roční hodinová řada.')
    return result


def reference(doc):
    candidates=[j for j in store.jobs(doc.id) if j['kind']=='simulation' and j['status']=='complete' and j.get('result')]
    job=next((j for j in candidates if j['revision']==doc.revision),candidates[0] if candidates else None)
    if not job: return dict(available=False,current=False,reason='Nejprve vytvořte orientační model a dokončete referenční simulaci.'),{}
    r=job['result'];baseline=next((v for v in r.get('variants',[]) if v['id']=='baseline'),None)
    meta=dict(available=False,current=job['revision']==doc.revision,job_id=job['id'],revision=job['revision'],scope='building',
              heating_kwh=baseline.get('heating_kwh') if baseline else None,metric='Potřeba tepla · Ideal Loads',weather=r.get('weather'),
              weather_basis='typical_year',test_mode=bool(job.get('test_mode')),input_sha256=baseline.get('input_sha256') if baseline else None,
              limitations=['Typický meteorologický rok, stálé modelové nastavení. Nejde o skutečné počasí ani kalibrovanou spotřebu paliva.'])
    p=store.DATA/'runs'/job['id']/'baseline/eplusout.sql'
    if baseline and p.is_file():
        try:
            from .sensitivity import fingerprint
            inp=p.parent/'input.epJSON'
            if baseline.get('input_sha256') and (not inp.is_file() or fingerprint(inp)!=baseline['input_sha256']):raise ValueError('Původní vstup reference byl změněn; výsledek nelze použít.')
            meta['sql_sha256']=fingerprint(p)
            info=p.stat();hours=sql_reference(str(p),info.st_size,info.st_mtime_ns)
            meta['available']=True;return meta,hours
        except (ValueError,sqlite3.Error) as e:meta['reason']=str(e)
    else:meta['reason']='Chybí původní hodinové SQL referenčního výpočtu.'
    return meta,{}


def calendar_heat(hours,start,end):
    total=0.;t=start
    while t<end:
        dt=datetime.fromtimestamp(t,CET);stop=min(end,(math.floor(t/3600)+1)*3600)
        key=(dt.month,dt.day,dt.hour)
        if key not in hours: return None  # e.g. leap day: do not substitute another day.
        total+=hours[key]*(stop-t)/3600;t=stop
    return total


def segments(ch,start,end):
    """Finite support only. Missing observations never become zero or infinite holds."""
    pts=ch['records'];ttl=max(60,min(ch['cadence_seconds']*3,3600))
    result=[]
    for i,p in enumerate(pts):
        a=max(start,p['t']);b=min(end,p['t']+ttl,pts[i+1]['t'] if i+1<len(pts) else end)
        if b>a and p['value'] is not None:result.append((a,b,p['value']))
    return result


def average(channels,metric,start,end):
    vals=[(b-a,v) for ch in channels if ch['metric']==metric for a,b,v in segments(ch,start,end)]
    return sum(dt*v for dt,v in vals)/sum(dt for dt,v in vals) if vals else None


def overlaps(channels,start,end,other='window_open'):
    events=[]
    for window in [ch for ch in channels if ch['metric']==other]:
        if other=='window_open' and window['scope']=='building':continue
        # A whole-building heat call never proves heating in an individual room.
        for heat in [ch for ch in channels if ch['metric']=='heating_on' and ch['scope']==window['scope']]:
            hs=segments(heat,start,end);ws=segments(window,start,end);i=j=0
            while i<len(hs) and j<len(ws):
                a,b,h=hs[i];c,d,w=ws[j];lo=max(a,c);hi=min(b,d)
                active=(w>0 if other=='window_open' else w==0)
                if hi>lo and h>0 and active:
                    if events and events[-1]['scope']==window['scope'] and events[-1]['end']==lo and events[-1]['source_ids']==[window['id'],heat['id']]:events[-1]['end']=hi
                    else:events.append(dict(start=lo,end=hi,scope=window['scope'],source_ids=[window['id'],heat['id']]))
                if b<=d:i+=1
                else:j+=1
    return [e|dict(minutes=round((e['end']-e['start'])/60,1)) for e in events if e['end']-e['start']>=300][:200]


def analyze(doc,state,extra=None):
    data=datasets(doc.id,state)+(extra or [])
    channels=[ch for d in data for ch in d['channels']]
    config=Configuration.model_validate(state['config'])
    energy_channels=[ch for ch in channels if ch['metric'] in ENERGY and ch['records']]
    primary=next((c for c in energy_channels if c['id']==config.primary_id),None)
    if primary is None and not config.primary_id:
        priority={'heat':0,'gas_heating':1,'gas_total':2,'electricity_heating':3,'electricity_total':4,'dhw':5,'pv':6}
        primary=next(iter(sorted(energy_channels,key=lambda c:(priority[c['metric']],-c['records'][-1]['end']))),None)
    ref,hours=reference(doc)
    if primary and primary['scope']!='building' and ref.get('available') and ref.get('job_id'):
        ids=tuple(r.id for r in (doc.thermal_zones or doc.rooms) if r.id==primary['scope'] or r.source_room_id==primary['scope'])
        path=store.DATA/'runs'/ref['job_id']/'baseline/eplusout.sql'
        if ids:
            try:
                info=path.stat();hours=sql_reference(str(path),info.st_size,info.st_mtime_ns,ids)
                ref=ref|dict(scope=primary['scope'],heating_kwh=round(sum(hours.values()),2))
            except (ValueError,sqlite3.Error):hours={};ref=ref|dict(available=False,reason='SQL neobsahuje potřebné zónové výstupy.')
    summary=dict(status='awaiting_data',primary_id=primary['id'] if primary else None,comparison=None,coverage=None,patterns={},daily=[],events=[])
    warnings=[];stats={};start=end=None
    if primary:
        points=primary['records'];start=points[0]['start'];end=points[-1]['end']
        if end-start>367*86400: raise ValueError('Hlavní řada přesahuje 367 dnů. Pro první šetření importujte kratší období.')
        covered=sum(p['end']-p['start'] for p in points);span=end-start
        summary['coverage']=dict(start=start,end=end,days=round(span/86400,2),observed_hours=round(covered/3600,2),percent=round(100*covered/span,1) if span else 0,
            coarse=any(p['end']-p['start']>6*3600 for p in points),missing=primary['missing'],counter_resets=primary['counter_resets'],excluded_power_gaps=primary['excluded_power_gaps'])
        total=sum(p['value'] for p in points);unit=primary['unit'];converted=total
        if unit=='m3': converted=total*config.gas_kwh_m3 if config.gas_kwh_m3 else None
        expected=sum(v for v in (calendar_heat(hours,p['start'],p['end']) for p in points) if v is not None) if hours else None
        missing_ref=bool(hours) and any(calendar_heat(hours,p['start'],p['end']) is None for p in points)
        thermal=None
        if primary['metric']=='heat' and converted is not None: thermal=[converted,converted]
        elif primary['metric'] in {'gas_heating','electricity_heating'} and converted is not None and config.heat_per_input_low is not None:
            if primary['metric']=='gas_heating' and config.heat_per_input_high>1.2: raise ValueError('Převod plynu na teplo nad 1,2 není slučitelný se stejným výhřevnostním základem.')
            thermal=[converted*config.heat_per_input_low,converted*config.heat_per_input_high]
        scope_ok=primary['scope']==ref.get('scope','building')
        can_compare=thermal is not None and expected is not None and not missing_ref and ref['current'] and scope_ok
        reason='Reference zatím chybí' if not ref['available'] else 'Reference je ze staršího modelu' if not ref['current'] else 'Chybí odpovídající kalendářní hodiny' if missing_ref else 'Rozsah zóny neodpovídá referenci' if not scope_ok else 'Nejdříve sjednotit veličinu a převod' if thermal is None else 'Orientační srovnání při typickém počasí'
        summary['comparison']=dict(measured=round(total,3),unit=unit,input_kwh=round(converted,3) if converted is not None else None,metric=primary['metric'],scope=primary['scope'],
            model_heat_kwh=round(expected,3) if expected is not None and not missing_ref else None,
            heat_estimate_kwh=[round(v,3) for v in thermal] if thermal else None,
            difference_kwh=[round(v-expected,3) for v in thermal] if can_compare else None,
            difference_percent=[round(100*(v/expected-1),1) for v in thermal] if can_compare and expected>0 else None,
            comparable=can_compare,reason=reason,weather_matched=False,confidence='orientation_only',
            explanation='Srovnání stejných kalendářních hodin s TMY při pevném modelovém provozu. Rozdíl není prokázaná ztráta ani úspora; skutečné počasí a provoz je nutné ověřit.')
        summary['status']='screening' if can_compare else 'needs_reference' if not ref['available'] or not ref['current'] else 'needs_comparable_meter'
        differences=summary['comparison']['difference_percent']
        threshold=config.screening_tolerance_percent
        assessment='not_comparable' if not differences else 'above_model' if min(differences)>threshold else 'below_model' if max(differences)<-threshold else 'overlap_or_close'
        summary['comparison'].update(assessment=assessment,screening_tolerance_percent=threshold,
            tolerance_note='Pracovní práh pro výběr dalších testů; není intervalem přesnosti modelu ani statistickým testem.')
        stats={m:average(channels,m,start,end) for m in ['temperature_outdoor','temperature_indoor','setpoint']}
        summary['patterns'].update(stats)
        if summary['coverage']['coarse']:
            warnings.append('Dlouhé intervaly/faktura nedokládají průběh během dne. Nevytváříme z nich naměřený hodinový profil.')
        else:
            daily={};night=0.
            for p in points:
                t=p['start']
                while t<p['end']:
                    dt=datetime.fromtimestamp(t,ZoneInfo('Europe/Prague'));stop=min(p['end'],(math.floor(t/3600)+1)*3600)
                    share=p['value']*(stop-t)/(p['end']-p['start']);key=dt.date().isoformat()
                    row=daily.setdefault(key,dict(date=key,measured=0.,model_heat_kwh=0.,observed_hours=0.))
                    row['measured']+=share;row['observed_hours']+=(stop-t)/3600
                    e=calendar_heat(hours,t,stop) if hours else None
                    if e is not None:row['model_heat_kwh']+=e
                    if dt.hour<6:night+=share
                    t=stop
            summary['daily']=[{k:round(v,3) if isinstance(v,float) else v for k,v in row.items()} for row in daily.values()]
            summary['patterns']['night_00_06_share_percent']=round(100*night/total,1) if total else 0
        summary['events']=overlaps(channels,start,end)
        summary['patterns']['unoccupied_heating_events']=overlaps(channels,start,end,'occupancy')
        if summary['coverage']['percent']<90 or primary['counter_resets'] or primary['excluded_power_gaps']: warnings.append('Řada obsahuje mezery nebo reset měřidla. Rozdíl se počítá jen nad skutečně pokrytými intervaly.')
        if config.primary_id is None and len(energy_channels)>1: warnings.append('Automaticky vybrána jedna hlavní řada; měřidla se nesčítají. Rozsah můžete změnit v nastavení.')
    elif channels:
        warnings.append('Jsou dostupné senzory, ale zatím žádná energetická řada. Doplňte fakturu, odečty nebo měřidlo.')
    if ref.get('available'): warnings.append(ref['limitations'][0])
    if ref.get('available') and not ref['current']: warnings.append('Reference je ze starší revize domu. Nová měření nepřepisují ani neaktualizují model automaticky.')
    def hypothesis(key,title,why,test,level='unknown',priority=50,evidence=None,alternative=None):
        decision=state['decisions'].get(key,{})
        return dict(id=key,title=title,explanation=why,next_test=test,evidence_level=level,priority=priority,evidence=evidence or [],
            status=decision.get('status','open'),decision=decision or None,alternative=alternative,
            decision_stale=bool(decision and decision.get('model_revision')!=doc.revision),
            affected_area='budova',estimated_saving_kwh=None)
    hypotheses=[]
    if not ref.get('available') or not ref.get('current'):
        hypotheses.append(hypothesis('reference','Ověřit výchozí model','Aktuální dům nemá použitelnou dokončenou referenci.','Dokončit nebo aktualizovat referenční EnergyPlus; lze začít hrubou obálkou.',priority=100))
    if not primary:
        hypotheses.append(hypothesis('meter_boundary','Zjistit celkovou spotřebu','Zatím nemáme energetickou řadu pro porovnání.','Začít fakturou nebo odečty společného měřidla. Poté přidat zimní časovou řadu.',priority=100))
    else:
        cov=summary['coverage'];cmp=summary['comparison']
        if cmp['assessment'] in {'above_model','below_model'}:
            above=cmp['assessment']=='above_model'
            hypotheses.append(hypothesis('model_gap','Vysvětlit vyšší spotřebu' if above else 'Vysvětlit nižší spotřebu',
                'Celé převodové rozmezí je mimo pracovní práh orientační reference. Neznamená to potvrzenou provozní závadu.',
                'Rozlišit vliv skutečného počasí, teplot, rozsahu vytápění a provozu. Teprve potom vybrat větev nebo zařízení.','signal',80,
                [dict(difference_percent=cmp['difference_percent'],threshold_percent=threshold)]))
        elif cmp['assessment']=='overlap_or_close':
            hypotheses.append(hypothesis('verification','Nejprve ověřit další období','Za uvedených předpokladů není jednoznačný rozdíl mimo pracovní práh. Shoda s TMY sama model neověřuje.',
                'Získat další srovnatelné období a zkontrolovat komfort a počasí; podružné měření přidat, pouze když může změnit rozhodnutí.','signal',75))
        if cov['percent']<90 or primary['counter_resets'] or primary['excluded_power_gaps']:
            hypotheses.append(hypothesis('data_quality','Prověřit úplnost měření','Mezery a resety mohou zkreslit porovnání.','Ověřit čas, jednotky, reset a dostupnost měřidla. Chybějící intervaly nedoplňovat nulou.','signal',100,[cov]))
        if cmp['heat_estimate_kwh'] is None or ref['available'] and cmp['scope']!=ref.get('scope','building'):
            reason='Model počítá potřebu tepla; zvolená řada může obsahovat jiné odběry nebo jiný energetický nosič.'
            hypotheses.append(hypothesis('meter_boundary','Sjednotit rozsah měřidla a modelu',reason,
                'Rozlišit vytápění/TUV, celou budovu/místnost a palivo/dodané teplo. Převod plynu musí mít výhřevnostní základ a označený rozsah účinnosti.','signal',95,[dict(metric=primary['metric'],scope=primary['scope'],unit=primary['unit'])],
                'Bez oddělení TUV pokračovat pozorováním provozního profilu; přesný rozdíl proti potřebě tepla ponechat neurčený.'))
        hypotheses.append(hypothesis('weather','Porovnat skutečné počasí','Referenční simulace používá typický rok. Chladnější měřený týden sám zvyšuje potřebu tepla.',
            'Doplnit venkovní teplotu ze stejného období; před kalibrací použít skutečné počasí včetně slunce a větru.',priority=90,evidence=[dict(measured_outdoor_mean_c=stats.get('temperature_outdoor'))],alternative='Použít dostupnou blízkou stanici a označit nejistotu místního počasí.'))
        tin=stats.get('temperature_indoor');supported=tin is not None and tin>doc.settings.setpoint+1
        hypotheses.append(hypothesis('comfort','Ověřit teploty a požadovaný komfort','Vyšší teploty než v modelu mohou vysvětlit část rozdílu.',
            'Sledovat pokojové a požadované teploty; porovnat s modelovým nastavením.','signal' if supported else 'unknown',85 if supported else 60,
            [dict(measured_mean_c=tin,model_setpoint_c=doc.settings.setpoint)]))
        if summary['events']:
            hypotheses.append(hypothesis('window_heating','Prověřit souběh větrání a topení','V datech je pozorován souběh otevřeného okna a signálu topení ve stejné zóně. Není to důkaz množství promarněného tepla.',
                'Prověřit délku větrání, skutečný průtok a nastavení regulace; zohlednit doběh tepla z podlahy.','observed_overlap',90,summary['events']))
        else:
            hypotheses.append(hypothesis('window_heating','Rozlišit větrání a tepelnou setrvačnost','Samotný pokles teploty nedokazuje otevřené okno.',
                'Pokud profil ukáže podezřelé poklesy, krátce sledovat okno a topný okruh téže místnosti.',priority=40,
                alternative='Bez kontaktu použít teplotu/CO₂ pouze jako nepřímý signál, nikoli potvrzení příčiny.'))
        if cov['coarse']:
            hypotheses.append(hypothesis('schedule','Získat průběh zimního provozu','Souhrnné období neukazuje noční chod ani čas ohřevu TUV.',
                'Začít přibližně týdnem zimních odečtů po 5–15 minutách a několika pokojovými teplotami.',priority=85))
        else:
            unoccupied=summary['patterns'].get('unoccupied_heating_events',[])
            hypotheses.append(hypothesis('schedule','Ověřit provozní kalendáře','Noční vytápění může být potřebné kvůli chladu nebo setrvačnosti; samotný noční odběr není závada.',
                'Porovnat přítomnost, požadavky na teplotu a aktivitu okruhů. Změnu kalendáře následně ověřit za srovnatelných podmínek.',
                'observed_overlap' if unoccupied else 'unknown',85 if unoccupied else 65,unoccupied))
        if primary['metric']=='gas_total':
            hypotheses.append(hypothesis('dhw','Oddělit ohřev vody od vytápění','Celkový plyn může zahrnovat TUV; Ideal Loads ji nepočítá.',
                'Sledovat dohřívání a teploty zásobníku nebo krátké období bez prostorového vytápění.','signal',85,
                alternative='Ponechat TUV jako interval a zaměřit další test na topnou větev.'))
        hypotheses.append(hypothesis('hydraulics','Lokalizovat odběr do větví','Celkové měřidlo samo nerozdělí souběžné větve jednoznačně.',
            'Až po základní kontrole vybrat jednu větev: sledovat ventil, teploty přívodu/zpátečky a čerpadlo; případně řízený test nebo dočasné měření.',priority=35))
        hypotheses.append(hypothesis('envelope','Prověřit ztráty obálkou','Rozdíl může souviset s neznámými parametry obálky nebo větráním, ale také s provozem.',
            'Po sjednocení počasí a provozu vybrat měření podle citlivosti modelu. Neodvozovat přesnou skladbu stěn jen z vychládání.',priority=30))
        hypotheses.append(hypothesis('devices','Dojít k zařízení, pokud je to potřebné','Měření konkrétního zařízení má smysl, když zbývající rozdíl může ovlivnit rozhodnutí.',
            'Dočasně změřit vybraný zdroj, čerpadlo nebo elektrický okruh. Ověřit zásah při zachování komfortu.',priority=20))
    from . import sensitivity
    uncertainty=sensitivity.state(doc)
    model_uncertainty=[{k:r.get(k) for k in ['key','name','heating_span_kwh','availability','action']} for r in (uncertainty.get('result') or {}).get('rankings',[])[:3]] if uncertainty['current'] else []
    for h in hypotheses:
        if h['id']=='envelope' and model_uncertainty:
            h['evidence'].append(dict(source='current_native_sensitivity',one_parameter_at_a_time=True,rankings=model_uncertainty))
    hypotheses.sort(key=lambda h:-h['priority'])
    next_steps=[h for h in hypotheses if h['status'] in {'open','checking'}][:3]
    unavailable=[h for h in hypotheses if h['status']=='unavailable']
    stages=[dict(id='model',name='Orientační model',status='done' if ref.get('available') and ref['current'] else 'current'),
            dict(id='measurement',name='První měření',status='done' if primary else 'current' if ref.get('available') else 'later'),
            dict(id='difference',name='Rozdíl a podmínky',status='current' if primary else 'later'),
            dict(id='targeted',name='Cílené ověření',status='current' if state['decisions'] else 'later'),
            dict(id='devices',name='Větve a zařízení',status='later'),
            dict(id='verification',name='Ověření zásahu',status='current' if any(d['status']=='addressed' for d in state['decisions'].values()) else 'later')]
    return dict(project_id=doc.id,model_revision=doc.revision,version=state['version'],reference=ref,summary=summary,
        stages=stages,hypotheses=hypotheses,next_steps=next_steps,unavailable=unavailable,warnings=warnings,
        datasets=state['datasets']+[dict(id=d['id'],kind=d.get('kind','api'),filename=d['filename'],channels=[{k:v for k,v in ch.items() if k!='records'}|dict(points=len(ch['records'])) for ch in d['channels']]) for d in extra or []],
        config=Configuration.model_validate(state['config']).model_dump(),history=state['history'],model_uncertainty=model_uncertainty,
        limitations=['Návrhy jsou vysvětlitelná diagnostická pravidla, nikoli potvrzená příčina nebo autonomní kalibrace.',
            'Chybějící data nejsou nuly. Současně používaná měřidla se automaticky nesčítají.',
            'Týden měření není důkaz celoroční úspory. Zásah ověřte na jiném srovnatelném období.',
            'Souběh otevřeného okna a topení neurčuje množství ztracené energie.',
            'Nedostupné měření není podmínkou pokračování; zachovat nejistotu a využít dostupnou alternativu.'])


def export(pid,analysis,live_snapshot=None):
    state=read_state(pid);root=directory(pid);out=store.DATA/'exports';out.mkdir(exist_ok=True)
    if state['version']!=analysis['version']:raise ValueError('Konflikt revizí průvodce při exportu; obnovte vyhodnocení a opakujte export.')
    target=out/f'investigation-{digest(pid.encode())[:12]}-v{state["version"]}.zip'
    files={}
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as z:
        def add(name,raw):
            raw=raw.encode() if isinstance(raw,str) else raw
            z.writestr(name,raw);files[name]=dict(sha256=digest(raw),bytes=len(raw))
        add('investigation.json',json.dumps(state,ensure_ascii=False,indent=2))
        add('analysis.json',json.dumps(analysis,ensure_ascii=False,indent=2,allow_nan=False))
        add('project.json',store.get(pid).model_dump_json(indent=2))
        for d in state['datasets']:
            meta=upload_meta(pid,d['id'])
            for name in ['upload.json','normalized.json','original'+meta['suffix']]:add('measurements/'+d['id']+'/'+name,(root/d['id']/name).read_bytes())
        from . import local_sources
        for d in local_sources.live_datasets(pid) if live_snapshot is None else live_snapshot:add('api-measurements/'+d['id']+'.json',json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False))
        ref=analysis['reference']
        if ref.get('job_id'):
            run=store.DATA/'runs'/ref['job_id']
            for name in ['project.json','weather.epw','baseline/input.epJSON','baseline/eplusout.sql']:
                p=run/name
                if p.is_file():add('reference/'+name,p.read_bytes())
        add('source/investigation.py',Path(__file__).read_bytes())
        add('README.txt','Lokální průvodce spotřebou. Originály, mapování, normalizované řady a přesná reference.\nKonfigurace připojení a přihlašovací údaje se neexportují.\nRozdíly proti TMY jsou orientační; nepotvrzují provozní závadu ani úsporu.\n')
        add('manifest.json',json.dumps(files,indent=2))
    return target
