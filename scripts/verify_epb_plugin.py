"""Exercise all five EPB tools through the installed plugin, then replay ZIP."""
import argparse
import asyncio
import gzip
import json
from pathlib import Path

from rebuild_operation import execute
from replay_epb_research import replay

ROOT=Path(__file__).resolve().parents[1]


async def verify(plugin,project,revision):
    case=json.loads(gzip.decompress((ROOT/'validation/penb/epb-2026/SFHn-research-input.json.gz').read_bytes()))
    calls=[('get_epb_research_workbench',dict(project_id=project)),
        ('calculate_epb_ground_slab',dict(case=case['ground'])),
        ('calculate_epb_research_zone',dict(case=case,include_hourly=False)),
        ('calculate_epb_research_building',dict(case_file=str(ROOT/'validation/penb/epb-2026/MuZo-input.json.gz'),include_hourly=False)),
        ('run_epb_research',dict(project_id=project,expected_revision=revision,case_id='MuZo',heating_offset_k=-2))]
    receipts=[]
    for tool,args in calls:receipts.append(await execute(plugin,tool,args))
    job_id=receipts[-1]['result']['id']
    for _ in range(20):
        job_receipt=await execute(plugin,'get_job',dict(job_id=job_id))
        job=job_receipt['result']
        if job['status'] not in ['running','queued']:break
        await asyncio.sleep(.5)
    if job['status']!='complete':raise ValueError('EPB plugin job failed: '+str(job))
    receipts.append(job_receipt)
    assert job['result']['heating_change_kwh']<0
    assert not job['result']['can_issue'] and not job['result']['energyplus_used']
    archive=ROOT/'data/epb-research'/project/job_id/'replay.zip'
    repeated=replay(archive)
    assert repeated['zones_per_case']==3
    version=json.loads((Path(plugin)/'plugin.json').read_text())['version']
    path=ROOT/f'artifacts/epb-research/plugin-{version}-execution.json'
    path.write_text(json.dumps(dict(installed_plugin=str(Path(plugin).resolve()),operations=len(receipts),
        original_project_document_mutated=False,job_id=job_id,replay=repeated,receipts=receipts),ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(receipt=str(path),operations=len(receipts),job_id=job_id,replay=repeated),ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--plugin',required=True);parser.add_argument('--project',required=True);parser.add_argument('--revision',type=int,required=True)
    args=parser.parse_args();asyncio.run(verify(args.plugin,args.project,args.revision))
