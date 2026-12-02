"""Independent method scope, using real current main and native AHU results.

Fresh source integrity proves composition; national method selection and
unrelated used components retain independent gates.
"""
from copy import deepcopy
from fractions import Fraction as F
import gzip
import json
from pathlib import Path
import zipfile

import pytest

from backend import epb_building,models,penb_active_scope as scope
from backend import penb_active_systems,penb_pipeline_sources,penb_active_coupling
from backend.penb_assessment_models import Assessment
from test_penb_active_acceptance import context

ROOT=Path(__file__).resolve().parents[1]
REPLAY=ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip'
MAIN=ROOT/'artifacts/penb-active-systems-2026-10-28/chp/main-smoke003'


def load_main():
    compiled=json.loads(gzip.decompress((MAIN/'compiled.json.gz').read_bytes()))
    compiled['actual']=epb_building.Building.model_validate(compiled['actual'])
    result=json.loads(gzip.decompress((MAIN/'main-calculated.json.gz').read_bytes()))
    for case in result['cases'].values():
        for key in ('physical_input','active_normalized_base'):
            if key in case:case[key]=epb_building.Building.model_validate(case[key])
    with zipfile.ZipFile(REPLAY) as archive:
        cfg=Assessment.model_validate_json(archive.read('configuration.json'))
        doc=models.Document.model_validate_json(archive.read('project.json'))
        index=json.loads(archive.read('source-index.json'))
        files={r['archive_member']:archive.read(r['archive_member']) for r in index['files']}
    # Source-derived archived input remains fixed. The production dispatch
    # may acquire an ownership guard; replay it, never bless an old saved
    # book by changing hashes or green flags. Reference inputs stay pinned.
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    result['cases']['actual']=penb_active_coupling.coupled_systems(compiled['actual'],
        compiled['pipeline_active_original_services'],cfg,active_systems=active,
        compiled=dict(compiled,services=compiled['pipeline_active_original_services']))
    return cfg,compiled,result['cases'],doc,index,files


@pytest.fixture(scope='module')
def main_review():
    cfg,compiled,cases,doc,index,files=load_main()
    with penb_pipeline_sources.restore(index,files):
        reviewed=scope.report(cfg,compiled,cases,source_document=doc)
        old=scope.closed.report(cfg,dict(compiled,input_review={**compiled['input_review'],
            'features':scope._features(compiled,doc)}),system_cases=cases,source_document=doc)
    return cfg,compiled,cases,doc,index,files,reviewed,old


def rows(result):return {r['id']:r for r in result['components']}


def test_real_CHP_case_preserves_original_methods_and_has_fresh_current_books(main_review):
    cfg,compiled,cases,doc,index,files,result,old=main_review
    extension=result['active_systems_method_extension'];current=rows(result)
    proof=extension['fresh_bindings']['actual']
    assert proof['verified'] and proof['source_book_recomputed']
    assert result['active_core_preservation']['verified']
    assert current['annual_CHP_actual']['status']==scope.PASS
    assert current['systems_actual_heating']['status']==scope.PASS
    assert current['mechanical_ventilation']['status']==scope.PASS
    assert current['thermal']['status']==scope.PASS
    for role in ('classification','requirement'):
        assert current['reference_internal_aggregate_'+role]['status']==scope.PASS
        acceptance=result['reference_capacity_acceptance'][role]
        assert acceptance['useful_internal_area_source_verified']
    assert not extension['whole_PENB_accepted'] and not result['can_issue']


def test_CHP_declared_criterion_is_reproduced_without_claiming_a_Czech_default(main_review):
    *_,result,old=main_review
    current=rows(result)
    assert current['annual_CHP_actual']['status']==scope.PASS
    choice=current['CHP_Czech_allocation_choice_actual']
    assert choice['status']==scope.PASS
    assert 'not a Czech default' in choice['reason']
    review=result['CHP_selected_statutory_method_reviews']['actual']
    assert review['verified'] and review['criterion_is_not_a_Czech_default']
    assert review['same_hour_NET_energy_criterion_recomputed']
    assert review['statutory_delivered_to_primary_identity_recomputed']
    assert current['systems']['status']=='method_evidence_missing'
    assert 'CHP_Czech_allocation_choice_actual' not in current['systems']['reason']
    assert 'humidity' in current['systems']['reason']
    assert not result['active_systems_method_extension']['all_system_components_verified']


def test_every_unrelated_component_keeps_the_original_exact_review(main_review):
    *_,result,old=main_review
    current=rows(result);prior=rows(old)
    changed=set(result['active_systems_method_extension']['updated_component_ids'])
    assert not {'ground','solar','pv','storage','lighting','cooling','reference_u','glazing'}&changed
    for name in set(prior)-changed:
        assert current[name]==prior[name],name


