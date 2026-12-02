"""Source-explicit A13 operating fractions; no demand/runtime inference."""
from fractions import Fraction

import numpy as np
import pytest
from pydantic import ValidationError

from backend.penb_auxiliary import Auxiliary, evaluate

BASIS=dict(title='Independent authored mean-power/time A13 operands',edition='2026-10-26',
    sha256='a'*64,locator='15W operatingmean; explicit1,.5,1h; not nameplate-to-mean conversion')


def auxiliary(fraction, operation='continuous', **changes):
    values=dict(source_basis=BASIS,pump_rated_power_w=10.,pump_power_basis='control_adjusted_average',
        pump_control_factor=.83,regulation_power_w=2.,other_power_w=3.,
        operating_fraction=fraction,operation=operation)
    values.update(changes)
    return Auxiliary.model_validate(values)


def test_explicit_A13_time_preserves_operation_without_heat_and_partial_hour():
    values,audit=evaluate(auxiliary([1.,.5,1.]),[0.,1.,2.])
    expected=[Fraction(15)*t/1000 for t in [Fraction(1),Fraction(1,2),Fraction(1)]]
    assert values.tolist()==pytest.approx(list(map(float,expected)),abs=1e-15)
    assert values.sum()==pytest.approx(.0375)
    assert audit['operating_hours']==2.5
    assert audit['declared_temporal_input_kind']=='hourly_operating_fractions'
    old,old_audit=evaluate(auxiliary(1.,operation='when_service_demand'),[0.,1.,2.])
    assert old.sum()==pytest.approx(.0300) and old_audit['operating_hours']==2


def test_demand_operation_still_masks_the_explicit_fraction():
    values,audit=evaluate(auxiliary([1.,.5,1.],operation='when_service_demand'),[0.,1.,2.])
    assert values.tolist()==pytest.approx([0.,.0075,.015])
    assert audit['operating_hours']==1.5


@pytest.mark.parametrize('reference',[False,True])
@pytest.mark.parametrize('operation',['continuous','when_service_demand'])
@pytest.mark.parametrize('fraction',[0.,.37,1.])
def test_scalar_arithmetic_and_audit_operating_hours_are_legacy_exact(reference,operation,fraction):
    config=auxiliary(fraction,operation)
    demand=np.array([0.,1.,2.,0.,3.])
    mask=np.ones(len(demand)) if operation=='continuous' else (demand>1e-9).astype(float)
    factor=(.54 if reference else config.pump_control_factor)/config.pump_control_factor
    power=config.pump_rated_power_w*factor+config.regulation_power_w+config.other_power_w
    before=mask*fraction*power/1000
    actual,audit=evaluate(config,demand,reference=reference)
    assert np.array_equal(actual,before)
    assert audit['operating_hours']==float(mask.sum()*fraction)
    assert 'declared_temporal_input_kind' not in audit


def test_reference_mean_basis_is_applied_once_and_each_call_uses_its_own_demand_mask():
    config=auxiliary([1.,.5,1.],operation='when_service_demand',pump_rated_power_w=8.3)
    actual,a=evaluate(config,[0.,1.,0.])
    reference,r=evaluate(config,[1.,0.,1.],reference=True)
    assert actual.tolist()==pytest.approx([0.,.00665,0.])
    assert reference.tolist()==pytest.approx([.0104,0.,.0104])
    assert a['operating_hours']==.5 and r['operating_hours']==2
    assert r['unregulated_equivalent_power_w']==pytest.approx(10.)
    # This verifies declared mean/type arithmetic, not a new rated-power derivation.
    assert r['annual_electricity_kwh']==pytest.approx(.0208)


@pytest.mark.parametrize('fraction',[[1.,1.],[1.,1.,1.,1.]])
def test_hourly_fraction_length_matches_current_service(fraction):
    with pytest.raises(ValueError,match='délce'):
        evaluate(auxiliary(fraction),[0.,1.,2.])


@pytest.mark.parametrize('fraction',[[float('nan')],[float('inf')],[-.01],[1.01],
    [True],['.5'],[[.5]],(.5,),[],True,'0.5',None])
def test_invalid_fraction_values_and_wrong_types_are_rejected(fraction):
    with pytest.raises(ValidationError): auxiliary(fraction)


def test_evaluator_rechecks_a_fraction_changed_without_pydantic_validation():
    config=auxiliary(1.).model_copy(update=dict(operating_fraction=[1.,float('nan'),1.]))
    with pytest.raises(ValueError,match='konečná'):evaluate(config,[0.,1.,2.])


def test_hourly_fraction_series_is_bounded_by_one_nonleap_year():
    with pytest.raises(ValidationError):auxiliary([.5]*8761)
    assert len(auxiliary([.5]*8760).operating_fraction)==8760


@pytest.mark.parametrize('operation',['continuous','when_service_demand'])
def test_systems_binding_uses_hourly_A13_and_independent_actual_reference_demands(operation):
    from copy import deepcopy
    from backend import penb_systems
    from backend.penb_assessment_models import Generator
    from test_penb_assessment import service_fixture

    cfg,services,actual_thermal=service_fixture()
    fractions=[1.,.5,1.]+[0.]*8757
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=1.03,
        distribution_efficiency=.92,emission_efficiency=.88,auxiliary_active_w=0,
        auxiliary_input=auxiliary(fractions,operation,pump_rated_power_w=8.3))
    for row in actual_thermal['hourly']:row['zones']['z']['power_w']=0.
    actual_thermal['hourly'][1]['zones']['z']['power_w']=1000.
    reference_thermal=deepcopy(actual_thermal)
    reference_thermal['hourly'][0]['zones']['z']['power_w']=1000.
    reference_thermal['hourly'][1]['zones']['z']['power_w']=0.
    reference_thermal['hourly'][2]['zones']['z']['power_w']=2000.

    # Independent A13: actual documented mean8.3W plus2W+3W; the reference
    # normalizes8.3/.83 once and applies.54 once. No thermal solver is run.
    for reference,thermal,power,mask in [
        (False,actual_thermal,Fraction(133,10),[0,1,0]),
        (True,reference_thermal,Fraction(104,10),[1,0,1]),
    ]:
        active=[1,1,1] if operation=='continuous' else mask
        times=[Fraction(1),Fraction(1,2),Fraction(1)]
        expected=[power*time*enabled/1000 for time,enabled in zip(times,active)]
        result=penb_systems.calculate(thermal,services,cfg,reference=reference)
        values=np.array([row['grid_regulated_kwh'] for row in result['hourly']])
        assert values.shape==(8760,)
        assert values[:3].tolist()==pytest.approx(list(map(float,expected)),abs=1e-15)
        assert np.count_nonzero(values[3:])==0
        annual=float(sum(expected))
        assert values.sum()==pytest.approx(annual,abs=1e-15)
        assert result['auxiliary_by_end_use_kwh']['heating']==pytest.approx(annual,abs=1e-15)
        assert result['carrier_end_uses_kwh']['electricity']['heating']==pytest.approx(annual,abs=1e-15)
        audit=result['auxiliary_input_audit']['heating']
        assert audit['operating_hours']==float(sum(t*a for t,a in zip(times,active)))
        assert audit['declared_temporal_input_kind']=='hourly_operating_fractions'
        assert audit['unregulated_equivalent_power_w']==pytest.approx(10.)
        if operation=='continuous':
            assert values[0 if not reference else 1]>0  # Explicit operation at zeroQH.
