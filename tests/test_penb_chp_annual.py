"""Independent heat-led8760 source and electrical-bus witnesses.

The native thermal case is actually solved. Downstream plant requirements in
the four-hour dispatch witness are explicitly authored component ports, not
claims about an entire real building or a complete native service derivation.
"""
from copy import deepcopy
from fractions import Fraction as F
import hashlib,json,math
from pathlib import Path

import pytest

from backend import epb_building,penb_chp_annual as annual
from test_penb_chp import demand_request,BASIS
from test_penb_pipeline_technologies import native_case

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28/chp'
TARGET_SHA='6a07bd9f3c043208e5e2d2812796f9b692c9066873e3f61023da46b5219ca835'


def vector(*values):return list(values)+[0.]*(8760-len(values))


def profile(case,services,*,net=False,role='actual'):
    mapped={'actual':'actual','classification':'classification_reference','requirement':'requirement_reference'}[role]
    p=demand_request(net=net,role=mapped).profile.model_dump(mode='json')
    p['recoverable_zone_id']='Z1'
    return annual.AnnualCHP.model_validate(dict(method=annual.METHOD,system_id='authored-annual-CHP',
        source_basis=BASIS,role=role,physical_input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        services_sha256=annual.digest(services),period_id='synthetic2001',calendar='hourly_nonleap_local_standard_time_no_DST',
        clock_basis=BASIS,warmup='repeat_final_744_hours_of_same_year',profile=p,
        availability=[True]*4+[False]*8756,availability_basis=BASIS,
        controller='heat_led_continuous_standby_below_minimum_no_heat_store',controller_basis=BASIS,
        heat_service_priority=['dhw','heating'],
        generator_heat_boundary='current_generator_side_after_emission_distribution_and_storage',
        heat_requirements_basis=BASIS,all_heat_recipients_inside_assessed_building_basis=BASIS,
        electrical_service_priority=['lighting','ventilation','heating','dhw','cooling','humidity'],
        electrical_dispatch_basis=BASIS,electrical_dispatch_stage='usable_NET_CHP_before_PV_or_electric_storage',
        electrical_load_boundary='EPB_services_excluding_this_CHP_internal_auxiliaries',fuel_carrier='gas',fuel_carrier_basis=BASIS))


@pytest.fixture(scope='module')
def native():
    case=native_case();services=dict(zones={z.id:dict(residential=False) for z in case.zones})
    thermal=epb_building.calculate(case,include_hourly=True)
    return case,thermal,services


def operands(native):
    case,thermal,services=native
    loads={s:vector() for s in annual.USES}
    loads['lighting']=vector(.5,.1,0.,3.)
    loads['ventilation']=vector(0.,.2)
    loads['cooling']=vector(.5)
    return dict(case=case,thermal=thermal,services=services,role='actual',
        generator_heat_by_service=dict(heating=vector(2.,4.,.5,7.),dhw=vector(0.,2.,0.,3.)),
        electrical_load_by_service=loads,non_epb_load_kwh=vector())


def test_fraction_targets_are_source_first_and_immutable():
    p=OUT/'independent-targets-before-implementation001.json'
    assert hashlib.sha256(p.read_bytes()).hexdigest()==TARGET_SHA
    data=json.loads(p.read_text())
    assert data['created_before_implementation'] and not data['production_imported']
    assert data['legal_PENB_weighting_claimed'] is False


