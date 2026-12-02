"""Source-bound routing of unchanged lighting proof for existing2-role C5.

Only the selected lighting component is overlaid. No thermal recurrence,
service-year replay, optical geometry approval or whole PENB approval occurs.
"""
from copy import deepcopy
import hashlib,json
from pathlib import Path
from backend import epb_building,penb_lighting_acceptance as lighting
from backend import penb_multizone_thermal_scope as source_scope
from backend import penb_reference_calculation,penb_assessment_calc
from backend.penb_assessment_models import Assessment

PASS='verified_component_for_declared_scope'
METHOD='existing_sale_whole_classification_lighting_route_v1'
ROLES=('actual','reference')
SOURCE_PINS={
 'penb_multizone_thermal_scope.py':'d92e2694047355262b9b0096d7396134cd6845fe45dd499368045f5555a22b87',
 'penb_lighting_acceptance.py':'1c2221136e97424059dc12158207a4507b1b1a6d8345516639f220136a2dcee7',
 'penb_reference_calculation.py':'df31c8480b968ab46c57016f87db46bd87f450ccb5f049ee1e8d13af6beb9502',
 'penb_assessment_calc.py':'492cda973b0646766a4a3f74e613d99cf69ea6f79498a1aa0d9ee39334ce1f7f',
}
def _need(value,reason):
 if not value:raise ValueError(reason)
def _digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def selected(configuration,compiled):
 try:
  plan=penb_assessment_calc.reference_plan(compiled,configuration)
  return (type(configuration) is Assessment and type(compiled) is dict and compiled.get('pipeline_active_systems') is None and
   len(configuration.zones)==2 and len(compiled['actual'].zones)==2 and configuration.zone_coupling=='uncoupled_iso52016' and
   configuration.solar_evidence is not None and configuration.solar_evidence.method=='cz264_annex5_c5_simplified' and
   plan.get('purpose')=='existing_sale_or_rent' and plan.get('requirement_applicable') is False and
   plan.get('evaluation')=='not_applicable' and plan.get('requirement_regime') is None and plan.get('classification_regime')=='nzeb_2022' and
   any(use.lighting_hourly is not None for use in configuration.zones.values()))
 except (ValueError,TypeError,KeyError,AttributeError):return False

def _sources():
 modules=(source_scope,lighting,penb_reference_calculation,penb_assessment_calc)
 actual={Path(m.__file__).name:hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest() for m in modules}
 _need(actual==SOURCE_PINS,'unreviewed_lighting_routing_dependency')
 return actual

def _inventory(context,system_cases):
 _need(type(system_cases) is dict and set(system_cases)==set(ROLES),'exact_current_two_result_roles_required')
 for role in ROLES:
  row=system_cases[role]
  _need(type(row) is dict and type(row.get('physical_input')) is epb_building.Building and type(row.get('thermal')) is dict,'current_typed_result_row_required:'+role)
  physical=epb_building.Building.model_validate(row['physical_input'].model_dump(mode='python'));thermal=row['thermal']
  _need(thermal.get('input_sha256')==hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),'current_result_native_input_hash_required:'+role)
  _need(thermal.get('engine')==epb_building.VERSION and thermal.get('implementation_sha256')==epb_building.IMPLEMENTATION_SHA256,'current_result_kernel_identity_required:'+role)
  _need(type(thermal.get('hours_calculated')) is int and thermal['hours_calculated']==8760 and type(thermal.get('warmup_hours')) is int and thermal['warmup_hours']==744,'current_result_calendar_required:'+role)
  # Thermal rows use implicit list order, not a nonexistent hour_of_year.
  # The full physical9504clock is bound below; the service book has explicit ordinals.
  thermal_hours=thermal.get('hourly');ids={z.id for z in context.cases[role].zones}
  _need(type(thermal_hours) is list and len(thermal_hours)==8760 and all(type(v) is dict and set(v)=={'zones','external_unconditioned'} and v['external_unconditioned']=={} and type(v.get('zones')) is dict and set(v['zones'])==ids and all(type(z) is dict and set(z)=={'power_w','operative_temperature_c','air_temperature_c','radiant_temperature_c'} for z in v['zones'].values()) for v in thermal_hours),'complete_current_thermal_zone_rows_required:'+role)
  systems=row.get('systems');hours=systems.get('hourly') if type(systems) is dict else None
  _need(type(hours) is list and len(hours)==8760 and all(type(v) is dict and type(v.get('hour_of_year')) is int and v['hour_of_year']==i+1 for i,v in enumerate(hours)),'complete_current_system_hourly_inventory_required:'+role)
  # Closed source-recovery binding owns the two gain operands. This lighting
  # route never accepts that source physics or recomputes a service-year book.
  supplied=physical.model_dump(mode='json');expected=context.cases[role].model_dump(mode='json')
  _need(len(supplied['zones'])==len(expected['zones'])==2,'whole_two_zone_result_required:'+role)
  for building in (supplied,expected):
   for zone in building['zones']:
    _need(len(zone['hours'])==9504,'complete_physical_calendar_required:'+role)
    for hour in zone['hours']:
     hour.pop('internal_gains_w',None);hour.pop('internal_convective_fraction',None)
  _need(supplied==expected,'result_changed_non_gain_source_operands:'+role)

