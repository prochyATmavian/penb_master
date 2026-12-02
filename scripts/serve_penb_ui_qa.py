"""Read-only UI harness over synthetic QA output; no production database."""
import argparse,json
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def serve(folder,port):
    result=json.loads((folder/'result.json').read_text())
    result['files']={k:'/files/'+k for k in result['files']}
    state=dict(workflow=result['evidence_workflow'],standards_access_review=result.get('standards_access_review'),
        runs=[dict(id='synthetic-ui',status='complete',current_model=True,current_implementation=True,result=result)])
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><title>RE:BUILD – syntetická kontrola rozhraní PENB</title><style>body{font:16px/1.5 system-ui;max-width:1150px;margin:30px auto;padding:20px;color:#203e39}table{border-collapse:collapse;width:100%}td,th{padding:10px;border-bottom:1px solid #cbd8d2;text-align:left}details{border:1px solid #cbd8d2;margin:15px 0;padding:15px}pre{white-space:pre-wrap}a{color:#186457}.penb-alert{background:#fff1d1;padding:12px}.penb-path{display:flex;gap:30px}.penb-path article{flex:1}.penb-path span{display:block;font-size:12px}.penb-path strong{font-size:25px}</style><h1>Syntetická kontrola rozhraní PENB</h1><p>Testovací data; nejde o žádnou uloženou budovu uživatele.</p><div id="app"></div><script type="importmap">{"imports":{"vue":"/web/vendor/vue.js"}}</script><script type="module">import{createApp}from'vue';import{PenbAssessment}from'/web/penb-assessment.js';createApp(PenbAssessment,{doc:{id:'ui-qa',revision:1},dirty:false}).mount('#app');</script></html>'''.encode()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path=='/':data=page;mime='text/html; charset=utf-8'
            elif self.path=='/api/projects/ui-qa/penb/assessment':data=json.dumps(state).encode();mime='application/json'
            elif self.path in ['/web/vendor/vue.js','/web/penb-assessment.js']:data=(ROOT/self.path[1:]).read_bytes();mime='text/javascript'
            elif self.path.startswith('/files/') and self.path[7:] in result['files']:
                p=folder/self.path[7:];data=p.read_bytes();mime='application/pdf' if p.suffix=='.pdf' else 'application/json'
            else:self.send_error(404);return
            self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def log_message(self,*args):pass
    print(f'Read-only synthetic UI on http://127.0.0.1:{port}',flush=True)
    HTTPServer(('127.0.0.1',port),Handler).serve_forever()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder',type=Path);p.add_argument('--port',type=int,default=8766);a=p.parse_args();serve(a.folder.resolve(),a.port)
