"""Fresh source-only legacy regression; this file never runs an annual solver.

The earlier independent native witness is preserved in the audit receipt;
these checks exercise the activated wrapper and ordinary20-group re-intake.
"""
import ast
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import pytest

from backend import epb_building, models, penb
from backend import penb_active_scope as active
from backend import penb_legacy_scope_preservation as legacy
from backend import penb_active_core_preservation as preservation
from backend import penb_pipeline_sources as sources, penb_pipeline_measures as measures
from backend import penb_project_adapter as adapter, penb_workflow as workflow
from backend.penb_assessment_models import Assessment
from backend.penb_pipeline import RunRequest

ROOT=Path(__file__).resolve().parents[1]
REPLAY=ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip'
AUDIT=ROOT/'artifacts/penb-active-systems-2026-10-28/acceptance/legacy-preservation-audit001'


@pytest.fixture(scope='module',autouse=True)
def no_annual_solver():
    calculate_code=epb_building.calculate.__code__
    previous_profile=sys.getprofile()
    calls=[]

    def record_call(frame,event,arg):
        if event=='call' and frame.f_code is calculate_code:
            calls.append(frame.f_code.co_name)
            raise AssertionError('No annual solver is allowed in legacy source/intake regression.')
        if previous_profile is not None:
            previous_profile(frame,event,arg)

    # The production capacity receipt inspects the original callable's source.
    sys.setprofile(record_call)
    try:
        yield
    finally:
        sys.setprofile(previous_profile)
        assert not calls,'The legacy source/intake regression entered the annual solver.'


@pytest.fixture(scope='module')
def current_source():
    assert hashlib.sha256(REPLAY.read_bytes()).hexdigest()=='b7046a4abb22d86398e177ac9965378164e15d4c71ee19770adfff9c272cd258'
    with zipfile.ZipFile(REPLAY) as z:
        manifest=json.loads(z.read('manifest.json'))
        files={k:z.read(k) for k in manifest['files']}
    assert all(hashlib.sha256(v).hexdigest()==manifest['files'][k] for k,v in files.items())
    original=models.Document.model_validate_json(files['project.json'])
    cfg=Assessment.model_validate_json(files['configuration.json'])
    with sources.restore(json.loads(files['source-index.json']),files):
        # Use normal typed save/validation, never hand-write input_bindings.
        records=[penb.Input.model_validate(v) for v in original.penb['inputs']]
        doc=penb.save_inputs(original,penb.Configuration(revision=original.revision,
            engine=original.penb['engine'],goal_enabled=True,inputs=records))
        report=workflow.report(doc)
        compiled=adapter.compile_project(doc,cfg)
        compiled['input_review']=report
        yield original,doc,cfg,compiled,files,report


def indexed(report):
    return {r['id']:r for r in report['components']}


def test_pinned_exact_local_report_preserves_all_original_module_globals():
    before=dict(vars(legacy.closed))
    local=legacy._local_report()
    assert dict(vars(legacy.closed))==before
    assert local.__globals__ is not vars(legacy.closed)
    assert legacy._preservation_source_verified()
    assert legacy.METHOD=='inactive-legacy-scope-preservation-v1'


def test_reviewed_additions_preserve_baseline_and_remain_in_local_report():
    raw = Path(legacy.closed.__file__).read_bytes()
    baseline = legacy._reviewed_baseline_source(raw)
    assert hashlib.sha256(baseline).hexdigest() == legacy.CLOSED_SOURCE_SHA
    assert baseline != raw
    constants = legacy._local_report(raw).__code__.co_consts
    assert 'pipeline_solar_thermal' in constants
    assert 'combined_stratified_store' in constants
    assert 'stratified_dhw_store' in constants
    changed = raw.replace(b"solar_system=service_compiled.get('pipeline_solar_thermal')",
                          b"solar_system=service_compiled.get('other_source')", 1)
    assert changed != raw
    with pytest.raises(ValueError, match='unreviewed_closed_scope_source'):
        legacy._local_report(changed)


@pytest.mark.parametrize('change',['equation','import','signature','catalog'])
def test_unknown_closed_source_cannot_receive_the_local_dependency_substitution(change):
    raw=Path(legacy.closed.__file__).read_bytes()
    if change=='equation': altered=raw.replace(b'zone_count==1',b'zone_count==2',1)
    elif change=='import': altered=raw.replace(b'from . import penb_actual_ventilation_acceptance',b'from . import unknown',1)
    elif change=='catalog': altered=raw.replace(b'return bool(checked)',b'return True',1)
    else: altered=raw.replace(b'def report(configuration, compiled,',b'def report(other, compiled,',1)
    assert altered!=raw
    with pytest.raises(ValueError,match='unreviewed_closed_scope_source'):
        legacy._local_report(altered)


def test_unknown_preservation_source_revision_is_rejected():
    assert not legacy._preservation_source_verified(Path(preservation.__file__).read_bytes()+b'\n')


LEGACY_SOURCE_DELTA=ROOT/'tests/fixtures/penb_legacy_scope_preservation_delta_v1.json'
LEGACY_SOURCE_DELTA_SHA='c0185166ae208c1c771f33243529b62e028c5a36c8423a1e7880613857b993a8'
LEGACY_SOURCE_DELTA_V2=ROOT/'tests/fixtures/penb_legacy_scope_preservation_delta_v2.json'
LEGACY_SOURCE_DELTA_V2_SHA='542e8119fe34928eb9ff2275ee4d9647292d0ad4abdc6dc69f0fa7be226559be'


