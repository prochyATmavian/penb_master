"""Independent resistor reduction, lag and literal summer limit of ztue."""
import copy
import pytest
from backend import epb_building as b,penb_unconditioned as u
from test_epb_building import analytic_case,BASIS


def buffer(**changes):
    raw=dict(id='attic',method='ISO52016-1:2017-external-unconditioned-58-59',
        source_basis=BASIS,external_conductance_w_k=[100.]*12,
        zone_conductance_w_k={'Z1':[25.]*12},temperature_limit_factor=1,
        temperature_limit_basis=BASIS,direct_gains_w=[0.]*9504,direct_gains_basis=BASIS)
    raw.update(changes)
    return u.Buffer.model_validate(raw)


def test_weighted_previous_operative_and_source_month_not_current_setpoint():
    c=buffer(zone_conductance_w_k={'Z1':[25.]*12,'Z2':[75.]*12})
    r=u.step(c,1,0,0,{'Z1':20,'Z2':16})
    assert r['temperature_c']==pytest.approx(8.5)
    assert r['distribution_factors']=={'Z1':.25,'Z2':.75}
    assert r['unlimited_algebraic_balance_error_w']<1e-10
    c.external_conductance_w_k[1]=300
    assert u.step(c,2,0,0,{'Z1':20,'Z2':16})['temperature_c']==pytest.approx(4.25)


def test_gain_limit_retains_reduction_and_does_not_invent_summer_clamp():
    c=buffer(direct_gains_w=[4000.]*9504)
    r=u.step(c,1,0,0,{'Z1':20})
    assert r['unlimited_temperature_c']==36
    assert r['temperature_c']==20
    assert r['limiting_reduction_w']==2000
    # The standard's literal min also applies with Te>Ti: no max(0,Ti-Te).
    summer=u.step(buffer(),7,0,30,{'Z1':20})
    assert summer['unlimited_temperature_c']==28
    assert summer['temperature_c']==20
    assert summer['limiting_reduction_w']==1000


def building(junction=0):
    raw=analytic_case().model_dump(mode='json');raw['zones']=raw['zones'][:1];raw['partitions']=[]
    z=raw['zones'][0]
    for h in z['hours']:h['airflow_m3_h']=0
    z['surfaces']=[dict(id='ceiling',kind='opaque',boundary='external_unconditioned',buffer_id='attic',
        area_m2=10,resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',solar_absorptance=0,
        window_solar_transmittance=0,solar_plane='dummy',hci_w_m2k=2.5,hri_w_m2k=5.13,
        hce_w_m2k=7.63,hre_w_m2k=0,sky_view=0)]
    hi=10/(2+2/7.63)+junction
    raw['external_unconditioned']=[buffer(zone_conductance_w_k={'Z1':[hi]*12},
        junction_conductance_w_k={'Z1':junction} if junction else {}).model_dump(mode='json')]
    return b.Building.model_validate(raw),hi


@pytest.mark.parametrize('junction',[0,1.2])
def test_integrated_annual_model_matches_reduced_physical_circuit(junction):
    c,hi=building(junction);r=b.calculate(c,include_hourly=True)
    tu=20*hi/(hi+100)
    gc=1/(2/10+1/(7.63*10)+1/(2.5*10))
    air_difference=(20-tu)/(1-gc/(2*2.5*10))
    expected=(gc+junction)*air_difference
    for row in r['hourly']:
        assert row['external_unconditioned']['attic']['temperature_c']==pytest.approx(tu,abs=1e-8)
        assert row['zones']['Z1']['power_w']==pytest.approx(expected,abs=1e-7)
    assert r['annual_heating_need_kwh']==pytest.approx(expected*8.760,abs=1e-7)
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    assert r['monthly_zone_balance']['maximum_hourly_balance_error_w']<1e-7
    assert sum(r['boundary_flow_audit']['annual'].values())==pytest.approx(r['annual_balance']['external_boundary_net_kwh'],abs=1e-7)
    assert not r['can_issue']


def test_missing_binding_and_duplicate_capacitive_zone_fail_closed():
    c,_=building();raw=c.model_dump(mode='json')
    raw['zones'][0]['surfaces'][0]['buffer_id']='unknown'
    with pytest.raises(ValueError,match='Povrch'):b.Building.model_validate(raw)
    raw=c.model_dump(mode='json');raw['external_unconditioned'][0]['id']='Z1'
    with pytest.raises(ValueError,match='kapacitními'):b.Building.model_validate(raw)
    with pytest.raises(ValueError,match='operativní'):u.step(buffer(),1,0,0,{})
