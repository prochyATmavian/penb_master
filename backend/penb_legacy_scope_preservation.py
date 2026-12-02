"""Inactive legacy preservation without editing closed modules.

The exact pinned closed.report function is reused in a new, local namespace.
Its actual-passive and seasonal-gas imports use separate, independently
reviewed local adapters; an unreviewed gas adapter falls back to raw gas.
No original module/function/global is modified.
This bounded evaluator preserves only the original declared legacy scope.
"""
import ast
from copy import deepcopy
import hashlib
from pathlib import Path
from types import SimpleNamespace

from backend import penb_active_scope as live
from backend import penb_active_core_preservation as preservation
from backend import penb_verification_scope as closed
from backend import penb_seasonal_gas_preservation as gas_preservation
from backend import penb_seasonal_gas as closed_gas
from backend import penb_solar_acceptance as closed_solar
from backend.epb_building import Building

METHOD = 'inactive-legacy-scope-preservation-v1'
# Independently reviewed additive emission branch; removing precisely its
# three opt-in additions yields the entire original module/report AST.
# artifacts/penb-emission-main-2026-10-29/glue-peer-review003/receipt001.json
# Existing substitution, reversal and allowed-component guards stay intact.
CLOSED_SOURCE_SHA = '459cd04019183777f576c0b79eec8ef1e45c1df410848170b26f402695444b2b'
REPORT_AST_SHA = 'f3fbcfc9a250571cd77439996272e65724dc094957540ca029fcaba00f607a24'
PRESERVATION_SOURCE_SHA = '2b21d11bc844dec52f27b9cdada2f7b3b99ee97254e654a816a6dad58a412dd6'
GAS_PRESERVATION_SOURCE_SHA = '0c648740bef9394b14955da444cd7924d6564a903d487c1856cf5ad61512933c'
# PROPOSAL INACTIVE: replace only after independent review of the final module.
MULTIZONE_SOLAR_REVIEWED_SOURCE_SHA256 = '9737a513f86ff18dc9cfcf99eba14a7ebefdb39dbf5fcd3b5a20409a7ecb1d0c'
MULTIZONE_SOLAR_METHOD = 'cz264_annex5_c5_simplified'
PASS = 'verified_component_for_declared_scope'
ACCEPTED = {PASS,'not_applicable'}


# New bounded composition remains inactive until independent source review.
MULTIZONE_THERMAL_REVIEWED_SOURCE_SHA256 = '231d62d86859763c6234849b6a7409b7d3ddfbdd5b44a0dc8143ae11af9eabc9'


# DRAFT until independent source review of the exact new routing helper.
EXISTING_LIGHTING_REVIEWED_SOURCE_SHA256 = '4e79da5d6013668f890ceead2cc12121646ecb942ab12aa03662b177697e30d6'


def _existing_lighting_source_verified():
    reviewed=EXISTING_LIGHTING_REVIEWED_SOURCE_SHA256
    if not isinstance(reviewed,str) or len(reviewed)!=64:return False
    from backend import penb_existing_lighting_scope
    try:return hashlib.sha256(Path(penb_existing_lighting_scope.__file__).read_bytes()).hexdigest()==reviewed
    except OSError:return False


class _OneDependency(ast.NodeTransformer):
    count = 0
    gas_count = 0
    solar_count = 0

    def visit_ImportFrom(self,node):
        if (node.module is None and node.level == 1 and
                [(a.name,a.asname) for a in node.names] == [('penb_actual_ventilation_acceptance',None)]):
            self.count += 1
            return ast.copy_location(ast.Assign(targets=[ast.Name(id='penb_actual_ventilation_acceptance',ctx=ast.Store())],
                value=ast.Name(id='_PRESERVED_PASSIVE_LOCAL_ADAPTER',ctx=ast.Load())),node)
        if (node.module is None and node.level == 1 and
                [(a.name,a.asname) for a in node.names] == [('penb_seasonal_gas',None)]):
            self.gas_count += 1
            return ast.copy_location(ast.Assign(targets=[ast.Name(id='penb_seasonal_gas',ctx=ast.Store())],
                value=ast.Call(func=ast.Name(id='_PRESERVED_GAS_LOCAL_ADAPTER',ctx=ast.Load()),
                    args=[ast.Name(id='compiled',ctx=ast.Load())],keywords=[])),node)
        if (node.module is None and node.level == 1 and
                [(a.name,a.asname) for a in node.names] == [('penb_solar_acceptance',None)]):
            self.solar_count += 1
            return ast.copy_location(ast.Assign(targets=[ast.Name(id='penb_solar_acceptance',ctx=ast.Store())],
                value=ast.Call(func=ast.Name(id='_PRESERVED_SOLAR_LOCAL_ADAPTER',ctx=ast.Load()),
                    args=[ast.Name(id='source_document',ctx=ast.Load())],keywords=[])),node)
        return node


