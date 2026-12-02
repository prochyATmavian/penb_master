"""Independent signed supply circuit on retained D2 solid partitions.

Whole9504/8760 component recurrences, no building/PENB/vendor acceptance.
Each zone's all-outdoor AHU is independent; no shared ducts/air transfers
or pressure/moisture network is inferred.
"""
from copy import deepcopy
import hashlib
import pytest
from backend import epb_building as b,penb_active_ahu_models as port,penb_active_ahu_annual as annual
from test_epb_building import analytic_case,BASIS
from test_penb_active_ahu_annual import profile


def physical():
    case=analytic_case();case.partition_coupling='annex_d_previous_surface'
    return b.Building.model_validate(case.model_dump(mode='python'))


def bound(z,temperature,gain):
    return dict(method='freshly-calculated-active-AHU-signed-supply-v1',source_basis=BASIS,
        thermal_iteration_basis=BASIS,role='actual',zone_id=z.id,
        climate_sha256=port.climate_signature(z.hours[744:]),
        source_profile_sha256='a'*64,upstream_result_sha256='b'*64,
        calendar='hourly_nonleap_local_standard_time_no_DST',warmup='repeat_final_744_hours_of_same_year',
        supply_temperature_c=[float(temperature)]*8760,
        eligible_flow_m3_h=[10/.34]*8760,unrecovered_flow_m3_h=[0.]*8760,
        additional_room_convective_gain_w=[float(gain)]*8760,
        fan_energy_accounting='existing_ventilation_ledger_once',active_treatment=True)


@pytest.fixture(scope='module')
def executed():
    case=physical();raw=case.model_dump(mode='json')
    for z,temperature,gain in zip(raw['zones'],[10.,-5.],[-5.,10.]):
        native=next(x for x in case.zones if x.id==z['id'])
        z['active_ahu_supply']=bound(native,temperature,gain)
    case=b.Building.model_validate(raw);before=case.model_dump_json()
    result=b.calculate(case,include_hourly=True)
    assert case.model_dump_json()==before
    return case,result


def test_every_hour_matches_independent_two_room_air_and_solid_circuit(executed):
    case,out=executed
    # Original face/air states for controlled operative20/16:
    # air61/3,47/3; opaque surface59/3,49/3; heating220/140W.
    # Retained Hve10W/K: firstAHU +100W minus5W ->95W;
    # secondAHU -50W plus10W ->-40W. Thus125W and180W.
    assert len(out['partitions'])==1 and out['partitions'][0]['area_m2']==10.
    for h in out['hourly']:
        for zid,power,air in [('Z1',125.,61/3),('Z2',180.,47/3)]:
            assert h['zones'][zid]['power_w']==pytest.approx(power,abs=1e-7)
            assert h['zones'][zid]['air_temperature_c']==pytest.approx(air,abs=1e-8)
    assert out['annual_heating_need_kwh']==pytest.approx(.305*8760,abs=1e-7)
    assert out['maximum_local_zone_balance_error_w']<1e-7
    assert out['maximum_whole_zone_balance_error_w']<1e-7
    assert out['annual_balance']['external_boundary_net_kwh']==pytest.approx(-.305*8760,abs=1e-7)
    for zid,forcing,direct in [('Z1',.095,-.005),('Z2',-.040,.010)]:
        audit=out['active_ahu_supply_audit'][zid]
        assert audit['hours']==8760
        assert audit['total_active_forcing_kwh']==pytest.approx(forcing*8760,abs=1e-7)
        assert audit['direct_room_convective_heat_kwh']==pytest.approx(direct*8760,abs=1e-7)
    assert not out['can_issue']


def prediction(case):
    services=dict(zones={z.id:dict(volume_m3=100.,residential=False,mechanical_ventilation=True,
        mechanical_flow_m3_h=[10/.34]*8760,outdoor_flow_m3_h=[10/.34]*8760,
        fan_count=2,fan_sfp_ws_m3=800.)for z in case.zones})
    p=profile(case,services,unrecovered_flow_m3_h=[0.]*8760)
    raw=p.model_dump(mode='json');second=deepcopy(raw['zones'][0]);second['zone_id']='Z2'
    second['supply_target_temperature_c']=[16.]*8760;raw['zones'].append(second)
    return annual.AnnualAHU.model_validate(raw),services


def test_two_actual_zone_predictors_consume_exact_current_D2_temperatures(executed):
    case,thermal=executed;p,s=prediction(case)
    out=annual.calculate(p,case=case,thermal=thermal,services=s,role='actual')
    assert set(out['zones'])=={'Z1','Z2'}and set(out['bound_supply_by_zone'])=={'Z1','Z2'}
    assert all(z['moisture_steps']==9504 for z in out['zones'].values())
    assert out['all_requested_states_met']
    for zid,target,tair in [('Z1',20.,61/3),('Z2',16.,47/3)]:
        # Separate independent cp/rho heat coil; don't reuse sensed room
        # ideal load as the coil load. Recovery inlet is half actual air.
        expected=1.204*(10/.34)*.000279*(target-tair*.5)
        assert out['zones'][zid]['annual']['served_heating_kwh']==pytest.approx(expected*8760,abs=1e-6)
        assert out['zones'][zid]['annual']['maximum_water_balance_residual_kg']<1e-12
    assert not out['can_issue']and not out['full_PENB_accepted']


def test_D2_predictor_cannot_borrow_a_different_engine_or_source_fingerprint(executed):
    case,thermal=executed;p,s=prediction(case)
    for key,value in [('implementation_sha256','0'*64),('engine',b.VERSION),('input_sha256','0'*64)]:
        wrong=dict(thermal);wrong[key]=value
        with pytest.raises(ValueError):annual.calculate(p,case=case,thermal=wrong,services=s,role='actual')


def test_duplicate_recovery_and_unmodeled_air_moisture_cannot_enter_D2(executed):
    case,_=executed
    raw=case.model_dump(mode='json');raw['zones'][0]['ventilation_heat_recovery']=dict(source_basis=BASIS,
        sensible_efficiency=.5,extract_temperature_basis='current_air')
    with pytest.raises(ValueError):b.Building.model_validate(raw)
    raw=case.model_dump(mode='json');raw['air_links']=[dict(id='mix',zone_a='Z1',zone_b='Z2',
        flow_m3_h=1.,air_capacity_wh_m3k=.34,source_basis=BASIS)]
    with pytest.raises(ValueError):b.Building.model_validate(raw)
