import copy
import pytest
from backend import penb_lighting as lighting
from backend.penb_normative import Basis

BASIS=Basis(title='Independent synthetic hourly lighting controls',edition='current equation implementation check',sha256='b'*64,locator='Analytic powers, occupancy breakpoints and separate heat/electricity')


def parameters(**changes):
    return lighting.Parameters(source_basis=BASIS,specific_power_w_m2_lx=.032,light_source_factor=1.7,
        maintenance_factor=1,constant_illuminance_factor=1,occupancy_control_factor=1,
        occupancy_dependency='standard_piecewise',daylight_method='explicit_indoor_lux_shortfall',
        controls_standby_power_w=0,emergency_charging_power_w=0,**changes)


@pytest.mark.parametrize('absence,control,expected',[(0,1,1),(.1,.8,.9),(.2,.8,.8),(.5,1,.7),(.9,.8,.1),(1,1,0)])
def test_current_occupancy_breakpoints(absence,control,expected):
    assert lighting.occupancy_factor(absence,control,'standard_piecewise')==pytest.approx(expected)
    assert lighting.occupancy_factor(absence,control,'forced_one')==1


def test_maintenance_correction_is_not_daylight_or_heat_efficiency():
    c=lighting.Request(parameters=parameters(),floor_area_m2=90,lighting_heat_fraction=.8,
        required_lux_includes_usage_and_area_factor_confirmed=True,
        hours=[lighting.Hour(required_illuminance_lx=75,absence_factor=0,indoor_daylight_lx=v) for v in [0,25,75,100]])
    r=lighting.calculate(c)
    assert r['maintenance_power_correction']==.8
    assert [h['total_wh'] for h in r['hourly']]==pytest.approx([293.76,195.84,0,0])
    assert r['hourly'][0]['internal_heat_wh']==pytest.approx(235.008)
    lower=c.model_copy(update=dict(lighting_heat_fraction=.1))
    assert lighting.calculate(lower)['total_kwh']==r['total_kwh']
    c.parameters.maintenance_factor=.8
    assert lighting.calculate(c)['hourly'][0]['total_wh']==pytest.approx(367.2)
    assert not r['can_issue'] and not r['full_daylight_model_executed']


def test_night_bypasses_daylight_factor_and_standby_needs_schedule():
    p=parameters().model_copy(update=dict(daylight_method='declared_factors',controls_standby_power_w=2))
    h=lighting.Hour(required_illuminance_lx=75,absence_factor=0,daylight_dependency_factor=0,
        daylight_time_fraction=0,controls_standby_fraction=1)
    c=lighting.Request(parameters=p,floor_area_m2=90,lighting_heat_fraction=.8,
        required_lux_includes_usage_and_area_factor_confirmed=True,hours=[h])
    assert lighting.calculate(c)['hourly'][0]['total_wh']==pytest.approx(295.76)
    with pytest.raises(ValueError):lighting.Request.model_validate({**c.model_dump(),'hours':[{**h.model_dump(),'controls_standby_fraction':None}]})
    with pytest.raises(ValueError):lighting.Request.model_validate({**c.model_dump(),'hours':[{**h.model_dump(),'indoor_daylight_lx':20}]})


def test_project_profile_usage_area_and_heat_are_applied_once():
    profile=dict(design_occupancy_m2_unit=40,hours=[dict(occupancy_m2_person=80,illuminance_lx=150,lighting_usage=.5)]*8760)
    weather=[dict(illuminance_lx=1000)]*8760
    cfg=lighting.ProjectLighting(parameters=parameters(),daylight_basis=BASIS,
        unshaded_daylight_factor_percent=1,shading_multiplier=1,absence_method='profile_occupancy')
    r=lighting.project(cfg,profile,weather,90,.8)
    # 75lx equivalent demand, 10lx daylight, FO=.7, F_MF=.8.
    assert r['hourly'][0]['total_wh']==pytest.approx(178.2144)
    altered=copy.deepcopy(cfg);altered.shading_multiplier=.5
    assert lighting.project(altered,profile,weather,90,.8)['total_kwh']>r['total_kwh']
    with pytest.raises(ValueError):lighting.ProjectLighting.model_validate({**cfg.model_dump(),'shading_multiplier':[1,1]})


def test_project_auxiliary_calendars_preserve_OFF_lighting_and_physical_reference_watts():
    p=parameters().model_copy(update=dict(controls_standby_power_w=2.,emergency_charging_power_w=3.))
    raw=dict(parameters=p,daylight_basis=BASIS,unshaded_daylight_factor_percent=0.,shading_multiplier=1.,
        absence_method='constant',constant_absence_factor=0.)
    with pytest.raises(ValueError,match='auxiliary_calendar'):lighting.ProjectLighting(**raw)
    aux=dict(source_basis=BASIS,controls_standby_fractions=[.25]*8760,emergency_charging_fractions=[.5]*8760)
    c=lighting.ProjectLighting(**raw,auxiliary_calendar=aux)
    profile=dict(design_occupancy_m2_unit=40.,hours=[dict(occupancy_m2_person=40.,illuminance_lx=0.,lighting_usage=0.)]*8760)
    for reference in (False,True):
        out=lighting.project(c,profile,[dict(illuminance_lx=0.)]*8760,16.,.8,reference=reference)
        assert out['hourly'][0]['illumination_wh']==0.
        assert out['hourly'][0]['total_wh']==2.
        assert out['hourly'][0]['internal_heat_wh']==1.6
        assert out['total_kwh']==pytest.approx(17.52)
    aux['controls_standby_fractions'][0]=1.01
    with pytest.raises(ValueError):lighting.ProjectLighting(**raw,auxiliary_calendar=aux)


@pytest.mark.parametrize('maintenance', [.8, .9])
@pytest.mark.parametrize('reference', [False, True])
def test_reference_inherits_unprescribed_maintenance_factor_from_actual(maintenance, reference):
    # Current264/2020Annex1Table1 defines pL, FL, FC andFOC; Annex1(2)
    # inherits unlisted MF. Neither a vendor result nor an annual target is used.
    p = parameters().model_copy(update=dict(specific_power_w_m2_lx=.02,
        light_source_factor=1.2, maintenance_factor=maintenance,
        constant_illuminance_factor=.9, occupancy_control_factor=.8))
    cfg = lighting.ProjectLighting(parameters=p, daylight_basis=BASIS,
        unshaded_daylight_factor_percent=0, shading_multiplier=1,
        absence_method='constant', constant_absence_factor=0)
    profile = dict(design_occupancy_m2_unit=40,
        hours=[dict(occupancy_m2_person=40, illuminance_lx=75, lighting_usage=1)]*8760)
    result = lighting.project(cfg, profile, [dict(illuminance_lx=0)]*8760,
        80, .8, reference=reference, residential=True)
    expected = 80*(.032 if reference else .02)*75*(1.7 if reference else 1.2)*(.8/maintenance)*(1 if reference else .9)
    assert result['hourly'][0]['total_wh'] == pytest.approx(expected)
    assert result['maintenance_power_correction'] == pytest.approx(.8/maintenance)