def _multizone_C5_selected(configuration,compiled):
    actual=compiled.get('actual')
    return (isinstance(actual,Building) and len(actual.zones)==2 and
        getattr(getattr(configuration,'solar_evidence',None),'method',None)==MULTIZONE_SOLAR_METHOD)


def _multizone_solar_source_verified():
    # No current-hash substitution and no saved artifact status is accepted.
    if not isinstance(MULTIZONE_SOLAR_REVIEWED_SOURCE_SHA256,str):return False
    path=Path(__file__).with_name('penb_multizone_solar_acceptance.py')
    try:return hashlib.sha256(path.read_bytes()).hexdigest()==MULTIZONE_SOLAR_REVIEWED_SOURCE_SHA256
    except OSError:return False


def _component_case_view(configuration,compiled,system_cases):
    from backend import penb_method_case_views
    if not penb_method_case_views.selected(configuration,compiled):return system_cases
    from backend.penb_assessment_calc import reference_plan
    plan=reference_plan(compiled,configuration)
    return penb_method_case_views.baseline_view(system_cases,
        requirement_applicable=plan['requirement_applicable'])


def _solar_local_adapter(source_document):
    def evaluate(configuration,compiled,*,system_cases=None):
        if not _multizone_C5_selected(configuration,compiled):
            return closed_solar.evaluate(configuration,compiled,system_cases=system_cases)
        if not _multizone_solar_source_verified():
            return dict(status='method_evidence_missing',
                scope='two_zone_adiabatic_midplane_C5_inputs_and_solar_report_binding',
                reasons=[dict(code='unreviewed_multizone_solar_dispatch',
                    detail='The exact two-zone C5 component source needs its own current independent review.')],
                source_contract_verified=False,legal_operator_choice_fully_verified=False,
                accepted_scope_sha256=None,whole_PENB_accepted=False,can_issue=False)
        from backend import penb_multizone_solar_acceptance
        return penb_multizone_solar_acceptance.evaluate(configuration,compiled,
            system_cases=_component_case_view(configuration,compiled,system_cases),
            source_document=source_document)
    return SimpleNamespace(evaluate=evaluate)


def _multizone_thermal_source_verified():
    reviewed=MULTIZONE_THERMAL_REVIEWED_SOURCE_SHA256
    if not isinstance(reviewed,str) or len(reviewed)!=64:return False
    path=Path(__file__).with_name('penb_multizone_thermal_scope.py')
    try:return hashlib.sha256(path.read_bytes()).hexdigest()==reviewed
    except OSError:return False


