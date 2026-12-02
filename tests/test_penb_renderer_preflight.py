"""Harness tests only: no renderer, PDF approval or building solve is faked."""
from contextlib import contextmanager
from copy import deepcopy
import gzip
import json

import pytest

from scripts import preflight_penb_renderers as preflight


@contextmanager
def empty_guard():
    yield []


def source(tmp_path):
    path=tmp_path/'checkpoint.json'
    value=dict(configuration={'fixture':'harness_only'},cases={'actual':dict(thermal={'original':17},systems={'original':23})},
        implementation_sha256='fixture_not_runtime')
    path.write_text(json.dumps(value))
    return path,value


def inspect_fake(path,out):
    return dict(path=str(path),page_count=1,all_pages_rasterized=True,
        all_pages_visually_reviewed=False,content_and_layout_QA_accepted=False)


def test_both_renderers_receive_the_same_unmodified_actual_input_and_never_approve_QA(tmp_path):
    path,value=source(tmp_path);seen=[]
    def renderer(path,result):
        seen.append(deepcopy(result));result['cases']['actual']['systems']['original']=999
    result=preflight.run(path,tmp_path/'out',renderers={'annex':renderer,'client':renderer},
        inspector=inspect_fake,guard=empty_guard,snapshot=lambda:{'fixture.py':'immutable'})
    assert seen==[value,value]
    assert result['preflight_success'] and result['sources_stable_during_render']
    assert json.loads(path.read_text())==value
    assert result['full_PDF_QA_accepted'] is False and result['whole_PENB_accepted'] is False
    assert result['annual_solver_runs']==0 and result['all_pages_visually_reviewed'] is False


def test_annex_failure_does_not_suppress_the_client_attempt(tmp_path):
    path,_=source(tmp_path);calls=[]
    def annex(path,value):
        calls.append('annex');raise KeyError('annual')
    def client(path,value):calls.append('client')
    result=preflight.run(path,tmp_path/'out',renderers={'annex':annex,'client':client},
        inspector=inspect_fake,guard=empty_guard,snapshot=lambda:{})
    assert calls==['annex','client']
    assert result['renderers']['annex']['status']=='failed'
    assert result['renderers']['annex']['error_type']=='KeyError'
    assert result['renderers']['client']['status']=='rendered_and_rasterized'
    assert not result['preflight_success']


@pytest.mark.parametrize('damage',['actual','configuration','system_book','nonfinite'])
def test_partial_or_invented_payload_is_not_reconstructed(tmp_path,damage):
    path,value=source(tmp_path)
    if damage=='actual':value['cases'].clear()
    elif damage=='configuration':value.pop('configuration')
    elif damage=='system_book':value['cases']['actual'].pop('systems')
    else:value['cases']['actual']['systems']['invalid']=float('nan')
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):preflight.load_checkpoint(path)


def test_wrapper_gzip_retains_exact_source_values(tmp_path):
    _,value=source(tmp_path);path=tmp_path/'wrapped.json.gz'
    path.write_bytes(gzip.compress(json.dumps({'result':value,'private_context':'not renderer input'}).encode()))
    observed,record=preflight.load_checkpoint(path)
    assert observed==value and record['wrapper']=='result'
    assert record['source_values_synthesized'] is False


def test_changing_source_revision_cannot_report_a_stable_preflight(tmp_path):
    path,_=source(tmp_path);observations=iter([{'renderer.py':'before'},{'renderer.py':'after'}])
    result=preflight.run(path,tmp_path/'out',renderers={'annex':lambda *a:None,'client':lambda *a:None},
        inspector=inspect_fake,guard=empty_guard,snapshot=lambda:next(observations))
    assert result['rendering_completed_for_both'] and not result['sources_stable_during_render']
    assert not result['preflight_success']


def test_an_attempted_solver_is_a_failure_even_if_the_renderer_catches_it(tmp_path):
    path,_=source(tmp_path)
    @contextmanager
    def observed_guard():yield ['backend.epb_building.calculate']
    result=preflight.run(path,tmp_path/'out',renderers={'annex':lambda *a:None,'client':lambda *a:None},
        inspector=inspect_fake,guard=observed_guard,snapshot=lambda:{})
    assert result['rendering_completed_for_both'] and result['blocked_solver_attempts']
    assert not result['preflight_success']


