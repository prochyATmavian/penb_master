"""Source-bound public-input adapter for the existing A25/A26 cooling audit.

This module changes neither a model nor the thermal/system calculators. A
preview can validate current facts and factor ownership, but never accept a
result. Result acceptance delegates to the current independent cooling.review.
Actual equipment/power/period bases bind real reviewed asset/page references;
normative calendars and reference-role bases are not authenticated by inventing
building-source assets for them.
"""
from copy import deepcopy
import math
from numbers import Real

from . import penb, source_data
from . import penb_cooling_acceptance as cooling
from .epb_building import Building
from .models import Document
from .penb_assessment_models import Assessment
from .penb_useful_area_binding import digest, document_identity

VERSION = 'source-bound-cooling-A25-A26-input-2'
PROPERTY = 'penb.cooling_component'
UNIT = 'mapping'
SCOPE = 'one_zone_sensible_A25_mean_ratio_inside_distribution_A26_no_external_energy'


def contract():
    return dict(method=VERSION, scope=SCOPE, input_key='cooling',
        metadata_path='/penb/inputs/<cooling-index>/value/component_evidence',
        schema=cooling.CoolingEvidence.model_json_schema(),
        source_fact=dict(property=PROPERTY, unit=UNIT, scope='elements',
            element_ids='[the actual single zone_id]',
            target='exact metadata_path', value='complete current component_evidence object',
            required='documented/use/current registered fact with reviewed current asset/page SHA'),
        public_input='Store penb.Input through penb.save_inputs; no additional model field or approval input.',
        actual_basis_binding='Every actual-specific Basis.sha256 and locator must match a reviewed source_ref of the complete component fact; its asset/page must also be cited by the public cooling Input.',
        normative_bases='Calendar bases and classification/requirement source bases retain their own normative meaning; this adapter does not authenticate them as building assets.',
        preview='Current typed facts, A25/A26 and configuration factors only; no result PASS.',
        results='Each supplied physical_input/case must equal current compiled.actual or the corresponding freshly built reference_plan/build_references case. Both aliases are checked; role services fall back to compiled.services only when absent.',
        unsupported=['multiple_zones','latent_or_active_supply_coils','outside_distribution',
            'nonzero_external_A26_auxiliary_energy','mixed_sources_or_free_cooling','PV_other_than_verified_grid_export_without_storage',
            'recoverable_physical_gain_transformations','nonresidential_combined_annual_H_C_reference'],
        public_approval_override=False, annual_solve=False, can_issue=False)


def _request(code, message, *, category='building_input', **context):
    return dict(code=code, category=category, message=message, **context)


def _data_requests(pointer=None):
    """Missing mean operands are building information, not an engine defect."""
    return [
        _request('cooling_mean_output_input_required',
            'Doložte průměrný chladicí výkon a průměrný elektrický příkon generátoru pro stejné typické provozní podmínky; samotný jmenovitý EER nebo štítkový SEER nestačí.',
            target=pointer, fields=['average_factor_A25.average_cooling_output_kw','average_factor_A25.average_electric_input_kw']),
        _request('cooling_mean_period_required',
            'Uveďte stejné vyhodnocované období, počet provozních hodin a časové vážení obou průměrných výkonů A25.',
            target=pointer, fields=['average_factor_A25.averaging_period_id','average_factor_A25.averaging_hours','average_factor_A25.period_basis']),
        _request('cooling_auxiliary_ownership_required',
            'Pro čtyři kategorie A26 doložte průměrný příkon, skutečnou dobu chodu a zda jsou již zahrnuté ve vstupu generátoru; u nepřítomného zařízení doložte nulu.',
            target=pointer, fields=['auxiliary_boundary_A26.categories']),
    ]


