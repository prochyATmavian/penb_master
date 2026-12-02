"""Read-only LAN adapters. No actuator/service calls; credentials never leave LAN."""
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
import re
import socket
import statistics
import struct
import threading
import time
from datetime import datetime,timezone
from urllib.parse import quote,urlsplit
from uuid import uuid4
import httpx
from cryptography.fernet import Fernet
from pydantic import Field
from . import store,investigation as inv
from .models import Model

LOCK=threading.RLock()


class Connection(Model):
    id: str | None = None
    kind: str
    name: str = Field(default='',max_length=150)
    url: str = Field(max_length=300)
    token: str = Field(default='',max_length=10000)
    username: str = Field(default='',max_length=150)
    password: str = Field(default='',max_length=1000)
    channels: list[inv.Channel] = Field(default_factory=list,max_length=40)
    interval_seconds: int = Field(default=60,ge=30,le=3600)
    enabled: bool = False


def local_url(url):
    p=urlsplit(url)
    if p.scheme not in {'http','https'} or not p.hostname or p.username or p.password or p.path not in {'','/'} or p.query or p.fragment:
        raise ValueError('Zadejte lokální základní adresu http(s)://IP:port bez hesla, cesty a parametrů.')
    try: addresses={a[4][0] for a in socket.getaddrinfo(p.hostname,p.port or (443 if p.scheme=='https' else 80),type=socket.SOCK_STREAM)}
    except OSError as e: raise ValueError('Jednotku se nepodařilo přeložit na místní IP.') from e
    networks=[ipaddress.ip_network(n) for n in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8','::1/128','fc00::/7','fe80::/10']]
    if not addresses or any(not any(ipaddress.ip_address(a.split('%')[0]) in n for n in networks if n.version==ipaddress.ip_address(a.split('%')[0]).version) for a in addresses):
        raise ValueError('Připojení je omezené na místní síť a loopback; veřejné a cloudové adresy nejsou povolené.')
    return url.rstrip('/')


def secret_path(pid,cid):
    root=inv.directory(pid)/'credentials';root.mkdir(parents=True,exist_ok=True);root.chmod(0o700)
    return root/(inv.identifier(cid)+'.enc')


def cipher(pid):
    root=inv.directory(pid)/'credentials';root.mkdir(parents=True,exist_ok=True);root.chmod(0o700)
    p=root/'key'
    if not p.exists():
        try:
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as f:f.write(Fernet.generate_key())
        except FileExistsError:pass
    return Fernet(p.read_bytes())


def secrets(pid,cid):
    p=secret_path(pid,cid)
    return json.loads(cipher(pid).decrypt(p.read_bytes())) if p.exists() else {}


def write_secrets(pid,cid,values):
    p=secret_path(pid,cid);tmp=p.with_suffix('.tmp')
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'wb') as f:f.write(cipher(pid).encrypt(json.dumps(values).encode()))
    os.replace(tmp,p)


def get(pid,cid):
    store.get(pid);inv.identifier(cid)
    with store.connect() as c:row=c.execute('SELECT document FROM local_connections WHERE id=? AND project_id=?',(cid,pid)).fetchone()
    if not row:raise KeyError('Připojení nepatří tomuto projektu.')
    return json.loads(row[0])


def save(config):
    with store.connect() as c:c.execute('INSERT OR REPLACE INTO local_connections VALUES (?,?,?)',(config['id'],config['project_id'],json.dumps(config,ensure_ascii=False,allow_nan=False)))
    return config


def status_update(pid,cid,patch):
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT document FROM local_connections WHERE id=? AND project_id=?',(cid,pid)).fetchone()
        if not row:raise KeyError('Připojení neexistuje.')
        current=json.loads(row[0]);current.update(patch)
        c.execute('UPDATE local_connections SET document=? WHERE id=?',(json.dumps(current,ensure_ascii=False),cid))
    return current


def listing(pid):
    store.get(pid)
    with store.connect() as c:rows=c.execute('SELECT document FROM local_connections WHERE project_id=?',(pid,)).fetchall()
    return [json.loads(r[0]) for r in rows]


