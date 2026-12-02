"""Selected grid-only credit: exact Decimal operands and rejected boundaries."""
from copy import deepcopy
from decimal import Decimal
import sys

import pytest
from pydantic import ValidationError

from backend import penb_pv_export as export, penb_pv_accounting as physical

BASIS=dict(title='Authored export component interval operands and single-building connection',
    edition='2026-10-28',sha256='e'*64,locator='Synthetic source facts; not authenticated property documents')


def request(pv,epb,other,**changes):
    raw=dict(method=export.METHOD,assessment_role='actual',
        benefit_selection='claim_actual_grid_export_only',
        physical=dict(method=physical.METHOD,source_basis=BASIS,
            pv_net_production_kwh=pv,epb_electricity_kwh=epb,
            non_epb_electricity_kwh=other),
        evidence=dict(source_basis=BASIS,grid_connection_basis=BASIS,
            production_location='on_assessed_building',producer_allocation='only_assessed_building',
            connection='surplus_to_public_grid',
            surplus_handling='all_unconsumed_net_AC_production_exported_to_grid',
            non_epb_local_benefit='not_claimed'))
    raw.update(changes)
    return export.Request.model_validate(raw)


def test_exact_grid_only_credit_leaves_non_epb_site_consumption_unclaimed():
    r=export.calculate(request([10.],{'heating':[1.]},[2.]))
    assert r['series']['pv_epb_kwh']==[1.]
    assert r['series']['pv_non_epb_kwh']==[2.]
    assert r['series']['assessment_export_kwh']==[9.]
    assert r['series']['grid_export_kwh']==[7.]
    assert r['grid_export_benefit_kwh']==pytest.approx(float(Decimal('7')*Decimal('2.1')),
        rel=16*sys.float_info.epsilon,abs=16*sys.float_info.epsilon)
    assert r['series']['nonrenewable_primary_kwh']==pytest.approx([-14.7],
        rel=16*sys.float_info.epsilon,abs=16*sys.float_info.epsilon)
    assert r['grid_export_benefit_ledger']['onsite_non_epb_benefit_kwh']==0.
    assert not r['onsite_non_epb_optional_benefit_claimed']
    assert not r['can_issue'] and not r['whole_PENB_accepted']


def test_waiver_preserves_exact_existing_no_export_serialized_result():
    c=request([10.,0.],{'heating':[1.,1.]},[2.,0.],benefit_selection='waive_optional_grid_export_benefit')
    assert export.calculate(c)==physical.calculate(c.physical)


def test_physical_service_and_delivered_energy_are_not_rewritten_as_negative_load():
    c=request([10.,0.],{'heating':[1.,1.],'dhw':[2.,3.]},[2.,0.])
    c.physical.other_carriers_kwh={'gas':{'heating':[4.,5.]}}
    base=physical.calculate(c.physical)
    before=deepcopy(c.model_dump(mode='json'))
    r=export.calculate(c)
    assert r['gross_before_grid_export_benefit']==base
    assert r['service_grid_kwh']==base['service_grid_kwh']
    assert r['service_pv_kwh']==base['service_pv_kwh']
    assert r['series']['delivered_kwh']==base['series']['delivered_kwh']
    assert r['period_totals']['delivered_kwh']==base['period_totals']['delivered_kwh']
    assert r['gross_primary_by_end_use_kwh']['heating']==pytest.approx(11.1)
    assert r['gross_primary_by_end_use_kwh']['dhw']==pytest.approx(6.3)
    assert not r['net_primary_service_allocation_performed']
    assert c.model_dump(mode='json')==before


def test_same_annual_import_and_export_are_weighted_hourly_not_cancelled_first():
    r=export.calculate(request([0.,2.],{'heating':[1.,1.]},[0.,0.]))
    assert r['series']['grid_epb_kwh']==[1.,0.]
    assert r['series']['grid_export_kwh']==[0.,1.]
    assert r['series']['nonrenewable_primary_before_grid_export_benefit_kwh']==[2.1,0.]
    assert r['series']['nonrenewable_primary_kwh']==[2.1,-2.1]
    assert r['period_totals']['nonrenewable_primary_kwh']==0.
    assert r['period_totals']['delivered_kwh']==2.


