"""Fresh, source-preserving section H projection for a declared CHP upgrade.

This adapter does not calculate a building, authorize a source, or turn saved
readiness flags into acceptance. The dedicated comparison reviewer reproduces
the source pair each time. Original input scalars remain separate from the
server-derived documentary values, including nonpositive monetary savings.
"""
from copy import deepcopy
import math

from . import penb_measures


METHOD = 'source-bound-CHP-upgrade-H-projection-v1'
ORIGIN = 'fresh_source_bound_comparison'
COST_BOUNDARY = 'all_LHV_gas_and_final_grid_imports_minus_actual_CHP_plus_PV_exports'


def _number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Chybí konečný údaj odvozeného porovnání H: ' + name)
    return value


def _configuration(value):
    if hasattr(value, 'model_dump'):
        value = value.model_dump(mode='json')
    if not isinstance(value, dict):
        raise ValueError('Chybí aktuální zdrojová konfigurace porovnání H.')
    return value


def _cash_operands(derivation):
    if (derivation.get('physical_cost_boundary') != COST_BOUNDARY or
            derivation.get('statutory_Edel_carriers_used_as_cost_inputs') is not False):
        raise ValueError('Peněžní porovnání H nezachovává oddělenou fyzickou hranici paliva a elektřiny.')
    tariffs = derivation.get('tariffs_and_cost_basis')
    if not isinstance(tariffs, dict):
        raise ValueError('Chybí zdrojové ceny fyzických vstupů H.')
    values = {}
    for key in ('gas_lhv_czk_kwh', 'electric_import_czk_kwh', 'export_czk_kwh'):
        values[key] = _number(tariffs.get(key), key)
        if values[key] < 0:
            raise ValueError('Záporná cena není podporovaným peněžním vstupem H.')
    books = {}
    for role in ('before', 'after'):
        raw = derivation.get(role + '_book')
        if not isinstance(raw, dict):
            raise ValueError('Chybí fyzická nákupní kniha H: ' + role)
        book = {key: _number(raw.get(key), role + '.' + key) for key in (
            'gas_lhv_import_kwh', 'grid_import_kwh', 'CHP_grid_export_kwh',
            'PV_grid_export_kwh', 'total_grid_export_kwh')}
        if any(value < 0 for value in book.values()) or not math.isclose(
                book['total_grid_export_kwh'], math.fsum([book['CHP_grid_export_kwh'], book['PV_grid_export_kwh']]),
                rel_tol=1e-12, abs_tol=1e-7):
            raise ValueError('Fyzický nákup a oddělený vývoz H nesouhlasí.')
        cost = math.fsum([book['gas_lhv_import_kwh'] * values['gas_lhv_czk_kwh'],
            book['grid_import_kwh'] * values['electric_import_czk_kwh'],
            -book['total_grid_export_kwh'] * values['export_czk_kwh']])
        if not math.isclose(cost, _number(derivation.get('annual_' + role + '_cost_czk'), role + '.cost'),
                rel_tol=1e-12, abs_tol=1e-7):
            raise ValueError('Vykazované peněžní náklady H nesouhlasí s fyzickými toky a cenami.')
        books[role] = book
    return books, values


def has_comparisons(result):
    """Presence is an inventory observation, never a method-approval switch."""
    value = result.get('chp_alternative_cases')
    if value is None:
        return False
    if not isinstance(value, dict):
        raise ValueError('Porovnání CHP v části H musí být jednoznačný seznam podle ID posouzení.')
    return bool(value)


def validate_inventory(result, configuration):
    if not has_comparisons(result):
        return
    configuration = _configuration(configuration)
    originals = configuration.get('alternative_assessments', [])
    indexed = {item['id']: item for item in originals}
    if len(indexed) != len(originals):
        raise ValueError('Posouzení alternativ mají duplicitní ID.')
    for ident in result['chp_alternative_cases']:
        source = indexed.get(ident)
        if source is None or source.get('system') != 'cogeneration' or source.get('technically_feasible') is not True:
            raise ValueError('Zdrojové porovnání CHP nepatří doložené technicky proveditelné alternativě: ' + str(ident))


