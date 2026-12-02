"""Unreleased two-zone signed Section E reporting projection.

Physical quantities come from the unchanged thermal pair and fresh compiled
source services. Daily shares are a transparent attribution convention, not
a normative formula or acceptance of any thermal/system method.
"""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import ast
import hashlib
import importlib
import json
import math

from backend import epb_building as kernel, penb_gain_attribution as legacy
from backend import penb_project_adapter as adapter
from backend import penb_internal_gains, penb_thermal_store_acceptance as store_gain
from backend.models import Document
from backend.penb_assessment_models import Assessment

METHOD = 'interior-counterfactual-uncoupled-H-signed-daily-reporting-1'
SOURCE = 'https://e-sbirka.gov.cz/sb/2020/264'
UNRELEASED_CUT_STATE_PROOF = 'UNREVIEWED_M1_WHOLE_CUT_STATE_SOURCE_PROOF_REQUIRED'
FUTURE_GAIN_MODULE_SHA256 = 'b18489ee815ea59adabb6478528e19dd644f1a487564229f585bac9848875869'
LEGACY_WHOLE_AST_SHA256 = '3da4d07d082633e9bdf0f1407f192b687ca04c15129fd93711734a1ef2beb675'
LEGACY_VALIDATOR_AST_SHA256 = '0c18c835dadd95db779edd74b8d57e7941b09c2bac881e4cb0f4bb01405415a8'
THERMAL_SOURCE_PINS = {
    'penb_multizone_thermal_equations.py': '8623714db590d835680f17fbc1d5f8380f78ee5eeee331e054223aaf5ff8a22f',
    'penb_multizone_thermal_acceptance.py': '27888aa17ebd2d939c6f3ab00ffe3659afe11869adf4f1d15eeb6ca3ef667836',
}
THERMAL_FLAGS = ('inputs_verified','block_structure_verified','independent_prediction_complete',
    'thermal_results_verified','selected_physical_solution_verified','verified')
FUTURE_GAIN_ROUTER = """if isinstance(value,dict) and value.get('method')=='interior-counterfactual-uncoupled-H-signed-daily-reporting-1':
    from . import penb_section_e_signed
    return penb_section_e_signed.complete_reporting_data(value,expected_actual_input_sha256=expected_actual_input_sha256)
"""
PINS = {
    'penb_gain_attribution.py': 'f4f6e7e0450007d3e1aece68e58c5385b7889369a124ded7498424b75a9a4042',
    'epb_building.py': '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def',
    'penb_zone_coupling.py': 'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
    'penb_hourly.py': '6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961',
    'penb_project_adapter.py': '8ea59b5a90677e06cc88916faf8b9671a7ff4aa9919db5635d0d72fc46faf5f2',
    'penb_internal_gains.py': '66fe94861b83e39df3daee8baed6b7976d3f0cb1cc53259f4f2fd9ec8327dd98',
    'penb_thermal_store_acceptance.py': '179bbadabaf6dc6064f4b54ac3c92b6e654227f65960fcafec17665c747907a9',
    'penb_assessment_models.py': '6c5acfa5fe992ed0c0364325f391f9dc62aaf592a96c8bd7ed1c91dc2eb15cbd',
    'models.py': '1895ab28ed700c6435f86e178d1fd9117042f2cc430d1c03386a1fd5c06fdf5f',
}


