"""Execute/report six current ISO cases and verify their bounded equations.

The solver never imports this module and never sees published outcomes.
Printed-precision comparisons are descriptive, not an invented ISO tolerance.
Clause7.2 requires execution/reporting; its optional reference comparison has
no numeric pass/fail criterion. Scoped implementation evidence and unresolved
source/table differences remain separate from whole-method acceptance.
"""
import gzip
import hashlib
import json
from pathlib import Path
import numpy as np
from . import penb_hourly,penb_hourly_verifier
from . import penb_iso_source_audit

DATA=Path(__file__).resolve().parents[1]/'validation/penb/iso52016-current-2026-10-26'
REVIEW=Path(__file__).resolve().parents[1]/'validation/penb/iso52016-clause-review-2026-10-22.json'
IMPLEMENTATION_SCOPE='single_zone_outdoor_sensible_current_equations'
REPORTING_KEYS=('annual_hours','monthly_outputs','january04_hours','july27_hours',
    'annual_heating_cooling_present','monthly_heating_cooling_present','monthly_sequence',
    'annual_operative_mean_present','monthly_operative_means_present','selected_day_power_and_temperature_present')


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def verification_summary(cases,expected_case_ids):
    """Aggregate actual execution evidence, never the printed differences.

    A missing/duplicate case or incomplete independent numerical comparison
    cannot be promoted by a good result in another case. These checks do not
    verify the shared input transcription or accept the whole Czech method.
    """
    complete_set=(len(cases)==len(expected_case_ids)==6 and
        {c['id'] for c in cases}==set(expected_case_ids))
    def reported(c):
        check=c.get('required_reporting_check',{})
        days=c.get('selected_days',{})
        return (c.get('procedural_reporting_verified') is True and
            all(check.get(key) is True for key in REPORTING_KEYS) and
            c.get('hours_calculated')==8760 and len(c.get('monthly',[]))==12 and
            set(days)=={'January_04','July_27'} and all(len(day)==24 for day in days.values()))
    procedural=complete_set and all(reported(c) for c in cases)
    numerical=procedural and all(c.get('independent_equation_check',{}).get('passed') is True and
        c['independent_equation_check'].get('hours_compared')==8760 for c in cases)
    return dict(required_case_set_verified=complete_set,procedural_reporting_verified=procedural,
        mandatory_test_procedure=dict(complete=procedural,
            case_set_complete=complete_set,required_outputs=list(REPORTING_KEYS),
            numerical_implementation_check_passed=numerical,
            complete_procedure_is_not_whole_czech_penb_acceptance=True),
        scoped_numerical_verification=dict(verified=numerical,
            status='verified_outdoor_sensible_current_equations' if numerical else 'incomplete_or_failed',
            scope=IMPLEMENTATION_SCOPE,shared_input_transcription=True,
            validates_input_transcription=False,normative_acceptance=False,
            accepts_published_target_discrepancies=False),
        blocks_complete_penb=not numerical,
        blocking_policy='Missing required execution/reporting or independent equation verification; optional printed-number matching is not a numerical MUST.')


