"""Current published tests execute; source conflicts cannot become acceptance."""
import gzip
import json
import copy
from pathlib import Path
import pytest
from backend import penb_iso_tests as iso,penb_hourly


def test_current_test_cell_uses_prescribed_classes_and_source_floor_network():
    def load(name):
        return penb_hourly.HourlyZone.model_validate(json.loads(gzip.decompress((iso.DATA/(name+'-input.json.gz')).read_bytes())))
    light,heavy=load('600'),load('900')
    assert not json.loads((iso.DATA/'source.json').read_text())['epb_demo_operands_used']
    assert sum(s.area_m2 for s in light.surfaces)==171.6
    assert all(s.capacity_j_m2k==50000 for s in light.surfaces if s.kind=='opaque')
    assert next(s for s in heavy.surfaces if s.id=='south-wall').capacity_j_m2k==175000
    floor=next(s for s in heavy.surfaces if s.id=='floor')
    assert floor.solar_absorptance==.6 and floor.solar_plane=='FLOOR_EXPLICIT'
    assert all(h.irradiation_w_m2['FLOOR_EXPLICIT']==0 for h in heavy.hours)
    assert floor.capacity_j_m2k==110000
    assert penb_hourly._nodes(floor)[1][0]==.04
    assert load('640').hours[0].heating_setpoint_c==10
    assert load('640').hours[7].heating_setpoint_c==20
    assert load('600FF').heating_capacity_w==0


def test_all_six_report_required_outputs_without_forged_tolerance_or_targets():
    r=iso.run()
    assert r['all_cases_executed'] and r['executed_cases']==6
    assert not r['all_cases_accepted'] and not r['can_issue']
    assert r['normative_acceptance_tolerance'] is None
    assert r['all_required_reporting_checks_passed']
    assert r['mandatory_test_procedure']['complete']
    assert r['mandatory_test_procedure']['numerical_implementation_check_passed']
    assert r['indicative_table_precision']['optional']
    assert r['indicative_table_precision']['numeric_normative_pass_criterion'] is None
    assert not r['indicative_table_precision']['discrepancies_are_independent_code_defects']
    assert r['floor_optical_source_review']['remaining_optical_source_uncertainty']
    assert r['procedural_reporting_verified'] and r['required_case_set_verified']
    assert r['current_clause_review']['annual_monthly_and_both_selected_days_reported']==r['procedural_reporting_verified']
    assert r['selected_july_day_reported']
    assert r['scoped_numerical_verification']['verified'] and not r['blocks_complete_penb']
    assert r['scoped_numerical_verification']['scope']=='single_zone_outdoor_sensible_current_equations'
    assert not r['scoped_numerical_verification']['normative_acceptance']
    assert r['source_input_uncertainty_preserved'] and not r['original_table_discrepancies_resolved']
    assert not r['numeric_reference_matching_required']
    correction=r['current_source_review']['review']['official_correction']
    assert correction['catalogue']=='516447' and correction['all_pages_reviewed']==2
    assert not correction['changes_section7_2_targets']
    assert r['summary']['comparisons']==340
    assert r['summary']==dict(comparisons=340,within_printed_precision=25,outside_printed_precision=315)
    assert r['independent_equation_checks']['passed_cases']==6
    assert r['independent_equation_checks']['hours_compared']==6*8760
    assert len(r['discrepancy_ledger'])==r['summary']['outside_printed_precision']
    assert not any(v['solved'] for v in r['discrepancy_ledger'])
    source_audit=r['current_example_input_audit']
    assert not source_audit['expected_loads_read'] and not source_audit['any_identical_case']
    intermittent=next(c for c in source_audit['cases'] if c['case']=='940')
    assert next(h for h in intermittent['hourly_input_differences'] if h['field']=='heating_setpoint_c')['different_hours']==396
    for c in r['cases']:
        assert len(c['monthly'])==12 and c['hours_calculated']==8760
        assert set(c['selected_days'])=={'January_04','July_27'}
        assert all(len(day)==24 for day in c['selected_days'].values())
        assert c['maximum_whole_zone_balance_error_w']<1e-7
        assert not c['blocks_complete_penb'] and c['status']=='executed_reported_with_source_discrepancies'
        assert c['procedural_reporting_verified'] and c['scoped_numerical_verification']['verified']
        assert c['source_input_uncertainty_preserved'] and not c['original_table_discrepancies_resolved']
        assert not c['numeric_reference_matching_required']
        check=c['independent_equation_check']
        assert check['passed'] and check['surface_trace_hours_compared']==48
        assert check['shared_input_transcription'] and not check['validates_input_transcription']
        assert not check['limits_are_normative_acceptance'] and not check['accepts_published_target_discrepancies']
    printed=json.loads((iso.DATA/'published-targets.json').read_text())
    assert printed['annual_heating_kwh'][2]==3360 and printed['annual_cooling_kwh'][2]==76
    # No automatic substitution of the informal proposed correction.
    c=next(c for c in r['cases'] if c['id']=='900')
    assert next(x for x in c['comparisons'] if x['metric']=='annual_cooling_kwh')['published']==76
    proposed=c['author_proposed_comparisons']
    assert not proposed['formal_correction'] and not proposed['replaces_original_targets']
    assert next(x for x in proposed['comparisons'] if x['metric']=='annual_cooling_kwh')['proposed']==3360


