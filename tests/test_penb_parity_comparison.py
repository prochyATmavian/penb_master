"""Production comparison guards, with explicitly synthetic8760 source fixtures."""
import copy
import csv
from datetime import datetime,timedelta
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
from scripts.compare_penb_parity import compare_manifests,ParityError

ROOT=Path(__file__).resolve().parents[1]

def dump(p,data):p.write_text(json.dumps(data,indent=2)+'\n');return sha(p)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def ref(p):return {'path':str(p),'sha256':sha(p)}
def data(p):return json.loads(p.read_text())
def write_csv(path,values,unit='W'):
    start=datetime(2001,1,1)
    with path.open('w',newline='')as f:
        writer=csv.writer(f);writer.writerow(['hour','month','hour_ending','value['+unit+']'])
        for i,value in enumerate(values):
            date=start+timedelta(hours=i);writer.writerow([i+1,date.month,date.hour+1,value])


def fixture(tmp_path,*,purposes=('actual','classification','requirement'),values=None,kind='justified_numerical_bound',prebound=True):
    values=list(values)if values is not None else[1000.]*8760
    source=tmp_path/'synthetic-bounds.json';dump(source,{'scope':'TEST FIXTURE ONLY','absolute_bound':0,'meaning':'Exact arithmetic equality for same synthetic numbers; not a ČSN tolerance.'})
    kernel=tmp_path/'kernel.py';kernel.write_text('# synthetic engine witness, not executable\n')
    source_manifest=tmp_path/'sources.json';dump(source_manifest,{'kernel.py':sha(kernel)})
    bindings={k:hashlib.sha256(k.encode()).hexdigest()for k in ['contract_sha256','climate_sha256','clock_sha256','methods_sha256']}
    proof=tmp_path/'equivalence.json';dump(proof,{'status':'verified','case_id':'SYNTHETIC-CONTROL','left_run_id':'L','right_run_id':'R','left_input_binding':bindings,'right_input_binding':bindings,'purposes':list(purposes),'unresolved':[],'source_reviews':[{**ref(source),'locator':'Synthetic exact source witness, not independent building proof.'}]})
    policy=tmp_path/'policy.json'
    dump(policy,{'schema':'penb-parity-policy-v1','declared_at':'2026-10-26T08:00:00+00:00','required_purposes':list(purposes),
      'input_equivalence_evidence':ref(proof),'quantities':{'heating_need':{'dimension':'energy','unit':'Wh','aggregation':'sum'}},
      'expected_runs':{'left':{'run_id':'L','tool_version':'synthetic1','implementation_sha256':'a'*64},'right':{'run_id':'R','tool_version':'synthetic1','implementation_sha256':'a'*64}},
      'tolerances':{'heating_need':{'unit':'Wh','source':{**ref(source),'locator':'Synthetic numerical exactness for guard tests','kind':kind},'hourly':{'absolute':0},'monthly':{'absolute':0},'annual':{'absolute':0}}}})
    paths=[]
    for side,name in [('L','left'),('R','right')]:
        output=tmp_path/(name+'.csv');write_csv(output,values)
        series={'format':'csv','artifact':ref(output),'hour_column':'hour','month_column':'month','hour_ending_column':'hour_ending','value_column':'value[W]','unit':'W'}
        manifest={'schema':'penb-parity-run-v1','run_id':side,'case_id':'SYNTHETIC-CONTROL','tool':'rebuild','tool_version':'synthetic1',
          'execution':{'kind':'executed','started_at':'2026-10-26T09:00:00+00:00','finished_at':'2026-10-26T09:01:00+00:00','predeclared_policy_sha256':sha(policy)if prebound else None},
          'engine':{'version':'synthetic1','implementation_sha256':'a'*64,'source_manifest':{**ref(source_manifest),'root':str(tmp_path)}},
          'input_binding':copy.deepcopy(bindings),'clock':{'hours':8760,'year':2001,'time_basis':'local_standard','interval_hours':1,'hour_label':'hour_ending','daylight_saving':False},
          'purposes':{purpose:{'semantic_input_sha256':hashlib.sha256(purpose.encode()).hexdigest(),'series':{'heating_need':series}}for purpose in purposes}}
        path=tmp_path/(name+'.json');dump(path,manifest);paths.append(path)
    return paths[0],paths[1],policy


def set_series_artifact(manifest,artifact,**spec):
    m=data(manifest)
    for purpose in m['purposes'].values():
        purpose['series']['heating_need']={'artifact':ref(artifact),**spec}
    dump(manifest,m)