def test_real_native9504_to8760_annual_CHP_matches_Fraction_ports(native):
    case,thermal,services=native;p=profile(case,services);args=operands(native)
    before=p.model_dump_json();r=annual.calculate_annual_chp(p,**args)
    target=json.loads((OUT/'independent-targets-before-implementation001.json').read_text())
    mapping=dict(heat='useful_heat_output_kwh',electric='gross_or_NET_product_electricity_kwh',loss='source_generation_loss_kwh',
        fuel='fuel_input_source_basis_kwh',aux='external_generator_auxiliary_kwh',positive_net='usable_NET_electricity_kwh',
        deficit='generator_auxiliary_grid_input_kwh',own='EPB_self_use_kwh',export='physical_grid_export_kwh',
        building_grid='EPB_grid_input_kwh',heat_backup='backup_heat_required_kwh')
    for actual,wanted in zip(r['hourly'][:4],target['hourly']):
        assert actual['hour_of_year']==wanted['hour']
        for name,key in mapping.items():assert actual[key]==pytest.approx(float(F(wanted[name]))),(name,actual[key],wanted[name])
    for name,key in mapping.items():assert r['annual'][key]==pytest.approx(float(F(target['annual'][name])))
    assert len(r['hourly'])==8760 and all(h['hour_of_year']==i+1 for i,h in enumerate(r['hourly']))
    assert r['annual_heat_by_service_kwh']==pytest.approx(dict(heating=11.,dhw=5.))
    assert r['annual_backup_by_service_kwh']==pytest.approx(dict(heating=2.5,dhw=0.))
    assert r['annual']['recoverable_generation_loss_kwh']==pytest.approx(.8)
    assert sum(r['recoverable_generation_gain_w_by_zone']['Z1'])==pytest.approx(800.)
    assert r['hourly'][2]['controller_mode']=='below_minimum_standby_backup'
    assert r['hourly'][4]['controller_mode']=='deenergized'
    assert all(abs(h['electric_bus_balance_residual_kwh'])<1e-12 for h in r['hourly'])
    assert p.model_dump_json()==before
    assert r['Czech_delivered_energy_index'] is None and r['Czech_primary_energy_index'] is None
    assert r['reference_source_selection'] is None and not r['whole_PENB_verified'] and not r['can_issue']
    assert r['audit']['electricity_is_not_PV'] and r['audit']['all_CHP_fuel_retained_once']
    assert not r['audit']['weighted_export_credit_applied']
    assert r['gross_electric_output_kwh']==pytest.approx(5.) and r['net_product_electric_output_kwh'] is None
    (OUT/'annual-native-witness-summary001.json').write_text(json.dumps({k:r[k] for k in ['method','role','annual',
        'annual_heat_by_service_kwh','annual_backup_by_service_kwh','audit','source_profile_sha256','physical_input_sha256',
        'services_sha256','current_downstream_ports_sha256','Czech_delivered_energy_index','Czech_primary_energy_index']},indent=2)+'\n')


def test_generator_aux_deficit_and_non_EPB_are_separate_physical_ports(native):
    p=profile(native[0],native[2]);args=operands(native);args['non_epb_load_kwh'][1]=2.
    r=annual.calculate_annual_chp(p,**args)
    h=r['hourly'][1]
    assert h['EPB_self_use_kwh']==pytest.approx(.3)
    assert h['non_EPB_self_use_kwh']==pytest.approx(1.55)
    assert h['physical_grid_export_kwh']==pytest.approx(0.)
    assert h['non_EPB_grid_input_kwh']==pytest.approx(.45)
    assert r['hourly'][2]['generator_auxiliary_grid_input_kwh']==pytest.approx(.02)
    assert r['hourly'][2]['EPB_grid_input_kwh']==0.
    assert r['hourly'][2]['total_grid_input_kwh']==pytest.approx(.02)


def test_NET_product_never_gets_unknown_gross_or_active_auxiliary_fabricated(native):
    p=profile(native[0],native[2],net=True);r=annual.calculate_annual_chp(p,**operands(native))
    assert r['gross_electric_output_kwh'] is None
    assert all(h['gross_electric_output_kwh'] is None for h in r['hourly'])
    assert r['net_product_electric_output_kwh']==pytest.approx(4.6)
    assert r['annual']['external_generator_auxiliary_kwh']==pytest.approx(.02)
    assert r['annual']['fuel_input_source_basis_kwh']==pytest.approx(26.45)
    assert r['annual']['usable_NET_electricity_kwh']==pytest.approx(4.6)


def test_deenergized_source_never_delivers_heat_electricity_or_room_losses(native):
    p=profile(native[0],native[2]);p.availability=[False]*8760
    r=annual.calculate_annual_chp(p,**operands(native))
    for key in ['fuel_input_lhv_kwh','useful_heat_output_kwh','external_generator_auxiliary_kwh','recoverable_generation_loss_kwh']:
        assert r['annual'][key]==0.
    assert r['annual']['backup_heat_required_kwh']==pytest.approx(18.5)
    assert r['annual']['total_grid_input_kwh']==pytest.approx(4.3)


