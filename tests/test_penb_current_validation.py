"""Only current editions enter the default report; uncertainty stays visible."""
import json
import pytest
from backend import penb_current_validation as current,penb_validation as v


def test_default_pipeline_never_executes_historical_drafts(monkeypatch):
    def forbidden(*a,**k):raise AssertionError('Historical or unresolved source must not execute in current acceptance')
    for name in ['mpo_case','boiler_component_suite','distribution_component_suite','heating_circuit_suite','solar_cases','iso_climate_suite','run_archived_diagnostics','epb_research_cases','epb_hourly_case']:
        monkeypatch.setattr(v,name,forbidden)
    r=v.run()
    assert r['validation_policy']=='current_editions_only'
    assert not r['historical_drafts_executed']
    assert all(not x['executed'] and not x['counted_in_acceptance'] for x in r['excluded_sources'])
    assert not any(c['id'].startswith('MPO-2014') for c in r['cases'])
    assert r['summary']['checks']==183 and r['summary']['failed_checks']==3
    assert len(r['required_hourly_acceptance_tests'])==6 and not any(t['blocks_complete_penb'] for t in r['required_hourly_acceptance_tests'])
    assert r['required_hourly_acceptance_tests_legacy_name']
    assert all(t['legacy_acceptance_key_name'] and not t['numeric_reference_matching_required'] for t in r['required_hourly_acceptance_tests'])
    assert r['hourly_verification_suite']['procedural_reporting_verified']
    assert r['hourly_verification_suite']['scoped_numerical_verification']['verified']
    assert not r['hourly_verification_suite']['all_cases_accepted']
    assert all(c['status']!='blocked' for c in r['cases'])
    assert not r['full_czech_penb_validated'] and not r['can_issue'] and r['complete_penb_acceptance_cases']==0
    text=v.report_html(r)
    assert 'Přezkum původních 14 neshod' in text
    assert 'Povinné hodinové ověřovací případy' in text and 'Omezená numerická kontrola' in text
    assert 'předčasného zaokrouhlení' in text and '<b>Řešení:</b>' in text
    ledger=next(c for c in r['cases'] if c['id']=='VUT-2026-Trnava-current-ledger')
    assert not ledger['thermal_needs_computed'] and not ledger['native_project_published']
    assert r['newly_reviewed_public_sources'][1]['declared_factor']==2.6


def test_original_fourteen_failures_are_reviewed_without_relabelling():
    rows=current.disputed_public_checks()
    assert len(rows)==14 and all(r['strict_status']=='fail' and r['strict_status_preserved'] for r in rows)
    assert sum(r['current_review_status']=='excluded_historical_legal_basis' for r in rows)==10
    assert all(not r['acceptance_eligible'] and not r['rounding_cause_proven'] for r in rows)
    assert all(r['reason'] and r['proposed_resolution'] for r in rows)
    old=json.loads((current.ROOT/'artifacts/penb-public-validation/verification.json').read_text())
    assert [(r['calculated'],r['published']) for r in rows]==[(r['calculated'],r['published']) for r in old['checks'] if r['strict_status']=='fail']


def test_current_edition_is_not_chosen_by_age_and_catalogue_hash_is_checked(tmp_path,monkeypatch):
    rows=current.standards()
    assert rows['508210']['eligible_on_review_date'] and rows['520674']['eligible_on_review_date']
    base=tmp_path/'current-2026-10-19';base.mkdir()
    selected=rows['508210'];(base/'catalogue.json').write_text(json.dumps([selected]))
    (base/selected['raw_file']).write_text('changed')
    monkeypatch.setattr(current,'DATA',tmp_path)
    with pytest.raises(ValueError,match='změněna'):current.standards()


def test_legacy_requirement_key_reports_scoped_evidence_without_numeric_pass():
    from test_penb_iso_current_suite import procedural_cases
    ids,cases=procedural_cases()
    suite=dict(cases=cases,all_cases_accepted=False,procedural_reporting_verified=True,
        required_case_set_verified=True,scoped_numerical_verification=dict(verified=True))
    rows=current.hourly_requirements(suite)
    assert [r['id'] for r in rows]==ids
    assert not any(r['blocks_complete_penb'] for r in rows)
    assert all(r['status']=='executed_reported_with_source_discrepancies' for r in rows)
    assert all(r['legacy_acceptance_key_name'] and not r['numeric_reference_matching_required'] for r in rows)
    assert all(r['source_input_uncertainty_preserved'] and not r['original_table_discrepancies_resolved'] for r in rows)
    # Ready flags cannot conceal a missing mandated selected-day output.
    cases[0]['selected_days']['July_27'].pop()
    assert all(r['blocks_complete_penb'] for r in current.hourly_requirements(suite))


def test_missing_execution_or_equation_evidence_still_blocks_the_required_suite():
    from test_penb_iso_current_suite import procedural_cases
    _,cases=procedural_cases()
    assert all(r['blocks_complete_penb'] for r in current.hourly_requirements(dict(cases=[])))
    cases[0]['independent_equation_check']['passed']=False
    assert all(r['blocks_complete_penb'] for r in current.hourly_requirements(dict(cases=cases)))


def test_scoped_verification_cannot_promote_the_full_validation_cli():
    from scripts.validate_penb import validation_exit_code
    from test_penb_iso_current_suite import procedural_cases
    _,cases=procedural_cases()
    suite=dict(cases=cases,all_cases_accepted=False,procedural_reporting_verified=True,
        scoped_numerical_verification=dict(verified=True),required_case_set_verified=True)
    report=dict(status='pass',cases=[dict(status='pass')],full_czech_penb_validated=False,
        hourly_verification_suite=suite,required_hourly_acceptance_tests=current.hourly_requirements(suite))
    assert validation_exit_code(report)==2
    report['full_czech_penb_validated']=True
    assert validation_exit_code(report)==2  # Legacy normative/full-claim guard retained.
