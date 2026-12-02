"""Finite H arithmetic and source-bound orchestration; no annual/PDE run.

Hand cash-flow witnesses are independent of the statutory Edel index. Any
mocked binding below tests invocation/negative propagation only, never an
acceptance claim for the synthetic result-shaped fixture.
"""
from copy import deepcopy
import base64
from fractions import Fraction as F
import gzip
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import penb_chp_alternative as a
from backend import penb_chp_annual as annual, penb_chp_national as national
from backend import penb_active_chp_bridge as bridge
from backend.penb_measures import Alternative
from test_penb_active_ahu_annual import native, basis
from test_penb_chp_annual import profile
from test_penb_chp_national import policy


@pytest.fixture(autouse=True)
def no_annual_thermal_solver(monkeypatch):
    from backend import epb_building, penb_active_coupling
    def forbidden(*args, **kwargs):
        pytest.fail('This development test must not start an annual thermal/coupled solve.')
    monkeypatch.setattr(epb_building, 'calculate', forbidden)
    monkeypatch.setattr(penb_active_coupling, 'coupled_systems', forbidden)


@pytest.fixture(scope='module')
def design():
    building, services = native()  # Typed source construction only; no solver.
    before = profile(building, services)
    raw = before.model_dump(mode='json')
    raw['system_id'] = 'CHP_B_upgrade'
    for point in ['chp100_sup0', 'chp100_sup100']:
        raw['profile'][point]['thermal_efficiency'] /= .95
        raw['profile'][point]['electric_efficiency'] /= .95
        raw['profile'][point]['overall_net_efficiency'] = None
    candidate = annual.AnnualCHP.model_validate(raw)
    p = a.CHPAlternativeProposal(assessment_id='test_CHP_upgrade',
        source_basis=basis('H-paired-source'), technical_basis=basis('installation-permitted'),
        after_chp=candidate, after_national=policy(gross=True),
        after_nameplate=dict(system_id=candidate.system_id, nominal_thermal_output_kw=12.,
            nominal_gross_electric_output_kw=3., source_basis=basis('nameplate-B')),
        after_backup=dict(heating='absent', humidity='absent', dhw='absent', source_basis=basis('no-backup')),
        economics=dict(investment_czk=100., lifetime_years=5., gas_lhv_czk_kwh=2.5,
            electric_import_czk_kwh=6., export_czk_kwh=2., annual_fixed_cost_delta_czk=3.5,
            basis=basis('explicit-nonmarket-prices')))
    return building, services, before, p


def book(gas, grid, chp_export, pv_export=0.):
    return a.PhysicalCashBook(gas_lhv_import_kwh=float(gas), grid_import_kwh=float(grid),
        CHP_grid_export_kwh=float(chp_export), PV_grid_export_kwh=float(pv_export),
        total_grid_export_kwh=float(chp_export+pv_export), source_book_sha256='a'*64)


def compare(design, **changes):
    p = deepcopy(design[3])
    for name, value in changes.pop('economics', {}).items():
        setattr(p.economics, name, value)
    kwargs = dict(before_book=book(100, 10, 5, 2), after_book=book(95, 8, 7, 2),
        before_primary_kwh=10., after_primary_kwh=9.)
    kwargs.update(changes)
    return a.calculate_comparison(p, **kwargs)


def test_fraction_cash_targets_use_meter_imports_and_separate_exports(design):
    # BEFORE=100*5/2+10*6-(5+2)*2=296;
    # AFTER=95*5/2+8*6-(7+2)*2=535/2; saving=296-535/2-7/2=25.
    r = compare(design)
    e = r['economic_derivation']
    assert e['annual_before_cost_czk'] == float(F(296))
    assert e['annual_after_cost_czk'] == float(F(535, 2))
    assert e['annual_saving_czk'] == float(F(25))
    assert r['simple_payback_years'] == float(F(100, 25))
    assert r['technical'] and r['economic'] and r['ecological'] and r['all_feasible']
    assert not e['statutory_Edel_carriers_used_as_cost_inputs']
    assert not r['can_issue'] and not r['full_czech_penb_validated']


def test_equal_payback_to_life_fails_strict_legal_test(design):
    r = compare(design, economics={'lifetime_years': 4.})
    assert r['simple_payback_years'] == 4.
    assert not r['economic'] and not r['all_feasible']
    assert r['reason'] == 'payback_not_shorter_than_life'


@pytest.mark.parametrize('fixed,saving', [(28.5, 0.), (30., -1.5)])
def test_nonpositive_saving_is_assessed_no_with_null_payback(design, fixed, saving):
    r = compare(design, economics={'annual_fixed_cost_delta_czk': fixed})
    assert r['status'] == 'assessed' and r['economic'] is False
    assert r['simple_payback_years'] is None
    assert r['inputs']['economics']['annual_saving_czk'] == saving
    assert r['reason'] == 'nonpositive_annual_saving'
    assert r['all_feasible'] is False
    a.digest(r)  # JSON-safe; no Infinity/NaN 0/0 convention.


def test_primary_equality_is_ecological_yes_without_manufactured_savings(design):
    r = compare(design, before_primary_kwh=-2., after_primary_kwh=-2.)
    assert r['ecological']
    assert compare(design, before_primary_kwh=-2., after_primary_kwh=-1.)['ecological'] is False


@pytest.mark.parametrize('field,value', [('investment_czk', 0.), ('lifetime_years', 0.),
    ('gas_lhv_czk_kwh', -1.), ('electric_import_czk_kwh', True),
    ('export_czk_kwh', float('nan')), ('annual_fixed_cost_delta_czk', float('inf'))])
def test_invalid_or_mutated_price_operands_cannot_bypass_typed_validation(design, field, value):
    with pytest.raises(ValueError):
        compare(design, economics={field: value})


