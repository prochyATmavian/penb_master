"""Seasonal operating factors cannot duplicate a common device's clock."""
import pytest
from backend import penb_shared_supply as shared
from test_penb_shared_supply import source
from test_penb_heat_pump_seasonal_integration import seasonal, BASIS


def configuration():
    row=source()
    row.update(heating_performance=1,dhw_performance=1,
        performance_basis='seasonal_operating_factor',seasonal_heat_pump=seasonal(4.,2.))
    return shared.Supply(method='declared_performance_shared_time_budget',source_basis=BASIS,
        service_priority='dhw_first',sources=[row])


def test_distinct_service_factors_share_one_clock_and_external_auxiliary():
    result=shared.evaluate([4.,0.],[2.,0.],configuration())
    assert result['heating']['generator_input']==pytest.approx([1,0])
    assert result['dhw']['generator_input']==pytest.approx([1,0])
    assert result['heating']['ambient']==pytest.approx([3,0])
    assert result['dhw']['ambient']==pytest.approx([1,0])
    assert result['heating']['auxiliary']+result['dhw']['auxiliary']==pytest.approx([.1,.01])
    assert result['audit']['sources'][0]['maximum_hourly_runtime']==1
    assert result['heating']['sources'][0]['equipment_calculation']['seasonal_operating_factor']==4
    with pytest.raises(ValueError,match='nemohou současně'):
        shared.evaluate([8.],[4.],configuration())


def test_missing_service_factor_and_second_cop_are_not_ignored():
    row=configuration().model_dump()
    row['sources'][0]['seasonal_heat_pump']['dhw']=None
    with pytest.raises(ValueError,match='každé dostupné služby'):
        shared.Supply.model_validate(row)
    row=configuration().model_dump()
    row['sources'][0]['heating_performance']=4
    with pytest.raises(ValueError,match='nahrazuje souhrnné COP'):
        shared.Supply.model_validate(row)
