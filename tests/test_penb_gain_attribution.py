"""Counterfactual needs are tested against an independent steady circuit."""
import copy
import pytest
from backend import epb_building as thermal,penb_gain_attribution as gains
from test_epb_building import analytic_case

def test_constant_convective_gains_reduce_heating_exactly_once_in_both_rooms():
    case=analytic_case()
    for zone in case.zones:
        for hour in zone.hours:hour.internal_gains_w=50
    before=case.model_dump_json()
    result=thermal.calculate(case,include_hourly=True)
    report=gains.calculate(case,result)
    # Fixed operative controls and fully convective sources leave all states
    # identical when HVAC replaces the100W gain: exact independent reduction.
    assert report['heating_without_interior_gains_kwh']==pytest.approx(360*8.760,abs=1e-7)
    assert report['actual_heating_kwh']==pytest.approx(260*8.760,abs=1e-7)
    assert report['effective_interior_gains_kwh']==pytest.approx(100*8.760,abs=1e-7)
    assert case.model_dump_json()==before
    assert report['additional_annual_hours_calculated']==8760
    assert not report['baseline_result_used_as_counterfactual']
    assert not report['full_czech_section_E_validated'] and not report['can_issue']
    for z in report['zones']:
        assert len(z['daily'])==365 and not z['anomalous_days']
        assert z['annual']['attributed_internal_and_system_kwh']==pytest.approx(50*8.760,abs=1e-7)
        assert z['maximum_attribution_balance_error_kwh']<1e-10
        assert z['annual']['unattributed_storage_or_signed_input_kwh']==pytest.approx(0,abs=1e-10)

def test_different_case_or_incomplete_hourly_result_cannot_be_used():
    case=analytic_case();result=thermal.calculate(case,include_hourly=True)
    changed=case.model_copy(deep=True);changed.zones[0].hours[0].internal_gains_w=1
    with pytest.raises(ValueError,match='přesně stejného'):gains.calculate(changed,result)
    result=copy.deepcopy(result);result['hourly']=result['hourly'][:24]
    with pytest.raises(ValueError,match='úplný'):gains.calculate(case,result)

@pytest.mark.parametrize('irradiance',[100.,-100.])
def test_window_gains_are_removed_once_and_signed_inputs_are_not_clipped(irradiance):
    raw=analytic_case().model_dump(mode='json')
    for zone in raw['zones']:
        zone['solar_data_policy']='signed_published_reference'
        zone['surfaces']=[dict(id='window',kind='window',boundary='outdoors',area_m2=1,
            resistance_m2k_w=1,capacity_j_m2k=0,mass_class='D',solar_absorptance=0,
            window_solar_transmittance=.4,solar_plane='dummy',hci_w_m2k=2.5,
            hri_w_m2k=5.13,hce_w_m2k=20,hre_w_m2k=4.14,sky_view=.5)]
        for hour in zone['hours']:
            hour['irradiation_w_m2']['dummy']=irradiance;hour['internal_gains_w']=10
    case=thermal.Building.model_validate(raw)
    actual=thermal.calculate(case,include_hourly=True);report=gains.calculate(case,actual)
    # Both gains and heating are fully convective. With fixed controls their
    # replacement leaves every state unchanged: the exact annual difference
    # is 2*(10+1*.4*irradiance)*8760Wh, independently of the surface network.
    expected=2*(10+.4*irradiance)*8.760
    assert report['effective_interior_gains_kwh']==pytest.approx(expected,abs=1e-7)
    for z in report['zones']:
        assert z['annual']['gross_transmitted_solar_kwh']==pytest.approx(.4*irradiance*8.760,abs=1e-7)
        if irradiance>0:
            assert z['annual']['attributed_internal_and_system_kwh']==pytest.approx(10*8.760,abs=1e-7)
            assert not z['anomalous_days']
        else:
            assert len(z['anomalous_days'])==365
            assert z['annual']['attributed_internal_and_system_kwh']==0
            assert z['annual']['unattributed_storage_or_signed_input_kwh']==pytest.approx(expected/2,abs=1e-7)
    assert not report['values_clipped']