def restore_reviewed_independent_thermal_dispatch(tree):
    pin=next(node for node in tree.body if isinstance(node,ast.Assign)
        and any(isinstance(target,ast.Name) and target.id=='MULTIZONE_THERMAL_REVIEWED_SOURCE_SHA256'
                for target in node.targets))
    current_sha='231d62d86859763c6234849b6a7409b7d3ddfbdd5b44a0dc8143ae11af9eabc9'
    assert ast.literal_eval(pin.value)==current_sha
    assert hashlib.sha256((ROOT/'backend/penb_multizone_thermal_scope.py').read_bytes()).hexdigest()==current_sha
    pin.value=ast.Constant('d92e2694047355262b9b0096d7396134cd6845fe45dd499368045f5555a22b87')
    functions={node.name:node for node in tree.body if isinstance(node,ast.FunctionDef)}
    helper=functions['_review_multizone_thermal']
    merge=functions['_merge_gaps']
    assert hashlib.sha256(ast.dump(helper).encode()).hexdigest()=='45c3ca00e3ed2554d061264609def7424323f356a24d899a025bde4dcd1e658c'
    assert hashlib.sha256(ast.dump(merge).encode()).hexdigest()=='b59eeba1c36132d1df5087ee49053ae15ae6f23015ea9f86898aa3207cc02370'
    tree.body.remove(helper)
    contract=json.loads(LEGACY_SOURCE_DELTA_V2.read_text())
    assert hashlib.sha256(LEGACY_SOURCE_DELTA_V2.read_bytes()).hexdigest()==LEGACY_SOURCE_DELTA_V2_SHA
    frozen=(ROOT/contract['intermediate_module_path']).read_bytes()
    assert hashlib.sha256(frozen).hexdigest()==contract['intermediate_module_sha256']
    previous={node.name:node for node in ast.parse(frozen).body if isinstance(node,ast.FunctionDef)}
    tree.body[tree.body.index(merge)]=previous['_merge_gaps']
    report=functions['report']
    fallback=report.body[9].body[-1]
    assert ast.dump(fallback)==ast.dump(ast.parse(
        'return _review_multizone_thermal(baseline, configuration, compiled, system_cases, source_document)').body[0])
    report.body[9].body[-1]=ast.parse('return baseline').body[0]
    call=ast.parse('result = _review_multizone_thermal(result, configuration, compiled, system_cases, source_document)').body[0]
    position,=[i for i,node in enumerate(report.body) if ast.dump(node)==ast.dump(call)]
    report.body[position]=next(node for node in previous['report'].body if isinstance(node,ast.If)
        and ast.unparse(node.test)=='multizone_C5 and _multizone_thermal_source_verified()')


def restore_reviewed_legacy_rejection_diagnostic(tree):
    restore_reviewed_independent_thermal_dispatch(tree)
    report=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='report')
    after=ast.parse("""preservation_source_verified = _preservation_source_verified()
if not kernel['verified'] or not preservation_source_verified:
    baseline['inactive_legacy_core_rejection'] = dict(
        kernel_reasons=kernel['reasons'],
        preservation_source_verified=preservation_source_verified,
        legacy_extension_proof_available=False)
    return baseline
""").body
    assert [ast.dump(node) for node in report.body[8:10]]==[ast.dump(node) for node in after]
    report.body[8:10]=ast.parse("""if not kernel['verified'] or not _preservation_source_verified():
    return baseline
""").body


def test_legacy_rejection_diagnostic_does_not_change_the_guard():
    raw=Path(legacy.__file__).read_text()
    restore_reviewed_legacy_rejection_diagnostic(ast.parse(raw))
    changed=raw.replace('legacy_extension_proof_available=False','legacy_extension_proof_available=True',1)
    assert changed!=raw
    with pytest.raises(AssertionError):
        restore_reviewed_legacy_rejection_diagnostic(ast.parse(changed))