def evaluate(configuration,compiled,system_cases=None,*,source_document=None,variant_context=None):
 result=dict(method=METHOD,status='input_context_missing',verified=False,source_binding_verified=False,
  result_inventory_checked=False,thermal_rows_have_implicit_order_without_time_tags=True,thermal_numeric_series_not_rechecked=True,thermal_or_system_results_verified=False,source_methods_accepted=False,whole_PENB_accepted=False,can_issue=False,reasons=[])
 try:
  _need(selected(configuration,compiled),'selected_existing_two_role_C5_lighting_route_required')
  before=_sources()
  context,document,identity,source=source_scope.prepare_context(configuration,compiled,source_document=source_document,
   system_cases=system_cases,variant_context=variant_context)
  plan=penb_assessment_calc.reference_plan(context.compiled,context.configuration)
  _need(plan.get('requirement_applicable') is False and plan.get('purpose')=='existing_sale_or_rent' and plan.get('classification_regime')=='nzeb_2022','fresh_existing_classification_plan_required')
  _need(set(context.cases)==set(ROLES) and context.references['requirement'] is None,'exact_whole_classification_and_None_requirement_required')
  reference=context.references['classification']
  _need(reference['purpose']=='classification' and reference['audit']['parameters']['purpose']=='classification' and
   reference['audit']['parameters']['requirement_regime']=='nzeb_2022','classification_reference_nzeb2022_required')
  _inventory(context,system_cases)
  proof=lighting.evaluate(context.configuration,context.compiled,{'classification':reference})
  _need(_sources()==before,'lighting_routing_dependencies_changed')
  ready=(proof.get('status')==PASS and all(proof.get(k) is True for k in ('selected_lighting_component_verified',
   'actual_and_applicable_reference_gain_transfer_verified','complete_common8760_calendar_verified')) and proof.get('required_reference_purposes')==['classification'])
  input_binding=dict(configuration_sha256=source_scope.digest(context.configuration),
   actual_physical_input_sha256=source_scope.digest(context.cases['actual']),
   classification_physical_input_sha256=source_scope.digest(context.cases['reference']))
  _need(proof.get('configuration_sha256')==input_binding['configuration_sha256'] and
   proof.get('actual_physical_input_sha256')==input_binding['actual_physical_input_sha256'] and
   proof.get('reference_physical_inputs_sha256')=={'classification':input_binding['classification_physical_input_sha256']},'fresh_lighting_input_identity_required')
  result.update(lighting_input_binding=input_binding,status=proof['status'],verified=ready,source_binding_verified=True,result_inventory_checked=True,
   source_context=identity,reference_plan=plan,lighting_acceptance=proof,source_pins=before)
  result['accepted_routing_sha256']=_digest(dict(method=METHOD,source_context=identity,reference_plan=plan,lighting_input_binding=input_binding,lighting_scope_sha256=proof.get('accepted_scope_sha256'),source_pins=before)) if ready else None
  return result
 except (ValueError,TypeError,KeyError,AttributeError,IndexError,OSError) as error:
  result['reasons'].append(str(error));return result