def native_sha(model):
    return hashlib.sha256(model.model_dump_json().encode()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def source_review():
    folder=Path(kernel.__file__).parent
    seen={name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in PINS}
    if any(seen[k]!=v for k,v in PINS.items() if k!='penb_gain_attribution.py'):
        raise ValueError('unreviewed_reporting_or_thermal_source')
    _reviewed_gain_tree()
    return seen


def _ast_sha(node):
    return hashlib.sha256(ast.dump(node,include_attributes=False).encode()).hexdigest()


def _reviewed_gain_tree():
    """Recover the OLD whole module before cloning; never clone self-dispatch."""
    data=(Path(kernel.__file__).parent/'penb_gain_attribution.py').read_bytes()
    observed=hashlib.sha256(data).hexdigest()
    if observed!=PINS['penb_gain_attribution.py'] and (len(FUTURE_GAIN_MODULE_SHA256)!=64 or observed!=FUTURE_GAIN_MODULE_SHA256):
        raise ValueError('unreviewed_reporting_or_thermal_source')
    try:tree=ast.parse(data.decode())
    except (SyntaxError,UnicodeDecodeError) as error:raise ValueError('invalid_reviewed_gain_source') from error
    validators=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='complete_reporting_data']
    if len(validators)!=1:raise ValueError('legacy_validator_inventory_changed')
    validator=validators[0]
    stripped=0
    if observed!=PINS['penb_gain_attribution.py']:
        if (len(FUTURE_GAIN_MODULE_SHA256)!=64 or observed!=FUTURE_GAIN_MODULE_SHA256):
            raise ValueError('unreviewed_reporting_or_thermal_source')
        expected=ast.parse(FUTURE_GAIN_ROUTER).body[0]
        index=1 if validator.body and isinstance(validator.body[0],ast.Expr) and isinstance(validator.body[0].value,ast.Constant) and isinstance(validator.body[0].value.value,str) else 0
        if index>=len(validator.body) or ast.dump(validator.body[index],include_attributes=False)!=ast.dump(expected,include_attributes=False):
            raise ValueError('future_gain_router_not_exact_known_opt_in')
        if ([a.arg for a in validator.args.kwonlyargs]!=['expected_actual_input_sha256'] or
                len(validator.args.kw_defaults)!=1 or not isinstance(validator.args.kw_defaults[0],ast.Constant) or validator.args.kw_defaults[0].value is not None):
            raise ValueError('future_gain_router_signature_not_exact')
        del validator.body[index];validator.args.kwonlyargs=[];validator.args.kw_defaults=[];stripped=1
    if _ast_sha(tree)!=LEGACY_WHOLE_AST_SHA256 or _ast_sha(validator)!=LEGACY_VALIDATOR_AST_SHA256:
        raise ValueError('legacy_whole_module_or_validator_AST_not_recovered')
    return tree,dict(observed_gain_module_sha256=observed,exact_router_stripped=stripped,
        recovered_whole_module_AST_sha256=_ast_sha(tree),recovered_validator_AST_sha256=_ast_sha(validator))


def _structural_route(case):
    return (isinstance(case,kernel.Building) and len(case.zones)==2
        and len({z.id for z in case.zones})==2
        and case.partition_coupling=='uncoupled_iso52016'
        and not case.air_links and not case.thermal_links
        and not case.external_unconditioned and case.directed_airflow is None
        and bool(case.partitions)
        and all(p.zone_a!=p.zone_b and p.kind=='opaque' and p.mass_class in ('I','E','IE','D')
            for p in case.partitions)
        and all(not z.unconditioned and z.cooling_capacity_w==0 and z.heating_capacity_w>0
            and z.pressure_infiltration is None and z.active_ahu_supply is None for z in case.zones))


def _unsupported_interface(case):
    original=bool(case.air_links or case.thermal_links or any(p.zone_a!=p.zone_b for p in case.partitions))
    return original and not _structural_route(case)


