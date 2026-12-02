"""Independent condenser/header and carrier witnesses for same-hour reuse."""
from copy import deepcopy
from fractions import Fraction as F

import pytest

from backend import penb_cooling_heat_reuse as reuse
from backend import penb_pipeline_services as service
from backend import penb_pipeline_technologies as cooling
from backend.penb_assessment_models import Generator, HotWater
from backend.penb_assessment_calc import classification
from test_penb_pipeline_technologies import basis
from test_penb_pipeline_services import selected_chain


def design(**change):
    raw=dict(method=reuse.METHOD,source_system_id='cooling-source',
        source_basis=basis('heat-reuse-rules'),applicability_basis=basis('documented-DHW-heat-exchanger'),
        recipient='building_DHW_header',
        boundary='same_hour_no_reuse_storage_or_compressor_operating_point_change',
        available_fraction=.5,utilization_efficiency=.8,
        auxiliary_boundary='additional_reuse_electricity_excludes_compressor_and_existing_controls',
        auxiliary_electricity_kwh=[0.]*8760,transfer_losses_boundary='outside_conditioned_zones')
    raw.update(change)
    return raw


@pytest.mark.parametrize('rejected,need,fraction,eta,expected',[
    (10.,2.,.5,.8,(2.,.5,7.5,0.)),
    (10.,9.,.5,.8,(4.,1.,5.,5.)),
    (0.,9.,.5,.8,(0.,0.,0.,9.)),
    (10.,0.,.5,.8,(0.,0.,10.,0.)),
    (10.,9.,0.,.8,(0.,0.,10.,9.)),
    (10.,9.,.5,0.,(0.,0.,10.,9.)),
])
def test_same_hour_condenser_and_header_books(rejected,need,fraction,eta,expected):
    result=reuse.interval(design(available_fraction=fraction,utilization_efficiency=eta),
        hour=0,rejected_kwh=rejected,dhw_header_need_kwh=need)
    assert tuple(result[k] for k in ('useful_DHW_heat_kwh','transfer_loss_kwh',
        'unused_rejected_heat_kwh','remaining_DHW_header_need_kwh')) == pytest.approx(expected)
    assert abs(result['physical_heat_balance_residual_kwh']) < 1e-12


@pytest.mark.parametrize('operand',[True,-1.,float('nan'),float('inf')])
def test_invalid_heat_is_not_turned_into_a_credit(operand):
    with pytest.raises(ValueError):
        reuse.interval(design(),hour=0,rejected_kwh=operand,dhw_header_need_kwh=1.)