def overlay(report,review):
 if not (review.get('verified') is True and review.get('source_binding_verified') is True and review.get('result_inventory_checked') is True):return report
 proof=review.get('lighting_acceptance') or {}
 _need(proof.get('status')==PASS and all(proof.get(k) is True for k in
  ('selected_lighting_component_verified','actual_and_applicable_reference_gain_transfer_verified','complete_common8760_calendar_verified')) and
  proof.get('required_reference_purposes')==['classification'],'fresh_complete_lighting_component_proof_required')
 identity=review.get('source_context') or {};plan=review.get('reference_plan') or {};binding=review.get('lighting_input_binding') or {}
 _need(plan.get('requirement_applicable') is False and plan.get('purpose')=='existing_sale_or_rent' and
  plan.get('evaluation')=='not_applicable' and plan.get('requirement_regime') is None and plan.get('classification_regime')=='nzeb_2022' and
  identity.get('reference_plan')==plan and identity.get('applicable_result_roles')==list(ROLES) and
  set(identity.get('global_case_native_sha256',{}))==set(ROLES),'fresh_exact_existing_role_identity_required')
 _need(set(binding)=={'configuration_sha256','actual_physical_input_sha256','classification_physical_input_sha256'} and
  binding['configuration_sha256']==identity.get('configuration_sha256')==proof.get('configuration_sha256') and
  binding['actual_physical_input_sha256']==proof.get('actual_physical_input_sha256') and
  proof.get('reference_physical_inputs_sha256')=={'classification':binding['classification_physical_input_sha256']},'complete_lighting_input_identity_required')
 core=deepcopy(proof);core_sha=core.pop('accepted_scope_sha256',None)
 _need(type(core_sha) is str and len(core_sha)==64 and _digest(core)==core_sha,'complete_original_lighting_scope_digest_required')
 pins=_sources();_need(review.get('source_pins')==pins,'current_lighting_dependency_identity_required')
 expected=_digest(dict(method=METHOD,source_context=identity,reference_plan=plan,lighting_input_binding=binding,lighting_scope_sha256=core_sha,source_pins=pins))
 _need(type(review.get('accepted_routing_sha256')) is str and len(review['accepted_routing_sha256'])==64 and
  review['accepted_routing_sha256']==expected,'complete_routing_identity_digest_required')
 result=deepcopy(report);rows=[r for r in result['components'] if r['id']=='lighting']
 _need(len(rows)==1,'one_original_lighting_row_required')
 before={r['id']:deepcopy(r) for r in result['components']};item=rows[0]
 item.update(status=proof['status'],scope=proof['scope'],reason=('Zdrojově doložená hodinová světelná větev skutečnosti a celé použité klasifikační reference byla nezávisle ověřena původním checkerem; požadavková reference se podle aktuálního právního plánu nepoužije.'),
  evidence=['ČSN73 0331-1:2020 A.56/A.58/A.59; vyhláška264/2020 Annex1(2)/Table1','penb_lighting_acceptance: '+proof['accepted_scope_sha256']])
 changed=[r['id'] for r in result['components'] if before[r['id']]!=r]
 _need(set(changed)<={'lighting'},'unrelated_lighting_overlay_component_change')
 result['lighting_acceptance']=deepcopy(proof);result['existing_sale_lighting_routing']=deepcopy(review)
 result['calculation_methods_accepted']=False;result['can_issue']=False
 return result
