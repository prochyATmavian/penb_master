"""Current source intake and prescribed-load systems, never thermal prediction."""
from copy import deepcopy
import math
import hashlib
import json
import pytest
from backend import penb_pv_export as export,penb_pv_export_project as project
from backend import penb_project_adapter as adapter,penb_systems,penb_verification_scope
from backend.penb_assessment_models import Photovoltaic
from test_penb_pv15316_integration import selected_pv,BASIS


def evidence():
    return export.GridExportEvidence(source_basis=BASIS,grid_connection_basis=BASIS,
        production_location='on_assessed_building',producer_allocation='only_assessed_building',
        connection='surplus_to_public_grid',
        surplus_handling='all_unconsumed_net_AC_production_exported_to_grid',non_epb_local_benefit='not_claimed')


def selected_context():
    from test_penb_solar_acceptance import _context
    from backend.penb_reference_calculation import build_references
    from backend.penb_assessment_calc import reference_plan
    doc,cfg,_,_=_context()
    pv=selected_pv();pv.azimuth_deg=cfg.pv.azimuth_deg;pv.tilt_deg=cfg.pv.tilt_deg
    pv.grid_export_evidence=evidence();cfg.pv=pv
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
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
    return cfg,compiled,cases


@pytest.fixture(scope='module')
def context():
    return selected_context()


def test_optional_export_fact_intake_is_typed_and_waiver_is_exclusive():
    pv=selected_pv();old=pv.model_dump(mode='json')
    assert 'grid_export_evidence' not in old
    pv.grid_export_evidence=evidence()
    assert Photovoltaic.model_validate(pv.model_dump(mode='json')).grid_export_evidence==evidence()
    raw=pv.model_dump(mode='json');raw['accounting_evidence']=project.waiver_evidence(evidence()).model_dump(mode='json')
    with pytest.raises(ValueError):Photovoltaic.model_validate(raw)
    raw.pop('accounting_evidence');raw['battery_kwh']=1.
    with pytest.raises(ValueError):Photovoltaic.model_validate(raw)


def test_main_actual_year_applies_grid_credit_once_and_preserves_gross_book(context):
    cfg,compiled,cases=context;s=cases['actual']['systems']
    e=s['photovoltaic_grid_export']['calculation']
    assert s['export_credit_kwh']>0
    assert s['export_credit_kwh']==pytest.approx(2.1*math.fsum(h['export_kwh'] for h in s['hourly']))
    assert s['annual_delivered_kwh']==pytest.approx(e['annual']['delivered_kwh'])
    assert s['annual_nonrenewable_primary_kwh']==pytest.approx(s['annual_primary_before_export_kwh']-s['export_credit_kwh'])
    assert s['iso52000_accounting_audit']['annual']['weighted_net_kwh']==pytest.approx(s['annual_nonrenewable_primary_kwh'])
    ratio=s['annual_nonrenewable_primary_kwh']/s['annual_primary_before_export_kwh']
    for carrier,row in s['primary_carrier_end_uses_kwh'].items():
        for use,value in row.items():
            assert s['net_primary_carrier_end_uses_kwh'][carrier][use]==pytest.approx(value*ratio)
    for role in ['reference','reference_requirement']:
        ref=cases[role]['systems']
        assert ref['export_credit_kwh']==0 and ref['storage']['totals']['pv_kwh']==0
        assert 'photovoltaic_grid_export' not in ref


def test_fresh_proof_composes_both_reference_roles_and_does_not_accept_upstream(context):
    cfg,compiled,cases=deepcopy(context)
    before=project.digest(dict(configuration=cfg.model_dump(mode='json'),cases={k:v['systems'] for k,v in cases.items()}))
    proof=project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']=='verified_component_for_declared_scope',proof
    assert proof['results_checked'] and proof['net_annual_service_allocation_available']
    assert proof['required_reference_purposes']==['classification','requirement']
    assert not proof['upstream_service_methods_accepted'] and not proof['can_issue']
    assert before==project.digest(dict(configuration=cfg.model_dump(mode='json'),cases={k:v['systems'] for k,v in cases.items()}))
    scope=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    assert next(c for c in scope['components'] if c['id']=='pv')['status']=='verified_component_for_declared_scope'
    assert next(c for c in scope['components'] if c['id']=='primary_export_service_allocation')['status']=='verified_component_for_declared_scope'
    assert not scope['can_issue']


