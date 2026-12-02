"""Source-preserved classification-only SALE reference handoff.

The closed scalar function is executed in a private globals copy after one
reversible control-only default of its unused requirement-regime argument.
No original function/global, scalar equation or annual operand is changed.
"""
import ast
from copy import deepcopy
import hashlib,json
from pathlib import Path

from . import penb_ground_acceptance as ground
from . import penb_sale_lighting_scope as lighting

METHOD='existing-sale-source-preserved-classification-envelope-floor-v1'
PASS='verified_component_for_declared_scope'
GROUND_SOURCE_SHA='323805e0c05281ad9156322e588b6a989c6ffe1faf86f23154eb245feefa85af'
GROUND_FUNCTION_AST_SHA='268eb61a4c10ca3f6faae3ccabc2cba22325b5e1f0c55b87271d8d3fc5dd8841'
FLOOR='reference_ground_hourly_minimum'

def _hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def selected(configuration,compiled):
    # This successor retains the already reviewed narrow SALE/no-active/
    # hourly-lighting source scope; other methods keep their original state.
    return lighting.selected(configuration,compiled)and bool(configuration.ground_basements)

def _operator(configuration,compiled):
    """Fresh scalar operator, with no source-certification claim of its own."""
    from . import penb_assessment_calc
    plan=penb_assessment_calc.reference_plan(compiled,configuration)
    if not selected(configuration,compiled)or plan['requirement_applicable']is not False or plan['requirement_regime']is not None:
        raise ValueError('The correction requires genuine SALE requirement-N/A with its unchanged None legal regime.')
    if compiled.get('configuration_sha256')!=_hash(configuration.model_dump(mode='json')):
        raise ValueError('Scalar wrapper configuration differs from the compiled source.')
    source=Path(ground.__file__).read_bytes()
    if hashlib.sha256(source).hexdigest()!=GROUND_SOURCE_SHA:
        raise ValueError('The original ground scalar source changed; no source pin is auto-refreshed.')
    original=next(n for n in ast.parse(source.decode()).body if isinstance(n,ast.FunctionDef)and n.name=='envelope_observation')
    if hashlib.sha256(ast.dump(original,include_attributes=False).encode()).hexdigest()!=GROUND_FUNCTION_AST_SHA:
        raise ValueError('The complete original scalar signature/body differs from the reviewed AST.')
    expected=ast.parse("plan['requirement_regime']",mode='eval').body
    replacement=ast.parse("plan['requirement_regime'] or 'nzeb_2022'",mode='eval').body
    class DefaultOnly(ast.NodeTransformer):
        count=0
        def visit_keyword(self,node):
            if node.arg=='requirement_regime'and ast.dump(node.value,include_attributes=False)==ast.dump(expected,include_attributes=False):
                self.count+=1;node.value=deepcopy(replacement)
            return self.generic_visit(node)
    fix=DefaultOnly();changed=fix.visit(deepcopy(original))
    if fix.count!=1:raise ValueError('Unexpected classification-only argument substitution inventory.')
    class Reverse(ast.NodeTransformer):
        count=0
        def visit_keyword(self,node):
            if node.arg=='requirement_regime'and ast.dump(node.value,include_attributes=False)==ast.dump(replacement,include_attributes=False):
                self.count+=1;node.value=deepcopy(expected)
            return self.generic_visit(node)
    reverse=Reverse();restored=reverse.visit(deepcopy(changed))
    if reverse.count!=1 or ast.dump(restored,include_attributes=False)!=ast.dump(original,include_attributes=False):
        raise ValueError('The entire original scalar AST is not exactly reversible.')
    namespace=dict(vars(ground))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[changed],type_ignores=[])),
        '<source-preserved-classification-only-ground-envelope>','exec'),namespace)
    scalar=namespace['envelope_observation'](configuration,compiled)
    if set(scalar.get('cases',{}))!={'actual','classification'}:
        raise ValueError('The fresh scalar must contain actual/classification only, never an invented requirement role.')
    return dict(scalar=scalar,legal_reference_plan=plan,original_ground_source_sha256=GROUND_SOURCE_SHA,
        original_envelope_function_AST_sha256=GROUND_FUNCTION_AST_SHA,
        exactly_one_unused_classification_builder_argument_defaulted=True,entire_function_AST_reversal_verified=True,
        original_module_globals_modified=False,annual_solver_calls=0,scalar_equations_changed=False,
        annual_ground_operands_changed=False,source_semantics_certified=False,whole_PENB_accepted=False,can_issue=False)

