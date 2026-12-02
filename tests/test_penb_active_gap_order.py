"""Deterministic readiness ordering, independent of thermal calculations.

The production gaps() function is exercised; only its two input reports are
supplied as small source fixtures. No M2/system arithmetic or acceptance is
claimed by an ordering test. Fresh interpreters expose hash-seed dependence.
"""
from copy import deepcopy
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backend import penb_active_scope as scope
from backend import penb_assessment_calc as calculation

ROOT=Path(__file__).resolve().parents[1]
PRIOR=ROOT/'artifacts/penb-independent-closures-2026-10-29/emission-warm-source002/backend/penb_active_scope.py'
PRIOR_SHA='a118cca7426b9f488adb195358434f1ad088bdab501461942780365ac615fe23'
SEEDS=('0','1','2','3','17','101','2026')
EXPECTED_IDS=['prior-z','existing-block','unrelated-input',
    'active_AHU_actual_humidity_method','annual_CHP_actual',
    'systems_reference_requirement_heating']


def _sources():
    old=[dict(id='prior-z',status='unverified',scope='engine',reason='Original first row.'),
        dict(id='existing-block',status='unverified',scope='engine',reason='Old reason.',untouched='keep'),
        dict(id='accepted-existing',status='unverified',scope='engine',reason='Replaced by accepted component.'),
        dict(id='unrelated-input',status='unverified',scope='building_input',reason='Original source gap.')]
    components=[dict(id='existing-block',status='method_evidence_missing',reason='Fresh existing reason.'),
        dict(id='accepted-existing',status=scope.PASS,reason='Selected component accepted.'),
        dict(id='accepted-new',status='not_applicable',reason='Explicit absence.'),
        dict(id='annual_CHP_actual',status='method_evidence_missing',reason='Current CHP proof absent.'),
        dict(id='systems_reference_requirement_heating',status='method_evidence_missing',reason='Reference proof absent.'),
        dict(id='active_AHU_actual_humidity_method',status='method_evidence_missing',reason='Humidity proof absent.')]
    changed=['systems_reference_requirement_heating','accepted-new','existing-block',
        'active_AHU_actual_humidity_method','accepted-existing','annual_CHP_actual',
        'existing-block','annual_CHP_actual']
    review=dict(components=components,active_systems_method_extension=dict(updated_component_ids=changed))
    return old,review


def _function(mode):
    if mode=='current':return scope.gaps
    tree=ast.parse(PRIOR.read_text() if mode=='before' else Path(scope.__file__).read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='gaps')
    if mode in ('reverse','drop'):
        loop=next(n for n in function.body if isinstance(n,ast.For) and
            isinstance(n.target,ast.Name) and n.target.id=='ident')
        expression=('reversed(sorted(changed))' if mode=='reverse' else
            "sorted(changed - {'annual_CHP_actual'})")
        loop.iter=ast.parse(expression,mode='eval').body
    namespace=dict(vars(scope))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function],type_ignores=[])),
        '<independent-order-witness-'+mode+'>','exec'),namespace)
    return namespace['gaps']


def run_case(mode='current',reverse_source_ids=False):
    old,review=_sources()
    if reverse_source_ids:review['active_systems_method_extension']['updated_component_ids'].reverse()
    initial=deepcopy((old,review));forwarded=[]
    with pytest.MonkeyPatch.context() as patch:
        def old_report(*args,**kwargs):
            forwarded.append(('old',args,kwargs));return old
        def fresh_report(*args,**kwargs):
            forwarded.append(('review',args,kwargs));return review
        patch.setattr(calculation,'verification_gaps',old_report)
        patch.setattr(scope,'report',fresh_report)
        configuration=object();compiled=dict(pipeline_active_systems={})
        result=_function(mode)(configuration,compiled,system_cases={'actual':'current'},
            reference_capacity_acceptance={'classification':'current'},source_document='source',
            chp_alternative_context={'candidate':'bound'})
    assert (old,review)==initial,'Gap ordering must not mutate either input report.'
    assert len(forwarded)==2
    assert forwarded[0][1]==forwarded[1][1]==(configuration,compiled)
    assert forwarded[0][2]['system_cases']==forwarded[1][2]['system_cases']=={'actual':'current'}
    assert forwarded[1][2]['chp_alternative_context']=={'candidate':'bound'}
    return result


def assert_contract(result):
    assert [r['id'] for r in result]==EXPECTED_IDS
    assert result[0]==dict(id='prior-z',status='unverified',scope='engine',reason='Original first row.')
    assert result[1]==dict(id='existing-block',status='unverified',scope='engine',
        reason='Fresh existing reason.',untouched='keep')
    assert result[2]==dict(id='unrelated-input',status='unverified',scope='building_input',reason='Original source gap.')
    assert result[3:]==[
        dict(id='active_AHU_actual_humidity_method',status='unverified',scope='engine',reason='Humidity proof absent.'),
        dict(id='annual_CHP_actual',status='unverified',scope='engine',reason='Current CHP proof absent.'),
        dict(id='systems_reference_requirement_heating',status='unverified',scope='engine',reason='Reference proof absent.')]


@pytest.mark.parametrize('reverse_source_ids',[False,True])
def test_existing_order_reason_membership_and_duplicate_rules_preserved(reverse_source_ids):
    assert_contract(run_case(reverse_source_ids=reverse_source_ids))