def test_tiny_positive_saving_does_not_serialize_infinite_payback(design):
    p = deepcopy(design[3]); p.economics.investment_czk=1e14
    p.economics.gas_lhv_czk_kwh=1e-310
    p.economics.electric_import_czk_kwh=p.economics.export_czk_kwh=0.
    p.economics.annual_fixed_cost_delta_czk=0.
    with pytest.raises(ValueError, match='nonfinite payback'):
        a.calculate_comparison(p, before_book=book(1,0,0), after_book=book(0,0,0),
            before_primary_kwh=1., after_primary_kwh=0.)


def physical_fixture():
    v = lambda x: [float(x)]+[0.]*8759
    physical=dict(method=annual.METHOD, role='actual', delivered_fuel_energy_basis='net_calorific_value',
        series=dict(fuel_input_lhv_kwh=v(90), physical_grid_export_kwh=v(5)))
    account=dict(method=national.METHOD, role='actual',
        physical_carrier_import_series_kwh=dict(gas=v(100), electricity=v(20)),
        annual_physical_carrier_import_kwh=dict(gas=100., electricity=20.))
    rows=[dict(hour_of_year=i+1,grid_all_kwh=10. if i==0 else 0., export_kwh=2. if i==0 else 0.,
        CHP_physical_grid_export_kwh=5. if i==0 else 0.,total_physical_grid_export_kwh=7. if i==0 else 0.) for i in range(8760)]
    return dict(CHP_annual_physical=physical,CHP_national_accounting=account,
        CHP_PV_composition=dict(method=bridge.METHOD,
            final_physical_grid_import_port='unchanged_residual_PV_hourly_grid_all_kwh'),hourly=rows,
        carriers=dict(gas=3.,electricity=999999.))  # Deliberately distinct, unused legal index.


def test_physical_cash_book_uses_postPV_grid_and_full_fuel_not_Edel():
    systems=physical_fixture();r=a.physical_cost_book(systems)
    assert (r.gas_lhv_import_kwh,r.grid_import_kwh,r.CHP_grid_export_kwh,r.PV_grid_export_kwh)==(100.,10.,5.,2.)
    assert r.source_book_sha256==a.digest(systems)
    systems['carriers'].update(gas=0.,electricity=0.)
    b=a.physical_cost_book(systems)
    assert b.gas_lhv_import_kwh==r.gas_lhv_import_kwh and b.grid_import_kwh==r.grid_import_kwh


@pytest.mark.parametrize('corruption', ['missing_grid','clock','export_alias','excluded_fuel',
    'unknown_fuel','wrong_stage','bad_annual_gas','negative_grid','missing_LHV','reference'])
def test_incomplete_or_wrong_physical_boundaries_are_rejected(corruption):
    s=physical_fixture()
    if corruption=='missing_grid':del s['hourly'][0]['grid_all_kwh']
    elif corruption=='clock':s['hourly'][1]['hour_of_year']=1
    elif corruption=='export_alias':s['hourly'][0]['total_physical_grid_export_kwh']=2.
    elif corruption=='excluded_fuel':s['CHP_national_accounting']['physical_carrier_import_series_kwh']['gas'][0]=80.
    elif corruption=='unknown_fuel':s['CHP_national_accounting']['physical_carrier_import_series_kwh']['wood']=[1.]+[0.]*8759
    elif corruption=='wrong_stage':s['CHP_PV_composition']['final_physical_grid_import_port']='pre_PV_total_grid'
    elif corruption=='bad_annual_gas':s['CHP_national_accounting']['annual_physical_carrier_import_kwh']['gas']=3.
    elif corruption=='negative_grid':s['hourly'][0]['grid_all_kwh']=-1.
    elif corruption=='missing_LHV':del s['CHP_annual_physical']['delivered_fuel_energy_basis']
    elif corruption=='reference':s['CHP_annual_physical']['role']='classification'
    with pytest.raises(ValueError):a.physical_cost_book(s)


def test_export_components_must_remain_separate():
    d=book(1,1,1).model_dump(mode='json');d['total_grid_export_kwh']=2.
    with pytest.raises(ValueError):a.PhysicalCashBook.model_validate(d)


def source_config(p, **changes):
    row=Alternative(id=p.assessment_id,system='cogeneration',technically_feasible=True,
        technical_basis=p.technical_basis)
    for key,value in changes.items():setattr(row,key,value)
    return SimpleNamespace(alternative_assessments=[row])


def test_original_H_source_contains_no_outcome_targets(design):
    p=design[3];row=a._source_alternative(source_config(p),p)
    assert row['before_nonrenewable_primary_kwh'] is None and row['after_nonrenewable_primary_kwh'] is None
    assert row['economics'] is None


@pytest.mark.parametrize('change', [dict(before_nonrenewable_primary_kwh=10.),
    dict(after_nonrenewable_primary_kwh=9.),dict(energy_calculation_basis=basis('cached-old-result')),
    dict(system='heat_pump'),dict(technically_feasible=False),dict(id='other-assessment'),
    dict(technical_basis=basis('changed-installation'))])
def test_old_gas_to_CHP_targets_or_wrong_technical_facts_cannot_be_reused(design,change):
    with pytest.raises(ValueError):a._source_alternative(source_config(design[3],**change),design[3])


def test_proposal_rejects_wrong_role_and_nameplate_and_carrier(design):
    p=design[3].model_dump(mode='json')
    for route,value in [('nameplate','other-unit'),('national','classification'),('fuel','wood')]:
        d=deepcopy(p)
        if route=='nameplate':d['after_nameplate']['system_id']=value
        elif route=='national':d['after_national']['assessment_role']=value
        else:d['after_chp']['fuel_carrier']=value
        with pytest.raises(ValueError):a.CHPAlternativeProposal.model_validate(d)


