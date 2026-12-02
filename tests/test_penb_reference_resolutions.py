"""Explaining a public source never relabels its strict failed comparison."""
import json
from decimal import Decimal,ROUND_HALF_UP
from backend import penb_validation as v


def test_mpo_joint_rounding_witness_is_a_constraint_diagnostic_not_original_data():
    f=json.loads((v.DATA/'mpo-2014/cases.json').read_text())[2]
    before=json.dumps(f,sort_keys=True);r=v.mpo_case(f)
    failed=[c for c in r['checks'] if c['status']=='fail']
    assert len(failed)==2 and all(c['resolution']['joint_published_rounding_constraints_feasible'] for c in failed)
    witness=failed[0]['resolution']['witness_end_uses_kwh']
    round_int=lambda x:int(Decimal(str(x)).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    for key,value in witness.items():assert round_int(value)==f['expected'][key]
    assert round_int(sum(witness.values()))==f['expected']['total_delivered_kwh']
    primary=1.1*(witness['heating_delivered_kwh']+witness['dhw_delivered_kwh'])+3*(witness['cooling_delivered_kwh']+witness['lighting_delivered_kwh']+witness['fan_delivered_kwh'])
    assert round_int(primary)==f['expected']['nonrenewable_primary_kwh']
    assert all(not c['resolution']['witness_is_original_unrounded_data'] and c['resolution']['strict_status_preserved'] for c in failed)
    assert json.dumps(f,sort_keys=True)==before


def test_stainless_source_reproduces_only_with_its_premature_rounding():
    f=json.loads((v.DATA/'constructions/corrections-cases.json').read_text())[0]
    r=v.construction_case(f);failed=[c for c in r['checks'] if c['status']=='fail']
    assert len(failed)==1
    d=failed[0]['resolution']
    assert d['published_procedure_result']=='0.19'
    assert d['rounded_base']=='0.18' and d['rounded_correction']=='0.006'
    assert .184<d['unrounded_correct_result']<.185 and d['strict_status_preserved']


def test_html_keeps_failed_numbers_and_shows_the_source_resolution():
    fixture=json.loads((v.DATA/'constructions/corrections-cases.json').read_text())[0]
    report=dict(cases=[v.construction_case(fixture)],engine='test',summary={},sources=[],not_run=[],policy='Neshody zůstávají viditelné.')
    text=v.report_html(report)
    assert 'Vysvětlení neshody' in text and 'předčasného zaokrouhlení' in text
    assert '0.19' in text and 'class="fail"' in text


def test_primary_author_evidence_is_not_an_official_correction_or_new_tolerance():
    r=v.iso_source_issue_audit()
    assert r['status']=='informal_author_evidence_checked'
    assert not r['official_corrigendum'] and not r['expected_values_or_tolerances_changed']
    assert not r['production_solver_fitted'] and not r['full_normative_suite_validated']
    assert len(r['sources'])==2 and len(r['findings'])==3


def test_distribution_references_are_separate_and_rejected_full_case_stays_visible():
    r=v.distribution_component_suite()
    assert r['matching_quantities']==r['compared_quantities']==10
    assert r['full_example_rejected'] and not r['full_case_validated']
    report=dict(cases=[],engine='test',summary={},sources=[],not_run=[],policy='Separate diagnostics',
        distribution_component_comparison=r,iso52016_climate_suite=dict(source_issue_audit=v.iso_source_issue_audit()))
    text=v.report_html(report)
    assert 'Rozvody' in text and 'Autorské vysvětlení' in text and 'Nejde o oficiální korigendum' in text
