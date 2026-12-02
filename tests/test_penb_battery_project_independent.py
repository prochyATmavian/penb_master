"""Adversarial main-book proof, independently selected mutation surfaces.

Loads below are prescribed1000W per zone, not a thermal simulation. The
source-defined subsystem uses the previously frozen independent request's
parameters; no vendor output or current book result chooses the inputs.
"""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import pytest
from backend import penb_battery_book as book,penb_battery_project as project
from backend import penb_pv_accounting,penb_project_adapter as adapter,penb_systems
from backend import penb_verification_scope
from backend.penb_reference_calculation import build_references
from backend.penb_assessment_calc import reference_plan
from test_penb_solar_acceptance import _context
from test_penb_pv15316_integration import selected_pv,BASIS

ROOT=Path(__file__).resolve().parents[1]


def independent_battery_context():
    doc,cfg,_,_=_context()
    frozen=ROOT/'artifacts/penb-systems-step4-2026-10-28/independent/battery-book-inputs001.json.gz'
    if hashlib.sha256(frozen.read_bytes()).hexdigest()!='e00d43c58eb2134527c474a5219c0b05cb0b68f2ee17a9ca0422cc964fdf8ef5':
        raise AssertionError('Independentpredeclaredinputschanged')
    raw=json.loads(gzip.decompress(frozen.read_bytes()))['mixed']
    pv=selected_pv();pv.azimuth_deg=cfg.pv.azimuth_deg;pv.tilt_deg=cfg.pv.tilt_deg
    pv.accounting_evidence=penb_pv_accounting.AccountingEvidence(method=penb_pv_accounting.METHOD,
        source_basis=BASIS,production_location='on_assessed_building',producer_allocation='only_assessed_building')
    pv.battery_subsystem=book.BatterySubsystemSpec.model_validate(raw['spec'])
    cfg.pv=pv;cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    compiled=adapter.compile_project(doc,cfg)
    plan=reference_plan(compiled,cfg)
    refs=build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    cases={}
    for role,physical,purpose in [('actual',compiled['actual'],None),
        ('reference',refs['classification']['case'],'classification'),
        ('reference_requirement',refs['requirement']['case'],'requirement')]:
        thermal=dict(input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
            hours_calculated=8760,warmup_hours=744,
            hourly=[dict(zones={z.id:dict(power_w=1000.) for z in physical.zones}) for _ in range(8760)])
        systems=penb_systems.calculate(thermal,compiled['services'],cfg,
            reference=purpose is not None,reference_purpose=purpose)
        cases[role]=dict(physical_input=physical,thermal=thermal,systems=systems)
    return doc,cfg,compiled,cases


@pytest.fixture(scope='module')
def source_context():return independent_battery_context()


def test_current_main_battery_book_requires_fresh_composition_and_both_references(source_context):
    _,cfg,compiled,cases=source_context
    proof=project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']=='verified_component_for_declared_scope',proof
    assert proof['results_checked'] and proof['accepted_scope_sha256']
    assert proof['required_reference_purposes']==['classification','requirement']
    assert proof['upstream_service_methods_accepted'] is False
    assert proof['CSN_SOC_equation_claimed'] is False and not proof['can_issue']
    scope=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    for id_ in ['pv','storage']:
        assert next(r for r in scope['components'] if r['id']==id_)['status']=='verified_component_for_declared_scope'
    assert not scope['can_issue']
    for role in ['reference','reference_requirement']:
        assert 'photovoltaic_battery_subsystem' not in cases[role]['systems']
        assert cases[role]['systems']['storage']['totals']['battery_loss_kwh']==0.


@pytest.mark.parametrize('mutation',[
    'annual_end_use','annual_carrier','carrier_factor','annual_primary_before_export',
    'hourly_service','hourly_loss','hourly_grid','monthly_end_use','monthly_carrier',
    'opening_stock','extra_carrier','reference_record','source_loss_policy','cached_output_share'])
def test_no_battery_receipt_can_approve_a_changed_main_reporting_book(source_context,mutation):
    _,cfg,compiled,cases=deepcopy(source_context)
    s=cases['actual']['systems']
    if mutation=='annual_end_use':s['end_uses']['heating']+=.1
    elif mutation=='annual_carrier':s['carriers']['onsite_solar']+=.1
    elif mutation=='carrier_factor':s['carrier_factors']['electricity']=1.
    elif mutation=='annual_primary_before_export':s['annual_primary_before_export_kwh']+=.1
    elif mutation=='hourly_service':s['hourly'][37]['dhw_kwh']+=.1
    elif mutation=='hourly_loss':s['hourly'][11]['battery_loss_kwh']+=.1
    elif mutation=='hourly_grid':s['hourly'][23]['grid_all_kwh']+=.1
    elif mutation=='monthly_end_use':s['monthly'][3]['end_uses']['heating']+=.1
    elif mutation=='monthly_carrier':s['monthly'][7]['carriers']['electricity']+=.1
    elif mutation=='opening_stock':s['storage']['initial_battery_kwh']+=.1
    elif mutation=='extra_carrier':s['carrier_end_uses_kwh']['wood']={u:0. for u in s['end_uses']}
    elif mutation=='reference_record':cases['reference']['systems']['photovoltaic_battery_subsystem']=deepcopy(s['photovoltaic_battery_subsystem'])
    elif mutation=='source_loss_policy':s['photovoltaic_battery_subsystem']['input']['spec']['loss_allocation_basis']['locator']+=' changed'
    else:s['photovoltaic_battery_subsystem']['calculation']['allocation_weights']['non_epb']+=.01
    proof=project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']!='verified_component_for_declared_scope', (mutation,proof)
    assert not proof['results_checked'] and not proof['can_issue']


@pytest.mark.parametrize('mutation',['PV_production_display','ISO_annual_display','ISO_factor_display'])
def test_battery_proof_also_binds_numeric_metadata_used_by_protocol_and_PDF(source_context,mutation):
    _,cfg,compiled,cases=deepcopy(source_context)
    s=cases['actual']['systems']
    if mutation=='PV_production_display':s['storage']['photovoltaic_production_audit']['period_total_kwh']+=.1
    elif mutation=='ISO_annual_display':s['iso52000_accounting_audit']['annual']['weighted_net_kwh']+=.1
    else:s['iso52000_accounting_audit']['factors']['electricity']=999.
    proof=project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']!='verified_component_for_declared_scope', mutation
    assert not proof['results_checked']