def restore_reviewed_legacy_source_revisions(current,prior):
    """Reverse the position-bound slices and compare the whole AST at both boundaries."""
    assert hashlib.sha256(LEGACY_SOURCE_DELTA_V2.read_bytes()).hexdigest()==LEGACY_SOURCE_DELTA_V2_SHA
    contract=json.loads(LEGACY_SOURCE_DELTA_V2.read_text())
    assert contract['schema']=='rebuild.PENB.legacy-source-preservation-reviewed-delta/v2'
    assert ROOT/contract['prior_contract_path']==LEGACY_SOURCE_DELTA
    assert contract['prior_contract_sha256']==LEGACY_SOURCE_DELTA_SHA
    assert contract['prior_reviewed_module_sha256']==prior['reviewed_proposed_source_sha256']
    gas=ROOT/contract['current_gas_helper_path']
    assert gas==Path(legacy.gas_preservation.__file__)
    assert hashlib.sha256(gas.read_bytes()).hexdigest()==contract['current_gas_helper_sha256']

    def read_frozen(key):
        source=(ROOT/contract[key+'_path']).read_bytes()
        assert hashlib.sha256(source).hexdigest()==contract[key+'_sha256']
        return ast.parse(source)

    def slice_sha(nodes):
        return hashlib.sha256(ast.dump(ast.Module(body=nodes,type_ignores=[])).encode()).hexdigest()

    verifier=next(node for node in current.body if isinstance(node,ast.FunctionDef)
        and node.name=='_reviewed_baseline_source')
    start,=[i for i,node in enumerate(verifier.body) if isinstance(node,ast.Assign)
        and isinstance(node.targets[0],ast.Name) and node.targets[0].id=='audited_catalog']
    actual=[ast.unparse(node) for node in verifier.body[start:start+3]]
    assert actual == [
        "audited_catalog = b'        # The audit checks complete coverage of the applicable catalog.\\n        return bool(checked)\\n'",
        """old_catalog = b"        ids = {e['id'] for e in compiled['reference_elements']}\\n        return bool(ids) and set(checked) == ids\\n" """.strip(),
        'baseline = baseline.replace(audited_catalog, old_catalog, 1)',
    ]
    del verifier.body[start:start+3]

    for frozen_key,deltas_key in [('intermediate_module','current_deltas'),
                                  ('prior_reviewed_module','intermediate_deltas')]:
        frozen=read_frozen(frozen_key)
        for edit in reversed(contract[deltas_key]):
            start,end=edit['after_range']
            before_start,before_end=edit['before_range']
            before=frozen.body[before_start:before_end]
            assert slice_sha(current.body[start:end])==edit['after_ast_sha256'],edit['reason']
            assert slice_sha(before)==edit['before_ast_sha256'],edit['reason']
            current.body[start:end]=deepcopy(before)
        assert ast.dump(current)==ast.dump(frozen),frozen_key


def assert_reviewed_legacy_scope_delta(source):
    """Reverse the exact reviewed scope additions, retaining the old draft.

    Every unchanged old method/class, every original signature, the original
    passive source guard, and both rejection branches remain exact ASTs. A
    new literal helper pin belongs solely to the gas adapter; it never
    changes the passive gate. No current-source hash is accepted as itself.
    """
    assert hashlib.sha256(LEGACY_SOURCE_DELTA.read_bytes()).hexdigest()==LEGACY_SOURCE_DELTA_SHA
    contract=json.loads(LEGACY_SOURCE_DELTA.read_text())
    assert contract['schema']=='rebuild.PENB.legacy-source-preservation-reviewed-delta/v1'
    before=ROOT/contract['baseline_path']
    assert hashlib.sha256(before.read_bytes()).hexdigest()==contract['baseline_source_sha256']
    old=ast.parse(before.read_text());current=ast.parse(source)
    restore_reviewed_legacy_rejection_diagnostic(current)
    restore_reviewed_legacy_source_revisions(current,contract)
    dump=lambda node:ast.dump(node,include_attributes=False)
    assignments=[n for n in current.body if isinstance(n,ast.Assign)
        and any(isinstance(t,ast.Name) and t.id=='GAS_PRESERVATION_SOURCE_SHA' for t in n.targets)]
    assert len(assignments)==1
    assert ast.literal_eval(assignments[0].value)==contract['reviewed_gas_helper_sha256']
    select=lambda tree:[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef))]
    old=ast.Module(body=select(old),type_ignores=[])
    current=ast.Module(body=select(current),type_ignores=[])
    functions={n.name:n for n in current.body}
    assert set(functions)=={n.name for n in old.body}|set(contract['added_functions'])
    for name,expected in contract['added_functions'].items():
        assert dump(functions[name])==dump(ast.parse(expected).body[0]),name
        current.body.remove(functions[name])

    class ExactStatement(ast.NodeTransformer):
        def __init__(self,edit):
            self.edit=edit;self.count=0
            self.expected=dump(ast.parse(edit['after']).body[0])

        def visit(self,node):
            if isinstance(node,ast.stmt) and dump(node)==self.expected:
                self.count+=1
                return None if self.edit['before'] is None else ast.parse(self.edit['before']).body[0]
            return super().visit(node)

    for edit in contract['statement_edits']:
        restore=ExactStatement(edit)
        current=restore.visit(current)
        assert restore.count==1,edit['id']
    assert dump(current)==dump(old)


def test_activated_function_bodies_preserve_reviewed_draft_after_exact_source_deltas():
    assert_reviewed_legacy_scope_delta(Path(legacy.__file__).read_text())


@pytest.mark.parametrize('before,after',[
    ('0c648740bef9394b14955da444cd7924d6564a903d487c1856cf5ad61512933c','0'*64),
    ('if baseline.count(added) != 1:', 'if False:'),
    ("if multizone_C5 and _existing_lighting_source_verified():", "if multizone_C5:"),
    ("==GAS_PRESERVATION_SOURCE_SHA","!=GAS_PRESERVATION_SOURCE_SHA"),
    ("else lambda _compiled:closed_gas","else lambda _compiled:gas_preservation.bound_adapter(_compiled)"),
    ("transformer.count != 1 or transformer.gas_count != 1","transformer.count != 1"),
    ("self.gas_count += 1","self.gas_count += 2"),
    ("'systems_reference_requirement_heating'}","'systems_reference_requirement_heating','unreviewed_new_method'}"),
    ("if len(getattr(compiled.get('actual'),'zones',[])) > 1:","if len(getattr(compiled.get('actual'),'zones',[])) > 0:"),
    ("== PRESERVATION_SOURCE_SHA","!= PRESERVATION_SOURCE_SHA"),
    ("if unbound:","if False:"),
    ("def gaps(configuration,compiled,system_cases=None,","def gaps(other_configuration,compiled,system_cases=None,"),
])
def test_legacy_source_delta_rejects_new_gas_and_unrelated_old_guard_or_signature_changes(before,after):
    source=Path(legacy.__file__).read_text()
    assert before in source
    mutation=source.replace(before,after,1)
    with pytest.raises(AssertionError):assert_reviewed_legacy_scope_delta(mutation)