def run(*, include_nodal_trace=False):
    clause_review=json.loads(REVIEW.read_text())
    m=json.loads((DATA/'source.json').read_text())
    optical=m.get('floor_optical_correction',{})
    if (optical.get('prescribed_material_absorptance')!=.6 or
            optical.get('alpha_zero_used_as_implicit_optical_occlusion') is not False):
        raise ValueError('Přepis ISO vyžaduje pohltivost0,6 a samostatně doloženou optickou hranici podlahy.')
    root=Path(__file__).resolve().parents[1]
    optical_contract=root/optical.get('contract_path','')
    if not optical_contract.is_file() or sha(optical_contract)!=optical.get('contract_sha256'):
        raise ValueError('Změněné nebo nedoložené optické zadání podlahy ISO.')
    optical_data=json.loads(optical_contract.read_text())
    if not optical_data.get('primary_reviews'):
        raise ValueError('Chybí zdrojový odečet optického zadání podlahy ISO.')
    for review in optical_data['primary_reviews']:
        review_path=root/review['path']
        if not review_path.is_file() or sha(review_path)!=review['sha256']:
            raise ValueError('Změněný zdrojový odečet optického zadání podlahy ISO.')
    if sha(DATA/m['climate_file'])!=m['climate_sha256']:raise ValueError('Změněné původní klima ISO.')
    if sha(DATA/m['targets_file'])!=m['targets_sha256']:raise ValueError('Změněné publikované cíle ISO.')
    target=json.loads((DATA/m['targets_file']).read_text());results=[]
    for item in m['cases']:
        p=DATA/item['input_file']
        if p.parent!=DATA or sha(p)!=item['input_sha256']:raise ValueError('Změněný nový normový vstup ISO.')
        c=penb_hourly.HourlyZone.model_validate(json.loads(gzip.decompress(p.read_bytes())))
        if any(s.solar_absorptance!=.6 for s in c.surfaces if s.kind=='opaque'):
            raise ValueError('Článek7.2.2.7 předepisuje pohltivost0,6 všem neprůsvitným povrchům.')
        floor=next((s for s in c.surfaces if s.id=='floor'),None)
        if floor is None or floor.solar_plane!='FLOOR_EXPLICIT':
            raise ValueError('Chybí samostatný výslovný kanál optické expozice podlahy ISO.')
        july_start=sum(penb_hourly.MONTH_HOURS[:6])+26*24
        r=penb_hourly.calculate(c,trace_hours=list(range(72,96))+list(range(july_start,july_start+24)))
        independent=penb_hourly_verifier.solve(c.model_dump(mode='json'),
            trace_hours=list(range(72,96))+list(range(july_start,july_start+24)))
        independent_errors={key:max(abs(a[key]-b[key]) for a,b in zip(r['hourly'],independent['hourly']))
            for key in ['power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c']}
        if len(independent['hourly'])!=8760:raise ArithmeticError('Neúplný nezávislý přepočet ISO.')
        node_error=max(abs(x-y) for a,b in zip(r['nodal_trace'],independent['nodal_trace'])
            for s in a['surfaces'] for x,y in zip(s['node_temperature_c'],b['surface_nodes_c'][s['surface_id']]))
        equation_check=dict(method=independent['method'],
            verifier_sha256=sha(Path(penb_hourly_verifier.__file__)),
            hours_compared=8760,metrics_compared=list(independent_errors),
            maximum_absolute_differences=independent_errors,
            surface_trace_hours_compared=len(independent['nodal_trace']),maximum_surface_node_difference_k=node_error,
            maximum_reduced_balance_residual_w=independent['maximum_reduced_balance_residual_w'],
            passed=independent_errors['power_w']<1e-6 and
                max(v for k,v in independent_errors.items() if k!='power_w')<1e-8 and node_error<1e-8,
            numerical_implementation_limits=dict(power_w=1e-6,temperature_k=1e-8),
            limits_are_normative_acceptance=False,production_kernel_imported=False,
            expected_outputs_used=False,shared_input_transcription=True,
            validates_input_transcription=False,accepts_published_target_discrepancies=False)
        if not equation_check['passed']:raise ArithmeticError('Dva samostatné řešiče hodinových rovnic ISO se neshodují.')
        ts=np.array([h['operative_temperature_c'] for h in r['hourly']]);ps=np.array([h['power_w'] for h in r['hourly']])
        months=[];offset=0
        for row,n in zip(r['monthly'],penb_hourly.MONTH_HOURS):
            months.append(dict(**row,mean_operative_c=float(ts[offset:offset+n].mean())));offset+=n
        comparisons=[]
        def compare(metric,actual,expected,decimals):
            delta=float(actual)-expected
            source_defect=None
            if item['id'] in ['600','640','600FF']:
                source_defect='EPB Center comment31: published outputs used superseded mass distribution; not an admissible exact target for final equations'
            elif item['id']=='900' and ('_kwh' in metric):
                source_defect='EPB Center comment28: wrong result columns in original tables28/29'
            elif item['id']=='900' and metric=='peak_cooling_w':
                source_defect='EPB Center comment29 proposes 4047 W instead of 4043 W'
            elif item['id']=='900FF' and metric in ['annual_mean_operative_c','free_floating_mean_c']:
                source_defect='Tables30 and32 print different annual means for the same case'
            comparisons.append(dict(known_source_defect=source_defect,source_defect_is_formal_published_correction=False,metric=metric,calculated=float(actual),published=expected,absolute_deviation=delta,
                relative_deviation_percent=100*delta/abs(expected) if expected else None,
                published_decimals=decimals,within_printed_precision=abs(delta)<.5*10**-decimals,
                status='compared_not_normatively_accepted'))
        k=target['all_cases'].index(item['id'])
        for n,row in enumerate(months):compare(f'month{n+1:02}.mean_operative_c',row['mean_operative_c'],target['monthly_mean_operative_c_rows'][n][k],1)
        compare('annual_mean_operative_c',ts.mean(),target['annual_mean_operative_c'][k],1)
        if item['id'] in target['controlled_cases']:
            j=target['controlled_cases'].index(item['id'])
            for use in ['heating','cooling']:
                compare('annual_'+use+'_kwh',r['annual_'+use+'_need_kwh'],target['annual_'+use+'_kwh'][j],0)
                for n,row in enumerate(months):compare(f'month{n+1:02}.'+use+'_kwh',row[use+'_need_kwh'],target['monthly_'+use+'_kwh_rows'][n][j],0)
                peak=max(0,float(ps.max()) if use=='heating' else -float(ps.min()))
                compare('peak_'+use+'_w',peak,target['peak_'+use+'_w'][j],0)
            for n,row in enumerate(target['january4_power_w_rows']):compare(f'January_04.hour{n+1:02}.power_w',ps[72+n],row[j],0)
        else:
            j=target['free_floating_cases'].index(item['id'])
            for name,value in [('maximum',ts.max()),('minimum',ts.min()),('mean',ts.mean())]:
                compare('free_floating_'+name+'_c',value,target['free_floating_'+name+'_c'][j],1)
            for n,row in enumerate(target['january4_ff_operative_c_rows']):compare(f'January_04.hour{n+1:02}.operative_c',ts[72+n],row[j],1 if j==0 else 2)
        days={name:r['hourly'][start:start+24] for name,start in [('January_04',72),('July_27',sum(penb_hourly.MONTH_HOURS[:6])+26*24)]}
        reporting=dict(annual_hours=len(r['hourly'])==8760,monthly_outputs=len(months)==12,
            january04_hours=len(days['January_04'])==24,july27_hours=len(days['July_27'])==24,
            annual_heating_cooling_present=all(np.isfinite(r['annual_'+u+'_need_kwh']) for u in ['heating','cooling']),
            monthly_heating_cooling_present=all(np.isfinite(row[u+'_need_kwh']) for row in months for u in ['heating','cooling']),
            monthly_sequence=[row['month'] for row in months]==list(range(1,13)),
            annual_operative_mean_present=bool(np.isfinite(ts.mean())),
            monthly_operative_means_present=all(np.isfinite(row['mean_operative_c']) for row in months),
            selected_day_power_and_temperature_present=all(np.isfinite(h[key]) for day in days.values() for h in day
                for key in ['power_w','operative_temperature_c','air_temperature_c','radiant_temperature_c']))
        reporting['passed']=all(reporting.values())
        proposed=[]
        if item['id']=='900':
            proposal=clause_review['author_proposed_table900']
            for use in ['heating','cooling']:
                for month,row in enumerate(months,1):
                    actual=row[use+'_need_kwh'];expected=proposal['monthly_'+use+'_kwh'][month-1]
                    proposed.append(dict(metric=f'month{month:02}.'+use+'_kwh',calculated=actual,proposed=expected,difference=actual-expected))
                value=r['annual_'+use+'_need_kwh'];expected=proposal['annual_'+use+'_kwh']
                proposed.append(dict(metric='annual_'+use+'_kwh',calculated=value,proposed=expected,difference=value-expected))
        traces=r['nodal_trace']
        nodal_audit=dict(hours_audited=len(traces),
            maximum_node_balance_error_w=max(t['maximum_node_balance_error_w'] for t in traces),
            maximum_interior_radiation_sum_w=max(abs(t['interior_radiation_sum_w']) for t in traces),
            physical_construction_capacity_j_k=sum(s.area_m2*s.capacity_j_m2k for s in c.surfaces),
            air_furniture_capacity_j_k=c.floor_area_m2*c.air_furniture_capacity_j_m2k,
            source_and_targets_modified=False,independent_normative_acceptance=False)
        diagnosis=dict(known_source_comment_comparisons=sum(v['known_source_defect'] is not None for v in comparisons),
            failed_with_source_comment=sum(not v['within_printed_precision'] and v['known_source_defect'] is not None for v in comparisons),
            failed_without_source_comment=sum(not v['within_printed_precision'] and v['known_source_defect'] is None for v in comparisons),
            source_comment_does_not_prove_cause=True,
            proposed_resolution='Porovnat stejné uzlové teploty a toky s nezávislým výpočtem finálních rovnic a posoudit chyby tabulek odděleně; analytická shoda ani zmínka ve zdrojovém komentáři neuzavírá normovou zkoušku.')
        procedural=reporting['passed'];numerical=procedural and equation_check['passed']
        has_discrepancies=any(not c['within_printed_precision'] for c in comparisons)
        status=('executed_reported_with_source_discrepancies' if has_discrepancies else 'executed_reported') if procedural else 'execution_or_reporting_incomplete'
        results.append(dict(id=item['id'],standard_catalogue_number='508210',status=status,
            procedural_reporting_verified=procedural,
            scoped_numerical_verification=dict(verified=numerical,scope=IMPLEMENTATION_SCOPE,
                normative_acceptance=False,shared_input_transcription=True,validates_input_transcription=False),
            blocks_complete_penb=not numerical,numeric_reference_matching_required=False,
            source_input_uncertainty_preserved=True,original_table_discrepancies_resolved=False,
            input_sha256=item['input_sha256'],arithmetic_policy=r['arithmetic_policy'],
            annual=dict(heating_need_kwh=r['annual_heating_need_kwh'],cooling_need_kwh=r['annual_cooling_need_kwh'],
                        mean_operative_c=float(ts.mean()),minimum_operative_c=float(ts.min()),maximum_operative_c=float(ts.max())),
            monthly=months,selected_days=days,comparisons=comparisons,
            required_reporting_check=reporting,
            author_proposed_comparisons=dict(comparisons=proposed,formal_correction=False,
                replaces_original_targets=False,constitutes_normative_acceptance=False),
            nodal_audit=nodal_audit,discrepancy_diagnosis=diagnosis,
            independent_equation_check=equation_check,
            **(dict(selected_day_nodal_trace=traces) if include_nodal_trace else {}),
            hours_calculated=len(r['hourly']),warmup_hours=744,
            maximum_matrix_residual_w=r['maximum_matrix_residual_w'],maximum_whole_zone_balance_error_w=r['maximum_whole_zone_balance_error_w'],
            reason='Předepsané výstupy jsou vykázány a numerické řešení současných rovnic má samostatnou kontrolu v rozsahu jednozónových venkovních citelných bilancí. Článek7.2.4 nestanoví číselné PASS/FAIL pro porovnání s tabulkami; zdrojové odchylky a nejistota přepisu vstupů zůstávají samostatně vykázané.',
            proposed_resolution='Uchovat původní vstupy, cíle a všechny odchylky a doplnit nezávislý přezkum přepisu vstupů a národních voleb pro širší tvrzení o shodě. Rozsah mimo těchto šest případů vyžaduje vlastní kontroly podle7.2.1.'))
    comparisons=[v for r in results for v in r['comparisons']]
    source_input_audit=penb_iso_source_audit.audit(normative=DATA)
    verification=verification_summary(results,target['all_cases'])
    return dict(method='current-iso52016-six-hourly-tests',standard_catalogue_number='508210',executed_cases=len(results),
        all_cases_executed=verification['required_case_set_verified'] and all(c['hours_calculated']==8760 for c in results),all_cases_accepted=False,can_issue=False,full_czech_penb_validated=False,
        all_required_reporting_checks_passed=len(results)==6 and all(c['required_reporting_check']['passed'] for c in results),
        expected_sha256=m['targets_sha256'],input_transcription_source=m,
        normative_acceptance_tolerance=None,comparison_is_normative_tolerance=False,
        indicative_table_precision=dict(optional=True,
            comparisons=len(comparisons),
            within_printed_precision=sum(v['within_printed_precision'] for v in comparisons),
            outside_printed_precision=sum(not v['within_printed_precision'] for v in comparisons),
            numeric_normative_pass_criterion=None,
            discrepancies_are_independent_code_defects=False,
            source_targets_preserved=True,used_to_tune_physical_inputs=False),
        floor_optical_source_review=optical,
        numeric_reference_matching_required=False,source_input_uncertainty_preserved=True,
        original_table_discrepancies_resolved=False,**verification,
        independent_equation_checks=dict(executed_cases=len(results),
            passed_cases=sum(c['independent_equation_check']['passed'] for c in results),
            hours_compared=sum(c['independent_equation_check']['hours_compared'] for c in results),
            scope='Two independently assembled numerical formulations of current equations, with shared source-input transcription',
            not_full_normative_acceptance=True),
        current_clause_review=dict(catalogue_number='508210',reviewed_on=clause_review['reviewed_on'],
            locators=['§7.2.1 pp119: test scope and excluded physics','§7.2.4 pp126–130: required outputs and comparison tables'],
            annual_monthly_and_both_selected_days_reported=verification['procedural_reporting_verified'],
            numerical_acceptance_tolerance_defined_in_this_clause=False,
            comparison_with_published_tables_optional=True,
            reporting_compliance_is_not_full_method_acceptance=True),
        current_source_review=dict(review=clause_review,review_sha256=sha(REVIEW),
            official_correction_resolves_published_test_conflicts=False),
        current_example_input_audit=source_input_audit,
        discrepancy_count_meaning='315 is a previous snapshot count of output comparisons, not315independently proven software defects; every new run recomputes the count below',
        discrepancy_ledger=[dict(case=c['id'],**v,
            cause_status='source_comment_exists_cause_not_demonstrated' if v['known_source_defect'] else 'unresolved',
            solved=False) for c in results for v in c['comparisons'] if not v['within_printed_precision']],
        source_defect_review=dict(url='https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf',comments=[28,29,31],
            original_targets_preserved=True,formal_amendment_claimed=False,
            final_equation_nodes_verified_against_clause43_to47=True,
            floor_network=dict(first_link_w_m2k=.04,remaining_links='3/Rfloor,3/Rfloor,6/Rfloor per clause43; artificial insulation excluded from capacity',
                light_network_r_m2k_w=25+5*.179/6,heavy_network_r_m2k_w=25+5*.071/6,
                tabulated_total_r_not_used_to_override_explicit_h1=True)),
        summary=dict(comparisons=len(comparisons),within_printed_precision=sum(v['within_printed_precision'] for v in comparisons),
                     outside_printed_precision=sum(not v['within_printed_precision'] for v in comparisons)),
        source_conflicts=m['issues'],cases=results,
        selected_july_day_reported=verification['required_case_set_verified'] and all(c['required_reporting_check']['july27_hours'] for c in results),selected_july_day_published_targets_available=False,
        negative_source_irradiance_preserved=True,source_arithmetic_rounding_emulated=False,energyplus_used=False)
