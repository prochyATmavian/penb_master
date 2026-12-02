"""Cheap source/operator tests only: every annual calculation is forbidden.

The physical-adapter operands below are independently verified prescribed
loads from an archived component input/output fixture, not a newly calculated
building year, native oracle, source approval or a whole-method acceptance.
"""
from contextlib import ExitStack
from copy import deepcopy
from decimal import Decimal
import gzip
import hashlib
import importlib
import importlib.util
import json
import math
from pathlib import Path
from unittest.mock import patch

import pytest

from backend import store,penb,penb_workflow,source_data
from backend import penb_alternative_intake as intake
from backend import penb_alternative_heat_pump as provider
from backend.penb_assessment_models import Assessment

ROOT=Path(__file__).resolve().parents[4]
SCENARIO=ROOT/'artifacts/penb-h1-implementation-2026-10-30/h2-HP-scenario023'


@pytest.fixture(autouse=True)
def no_years():
    calls=[]
    def forbidden(*args,**kwargs):
        calls.append('forbidden annual entry')
        raise AssertionError('This is a cheap source/operator suite; do not run a year.')
    with ExitStack()as guards:
        for name in('epb_building','penb_systems','penb_pipeline_calculation','penb_assessment',
                'penb_assessment_calc','penb_hourly','penb_heat_pump_seasonal'):
            module=importlib.import_module('backend.'+name)
            for key in('calculate','evaluate')if name=='penb_heat_pump_seasonal'else('calculate',):
                if hasattr(module,key):guards.enter_context(patch.object(module,key,forbidden))
        yield calls
    assert calls==[]