def resolve_assessment(result, configuration, source):
    """Resolve only a matching supported pair; keep the legacy path exact."""
    original = penb_measures.Alternative.model_validate(source)
    source_inputs = original.model_dump(mode='json')
    if not has_comparisons(result) or original.id not in result['chp_alternative_cases']:
        return penb_measures.calculate(original)
    configuration = _configuration(configuration)
    validate_inventory(result, configuration)
    if original.system != 'cogeneration' or not original.technically_feasible:
        raise ValueError('Automatické porovnání H vyžaduje skutečný návrh kogenerace.')
    # A formerly entered energy/cash target is not an unbound placeholder for
    # the new source-derived route. Preserve and reject it rather than silently
    # overwriting source evidence after seeing the new annual result.
    if (original.before_nonrenewable_primary_kwh is not None or
            original.after_nonrenewable_primary_kwh is not None or original.economics is not None or
            original.energy_calculation_basis is not None):
        raise ValueError('Odvozené porovnání H nesmí přepsat předané energetické ani peněžní cíle; doložte samostatný zdrojový návrh bez těchto čísel.')
    from . import penb_chp_alternative
    reviewed = penb_chp_alternative.review_from_result(result, configuration, original.id)
    if not isinstance(reviewed, dict) or reviewed.get('verified') is not True:
        reasons = reviewed.get('reasons') if isinstance(reviewed, dict) else None
        raise ValueError('Zdrojové porovnání CHP není čerstvě ověřeno: ' + '; '.join(str(x) for x in (reasons or ['missing fresh pair review'])))
    row = reviewed.get('assessment')
    if not isinstance(row, dict) or row.get('inputs_origin') != ORIGIN:
        raise ValueError('Porovnání H nemá oddělený původ odvozených vstupů.')
    if row.get('source_inputs') != source_inputs:
        raise ValueError('Původní vstupy posouzení H byly změněny nebo patří jinému posouzení.')
    if (row.get('id') != original.id or row.get('system') != original.system or
            row.get('technical') is not True or row.get('status') != 'assessed'):
        raise ValueError('Odvozená projekce neodpovídá zdrojovému posouzení H.')
    inputs = row.get('inputs')
    if (not isinstance(inputs, dict) or inputs.get('id') != original.id or
            inputs.get('system') != original.system or
            inputs.get('technically_feasible') is not True or
            inputs.get('technical_basis') != source_inputs['technical_basis']):
        raise ValueError('Odvozené vykazované vstupy přepisují technický zdroj posouzení H.')
    for key in ('before_nonrenewable_primary_kwh', 'after_nonrenewable_primary_kwh'):
        _number(inputs.get(key), key)
    if type(row.get('economic')) is not bool or type(row.get('ecological')) is not bool:
        raise ValueError('Odvozené porovnání H nemá rozhodnutou ekonomickou a ekologickou proveditelnost.')
    if row.get('all_feasible') is not (row['economic'] and row['ecological']):
        raise ValueError('Souhrnná proveditelnost neodpovídá dílčím výsledkům H.')
    if row['ecological'] is not (inputs['after_nonrenewable_primary_kwh'] <= inputs['before_nonrenewable_primary_kwh']):
        raise ValueError('Ekologický výsledek neodpovídá zdrojově odvozeným primárním energiím H.')
    derived = row.get('economic_derivation')
    if not isinstance(derived, dict):
        raise ValueError('Chybí peněžní bilance fyzických nákupů a vývozu alternativy H.')
    _cash_operands(derived)
    saving = _number(derived.get('annual_saving_czk'), 'annual_saving_czk')
    economics = inputs.get('economics')
    if not isinstance(economics, dict):
        raise ValueError('Chybí odvozené ekonomické vstupy H.')
    if _number(economics.get('annual_saving_czk'), 'inputs.economics.annual_saving_czk') != saving:
        raise ValueError('Peněžní podklad a vykazovaná roční úspora H se liší.')
    before_cost = _number(derived.get('annual_before_cost_czk'), 'annual_before_cost_czk')
    after_cost = _number(derived.get('annual_after_cost_czk'), 'annual_after_cost_czk')
    fixed_delta = _number(derived.get('annual_fixed_cost_delta_czk'), 'annual_fixed_cost_delta_czk')
    if not math.isclose(saving, math.fsum([before_cost, -after_cost, -fixed_delta]), rel_tol=1e-12, abs_tol=1e-7):
        raise ValueError('Roční peněžní úspora H neodpovídá fyzickým nákladům obou stavů.')
    investment = _number(economics.get('investment_czk'), 'investment_czk')
    lifetime = _number(economics.get('lifetime_years'), 'lifetime_years')
    if investment < 0 or lifetime <= 0 or economics.get('comparison') != 'alternative_investment':
        raise ValueError('Investice nebo životnost zdrojového návrhu H není platná.')
    from .penb_normative import Basis
    Basis.model_validate(economics.get('basis'))
    Basis.model_validate(inputs.get('energy_calculation_basis'))
    if saving <= 0 and (row['economic'] is not False or row.get('simple_payback_years') is not None):
        raise ValueError('Nulová nebo záporná úspora H nemá konečnou dobu návratnosti ani kladnou ekonomickou proveditelnost.')
    if saving > 0:
        payback = _number(row.get('simple_payback_years'), 'simple_payback_years')
        if (not math.isclose(payback, investment / saving, rel_tol=1e-12, abs_tol=1e-10) or
                row['economic'] is not (payback < lifetime)):
            raise ValueError('Vykazovaná návratnost H neodpovídá odvozené peněžní bilanci.')
    baseline_key, candidate_key = reviewed.get('baseline_case_key'), reviewed.get('candidate_case_key')
    if baseline_key != 'recommended_package' or not isinstance(candidate_key, str) or not candidate_key or candidate_key == baseline_key:
        raise ValueError('CHP alternativa H není svázána se samostatným přepočtem po krocích1–3.')
    for name, case_key in [('before_nonrenewable_primary_kwh', baseline_key),
                           ('after_nonrenewable_primary_kwh', candidate_key)]:
        case = (result.get('cases') or {}).get(case_key)
        if not isinstance(case, dict):
            raise ValueError('Chybí samostatný výsledný případ porovnání H: ' + case_key)
        actual = _number((case.get('systems') or {}).get('annual_nonrenewable_primary_kwh'), case_key + '.primary_kwh')
        if not math.isclose(inputs[name], actual, rel_tol=1e-12, abs_tol=1e-7):
            raise ValueError('Odvozená primární energie H nesouhlasí se skutečně použitou knihou: ' + case_key)
    proof = reviewed.get('proof')
    if not isinstance(proof, dict) or not proof:
        raise ValueError('Chybí čerstvý zdrojový důkaz porovnání H.')
    result_row = deepcopy(row)
    result_row['comparison_context'] = dict(method=METHOD, baseline_case_key=baseline_key,
        candidate_case_key=candidate_key, fresh_pair_proof=deepcopy(proof),
        source_inputs_preserved=True, can_issue=False)
    return result_row


