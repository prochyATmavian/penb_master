"""Independent reporting/zero-denominator edge, no thermal solver or DB.

The zero-demand configuration is an authored edge case, not a real building
or a PENB reference example. Its purpose is to prevent aggregate export
arithmetic from falsely filling an undefined statutory service table.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import math

from backend import penb_project_adapter as adapter, penb_systems
from backend import penb_pv_export_project as export_project
from backend import penb_verification_scope, penb_protocol_acceptance
from backend.penb_reference_calculation import build_references
from backend.penb_assessment_calc import reference_plan
from test_penb_solar_acceptance import _context
from test_penb_pv15316_integration import selected_pv
from test_penb_pv_export_project import evidence, selected_context


@lru_cache(maxsize=1)
def zero_NRE_gross_context():
    doc,cfg,_,_=_context()
    pv=selected_pv()
    pv.azimuth_deg=cfg.pv.azimuth_deg
    pv.tilt_deg=cfg.pv.tilt_deg
    pv.grid_export_evidence=evidence()
    cfg.pv=pv
    # Explicit absent duties and pumps, never an annual result scaled to0.
    cfg.hot_water.enabled=False
    cfg.hot_water.generator.auxiliary_input=None
    cfg.heating.auxiliary_input=None
    cfg.heating.auxiliary_active_w=0.
    cfg.shared_heating_dhw_supply=None
    cfg.shared_constant_gas_evidence=None
    cfg.reference_heating_evidence=None
    cfg.document_data=None
    for zone in cfg.zones.values():
        zone.lighting_w_m2_lx=0.
        if zone.lighting_hourly is not None:
            zone.lighting_hourly.parameters.specific_power_w_m2_lx=0.
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    compiled=adapter.compile_project(doc,cfg)
    plan=reference_plan(compiled,cfg)
    refs=build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    cases={}
    for role,physical,purpose in [('actual',compiled['actual'],None),
        ('reference',refs['classification']['case'],'classification'),
        ('reference_requirement',refs['requirement']['case'],'requirement')]:
        thermal=dict(input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
            hours_calculated=8760,warmup_hours=744,
            hourly=[dict(zones={z.id:dict(power_w=0.) for z in physical.zones}) for _ in range(8760)])
        systems=penb_systems.calculate(thermal,compiled['services'],cfg,
            reference=purpose is not None,reference_purpose=purpose)
        cases[role]=dict(physical_input=physical,thermal=thermal,systems=systems)
    return cfg,compiled,cases


def test_main_zero_gross_export_keeps_aggregate_but_blocks_undefined_service_table():
    cfg,compiled,cases=zero_NRE_gross_context()
    actual=cases['actual']['systems']
    assert actual['annual_primary_before_export_kwh']==0.
    assert actual['export_credit_kwh']>0.
    assert actual['annual_nonrenewable_primary_kwh']==-actual['export_credit_kwh']
    assert actual['net_primary_carrier_end_uses_kwh'] is None
    proof=export_project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']=='verified_component_for_declared_scope',proof
    assert proof['results_checked']
    assert proof['net_annual_service_allocation_available'] is False
    assert not proof['whole_PENB_accepted'] and not proof['can_issue']
    scope=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    component=next(c for c in scope['components'] if c['id']=='primary_export_service_allocation')
    assert component['status']=='method_evidence_missing'
    assert not scope['can_issue']
    result=dict(energy_reference_area_m2=cfg.energy_reference_area_m2,cases=cases)
    presentation=penb_protocol_acceptance.energy_tables(result)
    assert presentation['C']['net_total_mwh']<0.
    assert presentation['C']['export_credit_mwh']>0.
    assert presentation['C']['net_carrier_and_use_allocation_required']
    assert not presentation['C']['matrix_is_net_total']
    assert not presentation['C']['net_pie_charts_available']
    assert not presentation['data_available']['C']
    assert not presentation['calculation_methods_accepted'] and not presentation['can_issue']


def test_main_zero_gross_cannot_be_filled_with_invented_zero_net_cells():
    cfg,compiled,cases=deepcopy(zero_NRE_gross_context())
    s=cases['actual']['systems']
    s['net_primary_carrier_end_uses_kwh']=deepcopy(s['primary_carrier_end_uses_kwh'])
    proof=export_project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']!='verified_component_for_declared_scope'
    assert not proof['results_checked']
    result=dict(energy_reference_area_m2=cfg.energy_reference_area_m2,cases=cases)
    import pytest
    with pytest.raises(ValueError):penb_protocol_acceptance.energy_tables(result)


def test_main_C_net_services_keep_gross_and_label_carrier_presentation_convention():
    cfg,_,cases=selected_context()
    source=dict(energy_reference_area_m2=cfg.energy_reference_area_m2,cases=cases)
    original=deepcopy(cases['actual']['systems']['primary_carrier_end_uses_kwh'])
    presentation=penb_protocol_acceptance.energy_tables(source)
    c=presentation['C'];s=cases['actual']['systems']
    assert presentation['data_available']['C']
    assert c['matrix_is_net_total']
    assert c['matrix_scope']=='annual_net_services_AnnexE_proportional_carrier_presentation'
    assert c['carrier_breakdown_is_proportional_presentation_not_new_weighting_factors']
    assert c['monthly_net_service_allocation_claimed'] is False
    assert math.isclose(c['total_mwh']*1000,s['annual_nonrenewable_primary_kwh'],abs_tol=1e-9)
    assert math.isclose(c['gross_before_export']['total_mwh']*1000,s['annual_primary_before_export_kwh'],abs_tol=1e-9)
    assert math.isclose(c['export_credit_mwh']*1000,s['export_credit_kwh'],abs_tol=1e-9)
    assert original==s['primary_carrier_end_uses_kwh']
    assert not presentation['calculation_methods_accepted'] and not presentation['can_issue']


def test_actual_protocol_metadata_distinguishes_gross_raw_book_and_net_C(monkeypatch):
    """Run actual prepare; unrelated envelope/G/ENEX helpers stay missing.

    Stubs do not certify those unrelated sections or replace the C metadata
    under review; they keep this a small source/reporting unit test.
    """
    from backend import penb_document
    cfg,_,cases=selected_context()
    cfg.requirement_route=None
    for row in cases.values():
        row['thermal'].update(annual_heating_need_kwh=8760.,annual_cooling_need_kwh=0.)
    monkeypatch.setattr(penb_protocol_acceptance,'systems_table',lambda result:dict(complete_row_data=False))
    monkeypatch.setattr(penb_protocol_acceptance,'envelope_table',lambda result:dict(complete_row_data=False,rows=[]))
    monkeypatch.setattr(penb_document,'enex_status',lambda:dict(can_issue=False,can_submit=False))
    result=dict(cases=cases,energy_reference_area_m2=cfg.energy_reference_area_m2,
                envelope_actual=dict(area_m2=100.))
    mapped=penb_document.prepare(result,cfg)
    s=cases['actual']['systems']
    assert mapped['annual_primary_by_carrier_and_use_kwh']==s['primary_carrier_end_uses_kwh']
    assert mapped['annual_primary_by_carrier_and_use_scope']=='gross_before_grid_export_credit'
    assert mapped['annual_net_primary_by_carrier_and_use_kwh']==s['net_primary_carrier_end_uses_kwh']
    assert mapped['net_carrier_breakdown_scope']=='proportional_presentation_not_changed_carrier_factors'
    assert not mapped['can_generate_complete_unsigned_penb'] and not mapped['can_issue']
