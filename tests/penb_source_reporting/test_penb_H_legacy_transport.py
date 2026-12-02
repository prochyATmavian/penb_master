"""Ordinary Request/MCP source transport, not a mocked physical H result."""
import ast
import importlib.util
from pathlib import Path
import pytest
from backend import penb_pipeline,penb_h_study_document as hdoc


def test_None_study_serialization_keeps_legacy_body_without_implicit_selection(source_H):
    raw=source_H.request.model_dump(mode='json');raw.pop('alternative_study_id')
    old=penb_pipeline.Request.model_validate(raw)
    explicit=penb_pipeline.Request.model_validate(dict(raw,alternative_study_id=None))
    assert 'alternative_study_id'not in old.model_dump(mode='json')
    assert old.model_dump_json()==explicit.model_dump_json()
    with pytest.raises(ValueError,match='No opt-in source Study'):
        hdoc.preview(source_H.document,old,source_H.configuration)


@pytest.mark.parametrize('name',['preview_penb_pipeline','run_penb_pipeline'])
def test_MCP_None_payload_omits_new_field_and_explicit_Study_is_exact(name):
    spec=importlib.util.find_spec('integrations.mcp_server')
    tree=ast.parse(Path(spec.origin).read_text())
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef)and n.name==name);fn.decorator_list=[]
    calls=[]
    def call(*args):calls.append(args);return args
    scope={'call':call};exec(compile(ast.Module(body=[fn],type_ignores=[]),'<MCP-source-transport>','exec'),scope)
    args=dict(project_id='SYNTHETIC',expected_revision=26,legal_scope={})
    if name=='run_penb_pipeline':args['preview_sha256']='a'*64
    scope[name](**args);scope[name](**args,alternative_study_id=None)
    assert calls[-1]==calls[-2]and 'alternative_study_id'not in calls[-1][-1]
    scope[name](**args,alternative_study_id='SOURCE-STUDY')
    assert calls[-1][-1]['alternative_study_id']=='SOURCE-STUDY'


def test_H_source_schema_has_no_client_results_or_global_approval_channel():
    from backend import penb_h_study_registration as registration
    schema=registration.Request.model_json_schema()
    assert schema['additionalProperties']is False
    assert set(schema['properties'])=={'revision','registration_id','value'}
    assert registration.schema()['can_generate_complete_unsigned_penb']is False


def test_isolated_H_process_preserves_the_calculation_runtime(monkeypatch):
    import json
    import sys
    from backend import penb_h_study_transport as transport

    expected = penb_pipeline.implementation()
    threads = expected['runtime']['blas_threads']
    original_run = transport.subprocess.run
    # A later environment mutation must not change the implementation used by
    # the child. The checkpoint binds the values at parent import time.
    for key, value in threads.items():
        monkeypatch.setenv(key, '2' if value != '2' else '1')
    monkeypatch.setattr(transport, '_unpack', lambda witness: {'implementation': expected})

    def check_runtime(args, *, env, cwd, **kwargs):
        code = 'import json; from backend.penb_pipeline import implementation; print(json.dumps(implementation()))'
        probe = original_run([sys.executable, '-c', code], cwd=cwd, env=env,
                             capture_output=True, check=True)
        assert json.loads(probe.stdout) == expected
        Path(args[-1]).write_text(json.dumps({'method': hdoc.METHOD}))
        return probe

    monkeypatch.setattr(transport.subprocess, 'run', check_runtime)
    assert transport.review_isolated({}, {}, {}) == {'method': hdoc.METHOD}


def test_fresh_H_decodes_once_and_checks_request_and_document(monkeypatch, source_H):
    from backend import penb_h_study_transport as transport

    payload = {'request_native_json': source_H.request.model_dump_json(),
               'document': source_H.document}
    decodes = []

    def decode(witness):
        decodes.append(witness)
        return payload

    monkeypatch.setattr(transport, 'decode_current', decode)
    monkeypatch.setattr(hdoc, '_review_loaded', lambda loaded, *_: loaded)
    result = {'source_H_study_witness': 'witness'}

    def review():
        return hdoc.fresh(result, source_H.configuration,
                          source_document=source_H.document, expected_request=source_H.request)

    assert review() is payload
    assert decodes == ['witness']
    payload['document'] = source_H.document.model_copy(update={'revision': source_H.document.revision + 1})
    with pytest.raises(ValueError, match='another current source document'):
        review()
    payload['request_native_json'] = '{}'
    with pytest.raises(ValueError, match='complete current pipeline request'):
        review()


def test_isolated_H_blocks_solver_without_changing_its_inspected_identity(monkeypatch):
    import inspect
    import sys
    from backend import epb_building, penb_h_study_transport as transport

    solver = epb_building.calculate
    source = inspect.getsource(solver)
    profile = sys.getprofile()

    def review(*args):
        assert epb_building.calculate is solver
        assert inspect.getsource(epb_building.calculate) == source
        return solver(None)

    monkeypatch.setattr(hdoc, '_review_loaded', review)
    with pytest.raises(RuntimeError, match='cannot run an annual solver'):
        transport._review_without_annual_solver(None, None, None)
    assert sys.getprofile() is profile