ACTIVE_DELTA=ROOT/'tests/fixtures/penb_active_scope_legacy_delta_v2.json'
ACTIVE_DELTA_SHA='2ea808672feb327df225278b1a7c6ab760e9506113068aab2b158a14c833a199'
ACTIVE_DELTA_V3=ROOT/'tests/fixtures/penb_active_scope_legacy_delta_v3.json'
ACTIVE_DELTA_V3_SHA='30637fe1ceed9d9a7070e4755360ab20031002709316cc70acd0d6bc0d711b75'
ACTIVE_DELTA_V4=ROOT/'tests/fixtures/penb_active_scope_legacy_delta_v4.json'
ACTIVE_DELTA_V4_SHA='b9551ba12b582acd052f1c16e4d78dfd7ebd1631ef3ae8a74a88d00930d12adc'
ACTIVE_DELTA_V5=ROOT/'tests/fixtures/penb_active_scope_legacy_delta_v5.json'
ACTIVE_DELTA_V5_SHA='ee695bbc23689db2aa5ef1d50070a9b401838512f822b15e1a9562d1cbef403e'


def restore_reviewed_active_scope_statements(tree):
    """Reverse the exact statement slices, with their original owner and position."""
    assert hashlib.sha256(ACTIVE_DELTA_V5.read_bytes()).hexdigest()==ACTIVE_DELTA_V5_SHA
    contract=json.loads(ACTIVE_DELTA_V5.read_text())
    assert contract['schema']=='rebuild.PENB.legacy-active-scope-reviewed-delta/v5'
    assert ROOT/contract['prior_contract_path']==ACTIVE_DELTA_V4
    assert contract['prior_contract_sha256']==ACTIVE_DELTA_V4_SHA
    for edit in contract['statement_slices']:
        functions=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==edit['function']]
        assert len(functions)==1,edit['reason']
        parent=functions[0]
        for index in edit['parent_body_path']:
            body=getattr(parent,'body',None)
            assert isinstance(body,list) and 0<=index<len(body),edit['reason']
            parent=body[index]
        start=edit['start']
        after=ast.parse(edit['after']).body
        end=start+len(after)
        body=getattr(parent,'body',None)
        assert isinstance(body,list),edit['reason']
        assert [ast.dump(node) for node in body[start:end]]==[ast.dump(node) for node in after],edit['reason']
        body[start:end]=ast.parse(edit['before']).body


def without_stable_gap_order_delta(source):
    """Reverse the reviewed append order, CHP pins and active-scope statements."""
    assert hashlib.sha256(ACTIVE_DELTA_V4.read_bytes()).hexdigest()==ACTIVE_DELTA_V4_SHA
    contract=json.loads(ACTIVE_DELTA_V4.read_text())
    assert contract['schema']=='rebuild.PENB.legacy-active-scope-reviewed-delta/v4'
    assert ROOT/contract['prior_contract_path']==ACTIVE_DELTA_V3
    assert contract['prior_contract_sha256']==ACTIVE_DELTA_V3_SHA
    previous=ROOT/contract['prior_reviewed_module_path']
    assert hashlib.sha256(previous.read_bytes()).hexdigest()==contract['prior_reviewed_module_sha256']
    tree=ast.parse(source)
    gaps=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='gaps')
    dump=lambda node:ast.dump(node,include_attributes=False)
    index=contract['gaps_loop_index']
    before=ast.parse(contract['before_loop']).body[0]
    after=ast.parse(contract['after_loop']).body[0]
    assert dump(gaps.body[index])==dump(after)
    assert dump(before.iter)==dump(ast.Name(id='changed',ctx=ast.Load()))
    assert dump(after.iter)==dump(ast.parse('sorted(changed)',mode='eval').body)
    restored=deepcopy(gaps.body[index]);restored.iter=deepcopy(before.iter)
    assert dump(restored)==dump(before)
    gaps.body[index]=restored
    # Reverse only the reviewed CHP electrical-bus extraction and addition
    # of onsite solar heat to the national carrier ledger. Keep the historic
    # fixture intact and require the exact current source behind each pin.
    old_tree=ast.parse(previous.read_text())
    def pins(module):
        return next(node.value for node in module.body if isinstance(node,ast.Assign)
                    and any(isinstance(target,ast.Name) and target.id=='PINS' for target in node.targets))
    new_pins,old_pins=pins(tree),pins(old_tree)
    reviewed={
        'penb_chp_annual.py':'72a000c4215a5c48f050500b3e24702c7116ae2c8fe4237045456b3b66a3deff',
        'penb_chp_national.py':'500ecac6f130ebf3b30bf5d38cb911f803d16073dbc8188835907066a132642d',
    }
    for name,expected in reviewed.items():
        matches=[i for i,key in enumerate(new_pins.keys) if isinstance(key,ast.Constant) and key.value==name]
        position,=matches
        assert new_pins.values[position].value==expected
        assert hashlib.sha256((ROOT/'backend'/name).read_bytes()).hexdigest()==expected
        assert old_pins.keys[position].value==name
        new_pins.values[position]=deepcopy(old_pins.values[position])
    restore_reviewed_active_scope_statements(tree)
    assert dump(tree)==dump(old_tree)
    return tree


