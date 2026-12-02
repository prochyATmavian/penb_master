"""Native9504→8760 cooling chain against a source-first Fraction witness."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import json
from pathlib import Path

import pytest

from backend import epb_building,penb_pipeline_technologies as core
from backend import penb_cooling_network as network

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-pipeline-2026-10-28/chp-district'
WITNESS_SHA='f64f635dd1ded0b2434cf83fa52c9ae053155ee439262394ad0205364b0bca93'


def basis(label):
    return dict(title='Authored annual cooling test '+label,edition='synthetic2026',
        sha256=hashlib.sha256(label.encode()).hexdigest(),locator='Synthetic source operand '+label)


def native_case():
    months=[12]*744+[m for m,n in enumerate([744,672,744,720,744,720,744,744,720,744,720,744],1) for _ in range(n)]
    zones=[]
    for index,gain in enumerate([4000.,2000.]):
        hours=[dict(month=m,hour_ending=i%24+1,temperature_c=35.,irradiation_w_m2={'none':0.},
            heating_setpoint_c=20.,cooling_setpoint_c=26.,airflow_m3_h=0.,
            internal_gains_w=gain if i in (744,745) else 0.,heating_enabled=False,
            cooling_enabled=i in (744,745)) for i,m in enumerate(months)]
        surface=dict(id='adiabatic-face',kind='opaque',boundary='adiabatic',area_m2=10.,
            resistance_m2k_w=1.,capacity_j_m2k=0.,mass_class='D',solar_absorptance=0.,
            window_solar_transmittance=0.,solar_plane='none',hci_w_m2k=2.5,hri_w_m2k=5.13,
            hce_w_m2k=0.,hre_w_m2k=0.,sky_view=0.)
        zones.append(dict(id=f'Z{index+1}',name='Analytic isolated room',method='EPB-Center-3.00-research',
            scope='single_zone_sensible_with_slab_and_internal_mass',source_basis=basis('room'),
            solar_data_policy='nonnegative',floor_area_m2=20.,air_furniture_capacity_j_m2k=10000.,
            air_capacity_wh_m3k=.34,internal_convective_fraction=1.,solar_convective_fraction=1.,
            heating_convective_fraction=1.,cooling_convective_fraction=1.,heating_capacity_w=0.,
            cooling_capacity_w=10000.,thermal_bridges_w_k=0.,sky_temperature_difference_k=0.,
            initial_temperature_c=26.,warmup_hours=744,surfaces=[surface],hours=hours))
    return epb_building.Building.model_validate(dict(name='Native analytic cooling sources',
        method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',
        source_basis=basis('building'),zones=zones,partition_coupling='uncoupled_iso52016'))


def controls(active):
    return dict(source_basis=basis('external-controls'),ownership_basis=basis('control-ownership'),
        control_powers_kw=[.04],controls_operation_fraction=.5 if active else 0.,
        boundary='only_external_controls_not_already_in_product_EER',
        external_rejection_device='absent_internal_condenser_fans_in_product_EER',
        external_heat_rejection_distribution='absent')


def profile(case,services):
    room=[]
    for z in case.zones:
        room.append(dict(zone_id=z.id,source_basis=basis(z.id),emission_basis=basis(z.id+'-emission'),
            emission_loss_kwh=[1.,1.]+[0.]*8758,
            emission_auxiliary_kwh=[.15,.15]+[0.]*8758))
    return core.AnnualCooling.model_validate(dict(method=core.METHOD,system_id='cooling-source',
        source_basis=basis('system'),network_method_selection_basis=basis('network-selection'),
        generation_method_selection_basis=basis('generation-selection'),role='actual',
        physical_input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        services_sha256=network.digest(services),period_id='2001-synthetic-year',
        calendar='hourly_nonleap_local_standard_time_no_DST',clock_basis=basis('calendar'),
        warmup='repeat_final_744_hours_of_same_year',
        network=dict(kind='water_constant',source_basis=basis('water-network'),control_basis=basis('constant-water-control'),
            factor_basis=basis('additive-factors'),generator_control='CONST',distribution_control='CONST',
            generator_setpoint_c=7.,distribution_setpoint_c=8.,distribution_loss_factor=.1,
            distribution_auxiliary_factor=.05,auxiliary_to_water_fraction=.75,
            auxiliary_water_heat_basis=basis('pump-water-heat')),
        compressor=dict(source_basis=basis('product'),performance_basis=basis('EN14511'),
            validity_basis=basis('product-domain'),performance_route='EN14511_nominal_EER_Eq20c',
            heat_rejection='AIR_C_COND',rated_eer=3.,rated_capacity_kw=10.,
            rated_evaporator_outlet_c=7.,rated_condenser_inlet_c=35.,capacity_correction_k=0.,
            capacity_correction_basis=basis('explicit-capacity-correction'),minimum_ambient_c=10.,
            maximum_ambient_c=50.,minimum_outlet_c=5.,maximum_outlet_c=28.,minimum_condenser_inlet_c=20.,
            electricity_boundary='product_input_includes_integrated_condenser_fans_and_controls'),
        rooms=room,AHU_result_sha256={},
        operations=[dict(hour_of_year=i+1,source_basis=basis('weather'),dispatch_basis=basis('external-assignment'),
            operation_basis=basis('external-operation-clock'),assigned_before_operation_kwh=9.1 if i<2 else 0.,
            operation_fraction=1. if i==0 else .5 if i==1 else 0.,auxiliary=controls(i<2)) for i in range(8760)]))


@pytest.fixture(scope='module')
def chain():
    case=native_case();services=dict(zones={'Z1':dict(residential=False),'Z2':dict(residential=False)})
    thermal=epb_building.calculate(case,include_hourly=True)
    cfg=profile(case,services)
    result=core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role='actual')
    return cfg,case,thermal,services,result


def test_independent_witness_exists_before_production_and_has_not_moved():
    p=OUT/'annual-cooling-contract-before-implementation001.json'
    assert hashlib.sha256(p.read_bytes()).hexdigest()==WITNESS_SHA
    w=json.loads(p.read_text())
    assert w['created_before_implementation'] and not w['production_imported']
    assert not w['production_outputs_used_to_define_targets']


def test_native_9504_to_8760_network_compressor_chain_matches_independent_fraction(chain):
    cfg,case,thermal,services,r=chain
    w=json.loads((OUT/'annual-cooling-contract-before-implementation001.json').read_text())['witness']
    assert [row['hour_of_year'] for row in r['hourly']]==list(range(1,8761))
    assert all(abs(thermal['hourly'][i]['zones'][z]['power_w']+q)<1e-7
        for i in (0,1) for z,q in [('Z1',4000.),('Z2',2000.)])
    assert r['audit']['source_native_input_hours']==9504 and r['audit']['warmup_hours_checked']==744
    mapping={'room_need_kwh':'requested_room','generator_required_heat_kwh':'generator_request',
        'generator_removed_heat_kwh':'removed_generator','compressor_electricity_kwh':'compressor_electricity',
        'external_generation_auxiliary_kwh':'external_controls','distribution_auxiliary_kwh':'distribution_auxiliary',
        'emission_auxiliary_kwh':'emission_auxiliary','electricity_kwh':'total_electricity','unmet_room_need_kwh':'unmet_room'}
    for key,target in mapping.items():assert r['annual'][key]==pytest.approx(float(F(w['annual'][target])),abs=2e-8)
    assert r['annual']['electricity_kwh']==pytest.approx(5.99,abs=2e-8)
    assert r['hourly'][1]['operation_fraction']==.5
    assert r['hourly'][1]['zone_extracted_kwh']['Z1']==pytest.approx(2.)
    assert r['hourly'][1]['unmet_zone_sensible_kwh']['Z1']==pytest.approx(2.)
    assert r['hourly'][2]['eer'] is None and r['hourly'][2]['electricity_kwh']==0.
    assert r['monthly'][0]['electricity_kwh']==pytest.approx(r['annual']['electricity_kwh'],abs=2e-8)
    assert all(m['electricity_kwh']==0. for m in r['monthly'][1:])
    assert r['binding']['services_sha256']==network.digest(services)
    assert r['binding']['thermal_hourly_sha256']==network.digest(thermal['hourly'])
    assert not any('accepted' in k or k=='can_issue' for k in r)


@pytest.mark.parametrize('change',['profile_hash','thermal_hash','engine','revision','rows','thermal_power',
    'annual_total','zone_total','role','services','warmup','disabled','room_capacity'])
def test_stale_wrong_context_or_incomplete_native_data_never_falls_back(chain,change):
    cfg,case,thermal,services,_=chain
    cfg=cfg.model_copy(deep=True);case=case.model_copy(deep=True)
    thermal=deepcopy(thermal);services=deepcopy(services);role='actual'
    if change=='profile_hash':cfg.physical_input_sha256='1'*64
    elif change=='thermal_hash':thermal['input_sha256']='2'*64
    elif change=='engine':thermal['engine']='old-engine'
    elif change=='revision':thermal['implementation_sha256']='3'*64
    elif change=='rows':thermal['hourly'].pop()
    elif change=='thermal_power':thermal['hourly'][0]['zones']['Z1']['power_w']=False
    elif change=='annual_total':thermal['annual_cooling_need_kwh']+=1.
    elif change=='zone_total':thermal['zones'][0]['annual_cooling_need_kwh']+=1.
    elif change=='role':role='classification'
    elif change=='services':services['zones']['Z1']['residential']=True
    else:
        if change=='warmup':case.zones[0].hours[0].temperature_c=36.
        elif change=='disabled':case.zones[0].hours[744].cooling_enabled=False
        else:case.zones[0].cooling_capacity_w=1000.
        cfg.physical_input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
        thermal['input_sha256']=cfg.physical_input_sha256
    with pytest.raises(ValueError):core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role=role)


@pytest.mark.parametrize('change',['missing_operation','duplicate_operation','boolean_operation','missing_dispatch',
    'boolean_emission','missing_emission','missing_capacity','unknown_zone','duplicate_zone','source_capacity',
    'assignment_above_demand','no_assignment_default','zero_fop_no_double','extra_AHU'])
def test_explicit_inputs_capacity_and_ownership_guards(chain,change):
    cfg,case,thermal,services,_=chain;cfg=cfg.model_dump(mode='python')
    if change=='missing_operation':cfg['operations'].pop()
    elif change=='duplicate_operation':cfg['operations'][1]['hour_of_year']=1
    elif change=='boolean_operation':cfg['operations'][0]['operation_fraction']=False
    elif change=='missing_dispatch':del cfg['operations'][0]['dispatch_basis']
    elif change=='boolean_emission':cfg['rooms'][0]['emission_loss_kwh'][0]=True
    elif change=='missing_emission':cfg['rooms'][0]['emission_auxiliary_kwh'].pop()
    elif change=='missing_capacity':del cfg['compressor']['rated_capacity_kw']
    elif change=='unknown_zone':cfg['rooms'][0]['zone_id']='unseen-room'
    elif change=='duplicate_zone':cfg['rooms'][1]['zone_id']='Z1'
    elif change=='source_capacity':cfg['compressor']['rated_capacity_kw']=1.
    elif change=='assignment_above_demand':cfg['operations'][0]['assigned_before_operation_kwh']=10.
    elif change=='no_assignment_default':del cfg['operations'][0]['assigned_before_operation_kwh']
    elif change=='zero_fop_no_double':cfg['operations'][0]['operation_fraction']=0.;cfg['operations'][0]['assigned_before_operation_kwh']=10.1
    else:cfg['AHU_result_sha256']={'unseen-AHU':'e'*64}
    with pytest.raises(ValueError):core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role='actual')


def test_same_year_service_and_operation_hashes_change_with_fresh_current_inputs(chain):
    cfg,case,thermal,services,old=chain
    cfg=cfg.model_copy(deep=True)
    cfg.operations[1].operation_fraction=1.
    r=core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role='actual')
    assert r['annual']['generator_removed_heat_kwh']==pytest.approx(18.2)
    assert r['annual']['unmet_room_need_kwh']==pytest.approx(0.,abs=1e-8)
    assert r['binding']['profile_sha256']!=old['binding']['profile_sha256']
    assert r['hourly'][1]['generation_input_sha256']!=old['hourly'][1]['generation_input_sha256']
    assert r['hourly'][1]['network_request_sha256']==old['hourly'][1]['network_request_sha256']


def test_DX_single_room_uses_real_room_setpoint_and_separate_auxiliaries(chain):
    cfg,case,thermal,services,_=chain;cfg=cfg.model_dump(mode='python')
    cfg['rooms']=cfg['rooms'][:1]
    cfg['network']=dict(kind='direct_expansion_room',source_basis=basis('DX'),control_basis=basis('DX-control'),room_cooling_setpoint_c=26.)
    cfg['compressor'].update(rated_evaporator_outlet_c=26.,minimum_outlet_c=20.)
    cfg['operations'][0]['assigned_before_operation_kwh']=5.
    cfg['operations'][1]['assigned_before_operation_kwh']=5.
    r=core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role='actual')
    assert r['annual']['generator_removed_heat_kwh']==7.5
    assert r['annual']['compressor_electricity_kwh']==pytest.approx(2.5)
    assert r['annual']['electricity_kwh']==pytest.approx(2.84)
    assert r['audit']['unserved_physical_zone_ids']==['Z2']
    cfg['network']['room_cooling_setpoint_c']=25.
    with pytest.raises(ValueError,match='setpoint'):core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role='actual')


@pytest.mark.parametrize('role',['classification','requirement'])
def test_separate_current_reference_role_never_inherits_an_actual_label(chain,role):
    cfg,case,thermal,services,_=chain;cfg=cfg.model_copy(deep=True);cfg.role=role
    r=core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role=role)
    assert r['role']==role
    assert r['annual']['electricity_kwh']==pytest.approx(5.99,abs=2e-8)
    with pytest.raises(ValueError,match='server-selected'):core.calculate_annual_cooling(cfg,case=case,thermal=thermal,services=services,role='actual')


def external_AHU(cfg):
    return core.ExternalAHUCoolingResult.model_validate(dict(ahu_id='AHU1',source_basis=basis('actual-AHU-exchange'),
        source_calculation_method='External source-defined M5-8 test result',thermal_coupling_basis=basis('native-supply-boundary'),
        load_boundary='actual_AHU_cooling_exchange_from_M5_8_not_room_need',
        **{key:getattr(cfg,key) for key in ('role','physical_input_sha256','services_sha256','period_id','calendar')},
        interval_seconds=3600,served_zone_ids=['Z1','Z2'],
        hourly=[dict(hour_of_year=i+1,required_thermal_kwh=4. if i<2 else 0.) for i in range(8760)]))


def test_DX_AHU_requires_actual_source_result_and_never_uses_room_need_as_coil_load(chain):
    cfg,case,thermal,services,_=chain;cfg=cfg.model_copy(deep=True)
    ahu=external_AHU(cfg);raw=cfg.model_dump(mode='python');raw['rooms']=[]
    raw['network']=dict(kind='direct_expansion_AHU',source_basis=basis('DX-AHU'),control_basis=basis('AHU-control'),ahu_supply_required_c=7.)
    raw['AHU_result_sha256']={'AHU1':network.digest(ahu.model_dump(mode='json'))}
    raw['operations'][0]['assigned_before_operation_kwh']=4.
    raw['operations'][1]['assigned_before_operation_kwh']=4.
    with pytest.raises(ValueError,match='requires its own'):core.calculate_annual_cooling(raw,case=case,thermal=thermal,services=services,role='actual')
    r=core.calculate_annual_cooling(raw,case=case,thermal=thermal,services=services,role='actual',ahu_results=[ahu])
    assert r['annual']['room_need_kwh']==0.
    assert r['annual']['AHU_need_kwh']==8.
    assert r['annual']['generator_removed_heat_kwh']==6.
    assert r['annual']['unmet_AHU_need_kwh']==2.
    assert r['annual']['electricity_kwh']==pytest.approx(2.04)
    ahu.hourly[0].required_thermal_kwh=3.
    with pytest.raises(ValueError,match='result hash'):core.calculate_annual_cooling(raw,case=case,thermal=thermal,services=services,role='actual',ahu_results=[ahu])
