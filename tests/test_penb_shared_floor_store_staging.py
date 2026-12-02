"""Staging guard/source preservation tests; no thermal or annual calls."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import penb_shared_floor_store as route
from backend import penb_thermal_store_project as original
from backend import penb_shared_floor_store_acceptance as acceptance


def test_source_body_and_reverse_guard_projection_keep_original_namespace():
    before = dict(vars(original))
    review = route.source_review()
    local = route._local_calculator()
    assert review['verified'] and review['numerical_body_retained']
    assert local is not original.calculate_main
    assert local.__defaults__ == original.calculate_main.__defaults__
    assert local.__kwdefaults__ == original.calculate_main.__kwdefaults__
    assert local.__annotations__ == original.calculate_main.__annotations__
    assert local.__code__.co_flags == original.calculate_main.__code__.co_flags
    assert set(before) == set(vars(original))
    assert all(value is vars(original)[key] for key, value in before.items())


def test_exact_proposed_future_entry_hook_projects_to_the_same_whole_module():
    path = Path(original.__file__)
    _, _, count = route._reviewed_original_tree(path.read_bytes())
    assert count == 1


@pytest.mark.parametrize('replacement', [
    b'\nADDED_UNREVIEWED_MATH = 1.01\n',
    b'\ndef additional_unreviewed_function():\n    return 1.01\n',
])
def test_whole_module_rejects_additions_outside_the_single_reviewed_hook(replacement):
    with pytest.raises(ValueError, match='original_project_module_AST_changed'):
        route._reviewed_original_tree(Path(original.__file__).read_bytes() + replacement)


def test_original_equation_or_guard_mutation_is_not_projected_away():
    source = Path(original.__file__).read_bytes()
    for old, new in [
            (b'heater_ac=[row', b'heater_ac=[1.01*row'),
            (b"'shared_heating_dhw_supply','dedicated_dhw_supply'", b"'dedicated_dhw_supply'"),
            (b'unchanged_upstream_electricity(original_source', b'unchanged_upstream_electricity(source')]:
        assert old in source
        with pytest.raises((ValueError, SyntaxError)):
            route._reviewed_original_tree(source.replace(old, new, 1))


def test_dispatch_is_not_allowed_to_move_or_repeat():
    source = Path(original.__file__).read_text()
    function = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'calculate_main')
    hook = function.body.pop(1)
    function.body.insert(2, hook)
    tree = ast.parse(source)
    original_function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'calculate_main')
    original_function.body = function.body
    with pytest.raises(ValueError, match='entry_dispatch_moved'):
        route._reviewed_original_tree(ast.unparse(tree).encode())
    function.body.insert(1, hook)
    with pytest.raises(ValueError, match='duplicate_entry_dispatch'):
        route._reviewed_original_tree(ast.unparse(tree).encode())


@pytest.mark.parametrize('value', [True, False, float('nan'), float('inf'), -1., '1'])
def test_physical_numeric_and_calendar_contract_rejects_bool_nonfinite_and_falselike_values(value):
    with pytest.raises(ValueError):
        route._series(value, 'source_available_time', fraction=True)


def test_operating_budget_boundaries_are_closed_at_zero_and_one():
    assert route._series(0., 'source_available_time', fraction=True) == [0.] * 8760
    assert route._series(1., 'source_available_time', fraction=True) == [1.] * 8760
    with pytest.raises(ValueError):
        route._series(1.0000000001, 'source_available_time', fraction=True)
    with pytest.raises(ValueError):
        route._series([1.] * 8759, 'source_available_time', fraction=True)


def test_unknown_legal_reference_route_cannot_be_treated_as_known_not_applicable():
    with pytest.raises(ValueError, match='explicit_reference_requirement_route_required'):
        acceptance._reference_plan(SimpleNamespace(requirement_route=None), {})


@pytest.mark.parametrize('value', [None, 0, 1, 'false'])
def test_known_route_still_requires_an_explicit_boolean_applicability(monkeypatch, value):
    from backend import penb_assessment_calc
    monkeypatch.setattr(penb_assessment_calc, 'reference_plan', lambda *args: {'requirement_applicable': value})
    with pytest.raises(ValueError, match='reference_applicability_not_explicit'):
        acceptance._reference_plan(SimpleNamespace(requirement_route=object()), {})
