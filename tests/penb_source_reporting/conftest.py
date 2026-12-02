"""Repository-local synthetic source/reporting fixtures; never a new year."""
from contextlib import ExitStack
from copy import deepcopy
import gzip
from functools import update_wrapper
import hashlib
import importlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
from unittest.mock import patch

import pytest

FIXTURES=Path(__file__).resolve().parent/'fixtures/penb'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
wire=lambda x:json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()


@pytest.fixture(autouse=True)
def no_year_or_producer(request):
    if request.node.get_closest_marker('penb_h_annual'):
        yield
        return
    calls=[]
    def forbidden(*args,**kwargs):
        calls.append(True)
        raise AssertionError('Source/reporting regression must not run a year, system producer or PDF.')
    with ExitStack()as guards:
        for name in ('epb_building','epb_research','penb_hourly','penb_pipeline_calculation',
                'penb_assessment','penb_assessment_calc','penb_systems','penb_chp_annual',
                'penb_active_ahu_annual','penb_active_coupling','penb_assessment_pdf'):
            module=importlib.import_module('backend.'+name)
            for key in ('calculate','calculate_annual_chp','coupled_systems','create_client_pdf','create_development_annex'):
                original = getattr(module,key,None)
                if original is not None:
                    guard = update_wrapper(lambda *args, **kwargs: forbidden(*args, **kwargs), original)
                    guards.enter_context(patch.object(module,key,guard))
        yield
    assert calls==[]


@pytest.fixture(scope='session')
def fixture_inventory():
    raw=json.loads((FIXTURES/'manifest.json').read_text())
    assert raw['synthetic_only']is True
    for name,expected in raw['files'].items():assert sha(FIXTURES/name)==expected
    assert raw['sqlite_or_jobs_included']is False and raw['norm_fulltexts_included']is False
    assert raw['historical_raw_status_fields_preserved']is True
    assert raw['historical_statuses_used_as_admission']is False
    return raw


@pytest.fixture
def source_H(tmp_path,monkeypatch,fixture_inventory,refresh_archived_penb_inputs,request):
    from backend import store,penb_pipeline,penb_workflow
    from backend.models import Document
    source=FIXTURES/'source_H_v1'
    data=tmp_path/'local-source-store';data.mkdir()
    shutil.copytree(source/'evidence',data/'evidence')
    monkeypatch.setattr(store,'DATA',data);store.init()
    archived=Document.model_validate_json((source/'doc.json').read_text())
    doc=refresh_archived_penb_inputs(archived)
    with store.connect()as connection:
        connection.execute('INSERT INTO projects(id,document)VALUES(?,?)',(doc.id,doc.model_dump_json()))
    body=json.loads((source/'request.json').read_text())
    pipeline_request=penb_pipeline.Request.model_validate(body)
    configuration=penb_workflow.configuration(doc)
    assert configuration.model_dump_json()==pipeline_request.configuration.model_dump_json()
    assert store.jobs(doc.id)==[]
    yield SimpleNamespace(document=doc,archived_document=archived,data=data,request=pipeline_request,configuration=configuration)
    if not request.node.get_closest_marker('penb_h_annual'):
        assert store.jobs(doc.id)==[]


@pytest.fixture(scope='session')
def native_TV(fixture_inventory):
    from backend import penb_pipeline_checkpoint as codec
    record=json.loads(gzip.decompress((FIXTURES/'dhw_G_reporting_native_v1/native-reporting.json.gz').read_bytes()))
    assert record['schema']=='synthetic-native-DHW-reporting-projection/v1'
    assert record['original_full_checkpoint_sha256']=='b290c637b009ae9bfd37a55f72fddec13eb66ec703e7f331d36541b6b381bbe9'
    for name,value in record['payload_encoded'].items():
        assert hashlib.sha256(wire(value)).hexdigest()==record['encoded_field_sha256'][name]
    decoded=codec._decode(record['payload_encoded'])
    original=hashlib.sha256(wire(codec._encode(decoded))).hexdigest()
    yield decoded
    assert hashlib.sha256(wire(codec._encode(decoded))).hexdigest()==original


@pytest.fixture
def TV_source(native_TV):
    result=deepcopy(native_TV['report_source_projection'])
    result['cases']={'actual':native_TV['actual_case']}
    result['original_services_for_reporting']=deepcopy(native_TV['original_services'])
    return result