def test_proposal_comparison_ignores_only_two_server_origin_hashes(design):
    p=design[3];d=p.model_dump(mode='json')
    d['after_chp']['physical_input_sha256']='1'*64;d['after_chp']['services_sha256']='2'*64
    assert a.proposal_operands(p)==a.proposal_operands(d)
    d['economics']['gas_lhv_czk_kwh']=2.6
    assert a.proposal_operands(p)!=a.proposal_operands(d)


def test_review_from_result_does_not_accept_a_cached_PASS_or_missing_context():
    r=a.review_from_result(dict(chp_alternative_cases={'fake':dict(paired_review={'verified':True})}),
        SimpleNamespace(alternative_assessments=[]),'fake')
    assert not r['verified'] and r['assessment'] is None and r['reasons']


def test_fresh_review_invokes_binding_and_selected_rule_not_cached_result(monkeypatch):
    from backend import penb_active_acceptance as binding,penb_active_scope as scope
    calls=[]
    def independent(*args,**kwargs):
        calls.append('binding');return dict(verified=False,reasons=['intentional source mismatch'])
    def method(*args,**kwargs):
        calls.append('method');return dict(verified=False,reasons=['intentional selected-method mismatch'])
    monkeypatch.setattr(binding,'evaluate',independent)
    monkeypatch.setattr(scope,'_chp_selected_statutory_rule',method)
    active=SimpleNamespace(model_dump=lambda **_: {},ahu={})
    with pytest.raises(ValueError,match='intentional source mismatch'):
        a._fresh_case_review(None,{},active,dict(paired_review={'verified':True}))
    assert calls==['binding']  # Invalid source must stop before dereferencing its book.


def test_persisted_context_rejects_unknown_types_and_nonfinite_values():
    with pytest.raises(ValueError,match='Unsupported persisted'):
        a.digest({'callback':lambda:None})
    with pytest.raises(ValueError,match='nonfinite'):
        a.digest({'value':float('inf')})
    with pytest.raises(ValueError,match='string keys'):
        a.digest({1:'not-a-known-JSON-source-field'})


def test_identical_product_with_renamed_metadata_is_not_an_upgrade(design):
    building,services,before,p=design
    from backend.penb_active_systems import ActiveSystems
    active=ActiveSystems(method='source-owned-active-systems-composition-v1',chp={'actual':before},
        chp_national={'actual':p.after_national})
    raw=p.model_dump(mode='json');raw['after_chp']=before.model_dump(mode='json')
    raw['after_chp']['system_id']='renamed-identical-source'
    raw['after_chp']['source_basis']=basis('renamed-source')
    raw['after_nameplate']['system_id']='renamed-identical-source'
    unchanged=a.CHPAlternativeProposal.model_validate(raw)
    with pytest.raises(ValueError,match='retained identical CHP'):
        a._candidate_design(unchanged,active,dict(actual=building,pipeline_active_original_services=services))


def test_identical_numeric_product_with_new_system_and_device_ids_is_rejected(design):
    building,services,before,p=design
    from backend.penb_active_systems import ActiveSystems
    active=ActiveSystems(method='source-owned-active-systems-composition-v1',chp={'actual':before},
        chp_national={'actual':p.after_national})
    raw=p.model_dump(mode='json');raw['after_chp']=before.model_dump(mode='json')
    raw['after_chp']['system_id']='renamed-system-only'
    raw['after_chp']['profile']['device_id']='renamed-device-only'
    raw['after_nameplate']['system_id']='renamed-system-only'
    candidate=a.CHPAlternativeProposal.model_validate(raw)
    assert candidate.after_chp.profile.chp100_sup0==before.profile.chp100_sup0
    assert candidate.after_chp.profile.chp100_sup100==before.profile.chp100_sup100
    with pytest.raises(ValueError,match='retained identical CHP'):
        a._candidate_design(candidate,active,dict(actual=building,pipeline_active_original_services=services))


def test_candidate_only_replaces_actual_CHP_and_strips_recursive_proposals(design):
    building,services,before,p=design
    from backend.penb_active_systems import ActiveSystems
    active=ActiveSystems(method='source-owned-active-systems-composition-v1',chp={'actual':before},
        chp_national={'actual':p.after_national})
    original=active.model_dump_json()
    a0,b=a._candidate_design(p,active,dict(actual=building,pipeline_active_original_services=services))
    assert active.model_dump_json()==original
    assert b.chp['actual'].system_id==p.after_chp.system_id
    assert b.chp_nameplates['actual'].system_id==p.after_chp.system_id
    assert b.ahu==a0.ahu and b.coil_supplies==a0.coil_supplies
    if hasattr(b,'alternative_chp'):assert b.alternative_chp=={}


@pytest.fixture(scope='module')
def persisted_plumbing_fixture(design):
    """Typed transport only: result-shaped books are NOT energy acceptance."""
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_assessment_models import Assessment
    building,services,before,p=design
    cfg=Assessment(constructions={'wall':dict(u_w_m2k=.3,capacity_j_m2k=1000.)},
        reference_un20={'wall':.3},reference_values_basis='Fictional serializer unit inputs',
        alternative_assessments=source_config(p).alternative_assessments)
    active=ActiveSystems(method='source-owned-active-systems-composition-v1',chp={'actual':before},
        chp_national={'actual':p.after_national},alternative_chp={p.assessment_id:p})
    compiled=dict(actual=building,configuration_sha256=a.digest(cfg),services=services,
        pipeline_active_original_services=services,pipeline_active_systems=active.model_dump(mode='json'))
    systems=physical_fixture();systems['recoverable_zone_kwh']={'Z1':[0.]*8760}
    baseline=dict(physical_input=building,active_normalized_base=building,systems=systems,
        thermal=dict(hourly=[dict(zones={'Z1':dict(power_w=1.,air_temperature_c=20.)}) for _ in range(8760)],
            partition_hourly=[[] for _ in range(8760)],annual_heating_need_kwh=8.76),
        applied_recoveries_kwh={'Z1':[0.]*8760},active_supply_iteration_difference=dict(temperature_k=0.,flow_m3_h=0.,direct_gain_w=0.,humidity_kg_kg=0.),
        applied_ahu_result=None,current_ahu_result=None,active_origin_physical_input_sha256=hashlib.sha256(building.model_dump_json().encode()).hexdigest(),
        recoverable_loss_iterations=1,maximum_recoverable_iteration_difference_kwh=0.,internal_gain_recovery_audit={})
    candidate=deepcopy(baseline)
    key='alternative_chp_'+p.assessment_id
    context=a.make_review_context(configuration=cfg,compiled=compiled,active_systems=active,
        source_active_systems=active,baseline_case=baseline,candidate_case=candidate,candidate_case_key=key)
    record=dict(proposal=p.model_dump(mode='json'),baseline_case_key='recommended_package',
        candidate_case_key=key,review_context=context,paired_review=dict(verified=True))
    from backend.penb_assessment import compact
    compacted=compact(dict(cases={'recommended_package':baseline,key:candidate}))
    result=dict(chp_alternative_cases={p.assessment_id:record},
        cases=a._plain(compacted['cases']),
        evidence_workflow=dict(active_systems_intake=dict(active_systems_sha256=a.digest(active))),
        combined_measures_review=dict(configuration_sha256=a.digest(cfg)))
    return result,cfg,p,baseline


