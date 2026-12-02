"""Fresh/returned branch cuts: independent dry mass and sensible balances."""
import math
import pytest
from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_heat_recovery import spec as recovery
from test_penb_ground_air_preheat import spec as ground,constant_stats
from test_penb_supply_fan_position import spec as fan_position


def selected(loc='UP_HR',with_recovery=True):
    physical,profile,services=source();raw=profile.model_dump(mode='json');d=raw['devices'][0]
    boundary=models.RECIRCULATION_RECOVERY_BOUNDARY if with_recovery else models.RECIRCULATION_BOUNDARY
    d.update(unit_air_boundary=boundary,recirculation=dict(position=boundary,source_basis=BASIS,
        extract_fan_heat_boundary='same_actual_extract_fan_before_return_split_heat_distributed_once'if with_recovery else 'source_declared_no_extract_fan_heat_to_air',
        branch_components_basis=BASIS,return_reference_flow_m3_h=[12.]*8760),
        supply_fan_position=fan_position(loc),supply_fan_air_heat_fraction=.8,
        ground_air_preheater=ground())
    if loc=='UP_HR':d['recirculation']['upstream_supply_fan_flow']='fresh_outdoor_branch_only_before_recovery_and_return_mix'
    if with_recovery:
        d['heat_recovery']=recovery(extract_upstream_fan_air_heat_fraction=.5,
            fan_layout=('SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'if loc=='UP_HR'else
                'SUP_fan_downstream_of_all_treatment_ETA_fan_upstream_of_recovery'))
    return physical,models.AnnualDetailedAHU.model_validate(raw),services