def _projection(*,signed=True):
    """Fresh exact local AST projection; original module/globals stay intact."""
    pins=source_review()
    tree,gain_source=_reviewed_gain_tree()
    wanted={'_roundoff','_series','build_source_ledger','_section_E','complete_reporting_data','calculate'}
    originals={n.name:deepcopy(n) for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in wanted}
    if set(originals)!=wanted:raise ValueError('legacy_function_inventory_changed')
    projected=deepcopy(originals);counts=dict(interface=0,valid=0,solver_removed=0)
    structural=ast.parse('case.air_links or case.thermal_links or any(p.zone_a!=p.zone_b for p in case.partitions)',mode='eval').body
    valid=ast.parse('total>0 and all(v>=0 for v in gross.values())',mode='eval').body
    class Change(ast.NodeTransformer):
        def visit_If(self,node):
            self.generic_visit(node)
            if signed and ast.dump(node.test,include_attributes=False)==ast.dump(structural,include_attributes=False):
                node.test=ast.parse('_unsupported_interface(case)',mode='eval').body;counts['interface']+=1
            return node
        def visit_Assign(self,node):
            self.generic_visit(node)
            if signed and ast.dump(node.value,include_attributes=False)==ast.dump(valid,include_attributes=False):
                node.value=ast.parse('total>0',mode='eval').body;counts['valid']+=1
            return node
    for name in ('_section_E','complete_reporting_data'):
        projected[name]=Change().visit(projected[name])
    calc=projected['calculate']
    removed=[]
    for index,node in enumerate(calc.body):
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='without' for t in node.targets):
            removed.append((index,deepcopy(node)))
    if len(removed)!=1:raise ValueError('unexpected_legacy_solver_assignment')
    index,node=removed[0];del calc.body[index];counts['solver_removed']=1
    calc.args.kwonlyargs.insert(0,ast.arg(arg='without'));calc.args.kw_defaults.insert(0,None)
    expected=dict(interface=1 if signed else 0,valid=2 if signed else 0,solver_removed=1)
    if counts!=expected:raise ValueError('unexpected_projection_inventory')
    # Exact reversal verifies every other node, signature, operator and check.
    restored=deepcopy(projected)
    class Reverse(ast.NodeTransformer):
        def visit_If(self,n):
            self.generic_visit(n)
            if signed and ast.dump(n.test,include_attributes=False)==ast.dump(ast.parse('_unsupported_interface(case)',mode='eval').body,include_attributes=False):
                n.test=deepcopy(structural)
            return n
        def visit_Assign(self,n):
            self.generic_visit(n)
            if signed and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='valid' and ast.dump(n.value,include_attributes=False)==ast.dump(ast.parse('total>0',mode='eval').body,include_attributes=False):
                n.value=deepcopy(valid)
            return n
    for name in ('_section_E','complete_reporting_data'):restored[name]=Reverse().visit(restored[name])
    restored['calculate'].body.insert(index,node)
    restored['calculate'].args.kwonlyargs.pop(0);restored['calculate'].args.kw_defaults.pop(0)
    if any(ast.dump(restored[k],include_attributes=False)!=ast.dump(originals[k],include_attributes=False) for k in wanted):
        raise ValueError('projection_changed_an_unreviewed_legacy_operand')
    for n in ast.walk(calc):
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='calculate':
            raise ValueError('a_solver_call_survived_pair_projection')
    ns=dict(math=math,np=legacy.np,hashlib=hashlib,deepcopy=deepcopy,epb_building=kernel,
        SOURCE=SOURCE if signed else legacy.SOURCE,SECTION_E_METHOD=METHOD if signed else legacy.SECTION_E_METHOD,
        SOURCE_KEYS=legacy.SOURCE_KEYS,ACCOUNTING_EPSILON=legacy.ACCOUNTING_EPSILON,
        IMPLEMENTATION_SHA256=legacy.IMPLEMENTATION_SHA256,_unsupported_interface=_unsupported_interface)
    module=ast.fix_missing_locations(ast.Module(body=list(projected.values()),type_ignores=[]))
    exec(compile(module,'<pinned-local-section-E-projection>','exec'),ns)
    review=dict(legacy_source_sha256=pins['penb_gain_attribution.py'],counts=counts,
        exact_original_AST_recovered=True,legacy_global_mutations=False,annual_solver_calls=0,
        original_AST={k:hashlib.sha256(ast.dump(v,include_attributes=False).encode()).hexdigest() for k,v in originals.items()},
        projected_AST={k:hashlib.sha256(ast.dump(v,include_attributes=False).encode()).hexdigest() for k,v in projected.items()},
        gain_router_source_review=gain_source)
    return ns,review,projected


@dataclass
class Context:
    document: Document
    configuration: Assessment
    compiled: dict
    actual: dict
    source_ledger: dict
    source_identity: dict
    counterfactual_thermal: dict | None = None