def verify_resolved_assessment(result, configuration, assessment, *, baseline_case_key):
    """Re-review instead of consuming a saved presentation approval object."""
    configuration = _configuration(configuration)
    source = next((r for r in configuration.get('alternative_assessments', []) if r.get('id') == assessment.get('id')), None)
    if source is None:
        raise ValueError('Vykazovaná alternativa H nemá původní zdrojové posouzení.')
    current = resolve_assessment(result, configuration, source)
    if current != assessment:
        raise ValueError('Vykazované porovnání H nesouhlasí s čerstvě reprodukovaným zdrojovým párem.')
    context = current.get('comparison_context') or {}
    if context.get('method') != METHOD or context.get('baseline_case_key') != baseline_case_key:
        raise ValueError('Porovnání H používá jiný výchozí stav než doporučené kroky1–3.')
    return current


def resolve_alternative_review(result, configuration, declared_review):
    """Keep both renderers on the same freshly resolved H input projection."""
    if not has_comparisons(result):
        return declared_review
    configuration = _configuration(configuration)
    validate_inventory(result, configuration)
    rows = [resolve_assessment(result, configuration, item)
            for item in configuration.get('alternative_assessments', [])]
    systems = {r['system'] for r in rows}
    return dict(**{k: deepcopy(v) for k, v in declared_review.items() if k not in ('assessments', 'missing_systems', 'complete_inputs')},
        assessments=rows,
        missing_systems=sorted({'renewables', 'cogeneration', 'district_heat', 'heat_pump'} - systems),
        complete_inputs=len(systems) == 4 and all(r['status'] != 'incomplete' for r in rows))