def test_existing_output_directory_cannot_hide_a_stale_previous_PDF(tmp_path):
    path,_=source(tmp_path);out=tmp_path/'existing';out.mkdir()
    with pytest.raises(FileExistsError):preflight.run(path,out,renderers={},guard=empty_guard)


def test_actual_guard_rejects_native_solver_and_restores_the_entrypoint():
    from backend import epb_building
    original=epb_building.calculate
    with preflight.prohibit_annual_calculation() as attempts:
        with pytest.raises(RuntimeError,match='prohibits simulation'):
            epb_building.calculate(object())
    assert attempts==['backend.epb_building.calculate']
    assert epb_building.calculate is original


def test_actual_guard_rejects_database_access_before_a_connection_is_opened():
    from backend import store
    original=store.connect
    with preflight.prohibit_annual_calculation() as attempts:
        with pytest.raises(RuntimeError,match='database access'):
            store.connect()
    assert attempts==['backend.store.connect']
    assert store.connect is original


def test_native_private_codec_preserves_models_and_arrays_without_json_reserializing(tmp_path):
    import numpy as np
    from backend import models,penb_pipeline_checkpoint as codec
    _,value=source(tmp_path)
    original=preflight.implementation_identity()
    value['implementation_sha256']=original['sha256']
    value['native_document']=models.Document(id='transport-fixture',name='Transport test only; no real building')
    value['native_array']=np.array([1.,2.,3.],dtype=np.float64)
    value['native_scalar']=np.float64(7.)
    codec.write(tmp_path/'private',{'result':value},implementation=original,phase='render_ready')
    actual,record=preflight.load_checkpoint(tmp_path/'private/render_ready.json.gz')
    assert isinstance(actual['native_document'],models.Document)
    assert np.array_equal(actual['native_array'],value['native_array'])
    assert type(actual['native_scalar']) is np.float64
    assert record['typed_native_codec_verified'] is True
    assert record['implementation_compatibility']['original_compute']==original
    assert record['implementation_compatibility']['changed_source_files']=={}
    assert record['method_acceptance_from_checkpoint'] is False


@pytest.mark.parametrize('change',['PDF','compute','added','runtime'])
def test_preview_can_explicitly_change_only_the_pdf_renderer(change):
    original=preflight.implementation_identity({'penb_assessment_pdf.py':'old','epb_building.py':'same'},
        {'python':'fixture','blas_threads':{'test':'1'}})
    current=deepcopy(original)
    if change=='PDF':current['files']['penb_assessment_pdf.py']='new'
    elif change=='compute':current['files']['epb_building.py']='new'
    elif change=='added':current['files']['extra.py']='new'
    else:current['runtime']['blas_threads']['test']='different'
    current=preflight.implementation_identity(current['files'],current['runtime'])
    with pytest.raises(ValueError):preflight.preview_compatibility(original,current)
    if change=='PDF':
        result=preflight.preview_compatibility(original,current,allow_renderer_source_change=True)
        assert result['verified'] and result['explicit_renderer_substitution']
        assert set(result['changed_source_files'])=={'penb_assessment_pdf.py'}
        assert result['original_compute']['sha256']!=result['current_report']['sha256']
        assert result['numerical_or_method_acceptance_granted'] is False
    else:
        with pytest.raises(ValueError):
            preflight.preview_compatibility(original,current,allow_renderer_source_change=True)


def test_invalid_original_fingerprint_cannot_create_preview_permission():
    original=preflight.implementation_identity({'penb_assessment_pdf.py':'old'},{'python':'fixture'})
    changed=deepcopy(original);changed['sha256']='0'*64
    with pytest.raises(ValueError,match='original implementation fingerprint'):
        preflight.preview_compatibility(changed,original,allow_renderer_source_change=True)


