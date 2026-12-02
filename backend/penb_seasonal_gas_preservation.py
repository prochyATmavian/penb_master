"""Preserve the closed seasonal-gas arithmetic with new source ports absent.

The original gas/proof files and their globals remain unchanged. Every call
reads the current source bytes, reverses exactly nine reviewed additive
statements, and checks the entire previous dependency-module ASTs. This is
only a prescribed-H/service proof, never a room, new ground or full PENB proof.
"""
from __future__ import annotations
import ast
from collections import Counter
from copy import deepcopy
import hashlib
from pathlib import Path
from types import SimpleNamespace

from . import epb_building as m2
from . import penb_seasonal_gas as legacy
from . import penb_seasonal_gas_proof as closed_proof
from .penb_assessment_models import Assessment

METHOD = 'seasonal-gas-explicit-None-source-preservation-v1'
CLOSED_PROOF_SHA256 = 'fdde0bdbe194b07e8dface5606b261d79c47a4436fce4ce0ae06465a67fcbce8'
OLD_DEPENDENCIES = {'models.py': '1895ab28ed700c6435f86e178d1fd9117042f2cc430d1c03386a1fd5c06fdf5f',
 'penb_assessment_calc.py': '6eed8b5deeaa5397a7379f69345c39bec2f0bbd1c46e00606f2433a8afc7c77e',
 'penb_assessment_models.py': 'f1367fac990a3c38d029539c0ec3d568d8937a2d74b544aeb546cfa1893b9af8',
 'penb_auxiliary.py': '3d9ba812b6b265fd3fce69ce651c5348dbde71d08ae2dc6cfd33457312412984',
 'penb_equipment_metadata.py': '5c53de84b21d6b90b864024c3d69dd182e513ab18a204eebe18acac45da55f3c',
 'penb_fuel_basis.py': '3d34726558b3ff16c1013f9de277c58842129ee0c02eb333d664659352ba67e3',
 'penb_normative.py': '5f5fd390130d2b1b2fbf37e8b7c871145d8f076f252c62a4eccd9c7c9adfafa3',
 'penb_seasonal_gas.py': '89195142b4e03f4cca0fd2723545011898f7f710aaabd764b795266cbbc2a417',
 'penb_systems.py': 'a5e72cca8348f2ed364514edb62312280aec78f2ece11ed54284a24d666ccea5',
 'penb_verification_scope.py': '459cd04019183777f576c0b79eec8ef1e45c1df410848170b26f402695444b2b'}
SOURCE_PROJECTIONS = {'penb_assessment_calc.py': {'current_sha256': '492cda973b0646766a4a3f74e613d99cf69ea6f79498a1aa0d9ee39334ce1f7f',
                             'exact_statement_removals': {'a2850b8826a805b798dcd298e56badeafba03a929190b9bc3ade1ed4d388b61e': 'optional_ground_recovery_guard'},
                             'expected_removal_counts': {'optional_ground_recovery_guard': 1},
                             'previous_full_AST_sha256': '98b60e73405692c86989fb8ac8dc3f09e8e1b750632c6b4f187fd6f878f516f5',
                             'previous_sha256': '6eed8b5deeaa5397a7379f69345c39bec2f0bbd1c46e00606f2433a8afc7c77e'},
 'penb_assessment_models.py': {'current_sha256': '6c5acfa5fe992ed0c0364325f391f9dc62aaf592a96c8bd7ed1c91dc2eb15cbd',
                               'exact_statement_removals': {'2bd803e83e260bf7d338729bbeeb6930cf67952eaade94dc2c4b690f6db3a0ff': 'optional_ground_property_packages_by_role',
                                                            '35e5deff72b6683a941edc4cfb3cd693339d8f4b7252d633c3e1ae555c126f0a': 'optional_ground_package_validation',
                                                            '4333c63e9dda5f0c95c926677c8ff8d689d0deb79e3ba78abad3545851b250df': 'import_penb_reference_mass_inventory',
                                                            '63e23f79892f3d690726768d317ef16b901bb64f0b54b463c1aed2a1ca32870b': 'optional_include_explicit_operand_contexts',
                                                            '90a16a0fa9f514f683fd486edf21c4f724dc9c4c808a0397eba61b8dde7bcd9c': 'optional_internal_mass_inventories_by_role',
                                                            'c99268089bdd518d5735bef4c029732434a3785921f2b572af9b289d2bac2f37': 'import_penb_ground_property_package',
                                                            'f9aa59c5837e7082c32113e56a28b0a330c19a585dc001d5bf978e3422cbd2a5': 'optional_mapping_validation'},
                               'expected_removal_counts': {'import_penb_ground_property_package': 1,
                                                           'import_penb_reference_mass_inventory': 1,
                                                           'optional_ground_package_validation': 1,
                                                           'optional_ground_property_packages_by_role': 1,
                                                           'optional_include_explicit_operand_contexts': 1,
                                                           'optional_internal_mass_inventories_by_role': 1,
                                                           'optional_mapping_validation': 1},
                               'previous_full_AST_sha256': 'e7602e93b595651c66f89fe0f4691fcbab6767a04e41a994d0809477f4925642',
                               'previous_sha256': 'f1367fac990a3c38d029539c0ec3d568d8937a2d74b544aeb546cfa1893b9af8'},
 'penb_systems.py': {'current_sha256': '1747aaa390012ff136f077cc350a5541e80811a4d28ae3baa255594902f9c9fe',
                     'exact_statement_removals': {'423bae2cc9f653e1848b92f37efd519a8689ec16676b6f123e340d7c1c595671': 'optional_local_cold_room_recovery'},
                     'expected_removal_counts': {'optional_local_cold_room_recovery': 1},
                     'previous_full_AST_sha256': '69a64b976eeedd88e75fe23e9adc58bbe14ed9a6c3ee653d935413b933d7cde2',
                     'previous_sha256': 'a5e72cca8348f2ed364514edb62312280aec78f2ece11ed54284a24d666ccea5'}}


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _ast_sha(node):
    return _sha(ast.dump(node,include_attributes=False).encode())


