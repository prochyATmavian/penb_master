"""Exact opt-in ground delta projected onto the previously reviewed kernel.

Only the nine literal additions below are removed. The complete remaining
module AST must equal the reviewed pre-extension AST; no equation, arbitrary
import or approximate source substitution is permitted. This accepts no new
ground physics, source package authenticity or national reference convention.
The old active-AHU/legacy acceptance pins are not modified by this module.
"""
import ast
from collections import Counter
from copy import deepcopy
import hashlib
from pathlib import Path


METHOD = 'reviewed-optional-source-ground-preserves-active-kernel-v1'
PREVIOUS_SOURCE_SHA256 = '6dfd4276c04b746769db9d360e08f91d5e11984c73a45e9a6717074a931e95f3'
PREVIOUS_AST_SHA256 = '0daefbe0c8a691fe3a8c54863ebf51f90d4c84cc1ecde626ec36b39380e07451'
REVIEWED_KERNEL_SHA256 = '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def'
REVIEWED_PACKAGE_SHA256 = 'e6684f17b8664c903cf7219231b698d8fc43a75d0f26c5f380e7469016bbeea5'
EXPECTED_REMOVALS = dict(import_=1, dependency=1, optional_field=1,
    zone_validator=1, case_validator=1, source_package=1, conditional_audit=1,
    conditional_element_table=1, conditional_element_operand=1)


def _dump(node):
    return ast.dump(node, include_attributes=False)


def _stmt(source):
    return _dump(ast.parse(source).body[0])


def _expr(source):
    return ast.parse(source, mode='eval').body


STMT_REMOVALS = {
    _stmt('from . import penb_ground_property_package'): 'import_',
    _stmt('ground_source_packages: list[penb_ground_property_package.Package] | None = Field(default=None, exclude_if=lambda value: value is None)'): 'optional_field',
    _stmt('''@model_validator(mode='after')
def explicit_ground_source_package(self):
    if self.ground_source_packages is not None:
        if not self.ground_source_packages:
            raise ValueError('The explicit ground source route requires a nonempty package inventory.')
        roles={p.calculation_role for p in self.ground_source_packages}
        if len(roles)!=1:
            raise ValueError('One physical zone cannot consume different actual/reference ground roles simultaneously.')
        penb_ground_property_package.build_for_zone(self,calculation_role=next(iter(roles)))
    return self
'''): 'zone_validator',
    _stmt('''@model_validator(mode='after')
def explicit_ground_matrix_route(self):
    if any(z.ground_source_packages is not None for z in self.zones):
        if self.partition_coupling=='annex_d_previous_surface' or self.partition_coupling=='uncoupled_iso52016' and self.partitions:
            raise ValueError('Source ground packages currently require the direct physical matrix without a delegated previous-surface or partition-cut transform.')
    return self
'''): 'case_validator',
    _stmt('source_package=(penb_ground_property_package.build_for_zone(z, calculation_role=z.ground_source_packages[0].calculation_role) if z.ground_source_packages is not None else None)'): 'source_package',
    _stmt("if source_package is not None:\n    grounds[z.id]['source_property_package_audit']=source_package['audit']"): 'conditional_audit',
}
ELEMENT_TABLE = "{role:(alternative['elements'][role] if alternative is not None else penb_ground_basement.element(z.ground,role)) for role in sorted({s.ground_role for s in z.surfaces if s.boundary=='ground'})}"
ELEMENT_OPERAND = "((alternative['elements'][s.ground_role] if alternative is not None else penb_ground_basement.element(z.ground,s.ground_role)) if s.boundary=='ground' and isinstance(z.ground,penb_ground_basement.Basement) else ground)"
EXPR_REPLACEMENTS = {
    _dump(_expr("({face_id:value for face_id,value in source_package['elements'].items()} if source_package is not None else "+ELEMENT_TABLE+")")):
        ('conditional_element_table', _expr(ELEMENT_TABLE)),
    _dump(_expr("(source_package['elements'][s.id] if source_package is not None and s.boundary=='ground' else "+ELEMENT_OPERAND+")")):
        ('conditional_element_operand', _expr(ELEMENT_OPERAND)),
}


