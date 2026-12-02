"""The renderer and verifier consume one complete native reporting context.

Execute the actual boundary statements from the normal worker, rather than
copying its implementation or running a year/PDF authoring operation. The
test renderer performs a genuine fresh bounded TV source readout.
"""
import ast
from copy import deepcopy
import inspect
from pathlib import Path

import pytest
from backend import penb_assessment as assessment, penb_assessment_pdf as pdf
from backend import penb_dhw_reporting_admission as admission, penb_pipeline as pipeline


def _boundary_statements(*, old_compact_mutant=False):
    function=ast.parse(inspect.getsource(pipeline._finish_calculated)).body[0]
    context=next(node for node in function.body if isinstance(node,ast.Assign)
        and any(isinstance(target,ast.Name)and target.id=='full_result'for target in node.targets))
    rendered=next(node for node in function.body if isinstance(node,ast.Assign)
        and isinstance(node.value,ast.Call)and isinstance(node.value.func,ast.Attribute)
        and node.value.func.attr=='create_client_pdf')
    statements=deepcopy([context,rendered])
    if old_compact_mutant:
        # Reintroduce the actual old transport error; do not fake a TV result.
        statements[-1].value.args[1]=ast.Name(id='result',ctx=ast.Load())
    return ast.fix_missing_locations(ast.Module(body=statements,type_ignores=[]))


def _exercise(native,source,monkeypatch,*,missing_services=False,no_DHW=False,old_compact_mutant=False):
    current=deepcopy(source)
    if missing_services:
        current.pop('original_services_for_reporting')
        current['DHW_document_reporting_review']={'normative_DHW_eta_verified':True,'reporting_pending':False}
    configuration=deepcopy(native['configuration'])
    if no_DHW:
        configuration=configuration.model_dump(mode='json')
        configuration['hot_water']['enabled']=False
    result=assessment.compact(current)
    captured=[]

    def source_review(context):
        return admission.document_reporting_review(configuration,
            (context.get('cases')or{}).get('actual'),
            context.get('original_services_for_reporting'),context.get('document_operands'),
            formal={'G':deepcopy(native['formal_G'])})

    def renderer(path,context,**kwargs):
        # No file is created. This spy proves only the normal call transport.
        assert kwargs['configuration'] is configuration
        review=source_review(context)
        captured.append((context,review))
        return {'control_routing_only':True,'fresh_DHW_status':review['status']}

    def duplicate_verification(*args, **kwargs):
        pytest.fail('The renderer has already verified the bytes of this PDF.')

    monkeypatch.setattr(pdf,'create_client_pdf',renderer)
    monkeypatch.setattr(pdf,'verify_client_pdf',duplicate_verification)
    namespace=dict(result=result,calculated=current,cfg=configuration,dest=Path('not-written'),
        compiled=object(),doc=object(),body=object(),review_H=None,
        readiness={'can_generate_complete_unsigned_penb':False},penb_assessment_pdf=pdf)
    exec(compile(_boundary_statements(old_compact_mutant=old_compact_mutant),
        '<normal-worker-report-boundary>','exec'),namespace)
    assert namespace['full_result']['cases']['actual']is current['cases']['actual']
    assert len(captured)==1 and captured[0][0]is namespace['full_result']
    assert 'physical_input'in namespace['full_result']['cases']['actual']
    assert 'physical_input'not in result['cases']['actual']
    return captured[0][1],result


def test_normal_worker_transports_same_full_native_context_for_fresh_G(native_TV,TV_source,monkeypatch):
    review,result=_exercise(native_TV,TV_source,monkeypatch)
    assert review['normative_DHW_eta_verified']is True
    assert len(review['formal_G_comparison']['checked_values'])==6
    assert result['client_pdf_verification']['control_routing_only']is True
    assert review['whole_DHW_or_PENB_admitted']is False


def test_old_compact_verifier_transport_is_a_real_failing_regression(native_TV,TV_source,monkeypatch):
    with pytest.raises(AssertionError):
        _exercise(native_TV,TV_source,monkeypatch,old_compact_mutant=True)


def test_full_transport_does_not_approve_missing_source_or_cached_true(native_TV,TV_source,monkeypatch):
    review,_=_exercise(native_TV,TV_source,monkeypatch,missing_services=True)
    assert review['reporting_pending']and not review['normative_DHW_eta_verified']


def test_no_DHW_remains_not_applicable_with_the_same_full_transport(native_TV,TV_source,monkeypatch):
    review,_=_exercise(native_TV,TV_source,monkeypatch,no_DHW=True)
    assert review['status']=='not_applicable'and not review['reporting_pending']
