"""Independent real9504 analytic no-gain solve and adversarial source guards.

These tests verify the declared source/RC counterfactual reporting witness,
not a universal statutory H-need boundary or complete PENB method.
"""
from copy import deepcopy
from fractions import Fraction as F
from pathlib import Path
import hashlib,json,math

import pytest
from backend import epb_building
from backend import penb_active_composition as composition
from backend import penb_active_counterfactual as witness
from backend import penb_active_coupling as coupling
from backend import penb_active_systems as design
from backend import penb_active_variants as variants
from backend import penb_gain_attribution as gains
from backend import penb_section_e_acceptance as section_e
from test_penb_active_combinations import source

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28/ahu/counterfactual-analytic001'


def without_gains(physical):
    raw=physical.model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:h['internal_gains_w']=0.
        for s in z['surfaces']:
            if s['boundary']=='outdoors':s['window_solar_transmittance']=0.
    return epb_building.Building.model_validate(raw)


@pytest.fixture(scope='module')
def chain():
    cfg,compiled,active=source(dhw=False)
    base=compiled['actual'];services=compiled['services'];z=base.zones[0]
    for h in z.hours:h.internal_gains_w=300.
    meta=services['zones']['Z1'];meta.update(infiltration_flow_m3_h=10.,base_internal_gains_w=[300.]*8760,
        hourly_gain_sources_w=dict(equipment=[300.]*8760,people=[0.]*8760,lighting=[0.]*8760,applied_system_recoveries=[0.]*8760),
        lighting_kwh=[0.]*8760,reference_lighting_kwh=[0.]*8760)
    raw=active.model_dump(mode='json');p=raw['ahu']['actual'];p['physical_input_sha256']=composition.physical_sha(base)
    p['services_sha256']=design.digest(services);p['zones'][0].update(heating_coil=None,
        heating_coil_position=None,heating_coil_position_basis=None,supply_target_temperature_c=[0.]*8760)
    active=design.ActiveSystems.model_validate(raw)
    compiled.update(pipeline_active_systems=active.model_dump(mode='json'),pipeline_active_original_services=deepcopy(services))
    # No source fact/evidence DB, climate or existing published result is used.
    actual=coupling.coupled_systems(base,services,cfg,active_systems=active,compiled=compiled)
    ledger=gains.build_source_ledger(base,actual['physical_input'],services,actual['applied_recoveries_kwh'])
    attribution=gains.calculate(actual['physical_input'],actual['thermal'],source_ledger=ledger,services=services,
        thermal_calculator=lambda c:variants.thermal_counterfactual(c,active,cfg,services))
    return cfg,compiled,active,actual,attribution


def review(chain,attribution=None,compiled=None,actual=None):
    cfg,c,_,a,v=chain
    return section_e.evaluate(a if actual is None else actual,v if attribution is None else attribution,
        configuration=cfg,compiled=c if compiled is None else compiled)


def test_frozen_independent_hand_targets_and_real_distinct_no_gain_native(chain):
    target=json.loads((OUT/'independent-targets-before-tests001.json').read_text());assert target['authored_before_test_execution']
    cfg,compiled,active,actual,attribution=chain
    assert len(actual['physical_input'].zones[0].hours)==9504
    assert actual['thermal']['hours_calculated']==8760
    assert actual['thermal']['warmup_hours']==744
    assert actual['thermal']['annual_heating_need_kwh']==pytest.approx(0.,abs=1e-9)
    assert attribution['heating_without_interior_gains_kwh']==pytest.approx(float(F('1787.04')),abs=2e-5)
    assert attribution['effective_interior_gains_kwh']==pytest.approx(float(F('1787.04')),abs=2e-5)
    assert attribution['counterfactual_input_sha256']!=composition.physical_sha(without_gains(actual['physical_input']))
    state=attribution['active_counterfactual_witness']
    assert state['thermal']['hours_calculated']==8760 and state['thermal']['warmup_hours']==744
    assert len(state['thermal']['hourly'])==8760
    source=state['applied_ahu_result']['bound_supply_by_zone']['Z1']
    assert max(abs(x-15.) for x in source['supply_temperature_c'])<1e-8
    actual_supply=actual['physical_input'].zones[0].active_ahu_supply.supply_temperature_c
    assert max(abs(x-float(F(295,17))) for x in actual_supply)<2e-6
    assert max(abs(a-b) for a,b in zip(actual_supply,source['supply_temperature_c']))>2.
    for day in attribution['zones'][0]['daily']:
        assert day['actual_heating_kwh']==pytest.approx(0.,abs=1e-9)
        assert day['heating_without_interior_gains_kwh']==pytest.approx(float(F('4.896')),abs=1e-7)
    checked=review(chain)
    assert checked['reporting_convention_verified'],checked
    assert not checked['can_issue'] and not checked['unique_normative_attribution_algorithm_claimed']


def test_annual_heating_gain_report_uses_a_fresh_active_supply(chain):
    from backend import penb_section_e_heating_gains as annual

    cfg,compiled,active,actual,legacy=chain
    services=compiled['pipeline_active_original_services']
    report=annual.calculate(actual,services,light_fractions=annual.lighting_fractions(cfg),
        thermal_calculator=lambda case:variants.thermal_counterfactual(case,active,cfg,services))
    assert report['active_supply_recomputed']
    assert report['useful_gains_kwh']==pytest.approx(dict(solar=0.,people=0.,lighting_technology=1787.04))
    assert report['without_gains_heating_need_kwh']==pytest.approx(legacy['heating_without_interior_gains_kwh'])
    assert report['scenarios'][0]['input_sha256']!=actual['thermal']['input_sha256']
    # At the no-gain fixed point the room is 20 °C, outdoors is 10 °C,
    # and the 100 m³/h conditioned supply enters at 15 °C.
    infiltration = 10.*.34*(20.-10.)*8.76
    ventilation = 100.*.34*(20.-15.)*8.76
    assert report['losses_kwh']==pytest.approx(dict(envelope=0.,infiltration=infiltration,ventilation=ventilation,
        total=1787.04),abs=2e-5)
    assert report['loss_audit']['input_sha256']==report['scenarios'][0]['input_sha256']