def source_observation():
    """Fresh source/whole-AST observation, never a saved acceptance consumer."""
    folder=Path(__file__).parent
    observed={name:_sha((folder/name).read_bytes()) for name in OLD_DEPENDENCIES}
    reasons=[];projections={}
    if (closed_proof.METHOD!=legacy.METHOD or closed_proof.REFERENCE_METHOD!=legacy.REFERENCE_METHOD
            or closed_proof.REVIEWED_DEPENDENCIES!=OLD_DEPENDENCIES
            or _sha(Path(closed_proof.__file__).read_bytes())!=CLOSED_PROOF_SHA256):
        reasons.append('original_closed_gas_contract_changed')
    for name,old in OLD_DEPENDENCIES.items():
        if name not in SOURCE_PROJECTIONS:
            if observed[name]!=old:reasons.append('unreviewed_other_dependency:'+name)
            continue
        spec=SOURCE_PROJECTIONS[name];removed=Counter()
        class ExactReviewedStatements(ast.NodeTransformer):
            def visit(self,node):
                if isinstance(node,ast.stmt):
                    label=spec['exact_statement_removals'].get(_ast_sha(node))
                    if label:
                        removed[label]+=1
                        return None
                return super().visit(node)
        try:
            tree=ExactReviewedStatements().visit(ast.parse((folder/name).read_text()))
            ast_match=_ast_sha(tree)==spec['previous_full_AST_sha256']
            inventory_match=dict(removed)==spec['expected_removal_counts']
            raw_match=observed[name]==spec['current_sha256']
            projections[name]=dict(observed_source_sha256=observed[name],
                reviewed_current_source_sha256=spec['current_sha256'],
                reviewed_previous_source_sha256=spec['previous_sha256'],
                projected_full_AST_sha256=_ast_sha(tree),
                previous_full_AST_sha256=spec['previous_full_AST_sha256'],
                entire_previous_module_AST_identical=ast_match,
                exact_removed_statements=dict(removed),exact_inventory_matches=inventory_match,
                current_source_bytes_match=raw_match)
            if not(raw_match and ast_match and inventory_match):
                reasons.append('unreviewed_additive_dependency:'+name)
        except (ValueError,TypeError,SyntaxError) as error:
            reasons.append('unreadable_dependency_projection:'+name+':'+str(error))
    return dict(method=METHOD,verified=not reasons,reasons=reasons,observed_dependencies=observed,
        literal_old_dependency_map_matches=observed==OLD_DEPENDENCIES,
        reviewed_core_match_basis='exact_entire_module_AST_reversal_with_explicit_absent_ports',
        projections=projections,old_leaf_globals_or_pins_modified=False,
        new_branch_physics_accepted=False,whole_PENB_accepted=False,can_issue=False)


