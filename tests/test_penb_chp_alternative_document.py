"""H documentary boundary tests, not approval of the candidate energy method.

Interface tests deliberately stub only the dedicated fresh-pair reviewer and
say so. They check its invocation, source preservation and fail-closed report
contracts. The physical/8760/native proof belongs to that reviewer's tests.
"""
from copy import deepcopy
import ast
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import penb_document_contract as contract
from backend import penb_chp_alternative_reporting as reporting
from backend import penb_assessment_pdf as pdf
from backend.penb_measures import Alternative
from test_epb_building import BASIS
from test_penb_document_contract import current_template_case, document_case


@pytest.fixture
def pair_interface(monkeypatch):
    """An explicit documentary API stub; contains no native-method PASS."""
    source = Alternative(id='upgrade-CHP', system='cogeneration',
        technically_feasible=True, technical_basis=BASIS).model_dump(mode='json')
    cfg = dict(alternative_assessments=[source])
    result = dict(chp_alternative_cases={'upgrade-CHP': {'paired_review': {'verified': True}}},
        cases={'recommended_package': {'systems': {'annual_nonrenewable_primary_kwh': 1000.}},
               'alternative_chp_upgrade-CHP': {'systems': {'annual_nonrenewable_primary_kwh': 900.}}})
    inputs = deepcopy(source)
    inputs.update(before_nonrenewable_primary_kwh=1000., after_nonrenewable_primary_kwh=900.,
        energy_calculation_basis=deepcopy(BASIS), economics=dict(comparison='alternative_investment',
            investment_czk=100., annual_saving_czk=-30., lifetime_years=20., basis=deepcopy(BASIS)))
    assessment = dict(id='upgrade-CHP', system='cogeneration', technical=True,
        economic=False, ecological=True, simple_payback_years=None, all_feasible=False,
        status='assessed', inputs=inputs, source_inputs=deepcopy(source),
        inputs_origin='fresh_source_bound_comparison', can_issue=False,
        economic_derivation=dict(annual_saving_czk=-30., annual_before_cost_czk=500.,
            annual_after_cost_czk=520., annual_fixed_cost_delta_czk=10.,
            physical_cost_boundary=reporting.COST_BOUNDARY,statutory_Edel_carriers_used_as_cost_inputs=False,
            before_book=dict(gas_lhv_import_kwh=1000.,grid_import_kwh=100.,CHP_grid_export_kwh=80.,PV_grid_export_kwh=20.,total_grid_export_kwh=100.,source_book_sha256='a'*64),
            after_book=dict(gas_lhv_import_kwh=1000.,grid_import_kwh=110.,CHP_grid_export_kwh=80.,PV_grid_export_kwh=20.,total_grid_export_kwh=100.,source_book_sha256='b'*64),
            tariffs_and_cost_basis=dict(gas_lhv_czk_kwh=.4,electric_import_czk_kwh=2.,export_czk_kwh=1.,investment_czk=100.,lifetime_years=20.,annual_fixed_cost_delta_czk=10.,basis=deepcopy(BASIS))))
    review = dict(verified=True, reasons=[], assessment=assessment,
        baseline_case_key='recommended_package', candidate_case_key='alternative_chp_upgrade-CHP',
        proof=dict(baseline_system_id='Installed-A', candidate_system_id='Proposed-B',
            interface_fixture_only=True, full_PENB_accepted=False))
    calls = []
    def reviewer(received, configuration, ident):
        calls.append((received, configuration, ident))
        return deepcopy(review)
    from backend import penb_chp_alternative
    monkeypatch.setattr(penb_chp_alternative,'review_from_result',reviewer)
    return SimpleNamespace(source=source, cfg=cfg, result=result, review=review, calls=calls)