@pytest.mark.parametrize('field,value',[
    ('active_supply_repredicted_for_counterfactual',False),
    ('systems_feedback_frozen_at_actual_physical_input',True),
    ('active_counterfactual_witness',None)])
def test_no_caller_flag_or_missing_witness_substitutes_for_reprediction(chain,field,value):
    changed=deepcopy(chain[-1]);changed[field]=value
    assert not review(chain,changed)['reporting_convention_verified']


@pytest.mark.parametrize('field',['active_design_sha256','services_sha256','normalized_input_sha256','final_input_sha256'])
def test_stale_or_foreign_source_and_physical_identity_is_rejected(chain,field):
    changed=deepcopy(chain[-1]);changed['active_counterfactual_witness'][field]='0'*64
    assert not review(chain,changed)['reporting_convention_verified']


@pytest.mark.parametrize('field,value',[
    ('role','classification'),('source_profile_sha256','0'*64),('climate_sha256','0'*64)])
def test_coherent_native_hash_update_does_not_authorize_forged_port_origin(chain,field,value):
    cfg,compiled,_,actual,original=chain;changed=deepcopy(original);state=changed['active_counterfactual_witness']
    state['applied_ahu_result']['bound_supply_by_zone']['Z1'][field]=value
    # Update the mutable result hashes too: the independently selected source
    # identity, rather than a stale-hash accident, must reject this mutation.
    port=state['applied_ahu_result']['bound_supply_by_zone']['Z1']
    from backend.penb_active_ahu_models import BoundActiveSupply
    applied=deepcopy(state['applied_ahu_result']);applied['bound_supply_by_zone']={'Z1':BoundActiveSupply.model_validate(port)}
    raw=without_gains(actual['physical_input']).model_dump(mode='json')
    for z in raw['zones']:z['active_ahu_supply']=None
    normalized=epb_building.Building.model_validate(raw)
    if field=='climate_sha256':
        # Native validation rejects this invalid port before a forged input
        # can even acquire a coherent native hash. Do not bypass that guard.
        with pytest.raises(ValueError,match='outdoor temperature and ordered hourly clock'):
            composition.physical_with_ports(normalized,applied,{'Z1':[0.]*8760},cfg)
        checked=review(chain,changed)
        assert not checked['reporting_convention_verified']
        assert any('outdoor temperature and ordered hourly clock' in r for r in checked['reasons'])
        return
    current=composition.physical_with_ports(normalized,applied,{'Z1':[0.]*8760},cfg)
    digest=composition.physical_sha(current)
    state['final_input_sha256']=changed['counterfactual_input_sha256']=state['thermal']['input_sha256']=digest
    assert not review(chain,changed)['reporting_convention_verified']


@pytest.mark.parametrize('field',['physical_input_sha256','services_sha256'])
def test_rebinding_predictor_does_not_erase_a_foreign_raw_source_origin(chain,field):
    changed=deepcopy(chain[-1]);compiled=deepcopy(chain[1])
    compiled['pipeline_active_systems']['ahu']['actual'][field]='0'*64
    changed['active_counterfactual_witness']['active_design_sha256']=design.digest(compiled['pipeline_active_systems'])
    assert not review(chain,changed,compiled)['reporting_convention_verified']


@pytest.mark.parametrize('change',['air_temperature','daily_heat','source_gain','source_book_water','source_book_truncated','clock'])
def test_current_temperature_daily_energy_water_inventory_and_clock_tampering_rejected(chain,change):
    changed=deepcopy(chain[-1]);state=changed['active_counterfactual_witness']
    if change=='air_temperature':state['thermal']['hourly'][0]['zones']['Z1']['air_temperature_c']+=2.
    elif change=='daily_heat':changed['zones'][0]['daily'][0]['heating_without_interior_gains_kwh']+=.01
    elif change=='source_gain':changed['section_E']['audit']['source_ledger']['zones']['Z1']['sources_w']['equipment'][0]+=1.
    elif change=='source_book_water':state['applied_ahu_result']['zones']['Z1']['hourly'][0]['supply_humidity_ratio_kg_kg']+=.001
    elif change=='source_book_truncated':state['applied_ahu_result']['zones']['Z1']['hourly']=state['applied_ahu_result']['zones']['Z1']['hourly'][:1]
    else:
        compiled=deepcopy(chain[1]);compiled['actual'].zones[0].hours[744].hour_ending=2
        return_value=review(chain,changed,compiled)
        assert not return_value['reporting_convention_verified'];return
    assert not review(chain,changed)['reporting_convention_verified']


def test_an_inactive_source_cannot_claim_an_active_counterfactual_witness(chain):
    actual=deepcopy(chain[3]);raw=actual['physical_input'].model_dump(mode='json')
    for z in raw['zones']:z['active_ahu_supply']=None
    actual['physical_input']=epb_building.Building.model_validate(raw)
    digest=composition.physical_sha(actual['physical_input']);actual['thermal']['input_sha256']=digest
    changed=deepcopy(chain[-1]);changed['actual_input_sha256']=digest
    changed['section_E']['audit']['source_reconciliation']['actual_input_sha256']=digest
    changed['section_E']['audit']['source_ledger']['actual_input_sha256']=digest
    assert not review(chain,changed,actual=actual)['reporting_convention_verified']
