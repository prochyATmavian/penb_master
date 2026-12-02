"""Entire old AST plus mutation traps for an unused optional ground route.

These solver-free checks preserve the previous scoped proof; they cannot
accept a selected new ground package or a universal Czech reference policy.
The two native 9504-hour regression probes are recorded separately.
"""
import ast
from copy import deepcopy
import gzip
import hashlib
from pathlib import Path

import pytest

from backend import epb_building
from backend import penb_ground_core_preservation as proof
from backend import penb_active_core_preservation as active
from backend import penb_actual_ventilation_acceptance as legacy

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT/'artifacts/penb-full-chain-2026-10-29/kernel-preservation001'


def normalized(tree):
    return ast.dump(tree, include_attributes=False)


def test_previous_full_source_and_AST_are_fixed_independent_observations():
    raw = (EVIDENCE/'before-epb_building.py').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == proof.PREVIOUS_SOURCE_SHA256
    expected = ast.parse(raw.decode())
    assert hashlib.sha256(normalized(expected).encode()).hexdigest() == proof.PREVIOUS_AST_SHA256
    source = (ROOT/'backend/epb_building.py').read_text()
    projected, inventory = proof.project_tree(source)
    assert normalized(projected) == normalized(expected)
    assert inventory == proof.EXPECTED_REMOVALS
    current = proof.review()
    assert current['verified'], current
    assert not current['source_package_authenticity_or_ground_method_accepted']
    assert not current['whole_PENB_accepted'] and not current['can_issue']


def test_exact_ground_projection_then_original_ten_AHU_additions_restores_runtime009():
    source = (ROOT/'backend/epb_building.py').read_text()
    tree, removals = proof.project_tree(source)
    assert removals == proof.EXPECTED_REMOVALS
    visitor = active._ProjectReviewedOptionalAdditions()
    original = visitor.visit(tree)
    assert dict(visitor.removed) == active.EXPECTED_REMOVALS
    assert hashlib.sha256(normalized(original).encode()).hexdigest() == active.ORIGINAL_AST_SHA256
    assert active.ORIGINAL_SOURCE_SHA256 == 'be4d66a27b9dac5abf03e92d0e9f54a905c48423118af9740c5b0a2767d2b27a'
    assert legacy.REVIEWED_SOURCES['epb_building.py'] == active.ORIGINAL_SOURCE_SHA256


@pytest.mark.parametrize('damage', [
    'old_capacity', 'old_ground_R', 'clock', 'default_selected',
    'wrong_none_branch', 'duplicate_exact_import', 'unknown_import',
    'double_new_operand', 'discard_role', 'extra_new_hook',
])
def test_projection_cannot_hide_an_equation_change_or_unknown_optional_delta(damage):
    original = (ROOT/'backend/epb_building.py').read_text()
    source = original
    if damage == 'old_capacity':
        source = source.replace('capacity[i]*(actual[i]-previous_state[i])',
            '2*capacity[i]*(actual[i]-previous_state[i])', 1)
    elif damage == 'old_ground_R':
        source = source.replace("r=element_ground['nodal_floor_resistance_m2k_w']",
            "r=2*element_ground['nodal_floor_resistance_m2k_w']", 1)
    elif damage == 'clock':
        source = source.replace('for n in range(9504):', 'for n in range(9503):', 1)
    elif damage == 'default_selected':
        source = source.replace('ground_source_packages: list[penb_ground_property_package.Package] | None = Field(default=None,',
            'ground_source_packages: list[penb_ground_property_package.Package] | None = Field(default=[],', 1)
    elif damage == 'wrong_none_branch':
        source = source.replace('if z.ground_source_packages is not None else None)',
            'if z.ground_source_packages is None else None)', 1)
    elif damage == 'duplicate_exact_import':
        source += '\nfrom . import penb_ground_property_package\n'
    elif damage == 'unknown_import':
        source += '\nfrom . import penb_chp_annual\n'
    elif damage == 'double_new_operand':
        source = source.replace("element_ground=(source_package['elements'][s.id]",
            "element_ground=(2*source_package['elements'][s.id]", 1)
    elif damage == 'discard_role':
        source = source.replace('calculation_role=next(iter(roles))', "calculation_role='actual'", 1)
    else:
        source += '\npenb_ground_property_package.build_for_zone(case, calculation_role="actual")\n'
    assert source != original, 'The mutation trap did not change a source operand.'
    observed = proof.project_source(source)
    assert (observed['normalized_ast_sha256'] != proof.PREVIOUS_AST_SHA256
        or not observed['exact_addition_inventory_matches'])


@pytest.mark.parametrize('target,reason', [
    ('epb_building.py', 'unreviewed_ground_extended_kernel_source_revision'),
    ('penb_ground_property_package.py', 'unreviewed_ground_property_package_source_revision'),
])
def test_changed_source_revision_is_rejected_even_when_AST_or_unused_branch_matches(monkeypatch, target, reason):
    original = Path.read_bytes
    def changed(path):
        data = original(path)
        return data+b'\n# Unreviewed source change.\n' if path.name == target else data
    monkeypatch.setattr(Path, 'read_bytes', changed)
    result = proof.review()
    assert not result['verified'] and reason in result['reasons']
    assert not result['legacy_equations_preserved_when_new_option_absent']