def test_complete_separate_purposes_and_all_aggregates(tmp_path):
    left,right,policy=fixture(tmp_path)
    result=compare_manifests(left,right,policy)
    assert result['status']=='within_predeclared_source_bound'
    assert result['input_equivalence']['status']=='verified_for_declared_scope'
    assert [c['purpose']for c in result['comparisons']]==['actual','classification','requirement']
    for row in result['comparisons']:
        assert row['hours']==8760 and len(row['monthly'])==12
        assert row['annual_kwh']['left']==8760
        assert row['hourly']['max_abs']==row['hourly']['rms']==row['hourly']['sum_abs']==0
        assert row['peaks']['left']=={'value':1000.,'hour':1}
    assert not result['can_issue']and not result['current_normative_acceptance']and not result['complete_penb_accepted']


def test_climate_difference_is_inconclusive_not_solver_failure(tmp_path):
    left,right,policy=fixture(tmp_path)
    m=data(right);m['input_binding']['climate_sha256']='f'*64;dump(right,m)
    # Authenticated equivalence report must be updated to describe the actual
    # input first. Its differing climate remains an inconclusive semantic input.
    p=data(policy);proof_path=Path(p['input_equivalence_evidence']['path']);proof=data(proof_path)
    proof['right_input_binding']=m['input_binding'];dump(proof_path,proof)
    p['input_equivalence_evidence']=ref(proof_path);dump(policy,p)
    report=compare_manifests(left,right,policy)
    assert report['status']=='inconclusive'
    assert'different_climate_sha256'in report['input_equivalence']['reasons']


@pytest.mark.parametrize('defect',['missing','duplicate','NaN','month','hour_ending','noninteger'])
def test_invalid_hourly_output_is_rejected(tmp_path,defect):
    left,right,policy=fixture(tmp_path)
    path=tmp_path/'right.csv'
    rows=list(csv.reader(path.open()))
    if defect=='missing':rows.pop()
    elif defect=='duplicate':rows[2][0]=rows[1][0]
    elif defect=='NaN':rows[1][3]='NaN'
    elif defect=='month':rows[1][1]='2'
    elif defect=='hour_ending':rows[1][2]='2'
    else:rows[1][0]='1.5'
    with path.open('w',newline='')as f:csv.writer(f).writerows(rows)
    set_series_artifact(right,path,format='csv',hour_column='hour',month_column='month',hour_ending_column='hour_ending',value_column='value[W]',unit='W')
    with pytest.raises(ParityError):compare_manifests(left,right,policy)


def test_stale_raw_artifact_hash_is_rejected(tmp_path):
    left,right,policy=fixture(tmp_path)
    with (tmp_path/'right.csv').open('a')as f:f.write('\n')
    with pytest.raises(ParityError,match='Stale/missing artifact'):compare_manifests(left,right,policy)


def test_engine_source_mismatch_is_rejected_before_numerical_comparison(tmp_path):
    left,right,policy=fixture(tmp_path)
    (tmp_path/'kernel.py').write_text('# different kernel\n')
    with pytest.raises(ParityError,match='Engine/source mismatch'):compare_manifests(left,right,policy)


def test_wrong_implementation_or_vendor_version_is_rejected(tmp_path):
    left,right,policy=fixture(tmp_path)
    m=data(right);m['engine']['implementation_sha256']='b'*64;dump(right,m)
    with pytest.raises(ParityError,match='Engine implementation mismatch'):compare_manifests(left,right,policy)
    m['engine']['implementation_sha256']='a'*64;m['tool_version']='synthetic2';dump(right,m)
    with pytest.raises(ParityError,match='Manifest/version mismatch'):compare_manifests(left,right,policy)


def test_canceling_hourly_errors_never_get_annual_only_pass(tmp_path):
    left,right,policy=fixture(tmp_path)
    values=[1000.]*8760;values[0]+=100;values[1]-=100
    path=tmp_path/'right.csv';write_csv(path,values)
    set_series_artifact(right,path,format='csv',hour_column='hour',month_column='month',hour_ending_column='hour_ending',value_column='value[W]',unit='W')
    result=compare_manifests(left,right,policy)
    assert result['status']=='different'
    row=result['comparisons'][0]
    assert row['annual']['difference']==0 and row['hourly']['max_abs']==100 and row['hourly']['sum_abs']==200
    assert row['hourly']['first_different_hours']==[1,2]
    assert row['checks']=={'hourly':False,'monthly':True,'annual':True}


def test_missing_reference_does_not_silently_narrow_scope(tmp_path):
    left,right,policy=fixture(tmp_path)
    m=data(right);del m['purposes']['requirement'];dump(right,m)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'and result['missing_purposes']==['requirement']
    assert'missing_requirement'in result['input_equivalence']['reasons']


