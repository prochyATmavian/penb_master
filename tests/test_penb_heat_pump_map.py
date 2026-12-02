"""Independent corner/affine anchors, reciprocal distinction and replay."""
import copy
import pytest
from backend import penb_heat_pump as hp
from backend.penb_heat_pump_map import FullLoadMap,Condition,interpolate
from test_penb_heat_pump import profile,BASIS


def matrix():
    return dict(source_basis=BASIS,test_basis='EN14511_full_load',source_inlet_c=[0,10],condenser_outlet_c=[30,50],
        full_load_output_kw=[[4,8],[2,6]],full_load_cop=[[2,4],[1.5,3]])


def condition(source=5,sink=40):
    return dict(source_inlet_c=source,condenser_outlet_c=sink,minimum_continuous_load_ratio=.25,
                included_auxiliary_kw=.1,powered=True)


@pytest.mark.parametrize('source,sink,power,cop',[(0,30,4,2),(10,30,8,4),(0,50,2,1.5),(10,50,6,3),
    (5,40,5,21/8),(2,35,43/10,9/4)])
def test_bilinear_points_and_interpolation_of_cop_before_division(source,sink,power,cop):
    values,audit=interpolate(FullLoadMap.model_validate(matrix()),Condition(**condition(source,sink)))
    assert values['full_load_output_kw']==pytest.approx(power)
    assert values['full_load_cop']==pytest.approx(cop)
    assert sum(audit['weights'])==pytest.approx(1)
    assert not audit['extrapolation'] and not audit['seasonal_scop_used']
    if (source,sink)==(5,40):
        assert audit['full_load_input_kw']==pytest.approx(40/21)
        assert audit['full_load_input_kw']!=pytest.approx(sum([4/2,8/4,2/1.5,6/3])/4)


def test_map_drives_existing_source_profile_and_survives_saved_json():
    raw=profile().model_dump(mode='json');raw['points']=None
    raw.update(performance_map=matrix(),operating_conditions=condition())
    p=hp.Profile.model_validate(raw)
    assert p.at(0).full_load_output_kw==5 and p.at(8759).full_load_cop==21/8
    r=hp.evaluate(p,[5,0])
    assert r['electricity_input_kwh'].tolist()==pytest.approx([40/21,.1])
    assert r['source_heat_kwh'].tolist()==pytest.approx([5-40/21,0])
    assert r['performance_interpolation']['method'].endswith('5,6,8')
    assert hp.Profile.model_validate_json(p.model_dump_json()).model_dump()==p.model_dump()
    bad=p.model_dump();bad['points']['full_load_cop']+=.1
    with pytest.raises(ValueError,match='odporují'):hp.Profile.model_validate(bad)


@pytest.mark.parametrize('mutate',[
    lambda r:r.update(source_inlet_c=[10,0]),
    lambda r:r.update(source_inlet_c=[0,0]),
    lambda r:r['full_load_cop'][0].pop(),
    lambda r:r['full_load_output_kw'].pop(),
    lambda r:r['full_load_cop'][1].__setitem__(1,1),
    lambda r:r.update(test_basis='seasonal_SCOP'),
])
def test_incomplete_or_seasonal_map_is_rejected(mutate):
    raw=matrix();mutate(raw)
    with pytest.raises(ValueError):FullLoadMap.model_validate(raw)


@pytest.mark.parametrize('source,sink',[(-.001,40),(10.001,40),(5,29.999),(5,50.001)])
def test_temperature_extrapolation_never_hides_missing_manufacturer_data(source,sink):
    with pytest.raises(ValueError,match='mimo'):interpolate(FullLoadMap.model_validate(matrix()),Condition(**condition(source,sink)))


def test_temperature_map_enters_whole_annual_carrier_and_system_ledger_once():
    from backend import penb_systems
    from backend.penb_assessment_models import HeatingSource,HeatingSupply
    from test_penb_assessment import service_fixture
    raw=profile().model_dump(mode='json');raw.update(points=None,performance_map=matrix(),operating_conditions=condition())
    source=HeatingSource(id='mapped-hp',source_basis=BASIS,dedicated_to_heating=True,kind='heat_pump',carrier='electricity',
        performance_basis='cop',available_power_kw=5,auxiliary_active_w=0,
        auxiliary_operation='heat_pump_continuous_included_auxiliary',heat_pump_profile=raw)
    cfg,services,thermal=service_fixture();cfg.heating.auxiliary_active_w=0
    cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source])
    for hour in thermal['hourly']:hour['zones']['z']['power_w']=5000
    result=penb_systems.calculate(thermal,services,cfg)
    assert result['carriers']['electricity']==pytest.approx(8760*40/21)
    assert result['carriers']['ambient']==pytest.approx(8760*(5-40/21))
    assert result['annual_delivered_kwh']==pytest.approx(8760*5)
    detail=result['heating_source_dispatch']['sources'][0]['equipment_calculation']
    assert detail['performance_interpolation']['operating_points']==1
    assert detail['included_nonadditive_auxiliary_kwh']==pytest.approx(876)
    assert not detail['complete_standard_accepted']