def test_unknown_humidity_absence_cannot_be_inferred_from_zero_energy(main_review):
    _,compiled,cases,*_,result,old=main_review
    assert cases['actual']['systems']['end_uses']['humidity']==0.
    assert scope._features(compiled,None).get('humidity') is not False
    assert rows(result)['humidity']['status'] not in scope.ACCEPTED
    assert 'humidity' in rows(result)['systems']['reason']


def test_absent_active_design_preserves_only_freshly_reviewed_legacy_methods(main_review):
    cfg,compiled,cases,doc,index,files,_,old=main_review
    without={k:v for k,v in compiled.items() if k!='pipeline_active_systems'}
    with penb_pipeline_sources.restore(index,files):
        current=scope.report(cfg,without,cases,source_document=doc)
    assert 'active_systems_method_extension' not in current
    preservation=current['inactive_legacy_core_preservation']
    assert preservation['verified'] and not preservation['original_globals_modified']
    assert not preservation['whole_PENB_accepted'] and not current['can_issue']
    changed=set(preservation['updated_component_ids'])
    allowed={'mechanical_ventilation','actual_ventilation_port','passive_balanced_heat_recovery',
        'thermal','systems','reference_internal_aggregate_classification','reference_internal_aggregate_requirement'}
    assert changed<=allowed
    for ident,row in rows(current).items():
        if ident not in changed:
            assert row==rows(old)[ident]


def test_gaps_remove_only_the_accepted_criterion_and_preserve_unknown_humidity(main_review):
    cfg,compiled,cases,doc,index,files,_,_=main_review
    with penb_pipeline_sources.restore(index,files):
        gaps=scope.gaps(cfg,compiled,cases,source_document=doc)
    indexed={r['id']:r for r in gaps}
    assert 'CHP_Czech_allocation_choice_actual' not in indexed
    assert 'humidity' in indexed
    assert 'systems' in indexed
    assert 'thermal' not in indexed
    assert 'reference_internal_aggregate_classification' not in indexed
    assert 'reference_internal_aggregate_requirement' not in indexed
    assert indexed['enex']['status']=='deferred'


@pytest.mark.parametrize('field',['CHP_annual_physical','CHP_national_accounting','CHP_PV_composition'])
def test_CHP_method_requires_all_three_fresh_source_and_account_books(main_review,field):
    _,compiled,cases,*_=main_review
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    case=deepcopy(cases['actual']);case['systems'].pop(field)
    assert 'current_annual_CHP_physical_national_and_residual_source_books_required' in scope._chp_method(
        active,'actual',case,{'verified':True})


def test_CHP_real_backup_not_included_in_no_backup_source_scope(main_review):
    _,compiled,cases,*_=main_review
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    case=deepcopy(cases['actual']);case['systems']['CHP_annual_physical']['annual']['backup_heat_required_kwh']=1e-14
    assert 'nonzero_CHP_backup_needs_its_own_used_source_method_proof' in scope._chp_method(active,'actual',case,{'verified':True})


def test_no_caller_approval_or_runtime_source_pin_refresh(main_review,monkeypatch):
    _,compiled,cases,*_=main_review
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    case=deepcopy(cases['actual']);case.update(whole_PENB_accepted=True,source_methods_accepted=True)
    pins=deepcopy(scope.PINS);monkeypatch.setitem(scope.PINS,'penb_chp_national.py','0'*64)
    assert 'unreviewed_source_revision:penb_chp_national.py' in scope._chp_method(active,'actual',case,{'verified':True})
    assert scope.PINS['penb_chp_national.py']=='0'*64
    assert pins['penb_chp_national.py']!='0'*64


@pytest.fixture(scope='module')
def actual_ahu():return context(steam=True)


def test_actual_positive_steam_native_ports_have_selected_component_method(actual_ahu):
    cfg,compiled,case=actual_ahu
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    proof=scope.binding.evaluate(cfg,compiled,case)
    assert proof['verified']
    assert case['current_ahu_result']['zones']['Z1']['annual']['steam_electricity_kwh']>0.
    assert scope._ahu_method(cfg,compiled,active,'actual',case,proof)==[]


def test_active_AHU_does_not_waive_missing_heating_source_evidence(actual_ahu):
    cfg,compiled,case=actual_ahu
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    cfg=cfg.model_copy(deep=True);cfg.shared_constant_gas_evidence=None
    accepted,reason=scope._aggregate_gas_plant(cfg,compiled,active,'actual',case)
    assert not accepted and 'source-evidence' in reason


