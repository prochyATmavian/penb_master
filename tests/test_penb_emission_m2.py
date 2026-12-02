"""One real pairedM2 test against a reduced steady-state circuit, no vendor fit."""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib
import pytest
from backend import epb_building as m2,penb_emission_m2 as bridge
from backend import penb_emission15316 as emission

BASIS=dict(title='Source-owned analytic outdoor circuit for equivalent-temperature emission',
    edition='2026-10-29',locator='10m2 zero-C glazing; R1, interior h2.5, exterior h10; ventilation0, gains0, Top target20',sha256='c'*64)


def request():
    annual=[]
    for i in range(8760):
        d=datetime(2001,1,1)+timedelta(hours=i)
        annual.append(dict(month=d.month,hour_ending=d.hour+1,temperature_c=0.,
            irradiation_w_m2={'outside':0.},heating_setpoint_c=20.,cooling_setpoint_c=28.,
            heating_enabled=True,cooling_enabled=False,airflow_m3_h=0.,internal_gains_w=0.))
    physical=m2.Building.model_validate(dict(name='Emission steady-state source circuit',
        method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',source_basis=BASIS,
        partition_coupling='uncoupled_iso52016',zones=[dict(id='Z1',name='Analytic room',
            method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass',
            source_basis=BASIS,solar_data_policy='nonnegative',floor_area_m2=20.,air_furniture_capacity_j_m2k=10000.,
            air_capacity_wh_m3k=.34,internal_convective_fraction=1.,solar_convective_fraction=1.,
            heating_convective_fraction=1.,cooling_convective_fraction=1.,heating_capacity_w=1000.,cooling_capacity_w=0.,
            thermal_bridges_w_k=0.,sky_temperature_difference_k=0.,initial_temperature_c=20.,warmup_hours=744,
            surfaces=[dict(id='outside',kind='window',boundary='outdoors',area_m2=10.,resistance_m2k_w=1.,
                capacity_j_m2k=0.,mass_class='D',hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=10.,hre_w_m2k=0.,solar_plane='outside',
                solar_absorptance=0.,window_solar_transmittance=0.,sky_view=0.)],
            hours=deepcopy(annual[-744:])+annual)]))
    spec=dict(method='CSN-EN15316-2:2018-hourly-heating-Eq16-29',source_basis=BASIS,
        zone_id='Z1',role='actual',period_id='analytic-standard-year',
        base_m2_input_sha256=bridge.native_sha(physical),hours=list(range(1,8761)),
        original_heating_setpoint_c=[20.]*8760,
        corrections=dict(source_basis=BASIS,stratification_k=.5,control_accuracy_k=.7,
            control_source='certified_product_CA',radiation_k=0.,hydraulic_imbalance_k=.2,
            room_automation_k=-.1,embedded_k=.4,intermittent_emitter_k=0.,intermittent_control_k=0.),
        nominal_useful_output_kw=1.,convective_fraction=1.,convective_fraction_basis=BASIS)
    return bridge.Request(method=bridge.METHOD,source_basis=BASIS,physical=physical,
        emission=emission.HourlySetpointRequest.model_validate(spec),auxiliary_absence_basis=BASIS)


def test_real_two_pass_native_M2_against_independent_operative_circuit():
    req=request();before=req.physical.model_dump_json()
    out=bridge.calculate(req)
    # One uniform interior surface exchanges zero NET longwave with itself.
    # Rtot=1+.1+.4=1.5. Ts/Tair=1.1/1.5, Top/Tair=13/15.
    # H(Top)= (10/1.5)*(15/13)=100/13 W/K. Thus Qbase/yr,
    # Qinc/yr and embeddedheat come from this independent steady reduction.
    expected_base=20.*100/13*8.760
    expected_inc=21.3*100/13*8.760
    expected_input=21.7*100/13*8.760
    assert out['thermal_results']['original']['annual_heating_need_kwh']==pytest.approx(expected_base,abs=1e-7)
    assert out['thermal_results']['adjusted']['annual_heating_need_kwh']==pytest.approx(expected_inc,abs=1e-7)
    assert out['emission']['totals']['required_emission_input_kwh']==pytest.approx(expected_input,abs=1e-7)
    assert out['source_receipt']['native_M2_calls']==2
    assert out['source_receipt']['only_heating_setpoints_changed']
    assert out['source_receipt']['adjusted_target_not_attained_hours']==0
    assert req.physical.model_dump_json()==before


def test_air_target_emission_uses_air_circuit_and_does_not_claim_false_comfort_failure():
    from backend.penb_temperature_control import TemperatureControl,heating_attainment
    req=request();req.physical.zones[0].temperature_control=TemperatureControl(kind='air',source_basis=BASIS)
    req.emission.base_m2_input_sha256=bridge.native_sha(req.physical)
    before=req.physical.model_dump_json();out=bridge.calculate(req)
    # Independent air circuit H=10/(1+.1+.4)=20/3W/K. The real
    # operative temperature is13/15 of air and stays a distinct output.
    assert out['thermal_results']['original']['annual_heating_need_kwh']==pytest.approx(20.*20/3*8.760,abs=1e-7)
    assert out['emission']['totals']['required_emission_input_kwh']==pytest.approx(21.7*20/3*8.760,abs=1e-7)
    assert out['source_receipt']['adjusted_target_not_attained_hours']==0
    target=heating_attainment(req.physical.zones[0],out['thermal_results']['original']['hourly'])
    assert target['hours']==0 and target['attained_air_temperature_used']
    assert not target['attained_operative_temperature_used']
    assert out['thermal_results']['original']['hourly'][0]['zones']['Z1']['operative_temperature_c']==pytest.approx(20*13/15,abs=1e-8)
    assert req.physical.model_dump_json()==before


@pytest.mark.parametrize('mutation',['source_hash','clock','capacity','fraction','physical_setpoint','warmup'])
def test_bad_source_binding_fails_before_any_native_call(monkeypatch,mutation):
    req=request().model_dump(mode='json')
    if mutation=='source_hash':req['emission']['base_m2_input_sha256']='f'*64
    elif mutation=='clock':req['emission']['hours'][0]=2
    elif mutation=='capacity':req['emission']['nominal_useful_output_kw']=2.
    elif mutation=='fraction':req['emission']['convective_fraction']=.4
    elif mutation=='physical_setpoint':req['physical']['zones'][0]['hours'][744]['heating_setpoint_c']=19.
    elif mutation=='warmup':req['physical']['zones'][0]['hours'][0]['temperature_c']=-1.
    def forbidden(*args,**kwargs):raise AssertionError('Source rejection must precede all M2 work')
    monkeypatch.setattr(m2,'calculate',forbidden)
    with pytest.raises(ValueError):bridge.calculate(req)