class _ProjectReviewedGroundAdditions(ast.NodeTransformer):
    def __init__(self):
        self.removed = Counter()

    def visit(self, node):
        if isinstance(node, ast.stmt):
            label = STMT_REMOVALS.get(_dump(node))
            if label:
                self.removed[label] += 1
                return None
        replacement = EXPR_REPLACEMENTS.get(_dump(node)) if isinstance(node, ast.IfExp) else None
        if replacement:
            label, original = replacement
            self.removed[label] += 1
            return deepcopy(original)
        return super().visit(node)

    def visit_Assign(self, node):
        if (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == 'IMPLEMENTATION_SHA256'):
            for item in ast.walk(node.value):
                if isinstance(item, ast.List):
                    before = len(item.elts)
                    item.elts = [v for v in item.elts if not (
                        isinstance(v, ast.Constant) and v.value == 'penb_ground_property_package.py')]
                    self.removed['dependency'] += before-len(item.elts)
        return self.generic_visit(node)


def project_tree(source):
    """Pure whole-module observation for a separately reviewed proof chain."""
    from .penb_temperature_control_preservation import legacy_source
    try:
        if hashlib.sha256(Path(__file__).with_name('penb_temperature_control_preservation.py').read_bytes()).hexdigest() != '3bf0b94783bc5db28ded97bc6a20c23a77c8e149681ca7f160a6835f23a9de99':
            raise ValueError('unreviewed_temperature_proof')
        source = legacy_source('epb_building.py', source)
    except ValueError:
        # A non-reviewed optional delta stays visible in the full AST and
        # fails the old projection; never erase an unknown change.
        return ast.parse(source), {'unreviewed_temperature_extension': 1}
    visitor = _ProjectReviewedGroundAdditions()
    tree = visitor.visit(ast.parse(source))
    return tree, dict(visitor.removed)


def project_source(source):
    tree, removed = project_tree(source)
    return dict(normalized_ast_sha256=hashlib.sha256(_dump(tree).encode()).hexdigest(),
        exact_removed_additions=removed,
        exact_addition_inventory_matches=removed == EXPECTED_REMOVALS)


def review():
    folder = Path(__file__).parent
    kernel = (folder/'epb_building.py').read_bytes()
    package = (folder/'penb_ground_property_package.py').read_bytes()
    observed = hashlib.sha256(kernel).hexdigest()
    observed_package = hashlib.sha256(package).hexdigest()
    reasons = []
    try:
        projection = project_source(kernel.decode())
        if observed != REVIEWED_KERNEL_SHA256:
            reasons.append('unreviewed_ground_extended_kernel_source_revision')
        if observed_package != REVIEWED_PACKAGE_SHA256:
            reasons.append('unreviewed_ground_property_package_source_revision')
        if projection['normalized_ast_sha256'] != PREVIOUS_AST_SHA256:
            reasons.append('an_old_kernel_operand_or_equation_changed_outside_exact_ground_additions')
        if not projection['exact_addition_inventory_matches']:
            reasons.append('unexpected_ground_optional_extension_inventory')
    except (SyntaxError, ValueError, TypeError) as error:
        projection = {}
        reasons.append('unreadable_ground_kernel_projection: '+str(error))
    return dict(method=METHOD, verified=not reasons, reasons=reasons,
        previous_kernel_source_sha256=PREVIOUS_SOURCE_SHA256,
        previous_normalized_ast_sha256=PREVIOUS_AST_SHA256,
        reviewed_current_kernel_sha256=REVIEWED_KERNEL_SHA256,
        observed_kernel_sha256=observed,
        observed_property_package_sha256=observed_package,
        projection=projection,
        old_source_and_pins_modified_by_this_module=False,
        legacy_equations_preserved_when_new_option_absent=not reasons,
        source_package_authenticity_or_ground_method_accepted=False,
        whole_PENB_accepted=False, can_issue=False)