def test_self_contained_context_restores_only_fixed_typed_inputs_and_reinvokes_review(
        persisted_plumbing_fixture,monkeypatch):
    result,cfg,p,full=persisted_plumbing_fixture;calls=[]
    from backend.epb_building import Building
    def plumbing_only(**kwargs):
        assert isinstance(kwargs['compiled']['actual'],Building)
        assert isinstance(kwargs['baseline_case']['physical_input'],Building)
        assert isinstance(kwargs['candidate_case']['active_normalized_base'],Building)
        assert len(kwargs['baseline_case']['thermal']['hourly'])==8760
        assert len(kwargs['baseline_case']['systems']['hourly'])==8760
        assert len(kwargs['baseline_case']['systems']['recoverable_zone_kwh']['Z1'])==8760
        assert kwargs['baseline_case']['active_supply_iteration_difference']['temperature_k']==0.
        assert kwargs['proposal'].assessment_id==p.assessment_id
        calls.append(kwargs)
        return dict(verified=False,reasons=['explicit mock: no physical books were solved'],assessment=None,proof=None)
    monkeypatch.setattr(a,'review_pair',plumbing_only)
    r=a.review_from_result(result,cfg.model_dump(mode='json'),p.assessment_id)
    assert len(calls)==1 and not r['verified']
    assert r['candidate_case_key']=='alternative_chp_'+p.assessment_id
    assert 'explicit mock' in r['reasons'][0]


@pytest.mark.parametrize('wrong', ['source_anchor','source_price','baseline_cfg','native_input',
    'case_key','baseline_key','missing_context','cached_PASS_only'])
def test_persisted_context_rejects_replaced_operands_before_reviewer(
        persisted_plumbing_fixture,monkeypatch,wrong):
    original,cfg,p,_=persisted_plumbing_fixture;r=deepcopy(original)
    record=r['chp_alternative_cases'][p.assessment_id];context=record['review_context']
    if wrong=='source_anchor':r['evidence_workflow']['active_systems_intake']['active_systems_sha256']='0'*64
    elif wrong=='source_price':record['proposal']['economics']['gas_lhv_czk_kwh']=99.
    elif wrong=='baseline_cfg':context['configuration']['address']='changed package'
    elif wrong=='native_input':context['case_native_inputs']['recommended_package']['physical_input_native_json']='{}'
    elif wrong=='case_key':record['candidate_case_key']='actual'
    elif wrong=='baseline_key':record['baseline_case_key']='actual'
    elif wrong=='missing_context':record.pop('review_context')
    else:record.clear();record['paired_review']={'verified':True}
    monkeypatch.setattr(a,'review_pair',lambda **_:pytest.fail('Bad source context reached review_pair'))
    reviewed=a.review_from_result(r,cfg,p.assessment_id)
    assert not reviewed['verified'] and reviewed['assessment'] is None and reviewed['reasons']


def test_result_shaped_fixture_does_not_pass_real_energy_review(persisted_plumbing_fixture):
    result,cfg,p,_=persisted_plumbing_fixture
    r=a.review_from_result(result,cfg,p.assessment_id)
    assert not r['verified'] and r['reasons']
    assert 'Fresh CHP H source/selected-method review failed' in r['reasons'][0]


def test_run_dispatches_only_explicit_candidate_and_never_recursive_alternatives(
        persisted_plumbing_fixture,monkeypatch):
    from backend.penb_assessment_models import Assessment
    from backend.penb_active_systems import ActiveSystems
    from backend.epb_building import Building
    from backend import penb_active_coupling as coupling
    result,cfg,p,_=persisted_plumbing_fixture
    record=result['chp_alternative_cases'][p.assessment_id];context=record['review_context']
    compiled=deepcopy(context['compiled'])
    compiled['actual']=Building.model_validate_json(context['actual_input_native_json'])
    compiled['services']=deepcopy(compiled['services'])
    compiled['services']['zones']['Z1']['hourly_gain_sources_w']={'report_only':[1.]*8760}
    active=ActiveSystems.model_validate(context['active_systems']);calls=[]
    baseline=a._restore_case(result['cases']['recommended_package'],
        context['case_native_inputs']['recommended_package'])
    marker={'mock_solver_only':True}
    monkeypatch.setattr(a,'_fresh_case_review',lambda *args:calls.append('fresh-baseline') or {})
    def solver(case,services,configuration,**kwargs):
        calls.append('candidate-solver')
        assert kwargs['active_systems'].chp['actual'].system_id==p.after_chp.system_id
        assert kwargs['active_systems'].alternative_chp=={}
        assert kwargs['compiled']['pipeline_active_systems']==kwargs['active_systems'].model_dump(mode='json')
        assert 'hourly_gain_sources_w' not in services['zones']['Z1']
        assert kwargs['compiled']['services']==services
        assert 'is_reference' not in kwargs and 'reference_purpose' not in kwargs
        assert case.model_dump_json()==compiled['actual'].model_dump_json()
        return marker
    def pair(**kwargs):
        calls.append('fresh-pair-review')
        assert kwargs['baseline_case'] is baseline and kwargs['candidate_case'] is marker
        return dict(verified=False,reasons=['mocked orchestration is not a physics PASS'])
    monkeypatch.setattr(coupling,'coupled_systems',solver)
    monkeypatch.setattr(a,'review_pair',pair)
    response=a.run(proposal=p,baseline_case=baseline,configuration=cfg,
        compiled=compiled,active_systems=active)
    assert calls==['fresh-baseline','candidate-solver','fresh-pair-review']
    assert response['candidate_case'] is marker and not response['verified']
    assert 'alternative_chp' in compiled['pipeline_active_systems']