def configure(pid,body):
    if body.kind not in {'home_assistant','loxone'}:raise ValueError('Podporujeme Home Assistant a Loxone.')
    url=local_url(body.url);doc=store.get(pid)
    for ch in body.channels:inv.validate_scope(doc,ch.scope)
    if len({ch.column for ch in body.channels})!=len(body.channels):raise ValueError('Měřicí bod přiřaďte právě jednou.')
    if body.enabled and not body.channels:raise ValueError('Před spuštěním sběru vyberte měřicí body.')
    if any(ch.mode=='interval' for ch in body.channels):raise ValueError('Živé API vyžaduje čítač, vzorky výkonu nebo stav. Energii za interval importujte jako CSV s délkou intervalu.')
    if body.id:
        previous=get(pid,body.id)
        if previous['kind']!=body.kind or previous['url']!=url:raise ValueError('Změna jednotky vyžaduje nové připojení, aby se nesmíchala historie.')
    else:previous={}
    old_channels={ch['column']:ch for ch in previous.get('known_channels',previous.get('channels',[]))}
    for ch in body.channels:
        old_ch=old_channels.get(ch.column)
        if old_ch and any(old_ch[k]!=getattr(ch,k) for k in ['metric','scope','unit','mode']):raise ValueError('Změna významu již ukládaného bodu vyžaduje nové připojení, aby se nepřepsala historie.')
    cid=body.id or str(uuid4())
    with LOCK:
        old=secrets(pid,cid)
        if body.username and body.username!=old.get('username') or body.password and body.password!=old.get('password'):
            old.pop('jwt',None);old.pop('jwt_valid_until',None)
        if body.token:old['token']=body.token
        if body.username:old['username']=body.username
        if body.password:old['password']=body.password
        if body.kind=='home_assistant' and not old.get('token'):raise ValueError('Doplňte dlouhodobý přístupový token Home Assistantu do lokálního formuláře.')
        if body.kind=='loxone' and not (old.get('username') and old.get('password')):raise ValueError('Doplňte lokálního uživatele a heslo Loxone.')
        write_secrets(pid,cid,old)
        known={**old_channels,**{ch.column:ch.model_dump() for ch in body.channels}}
        cfg=dict(id=cid,project_id=pid,kind=body.kind,name=body.name or ('Home Assistant' if body.kind=='home_assistant' else 'Loxone'),
            url=url,channels=[ch.model_dump() for ch in body.channels],interval_seconds=body.interval_seconds,enabled=body.enabled,
            has_credentials=True,created=previous.get('created',store.now()),last_poll=previous.get('last_poll'),last_error=None,
            known_channels=list(known.values()),
            capabilities=['history','live'] if body.kind=='home_assistant' else ['live'],
            note='Historie závisí na Recorderu a uchování dat.' if body.kind=='home_assistant' else 'Živé numerické stavy přes WebSocket. Starší statistiky Loxone v této verzi importujte jako CSV.')
        return save(cfg)


def request(cfg,path,params=None):
    local_url(cfg['url']);sec=secrets(cfg['project_id'],cfg['id'])
    headers={'Authorization':'Bearer '+sec['token']} if cfg['kind']=='home_assistant' else {}
    with httpx.Client(timeout=10,follow_redirects=False,trust_env=False) as client:
        r=client.get(cfg['url']+path,headers=headers,params=params)
        if r.status_code in {401,403}:raise ValueError('Jednotka odmítla přístup; ověřte lokální oprávnění a přihlašovací údaje.')
        if r.status_code!=200:raise ValueError(f'Jednotka vrátila HTTP {r.status_code}; ověřte API a lokální adresu.')
        if len(r.content)>25*1024*1024:raise ValueError('Odpověď jednotky překračuje 25 MB; zkraťte období.')
        return r.json()


def lx_uuid(raw):
    a,b,c=struct.unpack('<IHH',raw[:8]);return f'{a:08x}-{b:04x}-{c:04x}-'+raw[8:].hex()


def lx_values(payload):
    if len(payload)%24:raise ValueError('Neplatná numerická stavová tabulka Loxone.')
    return {lx_uuid(payload[i:i+16]):struct.unpack('<d',payload[i+16:i+24])[0] for i in range(0,len(payload),24)}


