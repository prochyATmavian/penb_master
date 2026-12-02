"""Monthly Eq8 scope/ownership, analytic oracle and adversarial source binding."""
from copy import deepcopy
from decimal import Decimal, localcontext
import math

import pytest

from backend import penb_emission_main as main, penb_emission_period_main as period
from backend import penb_assessment_calc, epb_building as m2
from test_penb_emission_feedback import fixture


def inputs():
    case, cfg, services = fixture(recovery=0.)
    cfg.heating_emission.method = main.PERIOD_METHOD
    return case, cfg, services


@pytest.fixture(scope='module')
def native():
    case, cfg, services = inputs()
    result = penb_assessment_calc.coupled_systems(case, services, cfg)
    return case, cfg, services, result


def test_monthly_analytic_original_need_and_Eq8_instead_of_hourly_Eq20(native):
    case, cfg, _, result = native
    need = 20.*100/13*8.760
    with localcontext() as ctx:
        ctx.prec = 45
        factor = 1+Decimal('1.7')/Decimal('21.7')
        required = float(Decimal(str(need))*factor)
    book = result['heating_emission_pair']; a = result['heating_emission_audit']
    assert result['thermal']['annual_heating_need_kwh'] == pytest.approx(need, abs=1e-7)
    assert a['required_emission_input_kwh'] == pytest.approx(required, abs=1e-7)
    assert a['equivalent_efficiency'] == pytest.approx(need/required, abs=1e-10)
    assert result['systems']['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(required/.8/.9, abs=1e-7)
    assert len(book['emission']['periods']) == 12
    assert book['source_receipt']['native_M2_calls'] == 1
    assert set(book['thermal_results']) == {'original'}
    assert not a['hourly_embedded_loss_prediction']
    assert a['allocation'] == period.ALLOCATION
    assert not a['can_issue'] and not a['whole_PENB_accepted']
    assert 'adjusted_M2_output_kwh' not in book['emission']['hourly'][0]
    assert 'heating_adjusted_M2_output_kwh' not in result['systems']['hourly'][0]
    for p in book['emission']['periods']:
        assert p['mean_outdoor_temperature_c'] == 0.
        assert p['increment_k'] == pytest.approx(1.7)
        assert p['demand_factor'] == pytest.approx(float(factor))


@pytest.mark.parametrize('change', ['row','month','source','native','receipt','role','allocation'])
def test_monthly_book_rejects_tampering(native, change):
    _, cfg, _, result = native
    book = deepcopy(result['heating_emission_pair'])
    if change == 'row':book['emission']['hourly'][0]['required_emission_input_kwh'] += .1
    elif change == 'month':book['emission']['periods'][0]['mean_outdoor_temperature_c'] += 1.
    elif change == 'source':book['project_binding']['configuration_emission_sha256'] = 'f'*64
    elif change == 'native':book['thermal_results']['original']['hourly'][0]['zones']['Z1']['power_w'] += 1.
    elif change == 'receipt':book['source_receipt']['native_M2_calls'] = 2
    elif change == 'role':book['project_binding']['method'] = main.METHOD
    else:book['emission']['hourly_embedded_loss_prediction'] = True
    with pytest.raises(ValueError):main.service_input(result['thermal'], cfg, book)


@pytest.mark.parametrize('change', ['pv','pump','recovery','circuit','supply','heatpump','schedule','calendar'])
def test_monthly_rejects_nonlinear_or_unsourced_aggregation_before_solver(monkeypatch, change):
    case, cfg, _ = inputs()
    if change == 'pv':cfg.pv.capacity_kwp = 1.
    elif change == 'pump':cfg.heating.auxiliary_active_w = 1.
    elif change == 'recovery':cfg.heating.recoverable_distribution_fraction = .1
    elif change == 'circuit':cfg.heating_circuits = [object()]
    elif change == 'supply':cfg.heating_supply = object()
    elif change == 'heatpump':cfg.heating.kind = 'heat_pump'
    elif change == 'schedule':case.zones[0].hours[744].heating_setpoint_c = 19.
    else:case.zones[0].hours[744].month = 2
    monkeypatch.setattr(m2, 'calculate', lambda *a, **kw:pytest.fail('Unsupported scope must reject before solving.'))
    with pytest.raises(ValueError):main.prepare_request(case, cfg)


def test_explicit_monthly_selection_never_silently_replaces_existing_hourly_method(monkeypatch):
    case, cfg, _ = inputs()
    case.zones[0].hours[744].temperature_c = 21.3
    cfg.heating_emission.method = main.METHOD
    with pytest.raises(ValueError, match='Nonzero embedded Eq20'):
        main.prepare_request(case, cfg)
    cfg.heating_emission.method = main.PERIOD_METHOD
    assert main.prepare_request(case, cfg)['method'] == main.PERIOD_METHOD


def test_no_substitute_hourly_kernel_for_monthly_allocated_heat():
    case, cfg, services = inputs()
    with pytest.raises(ValueError, match='not a physical load port'):
        main.coupled_systems(case, services, cfg, legacy_calculator=None,
            recoverable_case=None, recovery_audit=None, service_calculator=lambda *a, **k:None)