def _actual_bases(facts):
    """Only actual project operands; never pretend a calendar is a device PDF."""
    rows=[('input_basis',facts.input_basis),('contexts.actual.source_basis',facts.contexts['actual'].source_basis)]
    for prefix,obj,fields in [
        ('actual',facts.actual,('equipment_basis','factor_basis','operating_conditions_basis',
            'allocation_basis','auxiliary_basis','equipment_scope_basis')),
        ('losses',facts.losses,('distribution_basis','emission_basis'))]:
        rows += [(prefix+'.'+key,getattr(obj,key)) for key in fields]
    if facts.average_factor_A25 is not None:
        rows += [('average_factor_A25.'+key,getattr(facts.average_factor_A25,key)) for key in
            ('period_basis','operating_conditions_basis','average_cooling_output_basis','average_electric_input_basis')]
    if facts.auxiliary_boundary_A26 is not None:
        rows.append(('auxiliary_boundary_A26.source_basis',facts.auxiliary_boundary_A26.source_basis))
        for i,item in enumerate(facts.auxiliary_boundary_A26.categories):
            rows += [(f'auxiliary_boundary_A26.categories.{i}.'+key,getattr(item,key))
                for key in ('power_basis','operating_time_basis','ownership_basis')]
    return rows


def _fact(report, *, pointer, value, zone_id, input_refs):
    pages={(p['asset_id'],p['page']):p for p in report.get('pages',[])}
    for fact in report.get('facts',[]):
        if not (fact.get('property')==PROPERTY and fact.get('unit')==UNIT
                and fact.get('scope')=='elements' and fact.get('element_ids')==[zone_id]
                and fact.get('targets')==[pointer] and fact.get('value')==value
                and fact.get('status')=='documented' and fact.get('disposition')=='use'
                and fact.get('transfer_status')=='documented_registered'):
            continue
        actual=fact.get('actual_targets',[])
        if not (len(actual)==1 and actual[0].get('path')==pointer
                and actual[0].get('matches') is True and actual[0].get('current_value')==value
                and actual[0].get('effective_value')==value):
            continue
        refs=fact.get('source_refs',[])
        if (not refs or set(fact.get('source_hashes',{}))!={r['asset_id'] for r in refs}
                or not {(r['asset_id'],r['page']) for r in refs}<=input_refs):
            continue
        accepted=[]
        for ref in refs:
            page=pages.get((ref['asset_id'],ref['page']))
            review=(page or {}).get('review') or {}
            if not (page and not page.get('read_error') and page.get('status')=='extracted'
                    and review.get('status')=='extracted' and fact['id'] in review.get('fact_ids',[])
                    and review.get('sha256')==page.get('sha256')
                    and fact['source_hashes'][ref['asset_id']]==page.get('sha256')
                    and (not page.get('visual_required') or ref.get('method')==review.get('method')=='visual')):
                break
            accepted.append(dict(asset_id=ref['asset_id'],page=ref['page'],locator=ref['locator'],
                method=ref['method'],sha256=page['sha256']))
        else:
            return dict(fact_id=fact['id'],pointer=pointer,value_sha256=digest(value),source_refs=accepted,
                original_transfer_status='documented_registered',consumed_by=VERSION)
    return None


def _current_cases(configuration,compiled,required_roles):
    """Authoritative compiler inputs, never supplied by a result caller."""
    from .penb_assessment_calc import reference_plan
    from .penb_reference_calculation import build_references
    plan=reference_plan(compiled,configuration)
    applicable=plan['requirement_applicable']
    if type(applicable) is not bool or applicable!=('requirement' in required_roles):
        raise ValueError('Aktuální referenční plán není shodný s použitými účely komponentu; doložte výslovnou route nebo diagnostický referenční režim.')
    # Reference construction records audits in compiled. Keep the caller's
    # current compilation intact, including during a read-only preview.
    references=build_references(deepcopy(compiled),configuration,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=applicable,
        selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts)
    expected={'actual':compiled['actual'],'reference':references['classification']['case']}
    if applicable:expected['reference_requirement']=references['requirement']['case']
    return expected,plan