@pytest.mark.parametrize('loc',['UP_HR','DOWN_HR'])
@pytest.mark.parametrize('with_recovery',[False,True])
def test_ground_and_fans_act_on_own_branch_before_return_mix(loc,with_recovery):
    physical,p,_=selected(loc,with_recovery);prepared=core.Prepared(p,physical)
    prepared.ground_climates['U1']=constant_stats(20.)
    out=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=out['units']['U1'];fresh=35.;exhaust=36.;cap=1.204*.000279
    g=20.-10.*math.exp(-.2*math.pi*.2*10./1000/(fresh*cap))
    sf=(fresh if loc=='UP_HR'else 47.)*800./3600000
    ef=48.*800./3600000
    return_t=(44.*20.+4.*10.)/48.
    if with_recovery:return_t+=.5*ef/(48.*cap)
    fresh_t=g+(.8*sf/(fresh*cap)if loc=='UP_HR'else 0.)
    if with_recovery:fresh_t+=.3*(exhaust/fresh)**.4*(return_t-fresh_t)
    mixed=(fresh*fresh_t+12.*return_t)/47.
    heat=47.*cap*(20.-mixed)-(.8*sf if loc=='DOWN_HR'else 0.)
    assert u['ground_air_preheater']['selected_upstream_temperature_c']==pytest.approx(g,abs=1e-12)
    assert u['ground_air_preheater']['signed_sensible_ground_heat_kwh']==pytest.approx(fresh*cap*(g-10.),abs=1e-13)
    assert u['supply_fan_electricity_kwh']==pytest.approx(sf,abs=1e-14)
    assert u['served_heating_kwh']==pytest.approx(heat,abs=1e-13)
    assert u['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-12)
    assert u['ducted_recirculation']['actual_return_branch_fan_heat_kwh']==pytest.approx(.5*ef*12./48. if with_recovery else 0.,abs=1e-14)
    assert abs(out['water']['global_balance_residual_kg'])<1e-12
    assert not u['requirements']


def test_OTHER_product_45b_acts_on_fresh_stream_before_return_mix():
    from test_penb_other_heat_recovery import spec as other
    from backend import penb_humidity_path as air
    physical,p,_=selected('DOWN_HR',True);raw=p.model_dump(mode='json');d=raw['devices'][0]
    d.pop('ground_air_preheater');d['unit_air_boundary']=models.RECIRCULATION_OTHER_BOUNDARY
    d['recirculation']['position']=models.RECIRCULATION_OTHER_BOUNDARY
    d['heat_recovery']=other(extract_upstream_fan_air_heat_fraction=.5)
    p=models.AnnualDetailedAHU.model_validate(raw)
    out=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=out['units']['U1'];hx=u['heat_recovery'];recirc=u['ducted_recirculation']
    xe=air.humidity_ratio(10.,50.,101325.);returned_x=(44.*.005+4.*xe)/48.
    eta=.5*(1.-.1*hx['actual_face_velocity43_m_s'])
    expected_fresh=xe+eta*(returned_x-xe)
    assert hx['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(expected_fresh,abs=1e-14)
    assert recirc['mixed_humidity_ratio_kg_kg']==pytest.approx((35.*expected_fresh+12.*returned_x)/47.,abs=1e-14)
    assert hx['water_transfer_kg_h']==pytest.approx(1.204*35.*(expected_fresh-xe),abs=1e-13)
    assert abs(out['water']['global_balance_residual_kg'])<1e-12
    assert not u['requirements']


def test_casing_intake_enters_the_declared_return_cut_without_losing_or_duplicating_water():
    from test_penb_ahu_unit_casing import envelope
    physical,p,_=selected('UP_HR',False);raw=p.model_dump(mode='json');d=raw['devices'][0]
    d.pop('ground_air_preheater');d['external_casing_leakage']=envelope(True)
    d['external_casing_leakage']['extract_state_boundary']='external_casing_intakes_join_return_before_recirculation_split_without_heat_recovery'
    p=models.AnnualDetailedAHU.model_validate(raw)
    out=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=out['units']['U1'];total=47.*1.1;extract=48.*1.05;fresh=total-12.;cap=1.204*.000279
    return_t=((44.+2.4)*20.+4.*10.)/extract
    sf=fresh*800./3600000
    mixed=(fresh*10.+.8*sf/cap+12.*return_t)/total
    assert u['ducted_recirculation']['return_temperature_c']==pytest.approx(return_t,abs=1e-12)
    assert u['served_heating_kwh']==pytest.approx(total*cap*(20.-mixed),abs=1e-12)
    assert abs(out['water']['global_balance_residual_kg'])<1e-12
    assert u['actual_supply_fan_reference_flow_m3_h']==pytest.approx(fresh)


def test_casing_and_recovery_need_the_declared_cut_and_cannot_import_virtual_correction_streams():
    from test_penb_ahu_unit_casing import envelope
    from backend import penb_ahu_envelope_leakage as casing
    from test_penb_recovery_flow_correction import apply
    physical,p,_=selected('UP_HR',True);raw=p.model_dump(mode='json');d=raw['devices'][0]
    d['external_casing_leakage']=envelope(True)
    with pytest.raises(ValueError,match='umístění'):models.AnnualDetailedAHU.model_validate(raw)
    d['external_casing_leakage'].update(method=casing.RECOVERY_METHOD,extract_state_boundary=casing.RECOVERY_STAGE)
    p=models.AnnualDetailedAHU.model_validate(raw)
    assert p.devices[0].external_casing_leakage.method==casing.RECOVERY_METHOD
    # A measured source path cannot also pretend to be the TableB.5
    # standardized (not physically traced) internal mixing correction.
    from test_penb_detailed_ahu_core import source as base
    _,other,_=base();other=apply(other.model_dump(mode='json'))
    other['devices'][0]['external_casing_leakage']=d['external_casing_leakage']
    with pytest.raises(ValueError,match='noHR'):models.AnnualDetailedAHU.model_validate(other)


@pytest.mark.parametrize('casing_intake',[False,True])
def test_native_year_ground_fresh_fans_recovery_and_wet_recirculation_reach_module6(tmp_path,monkeypatch,record_property,casing_intake):
    from test_penb_multizone_ahu_cooling_humidity import _case,_with_actual_recirculation
    from backend import penb_active_coupling as coupled
    from backend.penb_active_systems import ActiveSystems
    cfg,compiled,active,_=_case(tmp_path,monkeypatch)
    active=_with_actual_recirculation(compiled,active,plate=True)
    raw=active.model_dump(mode='json');d=raw['ahu']['actual']['devices'][0]
    d['recirculation'].update(branch_components_basis=BASIS,
        upstream_supply_fan_flow='fresh_outdoor_branch_only_before_recovery_and_return_mix',
        extract_fan_heat_boundary='same_actual_extract_fan_before_return_split_heat_distributed_once')
    d.update(supply_fan_position=fan_position('UP_HR'),supply_fan_air_heat_fraction=.8,ground_air_preheater=ground())
    d['heat_recovery'].update(extract_upstream_fan_air_heat_fraction=.5,
        fan_layout='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery')
    if casing_intake:
        from test_penb_ahu_unit_casing import envelope
        from backend import penb_ahu_envelope_leakage as casing
        d['external_casing_leakage']=envelope(True)
        d['external_casing_leakage'].update(method=casing.RECOVERY_METHOD,extract_state_boundary=casing.RECOVERY_STAGE)
    active=ActiveSystems.model_validate(raw)
    out=coupled.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    ahu=out['current_ahu_result'];rows=ahu['detailed_device_records']['U1'];book=out['systems']
    assert ahu['all_requested_states_met'],ahu['requirements']
    gas=fan_total=steam=0.
    for k,r in enumerate(rows):
        returned=d['recirculation']['return_reference_flow_m3_h'][k]
        total=47.*(1.1 if casing_intake else 1.);extract=48.*(1.05 if casing_intake else 1.)
        fresh=total-returned;exhaust=extract-returned;cap=1.204*.000279
        sf=fresh*800./3600000;ef=extract*800./3600000
        assert r['supply_fan_electricity_kwh']==pytest.approx(sf,abs=1e-13)
        assert r['extract_fan_electricity_kwh']==pytest.approx(ef,abs=1e-13)
        recirc=r['ducted_recirculation'];g=r['ground_air_preheater'];hx=r['heat_recovery']
        before=g['selected_upstream_temperature_c']+.8*sf/(fresh*cap)
        after=before+hx['actual_temperature_effectiveness']*(recirc['return_temperature_c']-before)
        mixed=(fresh*after+returned*recirc['return_temperature_c'])/total
        assert recirc['mixed_temperature_c']==pytest.approx(mixed,abs=1e-10)
        assert hx['actual_core_supply_m3_h']==fresh and hx['actual_core_extract_m3_h']==exhaust
        assert abs(r['air_side_first_law_residual_kwh'])<1e-10
        room=sum(max(z['power_w'],0.)/1000 for z in out['thermal']['hourly'][k]['zones'].values())
        air_heat=math.fsum(r['coil_useful_heat_by_service_kwh'].values())
        gas+=(room/.8+air_heat/.9)/.95
        fan_total+=sf+ef;steam+=r['steam_electricity_kwh']
    ports=book['active_systems_source_ports']
    assert book['carriers']['gas']==pytest.approx(gas,abs=1e-6)
    terminal_cooling=math.fsum(z['electricity_kwh']for plant in book['fitout_shared_ahu_cooling_plants'].values()for z in plant['terminals_by_zone'].values())
    assert book['carriers']['electricity']==pytest.approx(fan_total+ports['coil_cooling_electricity_kwh']+
        ports['humidity_electricity_kwh']+ports['additional_ventilation_electricity_kwh']+terminal_cooling,abs=1e-6)
    assert len(rows)==8760
    from backend.penb_detailed_ahu_services import formal_fan_rows
    fans=formal_fan_rows(book)
    assert math.fsum(row['annual_mwh']for row in fans)*1000==pytest.approx(fan_total,abs=1e-7)
    assert fans[0]['operating_mean_flow_m3_h']==pytest.approx(47.*(1.1 if casing_intake else 1.)-sum(d['recirculation']['return_reference_flow_m3_h'])/8760.)
    record_property('hours_checked',8760);record_property('gas_kwh',gas)
    record_property('physical_fan_electricity_kwh',fan_total)