def _check_context(ctx):
    source_review()
    physical=ctx.actual['physical_input'];base=ctx.compiled['actual'];cfg=ctx.configuration
    if not _structural_route(physical) or not _structural_route(base):raise ValueError('unsupported_two_zone_H_only_uncoupled_scope')
    if ctx.source_identity['document_sha256']!=native_sha(ctx.document) or ctx.source_identity['configuration_sha256']!=native_sha(cfg):
        raise ValueError('source_document_or_configuration_changed')
    if ctx.compiled['configuration_sha256']!=digest(cfg.model_dump(mode='json')):raise ValueError('compiled_configuration_changed')
    if native_sha(base)!=ctx.source_identity['fresh_compiled_input_sha256']:raise ValueError('compiled_physical_input_changed')
    actual_hash=native_sha(physical)
    if actual_hash!=ctx.actual['thermal'].get('input_sha256') or actual_hash!=ctx.source_identity['actual_final_input_sha256']:
        raise ValueError('actual_final_input_changed')
    if ctx.actual['thermal'].get('implementation_sha256')!=kernel.IMPLEMENTATION_SHA256 or ctx.actual['thermal'].get('engine')!=kernel.VERSION:
        raise ValueError('actual_result_kernel_revision_changed')
    if cfg.pv.thermal_preheater is None:raise ValueError('source_owned_preheater_required')
    owner=cfg.pv.thermal_preheater.zone_id
    applied=ctx.actual['applied_recoveries_kwh']
    if set(applied)!={z.id for z in base.zones}:raise ValueError('recovery_owner_inventory_changed')
    if any(any(v!=0 for v in series) for z,series in applied.items() if z!=owner):raise ValueError('recovery_outside_source_owner')
    expected=base.model_dump(mode='json');byid={z.id:z for z in base.zones}
    for z in expected['zones']:
        original=byid[z['id']]
        if len(z['hours'])!=9504 or len(applied[z['id']])!=8760:raise ValueError('source_calendar_changed')
        for n,h in enumerate(z['hours']):
            before=original.hours[n];r=applied[z['id']][(n-744)%8760]*1000
            h['internal_gains_w']=before.internal_gains_w+r
            h['internal_convective_fraction']=(store_gain.signed_gain_fraction(before.internal_gains_w,
                before.internal_convective_fraction,r,original.internal_convective_fraction) if r<0 else
                penb_internal_gains.with_recoverable(before.internal_gains_w,before.internal_convective_fraction,r))
    if expected!=physical.model_dump(mode='json'):raise ValueError('actual_differs_from_fresh_source_except_applied_signed_gain')
    if ctx.actual['thermal'].get('hours_calculated')!=8760 or len(ctx.actual['thermal'].get('hourly') or [])!=8760:
        raise ValueError('actual_annual_result_incomplete')
    if any(set(row['zones'])!=set(applied) for row in ctx.actual['thermal']['hourly']):raise ValueError('actual_result_row_zone_ids_changed')
    ns,_,_=_projection()
    fresh=ns['build_source_ledger'](base,physical,ctx.compiled['services'],applied)
    if fresh!=ctx.source_ledger or not fresh['complete']:raise ValueError('fresh_source_ledger_changed')
    return fresh


def prepare_context(document,configuration,actual):
    """Exactly one whole source compile; no references or annual calculation."""
    source_review()
    if not isinstance(document,Document) or not isinstance(configuration,Assessment):raise ValueError('typed_source_required')
    if not isinstance(actual.get('physical_input'),kernel.Building):raise ValueError('typed_actual_final_input_required')
    compiled=adapter.compile_project(document,configuration)
    ns,_,_=_projection()
    ledger=ns['build_source_ledger'](compiled['actual'],actual['physical_input'],compiled['services'],actual['applied_recoveries_kwh'])
    ctx=Context(document,configuration,compiled,actual,ledger,dict(document_sha256=native_sha(document),
        configuration_sha256=native_sha(configuration),fresh_compiled_input_sha256=native_sha(compiled['actual']),
        actual_final_input_sha256=native_sha(actual['physical_input'])))
    _check_context(ctx)
    return ctx


def counterfactual_input(ctx):
    _check_context(ctx)
    raw=ctx.actual['physical_input'].model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:h['internal_gains_w']=0.
        for s in z['surfaces']:
            if s['boundary']=='outdoors':s['window_solar_transmittance']=0.
    return kernel.Building.model_validate(raw)


def _check_pair(ctx,without):
    _check_context(ctx)
    expected=counterfactual_input(ctx)
    if without.get('input_sha256')!=native_sha(expected):raise ValueError('counterfactual_input_identity_changed')
    if without.get('implementation_sha256')!=kernel.IMPLEMENTATION_SHA256 or without.get('engine')!=kernel.VERSION:
        raise ValueError('counterfactual_result_kernel_revision_changed')
    if without.get('hours_calculated')!=8760 or len(without.get('hourly') or [])!=8760:raise ValueError('counterfactual_annual_result_incomplete')
    ids={z.id for z in expected.zones}
    if any(set(row['zones'])!=ids for row in without['hourly']):raise ValueError('counterfactual_result_row_zone_ids_changed')
    return expected


