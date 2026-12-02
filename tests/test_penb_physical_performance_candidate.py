"""Exact byte/nonmutation contract for an artifacts-only serialization candidate.

The live backend is observed, never patched. A future backend source SHA will
legitimately stale intake bindings; these tests hold that revision constant
solely to isolate whether the physical operand bytes change.
"""
from copy import deepcopy
import hashlib,importlib.util,json,zipfile
from pathlib import Path

import pytest

from backend import penb
from backend.models import Document,demo_document

BACKEND_SOURCE_AT_IMPORT=Path(penb.__file__).read_bytes()

ROOT=Path(__file__).resolve().parents[1]
FOLDER=ROOT/'artifacts/penb-active-systems-2026-10-28/performance'
spec=importlib.util.spec_from_file_location('authored_physical_candidate',FOLDER/'physical_candidate.py')
candidate=importlib.util.module_from_spec(spec);spec.loader.exec_module(candidate)


def rawbytes(value):
    # No sorting: dict insertion order and JSON number serialization matter.
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


def sha(value):return hashlib.sha256(rawbytes(value)).hexdigest()


def subjects():
    joint=Document.model_validate_json((ROOT/'artifacts/penb-active-systems-2026-10-28/intake-e2e/live-joint002/project-after-intake.json').read_text())
    with zipfile.ZipFile(ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip') as z:
        frozen=Document.model_validate_json(z.read('project.json'))
    demo=demo_document('authored-performance-demo')
    with_export=demo.model_copy(deep=True)
    with_export.zoning=dict(energy_export=dict(hourly=[dict(hour=n,thermal_kwh=.2) for n in range(8760)],receipt='authored-synthetic-unused-report'),
        thermal_conditions=dict(living=dict(heating_setpoint_c=21.,note='retained actual physical operand')))
    empty=demo.model_copy(deep=True);empty.zoning={}
    null=demo.model_copy(deep=True);null.zoning=None
    receipt=joint.model_copy(deep=True)
    receipt.evidence.append(dict(id='authored-unused-result',filename='synthetic-result.json',kind='penb_artifact',penb_role='result',
        generated=True,sha256='e'*64,unused_book=dict(hourly=[dict(hour=n,resource=.123) for n in range(8760)])))
    receipt.penb['authored_downstream_receipt']=dict(result=dict(hourly=[dict(hour=n,unused=[0.]*8) for n in range(8760)]),
        explanation='An explicitly authored unused result book; no real property or vendor claim.')
    return dict(current_joint=joint,frozen009=frozen,demo=demo,zoning_export=with_export,zoning_empty=empty,zoning_null=null,source_receipt_books=receipt)


def signature_with(function,doc):
    cfg=doc.penb or {};used={r['asset_id'] for row in cfg.get('inputs',[]) for r in row.get('source_refs',[])}
    assets={e['id']:e.get('sha256') for e in doc.evidence if e['id'] in used}
    return penb.digest(dict(model=function(doc),engine=cfg.get('engine','custom'),inputs=cfg.get('inputs',[]),assets=assets,
        methodology=penb.METHOD,version=penb.VERSION,implementation=penb.IMPLEMENTATION_SHA256))


def binding_with(function,doc,item):
    ids={r['asset_id'] for r in item.get('source_refs',[])}
    return penb.digest(dict(model=function(doc),sources={e['id']:e.get('sha256') for e in doc.evidence if e['id'] in ids},
        methodology=penb.METHOD,version=penb.VERSION,implementation=penb.IMPLEMENTATION_SHA256))


@pytest.fixture(scope='module')
def cases():return subjects()


@pytest.mark.parametrize('name',['current_joint','frozen009','demo','zoning_export','zoning_empty','zoning_null','source_receipt_books'])
def test_candidate_preserves_exact_unsorted_JSON_and_existing_revision_hashes(cases,name):
    doc=cases[name];before=doc.model_dump_json().encode()
    existing=penb.physical(doc);old=candidate.old_reference(doc);new=candidate.physical_candidate(doc)
    assert rawbytes(old)==rawbytes(existing)==rawbytes(new)
    assert sha(old)==sha(new)==sha(existing)
    assert signature_with(candidate.old_reference,doc)==signature_with(candidate.physical_candidate,doc)==penb.signature(doc)
    for row in (doc.penb or {}).get('inputs',[]):
        assert binding_with(candidate.old_reference,doc,row)==binding_with(candidate.physical_candidate,doc,row)==penb.binding(doc,row)
    assert doc.model_dump_json().encode()==before


def test_dropped_receipt_and_intake_books_do_not_change_physical_output(cases):
    old=candidate.old_reference(cases['current_joint']);new=candidate.physical_candidate(cases['source_receipt_books'])
    assert rawbytes(old)==rawbytes(new)
    assert 'evidence' not in new and 'source_data' not in new and 'penb' not in new


def test_zoning_export_is_removed_but_physical_siblings_remain(cases):
    z=candidate.physical_candidate(cases['zoning_export'])['zoning']
    assert 'energy_export' not in z
    assert z['thermal_conditions']['living']['heating_setpoint_c']==21.
    assert 'energy_export' in cases['zoning_export'].zoning


def test_result_container_mutation_cannot_mutate_source_or_receipt_books(cases):
    doc=cases['zoning_export'];before=doc.model_dump_json()
    out=candidate.physical_candidate(doc)
    out['settings']['wall_u']+=.1
    out['zoning']['thermal_conditions']['living']['heating_setpoint_c']=999.
    out['rooms'][0]['polygon'][0][0]=999.
    assert doc.model_dump_json()==before


def test_authoring_constants_are_exact_existing_exclusions():
    assert candidate.EXCLUDED=={'revision','approved_revision','penb','sensitivity','source_data','evidence'}


def test_candidate_verification_does_not_mutate_live_backend_source():
    # This protects the candidate-only test operation, while allowing the
    # parent to apply a legitimate reviewed optimization in a later revision.
    assert Path(penb.__file__).read_bytes()==BACKEND_SOURCE_AT_IMPORT
