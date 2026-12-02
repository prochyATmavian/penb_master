"""Shared-input allocation witnesses distinct from generation or port dispatch."""
from copy import deepcopy
from fractions import Fraction
import sys

import pytest
from pydantic import ValidationError

from backend import penb_battery_book as book, penb_pv_storage as storage
from test_penb_pv_storage import battery,preheater,diagnostic,BASIS


def spec(**changes):
    raw=dict(method=book.METHOD,source_basis=BASIS,battery=battery(),
        dispatch_control_basis=BASIS,dispatch_order=book.ORDER,
        loss_allocation_basis=BASIS,
        allocation_method='source_declared_annual_AC_output_proportional_shared_input',
        loss_destination='outside_conditioned_system_no_recoverable_room_heat',export_benefit='not_claimed')
    raw.update(changes)
    return book.BatterySubsystemSpec.model_validate(raw)


def request(pv=None,loads=None,other=None,specification=None,carriers=None):
    s=specification or spec()
    p=book.physical_request(s,epb_electricity_kwh=loads or {'heating':[0.,.5]*4380},
        non_epb_electricity_kwh=other or [0.,.5]*4380,
        pv_net_production_kwh=pv or [2.,0.]*4380,other_carriers_kwh=carriers)
    return book.Request(method=book.METHOD,spec=s,physical=p)


@pytest.fixture(scope='module')
def mixed():
    c=request()
    return c,book.calculate(c)


def test_fraction_oracle_charged_resource_and_losses_include_non_epb_slot(mixed):
    _,r=mixed
    # Per2h: charge1.25, output.5 toEPB, output0 toother becauseEPB has priority.
    assert r['annual_charge_input_kwh']==float(Fraction(5,4)*4380)
    assert r['annual_terminal_battery_output_kwh']==2190.
    assert r['annual_battery_loss_kwh']==pytest.approx(3285.,rel=32*sys.float_info.epsilon)
    assert r['allocation_weights']=={'heating':1.,'non_epb':0.}
    assert r['annual_battery_input_by_slot_kwh']['heating']==5475.
    assert r['annual_battery_output_by_slot_kwh']['heating']+r['annual_battery_loss_by_slot_kwh']['heating']==pytest.approx(5475.,rel=32*sys.float_info.epsilon)
    assert r['annual']['delivered_kwh']-r['terminal_annual']['delivered_kwh']==pytest.approx(3285.,rel=32*sys.float_info.epsilon)
    assert r['non_EPB_battery_input_excluded_from_EPBindices']
    assert not r['CSN_battery_SOC_equation_claimed'] and not r['can_issue']


def test_non_epb_output_reduces_epb_common_loss_share():
    c=request(loads={'heating':[0.,.25]*4380},other=[0.,.75]*4380)
    r=book.calculate(c)
    assert r['allocation_weights']=={'heating':.5,'non_epb':.5}
    assert r['annual_battery_loss_by_slot_kwh']['heating']==pytest.approx(1642.5,rel=32*sys.float_info.epsilon)
    assert r['annual_battery_loss_by_slot_kwh']['non_epb']==pytest.approx(1642.5,rel=32*sys.float_info.epsilon)
    assert r['annual']['delivered_kwh']-r['terminal_annual']['delivered_kwh']==pytest.approx(1642.5,rel=32*sys.float_info.epsilon)


def test_shared_loss_temporal_assignment_is_not_claimed_as_current_pv_generation(mixed):
    _,r=mixed
    # Battery output at night produces an allocated service input but no PV.
    assert r['physical']['hourly'][1]['pv_net_production_kwh']==0.
    assert r['allocated_carrier_end_uses_kwh']['onsite_solar']['heating'][1]>.5
    assert r['actual_charge_input_allocated_by_annual_share_kwh']['heating'][1]==0.
    assert r['assigned_input_is_not_same_hour_PV_generation_or_actual_charge']


def test_direct_only_service_has_zero_battery_loss_weight():
    c=request(loads={'lighting':[.1,0.]*4380,'heating':[0.,.25]*4380})
    r=book.calculate(c)
    assert r['allocation_weights']['lighting']==0.
    assert sum(r['battery_loss_by_slot_kwh']['lighting'])==0.
    assert r['allocated_carrier_end_uses_kwh']['onsite_solar']['lighting']==[.1,0.]*4380


def test_other_carriers_and_primary_are_not_subtracted_or_reweighted_by_battery():
    carriers={'gas':{'dhw':[.25]*8760},'ambient':{'heating':[.5]*8760}}
    c=request(carriers=carriers)
    r=book.calculate(c)
    assert r['allocated_carrier_end_uses_kwh']['gas']==carriers['gas']
    assert r['allocated_carrier_end_uses_kwh']['ambient']==carriers['ambient']
    assert r['annual']['nonrenewable_primary_kwh']==r['terminal_annual']['nonrenewable_primary_kwh']
    assert r['export_credit_kwh']==0.
    assert not r['optional_export_benefit_applied']