def without_inactive_local_cold_dispatch(source):
    """Reverse the exact v3 dispatch while preserving the v2 proof chain.

    This source-preservation check accepts only the inactive dispatch path.
    It does not accept the newly called active algorithm. Position matters:
    moving raw.get() before the original raw-is-None return would break the
    very legacy path being preserved, even if branch removal hid that move.
    """
    assert hashlib.sha256(ACTIVE_DELTA_V3.read_bytes()).hexdigest()==ACTIVE_DELTA_V3_SHA
    contract=json.loads(ACTIVE_DELTA_V3.read_text())
    assert contract['schema']=='rebuild.PENB.legacy-active-scope-reviewed-delta/v3'
    assert ROOT/contract['prior_contract_path']==ACTIVE_DELTA
    assert contract['prior_contract_sha256']==ACTIVE_DELTA_SHA
    before=ROOT/contract['prior_reviewed_module_path']
    assert hashlib.sha256(before.read_bytes()).hexdigest()==contract['prior_reviewed_module_sha256']
    tree=without_stable_gap_order_delta(source)
    report=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='report')
    dump=lambda node:ast.dump(node,include_attributes=False)
    index=contract['report_statement_index']
    expected=ast.parse(contract['added_report_statement']).body[0]
    assert dump(report.body[index])==dump(expected)
    assert dump(report.body[index-1])==dump(ast.parse(contract['exact_previous_statement']).body[0])
    assert sum(dump(n)==dump(expected) for n in ast.walk(tree) if isinstance(n,ast.stmt))==1
    report.body.pop(index)
    assert dump(tree)==dump(ast.parse(before.read_text()))
    return tree


def assert_reviewed_active_scope_delta(source):
    """Reverse only the independently reviewed additive v2 extensions.

    The runtime002 snapshot precedes the CHP-H source-context extension.
    Comparing it after reverting only the legacy dispatch therefore reported
    an unrelated accepted change as a regression. The v2 fixture names every
    allowed helper, argument and full statement, including its rejection
    paths; this is not a body whitelist or a current-source hash approval.
    After exact reversal the *entire* original module must still match.
    """
    assert hashlib.sha256(ACTIVE_DELTA.read_bytes()).hexdigest()==ACTIVE_DELTA_SHA
    contract=json.loads(ACTIVE_DELTA.read_text())
    assert contract['schema']=='rebuild.PENB.legacy-active-scope-reviewed-delta/v2'
    archive=ROOT/contract['baseline_archive']
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==contract['baseline_archive_sha256']
    with zipfile.ZipFile(archive) as z:raw=z.read('backend/penb_active_scope.py')
    assert hashlib.sha256(raw).hexdigest()==contract['baseline_module_sha256']
    old=ast.parse(raw);new=without_inactive_local_cold_dispatch(source)
    dump=lambda node:ast.dump(node,include_attributes=False)
    original={n.name:n for n in old.body if isinstance(n,ast.FunctionDef)}
    functions={n.name:n for n in new.body if isinstance(n,ast.FunctionDef)}
    additions=contract['added_functions']
    assert set(functions)==set(original)|set(additions)
    # The independent earlier peer receipt anchors the actual reviewed CHP
    # revision. Nothing here treats that peer result as a current-case PASS.
    peer=ROOT/contract['independent_peer_receipt']
    assert hashlib.sha256(peer.read_bytes()).hexdigest()==contract['independent_peer_receipt_sha256']
    reviewed=json.loads(peer.read_text())
    assert any(r['path']=='backend/penb_active_scope.py' and
        r['sha256_at_review']==contract['reviewed_current_module_sha256']
        for r in reviewed['reviewed_source_revisions'])
    for name,expected in additions.items():
        assert dump(functions[name])==dump(ast.parse(expected).body[0]),name
        new.body.remove(functions[name])
    for name,args in contract['changed_arguments'].items():
        assert dump(original[name].args)==args['before'],name
        assert dump(functions[name].args)==args['after'],name
        functions[name].args=deepcopy(original[name].args)

    class ExactStatement(ast.NodeTransformer):
        def __init__(self,edit):
            self.edit=edit;self.count=0
            self.expected=dump(ast.parse(edit['after']).body[0])

        def visit(self,node):
            if isinstance(node,ast.stmt) and dump(node)==self.expected:
                self.count+=1
                return None if self.edit['before'] is None else ast.parse(self.edit['before']).body[0]
            return super().visit(node)

    for edit in contract['statement_edits']:
        restore=ExactStatement(edit)
        new=restore.visit(new)
        assert restore.count==1,edit['id']
    assert dump(new)==dump(old)


def test_active_scope_preserves_runtime002_except_exact_reviewed_deltas():
    assert_reviewed_active_scope_delta(Path(active.__file__).read_text())