@pytest.mark.parametrize('raw',[None,{}])
def test_missing_extension_returns_original_rows_unchanged(monkeypatch,raw):
    old,_=_sources()
    monkeypatch.setattr(calculation,'verification_gaps',lambda *a,**k:old)
    monkeypatch.setattr(scope,'report',lambda *a,**k:dict(components=[],**(
        {'active_systems_method_extension':raw} if raw is not None else {})))
    if raw=={}:
        # An installed but malformed extension remains an error. It must not
        # be silently treated as no installed system merely to order a list.
        with pytest.raises(KeyError):scope.gaps(None,dict(pipeline_active_systems={}))
    else:assert scope.gaps(None,dict(pipeline_active_systems={})) is old


@pytest.mark.parametrize('compiled',[{},dict(pipeline_active_systems=None)])
def test_absent_active_path_reaches_original_legacy_boundary(monkeypatch,compiled):
    from backend import penb_legacy_scope_preservation as legacy
    calls=[];original=[dict(id='legacy-sentinel',status='unverified',scope='engine',reason='unchanged')]
    monkeypatch.setattr(calculation,'verification_gaps',
        lambda *a,**k:pytest.fail('Only the legacy boundary owns the inactive gap review.'))
    def unchanged(*args,**kwargs):calls.append((args,kwargs));return original
    monkeypatch.setattr(legacy,'gaps',unchanged)
    monkeypatch.setattr(scope,'report',lambda *a,**k:pytest.fail('No active review for absent port.'))
    cfg=SimpleNamespace(requirement_route=None)
    assert scope.gaps(cfg,compiled,system_cases='cases') is original
    assert calls==[((cfg,compiled),dict(system_cases='cases',reference_capacity_acceptance=None,source_document=None))]


def test_absent_active_report_only_runs_the_legacy_review(monkeypatch):
    from backend import penb_legacy_scope_preservation as legacy

    cfg=SimpleNamespace(requirement_route=None)
    sentinel={'components': []}
    monkeypatch.setattr(scope.closed,'report',
        lambda *a,**k:pytest.fail('Only the legacy boundary owns the inactive report.'))
    monkeypatch.setattr(legacy,'report',lambda *a,**k:sentinel)
    assert scope.report(cfg,{}) is sentinel


def test_append_loop_matches_frozen_behavior_except_for_sorting():
    before=PRIOR.read_bytes()
    assert hashlib.sha256(before).hexdigest()==PRIOR_SHA
    old=b'    for ident in changed:\n';new=b'    for ident in sorted(changed):\n'
    assert before.count(old)==1
    def append_loop(source):
        function=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='gaps')
        return next(n for n in function.body if isinstance(n,ast.For) and
            isinstance(n.target,ast.Name) and n.target.id=='ident')
    expected=append_loop(before.replace(old,new,1))
    current=append_loop(Path(scope.__file__).read_bytes())
    assert ast.dump(expected,include_attributes=False)==ast.dump(current,include_attributes=False)


@pytest.mark.parametrize('mode',['reverse','drop'])
def test_order_or_membership_mutations_are_detected_without_editing_production(mode):
    with pytest.raises(AssertionError):assert_contract(run_case(mode))


def seed_results(mode):
    source=Path(__file__).resolve()
    script='''import importlib.util,json,sys
from pathlib import Path
path=Path(sys.argv[1]);sys.path.insert(0,str(path.parents[1]))
spec=importlib.util.spec_from_file_location('gap_order_seed_witness',path)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
print(json.dumps(m.run_case(sys.argv[2]),separators=(',',':'),ensure_ascii=False))
'''
    outputs={}
    for seed in SEEDS:
        process=subprocess.run([sys.executable,'-c',script,str(source),mode],cwd=ROOT,
            env={**os.environ,'PYTHONHASHSEED':seed,'PYTHONDONTWRITEBYTECODE':'1'},
            capture_output=True,text=True,timeout=45)
        assert process.returncode==0,process.stderr[-2000:]
        outputs[seed]=json.loads(process.stdout.splitlines()[-1])
    return outputs


def test_fresh_python_hashseeds_have_identical_current_order_and_same_old_membership():
    current=seed_results('current');before=seed_results('before')
    assert len({json.dumps(v,sort_keys=False) for v in current.values()})==1
    assert len({json.dumps(v,sort_keys=False) for v in before.values()})>1
    expected=run_case()
    for result in current.values():assert_contract(result)
    # Every key/value is identical to its own pre-change result. Only the
    # newly appended blocker order is permitted to differ.
    for seed,result in before.items():
        assert result[:3]==current[seed][:3]
        assert {r['id']:r for r in result}=={r['id']:r for r in expected}
    destination=os.environ.get('REBUILD_GAP_ORDER_WITNESS_OUTPUT')
    if destination:
        Path(destination).write_text(json.dumps(dict(
            schema='rebuild.PENB.active-gap-order-independent-witness/v1',
            date='2026-10-29',status='seed_and_membership_witness_passed',
            seeds=list(SEEDS),current_orders={k:[r['id'] for r in v] for k,v in current.items()},
            prior_orders={k:[r['id'] for r in v] for k,v in before.items()},
            current_unique_orders=1,prior_unique_orders=len({json.dumps(v) for v in before.values()}),
            all_per_seed_membership_fields_reasons_equal=True,original_first_rows_order_preserved=True,
            current_module_sha256=hashlib.sha256(Path(scope.__file__).read_bytes()).hexdigest(),
            prior_module_sha256=hashlib.sha256(PRIOR.read_bytes()).hexdigest(),
            witness_test_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            native_M2_calls=0,thermal_or_normative_method_approval=False,
            whole_PENB_accepted=False,can_issue=False),ensure_ascii=False,indent=2)+'\n')