class LoxoneSession:
    """Documented RSA/AES session + JWT acquisition, then status subscription only."""
    def __init__(self,cfg):self.cfg=cfg;self.ws=None;self.kind=0

    def receive(self):
        data=self.ws.recv(timeout=8)
        if isinstance(data,bytes) and len(data)==8 and data[0]==3:
            self.kind=data[1]
            if data[2]&1:return self.receive()
            if self.kind in {5,6}:return self.kind,None
            data=self.ws.recv(timeout=8)
        if isinstance(data,str):return 0,json.loads(data)
        return self.kind,data

    def command(self,cmd):
        self.ws.send(cmd)
        for _ in range(30):
            kind,data=self.receive()
            if kind==0 and isinstance(data,dict) and 'LL' in data:
                ll=data['LL']
                if str(ll.get('Code',ll.get('code')))!='200':raise ValueError('Loxone odmítlo autentizaci nebo čtení stavů.')
                return ll.get('value')
            if kind==0 and isinstance(data,dict):return data
        raise ValueError('Loxone nevrátilo odpověď na čtecí požadavek.')

    def __enter__(self):
        from websockets.sync.client import connect
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
        from cryptography import x509
        local_url(self.cfg['url']);sec=secrets(self.cfg['project_id'],self.cfg['id']);self.key=os.urandom(32);self.iv=os.urandom(16);self.salt=os.urandom(4).hex()
        with httpx.Client(timeout=8,trust_env=False,follow_redirects=False) as c:
            response=c.get(self.cfg['url']+'/jdev/sys/getPublicKey')
            if response.status_code!=200:raise ValueError('Loxone neposkytlo veřejný klíč.')
            pem=response.json()['LL']['value'].encode()
        try:public=serialization.load_pem_public_key(pem)
        except ValueError:public=x509.load_pem_x509_certificate(pem).public_key()
        url=self.cfg['url'].replace('https://','wss://').replace('http://','ws://')+'/ws/rfc6455'
        self.ws=connect(url,subprotocols=['remotecontrol'],proxy=None,open_timeout=8,close_timeout=2,max_size=25*1024*1024,logger=logging.getLogger('rebuild.loxone'))
        try:
            session=base64.b64encode(public.encrypt((self.key.hex()+':'+self.iv.hex()).encode(),PKCS1v15())).decode()
            self.command('jdev/sys/keyexchange/'+quote(session,safe=''))
            if sec.get('jwt') and sec.get('jwt_valid_until',0)>time.time()+60:
                challenge=self.command('jdev/sys/getkey');key=challenge.get('key') if isinstance(challenge,dict) else challenge
                algorithm={'SHA1':hashlib.sha1,'SHA256':hashlib.sha256}[sec.get('hash_algorithm','SHA1')]
                hashed=hmac.new(bytes.fromhex(key),sec['jwt'].encode(),algorithm).hexdigest()
                self.command(self.encrypt('authwithtoken/'+hashed+'/'+quote(sec['username'],safe='')))
                return self
            challenge=self.command('jdev/sys/getkey2/'+quote(sec['username'],safe=''))
            algorithm={'SHA1':hashlib.sha1,'SHA256':hashlib.sha256}.get(challenge.get('hashAlg','SHA1'))
            if algorithm is None:raise ValueError('Nepodporovaný autentizační algoritmus Loxone.')
            pw=algorithm((sec['password']+':'+challenge['salt']).encode()).hexdigest().upper()
            hashed=hmac.new(bytes.fromhex(challenge['key']),(sec['username']+':'+pw).encode(),algorithm).hexdigest()
            client_id=self.cfg['id'].replace('-','');client_id=client_id[:8]+'-'+client_id[8:12]+'-'+client_id[12:16]+'-'+client_id[16:]
            token=self.command(self.encrypt('jdev/sys/getjwt/'+hashed+'/'+quote(sec['username'],safe='')+'/2/'+client_id+'/REBUILD-local-read'))
            if not isinstance(token,dict) or not token.get('token'):raise ValueError('Loxone neposkytlo platný JWT.')
            with LOCK:
                current=secrets(self.cfg['project_id'],self.cfg['id']);current.update(jwt=token['token'],jwt_valid_until=1230768000+float(token['validUntil']),hash_algorithm=challenge.get('hashAlg','SHA1'))
                write_secrets(self.cfg['project_id'],self.cfg['id'],current)
            return self
        except Exception:
            self.ws.close();raise

    def encrypt(self,command):
        from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
        raw=('salt/'+self.salt+'/'+command).encode();raw+=b'\0'*(16-len(raw)%16)
        enc=Cipher(algorithms.AES(self.key),modes.CBC(self.iv)).encryptor();ciphertext=enc.update(raw)+enc.finalize()
        return 'jdev/sys/enc/'+quote(base64.b64encode(ciphertext).decode(),safe='')

    def structure(self):return self.command('data/LoxAPP3.json')

    def values(self,selected):
        self.ws.send('jdev/sps/enablebinstatusupdate');values={};deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            kind,payload=self.receive()
            if kind==2 and isinstance(payload,bytes):values.update(lx_values(payload))
            if selected<=values.keys():return {k:values[k] for k in selected}
        raise ValueError('Některé vybrané stavy nebyly publikovány ve vizualizaci Loxone.')

    def __exit__(self,*args):
        if self.ws:self.ws.close()