def _adapt_cases(compiled, system_cases, expected_cases):
    """Preserve missing/bad roles; never fill one reference from actual."""
    adapted={};bindings={}
    for key in ('actual','reference','reference_requirement'):
        if key not in system_cases:
            continue
        item=system_cases[key]
        if not isinstance(item,dict):
            adapted[key]={}
            bindings[key]=dict(matches_current_input=False,reason='invalid_role_object')
            continue
        case=item.get('physical_input') if 'physical_input' in item else item.get('case')
        if 'physical_input' in item and 'case' in item and (
                not isinstance(case,Building) or not isinstance(item['case'],Building)
                or digest(case.model_dump(mode='json'))!=digest(item['case'].model_dump(mode='json'))):
            # A conflicting alias is invalid, not permission to select whichever
            # version happens to pass the ledger check.
            case=None
        expected=expected_cases.get(key)
        expected_sha=digest(expected.model_dump(mode='json')) if isinstance(expected,Building) else None
        supplied_sha=digest(case.model_dump(mode='json')) if isinstance(case,Building) else None
        matches=expected_sha is not None and expected_sha==supplied_sha
        effective_services=item['services'] if 'services' in item else compiled.get('services')
        try:
            services_match=isinstance(effective_services,dict) and digest(effective_services)==digest(compiled.get('services'))
        except (ValueError,TypeError):
            services_match=False
        # The main coupled-system worker may legitimately alter gains. This
        # first exact-input branch does not accept such a transformation or
        # an unreported correction; its source-bound proof must be added
        # separately rather than retargeting the original thermal input.
        recoverable=(item.get('systems') or {}).get('recoverable_zone_kwh') if isinstance(item.get('systems'),dict) else None
        ids={z.id for z in expected.zones} if isinstance(expected,Building) else set()
        zero_correction=bool(isinstance(recoverable,dict) and set(recoverable)==ids and ids and
            all(isinstance(values,list) and len(values)==8760 and all(
                isinstance(v,Real) and not isinstance(v,bool) and math.isfinite(v) and v==0 for v in values)
                for values in recoverable.values()))
        matches=matches and zero_correction and services_match
        bindings[key]=dict(matches_current_input=matches,expected_input_sha256=expected_sha,
            supplied_input_sha256=supplied_sha,
            zero_recoverable_correction_verified=zero_correction,
            services_match_current_compilation=services_match,services_fallback_used='services' not in item,
            authority='current_compiled_actual_or_fresh_reference_plan_build_references')
        if not matches:
            # Do not retarget a thermal input hash or choose a caller alias
            # over the independently obtained current compiler input.
            case=None
        adapted[key]=dict(case=case,thermal=item.get('thermal'),systems=item.get('systems'),
            services=effective_services)
    return adapted,bindings


