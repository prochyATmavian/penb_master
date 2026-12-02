"""Current statutory carrier vocabulary and independently authored balances.

No inferred equipment efficiency or district/technology-source eligibility.
The physical one-hour source books and annual service-only ledgers exercise
input -> source -> carrier -> primary weighting, not a building E2E campaign.
"""
from typing import get_args
import pytest
from backend import penb_systems,penb_shared_supply,penb_equipment_metadata,penb_pipeline_district
from backend.penb_assessment_models import Generator,HeatingSource,HeatingSupply
from backend.penb_energy_carriers import InputCarrier,COMBUSTIBLE,DELIVERED_HEAT,DISTRICT
from backend.penb_normative import CZ_NREN
from test_epb_building import BASIS
from test_penb_assessment import service_fixture

# Transcribed current264/2020 Annex3, official consolidated2024-09-01 p25.
# Independent literals, deliberately not computed from the production map.
EXPECTED={'gas':1.,'electricity':2.1,'coal':1.,'lpg':1.2,'fuel_oil':1.2,
    'wood':.1,'pellets':.1,'district_renewable_over_80':.1,
    'district_efficient_other':.7,'district_other':1.3,'other':1.2,
    'waste_heat_onsite':0.,'waste_heat_offsite':.1}


def dedicated(carrier):
    fuel=carrier in COMBUSTIBLE
    return dict(id='actual-source',source_basis=BASIS,dedicated_to_heating=True,
        kind='boiler'if fuel else'district',carrier=carrier,performance=.8,
        performance_basis='net_calorific_value'if fuel else'delivered_heat_ratio',
        available_power_kw=10.,auxiliary_active_w=0.,auxiliary_operation='continuous_modulation_when_supplying')


def test_input_vocabulary_covers_every_purchased_Annex3_category_without_free_producer_ports():
    assert set(get_args(InputCarrier))==set(EXPECTED)
    for k,v in EXPECTED.items():assert CZ_NREN[k]==v
    for internal in ['ambient','onsite_solar']:
        with pytest.raises(ValueError):Generator(kind='district',carrier=internal,performance=1.)


@pytest.mark.parametrize('carrier',sorted(COMBUSTIBLE|DELIVERED_HEAT))
def test_dedicated_source_and_aggregate_source_retain_actual_carrier_and_factor(carrier):
    cfg,services,thermal=service_fixture();src=dedicated(carrier)
    cfg.heating=Generator(kind=src['kind'],carrier=carrier,performance=.8,
        distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.)
    plain=penb_systems.calculate(thermal,services,cfg)
    cfg.heating.performance=1.
    cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[src])
    split=penb_systems.calculate(thermal,services,cfg)
    for result in [plain,split]:
        assert result['carriers'][carrier]==pytest.approx(8760/.8)
        assert all(abs(v)<1e-9 for k,v in result['carriers'].items()if k!=carrier)
        assert result['annual_nonrenewable_primary_kwh']==pytest.approx(8760/.8*EXPECTED[carrier])
        assert result['annual_delivered_kwh']==pytest.approx(8760/.8)
        assert result['zones']['z']['heating_generator_input_kwh']==pytest.approx(8760/.8)
        assert result['maximum_carrier_use_balance_error_kwh']<1e-9
    meta=penb_equipment_metadata.GeneratorMetadata(branch='heating_supply',source_id=src['id'],
        kind=src['kind'],carrier=carrier,nominal_output_kw=10.,source_basis=BASIS)
    assert meta.carrier==carrier
    assert penb_pipeline_district._district_heating(cfg)==(carrier in DISTRICT)


@pytest.mark.parametrize('carrier',sorted(COMBUSTIBLE|DELIVERED_HEAT))
def test_two_services_share_one_clock_and_keep_the_current_carrier(carrier):
    src=dedicated(carrier);src.pop('dedicated_to_heating');src.pop('performance');src.pop('available_power_kw');src.pop('auxiliary_operation')
    src.update(heating_performance=.8,dhw_performance=.5,heating_available_kw=8.,
        dhw_available_kw=4.,available_hours=1.,auxiliary_standby_w=0.,standby_heating_fraction=.5)
    cfg=penb_shared_supply.Supply(method='declared_performance_shared_time_budget',source_basis=BASIS,
        service_priority='dhw_first',sources=[src])
    out=penb_shared_supply.evaluate([4.],[2.],cfg)
    assert out['heating']['carriers'][carrier]==pytest.approx([5.])
    assert out['dhw']['carriers'][carrier]==pytest.approx([4.])
    assert out['audit']['sources'][0]['maximum_hourly_runtime']==1.
    with pytest.raises(ValueError,match='nemohou současně'):
        penb_shared_supply.evaluate([8.],[4.],cfg)


@pytest.mark.parametrize('carrier,kind',[('coal','district'),('lpg','heat_pump'),
    ('fuel_oil','resistance'),('district_renewable_over_80','boiler'),('waste_heat_onsite','boiler')])
def test_additional_carrier_cannot_masquerade_as_an_incompatible_source(carrier,kind):
    with pytest.raises(ValueError):Generator(kind=kind,carrier=carrier,performance=1.)
    raw=dedicated(carrier);raw['kind']=kind
    with pytest.raises(ValueError):HeatingSource.model_validate(raw)
