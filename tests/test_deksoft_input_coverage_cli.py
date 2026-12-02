"""Coverage CLI must not let a successful partial field receipt close a building."""
import json
from copy import deepcopy
from pathlib import Path

from integrations.deksoft.cli import main
from test_deksoft_input_coverage import fixture


def run(tmp_path, args, out='result'):
    paths=[]
    for name,value in zip(['coverage','prepared','plan','capture'],args):
        p=tmp_path/(name+'.json');p.write_text(json.dumps(value));paths.append(p)
    argv=['verify-coverage','--manifest',str(paths[0]),'--input',str(paths[1]),
        '--plan',str(paths[2]),'--capture',str(paths[3]),'--output',str(tmp_path/out)]
    code=main(argv)
    return code,json.loads((tmp_path/out/'coverage-verification.json').read_text())


def test_full_declared_coverage_is_recorded_but_never_claims_norms_or_issue(tmp_path):
    code,r=run(tmp_path,fixture())
    assert code==0 and r['input_coverage_complete'] is True
    record=json.loads((tmp_path/'result/manifest.json').read_text())
    assert record['automated_vendor_action'] is False
    assert record['vendor_calculation_performed'] is False
    assert record['live_vendor_verified'] is False
    assert r['can_issue'] is False and r['whole_penb_verified'] is False
    assert set(record['selected_inputs'])=={'coverage-input.json','prepared-input.json','plan-input.json','capture-input.json'}


def test_successful_basic_readback_cannot_pass_whole_coverage_cli(tmp_path):
    args=fixture(['basic'])
    code,r=run(tmp_path,args)
    assert code==2 and r['input_coverage_complete'] is False
    assert r['saved_readback_verification']['status']=='verified'
    assert any(s['id']=='heating_generation' and s['status']=='blocked' for s in r['sections'])


def test_different_case_is_rejected_without_reusing_prior_record(tmp_path):
    args=list(deepcopy(fixture()));args[0]['case_id']='other-case'
    code,r=run(tmp_path,args)
    assert code==2 and r['input_coverage_complete'] is False
    assert any(x['code']=='binding.case_id' for x in r['global_blockers'])
    assert main(['verify-coverage','--manifest',str(tmp_path/'coverage.json'),'--input',str(tmp_path/'prepared.json'),
        '--plan',str(tmp_path/'plan.json'),'--capture',str(tmp_path/'capture.json'),'--output',str(tmp_path/'result')])==2


def test_malformed_coverage_is_preserved_with_blocked_receipt(tmp_path):
    args=list(fixture());args[0]['unknown_unreviewed_override']=True
    code,r=run(tmp_path,args)
    assert code==2 and r['input_coverage_complete'] is False
    assert (tmp_path/'result/coverage-input.json').is_file()
    assert r['global_blockers'][0]['code']=='cli.input_invalid'


def test_schema_exposes_coverage_without_vendor_access(tmp_path):
    assert main(['schema','--output',str(tmp_path/'schemas')])==0
    r=json.loads((tmp_path/'schemas/schemas.json').read_text())
    assert 'WorkflowCoverage' in r
    assert len(r['WorkflowCoverage']['required_section_ids'])==33
