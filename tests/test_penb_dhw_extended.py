"""Final equations: dimensional cooldown and electric heat supplied once."""
import math
import pytest
from backend import penb_dhw_distribution as d
from test_penb_foreign_methods import water_distribution
from test_epb_building import BASIS


def test_decay_uses_joules_seconds_and_arithmetic_mean_required_by_equation14():
    c=water_distribution();p=c.circulation[0]
    p.off_mean_water_c=None
    p.cooldown=d.Cooldown(method='EN15316-3:2017-11-14',source_basis=BASIS,initial_water_c=60,hours_since_tap=1,
        water_volume_m3=.001,pipe_heat_capacity_j_k=1000)
    c.stubs=[];c.pump=None
    r=d.calculate(d.Hour(distribution=c,downstream_heat_kwh=1,zone_air_c={'z':20}))
    capacity=.001*990*.001163*3600000+1000
    end=20+40*math.exp(-.2*12*3600/capacity)
    mean=(60+end)/2
    assert r['pipes'][0]['cooldown']['end_temperature_c']==pytest.approx([end])
    assert r['circulation_off_loss_kwh']==pytest.approx(.2*12*(mean-20)*.5/1000)
    raw=c.model_dump(mode='json');raw['circulation'][0]['off_mean_water_c']=30
    with pytest.raises(ValueError,match='současně'):d.Distribution.model_validate(raw)


def test_trace_electricity_replaces_generator_pipe_heat_without_double_room_recovery():
    c=water_distribution();c.stubs=[];c.pump=None;p=c.circulation[0]
    p.operating_hours=1.;p.off_mean_water_c=None;p.heat_source='electric_trace'
    c=d.Distribution.model_validate(c.model_dump())
    r=d.calculate(d.Hour(distribution=c,downstream_heat_kwh=1,zone_air_c={'z':20}))
    assert r['pipe_loss_kwh']==pytest.approx(.084)
    assert r['electric_trace_kwh']==r['auxiliary_electricity_kwh']==r['auxiliary_to_water_kwh']==pytest.approx(.084)
    assert r['generator_required_kwh']==pytest.approx(1)
    assert r['recoverable_to_room_kwh']==pytest.approx(.084)
    assert r['unrecoverable_kwh']==pytest.approx(0)
    c.circulation[0].operating_hours=.5
    with pytest.raises(ValueError,match='doprovodný'):d.Distribution.model_validate(c.model_dump())
