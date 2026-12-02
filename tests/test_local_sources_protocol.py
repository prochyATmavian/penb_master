"""Real loopback transports, fake devices; never access a real controller."""
import base64
import hashlib
import hmac
import json
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import unquote,urlsplit
import pytest
from backend import store,local_sources as s,investigation as inv
from backend.models import demo_document


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();return store.save(demo_document('protocol-test'))


def test_real_home_assistant_read_only_http(project):
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            assert self.headers['Authorization']=='Bearer test-HA-only'
            requests.append(self.path)
            if urlsplit(self.path).path=='/api/states':body=[dict(entity_id='sensor.heat',state='100',attributes=dict(unit_of_measurement='kWh',state_class='total_increasing'))]
            else:body=[[dict(entity_id='sensor.heat',state='100',last_changed='2026-01-01T00:00:00Z'),dict(entity_id='sensor.heat',state='103',last_changed='2026-01-01T01:00:00Z')]]
            raw=json.dumps(body).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    try:
        cfg=s.configure(project.id,s.Connection(kind='home_assistant',url=f'http://127.0.0.1:{server.server_port}',token='test-HA-only',channels=[inv.Channel(column='sensor.heat',metric='heat',mode='counter')]))
        assert s.catalog(project.id,cfg['id'])['entities'][0]['id']=='sensor.heat'
        s.poll(project.id,cfg['id']);s.history(project.id,cfg['id'],'2026-01-01T00:00:00Z','2026-01-01T01:00:00Z')
        live=s.live_datasets(project.id);assert sum(r['value'] for r in live[0]['channels'][0]['records'])==3, {'live':live,'requests':requests}
        assert all(path.startswith(('/api/states','/api/history/period/')) for path in requests)
    finally:server.shutdown();server.server_close();worker.join(timeout=2)


def test_real_loxone_encrypted_jwt_structure_status_and_token_reuse(project):
    from websockets.sync.server import serve
    from cryptography.hazmat.primitives.asymmetric import rsa,padding
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    public=private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    uid='12345678-1234-abcd-1122334455667788';events=[];issued=[]
    def process(connection,request):
        if request.path=='/jdev/sys/getPublicKey':return connection.respond(200,json.dumps({'LL':{'value':public,'Code':'200'}}))
    def handler(ws):
        key=iv=None
        def reply(value):
            raw=json.dumps({'LL':{'Code':'200','value':value}});ws.send(bytes([3,0,0,0])+struct.pack('<I',len(raw)));ws.send(raw)
        for command in ws:
            if command.startswith('jdev/sys/keyexchange/'):
                data=private.decrypt(base64.b64decode(unquote(command.split('/keyexchange/')[1])),padding.PKCS1v15()).decode();k,v=data.split(':');key=bytes.fromhex(k);iv=bytes.fromhex(v);events.append('keyexchange');reply('ok')
            elif command.startswith('jdev/sys/getkey2/'):
                events.append('getkey2');reply(dict(key='ab'*16,salt='test-salt',hashAlg='SHA256'))
            elif command=='jdev/sys/getkey':events.append('getkey');reply('cd'*16)
            elif command.startswith('jdev/sys/enc/'):
                dec=Cipher(algorithms.AES(key),modes.CBC(iv)).decryptor();raw=dec.update(base64.b64decode(unquote(command.split('/enc/')[1])))+dec.finalize();plain=raw.rstrip(b'\0').decode().split('/',2)[2]
                if plain.startswith('jdev/sys/getjwt/'):
                    parts=plain.split('/');pw=hashlib.sha256(b'test-password:test-salt').hexdigest().upper();expected=hmac.new(bytes.fromhex('ab'*16),('test-user:'+pw).encode(),hashlib.sha256).hexdigest()
                    assert parts[3]==expected and parts[4]=='test-user'
                    issued.append(1);events.append('getjwt');reply(dict(token='fake-jwt-for-test',validUntil=int(time.time())-1230768000+3600))
                elif plain.startswith('authwithtoken/'):
                    expected=hmac.new(bytes.fromhex('cd'*16),b'fake-jwt-for-test',hashlib.sha256).hexdigest();assert plain.split('/')[1]==expected;events.append('authwithtoken');reply('ok')
                else:raise AssertionError('Unexpected encrypted command')
            elif command=='data/LoxAPP3.json':
                events.append('structure');ws.send(json.dumps(dict(rooms={},controls={'control':dict(name='Heat meter',type='InfoOnlyAnalog',states={'value':uid})})))
            elif command=='jdev/sps/enablebinstatusupdate':
                events.append('subscribe');reply('ok');raw=struct.pack('<IHH',0x12345678,0x1234,0xabcd)+bytes.fromhex('1122334455667788')+struct.pack('<d',123.5);ws.send(bytes([3,2,0,0])+struct.pack('<I',len(raw)));ws.send(raw)
            else:raise AssertionError('Unexpected write or command: '+command.split('/')[0])
    with serve(handler,'127.0.0.1',0,process_request=process,logger=__import__('logging').getLogger('test-loxone')) as server:
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        port=server.socket.getsockname()[1]
        cfg=s.configure(project.id,s.Connection(kind='loxone',url=f'http://127.0.0.1:{port}',username='test-user',password='test-password',channels=[inv.Channel(column=uid,metric='heat',mode='counter')]))
        try:
            assert s.catalog(project.id,cfg['id'])['entities'][0]['id']==uid
            result=s.poll(project.id,cfg['id']);assert result['points']==1
            assert issued==[1] and 'authwithtoken' in events and 'subscribe' in events
            assert not any(e in events for e in ['on','off','set','control'])
        finally:server.shutdown();worker.join(timeout=2)
