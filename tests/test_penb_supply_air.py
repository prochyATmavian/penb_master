"""Full-year conditional supply boundaries and independent first-law oracles.

No upstream M5-6 prediction or normative whole-PENB acceptance is asserted.
"""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib,json
from pathlib import Path

import pytest

from backend import epb_building as b,penb_supply_air as supply
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from backend import penb_reference_calculation as refs
from backend.models import demo_document
from penb_examples import candidate
from test_epb_building import analytic_case,BASIS


def profile(hours,flows,*,zid='Z1',role='actual',unrecovered=15.,basis_locator=None,eta=None,**changes):
    source={**BASIS,'locator':basis_locator or ('Independent prescribed supply boundary '+role+' '+zid)}
    raw=dict(method=supply.METHOD,source_basis=source,applicability_basis=source,role=role,zone_id=zid,
        climate_sha256=supply.climate_signature(hours),calendar='hourly_nonleap_2001_no_DST',warmup='repeat_final_744_hours',
        supply_temperature_c=[h['temperature_c'] if isinstance(h,dict) else h.temperature_c for h in hours],
        eligible_flow_m3_h=flows,unrecovered_flow_m3_h=unrecovered,passive_sensible_only=True,
        balanced_supply_extract=True,active_coils=False,humidity_treatment=False,adiabatic_cooling=False,recirculation=False,
        fan_heat_treatment='excluded_by_documented_boundary',duct_heat_transfer='none_documented',
        upstream_zone_temperature_coupling='external_prescribed_not_evaluated',
        applicability_scope='fixed_boundary_for_all_thermal_variants',reference_heating_recovery_efficiency=eta)
    raw.update(changes)
    return supply.PrescribedPassiveSupplyProfile.model_validate(raw)


def synthetic_case(coupling='simultaneous_research',*,external=True):
    raw=analytic_case().model_dump(mode='json');raw['zones']=raw['zones'][:1];raw['partitions']=[]
    raw['partition_coupling']=coupling
    z=raw['zones'][0]
    z.update(floor_area_m2=1,air_furniture_capacity_j_m2k=3600,air_capacity_wh_m3k=1/3,
        heating_capacity_w=10000,cooling_capacity_w=10000,thermal_bridges_w_k=10,
        heating_convective_fraction=1,cooling_convective_fraction=1,initial_temperature_c=20)
    z['surfaces']=[dict(id='massless-adiabatic',kind='opaque',boundary='adiabatic',area_m2=1,
        resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',hci_w_m2k=2.5,hri_w_m2k=5.13,
        hce_w_m2k=0,hre_w_m2k=0,solar_absorptance=0,window_solar_transmittance=0,sky_view=0,solar_plane='dummy')]
    annual=[];flows=[]
    for n in range(8760):
        date=datetime(2001,1,1)+timedelta(hours=n);flow=[60.,60.,60.,0.][n%4];flows.append(flow)
        annual.append(dict(month=date.month,hour_ending=date.hour+1,temperature_c=[0.,30.,30.,-10.][n%4],
            irradiation_w_m2={'dummy':0.},heating_setpoint_c=20.,cooling_setpoint_c=26.,airflow_m3_h=flow+15.,
            internal_gains_w=0.,heating_enabled=True,cooling_enabled=True))
    z['hours']=deepcopy(annual[-744:]+annual)
    if external:
        z['ventilation_supply_profile']=profile(annual,flows,supply_temperature_c=[10.,26.5,30.,60.]*2190).model_dump(mode='json')
    return b.Building.model_validate(raw)


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_iterated','annex_d_previous_surface'])
def test_all8760_hours_match_independent_passive_H_C_zero_flow_and_first_law(coupling):
    case=synthetic_case(coupling);before=case.model_dump(mode='json');r=b.calculate(case,include_hourly=True)
    # Rational one-air-node oracle: (C/h+Henv+Hinf+Helig)*T =
    # C/h*Tprev+(Henv+Hinf)*Tout+Helig*Tsup+Q. A massless adiabatic
    # surface makes operative temperature equal to air without extra storage.
    assert [h['zones']['Z1']['power_w'] for h in r['hourly']]==pytest.approx([500.,-64.,-140.,444.]*2190,abs=1e-8)
    assert r['annual_heating_need_kwh']==pytest.approx(2067.36,abs=1e-8)
    assert r['annual_cooling_need_kwh']==pytest.approx(446.76,abs=1e-8)
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    audit=r['ventilation_supply_audit']['Z1']
    assert audit['hours']==8760 and audit['signed_supply_forcing_kwh']==pytest.approx(284.7,abs=1e-8)
    assert audit['eligible_ventilation_net_heat_kwh']==pytest.approx(-240.9,abs=1e-8)
    assert audit['unrecovered_ventilation_net_heat_kwh']==pytest.approx(-459.9,abs=1e-8)
    assert r['boundary_flow_audit']['annual']['ventilation_net_kwh']==pytest.approx(-700.8,abs=1e-8)
    assert audit['conditional_boundary'] and not audit['predictive_M5_6'] and not audit['physical_Hve_changed']
    assert audit['fixed_boundary_for_all_thermal_variants'] and audit['automatic_measures_are_conditional']
    assert not audit['forcing_is_internal_gain'] and not audit['infiltration_recovered']
    assert not r['full_czech_penb_validated'] and not r['can_issue']
    assert case.model_dump(mode='json')==before


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_previous_surface'])
def test_outdoor_supply_reproduces_baseline_exact_hourly_and_q_Hve_are_not_reduced(coupling):
    baseline=synthetic_case(coupling,external=False);case=synthetic_case(coupling)
    case.zones[0].ventilation_supply_profile.supply_temperature_c=[h.temperature_c for h in case.zones[0].hours[744:]]
    a=b.calculate(baseline,include_hourly=True);r=b.calculate(case,include_hourly=True)
    assert r['hourly']==a['hourly'] and r['annual_balance']==a['annual_balance']
    assert a['annual_heating_need_kwh']==pytest.approx(2505.36,abs=1e-8)
    assert a['annual_cooling_need_kwh']==pytest.approx(600.06,abs=1e-8)
    assert [h.airflow_m3_h for h in case.zones[0].hours]==[h.airflow_m3_h for h in baseline.zones[0].hours]
    assert r['ventilation_supply_audit']['Z1']['signed_supply_forcing_kwh']==0


