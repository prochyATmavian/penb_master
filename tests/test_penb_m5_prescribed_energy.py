import pytest
from backend import penb_m5_prescribed_energy as p


def test_same_nonunit_actual38_quantities77_and76_match_independent_hand_units():
    r=p.recovery77(rho=1.,cp=.001,supply_m3_h=100.,actual38=.8,before_temperature_c=20.,after_temperature_c=30.,before_x=.005,after_x=.010)
    assert r['prescribed_recovery_air_volume_m3']==80.
    assert r['signed_recovered_sensible_heat_kwh']==pytest.approx(.8,abs=1e-15)
    assert r['signed_recovered_water_kg']==pytest.approx(.4,abs=1e-15)
    assert r['signed_recovered_latent_heat_kwh']==pytest.approx(.272,abs=1e-15)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(1.072,abs=1e-15)
    g=p.upstream76_or90(rho=1.,cp=.001,supply_m3_h=100.,actual38=.8,outdoor_c=10.,upstream_c=20.,equation='76')
    assert g['signed_prescribed_energy_kwh']==pytest.approx(.8,abs=1e-15)


def test_literal47_and48_have_same_effective_exhaust_and_keep_f1_case():
    assert p.frost_ratio47_48(supply_m3_h=100.,extract_m3_h=120.,minimum35=.8)==pytest.approx(.8,abs=1e-15)
    assert p.frost_ratio47_48(supply_m3_h=80.,extract_m3_h=100.,minimum35=1.)==pytest.approx(.8,abs=1e-15)
    assert 20.-20.*p.frost_ratio47_48(supply_m3_h=100.,extract_m3_h=120.,minimum35=.8)==pytest.approx(4.,abs=1e-14)


def test_no_RCA_is_not_inferred_from_a_nonunit_normative_leak_factor():
    assert p.recirculation79(installed=False,rho=1.,cp=.001,extract_m3_h=100.,actual38=1.02,extract_inlet_c=20.,outdoor_c=10.)['signed_prescribed_energy_kwh']==0.
    assert p.recirculation79(installed=True,rho=1.,cp=.001,extract_m3_h=100.,actual38=.8,extract_inlet_c=20.,outdoor_c=10.)['signed_prescribed_energy_kwh']==pytest.approx(.2,abs=1e-15)


def test_literal90_is_separate_from_actual_inlet_heat_and_never_second_purchase():
    r=p.upstream76_or90(rho=1.,cp=.001,supply_m3_h=100.,actual38=.8,outdoor_c=-10.,upstream_c=4.,equation='90a')
    assert r['signed_prescribed_energy_kwh']==pytest.approx(1.12,abs=1e-15)
    assert r['not_an_additional_generator_input']and r['physical_source_input_must_remain_separately_owned']


@pytest.mark.parametrize('qs,qe,f',[(100.,10.,.5),(100.,50.,.5),(100.,100.,0.),(1e-300,1e-300,1e-300)])
def test_invalid47_domain_does_not_become_an_ideal_frost_source(qs,qe,f):
    with pytest.raises(ValueError):p.frost_ratio47_48(supply_m3_h=qs,extract_m3_h=qe,minimum35=f)


def test_signed_summer77_and_no_flow_do_not_manufacture_energy():
    r=p.recovery77(rho=1.,cp=.001,supply_m3_h=100.,actual38=.8,before_temperature_c=30.,after_temperature_c=20.,before_x=.010,after_x=.005)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(-1.072,abs=1e-15)
    r=p.recovery77(rho=1.,cp=.001,supply_m3_h=0.,actual38=1.02,before_temperature_c=30.,after_temperature_c=20.,before_x=.010,after_x=.005)
    assert r['signed_recovered_total_heat77_kwh']==0.