def test_actual_closed_compact_roundtrip_restores_every_removed_field_without_mock(
        persisted_plumbing_fixture):
    result,cfg,p,full=persisted_plumbing_fixture
    row=result['cases']['recommended_package']
    assert 'hourly' not in row['thermal'] and 'hourly' not in row['systems']
    assert 'recoverable_zone_kwh' not in row['systems']
    assert 'current_ahu_result' not in row and 'applied_recoveries_kwh' not in row
    native=result['chp_alternative_cases'][p.assessment_id]['review_context']['case_native_inputs']['recommended_package']
    restored=a._restore_case(row,native)
    assert a.digest(restored)==a.digest(full)
    assert a._plain(restored)==a._plain(full)
    # A full case also roundtrips, and an existing conflicting field cannot
    # be silently replaced by the compressed proof.
    assert a.digest(a._restore_case(full,native))==a.digest(full)
    conflict=dict(full,active_origin_physical_input_sha256='b'*64)
    with pytest.raises(ValueError,match='conflicts'):
        a._restore_case(conflict,native)


def repack(raw):
    packed=gzip.compress(raw,mtime=0)
    return dict(method=a.WITNESS_METHOD,gzip_base64=base64.b64encode(packed).decode('ascii'),
        compressed_size_bytes=len(packed),uncompressed_size_bytes=len(raw),
        compressed_sha256=hashlib.sha256(packed).hexdigest(),uncompressed_sha256=hashlib.sha256(raw).hexdigest())


@pytest.mark.parametrize('wrong', ['base64','compressed_sha','raw_sha','size_bool','size_oversize',
    'compressed_size_oversize','declared_small_bomb','truncated','concatenated','trailing',
    'duplicate','NaN','overflow','nonUTF8','bad_JSON','unknown_schema','wrong_clock','oversized_int'])
def test_strict_bounded_case_codec_rejects_corrupt_or_ambiguous_payloads(
        persisted_plumbing_fixture,wrong):
    result,cfg,p,full=persisted_plumbing_fixture
    w=a.pack_case_witness(full)
    if wrong=='base64':w['gzip_base64']='!'+w['gzip_base64'][1:]
    elif wrong=='compressed_sha':w['compressed_sha256']='0'*64
    elif wrong=='raw_sha':w['uncompressed_sha256']='0'*64
    elif wrong=='size_bool':w['uncompressed_size_bytes']=True
    elif wrong=='size_oversize':w['uncompressed_size_bytes']=a.MAX_WITNESS_BYTES+1
    elif wrong=='compressed_size_oversize':w['compressed_size_bytes']=a.MAX_COMPRESSED_WITNESS_BYTES+1
    elif wrong=='declared_small_bomb':w=repack(b' '*100000);w['uncompressed_size_bytes']=1
    elif wrong in {'truncated','concatenated','trailing'}:
        packed=base64.b64decode(w['gzip_base64'])
        packed=packed[:-5] if wrong=='truncated' else packed+gzip.compress(b'{}') if wrong=='concatenated' else packed+b'bad-tail'
        w.update(gzip_base64=base64.b64encode(packed).decode('ascii'),compressed_size_bytes=len(packed),
            compressed_sha256=hashlib.sha256(packed).hexdigest())
    elif wrong=='duplicate':w=repack(b'{"case_fields":{},"case_fields":{}}')
    elif wrong=='NaN':w=repack(b'{"x":NaN}')
    elif wrong=='overflow':w=repack(b'{"x":1e9999}')
    elif wrong=='nonUTF8':w=repack(b'\xff')
    elif wrong=='bad_JSON':w=repack(b'{"unclosed":')
    elif wrong=='unknown_schema':w=repack(b'{"unreviewed_schema":{}}')
    elif wrong=='oversized_int':w=repack(b'{"x":'+b'1'*65+b'}')
    else:
        payload=a.unpack_case_witness(w);payload['systems_fields']['hourly'][10]['hour_of_year']=11.5
        w=repack(json.dumps(payload,separators=(',',':')).encode())
    with pytest.raises(ValueError):a.unpack_case_witness(w)