def evaluate(configuration,compiled,*,source_document=None):
    result=dict(method=METHOD,applicable=selected(configuration,compiled),verified=False,
        whole_PENB_accepted=False,source_semantics_certified=False,annual_solver_calls=0,can_issue=False)
    if not result['applicable']:return dict(result,status='not_applicable')
    try:
        # Reuse the already independently reviewed full current-source,
        # native actual/full ordered service binding; do not trust metadata.
        binding=lighting.evaluate(configuration,compiled,source_document=source_document)
        if binding.get('verified')is not True:raise ValueError('Current source/native binding failed: '+repr(binding.get('reasons')))
        # The scalar/reference builders additionally consume these producer
        # metadata operands. Legitimate actual/services identity alone must
        # not authenticate a changed envelope area or reference assignment.
        from . import penb_project_adapter
        fresh=penb_project_adapter.compile_project(source_document,configuration)
        fields=('envelope','reference_elements','partition_constructions','energy_reference_area_m2')
        metadata={key:compiled[key]for key in fields}
        if _hash(metadata)!=_hash({key:fresh[key]for key in fields}):
            raise ValueError('Scalar/reference producer operands differ from a fresh current-source compilation.')
        raw=ground.envelope_observation(configuration,compiled)
        proof=_operator(configuration,compiled);scalar=proof['scalar'];floor=scalar['reference_floor_minimum_interpretation']
        if scalar.get('status')!=PASS or scalar.get('reasons'):
            raise ValueError('The unchanged scalar arithmetic rejected this context: '+repr(scalar.get('reasons')))
        if floor.get('blocking')is not False or floor.get('scalar_requirement_verified')is not True:
            raise ValueError('Reference floor scalar/activation is not current and verified.')
        if floor.get('hourly_minimum_transform_verified')is not False or floor.get('numerical_ground_operands_changed')is not False:
            raise ValueError('The disclosed floor interpretation may not become a new hourly5C method or change operands.')
        result.update(proof,verified=True,status=PASS,fresh_source_native_binding=binding,
            original_failed_scalar=raw,classification_builder_regime='nzeb_2022',fabricated_requirement_case=False,
            scalar_reference_source_metadata_sha256=_hash(metadata),scalar_reference_source_metadata_fields=list(fields))
    except (ValueError,KeyError,TypeError,AttributeError,OSError)as error:
        result.update(status='input_context_missing',reasons=[str(error)])
    return result

def _floor_row(proof):
    from . import penb_verification_scope as closed
    interpretation=proof['scalar']['reference_floor_minimum_interpretation'];active=interpretation['active']
    row=dict(id=FLOOR,status=closed.REFERENCE_FLOOR_MINIMUM_NOTICE if active else'not_applicable',
        applicability='present'if active else'absent',scope=closed.REFERENCE_FLOOR_MINIMUM_SCOPE,
        reason=interpretation['disclosure'],evidence=[_hash(proof)])
    if type(active)is not bool or active and not closed.reference_floor_minimum_notice_is_disclosed(row,interpretation):
        raise ValueError('The exact current floor disclosure predicate rejected the fresh scalar.')
    return row

def report_overlay(original,configuration,compiled,*,source_document=None):
    result=lighting.report_overlay(original,configuration,compiled,source_document=source_document)
    if not selected(configuration,compiled):return result
    proof=evaluate(configuration,compiled,source_document=source_document)
    result=deepcopy(result);rows=result['components']
    originals={ident:[r for r in rows if r['id']==ident]for ident in('uem',FLOOR)}
    if any(len(v)!=1 for v in originals.values()):raise ValueError('The original scalar/floor method inventory is not unique.')
    result['existing_sale_reference_context_review']=dict(proof,original_components={k:v[0]for k,v in originals.items()},
        original_floor_interpretation=deepcopy(result.get('reference_floor_minimum_interpretation')))
    if not proof['verified']:return result
    uem=deepcopy(originals['uem'][0]);uem.update(status=PASS,
        reason='The unchanged original scalar Uem/floor arithmetic freshly verified actual and classification-only reference under the genuine SALE/N/A legal plan; no annual operand or hourly minimum was changed.',evidence=[_hash(proof)])
    replacements={'uem':uem,FLOOR:_floor_row(proof)}
    result['components']=[replacements.get(r['id'],r)for r in rows]
    result['reference_floor_minimum_interpretation']=proof['scalar']['reference_floor_minimum_interpretation']
    return result

def gaps_overlay(original,configuration,compiled,*,source_document=None):
    result=lighting.gaps_overlay(original,configuration,compiled,source_document=source_document)
    if not selected(configuration,compiled):return result
    proof=evaluate(configuration,compiled,source_document=source_document)
    if not proof['verified']:return result
    _floor_row(proof)
    return [deepcopy(r)for r in result if r.get('id')not in('uem',FLOOR)]

def floor_interpretation_overlay(original,configuration,compiled):
    """Independent scalar rereader for completion/variant; no source waiver.

    Callers still compare this fresh operator's exact interpretation against
    the separately source-bound current report and its unchanged disclosure
    predicate. Outside the declared scope the original object is untouched.
    """
    if not selected(configuration,compiled):return original
    return _operator(configuration,compiled)['scalar']['reference_floor_minimum_interpretation']