@pytest.mark.parametrize('before,after',[
    ('72a000c4215a5c48f050500b3e24702c7116ae2c8fe4237045456b3b66a3deff', '0'*64),
    ('500ecac6f130ebf3b30bf5d38cb911f803d16073dbc8188835907066a132642d', '0'*64),
    ('binding._close(a,b,label)','return None'),
    ("if not calculated.get('chp_alternative_cases'):return None",
     "if not calculated.get('chp_alternative_cases'):return {'verified':True}"),
    ('if (len(rows)!=4 or len({r.id for r in rows})!=4 or',
     'if (len(rows)!=3 or len({r.id for r in rows})!=4 or'),
    ("if review.get('verified') is not True:","if False:"),
    ('def report(configuration,compiled,system_cases=None,',
     'def report(other_configuration,compiled,system_cases=None,'),
    ('penb_legacy_scope_preservation.gaps(configuration,compiled,',
     'penb_legacy_scope_preservation.gaps(configuration,{},'),
    ('if active.alternative_chp:\n            try:',
     'if True:\n            try:'),
    ('**(dict(chp_alternative_context=chp_alternative_context) if chp_alternative_context is not None else {})',
     '**{}'),
    ("components={r['id']:r for r in result['components']}",
     "components={r['id']:r for r in result['components']};result['can_issue']=True"),
    ('return penb_sale_reference_scope.report_overlay(',
     'return penb_sale_reference_scope.gaps_overlay('),
    ('if raw is None:', 'if raw is not None:'),
    ("if role in getattr(active,'supply_ducts',{}):", "if role not in getattr(active,'supply_ducts',{}):"),
    ('if detailed.humidity_installed(profile,zone_id):return True',
     'if detailed.humidity_installed(profile,zone_id):return False'),
])
def test_active_scope_delta_rejects_unreviewed_equations_helpers_guards_signatures_and_forwarding(before,after):
    raw=Path(active.__file__).read_text()
    assert before in raw
    changed=raw.replace(before,after,1)
    assert changed!=raw
    with pytest.raises(AssertionError):assert_reviewed_active_scope_delta(changed)


def test_active_scope_delta_rejects_an_extra_top_level_definition():
    raw=Path(active.__file__).read_text()+"\ndef unreviewed_extra_method():\n    return True\n"
    with pytest.raises(AssertionError):assert_reviewed_active_scope_delta(raw)


@pytest.mark.parametrize('mutation',[
    'unconditional','changed_key','wrong_forwarding','duplicate','before_None_guard','remove_None_guard',
])
def test_v3_rejects_unknown_dispatch_mutations_and_moving_get_before_None_guard(mutation):
    raw=Path(active.__file__).read_text();tree=ast.parse(raw)
    contract=json.loads(ACTIVE_DELTA_V3.read_text())
    report=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='report')
    index=contract['report_statement_index'];branch=report.body[index]
    none_guard, = (i for i,node in enumerate(report.body) if isinstance(node,ast.If) and ast.unparse(node.test)=='raw is None')
    if mutation=='unconditional':branch.test=ast.Constant(value=True)
    elif mutation=='changed_key':
        branch.test=ast.parse("any(raw.get(k) for k in ('local_generation','different_storage'))",mode='eval').body
    elif mutation=='wrong_forwarding':
        branch.body[-1].value.keywords[0].value=ast.Constant(value=None)
    elif mutation=='duplicate':report.body.insert(index,deepcopy(branch))
    elif mutation=='before_None_guard':report.body[none_guard],report.body[index]=report.body[index],report.body[none_guard]
    else:report.body.pop(none_guard)
    with pytest.raises(AssertionError):assert_reviewed_active_scope_delta(ast.unparse(tree))


@pytest.mark.parametrize('raw',[None,{},dict(local_generation={},cold_storage={}),
    dict(local_generation=None,cold_storage=None)])
def test_inactive_local_cold_dispatch_reaches_exact_original_legacy_or_validator_boundary(monkeypatch,raw):
    """Only an orchestration probe; no active method or thermal claim."""
    from types import SimpleNamespace
    from backend import penb_local_cold_main,penb_legacy_scope_preservation
    calls=[]
    def legacy_boundary(*args,**kwargs):
        calls.append(('legacy',args,kwargs))
        return 'original-inactive-boundary'
    def original_validator(value,*args,**kwargs):
        calls.append(('validator',value))
        raise RuntimeError('original-active-validator-boundary')
    def forbidden(*args,**kwargs):
        raise AssertionError('An absent local/cold profile cannot call its new active method.')
    monkeypatch.setattr(active,'_features',lambda *args:{})
    monkeypatch.setattr(active,'closed',SimpleNamespace(report=lambda *args,**kwargs:dict(components=[])))
    monkeypatch.setattr(penb_legacy_scope_preservation,'report',legacy_boundary)
    monkeypatch.setattr(active.designs.ActiveSystems,'model_validate',original_validator)
    monkeypatch.setattr(penb_local_cold_main,'scope_overlay',forbidden)
    contract=json.loads(ACTIVE_DELTA_V3.read_text())
    original=ast.parse((ROOT/contract['prior_reviewed_module_path']).read_text())
    function=next(n for n in original.body if isinstance(n,ast.FunctionDef) and n.name=='report')
    namespace=dict(vars(active))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function],type_ignores=[])),
        '<unchanged-v2-source-report>', 'exec'),namespace)
    cfg=SimpleNamespace(requirement_route=None);compiled=dict(pipeline_active_systems=raw)
    observed=[]
    for selected in (namespace['report'],active.report):
        calls.clear()
        if raw is None:
            assert selected(cfg,compiled)=='original-inactive-boundary'
        else:
            with pytest.raises(RuntimeError,match='original-active-validator-boundary'):
                selected(cfg,compiled)
        observed.append(deepcopy(calls))
    if raw is None:
        assert observed[0][0][0]==observed[1][0][0]=='legacy'
        assert observed[0][0][1][1]==observed[1][0][1][1]
        assert observed[0][0][2]==observed[1][0][2]
    else:assert observed[0]==observed[1]==[('validator',raw)]