def test_no_historical_double_delivered_cap_or_zero_floor_is_introduced():
    r=export.calculate(request([100.],{'heating':[1.]},[0.]))
    assert r['period_totals']['delivered_kwh']==1.
    assert r['grid_export_benefit_kwh']==pytest.approx(207.9)
    assert r['period_totals']['nonrenewable_primary_kwh']==pytest.approx(-207.9)
    assert r['no_historical_double_delivered_cap_applied']


def test_zero_gross_primary_valid_aggregate_has_no_invented_service_divisor():
    r=export.calculate(request([2.],{'heating':[0.]},[0.]))
    assert r['gross_primary_by_end_use_kwh']=={'heating':0.}
    assert r['period_totals']['nonrenewable_primary_kwh']==-4.2
    assert not r['net_primary_service_allocation_performed']


def test_no_physical_grid_export_means_no_optional_credit():
    r=export.calculate(request([2.],{'heating':[1.]},[5.]))
    assert r['series']['assessment_export_kwh']==[1.]
    assert r['grid_export_benefit_kwh']==0.


def test_full_year_monthly_and_annual_credit_follow_current_interval_rows():
    n=8760
    r=export.calculate(request([0.,2.,4.,0.]*2190,
        {'heating':[.5,1.,1.5,2.]*2190,'lighting':[.1]*n},[.2]*n))
    assert r['annual']==r['period_totals']
    assert len(r['monthly'])==12
    assert sum(row['grid_export_benefit_kwh'] for row in r['monthly'])==pytest.approx(r['grid_export_benefit_kwh'])
    assert r['annual']['nonrenewable_primary_kwh']==pytest.approx(sum(r['series']['nonrenewable_primary_kwh']))
    assert r['annual']['delivered_kwh']==r['gross_before_grid_export_benefit']['annual']['delivered_kwh']


@pytest.mark.parametrize('role',['reference','classification','requirement'])
def test_reference_role_cannot_inherit_actual_production_or_credit(role):
    with pytest.raises(ValidationError):
        request([1.],{'heating':[0.]},[0.],assessment_role=role)


@pytest.mark.parametrize('field,value',[
    ('production_location','offsite'),('producer_allocation','shared_campus'),
    ('connection','off_grid'),('surplus_handling','curtailed_or_unknown'),
    ('non_epb_local_benefit','claimed')])
def test_unsupported_destination_or_producer_boundary_is_not_assumed(field,value):
    raw=request([1.],{'heating':[0.]},[0.]).model_dump(mode='json')
    raw['evidence'][field]=value
    with pytest.raises(ValidationError):
        export.Request.model_validate(raw)


@pytest.mark.parametrize('key',['battery','preheater','k_exp','export_factor','approved','complete_PENB'])
def test_storage_custom_weights_and_approval_flags_are_not_accepted(key):
    raw=request([1.],{'heating':[0.]},[0.]).model_dump(mode='json')
    raw[key]=True
    with pytest.raises(ValidationError):
        export.Request.model_validate(raw)


def test_mutated_typed_series_is_revalidated_before_credit():
    c=request([1.],{'heating':[0.]},[0.])
    c.physical.pv_net_production_kwh[0]=True
    with pytest.raises(ValidationError):
        export.calculate(c)


def test_separate_auxiliary_demand_is_not_counted_a_second_time():
    with pytest.raises(ValidationError):
        request([1.],{'heating':[0.],'auxiliary':[.1]},[0.])


def test_finite_large_export_cannot_silently_overflow_its_primary_factor():
    c=request([1e308],{'heating':[0.]},[0.])
    with pytest.raises(ValueError,match='konečný'):
        export.calculate(c)


def test_unknown_source_flags_do_not_authenticate_property_facts():
    raw=request([1.],{'heating':[0.]},[0.]).model_dump(mode='json')
    raw['evidence']['verified']=True
    with pytest.raises(ValidationError):
        export.Request.model_validate(raw)


def test_source_review_states_selected_route_without_claiming_national_default():
    r=export.calculate(request([2.],{'heating':[1.]},[0.]))
    assert r['k_exp_is_selected_flow_equivalence_not_national_default']
    assert r['source_review']['factors']['PV_resource_step_A']==0.
    assert r['source_review']['factors']['substituted_grid_step_B']==2.1
    assert r['source_review']['factors']['selected_flow_k_exp']==1.
    assert r['calculation_is_not_legal_policy_acceptance']
    assert not r['building_source_authenticity_or_whole_method_acceptance']