@pytest.mark.parametrize('change',['short','nan','active_coil','humidity','adiabatic','recirculation'])
def test_full_year_and_explicit_passive_scope_are_required(change):
    raw=synthetic_case().zones[0].ventilation_supply_profile.model_dump(mode='json')
    if change=='short':raw['supply_temperature_c']=raw['supply_temperature_c'][:4]
    elif change=='nan':raw['supply_temperature_c'][0]=float('nan')
    else:raw[dict(active_coil='active_coils',humidity='humidity_treatment',adiabatic='adiabatic_cooling',recirculation='recirculation')[change]]=True
    with pytest.raises(ValueError):supply.PrescribedPassiveSupplyProfile.model_validate(raw)


@pytest.mark.parametrize('change',['climate','flow','warmup','zone','mechanical_HR','reference_HR'])
def test_stale_climate_q_calendar_and_duplicate_recovery_are_rejected(change):
    raw=synthetic_case().model_dump(mode='json');z=raw['zones'][0]
    if change=='climate':z['hours'][745]['temperature_c']+=1
    if change=='flow':z['hours'][744]['airflow_m3_h']+=1
    if change=='warmup':z['hours'][0]['temperature_c']+=1
    if change=='zone':z['ventilation_supply_profile']['zone_id']='deleted'
    if change=='mechanical_HR':z['ventilation_heat_recovery']=dict(source_basis=BASIS,sensible_efficiency=0,extract_temperature_basis='current_air')
    if change=='reference_HR':z['reference_ventilation_recovery']=dict(source_basis=BASIS,calculation_regime='annual_heating_only',sensible_efficiency=0,extract_temperature_basis='current_air')
    with pytest.raises(ValueError):b.Building.model_validate(raw)


def prepared():
    doc=demo_document('supply013-compiled');cfg=candidate(doc);cfg.include_sensitivity=False
    for use in cfg.zones.values():use.mechanical_ventilation=True
    baseline=compile_project(doc,cfg);zid=next(iter(cfg.zones));z=next(z for z in baseline['actual'].zones if z.id==zid)
    services=baseline['services']['zones'][zid]
    return doc,cfg,baseline,zid,z,services