def test_case_codec_retains_known_bound_supply_type_without_dynamic_imports(
        persisted_plumbing_fixture):
    from backend.penb_active_ahu_models import BoundActiveSupply
    result,cfg,p,source=persisted_plumbing_fixture;full=deepcopy(source)
    supply=BoundActiveSupply(method='freshly-calculated-active-AHU-signed-supply-v1',
        source_basis=basis('port'),thermal_iteration_basis=basis('port-T'),role='actual',zone_id='Z1',
        climate_sha256='a'*64,source_profile_sha256='b'*64,upstream_result_sha256='c'*64,
        calendar='hourly_nonleap_local_standard_time_no_DST',warmup='repeat_final_744_hours_of_same_year',
        supply_temperature_c=[20.]*8760,eligible_flow_m3_h=[100.]*8760,unrecovered_flow_m3_h=[0.]*8760,
        additional_room_convective_gain_w=[0.]*8760,fan_energy_accounting='existing_ventilation_ledger_once',
        active_treatment=True)
    full['current_ahu_result']={'bound_supply_by_zone':{'Z1':supply}}
    full['applied_ahu_result']={'bound_supply_by_zone':{'Z1':supply}}
    from backend.penb_assessment import compact
    row=compact(dict(cases={'actual':full}))['cases']['actual']
    original=result['chp_alternative_cases'][p.assessment_id]['review_context']['case_native_inputs']['recommended_package']
    native=dict(original,missing_case_witness=a.pack_case_witness(full))
    restored=a._restore_case(row,native)
    assert isinstance(restored['current_ahu_result']['bound_supply_by_zone']['Z1'],BoundActiveSupply)
    assert a.digest(restored)==a.digest(full)


def test_real_V5_selected_case_closed_compact_roundtrip_and_native_integrity_without_mock():
    """Actual frozen source case transport; NOT a new H or annual approval."""
    from backend import penb_pipeline_checkpoint as checkpoint
    from backend import penb_active_acceptance as binding
    from backend.penb_assessment import compact
    base=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28'
    selected=base/'H-upgrade-integration058/real-V5-case-fixture001'
    assert hashlib.sha256((selected/'calculated.json.gz').read_bytes()).hexdigest()=='413b4ad51c83b3b098aa0f1d28902b05cd7e745f50d56f9d835716da557d108a'
    origin=json.loads((base/'runtime005/implementation-freeze001.json').read_text())
    payload=checkpoint.load(selected,implementation=origin,phase='calculated')
    full=payload['selected_case']
    witness=a.pack_case_witness(full)
    row=compact(dict(cases={'recommended_package':full}))['cases']['recommended_package']
    assert 'current_ahu_result' not in row and 'hourly' not in row['thermal']
    native=dict(physical_input_native_json=full['physical_input'].model_dump_json(),
        active_normalized_base_native_json=full['active_normalized_base'].model_dump_json(),
        missing_case_witness=witness)
    restored=a._restore_case(row,native)
    assert a.digest(restored)==a.digest(full)
    assert len(restored['thermal']['hourly'])==len(restored['systems']['hourly'])==8760
    # Real existing native-clock/annual-sum guard, no mocked binding and no
    # rerun of the PDE. Full current H pair still requires the candidate solve.
    binding._native(restored['physical_input'],restored['thermal'])
    from backend.penb_active_ahu_models import BoundActiveSupply
    assert all(isinstance(v,BoundActiveSupply) for v in restored['current_ahu_result']['bound_supply_by_zone'].values())
    corrupt=dict(restored,thermal=dict(restored['thermal']))
    corrupt['thermal']['hourly']=[dict(restored['thermal']['hourly'][0])]+restored['thermal']['hourly'][1:]
    corrupt['thermal']['hourly'][0]['zones']={z:dict(v) for z,v in restored['thermal']['hourly'][0]['zones'].items()}
    zid=next(iter(corrupt['thermal']['hourly'][0]['zones']))
    corrupt['thermal']['hourly'][0]['zones'][zid]['power_w']+=1000.
    with pytest.raises(ValueError,match='Annual native'):
        binding._native(corrupt['physical_input'],corrupt['thermal'])
    assert witness['uncompressed_size_bytes']<=a.MAX_WITNESS_BYTES


def test_hourly_chp_cash_book_prices_full_fuel_and_actual_combined_export():
    from backend.penb_alternative_cashflow import compare
    from test_penb_alternative_cashflow import basis, economics

    systems = physical_fixture()
    series = systems['CHP_annual_physical']['series']
    series['non_EPB_self_use_kwh'] = [3.] + [0.] * 8759
    series['non_EPB_grid_input_kwh'] = [2.] + [0.] * 8759
    other = [5.] + [0.] * 8759
    book = a.hourly_cost_book(systems, 'same-building', other)
    assert [p.hourly_kwh[0] for p in book.ports] == [100., 10., 7.]
    assert book.other_load_profile_kwh == other

    prices = economics()
    tariff = prices['tariffs'][-1]
    tariff['port_id'] = 'grid'
    tariff.pop('czk_per_kwh')
    blocks = [dict(end_hour=1, czk_per_kwh=3.), dict(end_hour=8760, czk_per_kwh=0.)]
    tariff['hourly_tariff'] = dict(before=blocks, after=blocks, source_basis=basis(),
        calendar='nonleap_hour_ending_1_to_8760')
    costs = compare(book, book, prices)
    assert costs['before']['annual_import_cost_czk'] == 310.
    assert costs['before']['annual_actual_export_credit_czk'] == 21.
    with pytest.raises(ValueError, match='Original non-EPB load'):
        a.hourly_cost_book(systems, 'same-building', [0.] * 8760)