def comparison_details(assessment):
    """Reporting operands only; the caller must resolve the current pair first.

    No saved row is accepted as a calculation-method proof by this function.
    Its output merely makes the already resolved energy and money boundaries
    visible in both document renderers and their field-level text witness.
    """
    if assessment.get('inputs_origin') != ORIGIN:
        return None
    context = assessment.get('comparison_context') or {}
    if context.get('method') != METHOD or context.get('baseline_case_key') != 'recommended_package':
        raise ValueError('Vykazované porovnání H nemá správnou projekci zdrojového páru.')
    proof = context.get('fresh_pair_proof') or {}
    ids = [proof.get('baseline_system_id'), proof.get('candidate_system_id')]
    if any(not isinstance(value, str) or not value for value in ids):
        raise ValueError('Pro vykázání H doložte ID instalovaného a navrženého zdroje.')
    inputs = assessment['inputs'];economics = inputs['economics'];money = assessment['economic_derivation']
    books, tariffs = _cash_operands(money)
    return dict(id=assessment['id'], baseline_system_id=ids[0], candidate_system_id=ids[1],
        baseline_case_key=context['baseline_case_key'], candidate_case_key=context['candidate_case_key'],
        before_primary_kwh=_number(inputs['before_nonrenewable_primary_kwh'], 'before_primary_kwh'),
        after_primary_kwh=_number(inputs['after_nonrenewable_primary_kwh'], 'after_primary_kwh'),
        before_variable_cost_czk=_number(money['annual_before_cost_czk'], 'before_variable_cost_czk'),
        after_variable_cost_czk=_number(money['annual_after_cost_czk'], 'after_variable_cost_czk'),
        annual_fixed_cost_delta_czk=_number(money['annual_fixed_cost_delta_czk'], 'annual_fixed_cost_delta_czk'),
        annual_saving_czk=_number(money['annual_saving_czk'], 'annual_saving_czk'),
        investment_czk=_number(economics['investment_czk'], 'investment_czk'),
        lifetime_years=_number(economics['lifetime_years'], 'lifetime_years'),
        simple_payback_years=assessment['simple_payback_years'],
        physical_cash_books=books,physical_tariffs=tariffs,
        energy_source_basis=deepcopy(inputs['energy_calculation_basis']),
        money_source_basis=deepcopy(economics['basis']),
        cost_boundary='Fyzické palivo LHV a konečný nákup elektřiny ze sítě, samostatně oceněný vývoz a rozdíl pevných ročních nákladů. Zákonný ukazatel dodané energie ani zápočet primární energie nejsou peněžní úsporou.',
        energy_boundary='Ekologické porovnání používá neobnovitelnou primární energii obou samostatně vypočtených stavů. Výchozím stavem je budova po doporučených krocích1–3 se stávajícím zdrojem; navržený zdroj není tímto posouzením zařazen do stávající instalace.')