def test_target_tampering_stops_before_any_hourly_calculation(tmp_path,monkeypatch):
    for name in ['source.json','published-targets.json']:(tmp_path/name).write_bytes((iso.DATA/name).read_bytes())
    # Preserve valid climate reference without copying or touching the source.
    data=json.loads((tmp_path/'source.json').read_text());data['climate_file']=str((iso.DATA/data['climate_file']).resolve())
    (tmp_path/'source.json').write_text(json.dumps(data))
    (tmp_path/'published-targets.json').write_text('{}')
    monkeypatch.setattr(iso,'DATA',tmp_path)
    def forbidden(*a,**k):raise AssertionError('Changed targets must abort before a run')
    monkeypatch.setattr(penb_hourly,'calculate',forbidden)
    with pytest.raises(ValueError,match='cíle'):iso.run()


@pytest.mark.parametrize('damage',['zero_material_absorptance','implicit_upward_plane','stale_optical_contract','stale_primary_review'])
def test_floor_source_errors_stop_before_any_hourly_calculation(tmp_path,monkeypatch,damage):
    import hashlib
    data=json.loads((iso.DATA/'source.json').read_text())
    data['climate_file']=str((iso.DATA/data['climate_file']).resolve())
    (tmp_path/'published-targets.json').write_bytes((iso.DATA/'published-targets.json').read_bytes())
    first=data['cases'][0]
    raw=json.loads(gzip.decompress((iso.DATA/first['input_file']).read_bytes()))
    floor=next(s for s in raw['surfaces'] if s['id']=='floor')
    if damage=='zero_material_absorptance':floor['solar_absorptance']=0
    elif damage=='implicit_upward_plane':floor['solar_plane']='HOR'
    elif damage=='stale_optical_contract':data['floor_optical_correction']['contract_sha256']='0'*64
    elif damage=='stale_primary_review':
        contract=json.loads((Path(__file__).resolve().parents[1]/data['floor_optical_correction']['contract_path']).read_text())
        contract['primary_reviews'][0]['sha256']='0'*64
        path=tmp_path/'contract.json';path.write_text(json.dumps(contract))
        data['floor_optical_correction']['contract_path']=str(path)
        data['floor_optical_correction']['contract_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    path=tmp_path/first['input_file'];path.write_bytes(gzip.compress(json.dumps(raw).encode(),mtime=0))
    first['input_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path/'source.json').write_text(json.dumps(data))
    monkeypatch.setattr(iso,'DATA',tmp_path)
    def forbidden(*a,**k):raise AssertionError('Source error must abort before a thermal run')
    monkeypatch.setattr(penb_hourly,'calculate',forbidden)
    with pytest.raises(ValueError):iso.run()


def procedural_cases():
    """Minimal structural evidence, no reference outcomes or physical solver."""
    ids=['600','640','900','940','600FF','900FF']
    cases=[dict(id=id_,status='executed_reported_with_source_discrepancies',
        procedural_reporting_verified=True,required_reporting_check=dict.fromkeys(iso.REPORTING_KEYS,True),
        hours_calculated=8760,monthly=[dict(month=n) for n in range(1,13)],
        selected_days=dict(January_04=[{} for _ in range(24)],July_27=[{} for _ in range(24)]),
        independent_equation_check=dict(passed=True,hours_compared=8760),
        scoped_numerical_verification=dict(verified=True,scope=iso.IMPLEMENTATION_SCOPE),
        comparisons=[dict(within_printed_precision=False)]) for id_ in ids]
    return ids,cases


@pytest.mark.parametrize('damage',['missing_case','duplicate_case','wrong_case','short_year','short_months',
    'short_january','short_july','missing_july','missing_report_metric','equation_failure','short_equation_year'])
def test_required_execution_and_equation_guards_are_dynamic(damage):
    ids,cases=procedural_cases()
    if damage=='missing_case':cases.pop()
    elif damage=='duplicate_case':cases[-1]=copy.deepcopy(cases[0])
    elif damage=='wrong_case':cases[-1]['id']='not_a_prescribed_case'
    elif damage=='short_year':cases[0]['hours_calculated']=8759
    elif damage=='short_months':cases[0]['monthly'].pop()
    elif damage=='short_january':cases[0]['selected_days']['January_04'].pop()
    elif damage=='short_july':cases[0]['selected_days']['July_27'].pop()
    elif damage=='missing_july':del cases[0]['selected_days']['July_27']
    elif damage=='missing_report_metric':cases[0]['required_reporting_check']['monthly_heating_cooling_present']=False
    elif damage=='equation_failure':cases[0]['independent_equation_check']['passed']=False
    elif damage=='short_equation_year':cases[0]['independent_equation_check']['hours_compared']=8759
    report=iso.verification_summary(cases,ids)
    assert not report['scoped_numerical_verification']['verified'] and report['blocks_complete_penb']
    assert not report['scoped_numerical_verification']['normative_acceptance']


def test_printed_differences_are_preserved_but_do_not_define_a_numeric_must():
    ids,cases=procedural_cases()
    before=copy.deepcopy(cases)
    report=iso.verification_summary(cases,ids)
    assert report['procedural_reporting_verified'] and report['scoped_numerical_verification']['verified']
    assert not report['blocks_complete_penb'] and cases==before
    for case in cases:
        case['comparisons']*=1000
    assert iso.verification_summary(cases,ids)==report
    assert report['scoped_numerical_verification']['shared_input_transcription']
    assert not report['scoped_numerical_verification']['validates_input_transcription']
    assert not report['scoped_numerical_verification']['accepts_published_target_discrepancies']