def test_h_study_replays_chp_upgrade_with_hourly_meter_books(monkeypatch):
    from backend import penb_alternative_chp as provider, penb_alternative_study as study
    from backend import penb_pipeline_calculation as pipeline
    from backend.penb_alternative_models import Candidate
    from test_penb_alternative_cashflow import candidate

    raw = candidate('cogeneration')
    raw['economics']['tariffs'][-1]['port_id'] = 'grid'
    proposal = Candidate.model_validate(raw)
    plants = {'before': 'existing', 'after': 'upgrade'}
    original_load = [5.] + [0.] * 8759
    prepared = dict(document=object(), proposal=proposal, binding={'source': 'test'},
        **{side: dict(configuration=object(), active_systems=plant,
                     compiled={'pipeline_active_systems': {'chp': {'actual': plant}},
                               'pipeline_active_original_services': {'other_electricity_kwh': original_load}})
           for side, plant in plants.items()})
    monkeypatch.setattr(provider, 'prepare', lambda *args: prepared)
    monkeypatch.setattr(provider, '_review_energy',
        lambda *args: dict(physical_energy_pair_side_verified=True))
    def calculate(*args, active_systems, **kwargs):
        systems = physical_fixture()
        series = systems['CHP_annual_physical']['series']
        series['non_EPB_self_use_kwh'] = [3.] + [0.] * 8759
        series['non_EPB_grid_input_kwh'] = [2.] + [0.] * 8759
        upgraded = active_systems == 'upgrade'
        systems['annual_nonrenewable_primary_kwh'] = 50. if upgraded else 100.
        if upgraded:
            systems['hourly'][0]['grid_all_kwh'] = 5.
        return {'cases': {'actual': {'systems': systems}}}

    monkeypatch.setattr(pipeline, 'calculate', calculate)
    request = study.PreviewRequest(revision=1, study_id='study')
    assert study._provider('chp_upgrade_v1') is provider
    result = provider.run('building', request.revision, request.study_id, proposal.id)
    assert result['comparison']['cashflow']['annual_saving_czk'] == 30. - 75.
    reviewed = study._review_pair('building', request, proposal, result)
    assert reviewed['numerical_pair_freshly_reviewed']
    result['cases_by_side']['after']['cases']['actual']['systems']['hourly'][0]['grid_all_kwh'] = 6.
    with pytest.raises(ValueError, match='financial/primary result differs'):
        study._review_pair('building', request, proposal, result)


def test_installation_adds_an_actual_chp_from_its_own_source(design):
    from backend import penb_alternative_chp as provider, penb_alternative_registry as registry
    from backend.penb_alternative_models import Candidate
    from test_penb_alternative_cashflow import candidate, ref

    building, services, _, upgrade = design
    raw = upgrade.model_dump(mode='json', exclude={'economics'})
    installation = a.CHPInstallationDesign.model_validate(raw)
    proposal = candidate('cogeneration')
    proposal['id'] = installation.assessment_id
    proposal['design'] = dict(provider_id='chp_installation_v1',
        source_ref=dict(ref(), asset_sha256=installation.source_basis.sha256))
    assert registry.inspect_design(Candidate.model_validate(proposal), raw)['typed_payload_validated']
    compiled = dict(actual=building, services=services)
    active = provider._installation_design(installation, compiled)
    assert set(active.chp) == {'actual'}
    assert active.chp['actual'] == installation.after_chp
    with pytest.raises(ValueError, match='physical and services origin'):
        provider._installation_design(installation, dict(compiled, services={}))


def test_chp_installation_baseline_prices_actual_gas_and_other_electricity():
    from backend import penb_alternative_chp as provider, penb_systems
    from backend.penb_assessment_models import Generator
    from test_penb_assessment import service_fixture

    cfg, services, thermal = service_fixture()
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=.8,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    services['other_electricity_kwh'] = [2.] * 8760
    result = {'cases': {'actual': {'thermal': thermal,
        'systems': penb_systems.calculate(thermal, services, cfg)}}}
    compiled = {'pipeline_active_original_services': services}
    book = provider.physical_book(cfg, compiled, result, 'building')
    assert book.other_load_profile_kwh == [2.] * 8760
    assert [port.hourly_kwh[0] for port in book.ports] == [1.25, 2., 0.]
    result['cases']['actual']['systems']['hourly'][0]['grid_all_kwh'] = 0.
    with pytest.raises(ValueError, match='baseline physical operands changed'):
        provider.physical_book(cfg, compiled, result, 'building')


def test_chp_installation_baseline_with_independent_solar_prices_only_gas_and_grid():
    from math import fsum
    from backend import penb_alternative_chp as provider, penb_solar_thermal_main as solar_main
    from backend import penb_solar_thermal_services
    from backend.penb_assessment_models import Generator, Photovoltaic
    from backend.penb_solar_thermal_hourly import CollectorLoopLocation
    from test_penb_assessment import service_fixture
    from test_penb_solar_thermal_hourly import spec

    cfg, services, thermal = service_fixture()
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=.8,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    services['other_electricity_kwh'] = [2.] * 8760
    solar = spec(serve_dhw=False)
    solar.collector.loop_location = CollectorLoopLocation(code='OUT', source_basis=solar.source_basis)
    systems = penb_solar_thermal_services.calculate(
        thermal, services, cfg, solar_context=solar_main.context(cfg, solar))
    result = {'cases': {'actual': {'thermal': thermal, 'systems': systems}}}
    compiled = dict(pipeline_active_original_services=services, pipeline_solar_thermal=solar.model_dump(mode='json'))
    book = provider.physical_book(cfg, compiled, result, 'building')
    ports = {port.port_id: port.hourly_kwh for port in book.ports if port.direction == 'import'}
    assert set(ports) == {'gas', 'grid'}
    solar_heat = systems['carriers']['onsite_solar_thermal']
    assert solar_heat > 0.
    assert fsum(ports['gas']) == pytest.approx((8760. - solar_heat) / .8)
    solar_hours = systems['solar_thermal']['hourly']
    assert fsum(ports['grid']) == pytest.approx(2. * 8760 + fsum(
        row['pump_kwh'] + row['controller_kwh'] for row in solar_hours))
    with pytest.raises(ValueError, match='identical sourced solar'):
        provider.physical_book(cfg, dict(pipeline_active_original_services=services), result, 'building')
    solar_hours[20]['pump_kwh'] += .01
    with pytest.raises(ValueError, match='Hodinová bilance solární varianty'):
        provider.physical_book(cfg, compiled, result, 'building')
    with pytest.raises(ValueError, match='independent heating-only'):
        provider.independent_heating_solar(cfg, spec(serve_heating=False))
    cfg.pv = Photovoltaic(capacity_kwp=2.)
    with pytest.raises(ValueError, match='do not admit PV'):
        provider.independent_heating_solar(cfg, solar)


