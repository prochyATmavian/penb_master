"""Working-route E integration against a heated/passive-room steady circuit."""
from copy import deepcopy

import pytest

from backend import epb_building as thermal
from backend import penb_assessment_calc as working
from backend import penb_gain_attribution as gains
from backend import penb_section_e_acceptance as acceptance
from test_penb_assessment import service_fixture
from test_penb_section_e_independent import BASIS, reduced_case, source_services


def test_working_annual_E_keeps_passive_room_loss_and_fresh_source_replay():
    raw = reduced_case([30.]*8760).model_dump(mode='json')
    passive = deepcopy(raw['zones'][0])
    passive.update(id='Z2', unconditioned=True, heating_capacity_w=0.)
    passive['surfaces'][0]['id'] = 'passive-face'
    for hour in passive['hours']:
        hour.update(internal_gains_w=0., heating_enabled=False)
    raw['zones'].append(passive)
    raw['air_links'] = [dict(id='open-link',zone_a='Z1',zone_b='Z2',
        flow_m3_h=5./.34,air_capacity_wh_m3k=.34,source_basis=BASIS)]
    case = thermal.Building.model_validate(raw)
    before = case.model_dump_json()
    native = thermal.calculate(case,include_hourly=True)
    recoveries = {z.id:[0.]*8760 for z in case.zones}
    actual = dict(physical_input=case,thermal=native,applied_recoveries_kwh=recoveries)
    services = source_services([30.]*8760)
    services['zones']['Z2'] = source_services([0.]*8760)['zones']['Z1']
    saved_services = deepcopy(services)
    ledger = gains.build_source_ledger(case,case,services,recoveries)
    cfg = service_fixture()[0]
    use = next(iter(cfg.zones.values()))
    cfg.zones = {z:use.model_copy(deep=True) for z in ('Z1','Z2')}
    cfg.zones['Z1'].cooling_enabled = False
    cfg.zones['Z2'].heating_enabled = cfg.zones['Z2'].cooling_enabled = False
    cfg.include_gain_attribution = True
    report = working.heating_gain_reporting(actual,cfg,ledger,services)
    annual = report['section_E']['heating_annual_gains']

    # At equilibrium the passive room is at 5*20/(10+5) degrees.  Only
    # the heated room's exterior loss belongs to its 1752-kWh outdoor row.
    transfer = 5.*(20.-100./15.)*8.76
    assert annual['actual_heating_need_kwh'] == pytest.approx(1752.+transfer-30.*8.76,abs=1e-7)
    assert annual['without_gains_heating_need_kwh'] == pytest.approx(1752.+transfer,abs=1e-7)
    assert annual['useful_gains_kwh']['people'] == pytest.approx(30.*8.76,abs=1e-7)
    assert annual['losses_kwh']['total'] == pytest.approx(1752.,abs=1e-7)
    assert annual['loss_audit']['interzone']['net_kwh'] == pytest.approx(transfer,abs=1e-7)
    assert 'interzone_interface_reporting_not_supported' in report['section_E']['blocking_reasons']
    compiled = dict(actual=case,services=services)
    checked = acceptance.evaluate(actual,report,configuration=cfg,compiled=compiled)
    assert checked['reporting_convention_verified'],checked
    assert not checked['other_used_thermal_methods_accepted_by_this_review']
    assert not checked['can_issue']

    altered = deepcopy(report)
    losses = altered['section_E']['heating_annual_gains']['losses_kwh']
    losses['envelope'] += 50.
    losses['ventilation'] -= 50.
    checked = acceptance.evaluate(actual,altered,configuration=cfg,compiled=compiled)
    assert not checked['reporting_convention_verified']
    assert case.model_dump_json() == before and services == saved_services
