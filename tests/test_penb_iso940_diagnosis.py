"""Exact diagnostic exclusions must never become solver parameters/targets."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest

PATH = Path(__file__).resolve().parents[1]/'scripts/diagnose_penb_iso940_first_divergence.py'
spec = importlib.util.spec_from_file_location('iso940_diagnosis', PATH)
diagnosis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diagnosis)


def certificates():
    def c(index, residual, bound='1'):
        return dict(id=index, lambda_exact=['1','-1'], active_hours=[6,7],
            state_annihilation_exact=True, residual_exact=residual,
            printed_power_uncertainty_bound_exact=bound)
    return dict(variants=[dict(gain_exact='0', certificates=[c(0,'0'),c(1,'10')]),
        dict(gain_exact='1', certificates=[c(0,'1'),c(1,'11')])])


def test_exact_disjoint_intervals_exclude_every_constant_gain_without_fit():
    report = certificates()
    before = deepcopy(report)
    result = diagnosis.constant_gain_intervals(report)
    assert result['all_constant_gains_excluded']
    assert [c['gain_interval_w'] for c in result['certificates']] == [[-1,1],[-11,-9]]
    assert result['production_input_proposed'] is None
    assert not result['limit_is_normative_tolerance']
    assert report == before


def test_nonempty_intersection_does_not_claim_exclusion_or_recommend_fit():
    report = certificates()
    for v in report['variants']:
        v['certificates'][1]['residual_exact'] = v['certificates'][0]['residual_exact']
    result = diagnosis.constant_gain_intervals(report)
    assert not result['all_constant_gains_excluded']
    assert result['production_input_proposed'] is None


@pytest.mark.parametrize('damage', ['lambda','hours','bound','annihilation','duplicate','gain','empty'])
def test_unmatched_operators_or_changed_publication_bounds_are_rejected(damage):
    report = certificates()
    a,b = report['variants']
    if damage == 'lambda': b['certificates'][0]['lambda_exact']=['2','-1']
    elif damage == 'hours': b['certificates'][0]['active_hours']=[7,8]
    elif damage == 'bound': b['certificates'][0]['printed_power_uncertainty_bound_exact']='2'
    elif damage == 'annihilation': b['certificates'][0]['state_annihilation_exact']=False
    elif damage == 'duplicate': a['certificates'][1]['id']=a['certificates'][0]['id']
    elif damage == 'gain': b['gain_exact']=a['gain_exact']
    elif damage == 'empty': a['certificates']=[]
    with pytest.raises(ValueError): diagnosis.constant_gain_intervals(report)


def test_real_source_bound940_identifies_first_published_hour_without_annual_call():
    report = diagnosis.build_report()
    first = report['first_published_output_difference']
    assert first['hour_ending'] == 6
    assert first['published_power_w'] == 588
    assert first['calculated_power_w'] == pytest.approx(402.53835221214956)
    assert abs(first['ledger_w']['equation_residual']) < 1e-8
    assert report['new_constant_gain_exclusion']['all_constant_gains_excluded']
    assert report['annual_solver_calls'] == 0
    assert not report['normative_acceptance']
    assert not report['first_internal_state_divergence_known']