def _reviewed_baseline_source(source):
    """Prove the live additions can be removed without changing the old scope."""
    if hashlib.sha256(source).hexdigest() == CLOSED_SOURCE_SHA:
        return source
    additions = (
        ("configuration.shared_constant_gas_evidence,\n            solar_system=service_compiled.get('pipeline_solar_thermal'))",
         "configuration.shared_constant_gas_evidence)"),
        ("        hp_configuration = configuration if battery_view is not None else service_configuration\n"
         "        hp_cases = system_cases if battery_view is not None else service_cases\n", ""),
        ("            for key,row in hp_cases.items()} if hp_cases is not None else None)\n"
         "        solar_system = service_compiled.get('pipeline_solar_thermal')\n"
         "        heat_pump_review=penb_seasonal_heat_pump_acceptance.review(hp_configuration,proof_cases,\n"
         "            **({'solar_system': solar_system} if solar_system is not None else {}),\n"
         "            **({'pv_review': pv_review} if pv_results_verified else {}))",
         "            for key,row in service_cases.items()} if service_cases is not None else None)\n"
         "        heat_pump_review=penb_seasonal_heat_pump_acceptance.review(service_configuration,proof_cases)"),
        ("    if getattr(configuration,'combined_stratified_store',None) is not None:\n"
         "        add('combined_stratified_store','present','method_evidence_missing','shared_heating_dhw_storage',\n"
         "            'Společný zásobník vyžaduje normovou přejímku podílů pokrytí a účinností obou služeb v oddílu G.')\n"
         "    if getattr(configuration, 'stratified_dhw_store', None) is not None:\n"
         "        add('stratified_dhw_store', 'present', 'method_evidence_missing',\n"
         "            'actual_dhw_storage', 'Vrstvený zásobník vyžaduje normovou přejímku vykazovací konvence, zejména pokrytí odběru jednotlivými zdroji přes společnou zásobu.')\n",
         ''),
        ("'thermal_preheater_room_coupling','stratified_dhw_store','combined_stratified_store']:",
         "'thermal_preheater_room_coupling']:"),
    )
    baseline = source
    for added, original in additions:
        added, original = added.encode(), original.encode()
        if baseline.count(added) != 1:
            raise ValueError('unreviewed_closed_scope_source')
        baseline = baseline.replace(added, original, 1)
    # audit_selections now checks complete coverage after removing inapplicable
    # elements from both inventories, so the caller only needs a nonempty audit.
    audited_catalog = (b'        # The audit checks complete coverage of the applicable catalog.\n'
                       b'        return bool(checked)\n')
    old_catalog = (b"        ids = {e['id'] for e in compiled['reference_elements']}\n"
                   b'        return bool(ids) and set(checked) == ids\n')
    baseline = baseline.replace(audited_catalog, old_catalog, 1)
    if hashlib.sha256(baseline).hexdigest() != CLOSED_SOURCE_SHA:
        raise ValueError('unreviewed_closed_scope_source')
    return baseline


def _report_node(source):
    return next(node for node in ast.parse(source.decode()).body
                if isinstance(node, ast.FunctionDef) and node.name == 'report')


def _local_report(source=None):
    source = Path(closed.__file__).read_bytes() if source is None else source
    baseline = _report_node(_reviewed_baseline_source(source))
    if hashlib.sha256(ast.dump(baseline,include_attributes=False).encode()).hexdigest() != REPORT_AST_SHA:
        raise ValueError('unreviewed_closed_report_body_or_signature')
    original = _report_node(source)
    changed = deepcopy(original)
    transformer = _OneDependency()
    changed = transformer.visit(changed)
    if transformer.count != 1 or transformer.gas_count != 1 or transformer.solar_count != 1:
        raise ValueError('unexpected_passive_dependency_substitution_inventory')
    # Prove exact reversal, including the full function signature and body.
    class Reverse(ast.NodeTransformer):
        def visit_Assign(self,node):
            if (isinstance(node.value,ast.Name) and node.value.id=='_PRESERVED_PASSIVE_LOCAL_ADAPTER'
                    and len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                    and node.targets[0].id=='penb_actual_ventilation_acceptance'):
                return ast.ImportFrom(module=None,names=[ast.alias(name='penb_actual_ventilation_acceptance')],level=1)
            if (len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                    and node.targets[0].id=='penb_seasonal_gas'
                    and isinstance(node.value,ast.Call)
                    and ast.dump(node.value,include_attributes=False)==ast.dump(ast.parse(
                        '_PRESERVED_GAS_LOCAL_ADAPTER(compiled)',mode='eval').body,include_attributes=False)):
                return ast.ImportFrom(module=None,names=[ast.alias(name='penb_seasonal_gas')],level=1)
            if (len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                    and node.targets[0].id=='penb_solar_acceptance'
                    and isinstance(node.value,ast.Call)
                    and ast.dump(node.value,include_attributes=False)==ast.dump(ast.parse(
                        '_PRESERVED_SOLAR_LOCAL_ADAPTER(source_document)',mode='eval').body,include_attributes=False)):
                return ast.ImportFrom(module=None,names=[ast.alias(name='penb_solar_acceptance')],level=1)
            return node
    restored = Reverse().visit(deepcopy(changed))
    if ast.dump(restored,include_attributes=False) != ast.dump(original,include_attributes=False):
        raise ValueError('an_original_scope_operand_or_equation_was_changed')
    namespace = dict(vars(closed))
    namespace['_PRESERVED_PASSIVE_LOCAL_ADAPTER'] = SimpleNamespace(evaluate=preservation.passive_review)
    namespace['_PRESERVED_SOLAR_LOCAL_ADAPTER'] = _solar_local_adapter
    namespace['_PRESERVED_GAS_LOCAL_ADAPTER'] = (gas_preservation.bound_adapter
        if _gas_preservation_source_verified() else lambda _compiled:closed_gas)
    module = ast.fix_missing_locations(ast.Module(body=[changed],type_ignores=[]))
    exec(compile(module,'<explicitly-pinned-legacy-scope-draft>','exec'),namespace)
    return namespace['report']


