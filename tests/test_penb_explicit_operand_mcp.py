import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def bridge(monkeypatch):
    path=Path(__file__).resolve().parents[1]/'integrations/mcp_server.py'
    spec=importlib.util.spec_from_file_location('explicit_operand_bridge',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module,'call',lambda path,method='GET',body=None:dict(path=path,method=method,body=body))
    return module


@pytest.mark.parametrize('enabled',[False,True])
def test_context_flag_roundtrips_on_preview_and_exact_run(bridge,enabled):
    extra={'include_explicit_operand_contexts':True} if enabled else {}
    preview=bridge.preview_penb_working_calculation('p',7,include_explicit_operand_contexts=enabled)
    assert preview['path']=='/projects/p/penb/assessment/preview'
    assert preview['body']==dict(revision=7,configuration=None,**extra)
    run=bridge.run_penb_working_calculation('p',7,'a'*64,'unsigned_working_draft',
        include_explicit_operand_contexts=enabled)
    assert run['body']==dict(revision=7,configuration=None,preview_sha256='a'*64,
        acknowledgement='unsigned_working_draft',**extra)


def test_legacy_default_keeps_original_http_body(bridge):
    assert bridge.preview_penb_working_calculation('p',7)['body']==dict(revision=7,configuration=None)
    assert 'include_explicit_operand_contexts' not in bridge.run_penb_working_calculation(
        'p',7,'a'*64,'unsigned_working_draft')['body']
