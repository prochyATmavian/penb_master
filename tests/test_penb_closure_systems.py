"""Shared H/TV plant versus independent purpose-specific reference pumps.

Prescribed 8760-hour loads test downstream accounting, not a thermal annual
oracle, a vendor comparison or permission to issue a PENB.
"""
from copy import deepcopy
from fractions import Fraction as F

import pytest
from pydantic import ValidationError

from backend import penb_seasonal_gas as gas, penb_systems
from backend.penb_assessment_models import Assessment
from test_penb_verification_scope import minimum


BASIS = dict(title='Synthetic shared gas plant and independent pump contract',
    edition='2026-10-26', sha256='c' * 64,
    locator='Declared synthetic operands; prescribed Q, not normative defaults')


def shared_case():
    initial, compiled = minimum.__wrapped__()
    raw = initial.model_dump(mode='json')
    raw['heating'].update(performance=1., auxiliary_active_w=0.,
        distribution_efficiency=.89, emission_efficiency=.88,
        seasonal_gas_heating=None, seasonal_heat_pump=None,
        auxiliary_input=dict(source_basis=BASIS, pump_rated_power_w=13.6,
            pump_power_basis='control_adjusted_average', pump_control_factor=.54,
            regulation_power_w=0., other_power_w=0., operating_fraction=1.,
            operation='when_service_demand'))
    raw['hot_water'].update(enabled=True, hot_c=55., cold_c=10., storage_l=100.,
        storage_loss_wh_l_day=2., pipe_length_m=5., pipe_loss_wh_m_day=50.,
        pipe_loss_operation='continuous')
    raw['hot_water']['generator'].update(kind='boiler', carrier='gas',
        performance=1., auxiliary_active_w=0., seasonal_gas_heating=None,
        seasonal_heat_pump=None,
        auxiliary_input=dict(source_basis=BASIS, pump_rated_power_w=3.,
            pump_power_basis='control_adjusted_average', pump_control_factor=.54,
            regulation_power_w=0., other_power_w=0., operating_fraction=1.,
            operation='continuous'))
    raw['shared_heating_dhw_supply'] = dict(
        method='declared_performance_shared_time_budget', source_basis=BASIS,
        service_priority='dhw_first', sources=[dict(id='one-physical-boiler',
            kind='boiler', carrier='gas', source_basis=BASIS,
            performance_basis='net_calorific_value', heating_performance=.95,
            dhw_performance=.90, heating_available_kw=15., dhw_available_kw=15.,
            available_hours=1., auxiliary_active_w=0., auxiliary_standby_w=0.,
            standby_heating_fraction=0.)])
    raw['reference_heating_evidence'] = {
        purpose: dict(method=gas.REFERENCE_METHOD, purpose=purpose,
            source_basis=BASIS, distribution_boundary='inside_system_boundary',
            distribution_boundary_basis=BASIS,
            pump_base_definition='same_documented_unregulated_equivalent_operating_mean_as_actual',
            unregulated_equivalent_operating_mean_pump_w=13.6/.54,
            pump_base_source_basis=BASIS, same_hydraulic_base_basis=BASIS,
            actual_control_factor=.54, actual_control_source_basis=BASIS,
            regulation_power_w=0., other_power_w=0.,
            regulation_and_other_source_basis=BASIS, operating_fraction=1.,
            operation='when_service_demand', operating_time_source_basis=BASIS)
        for purpose in ('classification', 'requirement')}
    cfg = Assessment.model_validate(raw)
    # Deliberately distinct per-role loads: no actual result feeds a reference.
    thermal = {role: dict(hourly=[dict(zones={'Z1': dict(power_w=q*1000)})
        for q in qs + [0.] * 8757]) for role, qs in (
        ('actual', [0., .7832, 1.5664]),
        ('classification', [.72864, 0., 1.45728]),
        ('requirement', [0., .72864, 0.]))}
    services = deepcopy(compiled['services'])
    services['zones']['Z1']['dhw_l'] = [80./24] * 8760
    return cfg, services, thermal


def test_shared_actual_H_TV_and_both_reference_roles_in_one_accounting_pass():
    cfg, services, thermal = shared_case()
    actual = penb_systems.calculate(thermal['actual'], services, cfg)
    # Useful H/(distribution*emission) is exactly 0,1,2 kWh here.
    assert actual['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(float(F(3)/F(95,100)))
    assert actual['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(.0136*2)
    useful_TV = F(80)*365*F(418,100)*45/3600
    actual_losses = F(100*2 + 5*50)*365/1000
    assert actual['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(float((useful_TV+actual_losses)/F(90,100)))
    assert actual['auxiliary_by_end_use_kwh']['dhw'] == pytest.approx(26.28)
    dispatch = actual['shared_heating_dhw_dispatch']
    assert dispatch['shared_device_time_counted_once']
    assert dispatch['sources'][0]['maximum_hourly_runtime'] < 1
    assert dispatch['maximum_allocation_error_kwh'] < 1e-12
    for purpose, fuel, hours in [('classification', 3., 2), ('requirement', 1., 1)]:
        ref = penb_systems.calculate(thermal[purpose], services, cfg,
            reference=True, reference_purpose=purpose)
        # Arithmetic on this checkout is independent of the historical
        # source receipt, which requires its original dependency bytes.
        assert ref['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(fuel)
        assert ref['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(.0136*hours)
        assert ref['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(.0136*hours)
        expected_heating = ([1.0136, 0., 2.0136] if purpose == 'classification'
                            else [0., 1.0136, 0.])
        assert [row['heating_kwh'] for row in ref['hourly']] == pytest.approx(
            expected_heating + [0.]*8757)
        assert ref['auxiliary_input_audit']['heating']['operating_hours'] == hours
        assert ref['auxiliary_input_audit']['heating']['reference'] is True
        assert ref['auxiliary_by_end_use_kwh']['dhw'] == pytest.approx(26.28)
        reference_losses = F(100*7 + 5*150)*365/1000
        assert ref['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(float((useful_TV+reference_losses)/F(88,100)))
        assert ref['shared_heating_dhw_dispatch'] is None


def test_shared_reference_does_not_bypass_pump_base_or_promote_actual_H_only_scope():
    cfg, services, thermal = shared_case()
    cfg.reference_heating_evidence['classification'].actual_control_factor = .83
    with pytest.raises(ValueError, match='aritmetikou'):
        gas.reference_input(cfg, 'classification')
    cfg.reference_heating_evidence['classification'].actual_control_factor = .54
    cfg.heating.seasonal_gas_heating = None
    result = penb_systems.calculate(thermal['actual'], services, cfg)
    with pytest.raises(ValueError, match='zdrojové podmínky'):
        gas.verify_actual(cfg, thermal['actual'], result)


def test_shared_actual_generator_efficiency_cannot_be_counted_twice():
    cfg, _, _ = shared_case()
    raw = cfg.model_dump(mode='json')
    raw['heating']['performance'] = .95
    with pytest.raises(ValidationError, match='Sdílené zdroje nahrazují'):
        Assessment.model_validate(raw)


@pytest.mark.parametrize('power_field', ['auxiliary_active_w', 'auxiliary_standby_w'])
def test_reference_H_pump_proof_cannot_discard_a_shared_source_auxiliary(power_field):
    cfg, _, _ = shared_case()
    setattr(cfg.shared_heating_dhw_supply.sources[0], power_field, 2.)
    with pytest.raises(ValueError, match='sdíleného zdroje'):
        gas.reference_input(cfg, 'classification')