def _preservation_source_verified(source=None):
    source = Path(preservation.__file__).read_bytes() if source is None else source
    return hashlib.sha256(source).hexdigest() == PRESERVATION_SOURCE_SHA


def _gas_preservation_source_verified():
    return hashlib.sha256(Path(gas_preservation.__file__).read_bytes()).hexdigest()==GAS_PRESERVATION_SOURCE_SHA


def _unbound_active_ports(compiled,system_cases=None,references=None):
    """The None-branch proof cannot accept any hidden installed active port."""
    candidates=[('compiled.actual',compiled.get('actual'))]
    candidates += [('results.'+str(key)+'.physical_input',row.get('physical_input'))
        for key,row in (system_cases or {}).items() if isinstance(row,dict)]
    candidates += [('references.'+str(key)+'.case',row.get('case'))
        for key,row in (references or {}).items() if isinstance(row,dict)]
    paths=[]
    for label,building in candidates:
        zones=(building.get('zones',[]) if isinstance(building,dict) else getattr(building,'zones',[]))
        for zone in zones:
            value=zone.get('active_ahu_supply') if isinstance(zone,dict) else getattr(zone,'active_ahu_supply',None)
            if value is not None:
                zid=zone.get('id','?') if isinstance(zone,dict) else getattr(zone,'id','?')
                paths.append(label+':'+str(zid))
    return sorted(set(paths))


def _block_unbound_ports(baseline,paths):
    result=deepcopy(baseline)
    result['components'].append(dict(id='unbound_active_AHU_supply',applicability='present',
        status='method_evidence_missing',scope='active_port_present_without_source_owned_design',
        reason='The inactive legacy None-branch proof does not cover installed active supply ports: '+', '.join(paths),
        evidence=['Explicit optional-core preservation applies only when every active port is None.']))
    result['inactive_legacy_source_context']=dict(verified=False,unbound_active_port_paths=paths,
        whole_PENB_accepted=False,can_issue=False)
    result['calculation_methods_accepted']=False
    result['can_issue']=False
    return result


def _review_multizone_thermal(result, configuration, compiled, system_cases, source_document):
    if not _multizone_C5_selected(configuration, compiled) or not _multizone_thermal_source_verified():
        return result
    from backend import penb_multizone_thermal_scope
    review = penb_multizone_thermal_scope.evaluate(configuration, compiled,
        system_cases=_component_case_view(configuration, compiled, system_cases),
        source_document=source_document, variant_context=compiled.get('source_measures_context'))
    return penb_multizone_thermal_scope.overlay(result, review)