def _signed_audit(section):
    output={}
    for zid,days in section['audit']['daily_source_allocation'].items():
        row={}
        for field in ('gross_kwh','attributed_kwh'):
            values=[d[field]['applied_system_recoveries'] for d in days]
            row[field]=dict(positive_kwh=math.fsum(v for v in values if v>0),
                negative_kwh=math.fsum(v for v in values if v<0),net_kwh=math.fsum(values))
        row['nonpositive_total_days']=[d['day'] for d in days if math.fsum(d['gross_kwh'].values())<=0]
        row['negative_source_days']=[d['day'] for d in days if d['gross_kwh']['applied_system_recoveries']<0]
        output[zid]=row
    return output


def build_diagnostic(ctx,without,*,signed=True):
    """No solver: apply the locally projected old reporting code to a pair."""
    _check_pair(ctx,without)
    ns,proof,_=_projection(signed=signed)
    value=ns['calculate'](ctx.actual['physical_input'],ctx.actual['thermal'],without=without,
        source_ledger=ctx.source_ledger,services=ctx.compiled['services'])
    if signed:
        section=value['section_E']
        section['signed_system_source_audit']=_signed_audit(section)
        section['source_primary_basis']=dict(Annex4='Vyhl264/2020 current consolidated2024-09-01 Annex4 E p32',
            ISO_definitions='Official ISO52018-1:2017 OBP3.3.4–6,3.6.1/3/6 citing ISO52000-1; negative sinks remain signed internal sources')
        section['publisher_convention_not_normative_formula']=True
        section['public_admission_accepted']=False
        value['scope']='Unreleased diagnostic two-zone uncoupled H-only signed daily reporting convention'
        value['source_url']=SOURCE
        value['source_projection_review']=proof
        value['source_context']=dict(ctx.source_identity)
        value['public_admission_accepted']=False
        value['unreleased_reason']=UNRELEASED_CUT_STATE_PROOF
    return value


def diagnostic_complete_reporting_data(value):
    """Arithmetic/schema diagnostic only; never releases the source gate."""
    ns,_,_=_projection()
    if not ns['complete_reporting_data'](value):return False
    try:
        if value.get('public_admission_accepted') is not False:return False
        if value.get('publisher_convention_not_normative_formula') is not True:return False
        if value['signed_system_source_audit']!=_signed_audit(value):return False
        return True
    except (ValueError,KeyError,TypeError):return False


def validate_diagnostic(ctx,without,value):
    """Fresh pair/source binding in addition to independent legacy arithmetic."""
    try:
        _check_pair(ctx,without)
        if not diagnostic_complete_reporting_data(value['section_E']):return dict(verified=False,reasons=['diagnostic_reporting_payload_incomplete'])
        expected=build_diagnostic(ctx,without)
        if expected!=value:return dict(verified=False,reasons=['diagnostic_payload_differs_from_fresh_source_and_result_pair'])
        return dict(verified=True,reasons=[],public_admission_accepted=False,
            status='diagnostic_arithmetic_and_pair_binding_only',whole_PENB_accepted=False,can_issue=False)
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as error:
        return dict(verified=False,reasons=[str(error)],public_admission_accepted=False)


def selected(configuration,compiled,actual):
    """Branch selection only; it grants neither method nor document admission."""
    try:
        return (isinstance(configuration,Assessment) and _structural_route(compiled['actual'])
            and _structural_route(actual['physical_input'])
            and configuration.zone_coupling=='uncoupled_iso52016'
            and configuration.pv.thermal_preheater is not None
            and configuration.pv.thermal_preheater.zone_id in {z.id for z in compiled['actual'].zones}
            and compiled['configuration_sha256']==digest(configuration.model_dump(mode='json'))
            and actual['thermal']['input_sha256']==native_sha(actual['physical_input']))
    except (KeyError,TypeError,AttributeError):return False


