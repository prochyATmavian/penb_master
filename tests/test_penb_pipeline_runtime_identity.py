"""Serializer-only environment differences must invalidate a PENB replay."""
from copy import deepcopy
import pydantic
import pydantic_core
import pytest
from backend import penb_pipeline as pipeline


@pytest.mark.parametrize('library',[pydantic,pydantic_core])
def test_same_sources_python_and_numerics_do_not_hide_a_serializer_change(monkeypatch,library):
    before=pipeline.implementation()
    assert before['runtime']['pydantic']==pydantic.__version__
    assert before['runtime']['pydantic_core']==pydantic_core.__version__
    monkeypatch.setattr(library,'__version__','deliberately-different-serializer')
    after=pipeline.implementation()
    assert after['files']==before['files']
    for key in ('python','numpy','scipy','blas_threads'):
        assert after['runtime'][key]==before['runtime'][key]
    assert after['sha256']!=before['sha256']


def test_returned_metadata_cannot_mutate_the_live_runtime_or_next_fingerprint():
    saved=deepcopy(pipeline.penb_assessment.RUNTIME)
    first=pipeline.implementation();original=deepcopy(first)
    first['runtime']['blas_threads']['OPENBLAS_NUM_THREADS']='mutated-report'
    first['runtime']['pydantic']='mutated-report'
    assert pipeline.penb_assessment.RUNTIME==saved
    assert pipeline.implementation()==original
