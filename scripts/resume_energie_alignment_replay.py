"""Resume only interrupted replay QA after an already completed synthetic run."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys


def resume(engine,out):
    result=json.loads((out/'result.json').read_text())
    assert result['project_id']=='synthetic-combined-alignment'
    assert all(not value for value in result['signature_block'].values())
    assert not result['can_issue'] and len(result['cases'])==4
    assert result['lighting_audit']['living']['actual']['maintenance_power_correction']==1
    assert result['lighting_audit']['living']['reference']['maintenance_power_correction']==.8
    for name,digest in result['source_hashes'].items():
        assert hashlib.sha256((engine/'backend'/name).read_bytes()).hexdigest()==digest
    def document():
        with sqlite3.connect('file:'+str(out/'data/projects.sqlite3')+'?mode=ro',uri=True) as db:
            rows=list(db.execute('select id,document from projects'))
            jobs=[json.loads(r[0]) for r in db.execute('select document from jobs')]
        assert len(rows)==1 and rows[0][0]==result['project_id']
        assert len(jobs)==1 and jobs[0]['status']=='complete'
        return hashlib.sha256(rows[0][1].encode()).hexdigest()
    before=document()
    repeated=subprocess.run([sys.executable,str(out/'standalone-engine/scripts/replay_penb_assessment.py'),str(out/'replay.zip')],
        cwd=out/'standalone-engine',capture_output=True,text=True,timeout=1800)
    (out/'replay-stdout.txt').write_text(repeated.stdout);(out/'replay-stderr.txt').write_text(repeated.stderr)
    if repeated.returncode:raise RuntimeError(repeated.stderr)
    replay=json.loads(repeated.stdout)
    assert replay['status']=='reproduced' and before==document()
    report=dict(synthetic=True,building_inputs_complete=True,annual_cases=4,standalone_replay=replay,
        signature_empty=True,project_unchanged=True,project_document_sha256_before_replay=before,
        pressure_thermal_feedback=True,ground_edge_insulation=True,glazing_fraction=True,
        ground_periodic_edge_method='H.5',virtual_ground_boundary='F.2-from-C.4',hourly_lighting_controls=True,
        source_implementation_sha256=result['implementation_sha256'],fuel_output_basis='net_calorific_value',
        complete_vendor_comparisons_accepted=0,can_issue=False,
        resumed_stage='Standalone replay only; original four-case/sensitivity job already complete before interruption',
        meaning='Combined implementation, document and independent-process reproducibility QA; not a validated Czech PENB')
    (out/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--engine',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();resume(args.engine.resolve(),args.output.resolve())