def catalog(pid,cid):
    cfg=get(pid,cid)
    if cfg['kind']=='home_assistant':
        result=[]
        for item in request(cfg,'/api/states'):
            eid=item.get('entity_id','');attrs=item.get('attributes',{})
            if eid.split('.')[0] in {'sensor','binary_sensor','input_number','number','input_boolean'}:
                result.append(dict(id=eid,name=attrs.get('friendly_name',eid),unit=attrs.get('unit_of_measurement',''),state=item.get('state'),device_class=attrs.get('device_class'),state_class=attrs.get('state_class')))
            elif eid.startswith('climate.'):
                for key in ['current_temperature','temperature']:
                    if key in attrs:result.append(dict(id=eid+':'+key,name=attrs.get('friendly_name',eid)+' · '+key,unit='°C',state=attrs[key]))
        return dict(connection=cfg,entities=result[:2000])
    with LoxoneSession(cfg) as session:structure=session.structure()
    result=[];rooms=structure.get('rooms',{})
    def walk(controls):
        for control in controls.values():
            room=rooms.get(control.get('room'),{}).get('name','')
            for key,uid in control.get('states',{}).items():
                if isinstance(uid,str):result.append(dict(id=uid,name=control.get('name','')+' · '+key,room=room,unit='',type=control.get('type'),state_key=key))
            walk(control.get('subControls',{}))
    walk(structure.get('controls',{}))
    return dict(connection=cfg,entities=result[:2000])


def add_points(cfg,rows):
    selected={ch['column'] for ch in cfg['channels']};clean=[]
    for entity,t,value in rows:
        if entity not in selected:raise ValueError('Odpověď obsahuje nevybranou veličinu.')
        n=inv.number(value) if value is not None else None
        if not math.isfinite(t):raise ValueError('Neplatný čas telemetrie.')
        clean.append((cfg['id'],entity,t,n))
    if len(clean)>250000:raise ValueError('Příliš mnoho bodů; zkraťte import historie.')
    with store.connect() as c:c.executemany('INSERT OR REPLACE INTO telemetry VALUES (?,?,?,?)',clean)
    cfg=status_update(cfg['project_id'],cfg['id'],dict(last_poll=store.now(),last_error=None))
    return dict(points=len(clean),connection=cfg)


def poll(pid,cid):
    cfg=get(pid,cid);rows=[];at=time.time()
    if not cfg['channels']:raise ValueError('Nejprve vyberte měřicí body.')
    if cfg['kind']=='home_assistant':
        current={item['entity_id']:item for item in request(cfg,'/api/states')}
        for ch in cfg['channels']:
            eid,_,attr=ch['column'].partition(':');item=current.get(eid)
            if not item:continue
            value=item.get('attributes',{}).get(attr) if attr else item.get('state')
            if value is None or str(value).lower() in {'unknown','unavailable'}:
                rows.append((ch['column'],at,None));continue
            rows.append((ch['column'],at,inv.number(value)))
    else:
        selected={ch['column'] for ch in cfg['channels']}
        with LoxoneSession(cfg) as session:values=session.values(selected)
        rows=[(eid,at,value) for eid,value in values.items()]
    if not rows:raise ValueError('Vybrané senzory zatím nemají dostupné numerické stavy.')
    return add_points(cfg,rows)


