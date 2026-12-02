"""Normal compiled/calculate path, distinct reference parameters and counterfactual."""
from copy import deepcopy
from datetime import datetime,timedelta

import pytest

from backend import penb_assessment_calc as calc,penb_project_adapter as adapter
from backend import penb_passive_heat_recovery as passive,penb_reference_calculation as refs,epb_building
from backend.models import demo_document
from backend.penb_assessment_models import Assessment,PreviewRequest
from backend.penb_declared_profiles import Profile
from penb_examples import candidate
from test_penb_passive_heat_recovery import BASIS,component,reference_settings


def configured():
    doc=demo_document('passive014-normal-calculate');doc.rooms=doc.rooms[:1]
    cfg=candidate(doc);cfg.include_gain_attribution=True
    cfg.requirement_reference_regime='existing_or_changed'
    hours=[]
    for n in range(8760):
        date=datetime(2001,1,1)+timedelta(hours=n)
        hours.append(dict(month=date.month,day=date.day,hour_ending=date.hour+1,
            heating_c=20.,cooling_c=26.,air_changes_h=1.,people_sensible_w_m2=5.,
            equipment_w_m2=4.,lighting_usage=1.,illuminance_lx=100.))
    for zid,use in cfg.zones.items():
        use.residential=False;use.mechanical_ventilation=True;use.design_units=1.
        use.profile_id='DECLARED:passive014'
        use.declared_profile=Profile(id=use.profile_id,label='Synthetic constant design flow',
            purpose='controlled_validation',source_basis=BASIS,design_occupancy_m2_unit=1.,hours=hours)
        use.infiltration_air_changes=.1
    base=adapter.compile_project(doc,cfg)
    for zid,use in cfg.zones.items():
        q=max(base['services']['zones'][zid]['outdoor_flow_m3_h'])
        use.passive_balanced_heat_recovery=component(flow=q)
    cfg.reference_passive_balanced_heat_recovery={purpose:{zid:reference_settings(eta=eta,
        flow=use.passive_balanced_heat_recovery.design_flow_m3_h) for zid,use in cfg.zones.items()}
        for purpose,eta in [('classification',.25),('requirement',.5)]}
    return doc,Assessment.model_validate(cfg.model_dump(mode='json'))


def test_normal_calculate_runs_actual_independent_references_variants_and_no_gain_current_air():
    doc,cfg=configured();before=cfg.model_dump(mode='json');compiled=adapter.compile_project(doc,cfg)
    result=calc.calculate(compiled,cfg)
    assert set(result['cases'])=={'actual','reference','reference_requirement','retrofit','heat_pump'}
    zid=next(iter(cfg.zones));service=compiled['services']['zones'][zid]
    for key,row in result['cases'].items():
        zone=row['physical_input'].zones[0];model=zone.passive_balanced_heat_recovery
        assert model is not None and zone.reference_ventilation_recovery is None
        assert zone.ventilation_supply_profile is None and zone.ventilation_heat_recovery is None
        eta=model.component.design_temperature_efficiency
        assert eta=={'reference':.25,'reference_requirement':.5}.get(key,.75)
        audit=row['thermal']['passive_heat_recovery_audit'][zid]
        assert audit['annual_heating_recovery_efficiency']==(None if key in ['actual','retrofit','heat_pump'] else .3)
        assert not audit['reference_annual_mapping_normatively_accepted']
        assert audit['fan_electricity_kwh']==pytest.approx(row['systems']['end_uses']['ventilation'],abs=1e-8)
        assert row['thermal']['maximum_whole_zone_balance_error_w']<1e-4
        for i in [0,3500,8759]:
            h=zone.hours[744+i];v=row['thermal']['hourly'][i]['zones'][zid]
            H=model.eligible_flow_m3_h[i]*zone.air_capacity_wh_m3k
            # Independent conversion from the already-accounted electric fan
            # ledger to the explicit heat-allocation fractions.
            P=row['systems']['hourly'][i]['ventilation_kwh']*1000
            expected=eta*v['air_temperature_c']+(1-eta)*h.temperature_c+(.1*eta+.4)*P/H
            assert v['passive_supply_temperature_c']==pytest.approx(expected,abs=1e-8)
        assert all(h.airflow_m3_h==pytest.approx(model.eligible_flow_m3_h[(i-744)%8760]+model.unrecovered_flow_m3_h)
                   for i,h in enumerate(zone.hours))
    actual=result['cases']['actual'];raw=actual['physical_input'].model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:h['internal_gains_w']=0.
        for s in z['surfaces']:
            if s['boundary']=='outdoors':s['window_solar_transmittance']=0.
    without=epb_building.calculate(epb_building.Building.model_validate(raw),include_hourly=True)
    assert without['annual_heating_need_kwh']==result['interior_gain_attribution']['heating_without_interior_gains_kwh']
    assert any(abs(a['zones'][zid]['passive_supply_temperature_c']-w['zones'][zid]['passive_supply_temperature_c'])>1e-6
               for a,w in zip(actual['thermal']['hourly'],without['hourly']))
    assert without['passive_heat_recovery_audit'][zid]['fan_electricity_kwh']==actual['thermal']['passive_heat_recovery_audit'][zid]['fan_electricity_kwh']
    assert result['interior_gain_attribution']['additional_annual_hours_calculated']==8760
    assert result['interior_gain_attribution']['original_inputs_unchanged']
    assert {r['id'] for r in result['sensitivity']}=={'wall_u','roof_u','temperature'}
    assert not result['passive_heat_recovery_scope']['ventilation_sensitivity_evaluated']
    assert result['passive_heat_recovery_scope']['current_hour_recomputed_for_variants_and_counterfactual']
    assert cfg.model_dump(mode='json')==before and not result['can_issue']


