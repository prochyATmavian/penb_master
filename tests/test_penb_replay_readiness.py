"""No PDE: constrain semantic comparison to two unordered declarations."""
from copy import deepcopy
import pytest
from scripts.penb_replay_readiness import compare_readiness


def strict_tree(left, right, path):
    if left != right:
        raise ValueError('Different unchanged value: '+path)


def sample():
    a=dict(id='local',scope='engine',reason='A',detail={'exact':1})
    b=dict(id='cold',scope='engine',reason='B',detail={'exact':2})
    return dict(blockers=[a,b,a],method_review=dict(blockers=[b,a],hours=[1.,2.]),
        hourly=[dict(q=1.),dict(q=2.)],accepted=False)


def test_only_two_complete_declarative_lists_can_reorder_without_mutating_inputs():
    original=sample();saved=deepcopy(original);current=deepcopy(original)
    current['blockers'].reverse();current['method_review']['blockers'].reverse()
    current['blockers']=[current['blockers'][0],current['blockers'][2],current['blockers'][1]]
    receipt=compare_readiness(saved,current,strict_tree)
    assert len(receipt['blocker_order_differences'])==2
    assert saved==original
    assert current!=original


@pytest.mark.parametrize('change',[
    lambda r:r['blockers'].pop(),
    lambda r:r['blockers'][0].update(reason='different'),
    lambda r:r['blockers'][0]['detail'].update(exact=9),
    lambda r:r['hourly'].reverse(),
    lambda r:r['method_review']['hours'].reverse(),
    lambda r:r.update(accepted=True),
])
def test_record_duplicate_numeric_order_and_other_fields_cannot_be_waived(change):
    saved=sample();current=deepcopy(saved);change(current)
    with pytest.raises(ValueError):compare_readiness(saved,current,strict_tree)
