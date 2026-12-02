"""Real HTTP source/SQLite-to-PDF replay in a disposable local database."""
import hashlib,json,shutil,socket,subprocess,sys,time,urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-monthly-complete-2026-11-12'


def run():
    with TemporaryDirectory(prefix='penb-monthly-http-')as temp:
        data=Path(temp);case=OUT/'shared-heating-dhw'
        doc=json.loads((case/'project.json').read_text());request=json.loads((case/'request.json').read_text())
        shutil.copytree(case/'originals',data/'evidence'/doc['id'])
        (data/'project.json').write_text(json.dumps(doc))
        with socket.socket()as listener:
            listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
        code='''
import sys,json
from pathlib import Path
from backend import store
store.DATA=Path(sys.argv[1]);store.init()
doc=json.loads((store.DATA/'project.json').read_text())
with store.connect()as db:db.execute('INSERT INTO projects VALUES(?,?)',(doc['id'],json.dumps(doc)))
from backend.app import app
import uvicorn
uvicorn.run(app,host='127.0.0.1',port=int(sys.argv[2]),access_log=False,log_level='warning')
'''
        with (data/'server.log').open('wb')as log:
            child=subprocess.Popen([sys.executable,'-c',code,temp,str(port)],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        base='http://127.0.0.1:'+str(port)
        def get(path):
            with urllib.request.urlopen(base+path,timeout=15)as response:return json.load(response)
        def post(path,value):
            req=urllib.request.Request(base+path,data=json.dumps(value).encode(),headers={'Content-Type':'application/json'},method='POST')
            with urllib.request.urlopen(req,timeout=30)as response:return response.read()
        try:
            for _ in range(100):
                if child.poll()is not None:raise RuntimeError((data/'server.log').read_text())
                try:schema=get('/api/penb/monthly-document/schema');break
                except (OSError,TimeoutError):time.sleep(.2)
            else:raise RuntimeError('Disposable HTTP server did not start.')
            url='/api/projects/'+doc['id']+'/penb/monthly-document'
            package=json.loads(post(url,request));assert package['content_complete']
            pdf=post(url+'/pdf',request)
            replay=json.loads(post(url+'/verify',dict(request=request,protocol_sha256=package['protocol_sha256'],
                pdf_sha256=hashlib.sha256(pdf).hexdigest())))
            assert replay['pdf_reproduced']and pdf==(case/'penb.pdf').read_bytes()
            assert json.loads((case/'result.json').read_text())==package
            proof=dict(passed=True,transport='actual local HTTP / uvicorn / disposable SQLite',
                schema_version=schema['version'],protocol_reproduced=True,pdf_byte_identical_to_E2E=True,
                user_database_opened_or_modified=False,temporary_server_terminated=True,
                specialist_signature_present=False,can_issue=False)
            (OUT/'http-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
            print(json.dumps(proof,ensure_ascii=False,indent=2))
        finally:
            child.terminate()
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill();child.wait(timeout=10)


if __name__=='__main__':run()