def test_pure_non_epb_output_assigns_no_input_loss_to_epb():
    c=request(loads={'heating':[0.]*8760},other=[0.,1.]*4380)
    r=book.calculate(c)
    assert r['allocation_weights']=={'heating':0.,'non_epb':1.}
    assert r['annual']['delivered_kwh']==r['annual']['nonrenewable_primary_kwh']==0.
    assert r['annual_battery_loss_by_slot_kwh']['non_epb']>0.


def test_pure_epb_output_assigns_all_shared_input_and_loss_to_actual_epb_service():
    c=request(other=[0.]*8760)
    r=book.calculate(c)
    assert r['allocation_weights']=={'heating':1.,'non_epb':0.}
    assert r['annual_battery_input_by_slot_kwh']['heating']==r['annual_charge_input_kwh']


def test_zero_battery_throughput_and_loss_do_not_invent_weights():
    c=request(pv=[0.]*8760,loads={'heating':[.1]*8760},other=[.2]*8760)
    r=book.calculate(c)
    assert r['no_output_allocation']=='all_zero_no_battery_input_or_loss'
    assert all(v==0. for v in r['allocation_weights'].values())
    assert r['annual']['delivered_kwh']==pytest.approx(876.)
    assert r['annual']['nonrenewable_primary_kwh']==pytest.approx(876.*2.1)


def test_positive_standing_loss_with_no_ac_output_needs_sourced_fallback_not_fake_shares():
    s=spec(battery=battery(self_discharge_fraction_per_hour=.01))
    c=request(pv=[1.]*8760,loads={'heating':[0.]*8760},other=[0.]*8760,specification=s)
    with pytest.raises(ValueError,match='náhradní alokace'):
        book.calculate(c)


def test_nearly_lossless_converter_preserves_small_loss_without_cancellation_error():
    s=spec(battery=battery(charge_efficiency=.999999999999,discharge_efficiency=.999999999999))
    r=book.calculate(request(specification=s))
    assert 0.<r['annual_battery_loss_kwh']<1e-6
    assert r['annual_battery_loss_by_slot_kwh']['heating']>0.


def test_monthly_hourly_and_annual_books_reconcile(mixed):
    _,r=mixed
    assert len(r['monthly'])==12
    assert sum(row['delivered_kwh'] for row in r['monthly'])==pytest.approx(r['annual']['delivered_kwh'])
    assert sum(r['hourly_delivered_kwh'])==pytest.approx(r['annual']['delivered_kwh'])
    assert sum(r['hourly_nonrenewable_primary_kwh'])==pytest.approx(r['annual']['nonrenewable_primary_kwh'])
    assert sum(row['battery_loss_by_slot_kwh']['heating'] for row in r['monthly'])==pytest.approx(r['annual_battery_loss_by_slot_kwh']['heating'])


def test_source_spec_and_physical_parameters_cannot_diverge():
    c=request()
    c.physical.battery.charge_efficiency=.9
    with pytest.raises(ValidationError,match='totožné'):
        book.calculate(c)


def test_disabled_capacity_uses_old_path_instead_of_new_spec():
    with pytest.raises(ValidationError,match='Nulová kapacita'):
        spec(battery=battery(usable_capacity_kwh=0.))


def test_prescribed_opening_energy_cannot_enter_periodic_pv_only_book():
    c=request()
    raw=c.physical.model_dump(mode='json');raw.update(diagnostic(initial_battery_soc_kwh=.3))
    c.physical=storage.Request.model_validate(raw)
    with pytest.raises(ValidationError,match='periodický'):
        book.calculate(c)


def test_thermal_preheater_is_not_accepted_by_a_battery_port_book():
    c=request();c.physical.preheater=preheater(8760)
    with pytest.raises(ValidationError,match='Předehřev'):
        book.calculate(c)


@pytest.mark.parametrize('field,value',[('export_benefit','claim_grid_credit'),
    ('loss_destination','conditioned_room_recoverable'),('allocation_method','equal_fraction')])
def test_unsupported_source_convention_does_not_borrow_selected_method(field,value):
    with pytest.raises(ValidationError):spec(**{field:value})


def test_short_period_cannot_become_an_annual_allocation():
    s=spec();p=book.physical_request(s,epb_electricity_kwh={'heating':[0.,1.]},
        non_epb_electricity_kwh=[0.,0.],pv_net_production_kwh=[2.,0.])
    with pytest.raises(ValidationError,match='8760'):
        book.Request(method=book.METHOD,spec=s,physical=p)


def test_source_allocation_weights_and_approval_are_not_public_input_switches():
    raw=spec().model_dump(mode='json')
    for key in ['approved','verified','annual_allocation_weights']:
        bad=deepcopy(raw);bad[key]=True
        with pytest.raises(ValidationError):book.BatterySubsystemSpec.model_validate(bad)


def test_input_objects_and_actual_generation_are_preserved(mixed):
    c,r=mixed
    before=deepcopy(c.model_dump(mode='json'))
    again=book.calculate(c)
    assert c.model_dump(mode='json')==before
    assert again['input_sha256']==r['input_sha256']
    assert [row['pv_net_production_kwh'] for row in r['physical']['hourly']]==c.physical.pv_net_production_kwh
