from pathlib import Path
import importlib.util,sys,math
import pytest
sys.path.insert(0,str(Path.cwd()/'tests'))
from test_penb_detailed_heat_recovery import spec as plate_spec,single as old_hour
from test_penb_rotary_heat_recovery import spec as rotor_spec,single as old_rotor_hour
from backend import penb_detailed_heat_recovery as plate,penb_rotary_heat_recovery as rotor

def args():return dict(k=0,outdoor_c=10.,before_temperature_c=10.,before_x=.003,return_temperature_c=20.,return_x=.008,supply_m3_h=100.,extract_m3_h=120.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)

@pytest.mark.parametrize('f',[.5,.909,1.,1.02])
def test_primary41_43_keep_the_same_nonunit35_factor(f):
    s=plate.Source.model_validate(plate_spec(velocity_factor_C1_s_m=.1))
    r=plate.hour(s,**args(),_minimum_outdoor_factor35=f)
    ratio=1.+20./(100.*f);velocity=2.*100.*f/100.;fv=.1*(velocity-1.5)+1.
    assert r['flow_ratio_argument41']==ratio
    assert r['flow_ratio_correction41']==pytest.approx(ratio**.4,abs=1e-15)
    assert r['actual_face_velocity43_m_s']==velocity
    assert r['actual_temperature_effectiveness']==pytest.approx(.3*ratio**.4*fv,abs=1e-15)
    assert r['selected_upstream_temperature_c']==pytest.approx(10+10*.3*ratio**.4*fv,abs=1e-13)


def test_same_minimum_enters_rotor_thermal_precontroller_D8_and_D9():
    raw=rotor_spec();s=rotor.Source.model_validate(raw);r=rotor.hour(s,outdoor_x=.003,**args(),_minimum_outdoor_factor35=.5)
    c=raw['constants'];ratio=1.4;v=1.;fn=c['C3']-c['C4']*(1+c['C5'])**c['e1']
    assert r['actual_temperature_effectiveness']==pytest.approx(.3*ratio**.4*fn,abs=1e-15)
    sat=.622*(611.2*math.exp(17.62*10/(243.12+10)))/(101325-611.2*math.exp(17.62*10/(243.12+10)))
    fd=max(0.,c['C6']*(.008-sat)+c['C7']);fqx=1.-c['C9']*ratio;fvx=c['C10']*(v-1.5)+c['C11'];fnx=max(0.,c['C12']-c['C13']*(20+c['C14'])**c['e2'])
    eta=.5*fd*fqx*fvx*fnx
    assert r['actual_moisture_effectiveness45a']==pytest.approx(eta,abs=1e-15)
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(.003+eta*(.008-.003),abs=1e-15)


def test_absent_factor_preserves_complete_current_plate_and_rotor_results():
    from backend import penb_detailed_heat_recovery as old,penb_rotary_heat_recovery as old_rotor
    raw=plate_spec();a=plate.Source.model_validate(raw);b=old.Source.model_validate(raw)
    assert plate.hour(a,**args())==old.hour(b,**args())
    raw=rotor_spec();a=rotor.Source.model_validate(raw);b=old_rotor.Source.model_validate(raw)
    assert rotor.hour(a,outdoor_x=.003,**args())==old_rotor.hour(b,outdoor_x=.003,**args())

@pytest.mark.parametrize('f,qs,qe',[(.5,100.,20.),(0.,100.,100.),(True,100.,100.),(1e-300,1e-300,1e-300)])
def test_invalid_or_unrepresentable41_domain_is_not_complex_or_silently_clamped(f,qs,qe):
    with pytest.raises(ValueError):plate.hour(plate.Source.model_validate(plate_spec()),**dict(args(),supply_m3_h=qs,extract_m3_h=qe),_minimum_outdoor_factor35=f)

@pytest.mark.parametrize('kind',['PLATE','ROT_SORP','PUMP_CIRC','OTHER'])
def test_actual_main_uses_owned_source35_in_core41_43_and_retains_closed_water(kind):
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source as fixture,BASIS
    from test_penb_recovery_flow_correction import apply,spec
    from test_penb_other_heat_recovery import spec as other_spec
    from test_penb_liquid_loop_recovery import spec as loop_spec
    physical,p,_=fixture();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if kind=='ROT_SORP':d['heat_recovery']=rotor_spec(air_boundary='normative_M5_ports_no_dry_air_cross_leakage_carryover_or_purge_exterior_exhaust_phase_not_claimed')
    elif kind=='PUMP_CIRC':d['heat_recovery']=loop_spec(air_boundary='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
    elif kind=='OTHER':d['heat_recovery']=other_spec()
    d['recovery_flow_correction']=spec(kind)
    if kind=='OTHER':d['recovery_flow_correction']['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=.97,operating_domain_basis=BASIS)
    d['heat_recovery']['velocity_factor_C1_s_m']=.1
    p=models.AnnualDetailedAHU.model_validate(raw);r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];h=u['heat_recovery'];f=u['recovery_flow_correction']['flows']['minimum_outdoor_factor35c'];qs=u['actual_unit_supply_m3_h'];qe=u['actual_unit_extract_m3_h']
    ratio=1.+(qe-qs)/(qs*f);velocity=2.*qs*f/100.;fv=.1*(velocity-1.5)+1.
    fn=h['rotation_correction_D1']if kind=='ROT_SORP'else 1.
    assert h['minimum_outdoor_factor35_used_in41_43']==f
    assert h['flow_ratio_argument41']==pytest.approx(ratio,abs=1e-15)
    assert h['actual_face_velocity43_m_s']==pytest.approx(velocity,abs=1e-15)
    assert h['actual_temperature_effectiveness']==pytest.approx(.3*ratio**.4*fv*fn,abs=1e-15)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
