"""Prescribed native loads isolate floor/store composition; no heat solver.

The real annual M2 acceptance belongs to the enclosing end-to-end case.
These fixtures deliberately do not claim predicted thermal behaviour.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import math

import numpy as np
import pytest

from backend import epb_building as m2,penb_emission_czech as floor
from backend import penb_floor_store_composition as review
from backend import penb_project_adapter as adapter,penb_systems
from backend import penb_assessment_calc as calculation
from backend import penb_thermal_store_acceptance as store_acceptance
from backend.penb_reference_calculation import build_references
from test_penb_emission_czech import evidence
from test_penb_thermal_store_project import main_context


@lru_cache(maxsize=1)
def source_case():
    from test_penb_solar_acceptance import _context
    cfg,_,_,_=main_context(False)
    cfg.heating.performance=.9;cfg.heating.distribution_efficiency=.9
    cfg.heating.emission_efficiency=.83;cfg.heating.auxiliary_input=None
    cfg.heating.auxiliary_active_w=0.;cfg.reference_heating_evidence=None
    cfg.hot_water.generator.auxiliary_input=None
    # Compile unchanged thermal/service source first.  This isolated fixture
    # does not claim the public intake hook before that hook is integrated.
    compiled=adapter.compile_project(_context()[0],cfg)
    cfg.heating_emission_factor=floor.FloorEmissionEvidence.model_validate(evidence())
    compiled['configuration_sha256']=review.common._digest(cfg.model_dump(mode='json'))
    plan=calculation.reference_plan(compiled,cfg)
    refs=build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    cases={}
    for key,physical,purpose in [('actual',compiled['actual'],None),
            ('reference',refs['classification']['case'],'classification'),
            ('reference_requirement',refs['requirement']['case'],'requirement')]:
        thermal=dict(input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
            implementation_sha256=m2.IMPLEMENTATION_SHA256,hours_calculated=8760,warmup_hours=744,
            annual_heating_need_kwh=8760.,hourly=[dict(zones={z.id:dict(
                power_w=1000.,air_temperature_c=20.,operative_temperature_c=20.) for z in physical.zones})
                for _ in range(8760)])
        systems=penb_systems.calculate(thermal,compiled['services'],cfg,
            reference=key!='actual',reference_purpose=purpose)
        if key=='actual':
            gains={z:np.asarray(values) for z,values in systems['recoverable_zone_kwh'].items()}
            physical=calculation.recoverable_case(physical,gains,cfg)
            thermal['input_sha256']=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
            systems=penb_systems.calculate(thermal,compiled['services'],cfg)
            cases[key]=dict(physical_input=physical,thermal=thermal,systems=systems,
                applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()},
                recoverable_loss_iterations=2,maximum_recoverable_iteration_difference_kwh=0.)
        else:cases[key]=dict(physical_input=physical,thermal=thermal,systems=systems)
    return cfg,compiled,cases


@pytest.fixture(scope='module')
def context():return source_case()


def test_current_native_floor_transfer_and_separate_store_room_acceptance(context,monkeypatch):
    def forbidden(*args,**kwargs):pytest.fail('Component review must not run a thermal solver.')
    monkeypatch.setattr(m2,'calculate',forbidden)
    result=review.evaluate(*context)
    assert result['source_bound_hourly_factor_verified'],result['reasons']
    assert result['thermal_store_review']['status']=='verified_component_for_declared_scope'
    assert result['thermal_store_review']['room_feedback_verified']
    boundary=result['native_room_boundary']
    assert boundary['only_store_signed_room_gain_and_its_existing_mixture_may_change']
    assert boundary['original_input_sha256']!=boundary['current_input_sha256']
    assert boundary['maximum_iteration_difference_kwh']==0.
    assert result['actual_transfer']['annual_gas_input_kwh']==pytest.approx(8760./.83/.9/.9)
    assert result['references']['classification']['annual_gas_input_kwh']==pytest.approx(8760./.88/.9/.92)
    assert result['references']['requirement']['annual_gas_input_kwh']==pytest.approx(8760./.88/.9/.92)
    assert not result['PV_method_accepted'] and not result['upstream_M2_whole_method_accepted']
    assert not result['whole_PENB_accepted'] and not result['can_issue']


def test_preview_cannot_promote_a_configured_store_to_computed_convergence(context,monkeypatch):
    monkeypatch.setattr(m2,'calculate',lambda *a,**k:pytest.fail('No PDE in preview.'))
    result=review.evaluate(*context[:2])
    assert result['input_binding_verified'] and result['source_row_and_configuration_verified']
    assert not result['source_bound_hourly_factor_verified']
    assert result['phase']=='input' and result['reasons']


@pytest.mark.parametrize('mutation',['setpoint','surface','weather','native_hash','gain','gain_split',
    'missing_application','application','ownership','room_output','convergence','convergence_label',
    'iteration_count','gas_hour','gas_zone','gas_year','gas_month','reference_eta','reference_store',
    'store_actual_water','store_AC','store_boundary'])
def test_actual_or_reference_mutation_is_never_covered_by_projection(context,mutation):
    cfg,compiled,cases=deepcopy(context);actual=cases['actual'];physical=actual['physical_input']
    store=actual['systems']['photovoltaic_thermal_store']
    if mutation=='setpoint':physical.zones[0].hours[744].heating_setpoint_c+=.1
    elif mutation=='surface':physical.zones[0].surfaces[0].area_m2+=.1
    elif mutation=='weather':physical.zones[0].hours[744].temperature_c+=.1
    elif mutation=='native_hash':actual['thermal']['input_sha256']='0'*64
    elif mutation=='gain':physical.zones[0].hours[744].internal_gains_w+=.1
    elif mutation=='gain_split':physical.zones[0].hours[744].internal_convective_fraction=.9
    elif mutation=='missing_application':actual.pop('applied_recoveries_kwh')
    elif mutation=='application':actual['applied_recoveries_kwh']['Z1'][0]+=.01
    elif mutation=='ownership':actual['systems']['recoverable_zone_kwh']['Z1'][0]+=.01
    elif mutation=='room_output':store['hourly'][0]['recoverable_to_room_kwh']+=.01
    elif mutation=='convergence':actual['applied_recoveries_kwh']['Z1'][0]+=1e-6
    elif mutation=='convergence_label':actual['maximum_recoverable_iteration_difference_kwh']=.1
    elif mutation=='iteration_count':actual['recoverable_loss_iterations']=0
    elif mutation=='gas_hour':actual['systems']['hourly'][0]['heating_kwh']+=.01
    elif mutation=='gas_zone':actual['systems']['zones']['Z1']['heating_generator_input_kwh']+=.01
    elif mutation=='gas_year':actual['systems']['carrier_end_uses_kwh']['gas']['heating']+=.01
    elif mutation=='gas_month':actual['systems']['monthly'][0]['carrier_end_uses_kwh']['gas']['heating']+=.01
    elif mutation=='reference_eta':cases['reference']['systems']['carrier_end_uses_kwh']['gas']['heating']*=.88/.83
    elif mutation=='reference_store':cases['reference']['systems']['photovoltaic_thermal_store']=deepcopy(store)
    elif mutation=='store_actual_water':store['actual_dhw_l']['Z1'][0]+=.01
    elif mutation=='store_AC':store['hourly'][0]['heater_ac_kwh']+=.01
    else:store['specification']['zone_id']='not_the_source_zone'
    result=review.evaluate(cfg,compiled,cases)
    assert not result['source_bound_hourly_factor_verified'],mutation
    assert result['reasons'] and not result['can_issue']


@pytest.mark.parametrize('mutation',['disabled_water','electric_water','gross_fuel','loss_clock',
    'unowned_recovery','unknown_zone','unheated_zone','legacy_immersion','missing_PV'])
def test_exact_selected_composition_scope_stays_closed(context,mutation):
    cfg,_,_=deepcopy(context)
    if mutation=='disabled_water':cfg.hot_water.enabled=False
    elif mutation=='electric_water':cfg.hot_water.generator.carrier='electricity'
    elif mutation=='gross_fuel':cfg.hot_water.generator.fuel_energy_basis='gross_calorific_value'
    elif mutation=='loss_clock':cfg.hot_water.pipe_loss_operation='draw_hours'
    elif mutation=='unowned_recovery':cfg.hot_water.recoverable_loss_fraction=.1
    elif mutation=='unknown_zone':cfg.pv.thermal_preheater.zone_id='missing'
    elif mutation=='unheated_zone':cfg.zones['Z1'].heating_enabled=False
    elif mutation=='legacy_immersion':cfg.pv.immersion_kw=2.
    else:cfg.pv.normative_production=None
    with pytest.raises(ValueError):review.validate_selection(cfg)


def test_separate_store_failure_cannot_be_hidden_by_correct_floor_gas(context,monkeypatch):
    monkeypatch.setattr(store_acceptance,'evaluate',lambda *args,**kwargs:dict(
        status='method_evidence_missing',room_feedback_verified=False,results_checked=False,
        reasons=['independent source intentionally unavailable']))
    result=review.evaluate(*context)
    assert result['floor_service_review']['source_bound_hourly_factor_verified']
    assert not result['source_bound_hourly_factor_verified']
    assert 'store_or_room_acceptance_missing' in result['reasons'][0]


def test_signed_mixture_port_preserves_a_real_sink_and_rejects_unrepresentable_cases():
    assert review._fraction(100.,.5,-20.,.4)==pytest.approx(42/80)
    assert review._fraction(100.,None,-20.,.4)==pytest.approx(.4)
    assert review._fraction(100.,None,20.,.4) is None
    with pytest.raises(ValueError):review._fraction(0.,None,-1.,.4)