def _thermal_capability():
    """Only reviewed literal bytes load a public fresh evaluator."""
    folder=Path(kernel.__file__).parent
    if any(len(v)!=64 or any(c not in '0123456789abcdef' for c in v) for v in THERMAL_SOURCE_PINS.values()):
        raise ValueError(UNRELEASED_CUT_STATE_PROOF)
    seen={n:hashlib.sha256((folder/n).read_bytes()).hexdigest() for n in THERMAL_SOURCE_PINS}
    if seen!=THERMAL_SOURCE_PINS:raise ValueError('unreviewed_thermal_admission_source')
    module=importlib.import_module('backend.penb_multizone_thermal_acceptance')
    if Path(module.__file__).resolve()!=(folder/'penb_multizone_thermal_acceptance.py').resolve():
        raise ValueError('thermal_evaluator_module_origin_changed')
    return module,seen


def _admission_with_capability(ctx,capability):
    """Private pure protocol seam; test stubs here are NOT release authority."""
    _check_context(ctx);counter=counterfactual_input(ctx)
    actual_proof=capability.evaluate_building(ctx.actual['physical_input'],ctx.actual['thermal'])
    if not all(actual_proof.get(k) is True for k in THERMAL_FLAGS):raise ValueError('actual_thermal_fresh_comparison_failed')
    counterpart=ctx.counterfactual_thermal
    if counterpart is not None:_check_pair(ctx,counterpart)
    counter_proof=capability.evaluate_building(counter,counterpart)
    required=THERMAL_FLAGS if counterpart is not None else THERMAL_FLAGS[:3]
    if not all(counter_proof.get(k) is True for k in required):raise ValueError('counterfactual_thermal_fresh_comparison_failed')
    return dict(verified=counterpart is not None,
        ready_to_calculate_counterfactual=True,
        status='fresh_actual_and_counterfactual_compared' if counterpart is not None else 'fresh_actual_and_counterfactual_inputs_preflight',
        actual_input_sha256=native_sha(ctx.actual['physical_input']),counterfactual_input_sha256=native_sha(counter),
        actual={k:actual_proof.get(k) is True for k in THERMAL_FLAGS},
        counterfactual={k:counter_proof.get(k) is True for k in THERMAL_FLAGS},
        actual_thermal_sha256=digest(ctx.actual['thermal']),
        counterfactual_thermal_sha256=digest(counterpart) if counterpart is not None else None,
        counterpart_result_compared=counterpart is not None,runtime_artifact_receipts_read=False,
        whole_PENB_accepted=False,can_issue=False)


def admission_review(ctx=None):
    try:
        source_review();capability,pins=_thermal_capability()
        if not isinstance(ctx,Context):raise ValueError('typed_internal_context_required')
        result=_admission_with_capability(ctx,capability)
        _,after=_thermal_capability()
        if after!=pins:raise ValueError('thermal_sources_changed_during_fresh_comparison')
        result['thermal_source_sha256']=pins
        result['source_verified']=True
        return result
    except (ValueError,KeyError,TypeError,AttributeError,OSError,ArithmeticError) as error:
        return dict(verified=False,ready_to_calculate_counterfactual=False,status='unreleased_or_unverified',
            reason=str(error),source_verified=False,runtime_artifact_receipts_read=False,whole_PENB_accepted=False,can_issue=False)


def _hourly_signed_audit(section):
    rows={}
    for zid,row in section['audit']['source_ledger']['zones'].items():
        values=[v/1000 for v in row['sources_w']['applied_system_recoveries']]
        rows[zid]=dict(aggregation_interval='hour',positive_kwh=math.fsum(v for v in values if v>0),
            negative_kwh=math.fsum(v for v in values if v<0),net_kwh=math.fsum(values),negative_hours=sum(v<0 for v in values))
    return rows