@pytest.mark.parametrize('unit',['degC','kg','Wh'])
def test_wrong_units_are_rejected(tmp_path,unit):
    left,right,policy=fixture(tmp_path)
    m=data(right)
    for purpose in m['purposes'].values():purpose['series']['heating_need']['unit']=unit
    dump(right,m)
    with pytest.raises(ParityError):compare_manifests(left,right,policy)


def test_energy_unit_conversion_is_explicit_and_correct(tmp_path):
    left,right,policy=fixture(tmp_path)
    path=tmp_path/'right.csv';write_csv(path,[1.]*8760,unit='kWh')
    set_series_artifact(right,path,format='csv',hour_column='hour',month_column='month',hour_ending_column='hour_ending',value_column='value[kWh]',unit='kWh')
    result=compare_manifests(left,right,policy)
    assert result['status']=='within_predeclared_source_bound'
    assert result['comparisons'][0]['annual']['difference']==0


def test_missing_equivalence_is_descriptive_even_for_identical_numbers(tmp_path):
    left,right,policy=fixture(tmp_path)
    p=data(policy);del p['input_equivalence_evidence'];dump(policy,p)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'
    assert'missing_reviewed_input_equivalence_evidence'in result['input_equivalence']['reasons']
    assert result['comparisons'][0]['annual']['difference']==0


def test_equivalence_proof_for_other_run_is_rejected(tmp_path):
    left,right,policy=fixture(tmp_path)
    p=data(policy);proof_path=Path(p['input_equivalence_evidence']['path']);proof=data(proof_path);proof['right_run_id']='WRONG';dump(proof_path,proof)
    p['input_equivalence_evidence']=ref(proof_path);dump(policy,p)
    with pytest.raises(ParityError,match='Equivalence proof binds other runs'):compare_manifests(left,right,policy)


@pytest.mark.parametrize('mode',['missing','display','late','historical'])
def test_undeclared_display_late_or_historical_bounds_cannot_accept(tmp_path,mode):
    left,right,policy=fixture(tmp_path,kind='display_precision'if mode=='display'else'justified_numerical_bound',prebound=mode!='missing')
    if mode=='late':
        p=data(policy);p['declared_at']='2026-10-26T10:00:00+00:00';dump(policy,p)
    elif mode=='historical':
        m=data(right);m['execution']['kind']='historical';dump(right,m)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'
    reasons=result['comparisons'][0]['reasons']
    expected={'missing':'left_policy_not_prebound','display':'display_or_unreviewed_bound_not_acceptance','late':'left_policy_declared_after_run','historical':'right_historical_run_not_fresh_paired_execution'}[mode]
    assert expected in reasons


def test_deksoft_xlsx_adapter_uses_explicit_sheet_row_and_columns(tmp_path):
    from openpyxl import Workbook
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    p=tmp_path/'native.xlsx';book=Workbook();sheet=book.active;sheet.title='Z1'
    sheet.append(['native banner']);sheet.append(['hour','power']);sheet.append(['units','W'])
    for i in range(8760):sheet.append([i+1,1000.])
    book.save(p);book.close()
    set_series_artifact(right,p,format='deksoft_xlsx',sheet='Z1',start_row=4,hour_column='1',value_column='2',unit='W')
    result=compare_manifests(left,right,policy)
    assert result['status']=='within_predeclared_source_bound'


