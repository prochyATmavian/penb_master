"""Vendor evidence: current source eligibility, cached targets and method checks.

Current national inputs, complete vendor runs and normative acceptance are
separate. Historical test suites are catalogued but never executed here.
"""
import hashlib
import json
import math
from pathlib import Path
from . import penb_site_balance,penb_distribution,penb_reference_values

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'validation/penb/vendor-current-2026-10-21'


def read(name):return json.loads((BASE/name).read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def source_integrity():
    review=read('review.json')
    for row in review['sources']:
        if row.get('file'):
            path=BASE/row['file']
            if not path.is_relative_to(BASE) or sha(path)!=row['sha256']:
                raise ValueError('Otisk veřejného podkladu výrobce nesouhlasí: '+row['id'])
    for name in ['dek-annex7-input.json','dek-annex7-expected.json']:
        if sha(BASE/name)!=review['fixture_sha256'][name]:
            raise ValueError('Otisk odděleného zadání nebo očekávání nesouhlasí: '+name)
    return review


def check(metric,calculated,expected,kind,**extra):
    ok=math.isclose(calculated,expected,rel_tol=0,abs_tol=1e-9) if isinstance(expected,(int,float)) and not isinstance(expected,bool) else calculated==expected
    return dict(metric=metric,calculated=calculated,expected=expected,status='pass' if ok else 'fail',reference_kind=kind,**extra)


def run():
    review=source_integrity()
    case=penb_site_balance.Balance.model_validate(read('dek-annex7-input.json'))
    result=penb_site_balance.calculate(case)
    expected=read('dek-annex7-expected.json')
    if expected['source_sha256']!=sha(BASE/'dek-annex7.xlsx'):
        raise ValueError('Cíle nepatří ke stejnému veřejnému sešitu.')
    checks=[]
    for target in expected['targets']:
        value=result
        for key in target['metric'].split('.'):
            value=value[int(key)] if isinstance(value,list) else value[key]
        checks.append(check(target['metric'],value,target['expected'],'published_vendor_cached_output',cell=target['cell'],source_formula=target['formula']))
    # Independent mathematical control from documented declared pump power.
    # All hydraulic/pipe data below are explicitly synthetic isolation inputs.
    basis=dict(title='DEKSOFT ENERGETIKA manual 8.0.5',edition='2025-03-03; unchanged declared-power arithmetic only',
        sha256=sha(BASE/'dek-manual.pdf'),locator='PDF p75 fig65: A2 15W, relative runtime25%, regulation1; no published numeric output')
    circuit=penb_distribution.Circuit.model_validate(dict(method=penb_distribution.METHOD,id='isolated-A2',source_basis=basis,
        served_zone_ids=['z'],pipes=[dict(id='zero-loss-isolation',length_m=1,linear_transmittance_w_mk=0,ambient_c=20,recoverable_fraction=0)],
        pump=dict(source_basis=basis,design_flow_m3_h=1,design_pressure_kpa=20,design_electric_kw=.015,
            control_c1=1,control_c2=0,hydraulic_correction=1,to_water_fraction=0,to_room_fraction=0,
            power_curve=[dict(flow_m3_h=0,electrical_kw=.015),dict(flow_m3_h=1,electrical_kw=.015)]),
        water_capacity_kwh_m3k=1.163,operation_mode='when_emitter_heat_required',operating_hours=.25,emitter_supply_c=50,emitter_return_c=30))
    auxiliary=penb_distribution.evaluate(circuit,[.1,0,.1],{})['series']['auxiliary_electricity_kwh']
    method_checks=[check('A2.one_eligible_hour_kwh',float(auxiliary[0]),.00375,'derived_method_control'),
        check('A2.no_heat_hour_kwh',float(auxiliary[1]),0.,'derived_method_control'),
        check('A2.two_eligible_hours_kwh',float(auxiliary.sum()),.0075,'derived_method_control')]
    guards=[]
    for tilt in [0,45,90,120,120.001,135]:
        accepted=True
        try:penb_reference_values.Selection(element='window',adjacent='outdoors',tilt_deg=tilt,source_basis=basis)
        except ValueError:accepted=False
        guards.append(check('planar_reference_opening_scope.tilt_'+str(tilt),accepted,tilt<=120,'scope_guard_not_numeric_standard_test'))
    # A counterexample to a source formula is not a replacement expected case.
    # In the published example H15 is zero, hiding that J38 omits this free
    # production although J36 includes it through F15. Preserve the original.
    counterexample=case.model_copy(update={'assessed_generation_mwh':case.assessed_generation_mwh+10,
        'assessed_free_mwh':case.assessed_free_mwh+10})
    counter=penb_site_balance.calculate(counterexample)
    source_free=counter['buildings_available_after_mwh']+counter['off_building_available_after_mwh']
    source_gap=counter['total_generated_mwh']-counter['total_used_mwh']-source_free
    anomaly=dict(id='DEK-annex7-H15-omission',status='confirmed_formula_scope_defect',
        reason='Veřejný sešit má v J38 jen K26+K34, takže při nenulové volné výrobě H15 hodnocené budovy jeho závěrečná kontrola vykáže právě tento rozdíl; zveřejněný příklad má H15=0 a chybu neukáže.',
        proposed_resolution='V přehledu celkové zbývající výroby zahrnout i H15 a zvlášť otestovat nenulový zůstatek hodnocené budovy; originální sešit a jeho očekávané hodnoty ponechat beze změny.',
        changed_input='Controlled synthetic H15=10MWh and F15=35MWh; every other source literal unchanged',
        source_formula='J38=K26+K34',source_formula_balance_gap_mwh=source_gap,
        our_total_available_mwh=counter['total_available_mwh'],our_balance_error_mwh=counter['balance_error_mwh'],
        published_original_modified=False,not_a_published_acceptance_case=True)
    return dict(version='current-vendor-evidence-1',assessed_on='2026-10-21',
        status='pass_with_unvalidated_scope' if all(c['status']=='pass' for c in checks+method_checks+guards) else 'fail',
        published_case=dict(id='DEK-ANNEX7-222-2024',status='pass' if all(c['status']=='pass' for c in checks) else 'fail',
            scope='Annual annex7 arithmetic from explicitly preallocated electricity; no hourly sharing or building thermal calculation',
            checks=checks,unique_compared_metrics=len(set(c['metric'] for c in checks)),result=result,
            tolerance=expected['tolerance'],full_case_validated=False),
        method_controls=dict(checks=method_checks,scope='Declared-power pump arithmetic only; no unchanged vendor numeric output and no national default validation',
            synthetic_isolation_inputs='Pipe loss0, flow/pressure1m3/h and20kPa, water1.163kWh/(m3K), supply/return50/30C, neutral constant15W curve, no recovered heat'),
        scope_guards=guards,source_anomalies=[anomaly],sources=review['sources'],excluded=review['excluded'],limitations=review['limitations'],
        source_formulas_are_not_executed=True,macros_executed=False,proprietary_program_executed=False,
        historical_suites_executed=False,complete_vendor_building_comparisons=0,
        can_issue=False,full_czech_penb_validated=False,
        summary=dict(published_cells=len(checks),published_cells_matching=sum(c['status']=='pass' for c in checks),
            unique_published_metrics=len(set(c['metric'] for c in checks)),method_checks=len(method_checks),
            method_checks_matching=sum(c['status']=='pass' for c in method_checks),scope_guards=len(guards),scope_guards_matching=sum(c['status']=='pass' for c in guards)))