def test_private_codec_receipt_is_checked_before_any_render(tmp_path):
    from backend import penb_pipeline_checkpoint as codec
    _,value=source(tmp_path);original=preflight.implementation_identity()
    value['implementation_sha256']=original['sha256']
    codec.write(tmp_path/'private',{'result':value},implementation=original,phase='render_ready')
    path=tmp_path/'private/render_ready.json.gz'
    receipt=tmp_path/'private/render_ready-receipt.json'
    record=json.loads(receipt.read_text());record['sha256']='0'*64
    receipt.write_text(json.dumps(record))
    with pytest.raises(ValueError,match='Checkpoint bytes changed'):
        preflight.load_checkpoint(path)


def test_calculation_phase_cannot_be_misread_as_render_ready(tmp_path):
    from backend import penb_pipeline_checkpoint as codec
    _,value=source(tmp_path);original=preflight.implementation_identity()
    codec.write(tmp_path/'private',{'result':value},implementation=original,phase='calculated')
    with pytest.raises(ValueError,match='render_ready checkpoint phase'):
        preflight.load_checkpoint(tmp_path/'private/calculated.json.gz')


def test_private_result_cannot_relabel_a_foreign_compute_revision(tmp_path):
    from backend import penb_pipeline_checkpoint as codec
    _,value=source(tmp_path);original=preflight.implementation_identity()
    codec.write(tmp_path/'private',{'result':value},implementation=original,phase='render_ready')
    with pytest.raises(ValueError,match='retain its original compute'):
        preflight.load_checkpoint(tmp_path/'private/render_ready.json.gz')


@pytest.mark.parametrize('changed_file',['penb_assessment_pdf.py','epb_building.py'])
def test_private_checkpoint_requires_explicit_renderer_only_permission(tmp_path,changed_file):
    from backend import penb_pipeline_checkpoint as codec
    _,value=source(tmp_path)
    files=preflight.source_snapshot();files[changed_file]='0'*64
    original=preflight.implementation_identity(files,preflight.runtime_identity())
    value['implementation_sha256']=original['sha256']
    codec.write(tmp_path/'private',{'result':value},implementation=original,phase='render_ready')
    with pytest.raises(ValueError,match='Unpermitted compute/report source difference'):
        preflight.load_checkpoint(tmp_path/'private/render_ready.json.gz')
    if changed_file=='penb_assessment_pdf.py':
        observed,record=preflight.load_checkpoint(tmp_path/'private/render_ready.json.gz',allow_renderer_source_change=True)
        assert observed==value
        compat=record['implementation_compatibility']
        assert compat['mode']=='preview_only' and compat['explicit_renderer_substitution'] is True
        assert set(compat['changed_source_files'])=={'penb_assessment_pdf.py'}
    else:
        with pytest.raises(ValueError,match='Unpermitted compute/report source difference'):
            preflight.load_checkpoint(tmp_path/'private/render_ready.json.gz',allow_renderer_source_change=True)


def test_private_transport_keeps_exact_building_and_bound_supply_classes(tmp_path):
    """Transport only; no claim that these fixture books form a calculation."""
    from backend import epb_building,penb_active_ahu_models,penb_pipeline_checkpoint as codec
    native=epb_building.Building.model_validate_json((preflight.ROOT/
        'artifacts/penb-active-systems-2026-10-28/ahu/main-steam-run003/actual-final-native-exact.json').read_bytes())
    assert isinstance(native.zones[0].active_ahu_supply,penb_active_ahu_models.BoundActiveSupply)
    _,value=source(tmp_path);original=preflight.implementation_identity()
    value['implementation_sha256']=original['sha256']
    value['cases']['actual']['physical_input']=native
    value['cases']['actual']['systems']['typed_supply']=native.zones[0].active_ahu_supply
    codec.write(tmp_path/'private',{'result':value},implementation=original,phase='render_ready')
    actual,record=preflight.load_checkpoint(tmp_path/'private/render_ready.json.gz')
    building=actual['cases']['actual']['physical_input']
    supply=actual['cases']['actual']['systems']['typed_supply']
    assert isinstance(building,epb_building.Building)
    assert isinstance(supply,penb_active_ahu_models.BoundActiveSupply)
    assert building.model_dump_json()==native.model_dump_json()
    assert supply.model_dump_json()==native.zones[0].active_ahu_supply.model_dump_json()
    assert record['typed_native_codec_verified'] is True


