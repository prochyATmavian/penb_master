"""UNRELEASED staged C5 source preservation for the literal old None path.

Public review reads source bytes itself. The pure projector is diagnostic;
its success never supplies a reviewed future source hash. No shared H/TV
configuration is accepted here and no calculation equation is specialized.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
from pathlib import Path
import re

METHOD = 'C5-original-shared-supply-None-store-entry-preservation-v1-staged'
PROJECT_SOURCE = 'penb_thermal_store_project.py'
ORIGINAL_SOURCE_SHA256 = '67540f8400faaea832ba75dd9ef92086665153ad28043bb65bb6f8638fcc1356'
ORIGINAL_MODULE_AST_SHA256 = '5294e72755d12d6b3d3a6c1cdc06027acdf8888a63e303778573bb2ca89dccd9'
ORIGINAL_CALCULATE_AST_SHA256 = '6fb242ef57106afe31b10da2a0ce76a5c9975ddf8f4e0bf206b78e7e98c95499'
ORIGINAL_BODY_AST_SHA256 = '38acc1cd189f6cd2d416ab44d40962cd42c3a1552ecddd0a6fe2de6fa2934392'
REVIEWED_FUTURE_PROJECT_SHA256 = '5d74b3f843a5eec37c66e6910edec2e188fa337fdbe44b9d789c2e72fe6ae849'

# Independent literal, not imported from the proposed shared adapter.
ENTRY_HOOK = '''if configuration.shared_heating_dhw_supply is not None:
    from . import penb_shared_floor_store
    return penb_shared_floor_store.calculate_main(thermal,services,configuration,calculator,with_context=with_context)'''


class Rejected(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _need(condition, code):
    if not condition:
        raise Rejected(code)


def _dump(node):
    return ast.dump(node, include_attributes=False)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _ast_sha(node):
    return _sha(_dump(node).encode())


def project_source(raw):
    """Remove zero or one exact hook; recover every original AST operand."""
    _need(type(raw) is bytes, 'source_bytes_required')
    try:
        tree = ast.parse(raw)
    except (SyntaxError, UnicodeDecodeError) as error:
        raise Rejected('invalid_python_source') from error
    entries = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'calculate_main']
    _need(len(entries) == 1, 'calculate_main_not_unique')
    function = entries[0]
    hook_ast = _dump(ast.parse(ENTRY_HOOK).body[0])
    hooks = [n for n in function.body if _dump(n) == hook_ast]
    _need(len(hooks) <= 1, 'duplicate_entry_hook')
    if hooks:
        _need(len(function.body) > 1 and function.body[1] is hooks[0]
            and isinstance(function.body[0], ast.Expr)
            and isinstance(function.body[0].value, ast.Constant)
            and type(function.body[0].value.value) is str, 'entry_hook_moved')
        function.body.remove(hooks[0])
    _need(_ast_sha(function) == ORIGINAL_CALCULATE_AST_SHA256,
        'original_calculate_AST_changed')
    body_sha = _ast_sha(ast.Module(body=deepcopy(function.body), type_ignores=[]))
    _need(body_sha == ORIGINAL_BODY_AST_SHA256, 'original_calculate_body_AST_changed')
    _need(_ast_sha(tree) == ORIGINAL_MODULE_AST_SHA256, 'original_module_AST_changed')
    return dict(projection_verified=True, exact_entry_hook_count=len(hooks),
        original_module_AST_sha256=ORIGINAL_MODULE_AST_SHA256,
        original_calculate_AST_sha256=ORIGINAL_CALCULATE_AST_SHA256,
        original_calculate_body_AST_sha256=body_sha,
        whole_original_module_recovered=True, original_shared_exclusion_retained=True,
        shared_supply_accepted=False, numerical_equations_changed=False)


def _strict_original_none(configuration):
    from .penb_assessment_models import Assessment
    _need(type(configuration) is Assessment, 'validated_Assessment_required')
    # Inspect the ORIGINAL object first. Validation cannot turn {} or another
    # false-like caller operand into permission to use this branch.
    _need(configuration.shared_heating_dhw_supply is None,
        'strict_original_shared_supply_None_required')
    typed = Assessment.model_validate(configuration.model_dump(mode='python'))
    _need(typed.shared_heating_dhw_supply is None,
        'strict_validated_shared_supply_None_required')
    return typed


def _review_bytes(configuration, raw):
    """Internal decision seam for tests; public review never accepts bytes."""
    result = dict(method=METHOD, verified=False, reasons=[],
        original_shared_supply_is_None=False, projection=None,
        observed_source_sha256=None, source=PROJECT_SOURCE,
        future_literal_pin_released=False, future_bridge_active=False,
        source_choice_or_C5_math_changed=False, shared_supply_accepted=False,
        whole_PENB_accepted=False, can_issue=False)
    try:
        _strict_original_none(configuration)
        result['original_shared_supply_is_None'] = True
        projection = project_source(raw)
        result['projection'] = projection
        observed = _sha(raw)
        result['observed_source_sha256'] = observed
        if observed == ORIGINAL_SOURCE_SHA256:
            _need(projection['exact_entry_hook_count'] == 0, 'original_source_hook_inventory')
            result['verified'] = True
            result['source_revision'] = 'existing_original_reviewed_source'
        else:
            released = re.fullmatch(r'[0-9a-f]{64}', REVIEWED_FUTURE_PROJECT_SHA256) is not None
            result['future_literal_pin_released'] = released
            _need(released, 'future_project_literal_pin_unreleased')
            _need(observed == REVIEWED_FUTURE_PROJECT_SHA256, 'future_project_literal_pin_mismatch')
            _need(projection['exact_entry_hook_count'] == 1, 'future_exact_entry_hook_required')
            result.update(verified=True, future_bridge_active=True,
                source_revision='reviewed_exact_entry_hook_original_None_path')
    except (Rejected, ValueError, TypeError, KeyError, AttributeError) as error:
        result['reasons'].append(getattr(error, 'code', str(error)))
    return result


def _read_project_source():
    from . import epb_building
    return (Path(epb_building.__file__).resolve().parent / PROJECT_SOURCE).read_bytes()


def review(configuration):
    """Fresh code-owned bytes, strict original None, no caller root or hash."""
    try:
        _strict_original_none(configuration)
        raw = _read_project_source()
        result = _review_bytes(configuration, raw)
        if raw != _read_project_source():
            result['verified'] = result['future_bridge_active'] = False
            result['reasons'].append('project_source_changed_during_review')
        result['fresh_source_reads'] = 2
        result['caller_hash_or_saved_PASS_consumed'] = False
        return result
    except (OSError, Rejected, ValueError, TypeError, KeyError, AttributeError) as error:
        return dict(method=METHOD, verified=False,
            reasons=[getattr(error, 'code', str(error))], future_bridge_active=False,
            shared_supply_accepted=False, whole_PENB_accepted=False, can_issue=False)