def test_reference_only_and_preview_transport_do_not_inherit_an_actual_component():
    from backend.penb_assessment import preview,compact
    doc,cfg=configured();zid=next(iter(cfg.zones));cfg.zones[zid].passive_balanced_heat_recovery=None
    cfg.include_gain_attribution=False;cfg.include_sensitivity=False
    c=adapter.compile_project(doc,cfg)
    assert c['actual'].zones[0].passive_balanced_heat_recovery is None
    r=refs.build_reference(c,cfg,purpose='classification')
    assert r['case'].zones[0].passive_balanced_heat_recovery.component.design_temperature_efficiency==.25
    assert r['audit']['passive_heat_recovery_audit'][zid]['role']=='classification_reference'
    pre=preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg))
    assert 'passive_heat_recovery_audit' not in pre
    assert pre['reference_inputs']['classification']['audit']['passive_heat_recovery_audit'][zid]['annual_heating_recovery_efficiency']==.3


@pytest.mark.parametrize('change',['wrong_annual_parameter','stale_zone','unused_requirement','actual_scalar','source_profile'])
def test_working_configuration_rejects_conflicting_or_unused_identity(change):
    doc,cfg=configured();zid=next(iter(cfg.zones))
    if change=='wrong_annual_parameter':cfg.reference_passive_balanced_heat_recovery['classification'][zid].annual_heating_recovery_efficiency=.6
    if change=='stale_zone':cfg.reference_passive_balanced_heat_recovery['classification']['missing']=cfg.reference_passive_balanced_heat_recovery['classification'].pop(zid)
    if change=='unused_requirement':
        compiled=adapter.compile_project(doc,cfg)
        with pytest.raises(ValueError,match='nepoužit'):refs.build_references(compiled,cfg,requirement_regime='existing_or_changed',requirement_applicable=False)
        return
    if change=='actual_scalar':cfg.zones[zid].heat_recovery_efficiency=.6
    if change=='source_profile':
        from test_penb_supply_air import profile
        compiled=adapter.compile_project(doc,cfg);z=compiled['actual'].zones[0]
        cfg.zones[zid].ventilation_supply_profile=profile(z.hours[744:],compiled['services']['zones'][zid]['outdoor_flow_m3_h'],zid=zid,
            unrecovered=compiled['services']['zones'][zid]['infiltration_flow_m3_h'])
    with pytest.raises(ValueError):Assessment.model_validate(cfg.model_dump(mode='json'))