def history(pid,cid,start,end):
    cfg=get(pid,cid)
    if cfg['kind']!='home_assistant':raise ValueError('Loxone zde sbírá živé stavy. Historické statistiky importujte CSV.')
    a=inv.timestamp(start);b=inv.timestamp(end)
    if not 0<b-a<=31*86400 or b>time.time()+300:raise ValueError('Historie musí mít 0–31 dnů a nesmí končit v budoucnosti.')
    entities=sorted({ch['column'].partition(':')[0] for ch in cfg['channels']})
    if not entities:raise ValueError('Nejprve vyberte měřicí body.')
    response=request(cfg,'/api/history/period/'+quote(datetime.fromtimestamp(a,timezone.utc).isoformat(),safe=''),
        dict(end_time=datetime.fromtimestamp(b,timezone.utc).isoformat(),filter_entity_id=','.join(entities)))
    rows=[]
    for series in response:
        if not series:continue
        eid=series[0].get('entity_id')
        if eid not in entities:continue
        for ch in [ch for ch in cfg['channels'] if ch['column'].partition(':')[0]==eid]:
            attr=ch['column'].partition(':')[2]
            for i,item in enumerate(series):
                t=max(a,inv.timestamp(item.get('last_updated') or item['last_changed']))
                end_t=min(b,inv.timestamp(series[i+1].get('last_updated') or series[i+1]['last_changed']) if i+1<len(series) else b)
                value=item.get('attributes',{}).get(attr) if attr else item.get('state')
                if t>b:continue
                if value is None or str(value).lower() in {'unknown','unavailable'}:
                    rows.append((ch['column'],t,None));continue
                try:n=inv.number(value)
                except ValueError:continue
                rows.append((ch['column'],t,n))
                # HA is change-based; known valid states persist until the next event.
                if ch['mode'] in {'state','power'}:
                    sample=t+300
                    while sample<end_t:rows.append((ch['column'],sample,n));sample+=300
                elif i==len(series)-1:rows.append((ch['column'],b,n))
    if not rows:raise ValueError('Recorder nevrátil historii vybraných veličin. Ověřte uchování dat nebo spusťte živý sběr.')
    return add_points(cfg,rows)


def live_datasets(pid):
    result=[]
    for cfg in listing(pid):
        channels=[]
        with store.connect() as c:
            for i,ch in enumerate(cfg.get('known_channels',cfg['channels'])):
                rows=list(reversed(c.execute('SELECT time,value FROM telemetry WHERE connection_id=? AND entity=? ORDER BY time DESC LIMIT 100000',(cfg['id'],ch['column'])).fetchall()))
                if not rows:continue
                gaps=[b[0]-a[0] for a,b in zip(rows,rows[1:])];cadence=statistics.median(gaps) if gaps else cfg['interval_seconds'];records=[];resets=0;missing=0
                factor={'Wh':.001,'MWh':1000,'W':.001}.get(ch['unit'],1)
                for j,(t,v) in enumerate(rows):
                    if ch['mode']=='state':records.append(dict(t=t,value=v));continue
                    if j==0:continue
                    prev,pv=rows[j-1];dt=t-prev
                    if v is None or pv is None:missing+=1;continue
                    if ch['mode']=='counter':
                        if v<pv:resets+=1;continue
                        value=(v-pv)*factor
                    elif ch['mode']=='power':
                        if dt>max(300,cadence*3):missing+=1;continue
                        value=(pv+v)/2*factor*dt/3600
                    else:
                        # Live API intervals have no declared start/end; do not double-count.
                        missing+=1;continue
                    if value<0:missing+=1;continue
                    records.append(dict(start=prev,end=t,value=value))
                if records:channels.append(ch|dict(id=cfg['id']+':'+inv.digest(ch['column'].encode())[:12],source_unit=ch['unit'],unit='m3' if ch['unit']=='m3' else 'kWh' if ch['metric'] in inv.ENERGY else ch['unit'],records=records,cadence_seconds=cadence,missing=missing,counter_resets=resets,excluded_power_gaps=0))
        result.append(dict(id=cfg['id'],filename=cfg['name']+' · lokální API',kind='api',channels=channels))
    return result


