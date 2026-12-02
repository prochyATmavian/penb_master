"""Audit and replay EVERY emitted annual fixture in one frozen engine."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.audit_penb_e2e_outputs import audit


def run(regression,http,output):
    output.mkdir(parents=True,exist_ok=False)
    start=time.monotonic()
    while not (regression/'execution.json').exists():
        if time.monotonic()-start>2400:raise RuntimeError('Regresní sada nedokončila výstupy do40minut.')
        time.sleep(2)
    execution=json.loads((regression/'execution.json').read_text())
    if execution['exit_code'] or not execution['source_unchanged']:raise RuntimeError('Regresní sada neprošla na neměnném backendu.')
    documents=sorted((regression/'annual-documents').glob('*/result.json'))
    if len(documents)!=15:raise RuntimeError('Změnila se očekávaná úplná matice15různých ročních zkoušek; revidovat rozsah místo tichého vynechání.')
    frozen=http/'frozen-engine'
    recorded=json.loads((http/'download/result.json').read_text())
    environment=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1')
    rows=[]
    for path in documents:
        result=json.loads(path.read_text())
        if result['source_hashes']!=recorded['source_hashes'] or result['implementation_sha256']!=recorded['implementation_sha256']:
            raise RuntimeError('Matice nepatří stejnému zaznamenanému enginu.')
        qa=audit(path.parent,output/'pdf-and-sums'/path.parent.name)
        rows.append(dict(case=path.parent.name,archive=str(path.parent/'replay.zip'),
            archive_sha256=hashlib.sha256((path.parent/'replay.zip').read_bytes()).hexdigest(),
            checks=qa['numerical_checks'],pages=qa['page_count'],output_audit_passed=qa['passed']))
    def replay(row):
        case=output/row['case'];case.mkdir()
        p=subprocess.run([str(ROOT/'.venv/bin/python'),str(frozen/'scripts/replay_penb_assessment.py'),row['archive']],
            cwd=frozen,env=environment,capture_output=True,text=True,timeout=900)
        (case/'stdout.txt').write_text(p.stdout);(case/'stderr.txt').write_text(p.stderr)
        result=json.loads(p.stdout) if p.returncode==0 else dict(status='failed',error=p.stderr[-3000:])
        return dict(**row,replay_exit_code=p.returncode,replay=result,passed=row['output_audit_passed'] and p.returncode==0)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(replay,rows))
    report=dict(passed=all(r['passed'] for r in results),cases=results,annual_documents=len(results),
        annual_variants=sum(r['replay'].get('cases',0) for r in results),hours_per_variant=8760,
        numerical_output_checks=sum(r['checks'] for r in results),pages=sum(r['pages'] for r in results),
        visual_review_scope='Page boundaries checked for all matrix PDFs; separate full visual review of the principal HTTP PDF',
        same_frozen_engine_for_every_case=True,complete_penb_accepted=False,can_issue=False)
    (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'}),flush=True)
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--regression',type=Path,required=True)
    p.add_argument('--http',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    raise SystemExit(run(a.regression.resolve(),a.http.resolve(),a.output.resolve()))