def _old_contract():
    path = Path(__file__).resolve().parents[1] / 'artifacts/penb-active-systems-2026-10-28/h-document-implementation058/original-penb_document_contract.py'
    spec = importlib.util.spec_from_file_location('backend._original_H_document_contract', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('source', ['real_archived_document', 'isolated_ledger_document'])
@pytest.mark.parametrize('inventory', ['absent', 'none', 'empty'])
def test_nonproposal_document_output_matches_original_contract_exactly(monkeypatch, source, inventory):
    result = current_template_case() if source == 'real_archived_document' else document_case(monkeypatch)
    if inventory != 'absent':
        result['chp_alternative_cases'] = None if inventory == 'none' else {}
    before = deepcopy(result)
    assert contract.evaluate(result) == _old_contract().evaluate(result)
    assert result == before


def test_source005_explicit_pair_is_not_relabelled_as_post_package(pair_interface):
    p = pair_interface
    source = deepcopy(p.source)
    source.update(before_nonrenewable_primary_kwh=12353.835672860563,
        after_nonrenewable_primary_kwh=11962.994534019785, energy_calculation_basis=BASIS)
    cfg = dict(alternative_assessments=[source])
    with pytest.raises(ValueError, match='nesmí přepsat'):
        reporting.resolve_assessment(p.result, cfg, source)
    assert not p.calls


@pytest.mark.parametrize('field,value', [('before_nonrenewable_primary_kwh', 1000.),
    ('after_nonrenewable_primary_kwh', 900.), ('economics', dict(comparison='alternative_investment',
        investment_czk=100., annual_saving_czk=20., lifetime_years=10., basis=BASIS))])
def test_derived_mode_never_silently_replaces_declared_targets(pair_interface, field, value):
    p = pair_interface
    source = deepcopy(p.source)
    if field.endswith('_kwh'):
        source.update(before_nonrenewable_primary_kwh=1000.,after_nonrenewable_primary_kwh=900.,energy_calculation_basis=BASIS)
    else:
        source[field] = value
    with pytest.raises(ValueError, match='nesmí přepsat'):
        reporting.resolve_assessment(p.result, dict(alternative_assessments=[source]), source)
    assert not p.calls


def test_fresh_reviewer_called_and_original_source_inputs_remain_none(pair_interface):
    p = pair_interface
    before = deepcopy((p.result, p.cfg))
    row = reporting.resolve_assessment(p.result, p.cfg, p.source)
    assert len(p.calls) == 1 and p.calls[0][2] == 'upgrade-CHP'
    assert row['source_inputs'] == p.source
    assert row['source_inputs']['before_nonrenewable_primary_kwh'] is None
    assert row['source_inputs']['economics'] is None
    assert row['inputs']['before_nonrenewable_primary_kwh'] == 1000.
    assert row['inputs']['economics']['annual_saving_czk'] == -30.
    assert row['economic'] is False and row['simple_payback_years'] is None
    assert (p.result, p.cfg) == before


def test_saved_positive_pair_flag_does_not_replace_fresh_rejection(pair_interface):
    p = pair_interface
    p.review.update(verified=False, reasons=['current-source-mismatch'])
    with pytest.raises(ValueError, match='current-source-mismatch'):
        reporting.resolve_assessment(p.result, p.cfg, p.source)
    assert len(p.calls) == 1


@pytest.mark.parametrize('attack', ['wrong_source', 'wrong_id', 'wrong_family', 'wrong_technical',
    'missing_origin', 'incomplete', 'wrong_technical_basis', 'boolean_energy', 'wrong_case_energy',
    'missing_case', 'swapped_baseline', 'same_case', 'empty_proof', 'wrong_ecology',
    'wrong_summary', 'unknown_money_boundary', 'wrong_money_sum', 'wrong_money_input',
    'negative_saving_with_payback', 'negative_saving_accepted', 'missing_money_basis',
    'statutory_cost_boundary','physical_export_sum','physical_money_tariff','physical_money_book'])
def test_report_interface_rejects_stale_or_malformed_derived_fields(pair_interface, attack):
    p = pair_interface; review=p.review; row=review['assessment']; inp=row['inputs']; money=row['economic_derivation']
    if attack == 'wrong_source':row['source_inputs']['technical_basis']['title']='Another original source'
    elif attack == 'wrong_id':row['id']='other'
    elif attack == 'wrong_family':row['system']='heat_pump'
    elif attack == 'wrong_technical':row['technical']=False
    elif attack == 'missing_origin':row.pop('inputs_origin')
    elif attack == 'incomplete':row['status']='incomplete'
    elif attack == 'wrong_technical_basis':inp['technical_basis']['title']='Changed source title'
    elif attack == 'boolean_energy':inp['before_nonrenewable_primary_kwh']=True
    elif attack == 'wrong_case_energy':p.result['cases']['recommended_package']['systems']['annual_nonrenewable_primary_kwh']=1001.
    elif attack == 'missing_case':p.result['cases'].pop('alternative_chp_upgrade-CHP')
    elif attack == 'swapped_baseline':review['baseline_case_key']='actual'
    elif attack == 'same_case':review['candidate_case_key']='recommended_package'
    elif attack == 'empty_proof':review['proof']={}
    elif attack == 'wrong_ecology':row['ecological']=False
    elif attack == 'wrong_summary':row['all_feasible']=True
    elif attack == 'unknown_money_boundary':money.pop('physical_cost_boundary')
    elif attack == 'wrong_money_sum':money['annual_after_cost_czk']=521.
    elif attack == 'wrong_money_input':inp['economics']['annual_saving_czk']=-31.
    elif attack == 'negative_saving_with_payback':row['simple_payback_years']=0.
    elif attack == 'negative_saving_accepted':row.update(economic=True,all_feasible=True)
    elif attack == 'missing_money_basis':inp['economics']['basis']=None
    elif attack == 'statutory_cost_boundary':money['statutory_Edel_carriers_used_as_cost_inputs']=True
    elif attack == 'physical_export_sum':money['after_book']['PV_grid_export_kwh']=30.
    elif attack == 'physical_money_tariff':money['tariffs_and_cost_basis']['electric_import_czk_kwh']=1.
    else:money['after_book']['gas_lhv_import_kwh']=1001.
    with pytest.raises(ValueError):reporting.resolve_assessment(p.result,p.cfg,p.source)


@pytest.mark.parametrize('saving', [0., -1.])
def test_nonpositive_cashflow_is_false_with_undefined_payback(pair_interface, saving):
    p=pair_interface;r=p.review['assessment'];m=r['economic_derivation'];m.update(annual_saving_czk=saving,annual_after_cost_czk=500.-10.-saving)
    m['after_book']['grid_import_kwh']=(m['annual_after_cost_czk']-300.)/2
    r['inputs']['economics']['annual_saving_czk']=saving
    resolved=reporting.resolve_assessment(p.result,p.cfg,p.source)
    detail=pdf.chp_alternative_detail_table(resolved,str)
    assert resolved['economic'] is False and resolved['simple_payback_years'] is None
    assert 'Nestanovuje' in detail['rows'][-1][-1]


@pytest.mark.parametrize('life,expected', [(5.,False),(5.00001,True)])
def test_strict_payback_boundary_preserved_in_documentary_projection(pair_interface, life, expected):
    p=pair_interface;r=p.review['assessment'];r['economic_derivation'].update(annual_saving_czk=20.,annual_after_cost_czk=470.)
    r['economic_derivation']['after_book']['grid_import_kwh']=85.
    r['inputs']['economics'].update(annual_saving_czk=20.,lifetime_years=life)
    r.update(economic=expected,all_feasible=expected,simple_payback_years=5.)
    assert reporting.resolve_assessment(p.result,p.cfg,p.source)['economic'] is expected
    r['simple_payback_years']=4.
    with pytest.raises(ValueError,match='návratnost'):reporting.resolve_assessment(p.result,p.cfg,p.source)


def test_effects_rechecks_pair_and_rejects_saved_projection_mutation(pair_interface):
    p=pair_interface
    resolved=reporting.resolve_assessment(p.result,p.cfg,p.source)
    reporting.verify_resolved_assessment(p.result,p.cfg,resolved,baseline_case_key='recommended_package')
    assert len(p.calls)==2
    changed=deepcopy(resolved);changed['comparison_context']['fresh_pair_proof']['candidate_system_id']='Fake product'
    with pytest.raises(ValueError,match='čerstvě reprodukovaným'):
        reporting.verify_resolved_assessment(p.result,p.cfg,changed,baseline_case_key='recommended_package')
    with pytest.raises(ValueError,match='jiný výchozí stav'):
        reporting.verify_resolved_assessment(p.result,p.cfg,resolved,baseline_case_key='before_alternatives')


def test_resolved_review_is_fresh_for_both_renderers_and_does_not_mutate_source(pair_interface):
    p=pair_interface
    original=dict(assessments=[{'id':'caller-edited'}],missing_systems=['cogeneration'],complete_inputs=False)
    frozen=deepcopy(original)
    report=reporting.resolve_alternative_review(p.result,p.cfg,original)
    assert report['assessments'][0]['id']=='upgrade-CHP' and report['complete_inputs'] is False
    assert report['missing_systems']==['district_heat','heat_pump','renewables']
    assert original==frozen and len(p.calls)==1


def test_no_proposal_has_no_new_PDF_caption_or_field(pair_interface):
    legacy=reporting.resolve_assessment({},pair_interface.cfg,pair_interface.source)
    assert pdf.chp_alternative_detail_table(legacy,str) is None
    original=dict(assessments=[legacy])
    assert reporting.resolve_alternative_review({},pair_interface.cfg,original) is original


def test_pdf_operands_explicitly_separate_primary_energy_from_physical_money(pair_interface):
    p=pair_interface
    row=reporting.resolve_assessment(p.result,p.cfg,p.source)
    detail=pdf.chp_alternative_detail_table(row,str)
    assert detail['pair']=='Stávající zdroj Installed-A → navržený zdroj Proposed-B.'
    assert detail['rows'][0]==['Neobnovitelná primární energie kWh/rok','1000.0','900.0']
    assert ['Fyzické variabilní náklady Kč/rok','500.0','520.0'] in detail['rows']
    assert ['Fyzické palivo zemní plyn LHV kWh/rok','1000.0','1000.0'] in detail['rows']
    assert ['Cena nákupu elektřiny Kč/kWh','2.0','2.0'] in detail['rows']
    assert ['Roční peněžní úspora Kč/rok','—','-30.0'] in detail['rows']
    assert 'Zákonný ukazatel dodané energie' in detail['cost_boundary']
    assert detail['source_bases']==[BASIS,BASIS]
    fields=pdf._client_field_values({'presentation':{'alternatives':[row]}})
    assert fields['H.source_pair.upgrade-CHP.0.1']=='1000,000'
    assert '-30,000' in [v for k,v in fields.items() if k.startswith('H.source_pair.upgrade-CHP.')]


@pytest.mark.parametrize('inventory', [[], {'other-id': {}}, {'upgrade-CHP': {}}])
def test_unknown_or_inapplicable_candidate_inventory_rejected(pair_interface,inventory):
    p=pair_interface;p.result['chp_alternative_cases']=inventory
    if inventory=={'upgrade-CHP': {}}:p.cfg['alternative_assessments'][0]['technically_feasible']=False
    with pytest.raises(ValueError):reporting.validate_inventory(p.result,p.cfg)


def test_true_V5_old_gas_to_CHP_source_still_fails_post_package_baseline():
    """The actual failed V5 source stays failed; no native solver is called."""
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28/intake-e2e/v5-document-projections001/joint-projection.json'
    result=json.loads(path.read_bytes())['data']
    before=deepcopy(result)
    presentation=result['pipeline_readiness']['document_contract']['presentation']
    _,missing=contract.formal_data(result,result['configuration'],presentation)
    assert any(r['section']=='H' and 'H.alternative_baseline.SC1D0-SYNTHETIC-cogeneration' in r['reason'] for r in missing)
    assert result==before


def test_all_feasible_alternative_still_requires_explicit_package_selection(monkeypatch):
    """A documentary feasibility row cannot insert ProductB into the package."""
    result=document_case(monkeypatch)
    alternatives=[dict(id='upgrade-CHP',all_feasible=True)]
    before=deepcopy(result)
    with pytest.raises(ValueError,match='neobsahuje ani jednu proveditelnou alternativu'):
        contract.measures_report(result,result['configuration'],alternatives)
    assert result==before


def test_non_H_PDF_helper_functions_are_AST_identical_to_frozen_V5():
    root=Path(__file__).resolve().parents[1]
    old=root/'artifacts/penb-active-systems-2026-10-28/h-document-implementation058/original-penb_assessment_pdf.py'
    current=root/'backend/penb_assessment_pdf.py'
    functions=lambda path:{x.name:ast.dump(x,include_attributes=False) for x in ast.parse(path.read_text()).body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))}
    before,after=functions(old),functions(current)
    changed={'_client_field_values','create_client_pdf','create'}
    assert set(after)-set(before)=={'chp_alternative_detail_table'}
    assert not set(before)-set(after)
    assert all(after[k]==v for k,v in before.items() if k not in changed)
