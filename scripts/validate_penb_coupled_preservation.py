"""Prove the opt-in fix preserves closed monthly results and ledger entries."""
import ast,copy,importlib.util,json,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import penb_monthly_balance as current
from test_penb_reviewed_monthly import zone
from test_penb_monthly_fan_design import case,multiple_fans

cases={'continuous':zone().model_dump(mode='json')}
setback=copy.deepcopy(cases['continuous'])
setback['heating_intermittency']=dict(method='ISO-52016-1-6.6.11.3-A',source_basis=setback['profile_basis'],
    boundary='nonoverlapping_weekly_periods_with_time_averaged_gains_and_airflow',
    periods=[dict(period='night',duration_h=8.,repetitions_per_week=7,reduced_setpoint_c=15.)])
cases['independent_setback']=setback
vacancy=copy.deepcopy(cases['continuous'])
vacancy['unoccupied_months']=[dict(vacancy['operation'][0],fraction=.25,heating_setpoint_c=12.,
    source_basis=vacancy['profile_basis'],system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
cases['vacancy']=vacancy
cases['fan_design']=case();cases['fan_constant']=case(variable=False)
multi=case();multi['fans']=multiple_fans(multi['fans']);cases['multiple_fans']=multi


def without_runtime(value):
    if isinstance(value,dict):return {k:without_runtime(v)for k,v in value.items()if k!='implementation_sha256'}
    if isinstance(value,list):return [without_runtime(v)for v in value]
    return value

OUT=ROOT/'artifacts/penb-coupled-norm-2026-11-12'
BEFORE=OUT/'before'
path=BEFORE/'penb_monthly_balance.py'
spec=importlib.util.spec_from_file_location('backend._coupled_before',path)
old=importlib.util.module_from_spec(spec);sys.modules[spec.name]=old;spec.loader.exec_module(old)


def strip_protocol(value):
    if isinstance(value,dict):return {k:strip_protocol(v) for k,v in value.items() if k not in ('implementation_sha256','protocol_sha256')}
    if isinstance(value,list):return [strip_protocol(v)for v in value]
    return value


def run():
    rows=[]
    for name,raw in cases.items():
        a=without_runtime(old.calculate(old.Zone.model_validate(raw)))
        b=without_runtime(current.calculate(current.Zone.model_validate(raw)))
        rows.append(dict(case=name,all_output_values_exactly_equal=a==b))
        assert a==b,name
    for case in ('','buffer'):
        a=json.loads((ROOT/'artifacts/penb-monthly-boundaries-2026-11-12'/case/'e2e/result.json').read_text())
        b=json.loads((OUT/case/'e2e/result.json').read_text())
        same=strip_protocol(a)==strip_protocol(b)
        rows.append(dict(case='whole_project_'+(case or'baseline'),all_output_values_exactly_equal=same))
        assert same,case
    before=json.loads((BEFORE/'penb-functional-inventory.json').read_text())
    after=json.loads((ROOT/'docs/penb-functional-inventory.json').read_text())
    lookup={leaf['id']:leaf for leaf in after['leaves']}
    changed=[leaf['id']for leaf in before['leaves']if lookup[leaf['id']]!=leaf]
    assert changed==['monthly.iterated_coupled_setback'],changed
    assert all(lookup[l['id']]==l for l in before['leaves']if l['implementation_complete'])
    def functions(text):
        return {n.name:ast.dump(n,include_attributes=False)for n in ast.parse(text).body if isinstance(n,ast.FunctionDef)}
    a=functions(path.read_text());b=functions(Path(current.__file__).read_text())
    core={n:a[n]==b[n]for n in ('heating_need','_setback_temperature')}
    assert all(core.values())
    files={}
    for name in ('penb_monthly_project.py','penb_document.py'):
        same=(BEFORE/name).read_bytes()==(ROOT/'backend'/name).read_bytes()
        files[name]=same;assert same,name
    a=functions((BEFORE/'penb_monthly_boundaries.py').read_text())
    b=functions((ROOT/'backend/penb_monthly_boundaries.py').read_text())
    neighbor={n:a[n]==b[n]for n in ('neighbour_month','validate','design_reductions','match_reference')}
    assert all(neighbor.values())
    report=dict(passed=True,cases=rows,unchanged_closed_core_function_AST=core,
        unchanged_unconditioned_function_AST=neighbor,unchanged_project_and_document_bytes=files,
        changed_inventory_leaves=changed,
        every_previously_complete_leaf_exactly_unchanged=True,
        closed_leaf_count=sum(l['implementation_complete']for l in before['leaves']),
        previous_closure_evidence_overwritten=False,
        exclusions=['implementation_sha256: changed implementation fingerprint','protocol_sha256: embeds implementation fingerprint'])
    (OUT/'preservation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':run()