def _context(configuration,compiled,system_cases):
    """All new activation ports must be exactly None, including empty maps."""
    if not isinstance(configuration,Assessment):raise ValueError('typed_current_configuration_required')
    for key in ('internal_mass_inventories_by_role','ground_property_packages_by_role',
            'heating_emission','heating_emission_factor'):
        if getattr(configuration,key) is not None:
            raise ValueError('source_preservation_requires_None_configuration:'+key)
    if not isinstance(compiled,dict) or not isinstance(compiled.get('actual'),m2.Building):
        raise ValueError('typed_current_physical_compilation_required')
    if compiled.get('pipeline_active_systems') is not None:
        raise ValueError('source_preservation_excludes_active_CHP_local_cold')
    buildings=[('compiled.actual',compiled['actual'])]
    for key,case in (system_cases or {}).items():
        if not isinstance(case,dict):raise ValueError('typed_service_case_mapping_required')
        if case.get('physical_input') is not None:
            if not isinstance(case['physical_input'],m2.Building):
                raise ValueError('typed_current_result_physical_input_required:'+key)
            buildings.append(('results.'+str(key),case['physical_input']))
        result=case.get('systems')
        if isinstance(result,dict) and result.get('local_cold_source_ports') is not None:
            raise ValueError('source_preservation_excludes_result_local_cold:'+str(key))
    for label,case in buildings:
        if not case.zones:raise ValueError('nonempty_physical_zone_inventory_required')
        for zone in case.zones:
            for key in ('ground_source_packages','active_ahu_supply'):
                if getattr(zone,key) is not None:
                    raise ValueError('source_preservation_requires_None_physical_port:'+label+':'+zone.id+':'+key)
    return dict(verified=True,configuration_new_source_ports_exactly_None=True,
        emission_optins_exactly_None=True,active_CHP_local_cold_absent=True,
        observed_physical_roles=[name for name,_ in buildings],
        prescribed_Q_scope_only=True,thermal_need_verified=False)


def _functions(configuration,compiled,system_cases):
    source=source_observation()
    if not source['verified']:raise ValueError('; '.join(source['reasons']))
    context=_context(configuration,compiled,system_cases)
    # Compile exactly the unchanged original three function ASTs. Only their
    # private _proof name is supplied by this new source-preservation contract.
    tree=ast.parse(Path(legacy.__file__).read_text())
    names={'verify_actual','verify_reference','review'}
    selected=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in names]
    if {node.name for node in selected}!=names:raise ValueError('unchanged_gas_function_inventory_required')
    namespace=dict(vars(legacy))
    def preserved_proof(method=legacy.METHOD):
        if method not in (legacy.METHOD,legacy.REFERENCE_METHOD):raise ValueError('unknown_closed_gas_method')
        fresh=source_observation()
        if not fresh['verified']:raise ValueError('; '.join(fresh['reasons']))
        _context(configuration,compiled,system_cases)
        return dict(method=method,source_contract_sha256=legacy._sha(closed_proof.SOURCE_REVIEW),
            source_review=deepcopy(closed_proof.SOURCE_REVIEW),
            dependency_sha256=fresh['observed_dependencies'],
            proof_module_sha256=_sha(Path(__file__).read_bytes()),
            original_closed_proof_sha256=CLOSED_PROOF_SHA256,
            literal_old_dependency_map_matches=False,source_preservation=fresh,
            absent_port_context=context,calculation_function_bodies_and_signatures_unchanged=True)
    namespace['_proof']=preserved_proof
    exec(compile(ast.fix_missing_locations(ast.Module(body=selected,type_ignores=[])),
        '<explicit-source-preserved-seasonal-gas>','exec',dont_inherit=True),namespace)
    return namespace


def verify_actual(configuration,compiled,thermal,system_result):
    cases={'actual':dict(thermal=thermal,systems=system_result)}
    return _functions(configuration,compiled,cases)['verify_actual'](configuration,thermal,system_result)


def verify_reference(configuration,compiled,thermal,system_result,*,purpose):
    key={'classification':'reference','requirement':'reference_requirement'}.get(purpose)
    if key is None:raise ValueError('known_reference_purpose_required')
    cases={key:dict(thermal=thermal,systems=system_result)}
    return _functions(configuration,compiled,cases)['verify_reference'](
        configuration,thermal,system_result,purpose=purpose)


def review(configuration,compiled,cases=None):
    """Apply the absent-port scope before using either source revision."""
    try:functions=_functions(configuration,compiled,cases)
    except (ValueError,TypeError,KeyError,AttributeError,OSError) as error:
        reason = str(error)
        try:
            _context(configuration, compiled, cases)
        except (ValueError, TypeError, KeyError, AttributeError, OSError) as context_error:
            reason = str(context_error)
            result = legacy.review(configuration)
            result['combined'] = dict(status='method_evidence_missing', reason=reason)
        else:
            result = legacy.review(configuration, cases)
        result['source_preservation']=dict(verified=False,reasons=[reason],
            whole_PENB_accepted=False,can_issue=False)
        return result
    result=functions['review'](configuration,cases)
    result['source_preservation']=source_observation()
    result['source_preservation']['absent_port_context']=_context(configuration,compiled,cases)
    return result


def bound_adapter(compiled):
    """Local scope-report adapter; binding never mutates the original module."""
    return SimpleNamespace(review=lambda configuration,cases=None:review(configuration,compiled,cases))
