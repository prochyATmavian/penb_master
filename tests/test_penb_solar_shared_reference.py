"""Reference physical operands and source books, no new full-building campaign."""
from copy import deepcopy
import hashlib
import numpy as np
import pytest
from backend import penb_solar_shared_reference as ref
from test_penb_solar_shared_store import system
from test_penb_solar_electric_composition import prepared


@pytest.mark.parametrize('purpose',['classification','requirement'])
@pytest.mark.parametrize('indoor',[False,True])
def test_reference_keeps_one_physical_volume_without_actual_solar_rod(purpose,indoor):
    cfg,meta,thermal=prepared();solar=system(8760,indoor)
    before=cfg.model_dump_json();new,audit=ref.configuration(cfg,solar,purpose)
    assert cfg.hot_water.storage_l==0 and new.hot_water.storage_l==300
    expected=cfg.model_dump(mode='json');expected['hot_water']['storage_l']=300
    assert new.model_dump(mode='json')==expected
    got=ref.services(thermal,meta,cfg,solar,purpose)
    # Independent literal: current prescribed7Wh/(L day) times300L times365.
    loss=7*300*365/1000
    assert got['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==pytest.approx(loss)
    assert got['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx((8760+loss)/.88)
    assert 'solar_thermal' not in got and 'onsite_solar_thermal' not in got['carriers']
    assert got['reference_physical_storage_audit']['physical_volume_l']==300
    assert got['reference_physical_storage_audit']['purpose']==purpose
    assert sum(got['recoverable_zone_kwh']['z'])==pytest.approx(.8*loss if indoor else 0)
    assert not audit['actual_collector_and_resistance_heaters_inherited']
    assert not audit['whole_reference_method_accepted']
    assert cfg.model_dump_json()==before


def test_tank_room_allocation_does_not_copy_draw_share_or_change_pipe_recovery():
    cfg,meta,thermal=prepared();solar=system(8760,True)
    cfg.hot_water.recoverable_loss_fraction=.2
    meta['zones']['other']=deepcopy(meta['zones']['z'])
    meta['zones']['other']['dhw_l']=[3*v for v in meta['zones']['z']['dhw_l']]
    for row in thermal['hourly']:row['zones']['other']=deepcopy(row['zones']['z'])
    before=deepcopy(meta);got=ref.services(thermal,meta,cfg,solar,'classification')
    assert got['recoverable_zone_kwh']['z']==pytest.approx([.07]*8760)
    assert got['recoverable_zone_kwh']['other']==pytest.approx([0]*8760,abs=1e-14)
    assert got['reference_physical_storage_audit']['pipe_recoverable_fraction_unchanged']==.2
    assert meta==before


def test_future_draws_share_one_reference_tank_and_recover_losses_in_its_room():
    from backend.penb_future_fitout import FutureFitout
    from backend.penb_solar_thermal_hourly import ProjectServiceConnections
    from backend.penb_solar_thermal_main import validate
    from test_penb_future_fitout import scope
    from test_penb_stratified_store15316 import basis

    cfg,meta,thermal=prepared()
    cfg.hot_water.enabled=False
    store=system(8760,indoor=True)
    source=basis()
    store.project_connections=ProjectServiceConnections(source_basis=source,dhw=['z','other'],
        dhw_tank_is_fitout_storage=True)
    template=next(iter(cfg.zones.values()))
    cfg.zones={zid:template.model_copy(deep=True,update=dict(profile_id='Adm1',residential=False))
               for zid in ('z','other')}
    meta['zones']['other']=deepcopy(meta['zones']['z'])
    for row in thermal['hourly']:
        row['zones']['other']=deepcopy(row['zones']['z'])
    for zid,share in [('z',.25),('other',.75)]:
        auxiliary=dict(source_basis=source,pump_rated_power_w=0.,pump_control_factor=1.,
            regulation_power_w=0.,other_power_w=0.,operating_fraction=1.,operation='when_service_demand')
        cfg.zones[zid].future_fitout=FutureFitout.model_validate(scope(source,dhw=dict(status='unspecified',
            dhw_design=dict(carrier='electricity',auxiliary=auxiliary,hot_c=55.,cold_c=10.,storage_l=300.,
                pipe_inside_m=0.,pipe_outside_m=0.,pipe_operation='draw_hours',storage_recovery_fraction=.8,
                indoor_pipe_recovery_fraction=0.,shared_storage=dict(id='one tank',source_basis=source,
                    ambient_zone_id='z',standing_loss_share=share)))))
    validate(cfg,store)
    wrong=store.model_copy(deep=True)
    wrong.method_a_store.thermal_zone_id='other'
    with pytest.raises(ValueError,match='umístění vratných ztrát'):
        validate(cfg,wrong)
    got=ref.services(thermal,meta,cfg,store,'requirement')
    physical=got['reference_physical_storage_audit']
    loss=7.*300.*365./1000.
    assert physical['reference_tank_loss_by_zone_kwh']==pytest.approx({'z':.25*loss,'other':.75*loss})
    assert physical['annual_reference_tank_loss_kwh']==pytest.approx(loss)
    assert got['recoverable_zone_kwh']['z']==pytest.approx([.8*loss/8760]*8760)
    assert got['recoverable_zone_kwh']['other']==pytest.approx([0.]*8760)
    assert got['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.


def test_both_reference_roles_have_their_own_feedback_run_without_collector(monkeypatch):
    from test_epb_building import analytic_case
    from backend import epb_building
    cfg,meta,_=prepared();solar=system(8760,True);solar.method_a_store.thermal_zone_id='Z1'
    template=meta['zones']['z'];meta['zones']={'Z1':deepcopy(template),'Z2':deepcopy(template)}
    meta['zones']['Z1'].update(outdoor_flow_m3_h=[60.]*8760, mechanical_flow_m3_h=[60.]*8760,
                              reference_outdoor_flow_m3_h=[30.]*8760)
    original_services=deepcopy(meta)
    case=analytic_case();before=case.model_dump_json();seen=[]
    def thermal_witness(current,**kwargs):
        # This proves orchestration/physical-input transport only, not annual
        # ISO simulation or acceptance. Source-service math remains real.
        seen.append(current)
        return dict(input_sha256=hashlib.sha256(current.model_dump_json().encode()).hexdigest(),
            hourly=[dict(zones={z.id:dict(power_w=1000,air_temperature_c=20) for z in current.zones}) for _ in range(8760)])
    monkeypatch.setattr(epb_building,'calculate',thermal_witness)
    for purpose in ['classification','requirement']:
        out=ref.coupled_systems(case,meta,cfg,solar_system=solar,is_reference=True,reference_purpose=purpose)
        assert out['recoverable_loss_iterations']==2
        assert out['applied_recoveries_kwh']['Z1']==pytest.approx([.07]*8760)
        assert out['physical_input'].zones[0].hours[744].internal_gains_w==pytest.approx(70.)
        assert out['systems']['reference_physical_storage_audit']['purpose']==purpose
        assert out['systems']['reference_ventilation_fan_audit']['Z1']['profile_peak_flow_m3_h']==30.
        assert 'solar_thermal' not in out['systems']
        from backend import penb_recovery_binding
        compiled=dict(actual=case,services=meta,configuration_sha256=penb_recovery_binding.digest(cfg.model_dump(mode='json')),
            pipeline_solar_thermal=solar.model_dump(mode='json'))
        proof=penb_recovery_binding.evaluate(cfg,compiled,out,reference=True,purpose=purpose)
        assert proof['verified'],proof
    assert len(seen)==4 and case.model_dump_json()==before
    assert meta==original_services


def test_actual_branch_cannot_use_reference_adapter():
    cfg,meta,t=prepared()
    with pytest.raises(ValueError,match='referenční'):
        ref.coupled_systems(None,meta,cfg,solar_system=system(8760),is_reference=False,reference_purpose=None)


@pytest.mark.parametrize("active_roles", [(), ('actual',), ('actual', 'classification')])
def test_real_pipeline_dispatches_actual_and_both_reference_ports_without_full_calculation(monkeypatch, active_roles):
    from backend import penb,penb_workflow,penb_project_adapter,penb_pipeline_calculation
    from backend import penb_solar_thermal_main as main
    from test_penb_solar_thermal_main import document_with_solar
    from test_penb_workflow import replace
    doc,_=document_with_solar();s=system(8760)
    doc=replace(doc,'renewables',lambda r:r['value'].update(solar_thermal=s.model_dump(mode='json')))
    water=prepared()[0].hot_water.model_dump(mode='json')
    doc=replace(doc,'dhw',lambda r:r.update(status='documented',basis='user',
        source_note='Authored diagnostic shared-DHW physical-source transport fixture.',
        value=dict(installed=True,calculation=dict(hot_water=water))))
    from backend.penb_assessment_models import Assessment, HigherMechanicalAirflow
    cfg=Assessment.model_validate(main.workflow(doc,penb_workflow.report(doc))['calculation']['configuration'])
    # Both diagnostic roles are requested explicitly; no legal/normative
    # approval is inferred from testing dispatch, and no annual solver runs.
    cfg.requirement_reference_regime='existing_or_changed'
    compiled=penb_project_adapter.compile_project(doc,cfg)
    if 'classification' not in active_roles:
        zid=next(zid for zid,use in cfg.zones.items() if use.residential)
        typical=compiled['services']['zones'][zid]['outdoor_flow_m3_h']
        cfg.zones[zid].mechanical_ventilation=True
        cfg.zones[zid].higher_mechanical_airflow=HigherMechanicalAirflow(
            source_basis=s.source_basis,outdoor_flow_m3_h=[flow+15. for flow in typical])
        compiled=penb_project_adapter.compile_project(doc,cfg)
    before=cfg.model_dump_json();seen=[]
    monkeypatch.setattr(main,'context',lambda *a:dict(system=s))
    class DispatchComplete(Exception):pass
    def actual(*a,**kw):
        assert a[1]['zones'][zid]['outdoor_flow_m3_h'] == [flow+15. for flow in typical]
        seen.append(('actual',kw));return {}
    def reference(*a,**kw):
        seen.append((kw['reference_purpose'],kw))
        assert kw['solar_system'].model_dump(mode='json')==s.model_dump(mode='json')
        if kw['reference_purpose']=='requirement':raise DispatchComplete
        return {}
    monkeypatch.setattr(main,'coupled_systems',actual)
    monkeypatch.setattr(ref,'coupled_systems',reference)
    active = None
    if active_roles:
        from types import SimpleNamespace
        from backend import penb_active_coupling

        active = SimpleNamespace(ahu={role:SimpleNamespace(central_groups=None,zones=[]) for role in active_roles}, chp={},
            local_generation={}, local_generation_network={}, cold_storage={}, model_dump=lambda **kw: {})
        def active_route(*args, **kwargs):
            role = kwargs['reference_purpose'] or 'actual'
            seen.append((role, kwargs))
            assert kwargs['compiled']['pipeline_solar_thermal'] == s.model_dump(mode='json')
            assert kwargs['active_systems'] is active
            assert ('solar_context' in kwargs) == (role == 'actual')
            if 'classification' not in active_roles:
                assert args[1]['zones'][zid]['outdoor_flow_m3_h'] == [flow+15. for flow in typical]
            return {}
        monkeypatch.setattr(penb_active_coupling, 'coupled_systems', active_route)
    with pytest.raises(DispatchComplete):
        penb_pipeline_calculation.calculate(compiled,cfg,source_document=doc,solar_thermal=s,active_systems=active)
    assert [role for role,_ in seen]==['actual','classification','requirement']
    assert cfg.model_dump_json()==before and cfg.hot_water.storage_l==0


@pytest.mark.parametrize('volume,loss_rate',[(400.,7.),(401.,5.)])
def test_combined_direct_draw_keeps_one_reference_dhw_loss_at_statutory_threshold(volume,loss_rate):
    from backend.penb_solar_thermal_hourly import System
    cfg,meta,thermal=prepared()
    raw=system(8760).model_dump(mode='json')
    raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA')
    raw['store']['volume_l']=volume
    store=raw['method_a_store']
    store.update(heater_conversion='declared_fixed_output_carrier_conversion',
                 source_conversions={},available_fractions_hourly={})
    store['layout']['heaters_in_priority_order']=[]
    store['layout']['heating_minimum_c']=raw['heating_minimum_c']
    for layer in store['layout']['store']['layers_bottom_to_top']:
        layer['volume_l']=volume/4
    combined=System.model_validate(raw)
    got=ref.services(thermal,meta,cfg,combined,'classification')
    loss=volume*loss_rate*365/1000
    assert got['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==pytest.approx(loss)
    assert got['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx((8760+loss)/.88)
    audit=got['reference_physical_storage_audit']
    assert audit['actual_store_also_serves_heating']
    assert audit['reference_storage_loss_assigned_to']=='dhw'
    assert not audit['combined_heating_storage_reference_treatment_verified']