def test_fuel_HHV_is_retained_and_converted_once_with_source_ratio(native):
    p=profile(native[0],native[2]);p.profile.fuel_energy_basis='gross_calorific_value'
    p.fuel_hhv_lhv_ratio=1.1;p.fuel_conversion_basis=annual.Basis.model_validate(BASIS)
    r=annual.calculate_annual_chp(p,**operands(native))
    assert r['annual']['fuel_input_source_basis_kwh']==pytest.approx(26.45)
    assert r['annual']['fuel_input_lhv_kwh']==pytest.approx(float(F(529,22)))
    assert r['fuel_conversion']['conversion_factor']==pytest.approx(10/11)
    assert r['original_fuel_energy_basis']=='gross_calorific_value'


def test_all8760_hours_at_independent_declared_product_point(native):
    p=profile(native[0],native[2]);p.availability=[True]*8760;args=operands(native)
    args['generator_heat_by_service']=dict(dhw=[4.]*8760,heating=[0.]*8760)
    args['electrical_load_by_service']={s:[.5 if s=='lighting' else 0.]*8760 for s in annual.USES}
    args['non_epb_load_kwh']=[.5]*8760
    r=annual.calculate_annual_chp(p,**args)
    for key,expected in dict(fuel_input_lhv_kwh=8*8760,useful_heat_output_kwh=4*8760,
            gross_or_NET_product_electricity_kwh=2*8760,external_generator_auxiliary_kwh=F(1,10)*8760,
            usable_NET_electricity_kwh=F(19,10)*8760,EPB_self_use_kwh=F(1,2)*8760,
            non_EPB_self_use_kwh=F(1,2)*8760,physical_grid_export_kwh=F(9,10)*8760,
            total_grid_input_kwh=0,backup_heat_required_kwh=0,recoverable_generation_loss_kwh=F(1,5)*8760).items():
        assert r['annual'][key]==pytest.approx(float(expected))
    assert all(row['controller_mode']=='continuous' for row in r['hourly'])


def test_exact_full_request_never_invents_one_ULP_backup_after_DHW_priority(native):
    p=profile(native[0],native[2]);args=operands(native)
    # Captured actual main-calculator hour6, before the allocation fix:
    # fsum(H,TV) == sourceQ, but sourceQ-TV was one ULP below original H.
    dhw=.06054999999999999;heating=1.6226146070250785
    need=math.fsum([dhw,heating])
    assert need==1.6831646070250783 and need-dhw<heating
    args['generator_heat_by_service']=dict(dhw=vector(dhw),heating=vector(heating))
    r=annual.calculate_annual_chp(p,**args);h=r['hourly'][0]
    assert h['useful_heat_output_kwh']==h['requested_generator_heat_kwh']==need
    assert h['heat_by_service_kwh']==dict(dhw=dhw,heating=heating)
    assert h['backup_by_service_kwh']==dict(dhw=0.,heating=0.)
    assert r['annual']['backup_heat_required_kwh']==0.


def test_true_one_ULP_capacity_shortfall_is_not_clipped_by_full_request_fix(native):
    p=profile(native[0],native[2]);args=operands(native)
    need=math.nextafter(8.,math.inf)
    args['generator_heat_by_service']=dict(dhw=vector(0.),heating=vector(need))
    r=annual.calculate_annual_chp(p,**args);h=r['hourly'][0]
    assert h['useful_heat_output_kwh']==8. and h['requested_generator_heat_kwh']==need
    assert h['backup_by_service_kwh']['heating']==need-8.>0.


@pytest.mark.parametrize('role',['classification','requirement'])
def test_reference_call_requires_own_explicit_source_profile(native,role):
    p=profile(native[0],native[2],role=role);args=operands(native);args['role']=role
    r=annual.calculate_annual_chp(p,**args);assert r['role']==role
    assert r['reference_source_selection'] is None
    args['role']='actual'
    with pytest.raises(ValueError,match='role'):annual.calculate_annual_chp(p,**args)


