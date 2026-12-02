"""Public source extraction regression and protection against target fitting."""
import copy,hashlib,json,subprocess,sys
from scripts import extract_penb_public_benchmarks as extract
from scripts import validate_penb_public_benchmarks as audit

def fixtures():
    return json.loads((audit.DATA/'benchmark-inputs.json').read_text()),json.loads((audit.DATA/'benchmark-expected.json').read_text())

def test_visual_exclusion_legend_prevents_false_green_roof_disagreement():
    inputs,_=fixtures();fresh,_=extract.assemblies()
    roof=next(r for r in fresh if r['id']=='STR-8')
    assert [r['id'] for r in roof['layers'] if not r['included_in_calculation']]==['6','7','8']
    assert all(r['exclusion_basis'] and r['source_row_color']==0x808080 for r in roof['layers'] if not r['included_in_calculation'])
    result=audit.assembly_calculation(roof,inputs['source_files']['vut-constructions.pdf']['sha256'])
    assert round(result['conditional_u'],3)==.134 and round(result['naive_text_only_u'],3)==.131
    assert result['engine_result']['corrected_u_w_m2k'] is None
    assert not result['aggregate_correction_source_validated'] and not result['wedge_method_validated']

def test_public_rounding_discrepancies_remain_strict_failures():
    inputs,targets=fixtures();result=audit.validate(inputs,targets)
    failed=[x for x in result['checks'] if x['strict_status']=='fail']
    assert len(result['checks'])==41 and len(failed)==14
    assert all(x['rounding_compatible'] and x['strict_failure_preserved'] for x in failed)
    assert all(r['joint_rounding_diagnostic']['feasible'] for r in result['energy_results'])
    assert all(not r['thermal_needs_computed'] and not r['export_credit_computed'] for r in result['energy_results'])

def test_changing_targets_never_changes_production_predictions():
    inputs,targets=fixtures();before=audit.validate(inputs,targets)
    poisoned=copy.deepcopy(targets);poisoned['energy'][0]['primary_total']='12345.6'
    after=audit.validate(inputs,poisoned)
    for a,b in zip(before['energy_results'],after['energy_results']):
        a={k:v for k,v in a.items() if k!='joint_rounding_diagnostic'}
        b={k:v for k,v in b.items() if k!='joint_rounding_diagnostic'}
        assert a==b
    assert not after['energy_results'][0]['joint_rounding_diagnostic']['feasible']
    mismatch=next(r for r in after['checks'] if r['case']=='VUT-2023-DEKSOFT' and r['metric']=='net_primary_with_supplied_credit_mwh')
    assert mismatch['strict_status']=='fail' and not mismatch['rounding_compatible']

def test_absent_carrier_does_not_create_phantom_rounding_energy():
    assert audit.interval('0')==(0.,0.)
    bounds=audit.summed_intervals([audit.interval(v) for v in ['2.97','2.08','0']])
    failure=audit.check('source','lighting',5.05,'5.00',bounds)
    assert failure['strict_status']=='fail' and not failure['rounding_compatible']


def test_public_validation_cli_preserves_failure_exit_status():
    previous={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in audit.OUT.glob('verification.*')}
    process=subprocess.run([sys.executable,str(audit.ROOT/'scripts/validate_penb_public_benchmarks.py')],
        cwd=audit.ROOT,capture_output=True,text=True)
    assert process.returncode==1,process.stderr
    summary=json.loads(process.stdout)
    assert summary['strict_fail']==14 and summary['rounding_compatible_failures']==14
    assert summary['full_penb_cases_validated']==0
    assert all(hashlib.sha256(p.read_bytes()).hexdigest()==digest for p,digest in previous.items())