def _finish_admitted_pair(ctx,without,proof,*,thermal_source_pins):
    """Pure shaping after fresh checks; callable privately with marked stubs."""
    _check_pair(ctx,without)
    if (proof.get('verified') is not True or proof.get('counterpart_result_compared') is not True
            or any(not all(proof[role].get(k) is True for k in THERMAL_FLAGS) for role in ('actual','counterfactual'))):
        raise ValueError('both_fresh_thermal_results_required')
    if (proof.get('actual_input_sha256')!=ctx.actual['thermal']['input_sha256'] or
            proof.get('counterfactual_input_sha256')!=without['input_sha256'] or
            proof.get('actual_thermal_sha256')!=digest(ctx.actual['thermal']) or proof.get('counterfactual_thermal_sha256')!=digest(without)):
        raise ValueError('fresh_thermal_proof_pair_identity_changed')
    value=build_diagnostic(ctx,without);section=value['section_E']
    value['scope']='Source-admitted two-zone uncoupled H-only signed daily reporting convention'
    value['public_admission_accepted']=True;value.pop('unreleased_reason',None)
    section['public_admission_accepted']=True
    section['signed_system_source_audit_aggregation_interval']='day'
    section['signed_hourly_system_source_audit']=_hourly_signed_audit(section)
    binding=dict(ctx.source_identity,counterfactual_input_sha256=without['input_sha256'],
        source_ledger_sha256=digest(ctx.source_ledger),actual_thermal_sha256=digest(ctx.actual['thermal']),
        counterfactual_thermal_sha256=digest(without),thermal_implementation_sha256=kernel.IMPLEMENTATION_SHA256,
        zone_ids=sorted(ctx.source_ledger['zones']))
    section['reporting_source_binding']=binding;value['reporting_source_binding']=deepcopy(binding)
    section['fresh_thermal_pair_review']=dict(proof,thermal_source_sha256=dict(thermal_source_pins))
    if not _strict_admitted_reporting_data(section,expected_actual_input_sha256=binding['actual_final_input_sha256']):
        raise ValueError('admitted_reporting_payload_incomplete')
    return value


def _strict_admitted_reporting_data(value,*,expected_actual_input_sha256):
    """Private arithmetic/metadata validator, no public source release here."""
    try:
        if value.get('public_admission_accepted') is not True or value.get('publisher_convention_not_normative_formula') is not True:return False
        if value.get('full_czech_section_E_validated') is not False:return False
        ns,_,_=_projection()
        if not ns['complete_reporting_data'](value):return False
        if value['signed_system_source_audit']!=_signed_audit(value):return False
        if value['signed_system_source_audit_aggregation_interval']!='day' or value['signed_hourly_system_source_audit']!=_hourly_signed_audit(value):return False
        b=value['reporting_source_binding'];p=value['fresh_thermal_pair_review'];actual=b['actual_final_input_sha256'];counter=b['counterfactual_input_sha256']
        if not isinstance(expected_actual_input_sha256,str) or actual!=expected_actual_input_sha256:return False
        hashes=['document_sha256','configuration_sha256','fresh_compiled_input_sha256','actual_final_input_sha256',
            'counterfactual_input_sha256','source_ledger_sha256','actual_thermal_sha256','counterfactual_thermal_sha256','thermal_implementation_sha256']
        if any(not isinstance(b[k],str) or len(b[k])!=64 or any(c not in '0123456789abcdef' for c in b[k]) for k in hashes):return False
        if actual==counter or actual!=value['audit']['source_reconciliation']['actual_input_sha256'] or actual!=value['audit']['source_ledger']['actual_input_sha256']:return False
        if b['source_ledger_sha256']!=digest(value['audit']['source_ledger']):return False
        if b['thermal_implementation_sha256']!=kernel.IMPLEMENTATION_SHA256:return False
        if b['zone_ids']!=sorted(value['audit']['zones']) or len(b['zone_ids'])!=2:return False
        if p.get('verified') is not True or p.get('counterpart_result_compared') is not True or p.get('runtime_artifact_receipts_read') is not False:return False
        if p.get('actual_input_sha256')!=actual or p.get('counterfactual_input_sha256')!=counter:return False
        if p.get('actual_thermal_sha256')!=b['actual_thermal_sha256'] or p.get('counterfactual_thermal_sha256')!=b['counterfactual_thermal_sha256']:return False
        if any(not all(p[role].get(k) is True for k in THERMAL_FLAGS) for role in ('actual','counterfactual')):return False
        return True
    except (ValueError,KeyError,TypeError,AttributeError):return False


