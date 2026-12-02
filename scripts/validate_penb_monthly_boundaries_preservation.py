import sys,importlib.util,hashlib,json,copy,ast
from pathlib import Path
sys.path[:0]=['.','tests']
from backend import penb_monthly_balance as current
from test_penb_reviewed_monthly import zone
from test_penb_monthly_fan_design import case,multiple_fans
path=Path('artifacts/penb-monthly-boundaries-2026-11-12/before/penb_monthly_balance.py')
spec=importlib.util.spec_from_file_location('backend._monthly_boundaries_before',path);old=importlib.util.module_from_spec(spec);sys.modules[spec.name]=old;spec.loader.exec_module(old)
cases={'continuous':zone().model_dump(mode='json')}
setback=copy.deepcopy(cases['continuous']);setback['heating_intermittency']=dict(method='ISO-52016-1-6.6.11.3-A',source_basis=setback['profile_basis'],boundary='nonoverlapping_weekly_periods_with_time_averaged_gains_and_airflow',periods=[dict(period='night',duration_h=8.,repetitions_per_week=7,reduced_setpoint_c=15.)]);cases['independent_setback']=setback
vacancy=copy.deepcopy(cases['continuous']);vacancy['unoccupied_months']=[dict(vacancy['operation'][0],fraction=.25,heating_setpoint_c=12.,source_basis=vacancy['profile_basis'],system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')];cases['vacancy']=vacancy
cases['fan_design']=case();cases['fan_constant']=case(variable=False);multi=case();multi['fans']=multiple_fans(multi['fans']);cases['multiple_fans']=multi

def without_runtime(value):
 if isinstance(value,dict):return {k:without_runtime(v) for k,v in value.items() if k!='implementation_sha256'}
 if isinstance(value,list):return [without_runtime(v) for v in value]
 return value
rows=[]
for name,raw in cases.items():
 a=without_runtime(old.calculate(old.Zone.model_validate(raw)));b=without_runtime(current.calculate(current.Zone.model_validate(raw)))
 rows.append(dict(case=name,all_output_values_exactly_equal=a==b,old_sha256=hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest(),new_sha256=hashlib.sha256(json.dumps(b,sort_keys=True).encode()).hexdigest()))
 assert a==b,name
before=json.loads(Path('artifacts/penb-monthly-boundaries-2026-11-12/before/penb-functional-inventory.json').read_text());after=json.loads(Path('docs/penb-functional-inventory.json').read_text());lookup={x['id']:x for x in after['leaves']};retained=all(lookup[x['id']]==x for x in before['leaves'])
closed_retained=all(lookup[x['id']]==x for x in before['leaves'] if x['implementation_complete'])
changed=[x['id'] for x in before['leaves'] if lookup[x['id']]!=x]
old_functions={n.name:ast.dump(n,include_attributes=False) for n in ast.parse(path.read_text()).body if isinstance(n,ast.FunctionDef)}
new_functions={n.name:ast.dump(n,include_attributes=False) for n in ast.parse(Path(current.__file__).read_text()).body if isinstance(n,ast.FunctionDef)}
core={name:old_functions[name]==new_functions[name] for name in ('heating_need','_setback_temperature')}
states_retained=all(all(lookup[x['id']][field]==x[field] for field in ('implementation_complete','independent_validation_complete','work_kind')) for x in before['leaves'])
assert states_retained and all(core.values())
result=dict(cases=rows,original_inventory_leaves_retained_unchanged=retained,
 closed_original_inventory_leaves_retained_unchanged=closed_retained,
 original_inventory_implementation_and_acceptance_states_retained_unchanged=states_retained,
 changed_original_inventory_leaves=changed,
 concurrent_change_note='pv.cross_service_combinations acquired additional independent evidence during this task; its implementation and acceptance statuses did not change and the edits were preserved.' if changed==['pv.cross_service_combinations'] else None,
 original_leaf_count=len(before['leaves']),unchanged_core_function_AST=core,scope='old declared paths; runtime implementation hashes excluded, all remaining outputs exactly equal')
Path('artifacts/penb-monthly-boundaries-2026-11-12/preservation.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