@pytest.mark.parametrize('changed',['hour','month','trimmed_months','annual_credit','reference','service','compiled','stored_flag'])
def test_current_results_cannot_be_replaced_by_cached_approval(context,changed):
    cfg,compiled,cases=deepcopy(context);s=cases['actual']['systems']
    if changed=='hour':s['hourly'][17]['nonrenewable_primary_kwh']+=.1
    elif changed=='month':s['monthly'][0]['nonrenewable_primary_kwh']+=.1
    elif changed=='trimmed_months':s['monthly'].pop()
    elif changed=='annual_credit':s['export_credit_kwh']+=.1
    elif changed=='reference':cases['reference']['systems']['photovoltaic_grid_export']=deepcopy(s['photovoltaic_grid_export'])
    elif changed=='service':s['net_primary_carrier_end_uses_kwh']['electricity']['heating']+=.1
    elif changed=='compiled':compiled['configuration_sha256']='0'*64
    else:s['photovoltaic_grid_export']['upstream_service_methods_accepted_by_this_record']=True
    proof=project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']!='verified_component_for_declared_scope',proof
    assert not proof['results_checked']


def test_annual_AnnexE_zero_denominator_is_explicit_not_fabricated():
    assert project.net_annual_service_book({'electricity':{'heating':0.}},-2.1) is None


def test_hourly_export_replay_tolerates_cancellation_but_rejects_changed_energy():
    project._near(0.1 + 0.2 - 0.3, 0., 'hour1')
    project._near(5.861597928134358e-05, 5.8615979281329e-05, 'hour5706')
    with pytest.raises(ValueError, match='hour1'):
        project._near(1e-8, 0., 'hour1')
    assert project.net_annual_service_book({'electricity':{'heating':0.}},0.)=={'electricity':{'heating':0.}}


def test_protocol_maps_annual_net_book_and_retains_gross_credit_separately():
    from test_penb_protocol_acceptance import result
    from backend import penb_protocol_acceptance as protocol
    r=result();s=r['cases']['actual']['systems']
    s.update(export_credit_kwh=100.,annual_nonrenewable_primary_kwh=4940.,
        photovoltaic_grid_export={'calculation':{'method':export.METHOD}})
    s['net_primary_carrier_end_uses_kwh']=project.net_annual_service_book(s['primary_carrier_end_uses_kwh'],4940.)
    mapped=protocol.energy_tables(r)
    assert mapped['data_available']['C']
    assert mapped['C']['total_mwh']==pytest.approx(4.94)
    assert mapped['C']['gross_before_export']['total_mwh']==pytest.approx(5.04)
    assert mapped['C']['export_credit_mwh']==.1
    assert mapped['C']['matrix_is_net_total']
    assert not mapped['C']['monthly_net_service_allocation_claimed']
    s['net_primary_carrier_end_uses_kwh']['electricity']['heating']+=1.
    with pytest.raises(ValueError):protocol.energy_tables(r)


def test_prepared_protocol_discloses_both_books_and_zero_denominator_gap(context):
    from backend import penb_document
    cfg,_,cases=deepcopy(context)
    cfg.requirement_route=None
    for row in cases.values():
        row['thermal'].update(annual_heating_need_kwh=8760.,annual_cooling_need_kwh=0.)
    r=dict(configuration=cfg.model_dump(mode='json'),cases=cases,energy_reference_area_m2=80.,
        envelope_actual=dict(area_m2=0.,elements=[]))
    data=penb_document.prepare(r,cfg)
    assert data['annual_primary_by_carrier_and_use_scope']=='gross_before_grid_export_credit'
    assert data['annual_primary_by_carrier_and_use_kwh']==cases['actual']['systems']['primary_carrier_end_uses_kwh']
    assert data['annual_net_primary_by_carrier_and_use_kwh']==cases['actual']['systems']['net_primary_carrier_end_uses_kwh']
    assert next(x for x in data['sections'] if x['id']=='C')['data_available']
    cases['actual']['systems']['net_primary_carrier_end_uses_kwh']=None
    gap=penb_document.prepare(r,cfg)
    c=next(x for x in gap['sections'] if x['id']=='C')
    assert not c['data_available'] and 'nulovém' in c['reason']