def test_compiler_actual_replaces_scalar_recovery_but_preserves_physical_fan_q_and_internal_gains():
    doc,cfg,base,zid,z,s=prepared();cfg.zones[zid].heat_recovery_efficiency=.8
    cfg.zones[zid].ventilation_supply_profile=profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,unrecovered=s['infiltration_flow_m3_h'])
    actual=compile_project(doc,cfg)
    zone=next(z for z in actual['actual'].zones if z.id==zid)
    assert [h.airflow_m3_h for h in zone.hours]==[h.airflow_m3_h for h in z.hours]
    assert [h.internal_gains_w for h in zone.hours]==[h.internal_gains_w for h in z.hours]
    assert actual['services']['zones'][zid]['mechanical_flow_m3_h']==s['mechanical_flow_m3_h']
    assert zone.ventilation_heat_recovery is None and not any(h.mechanical_airflow_m3_h for h in zone.hours)
    assert zone.air_capacity_wh_m3k==z.air_capacity_wh_m3k
    audit=actual['services']['zones'][zid]['ventilation_supply_profile_audit']
    assert audit['scalar_thermal_recovery_replaced'] and audit['ignored_scalar_heat_recovery_efficiency']==.8
    assert not audit['predictive_M5_6']


def test_reference_roles_have_independent_sources_and_never_inherit_actual_temperature_series():
    doc,cfg,base,zid,z,s=prepared()
    cfg.zones[zid].ventilation_supply_profile=profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,unrecovered=0.,
        supply_temperature_c=[h.temperature_c+2 for h in z.hours[744:]])
    actual=compile_project(doc,cfg)
    legacy=refs.build_reference(actual,cfg,purpose='classification')['case']
    assert all(r.ventilation_supply_profile is None for r in legacy.zones)
    cfg.reference_ventilation_supply_profiles={p:{zid:profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,
        role=p+'_reference',unrecovered=0.,eta=0.,supply_temperature_c=[h.temperature_c+(1 if p=='classification' else 3) for h in z.hours[744:]])}
        for p in ['classification','requirement']}
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'))
    for purpose,delta in [('classification',1),('requirement',3)]:
        reference=refs.build_reference(actual,cfg,purpose=purpose,requirement_regime='existing_or_changed')
        rz=next(v for v in reference['case'].zones if v.id==zid)
        assert rz.ventilation_supply_profile.role==purpose+'_reference'
        assert rz.ventilation_supply_profile.supply_temperature_c[0]==z.hours[744].temperature_c+delta
        assert rz.reference_ventilation_recovery is None
        assert all(h.reference_ventilation_airflow_m3_h==0 for h in rz.hours)
        assert 'ventilation_supply_audit' in reference['audit']
    assert next(v for v in actual['actual'].zones if v.id==zid).ventilation_supply_profile.role=='actual'


@pytest.mark.parametrize('change',['flow','climate'])
def test_working_compiler_rejects_a_profile_from_different_physical_flow_or_climate(change):
    doc,cfg,base,zid,z,s=prepared()
    p=profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,unrecovered=s['infiltration_flow_m3_h'])
    if change=='flow':p.eligible_flow_m3_h[0]+=1
    else:p.climate_sha256='0'*64
    cfg.zones[zid].ventilation_supply_profile=p
    with pytest.raises(ValueError,match='Průtok|klimatický'):compile_project(doc,cfg)


def test_explicit_altitude_changes_only_Cvol_once_and_both_references_preserve_profile_q():
    from backend.penb_air_properties import SiteAirProperties
    doc,cfg,base,zid,z,s=prepared()
    cfg.air_properties=SiteAirProperties(method='ISO52016-1:2017-table20-altitude',altitude_m=300.,source_basis=BASIS)
    cfg.zones[zid].ventilation_supply_profile=profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,unrecovered=s['infiltration_flow_m3_h'])
    cfg.reference_ventilation_supply_profiles={purpose:{zid:profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,
        role=purpose+'_reference',eta=0.,unrecovered=s['infiltration_flow_m3_h'])} for purpose in ['classification','requirement']}
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'));actual=compile_project(doc,cfg)
    coefficient=1.204*(1-.00651*300/288)**4.255*1006/3600
    for case in [actual['actual']]+[refs.build_reference(actual,cfg,purpose=purpose)['case'] for purpose in ['classification','requirement']]:
        zone=next(v for v in case.zones if v.id==zid)
        assert zone.air_capacity_wh_m3k==coefficient
        assert zone.ventilation_supply_profile.eligible_flow_m3_h==s['outdoor_flow_m3_h']
        assert [h.airflow_m3_h for h in zone.hours]==[h.airflow_m3_h for h in z.hours]