def test_multizone_or_extra_mass_network_is_not_silently_source_approved(actual_ahu):
    cfg,compiled,case=actual_ahu
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    case=deepcopy(case);case['physical_input'].zones.append(case['physical_input'].zones[0].model_copy(deep=True))
    reasons=scope._ahu_method(cfg,compiled,active,'actual',case,{'verified':True})
    assert 'active_AHU_whole_method_requires_selected_single_zone_without_other_air_or_mass_network' in reasons


def test_failed_fresh_native_proof_is_never_replaced_by_component_presence(actual_ahu):
    cfg,compiled,case=actual_ahu
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    assert 'changed_actual_airflow' in scope._ahu_method(cfg,compiled,active,'actual',case,
        {'verified':False,'reasons':['changed_actual_airflow']})


def reference_gate_view(actual_ahu,*,humidity):
    """Isolate the method-selection gate; full native integrity is above.

    Zero mechanical operation avoids numerical reference probes, but an
    installed source is deliberately retained for the zero-use test.
    """
    cfg,compiled,case=deepcopy(actual_ahu)
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    profile=active.ahu['actual'].model_copy(deep=True);profile.role='classification'
    zone=profile.zones[0]
    zone.sensible_recovery_efficiency=zone.reference_annual_heating_recovery_efficiency=.30
    zone.moisture_recovery_efficiency=0.;zone.reference_annual_moisture_recovery_efficiency=.20
    if not humidity:
        zone.humidifier=None;zone.steam_generation=None
        zone.minimum_zone_rh_percent=[0.]*8760;zone.maximum_zone_rh_percent=[100.]*8760
    else:
        # A dry assessment year is not evidence that installed HU is absent.
        zone.minimum_zone_rh_percent=[0.]*8760
        for hour in case['current_ahu_result']['zones']['Z1']['hourly']:
            hour['steam_electricity_kwh']=0.
        case['current_ahu_result']['zones']['Z1']['annual']['steam_electricity_kwh']=0.
    active.ahu={'classification':profile}
    compiled['pipeline_active_original_services']['zones']['Z1']['mechanical_flow_m3_h']=[0.]*8760
    return cfg,compiled,active,case


def test_dry_H_only_reference_does_not_require_an_unused_humidity_method(actual_ahu):
    cfg,compiled,active,case=reference_gate_view(actual_ahu,humidity=False)
    assert not scope._moisture_boundary_used(active,'Z1')
    reasons=scope._ahu_method(cfg,compiled,active,'classification',case,{'verified':True})
    assert not any('humidity_recovery' in r for r in reasons)
    assert not any('H_recovery' in r for r in reasons)


def test_installed_zero_use_humidifier_still_requires_reference_moisture_point20(actual_ahu):
    cfg,compiled,active,case=reference_gate_view(actual_ahu,humidity=True)
    assert scope._moisture_boundary_used(active,'Z1')
    assert case['current_ahu_result']['zones']['Z1']['annual']['steam_electricity_kwh']==0.
    reasons=scope._ahu_method(cfg,compiled,active,'classification',case,{'verified':True})
    assert 'reference_used_humidity_recovery_coefficients_not_exact_20' in reasons


def test_dry_reference_still_requires_the_H_coefficient(actual_ahu):
    cfg,compiled,active,case=reference_gate_view(actual_ahu,humidity=False)
    active.ahu['classification'].zones[0].sensible_recovery_efficiency=.8
    reasons=scope._ahu_method(cfg,compiled,active,'classification',case,{'verified':True})
    assert 'reference_H_recovery_coefficients_not_exact_0_30_current_air_scope' in reasons


