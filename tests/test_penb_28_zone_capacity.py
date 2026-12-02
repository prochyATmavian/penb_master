"""28-zone independent conservation case; bounded size is not legal acceptance."""
from copy import deepcopy
import pytest
from pydantic import ValidationError
from backend import epb_building as b
from backend.penb_limits import MAX_THERMAL_ZONES
from backend.penb_assessment_models import Assessment
from test_epb_building import analytic_case

def many_pairs(count=14):
    base=analytic_case().model_dump(mode='json')
    zones=[];parts=[]
    for i in range(count):
        for z in base['zones']:
            item=deepcopy(z);item['id']=f'p{i}_{z["id"]}';zones.append(item)
        item=deepcopy(base['partitions'][0]);item.update(id=f'wall_{i}',zone_a=f'p{i}_Z1',zone_b=f'p{i}_Z2');parts.append(item)
    # Equal-temperature first rooms are linked into one connected building.
    # These links have zero analytical flow and preserve the known pair result.
    links=[dict(id=f'link_{i}',zone_a=f'p{i}_Z1',zone_b=f'p{i+1}_Z1',conductance_w_k=1.,source_basis=base['source_basis']) for i in range(count-1)]
    return {**base,'zones':zones,'partitions':parts,'thermal_links':links}

@pytest.mark.parametrize('pairs',[14,19])
def test_full_year_is_sum_of_independent_analytic_pairs(pairs):
    r=b.calculate(b.Building.model_validate(many_pairs(pairs)),include_hourly=True)
    assert r['annual_heating_need_kwh']==pytest.approx(pairs*360*8.760,abs=1e-6)
    assert r['annual_cooling_need_kwh']==0
    assert len(r['hourly'])==8760
    assert all(len(h['zones'])==pairs*2 for h in r['hourly'])
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    assert r['maximum_partition_balance_error_w']<1e-7
    for h in r['hourly']:
        for i in range(pairs):
            assert h['zones'][f'p{i}_Z1']['power_w']==pytest.approx(220,abs=1e-7)
            assert h['zones'][f'p{i}_Z2']['power_w']==pytest.approx(140,abs=1e-7)

def test_api_and_physical_input_share_finite_zone_bound():
    assert MAX_THERMAL_ZONES==48
    assert Assessment.model_json_schema()['properties']['zones']['maxProperties']==MAX_THERMAL_ZONES
    assert b.Building.model_json_schema()['properties']['zones']['maxItems']==MAX_THERMAL_ZONES
    with pytest.raises(ValidationError,match='at most 48'):
        b.Building.model_validate(many_pairs(25))
