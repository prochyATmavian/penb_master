import io
import json
import struct
import zipfile
from datetime import datetime,timezone
import pytest
from fastapi.testclient import TestClient
from backend import store,investigation as inv,local_sources as sources
from backend.models import demo_document
from backend.app import app


@pytest.fixture
def sample(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc=store.save(demo_document('investigation-house'))
    return doc,TestClient(app,base_url='http://127.0.0.1:8765'),f'/api/projects/{doc.id}/investigation'


def mapping(uid,version=0,**kwargs):
    return inv.ImportRequest(version=version,upload_id=uid,timestamp_column='time',interval_minutes=60,
        channels=[inv.Channel(column='value',metric='heat')],**kwargs)


def reference(doc):
    hours={}
    for month in range(1,13):
        for day in range(1,32):
            for hour in range(24):hours[month,day,hour]=1.
    return dict(available=True,current=True,revision=doc.revision,heating_kwh=8760,limitations=['TMY test reference']),hours


def test_csv_counter_reset_missing_data_and_original_preservation(sample,monkeypatch):
    doc,client,url=sample;before=doc.model_dump_json()
    raw=b'time;value\r\n2026-01-01T00:00:00+01:00;100,0\r\n2026-01-01T01:00:00+01:00;102,5\r\n2026-01-01T02:00:00+01:00;0\r\n2026-01-01T03:00:00+01:00;1,0\r\n'
    u=client.post(url+'/uploads',files={'file':('meter.csv',raw)}).json()
    assert u['row_count']==4 and client.get(url+'/uploads/'+u['id']+'/original').content==raw
    body=mapping(u['id']);body.channels[0].mode='counter'
    result=client.post(url+'/import',json=body.model_dump());assert result.status_code==200,result.text
    result=result.json();assert result['summary']['comparison']['measured']==3.5
    assert result['summary']['coverage']['counter_resets']==1 and result['summary']['coverage']['percent']==pytest.approx(66.7)
    assert store.get(doc.id).model_dump_json()==before
    # Idempotent retry, even with a stale caller version, doesn't duplicate energy.
    assert client.post(url+'/import',json=body.model_dump()).json()['version']==1
    body.channels[0].unit='Wh'
    assert client.post(url+'/import',json=body.model_dump()).status_code==422


def test_timezone_dst_duplicates_overlap_and_invalid_units(sample):
    doc,_,_=sample
    for t in ['2026-10-25 02:30','2026-03-29 02:30']:
        with pytest.raises(ValueError):inv.timestamp(t)
    assert inv.timestamp('2026-10-25T02:30:00+02:00')!=inv.timestamp('2026-10-25T02:30:00+01:00')
    with pytest.raises(ValueError):inv.Channel(column='x',metric='heat',unit='C')
    with pytest.raises(ValueError):inv.Channel(column='x',metric='heat',unit='kW',mode='interval')
    for rows in ['2026-01-01T01:00;1\n2026-01-01T01:00;2','2026-01-01T01:00;1\n2026-01-01T01:30;2']:
        u=inv.upload(doc.id,'test.csv',('time;value\n'+rows).encode())
        with pytest.raises(ValueError):inv.import_series(doc.id,mapping(u['id']))


def test_xlsx_real_dates_and_long_entity_filter(sample):
    from openpyxl import Workbook
    doc,_,_=sample;b=Workbook();ws=b.active;ws.append(['time','entity','value'])
    for i in range(2):
        ws.append([datetime(2026,1,1,i),'meter',10+i]);ws.append([datetime(2026,1,1,i),'temperature',20+i])
    raw=io.BytesIO();b.save(raw);u=inv.upload(doc.id,'export.xlsx',raw.getvalue())
    body=mapping(u['id']);body.channels[0].mode='counter';body.channels[0].filter_column='entity';body.channels[0].filter_value='meter'
    state=inv.import_series(doc.id,body)
    assert inv.datasets(doc.id,state)[0]['channels'][0]['records'][0]['value']==1


def test_comparison_requires_same_energy_boundary_and_uses_covered_hours(sample,monkeypatch):
    doc,_,_=sample;monkeypatch.setattr(inv,'reference',reference)
    u=inv.upload(doc.id,'heat.csv',b'time,value\n2026-01-01T01:00:00+01:00,2\n2026-01-01T03:00:00+01:00,4\n')
    state=inv.import_series(doc.id,mapping(u['id']));r=inv.analyze(doc,state)
    c=r['summary']['comparison'];assert c['measured']==6 and c['model_heat_kwh']==2 and c['difference_kwh']==[4,4]
    assert c['comparable'] and c['weather_matched'] is False
    assert r['summary']['coverage']['percent']==66.7
    # A gas meter containing DHW is never relabelled as space heat, even with efficiency.
    state=inv.read_state(doc.id);data=inv.datasets(doc.id,state)[0];data['channels'][0]['metric']='gas_total'
    p=inv.directory(doc.id)/u['id']/'normalized.json';p.write_text(json.dumps(data))
    state['config'].update(heat_per_input_low=.8,heat_per_input_high=.95,conversion_note='Assumed gas efficiency')
    r=inv.analyze(doc,state);assert not r['summary']['comparison']['comparable'] and r['summary']['comparison']['difference_kwh'] is None
    assert any(h['id']=='dhw' for h in r['hypotheses'])
    data['channels'][0]['metric']='gas_heating';data['channels'][0]['unit']='m3';p.write_text(json.dumps(data))
    assert inv.analyze(doc,state)['summary']['comparison']['heat_estimate_kwh'] is None
    state['config']['gas_kwh_m3']=10
    r=inv.analyze(doc,state);assert r['summary']['comparison']['heat_estimate_kwh']==[48,57]
    data['channels'][0]['scope']='living';p.write_text(json.dumps(data))
    assert not inv.analyze(doc,state)['summary']['comparison']['comparable']


def test_unavailable_persists_conflict_is_guarded_and_no_model_mutation(sample,monkeypatch):
    doc,client,url=sample;monkeypatch.setattr(inv,'reference',reference)
    before=store.get(doc.id).model_dump_json();assert client.get(url).status_code==200
    with store.connect() as c:assert c.execute('select count(*) from investigations').fetchone()[0]==0
    body=dict(version=0,hypothesis_id='meter_boundary',status='unavailable',note='Fakturu zatím nemám.')
    r=client.post(url+'/decision',json=body);assert r.status_code==200,r.text
    assert not any(h['id']=='meter_boundary' for h in r.json()['next_steps'])
    assert any(h['id']=='meter_boundary' for h in r.json()['unavailable'])
    body['status']='checking';assert client.post(url+'/decision',json=body).status_code==409
    assert store.get(doc.id).model_dump_json()==before


def test_window_overlap_needs_same_room_and_fresh_signals():
    def ch(metric,scope,points):return dict(id=metric+scope,metric=metric,scope=scope,cadence_seconds=60,records=[dict(t=t,value=v) for t,v in points])
    # Ten minutes; regular samples validate continuous observations.
    points=[(t,1) for t in range(0,601,60)]
    w=ch('window_open','living',points);h=ch('heating_on','living',points)
    result=inv.overlaps([w,h],0,600);assert len(result)==1 and result[0]['minutes']==10
    assert inv.overlaps([w,ch('heating_on','building',points)],0,600)==[]
    assert inv.overlaps([w,ch('heating_on','bedroom',points)],0,600)==[]
    assert inv.overlaps([ch('window_open','building',points),ch('heating_on','building',points)],0,600)==[]
    assert inv.overlaps([ch('window_open','living',[(0,1)]),h],0,600)==[]


def test_invoice_candidates_confirmation_and_no_invented_daily_profile(sample,monkeypatch):
    import fitz
    doc,client,url=sample;monkeypatch.setattr(inv,'reference',reference)
    pdf=fitz.open();page=pdf.new_page();page.insert_text((60,60),'Total consumption: 2.5 MWh\nPeriod 01.01.2026 - 31.01.2026')
    raw=pdf.tobytes();pdf.close();u=client.post(url+'/uploads',files={'file':('invoice.pdf',raw)}).json()
    assert u['kind']=='invoice' and u['candidates'][0]['value']==2.5
    assert u['period_candidates'][0]['start']=='2026-01-01' and u['period_candidates'][0]['end_inclusive']=='2026-01-31'
    assert client.get(url+'/uploads/'+u['id']+'/page/1').headers['content-type']=='image/png'
    assert not inv.read_state(doc.id)['datasets']
    body=dict(version=0,upload_id=u['id'],start='2026-01-01',end='2026-02-01',metric='gas_total',value=2.5,unit='MWh',page=1,note='Confirmed total and inclusive billing period.')
    r=client.post(url+'/invoice',json=body);assert r.status_code==200,r.text
    assert r.json()['summary']['comparison']['measured']==2500
    assert not r.json()['summary']['daily'] and r.json()['summary']['coverage']['coarse']
    package=client.get(url+'/package');assert package.status_code==200
    with zipfile.ZipFile(io.BytesIO(package.content)) as z:
        manifest=json.loads(z.read('manifest.json'))
        assert all(inv.digest(z.read(name))==item['sha256'] for name,item in manifest.items())
        assert z.read('measurements/'+u['id']+'/original.pdf')==raw


def test_project_isolation(sample):
    doc,client,url=sample;other=store.save(demo_document('another-house'))
    u=inv.upload(doc.id,'data.csv',b'time,value\n2026-01-01,1\n')
    assert client.get('/api/projects/'+other.id+'/investigation/uploads/'+u['id']).status_code==404
    assert client.get(url+'/uploads/../../projects.sqlite3').status_code!=200


def test_local_endpoints_reject_public_hosts_credentials_and_control_paths(monkeypatch):
    def resolve(host,*args,**kwargs):return [(socket_family,None,None,None,(host,8123))]
    socket_family=2;monkeypatch.setattr(sources.socket,'getaddrinfo',resolve)
    assert sources.local_url('http://192.168.1.5:8123')=='http://192.168.1.5:8123'
    for url in ['https://8.8.8.8','http://169.254.169.254','http://user:pass@192.168.1.5','http://192.168.1.5/api/services','file:///tmp/file']:
        with pytest.raises(ValueError):sources.local_url(url)


def test_home_assistant_live_readonly_credentials_and_telemetry(sample,monkeypatch):
    doc,client,url=sample;monkeypatch.setattr(sources,'local_url',lambda u:u)
    ch=inv.Channel(column='sensor.gas',metric='gas_total',unit='m3',mode='counter')
    cfg=sources.configure(doc.id,sources.Connection(kind='home_assistant',url='http://127.0.0.1:8123',token='test-secret-ONLY',channels=[ch]))
    assert 'test-secret' not in json.dumps(sources.listing(doc.id))
    assert b'test-secret' not in sources.secret_path(doc.id,cfg['id']).read_bytes()
    assert sources.secret_path(doc.id,cfg['id']).stat().st_mode&0o777==0o600
    calls=[]
    def request(c,path,params=None):
        calls.append(path)
        return [dict(entity_id='sensor.gas',state='10',attributes={'unit_of_measurement':'m³','friendly_name':'Plyn'})]
    monkeypatch.setattr(sources,'request',request)
    assert sources.catalog(doc.id,cfg['id'])['entities'][0]['id']=='sensor.gas'
    sources.add_points(cfg,[('sensor.gas',1000,10),('sensor.gas',1060,10.1)])
    live=sources.live_datasets(doc.id);assert live[0]['channels'][0]['records'][0]['value']==pytest.approx(.1)
    assert calls==['/api/states']
    package=client.get(url+'/package')
    with zipfile.ZipFile(io.BytesIO(package.content)) as z:
        assert not any('credential' in n or n.endswith('.enc') for n in z.namelist())
        assert all(b'test-secret' not in z.read(n) for n in z.namelist())
        assert any(n.startswith('api-measurements/') for n in z.namelist())


def test_home_assistant_history_uses_selected_entities_and_preserves_unknown_gaps(sample,monkeypatch):
    doc,_,_=sample;monkeypatch.setattr(sources,'local_url',lambda u:u)
    ch=inv.Channel(column='sensor.temp',metric='temperature_indoor',unit='C',mode='state',scope='living')
    cfg=sources.configure(doc.id,sources.Connection(kind='home_assistant',url='http://127.0.0.1:8123',token='secret',channels=[ch]))
    observed=[]
    def request(c,path,params):
        observed.append((path,params))
        return [[dict(entity_id='sensor.temp',last_changed='2026-01-01T00:00:00Z',state='20'),dict(last_changed='2026-01-01T00:30:00Z',state='unavailable'),dict(last_changed='2026-01-01T01:00:00Z',state='21')]]
    monkeypatch.setattr(sources,'request',request)
    sources.history(doc.id,cfg['id'],'2026-01-01T00:00:00Z','2026-01-01T02:00:00Z')
    with store.connect() as c:rows=c.execute('select time,value from telemetry order by time').fetchall()
    a=inv.timestamp('2026-01-01T00:30:00Z');b=inv.timestamp('2026-01-01T01:00:00Z')
    assert not [r for r in rows if a<=r[0]<b and r[1] is not None]
    ch=sources.live_datasets(doc.id)[0]['channels'][0]
    assert not [segment for segment in inv.segments(ch,a,b) if segment[1]>a]
    assert observed[0][1]['filter_entity_id']=='sensor.temp'


def test_loxone_binary_states_and_encryption():
    raw=struct.pack('<IHH',0x12345678,0x1234,0xabcd)+bytes.fromhex('1122334455667788')
    uid='12345678-1234-abcd-1122334455667788'
    assert sources.lx_values(raw+struct.pack('<d',21.5))=={uid:21.5}
    with pytest.raises(ValueError):sources.lx_values(b'invalid')
    from urllib.parse import unquote
    import base64
    from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
    s=sources.LoxoneSession({});s.key=bytes(32);s.iv=bytes(16);s.salt='test'
    encrypted=s.encrypt('jdev/sys/getkey2/user')
    dec=Cipher(algorithms.AES(s.key),modes.CBC(s.iv)).decryptor()
    plaintext=dec.update(base64.b64decode(unquote(encrypted.split('/enc/')[1])))+dec.finalize()
    assert plaintext.rstrip(b'\0')==b'salt/test/jdev/sys/getkey2/user'


def test_upload_suggests_cadence_without_changing_confirmation(sample):
    doc,_,_=sample
    u=inv.upload(doc.id,'quarter-hour.csv',b'timestamp,heat_kwh\n2026-01-01T00:15,1\n2026-01-01T00:30,1\n2026-01-01T00:45,1\n')
    assert u['suggested_timestamp_column']=='timestamp' and u['suggested_interval_minutes']==15
    assert inv.read_state(doc.id)['version']==0


def test_diagnostic_changes_with_gap_and_does_not_blame_meter_for_missing_model(sample,monkeypatch):
    doc,_,_=sample;monkeypatch.setattr(inv,'reference',reference)
    u=inv.upload(doc.id,'data.csv',b'time,value\n2026-01-01T01:00:00+01:00,1\n2026-01-01T02:00:00+01:00,1\n')
    state=inv.import_series(doc.id,mapping(u['id']))
    result=inv.analyze(doc,state)
    assert result['summary']['comparison']['assessment']=='overlap_or_close'
    assert any(h['id']=='verification' for h in result['hypotheses'])
    state['config'].update(heat_per_input_low=.8,heat_per_input_high=.95,conversion_note='User assumption')
    data=inv.datasets(doc.id,state)[0]
    for p in data['channels'][0]['records']:p['value']=4
    (inv.directory(doc.id)/u['id']/'normalized.json').write_text(json.dumps(data))
    result=inv.analyze(doc,state);assert result['summary']['comparison']['assessment']=='above_model'
    assert any(h['id']=='model_gap' for h in result['hypotheses'])
    monkeypatch.setattr(inv,'reference',lambda doc:(dict(available=False,current=False),{}))
    result=inv.analyze(doc,state)
    assert result['summary']['comparison']['reason']=='Reference zatím chybí'
    assert not any(h['id']=='meter_boundary' for h in result['hypotheses'])