def test_reuse_reduces_backup_before_carrier_weighting_without_changing_cooling(selected_chain):
    cfg,case,thermal,services,source=selected_chain
    cfg=cfg.model_copy(deep=True);services=deepcopy(services)
    cfg.hot_water=HotWater(enabled=True,hot_c=55.,cold_c=10.,storage_l=0.,pipe_length_m=0.,
        generator=Generator(kind='boiler',carrier='gas',performance=.8,
            distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.))
    needs=[1.,10.,4.]+[0.]*8757
    services['zones']['Z1']['dhw_l']=[x*3600./(4.18*45.) for x in needs]
    raw=source.model_dump(mode='json')
    raw['services_sha256']=cooling.network.digest(services)
    base=cooling.AnnualCooling.model_validate(raw)
    baseline=service.calculate(thermal,services,cfg,case=case,cooling=base)
    raw['heat_reuse']=design(available_fraction=[1.,.5]+[0.]*8758,
        auxiliary_electricity_kwh=[.01,.02]+[0.]*8758)
    selected=cooling.AnnualCooling.model_validate(raw)
    before=(selected.model_dump_json(),cfg.model_dump_json(),deepcopy(services),deepcopy(thermal))
    result=service.calculate(thermal,services,cfg,case=case,cooling=selected)
    useful=[1.,float(F(8,3))]+[0.]*8758
    primary=delivered=0.
    for k,row in enumerate(result['hourly']):
        recovery=row['cooling_heat_reuse']
        assert recovery['useful_DHW_heat_kwh'] == pytest.approx(useful[k],abs=1e-12)
        assert abs(recovery['physical_heat_balance_residual_kwh']) < 1e-12
        gas=(needs[k]-useful[k])/.8
        extra=(.01,.02)[k] if k<2 else 0.
        expected_DHW=gas+useful[k]+extra
        assert row['dhw_kwh'] == pytest.approx(expected_DHW,abs=1e-10)
        assert row['cooling_kwh'] == baseline['hourly'][k]['cooling_kwh']
        expected_delivered=baseline['hourly'][k]['delivered_kwh']-needs[k]/.8+expected_DHW
        expected_primary=baseline['hourly'][k]['nonrenewable_primary_kwh']-useful[k]/.8+2.1*extra
        assert row['delivered_kwh'] == pytest.approx(expected_delivered,abs=1e-10)
        assert row['nonrenewable_primary_kwh'] == pytest.approx(expected_primary,abs=1e-10)
        delivered+=expected_delivered;primary+=expected_primary
    # Heat from the first two hours cannot satisfy the third hour's draw.
    assert result['hourly'][2]['dhw_kwh'] == pytest.approx(5.)
    assert result['carriers']['waste_heat_onsite'] == pytest.approx(float(F(11,3)))
    assert result['primary_carrier_end_uses_kwh']['waste_heat_onsite']['dhw'] == 0.
    assert result['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(float(F(85,6)))
    assert result['annual_delivered_kwh'] == pytest.approx(delivered)
    assert result['annual_nonrenewable_primary_kwh'] == pytest.approx(primary)
    assert result['cooling_heat_reuse']['maximum_heat_balance_error_kwh'] < 1e-12
    assert result['selected_annual_cooling']['hourly'] == baseline['selected_annual_cooling']['hourly']
    indicators=classification(result,dict(annual_delivered_kwh=100.,end_uses={u:10. for u in result['end_uses']},
        zones={'Z1':dict(cooling_kwh=1.)}),20.,reference_primary=200.,mean_u_actual=.3,mean_u_reference=.4)
    assert indicators['dhw']['actual'] == pytest.approx(result['end_uses']['dhw']/20.)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx(primary/20.)
    assert (selected.model_dump_json(),cfg.model_dump_json(),services,thermal) == before


@pytest.mark.parametrize('change',[{'role':'classification'},{'system_id':'other-source'}])
def test_actual_reuse_design_cannot_be_copied_to_another_source_or_reference(selected_chain,change):
    raw=selected_chain[-1].model_dump(mode='json')
    raw.update(change,heat_reuse=design())
    with pytest.raises(ValueError,match='vlastní hodnocený'):
        cooling.AnnualCooling.model_validate(raw)


def test_design_omission_does_not_change_existing_source_serialization(selected_chain):
    source=selected_chain[-1]
    assert 'heat_reuse' not in source.model_dump(mode='json')
    assert source.model_dump_json()==cooling.AnnualCooling.model_validate(source.model_dump(mode='json')).model_dump_json()


def test_disabled_reuse_preserves_all_hourly_service_and_primary_values(selected_chain):
    cfg,case,thermal,services,source=selected_chain
    cfg=cfg.model_copy(deep=True)
    cfg.hot_water=HotWater(enabled=True,storage_l=0.,pipe_length_m=0.,
        generator=Generator(kind='boiler',carrier='gas',performance=.8,
            distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.))
    baseline=service.calculate(thermal,services,cfg,case=case,cooling=source)
    raw=source.model_dump(mode='json');raw['heat_reuse']=design(available_fraction=0.)
    disabled=service.calculate(thermal,services,cfg,case=case,cooling=cooling.AnnualCooling.model_validate(raw))
    for k,row in enumerate(disabled['hourly']):
        assert {key:value for key,value in row.items() if key!='cooling_heat_reuse'} == baseline['hourly'][k]
    for key in ('end_uses','annual_delivered_kwh','annual_nonrenewable_primary_kwh','recoverable_zone_kwh'):
        assert disabled[key]==baseline[key]
    assert disabled['carriers']['waste_heat_onsite']==0.
    for carrier in baseline['carriers']:
        assert disabled['carrier_end_uses_kwh'][carrier] == baseline['carrier_end_uses_kwh'][carrier]