def test_source_change_between_typed_compatibility_and_render_cannot_escape_the_guard(tmp_path,monkeypatch):
    path,value=source(tmp_path)
    record=dict(implementation_compatibility=dict(current_report=dict(files={'renderer.py':'before'})))
    monkeypatch.setattr(preflight,'load_checkpoint',lambda *a,**kw:(value,record))
    with pytest.raises(ValueError,match='between typed checkpoint compatibility review'):
        preflight.run(path,tmp_path/'out',renderers={'annex':lambda *a:None,'client':lambda *a:None},
            inspector=inspect_fake,guard=empty_guard,snapshot=lambda:{'renderer.py':'after'})


def test_private_preflight_io_cap_is_768_mib():
    assert preflight.MAX_INPUT_BYTES==768*1024*1024


@pytest.mark.parametrize('compressed',[False,True])
def test_input_at_exact_io_limit_keeps_original_values(tmp_path,monkeypatch,compressed):
    _,value=source(tmp_path);value['padding']='x'*4096
    payload=json.dumps(value).encode();monkeypatch.setattr(preflight,'MAX_INPUT_BYTES',len(payload))
    path=tmp_path/('bounded.json.gz' if compressed else 'bounded.json')
    path.write_bytes(gzip.compress(payload) if compressed else payload)
    actual,_=preflight.load_checkpoint(path)
    assert actual==value


def test_raw_over_limit_rejected_before_gzip_decode(tmp_path,monkeypatch):
    monkeypatch.setattr(preflight,'MAX_INPUT_BYTES',16)
    path=tmp_path/'not-even-gzip.json.gz';path.write_bytes(b'not gzip data beyond cap')
    with pytest.raises(ValueError,match='^Checkpoint exceeds768MiB'):
        preflight.load_checkpoint(path)


def test_compressed_expansion_over_limit_cannot_reach_json_or_codec(tmp_path,monkeypatch):
    monkeypatch.setattr(preflight,'MAX_INPUT_BYTES',1024)
    path=tmp_path/'expansion.json.gz';path.write_bytes(gzip.compress(b'x'*65536))
    assert path.stat().st_size<preflight.MAX_INPUT_BYTES
    with pytest.raises(ValueError,match='^Expanded checkpoint exceeds768MiB'):
        preflight.load_checkpoint(path)


def test_corrupt_gzip_remains_rejected(tmp_path):
    path=tmp_path/'corrupt.json.gz';path.write_bytes(b'not a gzip stream')
    with pytest.raises(gzip.BadGzipFile):
        preflight.load_checkpoint(path)


def document_projection_pair(*,pdf_changed=True):
    files={'epb_building.py':'unchanged-compute','penb_assessment_pdf.py':'original-renderer',
        preflight.DOCUMENT_PROJECTION_FILE:preflight.DOCUMENT_PROJECTION_ORIGINAL_SHA256}
    original=preflight.implementation_identity(files,{'python':'runtime-fixture'})
    current=deepcopy(files)
    current[preflight.DOCUMENT_PROJECTION_FILE]=preflight.DOCUMENT_PROJECTION_REVIEWED_SHA256
    if pdf_changed:current['penb_assessment_pdf.py']='new-renderer'
    return original,preflight.implementation_identity(current,deepcopy(original['runtime']))