def report(configuration,compiled,system_cases=None,reference_capacity_acceptance=None,source_document=None):
    if compiled.get('pipeline_active_systems') is not None:
        return live.report(configuration,compiled,system_cases=system_cases,
            reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document)
    kernel = preservation.review()
    # Recompute both the original baseline and each reference purpose. A saved
    # approval/capacity object is not an input to the new bounded bridge.
    references = live._references(configuration,compiled)
    from backend import penb_multizone_reporting
    before_capacity = penb_multizone_reporting.reference_capacity_observations(
        configuration,compiled,references,source_document=source_document)
    baseline = closed.report(configuration,compiled,system_cases=system_cases,
        reference_capacity_acceptance=before_capacity,source_document=source_document)
    unbound=_unbound_active_ports(compiled,system_cases,references)
    if unbound:
        return _block_unbound_ports(baseline,unbound)
    preservation_source_verified = _preservation_source_verified()
    if not kernel['verified'] or not preservation_source_verified:
        baseline['inactive_legacy_core_rejection'] = dict(
            kernel_reasons=kernel['reasons'],
            preservation_source_verified=preservation_source_verified,
            legacy_extension_proof_available=False)
        return _review_multizone_thermal(baseline, configuration, compiled, system_cases, source_document)
    if len(getattr(compiled.get('actual'),'zones',[])) > 1:
        capacity = before_capacity
    else:
        capacity = {purpose:preservation.capacity_review(configuration,compiled,reference,
            source_document=source_document) for purpose,reference in references.items() if reference is not None}
    result = _local_report()(configuration,compiled,system_cases=system_cases,
        reference_capacity_acceptance=capacity,source_document=source_document)
    multizone_C5=_multizone_C5_selected(configuration,compiled)
    if multizone_C5:
        # Keep this ID explicit so the existing accepted-row gap merge remains exact.
        solar=result.get('solar_acceptance') or {}
        notice=next((r for r in result['components'] if r['id']=='solar_obstacle_operator_definition'),None)
        bounded=(solar.get('status')==PASS and solar.get('source_contract_verified') is True and
            solar.get('legal_operator_choice_fully_verified') is True and _multizone_solar_source_verified())
        if notice is None:
            notice=dict(id='solar_obstacle_operator_definition')
            result['components'].append(notice)
        notice.update(applicability='absent' if bounded else 'present',
            status='not_applicable' if bounded else 'method_evidence_missing',
            scope='selected_two_zone_C5_without_detailed_F1_Eq69_identity_claim',
            reason=('The bounded source-selected C5 route is verified; detailed F.1/Eq69 coefficient identity is not selected or claimed.'
                if bounded else 'The selected two-zone C5 route still needs its own current source/port proof: '+
                    '; '.join(r.get('detail','') for r in solar.get('reasons',[]))),
            evidence=['Current two-zone C5 component; no detailed Annex F or universal coefficient-identity claim.'])
    result = _review_multizone_thermal(result, configuration, compiled, system_cases, source_document)
    lighting_overlay_verified=False
    if multizone_C5 and _existing_lighting_source_verified():
        from backend import penb_existing_lighting_scope
        if penb_existing_lighting_scope.selected(configuration,compiled):
            lighting_review=penb_existing_lighting_scope.evaluate(configuration,compiled,
                system_cases=_component_case_view(configuration,compiled,system_cases),
                source_document=source_document,variant_context=compiled.get('source_measures_context'))
            if lighting_review.get('verified') is True:
                result=penb_existing_lighting_scope.overlay(result,lighting_review)
                lighting_overlay_verified=True
    from backend import penb_method_case_views
    if penb_method_case_views.selected(configuration,compiled):
        from backend.penb_assessment_calc import reference_plan
        plan=reference_plan(compiled,configuration)
        case_inventory=penb_method_case_views.inventory(system_cases,
            requirement_applicable=plan['requirement_applicable'])
        if case_inventory['separate_variant_review_required']:
            result['method_case_views']=case_inventory
    old = {r['id']:r for r in baseline['components']}
    changed = [r['id'] for r in result['components'] if old.get(r['id']) != r]
    allowed = {'mechanical_ventilation','actual_ventilation_port','passive_balanced_heat_recovery',
        'thermal','systems','reference_internal_aggregate_classification','reference_internal_aggregate_requirement',
        'systems_actual_heating','systems_reference_classification_heating','systems_reference_requirement_heating'}
    if multizone_C5:allowed |= {'solar','reference_shading','solar_obstacle_operator_definition'}
    if multizone_C5 and _multizone_thermal_source_verified():allowed |= {'interzone','capacity'}
    if lighting_overlay_verified:allowed.add('lighting')
    if set(old)-{r['id'] for r in result['components']}:
        raise ValueError('unexpected_legacy_component_removal')
    if not set(changed) <= allowed:
        raise ValueError('unexpected_legacy_component_change:'+','.join(set(changed)-allowed))
    result['inactive_legacy_core_preservation'] = dict(method=METHOD,verified=True,
        current_core=kernel,closed_scope_source_sha256=CLOSED_SOURCE_SHA,original_report_ast_sha256=REPORT_AST_SHA,
        preservation_source_sha256=PRESERVATION_SOURCE_SHA,
        exactly_one_local_passive_dependency_substitution=True,exactly_one_local_gas_dependency_substitution=True,
        source_preserved_gas_module_sha256=GAS_PRESERVATION_SOURCE_SHA,
        source_preserved_gas_adapter_selected=_gas_preservation_source_verified(),original_globals_modified=False,
        fresh_capacity_reviews=True,updated_component_ids=sorted(changed),
        result_numbers_or_kernel_hashes_relabelled=False,
        scope='original_selected_capacity_passive_and_prescribed_gas_composition_only',
        whole_PENB_accepted=False,can_issue=False)
    if multizone_C5:
        result['inactive_legacy_core_preservation']['multizone_solar_dispatch']=dict(
            exactly_one_local_solar_import_substitution=True,source_document_forwarded=True,
            exact_zone_count=2,method=MULTIZONE_SOLAR_METHOD,
            reviewed_component_source_sha256=MULTIZONE_SOLAR_REVIEWED_SOURCE_SHA256,
            source_verified=_multizone_solar_source_verified(),whole_PENB_accepted=False,can_issue=False)
    return result


