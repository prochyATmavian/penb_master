"""Current typed input -> actual/reference books, with separate room closure."""
from copy import deepcopy
from functools import lru_cache
import hashlib
import pytest
from backend import penb_systems,penb_project_adapter as adapter,penb_verification_scope
from backend import penb_thermal_store_acceptance as accept
from backend.penb_assessment_models import Assessment
from test_penb_thermal_store_project import main_context


@lru_cache(maxsize=2)
def context(battery=False):
    from test_penb_solar_acceptance import _context
    from backend.penb_assessment_calc import reference_plan
    from backend.penb_reference_calculation import build_references
    cfg,_,_,_=main_context(battery)
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'))
    compiled=adapter.compile_project(_context()[0],cfg)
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
            hourly=[dict(zones={z.id:dict(power_w=1000.,air_temperature_c=20.) for z in physical.zones}) for _ in range(8760)])
        cases[role]=dict(physical_input=physical,thermal=thermal,systems=penb_systems.calculate(
            thermal,compiled['services'],cfg,reference=role!='actual',reference_purpose=purpose))
    return cfg,compiled,cases


@pytest.mark.parametrize('battery',[False,True])
def test_fresh_actual_source_ports_and_both_references_are_checked(battery):
    cfg,compiled,cases=context(battery)
    proof=accept.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']=='verified_component_for_declared_scope',proof
    assert proof['results_checked'] and not proof['room_feedback_verified']
    assert not proof['upstream_service_methods_accepted'] and not proof['can_issue']
    for role in ['reference','reference_requirement']:
        assert 'photovoltaic_thermal_store' not in cases[role]['systems']
        assert all(h['preheat_delivered_kwh']==h['immersion_kwh']==0 for h in cases[role]['systems']['hourly'])
    scope=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    assert next(c for c in scope['components'] if c['id']=='storage')['status']=='verified_component_for_declared_scope'
    room=next(c for c in scope['components'] if c['id']=='thermal_preheater_room_coupling')
    assert room['status']=='input_context_missing'


@pytest.mark.parametrize('mutation',['room_flow','AC','useful','year','month','source','reference','ambient_origin','water_clock'])
def test_changed_actual_result_cannot_borrow_a_fresh_parent_PV_proof(mutation):
    cfg,compiled,cases=deepcopy(context(False));s=cases['actual']['systems']
    r=s['photovoltaic_thermal_store']
    if mutation=='room_flow':s['recoverable_zone_kwh']['Z1'][1]+=.1
    elif mutation=='AC':s['hourly'][0]['immersion_kwh']+=.1
    elif mutation=='useful':r['calculation']['hourly'][0]['dhw_output_kwh']+=.1
    elif mutation=='year':s['end_uses']['dhw']+=.1
    elif mutation=='month':s['monthly'][0]['delivered_kwh']+=.1
    elif mutation=='source':r['specification']['source_basis']['locator']+='changed'
    elif mutation=='reference':cases['reference']['systems']['photovoltaic_thermal_store']=deepcopy(r)
    elif mutation=='ambient_origin':r['ambient_heat_is_internal_room_transfer_not_PV_generation']=False
    else:r['actual_dhw_l']['Z1'][0]+=.1
    proof=accept.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']!='verified_component_for_declared_scope',proof


def test_signed_room_mix_does_not_turn_a_sink_into_heating_or_clip_it():
    assert accept.signed_gain_fraction(100.,.5,-20.,.4)==pytest.approx(42/80)
    assert accept.signed_gain_fraction(100.,None,-20.,.4)==pytest.approx(.4)
    with pytest.raises(ValueError,match='sink port'):accept.signed_gain_fraction(0.,None,-1.,.4)
    with pytest.raises(ValueError):accept.signed_gain_fraction(10.,1.,-9.,.4)


def test_ordinary_agent_intake_retains_source_valued_current_preheater():
    from backend.models import Document,Room,Opening
    from backend import penb_workflow
    from test_penb_workflow import supplied,replace
    cfg,_,_,_=main_context(False)
    doc=Document(id='thermal-store-source-intake',name='AUTHORED source-valued preheater input',rooms=[
        Room(id='z',name='Source intake zone',height=2.7,polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors',
            openings=[Opening(id='intake-window',wall=0,offset=2.,width=1.5,height=1.2)])])
    doc=supplied(doc,profile='Obyt2',residential=True)
    raw=cfg.pv.model_dump(mode='json')
    doc=replace(doc,'renewables',lambda row:row.update(value=dict(installed=True,
        produces_electricity=True,details='AUTHORED selected current homogeneous preheater',calculation=dict(pv=raw))))
    got=penb_workflow.configuration(doc)
    assert got.pv.model_dump(mode='json')==raw
    assert got.pv.thermal_preheater==cfg.pv.thermal_preheater
    assert got.pv.immersion_kw==0  # Legacy loss-first proxy is not silently selected.