def test_energie_csv_parser_is_reused_without_historical_paths(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    p=tmp_path/'energie.csv'
    with p.open('w',newline='',encoding='cp1250')as f:
        writer=csv.writer(f,delimiter=';')
        for block in range(3):
            writer.writerow(['Hour','Energy need for heating [Wh]'])
            writer.writerows([i+1,'1000,0']for i in range(8760))
    set_series_artifact(right,p,format='energie_csv',block=1,hour_column='Hour',value_column='Energy need for heating [Wh]',unit='Wh')
    result=compare_manifests(left,right,policy)
    assert result['status']=='within_predeclared_source_bound'


def test_cli_writes_new_immutable_report(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    output=tmp_path/'report.json'
    command=[sys.executable,str(ROOT/'scripts/compare_penb_parity.py'),'--left',str(left),'--right',str(right),'--policy',str(policy),'--output',str(output)]
    p=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
    assert p.returncode==0,p.stdout+p.stderr
    assert data(output)['status']=='within_predeclared_source_bound'
    p=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
    assert p.returncode==2 and'New immutable output path required'in p.stdout


def test_historical_run_with_unknown_timestamps_is_descriptive(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    m=data(right);m['execution'].update(kind='historical',started_at=None,finished_at=None);dump(right,m)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'
    assert'right_historical_run_not_fresh_paired_execution'in result['comparisons'][0]['reasons']


def test_declared_xlsx_unit_row_is_checked(tmp_path):
    from openpyxl import Workbook
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    p=tmp_path/'native.xlsx';book=Workbook();sheet=book.active;sheet.title='Z1'
    sheet.append(['hour','power']);sheet.append(['-','Wh'])
    for i in range(8760):sheet.append([i+1,1000.])
    book.save(p);book.close()
    set_series_artifact(right,p,format='deksoft_xlsx',sheet='Z1',start_row=3,unit_row=2,hour_column='1',value_column='2',unit='W')
    with pytest.raises(ParityError,match='Declared unit disagrees with XLSX'):compare_manifests(left,right,policy)


def test_replay_or_prescribedQ_component_cannot_accept_whole_prediction(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    m=data(left);m['evidence_kind']='prescribed_boundary_component';dump(left,m)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'
    assert'left_component_or_replay_not_whole_prediction'in result['comparisons'][0]['reasons']


def test_missing_or_display_only_metric_bounds_remain_descriptive(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    p=data(policy);p['tolerances']={};dump(policy,p)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'
    assert'missing_metric_specific_tolerance'in result['comparisons'][0]['reasons']


def test_unknown_native_input_hashes_are_null_and_inconclusive(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    m=data(right);m['input_binding'].update(status='unproven',climate_sha256=None,contract_sha256=None,clock_sha256=None,methods_sha256=None)
    m['purposes']['actual'].update(status='unproven',semantic_input_sha256=None);dump(right,m)
    p=data(policy);del p['input_equivalence_evidence'];dump(policy,p)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'
    assert'right_input_binding_unproven'in result['input_equivalence']['reasons']
    assert result['comparisons'][0]['annual']['difference']==0


def test_missing_original_wallclock_timestamps_stay_descriptive(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    m=data(left);m['execution'].update(started_at=None,finished_at=None);dump(left,m)
    result=compare_manifests(left,right,policy)
    assert result['status']=='inconclusive'
    assert'left_run_timestamps_not_recorded'in result['comparisons'][0]['reasons']


def test_comparator_fingerprint_mismatch_is_rejected(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    p=data(policy);p['expected_comparator_sha256']='0'*64;dump(policy,p)
    with pytest.raises(ParityError,match='Comparator implementation hash mismatch'):compare_manifests(left,right,policy)


def test_boolean_clock_and_tool_alias_cannot_bypass_guards(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    m=data(left);m['clock']['interval_hours']=True;dump(left,m)
    with pytest.raises(ParityError,match='Clock uses invalid'):compare_manifests(left,right,policy)
    m['clock']['interval_hours']=1;m['tool']='REBUILD018';dump(left,m)
    with pytest.raises(ParityError,match='Unsupported tool identity'):compare_manifests(left,right,policy)


def test_external_postreadback_equivalence_keeps_prerun_policy_unchanged(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    p=data(policy);proof_path=Path(p.pop('input_equivalence_evidence')['path']);dump(policy,p)
    psha=sha(policy)
    for path in (left,right):
        m=data(path);m['execution']['predeclared_policy_sha256']=psha;dump(path,m)
    result=compare_manifests(left,right,policy,proof_path)
    assert result['status']=='within_predeclared_source_bound'
    assert sha(policy)==psha==result['policy_sha256']
    assert result['external_equivalence_review']==ref(proof_path)


def test_external_equivalence_cannot_override_a_pinned_review(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    proof_path=Path(data(policy)['input_equivalence_evidence']['path'])
    with pytest.raises(ParityError,match='Cannot override'):compare_manifests(left,right,policy,proof_path)


def test_predeclared_arithmetic_bound_and_input_gate_are_separate(tmp_path):
    left,right,policy=fixture(tmp_path,purposes=('actual',))
    p=data(policy);del p['input_equivalence_evidence'];dump(policy,p)
    # Keep the numerical bounds genuinely prebound in both run receipts.
    for path in (left,right):
        m=data(path);m['execution']['predeclared_policy_sha256']=sha(policy);dump(path,m)
    result=compare_manifests(left,right,policy)
    row=result['comparisons'][0]
    assert result['status']==row['status']=='inconclusive'
    assert row['input_equivalence_status']=='inconclusive'
    assert row['checks']=={'hourly':True,'monthly':True,'annual':True}
    assert row['arithmetic_bound_evaluation']=='within_predeclared_bound_conditional_on_inputs'
    assert not result['can_issue']