@pytest.mark.parametrize('change',['role','zone','natural','source_reuse','reference_eta','gain_attribution','sensitivity','directed'])
def test_assessment_rejects_wrong_or_unsupported_profile_binding(change):
    doc,cfg,base,zid,z,s=prepared();p=profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,unrecovered=0.)
    cfg.zones[zid].ventilation_supply_profile=p
    raw=cfg.model_dump(mode='json')
    if change=='role':raw['zones'][zid]['ventilation_supply_profile']['role']='classification_reference';raw['zones'][zid]['ventilation_supply_profile']['reference_heating_recovery_efficiency']=0.
    if change=='zone':raw['zones'][zid]['ventilation_supply_profile']['zone_id']='stale'
    if change=='natural':raw['zones'][zid]['mechanical_ventilation']=False
    if change=='source_reuse':
        rp=profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,unrecovered=0.,role='classification_reference',eta=0.,basis_locator=p.source_basis.locator)
        raw['reference_ventilation_supply_profiles']={'classification':{zid:rp.model_dump(mode='json')}}
    if change=='reference_eta':raw['reference_ventilation_supply_profiles']={'classification':{zid:profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=zid,unrecovered=0.,role='classification_reference',eta=.3).model_dump(mode='json')}}
    if change=='gain_attribution':raw['include_gain_attribution']=True
    if change=='sensitivity':raw['include_sensitivity']=True
    if change=='directed':
        from backend.penb_airflow import DirectedNetwork
        ids=list(cfg.zones);raw['directed_airflow']=dict(method='iso52016_one_way_airflow',source_basis=BASIS,air_capacity_wh_m3k=.34,
            transfers=[dict(id='t',source_zone=ids[0],target_zone=ids[1],flow_m3_h=1)],
            outdoor_supply_m3_h={ids[0]:1,ids[1]:0,ids[2]:0},outdoor_exhaust_m3_h={ids[0]:0,ids[1]:1,ids[2]:0})
    with pytest.raises(ValueError):Assessment.model_validate(raw)


