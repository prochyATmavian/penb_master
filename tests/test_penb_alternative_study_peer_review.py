"""Independent dispatcher guard tests, no annual results or acceptance PASS.

Use real source/PV prepare for provenance. The one rejected-review double only
proves a saved PASS cannot prevent a fresh review call; it grants no approval.
"""
from copy import deepcopy
from pathlib import Path

import pytest
from backend import store,penb_alternative_study as studies
from backend import penb_alternative_pv as provider
from backend.penb_alternative_models import Study
from test_penb_alternative_study import source,request


def context(source):
    doc,raw=source
    study=Study.model_validate(raw);proposal=study.candidates[0]
    prepared=provider.prepare(doc.id,doc.revision,study.id,proposal.id)
    req=studies.PreviewRequest(revision=doc.revision,study_id=study.id)
    result=dict(method=provider.METHOD,binding=deepcopy(prepared['binding']),
        cases_by_side={'before':{},'after':{}},reviews={'before':{'physical_energy_pair_side_verified':True},
        'after':{'physical_energy_pair_side_verified':True}},physical_pair_reviewed=True,
        comparison={'fake_client_scalar':True})
    return doc,study,proposal,prepared,req,result


def test_result_source_binding_cannot_be_replaced_by_saved_PASS(source,monkeypatch):
    doc,study,proposal,prepared,req,result=context(source)
    def forbidden(*args,**kwargs):pytest.fail('A mismatched source pair reached energy review.')
    monkeypatch.setattr(provider,'_review_energy',forbidden)
    for key in('source_document_sha256','candidate_package_sha256','before_configuration_sha256'):
        changed=deepcopy(result);changed['binding'][key]='0'*64
        with pytest.raises(ValueError,match='another source design or provider'):
            studies._review_pair(doc.id,req,proposal,changed)
    changed=deepcopy(result);changed['method']='foreign-provider'
    with pytest.raises(ValueError,match='another source design or provider'):
        studies._review_pair(doc.id,req,proposal,changed)


def test_side_inventory_cannot_be_hidden_by_saved_PASS(source,monkeypatch):
    doc,study,proposal,prepared,req,result=context(source)
    monkeypatch.setattr(provider,'_review_energy',lambda *args:pytest.fail('Wrong side inventory reached review.'))
    for inventory in({'before':{}},{'before':{},'after':{},'foreign':{}}):
        changed=deepcopy(result);changed['cases_by_side']=inventory
        with pytest.raises(ValueError,match='exactly its own source case roles'):
            studies._review_pair(doc.id,req,proposal,changed)


def test_saved_numeric_PASS_never_prevents_fresh_rejection(source,monkeypatch):
    doc,study,proposal,prepared,req,result=context(source);calls=[]
    def reject(document,current,case):
        calls.append((document.id,current['configuration'].model_dump_json(),case))
        return dict(physical_energy_pair_side_verified=False,blockers=[{'id':'independent_test_rejection'}])
    monkeypatch.setattr(provider,'_review_energy',reject)
    monkeypatch.setattr(provider,'physical_book',lambda *args:pytest.fail('Rejected energy reached physical cash book.'))
    with pytest.raises(ValueError,match='Fresh H method review failed'):
        studies._review_pair(doc.id,req,proposal,result)
    assert len(calls)==1 and calls[0][0]==doc.id
    assert calls[0][1]==prepared['before']['configuration'].model_dump_json()
    assert result['reviews']['before']['physical_energy_pair_side_verified']is True


def test_original_source_race_after_prepare_is_rejected_before_ready(source,monkeypatch):
    doc,study=source;original=provider.prepare;changes=[]
    asset=doc.evidence[0];path=store.DATA/'evidence'/doc.id/asset['id']/asset['filename'];saved=path.read_bytes()
    def changed_after_prepare(*args,**kwargs):
        result=original(*args,**kwargs)
        path.write_bytes(saved+b'\nChanged original after valid prepare.\n');changes.append(True)
        return result
    monkeypatch.setattr(provider,'prepare',changed_after_prepare)
    try:
        with pytest.raises(ValueError):studies.preview(doc.id,request(doc,study))
        assert changes==[True]
    finally:path.write_bytes(saved)
    assert store.get(doc.id).model_dump_json()==doc.model_dump_json()
    assert store.jobs(doc.id)==[]


def test_fresh_dispatch_invokes_only_own_provider_with_source_ids(source,monkeypatch):
    doc,study=source;preview=studies.preview(doc.id,request(doc,study));seen=[]
    class BeforeAnnualStop(Exception):pass
    def own_run(project_id,revision,study_id,candidate_id,*,progress=None,result_observer=None):
        assert result_observer is None
        seen.append((project_id,revision,study_id,candidate_id));raise BeforeAnnualStop()
    monkeypatch.setattr(provider,'run',own_run)
    run=studies.RunRequest(revision=doc.revision,study_id=study['id'],preview_sha256=preview['preview_sha256'])
    if preview['ready_to_calculate']:
        with pytest.raises(BeforeAnnualStop):
            studies.run(doc.id,run)
        assert seen==[(doc.id,doc.revision,study['id'],study['candidates'][0]['id'])]
    else:
        from backend import penb_capacity_acceptance

        assert not penb_capacity_acceptance.dependency_observation()['reviewed_core_match']
        candidate = preview['candidates'][0]
        assert candidate['state'] == 'static_source_method_not_prepared'
        for side in ('before', 'after'):
            review = candidate['static_source_methods'][side]
            assert {row['id'] for row in review['blockers']} == {
                'reference_internal_aggregate_classification', 'reference_internal_aggregate_requirement'}
        with pytest.raises(ValueError, match='Complete the concrete source/provider blockers'):
            studies.run(doc.id, run)
        assert seen == []
    assert store.jobs(doc.id)==[]