def collector(stop):
    due={}
    while not stop.wait(5):
        with store.connect() as c:configs=[json.loads(r[0]) for r in c.execute('SELECT document FROM local_connections')]
        for cfg in configs:
            if stop.is_set():return
            if not cfg['enabled'] or time.monotonic()<due.get(cfg['id'],0):continue
            due[cfg['id']]=time.monotonic()+cfg['interval_seconds']
            try:poll(cfg['project_id'],cfg['id'])
            except Exception:
                # No repeated login attempts and no credentials/response bodies in logs.
                status_update(cfg['project_id'],cfg['id'],dict(enabled=False,last_error='Sběr pozastaven po chybě spojení. Ověřte adresu, oprávnění a dostupnost a znovu jej zapněte.'))


def discover(seconds=4):
    """Bounded mDNS service lookup, no subnet scan and no credentials."""
    services=['_home-assistant._tcp.local','_http._tcp.local','_loxone._tcp.local']
    records=[];end=time.monotonic()+seconds
    def name(data,pos,visited=None):
        visited=set() if visited is None else visited
        if pos in visited or len(visited)>30:raise ValueError('DNS compression loop')
        visited.add(pos);parts=[]
        while data[pos]:
            n=data[pos]
            if n&192==192:
                target=((n&63)<<8)|data[pos+1];tail,_=name(data,target,visited);parts.append(tail);return '.'.join(parts),pos+2
            if n>63:raise ValueError('DNS label')
            pos+=1;parts.append(data[pos:pos+n].decode('utf-8','replace'));pos+=n
        return '.'.join(parts),pos+1
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM,socket.IPPROTO_UDP) as sock:
            sock.settimeout(.3);sock.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_TTL,1)
            for service in services:
                q=b''.join(bytes([len(p)])+p.encode() for p in service.split('.'))+b'\0'+struct.pack('!HH',12,0x8001)
                sock.sendto(struct.pack('!HHHHHH',0,0,1,0,0,0)+q,('224.0.0.251',5353))
            while time.monotonic()<end:
                try:raw,addr=sock.recvfrom(65535)
                except socket.timeout:continue
                try:
                    _,_,qd,an,ns,ar=struct.unpack('!6H',raw[:12]);pos=12
                    for _ in range(qd):_,pos=name(raw,pos);pos+=4
                    for _ in range(min(an+ns+ar,500)):
                        owner,pos=name(raw,pos);typ,cls,ttl,length=struct.unpack('!HHIH',raw[pos:pos+10]);pos+=10;data_pos=pos;pos+=length
                        if typ==33:
                            _,_,port=struct.unpack('!HHH',raw[data_pos:data_pos+6]);host,_=name(raw,data_pos+6);records.append((owner,host,port,addr[0]))
                except (ValueError,IndexError,struct.error):continue
    except OSError:return dict(devices=[],note='mDNS není na této síti dostupné. Zadejte lokální adresu ručně; jiná síť/VLAN nemusí být viditelná.')
    devices={}
    for owner,host,port,ip in records:
        lower=(owner+' '+host).lower()
        kind='home_assistant' if 'home-assistant' in lower or 'homeassistant' in lower else 'loxone' if 'loxone' in lower or 'miniserver' in lower else None
        if kind:devices[(ip,port)]=dict(kind=kind,name=owner.split('._')[0],host=host,url=f'http://{ip}:{port}',verified=False)
    return dict(devices=list(devices.values()),note=('Nalezeno '+str(len(devices))+' místních jednotek. ' if devices else 'Na této síti se přes mDNS nepodařilo najít jednotku. ')+
                'Připojení vyžaduje oprávnění a jednotku dostupnou ze stejné sítě. Ruční lokální adresa je vždy možná.')