@pytest.mark.parametrize('pdf_permission,projection_permission',[(False,False),(True,False),(False,True),(True,True)])
def test_two_reporting_changes_require_separate_explicit_permissions(pdf_permission,projection_permission):
    original,current=document_projection_pair()
    permissions=dict(allow_renderer_source_change=pdf_permission,
        allow_document_projection_source_change=projection_permission)
    if not (pdf_permission and projection_permission):
        with pytest.raises(ValueError,match='Unpermitted compute/report source difference'):
            preflight.preview_compatibility(original,current,**permissions)
    else:
        record=preflight.preview_compatibility(original,current,**permissions)
        assert record['explicit_renderer_substitution'] is True
        assert record['explicit_document_projection_substitution'] is True
        assert set(record['changed_source_files'])=={'penb_assessment_pdf.py',preflight.DOCUMENT_PROJECTION_FILE}
        assert record['document_projection_review']['sha256']==preflight.DOCUMENT_PROJECTION_REVIEW_RECEIPT_SHA256
        assert record['numerical_or_method_acceptance_granted'] is False


def test_projection_permission_does_not_imply_renderer_permission():
    original,current=document_projection_pair(pdf_changed=False)
    record=preflight.preview_compatibility(original,current,allow_document_projection_source_change=True)
    assert record['explicit_document_projection_substitution'] is True
    assert record['explicit_renderer_substitution'] is False
    assert record['allowed_source_change'] is None


@pytest.mark.parametrize('damage',['original_projection','current_projection','compute','added','runtime','review_receipt'])
def test_projection_optin_cannot_waive_other_sources_or_forge_review(tmp_path,monkeypatch,damage):
    original,current=document_projection_pair()
    if damage=='original_projection':original['files'][preflight.DOCUMENT_PROJECTION_FILE]='unreviewed-original'
    elif damage=='current_projection':current['files'][preflight.DOCUMENT_PROJECTION_FILE]='unreviewed-new-mapper'
    elif damage=='compute':current['files']['epb_building.py']='changed-compute'
    elif damage=='added':current['files']['new.py']='new-compute'
    elif damage=='runtime':current['runtime']['python']='different-runtime'
    else:
        review=tmp_path/preflight.DOCUMENT_PROJECTION_REVIEW_RECEIPT;review.parent.mkdir(parents=True)
        review.write_text('{"verified":true,"not_the_reviewed_receipt":true}')
        monkeypatch.setattr(preflight,'ROOT',tmp_path)
    original=preflight.implementation_identity(original['files'],original['runtime'])
    current=preflight.implementation_identity(current['files'],current['runtime'])
    with pytest.raises(ValueError):preflight.preview_compatibility(original,current,
        allow_renderer_source_change=True,allow_document_projection_source_change=True)


def test_private_codec_keeps_compute_identity_with_two_explicit_document_permissions(tmp_path, monkeypatch):
    from backend import penb_pipeline_checkpoint as codec
    _,value=source(tmp_path)
    reviewed = preflight.source_snapshot()
    reviewed[preflight.DOCUMENT_PROJECTION_FILE] = preflight.DOCUMENT_PROJECTION_REVIEWED_SHA256
    # Exercise the historical approved pair even after the live projection changes.
    monkeypatch.setattr(preflight, 'source_snapshot', lambda: reviewed.copy())
    files=reviewed.copy()
    files['penb_assessment_pdf.py']='0'*64
    files[preflight.DOCUMENT_PROJECTION_FILE]=preflight.DOCUMENT_PROJECTION_ORIGINAL_SHA256
    original=preflight.implementation_identity(files,preflight.runtime_identity())
    value['implementation_sha256']=original['sha256']
    codec.write(tmp_path/'private',{'result':value},implementation=original,phase='render_ready')
    path=tmp_path/'private/render_ready.json.gz'
    with pytest.raises(ValueError):preflight.load_checkpoint(path,allow_renderer_source_change=True)
    with pytest.raises(ValueError):preflight.load_checkpoint(path,allow_document_projection_source_change=True)
    actual,record=preflight.load_checkpoint(path,allow_renderer_source_change=True,
        allow_document_projection_source_change=True)
    assert actual==value and actual['implementation_sha256']==original['sha256']
    assert record['typed_native_codec_verified'] is True
    assert record['method_acceptance_from_checkpoint'] is False
    assert set(record['implementation_compatibility']['changed_source_files'])=={
        'penb_assessment_pdf.py',preflight.DOCUMENT_PROJECTION_FILE}