@pytest.fixture(scope='module')
def source(tmp_path_factory):
    spec=importlib.util.spec_from_file_location('hp023_fixture',SCENARIO/'build_fixture.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    data=tmp_path_factory.mktemp('private-hp023')/'data'
    doc,study,cfg,baseline,candidate=module.build(ROOT,data)
    old=store.DATA;store.DATA=data
    try:yield dict(doc=doc,study=study,cfg=cfg,baseline=baseline,candidate=candidate,data=data)
    finally:store.DATA=old


@pytest.fixture(scope='module')
def operands(source):
    path=ROOT/'artifacts/penb-systems-step3-2026-10-28/heat-pump/prescribed-input-and-roles.json.gz'
    assert hashlib.sha256(path.read_bytes()).hexdigest()=='dcb0f90e83e4f3a93e1af2b40ea8ec9996cdee9b22e9652a90c1c85b966c96f7'
    raw=json.loads(gzip.decompress(path.read_bytes()))
    cfg=Assessment.model_validate(raw['configuration'])
    cfg.requirement_route=source['cfg'].requirement_route.model_copy(deep=True)
    cfg.seasonal_heat_pump_evidence=provider.hp.SeasonalHeatPumpEvidence.model_validate(raw['evidence'])
    return cfg,dict(services=raw['cases']['actual']['services'],pipeline_input_features={'humidity':False}),dict(cases=raw['cases'])


def prepare(source):
    d=source['doc'];return provider.prepare(d.id,d.revision,source['study'].id,'HP023-UPGRADE')


def test_original_source_normal_twenty_group_intake_and_full_h1(source):
    doc=source['doc'];state=penb.state(doc)
    assert len(doc.penb['inputs'])==20
    assert all(row['current']for row in state['inputs'])
    assert source_data.assess(doc)['ready']is True
    preview=intake.preview(doc.id,intake.PreviewRequest(revision=doc.revision,study_id=source['study'].id))
    assert preview['source_intake_complete']is True
    assert preview['annual_calculation_performed']is False
    assert preview['method_acceptance_granted']is False
    for asset in doc.evidence:
        raw=source['data']/'evidence'/doc.id/asset['id']/asset['filename']
        assert hashlib.sha256(raw.read_bytes()).hexdigest()==asset['sha256']
    facts={f['id']:f for f in doc.source_data['facts']}
    for ident in('HP023-BASELINE','HP023-DESIGN','HP023-STUDY'):
        assert facts[ident]['disposition']=='use'
        assert facts[ident]['scope']=='whole_building'
        assert facts[ident]['status']=='documented'
    assert store.jobs(doc.id)==[]
    reported=json.loads((source['data']/'prepare-source023.json').read_text())
    assert reported['original_input_context_copied']is True
    assert reported['annual_calculation_performed']is False


def test_real_prepare_preserves_original_source_and_current_context(source):
    d=source['doc'];snapshot=d.model_dump(mode='json');workflow=penb_workflow.report(d)
    result=prepare(source)
    assert store.get(d.id).model_dump(mode='json')==snapshot
    assert result['document'].model_dump(mode='json')==snapshot
    assert result['annual_calculation_performed']is False
    assert result['method_acceptance_granted']is False
    assert result['can_issue']is False
    for side in('before','after'):
        c=result[side]['configuration'];compiled=result[side]['compiled']
        assert c.constructions['wall'].u_w_m2k==.2
        assert compiled['pipeline_input_features']==workflow['features']
        assert compiled['input_review']==workflow
        assert compiled['pipeline_input_features']['humidity']is False
        assert all(s.boundary=='outdoors'for z in compiled['actual'].zones for s in z.surfaces)
        assert result[side]['operator']['actual_pump_sources_checked']is True
        assert result[side]['operator']['applicable_reference_pump_sources_checked']is True
        assert set(result[side]['operator']['reference_input_sha256'])=={'classification','requirement'}
    before=result['before']['configuration'];after=result['after']['configuration']
    assert before.heating.seasonal_heat_pump.heating.nominal_cop==4.6
    assert provider.hp._factor(before.heating.seasonal_heat_pump.heating)==pytest.approx(3.818)
    assert provider.hp._factor(before.hot_water.generator.seasonal_heat_pump.dhw)==pytest.approx(3.151)
    assert after.heating.seasonal_heat_pump.heating.seasonal_factor==4.2
    assert after.hot_water.generator.seasonal_heat_pump.dhw.seasonal_factor==2.9
    assert after.heating.auxiliary_input==before.heating.auxiliary_input
    assert after.hot_water.generator.auxiliary_input==before.hot_water.generator.auxiliary_input
    assert source['cfg'].constructions['wall'].u_w_m2k==.8


def test_source_change_cannot_reuse_prepare(source):
    d=source['doc'];a=d.evidence[0];path=source['data']/'evidence'/d.id/a['id']/a['filename'];original=path.read_bytes()
    try:
        path.write_bytes(original+b'\nsource changed\n')
        with pytest.raises(ValueError):prepare(source)
    finally:path.write_bytes(original)


@pytest.mark.parametrize('kind',['revision','candidate','missing_whole_design_fact'])
def test_prepare_rejects_stale_or_incomplete_intake(source,monkeypatch,kind):
    d=source['doc']
    if kind=='revision':
        with pytest.raises(ValueError):provider.prepare(d.id,d.revision-1,source['study'].id,'HP023-UPGRADE')
    elif kind=='candidate':
        with pytest.raises(ValueError):provider.prepare(d.id,d.revision,source['study'].id,'NOT-IN-STUDY')
    else:
        changed=d.model_copy(deep=True)
        changed.source_data['facts']=[f for f in changed.source_data['facts']if f['id']!='HP023-DESIGN']
        monkeypatch.setattr(store,'get',lambda _:changed.model_copy(deep=True))
        with pytest.raises(ValueError):prepare(source)


@pytest.mark.parametrize('kind',['extra_export','wrong_basis','wrong_port','missing_tariff'])
def test_provider_rejects_wrong_tariff_even_after_h1_boundary(source,monkeypatch,kind):
    # Isolate this negative controller invariant after a deliberately mocked
    # H1 boundary. No positive source authentication is claimed by this test.
    d=source['doc'].model_copy(deep=True)
    value=d.penb[intake.REGISTRY][source['study'].id]['candidates'][0]['economics']['tariffs']
    if kind=='extra_export':
        extra=deepcopy(value[0]);extra.update(direction='actual_export',port_id='pv');value.append(extra)
    elif kind=='wrong_basis':value[0]['energy_basis']='fuel_LHV'
    elif kind=='wrong_port':value[0]['port_id']='gas'
    else:value.clear()
    preview={'source_intake_complete':True,'source_document_sha256':provider.digest(d)}
    monkeypatch.setattr(store,'get',lambda _:d.model_copy(deep=True))
    monkeypatch.setattr(intake,'preview',lambda *args:preview)
    with pytest.raises(ValueError,match='tariff|Tariff'):prepare(source)


@pytest.mark.parametrize('kind',['missing_H_aux','missing_TV_aux','different_TV_calendar','different_H_mean',
    'missing_evidence','profile_mismatch','PV','H_only','same_device','recoverable_H','recoverable_TV','second_COP',
    'no_route','coupled','mechanical_ventilation','cooling'])
def test_unsupported_or_missing_operator_is_rejected_before_year(source,kind):
    c=source['cfg'].model_copy(deep=True)
    if kind=='missing_H_aux':c.heating.auxiliary_input=None
    elif kind=='missing_TV_aux':c.hot_water.generator.auxiliary_input=None
    elif kind=='different_TV_calendar':c.hot_water.generator.auxiliary_input.operating_fraction=[1.]*8760
    elif kind=='different_H_mean':c.heating.auxiliary_input.pump_rated_power_w+=1.
    elif kind=='missing_evidence':c.seasonal_heat_pump_evidence=None
    elif kind=='profile_mismatch':c.heating.seasonal_heat_pump.heating.nominal_cop+=.1
    elif kind=='PV':c.pv.capacity_kwp=.1
    elif kind=='H_only':c.hot_water.enabled=False
    elif kind=='same_device':c.seasonal_heat_pump_evidence.dhw_allocation.generator_id=c.seasonal_heat_pump_evidence.heating_allocation.generator_id
    elif kind=='recoverable_H':c.heating.recoverable_distribution_fraction=.1
    elif kind=='recoverable_TV':c.hot_water.recoverable_loss_fraction=.1
    elif kind=='second_COP':c.heating.performance=4.2
    elif kind=='no_route':c.requirement_route=None
    elif kind=='coupled':c.zone_coupling='coupled_iso52016'
    elif kind=='mechanical_ventilation':c.zones['Z1'].mechanical_ventilation=True
    elif kind=='cooling':c.zones['Z1'].cooling_enabled=True
    with pytest.raises(ValueError):provider._support(c)


@pytest.mark.parametrize('kind',['missing','missing_requirement','extra_role','different_H_mean','different_control'])
def test_reference_source_contract_rejected_before_year(source,kind):
    c=source['cfg'].model_copy(deep=True)
    if kind=='missing':c.reference_heating_evidence=None
    elif kind=='missing_requirement':del c.reference_heating_evidence['requirement']
    elif kind=='extra_role':c.reference_heating_evidence['other']=c.reference_heating_evidence['classification']
    elif kind=='different_H_mean':c.reference_heating_evidence['classification'].unregulated_equivalent_operating_mean_pump_w+=1.
    elif kind=='different_control':c.reference_heating_evidence['requirement'].actual_control_factor=.7
    workflow=penb_workflow.report(source['doc'])
    with pytest.raises(ValueError):
        compiled=provider._compile(source['doc'],c,workflow)
        provider._reference_inputs(c,compiled)


def test_missing_humidity_context_is_unknown_not_zero(source):
    workflow=penb_workflow.report(source['doc']);del workflow['features']['humidity']
    with pytest.raises(ValueError,match='humidity'):provider._compile(source['doc'],source['cfg'],workflow)


def test_physical_grid_book_independent_decimal_electricity_not_ambient(operands):
    c,compiled,calculated=operands
    book=provider.physical_book(c,compiled,calculated,'prescribed-input-only')
    assert book.book_type=='physical_import_export_hourly_v1'
    assert [(p.direction,p.port_id,p.energy_basis)for p in book.ports]==[('import','grid','electricity_AC')]
    assert book.scope=='whole_building_including_other_load'
    assert book.other_load_profile_kwh==compiled['services']['other_electricity_kwh']
    assert book.hour_of_year==list(range(1,8761))
    D=lambda v:Decimal(str(v))
    expected=[]
    for i,thermal in enumerate(calculated['cases']['actual']['thermal']['hourly']):
        terminal=max(D(thermal['zones']['Z1']['power_w']),D(0))/D(1000)
        liters=D(compiled['services']['zones']['Z1']['dhw_l'][i])
        water=liters*D('4.18')*D(45)/D(3600)+D(100)*D(2)/D(24000)+D(5)*D(50)/D(24000)
        hp_h=terminal/D('.89')/D('.88')/(D('4.6')*D('.83'))
        hp_w=water/(D('4.6')*D('.685'))
        ext_h=D('13.6')/D(1000)if terminal>D('1e-9')else D(0)
        ext_w=D(3)/D(1000)*(D('.5')if i%24<12 else D(0))
        light=D(compiled['services']['zones']['Z1']['lighting_kwh'][i])
        other=D(compiled['services']['other_electricity_kwh'][i])
        expected.append(hp_h+hp_w+ext_h+ext_w+light+other)
    for found,want in zip(book.ports[0].hourly_kwh,expected):assert found==pytest.approx(float(want),abs=2e-13)
    assert math.fsum(book.ports[0].hourly_kwh)==pytest.approx(float(sum(expected)),abs=2e-9)
    statutory=calculated['cases']['actual']['systems']
    assert math.fsum(book.ports[0].hourly_kwh)<statutory['end_uses']['heating']+statutory['end_uses']['dhw']


@pytest.mark.parametrize('key',['grid_all_kwh','grid_regulated_kwh','auxiliary_kwh','lighting_kwh','other_load_kwh',
    'heating_kwh','dhw_kwh','nonrenewable_primary_kwh','pv_kwh','export_kwh','battery_soc_kwh',
    'immersion_kwh','preheat_delivered_kwh','ventilation_kwh','humidity_kwh','cooling_kwh'])
def test_physical_hour_mutation_cannot_hide_in_annual_total(operands,key):
    c,compiled,original=operands;changed=deepcopy(original)
    changed['cases']['actual']['systems']['hourly'][19][key]+=.01
    changed['cases']['actual']['systems']['hourly'][20][key]-=.01
    with pytest.raises(ValueError):provider.physical_book(c,compiled,changed,'same-owner')


@pytest.mark.parametrize('kind',['clock','missing_hour','source_other','source_lighting','source_water','humidity_context','statutory_index_only'])
def test_physical_book_needs_source_hourly_operands(operands,kind):
    c,comp,result=deepcopy(operands)
    if kind=='clock':result['cases']['actual']['systems']['hourly'][1]['hour_of_year']=1
    elif kind=='missing_hour':result['cases']['actual']['systems']['hourly'].pop()
    elif kind=='source_other':comp['services']['other_electricity_kwh'][1]+=.1
    elif kind=='source_lighting':comp['services']['zones']['Z1']['lighting_kwh'][1]+=.1
    elif kind=='source_water':comp['services']['zones']['Z1']['dhw_l'][1]+=.1
    elif kind=='humidity_context':comp['pipeline_input_features'].clear()
    else:result={'statutory_delivered_index_kwh_m2':37.}
    with pytest.raises((ValueError,KeyError)):provider.physical_book(c,comp,result,'same-owner')


def test_source_fixture_reuse_cannot_overwrite_existing_data(source):
    spec=importlib.util.spec_from_file_location('hp023_fixture_again',SCENARIO/'build_fixture.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    with pytest.raises(ValueError,match='fresh private'):module.build(ROOT,source['data'])


@pytest.fixture(scope='module')
def review_sides(source):
    # Source preparation only. Incomplete result cases below deliberately
    # retain method/thermal blockers rather than fabricate annual acceptance.
    return prepare(source)


@pytest.mark.parametrize('side',['before','after'])
@pytest.mark.parametrize('mutation',['valid','water','lighting','flow','configuration'])
def test_real_review_boundary_builds_fresh_document_port_before_verify(source,review_sides,monkeypatch,side,mutation):
    from backend import penb_pipeline_document_inputs as ports
    from backend import penb_reference_calculation as refs,penb_multizone_reporting as capacity
    current=review_sides[side];cfg=current['configuration'];document=source['doc']
    workflow=penb_workflow.report(document)
    operands=provider._compile(document,cfg,workflow)
    assert 'pipeline_document_original_services'not in operands
    observed=ports.build(operands,cfg)
    plan=provider.assessment.reference_plan(operands,cfg)
    references=refs.build_references(operands,cfg,requirement_regime=plan['requirement_regime']or'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    calculated=dict(document_operands=deepcopy(observed),reference_plan=plan,
        reference_capacity_acceptance_by_purpose=capacity.reference_capacity_observations(cfg,operands,references,source_document=document),
        cases={role:{}for role in('actual','reference','reference_requirement')})
    port=calculated['document_operands']
    if mutation!='valid':
        if mutation=='configuration':port['configuration_sha256']='0'*64
        else:
            key={'water':'dhw_l','lighting':'lighting_kwh','flow':'mechanical_flow_m3_h'}[mutation]
            port['zones']['Z1'][key][7]+=.125
            # A caller can rehash its own changed payload; that never makes
            # it the source-owned current service port.
            port['payload_sha256']=ports.digest(port['zones'])
    calls=[];real_build,real_verify=ports.build,ports.verify
    def fresh_build(compiled,configuration):
        calls.append(('build','pipeline_document_original_services'in compiled))
        return real_build(compiled,configuration)
    def fresh_verify(compiled,configuration,value):
        result=real_verify(compiled,configuration,value)
        calls.append(('verify','pipeline_document_original_services'in compiled,result))
        return result
    monkeypatch.setattr(ports,'build',fresh_build);monkeypatch.setattr(ports,'verify',fresh_verify)
    reviewed=provider._review_energy(document,current,calculated)
    assert calls[0]==('build',False)
    assert calls[1][0:2]==('verify',True)
    assert calls[1][2]['verified']is(mutation=='valid')
    assert calls[1][2]['method_acceptance']is False
    service_gaps=[r for r in reviewed['blockers']if r['id']=='fresh_service_operands']
    assert bool(service_gaps)is(mutation!='valid')
    # No thermal/system annual result has been supplied, so only the real
    # service boundary can pass; the complete energy review must stay blocked.
    assert reviewed['physical_energy_pair_side_verified']is False
    assert any(r['id']!='fresh_service_operands'for r in reviewed['blockers'])