def complete_reporting_data(value,*,expected_actual_input_sha256=None):
    """Public admitted shape only; diagnostics never satisfy this validator."""
    try:
        source_review();_,pins=_thermal_capability()
        if not _strict_admitted_reporting_data(value,expected_actual_input_sha256=expected_actual_input_sha256):return False
        if value['fresh_thermal_pair_review']['thermal_source_sha256']!=pins:return False
        _,after=_thermal_capability()
        return after==pins
    except (ValueError,KeyError,TypeError,AttributeError,OSError):return False


def calculate_admitted(ctx,*,_optional_saved_pair_for_tests_only=None):
    """Public caller cannot supply release flags, proof receipts or callbacks.

    The underscored saved pair is a Python test seam, never a request-schema
    field. It cannot bypass source release or either fresh thermal checker.
    """
    if ctx.counterfactual_thermal is not None:raise ValueError('new_internal_context_required')
    preflight=admission_review(ctx)
    if preflight.get('ready_to_calculate_counterfactual') is not True or preflight.get('source_verified') is not True:
        raise ValueError('signed_E_public_source_gate_unreleased_or_inputs_unverified')
    without=(_optional_saved_pair_for_tests_only if _optional_saved_pair_for_tests_only is not None else
        kernel.calculate(counterfactual_input(ctx),include_hourly=True))
    paired=deepcopy(ctx);paired.counterfactual_thermal=without
    proof=admission_review(paired)
    if proof.get('verified') is not True:raise ValueError('signed_E_fresh_pair_not_admitted')
    value=_finish_admitted_pair(paired,without,proof,thermal_source_pins=proof['thermal_source_sha256'])
    if not complete_reporting_data(value['section_E'],expected_actual_input_sha256=ctx.actual['thermal']['input_sha256']):
        raise ValueError('signed_E_public_reporting_contract_rejected')
    return value


def source_preflight():
    """Fresh reviewed bytes only; this is not physical/result admission."""
    try:
        source_review();_,pins=_thermal_capability()
        return dict(source_ready=True,thermal_source_sha256=pins,
            result_admission_established=False,whole_PENB_accepted=False,can_issue=False)
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as error:
        return dict(source_ready=False,reason=str(error),result_admission_established=False,
            whole_PENB_accepted=False,can_issue=False)


def _without_gain_reporting(services):
    value=deepcopy(services)
    for row in value['zones'].values():
        row.pop('hourly_gain_sources_w',None);row.pop('gain_sources_stage',None)
    return value


def route(configuration,compiled,actual,*,source_document,source_ledger,services,
          thermal_calculator=None,_optional_saved_pair_for_tests_only=None):
    """Small server-owned E router; ordinary/active positive paths stay exact.

    No request-schema field exposes the underscored test seam. Unreleased
    sources retain the old working reporting path, with its old limitations.
    """
    if (thermal_calculator is not None or source_document is None or
            not selected(configuration,compiled,actual) or source_preflight()['source_ready'] is not True):
        return legacy.calculate(actual['physical_input'],actual['thermal'],source_ledger=source_ledger,
            services=services,thermal_calculator=thermal_calculator)
    ctx=prepare_context(source_document,configuration,actual)
    if native_sha(compiled['actual'])!=ctx.source_identity['fresh_compiled_input_sha256']:
        raise ValueError('pipeline_original_input_differs_from_fresh_compile')
    if ctx.source_ledger!=source_ledger:
        raise ValueError('pipeline_source_ledger_differs_from_fresh_compile_and_applied_sources')
    if _without_gain_reporting(services)!=_without_gain_reporting(ctx.compiled['services']):
        raise ValueError('pipeline_source_services_changed')
    return calculate_admitted(ctx,_optional_saved_pair_for_tests_only=_optional_saved_pair_for_tests_only)


def allocation_witness(gross,effect):
    """Test seam executes the exact projected allocation expression AST."""
    _,_,functions=_projection()
    node=next(n for n in ast.walk(functions['_section_E']) if isinstance(n,ast.Assign)
        and any(isinstance(t,ast.Name) and t.id=='allocation' for t in n.targets))
    total=math.fsum(gross.values());scope=dict(gross=gross,effect=effect,total=total,valid=total>0)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[deepcopy(node)],type_ignores=[])),
        '<exact-section-E-allocation-witness>','exec'),scope)
    return scope['allocation']