def test_dry_heater_with_room_cooling_checks_limited_output_and_separate_fan_energy():
    from types import SimpleNamespace
    from test_penb_active_ahu_annual import native, profile

    physical, services = native()
    room, = physical.zones
    room.cooling_capacity_w = 1000.
    for hour in room.hours:
        hour.cooling_enabled = True
    design = profile(physical, services)
    coil = design.zones[0].heating_coil
    coil.available_useful_capacity_kw[0] = .1
    source = SimpleNamespace(zone_id=room.id, heating_source='building_heating_plant',
        cooling_method='absent_no_cooling_or_dehumidification', heating_distribution_efficiency=1.)
    active = SimpleNamespace(ahu={'actual': design}, coil_supplies={'actual': [source]}, supply_ducts={})
    # 100 m³/h, 10 °C outside and 22 °C room air give 16 °C after 50% ZZT.
    # The hourly heat capacity is 0.0335916 kWh/K and only the first hour is capped.
    heat_request = .1343664
    hourly = [dict(before_coils_temperature_c=16.,
        supply_temperature_c=16. + .1/.0335916 if i == 0 else 20.,
        requested_heating_kwh=heat_request, served_heating_kwh=.1 if i == 0 else heat_request,
        coil_useful_heat_by_service_kwh=dict(heating=.1 if i == 0 else heat_request, humidity=0.),
        coil_unallocated_reheat_kwh=0., served_cooling_kwh=0.) for i in range(8760)]
    case = dict(physical_input=physical, thermal=dict(hourly=[dict(zones={room.id:dict(
        air_temperature_c=22., power_w=-100.)})] * 8760),
        current_ahu_result=dict(zones={room.id: dict(hourly=hourly)}),
        systems=dict(hourly=[dict(ventilation_kwh=2 * 100. * 800. / 3_600_000. + .001)] * 8760,
            active_systems_source_ports=dict(heating_coil_generator_need_kwh=.1 + 8759 * heat_request)))
    compiled = dict(pipeline_active_original_services=services)
    proof = {'verified': True}
    assert scope._ahu_method(None, compiled, active, 'actual', case, proof) == []
    hourly[0]['served_heating_kwh'] = heat_request
    assert 'hour 1 dry register useful heat' in scope._ahu_method(None, compiled, active, 'actual', case, proof)[0]


@pytest.mark.parametrize('role', ['actual', 'classification', 'requirement'])
def test_heating_only_plant_review_receives_room_plus_register_load(role, monkeypatch):
    from types import SimpleNamespace
    from backend import penb_seasonal_gas

    boiler = SimpleNamespace(boiler=SimpleNamespace(nominal_output_kw=15.))
    cfg = SimpleNamespace(shared_constant_gas_evidence=None, shared_heating_dhw_supply=None,
        hot_water=SimpleNamespace(enabled=False), reference_heating_evidence={role: object()},
        heating=SimpleNamespace(distribution_efficiency=.92, emission_efficiency=.88,
            seasonal_gas_heating=boiler))
    active = SimpleNamespace(coil_supplies={role: [SimpleNamespace(zone_id='Z1',
        heating_distribution_efficiency=.8)]})
    original = [dict(zones={'Z1': dict(power_w=-100.)}), dict(zones={'Z1': dict(power_w=100.)})]
    heater = [dict(coil_useful_heat_by_service_kwh=dict(heating=.2, humidity=0.))] * 2
    case = dict(thermal=dict(hourly=original), current_ahu_result=dict(zones={'Z1': dict(hourly=heater)}),
        systems={'hourly': []})

    def check(configuration, thermal, systems, *, purpose=None):
        assert configuration is cfg and systems is case['systems']
        assert purpose == (None if role == 'actual' else role)
        distribution = .92 if role == 'actual' else .9
        effective_register_w = (.2 / .8) * distribution * .88 * 1000.
        assert [h['zones']['Z1']['power_w'] for h in thermal['hourly']] == pytest.approx(
            [effective_register_w, 100. + effective_register_w])
        return {'status': 'accepted_bounded_component'}

    monkeypatch.setattr(penb_seasonal_gas, 'verify_actual' if role == 'actual' else 'verify_reference', check)
    assert scope._aggregate_gas_plant(cfg, {'pipeline_active_original_services': {}}, active, role, case)[0]
    assert original[0]['zones']['Z1']['power_w'] == -100.


def test_an_absent_service_never_claims_a_verified_generation_method():
    row=scope._row('humidity','No installed humidity service.',accepted=True,applicability='absent')
    assert row['status']=='not_applicable'


def test_closed_floor_disclosure_forwarders_preserve_the_original_API_identity():
    assert scope.REFERENCE_FLOOR_MINIMUM_ID==scope.closed.REFERENCE_FLOOR_MINIMUM_ID
    assert scope.REFERENCE_FLOOR_MINIMUM_SCOPE==scope.closed.REFERENCE_FLOOR_MINIMUM_SCOPE
    assert scope.reference_floor_minimum_notice_is_disclosed is scope.closed.reference_floor_minimum_notice_is_disclosed