def evaluate(configuration, compiled, system_cases=None, source_document=None):
    """Fresh public-input binding and optional current three-role result audit."""
    requests=[]; binding=[]; typed_facts=None; fact=None; basis_rows=[]
    case=compiled.get('actual')
    typed=isinstance(configuration,Assessment) and isinstance(case,Building)
    if typed:
        try:
            cfg=Assessment.model_validate(configuration.model_dump(mode='python'))
            physical=Building.model_validate(case.model_dump(mode='python'))
        except (ValueError,TypeError):
            typed=False
    if not typed:
        requests.append(_request('typed_cooling_configuration_and_model_required',
            'Znovu sestavte aktuální typovaný model a zadání služeb budovy; nelze určit chlazení ze starých potvrzovacích polí.'))
        cfg=physical=None
    configured=typed and any(z.cooling_enabled for z in cfg.zones.values())
    present=typed and any(not z.unconditioned and z.cooling_capacity_w>0 and
        any(h.cooling_enabled for h in z.hours[744:]) for z in physical.zones)
    if typed and not configured and not present:
        unused=dict(method=VERSION,scope=SCOPE,status='not_applicable',applicability='absent',
            phase='results' if system_cases is not None else 'inputs',
            reason='Aktuální fyzický model a konfigurace nemají chladicí službu.',
            input_binding_verified=False,source_basis_binding_verified=False,results_checked=False,
            normative_cooling_method_accepted=False,requests=[],reasons=[],
            configuration_sha256=digest(cfg.model_dump(mode='json')),
            actual_input_sha256=digest(physical.model_dump(mode='json')),
            accepted_scope_sha256=None,whole_building_methods_accepted=False,can_issue=False)
        unused['observation_sha256']=digest(unused)
        return unused
    if typed and configured!=present:
        requests.append(_request('cooling_service_configuration_mismatch',
            'Sjednoťte doloženou přítomnost chlazení s aktuální konfigurací a fyzickým chladicím kalendářem.'))
    if typed and (len(cfg.zones)!=1 or len(physical.zones)!=1 or set(cfg.zones)!={z.id for z in physical.zones}):
        requests.append(_request('cooling_component_scope_required',
            'Vybraný komponent přijímá jednu citelně chlazenou zónu; vícezónovou soustavu nelze touto přejímkou tiše pokrýt.',category='method_scope'))
    if typed and any(z.cooling_enabled and not z.residential for z in cfg.zones.values()):
        requests.append(_request('cooling_nonres_separate_reference_H_C_method_required',
            'Tato přejímka A.25/A.26 neověřuje referenční H/C bilanci neobytné zóny. Společný hodinový průchod s vlastní referenční VZT vyžaduje samostatné ověření modelu přívodu a soustav.',
            category='method_scope'))
    doc=source_document if isinstance(source_document,Document) else None
    if doc is None:
        requests.append(_request('cooling_source_document_required',
            'Dodejte aktuální dokument budovy s veřejně uloženým vstupem cooling a konkrétními zdroji zařízení, průměrných výkonů a pomocných příkonů.'))
    elif typed:
        if compiled.get('source_document_identity')!=document_identity(doc):
            binding.append('compiler_source_document_identity_mismatch')
        if compiled.get('configuration_sha256')!=digest(cfg.model_dump(mode='json')):
            binding.append('compiler_configuration_identity_mismatch')
    selected=[(i,r) for i,r in enumerate((doc.penb or {}).get('inputs',[]))
        if isinstance(r,dict) and r.get('key')=='cooling'] if doc else []
    pointer=None; raw=None; parsed=None
    if len(selected)!=1:
        requests.extend(_data_requests())
    else:
        index,entry=selected[0]
        pointer=f'/penb/inputs/{index}/value/component_evidence'
        try:
            parsed=penb.Input.model_validate(entry)
            if (doc.penb or {}).get('input_bindings',{}).get('cooling')!=penb.binding(doc,entry):
                binding.append('current_public_cooling_input_binding_required')
            if parsed.status not in ('documented','derived','normative'):
                binding.append('usable_cooling_input_required')
            if parsed.value.get('installed') is False and typed and (configured or present):
                binding.append('public_cooling_explicitly_absent_conflicts_with_active_service')
            calculation=parsed.value.get('calculation')
            if isinstance(calculation,dict):
                for field in ('cooling_eer','cooling_distribution','cooling_emission'):
                    if field in calculation and (not isinstance(calculation[field],Real) or
                            isinstance(calculation[field],bool) or not math.isfinite(calculation[field]) or
                            not math.isclose(calculation[field],getattr(cfg,field),rel_tol=2e-12,abs_tol=1e-12)):
                        binding.append('public_cooling_factor_configuration_conflict:'+field)
            raw=parsed.value.get('component_evidence')
            if isinstance(raw,dict):
                declared=raw.get('actual') if isinstance(raw.get('actual'),dict) else {}
                unsupported=[name for name,value in (
                    ('room_service','sensible_only'),('humidity_control','none'),
                    ('active_supply_air_cooling_coils','none'),('free_cooling','none'),('other_cooling_sources','none'))
                    if name in declared and declared[name]!=value]
                losses=raw.get('losses') if isinstance(raw.get('losses'),dict) else {}
                if losses.get('distribution_boundary','inside_system_boundary')!='inside_system_boundary':
                    unsupported.append('distribution_boundary')
                if unsupported:
                    requests.append(_request('cooling_declared_service_outside_scope',
                        'Deklarovaná služba vyžaduje širší metodu: tento komponent přijímá pouze jeden citelný kompresor, vnitřní rozvod a žádnou aktivní úpravu vlhkosti, chladicí VZT, free-cooling ani další zdroje.',
                        category='method_scope',fields=unsupported,target=pointer))
            typed_facts=cooling.CoolingEvidence.model_validate(raw)
        except (ValueError,AttributeError,TypeError) as exc:
            requests.extend(_data_requests(pointer))
            requests.append(_request('typed_cooling_component_evidence_required',
                'Doplňte úplné typované skutečnosti A25/A26 ve cooling.value.component_evidence.',
                target=pointer,detail=str(exc)))
    factor_valid=False; choice=None; required_roles=[]
    if typed_facts is not None and typed:
        pv=cfg.pv
        if cooling.pv_present(pv) and not cooling.pv_selected(pv):
            requests.append(_request('cooling_postPV_composition_outside_scope',
                'Tato samostatná přejímka chladicího účtu nepokrývá následnou FVE, akumulaci ani export; jejich společné účtování vyžaduje vlastní propojenou přejímku.',category='method_scope'))
        boundary=typed_facts.auxiliary_boundary_A26
        if boundary is not None and any(r.ownership=='external_A26' and r.average_power_w>0 and r.operating_hours>0
                for r in boundary.categories):
            requests.append(_request('cooling_nonzero_external_auxiliary_outside_scope',
                'Je doložená nenulová externí pomocná energie A26; současný samostatný účet ji nesmí skrýt do EER a potřebuje podporovanou rozšířenou soustavovou metodu.',category='method_scope'))
        try:
            _,typed_facts,zid=cooling._typed(cfg,typed_facts)
            choice=cooling._average_choice(typed_facts)
            plan=cooling.review(cfg,evidence=typed_facts)
            required_roles=plan['required_roles']
            missing=[role for role in required_roles if role not in typed_facts.contexts]
            if missing:
                binding.append('required_cooling_role_context_missing:'+','.join(missing))
            factor_valid=not missing and choice['normative_component_source_verified']
            if not choice['selected']:
                requests.extend(_data_requests(pointer))
        except (ValueError,TypeError,KeyError,AttributeError) as exc:
            requests.append(_request('cooling_factor_or_scope_conflict',
                'Opravte rozpor průměrných výkonů, společného období, konfigurace EER/ztrát nebo hranice A26; nenulová externí pomocná energie vyžaduje samostatně podporovanou metodu.',
                target=pointer,detail=str(exc)))
    if doc is not None and parsed is not None and typed_facts is not None and typed and len(physical.zones)==1:
        try:
            report=source_data.assess(doc,include_inventory=True)
            if any(i.get('code')=='source_model_context_stale' for i in report.get('issues',[])):
                binding.append('source_model_context_stale')
            fact=_fact(report,pointer=pointer,value=raw,zone_id=physical.zones[0].id,
                input_refs={(r.asset_id,r.page) for r in parsed.source_refs})
        except (ValueError,OSError,TypeError,KeyError):
            binding.append('current_cooling_source_assessment_failed')
        if fact is None:
            requests.append(_request('current_documented_cooling_fact_required',
                'Doložte celý tento konkrétní chladicí záznam posouzenou stránkou a aktuálními originály přes source_data.record.',
                target=pointer,expected_property=PROPERTY,expected_unit=UNIT,element_ids=[physical.zones[0].id]))
        else:
            for path,basis in _actual_bases(typed_facts):
                refs=[r for r in fact['source_refs'] if r['sha256']==basis.sha256 and r['locator']==basis.locator]
                if not refs:
                    binding.append('actual_cooling_basis_not_bound_to_source:'+path)
                basis_rows.append(dict(path=path,sha256=basis.sha256,locator=basis.locator,
                    source_refs=deepcopy(refs),verified=bool(refs)))
    for code in binding:
        requests.append(_request(code,
            'Svažte aktuální zdrojové údaje chlazení se stejnou budovou, konfigurací a skutečně uvedeným originálem/stranou; normové a kalendářové odkazy se za fyzický zdroj zařízení nevydávají.',target=pointer))
    sourced=bool(fact and basis_rows and all(r['verified'] for r in basis_rows) and not binding)
    inputs=bool(typed and configured and present and factor_valid and sourced and not requests)
    result_review=None
    pv_binding=None
    result_requests=[]
    runtime_bindings={};runtime_plan=None;expected_roles=[]
    if inputs and system_cases is not None:
        if isinstance(system_cases,dict):
            try:
                expected,runtime_plan=_current_cases(cfg,compiled,required_roles)
                expected_roles=list(expected)
                adapted,runtime_bindings=_adapt_cases(compiled,system_cases,expected)
                for role in expected_roles:
                    if not runtime_bindings.get(role,{}).get('matches_current_input'):
                        result_requests.append(_request('current_cooling_physical_case_required:'+role,
                            'Výsledek nepatří přesnému aktuálnímu modelu daného účelu; použijte současný compiler actual a samostatně sestavené reference, nepřepisujte vstupní otisk starého výpočtu.',
                            category='calculation_result',role=role))
                result_review=cooling.review(cfg,adapted,typed_facts)
                if result_review['normative_cooling_method_accepted'] and cooling.pv_selected(cfg.pv):
                    from . import penb_pv_export_project
                    pv_review=penb_pv_export_project.evaluate(cfg,compiled,system_cases=system_cases)
                    pv_binding=(pv_review.get('accepted_scope_sha256')
                        if pv_review.get('results_checked') is True else None)
                    if not pv_binding:
                        result_requests.append(_request('current_cooling_PV_coupling_required',
                            'Předání elektřiny chlazení do FVE vyžaduje ověřený výsledek hodinové FVE s přetokem: '
                            + '; '.join(row['detail'] for row in pv_review.get('reasons', [])),
                            category='calculation_result'))
            except (ValueError,TypeError,KeyError,AttributeError) as exc:
                result_requests.append(_request('current_cooling_reference_plan_required',
                    'Znovu sestavte aktuální modely skutečnosti a použitých referencí podle stejné konfigurace a právního účelu.',
                    category='calculation_result',detail=str(exc)))
        else:
            result_requests.append(_request('current_cooling_cases_required',
                'Dodejte aktuální výsledkové případy actual/reference/reference_requirement.',category='calculation_result'))
        if result_review is not None and not result_review['normative_cooling_method_accepted']:
            result_requests += [_request(r['code'],r['detail'],category='calculation_result') for r in result_review['reasons']]
    elif inputs:
        result_requests.append(_request('current_cooling_results_required',
            'Vstupy jsou svázané; k přijetí komponentu chybějí aktuální hodinové a měsíční výsledky skutečnosti a každé použité reference.',category='calculation_result',roles=required_roles))
    runtime_bound=bool(expected_roles and all(runtime_bindings.get(role,{}).get('matches_current_input') for role in expected_roles))
    accepted=bool(inputs and runtime_bound and result_review and result_review['normative_cooling_method_accepted']
        and (not cooling.pv_selected(cfg.pv) or pv_binding))
    result=dict(method=VERSION,scope=SCOPE,phase='results' if system_cases is not None else 'inputs',
        applicability='present' if configured or present else 'unknown',
        status='verified_component_for_declared_scope' if accepted else 'method_evidence_missing' if
            any(r['category']=='method_scope' for r in requests) else 'input_context_missing' if not inputs or system_cases is None else 'method_evidence_missing',
        input_binding_verified=inputs,source_basis_binding_verified=sourced,
        configuration_factor_mapping_verified=factor_valid,
        public_input_target=pointer,source_fact=deepcopy(fact),actual_source_basis_bindings=basis_rows,
        normative_calendar_and_reference_bases_not_authenticated_as_building_assets=True,
        selected_A25_A26_input=deepcopy(choice) if choice and choice['selected'] else None,
        required_roles=required_roles,
        runtime_reference_plan=runtime_plan,current_result_case_bindings=runtime_bindings,
        runtime_current_physical_inputs_verified=runtime_bound,
        current_case_binding_verified=runtime_bound,
        results_checked=bool(result_review and result_review['all_required_role_arithmetic_verified']),
        normative_cooling_method_accepted=accepted,component_review=deepcopy(result_review),
        photovoltaic_handoff_sha256=pv_binding,
        requests=requests+result_requests,
        reasons=[dict(code=r['code'],detail=r['message']) for r in requests+result_requests],
        reason=('Aktuální zdroje, faktory a každý použitý chladicí výsledek byly znovu ověřené v přesně vymezeném rozsahu.' if accepted
            else (requests+result_requests)[0]['message'] if requests or result_requests else 'Chybí současný chladicí kontext.'),
        binding_reasons=binding,
        source_document_identity=document_identity(doc) if doc else None,
        configuration_sha256=digest(cfg.model_dump(mode='json')) if typed else None,
        actual_input_sha256=digest(case.model_dump(mode='json')) if isinstance(case,Building) else None,
        cooling_implementation_sha256=cooling.IMPLEMENTATION_SHA256,
        result_rows_recomputed=bool(result_review),client_approval_or_saved_receipt_consumed=False,
        equipment_authenticity_verified=False,heat_balance_of_room_verified=False,
        whole_reference_verified=False,whole_building_methods_accepted=False,can_issue=False)
    result['observation_sha256']=digest(result)
    result['accepted_scope_sha256']=digest(dict(input_observation_sha256=result['observation_sha256'],
        component_result_sha256=result_review['accepted_scope_sha256'])) if accepted else None
    return result