def test_chp_installation_prepare_owns_the_same_registered_solar_in_both_cases(design, monkeypatch):
    from backend import penb_alternative_chp as provider, penb_alternative_intake as intake
    from backend import penb_alternative_study as study, penb_solar_thermal_main as solar_main
    from backend.penb_alternative_models import Candidate
    from backend.penb_pipeline_measures import Package
    from test_penb_alternative_cashflow import candidate, ref
    from test_penb_solar_thermal_main import document_with_solar

    building, services, _, upgrade = design
    installation = a.CHPInstallationDesign.model_validate(upgrade.model_dump(mode='json', exclude={'economics'}))
    raw = candidate('cogeneration')
    raw.update(id=installation.assessment_id, source_basis=installation.technical_basis.model_dump(mode='json'),
        design=dict(provider_id='chp_installation_v1',
            source_ref=dict(ref(), asset_sha256=installation.source_basis.sha256)))
    raw['economics']['tariffs'][-1]['port_id'] = 'grid'
    proposal = Candidate.model_validate(raw)
    doc, solar = document_with_solar()
    b = solar.source_basis
    package = Package(id='envelope', source_basis=b,
        changes=[dict(id='wall', title='Doložené zateplení stěny', source_basis=b,
            path='constructions.wall.u_w_m2k', value=.2)],
        measures=[dict(id='wall', description='Doložené zateplení stěny', technical_feasibility_basis=b)],
        indoor_environment_and_cost_effectiveness_basis=b)
    receipt = dict(source_intake_complete=True, preview_sha256='test-preview', baseline=dict(
        full_package=package.model_dump(mode='json'), excluded_alternative_measure_ids=[]))
    monkeypatch.setattr(study, '_source', lambda *_: (doc, SimpleNamespace(candidates=[proposal]), receipt))
    monkeypatch.setattr(intake, '_ref', lambda *_: (installation.model_dump(mode='json'), {}))
    monkeypatch.setattr(provider, '_compile',
        lambda *_, **__: dict(actual=building, services=services))
    original_workflow = solar_main.workflow
    def source_workflow(document, report):
        current = original_workflow(document, report)
        current['calculation']['configuration']['alternative_assessments'] = [
            dict(id=proposal.id, system='cogeneration', technically_feasible=True,
                 technical_basis=proposal.source_basis.model_dump(mode='json'))]
        return current
    monkeypatch.setattr(solar_main, 'workflow', source_workflow)
    prepared = provider.prepare(doc.id, doc.revision, 'study', proposal.id)
    assert prepared['before']['active_systems'] is None
    assert prepared['after']['active_systems'].chp['actual'] == installation.after_chp
    assert prepared['binding']['installed_solar_sha256'] == provider.digest(solar)
    for role in ('before', 'after'):
        assert prepared[role]['solar_installed'] == solar
        assert prepared[role]['compiled']['pipeline_solar_thermal'] == solar.model_dump(mode='json')
        assert prepared[role]['configuration'].constructions['wall'].u_w_m2k == .2


@pytest.mark.parametrize('upgrade', [False, True])
def test_selected_chp_is_a_separate_recommendation_measure_and_active_design(design, upgrade, monkeypatch):
    from backend import penb_active_variants, penb_reference_calculation, penb_assessment_calc
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_assessment_models import Assessment
    from backend.penb_pipeline_measures import Package, apply
    from backend.penb_recommendation_factory import CombinationContext, compose
    from backend.penb_alternative_intake import digest

    building, services, old, proposal = design
    selected = proposal if upgrade else a.CHPInstallationDesign.model_validate(
        proposal.model_dump(mode='json', exclude={'economics'}))
    b = basis('source-for-recommendation')
    baseline = Package.model_validate(dict(id='baseline', source_basis=b,
        changes=[dict(id='wall', title='Insulate facade', source_basis=b,
            path='constructions.wall.u_w_m2k', value=.2)],
        measures=[dict(id='wall', description='Insulate the exterior facade.', technical_feasibility_basis=b)],
        indoor_environment_and_cost_effectiveness_basis=b))
    context = CombinationContext(kind='penb_source_combination_context_v1',
        package_id='recommendation', study_id='study', baseline_package_sha256=digest(baseline.model_dump(mode='json')),
        selected_candidate_ids=[proposal.assessment_id], source_basis=b, indoor_environment_and_cost_effectiveness_basis=b)
    package = compose(baseline, {proposal.assessment_id: selected}, context)
    package = Package.model_validate_json(package.model_dump_json())
    assert package.chp_designs[proposal.assessment_id] == selected
    assert package.alternative_measure_ids == {proposal.assessment_id: [proposal.assessment_id]}
    assert package.measures[-1].reporting_step == 'systems'
    cfg = Assessment(constructions={'wall': dict(u_w_m2k=.3, capacity_j_m2k=1000.)},
        reference_un20={'wall': .3}, reference_values_basis='Synthetic reference',
        alternative_assessments=source_config(proposal).alternative_assessments)
    changed = apply(cfg, package)
    assert changed.constructions['wall'].u_w_m2k == .2
    assert changed.heating == cfg.heating
    current = ActiveSystems(method='source-owned-active-systems-composition-v1', chp={'actual': old},
        chp_national={'actual': proposal.after_national}) if upgrade else None
    monkeypatch.setattr(penb_assessment_calc, 'reference_plan', lambda *a: {'requirement_applicable': False, 'requirement_regime': None})
    monkeypatch.setattr(penb_reference_calculation, 'build_references', lambda *a, **k: {})
    active = penb_active_variants.derive(current, dict(actual=building, services=services), changed, package)
    assert active.chp['actual'] == proposal.after_chp
    assert not active.alternative_chp
    assert 'chp_designs' not in baseline.model_dump(mode='json')
