import pytest
from fastapi.testclient import TestClient
from backend import penb_moisture as m
from backend.app import app

BASIS=dict(title='Synthetic analytical hourly moisture case',edition='test',sha256='0'*64,locator='Independent dry-air and water conservation')


def case(**changes):
    hour=dict(air_temperature_c=20,minimum_relative_humidity_percent=0,maximum_relative_humidity_percent=100,
        internal_moisture_kg_h=.1,material_absorption_kg_h=0,
        supplies=[dict(id='outdoor',dry_air_mass_flow_kg_h=60,humidity_ratio_kg_kg=.004)])
    return m.Request.model_validate({**dict(method='ISO52016-1:2017-6.5.14-one-zone-moisture',
        scope='untreated_air_balanced_dry_mass_no_surface_condensation',source_basis=BASIS,
        air_volume_m3=100,initial_humidity_ratio_kg_kg=.006,control='free_floating',hours=[hour]),**changes})


def test_no_control_matches_closed_form_discrete_mass_balance_for_every_hour():
    c=case();c.hours=c.hours*1000
    r=m.calculate(c)
    # Backward-Euler recurrence, solved independently as a geometric series.
    steady=.004+.1/60
    ratio=120.4/(120.4+60)
    for n,h in enumerate(r['hourly'],1):
        assert h['humidity_ratio_kg_kg']==pytest.approx(steady+(.006-steady)*ratio**n,abs=2e-17)
    t=r['annual_or_period_totals']
    assert t['storage_change_kg']==pytest.approx(t['net_supply_moisture_kg']+100,abs=1e-11)
    assert r['maximum_moisture_balance_error_kg']<1e-12
    assert t['ideal_added_moisture_kg']==t['ideal_removed_moisture_kg']==0


@pytest.mark.parametrize('humidify',[True,False])
def test_ideal_humidity_control_has_one_latent_need_and_correct_kg_to_kwh(humidify):
    c=case(control='ideal_room_humidity')
    h=c.hours[0];h.air_temperature_c=0
    # At 0C, psat=611.2Pa; no exponent from the implementation is needed.
    setpoint=.622*(.5*611.2)/(101325-.5*611.2)
    h.minimum_relative_humidity_percent=h.maximum_relative_humidity_percent=50
    c.initial_humidity_ratio_kg_kg=setpoint
    h.internal_moisture_kg_h=0
    h.supplies[0].humidity_ratio_kg_kg=setpoint+(-.001 if humidify else .001)
    r=m.calculate(c);row=r['hourly'][0]
    assert row['humidity_ratio_kg_kg']==pytest.approx(setpoint)
    assert row['relative_humidity_percent']==pytest.approx(50)
    use='humidification' if humidify else 'dehumidification'
    opposite='dehumidification' if humidify else 'humidification'
    assert row[use+'_need_kwh']==pytest.approx(.06*2466000/3.6e6)
    assert row[opposite+'_need_kwh']==0
    assert not r['delivered_system_energy_calculated']


def test_material_buffer_and_supersaturation_are_not_silently_clipped():
    c=case();c.hours[0].supplies=[];c.hours[0].internal_moisture_kg_h=0;c.hours[0].material_absorption_kg_h=.02
    r=m.calculate(c)
    assert r['final_humidity_ratio_kg_kg']==pytest.approx(.006-.02/120.4)
    c.hours[0].air_temperature_c=-10
    r=m.calculate(c)
    assert r['hourly'][0]['relative_humidity_percent']>100
    assert r['supersaturated_hours_without_condensation_model']==1
    assert r['hourly'][0]['dehumidification_need_kwh']>0
    assert r['hourly'][0]['ideal_dehumidification_kwh']==0
    c.hours[0].material_absorption_kg_h=100
    with pytest.raises(ValueError,match='zápornému'):m.calculate(c)


def test_repeated_december_warmup_is_excluded_and_output_can_be_bounded():
    c=case();c.warmup_hours=744;c.hours=c.hours*9504
    c=m.Request.model_validate(c.model_dump(mode='json'))
    r=m.calculate(c,include_hourly=False)
    assert r['hours_calculated']==8760 and r['hourly'] is None
    assert r['annual_or_period_totals']['internal_moisture_kg']==pytest.approx(876)


@pytest.mark.parametrize('change',[
    dict(hours=[]),dict(air_volume_m3=0),dict(warmup_hours=744),dict(atmospheric_pressure_pa=90000),
    dict(evaporation_heat_j_kg=2500000),dict(reference_dry_air_density_kg_m3=1.1)])
def test_incomplete_series_or_undocumented_constant_overrides_are_rejected(change):
    with pytest.raises(ValueError):case(**change)


def test_local_api_exposes_need_as_a_component_not_plant_consumption():
    client=TestClient(app,base_url='http://127.0.0.1')
    r=client.post('/api/penb/moisture',json=case().model_dump(mode='json'))
    assert r.status_code==200,r.text
    assert r.json()['hours_calculated']==1
    assert not r.json()['can_issue'] and not r.json()['delivered_system_energy_calculated']
