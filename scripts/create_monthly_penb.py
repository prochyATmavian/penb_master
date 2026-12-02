"""Generate the unsigned A–K document from a prepared, source-reviewed request.

Usage: .venv/bin/python scripts/create_monthly_penb.py PROJECT request.json OUT
Review/register the source facts before use; this command never invents them.
"""
import argparse,hashlib,json,sys,urllib.request,urllib.error
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project');parser.add_argument('request',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if not args.project or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-'for c in args.project):
        parser.error('Neplatné ID projektu.')
    payload=json.loads(args.request.read_text())
    url='http://127.0.0.1:8765/api/projects/'+args.project+'/penb/monthly-document'
    def post(path,body):
        req=urllib.request.Request(url+path,data=json.dumps(body,allow_nan=False).encode(),
            headers={'Content-Type':'application/json'},method='POST')
        with urllib.request.urlopen(req,timeout=120)as response:return response.read()
    result=json.loads(post('',payload))
    if not result['content_complete']:
        for item in result['missing']:print(item['section']+': '+item['question']+' ['+item['path']+']')
        return 2
    names=('penb.pdf','podklady.zip','protocol.json','verification.json')
    args.output.mkdir(parents=True,exist_ok=True)
    if any((args.output/name).exists()for name in names):raise ValueError('Výstup již existuje; použijte novou složku.')
    pdf=post('/pdf',payload);archive=post('/bundle',payload)
    verification=json.loads(post('/verify',dict(request=payload,protocol_sha256=result['protocol_sha256'],
        pdf_sha256=hashlib.sha256(pdf).hexdigest())))
    (args.output/'penb.pdf').write_bytes(pdf);(args.output/'podklady.zip').write_bytes(archive)
    for name,value in [('protocol.json',result['protocol']),('verification.json',verification)]:
        (args.output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    print(str(args.output/'penb.pdf'))
    print('Nepodepsaný podklad; odborné převzetí a evidence ENEX zůstávají samostatnými kroky.')
    return 0


if __name__=='__main__':
    try:sys.exit(main())
    except urllib.error.HTTPError as error:
        print(error.read().decode(),file=sys.stderr);sys.exit(1)
