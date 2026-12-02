"""Malformed independent evidence must not silently pass zip comparisons."""
import copy
import pytest
from scripts.verify_penb_peer_evidence import check_step, required_hourly_reports


def row():
    value=dict(surface_id='floor',node_temperature_c=[2.,3.,4.,5.,6.],
        conduction_towards_inside_w=[1.,2.,3.,4.])
    return dict(hour_of_year=1,surfaces=[dict(surface_id='floor',own=copy.deepcopy(value),peer=copy.deepcopy(value))])


def test_numerical_difference_is_recomputed_not_taken_from_summary_flag():
    r=row();r['surfaces'][0]['peer']['node_temperature_c'][3]+=.1
    r['surfaces'][0]['peer']['conduction_towards_inside_w'][0]+=2
    actual=check_step(r,1,{'floor':5})
    assert actual['surface_node_k']==pytest.approx(.1)
    assert actual['conduction_w']==2


@pytest.mark.parametrize('damage',['missing_node','extra_node','missing_link','missing_surface','duplicate_surface','wrong_hour','nan'])
def test_incomplete_or_misaligned_series_cannot_be_accepted(damage):
    r=row();peer=r['surfaces'][0]['peer']
    if damage=='missing_node':peer['node_temperature_c'].pop()
    elif damage=='extra_node':peer['node_temperature_c'].append(8)
    elif damage=='missing_link':peer['conduction_towards_inside_w'].pop()
    elif damage=='missing_surface':r['surfaces']=[]
    elif damage=='duplicate_surface':r['surfaces'].append(copy.deepcopy(r['surfaces'][0]))
    elif damage=='wrong_hour':r['hour_of_year']=2
    else:peer['node_temperature_c'][2]=float('nan')
    with pytest.raises(ValueError):check_step(r,1,{'floor':5})


def test_required_reports_select_both_normative_days_and_keep_missing_targets_explicit():
    hours=[dict(power_w=float(i-5000),operative_temperature_c=20.+i/8760) for i in range(8760)]
    actual=required_hourly_reports(dict(hourly=hours))
    january=actual['January_04'];july=actual['July_27']
    assert [h['hour_of_year'] for h in january['hours']]==list(range(73,97))
    assert [h['hour_of_year'] for h in july['hours']]==list(range(4969,4993))
    assert july['hours'][0]['power_w']==4968.-5000
    assert july['cooling_need_kwh']==pytest.approx(sum(range(9,33))/1000)
    assert january['printed_targets_available'] and not july['printed_targets_available']
    assert not july['normative_acceptance_established']


@pytest.mark.parametrize('damage',['truncated','nan','bool'])
def test_required_reports_reject_incomplete_or_invalid_data(damage):
    hours=[dict(power_w=0.,operative_temperature_c=20.) for i in range(8760)]
    if damage=='truncated':hours.pop()
    else:hours[4968]['power_w']=float('nan') if damage=='nan' else True
    with pytest.raises(ValueError):required_hourly_reports(dict(hourly=hours))
