"""Contract/grader tests with explicitly synthetic runs, not agent benchmarks."""
import json
from pathlib import Path
import pytest
from scripts import evaluate_plugin_process as ev


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, 'runtime_hash', lambda:'fixed-runtime')
    source=tmp_path/'source'; source.mkdir()
    ev.write(source/'plugin.json', {'version':'test-baseline'})
    (source/'instructions.md').write_text('Baseline instructions')
    baseline=tmp_path/'baseline';ev.snapshot(source,baseline)
    (source/'instructions.md').write_text('Candidate instructions')
    candidate=tmp_path/'candidate';ev.snapshot(source,candidate)
    suite=tmp_path/'suite';(suite/'cases').mkdir(parents=True)
    case=dict(id='synthetic-case',task='Synthetic grader test only',input={'synthetic':True},
        criteria=[dict(id='correct',weight=8,critical=True,description='Correct outcome'),
                  dict(id='complete',weight=2,critical=False,description='Complete outcome')])
    cp=suite/'cases/one.json';ev.write(cp,case)
    def make(arm='baseline',replicate=1,ratings=None):
        snap=baseline if arm=='baseline' else candidate
        target=tmp_path/f'{arm}-{replicate}'
        ev.start(snap,cp,target,'synthetic-model',{'synthetic':True},replicate,arm)
        (target/'output.md').write_text('Explicitly synthetic output.\nEvidence for grader tests.\n')
        (target/'trace.jsonl').write_text('{"synthetic":true,"event":"test"}\n')
        ev.write(target/'metrics.json',dict(origin='recorded',elapsed_seconds=10,tool_calls=2,user_questions=0))
        ev.seal(target)
        run=ev.read(target/'run.json')
        ev.write(target/'review.json',dict(run_seal_sha256=run['seal_sha256'],kind='human',
            reviewer='synthetic fixture, not a real reviewer',independent=True,blind=True,
            ratings={c['id']:dict(verdict=(ratings or {}).get(c['id'],'pass'),reason='Synthetic unit fixture',
                evidence=[dict(file='output.md',start=1,end=2)]) for c in case['criteria']}))
        return target
    return make, suite, baseline, candidate, cp


def test_score_weights_critical_and_unknown(experiment):
    make,*_=experiment
    result=ev.score(make(ratings={'correct':'fail'}))
    assert result['score']==20 and result['critical_failures']==['correct']
    result=ev.score(make(replicate=2,ratings={'complete':'unknown'}))
    assert result['status']=='incomplete' and not result['behaviour_measured']


def test_modified_output_rejected(experiment):
    make,*_=experiment
    p=make();(p/'output.md').write_text('A nicer answer substituted after sealing')
    with pytest.raises(ValueError,match='evidence changed'):ev.score(p)


def test_forged_receipt_rejected(experiment):
    make,*_=experiment
    p=make();r=ev.read(p/'run.json');r['model']='another-model';ev.write(p/'run.json',r)
    with pytest.raises(ValueError,match='receipt changed'):ev.score(p)


def test_snapshot_mutation_rejected(experiment):
    make,suite,baseline,*_=experiment
    p=make();(baseline/'plugin/instructions.md').write_text('Changed by concurrent agent')
    with pytest.raises(ValueError,match='Snapshot was modified'):ev.score(p)


def test_review_requires_real_citation_and_independence(experiment):
    make,*_=experiment
    p=make();r=ev.read(p/'review.json');r['ratings']['correct']['evidence'][0]['end']=500
    ev.write(p/'review.json',r)
    with pytest.raises(ValueError,match='line range'):ev.score(p)
    r['ratings']['correct']['evidence']=[dict(file='case.json',start=1,end=1)]
    ev.write(p/'review.json',r)
    with pytest.raises(ValueError,match='cannot prove'):ev.score(p)
    r['independent']=False;ev.write(p/'review.json',r)
    with pytest.raises(ValueError,match='Independent human'):ev.score(p)


def test_no_runs_or_missing_pairs_cannot_show_improvement(experiment):
    make,suite,*_=experiment
    assert ev.compare([],suite)['status']=='not_measured'
    assert ev.compare([make()],suite)['behaviour_improved'] is None


def test_equal_quality_does_not_mean_improved(experiment):
    make,suite,*_=experiment
    runs=[make(arm,n) for arm in ('baseline','candidate') for n in (1,2,3)]
    result=ev.compare(runs,suite)
    assert result['status']=='measured' and result['mean_paired_delta']==0
    assert result['behaviour_improved'] is False
    with pytest.raises(ValueError,match='Duplicate run'):ev.compare(runs+[runs[0]],suite)


def test_improved_quality_accepted_but_critical_error_blocks(experiment):
    make,suite,*_=experiment
    old=[make('baseline',n,{'complete':'fail'}) for n in (1,2,3)]
    new=[make('candidate',n) for n in (1,2,3)]
    result=ev.compare(old+new,suite)
    assert result['behaviour_improved'] and result['mean_paired_delta']==20
    p=new[0];r=ev.read(p/'review.json');r['ratings']['correct']['verdict']='fail';ev.write(p/'review.json',r)
    result=ev.compare(old+new,suite)
    assert not result['behaviour_improved'] and result['critical_failures']['candidate']==1


def test_runtime_change_while_running_rejected(experiment, monkeypatch, tmp_path):
    make,suite,baseline,candidate,cp=experiment
    p=tmp_path/'changed';ev.start(baseline,cp,p,'model',{},1,'baseline')
    monkeypatch.setattr(ev,'runtime_hash',lambda:'new-backend')
    with pytest.raises(ValueError,match='changed during run'):ev.seal(p)


def test_comparison_rejects_different_settings(experiment):
    make,suite,*_=experiment
    p=make();q=make('candidate')
    run=ev.read(q/'run.json');run['settings']['reasoning']='different'
    del run['seal_sha256'];run['seal_sha256']=ev.fingerprint(run);ev.write(q/'run.json',run)
    review=ev.read(q/'review.json');review['run_seal_sha256']=run['seal_sha256'];ev.write(q/'review.json',review)
    with pytest.raises(ValueError,match='settings differ'):ev.compare([p,q],suite)


def test_routing_contract():
    # Legitimate future improvements may rewrite historical paragraphs. The
    # initial migration is audited once in its frozen release report instead.
    result=ev.lint()
    assert result['passed'],result['problems']
    assert result['regression_cases']>=10 and not result['behaviour_measured']


def test_bridge_change_is_not_instruction_only(experiment):
    make,suite,baseline,candidate,cp=experiment
    p=make();q=make('candidate')
    r=ev.read(q/'run.json');r['tooling_sha256']='changed-tooling'
    del r['seal_sha256'];r['seal_sha256']=ev.fingerprint(r);ev.write(q/'run.json',r)
    review=ev.read(q/'review.json');review['run_seal_sha256']=r['seal_sha256'];ev.write(q/'review.json',review)
    with pytest.raises(ValueError,match='tooling'):ev.compare([p,q],suite)
