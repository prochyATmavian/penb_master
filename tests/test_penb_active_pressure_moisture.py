"""Independent two-leak mass oracle -> current room water recurrence.

EN pressure donor densities and ISO room-water density have different
declared boundaries. Native incoming MASS, not outdoor volume, is conserved.
"""
from copy import deepcopy
import hashlib,math
import pytest
from backend import epb_building as b,penb_active_ahu_annual as a,penb_active_moisture_network as water
from test_penb_active_ahu_annual import native,profile,basis


def case(altitude=0.):
    physical,s=native();raw=physical.model_dump(mode='json')
    density=None if altitude==0 else dict(method='EN16798-7:2017-table-11-altitude',altitude_m=altitude,
        source_basis=basis('source-site-density'),same_reference_density_for_known_flows_confirmed=True)
    raw['zones'][0]['pressure_infiltration']=dict(envelope=dict(method='EN16798-7:2017-explicit-envelope-leaks',
        source_basis=basis('measured-n50-and-two-sourced-leak-paths'),n50_air_changes_h=2.,air_volume_m3=100.,
        exponent=.667,altitude_density=density,paths=[dict(id='wind',fraction=.5,height_m=1.,wind_pressure_coefficient=.5),
        dict(id='lee',fraction=.5,height_m=1.,wind_pressure_coefficient=-.5)],other_pressure_dependent_paths_absent_confirmed=True),
        wind_speed_multiplier=1.,wind_basis=basis('actual-site-wind'),balanced_background_flows_only_confirmed=True)
    for h in raw['zones'][0]['hours']:h['wind_speed_m_s']=3.
    physical=b.Building.model_validate(raw);p=profile(physical,s,site_altitude_m=altitude)
    raw=p.model_dump(mode='json');raw['zones'][0]['internal_water_kg_h']=[.1204,0.]*4380
    raw['moisture_network']=dict(method=water.METHOD,source_basis=basis('same-source-native-pressure-water'),
        adjacent_water_boundary='previous_hour_actual_donor_water_content',passive_zones=[],
        pressure_flow='current_native_EN16798_7_infiltration_mass_over_ISO_water_density')
    return physical,a.AnnualAHU.model_validate(raw),s


@pytest.mark.parametrize('altitude',[0.,2000.])
def test_every_pressure_and_water_hour_preserves_the_independent_incoming_mass(altitude):
    physical,p,s=case(altitude);t=b.calculate(physical,include_hourly=True)
    result=a.calculate(p,case=physical,thermal=t,services=s,role='actual')
    rho_ref=1.204*(1-.00651*altitude/293.)**4.255
    re=rho_ref*293.15/283.15;ri=rho_ref
    delta=.5*re*3.**2;ratio=(ri/re)**(1/.667)
    mass=(2.*100./50.**.667/2.)*re*(delta*ratio/(1+ratio))**.667
    rho_water=1.204*(1-.00651*altitude/288.)**4.255
    equivalent=mass/rho_water
    pressure=result['moisture_network_audit']['pressure_airflow']['Z1']
    assert pressure['current_achieved_temperature_used']and not pressure['sensible_flow_added_twice']
    for row in pressure['hourly']:
        assert row['infiltration_mass_kg_h']==pytest.approx(mass,abs=1e-9)
        assert row['exfiltration_mass_kg_h']==pytest.approx(mass,abs=1e-9)
        assert row['water_equivalent_volume_m3_h']==pytest.approx(equivalent,abs=1e-9)
        assert row['water_equivalent_volume_m3_h']!=pytest.approx(row['outdoor_volume_m3_h'],abs=1e-5)
        assert row['separately_owned_native_sensible_Hve_w_k']==pytest.approx(mass*.279,abs=1e-9)
    sat=611.2*math.exp(17.62*10/(243.12+10))*.5;xe=.622*sat/(101325-sat)
    previous=.004;rows=result['zones']['Z1']['hourly']
    for n in range(9504):
        k=(n-744)%8760;production=.1204 if k%2==0 else 0.
        previous=(100*previous+(110+equivalent)*xe+production/rho_water)/(210+equivalent)
        if n>=744:assert rows[k]['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(previous,abs=1e-12)
    raw=physical.model_dump(mode='json');raw['zones'][0]['active_ahu_supply']=result['bound_supply_by_zone']['Z1'].model_dump(mode='json')
    attached=b.Building.model_validate(raw)
    assert attached.zones[0].hours[744].airflow_m3_h==110.  # pressure remains a separate native source
    assert result['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-12
    assert not result['can_issue']


@pytest.mark.parametrize('bad',['missing_conversion','wrong_volume','wrong_altitude','no_pressure_source'])
def test_pressure_water_cannot_silently_use_an_unrelated_reference_volume(bad):
    physical,p,s=case();raw=p.model_dump(mode='json')
    if bad=='missing_conversion':raw['moisture_network'].pop('pressure_flow')
    elif bad=='wrong_volume':raw['zones'][0]['air_volume_m3']=101.
    elif bad=='wrong_altitude':raw['zones'][0]['site_altitude_m']=100.
    else:
        actual=physical.model_dump(mode='json');actual['zones'][0]['pressure_infiltration']=None
        physical=b.Building.model_validate(actual)
    with pytest.raises(ValueError):water.validate(a.AnnualAHU.model_validate(raw),physical,s)