@pytest.mark.parametrize('name', ['two_zone_analytic', 'closed_basement'])
def test_existing_physical_case_dump_is_exactly_unchanged_when_option_is_None(name):
    raw = gzip.decompress((EVIDENCE/'before-native'/(name+'-input.json.gz')).read_bytes())
    case = epb_building.Building.model_validate_json(raw)
    before = case.model_dump_json()
    assert before.encode() == raw
    assert all(zone.ground_source_packages is None for zone in case.zones)
    assert all('ground_source_packages' not in zone.model_dump(mode='json') for zone in case.zones)
    for zone in case.zones:
        zone.explicit_ground_source_package()
    case.explicit_ground_matrix_route()
    assert case.model_dump_json() == before


def test_previous_AHU_projector_and_passive_equation_body_are_unchanged():
    old = ast.parse((EVIDENCE/'before-active-preservation.py').read_text())
    new = ast.parse((ROOT/'backend/penb_active_core_preservation.py').read_text())
    for name in ('_ProjectReviewedOptionalAdditions', '_original_passive_equations'):
        before = next(n for n in old.body if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name == name)
        after = next(n for n in new.body if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name == name)
        assert normalized(after) == normalized(before)
    assert legacy.REVIEWED_SOURCES['epb_building.py'] == active.ORIGINAL_SOURCE_SHA256


def test_public_preparation_helper_addition_does_not_change_any_package_equation():
    old = (EVIDENCE/'before-package-preparation.py').read_bytes()
    assert hashlib.sha256(old).hexdigest() == '15903a6f52fc6eccd80aa691adaf70a3c5a03ab2d392b405869b2723682349d6'
    before_context_fix = (EVIDENCE/'before-context-revision-fix.py').read_bytes()
    assert hashlib.sha256(before_context_fix).hexdigest() == 'cc2b3a476a63370a09f5284d322c5fe4067d5b38ae5f6ca8106586d2f85b2e46'
    current = ast.parse(before_context_fix.decode())
    additions = [n for n in current.body if isinstance(n, ast.FunctionDef) and n.name == 'preparation_contexts']
    assert len(additions) == 1
    current.body = [n for n in current.body if n not in additions]
    assert normalized(current) == normalized(ast.parse(old.decode()))


def test_final_context_revision_fix_is_exactly_source_locator_omission_and_audited_schema():
    before = ast.parse((EVIDENCE/'before-context-revision-fix.py').read_text())
    current = ast.parse((ROOT/'backend/penb_ground_property_package.py').read_text())
    old_function = next(n for n in before.body if isinstance(n, ast.FunctionDef) and n.name == 'context_digest')
    function = next(n for n in current.body if isinstance(n, ast.FunctionDef) and n.name == 'context_digest')
    # Require the one precise exclusion, retaining all physics and the source
    # SHA/title/edition. Generic source removal cannot pass this projection.
    exclusion = ast.parse("if isinstance(raw.get('source_basis'),dict):\n    raw['source_basis']={key:value for key,value in raw['source_basis'].items() if key!='locator'}").body[0]
    assert sum(normalized(n) == normalized(exclusion) for n in function.body) == 1
    result = function.body[-1]
    assert isinstance(result, ast.Return)
    call = result.value.args[0]
    assert isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == 'dict'
    schemas = [n for n in call.keywords if n.arg == 'schema']
    assert len(schemas) == 1 and schemas[0].value.value == 'rebuild.penb.ground-semantic-context/v1'
    projected_function = deepcopy(function)
    projected_function.body = [n for n in projected_function.body if normalized(n) != normalized(exclusion)]
    projected_function.body[-1].value.args[0].keywords = [n for n in projected_function.body[-1].value.args[0].keywords if n.arg != 'schema']
    # Documentation explicitly describes the reviewed semantic identity change.
    projected_function.body[0] = deepcopy(old_function.body[0])
    assert normalized(projected_function) == normalized(old_function)
    prepared = next(n for n in current.body if isinstance(n, ast.FunctionDef) and n.name == 'preparation_contexts')
    policies = [n for n in prepared.body[-1].value.keywords if n.arg == 'context_policy']
    expected = ast.parse("dict(context_policy=dict(schema='rebuild.penb.ground-semantic-context/v1', excluded_fields=['ground_source_packages','zone.source_basis.locator'], source_SHA_ground_source_and_all_physical_hourly_operands_preserved=True))", mode='eval').body.keywords[0]
    assert len(policies) == 1 and normalized(policies[0]) == normalized(expected)
    prepared.body[-1].value.keywords = [n for n in prepared.body[-1].value.keywords if n.arg != 'context_policy']
    current.body = [deepcopy(old_function) if n is function else n for n in current.body]
    assert normalized(current) == normalized(before)