def test_pre013_migration_is_only_two_inactive_fields_and_derived_partition_provenance(monkeypatch):
    root=Path(__file__).resolve().parents[1]
    path=root/'artifacts/penb-seasonal-completion-2026-10-25/systems/reference-supply-boundary-proposal/legacy-before.json'
    before=json.loads(path.read_text())['digests']
    def digest(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    def no_annual_solver(*args,**kwargs):
        raise AssertionError('This historical payload migration test is compiler-only.')
    monkeypatch.setattr(b,'calculate',no_annual_solver)
    doc=demo_document('supply013-legacy');cfg=candidate(doc);compiled=compile_project(doc,cfg)
    values={'configuration':cfg.model_dump(mode='json'),'actual':compiled['actual'].model_dump(mode='json'),'services':compiled['services']}
    for purpose in ['classification','requirement']:
        values[purpose]=refs.build_reference(compiled,cfg,purpose=purpose,requirement_regime='existing_or_changed')['case'].model_dump(mode='json')

    # The 012b source archive reproduces all five original hashes. Only these
    # two later, inactive configuration fields differ; preserve the original
    # targets rather than refreshing them to whatever the compiler emits.
    current_configuration=values['configuration']
    assert current_configuration['ground_hourly_interfaces']=={}
    assert current_configuration['shared_constant_gas_evidence'] is None
    legacy_configuration=deepcopy(current_configuration)
    del legacy_configuration['ground_hourly_interfaces']
    del legacy_configuration['shared_constant_gas_evidence']
    assert digest(legacy_configuration)==before['configuration']

    # Partition source provenance is derived from the configuration. The
    # pre-existing optional-air-properties exclusion is identical on both
    # sides; normalize only that derived SHA, never a physical coefficient.
    def construction_basis_sha(configuration):
        basis=deepcopy(configuration)
        if basis.get('air_properties') is None:
            del basis['air_properties']
        return digest(basis)
    current_basis_sha=construction_basis_sha(current_configuration)
    legacy_basis_sha=construction_basis_sha(legacy_configuration)
    assert current_basis_sha!=legacy_basis_sha
    normalized=deepcopy(values)
    normalized['configuration']=legacy_configuration
    for role in ['actual','classification','requirement']:
        assert len(normalized[role]['partitions'])==3
        for partition in normalized[role]['partitions']:
            assert partition['source_basis']['sha256']==current_basis_sha
            partition['source_basis']['sha256']=legacy_basis_sha
    after={key:digest(value) for key,value in normalized.items()}
    assert after==before

    # No original full document was saved with the 012b digest receipt; this
    # small fixture is reconstructed from its hash-verified source archive.
    historical_document=json.loads((root/'artifacts/penb-remaining-methods-2026-10-28/coverage/pre013-reconstructed012b-document.json').read_text())
    assert digest(historical_document)=='be20d4324525b6de40bb374e0e0a6934d03aa548fabc1724a9a720690af32dfd'
    current_document=doc.model_dump(mode='json')
    for field in ('building_presets','data_collection','intake_flow','model_review','photo_evidence'):
        assert field not in historical_document and current_document.pop(field) is None
    assert current_document==historical_document


def test_working_schema_exposes_the_conditional_interface_and_separate_reference_paths():
    from backend.penb_assessment import schema
    contract=schema()['prescribed_ventilation_supply']
    assert contract['configuration_paths']['actual']=='zones.<zone_id>.ventilation_supply_profile'
    assert contract['reference_profiles_per_zone_maximum']==2
    assert not contract['predictive_M5_6'] and not contract['reference_temperatures_inherited_from_actual']
    assert contract['warmup']=='repeat_final_744_hours'
    assert not contract['full_czech_penb_validated'] and not contract['can_issue']


def test_normal_calculate_cfg_with_both_references_and_automatic_variants_keeps_zero_forcing_energy_exact():
    from backend import penb_assessment_calc as calc
    doc=demo_document('supply013-normal-calculate');cfg=candidate(doc)
    cfg.include_sensitivity=False;cfg.requirement_reference_regime='existing_or_changed'
    for use in cfg.zones.values():use.mechanical_ventilation=True
    base=compile_project(doc,cfg);expected=calc.calculate(base,cfg)
    for z in base['actual'].zones:
        s=base['services']['zones'][z.id]
        cfg.zones[z.id].ventilation_supply_profile=profile(z.hours[744:],s['outdoor_flow_m3_h'],zid=z.id,unrecovered=s['infiltration_flow_m3_h'])
    cfg.reference_ventilation_supply_profiles={purpose:{z.id:profile(z.hours[744:],
        base['services']['zones'][z.id]['outdoor_flow_m3_h'],zid=z.id,role=purpose+'_reference',
        unrecovered=base['services']['zones'][z.id]['infiltration_flow_m3_h'],eta=0.) for z in base['actual'].zones}
        for purpose in ['classification','requirement']}
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'))
    result=calc.calculate(compile_project(doc,cfg),cfg)
    assert set(result['cases'])=={'actual','reference','reference_requirement','retrofit','heat_pump'}
    for key,row in result['cases'].items():
        want=expected['cases'][key]
        assert row['thermal']['annual_heating_need_kwh']==want['thermal']['annual_heating_need_kwh']
        assert row['thermal']['annual_cooling_need_kwh']==want['thermal']['annual_cooling_need_kwh']
        assert row['systems']['carrier_end_uses_kwh']==want['systems']['carrier_end_uses_kwh']
        audit=row['thermal']['ventilation_supply_audit']
        assert len(audit)==len(cfg.zones) and all(a['automatic_measures_are_conditional'] for a in audit.values())
        assert all(a['signed_supply_forcing_kwh']==0 and not a['predictive_M5_6'] for a in audit.values())
    assert all(result['reference_calculations'][p]['audit']['ventilation_supply_audit'] for p in ['classification','requirement'])
    assert result['indicators']==expected['indicators'] and not result['can_issue']