@pytest.mark.parametrize('mutation',['unsorted','reversed','reverse_flag','wrong_key','dropped_identifier'])
def test_v4_rejects_unsorted_or_other_unreviewed_gap_iterator_changes(mutation):
    tree=ast.parse(Path(active.__file__).read_text())
    contract=json.loads(ACTIVE_DELTA_V4.read_text())
    gaps=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='gaps')
    iterator={'unsorted':'changed','reversed':'reversed(sorted(changed))',
        'reverse_flag':'sorted(changed,reverse=True)','wrong_key':'sorted(changed,key=len)',
        'dropped_identifier':"sorted(changed-{'unaccepted_component'})"}[mutation]
    gaps.body[contract['gaps_loop_index']].iter=ast.parse(iterator,mode='eval').body
    with pytest.raises(AssertionError):assert_reviewed_active_scope_delta(ast.unparse(tree))


def test_v4_keeps_original_gaps_and_appends_new_unaccepted_ids_in_stable_order(monkeypatch):
    from backend import penb_assessment_calc
    old=[dict(id='untouched',scope='engine',status='unverified',reason='Original unrelated reason'),
        dict(id='m_pending',scope='engine',status='unverified',reason='Old pending reason')]
    original=deepcopy(old)
    monkeypatch.setattr(penb_assessment_calc,'verification_gaps',lambda *args,**kwargs:old)
    expected=[old[0],dict(old[1],reason='Current m_pending reason')]
    expected.extend(dict(id=ident,status='unverified',scope='engine',reason='Current '+ident+' reason')
        for ident in ['a_pending','z_pending'])
    for inventory in [('z_pending','m_pending','a_pending'),('a_pending','z_pending','m_pending')]:
        reviewed=dict(active_systems_method_extension=dict(updated_component_ids=list(inventory)),
            components=[dict(id=ident,status='method_evidence_missing',reason='Current '+ident+' reason')
                for ident in inventory])
        monkeypatch.setattr(active,'report',lambda *args,**kwargs:reviewed)
        observed=active.gaps(object(),dict(pipeline_active_systems={'orchestration_probe':True}))
        assert observed==expected
        assert old==original


def test_all_twenty_groups_are_freshly_validated_without_replacing_any_fact(current_source):
    original,doc,cfg,compiled,files,review=current_source
    assert len(doc.penb['inputs'])==len(penb.INDEX)==20
    assert original.penb['inputs']==doc.penb['inputs']
    assert original.penb['input_bindings']!=doc.penb['input_bindings']
    current=penb.state(doc,include_question_lifecycle=False)
    assert all(r['current'] and r['declared_complete'] for r in current['inputs'])
    assert not review['building_inputs']['blockers']
    assert review['calculation']['ready_for_working_preview'] is True
    assert Assessment.model_validate(review['calculation']['configuration']).model_dump(mode='json')==cfg.model_dump(mode='json')
    exact=epb_building.Building.model_validate_json(gzip.decompress(files['actual-input.json.gz']))
    assert compiled['actual'].model_dump_json()==exact.model_dump_json()
    assert all(z.active_ahu_supply is None for z in compiled['actual'].zones)


@pytest.mark.parametrize('package',[False,True])
def test_fresh_capacity_and_passive_input_composition_preserves_the_declared_legacy_scope(current_source,package):
    _,doc,cfg,compiled,files,review=current_source
    if package:
        cfg=measures.apply(cfg,RunRequest.model_validate_json(files['pipeline-request.json']).measures_package)
        compiled=adapter.compile_project(doc,cfg)
        compiled['input_review']=review
    observed=active.report(cfg,compiled,source_document=doc)
    rows=indexed(observed)
    for name in ['thermal','mechanical_ventilation','actual_ventilation_port','passive_balanced_heat_recovery',
            'reference_internal_aggregate_classification','reference_internal_aggregate_requirement']:
        assert rows[name]['status']==legacy.PASS,(name,rows[name])
    kernel=preservation.review()
    source_verified=legacy._preservation_source_verified()
    if kernel['verified'] and source_verified:
        proof=observed['inactive_legacy_core_preservation']
        assert proof['verified'] and not proof['original_globals_modified']
        assert not proof['whole_PENB_accepted']
        assert 'inactive_legacy_core_rejection' not in observed
    else:
        assert 'inactive_legacy_core_preservation' not in observed
        assert observed['inactive_legacy_core_rejection']==dict(
            kernel_reasons=kernel['reasons'],preservation_source_verified=source_verified,
            legacy_extension_proof_available=False)
    assert not observed['can_issue']
    # No results were supplied; source-system and fan RESULT acceptance cannot
    # be inferred from this positive input/operator result.
    assert rows['systems']['status']!=legacy.PASS
    assert observed['actual_ventilation_acceptance']['fan_results_checked'] is False