def gaps(configuration,compiled,system_cases=None,reference_capacity_acceptance=None,source_document=None):
    if compiled.get('pipeline_active_systems') is not None:
        return live.gaps(configuration,compiled,system_cases=system_cases,
            reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document)
    from backend.penb_assessment_calc import verification_gaps
    old = verification_gaps(configuration,compiled,system_cases=system_cases,
        reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document)
    current = report(configuration,compiled,system_cases=system_cases,
        reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document)
    return _merge_gaps(old,current)


def _merge_gaps(old,current):
    """Only freshly preserved rows can remove an old gap; hidden ports add one."""
    if current.get('inactive_legacy_source_context',{}).get('unbound_active_port_paths'):
        item=next(r for r in current['components'] if r['id']=='unbound_active_AHU_supply')
        return [*old,dict(id=item['id'],status='unverified',scope='engine',reason=item['reason'])]
    proof = current.get('inactive_legacy_core_preservation') or {}
    changed = set(proof.get('updated_component_ids', ()))
    thermal = current.get('multizone_thermal_runtime') or {}
    if thermal.get('verified') is True and thermal.get('status') == PASS and thermal.get('accepted_scope_sha256'):
        changed.update(set(thermal.get('updated_component_ids', ())) & {'interzone', 'thermal', 'capacity'})
    solar = current.get('current_C5a_acceptance') or {}
    if solar.get('result_ledgers_checked') is True and solar.get('accepted_scope_sha256'):
        changed.update(set(solar.get('updated_component_ids', ())) &
            {'solar', 'reference_shading', 'solar_obstacle_operator_definition'})
    if not changed:
        return old
    accepted = {r['id'] for r in current['components'] if r['status'] in ACCEPTED}
    return [row for row in old if row['id'] not in changed & accepted]