def test_inactive_gap_wrapper_forwards_to_the_source_bound_legacy_boundary(monkeypatch):
    from types import SimpleNamespace
    from backend import penb_assessment_calc,penb_legacy_scope_preservation
    old=[dict(id='existing_untouched_gap',status='unverified',reason='Original method requirement.')]
    monkeypatch.setattr(penb_assessment_calc,'verification_gaps',lambda *a,**kw:old)
    calls=[]
    def legacy_boundary(configuration,compiled,**kwargs):
        calls.append((configuration,compiled,kwargs))
        return old
    monkeypatch.setattr(penb_legacy_scope_preservation,'gaps',legacy_boundary)
    def forbidden(*a,**kw):raise AssertionError('Inactive dispatch must use the dedicated source-bound legacy review.')
    monkeypatch.setattr(scope,'report',forbidden)
    cfg=SimpleNamespace(requirement_route=None)
    compiled={};cases={'fixture':'orchestration only'};area={'fixture':'not an approval'};doc=object()
    assert scope.gaps(cfg,compiled,system_cases=cases,reference_capacity_acceptance=area,source_document=doc) is old
    assert calls==[(cfg,compiled,dict(system_cases=cases,reference_capacity_acceptance=area,source_document=doc))]


@pytest.fixture(scope='module')
def CHP_standby_views(main_review):
    """Isolated current plant dispatch over the same native thermal input.

    The deliberately added boiler has positive standby fuel and electricity.
    These source-only comparisons do not claim the modified fixture was
    thermally recompiled as a complete building.
    """
    from backend import penb_pipeline_services,penb_boiler
    from backend.penb_assessment_models import HeatingSupply
    from test_penb_boiler import equipment,source,profile,BASIS
    cfg,compiled,cases,*_=main_review
    cfg=cfg.model_copy(deep=True)
    cfg.shared_heating_dhw_supply=None;cfg.dedicated_dhw_supply=None;cfg.heating_supply=None
    active=penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    active.chp_backup={}
    case=cases['actual'];services=compiled['pipeline_active_original_services']
    def calculate(config,design):
        return penb_pipeline_services.calculate(case['thermal'],services,config,
            case=case['physical_input'],active_systems=design,ahu_result=None)
    without=calculate(cfg,active)
    boiler_profile=profile();boiler_profile.equipment=equipment(ambient_unrecoverable_fraction=1.)
    boiler_profile.recoverable_zone_id=None
    boiler_profile=penb_boiler.Profile.model_validate(boiler_profile.model_dump(mode='python'))
    with_boiler=cfg.model_copy(deep=True)
    with_boiler.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source(boiler_profile)])
    inherited=calculate(with_boiler,active)
    declared=active.model_copy(deep=True)
    declared.chp_backup={'actual':penb_active_systems.CHPBackup(heating='base_heating_source',
        dhw='absent',humidity='absent',source_basis=BASIS)}
    installed=calculate(with_boiler,declared)
    standby=penb_boiler.calculate(penb_boiler.Interval(equipment=boiler_profile.equipment,
        source_basis=BASIS,output_kwh=0.,operating_hours=1.,mean_water_c=60.,return_water_c=50.,ambient_c=20.))
    return without,inherited,installed,standby


def test_inherited_positive_boiler_standby_is_not_an_installed_CHP_backup(CHP_standby_views):
    without,inherited,installed,standby=CHP_standby_views
    assert standby['fuel_input_hhv_kwh']>0. and standby['auxiliary_electricity_kwh']>0.
    assert scope.designs.digest(without)==scope.designs.digest(inherited)
    assert inherited['heating_source_dispatch'] is None
    assert inherited['heating_unallocated_standby_input_kwh']==0.


def test_declared_installed_CHP_backup_retains_its_actual_standby(CHP_standby_views):
    without,inherited,installed,standby=CHP_standby_views
    # Authored source point:10kW/.9*.01*1.11 HHV hot loss,
    # minus .01kW*.5 auxiliary-to-water, one HHV/LHV conversion.
    expected_fuel=float((F(10)/F('.9')*F('.01')*F('1.11')-F('.01')*F('.5'))/F('1.11')*F(8760))
    assert standby['fuel_input_hhv_kwh']==pytest.approx(float(F(10)/F('.9')*F('.01')*F('1.11')-F('.01')*F('.5')),abs=1e-14)
    assert installed['heating_source_dispatch'] is not None
    assert installed['heating_unallocated_standby_input_kwh']==pytest.approx(expected_fuel,abs=1e-8)
    before=without['CHP_national_accounting']['annual_physical_carrier_import_kwh']['gas']
    after=installed['CHP_national_accounting']['annual_physical_carrier_import_kwh']['gas']
    assert after-before==pytest.approx(expected_fuel,abs=1e-8)
    assert installed['CHP_annual_physical']['annual']['fuel_input_lhv_kwh']==without['CHP_annual_physical']['annual']['fuel_input_lhv_kwh']
