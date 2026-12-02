"""The independent emission reviewer must observe the complete native kernel.

The source inventories are maintained independently. A new kernel dependency
cannot silently disappear from the loaded-source freshness check.
"""
import ast
import hashlib
from pathlib import Path

from backend import epb_building as m2
from backend import penb_emission_main_acceptance as review


def _kernel_dependencies():
    tree = ast.parse(Path(m2.__file__).read_text())
    assignment = next(node for node in tree.body if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == 'IMPLEMENTATION_SHA256'
            for target in node.targets))
    return next([item.value for item in node.elts] for node in ast.walk(assignment)
        if isinstance(node, ast.List) and node.elts
        and all(isinstance(item, ast.Constant) and isinstance(item.value, str)
            and item.value.endswith('.py') for item in node.elts))


def _reviewer_dependencies():
    tree = ast.parse(Path(review.__file__).read_text())
    function = next(node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == '_dependencies')
    return ast.literal_eval(next(node.value for node in function.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == 'm2_files'
            for target in node.targets)))


def test_independent_reviewer_observes_same_ordered_native_dependency_inventory():
    canonical = _kernel_dependencies()
    assert _reviewer_dependencies() == canonical
    observation = review._dependencies()
    assert set(canonical) <= set(observation['files'])
    assert observation['loaded_sources_current']


def test_changed_ground_package_bytes_invalidate_loaded_kernel_observation(monkeypatch):
    package = Path(m2.__file__).with_name('penb_ground_property_package.py')
    original = Path.read_bytes
    before = original(package)

    def changed(path):
        value = original(path)
        return value + b'\n# authored stale-source mutation\n' if path == package else value

    monkeypatch.setattr(Path, 'read_bytes', changed)
    observation = review._dependencies()
    assert not observation['loaded_sources_current']
    assert observation['files'][package.name] != hashlib.sha256(before).hexdigest()
    assert m2.IMPLEMENTATION_SHA256