@pytest.mark.parametrize('change',['availability_integer','missing_priority','duplicate_priority','missing_electric_priority',
    'HHV_without_ratio','LHV_with_ratio','unknown_calendar','product_role'])
def test_explicit_control_boundary_and_role_guards(native,change):
    p=profile(native[0],native[2]).model_dump(mode='json')
    if change=='availability_integer':p['availability'][0]=1
    elif change=='missing_priority':p.pop('heat_service_priority')
    elif change=='duplicate_priority':p['heat_service_priority']=['heating','heating']
    elif change=='missing_electric_priority':p['electrical_service_priority'].pop()
    elif change=='HHV_without_ratio':p['profile']['fuel_energy_basis']='gross_calorific_value'
    elif change=='LHV_with_ratio':p['fuel_hhv_lhv_ratio']=1.1
    elif change=='unknown_calendar':p['calendar']='DST'
    else:p['profile']['role']='classification_reference'
    with pytest.raises(ValueError):annual.AnnualCHP.model_validate(p)


@pytest.mark.parametrize('change',['profile_hash','native_hash','services','role','hours','warmup','engine','power_boolean',
    'annual_total','missing_room','foreign_gain_room'])
def test_current_physical_source_clock_binding_guards(native,change):
    p=profile(native[0],native[2]);args=deepcopy(operands(native))
    if change=='profile_hash':p.physical_input_sha256='a'*64
    elif change=='native_hash':args['thermal']['input_sha256']='b'*64
    elif change=='services':args['services']['new_foreign_parameter']=True
    elif change=='role':args['role']='classification'
    elif change=='hours':args['thermal']['hourly'].pop()
    elif change=='warmup':
        args['case'].zones[0].hours[0].temperature_c+=1
        p.physical_input_sha256=hashlib.sha256(args['case'].model_dump_json().encode()).hexdigest()
        args['thermal']['input_sha256']=p.physical_input_sha256
    elif change=='engine':args['thermal']['engine']='obsolete'
    elif change=='power_boolean':args['thermal']['hourly'][0]['zones']['Z1']['power_w']=False
    elif change=='annual_total':args['thermal']['annual_heating_need_kwh']+=1.
    elif change=='missing_room':args['thermal']['hourly'][0]['zones'].pop('Z1')
    else:p.profile.recoverable_zone_id='not-a-physical-room'
    with pytest.raises(ValueError):annual.calculate_annual_chp(p,**args)


@pytest.mark.parametrize('change',['heat_boolean','heat_nan','heat_negative','electric_inf','missing_service','extra_heat',
    'heat_clock','other_clock','text_energy'])
def test_downstream_consumption_books_cannot_silently_infer_or_repair_values(native,change):
    p=profile(native[0],native[2]);args=operands(native)
    if change=='heat_boolean':args['generator_heat_by_service']['heating'][0]=True
    elif change=='heat_nan':args['generator_heat_by_service']['heating'][0]=float('nan')
    elif change=='heat_negative':args['generator_heat_by_service']['heating'][0]=-1.
    elif change=='electric_inf':args['electrical_load_by_service']['lighting'][0]=float('inf')
    elif change=='missing_service':args['electrical_load_by_service'].pop('lighting')
    elif change=='extra_heat':args['generator_heat_by_service']['unknown']=vector()
    elif change=='heat_clock':args['generator_heat_by_service']['heating'].pop()
    elif change=='other_clock':args['non_epb_load_kwh'].pop()
    else:args['electrical_load_by_service']['lighting'][0]='1'
    with pytest.raises(ValueError):annual.calculate_annual_chp(p,**args)


def test_fresh_recalculation_rejects_mutated_physical_result(native):
    p=profile(native[0],native[2]);args=operands(native);r=annual.calculate_annual_chp(p,**args)
    proof=annual.verify_annual_result(p,result=r,**args)
    assert proof['physical_annual_result_reproduced'] and not proof['national_accounting_or_complete_PENB_accepted']
    r['hourly'][1]['physical_grid_export_kwh']+=.01
    with pytest.raises(ValueError,match='differs'):annual.verify_annual_result(p,result=r,**args)