@pytest.mark.parametrize('location',['compiled','actual_result','reference_result','fresh_reference'])
def test_real_hidden_active_ports_are_explicitly_blocked_in_every_physical_context(location):
    native=epb_building.Building.model_validate_json((ROOT/'artifacts/penb-active-systems-2026-10-28/ahu/main-steam-run003/actual-final-native-exact.json').read_bytes())
    assert native.zones[0].active_ahu_supply is not None
    empty=native.model_copy(update={'zones':[]})
    compiled={'actual':native if location=='compiled' else empty}
    cases={('actual' if location=='actual_result' else 'reference'):{'physical_input':native}} if location.endswith('result') else {}
    refs={'classification':{'case':native}} if location=='fresh_reference' else {}
    paths=legacy._unbound_active_ports(compiled,cases,refs)
    assert len(paths)==1
    blocked=legacy._block_unbound_ports(dict(components=[]),paths)
    assert indexed(blocked)['unbound_active_AHU_supply']['status'] not in legacy.ACCEPTED
    assert legacy._merge_gaps([],blocked)[0]['id']=='unbound_active_AHU_supply'


def test_none_is_absent_but_empty_active_object_is_still_an_installed_port():
    assert legacy._unbound_active_ports({'actual':{'zones':[{'id':'z','active_ahu_supply':None}]}})==[]
    assert legacy._unbound_active_ports({'actual':{'zones':[{'id':'z','active_ahu_supply':{}}]}})==['compiled.actual:z']


@pytest.mark.parametrize('change',['missing_area','changed_area'])
def test_stale_area_or_saved_pass_flags_never_waive_current_source_checks(current_source,change):
    _,doc,cfg,compiled,*_=current_source
    altered=deepcopy(compiled)
    if change=='missing_area':altered['useful_internal_area_binding']=None
    else:altered['actual'].zones[0].floor_area_m2+=1.
    fake={p:dict(status=legacy.PASS,scope='forged',reference_internal_aggregate_component_verified=True,
        accepted_scope_sha256='0'*64) for p in ['classification','requirement']}
    reviewed=indexed(active.report(cfg,altered,reference_capacity_acceptance=fake,source_document=None))
    assert reviewed['reference_internal_aggregate_classification']['status']!=legacy.PASS


def test_historical_native_result_keeps_its_real_identity_and_is_rejected_as_current(current_source):
    _,doc,cfg,compiled,files,_=current_source
    row=json.loads(files['result.json'])['cases']['actual']
    row['physical_input']=epb_building.Building.model_validate_json(gzip.decompress(files['actual-physical-input.json.gz']))
    old=row['thermal']['implementation_sha256']
    result=preservation.passive_review(cfg,compiled,{'actual':row})
    assert old!=epb_building.IMPLEMENTATION_SHA256
    assert row['thermal']['implementation_sha256']==old
    assert result['status']!=legacy.PASS
    kernel=preservation.review()
    if kernel['verified']:
        assert [r['code'] for r in result['reasons']]==['unreviewed_result_kernel']
    else:
        assert result['reasons']==[dict(code='core_preservation',detail='; '.join(kernel['reasons']))]
        assert result['accepted_scope_sha256'] is None


def test_new_gap_overlay_removes_only_fresh_changed_components_and_preserves_other_reasons():
    old=[dict(id='thermal',reason='old'),dict(id='humidity',reason='unrelated'),dict(id='enex',reason='TODO')]
    current=dict(inactive_legacy_core_preservation=dict(updated_component_ids=['thermal']),
        components=[dict(id='thermal',status=legacy.PASS),dict(id='humidity',status='method_evidence_missing')])
    assert legacy._merge_gaps(old,current)==old[1:]


def test_independent_thermal_receipt_can_clear_only_its_own_gaps():
    old=[dict(id=key) for key in ('interzone','thermal','capacity','solar','systems')]
    current=dict(components=[dict(row,status=legacy.PASS) for row in old],
        multizone_thermal_runtime=dict(verified=True,status=legacy.PASS,
            accepted_scope_sha256='1'*64,updated_component_ids=[row['id'] for row in old]))
    assert legacy._merge_gaps(old,current)==old[3:]
    current['multizone_thermal_runtime']['verified']=False
    assert legacy._merge_gaps(old,current)==old


def test_multizone_dispatch_does_not_depend_on_a_legacy_receipt(monkeypatch):
    from backend import penb_multizone_thermal_scope as thermal

    baseline={'components': [], 'inactive_legacy_core_rejection': {'legacy_extension_proof_available': False}}
    config, doc, variant = object(), object(), object()
    compiled={'source_measures_context': variant}
    monkeypatch.setattr(legacy, '_multizone_C5_selected', lambda *args: True)
    monkeypatch.setattr(legacy, '_multizone_thermal_source_verified', lambda: True)
    def observe(configuration, observed_compiled, *, system_cases, source_document, variant_context):
        assert configuration is config and observed_compiled is compiled
        assert system_cases is None and source_document is doc and variant_context is variant
        return {'status': 'method_evidence_missing', 'verified': False}
    monkeypatch.setattr(thermal, 'evaluate', observe)
    result=legacy._review_multizone_thermal(baseline, config, compiled, None, doc)
    assert result['multizone_thermal_runtime']['verified'] is False
    assert result['inactive_legacy_core_rejection']==baseline['inactive_legacy_core_rejection']
    assert result['components']==baseline['components']
